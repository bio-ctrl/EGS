"""Offline, read-only oilfield telemetry replay and INT4 inference benchmark.

This is a software benchmark for recorded CSV/JSON data. It has no network,
PLC, fieldbus, actuator, rig-control, or well-control write interface.

Input numeric values must already use the documented canonical units:
hookload/weight_on_bit in kN, rotary_rpm in rpm, standpipe_pressure in MPa,
torque in kN.m, and rate_of_penetration in m/h. No unit conversion is guessed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Mapping, Sequence

from orcus.energy_shadow import (
    ChannelAnomalyPolicy, ChannelEnvelope, EnergyAdvisoryPolicy,
    PacketContinuityPolicy, TelemetrySample, validate_samples,
)
from orcus.quantized_mlp import run_int4_mlp_outputs


CHANNELS = (
    "hookload",
    "weight_on_bit",
    "rotary_rpm",
    "standpipe_pressure",
    "torque",
    "rate_of_penetration",
)
REQUIRED_CHANNELS = CHANNELS
ENERGY_CHANNELS = (
    "grid_price_usd_per_mwh", "grid_load_mw", "site_power_demand_kw",
    "site_power_available_kw", "backup_power_available_kw", "grid_available",
)
PACKET_CHANNELS = ("packet_sequence",)

# Illustrative software-sanity envelopes in the canonical units documented
# above. They are NOT operational limits, drilling recommendations, or safety
# thresholds. A customer dataset must supply reviewed envelopes for its rig.
DEFAULT_ENVELOPES = {
    "hookload": ChannelEnvelope(0.0, 2000.0),
    "weight_on_bit": ChannelEnvelope(0.0, 500.0),
    "rotary_rpm": ChannelEnvelope(0.0, 500.0),
    "standpipe_pressure": ChannelEnvelope(0.0, 100.0),
    "torque": ChannelEnvelope(0.0, 250.0),
    "rate_of_penetration": ChannelEnvelope(0.0, 300.0),
}

# Explicit reference workload, not trained weights and not a drilling
# dysfunction classifier. It exercises the existing exact signed-INT4 path.
MODEL_LAYERS = (
    (
        (1, 1, 0, 0, 0, 0),
        (0, 0, 1, 1, 0, 0),
        (0, 0, 0, 0, 1, 1),
        (1, 0, 1, 0, 1, 0),
    ),
    (
        (1, 1, 1, 0),
        (0, 1, 0, 1),
    ),
)
MODEL_QUANTIZATION = ((1, 1), (1, 2))
FEATURE_SCALES = {
    "hookload": Decimal("100"),
    "weight_on_bit": Decimal("25"),
    "rotary_rpm": Decimal("25"),
    "standpipe_pressure": Decimal("10"),
    "torque": Decimal("25"),
    "rate_of_penetration": Decimal("25"),
}

ALIASES = {
    "timestamp": ("timestamp", "datetime", "time", "datetimeutc", "timestamputc", "date"),
    "hookload": ("hookload", "hookloadkn", "hkld", "hkldkn", "hookloadvalue"),
    "weight_on_bit": ("weightonbit", "weightonbitkn", "wob", "wobkn"),
    "rotary_rpm": ("rotaryrpm", "rpm", "rotaryspeed", "rotorrpm"),
    "standpipe_pressure": ("standpipepressure", "standpipepressurempa", "spp", "sppa", "standpipepress"),
    "torque": ("torque", "torqueknm", "torq", "surfacetorque"),
    "rate_of_penetration": ("rateofpenetration", "rateofpenetrationmh", "rop", "ropmh", "penetrationrate"),
    "grid_price_usd_per_mwh": ("gridpriceusdpermwh", "priceusdpermwh", "lmp", "settlementpointprice"),
    "grid_load_mw": ("gridloadmw", "loadmw", "systemloadmw"),
    "site_power_demand_kw": ("sitepowerdemandkw", "demandkw", "loadkw", "sitepowerkw"),
    "site_power_available_kw": ("sitepoweravailablekw", "availablekw", "availablepowerkw"),
    "backup_power_available_kw": ("backuppoweravailablekw", "backupavailablekw", "backupkw"),
    "grid_available": ("gridavailable", "gridsupplyavailable", "gridup"),
    "packet_sequence": ("packetsequence", "sequencenumber", "sequence", "packetseq", "seqno"),
}

ALIAS_LOOKUP = {
    re.sub(r"[^a-z0-9]", "", alias.lower()): channel
    for channel, names in ALIASES.items()
    for alias in names
}


def _canonical_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def _parse_numeric(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return text


def _parse_grid_bool(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    token = str(value).strip().lower()
    if token in {"true", "yes", "1", "available", "online"}:
        return True
    if token in {"false", "no", "0", "unavailable", "offline"}:
        return False
    return value


def _normalise_timestamp(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    # WITSML/CSV exports sometimes omit a zone. Treat naive export timestamps
    # as UTC for deterministic ordering; never infer a local machine timezone.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat()


def _record_from_mapping(row: Mapping[str, Any]) -> dict[str, Any]:
    selected: dict[str, Any] = {}
    for key, value in row.items():
        channel = ALIAS_LOOKUP.get(_canonical_key(key))
        if channel is not None and (channel not in selected or selected[channel] in (None, "")):
            selected[channel] = value
    result: dict[str, Any] = {
        "timestamp": _normalise_timestamp(selected.get("timestamp")),
    }
    for channel in CHANNELS:
        result[channel] = _parse_numeric(selected.get(channel))
    for channel in ENERGY_CHANNELS:
        value = selected.get(channel)
        result[channel] = _parse_grid_bool(value) if channel == "grid_available" else _parse_numeric(value)
    for channel in PACKET_CHANNELS:
        result[channel] = _parse_numeric(selected.get(channel))
    return result


def _split_mnemonics(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value]
    if isinstance(value, str):
        return [part.strip() for part in value.split(",")]
    raise ValueError("WITSML logData mnemonicList must be a list or comma-separated string")


def _witsml_logdata_rows(block: Mapping[str, Any]) -> list[dict[str, Any]]:
    mnemonic_value = block.get("mnemonicList") or block.get("mnemonics")
    data = block.get("data")
    if mnemonic_value is None or not isinstance(data, list):
        raise ValueError("WITSML logData requires mnemonicList and a data array")
    mnemonics = _split_mnemonics(mnemonic_value)
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(data):
        if isinstance(item, str):
            values = next(csv.reader([item]))
        elif isinstance(item, (list, tuple)):
            values = list(item)
        elif isinstance(item, Mapping):
            rows.append(_record_from_mapping(item))
            continue
        else:
            raise ValueError(f"WITSML logData row {index + 1} is not a string, array, or object")
        if len(values) != len(mnemonics):
            raise ValueError(
                f"WITSML logData row {index + 1} has {len(values)} values; "
                f"expected {len(mnemonics)} from mnemonicList"
            )
        rows.append(_record_from_mapping(dict(zip(mnemonics, values))))
    return rows


def _extract_json_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        if not all(isinstance(item, Mapping) for item in payload):
            raise ValueError("JSON sample arrays must contain objects")
        return [_record_from_mapping(item) for item in payload]

    if not isinstance(payload, Mapping):
        raise ValueError("JSON input must be an object or an array of objects")

    if "logData" in payload:
        blocks = payload["logData"]
        if isinstance(blocks, Mapping):
            blocks = [blocks]
        if not isinstance(blocks, list):
            raise ValueError("WITSML logData must be an object or array")
        result: list[dict[str, Any]] = []
        for block in blocks:
            if not isinstance(block, Mapping):
                raise ValueError("WITSML logData block must be an object")
            result.extend(_witsml_logdata_rows(block))
        return result

    for key in ("samples", "records", "rows", "data"):
        candidate = payload.get(key)
        if isinstance(candidate, list):
            return _extract_json_rows(candidate)
        if isinstance(candidate, Mapping):
            return _extract_json_rows(candidate)
    for key in ("log", "wellLog", "well_log"):
        candidate = payload.get(key)
        if isinstance(candidate, Mapping):
            return _extract_json_rows(candidate)

    # A single normalized telemetry row is also accepted.
    if any(_canonical_key(key) in ALIAS_LOOKUP for key in payload):
        return [_record_from_mapping(payload)]
    raise ValueError("Could not locate row-oriented telemetry records in JSON input")


def load_telemetry_with_metadata(path: str | Path) -> tuple[bytes, list[dict[str, Any]], dict[str, Any]]:
    source = Path(path)
    raw = source.read_bytes()
    suffix = source.suffix.lower()
    metadata: dict[str, Any] = {"format": suffix.lstrip(".").upper()}
    if suffix == ".csv":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("CSV input must be UTF-8") from exc
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("CSV input must include a header row")
        rows = [_record_from_mapping(row) for row in reader]
    elif suffix == ".json":
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid UTF-8 JSON input: {exc}") from exc
        rows = _extract_json_rows(payload)
    elif suffix == ".las":
        from orcus.energy_las import parse_las_bytes
        rows, metadata = parse_las_bytes(raw)
    else:
        raise ValueError("Input extension must be .csv, .json, or .las")

    if not rows:
        raise ValueError("Telemetry input contains no samples")
    return raw, rows, metadata


def load_telemetry(path: str | Path) -> tuple[bytes, list[dict[str, Any]]]:
    """Backward-compatible two-value loader; use the metadata variant internally."""
    raw, rows, _ = load_telemetry_with_metadata(path)
    return raw, rows


def _quantize_feature(value: Any, scale: Decimal) -> int:
    if value is None or isinstance(value, bool):
        return 0
    try:
        numeric = Decimal(str(value))
        if not numeric.is_finite():
            return 0
        quantized = int((numeric / scale).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, TypeError):
        return 0
    return max(-8, min(7, quantized))


def _percentile_nearest_rank(values: Sequence[int], percentile: int) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil((percentile / 100.0) * len(ordered)))
    return round(ordered[rank - 1] / 1_000_000.0, 6)


def _canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")


def _load_envelopes(path: str | Path | None) -> dict[str, ChannelEnvelope]:
    if path is None:
        # run_benchmark supplies defaults and applies LAS source-unit guards.
        return {}
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("Envelope configuration must be a JSON object")
    result: dict[str, ChannelEnvelope] = {}
    for name, bounds in payload.items():
        channel = ALIAS_LOOKUP.get(_canonical_key(name))
        if channel is None or channel == "timestamp":
            raise ValueError(f"Unknown envelope channel: {name}")
        if not isinstance(bounds, Mapping):
            raise ValueError(f"Envelope for {name} must be an object")
        minimum = bounds.get("minimum", bounds.get("min"))
        maximum = bounds.get("maximum", bounds.get("max"))
        if minimum is None or maximum is None:
            raise ValueError(f"Envelope for {name} requires minimum and maximum")
        result[channel] = ChannelEnvelope(float(minimum), float(maximum))
    return result


def run_benchmark(
    input_path: str | Path,
    *,
    envelopes: Mapping[str, ChannelEnvelope] | None = None,
    anomaly_policies: Mapping[str, ChannelAnomalyPolicy] | None = None,
    energy_policy: EnergyAdvisoryPolicy | None = None,
    packet_policy: PacketContinuityPolicy | None = None,
) -> dict[str, Any]:
    """Replay telemetry; timings are CPU software metrics, never energy metrics."""
    run_start_ns = time.perf_counter_ns()
    raw, rows, source_metadata = load_telemetry_with_metadata(input_path)
    input_sha256 = hashlib.sha256(raw).hexdigest()
    samples = [
        TelemetrySample(
            timestamp=row["timestamp"],
            values={channel: row.get(channel) for channel in CHANNELS + ENERGY_CHANNELS + PACKET_CHANNELS},
        )
        for row in rows
    ]
    explicit_envelopes = {} if envelopes is None else dict(envelopes)
    active_envelopes = dict(DEFAULT_ENVELOPES)
    if source_metadata.get("format") == "LAS":
        # Filter built-in bounds by declared canonical source units. Never
        # compare psi/ft/etc. with kN/MPa merely because channel names match.
        units = source_metadata.get("curve_units", {})
        canonical = {
            "hookload": {"kn"}, "weight_on_bit": {"kn"}, "rotary_rpm": {"rpm"},
            "standpipe_pressure": {"mpa"}, "torque": {"knm", "kn.m"},
            "rate_of_penetration": {"m/h", "mhr", "m/hr"},
        }
        active_envelopes = {
            channel: envelope for channel, envelope in active_envelopes.items()
            if channel in units and re.sub(r"[^a-z0-9]", "", units[channel].lower())
            in {re.sub(r"[^a-z0-9]", "", unit.lower()) for unit in canonical.get(channel, set())}
        }
    # Explicit caller-reviewed envelopes override defaults (and may provide a
    # unit-matched bound where the built-in unit guard omitted one).
    active_envelopes.update(explicit_envelopes)
    allow_missing_timestamps = (
        source_metadata.get("format") == "LAS"
        and not any(row.get("timestamp") for row in rows)
    )
    findings = validate_samples(
        samples,
        active_envelopes,
        required_channels=REQUIRED_CHANNELS,
        anomaly_policies=anomaly_policies,
        energy_policy=energy_policy,
        packet_policy=packet_policy,
        allow_missing_timestamps=allow_missing_timestamps,
    )
    findings_by_row: dict[int, list[dict[str, str]]] = {}
    flag_counts: dict[str, int] = {}
    for finding in findings:
        findings_by_row.setdefault(finding.row, []).append({
            "channel": finding.channel,
            "code": finding.code,
            "detail": finding.detail,
        })
        flag_counts[finding.code] = flag_counts.get(finding.code, 0) + 1

    inference_durations_ns: list[int] = []
    stable_outputs: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=1):
        quantized_inputs = tuple(
            _quantize_feature(row[channel], FEATURE_SCALES[channel])
            for channel in CHANNELS
        )
        inference_start_ns = time.perf_counter_ns()
        model_outputs = run_int4_mlp_outputs(
            MODEL_LAYERS, quantized_inputs, MODEL_QUANTIZATION,
        )
        inference_durations_ns.append(time.perf_counter_ns() - inference_start_ns)
        stable_outputs.append({
            "row": index,
            "timestamp": row["timestamp"],
            "packet_sequence": row.get("packet_sequence"),
            **({"index_value": row.get("index_value")} if source_metadata.get("format") == "LAS" else {}),
            "input_int4": list(quantized_inputs),
            "output_int4": list(model_outputs),
            "flags": findings_by_row.get(index, []),
        })

    run_elapsed_ns = max(1, time.perf_counter_ns() - run_start_ns)
    output_sha256 = hashlib.sha256(_canonical_json_bytes(stable_outputs)).hexdigest()
    anomaly_codes = {
        "OUTSIDE_CONFIGURED_ENVELOPE", "IN_ENVELOPE_JITTER",
        "SENSOR_FREEZE", "RATE_OF_CHANGE_EXCEEDED",
    }
    advisory_codes = {
        "GRID_PRICE_SPIKE", "GRID_LOAD_SPIKE", "COMPUTE_THROTTLE_ADVISORY",
        "POWER_FAILOVER_ADVISORY", "POWER_SUPPLY_AT_RISK",
    }
    continuity_codes = {
        "PACKET_TIME_GAP", "TELEMETRY_INTERVAL_DEVIATION", "PACKET_SEQUENCE_MISSING",
        "PACKET_SEQUENCE_INVALID", "DROPPED_PACKETS", "DUPLICATE_PACKET_SEQUENCE",
        "OUT_OF_ORDER_PACKET_SEQUENCE", "DUPLICATE_TIMESTAMP",
    }
    anomaly_flags = sum(count for code, count in flag_counts.items() if code in anomaly_codes)
    advisory_flags = sum(count for code, count in flag_counts.items() if code in advisory_codes)
    continuity_flags = sum(count for code, count in flag_counts.items() if code in continuity_codes)
    quality_flags = len(findings) - anomaly_flags - advisory_flags - continuity_flags
    ordered_durations = sorted(inference_durations_ns)

    def percentile_ms(percentile: int) -> float:
        if not ordered_durations:
            return 0.0
        rank = max(1, math.ceil(percentile / 100.0 * len(ordered_durations)))
        return round(ordered_durations[rank - 1] / 1_000_000.0, 6)

    total = len(rows)
    return {
        "schema_version": "egs.energy.replay.v3",
        "evidence_class": "OFFLINE_SOFTWARE_BENCHMARK",
        "mode": "READ_ONLY_SHADOW_REPLAY",
        "control_interfaces": [],
        "total_samples_processed": total,
        "anomaly_flags": anomaly_flags,
        "quality_flags": quality_flags,
        "advisory_flags": advisory_flags,
        "continuity_flags": continuity_flags,
        "total_flags": len(findings),
        "flag_counts": dict(sorted(flag_counts.items())),
        "latency_ms": {
            "method": "nearest_rank",
            "p50": percentile_ms(50),
            "p95": percentile_ms(95),
            "p99": percentile_ms(99),
        },
        "throughput_samples_per_second": round(total / (run_elapsed_ns / 1_000_000_000), 6),
        "benchmark_elapsed_ms": round(run_elapsed_ns / 1_000_000.0, 6),
        "input_sha256": input_sha256,
        "output_sha256": output_sha256,
        "source_metadata": source_metadata,
        "model": {
            "implementation": "orcus.quantized_mlp.run_int4_mlp_outputs",
            "workload": "fixed_reference_int4_mlp_not_a_trained_drilling_model",
            "feature_order": list(CHANNELS),
            "feature_scales": {key: str(value) for key, value in FEATURE_SCALES.items()},
        },
        "energy_schema": list(ENERGY_CHANNELS),
        "packet_schema": list(PACKET_CHANNELS),
        "packet_continuity_policy": (
            None if packet_policy is None else {
                "expected_interval_seconds": packet_policy.expected_interval_seconds,
                "interval_tolerance_seconds": packet_policy.interval_tolerance_seconds,
                "max_missing_packets": packet_policy.max_missing_packets,
                "sequence_channel": packet_policy.sequence_channel,
                "require_sequence": packet_policy.require_sequence,
            }
        ),
        "envelopes": {
            key: {"minimum": value.minimum, "maximum": value.maximum}
            for key, value in sorted(active_envelopes.items())
        },
        "flags": [
            {"row": row, **finding}
            for row in sorted(findings_by_row)
            for finding in findings_by_row[row]
        ],
        "hash_contract": (
            "input_sha256 hashes exact input bytes; output_sha256 hashes canonical "
            "row outputs and all findings, excluding timing fields"
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline read-only drilling telemetry replay benchmark",
    )
    parser.add_argument("input", help="Recorded .csv or .json telemetry export")
    parser.add_argument(
        "--envelopes", help="Optional JSON file with reviewed per-channel min/max envelopes",
    )
    parser.add_argument("--receipt", help="Optional path for the JSON receipt")
    args = parser.parse_args(argv)
    try:
        receipt = run_benchmark(args.input, envelopes=_load_envelopes(args.envelopes))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.receipt:
        Path(args.receipt).write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

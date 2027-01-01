"""Offline multi-well fleet benchmark and deterministic provenance receipt.

The runner consumes only a local JSON manifest whose run paths point to local
CSV, JSON, WITSML-style logData JSON, or bounded LAS 2.0/3.0 ASCII files.
Per-sample latency measures the existing signed-INT4 Python reference function
on the host CPU. Timing fields are intentionally excluded from deterministic
SHA-256 provenance because wall-clock measurements vary between executions.

This is offline/read-only software evidence. It is not a live-rig service,
operating recommendation, safety function, or control interface.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

# Running this file directly sets sys.path[0] to benchmarks/, not the repository root.
# Add the root explicitly while preserving ordinary package imports under unittest.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orcus.energy_batch import run_batch
from orcus.energy_benchmark import (
    CHANNELS,
    FEATURE_SCALES,
    MODEL_LAYERS,
    MODEL_QUANTIZATION,
    _quantize_feature,
    load_telemetry_with_metadata,
)
from orcus.quantized_mlp import run_int4_mlp_outputs


ANOMALY_CODES = {
    "OUTSIDE_CONFIGURED_ENVELOPE",
    "IN_ENVELOPE_JITTER",
    "SENSOR_FREEZE",
    "RATE_OF_CHANGE_EXCEEDED",
    "DRILLING_DYSFUNCTION_CANDIDATE",
    "SENSOR_DRIFT_CANDIDATE",
}
CONTINUITY_CODES = {
    "INVALID_TIMESTAMP",
    "OUT_OF_ORDER",
    "DUPLICATE_TIMESTAMP",
    "PACKET_TIME_GAP",
    "TELEMETRY_INTERVAL_DEVIATION",
    "PACKET_SEQUENCE_MISSING",
    "PACKET_SEQUENCE_INVALID",
    "DROPPED_PACKETS",
    "DUPLICATE_PACKET_SEQUENCE",
    "OUT_OF_ORDER_PACKET_SEQUENCE",
}


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _percentile_ms(values_ns: Sequence[int], percentile: int) -> float:
    if not values_ns:
        return 0.0
    ordered = sorted(values_ns)
    rank = max(1, (percentile * len(ordered) + 99) // 100)
    return round(ordered[rank - 1] / 1_000_000.0, 6)


def _latency_summary(values_ns: Sequence[int]) -> dict[str, Any]:
    return {
        "method": "nearest_rank",
        "unit": "ms",
        "sample_count": len(values_ns),
        "p50": _percentile_ms(values_ns, 50),
        "p95": _percentile_ms(values_ns, 95),
        "p99": _percentile_ms(values_ns, 99),
    }


def _partition_counts(flag_counts: Mapping[str, int]) -> dict[str, dict[str, int]]:
    anomaly: dict[str, int] = {}
    continuity: dict[str, int] = {}
    quality: dict[str, int] = {}
    for code, count in sorted(flag_counts.items()):
        if code in ANOMALY_CODES:
            anomaly[code] = int(count)
        elif code in CONTINUITY_CODES:
            continuity[code] = int(count)
        else:
            quality[code] = int(count)
    return {
        "anomaly_counts": anomaly,
        "continuity_counts": continuity,
        "quality_counts": quality,
    }


def _source_format(source: Path, metadata: Mapping[str, Any]) -> str:
    suffix = source.suffix.lower()
    if suffix == ".csv":
        return "CSV"
    if suffix == ".las":
        version = str(metadata.get("version", "unknown"))
        return f"LAS_{version}"
    if suffix == ".json":
        try:
            payload = json.loads(source.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"could not inspect JSON source format {source}: {exc}") from exc
        if isinstance(payload, Mapping) and "logData" in payload:
            return "WITSML_LOGDATA"
        return "JSON"
    raise ValueError(f"unsupported fleet benchmark source extension: {suffix or '(none)'}")


def _resolve_source(manifest_file: Path, raw_path: str) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate.resolve()
    return (manifest_file.parent / candidate).resolve()


def _measure_reference_latency(rows: Sequence[Mapping[str, Any]]) -> list[int]:
    """Measure only the existing host-Python INT4 reference call per row."""
    durations: list[int] = []
    for row in rows:
        quantized = tuple(
            _quantize_feature(row.get(channel), FEATURE_SCALES[channel])
            for channel in CHANNELS
        )
        started = time.perf_counter_ns()
        run_int4_mlp_outputs(MODEL_LAYERS, quantized, MODEL_QUANTIZATION)
        durations.append(max(1, time.perf_counter_ns() - started))
    return durations


def run_fleet_benchmark(manifest_path: str | Path) -> dict[str, Any]:
    """Execute a local multi-well/multi-run replay and emit a provenance receipt.

    The batch runner validates manifest structure, unique well/run pairs,
    local-only paths, input existence, and each supported file parser. This
    wrapper adds exact per-sample host CPU latency measurements and stable
    anomaly/continuity summaries at run, well, and fleet levels.
    """
    manifest_file = Path(manifest_path).resolve()
    raw_manifest = manifest_file.read_bytes()
    try:
        manifest = json.loads(raw_manifest.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid UTF-8 JSON fleet manifest: {exc}") from exc
    if not isinstance(manifest, Mapping):
        raise ValueError("fleet manifest root must be a JSON object")

    batch_receipt = run_batch(manifest_file)
    runs_payload = manifest.get("runs")
    if not isinstance(runs_payload, list) or not runs_payload:
        raise ValueError("fleet manifest requires a non-empty runs array")

    batch_by_key = {
        (item["well_id"], item["run_id"]): item
        for item in batch_receipt["runs"]
    }
    run_summaries: list[dict[str, Any]] = []
    well_counts: dict[str, Counter[str]] = defaultdict(Counter)
    well_samples: Counter[str] = Counter()
    well_runs: Counter[str] = Counter()
    well_latencies: dict[str, list[int]] = defaultdict(list)
    fleet_counts: Counter[str] = Counter()
    fleet_latencies: list[int] = []
    fleet_samples = 0

    prepared = []
    for item in runs_payload:
        if not isinstance(item, Mapping):
            raise ValueError("each fleet run must be an object")
        prepared.append((
            str(item.get("well_id", "")).strip(),
            str(item.get("run_id", "")).strip(),
            str(item.get("path", "")).strip(),
        ))
    prepared.sort(key=lambda item: (item[0], item[1]))

    provenance_runs: list[dict[str, Any]] = []
    for well_id, run_id, raw_path in prepared:
        base = batch_by_key.get((well_id, run_id))
        if base is None:
            raise ValueError(f"validated batch receipt missing run {well_id}/{run_id}")
        source = _resolve_source(manifest_file, raw_path)
        _, rows, metadata = load_telemetry_with_metadata(source)
        source_format = _source_format(source, metadata)
        durations = _measure_reference_latency(rows)
        partitions = _partition_counts(base["flag_counts"])
        sample_count = int(base["sample_count"])

        summary = {
            "well_id": well_id,
            "run_id": run_id,
            "source_format": source_format,
            "timestamp_basis": metadata.get("timestamp_basis", "wall_clock_or_source_defined"),
            "sample_count": sample_count,
            **partitions,
            "source_sha256": base["source_sha256"],
            "run_receipt_sha256": base["receipt_sha256"],
            "host_cpu_latency_ms": _latency_summary(durations),
        }
        run_summaries.append(summary)

        well_runs[well_id] += 1
        well_samples[well_id] += sample_count
        well_latencies[well_id].extend(durations)
        fleet_samples += sample_count
        fleet_latencies.extend(durations)

        for partition in ("anomaly_counts", "continuity_counts", "quality_counts"):
            well_counts[well_id].update(partitions[partition])
            fleet_counts.update(partitions[partition])

        provenance_runs.append({
            "well_id": well_id,
            "run_id": run_id,
            "source_format": source_format,
            "timestamp_basis": summary["timestamp_basis"],
            "sample_count": sample_count,
            "source_sha256": base["source_sha256"],
            "run_receipt_sha256": base["receipt_sha256"],
            **partitions,
        })

    well_summaries: list[dict[str, Any]] = []
    for well_id in sorted(well_runs):
        parts = _partition_counts(well_counts[well_id])
        well_summaries.append({
            "well_id": well_id,
            "run_count": well_runs[well_id],
            "sample_count": well_samples[well_id],
            **parts,
            "host_cpu_latency_ms": _latency_summary(well_latencies[well_id]),
        })

    fleet_parts = _partition_counts(fleet_counts)
    fleet_summary = {
        "well_count": len(well_runs),
        "run_count": len(run_summaries),
        "sample_count": fleet_samples,
        **fleet_parts,
    }

    provenance_manifest = {
        "schema_version": "egs.energy.fleet-provenance.v1",
        "evidence_class": "OFFLINE_SOFTWARE_FLEET_BENCHMARK",
        "mode": "READ_ONLY_SHADOW_REPLAY",
        "control_interfaces": [],
        "batch_manifest_sha256": hashlib.sha256(raw_manifest).hexdigest(),
        "batch_receipt_sha256": batch_receipt["receipt_sha256"],
        "fleet_summary": fleet_summary,
        "wells": [
            {
                "well_id": item["well_id"],
                "run_count": item["run_count"],
                "sample_count": item["sample_count"],
                "anomaly_counts": item["anomaly_counts"],
                "continuity_counts": item["continuity_counts"],
                "quality_counts": item["quality_counts"],
            }
            for item in well_summaries
        ],
        "runs": provenance_runs,
        "limitations": [
            "local CSV, JSON, WITSML-style logData JSON, and bounded LAS 2.0/3.0 ASCII log replay only",
            "no network WITSML store, live rig, PLC, DCS, SCADA, fieldbus, actuator, or equipment-control interface",
            "host CPU latency measures the Python signed-INT4 reference call, not an edge device or FPGA",
            "timing values are excluded from deterministic provenance hashes",
            "LAS depth/index values are not converted into wall-clock timestamps",
            "unit conversion is not inferred; source units must be reviewed",
            "all anomaly and rule outputs are review candidates, not diagnoses or recommendations",
            "synthetic or recorded-file replay is not live field validation",
        ],
    }
    provenance_sha256 = _digest(provenance_manifest)

    return {
        "schema_version": "egs.energy.fleet-benchmark.v1",
        "evidence_class": "OFFLINE_SOFTWARE_FLEET_BENCHMARK",
        "mode": "READ_ONLY_SHADOW_REPLAY",
        "control_interfaces": [],
        "provenance_manifest": provenance_manifest,
        "provenance_manifest_sha256": provenance_sha256,
        "receipt_sha256": provenance_sha256,
        "wells": well_summaries,
        "runs": run_summaries,
        "fleet": {
            **fleet_summary,
            "host_cpu_latency_ms": _latency_summary(fleet_latencies),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline multi-well fleet replay benchmark with deterministic SHA-256 provenance",
    )
    parser.add_argument("manifest", help="Local JSON fleet manifest")
    parser.add_argument("--receipt", help="Optional JSON receipt output path")
    args = parser.parse_args(argv)
    try:
        receipt = run_fleet_benchmark(args.manifest)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    if args.receipt:
        target = Path(args.receipt)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

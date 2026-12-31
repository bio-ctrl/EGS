"""Offline multi-well / multi-run Energy Edge batch replay and fleet reporting."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping

from orcus.energy_benchmark import (
    DEFAULT_ENVELOPES, CHANNELS, ENERGY_CHANNELS, PACKET_CHANNELS,
    load_telemetry, run_benchmark,
)
from orcus.energy_shadow import (
    ChannelAnomalyPolicy, ChannelEnvelope, EnergyAdvisoryPolicy, PacketContinuityPolicy,
)
from orcus.energy_rules import evaluate_configured_rules, parse_rule_configuration


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _channel_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.strip().lower())


def _policy_objects(payload: Mapping[str, Any]):
    envelopes = dict(DEFAULT_ENVELOPES)
    envelope_payload = payload.get("envelopes", {})
    if not isinstance(envelope_payload, Mapping):
        raise ValueError("policy.envelopes must be an object")
    known = { _channel_key(name): name for name in CHANNELS + ENERGY_CHANNELS + PACKET_CHANNELS }
    for channel, bounds in envelope_payload.items():
        canonical = known.get(_channel_key(str(channel)))
        if canonical is None or canonical in {"packet_sequence"}:
            raise ValueError(f"unsupported envelope channel: {channel}")
        if not isinstance(bounds, Mapping):
            raise ValueError(f"envelope for {channel} must be an object")
        minimum = bounds.get("minimum", bounds.get("min"))
        maximum = bounds.get("maximum", bounds.get("max"))
        if minimum is None or maximum is None:
            raise ValueError(f"envelope for {channel} requires minimum and maximum")
        envelopes[canonical] = ChannelEnvelope(float(minimum), float(maximum))

    anomaly_payload = payload.get("anomaly_policies", {})
    if not isinstance(anomaly_payload, Mapping):
        raise ValueError("policy.anomaly_policies must be an object")
    anomaly = {}
    for channel, options in anomaly_payload.items():
        canonical = known.get(_channel_key(str(channel)))
        if canonical is None or not isinstance(options, Mapping):
            raise ValueError(f"invalid anomaly policy for {channel}")
        anomaly[canonical] = ChannelAnomalyPolicy(**dict(options))

    energy_payload = payload.get("energy_advisory_policy")
    if energy_payload is not None and not isinstance(energy_payload, Mapping):
        raise ValueError("policy.energy_advisory_policy must be an object")
    energy = EnergyAdvisoryPolicy(**dict(energy_payload)) if energy_payload is not None else None

    packet_payload = payload.get("packet_continuity_policy")
    if packet_payload is not None and not isinstance(packet_payload, Mapping):
        raise ValueError("policy.packet_continuity_policy must be an object")
    packet = PacketContinuityPolicy(**dict(packet_payload)) if packet_payload is not None else None

    dysfunction, drift = parse_rule_configuration(payload)
    return envelopes, anomaly, energy, packet, dysfunction, drift


def _stable_benchmark_receipt(receipt: Mapping[str, Any]) -> dict[str, Any]:
    excluded = {"latency_ms", "throughput_samples_per_second", "benchmark_elapsed_ms"}
    return {key: value for key, value in receipt.items() if key not in excluded}


def run_batch(manifest_path: str | Path) -> dict[str, Any]:
    """Replay the manifest's local files and produce deterministic fleet receipts."""
    manifest_file = Path(manifest_path)
    raw_manifest = manifest_file.read_bytes()
    try:
        manifest = json.loads(raw_manifest.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid UTF-8 JSON batch manifest: {exc}") from exc
    if not isinstance(manifest, Mapping):
        raise ValueError("batch manifest root must be a JSON object")
    version = manifest.get("schema_version", "egs.energy.batch.v1")
    if version != "egs.energy.batch.v1":
        raise ValueError(f"unsupported batch schema_version: {version}")
    runs_payload = manifest.get("runs")
    if not isinstance(runs_payload, list) or not runs_payload:
        raise ValueError("batch manifest requires a non-empty runs array")
    policy_payload = manifest.get("policy", {})
    if not isinstance(policy_payload, Mapping):
        raise ValueError("batch policy must be an object")
    envelopes, anomaly, energy, packet, dysfunction, drift = _policy_objects(policy_payload)

    prepared = []
    seen = set()
    for item in runs_payload:
        if not isinstance(item, Mapping):
            raise ValueError("each batch run must be an object")
        well_id = str(item.get("well_id", "")).strip()
        run_id = str(item.get("run_id", "")).strip()
        raw_path = str(item.get("path", "")).strip()
        if not well_id or not run_id or not raw_path:
            raise ValueError("every run requires well_id, run_id, and path")
        if "://" in raw_path:
            raise ValueError("batch inputs must be local paths; network URLs are not supported")
        key = (well_id, run_id)
        if key in seen:
            raise ValueError(f"duplicate well_id/run_id pair: {well_id}/{run_id}")
        seen.add(key)
        supplied = Path(raw_path)
        source = supplied if supplied.is_absolute() else manifest_file.parent / supplied
        source = source.resolve()
        if not source.is_file():
            raise ValueError(f"batch input file does not exist: {raw_path}")
        prepared.append((well_id, run_id, source))
    prepared.sort(key=lambda item: (item[0], item[1]))

    run_reports: list[dict[str, Any]] = []
    stable_runs: list[dict[str, Any]] = []
    fleet_counts: Counter[str] = Counter()
    well_counts: dict[str, Counter[str]] = defaultdict(Counter)
    well_runs: Counter[str] = Counter()
    well_samples: Counter[str] = Counter()
    fleet_samples = 0
    dysfunction_total = 0
    drift_total = 0

    for well_id, run_id, source in prepared:
        benchmark = run_benchmark(
            source, envelopes=envelopes, anomaly_policies=anomaly,
            energy_policy=energy, packet_policy=packet,
        )
        _, rows = load_telemetry(source)
        rules = evaluate_configured_rules(rows, dysfunction, drift)
        dysfunction_findings = rules["dysfunction_findings"]
        drift_findings = rules["sensor_drift_findings"]
        base_counts = benchmark["flag_counts"]
        run_counts = Counter(base_counts)
        run_counts.update(item["code"] for item in dysfunction_findings + drift_findings)
        for code, count in run_counts.items():
            fleet_counts[code] += count
            well_counts[well_id][code] += count
        samples = benchmark["total_samples_processed"]
        fleet_samples += samples
        well_samples[well_id] += samples
        well_runs[well_id] += 1
        dysfunction_total += len(dysfunction_findings)
        drift_total += len(drift_findings)

        stable_benchmark = _stable_benchmark_receipt(benchmark)
        rule_payload = {
            "dysfunction_findings": dysfunction_findings,
            "sensor_drift_findings": drift_findings,
            "rule_status": rules["rule_status"],
        }
        stable_run = {
            "well_id": well_id,
            "run_id": run_id,
            "source_sha256": benchmark["input_sha256"],
            "sample_count": samples,
            "flag_counts": dict(sorted(run_counts.items())),
            "benchmark_receipt": stable_benchmark,
            "rule_receipt": rule_payload,
        }
        run_sha256 = _digest(stable_run)
        stable_runs.append({**stable_run, "receipt_sha256": run_sha256})
        run_reports.append({**stable_run, "receipt_sha256": run_sha256})

    wells = []
    for well_id in sorted(well_runs):
        wells.append({
            "well_id": well_id,
            "run_count": well_runs[well_id],
            "sample_count": well_samples[well_id],
            "flag_counts": dict(sorted(well_counts[well_id].items())),
            "dysfunction_candidate_count": sum(
                count for code, count in well_counts[well_id].items()
                if code == "DRILLING_DYSFUNCTION_CANDIDATE"
            ),
            "sensor_drift_candidate_count": sum(
                count for code, count in well_counts[well_id].items()
                if code == "SENSOR_DRIFT_CANDIDATE"
            ),
        })

    stable_payload = {
        "schema_version": "egs.energy.fleet-replay.v1",
        "evidence_class": "OFFLINE_SOFTWARE_BATCH_REPLAY",
        "mode": "READ_ONLY_SHADOW_REPLAY",
        "control_interfaces": [],
        "fleet": {
            "well_count": len(wells),
            "run_count": len(run_reports),
            "sample_count": fleet_samples,
            "flag_counts": dict(sorted(fleet_counts.items())),
            "dysfunction_candidate_count": dysfunction_total,
            "sensor_drift_candidate_count": drift_total,
        },
        "wells": wells,
        "runs": stable_runs,
        "batch_manifest_sha256": hashlib.sha256(raw_manifest).hexdigest(),
        "limitations": [
            "local CSV, JSON, WITSML-style logData, and bounded LAS 2.0/3.0 ASCII log replay only",
            "no network, WITSML store, rig, PLC, fieldbus, actuator, or equipment-control interface",
            "all drilling-pattern and sensor-drift findings are review candidates, not diagnoses or recommendations",
            "sensor drift requires valid wall-clock timestamps; index-only LAS data is skipped",
            "no automatic unit conversion; unit metadata must be reviewed before interpreting thresholds",
            "synthetic or recorded-file software replay is not live field validation",
        ],
    }
    return {**stable_payload, "receipt_sha256": _digest(stable_payload)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline multi-well/multi-run Energy Edge batch replay and fleet report",
    )
    parser.add_argument("manifest", help="Local JSON batch manifest")
    parser.add_argument("--receipt", help="Optional output path for deterministic JSON receipt")
    args = parser.parse_args(argv)
    try:
        receipt = run_batch(args.manifest)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    rendered = json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.receipt:
        target = Path(args.receipt)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Zero-dependency CLI for offline, read-only Energy Edge audit reports."""
from __future__ import annotations
import argparse, hashlib, json, sys
from pathlib import Path
from typing import Any, Mapping, Sequence
from orcus.energy_benchmark import DEFAULT_ENVELOPES, run_benchmark
from orcus.energy_shadow import ChannelAnomalyPolicy, ChannelEnvelope, EnergyAdvisoryPolicy, PacketContinuityPolicy

def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")

def _load_config(path: str | Path | None):
    if path is None:
        return dict(DEFAULT_ENVELOPES), {}, None, None
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("configuration root must be a JSON object")
    envelope_payload = payload.get("envelopes", {})
    anomaly_payload = payload.get("anomaly_policies", {})
    energy_payload = payload.get("energy_advisory_policy")
    packet_payload = payload.get("packet_continuity_policy")
    if not all(isinstance(item, Mapping) for item in (envelope_payload, anomaly_payload)):
        raise ValueError("envelopes and anomaly_policies must be JSON objects")
    envelopes = dict(DEFAULT_ENVELOPES)
    for channel, bounds in envelope_payload.items():
        if not isinstance(bounds, Mapping):
            raise ValueError(f"envelope for {channel} must be an object")
        minimum = bounds.get("minimum", bounds.get("min"))
        maximum = bounds.get("maximum", bounds.get("max"))
        if minimum is None or maximum is None:
            raise ValueError(f"envelope for {channel} requires minimum and maximum")
        envelopes[str(channel)] = ChannelEnvelope(float(minimum), float(maximum))
    anomaly_policies = {
        str(channel): ChannelAnomalyPolicy(**dict(options))
        for channel, options in anomaly_payload.items() if isinstance(options, Mapping)
    }
    if len(anomaly_policies) != len(anomaly_payload):
        raise ValueError("each anomaly policy must be a JSON object")
    if energy_payload is not None and not isinstance(energy_payload, Mapping):
        raise ValueError("energy_advisory_policy must be a JSON object")
    energy_policy = EnergyAdvisoryPolicy(**dict(energy_payload)) if energy_payload is not None else None
    if packet_payload is not None and not isinstance(packet_payload, Mapping):
        raise ValueError("packet_continuity_policy must be a JSON object")
    packet_policy = PacketContinuityPolicy(**dict(packet_payload)) if packet_payload is not None else None
    return envelopes, anomaly_policies, energy_policy, packet_policy

def render_markdown(receipt: Mapping[str, Any], receipt_sha256: str) -> str:
    lines = [
        "# Energy Edge Intelligence — Offline Audit Report", "",
        f"- Evidence class: {receipt['evidence_class']}",
        f"- Mode: {receipt['mode']}",
        f"- Samples: **{receipt['total_samples_processed']:,}**",
        f"- Anomaly flags: **{receipt['anomaly_flags']:,}**",
        f"- Quality flags: **{receipt['quality_flags']:,}**",
        f"- Advisory flags: **{receipt['advisory_flags']:,}**",
        f"- Packet-continuity flags: **{receipt['continuity_flags']:,}**",
        f"- Throughput: **{receipt['throughput_samples_per_second']:,.3f} samples/s**",
        f"- MLP latency p50 / p95 / p99: **{receipt['latency_ms']['p50']:.6f} / {receipt['latency_ms']['p95']:.6f} / {receipt['latency_ms']['p99']:.6f} ms**",
        "", "## Advisory and anomaly counts", "", "| Code | Count |", "|---|---:|",
    ]
    counts = receipt.get("flag_counts", {})
    if counts:
        lines.extend(f"| {code} | {count} |" for code, count in sorted(counts.items()))
    else:
        lines.append("| None | 0 |")
    lines.extend([
        "", "## Evidence boundaries", "",
        "This report is an offline software replay of recorded or synthetic telemetry. Threshold findings are read-only advisories, not dispatch, protection, safety, or equipment-control decisions. No PLC, fieldbus, actuator, rig-control, or grid-control write path is present.",
        "", "## Integrity", "",
        f"- Canonical receipt SHA-256: {receipt_sha256}",
        f"- Input SHA-256: {receipt['input_sha256']}",
        f"- Stable output SHA-256: {receipt['output_sha256']}", "",
    ])
    return "\n".join(lines)

def build_reports(input_path: str | Path, *, config_path: str | Path | None = None):
    envelopes, anomaly_policies, energy_policy, packet_policy = _load_config(config_path)
    receipt = run_benchmark(input_path, envelopes=envelopes,
                            anomaly_policies=anomaly_policies, energy_policy=energy_policy,
                            packet_policy=packet_policy)
    stable_receipt = {key: value for key, value in receipt.items()
                      if key not in {"latency_ms", "throughput_samples_per_second", "benchmark_elapsed_ms"}}
    receipt_sha256 = hashlib.sha256(_canonical_bytes(stable_receipt)).hexdigest()
    receipt_document = dict(receipt)
    receipt_document["receipt_sha256"] = receipt_sha256
    markdown = render_markdown(receipt_document, receipt_sha256)
    json_text = json.dumps(receipt_document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    integrity = {
        "schema_version": "egs.energy.integrity.v1",
        "receipt_sha256": receipt_sha256,
        "json_sha256": hashlib.sha256(json_text.encode("utf-8")).hexdigest(),
        "markdown_sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
    }
    return receipt_document, markdown, integrity

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline, read-only Energy Edge telemetry audit and INT4 replay")
    parser.add_argument("input", help="Recorded CSV or JSON / WITSML-style logData export")
    parser.add_argument("--config", help="Optional JSON envelopes and anomaly/advisory policy")
    parser.add_argument("--json-output", default="artifacts/energy-audit.json")
    parser.add_argument("--markdown-output", default="artifacts/energy-audit.md")
    parser.add_argument("--integrity-output", default="artifacts/energy-audit.integrity.json")
    args = parser.parse_args(argv)
    try:
        receipt, markdown, integrity = build_reports(args.input, config_path=args.config)
        json_text = json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        outputs = {
            Path(args.json_output): json_text,
            Path(args.markdown_output): markdown,
            Path(args.integrity_output): json.dumps(integrity, indent=2, sort_keys=True) + "\n",
        }
        if len(outputs) != 3:
            raise ValueError("JSON, Markdown, and integrity outputs must use distinct paths")
        for path, content in outputs.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"samples={receipt['total_samples_processed']} anomalies={receipt['anomaly_flags']} advisories={receipt['advisory_flags']}")
    print(f"receipt_sha256={receipt['receipt_sha256']}")
    print(f"json={Path(args.json_output)}")
    print(f"markdown={Path(args.markdown_output)}")
    print(f"integrity={Path(args.integrity_output)}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

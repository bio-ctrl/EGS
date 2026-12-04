# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Evidence-gated ORCUS v2 cloud-FPGA benchmark report generator.

The harness never infers measured throughput from cycles or synthesis clocks.
Only runtime-class records with measured elapsed_ns can produce tokens/sec.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

EVIDENCE_CLASSES = {"simulation", "synthesis", "implementation", "runtime"}
SPILL_CLASSES = {"measured", "modeled", "not_applicable"}


def _sha256_hex(value: Any, field: str, length: int) -> str:
    if not isinstance(value, str) or len(value) != length:
        raise ValueError(f"{field} must be a {length}-character hexadecimal string")
    try:
        int(value, 16)
    except ValueError as exc:
        raise ValueError(f"{field} must be hexadecimal") from exc
    return value.lower()


def validate_record(record: dict[str, Any]) -> dict[str, Any]:
    required = (
        "version", "platform", "evidence_class", "source_sha",
        "workload_id", "workload_sha256", "precision", "sequence_length",
        "batch_size", "tokens_completed", "cycles", "kv_spill_bytes",
        "kv_spill_class",
    )
    missing = [key for key in required if key not in record]
    if missing:
        raise ValueError(f"missing required fields: {', '.join(missing)}")
    result = dict(record)
    result["source_sha"] = _sha256_hex(result["source_sha"], "source_sha", 40)
    result["workload_sha256"] = _sha256_hex(result["workload_sha256"], "workload_sha256", 64)
    if result["evidence_class"] not in EVIDENCE_CLASSES:
        raise ValueError("unsupported evidence_class")
    if result["kv_spill_class"] not in SPILL_CLASSES:
        raise ValueError("unsupported kv_spill_class")
    for key in ("sequence_length", "batch_size", "tokens_completed", "cycles", "kv_spill_bytes"):
        if type(result[key]) is not int or result[key] < 0:
            raise ValueError(f"{key} must be a nonnegative integer")
    if result["batch_size"] < 1:
        raise ValueError("batch_size must be positive")
    elapsed = result.get("elapsed_ns")
    if result["evidence_class"] == "runtime":
        if type(elapsed) is not int or elapsed <= 0:
            raise ValueError("runtime records require positive measured elapsed_ns")
        if result["tokens_completed"] <= 0:
            raise ValueError("runtime records require positive tokens_completed")
        result["latency_ms"] = elapsed / 1_000_000
        result["tokens_per_sec"] = result["tokens_completed"] * 1_000_000_000 / elapsed
    else:
        if elapsed is not None:
            raise ValueError("non-runtime records must not supply elapsed_ns")
        result["latency_ms"] = None
        result["tokens_per_sec"] = None
    return result


def build_report(records: list[dict[str, Any]], input_sha256: str = "not-provided") -> str:
    checked = [validate_record(row) for row in records]
    lines = [
        "# ORCUS Cloud-FPGA Benchmark Results",
        "",
        "**Evidence policy:** runtime throughput and latency are reported only from runtime-class elapsed-time receipts. Simulation cycles and synthesis/implementation timing are never converted into measured tokens/sec.",
        "",
        f"- Input manifest SHA-256: `{input_sha256}`",
        f"- Records: {len(checked)}",
        "",
        "| Version | Platform | Evidence | Workload | Seq | Batch | Cycles | Latency (ms) | Tokens/sec | KV spill (B) | Spill class |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in checked:
        latency = "—" if row["latency_ms"] is None else f'{row["latency_ms"]:.6f}'
        tps = "—" if row["tokens_per_sec"] is None else f'{row["tokens_per_sec"]:.3f}'
        lines.append(
            f'| {row["version"]} | {row["platform"]} | {row["evidence_class"]} | '
            f'{row["workload_id"]} | {row["sequence_length"]} | {row["batch_size"]} | '
            f'{row["cycles"]} | {latency} | {tps} | {row["kv_spill_bytes"]} | {row["kv_spill_class"]} |'
        )
    lines.extend(["", "## Matched runtime comparisons", ""])
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for row in checked:
        key = (row["workload_id"], row["workload_sha256"], row["precision"],
               row["sequence_length"], row["batch_size"])
        groups.setdefault(key, []).append(row)
    matched = 0
    for key, group in sorted(groups.items(), key=lambda item: str(item[0])):
        runtimes = [r for r in group if r["evidence_class"] == "runtime"]
        if len(runtimes) < 2:
            continue
        for i, left in enumerate(runtimes):
            for right in runtimes[i + 1:]:
                if left["version"] == right["version"]:
                    continue
                matched += 1
                ratio = right["tokens_per_sec"] / left["tokens_per_sec"]
                latency_ratio = left["latency_ms"] / right["latency_ms"]
                lines.append(
                    f'- {left["version"]} → {right["version"]}, {key[0]} seq={key[3]} batch={key[4]}: '
                    f'throughput ratio {ratio:.4f}×; latency ratio {latency_ratio:.4f}× '
                    f'(matched runtime evidence only).'
                )
    if not matched:
        lines.append("No matched v1/v2 runtime pairs are available; no speedup or latency ratio is calculated.")
    lines.extend([
        "",
        "## Integrity",
        "",
        "Each source commit and workload SHA-256 is recorded in the input JSON manifest. Preserve raw runtime logs, tool reports, AFI identifiers and the input manifest alongside this generated report.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="JSON file containing a list of benchmark records")
    parser.add_argument("--output", required=True, type=Path, help="Markdown report output path")
    args = parser.parse_args()
    raw = args.input.read_bytes()
    input_hash = hashlib.sha256(raw).hexdigest()
    records = json.loads(raw)
    if not isinstance(records, list):
        raise ValueError("input JSON must be a list of benchmark records")
    report = build_report(records, input_hash)
    args.output.write_text(report, encoding="utf-8")
    report_hash = hashlib.sha256(report.encode("utf-8")).hexdigest()
    manifest = {
        "input_path": args.input.name,
        "input_sha256": input_hash,
        "report_path": args.output.name,
        "report_sha256": report_hash,
        "record_count": len(records),
    }
    args.output.with_suffix(args.output.suffix + ".manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()

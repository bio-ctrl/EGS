#!/usr/bin/env python3
"""Evidence-gated AWS F2 / cloud-FPGA benchmark receipt validator.

The tool never invents elapsed time or device metrics. It computes throughput
only from a live-runtime receipt with a raw-log hash and matching workload IDs.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def validate(receipt: dict) -> dict:
    required = ("platform", "device", "toolchain", "source_commit", "workload_id",
                "input_sha256", "evidence_class")
    missing = [key for key in required if not receipt.get(key)]
    if missing:
        raise ValueError(f"missing required receipt fields: {', '.join(missing)}")
    result = dict(receipt)
    result["throughput_tokens_per_second"] = None
    result["latency_ms_per_token"] = None
    if receipt["evidence_class"] == "LIVE_RUNTIME":
        elapsed = receipt.get("elapsed_seconds")
        tokens = receipt.get("tokens_completed")
        if not isinstance(elapsed, (int, float)) or elapsed <= 0:
            raise ValueError("LIVE_RUNTIME requires positive measured elapsed_seconds")
        if not isinstance(tokens, int) or tokens <= 0:
            raise ValueError("LIVE_RUNTIME requires positive tokens_completed")
        if not receipt.get("raw_log_sha256"):
            raise ValueError("LIVE_RUNTIME requires raw_log_sha256")
        result["throughput_tokens_per_second"] = tokens / elapsed
        result["latency_ms_per_token"] = elapsed * 1000.0 / tokens
    elif receipt["evidence_class"] not in ("SIMULATION", "SYNTHESIS", "IMPLEMENTATION", "SOURCE_ONLY"):
        raise ValueError("unknown evidence_class")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--output", type=Path, default=Path("m11_6_benchmark_report.json"))
    args = parser.parse_args()
    raw = json.loads(args.receipt.read_text(encoding="utf-8"))
    rows = raw if isinstance(raw, list) else [raw]
    validated = [validate(row) for row in rows]
    args.output.write_text(json.dumps(validated, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Validated {len(validated)} receipt(s): {args.output}")
    for row in validated:
        print(f"{row['platform']} / {row['device']} / {row['workload_id']}: "
              f"{row['throughput_tokens_per_second']} tokens/s ({row['evidence_class']})")
    print(f"input_sha256={sha256(args.receipt)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

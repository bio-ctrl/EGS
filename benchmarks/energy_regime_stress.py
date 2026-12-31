#!/usr/bin/env python3
"""Run deterministic offline telemetry continuity and regime stress cases."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from orcus.energy_stress import run_regime_suite


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", default="256,4096,16384",
                        help="comma-separated synthetic burst sizes")
    parser.add_argument("--receipt", default="artifacts/energy-regime-stress.json")
    args = parser.parse_args()
    try:
        sizes = tuple(int(value.strip()) for value in args.sizes.split(",") if value.strip())
        receipt = run_regime_suite(sizes)
        rendered = json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        target = Path(args.receipt)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(f"receipt_sha256={receipt['receipt_sha256']}")
    print(f"cases={len(receipt['cases'])} bursts={len(receipt['bursts'])}")
    for item in receipt["cases"] + receipt["bursts"]:
        print(f"{item['name']}: samples={item['samples']} flags={sum(item['flag_counts'].values())} "
              f"throughput={item['throughput_samples_per_second']:.3f}/s "
              f"sha256={item['result_sha256']}")
    print(f"receipt={target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

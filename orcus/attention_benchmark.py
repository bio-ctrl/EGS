"""Deterministic M7 self-attention compile/runtime benchmark and evidence package."""
from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
from pathlib import Path

from orcus.attention_kernel import AttentionBlock, compile_attention_block
from orcus.rtl_runtime import run_attention_package


def benchmark_workload():
    block = AttentionBlock(
        name="ORCUS-M7-d4-seq4",
        q_weights=((1, 0, -1, 2), (0, 1, 2, -1), (2, -1, 0, 1), (-1, 2, 1, 0)),
        k_weights=((1, 1, 0, -1), (-1, 2, 1, 0), (0, -1, 2, 1), (2, 0, -1, 1)),
        v_weights=((1, -1, 1, 0), (0, 2, -1, 1), (-2, 1, 0, 1), (1, 0, 2, -1)),
        projection_shift=1, score_shift=1, causal=False,
    )
    tokens = ((3, -2, 1, 4), (-1, 2, -3, 1), (2, 1, 0, -2), (-2, 3, 2, -1))
    return block, tokens


def _version(binary: str) -> str:
    path = shutil.which(binary)
    if not path:
        return "not-installed"
    result = subprocess.run([path, "-V"], text=True, capture_output=True, check=False)
    return (result.stdout + result.stderr).strip().splitlines()[0]


def run_attention_benchmark(output_dir: str | Path, source_commit: str = "") -> dict:
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    block, tokens = benchmark_workload()
    package = compile_attention_block(block, tokens, source_commit=source_commit)
    (root / "compiled_attention.json").write_text(json.dumps(package, indent=2, sort_keys=True) + "\n")
    runtime = run_attention_package(package, output_dir=root / "rtl-runtime")
    report = {
        "schema": "orcus-m7-attention-benchmark-v1",
        "status": runtime["status"],
        "source_commit": source_commit,
        "workload": {"name": block.name, "sequence_length": len(tokens), "model_width": len(tokens[0]),
                     "causal": block.causal},
        "environment": {"python": platform.python_version(), "iverilog": _version("iverilog"),
                        "vvp": _version("vvp"), "platform": platform.platform()},
        "simulated_cycles": runtime["simulated_cycles"],
        "host_write_transactions": runtime["host_write_transactions"],
        "a_weight_words": runtime["stationary_a_weight_words"],
        "naive_a_weight_words": runtime["naive_a_weight_words"],
        "weight_words_saved": runtime["naive_a_weight_words"] - runtime["stationary_a_weight_words"],
        "host_write_transactions_saved": runtime["host_write_transactions_saved"],
        "naive_host_write_transactions": runtime["naive_host_write_transactions"],
        "exact_numerical_equivalence": runtime["golden_match"],
        "memory_plan": package["memory_plan"],
        "runtime": runtime,
        "limitations": [
            "simulated RTL cycles are not measured FPGA-board or silicon latency",
            "M7 v1.1 hardware profile is bounded to d_model <= 4 and sequence length <= 8",
            "integer softmax is the documented Q0.12 exp recurrence approximation, not floating-point softmax",
            "the baseline reloads every A operand for every sequence use; it is not a separately timed alternate implementation",
        ],
    }
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    (root / "attention_benchmark.json").write_text(payload, encoding="utf-8")
    hashes = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            hashes[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {"schema": "orcus-m7-attention-artifact-manifest-v1", "source_commit": source_commit,
                "files_sha256": hashes}
    manifest_payload = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (root / "manifest.json").write_text(manifest_payload, encoding="utf-8")
    manifest["manifest_sha256"] = hashlib.sha256(manifest_payload.encode("utf-8")).hexdigest()
    return report

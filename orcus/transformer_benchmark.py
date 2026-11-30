"""M8 tiled Transformer/KV-cache benchmark and reproducible evidence package."""
from __future__ import annotations
import hashlib
import json
import platform
import shutil
import subprocess
from pathlib import Path
from orcus.transformer_block import TransformerBlock, compile_transformer_block
from orcus.rtl_runtime import run_transformer_package

def benchmark_workload():
    d, heads, hidden, seq = 10, 2, 12, 10
    q = tuple(tuple(((r * 3 + c * 2) % 9) - 4 for c in range(d)) for r in range(d))
    k = tuple(tuple(((r * 5 + c) % 9) - 4 for c in range(d)) for r in range(d))
    v = tuple(tuple(((r * 2 - c * 3) % 9) - 4 for c in range(d)) for r in range(d))
    f1 = tuple(tuple(((r + c * 2) % 7) - 3 for c in range(d)) for r in range(hidden))
    f2 = tuple(tuple(((r * 2 + c) % 7) - 3 for c in range(hidden)) for r in range(d))
    tokens = tuple(tuple(((t * 3 + c * 2) % 9) - 4 for c in range(d)) for t in range(seq))
    return TransformerBlock("ORCUS-M8-d10-h2-s10-f12", heads, q, k, v, f1, f2,
                            projection_shift=2, score_shift=0, ffn1_shift=3, ffn2_shift=4, causal=True), tokens

def _version(binary):
    path = shutil.which(binary)
    if not path:
        return "not-installed"
    result = subprocess.run([path, "-V"], text=True, capture_output=True, check=False)
    return (result.stdout + result.stderr).strip().splitlines()[0]

def run_transformer_benchmark(output_dir: str | Path, source_commit: str = "") -> dict:
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    block, tokens = benchmark_workload()
    package = compile_transformer_block(block, tokens, source_commit=source_commit)
    (root / "compiled_transformer.json").write_text(json.dumps(package, indent=2, sort_keys=True) + "\n")
    runtime = run_transformer_package(package, output_dir=root / "rtl-runtime")
    if runtime["status"] != "PASS" or not runtime["golden_match"]:
        raise RuntimeError("M8 benchmark failed exact numerical equivalence")
    cache = runtime["kv_cache"]
    report = {
        "schema": "orcus-m8-transformer-benchmark-v1", "source_commit": source_commit,
        "status": runtime["status"], "workload": runtime["shape"],
        "environment": {"python": platform.python_version(), "iverilog": _version("iverilog"),
                        "vvp": _version("vvp"), "platform": platform.platform()},
        "simulated_cycles": runtime["simulated_cycles"],
        "host_write_transactions": runtime["host_write_transactions"],
        "rtl_metrics": runtime["metrics"], "kv_cache_reuse": cache,
        "full_prefix_recompute_baseline": {
            "definition": "At each autoregressive step t, recompute K and V projections for every token in prefix 1..t; actual cache path projects each token's K/V exactly once. Host writes are calculated from the same M6 command-schedule formula, not from a separately timed baseline RTL run.",
            "kv_projection_host_writes": cache["kv_projection_host_writes_full_prefix_baseline"],
            "cached_kv_projection_host_writes": cache["kv_projection_host_writes_cached"],
            "host_write_transactions_saved": cache["host_write_transactions_saved"],
            "full_prefix_token_projection_count": cache["baseline_full_prefix_tokens_projected"],
            "cached_token_projection_count": cache["tokens_projected_once"]},
        "exact_numerical_equivalence": runtime["golden_match"], "stage_checks": runtime["checks"],
        "limitations": [
            "KV cache is host-managed reference storage, not on-chip SRAM",
            "integer RMSNorm, score scaling and softmax are host/control approximations",
            "full-prefix baseline is analytical from M6 command accounting, not a separately timed RTL run",
            "Icarus cycles are not FPGA-board or silicon latency; no power or ASIC PPA claim"]}
    (root / "transformer_benchmark.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    hashes = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            hashes[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {"schema": "orcus-m8-artifact-manifest-v1", "source_commit": source_commit,
                "files_sha256": hashes}
    payload = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (root / "manifest.json").write_text(payload, encoding="utf-8")
    manifest["manifest_sha256"] = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return report

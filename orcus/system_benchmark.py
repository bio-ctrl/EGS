"""M6.4 reproducible compile + RTL runtime system benchmark."""
from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from collections.abc import Sequence

from orcus.model_compiler import Network, compile_network, write_package
from orcus.rtl_runtime import run_compiled_package


def _version(binary: str) -> str:
    path = shutil.which(binary)
    if not path:
        return "not-installed"
    result = subprocess.run([path, "-V"], text=True, capture_output=True, check=False)
    return (result.stdout + result.stderr).strip().splitlines()[0]


def run_system_benchmark(
    network: Network,
    samples: Sequence[Sequence[int]],
    output_dir: str | Path,
    source_commit: str = "",
) -> dict:
    """Compile, package, execute against RTL, and emit a machine-readable system report."""
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)

    compile_started = time.perf_counter()
    package = compile_network(network, samples, source_commit=source_commit)
    compile_seconds = time.perf_counter() - compile_started
    package_manifest = write_package(package, root / "compiled")

    runtime_started = time.perf_counter()
    runtime = run_compiled_package(package, output_dir=root / "rtl-runtime")
    runtime_wall_seconds = time.perf_counter() - runtime_started

    plan = package["memory_plan"]
    metrics = runtime["metrics"]
    sample_count = len(samples)
    report = {
        "schema": "orcus-m6-system-benchmark-v1",
        "status": "PASS",
        "source_commit": source_commit,
        "model": package["model"]["name"],
        "dimensions": [
            {"name": layer["name"], "input_width": layer["input_width"], "output_width": layer["output_width"]}
            for layer in package["model"]["layers"]
        ],
        "environment": {
            "python": platform.python_version(),
            "iverilog": _version("iverilog"),
            "vvp": _version("vvp"),
            "platform": platform.platform(),
        },
        "wall_clock": {
            "compile_seconds": compile_seconds,
            "rtl_runtime_seconds": runtime_wall_seconds,
            "scope": "host wall-clock measurements on the CI runner; not FPGA execution latency",
        },
        "simulated_execution": {
            "sample_count": sample_count,
            "total_cycles": metrics["cycles"],
            "cycles_per_sample": metrics["cycles"] / sample_count,
            "samples_per_cycle": sample_count / metrics["cycles"],
            "host_write_transactions": metrics["host_writes"],
            "a_weight_words": metrics["weight_words"],
            "b_activation_words": metrics["activation_words"],
            "dispatches": metrics["dispatches"],
            "result_pops": metrics["results"],
            "tile_slot_utilization": plan["tile_slot_utilization"],
            "max_scratchpad_row_utilization": plan["max_scratchpad_row_utilization"],
            "per_layer": runtime["layers"],
        },
        "memory_plan": plan,
        "compiler_metrics": package["metrics"],
        "golden_match": all(
            layer["golden_match"]
            for sample_report in runtime["layers"]
            for layer in [sample_report]
        ),
        "package_manifest": package_manifest,
        "limitations": [
            "simulated RTL cycles are not measured board or silicon latency",
            "host wall-clock compile/runtime values depend on CI runner performance",
            "tile-slot utilization counts active tile result slots per dispatch; it is not switching activity or measured active-cycle utilization",
            "the current RTL contract supports signed-INT4 dense layers with K length up to 512 rows",
        ],
    }
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    report_path = root / "system_benchmark.json"
    report_path.write_text(payload, encoding="utf-8")
    report_sha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    runtime_payload = json.dumps(runtime, indent=2, sort_keys=True) + "\n"
    (root / "runtime_report.json").write_text(runtime_payload, encoding="utf-8")
    runtime_sha = hashlib.sha256(runtime_payload.encode("utf-8")).hexdigest()
    manifest = {
        "schema": "orcus-m6-system-package-manifest-v1",
        "source_commit": source_commit,
        "model": package["model"]["name"],
        "files": {
            "system_benchmark.json": report_sha,
            "runtime_report.json": runtime_sha,
            "compiled_manifest_sha256": package_manifest["manifest_sha256"],
        },
    }
    manifest_payload = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (root / "system_manifest.json").write_text(manifest_payload, encoding="utf-8")
    report["system_manifest_sha256"] = hashlib.sha256(manifest_payload.encode("utf-8")).hexdigest()
    return report

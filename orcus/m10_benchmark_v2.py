"""M10.5 reproducible benchmark and falsification-resolution harness.

All cycle/traffic values from simulate() are architectural model estimates unless
explicitly labeled as an existing RTL receipt. This module exports the canonical
M5.3 8->8->4 compiler-fixture weights, hashes the exact packed image, runs the
lossless codec against it, and records M8 receipt reconciliation without
inventing an allocation for the aggregate-model residual.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from orcus.m10_architecture_sim import simulate

M53_WEIGHT_FIXTURE = "tests/test_host_tile_rtl.py::workload"
M53_WEIGHT_IMAGE_BYTES = 48
M53_WEIGHT_IMAGE_SHA256 = "6c0cdd9ff2edc9e3f96b719625821ddb77d2a2c0070feea733808ae9ac079cb1"
M53_COLD_START_LIMIT_BYTES = 28
M53_INPUT_BYTES_AFTER_RING = 4
M8_RTL_RECEIPT_CYCLES = 35_510
M8_M10_2_EQUATION_CYCLES = 27_266
M8_SUBPACKAGE_RECEIPTS = {
    "projection_q": 4_530,
    "projection_k": 4_530,
    "projection_v": 4_530,
    "score_head_0": 3_530,
    "score_head_1": 3_530,
    "context_head_0": 2_720,
    "context_head_1": 2_720,
    "ffn_two_layers": 9_420,
}
M8_ARTIFACT = {
    "workflow_run_id": 46363024053,
    "artifact_id": 15350719062,
    "artifact_zip_sha256": "b063f596542d1da895a6f5fef48e88dede03f96d4bab066f9a21288747383c85",
    "source_commit": "7bf11ad74ff8e7d0dcf1c2dd2d20f3ebe7a1ee99",
    "rtl_runtime_source_commit": "7e8907270d5b386df3aecc73b5843e344df6962d",
}
ARCHITECTURE_CONFIGS = (
    ("baseline", "baseline", 2_048),
    ("A", "A", 2_048),
    ("B", "B", 2_048),
    ("C", "C", 2_048),
    ("D", "D", 2_048),
    ("E_2KiB", "E", 2_048),
    ("E_8KiB", "E", 8_192),
)

# Product-generation and boundary labels are inherited from M10.1. These are
# vendor-published capacities/bandwidths, not ORCUS-like workload benchmarks.
COMPETITIVE_REFERENCE_FRAMEWORK = {
    "NVIDIA H100 SXM": {
        "memory": "80 GB HBM3; 50 MB L2; per-SM shared memory/register hierarchy",
        "published_bandwidth": "3.35 TB/s HBM3; up to 900 GB/s NVLink",
        "boundary": "single GPU HBM/cache hierarchy; configuration-specific NVLink",
        "source": "https://resources.nvidia.com/en-us-hopper-architecture",
    },
    "NVIDIA Blackwell B200 SXM": {
        "memory": "180 GB HBM3e; hierarchical cache/shared-memory/register system",
        "published_bandwidth": "up to 8 TB/s HBM3e; 10 TB/s die-to-die for two-die GPU",
        "boundary": "B200 GPU versus GB200 system must not be conflated",
        "source": "https://docs.nvidia.com/reference-architectures/hgx-ai-factory-h100-h200-b200/components",
    },
    "Google TPU7x Ironwood": {
        "memory": "192 GiB HBM; on-chip VMEM SRAM; TensorCores and SparseCores",
        "published_bandwidth": "7,380 GB/s HBM; 1,200 GB/s bidirectional ICI per chip",
        "boundary": "per-chip HBM and inter-chip ICI are separate boundaries",
        "source": "https://docs.cloud.google.com/tpu/docs/tpu7x",
    },
    "AWS Trainium3": {
        "memory": "144 GiB HBM; 256 MiB SBUF per chip; 32 MiB SRAM per NeuronCore-v4",
        "published_bandwidth": "4.9 TB/s HBM/DMA; 2.56 TB/s NeuronLink-v4 per device",
        "boundary": "HBM, SBUF/DMA and NeuronLink are distinct hierarchy boundaries",
        "source": "https://awsdocs-neuron.readthedocs-hosted.com/en/latest/about-neuron/arch/neuron-hardware/trainium3.html",
    },
    "Cerebras WSE-3": {
        "memory": "44 GB aggregate on-wafer memory; 900,000 cores",
        "published_bandwidth": "21 PB/s aggregate on-wafer memory bandwidth",
        "boundary": "wafer-scale aggregate; not comparable to a single-device HBM port",
        "source": "https://www.sec.gov/Archives/edgar/data/2021728/000162828026035214/cerebras-424b4.htm",
    },
}


def _pack_int4(values: list[int]) -> int:
    if len(values) != 8 or any(type(v) is not int or not -8 <= v <= 7 for v in values):
        raise ValueError("each packed weight row must contain eight signed INT4 values")
    return sum((value & 0xF) << (4 * index) for index, value in enumerate(values))


def export_m53_weight_image() -> bytes:
    """Recreate the exact two-layer weight fixture used by the M5.3 RTL oracle."""
    w1 = [[((o * 3 + i * 5 + 1) % 16) - 8 for i in range(8)] for o in range(8)]
    w2 = [[((o * 7 + i * 3 + 4) % 16) - 8 for i in range(8)] for o in range(4)]
    words = [_pack_int4(row) for row in (w1 + w2)]
    return b"".join(word.to_bytes(4, byteorder="little", signed=False) for word in words)


def encode_zero_runs(payload: bytes) -> bytes:
    """Lossless [zero_run:u8, literal_run:u8, literal_bytes...] codec."""
    out = bytearray()
    i = 0
    while i < len(payload):
        zeros = 0
        while i < len(payload) and payload[i] == 0 and zeros < 255:
            zeros += 1
            i += 1
        start = i
        while i < len(payload) and payload[i] != 0 and i - start < 255:
            i += 1
        literals = payload[start:i]
        out.extend((zeros, len(literals)))
        out.extend(literals)
        if zeros == 0 and not literals:
            raise AssertionError("codec made no progress")
    return bytes(out)


def decode_zero_runs(encoded: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(encoded):
        if i + 2 > len(encoded):
            raise ValueError("truncated zero-run header")
        zeros, literals = encoded[i], encoded[i + 1]
        i += 2
        if i + literals > len(encoded):
            raise ValueError("truncated zero-run literal payload")
        out.extend(b"\x00" * zeros)
        out.extend(encoded[i:i + literals])
        i += literals
        if zeros == 0 and literals == 0:
            raise ValueError("zero-run record makes no progress")
    return bytes(out)


def m53_weight_falsification() -> dict[str, Any]:
    raw = export_m53_weight_image()
    encoded = encode_zero_runs(raw)
    decoded = decode_zero_runs(encoded)
    raw_hash = hashlib.sha256(raw).hexdigest()
    encoded_hash = hashlib.sha256(encoded).hexdigest()
    cold_start_bytes = len(encoded) + M53_INPUT_BYTES_AFTER_RING
    return {
        "fixture": M53_WEIGHT_FIXTURE,
        "encoding": "12 packed 32-bit words, little-endian; signed INT4 nibble order matches pack_int4",
        "raw_bytes": len(raw),
        "raw_sha256": raw_hash,
        "expected_raw_sha256": M53_WEIGHT_IMAGE_SHA256,
        "raw_hash_matches_expected": raw_hash == M53_WEIGHT_IMAGE_SHA256,
        "encoded_bytes": len(encoded),
        "encoded_sha256": encoded_hash,
        "decoded_bytes": len(decoded),
        "lossless_round_trip": decoded == raw,
        "cold_start_input_bytes_including_ring_activation": cold_start_bytes,
        "cold_start_limit_bytes": M53_COLD_START_LIMIT_BYTES,
        "compression_gate_pass": (
            raw_hash == M53_WEIGHT_IMAGE_SHA256
            and decoded == raw
            and cold_start_bytes <= M53_COLD_START_LIMIT_BYTES
        ),
        "result": "PASS" if cold_start_bytes <= M53_COLD_START_LIMIT_BYTES and decoded == raw else "FAIL",
    }


def reconcile_m8_receipt() -> dict[str, Any]:
    subpackage_total = sum(M8_SUBPACKAGE_RECEIPTS.values())
    residual = M8_RTL_RECEIPT_CYCLES - M8_M10_2_EQUATION_CYCLES
    # The source artifact gives subpackage totals, but not a separately
    # instrumented host-orchestration boundary counter. Preserve that as
    # unallocated instead of relabeling it as measured orchestration.
    return {
        "rtl_receipt_cycles": M8_RTL_RECEIPT_CYCLES,
        "m10_2_equation_cycles": M8_M10_2_EQUATION_CYCLES,
        "aggregate_model_residual_cycles": residual,
        "aggregate_model_residual_fraction_of_rtl_receipt": residual / M8_RTL_RECEIPT_CYCLES,
        "subpackage_cycles": dict(M8_SUBPACKAGE_RECEIPTS),
        "subpackage_sum_cycles": subpackage_total,
        "receipt_error_cycles": subpackage_total - M8_RTL_RECEIPT_CYCLES,
        "strict_tolerance_cycles": 0,
        "strict_receipt_reproduction_pass": subpackage_total == M8_RTL_RECEIPT_CYCLES,
        "residual_allocation": "unallocated: artifact does not expose a distinct host-orchestration boundary counter",
        "artifact": dict(M8_ARTIFACT),
    }


def _simulate_row(label: str, architecture: str, capacity: int,
                  workload: str, sequence: int = 10) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "sram_capacity_bytes": capacity,
        "weights_preloaded": architecture != "baseline" and workload != "M5.3",
    }
    if workload == "M5.3":
        kwargs["weight_payload"] = export_m53_weight_image()
        kwargs["weights_compressed"] = architecture != "baseline"
    result = simulate(architecture, workload, sequence=sequence, **kwargs)
    is_receipt_anchor = architecture == "baseline" and workload == "M8" and sequence == 10
    receipt_cycles = sum(M8_SUBPACKAGE_RECEIPTS.values()) if is_receipt_anchor else None
    return {
        "configuration": label,
        "architecture": architecture,
        "sram_capacity_bytes": capacity,
        "workload": workload,
        "sequence": sequence if workload == "M8" else None,
        "reported_cycles": receipt_cycles if is_receipt_anchor else result["total_cycles"],
        "cycle_basis": "sum of eight recorded RTL subpackage receipts" if is_receipt_anchor else "architectural model",
        "modeled_cycles": result["total_cycles"],
        "rtl_receipt_cycles": receipt_cycles,
        "receipt_error_cycles": (receipt_cycles - M8_RTL_RECEIPT_CYCLES) if is_receipt_anchor else None,
        "arithmetic_intensity_ops_per_external_byte": result["arithmetic_intensity_ops_per_external_byte"],
        "external_bytes": result["bytes"]["total_external_including_spill"],
        "kv_external_bytes": result["bytes"]["kv_external"],
        "kv_resident_bytes": result["resources"]["kv_resident_bytes"],
        "kv_spill_bytes": result["bytes"]["kv_spill_each_way"],
        "spill_refill_bytes": result["bytes"]["spill_refill_total"],
        "working_set_bytes": result["resources"]["full_residency_sram_bytes"],
        "dp16kd_equivalent_capacity_blocks": result["resources"]["full_residency_dp16kd_equivalent_blocks"],
        "host_write_transactions": result["host_write_transactions"],
        "communication_share": result["communication_share"],
        "gates": result["gates"],
        "evidence_class": "deterministic architectural model; not RTL, FPGA P&R, ASIC, or silicon",
    }


def run_benchmark_suite() -> dict[str, Any]:
    rows = []
    for label, architecture, capacity in ARCHITECTURE_CONFIGS:
        rows.append(_simulate_row(label, architecture, capacity, "M5.3"))
        rows.append(_simulate_row(label, architecture, capacity, "M6"))
        for sequence in (10, 64, 256):
            rows.append(_simulate_row(label, architecture, capacity, "M8", sequence))
    reconciliation = reconcile_m8_receipt()
    return {
        "schema": "orcus-m10-benchmark-v2",
        "status": "complete",
        "benchmark_rows": rows,
        "benchmark_row_count": len(rows),
        "m53_weight_falsification": m53_weight_falsification(),
        "m8_receipt_reconciliation": reconciliation,
        "competitive_reference_framework": COMPETITIVE_REFERENCE_FRAMEWORK,
        "comparison_policy": {
            "same_workload_rows": "ORCUS Baseline/A/B/C/D/E-2KiB/E-8KiB share M5.3, M6 and M8 seq=10/64/256 model inputs",
            "m8_seq10_receipt": "35,510-cycle RTL receipt is reported separately from the 27,266-cycle aggregate equation output",
            "competitor_metrics": "published architecture hierarchy figures only; no synthetic cross-vendor cycle, throughput, energy, or efficiency ranking",
            "physical_metrics_claimed": False,
        },
    }


def main() -> None:
    print(json.dumps(run_benchmark_suite(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

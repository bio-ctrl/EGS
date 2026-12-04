"""M10.2 deterministic byte-level communication and roofline model.

All byte counts are reconstructed from the documented signed-INT4 package format
(eight nibbles per 32-bit scratchpad word). Receipt counters/cycles are kept
separate from analytical projections; this module does not infer physical
bandwidth, energy, power, or silicon behavior.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from math import ceil, log


LANES_PER_WORD = 8
BYTES_PER_WORD = 4
SCRATCHPAD_ROWS = 512
AXI_WRITES_PER_COMMIT = 5
AXI_WRITES_PER_DISPATCH = 5
RESULT_READ_TRANSACTIONS = 2


def ceil_div(value: int, divisor: int) -> int:
    if type(value) is not int or type(divisor) is not int or value < 0 or divisor <= 0:
        raise ValueError("ceil_div requires a nonnegative integer and positive divisor")
    return (value + divisor - 1) // divisor


@dataclass(frozen=True)
class DenseStage:
    name: str
    input_width: int
    output_width: int
    sample_count: int

    def __post_init__(self) -> None:
        if not self.name or min(self.input_width, self.output_width, self.sample_count) <= 0:
            raise ValueError("dense stage dimensions and sample_count must be positive")


@dataclass(frozen=True)
class Workload:
    name: str
    stages: tuple[DenseStage, ...]
    receipt_cycles: int | None = None
    receipt_load_cycles: int | None = None
    receipt_compute_cycles: int | None = None
    receipt_drain_cycles: int | None = None
    receipt_host_writes: int | None = None
    kv_sequence: int = 0
    kv_width: int = 0
    kv_heads: int = 1
    external_input_stage_names: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.name or not self.stages:
            raise ValueError("workload must have a name and at least one dense stage")
        if min(self.kv_sequence, self.kv_width) < 0 or self.kv_heads <= 0:
            raise ValueError("invalid KV-cache dimensions")


def workload_m53() -> Workload:
    # The 16-tile cycle receipt is the historical M5.3 scaling experiment.
    return Workload(
        "M5.3 signed-INT4 8->8->4 MLP",
        (DenseStage("hidden", 8, 8, 1), DenseStage("output", 8, 4, 1)),
        receipt_cycles=592, receipt_load_cycles=390,
        receipt_compute_cycles=48, receipt_drain_cycles=154,
    )


def workload_m6() -> Workload:
    # This is the exact two-sample runtime-10x5x3 test fixture.
    return Workload(
        "M6 signed-INT4 10->5->3 MLP (two samples)",
        (DenseStage("hidden", 10, 5, 2), DenseStage("output", 5, 3, 2)),
        receipt_host_writes=161,
    )


def workload_m8() -> Workload:
    # Dense packages executed by M8: Q/K/V, per-head score/context, FFN1/FFN2.
    stages = (
        DenseStage("projection_q", 10, 10, 10),
        DenseStage("projection_k", 10, 10, 10),
        DenseStage("projection_v", 10, 10, 10),
        DenseStage("score_head_0", 5, 10, 10),
        DenseStage("score_head_1", 5, 10, 10),
        DenseStage("context_head_0", 10, 5, 10),
        DenseStage("context_head_1", 10, 5, 10),
        DenseStage("ffn_expand", 10, 12, 10),
        DenseStage("ffn_contract", 12, 10, 10),
    )
    return Workload(
        "M8 quantized Transformer d_model=10 seq=10 heads=2 FFN=12",
        stages, receipt_cycles=35510, receipt_host_writes=4990,
        kv_sequence=10, kv_width=10, kv_heads=2,
        external_input_stage_names=("projection_q", "projection_k", "projection_v"),
    )


def _dense_accounting(stages: tuple[DenseStage, ...], tile_count: int,
                      external_input_stage_names: tuple[str, ...]) -> dict:
    a_words = b_words = result_values = dispatches = macs = 0
    max_a_rows = max_b_rows = 0
    stage_rows = []
    for stage in stages:
        k_words = ceil_div(stage.input_width, LANES_PER_WORD)
        output_groups = ceil_div(stage.output_width, tile_count)
        stage_a_words = stage.output_width * k_words
        # The compiler broadcasts one activation K-row set for each output group.
        stage_b_words = stage.sample_count * output_groups * k_words
        stage_results = stage.sample_count * stage.output_width
        stage_dispatches = stage.sample_count * output_groups
        a_rows_per_tile = output_groups * k_words
        b_rows_per_tile = k_words
        a_words += stage_a_words
        b_words += stage_b_words
        result_values += stage_results
        dispatches += stage_dispatches
        macs += stage.sample_count * stage.input_width * stage.output_width
        max_a_rows = max(max_a_rows, a_rows_per_tile)
        max_b_rows = max(max_b_rows, b_rows_per_tile)
        stage_rows.append({
            "name": stage.name,
            "input_width": stage.input_width,
            "output_width": stage.output_width,
            "sample_count": stage.sample_count,
            "k_words_per_vector": k_words,
            "output_groups": output_groups,
            "a_words": stage_a_words,
            "b_words": stage_b_words,
            "result_values": stage_results,
            "dispatches": stage_dispatches,
            "macs": stage.sample_count * stage.input_width * stage.output_width,
            "a_rows_per_tile": a_rows_per_tile,
            "b_rows_per_tile": b_rows_per_tile,
        })
    # The runtime's M6 transaction contract: 5 writes/operand word, 5/dispatch,
    # and one RESULT_POP write per returned result. Reads are accounted separately.
    operand_writes = AXI_WRITES_PER_COMMIT * (a_words + b_words)
    dispatch_writes = AXI_WRITES_PER_DISPATCH * dispatches
    result_pop_writes = result_values
    host_writes = operand_writes + dispatch_writes + result_pop_writes
    external_names = set(external_input_stage_names or (stages[0].name,))
    intermediate_values = sum(
        s.sample_count * s.input_width for s in stages if s.name not in external_names
    )
    intermediate_activation_words = sum(
        row["b_words"] for row in stage_rows if row["name"] not in external_names
    )
    return {
        "stages": stage_rows,
        "a_words": a_words,
        "b_words": b_words,
        "result_values": result_values,
        "dispatches": dispatches,
        "macs": macs,
        "ops_two_per_mac": 2 * macs,
        "host_write_transactions_modelled": host_writes,
        "operand_write_transactions": operand_writes,
        "dispatch_write_transactions": dispatch_writes,
        "result_pop_write_transactions": result_pop_writes,
        "intermediate_requantized_values": intermediate_values,
        "intermediate_activation_words": intermediate_activation_words,
        "max_a_rows_per_tile": max_a_rows,
        "max_b_rows_per_tile": max_b_rows,
    }


def _phase_cycles(payload_bytes: int, transactions: int, bus_width: int,
                  latency: int, fixed_cycles: int) -> int:
    return fixed_cycles + ceil_div(payload_bytes, bus_width) + transactions * latency


def _compute_cycles(macs: int, tile_count: int) -> int:
    # Empirical M5.3 compute-only endpoints: 48 cycles at 16 tiles and
    # 4.75x slower at one tile. Power-law interpolation is a model, not RTL data.
    exponent = log(228.0 / 48.0) / log(16.0)
    estimate = 48.0 * (16.0 / tile_count) ** exponent * (macs / 96.0)
    return max(1, ceil(estimate - 1e-9))


def model_workload(
    workload: Workload,
    tile_count: int = 4,
    batch_size: int | None = None,
    host_bus_width_bytes: int = 4,
    host_bus_latency_cycles: int = 3,
    intertile_forwarding: bool = False,
    intertile_bandwidth_bytes_per_cycle: int = 16,
    intertile_hop_latency_cycles: int = 2,
) -> dict:
    """Return deterministic payload, transaction, occupancy and cycle estimates."""
    if type(tile_count) is not int or tile_count < 1:
        raise ValueError("tile_count must be a positive integer")
    if type(host_bus_width_bytes) is not int or host_bus_width_bytes < 1:
        raise ValueError("host_bus_width_bytes must be a positive integer")
    if type(host_bus_latency_cycles) is not int or host_bus_latency_cycles < 0:
        raise ValueError("host_bus_latency_cycles must be a nonnegative integer")
    if type(intertile_forwarding) is not bool:
        raise ValueError("intertile_forwarding must be boolean")
    if intertile_bandwidth_bytes_per_cycle <= 0 or intertile_hop_latency_cycles < 0:
        raise ValueError("invalid inter-tile link parameters")
    if batch_size is not None:
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        base = workload.stages[0].sample_count
        stages = tuple(DenseStage(s.name, s.input_width, s.output_width,
                                  max(1, ceil_div(s.sample_count * batch_size, base)))
                       for s in workload.stages)
    else:
        stages = workload.stages

    dense = _dense_accounting(stages, tile_count, workload.external_input_stage_names)
    a_bytes = dense["a_words"] * BYTES_PER_WORD
    b_bytes = dense["b_words"] * BYTES_PER_WORD
    fifo_data_bytes = dense["result_values"] * BYTES_PER_WORD
    fifo_metadata_bytes = dense["result_values"] * BYTES_PER_WORD
    fifo_to_host_bytes = fifo_data_bytes + fifo_metadata_bytes
    requant_raw_bytes = fifo_data_bytes
    requant_activation_bytes = dense["intermediate_activation_words"] * BYTES_PER_WORD
    host_requant_roundtrip_bytes = requant_raw_bytes + requant_activation_bytes

    # Current RTL has no tile-to-tile activation-forwarding path. With forwarding
    # enabled this field is a hypothetical candidate boundary, not implemented RTL.
    forwarded_bytes = requant_activation_bytes if intertile_forwarding else 0
    host_to_b_effective_bytes = b_bytes - forwarded_bytes
    intertile_cycles = (
        ceil_div(forwarded_bytes, intertile_bandwidth_bytes_per_cycle)
        + max(0, tile_count - 1) * intertile_hop_latency_cycles
        if forwarded_bytes else 0
    )

    # M5.3 phase model calibration: 16-tile 8->8->4, A=12 words, B=2 words,
    # 70 operand-register writes, 56 payload bytes -> 390 load cycles.
    # Drain: 12 results, 96 data+metadata bytes, 36 read/pop transactions -> 154.
    # Fixed terms capture controller/polling/phase setup in that simulation only.
    load_transactions = AXI_WRITES_PER_COMMIT * (dense["a_words"] + dense["b_words"])
    drain_transactions = 3 * dense["result_values"]
    load_fixed = 166
    drain_fixed = 22
    load_cycles = _phase_cycles(
        a_bytes + host_to_b_effective_bytes, load_transactions,
        host_bus_width_bytes, host_bus_latency_cycles, load_fixed,
    )
    drain_cycles = _phase_cycles(
        fifo_to_host_bytes, drain_transactions,
        host_bus_width_bytes, host_bus_latency_cycles, drain_fixed,
    )
    compute_cycles = _compute_cycles(dense["macs"], tile_count)
    host_requant_ops = dense["intermediate_requantized_values"]
    host_requant_cycles = 0  # host CPU requantization latency is unmeasured; transfers are counted separately
    kv = _kv_accounting(workload)
    kv_cycles = (
        ceil_div(kv["packed_read_bytes"] + kv["packed_append_bytes"], host_bus_width_bytes)
        + kv["cache_transactions"] * host_bus_latency_cycles
    )
    communication_cycles = load_cycles + drain_cycles + intertile_cycles + kv_cycles
    total_model_cycles = communication_cycles + compute_cycles + host_requant_cycles

    total_host_array_bytes = a_bytes + host_to_b_effective_bytes
    total_ops = dense["ops_two_per_mac"]
    return {
        "schema": "orcus-m10-byte-model-v1",
        "workload": workload.name,
        "parameters": {
            "tile_count": tile_count,
            "host_bus_width_bytes": host_bus_width_bytes,
            "host_bus_latency_cycles": host_bus_latency_cycles,
            "intertile_forwarding": intertile_forwarding,
            "batch_size_override": batch_size,
        },
        "dense": dense,
        "bytes": {
            "host_to_a_scratchpad": a_bytes,
            "host_to_b_scratchpad": b_bytes,
            "host_to_b_after_optional_forwarding": host_to_b_effective_bytes,
            "result_fifo_to_host_data": fifo_data_bytes,
            "result_fifo_to_host_metadata": fifo_metadata_bytes,
            "result_fifo_to_host_total": fifo_to_host_bytes,
            "host_requantization_raw_result_read": requant_raw_bytes,
            "host_requantization_activation_repack": requant_activation_bytes,
            "host_requantization_roundtrip_subtotal": host_requant_roundtrip_bytes,
            "host_resident_kv_cache_append_packed": kv["packed_append_bytes"],
            "host_resident_kv_cache_read_packed": kv["packed_read_bytes"],
            "intertile_activation_forward": forwarded_bytes,
            "host_to_array_total": total_host_array_bytes,
        },
        "transactions": {
            "host_operand_writes": load_transactions,
            "host_dispatch_writes": dense["dispatch_write_transactions"],
            "host_result_pop_writes": dense["result_pop_write_transactions"],
            "modelled_host_writes_total": dense["host_write_transactions_modelled"],
            "fifo_read_transactions": 2 * dense["result_values"],
            "kv_cache_transactions": kv["cache_transactions"],
        },
        "arithmetic_intensity_ops_per_byte": {
            "host_to_array": total_ops / total_host_array_bytes if total_host_array_bytes else 0.0,
            "host_to_array_plus_fifo_drain": total_ops / (total_host_array_bytes + fifo_to_host_bytes)
                if total_host_array_bytes + fifo_to_host_bytes else 0.0,
            "scratchpad_to_compute": None,
        },
        "scratchpad_occupancy": {
            "capacity_rows_per_scratchpad": SCRATCHPAD_ROWS,
            "max_a_rows_per_tile": dense["max_a_rows_per_tile"],
            "max_b_rows_per_tile": dense["max_b_rows_per_tile"],
            "a_fraction": dense["max_a_rows_per_tile"] / SCRATCHPAD_ROWS,
            "b_fraction": dense["max_b_rows_per_tile"] / SCRATCHPAD_ROWS,
        },
        "cycles": {
            "host_load_model": load_cycles,
            "compute_model": compute_cycles,
            "result_drain_model": drain_cycles,
            "host_requantization_model": host_requant_cycles,
            "kv_cache_host_roundtrip_model": kv_cycles,
            "intertile_forward_model": intertile_cycles,
            "communication_model": communication_cycles,
            "total_model": total_model_cycles,
            "communication_dominates_compute": communication_cycles >= compute_cycles,
            "compute_starvation_cycles_if_overlap": max(0, communication_cycles - compute_cycles),
            "compute_starvation_fraction_if_overlap": (
                max(0, communication_cycles - compute_cycles) / communication_cycles
                if communication_cycles else 0.0
            ),
        },
        "receipt": {
            "cycles": workload.receipt_cycles,
            "load_cycles": workload.receipt_load_cycles,
            "compute_cycles": workload.receipt_compute_cycles,
            "drain_cycles": workload.receipt_drain_cycles,
            "host_write_transactions": workload.receipt_host_writes,
            "evidence_class": "existing RTL simulation receipt; null means no fixed receipt was asserted",
        },
        "kv_cache": kv,
        "limitations": [
            "payload bytes are reconstructed exactly from documented INT4 tensor shapes and 32-bit packing; the old RTL receipts did not expose byte counters",
            "host bus cycles are analytical; only M5.3 phase fixed terms are calibrated to its 390/48/154 cycle receipt",
            "compute scaling between tile counts is a two-endpoint empirical interpolation, not a new RTL run",
            "M8 dense-package accounting reconciles the 4,990 host-write receipt when output-group activation broadcasts are included",
            "no physical bandwidth, access energy, power, thermal, ASIC, or silicon metric is inferred",
        ],
    }


def _kv_accounting(workload: Workload) -> dict:
    seq, width, heads = workload.kv_sequence, workload.kv_width, workload.kv_heads
    if not seq or not width:
        return {
            "append_elements": 0, "read_elements": 0, "logical_append_bytes": 0,
            "logical_read_bytes": 0, "packed_append_bytes": 0, "packed_read_bytes": 0,
            "cache_transactions": 0,
        }
    # K and V are each appended once per token. Read both prefixes for each query.
    append_elements = 2 * seq * width
    read_elements = 2 * width * (seq * (seq + 1) // 2)
    words_per_token_pair = 2 * ceil_div(width, LANES_PER_WORD)
    packed_append_bytes = seq * words_per_token_pair * BYTES_PER_WORD
    packed_read_bytes = (seq * (seq + 1) // 2) * words_per_token_pair * BYTES_PER_WORD
    cache_transactions = 2 * seq + 2 * (seq * (seq + 1) // 2)
    return {
        "append_elements": append_elements,
        "read_elements": read_elements,
        "logical_append_bytes": ceil_div(append_elements, 2),
        "logical_read_bytes": ceil_div(read_elements, 2),
        "packed_append_bytes": packed_append_bytes,
        "packed_read_bytes": packed_read_bytes,
        "cache_transactions": cache_transactions,
        "head_count": heads,
        "storage_location": "host-managed reference cache in M8; not on-chip SRAM",
    }


def standard_workloads() -> tuple[Workload, ...]:
    return workload_m53(), workload_m6(), workload_m8()


def model_all(tile_count: int = 4, host_bus_width_bytes: int = 4,
              host_bus_latency_cycles: int = 3) -> list[dict]:
    return [
        model_workload(w, tile_count=16 if w.name.startswith("M5.3") else tile_count,
                       host_bus_width_bytes=host_bus_width_bytes,
                       host_bus_latency_cycles=host_bus_latency_cycles)
        for w in standard_workloads()
    ]


if __name__ == "__main__":
    print(json.dumps(model_all(), indent=2, sort_keys=True))

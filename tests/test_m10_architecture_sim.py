"""M10.4 deterministic architecture falsification and conservation tests."""
from __future__ import annotations

import unittest

from orcus.m10_architecture_sim import (
    ARCHITECTURES, encode_zero_runs, run_matrix, simulate,
)
from orcus.m10_bottleneck_model import model_workload, workload_m53, workload_m6, workload_m8


def decode_zero_runs(encoded: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(encoded):
        if i + 2 > len(encoded):
            raise ValueError("truncated run header")
        zeros, literals = encoded[i], encoded[i + 1]
        i += 2
        if i + literals > len(encoded):
            raise ValueError("truncated literal run")
        out.extend(bytes(zeros))
        out.extend(encoded[i:i + literals])
        i += literals
    return bytes(out)


class M10ArchitectureSimulatorTests(unittest.TestCase):
    def test_codec_is_lossless_and_does_not_assume_compression(self):
        dense = bytes(range(1, 49))
        sparse = bytes([0] * 40 + [1, 2, 3, 4, 0, 0, 0, 0])
        self.assertEqual(decode_zero_runs(encode_zero_runs(dense)), dense)
        self.assertEqual(decode_zero_runs(encode_zero_runs(sparse)), sparse)
        self.assertGreaterEqual(len(encode_zero_runs(dense)), len(dense))
        self.assertLess(len(encode_zero_runs(sparse)), len(sparse))
        with self.assertRaises(ValueError):
            simulate("A", "M5.3", weights_compressed=True)

    def test_baseline_disabled_features_exactly_match_m10_2(self):
        for name, workload in (("M5.3", workload_m53()),
                               ("M6", workload_m6()),
                               ("M8", workload_m8())):
            expected = model_workload(workload, tile_count=(16 if name == "M5.3" else 4))
            actual = simulate("baseline", name)
            self.assertEqual(actual["total_cycles"], expected["cycles"]["total_model"])
            self.assertEqual(actual["bytes"]["baseline_a"],
                             expected["bytes"]["host_to_a_scratchpad"])
            self.assertEqual(actual["bytes"]["baseline_b"],
                             expected["bytes"]["host_to_b_scratchpad"])
            self.assertEqual(actual["bytes"]["baseline_fifo"],
                             expected["bytes"]["result_fifo_to_host_total"])
            self.assertTrue(actual["accounting"]["byte_conservation"])
            if workload.receipt_host_writes is not None:
                self.assertEqual(actual["host_write_transactions"], workload.receipt_host_writes)

    def test_m53_uncompressed_weight_gate_is_not_hidden(self):
        result = simulate("E", "M5.3", weights_preloaded=False)
        self.assertEqual(result["bytes"]["weight_original"], 48)
        self.assertEqual(result["bytes"]["weight_external"], 48)
        self.assertEqual(result["bytes"]["weight_codec_delta"], 0)
        self.assertFalse(result["assumptions"]["compression_ratio_assumed"])

    def test_explicit_rle_payload_compression_is_byte_exact(self):
        sparse_payload = bytes([0] * 40 + [1, 2, 3, 4, 0, 0, 0, 0])
        result = simulate("E", "M5.3", weights_compressed=True,
                          weight_payload=sparse_payload)
        self.assertEqual(result["bytes"]["weight_original"], 48)
        self.assertEqual(result["bytes"]["weight_external"],
                         len(encode_zero_runs(sparse_payload)))
        self.assertLess(result["bytes"]["weight_external"], 48)

    def test_candidate_a_ring_removes_intermediate_host_input(self):
        base = simulate("baseline", "M6")
        candidate = simulate("A", "M6")
        self.assertGreater(candidate["bytes"]["ring_forwarded"], 0)
        self.assertLess(candidate["bytes"]["input_external"], base["bytes"]["baseline_b"])
        self.assertTrue(candidate["features"]["ring"])

    def test_candidate_b_kv_residency_and_capacity_falsification(self):
        fit = simulate("B", "M8", sequence=10, weights_preloaded=True)
        self.assertEqual(fit["bytes"]["kv_spill_each_way"], 0)
        self.assertGreater(fit["bytes"]["kv_local_resident"], 0)
        overflow = simulate("B", "M8", sequence=256, weights_preloaded=True)
        self.assertGreater(overflow["bytes"]["kv_spill_each_way"], 0)
        self.assertGreater(overflow["bytes"]["spill_refill_total"], 0)
        self.assertGreater(overflow["cycles"]["spill_refill"], 0)

    def test_candidate_c_dma_overhead_is_explicit_and_monotonic(self):
        low = simulate("C", "M5.3", dma_setup_cycles=1, dma_arbitration_cycles=1)
        high = simulate("C", "M5.3", dma_setup_cycles=20, dma_arbitration_cycles=5)
        self.assertGreater(low["cycles"]["dma_setup_and_arbitration"], 0)
        self.assertGreater(high["cycles"]["dma_setup_and_arbitration"],
                           low["cycles"]["dma_setup_and_arbitration"])
        self.assertGreater(high["total_cycles"], low["total_cycles"])

    def test_candidate_d_bitserial_cycle_penalty_is_not_free(self):
        base = simulate("baseline", "M5.3")
        candidate = simulate("D", "M5.3")
        self.assertEqual(candidate["cycles"]["compute"],
                         4 * model_workload(workload_m53(), tile_count=16)["cycles"]["compute_model"])
        self.assertGreater(candidate["total_cycles"], base["total_cycles"])

    def test_candidate_e_unified_fabric_fits_10_spills_at_64_and_256(self):
        seq10 = simulate("E", "M8", sequence=10, weights_preloaded=True)
        seq64 = simulate("E", "M8", sequence=64, weights_preloaded=True)
        seq256 = simulate("E", "M8", sequence=256, weights_preloaded=True)
        self.assertEqual(seq10["bytes"]["kv_spill_each_way"], 0)
        self.assertGreater(seq64["bytes"]["kv_spill_each_way"], 0)
        self.assertGreater(seq256["bytes"]["kv_spill_each_way"],
                           seq64["bytes"]["kv_spill_each_way"])
        self.assertEqual(seq10["bytes"]["kv_external"], 0)
        self.assertGreater(seq64["bytes"]["kv_external"], 0)
        self.assertGreater(seq256["bytes"]["kv_external"],
                           seq64["bytes"]["kv_external"])
        for row in (seq10, seq64, seq256):
            expected_external = (
                row["bytes"]["weight_external"] + row["bytes"]["input_external"]
                + row["bytes"]["result_egress"] + row["bytes"]["kv_external"]
            )
            self.assertEqual(row["accounting"]["host_payload_bytes"], expected_external)
            self.assertEqual(row["bytes"]["total_external_including_spill"], expected_external)
            self.assertEqual(row["accounting"]["spill_refill_bytes"], row["bytes"]["kv_external"])

    def test_candidate_host_write_gates_and_m53_cold_start_falsification(self):
        for architecture, expected_m6, expected_m8 in (
            ("A", 41, 480), ("B", 41, 480), ("C", 37, 320),
            ("D", 41, 480), ("E", 37, 320),
        ):
            m6 = simulate(architecture, "M6", weights_preloaded=True)
            m8 = simulate(architecture, "M8", sequence=10, weights_preloaded=True)
            self.assertEqual(m6["host_write_transactions"], expected_m6)
            self.assertEqual(m8["host_write_transactions"], expected_m8)
            self.assertTrue(m6["gates"]["m6_host_writes_le_80"])
            self.assertTrue(m8["gates"]["m8_host_writes_le_2495"])

        cold = simulate("E", "M5.3", weights_preloaded=False)
        warm = simulate("E", "M5.3", weights_preloaded=True)
        self.assertEqual(cold["host_to_array_bytes_cold_start"], 52)
        self.assertFalse(cold["gates"]["m53_host_to_array_le_28B_cold_start"])
        self.assertEqual(warm["host_to_array_bytes_steady_state"], 4)
        self.assertTrue(warm["gates"]["m53_host_to_array_le_28B_steady_state"])
        self.assertTrue(warm["gates"]["m53_cycles_le_296"])
        self.assertTrue(warm["gates"]["m53_communication_share_le_50pct"])

    def test_m8_kv_gate_separates_small_cache_pass_from_spill_accounting(self):
        fit = simulate("E", "M8", sequence=10, weights_preloaded=True)
        spill = simulate("E", "M8", sequence=64, weights_preloaded=True)
        large = simulate("E", "M8", sequence=256, weights_preloaded=True)
        self.assertTrue(fit["gates"]["m8_kv_traffic_le_260B"])
        self.assertFalse(spill["gates"]["m8_kv_traffic_le_260B"])
        self.assertFalse(large["gates"]["m8_kv_traffic_le_260B"])
        self.assertTrue(spill["gates"]["m8_kv_spill_explicitly_accounted"])
        self.assertTrue(large["gates"]["m8_kv_spill_explicitly_accounted"])
        self.assertEqual(fit["resources"]["kv_requested_bytes"], 160)
        self.assertEqual(large["resources"]["kv_requested_bytes"], 4096)
        self.assertEqual(large["resources"]["additional_sram_needed_for_full_kv_residency"], 3136)
        self.assertEqual(large["resources"]["full_residency_sram_bytes"], 6208)
        self.assertEqual(large["resources"]["full_residency_dp16kd_equivalent_blocks"], 4)

    def test_all_candidates_conserve_bytes_across_full_matrix(self):
        rows = run_matrix()
        self.assertEqual(len(rows), 30)
        for row in rows:
            self.assertTrue(row["accounting"]["byte_conservation"], row)
            self.assertEqual(
                row["accounting"]["host_payload_bytes"],
                row["bytes"]["total_external_including_spill"],
            )
            self.assertGreaterEqual(row["resources"]["extra_dp16kd_equivalent_blocks"], 0)
            self.assertFalse(row["resources"]["resource_metric_is_physical"])

    def test_resource_and_arithmetic_intensity_are_reported(self):
        for architecture in ARCHITECTURES:
            row = simulate(architecture, "M8", sequence=64, weights_preloaded=True)
            self.assertIn("estimated_lut_overhead_proxy", row["resources"])
            self.assertGreater(row["arithmetic_intensity_ops_per_external_byte"], 0)
            self.assertFalse(row["resources"]["resource_metric_is_physical"])


if __name__ == "__main__":
    unittest.main()

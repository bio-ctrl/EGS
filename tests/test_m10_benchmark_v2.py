"""M10.5 benchmark-v2 and falsification regression tests."""
from __future__ import annotations

import unittest

from orcus.m10_benchmark_v2 import (
    ARCHITECTURE_CONFIGS,
    M8_RTL_RECEIPT_CYCLES,
    decode_zero_runs,
    encode_zero_runs,
    export_m53_weight_image,
    m53_weight_falsification,
    reconcile_m8_receipt,
    run_benchmark_suite,
)
from orcus.m10_architecture_sim import simulate


class M10BenchmarkV2Tests(unittest.TestCase):
    def test_exported_m53_weight_image_matches_canonical_fixture_hash(self):
        report = m53_weight_falsification()
        self.assertEqual(len(export_m53_weight_image()), 48)
        self.assertEqual(
            report["raw_sha256"],
            "6c0cdd9ff2edc9e3f96b719625821ddb77d2a2c0070feea733808ae9ac079cb1",
        )
        self.assertTrue(report["raw_hash_matches_expected"])
        self.assertEqual(report["decoded_bytes"], 48)

    def test_actual_m53_weight_compression_is_lossless_but_fails_cold_start_gate(self):
        report = m53_weight_falsification()
        self.assertTrue(report["lossless_round_trip"])
        self.assertEqual(report["encoded_bytes"], 50)
        self.assertEqual(report["cold_start_input_bytes_including_ring_activation"], 54)
        self.assertEqual(report["cold_start_limit_bytes"], 28)
        self.assertFalse(report["compression_gate_pass"])
        self.assertEqual(report["result"], "FAIL")

    def test_codec_round_trip_for_zero_sparse_and_incompressible_payloads(self):
        payloads = (b"\x00" * 48, bytes(range(48)), export_m53_weight_image())
        for payload in payloads:
            self.assertEqual(decode_zero_runs(encode_zero_runs(payload)), payload)

    def test_codec_rejects_truncated_and_nonprogress_records(self):
        with self.assertRaisesRegex(ValueError, "truncated"):
            decode_zero_runs(b"\x01")
        with self.assertRaisesRegex(ValueError, "truncated"):
            decode_zero_runs(b"\x00\x02\xAA")
        with self.assertRaisesRegex(ValueError, "no progress"):
            decode_zero_runs(b"\x00\x00")

    def test_m8_subpackage_receipts_reproduce_exact_rtl_total(self):
        report = reconcile_m8_receipt()
        self.assertEqual(report["subpackage_sum_cycles"], M8_RTL_RECEIPT_CYCLES)
        self.assertEqual(report["receipt_error_cycles"], 0)
        self.assertEqual(report["strict_tolerance_cycles"], 0)
        self.assertTrue(report["strict_receipt_reproduction_pass"])

    def test_m8_aggregate_equation_residual_is_explicitly_unallocated(self):
        report = reconcile_m8_receipt()
        self.assertEqual(report["m10_2_equation_cycles"], 27_266)
        self.assertEqual(report["aggregate_model_residual_cycles"], 8_244)
        self.assertIn("unallocated", report["residual_allocation"])
        self.assertIn("does not expose", report["residual_allocation"])

    def test_candidate_e_2k_and_8k_kv_capacity_at_all_context_lengths(self):
        for sequence in (10, 64, 256):
            small = simulate(
                "E", "M8", sequence=sequence, sram_capacity_bytes=2_048,
                weights_preloaded=True,
            )
            large = simulate(
                "E", "M8", sequence=sequence, sram_capacity_bytes=8_192,
                weights_preloaded=True,
            )
            self.assertEqual(small["resources"]["sram_capacity_bytes"], 2_048)
            self.assertEqual(large["resources"]["sram_capacity_bytes"], 8_192)
            if sequence == 10:
                self.assertEqual(small["bytes"]["spill_refill_total"], 0)
            else:
                self.assertGreater(small["bytes"]["spill_refill_total"], 0)
            self.assertEqual(large["bytes"]["spill_refill_total"], 0)
            self.assertEqual(large["bytes"]["kv_external"], 0)
            self.assertEqual(large["resources"]["kv_resident_bytes"], sequence * 16)

    def test_candidate_e_scaled_sram_preserves_long_context_arithmetic_intensity(self):
        small = simulate(
            "E", "M8", sequence=256, sram_capacity_bytes=2_048,
            weights_preloaded=True,
        )
        large = simulate(
            "E", "M8", sequence=256, sram_capacity_bytes=8_192,
            weights_preloaded=True,
        )
        self.assertGreater(large["arithmetic_intensity_ops_per_external_byte"], 10.0)
        self.assertGreater(
            large["arithmetic_intensity_ops_per_external_byte"],
            small["arithmetic_intensity_ops_per_external_byte"],
        )
        self.assertEqual(large["bytes"]["spill_refill_total"], 0)
        self.assertEqual(large["resources"]["full_residency_sram_bytes"], 6_208)
        self.assertEqual(large["resources"]["full_residency_dp16kd_equivalent_blocks"], 4)

    def test_suite_covers_baseline_a_to_d_and_both_candidate_e_sizes(self):
        suite = run_benchmark_suite()
        labels = {config[0] for config in ARCHITECTURE_CONFIGS}
        self.assertEqual(labels, {
            "baseline", "A", "B", "C", "D", "E_2KiB", "E_8KiB"
        })
        self.assertEqual(suite["benchmark_row_count"], 35)
        self.assertEqual(len(suite["benchmark_rows"]), 35)
        self.assertEqual(suite["schema"], "orcus-m10-benchmark-v2")
        self.assertFalse(suite["comparison_policy"]["physical_metrics_claimed"])

    def test_suite_is_deterministic_and_preserves_distinct_evidence_classes(self):
        first = run_benchmark_suite()
        second = run_benchmark_suite()
        self.assertEqual(first, second)
        m8_baseline = next(
            row for row in first["benchmark_rows"]
            if row["configuration"] == "baseline"
            and row["workload"] == "M8" and row["sequence"] == 10
        )
        self.assertEqual(m8_baseline["modeled_cycles"], 27_266)
        self.assertEqual(m8_baseline["reported_cycles"], 35_510)
        self.assertEqual(m8_baseline["receipt_error_cycles"], 0)
        self.assertEqual(m8_baseline["cycle_basis"], "sum of eight recorded RTL subpackage receipts")
        self.assertEqual(first["m8_receipt_reconciliation"]["rtl_receipt_cycles"], 35_510)
        self.assertIn("architectural model", m8_baseline["evidence_class"])

    def test_competitive_framework_keeps_vendor_boundaries_explicit(self):
        framework = run_benchmark_suite()["competitive_reference_framework"]
        self.assertIn("NVIDIA H100 SXM", framework)
        self.assertIn("Google TPU7x Ironwood", framework)
        self.assertIn("AWS Trainium3", framework)
        self.assertIn("Cerebras WSE-3", framework)
        for item in framework.values():
            self.assertTrue(item["memory"])
            self.assertTrue(item["published_bandwidth"])
            self.assertTrue(item["boundary"])
            self.assertTrue(item["source"])


if __name__ == "__main__":
    unittest.main()

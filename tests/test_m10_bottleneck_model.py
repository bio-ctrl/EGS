"""M10.2 byte-accounting, receipt-calibration and Roofline tests."""
from __future__ import annotations

import unittest

from orcus.m10_bottleneck_model import (
    model_workload,
    workload_m53,
    workload_m6,
    workload_m8,
)


class M10BottleneckModelTests(unittest.TestCase):
    def test_m53_byte_counts_and_exact_cycle_receipt(self):
        result = model_workload(workload_m53(), tile_count=16)
        self.assertEqual(result["dense"]["a_words"], 12)
        self.assertEqual(result["dense"]["b_words"], 2)
        self.assertEqual(result["dense"]["result_values"], 12)
        self.assertEqual(result["bytes"]["host_to_a_scratchpad"], 48)
        self.assertEqual(result["bytes"]["host_to_b_scratchpad"], 8)
        self.assertEqual(result["bytes"]["result_fifo_to_host_data"], 48)
        self.assertEqual(result["bytes"]["result_fifo_to_host_metadata"], 48)
        self.assertEqual(result["bytes"]["result_fifo_to_host_total"], 96)
        self.assertEqual(result["cycles"]["host_load_model"], 390)
        self.assertEqual(result["cycles"]["compute_model"], 48)
        self.assertEqual(result["cycles"]["result_drain_model"], 154)
        self.assertEqual(result["cycles"]["total_model"], 592)
        self.assertTrue(result["cycles"]["communication_dominates_compute"])
        self.assertEqual(result["receipt"]["cycles"], 592)

    def test_m6_10x5x3_transaction_receipt_and_payload_bytes(self):
        result = model_workload(workload_m6(), tile_count=4)
        dense = result["dense"]
        self.assertEqual(dense["a_words"], 13)
        self.assertEqual(dense["b_words"], 10)
        self.assertEqual(dense["dispatches"], 6)
        self.assertEqual(dense["result_values"], 16)
        self.assertEqual(dense["host_write_transactions_modelled"], 161)
        self.assertEqual(result["receipt"]["host_write_transactions"], 161)
        self.assertEqual(result["bytes"]["host_to_a_scratchpad"], 52)
        self.assertEqual(result["bytes"]["host_to_b_scratchpad"], 40)
        self.assertEqual(result["bytes"]["result_fifo_to_host_total"], 128)
        self.assertEqual(result["bytes"]["host_requantization_activation_repack"], 8)

    def test_m8_transformer_receipt_and_host_resident_kv_traffic(self):
        result = model_workload(workload_m8(), tile_count=4)
        self.assertEqual(result["receipt"]["cycles"], 35510)
        self.assertEqual(result["receipt"]["host_write_transactions"], 4990)
        self.assertEqual(result["dense"]["a_words"], 144)
        self.assertEqual(result["dense"]["b_words"], 440)
        self.assertEqual(result["dense"]["result_values"], 820)
        self.assertEqual(result["dense"]["macs"], 7400)
        self.assertEqual(result["dense"]["ops_two_per_mac"], 14800)
        self.assertEqual(result["dense"]["host_write_transactions_modelled"], 4990)
        kv = result["kv_cache"]
        self.assertEqual(kv["append_elements"], 200)
        self.assertEqual(kv["read_elements"], 1100)
        self.assertEqual(kv["logical_append_bytes"], 100)
        self.assertEqual(kv["logical_read_bytes"], 550)
        self.assertEqual(kv["packed_append_bytes"], 160)
        self.assertEqual(kv["packed_read_bytes"], 880)
        self.assertEqual(result["bytes"]["host_to_b_scratchpad"], 1760)
        self.assertEqual(result["bytes"]["host_requantization_activation_repack"], 1040)
        self.assertEqual(result["bytes"]["result_fifo_to_host_total"], 6560)
        self.assertAlmostEqual(result["arithmetic_intensity_ops_per_byte"]["host_to_array"], 14800 / 2336)
        self.assertAlmostEqual(result["arithmetic_intensity_ops_per_byte"]["host_to_array_plus_fifo_drain"], 14800 / 8896)

    def test_bus_width_and_latency_sensitivity_are_monotonic(self):
        baseline = model_workload(workload_m53(), tile_count=16)
        faster = model_workload(
            workload_m53(), tile_count=16,
            host_bus_width_bytes=8, host_bus_latency_cycles=2)
        self.assertEqual(faster["cycles"]["host_load_model"], 313)
        self.assertEqual(faster["cycles"]["result_drain_model"], 106)
        self.assertLess(faster["cycles"]["total_model"], baseline["cycles"]["total_model"])

    def test_tile_scaling_exposes_communication_roofline(self):
        one = model_workload(workload_m53(), tile_count=1)
        sixteen = model_workload(workload_m53(), tile_count=16)
        thirty_two = model_workload(workload_m53(), tile_count=32)
        self.assertEqual(one["cycles"]["compute_model"], 228)
        self.assertEqual(sixteen["cycles"]["compute_model"], 48)
        self.assertLess(thirty_two["cycles"]["compute_model"], 48)
        self.assertTrue(one["cycles"]["communication_dominates_compute"])
        self.assertTrue(sixteen["cycles"]["communication_dominates_compute"])
        self.assertGreater(one["cycles"]["compute_starvation_fraction_if_overlap"], 0.0)

    def test_optional_intertile_forwarding_is_hypothetical_and_reduces_host_b(self):
        host_only = model_workload(workload_m6(), tile_count=4)
        forwarded = model_workload(
            workload_m6(), tile_count=4, intertile_forwarding=True)
        self.assertEqual(host_only["bytes"]["intertile_activation_forward"], 0)
        self.assertEqual(forwarded["bytes"]["intertile_activation_forward"], 8)
        self.assertEqual(
            forwarded["bytes"]["host_to_b_after_optional_forwarding"],
            host_only["bytes"]["host_to_b_scratchpad"] - 8)
        self.assertGreater(forwarded["cycles"]["intertile_forward_model"], 0)

    def test_invalid_parameters_rejected(self):
        with self.assertRaises(ValueError):
            model_workload(workload_m53(), tile_count=0)
        with self.assertRaises(ValueError):
            model_workload(workload_m53(), host_bus_width_bytes=0)
        with self.assertRaises(ValueError):
            model_workload(workload_m53(), host_bus_latency_cycles=-1)


if __name__ == "__main__":
    unittest.main()

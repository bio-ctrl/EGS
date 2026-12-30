# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
"""Evidence classification and arithmetic tests for the M11.6 cloud receipt harness."""
from __future__ import annotations
import unittest
from benchmarks.orcus_m11_6_cloud_fpga import validate


class M116CloudReceiptTests(unittest.TestCase):
    def _base(self):
        return {
            "platform": "AWS EC2 F2",
            "device": "F2 VU47P",
            "toolchain": "Vivado 2025.2",
            "source_commit": "abc123",
            "workload_id": "M8-seq256",
            "input_sha256": "0" * 64,
            "evidence_class": "SOURCE_ONLY",
        }

    def test_source_only_never_reports_measured_throughput(self):
        result = validate(self._base())
        self.assertIsNone(result["throughput_tokens_per_second"])
        self.assertIsNone(result["latency_ms_per_token"])

    def test_live_runtime_uses_measured_elapsed_time(self):
        receipt = self._base()
        receipt.update({
            "evidence_class": "LIVE_RUNTIME",
            "elapsed_seconds": 2.0,
            "tokens_completed": 20,
            "raw_log_sha256": "1" * 64,
        })
        result = validate(receipt)
        self.assertEqual(result["throughput_tokens_per_second"], 10.0)
        self.assertEqual(result["latency_ms_per_token"], 100.0)

    def test_live_runtime_requires_raw_log_hash(self):
        receipt = self._base()
        receipt.update({"evidence_class": "LIVE_RUNTIME", "elapsed_seconds": 1.0, "tokens_completed": 1})
        with self.assertRaises(ValueError):
            validate(receipt)

    def test_unknown_evidence_class_is_rejected(self):
        receipt = self._base()
        receipt["evidence_class"] = "ESTIMATED_BENCHMARK"
        with self.assertRaises(ValueError):
            validate(receipt)


if __name__ == "__main__":
    unittest.main()

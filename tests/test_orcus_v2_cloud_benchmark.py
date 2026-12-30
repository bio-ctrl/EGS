# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Unit tests for evidence-gated ORCUS cloud benchmark report generation."""
import unittest
from orcus.m11_cloud_benchmark import build_report, validate_record

SHA40="a"*40
SHA64="b"*64

def record(version, evidence="runtime", elapsed=1_000_000_000, tokens=100):
    return {
        "version":version,"platform":"AWS F2 test fixture","evidence_class":evidence,
        "source_sha":SHA40,"workload_id":"M8-transformer","workload_sha256":SHA64,
        "precision":"INT4","sequence_length":256,"batch_size":1,
        "tokens_completed":tokens,"cycles":123456,"elapsed_ns":elapsed if evidence=="runtime" else None,
        "kv_spill_bytes":0,"kv_spill_class":"measured" if evidence=="runtime" else "modeled",
    }

class CloudBenchmarkTests(unittest.TestCase):
    def test_runtime_metrics_and_matched_comparison(self):
        report=build_report([record("ORCUS v1",tokens=100),record("ORCUS v2",elapsed=500_000_000,tokens=100)],"c"*64)
        self.assertIn("100.000",report)
        self.assertIn("200.000",report)
        self.assertIn("throughput ratio 2.0000×",report)
        self.assertIn("latency ratio 2.0000×",report)

    def test_simulation_never_becomes_measured_throughput(self):
        report=build_report([record("ORCUS v2","simulation",None,100)])
        self.assertIn("| 123456 | — | — | 0 | modeled |",report)
        self.assertIn("No matched v1/v2 runtime pairs",report)

    def test_non_runtime_elapsed_time_is_rejected(self):
        row=record("ORCUS v2","simulation",None)
        row["elapsed_ns"]=100
        with self.assertRaises(ValueError):
            validate_record(row)

    def test_runtime_requires_elapsed_time(self):
        row=record("ORCUS v2")
        row["elapsed_ns"]=None
        with self.assertRaises(ValueError):
            validate_record(row)

if __name__=="__main__": unittest.main()

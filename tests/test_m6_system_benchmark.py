"""M6.4 system benchmark packaging and metric integrity tests."""
from __future__ import annotations

import os
import unittest
import tempfile
from pathlib import Path

from orcus.model_compiler import DenseLayer, Network
from orcus.system_benchmark import run_system_benchmark


class SystemBenchmarkTests(unittest.TestCase):
    def test_compile_runtime_benchmark_and_package_manifest(self):
        network = Network(
            name="benchmark-8x4",
            layers=(
                DenseLayer(
                    "hidden",
                    (
                        (1, -2, 3, -4, 5, -6, 7, -8),
                        (-1, 2, -3, 4, -5, 6, -7, 1),
                        (3, 1, -2, 4, -1, 5, -3, 2),
                        (0, 1, 2, 3, 4, 5, 6, 7),
                    ),
                    multiplier=1,
                    shift=2,
                ),
                DenseLayer(
                    "output",
                    (
                        (1, -1, 2, -2),
                        (-2, 2, -1, 1),
                    ),
                    multiplier=1,
                    shift=1,
                ),
            ),
        )
        samples = (
            (1, -2, 3, -4, 5, -6, 7, -8),
            (-8, 7, -6, 5, -4, 3, -2, 1),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = run_system_benchmark(
                network,
                samples,
                directory,
                source_commit=os.environ.get("GITHUB_SHA", "local-test"),
            )
            root = Path(directory)
            self.assertEqual(report["status"], "PASS")
            self.assertTrue(report["golden_match"])
            self.assertGreater(report["wall_clock"]["compile_seconds"], 0)
            self.assertGreater(report["wall_clock"]["rtl_runtime_seconds"], 0)
            metrics = report["simulated_execution"]
            self.assertEqual(metrics["sample_count"], 2)
            self.assertEqual(metrics["host_write_transactions"], 76)
            self.assertEqual(metrics["dispatches"], 4)
            self.assertEqual(metrics["result_pops"], 12)
            self.assertTrue((root / "system_benchmark.json").is_file())
            self.assertTrue((root / "runtime_report.json").is_file())
            self.assertTrue((root / "system_manifest.json").is_file())
            self.assertTrue((root / "compiled" / "manifest.json").is_file())
            self.assertTrue((root / "rtl-runtime" / "results.json").is_file())


if __name__ == "__main__":
    unittest.main()

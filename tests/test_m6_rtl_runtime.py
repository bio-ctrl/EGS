"""End-to-end execution of compiled M6 command IR on the unchanged 2x2 RTL."""
from __future__ import annotations

import json
import os
import unittest

from orcus.model_compiler import DenseLayer, Network, compile_network
from orcus.rtl_runtime import run_compiled_package


def sample_network() -> Network:
    return Network(
        name="runtime-10x5x3",
        layers=(
            DenseLayer(
                name="hidden",
                weights=(
                    (1, -2, 3, -4, 5, -6, 7, -8, 2, -1),
                    (-1, 2, -3, 4, -5, 6, -7, 1, -2, 3),
                    (3, 1, -2, 4, -1, 5, -3, 2, 6, -4),
                    (0, 1, 2, 3, 4, 5, 6, 7, -8, -7),
                    (-8, -7, -6, -5, -4, -3, -2, -1, 0, 1),
                ),
                multiplier=1,
                shift=1,
                relu=True,
            ),
            DenseLayer(
                name="output",
                weights=(
                    (1, -1, 2, -2, 3),
                    (-2, 2, -1, 1, -3),
                    (3, 1, 0, -1, 2),
                ),
                multiplier=1,
                shift=2,
                relu=True,
            ),
        ),
    )


class M6RuntimeTests(unittest.TestCase):
    def test_compiled_schedule_executes_on_four_tile_rtl(self):
        network = sample_network()
        samples = (
            (1, -2, 3, -4, 5, -6, 7, -8, 2, -1),
            (-8, 7, -6, 5, -4, 3, -2, 1, 0, -1),
        )
        package = compile_network(network, samples, source_commit=os.environ.get("GITHUB_SHA", "local-test"))
        report = run_compiled_package(package, output_dir="/tmp/orcus-m6-compiler")
        print("M6_RUNTIME_RESULT " + json.dumps(report["metrics"], sort_keys=True))
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["expected_dispatches"], 6)
        self.assertEqual(report["expected_results"], 16)
        self.assertEqual(report["metrics"]["dispatches"], 6)
        self.assertEqual(report["metrics"]["results"], 16)
        self.assertEqual(report["metrics"]["weight_words"], 13)
        self.assertEqual(report["metrics"]["activation_words"], 10)
        self.assertEqual(report["metrics"]["host_writes"], 161)
        self.assertGreater(report["metrics"]["cycles"], 0)
        self.assertEqual(len(report["layers"]), 2)
        self.assertTrue(all(layer["golden_match"] for layer in report["layers"]))

    def test_second_network_shape_8x8x4(self):
        weights1 = tuple(
            tuple(((output * 3 + lane * 2) % 16) - 8 for lane in range(8))
            for output in range(8)
        )
        weights2 = tuple(
            tuple(((output * 5 + lane * 3 + 1) % 16) - 8 for lane in range(8))
            for output in range(4)
        )
        network = Network(
            name="runtime-8x8x4",
            layers=(
                DenseLayer("hidden", weights1, multiplier=1, shift=2, relu=True),
                DenseLayer("output", weights2, multiplier=1, shift=3, relu=True),
            ),
        )
        samples = (
            (7, -8, 6, -7, 5, -6, 4, -5),
            (-1, 2, -3, 4, -5, 6, -7, 0),
        )
        package = compile_network(network, samples, source_commit=os.environ.get("GITHUB_SHA", "local-test"))
        report = run_compiled_package(package, output_dir="/tmp/orcus-m6-compiler/second-model")
        print("M6_RUNTIME_SECOND_MODEL " + json.dumps(report["metrics"], sort_keys=True))
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["expected_dispatches"], 6)
        self.assertEqual(report["expected_results"], 24)
        self.assertEqual(report["metrics"]["weight_words"], 12)
        self.assertEqual(report["metrics"]["activation_words"], 6)
        self.assertEqual(report["metrics"]["host_writes"], 144)
        self.assertTrue(all(layer["golden_match"] for layer in report["layers"]))


if __name__ == "__main__":
    unittest.main()

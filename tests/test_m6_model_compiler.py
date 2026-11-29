"""M6.1 compiler schema, packing, deterministic IR, and golden-oracle tests."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from orcus.model_compiler import (
    DenseLayer,
    Network,
    compile_network,
    pack_int4,
    unpack_int4,
    validate_network,
    write_package,
)
from orcus.quantized_mlp import run_int4_mlp
from orcus.memory_planner import analyze_package


class ModelCompilerTests(unittest.TestCase):
    def setUp(self):
        self.network = Network(
            name="two-layer-10x5x3",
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
        self.samples = (
            (1, -2, 3, -4, 5, -6, 7, -8, 2, -1),
            (-8, 7, -6, 5, -4, 3, -2, 1, 0, -1),
        )

    def test_pack_unpack_all_signed_int4_values(self):
        values = (-8, -7, -1, 0, 1, 2, 6, 7)
        self.assertEqual(unpack_int4(pack_int4(values)), values)
        self.assertEqual(unpack_int4(pack_int4(values[:3]), 3), values[:3])

    def test_compile_shapes_golden_and_weight_stationary_schedule(self):
        package = compile_network(self.network, self.samples, source_commit="test-sha")
        self.assertEqual(package["schema"], "orcus-m6-compiler-package-v1")
        self.assertEqual(package["metrics"]["layer_count"], 2)
        self.assertEqual(package["metrics"]["sample_count"], 2)
        self.assertEqual(package["metrics"]["weight_group_count"], 3)
        self.assertEqual(package["metrics"]["dispatch_count"], 6)
        self.assertEqual(package["metrics"]["max_k_rows"], 2)
        self.assertEqual(package["metrics"]["a_weight_load_words"], 13)

        # Every output group loads weights once, then reuses them for both samples.
        a_loads = [item for item in package["schedule"] if item["op"] == "LOAD_A"]
        self.assertEqual(len(a_loads), 13)
        self.assertTrue(all("sample" not in item for item in a_loads))
        dispatches = [item for item in package["schedule"] if item["op"] == "DISPATCH"]
        self.assertEqual(len({item["command_tag"] for item in dispatches}), 6)
        self.assertEqual([item["command_tag"] for item in dispatches], list(range(1, 7)))

        for sample, result in zip(self.samples, package["golden"]):
            oracle = run_int4_mlp(
                [layer.weights for layer in self.network.layers],
                sample,
                [(layer.multiplier, layer.shift) for layer in self.network.layers],
            )
            self.assertEqual(
                [layer["raw_accumulators"] for layer in result["layers"]],
                [list(layer.raw_accumulators) for layer in oracle.layer_results],
            )
            self.assertEqual(
                [layer["activations"] for layer in result["layers"]],
                [list(layer.activations) for layer in oracle.layer_results],
            )

        broadcasts = [item for item in package["schedule"] if item["op"] == "BROADCAST_B"]
        self.assertTrue(all(item["tile_mask"] == 0xF for item in broadcasts))
        self.assertEqual(package["weight_groups"][-1]["active_tile_mask"], 0x7)

    def test_memory_plan_and_host_transaction_accounting(self):
        package = compile_network(self.network, self.samples)
        plan = analyze_package(package)
        self.assertTrue(plan["schedule_valid"])
        self.assertEqual(plan["tile_count"], 4)
        self.assertEqual(plan["a_weight_words"], 13)
        self.assertEqual(plan["b_activation_broadcast_words"], 10)
        self.assertEqual(plan["dispatches"], 6)
        self.assertEqual(plan["result_pops"], 16)
        self.assertEqual(plan["host_write_transactions"], 161)
        self.assertAlmostEqual(plan["tile_slot_utilization"], 16 / 24)
        self.assertEqual(package["metrics"]["host_write_transactions"], 161)

    def test_memory_planner_rejects_invalid_broadcast_mask(self):
        package = compile_network(self.network, self.samples)
        corrupted = copy.deepcopy(package)
        first_b = next(item for item in corrupted["schedule"] if item["op"] == "BROADCAST_B")
        first_b["tile_mask"] = 0x1
        with self.assertRaisesRegex(ValueError, "B broadcast row"):
            analyze_package(corrupted)

    def test_memory_planner_rejects_invalid_a_row(self):
        package = compile_network(self.network, self.samples)
        corrupted = copy.deepcopy(package)
        first_a = next(item for item in corrupted["schedule"] if item["op"] == "LOAD_A")
        first_a["row"] = 511
        with self.assertRaisesRegex(ValueError, "A write row"):
            analyze_package(corrupted)

    def test_compile_is_deterministic(self):
        first = compile_network(self.network, self.samples, source_commit="abc")
        second = compile_network(self.network, self.samples, source_commit="abc")
        self.assertEqual(first, second)

    def test_package_manifest_hashes(self):
        package = compile_network(self.network, self.samples, source_commit="abc")
        with tempfile.TemporaryDirectory() as directory:
            manifest = write_package(package, directory)
            self.assertEqual(set(manifest["files"]), {
                "model.json", "inputs.json", "golden.json",
                "weight_groups.json", "schedule.json", "metrics.json", "memory_plan.json",
            })
            on_disk = json.loads((Path(directory) / "manifest.json").read_text())
            self.assertEqual(on_disk["model_sha256"], package["model_sha256"])
            self.assertTrue((Path(directory) / "schedule.json").is_file())

    def test_rejects_incompatible_layers(self):
        invalid = Network(
            name="bad-shape",
            layers=(
                DenseLayer("first", ((1, 2, 3), (2, 3, 4))),
                DenseLayer("second", ((1, 2, 3),)),
            ),
        )
        with self.assertRaisesRegex(ValueError, "does not match previous output width"):
            validate_network(invalid)

    def test_rejects_k_dimension_beyond_scratchpad_capacity(self):
        oversized = Network(
            name="too-wide",
            layers=(DenseLayer("wide", (tuple([1] * 4097),)),),
        )
        with self.assertRaisesRegex(ValueError, "hardware limit is 512 rows"):
            validate_network(oversized)

    def test_rejects_non_int4_weight(self):
        invalid = Network(name="bad-weight", layers=(DenseLayer("layer", ((8, 0),)),))
        with self.assertRaisesRegex(ValueError, "signed INT4"):
            validate_network(invalid)


if __name__ == "__main__":
    unittest.main()

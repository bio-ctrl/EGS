# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Rev 1.5.3 INT4 layer-chain descriptor compiler regressions."""
from __future__ import annotations

import unittest

from orcus.orcus_v2_golden import (
    decode_descriptor_v2,
    execute_int4_layer_chain,
    compile_int4_chain_descriptors_v2,
)


def _weights(rows: int, columns: int, seed: int):
    return tuple(
        tuple(((seed + out * 5 + feature * 3) % 16) - 8
              for feature in range(columns))
        for out in range(rows)
    )


def _case(name: str):
    if name == "M5.3":
        activations = (-4, 3, 7, -2, 1, -6, 5, 2)
        layers = (
            (_weights(8, 8, 3), 1 << 30, 30, False),
            (_weights(4, 8, 9), 1 << 30, 30, True),
        )
    elif name == "M6":
        activations = (-4, 3, 7, -2, 1, -6, 5, 2, -1, 4)
        layers = (
            (_weights(5, 10, 5), 1 << 30, 30, False),
            (_weights(3, 5, 11), 1 << 30, 30, True),
        )
    else:
        raise AssertionError(name)
    return activations, layers


class OrcusV2LayerChainCompilerTests(unittest.TestCase):
    def _assert_program(self, name: str):
        activations, layers = _case(name)
        compiled = compile_int4_chain_descriptors_v2(
            activations, layers, output_iova=0x120000, tag_base=0x5200,
        )
        expected_layers = execute_int4_layer_chain(activations, layers)

        self.assertEqual(
            tuple(record["expected_output"] for record in compiled["layers"]),
            expected_layers,
        )
        self.assertEqual(compiled["final_output"], expected_layers[-1])
        self.assertLessEqual(compiled["bank0_used_bytes"], 576)
        self.assertLessEqual(compiled["bank1_end_address"], 4096)
        self.assertEqual(compiled["bank1_used_bytes"],
                         compiled["bank1_end_address"] - 2048)

        decoded = [decode_descriptor_v2(word)
                   for word in compiled["descriptor_words"]]
        self.assertEqual(
            [entry["opcode"] for entry in decoded],
            [entry["opcode"] for entry in compiled["descriptors"]],
        )
        tags = [entry["descriptor_tag"] for entry in decoded]
        self.assertEqual(tags, list(range(0x5200, 0x5200 + len(tags))))

        # Both workloads tile output channels by four, then requantize,
        # stage the packed activation into each next-layer tile operand slot,
        # and finally execute the next layer and final output egress.
        opcodes = [entry["opcode"] for entry in decoded]
        self.assertEqual(opcodes, [0x02, 0x02, 0x09,
                                   0x03, 0x03, 0x03, 0x03,
                                   0x02, 0x09, 0x08])
        self.assertEqual(decoded[0]["length"], 2 if name == "M6" else 1)
        self.assertEqual(decoded[1]["tile_mask"], 0xF if name == "M5.3" else 0x1)
        self.assertEqual(decoded[2]["length"], 8 if name == "M5.3" else 5)
        self.assertEqual(decoded[-2]["length"], 4 if name == "M5.3" else 3)

        stage_records = [item for item in compiled["descriptors"]
                         if item["kind"] == "activation_stage"]
        self.assertEqual(len(stage_records), 4)
        self.assertEqual({item["tile"] for item in stage_records}, {0, 1, 2, 3})
        for item in stage_records:
            self.assertEqual(item["source_address"],
                             compiled["layers"][0]["output_base"])
            self.assertEqual(
                item["expected_word"],
                compiled["layers"][0]["expected_packed_words"][item["k_row"]],
            )
            descriptor = decode_descriptor_v2(item["descriptor"])
            self.assertEqual(descriptor["slots"][0], (0, item["source_address"]))
            self.assertEqual(descriptor["slots"][1], (0, item["destination_address"]))
            self.assertEqual(descriptor["op_arg0"], item["tile"])

        for address, _word in compiled["bank0_init"]:
            self.assertGreaterEqual(address, 0)
            self.assertLess(address + 4, 576)
            self.assertEqual(address & 3, 0)

        # Every Bank-1 initialization write and every local descriptor span
        # remains within the frozen 2-KiB working region.
        for address, _word in compiled["bank1_init"]:
            self.assertGreaterEqual(address, 2048)
            self.assertLess(address + 4, 4096)
            self.assertEqual(address & 3, 0)
        for item, descriptor in zip(compiled["descriptors"], decoded):
            for slot_index, (space, address) in enumerate(descriptor["slots"]):
                if space == 0 and address:
                    if item["opcode"] == 0x02 and slot_index == 0:
                        self.assertGreaterEqual(address, 0)
                        self.assertLess(address, 576)
                    else:
                        self.assertGreaterEqual(address, 2048)
                        self.assertLess(address, 4096)

        # The final descriptor is the sole external writeback operation.
        self.assertEqual(decoded[-1]["opcode"], 0x08)
        self.assertEqual(decoded[-1]["slots"][1], (1, 0x120000))
        self.assertEqual(compiled["final_output_words"],
                         compiled["layers"][-1]["expected_packed_words"])

    def test_m53_8_to_8_to_4_descriptor_program(self):
        self._assert_program("M5.3")

    def test_m6_10_to_5_to_3_descriptor_program(self):
        self._assert_program("M6")

    def test_rejects_invalid_int4_input(self):
        with self.assertRaises(ValueError):
            compile_int4_chain_descriptors_v2((8, 0), ((_weights(1, 2, 1), 1, 0, False),))

    def test_rejects_bank0_overflow(self):
        activations = (1,) * 8
        # Many output groups deliberately exceed the fixed 576-byte weight bank.
        layers = ((_weights(160, 8, 1), 1 << 30, 30, False),)
        with self.assertRaises(ValueError):
            compile_int4_chain_descriptors_v2(activations, layers)


if __name__ == "__main__":
    unittest.main()

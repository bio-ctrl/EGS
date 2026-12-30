# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Rev 1.5.4 descriptor contract checks for input ingress and multi-head context spans."""
from __future__ import annotations

import unittest

from orcus.orcus_v2_golden import (
    decode_descriptor_v2,
    assemble_int4_features_v2,
    encode_descriptor_v2,
    validate_descriptor_v2,
)


class Rev154DescriptorTests(unittest.TestCase):
    def test_input_token_load_targets_bank1_and_uses_iova_source(self):
        word = encode_descriptor_v2(
            0x0C, 0, 128,
            ((1, 0x100000), (0, 2048), (0, 0), (0, 0)),
            descriptor_tag=0xC001,
        )
        decoded = decode_descriptor_v2(word)
        self.assertEqual(decoded["opcode"], 0x0C)
        self.assertEqual(decoded["length"], 128)
        self.assertEqual(decoded["slots"], ((1, 0x100000), (0, 2048), (0, 0), (0, 0)))

    def test_input_token_load_cannot_escape_bank1(self):
        with self.assertRaises(ValueError):
            validate_descriptor_v2(
                0x0C, 0, 2, 0, 0, 1,
                ((1, 0x1000), (0, 4092), (0, 0), (0, 0)),
            )


    def test_rev155_assembly_descriptor_offsets_and_overlap(self):
        word = encode_descriptor_v2(
            0x0D, 3, 7,
            ((0, 2048), (0, 2088), (0, 0), (0, 0)),
            op_arg0=5, descriptor_tag=0xD155,
        )
        decoded = decode_descriptor_v2(word)
        self.assertEqual(decoded["opcode"], 0x0D)
        self.assertEqual(decoded["tile_mask"], 3)
        self.assertEqual(decoded["op_arg0"], 5)
        self.assertEqual(
            assemble_int4_features_v2(
                (0x76543210, 0xFEDCBA98), (0x11111111, 0x22222222),
                source_offset=3, destination_offset=5, feature_count=7,
            ),
            (0x54311111, 0x22229876),
        )
        with self.assertRaises(ValueError):
            validate_descriptor_v2(
                0x0D, 3, 7, 5, 0, 0xD156,
                ((0, 2048), (0, 2052), (0, 0), (0, 0)),
            )

    def test_context_second_head_span_includes_feature_offset(self):
        # Head 1 owns features 5..9; the destination span must cover all ten
        # features, not only this head's five-lane local result.
        validate_descriptor_v2(
            0x0B, 0, 10, 5, 1, 0xB002,
            ((0, 2048), (0, 6144), (0, 2080), (0, 0)),
            flags=0b010,
        )

    def test_context_feature_interval_cannot_overrun_sixteen_lanes(self):
        with self.assertRaises(ValueError):
            validate_descriptor_v2(
                0x0B, 0, 10, 5, 1, 0xB003,
                ((0, 2048), (0, 6144), (0, 2080), (0, 0)),
                flags=0b110,
            )


if __name__ == "__main__":
    unittest.main()

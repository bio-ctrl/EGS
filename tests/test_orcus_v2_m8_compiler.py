# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""M8 Rev 1.5.7 descriptor compiler and 1-KiB Bank-1 liveness tests."""
from __future__ import annotations

import unittest

from orcus.orcus_v2_golden import (
    M8_BANK1_WORKING_BYTES, decode_descriptor_v2, compile_m8_block_descriptors_v2,
)
from orcus.transformer_block import TransformerBlock


def _identity(width: int = 16):
    return tuple(tuple(1 if row == col else 0 for col in range(width))
                 for row in range(width))


def _block(hidden: int = 16) -> TransformerBlock:
    return TransformerBlock(
        name="M8-REV157-IDENTITY",
        num_heads=2,
        q_weights=_identity(),
        k_weights=_identity(),
        v_weights=_identity(),
        ffn1_weights=_identity(hidden) if hidden == 16 else
            tuple(tuple(1 if row == col else 0 for col in range(16)) for row in range(hidden)),
        ffn2_weights=_identity() if hidden == 16 else
            tuple(tuple(1 if row == col else 0 for col in range(hidden)) for row in range(16)),
        projection_shift=1,
        score_shift=0,
        ffn1_shift=1,
        ffn2_shift=1,
        gamma_attn=(1,) * 16,
        gamma_ffn=(1,) * 16,
        causal=True,
    )


def _tokens(sequence: int):
    return tuple(tuple(((token * 3 + feature * 5) % 16) - 8
                       for feature in range(16))
                 for token in range(sequence))


class M8DescriptorCompilerTests(unittest.TestCase):
    def test_closed_loop_program_shapes_and_causal_prefixes(self):
        for sequence in (10, 64, 256):
            with self.subTest(sequence=sequence):
                compiled = compile_m8_block_descriptors_v2(_block(), _tokens(sequence))
                records = compiled["descriptors"]
                self.assertEqual(compiled["shape"]["sequence"], sequence)
                self.assertEqual(compiled["bank1_allocation_bytes"], 1024)
                self.assertLessEqual(compiled["bank1_scratch_peak_bytes"], M8_BANK1_WORKING_BYTES)
                self.assertLessEqual(compiled["bank0_weight_peak_bytes"], 576)
                self.assertEqual(compiled["forbidden_intermediate_bytes"], 0)
                self.assertEqual(compiled["forbidden_kv_bytes"], 0)
                self.assertEqual(compiled["host_boundary_plan"]["forbidden_intermediate_bytes"], 0)
                self.assertEqual(compiled["host_boundary_plan"]["forbidden_kv_bytes"], 0)
                self.assertEqual(sum(r["opcode"] == 0x06 for r in records), sequence)
                self.assertEqual(sum(r["opcode"] == 0x08 for r in records), sequence)
                qk_records = [r for r in records if r["opcode"] == 0x0E]
                context_records = [r for r in records if r["opcode"] == 0x0B]
                self.assertEqual(len(qk_records), 2 * sequence)
                self.assertEqual(len(context_records), 2 * sequence)
                self.assertEqual(sum(r["causal_prefix"] for r in qk_records),
                                 2 * (sequence * (sequence + 1) // 2))
                for record in records:
                    decoded = decode_descriptor_v2(record["descriptor"])
                    self.assertEqual(decoded["opcode"], record["opcode"])
                if sequence == 256:
                    self.assertEqual(compiled["kv_cache_bytes"], 4096)
                    self.assertEqual(compiled["host_boundary_plan"]["forbidden_intermediate_bytes"], 0)
                    self.assertEqual(compiled["host_boundary_plan"]["forbidden_kv_bytes"], 0)

    def test_bank1_static_layout_is_contiguous_and_within_one_kib(self):
        compiled = compile_m8_block_descriptors_v2(_block(), _tokens(10))
        spans = sorted((base, base + size) for base, size in compiled["bank1_layout"].values())
        self.assertEqual(spans[0][0], 2048)
        self.assertEqual(spans[-1][1], 3072)
        self.assertTrue(all(left[1] == right[0] for left, right in zip(spans, spans[1:])))
        self.assertEqual(sum(end - start for start, end in spans), 1024)

    def test_rejects_noncausal_and_non16_feature_models(self):
        noncausal = TransformerBlock(**{**_block().__dict__, "causal": False})
        with self.assertRaises(ValueError):
            compile_m8_block_descriptors_v2(noncausal, _tokens(10))
        narrow = TransformerBlock(
            name="NARROW", num_heads=2,
            q_weights=tuple(tuple(1 if i == j else 0 for j in range(8)) for i in range(8)),
            k_weights=tuple(tuple(1 if i == j else 0 for j in range(8)) for i in range(8)),
            v_weights=tuple(tuple(1 if i == j else 0 for j in range(8)) for i in range(8)),
            ffn1_weights=tuple(tuple(1 if i == j else 0 for j in range(8)) for i in range(8)),
            ffn2_weights=tuple(tuple(1 if i == j else 0 for j in range(8)) for i in range(8)),
            causal=True,
        )
        with self.assertRaises(ValueError):
            compile_m8_block_descriptors_v2(narrow, tuple((0,) * 8 for _ in range(10)))


if __name__ == "__main__":
    unittest.main()

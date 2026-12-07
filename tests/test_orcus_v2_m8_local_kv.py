# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""M8 local Bank-2/Bank-3 KV golden at the 10/64/256 sequence matrix."""
from __future__ import annotations

import unittest

from orcus.orcus_v2_golden import execute_m8_local_kv_v2
from orcus.transformer_block import TransformerBlock, run_transformer_golden


def workload(sequence: int):
    d_model, heads, hidden = 10, 2, 12
    q = tuple(tuple(((r * 3 + c * 2) % 9) - 4 for c in range(d_model))
              for r in range(d_model))
    k = tuple(tuple(((r * 5 + c) % 9) - 4 for c in range(d_model))
              for r in range(d_model))
    v = tuple(tuple(((r * 2 - c * 3) % 9) - 4 for c in range(d_model))
              for r in range(d_model))
    f1 = tuple(tuple(((r + c * 2) % 7) - 3 for c in range(d_model))
               for r in range(hidden))
    f2 = tuple(tuple(((r * 2 + c) % 7) - 3 for c in range(hidden))
               for r in range(d_model))
    tokens = tuple(
        tuple(((t * 3 + c * 2 + (t // 7)) % 9) - 4 for c in range(d_model))
        for t in range(sequence)
    )
    block = TransformerBlock(
        name=f"m8-d10-h2-s{sequence}-f12", num_heads=heads,
        q_weights=q, k_weights=k, v_weights=v,
        ffn1_weights=f1, ffn2_weights=f2,
        projection_shift=2, score_shift=0,
        ffn1_shift=3, ffn2_shift=4, causal=True,
    )
    return block, tokens


class M8LocalKVGoldenTests(unittest.TestCase):
    def test_local_kv_matches_inherited_m8_golden_at_all_sequence_lengths(self):
        for sequence in (10, 64, 256):
            with self.subTest(sequence=sequence):
                block, tokens = workload(sequence)
                local = execute_m8_local_kv_v2(block, tokens)
                reference = run_transformer_golden(block, tokens)

                for key in (
                    "q", "k", "v", "scores", "probabilities", "context",
                    "residual1", "norm1", "ffn1_raw", "ffn_hidden",
                    "ffn2_raw", "ffn_output", "residual2", "output",
                ):
                    self.assertEqual(local[key], reference[key], key)

                kv = local["kv_cache"]
                self.assertEqual(kv["placement"], "on-chip Bank-2 K / Bank-3 V")
                self.assertEqual(kv["committed_tokens"], sequence)
                self.assertEqual(kv["append_transactions"], sequence)
                self.assertEqual(kv["prefix_read_transactions"], 2 * sequence)
                self.assertEqual(kv["k_bytes"], sequence * 8)
                self.assertEqual(kv["v_bytes"], sequence * 8)
                self.assertEqual(kv["local_kv_bytes"], sequence * 16)
                self.assertEqual(kv["host_kv_bytes"], 0)
                self.assertEqual(kv["forbidden_kv_bytes"], 0)
                self.assertEqual(kv["forbidden_intermediate_bytes"], 0)
                self.assertTrue(kv["zero_spill"])

                trace = local["local_kv_trace"]
                self.assertEqual(len(trace["bank2_rows"]), sequence)
                self.assertEqual(len(trace["bank3_rows"]), sequence)
                self.assertEqual(len(trace["append"]), sequence)
                self.assertEqual(len(trace["prefix_read"]), sequence * 2)
                self.assertTrue(all(x["committed_after_both_beats"]
                                    for x in trace["append"]))
                self.assertTrue(all(-8 <= lane <= 7
                                    for row in trace["bank2_rows"] + trace["bank3_rows"]
                                    for lane in row))

                working = local["working_set"]
                self.assertLessEqual(working["resident_working_set_bytes"], 8192)
                self.assertEqual(working["capacity_bytes"], 8192)
                self.assertEqual(working["input_ingress_is_top_level_integrated"], False)
                self.assertEqual(working["allowed_input_ingress_bytes"], sequence * 8)

                boundary = local["host_boundary"]
                self.assertEqual(boundary["forbidden_intermediate_bytes"], 0)
                self.assertEqual(boundary["forbidden_kv_bytes"], 0)
                self.assertFalse(boundary["counter_overflow"])
                self.assertTrue(boundary["zero_spill"])

    def test_noncausal_block_rejected_by_m8_local_kv_profile(self):
        block, tokens = workload(10)
        noncausal = TransformerBlock(**{**block.__dict__, "causal": False})
        with self.assertRaisesRegex(ValueError, "requires causal attention"):
            execute_m8_local_kv_v2(noncausal, tokens)


if __name__ == "__main__":
    unittest.main()

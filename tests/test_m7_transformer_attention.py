"""M7 deterministic integer attention and Icarus golden regression."""
from __future__ import annotations

import os
import unittest

from orcus.attention_kernel import (
    AttentionBlock, compile_attention_block, integer_softmax_int4,
    run_attention_golden,
)
from orcus.model_compiler import compile_attention_block as compile_from_model_compiler
from orcus.rtl_runtime import run_attention_package


def workload(causal: bool = False):
    block = AttentionBlock(
        name="m7-attention-d4",
        q_weights=((1, 0, -1, 2), (0, 1, 2, -1), (2, -1, 0, 1), (-1, 2, 1, 0)),
        k_weights=((1, 1, 0, -1), (-1, 2, 1, 0), (0, -1, 2, 1), (2, 0, -1, 1)),
        v_weights=((1, -1, 1, 0), (0, 2, -1, 1), (-2, 1, 0, 1), (1, 0, 2, -1)),
        projection_shift=1, score_shift=1, causal=causal,
    )
    tokens = (
        (3, -2, 1, 4),
        (-1, 2, -3, 1),
        (2, 1, 0, -2),
        (-2, 3, 2, -1),
    )
    return block, tokens


class M7AttentionGoldenTests(unittest.TestCase):
    def test_integer_softmax_sums_exactly_and_masks_future(self):
        probabilities = integer_softmax_int4((4, 3, 9, -8), (True, True, False, True))
        self.assertEqual(sum(probabilities), 7)
        self.assertEqual(probabilities[2], 0)
        self.assertTrue(all(0 <= value <= 7 for value in probabilities))

    def test_causal_and_noncausal_oracles_are_deterministic(self):
        block, tokens = workload()
        plain = run_attention_golden(block, tokens)
        causal_block = AttentionBlock(**{**block.__dict__, "causal": True})
        causal = run_attention_golden(causal_block, tokens)
        self.assertEqual(plain, run_attention_golden(block, tokens))
        self.assertEqual(causal, run_attention_golden(causal_block, tokens))
        self.assertNotEqual(plain["probabilities_int4"], causal["probabilities_int4"])
        for row in causal["probabilities_int4"]:
            self.assertEqual(sum(row), 7)

    def test_compiler_and_memory_plan_are_deterministic(self):
        block, tokens = workload()
        package = compile_attention_block(block, tokens, source_commit="unit-test")
        self.assertEqual(package, compile_from_model_compiler(block, tokens, source_commit="unit-test"))
        self.assertTrue(package["memory_plan"]["schedule_valid"])
        self.assertEqual(package["memory_plan"]["projection_weight_words"], 12)
        self.assertEqual(package["memory_plan"]["sequence_length"], 4)
        self.assertGreater(package["memory_plan"]["naive_a_weight_words"],
                           package["memory_plan"]["a_weight_words"])

    def test_icarus_closed_loop_attention_matches_python_golden(self):
        block, tokens = workload(causal=True)
        package = compile_attention_block(block, tokens, source_commit=os.environ.get("GITHUB_SHA", "local-test"))
        report = run_attention_package(package, output_dir="/tmp/orcus-m7-attention")
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(report["golden_match"])
        self.assertEqual(report["context_int4"], package["golden"]["context_int4"])
        self.assertLess(report["stationary_a_weight_words"], report["naive_a_weight_words"])
        self.assertGreater(report["simulated_cycles"], 0)


if __name__ == "__main__":
    unittest.main()

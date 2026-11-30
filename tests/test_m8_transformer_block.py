"""M8 deterministic multi-head Transformer block golden and Icarus tests."""
from __future__ import annotations
import unittest
from orcus.transformer_block import TransformerBlock, compile_transformer_block, run_transformer_golden, rms_norm_int4
from orcus.model_compiler import compile_transformer_block as compile_from_model_compiler
from orcus.rtl_runtime import run_transformer_package

def workload():
    d_model, heads, hidden, sequence = 10, 2, 12, 10
    q = tuple(tuple(((r * 3 + c * 2) % 9) - 4 for c in range(d_model)) for r in range(d_model))
    k = tuple(tuple(((r * 5 + c) % 9) - 4 for c in range(d_model)) for r in range(d_model))
    v = tuple(tuple(((r * 2 - c * 3) % 9) - 4 for c in range(d_model)) for r in range(d_model))
    f1 = tuple(tuple(((r + c * 2) % 7) - 3 for c in range(d_model)) for r in range(hidden))
    f2 = tuple(tuple(((r * 2 + c) % 7) - 3 for c in range(hidden)) for r in range(d_model))
    tokens = tuple(tuple(((t * 3 + c * 2) % 9) - 4 for c in range(d_model)) for t in range(sequence))
    block = TransformerBlock(
        name="m8-d10-h2-s10-f12", num_heads=heads,
        q_weights=q, k_weights=k, v_weights=v, ffn1_weights=f1, ffn2_weights=f2,
        projection_shift=2, score_shift=0, ffn1_shift=3, ffn2_shift=4, causal=True)
    return block, tokens

class M8TransformerGoldenTests(unittest.TestCase):
    def test_integer_rmsnorm_is_deterministic_and_bounded(self):
        values = (7, -8, 4, -2, 1, 0, 3, -5, 2, -1)
        self.assertEqual(rms_norm_int4(values), rms_norm_int4(values))
        self.assertTrue(all(-8 <= x <= 7 for x in rms_norm_int4(values)))
        self.assertEqual(rms_norm_int4((0, 0, 0)), (0, 0, 0))

    def test_multihead_full_block_and_autoregressive_cache_trace(self):
        block, tokens = workload()
        result = run_transformer_golden(block, tokens)
        self.assertEqual(result["shape"], {
            "sequence": 10, "d_model": 10, "heads": 2, "head_dim": 5, "ffn_hidden": 12})
        self.assertEqual(len(result["output"]), 10)
        self.assertEqual(len(result["probabilities"]), 2)
        for head in result["probabilities"]:
            for query, row in enumerate(head):
                self.assertEqual(sum(row), 7)
                self.assertTrue(all(x == 0 for x in row[query + 1:]))
        self.assertEqual([x["cache_length"] for x in result["cache_trace"]], list(range(1, 11)))
        self.assertEqual(result["kv_cache"]["append_elements"], 200)

    def test_incremental_kv_cache_matches_full_prefix_recomputation(self):
        block, tokens = workload()
        golden = run_transformer_golden(block, tokens)
        self.assertTrue(golden["full_prefix_recompute_match"])
        self.assertEqual(golden["probabilities"], golden["full_prefix_recompute_probabilities"])
        self.assertEqual(golden["context"], golden["full_prefix_recompute_context"])
        self.assertEqual(golden["kv_cache"]["read_elements"], 1100)

    def test_compiler_tiles_dimensions_beyond_m7(self):
        block, tokens = workload()
        package = compile_transformer_block(block, tokens, source_commit="unit-test")
        self.assertEqual(package, compile_from_model_compiler(block, tokens, source_commit="unit-test"))
        plan = package["memory_plan"]
        self.assertTrue(plan["schedule_valid"])
        self.assertGreater(plan["feature_output_groups"], 1)
        self.assertGreater(plan["input_k_rows"], 1)
        self.assertEqual(plan["sequence_length"], 10)
        self.assertGreater(plan["kv_cache"]["tile_count"], 0)
        self.assertTrue(all(p["schedule_valid"] for p in plan["subpackages"].values()))

    def test_invalid_head_partition_rejected(self):
        block, tokens = workload()
        bad = TransformerBlock(**{**block.__dict__, "num_heads": 3})
        with self.assertRaisesRegex(ValueError, "divide d_model"):
            run_transformer_golden(bad, tokens)

    def test_closed_loop_icarus_transformer_block_matches_golden(self):
        block, tokens = workload()
        package = compile_transformer_block(block, tokens, source_commit="local-test")
        report = run_transformer_package(package, output_dir="/tmp/orcus-m8-transformer")
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(report["golden_match"])
        self.assertTrue(all(report["checks"].values()))
        self.assertEqual(report["output"], package["golden"]["output"])
        self.assertGreater(report["simulated_cycles"], 0)
        self.assertGreater(report["kv_cache"]["host_write_transactions_saved"], 0)
        self.assertEqual(report["kv_cache"]["tokens_projected_once"], 10)

if __name__ == "__main__":
    unittest.main()

import unittest

from orcus.quantized_mlp import (
    requantize_int4, run_int4_dense_layer, run_int4_mlp, signed_int4_dot,
)


class QuantizedMLPReferenceTests(unittest.TestCase):
    def test_signed_dot_product_and_extrema(self):
        self.assertEqual(signed_int4_dot([-8, 7, -8, 7], [-8, 7, 7, -8]),
                         64 + 49 - 56 - 56)
        self.assertEqual(signed_int4_dot([-8] * 8, [-8] * 8), 512)

    def test_requantization_rounds_ties_away_from_zero(self):
        self.assertEqual(requantize_int4(1, 1, 1, relu=False), 1)
        self.assertEqual(requantize_int4(-1, 1, 1, relu=False), -1)
        self.assertEqual(requantize_int4(3, 1, 1, relu=False), 2)
        self.assertEqual(requantize_int4(-3, 1, 1, relu=False), -2)

    def test_requantization_relu_and_saturation(self):
        self.assertEqual(requantize_int4(-100, 1, 0), 0)
        self.assertEqual(requantize_int4(100, 1, 0), 7)
        self.assertEqual(requantize_int4(-100, 1, 0, relu=False), -8)

    def test_dense_layer_returns_raw_and_quantized_outputs(self):
        layer = run_int4_dense_layer(
            [[1, 2, 3, 4], [-1, -2, -3, -4]],
            [1, 1, 1, 1], multiplier=1, shift=1,
        )
        self.assertEqual(layer.raw_accumulators, (10, -10))
        self.assertEqual(layer.activations, (5, 0))

    def test_two_layer_mlp_carries_quantized_activations(self):
        layers = (
            [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
            [[1, 1, 1, 1], [-1, -1, -1, -1]],
        )
        result = run_int4_mlp(layers, [2, 3, 4, 5], ((1, 0), (1, 1)))
        self.assertEqual(result.layer_results[0].raw_accumulators, (2, 3, 4, 5))
        self.assertEqual(result.layer_results[0].activations, (2, 3, 4, 5))
        self.assertEqual(result.layer_results[1].raw_accumulators, (14, -14))
        self.assertEqual(result.final_activations, (7, 0))

    def test_rejects_wrong_width_and_non_int4_values(self):
        with self.assertRaises(ValueError):
            signed_int4_dot([1, 2], [1])
        with self.assertRaises(ValueError):
            signed_int4_dot([8], [1])


if __name__ == "__main__":
    unittest.main()

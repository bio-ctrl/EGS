# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
"""Rev 1.5.6 SOFTMAX in-place/implicit-causal contract regression."""
import unittest
from orcus.orcus_v2_golden import encode_descriptor_v2, integer_softmax_int4, validate_descriptor_v2

class SoftmaxReuseTests(unittest.TestCase):
    def test_implicit_causal_mode_matches_all_valid_reference(self):
        scores = (7, 6, 4, 1, -2, -4, -8, 0, 2, 3)
        self.assertEqual(integer_softmax_int4(scores, implicit_causal_all_valid=True),
                         integer_softmax_int4(scores, (True,) * len(scores)))

    def test_inplace_causal_descriptor_accepts_exact_alias(self):
        d = encode_descriptor_v2(0x04, 0, 256, ((0,2048),(0,0),(0,2048),(0,0)), op_arg1=1, descriptor_tag=1)
        self.assertEqual(d & 0xFF, 0x04)

    def test_implicit_mode_rejects_partial_alias_and_nonzero_mask(self):
        with self.assertRaises(ValueError):
            validate_descriptor_v2(0x04,0,256,0,1,1,((0,2048),(0,0),(0,2052),(0,0)))
        with self.assertRaises(ValueError):
            validate_descriptor_v2(0x04,0,256,0,1,1,((0,2048),(0,2080),(0,2048),(0,0)))

if __name__ == '__main__': unittest.main()

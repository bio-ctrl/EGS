import unittest

from orcus.orcus_v2_golden import (
    BANK_BYTES, BANK_COUNT, TOTAL_LOCAL_BYTES, candidate_e_working_set,
    check_candidate_e_capacity, kv_bytes_for_sequence,
    require_frozen_numeric_contract,
)


class OrcusV2GoldenScaffoldTests(unittest.TestCase):
    def test_logical_memory_budget(self):
        self.assertEqual(BANK_COUNT, 4)
        self.assertEqual(BANK_BYTES, 2048)
        self.assertEqual(TOTAL_LOCAL_BYTES, 8192)

    def test_documented_sequence_256_working_set(self):
        ws = candidate_e_working_set(256)
        self.assertEqual(ws.kv_bytes, 4096)
        self.assertEqual(ws.total_bytes, 6208)
        self.assertTrue(ws.fits)

    def test_documented_sequence_lengths_fit_logical_capacity(self):
        for seq in (10, 64, 256):
            with self.subTest(seq=seq):
                self.assertTrue(check_candidate_e_capacity(seq))

    def test_negative_sequence_rejected(self):
        with self.assertRaises(ValueError):
            kv_bytes_for_sequence(-1)

    def test_unfrozen_numeric_contract_fails_closed(self):
        with self.assertRaises(NotImplementedError):
            require_frozen_numeric_contract()


if __name__ == "__main__":
    unittest.main()

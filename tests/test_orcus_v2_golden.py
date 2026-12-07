# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
import unittest

from orcus.attention_kernel import integer_softmax_int4 as m8_softmax
from orcus.model_compiler import pack_int4 as m6_pack_int4, unpack_int4 as m6_unpack_int4
from orcus.transformer_block import (
    TransformerBlock, rms_norm_int4 as m8_rms_norm,
    run_transformer_golden as m8_run_transformer_golden,
)
from orcus.orcus_v2_golden import (
    BANK_BYTES, BANK_COUNT, BANK_WORDS, BANK1_WORKING_BYTES, TOTAL_LOCAL_BYTES,
    HostBoundaryCounters, execute_int4_layer_chain,
    FourBankLocalSRAM, SameAddressCollisionError, WorkingSet,
    candidate_e_working_set, check_candidate_e_capacity, dot_int4,
    integer_softmax_int4, kv_bytes_for_sequence, m4_dot_width,
    pack_int4, require_complete_packet_contract, rms_norm_int4,
    round_divide_away, round_shift_away, signed_wrap, unpack_int4,
    run_transformer_v2_golden, global_word_address, decode_global_word_address,
    encode_activation_flit, decode_activation_flit, encode_dma_descriptor,
    decode_dma_descriptor, fixed_priority_grant, prove_contract_range_bounds,
    DESCRIPTOR_V2_BITS, encode_descriptor_v2, decode_descriptor_v2,
    validate_descriptor_v2, softmax_working_set_bytes, rmsnorm_working_set_bytes,
    requantize_accumulators_int4, saturating_residual_add_int4,
    attention_context_mix_int4, qk_score_int4, ring_stage_activation,
)


class OrcusV2GoldenTests(unittest.TestCase):
    def test_logical_memory_budget_and_working_set(self):
        self.assertEqual((BANK_COUNT, BANK_BYTES, BANK_WORDS, TOTAL_LOCAL_BYTES),
                         (4, 2048, 512, 8192))
        ws = candidate_e_working_set(256)
        self.assertEqual((ws.weights_bytes, ws.working_bytes, ws.kv_bytes, ws.total_bytes),
                         (576, 2048, 4096, 6720))
        self.assertTrue(ws.fits)
        self.assertEqual(ws.working_bytes, BANK1_WORKING_BYTES)
        self.assertTrue(all(check_candidate_e_capacity(n) for n in (10, 64, 256)))
        self.assertFalse(WorkingSet(kv_bytes=8193).fits)

    def test_signed_int4_packing_matches_inherited_m6(self):
        vectors = [(-8, -1, 0, 1, 7, 2, -3, 4), (7,), (-8, 7, -8)]
        for values in vectors:
            with self.subTest(values=values):
                word = pack_int4(values)
                self.assertEqual(word, m6_pack_int4(values))
                self.assertEqual(unpack_int4(word, len(values)), m6_unpack_int4(word, len(values)))
        self.assertEqual(pack_int4((1,)), 0x00000001)
        self.assertEqual(unpack_int4(0xF8F7F0FF), (-1, -1, 0, -1, 7, -1, -8, -1))

    def test_rounding_ties_away_from_zero(self):
        self.assertEqual(round_shift_away(5, 1), 3)
        self.assertEqual(round_shift_away(-5, 1), -3)
        self.assertEqual(round_shift_away(3, 1), 2)
        self.assertEqual(round_shift_away(-3, 1), -2)
        self.assertEqual(round_divide_away(5, 2), 3)
        self.assertEqual(round_divide_away(-5, 2), -3)
        self.assertEqual(round_divide_away(4, 3), 1)
        self.assertEqual(round_divide_away(-4, 3), -1)

    def test_softmax_matches_inherited_m7_m8_function(self):
        cases = [
            ((4, 3, 9, -8), (True, True, False, True)),
            ((0, 0, 0, 0), None),
            ((7, -1, 2, 5, 0), (True, False, True, True, True)),
            ((0, -8, -9), None),
        ]
        for scores, mask in cases:
            with self.subTest(scores=scores, mask=mask):
                got = integer_softmax_int4(scores, mask)
                self.assertEqual(got, m8_softmax(scores, mask))
                self.assertEqual(sum(got), 7)
                if mask is not None:
                    self.assertTrue(all(p == 0 for p, keep in zip(got, mask) if not keep))

    def test_rmsnorm_matches_inherited_m8_function(self):
        cases = [
            ((7, -8, 4, -2, 1, 0, 3, -5, 2, -1), ()),
            ((0, 0, 0), ()),
            ((-8, 7, 2, -3), (1, -2, 3, 4)),
        ]
        for values, gamma in cases:
            with self.subTest(values=values, gamma=gamma):
                self.assertEqual(rms_norm_int4(values, gamma), m8_rms_norm(values, gamma))

    def test_mathematical_dot_and_explicit_m4_width_precedent(self):
        self.assertEqual(dot_int4((-8, 7, -1), (7, -8, 3)), -115)
        self.assertEqual([m4_dot_width(n) for n in (4, 8, 16, 32)], [10, 11, 12, 13])
        self.assertEqual(signed_wrap(1 << 19, 20), -(1 << 19))
        self.assertEqual(signed_wrap(-(1 << 19) - 1, 20), (1 << 19) - 1)

    def test_four_independent_synchronous_banks(self):
        mem = FourBankLocalSRAM()
        self.assertIsNone(mem.cycle(0, write_enable=True, write_address=3, write_data=0x12345678))
        self.assertIsNone(mem.cycle(1, write_enable=True, write_address=3, write_data=0xAABBCCDD))
        self.assertEqual(mem.cycle(0, read_enable=True, read_address=3), 0x12345678)
        self.assertEqual(mem.cycle(1, read_enable=True, read_address=3), 0xAABBCCDD)
        # A disabled read holds its prior registered output.
        self.assertEqual(mem.cycle(0, read_enable=False, read_address=4), 0x12345678)
        # Independent-address 1R1W operation is permitted.
        self.assertEqual(mem.cycle(0, read_enable=True, read_address=3,
                                   write_enable=True, write_address=4,
                                   write_data=0xDEADBEEF), 0x12345678)
        self.assertEqual(mem.cycle(0, read_enable=True, read_address=4), 0xDEADBEEF)
        with self.assertRaises(SameAddressCollisionError):
            mem.cycle(0, read_enable=True, read_address=4,
                      write_enable=True, write_address=4, write_data=0)

    def test_bounds_and_invalid_inputs(self):
        with self.assertRaises(ValueError):
            kv_bytes_for_sequence(-1)
        with self.assertRaises(ValueError):
            kv_bytes_for_sequence(2, 0)
        with self.assertRaises(ValueError):
            pack_int4((8,))
        with self.assertRaises(ValueError):
            unpack_int4(-1)
        with self.assertRaises(ValueError):
            FourBankLocalSRAM().cycle(4)
        with self.assertRaises(ValueError):
            FourBankLocalSRAM().cycle(0, read_enable=True, read_address=BANK_WORDS)
        with self.assertRaises(ValueError):
            round_divide_away(3, 0)

    def test_complete_transformer_wrapper_matches_m8_golden(self):
        block = TransformerBlock(
            name="m11-inherited-golden-smoke", num_heads=1,
            q_weights=((1, 0), (0, 1)),
            k_weights=((0, 1), (1, 0)),
            v_weights=((1, 1), (-1, 1)),
            ffn1_weights=((1, 0), (0, 1)),
            ffn2_weights=((1, 0), (0, 1)),
            projection_shift=0, score_shift=0,
            ffn1_shift=0, ffn2_shift=0, causal=True,
        )
        tokens = ((1, -1), (2, 1))
        self.assertEqual(
            run_transformer_v2_golden(block, tokens),
            m8_run_transformer_golden(block, tokens),
        )

    def test_frozen_packet_contract_and_priority(self):
        require_complete_packet_contract()
        self.assertEqual(fixed_priority_grant((True, True), (0, 1)), 0)
        self.assertEqual(fixed_priority_grant((False, True), (0, 1)), 1)
        bounds = prove_contract_range_bounds()
        self.assertTrue(bounds["dot_fits_signed20"])
        self.assertTrue(bounds["rms_fits_unsigned24"])
        self.assertEqual(bounds["rms_sum_squares_max"], 65472)

    def test_global_address_map_round_trips(self):
        for bank in range(4):
            for offset in (0, 1, 143, 255, 511):
                self.assertEqual(decode_global_word_address(global_word_address(bank, offset)),
                                 (bank, offset))
        self.assertEqual([global_word_address(b, 0) for b in range(4)], [0, 512, 1024, 1536])

    def test_activation_flit_round_trip(self):
        flit = encode_activation_flit(0x89ABCDEF, 2, True, True)
        self.assertEqual(flit.bit_length(), 36)
        self.assertEqual(decode_activation_flit(flit), (0x89ABCDEF, 2, True, True))

    def test_dma_descriptor_round_trip(self):
        descriptor = encode_dma_descriptor(0x12, 0x321, 0x456, 0x155, 0xA)
        self.assertGreaterEqual(descriptor, 0)
        self.assertLess(descriptor, 1 << 64)
        self.assertEqual(decode_dma_descriptor(descriptor, (0x12,)), (0x12, 0x321, 0x456, 0x155, 0xA, 0))
        with self.assertRaises(ValueError):
            encode_dma_descriptor(1, 0, 0, 0, 1)
        with self.assertRaises(ValueError):
            decode_dma_descriptor(descriptor)
        with self.assertRaises(ValueError):
            encode_dma_descriptor(0x12, 0x7F8, 0, 16, 1)


    def test_rev14_bank1_full_capacity_and_vector_working_sets(self):
        self.assertEqual(BANK1_WORKING_BYTES, 2048)
        self.assertEqual(softmax_working_set_bytes(10), 52)
        self.assertEqual(softmax_working_set_bytes(64), 296)
        self.assertEqual(softmax_working_set_bytes(256), 1184)
        self.assertEqual(rmsnorm_working_set_bytes(10), 24)
        self.assertEqual(rmsnorm_working_set_bytes(64), 96)
        self.assertEqual(rmsnorm_working_set_bytes(256), 384)
        self.assertEqual(candidate_e_working_set(256).total_bytes, 6720)
        self.assertTrue(candidate_e_working_set(256).fits)
        with self.assertRaises(ValueError):
            softmax_working_set_bytes(257)
        with self.assertRaises(ValueError):
            rmsnorm_working_set_bytes(0)

        # Maximum-length SOFTMAX uses a legal non-overlapping 1,184-B layout.
        descriptor = encode_descriptor_v2(
            0x04, 0, 256,
            ((0, 2048), (0, 3072), (0, 3104), (0, 0)),
        )
        self.assertEqual(decode_descriptor_v2(descriptor)["length"], 256)

        # The full Bank-1 aperture is addressable up to its exclusive end.
        ring = encode_descriptor_v2(
            0x03, 0x1, 256,
            ((0, 3072), (0, 0), (0, 0), (0, 0)),
            op_arg0=2,
        )
        self.assertEqual(decode_descriptor_v2(ring)["slots"][0], (0, 3072))

        # A 1,024-B span starting four bytes too late crosses 4,096 and fails.
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x03, 0x1, 256,
                ((0, 3076), (0, 0), (0, 0), (0, 0)),
                op_arg0=2,
            )
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x04, 0, 256,
                ((0, 2048), (0, 3072), (0, 4096), (0, 0)),
            )

    def test_rev13_descriptor_v2_round_trips_all_eight_opcodes(self):
        cases = [
            (0x01, 0xF, 144, 0, 0, ((1, 0x1000), (0, 0), (0, 0), (0, 0))),
            (0x02, 0xF, 2, 0, 0, ((0, 0), (0, 2048), (0, 2080), (0, 0))),
            (0x03, 0x1, 4, 2, 1, ((0, 2048), (0, 0), (0, 0), (0, 0))),
            (0x04, 0, 32, 0, 0, ((0, 2048), (0, 2176), (0, 2180), (0, 0))),
            (0x05, 0, 16, 0, 0, ((0, 2048), (0, 2056), (0, 2064), (0, 0))),
            (0x06, 0, 2, 7, 0, ((0, 2048), (0, 2056), (0, 0), (0, 0))),
            (0x07, 0, 1, 7, 1, ((0, 2048), (0, 2052), (0, 0), (0, 0))),
            (0x08, 0, 4, 0, 0, ((0, 2048), (1, 0x4000), (0, 0), (0, 0))),
        ]
        for opcode, tile_mask, length, arg0, arg1, slots in cases:
            with self.subTest(opcode=opcode):
                word = encode_descriptor_v2(
                    opcode, tile_mask, length, slots, op_arg0=arg0,
                    op_arg1=arg1, descriptor_tag=0xA55A,
                )
                self.assertEqual(word.bit_length() <= DESCRIPTOR_V2_BITS, True)
                decoded = decode_descriptor_v2(word)
                self.assertEqual(decoded["opcode"], opcode)
                self.assertEqual(decoded["version"], 2)
                self.assertEqual(decoded["tile_mask"], tile_mask)
                self.assertEqual(decoded["length"], length)
                self.assertEqual(decoded["op_arg0"], arg0)
                self.assertEqual(decoded["op_arg1"], arg1)
                self.assertEqual(decoded["descriptor_tag"], 0xA55A)
                self.assertEqual(decoded["slots"], slots)

    def test_rev13_descriptor_v2_rejects_bad_version_flags_and_tags(self):
        valid = encode_descriptor_v2(
            0x01, 0xF, 1, ((1, 0x1000), (0, 0), (0, 0), (0, 0))
        )
        with self.assertRaises(ValueError):
            decode_descriptor_v2(valid & ~(0xFF << 8) | (1 << 8))
        with self.assertRaises(ValueError):
            decode_descriptor_v2(valid | (1 << 61))
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x01, 0xF, 1, ((2, 0x1000), (0, 0), (0, 0), (0, 0))
            )
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x01, 0xF, 1, ((3, 0), (0, 0), (0, 0), (0, 0))
            )
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x01, 0xF, 1, ((1, 0x1001), (0, 0), (0, 0), (0, 0))
            )

    def test_rev13_descriptor_v2_rejects_bad_opcode_spans_and_overlap(self):
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x01, 0xF, 145, ((1, 0x1000), (0, 0), (0, 0), (0, 0))
            )
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x02, 0xF, 2, ((0, 0), (0, 2048), (0, 2056), (0, 0))
            )
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x04, 0, 32, ((0, 2048), (0, 2176), (0, 2176), (0, 0))
            )
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x06, 0, 1, ((0, 2048), (0, 2056), (0, 0), (0, 0)),
                op_arg0=2,
            )
        with self.assertRaises(ValueError):
            encode_descriptor_v2(
                0x08, 0, 1, ((0, 2048), (2, 0x4000), (0, 0), (0, 0))
            )
        with self.assertRaises(ValueError):
            decode_descriptor_v2(1 << 320)


    def test_rev15_requantization_matches_quantized_mlp_reference(self):
        from orcus.quantized_mlp import requantize_int4
        values20 = (-524288, -5, -3, 0, 3, 5, 524287)
        for relu in (False, True):
            got = requantize_accumulators_int4(values20, 3, 1, relu=relu, accumulator_bits=20)
            self.assertEqual(got, tuple(requantize_int4(x, 3, 1, relu=relu) for x in values20))
        self.assertEqual(requantize_accumulators_int4((-5, 5), 1, 1, relu=False), (-3, 3))
        self.assertEqual(requantize_accumulators_int4((-5, 5), 1, 1, relu=True), (0, 3))
        self.assertEqual(requantize_accumulators_int4((-1, 1), (1 << 64) - 1, 0, relu=False), (-8, 7))
        self.assertEqual(requantize_accumulators_int4((-(1 << 31), (1 << 31) - 1), 0, 0,
                                                       relu=False, accumulator_bits=32), (0, 0))
        for args in [((1 << 19,), 1, 0, False, 20), ((1,), 1 << 64, 0, False, 32),
                     ((1,), 1, 31, False, 32)]:
            values, multiplier, shift, relu, bits = args
            with self.assertRaises(ValueError):
                requantize_accumulators_int4(values, multiplier, shift, relu=relu, accumulator_bits=bits)

    def test_rev15_residual_add_saturates_both_signed_limits(self):
        self.assertEqual(saturating_residual_add_int4((-8, 7, -8, 7, 1),
                                                       (-8, 7, 7, -8, -1)),
                         (-8, 7, -1, -1, 0))
        with self.assertRaises(ValueError):
            saturating_residual_add_int4((1,), (1, 2))
        with self.assertRaises(ValueError):
            saturating_residual_add_int4((8,), (0,))

    def test_rev152_qk_scores_match_inherited_m8_scaling(self):
        query = (1, -2, 3, -4, 5, -6, 7, -8, 1, 2, 3, 4, 5, 6, 7, -8)
        keys = (
            (7, -6, 5, -4, 3, -2, 1, 0, -1, 2, -3, 4, -5, 6, -7, 1),
            (-8, 7, -6, 5, -4, 3, -2, 1, 0, -1, 2, -3, 4, -5, 6, -7),
        )
        got = qk_score_int4(query, keys, feature_offset=5, feature_count=5, score_shift=1)
        from math import isqrt
        from orcus.orcus_v2_golden import round_divide_away, round_shift_away
        expected = []
        for row in keys:
            raw = sum(query[5+i] * row[5+i] for i in range(5))
            scaled = round_divide_away(raw << 8, isqrt(5 << 16))
            expected.append(round_shift_away(scaled, 1))
        self.assertEqual(got, tuple(expected))
        with self.assertRaises(ValueError):
            qk_score_int4(query, keys, feature_offset=14, feature_count=3)
        with self.assertRaises(ValueError):
            qk_score_int4(query, keys, feature_offset=0, feature_count=5, score_shift=31)

    def test_rev152_ring_activation_staging_is_ordered_and_exactly_once(self):
        initial = (0,) * 16
        payload = (0x12345678, 0x89ABCDEF, 0x0BADF00D)
        staged = ring_stage_activation(payload, initial, 5)
        self.assertEqual(staged[5:8], payload)
        self.assertEqual(staged[:5], initial[:5])
        self.assertEqual(staged[8:], initial[8:])
        with self.assertRaises(ValueError):
            ring_stage_activation(payload, initial, 14)

    def test_rev15_attention_context_mix_matches_m8_integer_rule(self):
        probabilities = (4, 3)
        values = ((-8, 7, 1), (7, -8, -1))
        self.assertEqual(attention_context_mix_int4(probabilities, values, 3), (-2, 1, 0))
        wide_rows = ((-8, 7, 1, 6, -5, 4), (7, -8, -1, -6, 5, -4))
        self.assertEqual(attention_context_mix_int4(probabilities, wide_rows, 2, feature_offset=3),
                         attention_context_mix_int4(probabilities,
                             tuple(row[3:5] for row in wide_rows), 2))
        # Exercise the full 256-key signed-16 accumulator bound and output saturation.
        probs = (7,) + (0,) * 255
        rows = ((-8, 7, 0),) + ((0, 0, 0),) * 255
        self.assertEqual(attention_context_mix_int4(probs, rows, 3), (-8, 7, 0))
        with self.assertRaises(ValueError):
            attention_context_mix_int4((4, 2), ((1,), (1,)), 1)
        with self.assertRaises(ValueError):
            attention_context_mix_int4((8,), ((1,),), 1)
        with self.assertRaises(ValueError):
            attention_context_mix_int4((7,), ((1,) * 17,), 17)

    def test_rev15_descriptor_round_trips_new_opcodes(self):
        cases = [
            (0x09, 16, 0, 0, ((0, 2048), (0, 2112), (0, 2128), (0, 0))),
            (0x0A, 16, 0, 0, ((0, 2048), (0, 2056), (0, 2064), (0, 0))),
            (0x0B, 4, 10, 1, ((0, 2048), (0, 6144), (0, 2052), (0, 0))),
        ]
        for opcode, length, arg0, arg1, slots in cases:
            with self.subTest(opcode=opcode):
                word = encode_descriptor_v2(opcode, 0, length, slots,
                                            op_arg0=arg0, op_arg1=arg1, descriptor_tag=0x15A5)
                decoded = decode_descriptor_v2(word)
                self.assertEqual(decoded["opcode"], opcode)
                self.assertEqual(decoded["length"], length)
                self.assertEqual(decoded["op_arg0"], arg0)
                self.assertEqual(decoded["op_arg1"], arg1)
                self.assertEqual(decoded["descriptor_tag"], 0x15A5)
                self.assertEqual(decoded["slots"], slots)
        with self.assertRaises(ValueError):
            encode_descriptor_v2(0x0C, 0, 1, ((0, 2048), (0, 2052), (0, 2056), (0, 0)))

    def test_rev15_descriptor_rejects_bad_spans_scalars_and_aliases(self):
        bad = [
            (0x09, 0, 1, 0, 0, ((0, 2048), (0, 2048), (0, 2064), (0, 0))),
            (0x09, 0, 1, 2, 0, ((0, 2048), (0, 2052), (0, 2068), (0, 0))),
            (0x0A, 0, 8, 0, 0, ((0, 2048), (0, 2052), (0, 2052), (0, 0))),
            (0x0B, 0, 1, 17, 0, ((0, 2048), (0, 6144), (0, 2052), (0, 0))),
            (0x0B, 0, 256, 16, 0, ((0, 2048), (0, 6148), (0, 2052), (0, 0))),
            (0x0B, 0, 1, 1, 0, ((0, 2048), (0, 6148), (0, 2052), (0, 0))),
            (0x0B, 0, 1, 16, 1, ((0, 2048), (0, 6144), (0, 2052), (0, 0))),
            (0x0B, 0, 1, 1, 0, ((0, 2048), (0, 4096), (0, 2052), (0, 0))),
        ]
        for opcode, mask, length, arg0, arg1, slots in bad:
            with self.subTest(opcode=opcode, length=length, slots=slots):
                with self.assertRaises(ValueError):
                    encode_descriptor_v2(opcode, mask, length, slots,
                                          op_arg0=arg0, op_arg1=arg1)


    def test_rev153_layer_chain_returns_each_requantized_intermediate(self):
        layers = (
            (((1, 2), (3, -1)), 1, 0, False),
            (((1, 1), (-1, 2)), 1, 0, False),
        )
        self.assertEqual(execute_int4_layer_chain((1, -2), layers),
                         ((-3, 5), (2, 7)))
        with self.assertRaises(ValueError):
            execute_int4_layer_chain((1, 2), ())

    def test_rev153_host_boundary_counters_are_handshake_based_and_zero_spill_aware(self):
        counters = HostBoundaryCounters()
        counters.record_read_address_handshake()
        counters.record_read_data_handshake(16, opcode=0x01, inference_window=False)
        counters.record_write_address_handshake()
        counters.record_write_data_handshake(8, opcode=0x08, inference_window=True)
        counters.record_forbidden_kv_handshake(64)
        self.assertEqual(counters.dma_read_address_handshakes, 1)
        self.assertEqual(counters.dma_read_bytes, 16)
        self.assertEqual(counters.initialization_preload_bytes, 16)
        self.assertEqual(counters.dma_write_address_handshakes, 1)
        self.assertEqual(counters.dma_write_bytes, 8)
        self.assertEqual(counters.final_output_egress_bytes, 8)
        self.assertEqual(counters.forbidden_kv_bytes, 64)
        self.assertFalse(counters.zero_spill)

    def test_rev153_forbidden_dma_intermediate_and_counter_saturation(self):
        counters = HostBoundaryCounters()
        counters.record_read_data_handshake(4, opcode=0x02, inference_window=True)
        self.assertEqual(counters.forbidden_intermediate_activation_bytes, 4)
        self.assertFalse(counters.zero_spill)
        counters._add("dma_read_bytes", HostBoundaryCounters.MAX_U64)
        counters._add("dma_read_bytes", 1)
        self.assertEqual(counters.dma_read_bytes, HostBoundaryCounters.MAX_U64)
        self.assertTrue(counters.overflow)
        self.assertFalse(counters.zero_spill)


if __name__ == "__main__":
    unittest.main()

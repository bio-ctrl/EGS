# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Deterministic ORCUS v2 golden primitives and Rev 1.5.3 layer/traffic reference models.

This model deliberately separates mathematical integer behavior from finite RTL
register widths. M8's Python arithmetic uses unbounded integers; M4.4 RTL's
20-bit accumulator is recorded as a hardware precedent, not silently imposed
on every M11 operation. Rev 1.5.3 descriptor composition is specified separately from arithmetic and RTL integration.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isqrt
from typing import Optional, Sequence

from orcus.transformer_block import TransformerBlock, run_transformer_golden as _m8_run_transformer_golden

INT4_MIN = -8
INT4_MAX = 7
LANES = 8
WORD_BITS = 32
BANK_COUNT = 4
BANK_BYTES = 2_048
BANK_WORDS = BANK_BYTES // (WORD_BITS // 8)
TOTAL_LOCAL_BYTES = BANK_COUNT * BANK_BYTES
GLOBAL_WORD_BITS = 11
GLOBAL_WORD_MASK = (1 << GLOBAL_WORD_BITS) - 1
ACTIVATION_FLIT_BITS = 36
DMA_DESCRIPTOR_BITS = 64
MAC_ACCUMULATOR_BITS = 20
RMS_SQ_ACCUMULATOR_BITS = 24
MAX_DESCRIPTOR_LENGTH = (1 << 10) - 1
BANK0_WEIGHT_BYTES = 576
BANK1_WORKING_BYTES = BANK_BYTES
M8_BANK1_WORKING_BYTES = 1024
KV_PLANE_BYTES = 2048
PROBABILITY_SUM = 7
EXP_ONE_Q12 = 4096
EXP_NEG_ONE_SIXTEENTH_Q12 = 3856
RMS_OUTPUT_SCALE = 4


def saturate_int4(value: int) -> int:
    return max(INT4_MIN, min(INT4_MAX, value))


def pack_int4(values: Sequence[int]) -> int:
    """Pack up to eight signed INT4 lanes; lane 0 is the least-significant nibble."""
    row = tuple(values)
    if not row or len(row) > LANES:
        raise ValueError("pack_int4 requires 1..8 lanes")
    if any(type(x) is not int or x < INT4_MIN or x > INT4_MAX for x in row):
        raise ValueError("values must be signed INT4 in [-8, 7]")
    padded = row + (0,) * (LANES - len(row))
    word = 0
    for lane, value in enumerate(padded):
        word |= (value & 0xF) << (4 * lane)
    return word


def unpack_int4(word: int, lanes: int = LANES) -> tuple[int, ...]:
    if type(word) is not int or not 0 <= word <= 0xFFFFFFFF:
        raise ValueError("word must be an unsigned 32-bit integer")
    if type(lanes) is not int or not 1 <= lanes <= LANES:
        raise ValueError("lanes must be in [1, 8]")
    result = []
    for lane in range(lanes):
        nibble = (word >> (4 * lane)) & 0xF
        result.append(nibble - 16 if nibble & 0x8 else nibble)
    return tuple(result)


def round_shift_away(value: int, shift: int) -> int:
    """Integer round-to-nearest, ties away from zero."""
    if type(value) is not int or type(shift) is not int or not 0 <= shift <= 30:
        raise ValueError("value must be int and shift must be in [0, 30]")
    if shift == 0:
        return value
    magnitude = abs(value)
    quotient, remainder = divmod(magnitude, 1 << shift)
    if remainder * 2 >= (1 << shift):
        quotient += 1
    return -quotient if value < 0 else quotient


def round_divide_away(value: int, divisor: int) -> int:
    """Integer round-to-nearest division, ties away from zero."""
    if type(value) is not int or type(divisor) is not int or divisor <= 0:
        raise ValueError("value must be int and divisor must be positive int")
    quotient, remainder = divmod(abs(value), divisor)
    if remainder * 2 >= divisor:
        quotient += 1
    return -quotient if value < 0 else quotient


def dot_int4(left: Sequence[int], right: Sequence[int]) -> int:
    """M8 mathematical dot product; Python integer precision is unbounded."""
    a, b = tuple(left), tuple(right)
    if not a or len(a) != len(b):
        raise ValueError("dot operands must be nonempty and equal length")
    if any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX for x in a + b):
        raise ValueError("dot operands must contain signed INT4 values")
    return sum(x * y for x, y in zip(a, b))


def m4_dot_width(lanes: int) -> int:
    """M4.4 RTL precedent: 8 + ceil(log2(lanes)); supported geometries only."""
    if lanes not in (4, 8, 16, 32):
        raise ValueError("M4.4 LANES must be 4, 8, 16, or 32")
    return 8 + (lanes - 1).bit_length()


def signed_wrap(value: int, bits: int) -> int:
    """Two's-complement truncation helper for explicit RTL-boundary comparisons."""
    if type(value) is not int or type(bits) is not int or bits < 1:
        raise ValueError("value must be int and bits must be positive")
    mask = (1 << bits) - 1
    raw = value & mask
    return raw - (1 << bits) if raw & (1 << (bits - 1)) else raw


def integer_softmax_int4(scores: Sequence[int], allowed: Optional[Sequence[bool]] = None,
                        *, implicit_causal_all_valid: bool = False) -> tuple[int, ...]:
    """Inherited M7/M8 integer softmax; implicit mode assumes QK_SCORE already
    bounded scores to the committed causal prefix and therefore needs no mask.
    """
    if implicit_causal_all_valid and allowed is not None:
        raise ValueError("implicit causal all-valid mode does not accept an external mask")
    values = tuple(scores)
    if not values or any(type(x) is not int for x in values):
        raise ValueError("softmax requires a nonempty integer score sequence")
    mask = ((True,) * len(values) if implicit_causal_all_valid else
            (tuple(allowed) if allowed is not None else (True,) * len(values)))
    if len(mask) != len(values) or any(type(x) is not bool for x in mask) or not any(mask):
        raise ValueError("softmax mask must match scores and allow at least one key")
    maximum = max(value for value, keep in zip(values, mask) if keep)
    exps = []
    for score, keep in zip(values, mask):
        if not keep:
            exps.append(0)
            continue
        delta_q4 = (maximum - score) * 16
        if delta_q4 >= 128:
            exps.append(0)
            continue
        value = EXP_ONE_Q12
        for _ in range(delta_q4):
            value = (value * EXP_NEG_ONE_SIXTEENTH_Q12 + 2048) >> 12
        exps.append(value)
    total = sum(exps)
    if total <= 0:
        raise ArithmeticError("integer softmax normalization underflow")
    floors = [(value * PROBABILITY_SUM) // total for value in exps]
    remainders = [(value * PROBABILITY_SUM) % total for value in exps]
    missing = PROBABILITY_SUM - sum(floors)
    order = sorted((i for i, keep in enumerate(mask) if keep),
                   key=lambda i: (-remainders[i], i))
    for index in order[:missing]:
        floors[index] += 1
    if sum(floors) != PROBABILITY_SUM or any(x < 0 or x > INT4_MAX for x in floors):
        raise ArithmeticError("softmax quantization invariant failed")
    return tuple(floors)


def rms_norm_int4(values: Sequence[int], gamma: Sequence[int] = ()) -> tuple[int, ...]:
    """Exact M8 integer RMSNorm reference; all intermediates use Python integers."""
    row = tuple(values)
    if not row or any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX for x in row):
        raise ValueError("RMSNorm input must be nonempty signed INT4")
    gains = tuple(gamma) if gamma else (1,) * len(row)
    if len(gains) != len(row) or any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX for x in gains):
        raise ValueError("RMSNorm gamma must be signed INT4 and match input width")
    denom_q8 = isqrt((sum(x * x for x in row) << 16) // len(row))
    if denom_q8 == 0:
        return (0,) * len(row)
    return tuple(saturate_int4(round_divide_away(x * g * RMS_OUTPUT_SCALE * 256, denom_q8))
                 for x, g in zip(row, gains))


@dataclass(frozen=True)
class WorkingSet:
    weights_bytes: int = BANK0_WEIGHT_BYTES
    working_bytes: int = BANK1_WORKING_BYTES
    kv_bytes: int = 0

    @property
    def total_bytes(self) -> int:
        values = (self.weights_bytes, self.working_bytes, self.kv_bytes)
        if any(type(x) is not int or x < 0 for x in values):
            raise ValueError("working-set regions must be nonnegative integers")
        return sum(values)

    @property
    def fits(self) -> bool:
        return (self.total_bytes <= TOTAL_LOCAL_BYTES
                and self.weights_bytes <= BANK_BYTES
                and self.working_bytes <= BANK1_WORKING_BYTES
                and self.kv_bytes <= 2 * KV_PLANE_BYTES)


def kv_bytes_for_sequence(sequence_length: int, bytes_per_token: int = 16) -> int:
    if type(sequence_length) is not int or sequence_length < 0:
        raise ValueError("sequence_length must be a non-negative integer")
    if type(bytes_per_token) is not int or bytes_per_token <= 0:
        raise ValueError("bytes_per_token must be a positive integer")
    return sequence_length * bytes_per_token


def candidate_e_working_set(sequence_length: int) -> WorkingSet:
    return WorkingSet(kv_bytes=kv_bytes_for_sequence(sequence_length))


def check_candidate_e_capacity(sequence_length: int) -> bool:
    return candidate_e_working_set(sequence_length).fits


def softmax_working_set_bytes(key_count: int) -> int:
    """Total non-overlapping Bank-1 bytes for Rev 1.4 SOFTMAX operands/results."""
    if type(key_count) is not int or not 1 <= key_count <= 256:
        raise ValueError("SOFTMAX key_count must be in [1, 256]")
    return 4 * key_count + 4 * ((key_count + 31) // 32) + 4 * ((key_count + 7) // 8)


def rmsnorm_working_set_bytes(lane_count: int) -> int:
    """Total non-overlapping Bank-1 bytes for Rev 1.4 RMSNORM x/gamma/y."""
    if type(lane_count) is not int or not 1 <= lane_count <= 256:
        raise ValueError("RMSNORM lane_count must be in [1, 256]")
    span = 4 * ((lane_count + 7) // 8)
    return 3 * span


class SameAddressCollisionError(RuntimeError):
    pass


@dataclass
class SynchronousBank1R1W:
    """M4.2-style synchronous 1R1W bank; no reset, no arbitration, no collision mode."""
    words: list[Optional[int]] = field(default_factory=lambda: [None] * BANK_WORDS)
    read_data: Optional[int] = None

    def cycle(self, *, read_enable: bool = False, read_address: int = 0,
              write_enable: bool = False, write_address: int = 0,
              write_data: int = 0) -> Optional[int]:
        for address in (read_address, write_address):
            if type(address) is not int or not 0 <= address < BANK_WORDS:
                raise ValueError("bank-local word address out of range")
        if type(read_enable) is not bool or type(write_enable) is not bool:
            raise ValueError("enables must be bool")
        if write_enable and (type(write_data) is not int or not 0 <= write_data <= 0xFFFFFFFF):
            raise ValueError("write_data must be an unsigned 32-bit word")
        if read_enable and write_enable and read_address == write_address:
            raise SameAddressCollisionError("same-address read/write collision is prohibited")
        old_read = self.words[read_address] if read_enable else self.read_data
        if write_enable:
            self.words[write_address] = write_data
        if read_enable:
            self.read_data = old_read
        return self.read_data


@dataclass
class FourBankLocalSRAM:
    """Four independently addressed 2-KiB banks; linear interleave is intentionally absent."""
    banks: list[SynchronousBank1R1W] = field(
        default_factory=lambda: [SynchronousBank1R1W() for _ in range(BANK_COUNT)]
    )

    def cycle(self, bank: int, **signals) -> Optional[int]:
        if type(bank) is not int or not 0 <= bank < BANK_COUNT:
            raise ValueError("bank index must be in [0, 3]")
        return self.banks[bank].cycle(**signals)



def run_transformer_v2_golden(block: TransformerBlock, tokens: Sequence[Sequence[int]]) -> dict:
    """Run the complete inherited M8 TransformerBlock arithmetic golden.

    This preserves the validated Q/K/V, multi-head attention, residual, RMSNorm
    and FFN operation order bit-for-bit. M8's KV trace is host-managed; this
    wrapper does not claim the new M11 SRAM/KV controller has been integrated.
    """
    if not isinstance(block, TransformerBlock):
        raise TypeError("block must be an M8 TransformerBlock")
    return _m8_run_transformer_golden(block, tokens)


def require_complete_packet_contract() -> None:
    """Validate the now-frozen M11.0 schemas and bounded arithmetic assumptions."""
    bounds = prove_contract_range_bounds()
    if not bounds["dot_fits_signed20"] or not bounds["rms_fits_unsigned24"]:
        raise AssertionError("frozen M11 accumulator bounds exceed declared widths")


# Compatibility alias for the earlier scaffold's explicit fail-closed gate.
def require_frozen_numeric_contract() -> None:
    require_complete_packet_contract()


def global_word_address(bank: int, word_offset: int) -> int:
    """Encode [bank_id:2][word_offset:9] into the normative 11-bit address."""
    if type(bank) is not int or not 0 <= bank < BANK_COUNT:
        raise ValueError("bank must be in [0, 3]")
    if type(word_offset) is not int or not 0 <= word_offset < BANK_WORDS:
        raise ValueError("word_offset must be in [0, 511]")
    return (bank << 9) | word_offset


def decode_global_word_address(address: int) -> tuple[int, int]:
    if type(address) is not int or not 0 <= address <= GLOBAL_WORD_MASK:
        raise ValueError("global word address must be unsigned 11-bit")
    return (address >> 9) & 0x3, address & 0x1FF


def encode_activation_flit(payload: int, dest_tile_id: int, last_flit: bool, valid: bool) -> int:
    if type(payload) is not int or not 0 <= payload <= 0xFFFFFFFF:
        raise ValueError("payload must be unsigned 32-bit")
    if type(dest_tile_id) is not int or not 0 <= dest_tile_id < 4:
        raise ValueError("dest_tile_id must be in [0, 3]")
    if type(last_flit) is not bool or type(valid) is not bool:
        raise ValueError("last_flit and valid must be bool")
    return payload | (dest_tile_id << 32) | (int(last_flit) << 34) | (int(valid) << 35)


def decode_activation_flit(flit: int) -> tuple[int, int, bool, bool]:
    if type(flit) is not int or not 0 <= flit < (1 << ACTIVATION_FLIT_BITS):
        raise ValueError("flit must be unsigned 36-bit")
    return flit & 0xFFFFFFFF, (flit >> 32) & 3, bool((flit >> 34) & 1), bool((flit >> 35) & 1)


def encode_dma_descriptor(opcode: int, src_addr: int, dst_addr: int, length: int,
                          tile_mask: int, flags: int = 0) -> int:
    fields = ((opcode, 8, "opcode"), (src_addr, 11, "src_addr"),
              (dst_addr, 11, "dst_addr"), (length, 10, "length"),
              (tile_mask, 4, "tile_mask"), (flags, 20, "flags"))
    for value, width, name in fields:
        if type(value) is not int or not 0 <= value < (1 << width):
            raise ValueError(f"{name} must be unsigned {width}-bit")
    if length == 0:
        raise ValueError("zero-length descriptors are invalid")
    if flags != 0:
        raise ValueError("version-1 reserved flags must be zero")
    if src_addr + length > (1 << GLOBAL_WORD_BITS) or dst_addr + length > (1 << GLOBAL_WORD_BITS):
        raise ValueError("descriptor address span exceeds global word space")
    return opcode | (src_addr << 8) | (dst_addr << 19) | (length << 30) | (tile_mask << 40) | (flags << 44)


def decode_dma_descriptor(word: int, known_opcodes: Sequence[int] = ()) -> tuple[int, int, int, int, int, int]:
    if type(word) is not int or not 0 <= word < (1 << DMA_DESCRIPTOR_BITS):
        raise ValueError("descriptor must be unsigned 64-bit")
    fields = (word & 0xFF, (word >> 8) & 0x7FF, (word >> 19) & 0x7FF,
              (word >> 30) & 0x3FF, (word >> 40) & 0xF, (word >> 44) & 0xFFFFF)
    if fields[3] == 0 or fields[5] != 0:
        raise ValueError("invalid length or nonzero reserved flags")
    if fields[1] + fields[3] > (1 << GLOBAL_WORD_BITS) or fields[2] + fields[3] > (1 << GLOBAL_WORD_BITS):
        raise ValueError("descriptor address span exceeds global word space")
    if fields[0] not in tuple(known_opcodes):
        raise ValueError("unknown opcode; descriptor rejected fail-closed")
    return fields


def fixed_priority_grant(requests: Sequence[bool], priority_order: Sequence[int]) -> Optional[int]:
    """Deterministic single-winner selection; losers retain requests; no fairness guarantee."""
    req, order = tuple(requests), tuple(priority_order)
    if any(type(x) is not bool for x in req):
        raise ValueError("requests must be bool")
    if sorted(order) != list(range(len(req))):
        raise ValueError("priority_order must permute requester indices")
    return next((index for index in order if req[index]), None)


def prove_contract_range_bounds() -> dict:
    n = MAX_DESCRIPTOR_LENGTH
    dot_min, dot_max = -56 * n, 64 * n
    rms_squares_max = 64 * n
    return {
        "max_reduction_length": n, "dot_min": dot_min, "dot_max": dot_max,
        "dot_fits_signed20": -(1 << 19) <= dot_min and dot_max < (1 << 19),
        "rms_sum_squares_max": rms_squares_max,
        "rms_fits_unsigned24": rms_squares_max < (1 << RMS_SQ_ACCUMULATOR_BITS),
    }


# M11 Revision 1.3 — 320-bit descriptor-v2 contract.
DESCRIPTOR_V2_BITS = 320
DESCRIPTOR_V2_HEADER_BITS = 64
DESCRIPTOR_V2_VERSION = 2
DESCRIPTOR_V2_SLOT_COUNT = 4
DESCRIPTOR_V2_ADDRESS_BITS = 62
DESCRIPTOR_V2_SPACE_LOCAL = 0b00
DESCRIPTOR_V2_SPACE_IOVA = 0b01
DESCRIPTOR_V2_SPACE_MMIO = 0b10
DESCRIPTOR_V2_SPACE_INVALID = 0b11
DESCRIPTOR_V2_OPCODE_SET = tuple(range(0x01, 0x0F))
LOCAL_REGIONS_V2 = {
    "weights": (0, 576),
    "working": (2048, 4096),
    "kv_k": (4096, 6144),
    "kv_v": (6144, 8192),
}


def _descriptor_v2_slot(slot: tuple[int, int]) -> tuple[int, int]:
    if (not isinstance(slot, (tuple, list)) or len(slot) != 2
            or type(slot[0]) is not int or type(slot[1]) is not int):
        raise ValueError("each descriptor-v2 slot must be (address_space, byte_address)")
    space, address = slot
    if not 0 <= space <= 3 or not 0 <= address < (1 << DESCRIPTOR_V2_ADDRESS_BITS):
        raise ValueError("descriptor-v2 slot tag/address is out of range")
    return space, address


def _v2_local_span(address: int, size: int, region: tuple[int, int]) -> None:
    if type(address) is not int or type(size) is not int or size <= 0:
        raise ValueError("local span address/size invalid")
    if address & 3:
        raise ValueError("local byte address must be 4-byte aligned")
    end = address + size
    if end > (1 << DESCRIPTOR_V2_ADDRESS_BITS) or address < region[0] or end > region[1]:
        raise ValueError("local span exceeds its permitted M11 region")


def _v2_iova_span(address: int, size: int) -> None:
    if type(address) is not int or type(size) is not int or size <= 0:
        raise ValueError("IOVA span address/size invalid")
    if address & 3:
        raise ValueError("IOVA byte address must be 4-byte aligned")
    if address + size > (1 << DESCRIPTOR_V2_ADDRESS_BITS):
        raise ValueError("IOVA span overflows the 62-bit address space")


def _v2_nonoverlap(spans: Sequence[tuple[int, int]]) -> None:
    ordered = sorted(spans)
    for left, right in zip(ordered, ordered[1:]):
        if left[1] > right[0]:
            raise ValueError("descriptor-v2 operand/output spans overlap")


def assemble_int4_features_v2(
    source: Sequence[int], destination: Sequence[int], *,
    source_offset: int, destination_offset: int, feature_count: int,
) -> tuple[int, ...]:
    """Bit-exact Rev 1.5.5 nibble scatter/merge reference for one descriptor."""
    src, dst = tuple(source), tuple(destination)
    if not src or not dst or any(type(w) is not int or not 0 <= w <= 0xFFFFFFFF for w in src + dst):
        raise ValueError("source and destination must be nonempty uint32 word arrays")
    if (type(source_offset) is not int or type(destination_offset) is not int
            or type(feature_count) is not int or not 1 <= feature_count <= 16
            or source_offset < 0 or destination_offset < 0
            or source_offset + feature_count > 16 or destination_offset + feature_count > 16):
        raise ValueError("feature intervals must fit in sixteen INT4 lanes")
    if len(src) * 8 < source_offset + feature_count or len(dst) * 8 < destination_offset + feature_count:
        raise ValueError("feature interval exceeds supplied packed word spans")
    result = list(dst)
    for i in range(feature_count):
        source_feature = source_offset + i
        destination_feature = destination_offset + i
        value = (src[source_feature // 8] >> ((source_feature % 8) * 4)) & 0xF
        word_index, lane = divmod(destination_feature, 8)
        mask = 0xF << (lane * 4)
        result[word_index] = (result[word_index] & ~mask) | (value << (lane * 4))
    return tuple(result)


def validate_descriptor_v2(opcode: int, tile_mask: int, length: int,
                            op_arg0: int, op_arg1: int, descriptor_tag: int,
                            slots: Sequence[tuple[int, int]], flags: int = 0) -> None:
    """Fail-closed M11 Rev 1.3 semantic validation for all eight opcodes."""
    fields = ((opcode, 8, "opcode"), (tile_mask, 4, "tile_mask"),
              (length, 16, "length"), (op_arg0, 8, "op_arg0"),
              (op_arg1, 1, "op_arg1"), (descriptor_tag, 16, "descriptor_tag"),
              (flags, 3, "flags"))
    for value, width, name in fields:
        if type(value) is not int or not 0 <= value < (1 << width):
            raise ValueError(f"{name} must be unsigned {width}-bit")
    if opcode not in DESCRIPTOR_V2_OPCODE_SET:
        raise ValueError("unknown opcode; descriptor rejected fail-closed")
    if length == 0 or (flags != 0 and opcode != 0x0B):
        raise ValueError("zero length or nonzero reserved flags outside 0x0B")
    if not isinstance(slots, (tuple, list)) or len(slots) != 4:
        raise ValueError("descriptor-v2 requires exactly four address slots")
    decoded = tuple(_descriptor_v2_slot(slot) for slot in slots)

    def require_slot(index: int, space: int) -> int:
        actual_space, address = decoded[index]
        if actual_space != space:
            raise ValueError(f"slot{index} has wrong address-space tag")
        if space in (DESCRIPTOR_V2_SPACE_MMIO, DESCRIPTOR_V2_SPACE_INVALID):
            raise ValueError("MMIO/invalid address-space tag is not allowed for M11 data opcodes")
        return address

    def require_unused(*indices: int) -> None:
        for index in indices:
            if decoded[index] != (DESCRIPTOR_V2_SPACE_LOCAL, 0):
                raise ValueError(f"unused slot{index} must be all-zero")

    def local(index: int, size: int, region: tuple[int, int]) -> int:
        address = require_slot(index, DESCRIPTOR_V2_SPACE_LOCAL)
        _v2_local_span(address, size, region)
        return address

    spans = []
    if opcode == 0x01:  # WEIGHT_LOAD
        if tile_mask == 0 or op_arg0 or op_arg1 or length > 144:
            raise ValueError("WEIGHT_LOAD scalar/tile/length rule violated")
        source = require_slot(0, DESCRIPTOR_V2_SPACE_IOVA)
        _v2_iova_span(source, length * 4)
        destination = local(1, length * 4, LOCAL_REGIONS_V2["weights"])
        require_unused(2, 3)
    elif opcode == 0x02:  # COMPUTE / QK_SCORE
        if op_arg1 == 0:
            if tile_mask == 0 or op_arg0 or length > 36:
                raise ValueError("legacy COMPUTE scalar/tile/K-row rule violated")
            local(0, length * 16, LOCAL_REGIONS_V2["weights"])
            activation = local(1, length * 16, LOCAL_REGIONS_V2["working"])
            result = local(2, 16, LOCAL_REGIONS_V2["working"])
            require_unused(3)
            _v2_nonoverlap(((activation, activation + length * 16), (result, result + 16)))
        else:
            feature_offset = (op_arg0 >> 4) & 0xF
            feature_count = (op_arg0 & 0xF) + 1
            if tile_mask == 0 or length > 256 or feature_offset + feature_count > 16:
                raise ValueError("QK_SCORE tile/key/feature rule violated")
            query = local(0, 8, LOCAL_REGIONS_V2["working"])
            local(1, length * 8, LOCAL_REGIONS_V2["kv_k"])
            scores = local(2, length * 4, LOCAL_REGIONS_V2["working"])
            control = local(3, 4, LOCAL_REGIONS_V2["working"])
            _v2_nonoverlap(((query, query + 8), (scores, scores + length * 4),
                            (control, control + 4)))
    elif opcode == 0x0E:  # fused QK_SCORE -> SOFTMAX score stream
        feature_offset = (op_arg0 >> 4) & 0xF
        feature_count = (op_arg0 & 0xF) + 1
        if (tile_mask == 0 or op_arg1 != 1 or length > 256
                or feature_offset + feature_count > 16 or flags != 0):
            raise ValueError("QK_SOFTMAX_STREAM key/feature/header rule violated")
        working_1k = (2048, 3072)
        query = local(0, 8, working_1k)
        keys = local(1, length * 8, LOCAL_REGIONS_V2["kv_k"])
        if keys & 0x7:
            raise ValueError("QK_SOFTMAX_STREAM K-row base must be 8-byte aligned")
        output_bytes = ((length + 7) // 8) * 4
        output = local(2, output_bytes, working_1k)
        control = local(3, 4, working_1k)
        _v2_nonoverlap(((query, query + 8), (output, output + output_bytes),
                        (control, control + 4)))

    elif opcode == 0x03:  # RING_TRANSFER / BANK1_STAGE
        if tile_mask not in (1, 2, 4, 8) or op_arg0 > 3 or length > 256:
            raise ValueError("RING_TRANSFER tile/destination/length rule violated")
        local(0, length * 4, LOCAL_REGIONS_V2["working"])
        if op_arg1 == 1:
            if length != 4:
                raise ValueError("legacy compute-result ring packet must contain exactly four flits")
            require_unused(1, 2, 3)
        elif decoded[1] == (DESCRIPTOR_V2_SPACE_LOCAL, 0):
            require_unused(1, 2, 3)
        else:
            local(1, length * 4, LOCAL_REGIONS_V2["working"])
            require_unused(2, 3)
    elif opcode == 0x04:  # SOFTMAX
        if tile_mask or op_arg0 or length > 256:
            raise ValueError("SOFTMAX scalar/tile/key-count rule violated")
        scores = local(0, length * 4, LOCAL_REGIONS_V2["working"])
        output_bytes = ((length + 7) // 8) * 4
        output = local(2, output_bytes, LOCAL_REGIONS_V2["working"])
        require_unused(3)
        if op_arg1 == 1:
            if decoded[1] != (DESCRIPTOR_V2_SPACE_LOCAL, 0) or output != scores:
                raise ValueError("causal all-valid SOFTMAX requires zero mask slot and exact in-place score/output base")
        else:
            mask_bytes = ((length + 31) // 32) * 4
            mask = local(1, mask_bytes, LOCAL_REGIONS_V2["working"])
            _v2_nonoverlap(((scores, scores + length * 4),
                            (mask, mask + mask_bytes),
                            (output, output + output_bytes)))
    elif opcode == 0x05:  # RMSNORM
        if tile_mask or op_arg0 or op_arg1 or length > 256:
            raise ValueError("RMSNORM scalar/tile/lane-count rule violated")
        size = ((length + 7) // 8) * 4
        x = local(0, size, LOCAL_REGIONS_V2["working"])
        gamma = local(1, size, LOCAL_REGIONS_V2["working"])
        y = local(2, size, LOCAL_REGIONS_V2["working"])
        require_unused(3)
        _v2_nonoverlap(((x, x + size), (gamma, gamma + size), (y, y + size)))
    elif opcode == 0x06:  # KV_APPEND
        if tile_mask or op_arg1 or length != 2:
            raise ValueError("KV_APPEND requires length=2 and zero tile/arg1")
        k = local(0, 8, LOCAL_REGIONS_V2["working"])
        v = local(1, 8, LOCAL_REGIONS_V2["working"])
        require_unused(2, 3)
        _v2_nonoverlap(((k, k + 8), (v, v + 8)))
    elif opcode == 0x07:  # KV_PREFIX_READ
        if tile_mask or length != 1:
            raise ValueError("KV_PREFIX_READ requires length=1 and zero tile mask")
        k = local(0, 4, LOCAL_REGIONS_V2["working"])
        v = local(1, 4, LOCAL_REGIONS_V2["working"])
        require_unused(2, 3)
        _v2_nonoverlap(((k, k + 4), (v, v + 4)))
    elif opcode == 0x08:  # OUTPUT_WRITEBACK
        if tile_mask or op_arg0 or op_arg1 or length > 256:
            raise ValueError("OUTPUT_WRITEBACK scalar/tile/length rule violated")
        source = local(0, length * 4, LOCAL_REGIONS_V2["working"])
        destination = require_slot(1, DESCRIPTOR_V2_SPACE_IOVA)
        _v2_iova_span(destination, length * 4)
        require_unused(2, 3)
    elif opcode == 0x09:  # REQUANTIZE_INT4
        if tile_mask or op_arg0 not in (0, 1) or op_arg1 or length > 256:
            raise ValueError("REQUANTIZE_INT4 scalar/tile/length rule violated")
        source = local(0, length * 4, LOCAL_REGIONS_V2["working"])
        params = local(1, 16, LOCAL_REGIONS_V2["working"])
        output_bytes = ((length + 7) // 8) * 4
        output = local(2, output_bytes, LOCAL_REGIONS_V2["working"])
        require_unused(3)
        _v2_nonoverlap(((source, source + length * 4), (params, params + 16),
                        (output, output + output_bytes)))
    elif opcode == 0x0A:  # RESIDUAL_ADD_INT4
        if tile_mask or op_arg0 or op_arg1 or length > 256:
            raise ValueError("RESIDUAL_ADD_INT4 scalar/tile/length rule violated")
        size = ((length + 7) // 8) * 4
        left = local(0, size, LOCAL_REGIONS_V2["working"])
        right = local(1, size, LOCAL_REGIONS_V2["working"])
        output = local(2, size, LOCAL_REGIONS_V2["working"])
        require_unused(3)
        _v2_nonoverlap(((left, left + size), (right, right + size), (output, output + size)))
    elif opcode == 0x0C:  # INPUT_TOKEN_LOAD
        if tile_mask or op_arg0 or op_arg1 or length > 512:
            raise ValueError("INPUT_TOKEN_LOAD scalar/tile/length rule violated")
        source = require_slot(0, DESCRIPTOR_V2_SPACE_IOVA)
        _v2_iova_span(source, length * 4)
        destination = local(1, length * 4, LOCAL_REGIONS_V2["working"])
        require_unused(2, 3)
    elif opcode == 0x0D:  # INT4_FEATURE_ASSEMBLE
        source_offset = tile_mask
        destination_offset = op_arg0
        if (not 1 <= length <= 16 or source_offset + length > 16
                or destination_offset + length > 16 or op_arg1 or flags):
            raise ValueError("INT4_FEATURE_ASSEMBLE feature interval/flags invalid")
        source_bytes = ((source_offset + length + 7) // 8) * 4
        destination_bytes = ((destination_offset + length + 7) // 8) * 4
        source = local(0, source_bytes, LOCAL_REGIONS_V2["working"])
        destination = local(1, destination_bytes, LOCAL_REGIONS_V2["working"])
        require_unused(2, 3)
        if source < destination + destination_bytes and destination < source + source_bytes:
            raise ValueError("INT4_FEATURE_ASSEMBLE source/destination spans overlap")
    elif opcode == 0x0B:  # ATTENTION_CONTEXT_MIX
        feature_offset = (flags << 1) | op_arg1
        if (tile_mask or not 1 <= op_arg0 <= 16 or length > 256
                or feature_offset + op_arg0 > 16):
            raise ValueError("ATTENTION_CONTEXT_MIX feature/tile/length rule violated")
        probability_bytes = ((length + 7) // 8) * 4
        probabilities = local(0, probability_bytes, LOCAL_REGIONS_V2["working"])
        values = local(1, length * 8, LOCAL_REGIONS_V2["kv_v"])
        if values & 0x7:
            raise ValueError("ATTENTION_CONTEXT_MIX V-cache row base must be 8-byte aligned")
        output_bytes = ((feature_offset + op_arg0 + 7) // 8) * 4
        output = local(2, output_bytes, LOCAL_REGIONS_V2["working"])
        require_unused(3)
        _v2_nonoverlap(((probabilities, probabilities + probability_bytes),
                        (values, values + length * 8),
                        (output, output + output_bytes)))



def requantize_accumulators_int4(
    accumulators: Sequence[int], multiplier: int, shift: int, *,
    relu: bool = True, accumulator_bits: int = 32,
) -> tuple[int, ...]:
    """Rev 1.5 bit-exact M5.1 requantization over the descriptor's u64 domain."""
    from orcus.quantized_mlp import requantize_int4 as _requantize_int4
    values = tuple(accumulators)
    if not values or any(type(x) is not int for x in values):
        raise ValueError("accumulators must be a nonempty integer sequence")
    if accumulator_bits not in (20, 32):
        raise ValueError("accumulator_bits must be 20 or 32")
    lo, hi = -(1 << (accumulator_bits - 1)), (1 << (accumulator_bits - 1)) - 1
    if any(x < lo or x > hi for x in values):
        raise ValueError(f"accumulator value exceeds signed {accumulator_bits}-bit range")
    if type(multiplier) is not int or not 0 <= multiplier < (1 << 64):
        raise ValueError("multiplier must be unsigned 64-bit")
    if type(shift) is not int or not 0 <= shift <= 30:
        raise ValueError("shift must be in [0, 30]")
    if type(relu) is not bool:
        raise ValueError("relu must be bool")
    return tuple(_requantize_int4(x, multiplier, shift, relu=relu) for x in values)


def saturating_residual_add_int4(
    left: Sequence[int], right: Sequence[int],
) -> tuple[int, ...]:
    """Rev 1.5 elementwise signed-INT4 residual add with saturation."""
    a, b = tuple(left), tuple(right)
    if not a or len(a) != len(b):
        raise ValueError("residual operands must be nonempty and equal length")
    if any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX for x in a + b):
        raise ValueError("residual operands must contain signed INT4 values")
    return tuple(saturate_int4(x + y) for x, y in zip(a, b))


def qk_score_int4(
    query: Sequence[int], key_rows: Sequence[Sequence[int]], *,
    feature_offset: int = 0, feature_count: Optional[int] = None,
    score_shift: int = 0,
) -> tuple[int, ...]:
    """Rev 1.5.2 Q·K scores with exact inherited M8 scaling and rounding."""
    q, rows = tuple(query), tuple(tuple(row) for row in key_rows)
    width = feature_count if feature_count is not None else len(q) - feature_offset
    if len(q) != 16 or not rows or len(rows) > 256:
        raise ValueError("Q must contain 16 lanes and K rows must be in [1, 256]")
    if (type(feature_offset) is not int or not 0 <= feature_offset <= 15
            or type(width) is not int or not 1 <= width <= 16
            or feature_offset + width > 16):
        raise ValueError("QK feature slice must fit within 16 lanes")
    if type(score_shift) is not int or not 0 <= score_shift <= 30:
        raise ValueError("score_shift must be in [0, 30]")
    if any(len(row) != 16 for row in rows):
        raise ValueError("each K row must contain exactly 16 lanes")
    if any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX
           for x in q + tuple(x for row in rows for x in row)):
        raise ValueError("Q and K operands must be signed INT4")
    denom_q8 = isqrt(width << 16)
    scores = []
    for row in rows:
        raw = sum(q[feature_offset + j] * row[feature_offset + j]
                  for j in range(width))
        scaled = round_divide_away(raw << 8, denom_q8)
        scores.append(round_shift_away(scaled, score_shift))
    return tuple(scores)


def ring_stage_activation(
    source_words: Sequence[int], destination_words: Sequence[int],
    destination_word_offset: int,
) -> tuple[int, ...]:
    """Rev 1.5.2 ordered model of ring writes into a destination Bank-1 image."""
    src, dst = tuple(source_words), tuple(destination_words)
    if not src or len(src) > 256:
        raise ValueError("ring staging requires 1..256 source words")
    if any(type(x) is not int or not 0 <= x <= 0xFFFFFFFF for x in src + dst):
        raise ValueError("ring staging words must be unsigned 32-bit")
    if type(destination_word_offset) is not int or destination_word_offset < 0:
        raise ValueError("destination_word_offset must be nonnegative")
    if destination_word_offset + len(src) > len(dst):
        raise ValueError("ring staging destination span exceeds Bank-1 image")
    result = list(dst)
    result[destination_word_offset:destination_word_offset + len(src)] = src
    return tuple(result)


def attention_context_mix_int4(
    probabilities: Sequence[int], value_rows: Sequence[Sequence[int]],
    feature_count: Optional[int] = None, *, feature_offset: int = 0,
) -> tuple[int, ...]:
    """Rev 1.5.2 M8 Attn×V over a selected head feature slice."""
    probs, rows = tuple(probabilities), tuple(tuple(row) for row in value_rows)
    if not probs or len(probs) != len(rows) or len(probs) > 256:
        raise ValueError("probabilities and V rows must have equal length in [1, 256]")
    if any(type(p) is not int or not 0 <= p <= 7 for p in probs) or sum(probs) != 7:
        raise ValueError("probabilities must be INT4 values in [0, 7] summing to 7")
    width = feature_count if feature_count is not None else (len(rows[0]) if rows else 0)
    if (type(width) is not int or not 1 <= width <= 16
            or type(feature_offset) is not int or not 0 <= feature_offset <= 15
            or feature_offset + width > 16):
        raise ValueError("feature_count/feature_offset must select a slice within 16 lanes")
    if any(len(row) < feature_offset + width for row in rows):
        raise ValueError("each V row must contain the selected feature slice")
    if any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX
           for row in rows for x in row[feature_offset:feature_offset + width]):
        raise ValueError("V values must be signed INT4")
    output = []
    for feature in range(width):
        accumulator = sum(probs[k] * rows[k][feature_offset + feature] for k in range(len(probs)))
        if not -(1 << 15) <= accumulator < (1 << 15):
            raise ValueError("context accumulator exceeds signed 16-bit range")
        output.append(saturate_int4(round_divide_away(accumulator, 7)))
    return tuple(output)


@dataclass
class HostBoundaryCounters:
    """Rev 1.5.3 handshake-derived host traffic ledger with saturating uint64 counters."""
    dma_read_address_handshakes: int = 0
    dma_read_bytes: int = 0
    dma_write_address_handshakes: int = 0
    dma_write_bytes: int = 0
    initialization_preload_bytes: int = 0
    weight_ingress_bytes: int = 0
    input_token_ingress_bytes: int = 0
    final_output_egress_bytes: int = 0
    forbidden_intermediate_activation_bytes: int = 0
    forbidden_kv_bytes: int = 0
    overflow: bool = False

    MAX_U64 = (1 << 64) - 1

    def _add(self, field_name: str, amount: int) -> None:
        if type(amount) is not int or amount < 0:
            raise ValueError("traffic increments must be nonnegative integers")
        current = getattr(self, field_name)
        total = current + amount
        if total > self.MAX_U64:
            setattr(self, field_name, self.MAX_U64)
            self.overflow = True
        else:
            setattr(self, field_name, total)

    def record_read_address_handshake(self) -> None:
        self._add("dma_read_address_handshakes", 1)

    def record_read_data_handshake(self, byte_count: int = 4, *, opcode: int,
                                   inference_window: bool) -> None:
        self._add("dma_read_bytes", byte_count)
        if opcode == 0x01:
            self._add("weight_ingress_bytes", byte_count)
            if not inference_window:
                self._add("initialization_preload_bytes", byte_count)
        elif opcode == 0x0C:
            self._add("input_token_ingress_bytes", byte_count)
        else:
            self._add("forbidden_intermediate_activation_bytes", byte_count)

    def record_write_address_handshake(self) -> None:
        self._add("dma_write_address_handshakes", 1)

    def record_write_data_handshake(self, byte_count: int = 4, *, opcode: int,
                                    inference_window: bool) -> None:
        self._add("dma_write_bytes", byte_count)
        if opcode == 0x08 and inference_window:
            self._add("final_output_egress_bytes", byte_count)
        else:
            self._add("forbidden_intermediate_activation_bytes", byte_count)

    def record_forbidden_kv_handshake(self, byte_count: int = 8) -> None:
        self._add("forbidden_kv_bytes", byte_count)

    @property
    def zero_spill(self) -> bool:
        return (not self.overflow and
                self.forbidden_intermediate_activation_bytes == 0 and
                self.forbidden_kv_bytes == 0)


def execute_int4_layer_chain(
    activations: Sequence[int],
    layers: Sequence[tuple[Sequence[Sequence[int]], int, int, bool]],
) -> tuple[tuple[int, ...], ...]:
    """Execute dense signed-INT4 layers with explicit per-layer requantization.

    Each layer is (output_weight_rows, multiplier, shift, relu). The returned
    tuple includes every layer output, making producer/consumer boundaries
    independently comparable against RTL. This is an arithmetic oracle only;
    it does not claim that descriptor scheduling or SRAM dataflow is integrated.
    """
    current = tuple(activations)
    if not current or any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX
                          for x in current):
        raise ValueError("initial activations must be nonempty signed INT4")
    outputs = []
    for weights, multiplier, shift, relu in layers:
        rows = tuple(tuple(row) for row in weights)
        if not rows or any(len(row) != len(current) for row in rows):
            raise ValueError("each output weight row must match the current activation width")
        accumulators = tuple(dot_int4(row, current) for row in rows)
        current = requantize_accumulators_int4(
            accumulators, multiplier, shift, relu=relu, accumulator_bits=32
        )
        outputs.append(current)
    if not outputs:
        raise ValueError("layer chain must contain at least one layer")
    return tuple(outputs)

def encode_descriptor_v2(opcode: int, tile_mask: int, length: int,
                         slots: Sequence[tuple[int, int]], *,
                         op_arg0: int = 0, op_arg1: int = 0,
                         descriptor_tag: int = 0, flags: int = 0) -> int:
    """Encode and validate the exact 320-bit M11 Revision 1.3 descriptor."""
    validate_descriptor_v2(opcode, tile_mask, length, op_arg0, op_arg1,
                           descriptor_tag, slots, flags)
    header = (opcode | (DESCRIPTOR_V2_VERSION << 8) | (tile_mask << 16)
              | (length << 20) | (op_arg0 << 36) | (op_arg1 << 44)
              | (descriptor_tag << 45) | (flags << 61))
    word = header
    for index, slot in enumerate(slots):
        space, address = _descriptor_v2_slot(slot)
        word |= ((space << 62) | address) << (64 + index * 64)
    return word


def decode_descriptor_v2(word: int) -> dict:
    """Decode and fail-closed validate an unsigned 320-bit M11 descriptor."""
    if type(word) is not int or not 0 <= word < (1 << DESCRIPTOR_V2_BITS):
        raise ValueError("descriptor must be unsigned 320-bit")
    opcode = word & 0xFF
    version = (word >> 8) & 0xFF
    tile_mask = (word >> 16) & 0xF
    length = (word >> 20) & 0xFFFF
    op_arg0 = (word >> 36) & 0xFF
    op_arg1 = (word >> 44) & 1
    descriptor_tag = (word >> 45) & 0xFFFF
    flags = (word >> 61) & 0x7
    if version != DESCRIPTOR_V2_VERSION:
        raise ValueError("unsupported descriptor version")
    slots = []
    for index in range(DESCRIPTOR_V2_SLOT_COUNT):
        raw = (word >> (64 + index * 64)) & ((1 << 64) - 1)
        slots.append(((raw >> 62) & 3, raw & ((1 << 62) - 1)))
    validate_descriptor_v2(opcode, tile_mask, length, op_arg0, op_arg1,
                           descriptor_tag, slots, flags)
    return {"opcode": opcode, "version": version, "tile_mask": tile_mask,
            "length": length, "op_arg0": op_arg0, "op_arg1": op_arg1,
            "feature_offset": ((flags << 1) | op_arg1) if opcode == 0x0B else ((op_arg0 >> 4) & 0xF) if opcode == 0x0E else 0,
            "descriptor_tag": descriptor_tag, "flags": flags,
            "slots": tuple(slots)}


def compile_int4_chain_descriptors_v2(
    activations: Sequence[int],
    layers: Sequence[tuple[Sequence[Sequence[int]], int, int, bool]],
    *,
    output_iova: int = 0x100000,
    tag_base: int = 0x5000,
) -> dict:
    """Compile dense INT4 layers into a serialized Rev 1.5.3 top-level program.

    The compiler models the RTL's four 8-lane compute tiles. Each COMPUTE
    descriptor produces four signed-20 accumulators; output-channel groups
    are tiled in groups of four. REQUANTIZE_INT4 packs the layer output, and
    RING_TRANSFER activation-staging descriptors replicate each packed
    eight-lane word into the four Bank-1 tile operand slots consumed by the
    next COMPUTE descriptor. All descriptors are encoded and validated by
    encode_descriptor_v2; no host DMA is inserted between layers.

    Returns descriptor records, Bank-0/Bank-1 initialization images, exact
    accumulator/activation goldens, and allocation metadata. This is a
    deterministic program compiler; RTL execution evidence is supplied only
    by the separate top-level Icarus regression.
    """
    current = tuple(activations)
    if not current or any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX
                          for x in current):
        raise ValueError("initial activations must be nonempty signed INT4")
    if type(output_iova) is not int or output_iova < 0 or output_iova & 3:
        raise ValueError("output_iova must be a nonnegative 4-byte-aligned address")
    if output_iova >= (1 << DESCRIPTOR_V2_ADDRESS_BITS):
        raise ValueError("output_iova exceeds the 62-bit descriptor address space")
    if type(tag_base) is not int or not 0 <= tag_base <= 0xFFFF:
        raise ValueError("tag_base must be unsigned 16-bit")
    if not layers:
        raise ValueError("layer chain must contain at least one layer")

    bank0_cursor = LOCAL_REGIONS_V2["weights"][0]
    bank1_cursor = LOCAL_REGIONS_V2["working"][0]
    bank0_init: dict[int, int] = {}
    bank1_init: dict[int, int] = {}
    program: list[dict] = []
    layer_records: list[dict] = []
    next_tag = tag_base

    def alloc_bank0(size: int) -> int:
        nonlocal bank0_cursor
        if type(size) is not int or size <= 0 or size & 3:
            raise ValueError("Bank-0 allocation must be a positive word-aligned byte span")
        address = bank0_cursor
        bank0_cursor += size
        if bank0_cursor > LOCAL_REGIONS_V2["weights"][1]:
            raise ValueError("compiled weights exceed Bank-0 [0,576) capacity")
        return address

    def alloc_bank1(size: int) -> int:
        nonlocal bank1_cursor
        if type(size) is not int or size <= 0 or size & 3:
            raise ValueError("Bank-1 allocation must be a positive word-aligned byte span")
        address = bank1_cursor
        bank1_cursor += size
        if bank1_cursor > LOCAL_REGIONS_V2["working"][1]:
            raise ValueError("compiled working set exceeds Bank-1 [2048,4096) capacity")
        return address

    def append_descriptor(kind: str, opcode: int, descriptor: int, **metadata) -> None:
        nonlocal next_tag
        if next_tag > 0xFFFF:
            raise ValueError("descriptor tag allocation exceeds 16-bit range")
        decoded = decode_descriptor_v2(descriptor)
        if decoded["descriptor_tag"] != next_tag:
            raise AssertionError("compiler tag/descriptor mismatch")
        program.append({
            "kind": kind, "opcode": opcode, "tag": next_tag,
            "descriptor": descriptor, **metadata,
        })
        next_tag += 1

    def activation_words(values: Sequence[int]) -> tuple[int, ...]:
        return tuple(pack_int4(tuple(values[i:i + 8]) +
                               (0,) * (8 - len(values[i:i + 8])))
                     for i in range(0, len(values), 8))

    # Initial input is materialized as four tile-local operand words per K row.
    initial_k_rows = (len(current) + 7) // 8
    activation_base = alloc_bank1(initial_k_rows * 16)
    initial_chunks = [
        tuple(current[k * 8:(k + 1) * 8]) +
        (0,) * (8 - len(current[k * 8:(k + 1) * 8]))
        for k in range(initial_k_rows)
    ]
    for k, chunk in enumerate(initial_chunks):
        packed = pack_int4(chunk)
        for tile in range(4):
            byte_address = activation_base + (k * 4 + tile) * 4
            bank1_init[byte_address] = packed

    for layer_index, layer in enumerate(layers):
        if not isinstance(layer, (tuple, list)) or len(layer) != 4:
            raise ValueError("each layer must be (weight_rows, multiplier, shift, relu)")
        weights, multiplier, shift, relu = layer
        rows = tuple(tuple(row) for row in weights)
        if not rows or any(len(row) != len(current) for row in rows):
            raise ValueError("each output weight row must match the current activation width")
        if any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX
               for row in rows for x in row):
            raise ValueError("layer weights must contain signed INT4 values")
        # Validate quantization metadata and the signed-20 accumulator domain.
        if type(multiplier) is not int or not 0 <= multiplier < (1 << 64):
            raise ValueError("multiplier must be unsigned 64-bit")
        if type(shift) is not int or not 0 <= shift <= 30:
            raise ValueError("shift must be in [0, 30]")
        if type(relu) is not bool:
            raise ValueError("relu must be bool")

        k_rows = (len(current) + 7) // 8
        if not 1 <= k_rows <= 36:
            raise ValueError("legacy COMPUTE supports 1..36 K rows")
        if activation_base + k_rows * 16 > LOCAL_REGIONS_V2["working"][1]:
            raise ValueError("activation operand span exceeds Bank-1")
        output_count = len(rows)
        groups = (output_count + 3) // 4
        accumulator_base = alloc_bank1(groups * 16)
        parameter_base = alloc_bank1(16)
        packed_output_base = alloc_bank1(((output_count + 7) // 8) * 4)

        expected_accumulators = tuple(dot_int4(row, current) for row in rows)
        if any(value < -(1 << 19) or value >= (1 << 19)
               for value in expected_accumulators):
            raise ValueError("layer accumulator exceeds signed-20 RTL range")
        expected_output = requantize_accumulators_int4(
            expected_accumulators, multiplier, shift, relu=relu,
            accumulator_bits=20,
        )
        packed_output_words = activation_words(expected_output)

        # Four words per K row: one packed 8-lane vector for each tile.
        for group in range(groups):
            weight_base = alloc_bank0(k_rows * 16)
            for k in range(k_rows):
                for tile in range(4):
                    output_channel = group * 4 + tile
                    if output_channel < output_count:
                        source = rows[output_channel][k * 8:(k + 1) * 8]
                    else:
                        source = ()
                    chunk = tuple(source) + (0,) * (8 - len(source))
                    bank0_init[weight_base + (k * 4 + tile) * 4] = pack_int4(chunk)
            valid_lanes = min(4, output_count - group * 4)
            tile_mask = (1 << valid_lanes) - 1
            compute = encode_descriptor_v2(
                0x02, tile_mask, k_rows,
                ((DESCRIPTOR_V2_SPACE_LOCAL, weight_base),
                 (DESCRIPTOR_V2_SPACE_LOCAL, activation_base),
                 (DESCRIPTOR_V2_SPACE_LOCAL, accumulator_base + group * 16),
                 (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
                descriptor_tag=next_tag,
            )
            append_descriptor(
                "compute", 0x02, compute, layer=layer_index, group=group,
                weight_base=weight_base, activation_base=activation_base,
                accumulator_base=accumulator_base + group * 16,
                expected_accumulators=tuple(
                    expected_accumulators[group * 4:group * 4 + valid_lanes]
                ),
            )

        parameter_words = (
            multiplier & 0xFFFFFFFF,
            (multiplier >> 32) & 0xFFFFFFFF,
            shift | (int(relu) << 8),
            0,
        )
        for word_index, word in enumerate(parameter_words):
            bank1_init[parameter_base + word_index * 4] = word

        requantize = encode_descriptor_v2(
            0x09, 0, output_count,
            ((DESCRIPTOR_V2_SPACE_LOCAL, accumulator_base),
             (DESCRIPTOR_V2_SPACE_LOCAL, parameter_base),
             (DESCRIPTOR_V2_SPACE_LOCAL, packed_output_base),
             (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
            op_arg0=0, descriptor_tag=next_tag,
        )
        append_descriptor(
            "requantize", 0x09, requantize, layer=layer_index,
            accumulator_base=accumulator_base, parameter_base=parameter_base,
            output_base=packed_output_base, expected_output=expected_output,
            expected_packed_words=packed_output_words,
        )

        layer_records.append({
            "layer": layer_index, "input_width": len(current),
            "output_width": output_count, "k_rows": k_rows,
            "activation_base": activation_base,
            "accumulator_base": accumulator_base,
            "accumulator_span_bytes": groups * 16,
            "parameter_base": parameter_base,
            "output_base": packed_output_base,
            "output_span_bytes": len(packed_output_words) * 4,
            "expected_accumulators": expected_accumulators,
            "expected_output": expected_output,
            "expected_packed_words": packed_output_words,
        })

        if layer_index + 1 < len(layers):
            next_width = output_count
            next_k_rows = (next_width + 7) // 8
            next_activation_base = alloc_bank1(next_k_rows * 16)
            # The ring is the on-chip fan-out path: one packed output word is
            # staged into each tile's operand slot for each K row.
            for k in range(next_k_rows):
                source_address = packed_output_base + k * 4
                for tile in range(4):
                    destination_address = next_activation_base + (k * 4 + tile) * 4
                    ring = encode_descriptor_v2(
                        0x03, 0b0001, 1,
                        ((DESCRIPTOR_V2_SPACE_LOCAL, source_address),
                         (DESCRIPTOR_V2_SPACE_LOCAL, destination_address),
                         (DESCRIPTOR_V2_SPACE_LOCAL, 0),
                         (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
                        op_arg0=tile, descriptor_tag=next_tag,
                    )
                    append_descriptor(
                        "activation_stage", 0x03, ring, layer=layer_index,
                        tile=tile, k_row=k, source_address=source_address,
                        destination_address=destination_address,
                        expected_word=packed_output_words[k],
                    )
            activation_base = next_activation_base

        current = expected_output

    final_record = layer_records[-1]
    final_words = final_record["expected_packed_words"]
    writeback = encode_descriptor_v2(
        0x08, 0, len(final_words),
        ((DESCRIPTOR_V2_SPACE_LOCAL, final_record["output_base"]),
         (DESCRIPTOR_V2_SPACE_IOVA, output_iova),
         (DESCRIPTOR_V2_SPACE_LOCAL, 0),
         (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
        descriptor_tag=next_tag,
    )
    append_descriptor("output_writeback", 0x08, writeback,
                      output_iova=output_iova, expected_words=final_words)

    return {
        "descriptors": tuple(program),
        "descriptor_words": tuple(item["descriptor"] for item in program),
        "bank0_init": tuple(sorted(bank0_init.items())),
        "bank1_init": tuple(sorted(bank1_init.items())),
        "layers": tuple(layer_records),
        "final_output": tuple(current),
        "final_output_words": tuple(final_words),
        "output_iova": output_iova,
        "bank0_used_bytes": bank0_cursor - LOCAL_REGIONS_V2["weights"][0],
        "bank1_used_bytes": bank1_cursor - LOCAL_REGIONS_V2["working"][0],
        "bank1_end_address": bank1_cursor,
    }


def execute_m8_local_kv_v2(block: TransformerBlock, tokens: Sequence[Sequence[int]]) -> dict:
    """Execute the M8 integer golden with explicit Bank-2/Bank-3 KV semantics.

    K/V rows are padded to the frozen 16-lane, 8-byte-per-token layout.
    KV_APPEND commits each token only after both 32-bit beats of both planes
    are present. KV_PREFIX_READ is modeled as two atomic half-row reads per
    token. Each causal query may observe only the committed prefix; QK and
    Attn×V use the selected head feature slice. The arithmetic result is
    checked against the inherited M8 reference before it is returned.

    This is a local-KV golden and storage-accounting model, not top-level
    execution evidence. The top-level RTL exposes INPUT_TOKEN_LOAD ingress,
    ATTENTION_CONTEXT_MIX and INT4_FEATURE_ASSEMBLE; the Rev 1.5.7 compiler
    and closed-loop Icarus matrix must validate their complete composition.
    """
    from orcus.transformer_block import validate_transformer

    sequence, width, hidden = validate_transformer(block, tokens)
    if width > 16:
        raise ValueError("local Bank-2/Bank-3 KV rows support at most 16 features")
    if not block.causal:
        raise ValueError("M8 local-KV v2 currently requires causal attention")

    reference = _m8_run_transformer_golden(block, tokens)
    head_dim = width // block.num_heads
    q_rows = reference["q"]
    k_rows = reference["k"]
    v_rows = reference["v"]

    bank2_rows: list[Optional[tuple[int, ...]]] = [None] * sequence
    bank3_rows: list[Optional[tuple[int, ...]]] = [None] * sequence
    committed: set[int] = set()
    append_trace: list[dict] = []
    prefix_read_trace: list[dict] = []
    local_scores = [[[0] * sequence for _ in range(sequence)]
                    for _ in range(block.num_heads)]
    local_probabilities = [[[0] * sequence for _ in range(sequence)]
                           for _ in range(block.num_heads)]
    local_context = [[0] * width for _ in range(sequence)]

    def pad_row(row: Sequence[int]) -> tuple[int, ...]:
        return tuple(row) + (0,) * (16 - len(row))

    def append_token(token_index: int) -> None:
        if token_index in committed:
            raise ValueError("KV_APPEND cannot recommit an already committed token")
        k_row = pad_row(k_rows[token_index])
        v_row = pad_row(v_rows[token_index])
        # The 64-bit rows are committed only after both 32-bit beats land.
        k_words = (pack_int4(k_row[:8]), pack_int4(k_row[8:16]))
        v_words = (pack_int4(v_row[:8]), pack_int4(v_row[8:16]))
        bank2_rows[token_index] = k_row
        bank3_rows[token_index] = v_row
        committed.add(token_index)
        append_trace.append({
            "token": token_index, "k_words": k_words, "v_words": v_words,
            "k_bytes": 8, "v_bytes": 8, "committed_after_both_beats": True,
        })

    def prefix_read(token_index: int, half: int) -> tuple[int, int]:
        if token_index not in committed or half not in (0, 1):
            raise ValueError("KV_PREFIX_READ requires a committed token and half 0/1")
        k_row = bank2_rows[token_index]
        v_row = bank3_rows[token_index]
        assert k_row is not None and v_row is not None
        k_word = pack_int4(k_row[half * 8:(half + 1) * 8])
        v_word = pack_int4(v_row[half * 8:(half + 1) * 8])
        # Decode the two 32-bit return words exactly as the Bank-1 prefix
        # adapter would observe them.
        if unpack_int4(k_word) != k_row[half * 8:(half + 1) * 8]:
            raise AssertionError("Bank-2 prefix readback mismatch")
        if unpack_int4(v_word) != v_row[half * 8:(half + 1) * 8]:
            raise AssertionError("Bank-3 prefix readback mismatch")
        prefix_read_trace.append({
            "token": token_index, "half": half,
            "k_word": k_word, "v_word": v_word,
        })
        return k_word, v_word

    for query_index in range(sequence):
        append_token(query_index)
        # Prefix-read is independently checked for both 32-bit halves. The
        # attention datapaths below still use the atomic 64-bit row view.
        prefix_read(query_index, 0)
        prefix_read(query_index, 1)
        prefix_length = query_index + 1
        visible_k = bank2_rows[:prefix_length]
        visible_v = bank3_rows[:prefix_length]
        if any(row is None for row in visible_k + visible_v):
            raise AssertionError("uncommitted KV row entered a causal prefix")
        q_row = pad_row(q_rows[query_index])

        for head in range(block.num_heads):
            feature_offset = head * head_dim
            scores = qk_score_int4(
                q_row, visible_k, feature_offset=feature_offset,
                feature_count=head_dim, score_shift=block.score_shift,
            )
            probabilities = integer_softmax_int4(scores)
            context_slice = attention_context_mix_int4(
                probabilities, visible_v, feature_count=head_dim,
                feature_offset=feature_offset,
            )
            local_scores[head][query_index][:prefix_length] = scores
            local_probabilities[head][query_index][:prefix_length] = probabilities
            local_context[query_index][feature_offset:feature_offset + head_dim] = context_slice

    if local_scores != reference["scores"]:
        raise AssertionError("local Bank-2 QK scores differ from the M8 reference")
    if local_probabilities != reference["probabilities"]:
        raise AssertionError("local causal Softmax probabilities differ from the M8 reference")
    if local_context != reference["context"]:
        raise AssertionError("local Bank-3 context mix differs from the M8 reference")

    def matrix_storage_bytes(matrix: Sequence[Sequence[int]]) -> int:
        rows = len(matrix)
        columns = len(matrix[0])
        return ((rows + 3) // 4) * ((columns + 7) // 8) * 16

    bank0_weight_total_bytes = sum(matrix_storage_bytes(matrix) for matrix in (
        block.q_weights, block.k_weights, block.v_weights,
        block.ffn1_weights, block.ffn2_weights,
    ))
    qkv_weight_resident_bytes = sum(matrix_storage_bytes(matrix) for matrix in (
        block.q_weights, block.k_weights, block.v_weights,
    ))
    ffn1_group_weight_bytes = ((width + 7) // 8) * 16
    ffn2_group_weight_bytes = ((hidden + 7) // 8) * 16
    bank0_weight_bytes = max(qkv_weight_resident_bytes, ffn1_group_weight_bytes,
                             ffn2_group_weight_bytes)
    kv_k_bytes = sequence * 8
    kv_v_bytes = sequence * 8
    kv_cache_bytes = kv_k_bytes + kv_v_bytes

    vector_bytes = ((width + 7) // 8) * 4
    hidden_bytes = ((hidden + 7) // 8) * 4
    probability_bytes = ((sequence + 7) // 8) * 4
    qkv_stage_bytes = ((width + 7) // 8) * 16
    ffn2_stage_bytes = ((hidden + 7) // 8) * 16
    qkv_scratch = 128 + qkv_stage_bytes + 128
    qk_stream_scratch = 128 + 128 + 128
    context_scratch = 128 + 128 + 128
    ffn1_scratch = 128 + qkv_stage_bytes + 128 + 128
    ffn2_scratch = 128 + ffn2_stage_bytes + 128 + 128
    bank1_scratch_peak_bytes = max(qkv_scratch, qk_stream_scratch,
                                   context_scratch, ffn1_scratch, ffn2_scratch)
    working_set_bytes = bank0_weight_bytes + bank1_scratch_peak_bytes + kv_cache_bytes
    if bank0_weight_bytes > BANK0_WEIGHT_BYTES:
        raise ValueError("M8 resident weight window exceeds the 576-byte Bank-0 contract")
    if bank1_scratch_peak_bytes > M8_BANK1_WORKING_BYTES:
        raise ValueError("M8 liveness schedule exceeds the 1-KiB Bank-1 working allocation")
    if kv_cache_bytes > 2 * KV_PLANE_BYTES:
        raise ValueError("M8 local KV cache exceeds Bank-2/Bank-3 capacity")
    if working_set_bytes > TOTAL_LOCAL_BYTES:
        raise ValueError("M8 local working set exceeds 8-KiB total SRAM capacity")

    host_boundary = HostBoundaryCounters()
    result = dict(reference)
    result["scores"] = local_scores
    result["probabilities"] = local_probabilities
    result["context"] = local_context
    result["kv_cache"] = {
        "placement": "on-chip Bank-2 K / Bank-3 V",
        "append_transactions": sequence,
        "prefix_read_transactions": 2 * sequence,
        "committed_tokens": len(committed),
        "k_bytes": kv_k_bytes,
        "v_bytes": kv_v_bytes,
        "local_kv_bytes": kv_cache_bytes,
        "host_kv_bytes": 0,
        "host_intermediate_activation_bytes": 0,
        "forbidden_kv_bytes": host_boundary.forbidden_kv_bytes,
        "forbidden_intermediate_bytes": host_boundary.forbidden_intermediate_activation_bytes,
        "zero_spill": host_boundary.zero_spill,
    }
    result["local_kv_trace"] = {
        "bank2_rows": tuple(bank2_rows),
        "bank3_rows": tuple(bank3_rows),
        "append": tuple(append_trace),
        "prefix_read": tuple(prefix_read_trace),
    }
    result["working_set"] = {
        "bank0_weight_bytes": bank0_weight_bytes,
        "bank0_weight_total_bytes": bank0_weight_total_bytes,
        "bank1_scratch_peak_bytes": bank1_scratch_peak_bytes,
        "bank1_allocation_bytes": M8_BANK1_WORKING_BYTES,
        "bank2_kv_bytes": kv_k_bytes,
        "bank3_kv_bytes": kv_v_bytes,
        "resident_working_set_bytes": working_set_bytes,
        "capacity_bytes": TOTAL_LOCAL_BYTES,
        "allowed_input_ingress_bytes": sequence * (((width + 7) // 8) * 4),
        "input_ingress_is_top_level_integrated": True,
    }
    result["host_boundary"] = {
        "forbidden_intermediate_bytes": host_boundary.forbidden_intermediate_activation_bytes,
        "forbidden_kv_bytes": host_boundary.forbidden_kv_bytes,
        "counter_overflow": host_boundary.overflow,
        "zero_spill": host_boundary.zero_spill,
    }
    result["local_kv_golden_match"] = True
    return result


def _vector(values: Sequence[int], width: int, name: str) -> tuple[int, ...]:
    items = tuple(int(v) for v in values)
    if len(items) != width:
        raise ValueError(f"{name} must have length {width}, got {len(items)}")
    for v in items:
        if v < -8 or v > 7:
            raise ValueError(f"{name} value {v} out of signed INT4 range [-8, 7]")
    return items


def compile_m8_block_descriptors_v2(
    block,
    tokens: Sequence[Sequence[int]],
    *,
    host_iova_base: int = 0x100000,
    output_iova_base: int = 0x400000,
    tag_base: int = 0x6000,
) -> dict:
    """Compile a causal d_model=16 M8 Transformer block into a closed-loop M11 program.

    The program uses descriptor-driven WEIGHT_LOAD / INPUT_TOKEN_LOAD ingress,
    Bank-1 ring staging, four-tile INT4 projections, local KV_APPEND, fused
    QK_SOFTMAX_STREAM, Bank-3 context mixing, residual/RMSNorm, FFN and final
    OUTPUT_WRITEBACK. No intermediate activation or KV vector is written to
    host memory. Bank-1 uses a fixed 1,024-byte allocation [2048,3072); the
    phase liveness proof reports the high-water live bytes separately.

    This is a deterministic compiler and golden-package generator. Hardware
    execution evidence is supplied only by the separate top-level Icarus test.
    """
    from orcus.transformer_block import validate_transformer

    sequence, width, hidden = validate_transformer(block, tokens)
    if width != 16:
        raise ValueError("M8 v2 top-level compiler currently requires d_model=16")
    if not block.causal:
        raise ValueError("M8 v2 top-level compiler requires causal attention")
    if hidden > 256 or ((hidden + 7) // 8) > 36:
        raise ValueError("FFN hidden width exceeds the 36-row compute-engine limit")
    if type(host_iova_base) is not int or host_iova_base < 0 or host_iova_base & 3:
        raise ValueError("host_iova_base must be a nonnegative 4-byte-aligned IOVA")
    if type(output_iova_base) is not int or output_iova_base < 0 or output_iova_base & 7:
        raise ValueError("output_iova_base must be a nonnegative 8-byte-aligned IOVA")
    if host_iova_base >= (1 << DESCRIPTOR_V2_ADDRESS_BITS) or output_iova_base >= (1 << DESCRIPTOR_V2_ADDRESS_BITS):
        raise ValueError("host IOVA exceeds the 62-bit descriptor address space")
    if type(tag_base) is not int or not 0 <= tag_base <= 0xFFFF:
        raise ValueError("tag_base must be unsigned 16-bit")

    reference = _m8_run_transformer_golden(block, tokens)
    local_reference = execute_m8_local_kv_v2(block, tokens)
    if not reference["full_prefix_recompute_match"] or not local_reference["local_kv_golden_match"]:
        raise AssertionError("M8 reference/local-KV arithmetic cross-check failed")

    # Fixed, non-overlapping Bank-1 allocation. Small temporaries share the
    # 128-byte scratch region according to the descriptor lifetimes below.
    ZERO_BASE = 2048
    ACT_BASE = 2176
    HIDDEN_BASE = 2688
    PROB_BASE = 2816
    SCRATCH_BASE = 2944
    INPUT_BASE = SCRATCH_BASE
    QUERY_BASE = SCRATCH_BASE + 8
    K_BASE = SCRATCH_BASE + 16
    V_BASE = SCRATCH_BASE + 24
    CONTEXT_BASE = SCRATCH_BASE + 32
    RESIDUAL1_BASE = SCRATCH_BASE + 40
    NORM1_BASE = SCRATCH_BASE + 48
    FFN2_OUT_BASE = SCRATCH_BASE + 56
    RESIDUAL2_BASE = SCRATCH_BASE + 64
    NORM2_BASE = SCRATCH_BASE + 72
    GAMMA_BASE = SCRATCH_BASE + 80
    CONTROL_BASE = SCRATCH_BASE + 88
    PARAM_BASE = SCRATCH_BASE + 92
    ACCUM_BASE = SCRATCH_BASE + 108
    GROUP_BASE = SCRATCH_BASE + 124
    BANK1_LIMIT = 3072
    bank1_layout = {
        "zero_fill": (ZERO_BASE, 128),
        "activation_stage": (ACT_BASE, 512),
        "ffn_hidden": (HIDDEN_BASE, 128),
        "probabilities": (PROB_BASE, 128),
        "small_scratch": (SCRATCH_BASE, 128),
    }
    ordered_spans = sorted((base, base + size, name) for name, (base, size) in bank1_layout.items())
    if ordered_spans[0][0] != 2048 or ordered_spans[-1][1] != BANK1_LIMIT:
        raise AssertionError("Bank-1 static allocation does not exactly cover [2048,3072)")
    for left, right in zip(ordered_spans, ordered_spans[1:]):
        if left[1] != right[0]:
            raise AssertionError("Bank-1 static allocation contains a gap or overlap")

    program: list[dict] = []
    host_memory_words: dict[int, int] = {}
    host_cursor = host_iova_base

    def add_host_words(words: Sequence[int]) -> int:
        nonlocal host_cursor
        values = tuple(words)
        if not values:
            raise ValueError("host memory allocations must not be empty")
        if host_cursor & 3:
            host_cursor = (host_cursor + 3) & ~3
        base = host_cursor
        for index, value in enumerate(values):
            if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
                raise ValueError("host memory image contains a non-uint32 word")
            host_memory_words[base + index * 4] = value
        host_cursor += len(values) * 4
        if host_cursor >= (1 << DESCRIPTOR_V2_ADDRESS_BITS):
            raise ValueError("host memory image exceeds the 62-bit IOVA space")
        return base

    def matrix_group_words(matrix: Sequence[Sequence[int]], group: int, k_rows: int) -> tuple[int, ...]:
        words = []
        for k_row in range(k_rows):
            for tile in range(4):
                channel = group * 4 + tile
                if channel < len(matrix):
                    values = tuple(matrix[channel][k_row * 8:(k_row + 1) * 8])
                else:
                    values = ()
                padded = values + (0,) * (8 - len(values))
                words.append(pack_int4(padded))
        return tuple(words)

    def matrix_words(matrix: Sequence[Sequence[int]]) -> tuple[int, ...]:
        k_rows = (len(matrix[0]) + 7) // 8
        groups = (len(matrix) + 3) // 4
        return tuple(word for group in range(groups)
                     for word in matrix_group_words(matrix, group, k_rows))

    qkv_matrices = {
        "Q": (block.q_weights, 0),
        "K": (block.k_weights, 128),
        "V": (block.v_weights, 256),
    }
    qkv_iovas = {
        name: add_host_words(matrix_words(matrix))
        for name, (matrix, _) in qkv_matrices.items()
    }

    ffn1_k_rows = (width + 7) // 8
    ffn1_groups = (hidden + 3) // 4
    ffn1_iovas = tuple(
        add_host_words(matrix_group_words(block.ffn1_weights, group, ffn1_k_rows))
        for group in range(ffn1_groups)
    )
    ffn2_k_rows = (hidden + 7) // 8
    ffn2_groups = (width + 3) // 4
    ffn2_iovas = tuple(
        add_host_words(matrix_group_words(block.ffn2_weights, group, ffn2_k_rows))
        for group in range(ffn2_groups)
    )

    def parameter_words(shift: int, relu: bool = False) -> tuple[int, int, int, int]:
        return (1, 0, shift | (int(relu) << 8), 0)

    projection_param_iova = add_host_words(parameter_words(block.projection_shift))
    ffn1_param_iova = add_host_words(parameter_words(block.ffn1_shift, True))
    ffn2_param_iova = add_host_words(parameter_words(block.ffn2_shift))
    gamma_attn = _vector(block.gamma_attn, width, "gamma_attn")
    gamma_ffn = _vector(block.gamma_ffn, width, "gamma_ffn")
    gamma_attn_iova = add_host_words((pack_int4(gamma_attn[:8]), pack_int4(gamma_attn[8:])))
    gamma_ffn_iova = add_host_words((pack_int4(gamma_ffn[:8]), pack_int4(gamma_ffn[8:])))
    control_iova = add_host_words((block.score_shift,))
    token_iovas = tuple(
        add_host_words((pack_int4(tuple(row[:8])), pack_int4(tuple(row[8:16]))))
        for row in tokens
    )

    def emit(kind: str, opcode: int, tile_mask: int, length: int,
             slots: Sequence[tuple[int, int]], *, op_arg0: int = 0,
             op_arg1: int = 0, flags: int = 0, token: Optional[int] = None,
             **metadata) -> int:
        tag = (tag_base + len(program)) & 0xFFFF
        descriptor = encode_descriptor_v2(
            opcode, tile_mask, length, slots, op_arg0=op_arg0,
            op_arg1=op_arg1, descriptor_tag=tag, flags=flags,
        )
        decoded = decode_descriptor_v2(descriptor)
        if decoded["descriptor_tag"] != tag:
            raise AssertionError("M8 compiler descriptor tag mismatch")
        program.append({
            "sequence": len(program), "kind": kind, "opcode": opcode,
            "tag": tag, "descriptor": descriptor, "token": token, **metadata,
        })
        return descriptor

    def input_load(iova: int, destination: int, words: int, *, token: Optional[int], purpose: str) -> None:
        emit("input_ingress", 0x0C, 0, words,
             ((DESCRIPTOR_V2_SPACE_IOVA, iova),
              (DESCRIPTOR_V2_SPACE_LOCAL, destination),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             token=token, purpose=purpose, bytes=words * 4)

    def weight_load(iova: int, destination: int, words: int, *, token: Optional[int], purpose: str) -> None:
        emit("weight_ingress", 0x01, 0xF, words,
             ((DESCRIPTOR_V2_SPACE_IOVA, iova),
              (DESCRIPTOR_V2_SPACE_LOCAL, destination),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             token=token, purpose=purpose, bytes=words * 4)

    def ring_copy(source: int, destination: int, words: int, *, token: int, purpose: str) -> None:
        emit("local_ring_copy", 0x03, 0x1, words,
             ((DESCRIPTOR_V2_SPACE_LOCAL, source),
              (DESCRIPTOR_V2_SPACE_LOCAL, destination),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             op_arg0=0, token=token, purpose=purpose, bytes=words * 4)

    def stage_activation(source: int, k_rows: int, *, token: int, purpose: str) -> None:
        for k_row in range(k_rows):
            source_word = source + k_row * 4
            for tile in range(4):
                destination_word = ACT_BASE + (k_row * 4 + tile) * 4
                emit("activation_stage", 0x03, 1 << tile, 1,
                     ((DESCRIPTOR_V2_SPACE_LOCAL, source_word),
                      (DESCRIPTOR_V2_SPACE_LOCAL, destination_word),
                      (DESCRIPTOR_V2_SPACE_LOCAL, 0),
                      (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
                     op_arg0=tile, token=token, purpose=purpose,
                     k_row=k_row, tile=tile)

    def compute_group(weight_base: int, k_rows: int, valid_lanes: int,
                      output_base: int, destination_offset: int,
                      *, token: int, purpose: str, relu: bool = False) -> None:
        if valid_lanes <= 0:
            return
        lane_mask = (1 << valid_lanes) - 1
        emit("compute", 0x02, lane_mask, k_rows,
             ((DESCRIPTOR_V2_SPACE_LOCAL, weight_base),
              (DESCRIPTOR_V2_SPACE_LOCAL, ACT_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, ACCUM_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             token=token, purpose=purpose, valid_lanes=valid_lanes)
        emit("requantize", 0x09, 0, valid_lanes,
             ((DESCRIPTOR_V2_SPACE_LOCAL, ACCUM_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, PARAM_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, GROUP_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             token=token, purpose=purpose, relu=relu)
        emit("feature_assemble", 0x0D, 0, valid_lanes,
             ((DESCRIPTOR_V2_SPACE_LOCAL, GROUP_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, output_base),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             op_arg0=destination_offset, token=token, purpose=purpose,
             destination_offset=destination_offset)

    def project_qkv(matrix_name: str, matrix_base: int, output_base: int,
                    *, token: int) -> None:
        ring_copy(ZERO_BASE, output_base, 2, token=token, purpose="clear_" + matrix_name.lower())
        for group in range((width + 3) // 4):
            compute_group(
                matrix_base + group * 32, 2, min(4, width - group * 4), output_base, group * 4,
                token=token, purpose=matrix_name + "_projection",
            )

    # The score-control word is immutable for the complete inference window.
    input_load(control_iova, CONTROL_BASE, 1, token=None, purpose="qk_score_control")

    for token_index in range(sequence):
        input_load(projection_param_iova, PARAM_BASE, 4, token=token_index, purpose="projection_quantization")
        for name, (_, matrix_base) in qkv_matrices.items():
            weight_load(qkv_iovas[name], matrix_base, 32, token=token_index, purpose=name + "_weights")

        input_load(token_iovas[token_index], INPUT_BASE, 2, token=token_index, purpose="token_ingress")
        stage_activation(INPUT_BASE, 2, token=token_index, purpose="qkv_input_fanout")

        project_qkv("Q", 0, QUERY_BASE, token=token_index)
        project_qkv("K", 128, K_BASE, token=token_index)
        project_qkv("V", 256, V_BASE, token=token_index)

        emit("kv_append", 0x06, 0, 2,
             ((DESCRIPTOR_V2_SPACE_LOCAL, K_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, V_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             op_arg0=token_index, token=token_index,
             committed_kv_bytes=16)

        ring_copy(ZERO_BASE, CONTEXT_BASE, 2, token=token_index, purpose="clear_context")
        head_dim = width // block.num_heads
        for head in range(block.num_heads):
            feature_offset = head * head_dim
            prefix_length = token_index + 1
            qk_arg = (feature_offset << 4) | (head_dim - 1)
            emit("qk_softmax_stream", 0x0E, 0x1, prefix_length,
                 ((DESCRIPTOR_V2_SPACE_LOCAL, QUERY_BASE),
                  (DESCRIPTOR_V2_SPACE_LOCAL, 4096),
                  (DESCRIPTOR_V2_SPACE_LOCAL, PROB_BASE),
                  (DESCRIPTOR_V2_SPACE_LOCAL, CONTROL_BASE)),
                 op_arg0=qk_arg, op_arg1=1, token=token_index,
                 head=head, causal_prefix=prefix_length)
            emit("attention_context_mix", 0x0B, 0, prefix_length,
                 ((DESCRIPTOR_V2_SPACE_LOCAL, PROB_BASE),
                  (DESCRIPTOR_V2_SPACE_LOCAL, 6144),
                  (DESCRIPTOR_V2_SPACE_LOCAL, CONTEXT_BASE),
                  (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
                 op_arg0=head_dim, op_arg1=feature_offset & 1,
                 flags=(feature_offset >> 1) & 0x7, token=token_index,
                 head=head, feature_offset=feature_offset,
                 feature_count=head_dim)

        emit("residual_add", 0x0A, 0, width,
             ((DESCRIPTOR_V2_SPACE_LOCAL, INPUT_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, CONTEXT_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, RESIDUAL1_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             token=token_index, purpose="attention_residual")
        input_load(gamma_attn_iova, GAMMA_BASE, 2, token=token_index, purpose="attention_gamma")
        emit("rmsnorm", 0x05, 0, width,
             ((DESCRIPTOR_V2_SPACE_LOCAL, RESIDUAL1_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, GAMMA_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, NORM1_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             token=token_index, purpose="attention_rmsnorm")

        input_load(ffn1_param_iova, PARAM_BASE, 4, token=token_index, purpose="ffn1_quantization")
        hidden_words = (hidden + 7) // 8
        ring_copy(ZERO_BASE, HIDDEN_BASE, hidden_words, token=token_index, purpose="clear_ffn_hidden")
        stage_activation(NORM1_BASE, 2, token=token_index, purpose="ffn1_input_fanout")
        for group in range(ffn1_groups):
            valid_lanes = min(4, hidden - group * 4)
            weight_load(ffn1_iovas[group], 0, ffn1_k_rows * 4,
                        token=token_index, purpose="ffn1_group_weights")
            compute_group(0, ffn1_k_rows, valid_lanes,
                          HIDDEN_BASE + (group // 4) * 8, (group % 4) * 4,
                          token=token_index, purpose="ffn1_group", relu=True)

        input_load(ffn2_param_iova, PARAM_BASE, 4, token=token_index, purpose="ffn2_quantization")
        ring_copy(ZERO_BASE, FFN2_OUT_BASE, 2, token=token_index, purpose="clear_ffn2_output")
        stage_activation(HIDDEN_BASE, ffn2_k_rows, token=token_index, purpose="ffn2_input_fanout")
        for group in range(ffn2_groups):
            weight_load(ffn2_iovas[group], 0, ffn2_k_rows * 4,
                        token=token_index, purpose="ffn2_group_weights")
            compute_group(0, ffn2_k_rows, min(4, width - group * 4), FFN2_OUT_BASE, group * 4,
                          token=token_index, purpose="ffn2_group")

        emit("residual_add", 0x0A, 0, width,
             ((DESCRIPTOR_V2_SPACE_LOCAL, NORM1_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, FFN2_OUT_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, RESIDUAL2_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             token=token_index, purpose="ffn_residual")
        input_load(gamma_ffn_iova, GAMMA_BASE, 2, token=token_index, purpose="ffn_gamma")
        emit("rmsnorm", 0x05, 0, width,
             ((DESCRIPTOR_V2_SPACE_LOCAL, RESIDUAL2_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, GAMMA_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, NORM2_BASE),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             token=token_index, purpose="ffn_rmsnorm")
        emit("output_writeback", 0x08, 0, 2,
             ((DESCRIPTOR_V2_SPACE_LOCAL, NORM2_BASE),
              (DESCRIPTOR_V2_SPACE_IOVA, output_iova_base + token_index * 8),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0),
              (DESCRIPTOR_V2_SPACE_LOCAL, 0)),
             token=token_index, bytes=8, final_output=True)

    # Verify all descriptors are self-consistent and no host intermediate/KV
    # opcode has been introduced by a helper or future edit.
    for record in program:
        decode_descriptor_v2(record["descriptor"])
    if any(record["opcode"] not in (0x01, 0x03, 0x02, 0x05, 0x06, 0x08,
                                    0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E)
           for record in program):
        raise AssertionError("M8 program contains an opcode outside the local execution contract")
    if sum(record["opcode"] == 0x08 for record in program) != sequence:
        raise AssertionError("M8 program must write back exactly one final output per token")

    bank1_liveness = (
        {"phase": "QKV projection", "live_bytes": 128 + 32 + 128},
        {"phase": "causal QK/Softmax/context", "live_bytes": 128 + 128 + 128},
        {"phase": "FFN1", "live_bytes": 128 + 32 + 128 + 128},
        {"phase": "FFN2", "live_bytes": 128 + ffn2_k_rows * 16 + 128 + 128},
    )
    bank1_scratch_peak_bytes = max(item["live_bytes"] for item in bank1_liveness)
    if bank1_scratch_peak_bytes > M8_BANK1_WORKING_BYTES:
        raise ValueError("compiled M8 phase liveness exceeds the 1-KiB Bank-1 allocation")

    bank0_qkv_resident = 3 * 128
    bank0_ffn1_group = ffn1_k_rows * 16
    bank0_ffn2_group = ffn2_k_rows * 16
    bank0_weight_peak_bytes = max(bank0_qkv_resident, bank0_ffn1_group, bank0_ffn2_group)
    if bank0_weight_peak_bytes > BANK0_WEIGHT_BYTES:
        raise ValueError("compiled M8 resident Bank-0 weight window exceeds 576 bytes")

    kv_cache_bytes = sequence * 16
    if kv_cache_bytes > 2 * KV_PLANE_BYTES:
        raise ValueError("compiled M8 K/V cache exceeds Bank-2/Bank-3 capacity")
    working_set_bytes = bank0_weight_peak_bytes + bank1_scratch_peak_bytes + kv_cache_bytes
    if working_set_bytes > TOTAL_LOCAL_BYTES:
        raise ValueError("compiled M8 local working set exceeds total on-chip SRAM")

    weight_ingress_bytes_per_token = 3 * 128 + ffn1_groups * ffn1_k_rows * 16 + ffn2_groups * ffn2_k_rows * 16
    input_ingress_bytes_per_token = 8 + 16 + 8 + 16 + 16 + 8
    host_boundary_plan = {
        "weight_ingress_bytes": sequence * weight_ingress_bytes_per_token,
        "input_token_and_parameter_ingress_bytes": sequence * input_ingress_bytes_per_token + 4,
        "final_output_egress_bytes": sequence * 8,
        "forbidden_intermediate_bytes": 0,
        "forbidden_kv_bytes": 0,
        "zero_spill": True,
        "note": "planned descriptor traffic; top-level handshake counters must independently assert both forbidden counters remain zero",
    }

    bank1_init = tuple((address >> 2, 0)
                       for address in range(ZERO_BASE, ZERO_BASE + 128, 4))
    output_iova_end = output_iova_base + sequence * 8
    if output_iova_end >= (1 << DESCRIPTOR_V2_ADDRESS_BITS):
        raise ValueError("final output IOVA range exceeds the 62-bit descriptor address space")
    if host_iova_base < output_iova_end and output_iova_base < host_cursor:
        raise ValueError("host input/weight image overlaps final output IOVA range")

    expected_output_words = tuple(
        (pack_int4(row[:8]), pack_int4(row[8:16]))
        for row in reference["output"]
    )
    return {
        "schema": "orcus-m8-block-descriptor-program-v2",
        "compiler_revision": "M11.5 / Rev 1.5.7",
        "shape": {"sequence": sequence, "d_model": width,
                  "heads": block.num_heads, "head_dim": width // block.num_heads,
                  "ffn_hidden": hidden},
        "descriptors": tuple(program),
        "descriptor_words": tuple(record["descriptor"] for record in program),
        "descriptor_count": len(program),
        "descriptor_tag_base": tag_base,
        "descriptor_tags_wrap": (tag_base + len(program) > 0x10000),
        "bank0_init": (),
        "bank1_init": bank1_init,
        "bank1_layout": bank1_layout,
        "bank1_allocation_bytes": M8_BANK1_WORKING_BYTES,
        "bank1_scratch_peak_bytes": bank1_scratch_peak_bytes,
        "bank1_liveness": bank1_liveness,
        "bank0_weight_peak_bytes": bank0_weight_peak_bytes,
        "bank0_weight_total_bytes": sum(
            ((len(matrix) + 3) // 4) * ((len(matrix[0]) + 7) // 8) * 16
            for matrix in (block.q_weights, block.k_weights, block.v_weights,
                           block.ffn1_weights, block.ffn2_weights)
        ),
        "kv_cache_bytes": kv_cache_bytes,
        "resident_working_set_bytes": working_set_bytes,
        "host_memory_words": tuple(sorted(host_memory_words.items())),
        "host_iova_base": host_iova_base,
        "host_iova_end": host_cursor,
        "output_iova_base": output_iova_base,
        "expected_output": tuple(tuple(row) for row in reference["output"]),
        "expected_output_words": expected_output_words,
        "expected_scores": local_reference["scores"],
        "expected_probabilities": local_reference["probabilities"],
        "expected_context": local_reference["context"],
        "host_boundary_plan": host_boundary_plan,
        "forbidden_intermediate_bytes": 0,
        "forbidden_kv_bytes": 0,
        "zero_spill": True,
        "verification_status": "PENDING_LOCAL_EXECUTION",
        "reference": reference,
        "local_kv_reference": local_reference,
    }

"""Deterministic ORCUS v2 golden primitives inherited from validated M6/M7/M8 and M4.2.

This model deliberately separates mathematical integer behavior from finite RTL
register widths. M8's Python arithmetic uses unbounded integers; M4.4 RTL's
20-bit accumulator is recorded as a hardware precedent, not silently imposed
on every M11 operation. New packet layouts and multi-client arbitration remain
open and are rejected by the completeness gate.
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


def integer_softmax_int4(scores: Sequence[int], allowed: Optional[Sequence[bool]] = None) -> tuple[int, ...]:
    """Inherited M7/M8 Q0.12 exp recurrence and largest-remainder sum-7 quantizer."""
    values = tuple(scores)
    if not values or any(type(x) is not int for x in values):
        raise ValueError("softmax requires a nonempty integer score sequence")
    mask = tuple(allowed) if allowed is not None else (True,) * len(values)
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
    weights_bytes: int = 576
    activation_bytes: int = 512
    ring_bytes: int = 512
    vector_bytes: int = 512
    kv_bytes: int = 0

    @property
    def total_bytes(self) -> int:
        values = (self.weights_bytes, self.activation_bytes, self.ring_bytes,
                  self.vector_bytes, self.kv_bytes)
        if any(type(x) is not int or x < 0 for x in values):
            raise ValueError("working-set regions must be nonnegative integers")
        return sum(values)

    @property
    def fits(self) -> bool:
        return self.total_bytes <= TOTAL_LOCAL_BYTES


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
    """Fail closed: M10.6 has no normative flit/descriptor widths or multi-client arbiter."""
    raise NotImplementedError(
        "M11 packet widths, descriptor widths, global bank mapping and multi-client "
        "arbitration are not inherited from M8/M4.2 and remain OPEN."
    )


# Compatibility alias for the earlier scaffold's explicit fail-closed gate.
def require_frozen_numeric_contract() -> None:
    require_complete_packet_contract()

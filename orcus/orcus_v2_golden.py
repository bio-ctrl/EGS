"""ORCUS v2 deterministic reference-model scaffold.

M11.0 status: scaffold only. Canonical packet bit widths, bank mapping,
INT4 nibble order, accumulator widths and vector numeric semantics are NOT
frozen by the M10.6 specification. This module deliberately refuses to
pretend those contracts are settled.
"""
from __future__ import annotations

from dataclasses import dataclass

BANK_COUNT = 4
BANK_BYTES = 2_048
TOTAL_LOCAL_BYTES = BANK_COUNT * BANK_BYTES

@dataclass(frozen=True)
class WorkingSet:
    weights_bytes: int = 576
    activation_bytes: int = 512
    ring_bytes: int = 512
    vector_bytes: int = 512
    kv_bytes: int = 0

    @property
    def total_bytes(self) -> int:
        return (self.weights_bytes + self.activation_bytes + self.ring_bytes
                + self.vector_bytes + self.kv_bytes)

    @property
    def fits(self) -> bool:
        return self.total_bytes <= TOTAL_LOCAL_BYTES


def kv_bytes_for_sequence(sequence_length: int, bytes_per_token: int = 16) -> int:
    """Return the M8-profile packed KV capacity estimate, not an RTL measurement."""
    if sequence_length < 0:
        raise ValueError("sequence_length must be non-negative")
    if bytes_per_token <= 0:
        raise ValueError("bytes_per_token must be positive")
    return sequence_length * bytes_per_token


def candidate_e_working_set(sequence_length: int) -> WorkingSet:
    """Construct the documented Candidate E-8KiB logical working-set estimate."""
    return WorkingSet(kv_bytes=kv_bytes_for_sequence(sequence_length))


def check_candidate_e_capacity(sequence_length: int) -> bool:
    """Check logical capacity only; this does not prove bank placement or zero stalls."""
    return candidate_e_working_set(sequence_length).fits


def require_frozen_numeric_contract() -> None:
    """Fail closed until M11.0 freezes packet and arithmetic semantics."""
    raise NotImplementedError(
        "M11.0 contract freeze pending: packet widths, INT4 packing, "
        "accumulator widths, Softmax/RMSNorm rounding and bank map are unresolved."
    )

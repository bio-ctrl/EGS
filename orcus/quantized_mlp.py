"""Bit-exact host reference for the ORCUS M5.1 signed-INT4 MLP workload.

The hardware tile computes raw signed-INT4 dot products. Requantization and
activation are host-orchestrated in M5.1 and defined here using integer math.
"""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence

INT4_MIN = -8
INT4_MAX = 7


def _int4_vector(values: Sequence[int], *, name: str, length: int | None = None) -> tuple[int, ...]:
    row = tuple(values)
    if length is not None and len(row) != length:
        raise ValueError(f"{name} must contain exactly {length} values")
    if not row:
        raise ValueError(f"{name} must not be empty")
    if any(type(v) is not int or not INT4_MIN <= v <= INT4_MAX for v in row):
        raise ValueError(f"{name} values must be signed INT4 integers in [-8, 7]")
    return row


def signed_int4_dot(weights: Sequence[int], activations: Sequence[int]) -> int:
    """Return the exact unscaled signed dot product."""
    w = _int4_vector(weights, name="weights")
    a = _int4_vector(activations, name="activations", length=len(w))
    return sum(x * y for x, y in zip(w, a))


def requantize_int4(accumulator: int, multiplier: int, shift: int, *, relu: bool = True) -> int:
    """Integer-only requantization, round-to-nearest ties-away-from-zero.

    q = round_away(accumulator * multiplier / 2**shift), followed by optional
    ReLU and signed-INT4 saturation. multiplier must be nonnegative.
    """
    if type(accumulator) is not int:
        raise ValueError("accumulator must be an integer")
    if type(multiplier) is not int or multiplier < 0:
        raise ValueError("multiplier must be a nonnegative integer")
    if type(shift) is not int or not 0 <= shift <= 30:
        raise ValueError("shift must be an integer in [0, 30]")
    product = accumulator * multiplier
    if shift:
        magnitude = abs(product)
        quotient, remainder = divmod(magnitude, 1 << shift)
        if remainder * 2 >= (1 << shift):
            quotient += 1
        scaled = -quotient if product < 0 else quotient
    else:
        scaled = product
    if relu:
        scaled = max(0, scaled)
        return min(INT4_MAX, scaled)
    return min(INT4_MAX, max(INT4_MIN, scaled))


@dataclass(frozen=True)
class LayerResult:
    raw_accumulators: tuple[int, ...]
    activations: tuple[int, ...]


def run_int4_dense_layer(
    weights: Sequence[Sequence[int]],
    activations: Sequence[int],
    *,
    multiplier: int,
    shift: int,
    relu: bool = True,
) -> LayerResult:
    """Evaluate one output-major dense layer with exact raw MACs."""
    x = _int4_vector(activations, name="activations")
    if not weights:
        raise ValueError("weights must contain at least one output row")
    rows = tuple(_int4_vector(row, name=f"weights[{i}]", length=len(x))
                 for i, row in enumerate(weights))
    raw = tuple(signed_int4_dot(row, x) for row in rows)
    out = tuple(requantize_int4(value, multiplier, shift, relu=relu) for value in raw)
    return LayerResult(raw, out)


@dataclass(frozen=True)
class MLPResult:
    layer_results: tuple[LayerResult, ...]

    @property
    def final_activations(self) -> tuple[int, ...]:
        return self.layer_results[-1].activations if self.layer_results else ()


def run_int4_mlp(
    layers: Sequence[Sequence[Sequence[int]]],
    inputs: Sequence[int],
    quantization: Sequence[tuple[int, int]],
) -> MLPResult:
    """Run a sequence of output-major dense INT4 layers.

    Each layer uses one (multiplier, shift) pair and ReLU+INT4 saturation.
    The returned raw accumulators are the exact values expected from the tile.
    """
    if len(layers) != len(quantization) or not layers:
        raise ValueError("layers and quantization must have the same nonzero length")
    current = _int4_vector(inputs, name="inputs")
    results: list[LayerResult] = []
    for index, (weights, (multiplier, shift)) in enumerate(zip(layers, quantization)):
        result = run_int4_dense_layer(weights, current, multiplier=multiplier,
                                      shift=shift, relu=True)
        results.append(result)
        current = result.activations
    return MLPResult(tuple(results))

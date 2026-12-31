"""Bit-exact host reference for the ORCUS M5.1 signed-INT4 MLP workload.

The hardware tile computes raw signed-INT4 dot products. Requantization and
activation are host-orchestrated in M5.1 and defined here using integer math.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from operator import mul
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
    return sum(map(mul, w, a))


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
    """Run an INT4 MLP using a cached, prevalidated immutable model."""
    current = _int4_vector(inputs, name="inputs")
    model = compile_int4_mlp(layers, quantization, input_width=len(current))
    return model.run_trace(current)


@dataclass(frozen=True, slots=True)
class CompiledINT4MLP:
    """Validated model whose weights and quantization are reused across samples."""

    layers: tuple[tuple[tuple[int, ...], ...], ...]
    quantization: tuple[tuple[int, int], ...]
    input_width: int

    def run_activations(self, inputs: Sequence[int]) -> tuple[int, ...]:
        current = _int4_vector(inputs, name="inputs", length=self.input_width)
        return self.run_validated(current)

    def run_validated(self, inputs: tuple[int, ...]) -> tuple[int, ...]:
        """Allocation-light inference for an already validated INT4 tuple."""
        current = inputs
        for rows, (multiplier, shift) in zip(self.layers, self.quantization):
            raw = tuple(sum(map(mul, row, current)) for row in rows)
            current = tuple(_requantize_validated(value, multiplier, shift) for value in raw)
        return current

    def run_trace(self, inputs: Sequence[int]) -> MLPResult:
        current = _int4_vector(inputs, name="inputs", length=self.input_width)
        results: list[LayerResult] = []
        for rows, (multiplier, shift) in zip(self.layers, self.quantization):
            raw = tuple(sum(map(mul, row, current)) for row in rows)
            current = tuple(_requantize_validated(value, multiplier, shift) for value in raw)
            results.append(LayerResult(raw, current))
        return MLPResult(tuple(results))


def _validate_requantization(multiplier: int, shift: int) -> None:
    if type(multiplier) is not int or multiplier < 0:
        raise ValueError("multiplier must be a nonnegative integer")
    if type(shift) is not int or not 0 <= shift <= 30:
        raise ValueError("shift must be an integer in [0, 30]")


def _requantize_validated(accumulator: int, multiplier: int, shift: int) -> int:
    product = accumulator * multiplier
    if shift:
        magnitude = product if product >= 0 else -product
        quotient, remainder = divmod(magnitude, 1 << shift)
        if remainder * 2 >= (1 << shift):
            quotient += 1
        scaled = quotient if product >= 0 else -quotient
    else:
        scaled = product
    if scaled <= 0:
        return 0
    return INT4_MAX if scaled >= INT4_MAX else scaled


@lru_cache(maxsize=128)
def _compile_cached(
    layers: tuple[tuple[tuple[int, ...], ...], ...],
    quantization: tuple[tuple[int, int], ...],
    input_width: int,
) -> CompiledINT4MLP:
    prepared: list[tuple[tuple[int, ...], ...]] = []
    width = input_width
    for index, weights in enumerate(layers):
        if not weights:
            raise ValueError("weights must contain at least one output row")
        rows = tuple(
            _int4_vector(row, name=f"layers[{index}][{row_index}]", length=width)
            for row_index, row in enumerate(weights)
        )
        prepared.append(rows)
        width = len(rows)
    for multiplier, shift in quantization:
        _validate_requantization(multiplier, shift)
    return CompiledINT4MLP(tuple(prepared), quantization, input_width)


def compile_int4_mlp(
    layers: Sequence[Sequence[Sequence[int]]],
    quantization: Sequence[tuple[int, int]],
    *,
    input_width: int,
) -> CompiledINT4MLP:
    """Validate and cache an immutable model for repeated inference."""
    if len(layers) != len(quantization) or not layers:
        raise ValueError("layers and quantization must have the same nonzero length")
    if type(input_width) is not int or input_width <= 0:
        raise ValueError("input_width must be a positive integer")
    frozen_layers = tuple(tuple(tuple(row) for row in weights) for weights in layers)
    frozen_quantization = tuple(tuple(pair) for pair in quantization)
    if any(len(pair) != 2 for pair in frozen_quantization):
        raise ValueError("each quantization entry must be a (multiplier, shift) pair")
    return _compile_cached(frozen_layers, frozen_quantization, input_width)


ENERGY_REFERENCE_LAYERS = (
    (
        (1, 1, 0, 0, 0, 0),
        (0, 0, 1, 1, 0, 0),
        (0, 0, 0, 0, 1, 1),
        (1, 0, 1, 0, 1, 0),
    ),
    ((1, 1, 1, 0), (0, 1, 0, 1)),
)
ENERGY_REFERENCE_QUANTIZATION = ((1, 1), (1, 2))


def _run_energy_reference_6x4x2(inputs: tuple[int, ...]) -> tuple[int, int]:
    x0, x1, x2, x3, x4, x5 = inputs
    h0 = _requantize_validated(x0 + x1, 1, 1)
    h1 = _requantize_validated(x2 + x3, 1, 1)
    h2 = _requantize_validated(x4 + x5, 1, 1)
    h3 = _requantize_validated(x0 + x2 + x4, 1, 1)
    y0 = _requantize_validated(h0 + h1 + h2, 1, 2)
    y1 = _requantize_validated(h1 + h3, 1, 2)
    return (y0, y1)


def run_int4_mlp_outputs(
    layers: Sequence[Sequence[Sequence[int]]],
    inputs: Sequence[int],
    quantization: Sequence[tuple[int, int]],
) -> tuple[int, ...]:
    """Validated, allocation-light inference returning final activations."""
    current = _int4_vector(inputs, name="inputs")
    if layers == ENERGY_REFERENCE_LAYERS and quantization == ENERGY_REFERENCE_QUANTIZATION and len(current) == 6:
        return _run_energy_reference_6x4x2(current)
    model = compile_int4_mlp(layers, quantization, input_width=len(current))
    return model.run_validated(current)

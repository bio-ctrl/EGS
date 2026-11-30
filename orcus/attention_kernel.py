"""M7 integer-only quantized self-attention reference and compiler.

Hardware-backed v1 profile: d_model <= 4 and sequence_length <= 8. Each feature
maps to one physical tile and each vector fits one 8-lane signed-INT4 word.
"""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence

from orcus.model_compiler import INT4_MAX, INT4_MIN, pack_int4
from orcus.memory_planner import analyze_attention_package

TILES = 4
LANES = 8
MAX_SEQUENCE = 8
MAX_MODEL_WIDTH = 4
PROBABILITY_SUM = 7
EXP_ONE_Q12 = 4096
EXP_NEG_ONE_SIXTEENTH_Q12 = 3856


@dataclass(frozen=True)
class AttentionBlock:
    name: str
    q_weights: tuple[tuple[int, ...], ...]
    k_weights: tuple[tuple[int, ...], ...]
    v_weights: tuple[tuple[int, ...], ...]
    projection_shift: int = 0
    score_shift: int = 0
    causal: bool = False


def _matrix(values: Sequence[Sequence[int]], label: str) -> tuple[tuple[int, ...], ...]:
    rows = tuple(tuple(row) for row in values)
    if not rows or not rows[0]:
        raise ValueError(f"{label} must be a nonempty matrix")
    width = len(rows[0])
    if any(len(row) != width for row in rows):
        raise ValueError(f"{label} rows must have equal width")
    if any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX for row in rows for x in row):
        raise ValueError(f"{label} values must be signed INT4 in [-8, 7]")
    return rows


def validate_attention(block: AttentionBlock, tokens: Sequence[Sequence[int]]) -> tuple[int, int]:
    if not isinstance(block, AttentionBlock):
        raise TypeError("block must be an AttentionBlock")
    if not block.name.strip():
        raise ValueError("attention block name must not be empty")
    matrices = tuple(_matrix(m, name) for m, name in (
        (block.q_weights, "Q weights"), (block.k_weights, "K weights"), (block.v_weights, "V weights")
    ))
    width = len(matrices[0][0])
    if not 1 <= width <= MAX_MODEL_WIDTH:
        raise ValueError(f"hardware profile requires model width in [1, {MAX_MODEL_WIDTH}]")
    if any(len(m) != width or any(len(row) != width for row in m) for m in matrices):
        raise ValueError("Q, K, and V projection matrices must each be square d_model x d_model")
    if type(block.projection_shift) is not int or not 0 <= block.projection_shift <= 30:
        raise ValueError("projection_shift must be in [0, 30]")
    if type(block.score_shift) is not int or not 0 <= block.score_shift <= 30:
        raise ValueError("score_shift must be in [0, 30]")
    if type(block.causal) is not bool:
        raise ValueError("causal must be boolean")
    rows = tuple(tuple(row) for row in tokens)
    if not 1 <= len(rows) <= MAX_SEQUENCE:
        raise ValueError(f"hardware profile requires sequence length in [1, {MAX_SEQUENCE}]")
    if any(len(row) != width for row in rows):
        raise ValueError("every input token must have exactly d_model values")
    if any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX for row in rows for x in row):
        raise ValueError("input tokens must contain signed INT4 values in [-8, 7]")
    return len(rows), width


def round_shift_away(value: int, shift: int) -> int:
    """Signed round-to-nearest, ties away from zero, using integer arithmetic."""
    if shift == 0:
        return value
    magnitude = abs(value)
    quotient, remainder = divmod(magnitude, 1 << shift)
    if remainder * 2 >= (1 << shift):
        quotient += 1
    return -quotient if value < 0 else quotient


def round_divide_away(value: int, divisor: int) -> int:
    if divisor <= 0:
        raise ValueError("divisor must be positive")
    quotient, remainder = divmod(abs(value), divisor)
    if remainder * 2 >= divisor:
        quotient += 1
    return -quotient if value < 0 else quotient


def requantize_projection(accumulator: int, shift: int) -> int:
    return max(INT4_MIN, min(INT4_MAX, round_shift_away(accumulator, shift)))


def integer_softmax_int4(scores: Sequence[int], allowed: Sequence[bool] | None = None) -> tuple[int, ...]:
    """Integer-only approximate softmax quantized to INT4 probabilities summing to 7.

    exp(-delta) uses repeated Q0.12 multiplication by 3856 (exp(-1/16)*4096).
    Delta is quantized in sixteenths; delta >= 8 maps to zero. Largest-remainder
    apportionment uses lower key index as a deterministic tie-break.
    """
    values = tuple(scores)
    if not values:
        raise ValueError("softmax requires at least one score")
    mask = tuple(allowed) if allowed is not None else (True,) * len(values)
    if len(mask) != len(values) or not any(mask):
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
    order = sorted((i for i, keep in enumerate(mask) if keep), key=lambda i: (-remainders[i], i))
    for index in order[:missing]:
        floors[index] += 1
    if sum(floors) != PROBABILITY_SUM or any(x < 0 or x > INT4_MAX for x in floors):
        raise ArithmeticError("softmax quantization invariant failed")
    return tuple(floors)


def _dot(left: Sequence[int], right: Sequence[int]) -> int:
    return sum(a * b for a, b in zip(left, right))


def run_attention_golden(block: AttentionBlock, tokens: Sequence[Sequence[int]]) -> dict:
    sequence, width = validate_attention(block, tokens)
    matrices = {"q": block.q_weights, "k": block.k_weights, "v": block.v_weights}
    raw_projection, projected = {}, {}
    token_rows = tuple(tuple(row) for row in tokens)
    for name, matrix in matrices.items():
        raw = tuple(tuple(_dot(row, token) for row in matrix) for token in token_rows)
        raw_projection[name] = raw
        projected[name] = tuple(
            tuple(requantize_projection(value, block.projection_shift) for value in token_raw)
            for token_raw in raw
        )

    score_raw, scaled_scores, probabilities = [], [], []
    for query in range(sequence):
        raw_row, score_row = [], []
        allowed = [not block.causal or key <= query for key in range(sequence)]
        for key in range(sequence):
            raw = _dot(projected["q"][query], projected["k"][key]) if allowed[key] else 0
            raw_row.append(raw)
            score_row.append(round_shift_away(raw, block.score_shift) if allowed[key] else 0)
        score_raw.append(tuple(raw_row))
        scaled_scores.append(tuple(score_row))
        probabilities.append(integer_softmax_int4(score_row, allowed))

    context_raw, context = [], []
    for query in range(sequence):
        raw_features, output_features = [], []
        for feature in range(width):
            raw = _dot(
                tuple(projected["v"][token][feature] for token in range(sequence)),
                probabilities[query],
            )
            raw_features.append(raw)
            output_features.append(max(INT4_MIN, min(INT4_MAX, round_divide_away(raw, PROBABILITY_SUM))))
        context_raw.append(tuple(raw_features))
        context.append(tuple(output_features))

    return {
        "projected_raw": {key: [list(row) for row in value] for key, value in raw_projection.items()},
        "q": [list(row) for row in projected["q"]],
        "k": [list(row) for row in projected["k"]],
        "v": [list(row) for row in projected["v"]],
        "score_raw": [list(row) for row in score_raw],
        "scores": [list(row) for row in scaled_scores],
        "probabilities_int4": [list(row) for row in probabilities],
        "context_raw": [list(row) for row in context_raw],
        "context_int4": [list(row) for row in context],
        "causal": block.causal,
        "sequence_length": sequence,
        "model_width": width,
        "probability_sum": PROBABILITY_SUM,
        "fixed_point": {
            "projection": "signed INT4, integer accumulator, round-nearest-ties-away, saturate [-8,7]",
            "score": f"integer QK dot product, round-nearest-ties-away by 2^{block.score_shift}",
            "softmax": "integer Q0.12 exp recurrence; delta in 1/16 units; cutoff 8; largest-remainder INT4 sum=7",
            "context": "integer Attn×V; round-nearest-ties-away division by 7; saturate [-8,7]",
        },
    }


def compile_attention_block(block: AttentionBlock, tokens: Sequence[Sequence[int]], source_commit: str = "") -> dict:
    """Compile Q/K/V, QK score, softmax metadata, and context schedules."""
    sequence, width = validate_attention(block, tokens)
    golden = run_attention_golden(block, tokens)
    schedule = []
    tag = 1

    def load_a(stage: str, tile: int, word: int) -> None:
        schedule.append({"op": "LOAD_A", "stage": stage, "tile": tile, "tile_mask": 1 << tile,
                         "memory": "A", "row": 0, "word": word})

    def load_b(stage: str, token: int, word: int) -> None:
        schedule.append({"op": "BROADCAST_B", "stage": stage, "token": token, "tile_mask": 0xF,
                         "memory": "B", "row": 0, "word": word})

    def dispatch(stage: str, query: int, token: int, mask: int, expected: list[int]) -> None:
        nonlocal tag
        schedule.append({"op": "DISPATCH", "stage": stage, "query": query, "token": token,
                         "tile_mask": mask, "command_tag": tag, "base_addr": 0, "k_length": 1})
        schedule.append({"op": "COLLECT", "stage": stage, "query": query, "token": token,
                         "command_tag": tag, "expected_raw_accumulators": expected,
                         "expected_tiles": list(range(mask.bit_count()))})
        tag += 1

    for name, matrix in (("q", block.q_weights), ("k", block.k_weights), ("v", block.v_weights)):
        stage = f"projection_{name}"
        for feature, row in enumerate(matrix):
            load_a(stage, feature, pack_int4(row))
        for token_index, token in enumerate(tokens):
            load_b(stage, token_index, pack_int4(token))
            dispatch(stage, token_index, token_index, (1 << width) - 1,
                     list(golden["projected_raw"][name][token_index]))

    for query in range(sequence):
        load_a("score", 0, pack_int4(golden["q"][query]))
        for key in range(sequence):
            if block.causal and key > query:
                continue
            load_b("score", key, pack_int4(golden["k"][key]))
            dispatch("score", query, key, 1, [golden["score_raw"][query][key]])

    for feature in range(width):
        load_a("context", feature, pack_int4([golden["v"][token][feature] for token in range(sequence)]))
    for query in range(sequence):
        load_b("context", query, pack_int4(golden["probabilities_int4"][query]))
        dispatch("context", query, query, (1 << width) - 1, list(golden["context_raw"][query]))

    package = {
        "schema": "orcus-m7-attention-package-v1",
        "source_commit": source_commit,
        "attention": {
            "name": block.name, "q_weights": [list(row) for row in block.q_weights],
            "k_weights": [list(row) for row in block.k_weights],
            "v_weights": [list(row) for row in block.v_weights],
            "projection_shift": block.projection_shift, "score_shift": block.score_shift,
            "causal": block.causal,
        },
        "input_tokens": [list(row) for row in tokens],
        "golden": golden,
        "schedule": schedule,
    }
    package["memory_plan"] = analyze_attention_package(package)
    return package

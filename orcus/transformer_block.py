"""M8 quantized Transformer compiler and integer golden model.

The 2x2 array executes tiled dense Q/K/V, per-head score/context and FFN
packages through the M6 runtime. The KV cache is host-managed in this release.
"""
from __future__ import annotations
from dataclasses import dataclass
from math import ceil, isqrt
from collections.abc import Sequence
from orcus.model_compiler import INT4_MIN, INT4_MAX, DenseLayer, Network, compile_network
from orcus.memory_planner import analyze_transformer_package
from orcus.attention_kernel import integer_softmax_int4, round_divide_away, round_shift_away

TILES, LANES, SCRATCHPAD_ROWS = 4, 8, 512
MAX_MODEL_WIDTH, MAX_SEQUENCE, MAX_FFN_WIDTH = 256, 256, 256
PROBABILITY_SUM, RMS_OUTPUT_SCALE = 7, 4

@dataclass(frozen=True)
class TransformerBlock:
    name: str
    num_heads: int
    q_weights: tuple[tuple[int, ...], ...]
    k_weights: tuple[tuple[int, ...], ...]
    v_weights: tuple[tuple[int, ...], ...]
    ffn1_weights: tuple[tuple[int, ...], ...]
    ffn2_weights: tuple[tuple[int, ...], ...]
    projection_shift: int = 0
    score_shift: int = 0
    ffn1_shift: int = 0
    ffn2_shift: int = 0
    gamma_attn: tuple[int, ...] = ()
    gamma_ffn: tuple[int, ...] = ()
    causal: bool = True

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

def _vector(values: Sequence[int], width: int, label: str) -> tuple[int, ...]:
    result = tuple(values) if values else (1,) * width
    if len(result) != width or any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX for x in result):
        raise ValueError(f"{label} must contain exactly {width} signed INT4 values")
    return result

def validate_transformer(block: TransformerBlock, tokens: Sequence[Sequence[int]]) -> tuple[int, int, int]:
    if not isinstance(block, TransformerBlock) or not block.name.strip():
        raise ValueError("block must be a named TransformerBlock")
    q, k, v = (_matrix(x, label) for x, label in (
        (block.q_weights, "Q weights"), (block.k_weights, "K weights"), (block.v_weights, "V weights")))
    width = len(q[0])
    if not 1 <= width <= MAX_MODEL_WIDTH or any(len(m) != width or any(len(r) != width for r in m) for m in (q, k, v)):
        raise ValueError(f"Q/K/V must be square d_model matrices with d_model in [1, {MAX_MODEL_WIDTH}]")
    if type(block.num_heads) is not int or block.num_heads < 1 or width % block.num_heads:
        raise ValueError("num_heads must be positive and divide d_model exactly")
    f1, f2 = _matrix(block.ffn1_weights, "FFN1 weights"), _matrix(block.ffn2_weights, "FFN2 weights")
    hidden = len(f1)
    if not 1 <= hidden <= MAX_FFN_WIDTH or len(f1[0]) != width:
        raise ValueError(f"FFN1 must have 1..{MAX_FFN_WIDTH} rows and d_model input columns")
    if len(f2) != width or len(f2[0]) != hidden:
        raise ValueError("FFN2 shape must be d_model x ffn_hidden")
    for label, value in (("projection_shift", block.projection_shift), ("score_shift", block.score_shift),
                         ("ffn1_shift", block.ffn1_shift), ("ffn2_shift", block.ffn2_shift)):
        if type(value) is not int or not 0 <= value <= 30:
            raise ValueError(f"{label} must be in [0, 30]")
    if type(block.causal) is not bool:
        raise ValueError("causal must be boolean")
    rows = tuple(tuple(row) for row in tokens)
    if not 1 <= len(rows) <= MAX_SEQUENCE:
        raise ValueError(f"sequence length must be in [1, {MAX_SEQUENCE}]")
    if any(len(row) != width for row in rows):
        raise ValueError("every token must have exactly d_model features")
    if any(type(x) is not int or not INT4_MIN <= x <= INT4_MAX for row in rows for x in row):
        raise ValueError("token features must be signed INT4 in [-8, 7]")
    if ceil(width / LANES) > SCRATCHPAD_ROWS or ceil(len(rows) / LANES) > SCRATCHPAD_ROWS:
        raise ValueError("feature or sequence dimension exceeds the 512-row scratchpad limit")
    _vector(block.gamma_attn, width, "gamma_attn")
    _vector(block.gamma_ffn, width, "gamma_ffn")
    return len(rows), width, hidden

def saturate_int4(value: int) -> int:
    return max(INT4_MIN, min(INT4_MAX, value))

def rms_norm_int4(values: Sequence[int], gamma: Sequence[int] = ()) -> tuple[int, ...]:
    """Integer RMSNorm: Q8 RMS denominator via integer sqrt and output scale 4."""
    row = tuple(values)
    if not row:
        raise ValueError("RMSNorm input must not be empty")
    gains = tuple(gamma) if gamma else (1,) * len(row)
    if len(gains) != len(row):
        raise ValueError("RMSNorm gamma width mismatch")
    denom_q8 = isqrt((sum(x * x for x in row) << 16) // len(row))
    if denom_q8 == 0:
        return (0,) * len(row)
    return tuple(saturate_int4(round_divide_away(x * g * RMS_OUTPUT_SCALE * 256, denom_q8))
                 for x, g in zip(row, gains))

def _dot(a: Sequence[int], b: Sequence[int]) -> int:
    return sum(x * y for x, y in zip(a, b))

def _project(matrix, tokens, shift):
    raw = [[_dot(row, token) for row in matrix] for token in tokens]
    quant = [[saturate_int4(round_shift_away(x, shift)) for x in values] for values in raw]
    return raw, quant

def _scaled_score(raw: int, head_dim: int) -> int:
    denom_q8 = isqrt(head_dim << 16)
    return round_divide_away(raw << 8, denom_q8)

def _attention(q_rows, k_rows, v_rows, heads, score_shift, causal):
    seq, width = len(q_rows), len(q_rows[0])
    hd = width // heads
    scores = [[[0] * seq for _ in range(seq)] for _ in range(heads)]
    probs = [[[0] * seq for _ in range(seq)] for _ in range(heads)]
    contexts = [[0] * width for _ in range(seq)]
    cache_k, cache_v = [], []
    if not causal:
        cache_k, cache_v = list(map(tuple, k_rows)), list(map(tuple, v_rows))
    trace = []
    for query in range(seq):
        if causal:
            cache_k.append(tuple(k_rows[query]))
            cache_v.append(tuple(v_rows[query]))
        for head in range(heads):
            lo, hi = head * hd, (head + 1) * hd
            allowed = [not causal or key <= query for key in range(seq)]
            score_row = [0] * seq
            for key in range(query + 1 if causal else seq):
                raw = _dot(q_rows[query][lo:hi], cache_k[key][lo:hi])
                score_row[key] = round_shift_away(_scaled_score(raw, hd), score_shift)
            p = integer_softmax_int4(score_row, allowed)
            scores[head][query], probs[head][query] = score_row, list(p)
            for feature in range(hd):
                values = [cache_v[key][lo + feature] if key < len(cache_v) else 0 for key in range(seq)]
                contexts[query][lo + feature] = saturate_int4(round_divide_away(_dot(values, p), PROBABILITY_SUM))
        trace.append({"token": query, "cache_length": query + 1 if causal else seq,
                      "appended_k_features": width if causal else 0,
                      "appended_v_features": width if causal else 0,
                      "read_k_features": (query + 1 if causal else seq) * width,
                      "read_v_features": (query + 1 if causal else seq) * width})
    return scores, probs, contexts, trace

def _full_prefix_recompute(block, tokens, q_rows):
    """Independent decode reference: re-project every prefix K/V at each token."""
    seq, width = len(tokens), len(tokens[0])
    hd = width // block.num_heads
    all_probs = [[[0] * seq for _ in range(seq)] for _ in range(block.num_heads)]
    all_context = [[0] * width for _ in range(seq)]
    for query in range(seq):
        prefix_tokens = tokens[:query + 1] if block.causal else tokens
        _, kp = _project(block.k_weights, prefix_tokens, block.projection_shift)
        _, vp = _project(block.v_weights, prefix_tokens, block.projection_shift)
        for head in range(block.num_heads):
            lo, hi = head * hd, (head + 1) * hd
            scores = [round_shift_away(_scaled_score(_dot(q_rows[query][lo:hi], row[lo:hi]), hd),
                                       block.score_shift) for row in kp]
            probs = integer_softmax_int4(scores)
            all_probs[head][query][:len(probs)] = list(probs)
            for feature in range(hd):
                raw = _dot([row[lo + feature] for row in vp], probs)
                all_context[query][lo + feature] = saturate_int4(round_divide_away(raw, PROBABILITY_SUM))
    return all_probs, all_context

def _ffn_golden(block, values):
    hraw, hidden = [], []
    for token in values:
        raw = [_dot(row, token) for row in block.ffn1_weights]
        hraw.append(raw)
        hidden.append([saturate_int4(max(0, round_shift_away(x, block.ffn1_shift))) for x in raw])
    oraw, output = [], []
    for token in hidden:
        raw = [_dot(row, token) for row in block.ffn2_weights]
        oraw.append(raw)
        output.append([saturate_int4(round_shift_away(x, block.ffn2_shift)) for x in raw])
    return hraw, hidden, oraw, output

def run_transformer_golden(block: TransformerBlock, tokens: Sequence[Sequence[int]]) -> dict:
    seq, width, hidden = validate_transformer(block, tokens)
    rows = [list(row) for row in tokens]
    qraw, q = _project(block.q_weights, rows, block.projection_shift)
    kraw, k = _project(block.k_weights, rows, block.projection_shift)
    vraw, v = _project(block.v_weights, rows, block.projection_shift)
    scores, probs, context, trace = _attention(q, k, v, block.num_heads, block.score_shift, block.causal)
    recomputed_probs, recomputed_context = _full_prefix_recompute(block, rows, q)
    full_prefix_match = recomputed_probs == probs and recomputed_context == context
    ga, gf = _vector(block.gamma_attn, width, "gamma_attn"), _vector(block.gamma_ffn, width, "gamma_ffn")
    residual1 = [[saturate_int4(x + y) for x, y in zip(t, c)] for t, c in zip(rows, context)]
    norm1 = [list(rms_norm_int4(x, ga)) for x in residual1]
    hraw, h, oraw, ffn = _ffn_golden(block, norm1)
    residual2 = [[saturate_int4(x + y) for x, y in zip(a, b)] for a, b in zip(norm1, ffn)]
    output = [list(rms_norm_int4(x, gf)) for x in residual2]
    read_count = sum(2 * width * (i + 1 if block.causal else seq) for i in range(seq))
    return {
        "q_raw": qraw, "k_raw": kraw, "v_raw": vraw, "q": q, "k": k, "v": v,
        "scores": scores, "probabilities": probs, "context": context,
        "full_prefix_recompute_probabilities": recomputed_probs,
        "full_prefix_recompute_context": recomputed_context,
        "full_prefix_recompute_match": full_prefix_match,
        "residual1": residual1, "norm1": norm1,
        "ffn1_raw": hraw, "ffn_hidden": h, "ffn2_raw": oraw, "ffn_output": ffn,
        "residual2": residual2, "output": output, "cache_trace": trace,
        "shape": {"sequence": seq, "d_model": width, "heads": block.num_heads,
                  "head_dim": width // block.num_heads, "ffn_hidden": hidden},
        "fixed_point": {
            "projection": "signed INT4 dot; round-nearest ties-away; saturate [-8,7]",
            "attention_scale": "integer Q8 reciprocal approximation to 1/sqrt(head_dim)",
            "softmax": "M7 Q0.12 exp recurrence and largest-remainder INT4 probabilities summing to 7",
            "context": "integer weighted sum divided by 7; ties-away; INT4 saturation",
            "residual": "signed INT4 saturating addition",
            "rmsnorm": "Q8 integer-square-root RMS denominator; output scale 4; ties-away; INT4 saturation",
            "ffn": "INT4 dense, ReLU, INT4 dense; configured shifts and signed saturation",
        },
        "kv_cache": {"placement": "host-managed reference cache; not on-chip SRAM",
                     "append_elements": 2 * seq * width, "read_elements": read_count,
                     "reuse": "project K/V once per token, append once, reuse prior entries for later queries"},
    }

def _dense(name, weights, samples, shift, relu, source_commit):
    net = Network(name, (DenseLayer(name, tuple(tuple(x) for x in weights), 1, shift, relu),))
    return compile_network(net, samples, source_commit=source_commit)

def compile_transformer_block(block: TransformerBlock, tokens: Sequence[Sequence[int]], source_commit: str = "") -> dict:
    seq, width, hidden = validate_transformer(block, tokens)
    rows = [tuple(row) for row in tokens]
    golden = run_transformer_golden(block, rows)
    subs = {
        "projection_q": _dense(block.name + "-Q", block.q_weights, rows, block.projection_shift, False, source_commit),
        "projection_k": _dense(block.name + "-K", block.k_weights, rows, block.projection_shift, False, source_commit),
        "projection_v": _dense(block.name + "-V", block.v_weights, rows, block.projection_shift, False, source_commit),
    }
    hd = width // block.num_heads
    for head in range(block.num_heads):
        lo, hi = head * hd, (head + 1) * hd
        subs[f"score_head_{head}"] = _dense(
            f"{block.name}-score-h{head}", [r[lo:hi] for r in golden["k"]],
            [r[lo:hi] for r in golden["q"]], 0, False, source_commit)
        vhead = [r[lo:hi] for r in golden["v"]]
        weights = [[vhead[t][f] for t in range(seq)] for f in range(hd)]
        subs[f"context_head_{head}"] = _dense(
            f"{block.name}-context-h{head}", weights, golden["probabilities"][head],
            0, False, source_commit)
    ffn = Network(block.name + "-FFN", (
        DenseLayer("ffn_expand_relu", tuple(tuple(x) for x in block.ffn1_weights), 1, block.ffn1_shift, True),
        DenseLayer("ffn_contract", tuple(tuple(x) for x in block.ffn2_weights), 1, block.ffn2_shift, False),
    ))
    subs["ffn"] = compile_network(ffn, golden["norm1"], source_commit=source_commit)
    config = {
        "name": block.name, "num_heads": block.num_heads,
        "q_weights": [list(x) for x in block.q_weights],
        "k_weights": [list(x) for x in block.k_weights],
        "v_weights": [list(x) for x in block.v_weights],
        "ffn1_weights": [list(x) for x in block.ffn1_weights],
        "ffn2_weights": [list(x) for x in block.ffn2_weights],
        "projection_shift": block.projection_shift, "score_shift": block.score_shift,
        "ffn1_shift": block.ffn1_shift, "ffn2_shift": block.ffn2_shift,
        "gamma_attn": list(_vector(block.gamma_attn, width, "gamma_attn")),
        "gamma_ffn": list(_vector(block.gamma_ffn, width, "gamma_ffn")),
        "causal": block.causal,
    }
    package = {"schema": "orcus-m8-transformer-block-v1", "source_commit": source_commit,
               "config": config, "input_tokens": [list(x) for x in rows],
               "golden": golden, "subpackages": subs}
    package["memory_plan"] = analyze_transformer_package(package)
    return package

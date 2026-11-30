# ORCUS v1.2 — M8 Full Quantized Transformer Block

## Objective and implementation profile

M8 composes the validated M6 four-tile signed-INT4 dense compiler/runtime with M7 integer attention into a complete quantized Transformer block. The deterministic acceptance workload is d_model=10, two heads (head_dim=5), sequence=10, FFN hidden width=12. This exceeds M7's d_model≤4 and sequence≤8 limits and exercises multiple output-feature groups and multiple eight-feature K rows.

The bounded compiler profile supports d_model, sequence length, and FFN hidden width in [1,256], subject to 512-row scratchpad and 16-bit command-tag constraints. Four output tiles are grouped per dispatch; input features are packed into eight-lane words and K_LENGTH=ceil(input_width/8). This is not an unbounded-dimension claim.

## Transformer dataflow

1. Q, K and V projections execute as separate M6 dense packages. Actual Icarus requantized activations feed subsequent stages.
2. Projected features are split into contiguous heads. Each head's score matrix is a tiled dense package with keys as output rows and queries as samples. Integer Q8 reciprocal approximates 1/sqrt(head_dim).
3. M7 integer Q0.12 exponential recurrence and largest-remainder INT4 softmax produce probability rows summing exactly to 7; causal mode masks future keys.
4. Each head's Attn×V context executes as a tiled dense package; head contexts are concatenated.
5. Saturating residual add, integer RMSNorm approximation, two-layer FFN (ReLU after first projection), second residual add, and second RMSNorm approximation.

## Fixed-point contracts

- Activations and weights are signed INT4 in [-8,7].
- Dot products use existing signed 20-bit RTL results. Input K dimension is tiled into eight-feature rows; output dimension is tiled in groups of four physical tiles.
- Projection/FFN requantization uses signed round-to-nearest, ties away from zero, configured integer shifts, and INT4 saturation.
- Attention score scaling uses round_away(raw*256 / isqrt(head_dim*65536)), then configured score shift.
- Softmax uses M7's integer Q0.12 exponential recurrence and largest-remainder INT4 apportionment (sum=7); causal future positions are zero.
- Context is integer weighted sum divided by 7, ties away from zero, saturated to INT4.
- Residual additions saturate to INT4 before normalization.
- RMSNorm computes denominator_q8=isqrt((sum(x*x)<<16)//d_model), then saturated round_away(x*gamma*4*256/denominator_q8). An all-zero vector maps to zero.
- FFN is INT4 dense → ReLU → INT4 dense; configured integer shifts and signed saturation apply.

These are explicit integer approximations, not floating-point-equivalent Transformer arithmetic.

## Tiled KV cache

Append each token's projected K and V exactly once. Later queries reuse the cached prefix. The planner describes a host-managed cache in head-major / token-page / eight-feature-word tiles and reports cache append/read counts plus a full-prefix recomputation baseline.

**Implementation boundary:** the KV cache is host-managed reference storage, not newly implemented on-chip SRAM. Existing RTL executes Q/K/V projections, per-head QK scores, per-head context, and both FFN dense layers. Integer softmax, residuals and RMSNorm run in host/control code. The runtime checks actual RTL stage outputs against the independent Python golden oracle.

## Benchmark methodology

The benchmark reports Icarus cycles, AXI-style host write transactions, A/B words, dispatches, result pops, cache append/read elements, and cached K/V projection traffic. The baseline recomputes K and V projections for every token in every autoregressive prefix. Its host-write count is calculated from the same M6 command schedule formula; it is an analytical traffic baseline, not a separately timed RTL run.

## Reproduction

    python -m unittest discover -s tests -p 'test_m8_transformer_block.py' -v

The CI workflow invokes the benchmark with an explicit output directory and source SHA, checks exact golden equivalence, verifies every internal SHA-256 manifest entry, and uploads the evidence package.

## Limits

- No new RTL memory macro or dedicated softmax/RMSNorm accelerator is introduced.
- KV cache is host-managed, not on-chip SRAM.
- Integer softmax, RMSNorm and score scaling are documented approximations.
- Full-prefix baseline is analytical, not a separately run Icarus baseline.
- Icarus cycle counts are not FPGA-board or silicon latency.
- No board programming, physical power, silicon timing, or ASIC PPA is claimed.

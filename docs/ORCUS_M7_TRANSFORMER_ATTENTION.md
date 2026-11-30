# ORCUS v1.1 — M7 Transformer Self-Attention Kernel

## Scope and hardware profile

M7 implements one quantized Scaled Dot-Product Self-Attention block on the existing ORCUS 2×2 array. The first implementation is deliberately bounded to 1 <= d_model <= 4 and 1 <= sequence_length <= 8: each feature maps to one of four physical tiles and each token/probability vector fits one 32-bit signed-INT4 scratchpad word. The RTL array is reused unchanged.

The block contains three learned signed-INT4 projection matrices Q, K and V, each d_model × d_model; an input sequence of signed-INT4 token vectors; a QKᵀ score stage; an integer-only softmax stage; and an Attn×V context stage.

## Fixed-point contract

- Inputs, projection weights, projected Q/K/V and context outputs: signed INT4, range [-8, 7].
- Projection accumulators: signed 20-bit hardware result. For d_model <= 4, the worst-case dot product magnitude is at most 4 × 8 × 8 = 256, comfortably within signed 20-bit range.
- Projection requantization: signed round-to-nearest, ties away from zero, followed by saturation to [-8, 7], with projection_shift applied to the raw dot product.
- Scores: signed Q·K integer dot product, then ties-away integer right shift by score_shift. Causal mode excludes keys with key_index > query_index.
- Softmax approximation: subtract the maximum allowed score; evaluate exp(-delta) by repeated unsigned Q0.12 multiplication by fixed integer constant 3856 (representing exp(-1/16) × 4096), with delta represented in sixteenths and values at delta >= 8 set to zero. No floating-point operations occur in this path.
- Probability quantization: largest-remainder apportionment into nonnegative signed-INT4 values [0, 7] whose row sum is exactly 7. Remainder ties are broken by lower key index.
- Context: integer dot product of probability values and V token values, then signed round-to-nearest, ties away from zero on division by 7, followed by saturation to [-8, 7].

This is an explicitly specified integer softmax approximation and quantizer, not a claim of bit-exact equivalence to floating-point Transformer softmax.

## Weight-stationary schedule

1. For each of Q, K and V projection matrices, load output-feature rows into A scratchpads once; broadcast each input token through B and dispatch all active feature tiles. Projection weights remain resident across all sequence tokens for that projection.
2. For each query token, load its Q vector once into tile 0 A; broadcast each allowed K token through B and dispatch tile 0. The query vector is reused across key tokens.
3. Load each V feature's sequence values once into its tile A; broadcast each query's quantized probability vector through B and dispatch all active feature tiles. V remains resident across query tokens.

The runtime is closed-loop: it captures actual RTL Q/K/V projection outputs, requantizes those outputs in integer host code, feeds actual projected Q/K into the score stage, applies integer softmax to actual RTL-derived scores, then feeds actual V and probabilities into the context stage. Every raw hardware output and final context output is compared against the independent Python oracle.

## Benchmark methodology

The benchmark reports actual Icarus simulated cycles, AXI-style host write transactions, A weight-word commits, B activation-word commits, dispatches and result pops. Its reuse baseline is explicitly defined as reloading every A operand on every sequence use. The report distinguishes measured RTL simulation cycles from calculated host-write savings; it does not present the write baseline as a separately timed RTL run.

## Limitations and next steps

- This first hardware-backed profile is single-head and small-dimension; it is not a complete general Transformer or production model compiler.
- Softmax runs as an integer host/control stage, not as a dedicated RTL exponential unit.
- The existing array exposes one shared B broadcast per dispatch, so QK score pairs are serialized by query/key pair.
- No board programming, physical power, silicon timing, or ASIC PPA is claimed.
- Future milestones can expand dimensions through output groups, add multi-head scheduling, move softmax into dedicated hardware, and compare against independent integer attention baselines.

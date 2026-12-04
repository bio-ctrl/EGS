# ORCUS v2 M11.0 — Inherited Contract and Open Interface Register

**Status:** PARTIALLY FROZEN — inherited M6/M7/M8 arithmetic and M4.2 SRAM-port semantics recorded; new M11 packet/descriptor and multi-client arbitration contracts remain OPEN.
**Parent specification:** docs/ORCUS_V2_ARCHITECTURE_SPEC.md (M10.6).
**Rule:** A precedent is normative only within the exact behavior it implements. Do not extrapolate a single-client memory interface into an unvalidated multi-client arbiter.

## 1. Normative inherited signed-INT4 representation

Source: orcus/model_compiler.py::pack_int4 and unpack_int4.

- Each element is signed two's-complement INT4 in [-8, 7].
- One 32-bit word contains eight INT4 lanes.
- Lane 0 occupies bits [3:0], lane 1 [7:4], ... lane 7 [31:28]. Lane 0 is the least-significant nibble.
- Encoding is the low four bits of the signed value; decode sign-extends nibble bit 3.
- When a final packed group has fewer than eight elements, remaining high-order lanes are zero padded.
- Existing RTL uses the corresponding little-lane ordering: lane i is word[i*4 +: 4].

## 2. Normative inherited integer rounding and vector arithmetic

Sources: orcus/attention_kernel.py and orcus/transformer_block.py.

### 2.1 Signed rounding

- round_shift_away(x,s): integer-only round-to-nearest, ties away from zero. For s>0, operate on |x|, increment quotient when 2×remainder >= 2^s, then restore sign.
- round_divide_away(x,d): same rule for positive divisor d; d<=0 is invalid.
- No floating-point intermediate is permitted in the reference implementation.

### 2.2 Softmax

The inherited M7/M8 integer softmax uses:
- probability total = 7 (INT4 nonnegative probabilities);
- Q0.12 unity = 4096;
- per-step multiplier = 3856, representing the inherited exp(-1/16) approximation;
- for each allowed score, delta_q4 = (max_score - score) * 16;
- delta_q4 >= 128 produces zero; otherwise iterate value = (value * 3856 + 2048) >> 12 exactly delta_q4 times;
- normalize via integer floors (exp_i * 7) // sum_exp;
- distribute missing units by descending remainder, lower key index wins ties;
- masked positions remain zero; at least one key must be allowed;
- resulting probabilities are integers in [0,7] and sum exactly to 7.

This is an inherited approximation, not mathematical floating-point softmax.

### 2.3 RMSNorm

The M8 reference rms_norm_int4 uses:
- denom_q8 = isqrt((sum(x*x) << 16) // N);
- if denom_q8 is zero, output all zeros;
- otherwise each output is saturate_int4(round_divide_away(x * gamma * 4 * 256, denom_q8));
- default gamma is one per lane;
- output saturation is [-8,7].
The reference uses Python integer arithmetic and integer square root. It does not define a finite intermediate register width for the square sum or scaled numerator.

### 2.4 Accumulator-width evidence boundary

M8's Python transformer_block.py and attention_kernel.py use Python integer sums and do not specify finite accumulator bit widths or overflow behavior. It would be incorrect to claim M8 freezes a width.

The inherited M4.4 RTL precedent orcus_inference_tile.sv defines:
- dot result width = 8 + $clog2(LANES) signed bits;
- sign extension into a signed 20-bit result accumulator;
- accumulator register result_data[19:0].
For the M4.4 configurations, this is a real RTL width precedent. It is not evidence that every new M11 operation has identical bounds. M11 arithmetic must retain unbounded Python integers in the mathematical golden model and separately prove range safety before binding any operation to a finite RTL width. Do not silently wrap or saturate the Python golden.

## 3. Normative inherited M4.2 SRAM port semantics

Source: orcus/rtl/orcus_operand_scratchpad.sv, verified by tests/test_operand_scratchpad_rtl.py.

- Synchronous active clock-edge write and registered synchronous read.
- One write port and one read port per memory (simple dual-port 1R1W).
- Independent-address read and write may occur on the same edge.
- Same-address simultaneous read/write is prohibited; simulation guard terminates with an error. Do not depend on device-specific read-first/write-first behavior.
- When read enable is low, registered read data holds its previous value.
- Memory contents are intentionally not reset.
- This defines a single-reader/single-writer memory port contract only. It does not define arbitration among multiple requesters.

## 4. M11 capacity facts inherited from M10.6

- Four logical banks × 2,048 bytes = 8,192 logical bytes.
- The 2,048-byte capacity is equivalent to 512 × 32-bit words per bank if using the existing eight-INT4-lane word representation. This is a capacity arithmetic equivalence, not a mapped primitive claim.
- M10.6 does not specify a linear-address-to-bank interleave function or a per-region address map. Bank-local addressing is represented explicitly in the initial reference model; no cross-bank mapping is assumed.
- Existing M8 KV cache is host-managed in its software package; the on-chip KV placement is a new M11 behavior, not an inherited M8 physical result.

## 5. OPEN — do not guess

| Contract | Why no inherited normative value exists | Required evidence / decision |
|---|---|---|
| Activation flit total width and field bit positions | M10.6 lists semantic fields but no widths; M6 compiler records are not an activation-ring wire format | Versioned field table, reserved-bit rules, encode/decode tests |
| DMA descriptor total width and field positions | No existing M8/M4.2 DMA descriptor protocol matches the new autonomous sequencer | Versioned descriptor schema, bounds, dependency and error semantics |
| Multi-client bank arbitration / fairness | M4.2 has one read and one write requester, so no arbitration policy is validated | Explicit client set, priority/round-robin policy, bounded starvation proof and contention tests |
| Global bank mapping / KV region placement | M10.6 defines total capacity, not bank interleave or region allocation | Compiler memory plan and address-map review |
| M11 finite accumulator widths per operation | M8 golden is unbounded; M4.4 20-bit result register is only a precedent | Per-operation range derivation and RTL equivalence tests |
| Reset/epoch widths and wrap policy | No exact M10.6 bit widths or inherited epoch protocol | Explicit versioned protocol and stale-request tests |

## 6. Acceptance state

The inherited INT4 packing, integer rounding, Softmax, RMSNorm, and M4.2 1R1W read/write behavior are FROZEN as written above. The M11 packet/descriptor layouts, multi-client arbitration, global bank mapping and operation-specific finite accumulator widths remain OPEN. The overall M11.0 contract is therefore NOT fully frozen, and M11 RTL must not consume guessed values for those open interfaces.

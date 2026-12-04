<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. Intended exclusive owner: EGS, Inc.; formal assignment to be executed upon incorporation. No open-source or public redistribution license. -->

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


## 7. M11.0 normative design decisions — revision 1.0 (2026-12-04)

These new M11 choices are normative project decisions, not inherited M8/M4.2 behavior.

### 7.1 Four-bank global word address map
- Total logical capacity: 8,192 bytes = four banks × 512 × 32-bit words.
- Global word address is 11 bits: [10:9] selects bank 0–3; [8:0] selects word offset 0–511.
- Bank 0: global words 0–511; resident INT4 weights use 576 bytes = 144 words, offsets 0–143. Remaining words reserved.
- Bank 1: global words 512–1023; activation/ring/vector buffers share a 1,024-byte (256-word) aggregate allocation, offsets 0–255. Compiler/runtime suballocation must not exceed 1,024 bytes.
- Bank 2: global words 1024–1535; K-cache plane, 2,048 bytes / 512 words.
- Bank 3: global words 1536–2047; V-cache plane, 2,048 bytes / 512 words.
- At sequence 256, K and V each use 8 bytes/token; total KV is 4,096 bytes (16 bytes/token) with 0 bytes modeled KV spill. This is a logical map, not inferred BRAM mapping or a hardware measurement.
- Used footprint is 576 + 1,024 + 4,096 = 5,696 bytes. The historical M10.6 analytical allocation used 1,536 bytes of activation/ring/vector buffers and reported 6,208 bytes total. M11.0 now caps the combined Bank 1 allocation at 1,024 bytes; the 512-byte reduction is a revised M11 suballocation, not a rewrite of the historical M10.6 report. RTL must enforce this cap.

### 7.2 Fixed-priority per-bank arbitration
Each bank has one synchronous read and one synchronous write port. Read/write arbitrate independently and can both be accepted on one edge only when addresses differ.
- Write priority: KV append > host/DMA descriptor load.
- Read priority: compute-tile operand fetch > KV-cache prefix read > host/DMA status/output read.
- A request is granted only when it is the highest-priority asserted request for that bank. Losers retain request and payload stable until grant.
- Arbitration is combinational into the synchronous bank edge: no added arbitration pipeline.
- If selected read and write target the same bank and same word in one cycle, neither is accepted and simulation/formal assertions fail closed. No device-specific read-during-write mode is assumed.
- This is deterministic fixed priority, NOT starvation-free. Lower-priority DMA/status requests can starve under sustained higher-priority traffic. Bounded queues must backpressure and never silently drop requests.

### 7.3 Activation ring flit
A flit is 36 bits: [31:0] packed payload (eight signed INT4 lanes, lane 0 in the least-significant nibble); [33:32] destination tile ID (0–3); [34] last-flit marker; [35] valid. Ready is a separate downstream handshake signal, not a flit bit. Transfer occurs only when valid && ready. While valid && !ready, all 36 flit bits remain stable.

### 7.4 DMA / micro-sequencer descriptor
One 64-bit word: [7:0] opcode; [18:8] source global word address; [29:19] destination global word address; [39:30] length in 32-bit words (zero invalid); [43:40] tile mask; [63:44] flags/reserved (20 bits, zero in v1). Unknown opcodes and nonzero reserved flags fail closed. Accesses must remain within the 11-bit global word space and region policy. Descriptor queues are bounded; full queues deassert ready and never overwrite.

### 7.5 Finite arithmetic widths and proof obligations
- MAC dot-product accumulation is signed 20-bit two's complement. For at most 1,023 signed INT4 products, each product is [-56,+64]; conservative sum range is [-57,288,+65,472], within signed 20-bit [-524,288,+524,287]. This does not authorize unbounded accumulation across reductions.
- RMSNorm sum-of-squares uses an unsigned 24-bit intermediate. At most 1,023 signed INT4 inputs, each square <=64, gives max 65,472 <2^24. Subsequent Q8 scaling/division and numerator arithmetic require separately sized intermediates.
- Yosys SAT must prove bounds under the exact 10-bit descriptor-length and signed INT4 assumptions. Longer reductions or changed operand ranges invalidate this width decision.
- Python golden arithmetic remains unbounded; RTL finite-width behavior must be justified by range proofs and bit-exact tests.

### 7.6 Freeze state
Packet, descriptor, address-map, arbitration-priority and candidate accumulator-width decisions above are FROZEN as the M11.0 normative design contract. This is a specification-level freeze, not proof or implementation completion. M11.0 verification requires schema/golden tests, exact-head CI and artifact hashes. M11.1–M11.3, SAT, integrated workloads, AWS F2 execution, timing closure and tokens/sec remain separate incomplete stages.

### 7.7 Opcode registry status
The 8-bit opcode field and descriptor wire layout are frozen; opcode meanings and the approved opcode registry are not yet assigned. The descriptor queue therefore takes an explicit 256-bit opcode allow-mask and defaults to deny-all. Until a reviewed registry is frozen, no descriptor opcode is authorized for execution. The golden decoder requires an explicit allow-list and rejects unknown opcodes. The allow-mask is an integration-time policy input, not evidence that an opcode implementation exists.

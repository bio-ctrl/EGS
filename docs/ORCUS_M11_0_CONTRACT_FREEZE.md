<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. Intended exclusive owner: EGS, Inc.; formal assignment to be executed upon incorporation. No open-source or public redistribution license. -->

# ORCUS v2 M11.0 — Inherited Contract and Open Interface Register

**Status:** REVISION 1.4 FROZEN AT SPECIFICATION LEVEL — full 2,048-byte Bank-1 allocation, inherited M6/M7/M8 arithmetic, Rev 1.2 watchdog/fault/FSM policy, and the unchanged 320-bit descriptor-v2 execution interface are normative. Implementation and verification remain separate gates.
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


## 8. M11 contract revision 1.1 — EGS-0077 owner approval and primitive interface freeze (2026-12-04)

**Approval record:** The architectural owner explicitly approved the six EGS-0076 recommendations. This revision supersedes conflicting M11.0 rev 1.0 policy only where stated below. The approval freezes architectural policy and the interface declarations in this section; it does not claim RTL implementation, synthesis, or verification completion.

### 8.1 Approved system-level amendment decisions

1. **Global fatal routing:** A sampled hardware fatal event (bank collision, operation timeout, or internal execution-integrity fault) is sticky and synchronously preempts normal execution. The sequencer enters ERROR on the next rising edge, stops accepting descriptors and issuing new work, and holds ERROR until synchronous reset/recovery. Descriptor validation failures remain descriptor-local rejected transactions and are not global fatal events.
2. **First-fault diagnostics:** First-fault-wins sticky diagnostics are fault_valid, fault_code[3:0], fault_opcode[7:0], fault_global_word_addr[10:0], fault_bank[1:0], and fault_client[1:0]. They capture once per reset epoch and remain stable through cancellation/cleanup. fault_valid=0 means address/bank/client are not meaningful; no fabricated sentinel address is required.
3. **Collision recovery and KV atomicity:** A same-bank/same-word read/write collision suppresses both grants and raises the bank's collision fault. The sequencer stops new issue and cancels queued/unissued control work. SRAM data is not reset. An append is not visible to prefix reads until both K and V planes and both beats have completed and the token-valid metadata is committed. Abort clears the active token's valid metadata; partially written SRAM words remain physically present but are logically inaccessible. Recovery is synchronous and starts a new control epoch.
4. **Operation timeouts:** Each opcode has an independent watchdog counter. Timeout thresholds remain explicit configuration parameters (TIMEOUT_OP_01 through TIMEOUT_OP_08) and are TBD until cycle-accurate operation latency and bounded arbitration wait are established. No numerical threshold is frozen by EGS-0077. Zero/unconfigured thresholds must fail elaboration or be rejected by a configuration assertion; they must not silently disable timeout protection.
5. **Weight Load arbitration:** Opcode 0x01 uses the existing DMA/descriptor-load write client (client 1) on each bank. It does not create a third write client. K/V append retains the other write client.
6. **Starvation prevention:** Replace rev 1.0 fixed priority with independent per-bank round-robin arbitration: two eligible write clients (KV append and DMA/Weight Load) and three eligible read clients (compute, KV prefix, DMA status/output). Pointer advances after each successful grant. Under continuously asserted eligible requests and absent collision/reset pauses, a write client receives a grant after at most one intervening successful grant; a read client after at most two. Requesters hold request and payload stable until grant.

### 8.2 Mandatory primitive port declarations

The following declarations are normative. Existing data-path widths and packed lane ordering remain unchanged.

#### A. orcus_v2_compute_array_2x2

Replace the combinational-only module header with this synchronous request/response wrapper interface:

~~~systemverilog
module orcus_v2_compute_array_2x2 (
    input  wire         clk,
    input  wire         rst,
    input  wire         req,
    output wire         ready,
    output reg          done,
    input  wire [127:0] weights_packed,
    input  wire [127:0] activations_packed,
    output reg  [79:0]  accumulators_packed
);
~~~

Handshake: ready is high only while idle. The engine accepts operands on req && ready at a rising edge, captures both 128-bit operands, computes the four signed 20-bit tile accumulators, registers the 80-bit packed result, and pulses done for one cycle. req while ready=0 is not accepted. rst is synchronous active-high and clears control/output-valid state. Arithmetic remains the existing combinational INT4 datapath; this port change does not assert a multi-cycle throughput guarantee.

#### B. orcus_v2_sram_kv

Retain all existing request/address/data/grant ports and add synchronous reset plus one-hot per-bank collision reporting:

~~~systemverilog
module orcus_v2_sram_kv (
    input  wire         clk,
    input  wire         rst,
    input  wire [7:0]   wr_req,
    input  wire [71:0]  wr_addr,
    input  wire [255:0] wr_data,
    output reg  [7:0]   wr_grant,
    input  wire [11:0]  rd_req,
    input  wire [107:0] rd_addr,
    output reg  [11:0]  rd_grant,
    output wire [383:0] rd_client_data,
    output wire [3:0]   collision_fault
);
~~~

collision_fault[bank] is combinationally asserted for a bank when its selected eligible read and selected eligible write target the same 9-bit word address in that bank. For that bank, both read and write grants are suppressed in the same cycle. The signal remains asserted while the conflicting requests remain asserted; the sequencer samples it synchronously. The simulation-only $fatal is removed. rst resets only arbitration pointers/control, never SRAM contents. Read/write round-robin pointers are independent for each bank.

Client packing remains: write [bank*2+0] = KV append, [bank*2+1] = DMA/Weight Load; read [bank*3+0] = compute, [bank*3+1] = KV prefix, [bank*3+2] = DMA status/output. Address and data slices retain the existing packed ordering.

#### C. orcus_v2_kv_append_prefix

Retain all existing ports and add these synchronous control inputs:

~~~systemverilog
    input wire       abort_append,
    input wire       invalidate_token,
    input wire [7:0] invalidate_token_index,
~~~

They are placed alongside the append request/control inputs in the module declaration. abort_append cancels the currently active append; it has priority over accepting a new append or advancing an append beat. The controller must suppress further write requests for the aborted transaction, clear its in-flight state, and clear the valid/committed bit for that token. invalidate_token is an explicit metadata invalidation command for invalidate_token_index; it does not erase SRAM contents. A token becomes prefix-readable only after all four K/V word writes (two beats per plane) have been granted and its valid bit is committed. Prefix requests for invalid or in-progress tokens must not return data as valid. If abort and explicit invalidation coincide, invalidation wins and the selected token remains invalid. These controls are synchronous active-high, sampled on posedge clk.

**Interface limitation:** The current repository has no separately instantiated token-index/validity-table module. The KV controller must own the token-valid metadata for this interface revision; any later externalization requires another versioned contract change. The existing KV RTL does not yet implement these semantics.

### 8.3 Implementation and verification gates

- The declarations above are frozen for implementation; existing primitive RTL remains unchanged until separately modified and tested.
- The SRAM round-robin implementation must be tested per bank under sustained simultaneous requests, including the stated grant bounds.
- Collision tests must prove both grants suppressed and collision_fault[bank] asserted, with no simulation-only fatal dependency.
- KV tests must cover abort in each of the two append beats, one-sided K/V grant scenarios, invalid-token prefix suppression, successful four-word commit, and reset epoch behavior.
- Compute tests must cover request acceptance, operand capture, one-cycle completion pulse, result equivalence to the existing combinational implementation, and reset.
- Timeout constants remain TBD and are not a blocker to freezing these interface declarations; they are a blocker to claiming timeout-complete autonomous integration.
- No autonomous opcode execution, integrated top-level, closed-loop workload matrix, synthesis result, or hardware performance result is claimed by this specification update.


## 9. M11 contract revision 1.2 — diagnostic sideband, watchdog classes and KV abort masking (2026-12-04)

**Approval record:** The architectural owner explicitly approves the following three structural definitions. This revision supersedes earlier conflicting provisions only for the fields and behaviors specified here. It does not by itself freeze complete per-opcode operand routing or operation-engine handshakes.

### 9.1 SRAM collision diagnostic sideband

Extend `orcus_v2_sram_kv` with:

```systemverilog
output wire [11:0] fault_client_id,
output wire [71:0] fault_address_bus
```

The packed diagnostic layout is per bank, with bank `b` occupying `[b*3 +: 3]` of `fault_client_id` and `[b*18 +: 18]` of `fault_address_bus`.

- `fault_client_id[b*3 + 2]` is the selected write-client ID (0=KV append, 1=DMA/Weight Load).
- `fault_client_id[b*3 +: 2]` is the selected read-client ID (0=compute, 1=KV prefix, 2=DMA status/output).
- `fault_address_bus[b*18 +: 9]` is the selected read master's 9-bit bank-local word address.
- `fault_address_bus[b*18+9 +: 9]` is the selected write master's 9-bit bank-local word address.
- These two addresses are equal whenever `collision_fault[b]` is asserted. They are both retained so the diagnostic explicitly mirrors both offending transaction contexts.
- For a bank without an asserted collision, that bank's client and address slices are zero and must be ignored.
- The sequencer samples `collision_fault`, `fault_client_id`, and `fault_address_bus` together on the same rising edge. The first-fault-wins register bank converts the selected bank-local word address to the 11-bit global word address as `{bank[1:0], address[8:0]}`. No combinational diagnostic value is itself a sticky fault record.

### 9.2 Frozen execution watchdog thresholds

The active execution watchdog is loaded to zero when a validated descriptor is accepted for execution. While an operation remains active and has not asserted its completion handshake, the counter advances once per rising clock edge. Completion on an edge takes precedence over timeout on that same edge. If completion has not occurred by the Nth active execution edge, timeout is asserted on that edge.

| Opcode | Registered operation identity | Watchdog class | Threshold |
|---|---|---|---:|
| `0x01` | WEIGHT_LOAD | Memory/data transfer | 1,024 cycles |
| `0x02` | COMPUTE | Computational | 512 cycles |
| `0x03` | RING_TRANSFER | Memory/data transfer | 1,024 cycles |
| `0x04` | SOFTMAX | Computational | 512 cycles |
| `0x05` | RMSNORM | Computational | 512 cycles |
| `0x06` | KV_APPEND | Memory/data transfer | 1,024 cycles |
| `0x07` | KV_PREFIX_READ | Memory/data transfer | 1,024 cycles |
| `0x08` | OUTPUT_WRITEBACK | Memory/data transfer | 1,024 cycles |

The thresholds are fixed constants for this contract revision, not user-overridable parameters. A timeout is a sticky global fatal event. Fault code `4'h2` identifies execution timeout; `4'h1` identifies SRAM collision; `4'h3` identifies an internal sequencer/execution-integrity fault. For a timeout or integrity fault without a memory transaction context, the bank/client/address diagnostic fields are zero and are not interpreted as a valid memory address. The first-fault code/opcode remain authoritative.

### 9.3 KV token-valid masking and abort behavior

The KV controller owns a 256-entry token-valid metadata table. Its append datapath must include an internal write-request masking gate controlled by the effective abort condition:

- The append's token-valid bit is cleared when a new append to that token is accepted, before any append data write is issued.
- While `abort_append` is asserted during an active append, the masking gate forces both KV append write-client request bits low in that cycle; no further K or V beat may be granted for that append.
- The same synchronous abort clears the active token's valid bit and returns the append controller to idle. Any already-written SRAM words remain physically present but cannot be observed through prefix reads.
- The token-valid bit is set only after both K and V writes have been granted on each of the two append beats (four total 32-bit writes).
- A prefix request is accepted only if its token-valid bit is set. Prefix reads of invalid, active/in-progress, aborted, or explicitly invalidated tokens are not issued and cannot assert `prefix_out_valid`.
- `invalidate_token` clears the selected token-valid bit. If it targets the token currently being appended, it also cancels that append through the same write-request masking gate. Explicit invalidation wins over a simultaneous append completion for the selected token.
- Reset clears all token-valid metadata; SRAM data itself is not reset.

### 9.4 Opcode registry and remaining execution-interface boundary

The opcode identities and watchdog classes in §9.2 are normative. The descriptor wire layout remains §7.4. The registry fixes operation names and broad operation class, but it does not by itself specify all engine-level source/destination interpretations, tile-to-memory routing, per-engine request/ready/done ports, vector parameter encoding, or exact completion aggregation. Those operation-specific execution interfaces must be frozen before a top-level autonomous sequencer can be implemented and verified. No sequencer port map or undocumented side effect may be inferred from the opcode name alone.

**Revision 1.2 freeze status:** Diagnostic sideband packing, watchdog thresholds/counting semantics, fault-code identities, and KV valid-bit abort/invalidation masking are FROZEN. Opcode identities and broad watchdog classes are FROZEN. Operation-specific engine handshakes and full executor integration remain OPEN. This is a contract amendment, not evidence of implementation or verification.


### 9.5 Autonomous sequencer control-state topology

The M11 autonomous control FSM has exactly these nine states: `RESET`, `IDLE_FETCH` (architectural name `IDLE/FETCH`), `VALIDATE`, `DECODE`, `RESOURCE_WAIT`, `ISSUE`, `EXEC_WAIT`, `RETIRE`, and sticky `ERROR`.

- `RESET`: synchronous active-high reset entry; clear queue/control state, watchdog and first-fault-valid state. SRAM contents are not reset.
- `IDLE_FETCH`: accept at most one descriptor when queue output-valid and sequencer-ready are both asserted; latch the complete 64-bit descriptor and proceed to VALIDATE. No descriptor acceptance in ERROR.
- `VALIDATE`: recheck opcode registration, nonzero length, reserved flags, 11-bit source/destination bounds and operation-specific descriptor constraints. A malformed descriptor is rejected locally and returns to IDLE/FETCH; it is not a global fatal event.
- `DECODE`: select the registered operation identity and its frozen watchdog class; do not issue side effects in this state.
- `RESOURCE_WAIT`: wait until every resource required by the selected operation can accept the request. No partial multi-resource issue is allowed unless the operation contract explicitly defines a rollback-safe reservation protocol.
- `ISSUE`: assert the selected operation request/start using the selected engine's frozen handshake; hold request and payload stable until accepted. Start the operation watchdog at the descriptor-to-engine acceptance edge.
- `EXEC_WAIT`: wait for the selected operation's completion or error handshake. Completion on the watchdog's Nth edge wins over timeout on that same edge. A sampled collision, timeout, or internal integrity fault preempts the next normal state transition and enters ERROR on that rising edge.
- `RETIRE`: publish exactly one completion record for the accepted descriptor, release its reservations and return to IDLE/FETCH.
- `ERROR`: sticky until synchronous reset; stop descriptor acceptance and new issue, cancel unissued/queued control work, assert the error status, and preserve first-fault diagnostics. No automatic retry or silent continuation.

The state topology and global fault preemption are frozen. The selected-engine request/ready/done/error bundles, descriptor-to-engine operand mapping and resource reservation details are not yet defined for all eight operations; §9.4 remains the explicit boundary. Thus this state-topology freeze does not make a standalone sequencer RTL module integration-ready.


### 9.6 Deterministic sequencer capture of packed collision diagnostics

This subsection resolves the earlier EGS-0077 two-bit `fault_client` field, which cannot represent both masters involved in a collision. The sticky first-fault register uses `fault_client_id[2:0]` for collision records, with the exact per-bank encoding from §9.1: `{write_client_id, read_client_id[1:0]}`. This three-bit field supersedes the earlier `fault_client[1:0]` proposal for collision diagnostics. The selected collision bank is retained in `fault_bank[1:0]`; the global address is `{fault_bank, fault_address_bus[bank*18 +: 9]}` (read-address half). Since a reported collision requires read and write addresses to be equal, this is the common offending global word address.

If multiple bits of `collision_fault[3:0]` are asserted on the same sample edge, the sequencer selects the lowest-numbered bank (bank 0 has highest capture priority, then 1, 2, 3). It captures that bank's three-bit client ID and common address atomically with the collision code and current opcode. The selected per-bank diagnostic slices must be sampled on the same rising edge as the fault vector. Later faults cannot overwrite the first-fault record until synchronous reset.


## 10. M11 contract revision 1.3 — 320-bit descriptor v2 and execution-interface freeze (2026-12-05)

**Architectural-owner approval:** The architectural owner explicitly approved the 320-bit descriptor-v2 direction, consisting of a 64-bit common header and four 64-bit tagged address slots. This revision supersedes §7.4's 64-bit v1 descriptor for M11 execution. The v1 encoder/layout is retained as historical compatibility documentation only; the M11.4 v2 queue accepts only version 2. There is no implicit v1-to-v2 reinterpretation and no indirect-parameter-record mode.

### 10.1 Exact 320-bit wire layout

The descriptor is one unsigned 320-bit little-endian bit vector. The header is bits [63:0]. Slot 0 is [127:64], slot 1 [191:128], slot 2 [255:192], and slot 3 [319:256]. Within each 64-bit slot, bits [63:62] are address_space and bits [61:0] are an unsigned byte_address.

**Header:**

| Bits | Width | Field | Normative value/meaning |
|---|---:|---|---|
| [7:0] | 8 | opcode | Exactly one registered opcode 0x01–0x08 |
| [15:8] | 8 | descriptor_version | Exactly 2 |
| [19:16] | 4 | tile_mask | Operation-specific rules in §10.3 |
| [35:20] | 16 | length | Opcode-specific units in §10.3; nonzero |
| [43:36] | 8 | op_arg0 | Opcode-specific scalar |
| [44] | 1 | op_arg1 | Opcode-specific one-bit scalar |
| [60:45] | 16 | descriptor_tag | Host correlation tag; not required to be unique across time, but must not be reused while outstanding |
| [63:61] | 3 | flags | Must be zero; nonzero is rejected |

**Address-space tags:**

- `00`: local ORCUS SRAM byte address. Address must be 4-byte aligned and less than 8,192; every accessed byte must remain within the permitted bank/region and the 8,192-byte logical aperture.
- `01`: external host/DRAM IOVA byte address. Address must be 4-byte aligned and addition of the transfer span must not overflow the unsigned 62-bit address. The platform IOMMU/host boundary resolves IOVA; the descriptor is not a physical address.
- `10`: MMIO tag reserved for a separately versioned control-aperture contract. All eight M11 data opcodes reject MMIO slots.
- `11`: invalid; reject.
- Every slot unused by the opcode must be exactly 64'h0. Required slots must carry the address-space tag stated in §10.3. No operation may silently reinterpret a tag.

### 10.2 Local SRAM translation and region permissions

For a local byte address (A), first require (A mod 4 = 0), then compute global_word = A >> 2, bank = global_word[10:9], row = global_word[8:0]. The byte aperture is [0,8192); bank 0 occupies [0,2048), bank 1 [2048,4096), bank 2 [4096,6144), bank 3 [6144,8192).

- Bank 0 [0,576) is the assigned weight region. [576,2048) is reserved and inaccessible to v2 opcodes.
- Bank 1 [2048,4096) is the full 2,048-byte M11 working region for activations, ring payloads, vector operands/results and staging. No Bank-1 bytes are reserved; every byte remains subject to opcode-specific span, alignment and non-overlap validation.
- Bank 2 [4096,6144) is the K-cache plane, token (t) at byte address 4096 + 8t, two 32-bit words per token.
- Bank 3 [6144,8192) is the V-cache plane, token (t) at byte address 6144 + 8t, two 32-bit words per token.
- A span is valid only if its exclusive end is within the same permitted region. No cross-bank or cross-region span is legal for an individual slot. Arithmetic is performed in at least 64 bits before bounds comparison; wraparound is invalid.
- Multi-slot read/write spans must not overlap unless an opcode explicitly defines in-place operation. None of opcodes 0x01–0x08 defines in-place operation, so overlapping operand/output spans are rejected.

### 10.3 Normative opcode slot, scalar, tile and length mapping

All byte spans below use checked 64-bit arithmetic. “Unused” means the entire slot is zero. For each opcode, all unspecified scalar fields are zero.

| Opcode | Slot 0 | Slot 1 | Slot 2 | Slot 3 | Scalars / tile mask | Length and limits |
|---|---|---|---|---|---|---|
| 0x01 WEIGHT_LOAD | External IOVA source | Local Bank-0 destination | unused | unused | tile_mask nonzero; op_arg0=0; op_arg1=0 | 1–144 32-bit words; source/destination span = 4×length bytes; tile_mask identifies consumers of the shared resident weight block, not replication |
| 0x02 COMPUTE | Local Bank-0 weights | Local Bank-1 activations | Local Bank-1 result buffer | unused | tile_mask nonzero; op_arg0=0; op_arg1=0 | 1–36 K rows; each row consumes 16 bytes from each input (one 32-bit word per tile); result is exactly four 32-bit words (16 bytes), one sign-extended signed-20 result per tile |
| 0x03 RING_TRANSFER | Local Bank-1 payload buffer | unused | unused | unused | tile_mask exactly one injection-tile bit; op_arg0 destination tile 0–3; op_arg1=0 raw 32-bit words or 1 canonical 80-bit compute-result packet | raw mode: 1–256 flits; compute-result mode: exactly 4 flits |
| 0x04 SOFTMAX | Local Bank-1 signed-32 score vector | Local Bank-1 allowed-mask bitset | Local Bank-1 packed-INT4 probability output | unused | tile_mask=0; op_arg0=0; op_arg1=0 | 1–256 keys; slot spans are 4×length, 4×ceil(length/32), and 4×ceil(length/8) bytes respectively |
| 0x05 RMSNORM | Local Bank-1 packed-INT4 x | Local Bank-1 packed-INT4 gamma | Local Bank-1 packed-INT4 y | unused | tile_mask=0; op_arg0=0; op_arg1=0 | 1–256 INT4 lanes; each span = 4×ceil(length/8) bytes |
| 0x06 KV_APPEND | Local Bank-1 K source | Local Bank-1 V source | unused | unused | tile_mask=0; op_arg0=token index 0–255; op_arg1=0 | length exactly 2 32-bit words per plane; each source span is 8 bytes; destination K/V locations are implied by token index in Banks 2/3 |
| 0x07 KV_PREFIX_READ | Local Bank-1 K destination | Local Bank-1 V destination | unused | unused | tile_mask=0; op_arg0=token index 0–255; op_arg1=prefix_half 0 or 1 | length exactly 1 32-bit word per plane; each destination span is 4 bytes; source K/V locations are implied by token index and prefix_half |
| 0x08 OUTPUT_WRITEBACK | Local Bank-1 source | External IOVA destination | unused | unused | tile_mask=0; op_arg0=0; op_arg1=0 | 1–256 32-bit words; source/destination span = 4×length bytes |

Additional opcode constraints:
- 0x01 destination must lie wholly in Bank 0 [0,576); source IOVA and destination are 4-byte aligned.
- 0x02 weight span is 16×length bytes wholly within Bank 0 [0,576); activation span is 16×length bytes wholly within Bank 1 [2048,4096); result span is 16 bytes wholly within Bank 1. The result buffer is four 32-bit words in tile order 0,1,2,3; each word is the signed-20 accumulator sign-extended to 32 bits.
- 0x03 slot 0 span is 4×length bytes wholly within Bank 1. Raw mode wraps each word as one 36-bit flit {valid=1,last=(final word),destination=op_arg0,payload=word}. Compute-result mode requires four words in tile order; each word's upper 12 bits must equal sign extension of bit 19. The serializer emits four flits with the same destination and last asserted only on flit 3. The receiver accepts exactly four ordered flits, verifies destination/last/sign extension, and reconstructs packed 80-bit {tile3[19:0],tile2[19:0],tile1[19:0],tile0[19:0]}. Only one ring packet may be in flight; no interleaving is permitted. The four-node ring's ready/valid backpressure and stable-flit-under-stall invariant remain mandatory.
- 0x04 slot spans must be pairwise non-overlapping and remain in Bank 1. Scores are signed 32-bit; mask bit i is bit i of the mask byte stream, least-significant bit first; output uses eight signed/nonnegative INT4 probability lanes per 32-bit word. Inherited M7/M8 Q0.12 recurrence, rounding and sum-to-seven semantics remain unchanged.
- 0x05 spans must be pairwise non-overlapping and remain in Bank 1. x and gamma are signed INT4; y is signed INT4; inherited M8 integer RMSNorm rounding/saturation remains unchanged.
- 0x06 source spans must be pairwise non-overlapping and remain in Bank 1. Append controller writes two K words to Bank 2 and two V words to Bank 3; token-valid is cleared before writes and committed only after all four grants; abort masks both write requests and leaves the token invalid.
- 0x07 destinations must be distinct, 4-byte aligned Bank-1 words. Prefix reads only valid tokens and returns the selected half-word from both K and V planes.
- 0x08 source must lie wholly in Bank 1 and destination must be external IOVA. No partial success is reported as success; a failed DMA response produces a failed completion with completed_units reporting only fully acknowledged words.

### 10.4 Compute accumulation and output egress freeze

The compute command processes K rows in ascending address order. Each K row contains four 32-bit weight words and four 32-bit activation words, one word for each tile. The existing 2×2 compute primitive's eight signed-INT4 lane products are summed per tile; the sequencer-side compute wrapper adds each row's signed result into four independent signed 20-bit accumulators. Accumulators are cleared before row 0 and are retained across all K rows. No wrap or saturation is permitted; the golden remains unbounded and RTL range checks must prove no overflow. For one 8-lane row, each tile's exact dot range is [-448,+512]; with K<=36, the total range is [-16,128,+18,432], inside signed 20-bit. After the final row, output egress writes four sign-extended 32-bit words to slot 2 in tile order. Egress is issued through the existing DMA/Weight-Load SRAM write client (client 1), with the descriptor wrapper holding the write request/data stable until grant. The operation completes only after all four result words are granted and committed.

### 10.5 Ring serialization/deserialization freeze

The ring flit remains 36 bits: payload [31:0], destination [33:32], last [34], valid [35]. Ready remains external. Raw mode emits one flit per local 32-bit word. Compute-result mode emits four flits, each carrying one sign-extended 20-bit tile result in its low 32-bit payload; upper 12 payload bits must equal payload[19] sign extension. The receiver reconstructs the 80-bit packed result from four flits in tile order. Since the current ring has no transaction IDs, the sequencer permits one ring packet at a time and does not interleave descriptors. A packet is complete only after the final flit is accepted at the destination tile; all payload and control bits remain stable while stalled.

### 10.6 External DMA master contract

The DMA boundary is platform-neutral and uses 32-bit data beats:
- Read address channel: ar_valid/ar_ready, 62-bit IOVA, 5-bit burst_words (1–16). Read response: r_valid/r_ready, 32-bit data, r_last, r_error. Exactly one read burst may be outstanding.
- Write address channel: aw_valid/aw_ready, 62-bit IOVA, 5-bit burst_words (1–16). Write data: w_valid/w_ready, 32-bit data, w_last. Write response: b_valid/b_ready, b_error. Exactly one write burst may be outstanding.
- Addresses are 4-byte aligned; a burst may not cross a 4-KiB boundary. Responses are consumed exactly once. Any response error aborts the descriptor and reports a DMA error; no unacknowledged write is reported complete. Request address/length/data remain stable while valid && !ready.
- DMA requests are split into bursts of at most 16 words. No physical-address assumption, cache-coherency guarantee, AXI protocol claim or platform IOMMU implementation is implied; a platform adapter must implement the contract.
- Cancellation stops new bursts and drains any accepted response before retiring a failed/cancelled descriptor. No automatic retry.

### 10.7 Unified vector command/response contract

Softmax and RMSNorm wrappers expose a common command shell: cmd_valid, cmd_ready, cmd_opcode (0x04/0x05), cmd_length, operand addresses, result address; busy, done, error; and a single result-commit indication. Acceptance occurs only on cmd_valid && cmd_ready. cmd_ready is high only while idle; command fields remain stable until acceptance. After acceptance, the wrapper owns operand capture/read sequencing and output commit; done pulses for one cycle only after all result words have been committed. error pulses for one cycle on invalid engine input or arithmetic integrity failure and is fatal when raised after a descriptor has been accepted. The wrapper must be designed to complete within the fixed 512-cycle watchdog class for the maximum allowed lengths; the current iterative vector RTL is not thereby certified to meet this bound and must be reworked/validated before integration. Existing start/busy/done/error modules are primitive arithmetic engines, not yet compliant unified wrappers.

### 10.8 Descriptor queue and host submission compatibility

The v2 queue is four entries deep, each entry exactly 320 bits. Host submission is atomic: host_valid && host_ready captures all 320 bits on one rising edge; host_ready is low only when all four entries are occupied. command_valid/command_ready dequeue the complete 320-bit descriptor. The host must hold the entire descriptor stable while host_valid && !host_ready. Queue reset clears pointers/count/status, not SRAM. The queue accepts descriptor_version=2 only; v1 64-bit descriptors are unsupported on this port and must be rejected by the host software/driver before submission. There is no implicit zero-extension, truncation or indirect parameter record. Queue-side validation checks version, opcode, reserved flags, required/unused slot tags, alignment, overflow, opcode-specific lengths/scalars/tile masks, region permissions and pairwise overlap before enqueue. A rejected submission is not accepted and pulses host_error for one cycle; no engine side effect occurs.

### 10.9 Completion record and retirement contract

Every descriptor accepted into the execution queue produces exactly one 64-bit completion record. Completion output is completion_valid/completion_ready; the producer holds valid and all record bits stable until handshake. Record layout:

| Bits | Width | Field |
|---|---:|---|
| [15:0] | 16 | descriptor_tag |
| [23:16] | 8 | opcode |
| [25:24] | 2 | status: 0 success, 1 rejected after dequeue, 2 execution fault, 3 cancelled |
| [31:26] | 6 | error_code: 0 none, 1 collision, 2 timeout, 3 internal integrity, 4 DMA response, 5 engine error, 6 descriptor-local semantic rejection |
| [47:32] | 16 | completed_units in the opcode's declared length unit |
| [58:48] | 11 | fault_global_word_addr; zero unless error_code=1 |
| [60:59] | 2 | fault_bank; zero unless error_code=1 |
| [63:61] | 3 | fault_client_id; zero unless error_code=1 |

The completion FIFO is four entries deep. RETIRE waits for completion FIFO space; the completion record is enqueued once and never duplicated. A descriptor rejected at host submission by queue validation was never accepted and is reported by host_error, not by a completion record. A descriptor dequeued and rejected by sequencer semantic revalidation produces one status=1 record. A successful descriptor produces status=0 only after all required output writes/commits. An execution fatal produces status=2 for the active descriptor, preserves Rev 1.2 sticky first-fault diagnostics and enters sticky ERROR; queued but unissued descriptors are cancelled and do not receive success records. Reset clears control/queue/completion validity and first-fault metadata, not SRAM contents.

### 10.10 Watchdog, fault and FSM integration

Revision 1.2 §§9.1–9.6 remain normative and unchanged: the exact nine-state topology, first-fault-wins diagnostics, lowest-numbered collision-bank selection, fault codes, and fixed thresholds/counting semantics remain in force. The active execution watchdog starts on the first engine-acceptance edge and counts active execution edges until completion; RESOURCE_WAIT and RETIRE backpressure are not counted. Completion on the Nth threshold edge wins over timeout. The operation maximums in §10.3 and bounded DMA bursts are selected to fit the fixed watchdog classes; vector wrapper implementation must demonstrate that bound before it can be connected. Collision sampled during any active execution phase preempts normal progression and enters sticky ERROR on that edge.

### 10.11 Freeze and evidence status

**M11 contract revision 1.3 is FROZEN at the specification level** for the 320-bit descriptor, all eight opcode slot/length/scalar mappings, address-space tags, local SRAM translation/permissions, compute accumulation/egress, 80-bit ring serialization/deserialization, DMA channels, unified vector command/response, 320-bit queue/host compatibility, completion record/retirement, and Rev 1.2 watchdog/fault/FSM integration. This is an architectural contract freeze, not implementation completion. The queue RTL, golden model, vector wrappers, DMA, operation engines, autonomous sequencer and integrated top must each be implemented and tested against this contract. No autonomous sequencer, end-to-end top, physical bring-up or performance claim is made by this revision.

## 11. M11 contract revision 1.4 — full Bank-1 allocation approval (2026-12-05)

### 11.1 Owner-approved capacity amendment

Revision 1.4 supersedes only the Bank-1 working-region allocation in Revision 1.3. The owner explicitly approves use of the full physical/logical 2,048-byte Bank 1. The global 11-bit word-address mapping and four-bank physical organization do not change.

| Bank | Global word range | Byte aperture | Capacity | Purpose |
|---|---:|---:|---:|---|
| 0 | 0–511 | [0,2048) | 2,048 B | Weights and assigned weight image |
| 1 | 512–1023 | [2048,4096) | 2,048 B | Activation, ring, vector operands/results and staging |
| 2 | 1024–1535 | [4096,6144) | 2,048 B | K-cache |
| 3 | 1536–2047 | [6144,8192) | 2,048 B | V-cache |

Total local SRAM remains 8,192 bytes. Bank 0's assigned weight region remains [0,576); its remaining bytes remain reserved. Banks 2 and 3 retain their existing K/V token layouts. DMA, descriptor-v2's 320-bit wire format, address-space tags, host boundary, completion format, ring protocol, and Rev 1.2 watchdog/fault/FSM semantics are unchanged.

### 11.2 Bank-1 permissions and opcode spans

The permitted Bank-1 working region is now [2048,4096), exclusive end. All local spans must remain wholly within that range, be 4-byte aligned, pass 64-bit overflow checks, and obey opcode-specific non-overlap rules. The former [3072,4096) reserved subrange is released for validated Bank-1 operands and results; it is not an unrestricted host aperture.

At maximum SOFTMAX length N=256, the distinct spans require 1,024 B scores + 32 B mask + 128 B packed output = 1,184 B. A legal contiguous layout is scores [2048,3072), mask [3072,3104), output [3104,3232), leaving 864 B in Bank 1. RMSNORM at N=256 requires three distinct 128-B spans =384 B. These are descriptor/golden working-set calculations, not claims of measured physical utilization or operation latency.

### 11.3 Compatibility and verification

Revision 1.4 preserves every Revision 1.3 descriptor bit and opcode rule except the permitted Bank-1 upper bound. Previously valid Rev 1.3 descriptors remain valid. A descriptor using the newly released [3072,4096) range is valid only if all existing alignment, span, overflow, opcode and overlap checks pass. No bank remapping, KV-plane resizing, address aliasing, in-place exception or host KV-spill path is introduced.

The Python golden model and descriptor tests must enforce the full [2048,4096) Bank-1 region, 2,048-byte Bank-1 working capacity, maximum-length SOFTMAX/RMSNORM spans, and fail-closed rejection at or beyond the exclusive end. This contract amendment does not establish the vector wrapper's 512-cycle bound; that remains a separate mandatory RTL/Icarus gate.

**Revision 1.4 freeze status:** owner-approved and frozen at the specification level. Implementation and exact-head verification remain separate gates. PR #64 remains Draft/unmerged until the complete exact-head CI and M11.5 evidence are green.



## 12. M11 contract revision 1.5 — INT4 requantization, residual add and attention context-mix

**Status:** REVISION 1.5 SPECIFICATION PROPOSAL — extends Rev 1.4 without changing its descriptor wire layout, existing opcodes, Bank-1 permissions or watchdog policy. The three new opcodes and their golden semantics are frozen for Phase 1 only after exact-head Python CI passes; RTL implementation is a separate Phase 2 gate.

### 12.1 Compatibility invariants

1. The descriptor remains exactly 320 bits: the Rev 1.3/1.4 64-bit header and four 64-bit tagged byte-address slots are unchanged. Descriptor version remains 2.
2. Opcodes 0x01–0x08 retain every Rev 1.4 slot, scalar, length, address, overlap, completion and error meaning. A Rev 1.4 descriptor must encode and decode identically under Rev 1.5.
3. Bank-1 remains [2048,4096), exclusive end, and every local span remains 4-byte aligned, overflow-checked, region-contained and non-overlapping unless explicitly stated. No in-place operation is introduced.
4. The Rev 1.2 watchdog thresholds, counting edges, timeout cancellation, first-fault-wins behavior, nine-state FSM and completion semantics are unchanged. New operations receive no watchdog exemption; RTL must demonstrate compliance with the inherited 512-cycle vector-class limit before connection to the autonomous sequencer. This specification makes no cycle claim.
5. The opcode registry/golden accepts 0x01–0x0B only. 0x0C and all unassigned values remain fail-closed.

### 12.2 New opcode map

| Opcode | Name | Slot 0 | Slot 1 | Slot 2 | Slot 3 | Header fields | Length unit |
|---|---|---|---|---|---|---|---|
| 0x09 | REQUANTIZE_INT4 | Bank-1 signed accumulator words | Bank-1 16-byte quantization record | Bank-1 packed INT4 output | unused | tile_mask=0; op_arg0=accumulator format (0=signed-20 sign-extended to 32 bits, 1=signed-32); op_arg1=0 | accumulator elements, 1–256 |
| 0x0A | RESIDUAL_ADD_INT4 | Bank-1 packed INT4 lhs | Bank-1 packed INT4 rhs | Bank-1 packed INT4 output | unused | tile_mask=0; op_arg0=0; op_arg1=0 | INT4 lanes, 1–256 |
| 0x0B | ATTENTION_CONTEXT_MIX | Bank-1 packed INT4 probabilities | Bank-3 V-cache rows | Bank-1 packed INT4 context output | unused | tile_mask=0; op_arg0=feature_count (1–16); op_arg1=0 | key_count, 1–256 |

### 12.3 REQUANTIZE_INT4 — 0x09

- Slot 0 contains one signed 32-bit little-endian word per accumulator element. With op_arg0=0, each word must be a canonical sign-extension of a signed 20-bit value (bits [31:20] equal bit 19). With op_arg0=1, the entire word is interpreted as signed two's-complement 32-bit. No other format is accepted.
- Slot 1 points to one 16-byte local quantization record, aligned to four bytes. Record layout is: bytes [7:0] unsigned 64-bit multiplier (little-endian); byte 8 unsigned shift in [0,30]; byte 9 activation mode (0=none, 1=ReLU); bytes [15:10] reserved-zero. Multiplier values outside unsigned 64-bit are not representable by this hardware descriptor and must be rejected by the encoder/producer. This is an explicit descriptor-domain limit; the legacy Python host helper's arbitrary-precision integer domain is not silently claimed to be fully representable.
- Slot 2 contains ceil(length/8) 32-bit words of packed signed INT4 output. Lane 0 is the least-significant nibble; unused high lanes in the final word are zero.
- For each input accumulator a, compute p=a×multiplier using a full-precision signed 96-bit product; q is round-to-nearest with ties away from zero of p/2^shift. If activation mode is ReLU, replace q with max(0,q). Finally saturate to [-8,7]. No intermediate wrap, truncation or saturation is permitted.
- Slot spans are respectively 4×length, 16 and 4×ceil(length/8) bytes, all in Bank-1 and pairwise non-overlapping. Slots 0–2 are required local slots; slot 3 is all-zero.

### 12.4 RESIDUAL_ADD_INT4 — 0x0A

- Slots 0 and 1 each contain ceil(length/8) packed INT4 words. Slot 2 contains the same-sized packed output. Slot 3 is all-zero.
- For every lane i, output[i] = saturate_int4(lhs[i] + rhs[i]), with saturation to [-8,7]. There is no ReLU, rounding or scaling. Final-word padding lanes in both inputs are ignored and output padding lanes are zero.
- All three spans are in Bank-1, have size 4×ceil(length/8), and are pairwise non-overlapping. Header scalar fields and tile_mask are zero.

### 12.5 ATTENTION_CONTEXT_MIX — 0x0B

- Slot 0 contains ceil(key_count/8) packed INT4 words. Each probability lane must be in [0,7], and the complete vector must sum exactly to 7, matching the inherited M7/M8 largest-remainder softmax output.
- Slot 1 addresses Bank-3 V-cache rows. Each token row is exactly eight bytes (two 32-bit words) and stores 16 signed INT4 feature lanes, lane 0 in the least-significant nibble. Rows are contiguous in ascending token order. The accessed span is 8×key_count bytes and must remain in [6144,8192). This matches the existing two-word-per-token V-plane allocation; this opcode therefore supports 1–16 features per head, not an unbounded model width.
- op_arg0 is feature_count in [1,16]. For each feature f in [0,feature_count), compute the exact integer weighted sum s[f] = sum over k of probability[k]×V[k,f]. The accumulator is signed 16-bit; the proven range for key_count<=256, probability in [0,7], and V in [-8,7] is [-14336,12544]. Compute round_divide_away(s[f],7), ties away from zero, then saturate to signed INT4 [-8,7]. No intermediate saturation is permitted.
- Slot 2 contains ceil(feature_count/8) packed INT4 output words. Slots 0 and 2 are Bank-1 spans and must not overlap; slot 1 is Bank-3. Slot 3 is all-zero. tile_mask and op_arg1 are zero.
- M8 schedules one context-mix descriptor per head/query context vector. This operation implements the inherited Attn×V weighted reduction only; score generation, softmax, K/V append/prefix, RMSNorm, projections and FFN retain their separately specified operations. No full M8 end-to-end claim follows from adding this opcode.

### 12.6 Golden semantics and validation obligations

The Python golden must expose independent functions for accumulator requantization, saturating residual addition and attention context-mix. Descriptor encode/decode must validate exact opcode-specific tags, local regions, lengths, scalar values, reserved-zero fields, source representation, span arithmetic and pairwise non-overlap. Execution golden must reject malformed accumulator values, multiplier/shift/activation metadata, non-INT4 operands, probabilities outside [0,7], and probability vectors whose sum is not 7.

Adversarial tests must cover signed ties-away rounding, optional ReLU, both accumulator formats, signed-INT4 saturation, final-word packing/padding, residual underflow/overflow, context weighted-sum bounds, invalid probability vectors, every new descriptor round trip, overlap, wrong-bank spans, exclusive-end overflow, bad scalar fields, nonzero reserved bytes and unknown opcodes.

**Phase boundary:** Passing Python golden/descriptor tests and exact-head CI freezes the specification/golden layer only. It does not implement RTL, prove the 512-cycle limit, validate full M5.3/M6/M8 execution, establish zero host spill, or authorize Phase 2 automatically. Phase 2 remains separately gated by owner review of this exact Rev 1.5 commit.


## 13. M11 contract revision 1.5.1 — atomic 64-bit Bank-3 V-row interface (2026-12-05)

**Approval record:** The architectural owner approved a dedicated 64-bit Bank-3 V-row read capability. This Rev 1.5.1 amendment formalizes the interface required by opcode 0x0B. It supplements Rev 1.5; it does not change the 320-bit descriptor-v2 layout, the Rev 1.5 Python golden arithmetic, any Rev 1.4 opcode identity or semantics, the four-bank logical capacity, or the Bank-3 address bounds.

### 13.1 Preserved logical storage and backward compatibility

- Bank 3 remains the V-cache plane at byte addresses [6144,8192), exactly 2,048 bytes.
- It remains 256 contiguous token rows of exactly 8 bytes each. Token t begins at byte address 6144 + 8t, for t in [0,255].
- The corresponding Bank-3 logical 32-bit word offsets are 2t (low half) and 2t+1 (high half). The low half contains INT4 feature lanes 0–7; the high half contains lanes 8–15. Within each word, lane 0 is the least-significant nibble.
- Every existing 32-bit Bank-3 access retains its existing logical word address, data value, grant meaning, and synchronous behavior. An even word offset accesses the low 32-bit lane of row floor(offset/2); an odd offset accesses the high 32-bit lane. Existing KV append's two 32-bit beats and KV prefix's selected 32-bit half remain semantically unchanged.
- No address is added, removed, aliased, or renumbered. Bank-3 capacity, token indexing, 8-byte row stride, and the [6144,8192) bounds are unchanged.

### 13.2 Dedicated V-row read interface

The SRAM/KV wrapper exposes a dedicated Bank-3-only request/response interface with the following logical signals (exact RTL names may use the `vrow_` prefix consistently):

| Signal | Direction | Width | Contract |
|---|---|---:|---|
| `vrow_lock_req` | input | 1 | Level request to reserve Bank-3 service for one context-mix descriptor |
| `vrow_lock_grant` | output | 1 | One-cycle pulse acknowledging reservation acquisition |
| `vrow_lock_release` | input | 1 | Synchronous release after the final response has been consumed |
| `vrow_req` | input | 1 | Request one complete 8-byte V row while the reservation is active |
| `vrow_index` | input | 8 | Token-row index 0–255; stable until accepted |
| `vrow_ready` | output | 1 | High only while the reservation is active and a row request can be accepted |
| `vrow_valid` | output | 1 | One-cycle response-valid pulse for each accepted row request |
| `vrow_data` | output | 64 | Atomic row payload `{high_word, low_word}`; valid with `vrow_valid` |

- Reservation acquisition is synchronous. The requester holds `vrow_lock_req` until `vrow_lock_grant`; the grant pulse establishes exclusive Bank-3 service ownership. The requester then deasserts the lock request and may issue row reads.
- A row request is accepted on a rising edge when `vrow_req && vrow_ready`. The corresponding `vrow_valid` and `vrow_data` are registered and visible immediately after that edge (one synchronous read latency). Back-to-back row requests are permitted; one response is produced per accepted request in order.
- `vrow_index` identifies the token row, not a 32-bit word address. The physical/logical word pair is {2×vrow_index, 2×vrow_index+1}. No unaligned or half-row request exists on this interface.
- While `vrow_valid` is high, `vrow_data[31:0]` is the low word and `vrow_data[63:32]` is the high word. All 16 signed INT4 nibbles are returned together from the same token row and same sampled memory edge.
- `vrow_valid` is deasserted during reset and when no response is being returned. Reset clears arbitration/reservation/valid control only; it never resets SRAM contents. A reset during an operation cancels the reservation and the in-flight descriptor under the inherited sequencer reset policy.
- The requester must not release the reservation until it has observed and consumed the final `vrow_valid` response. The reservation is released synchronously by `vrow_lock_release`.

### 13.3 Bank-3 arbitration, reservation and collision policy

- Outside a reservation, the three legacy 32-bit Bank-3 read clients retain their existing identities and payloads: client 0 compute, client 1 KV prefix, client 2 DMA status/output. The new V-row reservation requester is read-arbitration client 3. Bank-3 read arbitration is round-robin across these four request classes; the existing client IDs 0–2 do not change. Under continuously asserted eligible read requests, a requester waits for at most three intervening successful Bank-3 read grants before its own grant.
- The existing two Bank-3 write clients retain their identities and round-robin behavior: client 0 KV append and client 1 DMA/Weight Load. No write-client ID or data/address packing changes.
- While `vrow_lock_req` is pending, new Bank-3 write grants are withheld so the V-cache snapshot cannot be modified while the reservation is being acquired. Existing read clients may continue to receive grants according to the four-way round-robin pointer until the V-row reservation wins.
- From `vrow_lock_grant` until `vrow_lock_release`, the V-row client owns exclusive Bank-3 service. All legacy Bank-3 32-bit read grants and all Bank-3 write grants are suppressed/backpressured; their requesters must hold request/address/data stable. The V-row client may receive one 64-bit row per cycle. Other banks continue to arbitrate independently and are not locked.
- The lock request is descriptor-scoped, not permanent. The context-mix engine releases it immediately after consuming the final row response and before descriptor retirement. Queue backpressure is required while Bank-3 clients are excluded; no request may be dropped.
- The V-row lock is granted only after the context-mix execution wrapper has validated that every requested token row is committed/valid in the KV token-valid metadata. The KV append controller must prevent acceptance of a new append while `vrow_lock_req` is asserted. An append already in progress may be paused by the Bank-3 write backpressure and resumes only after release; an invalid/in-progress token cannot be read as valid context data.
- The legacy same-bank/same-word read/write collision rule remains fail-closed for all unlocked 32-bit accesses: suppress both selected grants and assert the existing collision diagnostic. During the V-row reservation, Bank-3 writes are suppressed, so no read/write collision or device-specific read-during-write mode is possible on the atomic 64-bit read. A collision on another bank retains the existing global-fatal policy.
- The reservation does not expose V-cache contents to the host. It is an internal SRAM-to-engine datapath only.

### 13.4 Bank-3 implementation structure and synthesis obligations

- The logical Bank-3 organization is two 32-bit lanes per token row: a low-lane array and a high-lane array, each 256 rows deep. The 64-bit V-row response reads the same row index from both lanes in parallel.
- Legacy 32-bit word offset w maps to lane `w[0]` and row `w[8:1]`; lane 0 is low word and lane 1 is high word. A legacy write updates only the selected 32-bit lane. A V-row read returns both lanes atomically.
- This is a logical banking/interface definition, not proof of a particular FPGA primitive mapping, ASIC SRAM macro, area, timing, or power. Synthesis must report the inferred memories, read/write ports, resource mapping and any replication/multipumping. The 64-bit capability must not be described as a free widening of a single 32-bit physical read port.
- The implementation must preserve the legacy 32-bit interface behavior and prove that both halves of a row are from the same token index and sampled edge. Tests must cover even/odd legacy word mapping, atomic 64-bit readback, back-to-back rows, lock acquisition/release, read-client fairness outside the lock, write backpressure during pending/active lock, reset, and no dropped requests.

### 13.5 Opcode 0x0B watchdog budget and required datapath parallelism

The watchdog remains exactly 512 cycles for opcode 0x0B. The new port is necessary but is not, by itself, evidence that the end-to-end bound has passed. The RTL implementation must satisfy all of the following:

1. The context-mix engine uses 16 parallel signed INT4 multiply-accumulate lanes (one per feature position) so one accepted 64-bit V row updates all requested feature accumulators in one cycle. Lanes at indices greater than or equal to feature_count are masked.
2. The packed probability vector (at most 32 32-bit words for 256 keys) is staged internally before the Bank-3 row stream. Bank-1's existing three-client round-robin read arbitration bounds each probability-word request to at most three successful-grant slots. The synchronous response then requires one capture edge in the current non-overlapped prefetch controller, so 32 words are budgeted at 32 × (3 + 1) = 128 cycles under continuous contention.
3. Bank-3 reservation acquisition is bounded by at most three intervening successful read grants. Once acquired, 256 rows require exactly 256 accepted 64-bit row reads at one row per cycle, with one-cycle synchronous response latency and no interleaving.
4. The maximum output is two 32-bit Bank-1 words for 16 features. The existing two-client Bank-1 write arbitration bounds those two grants to at most four successful-grant slots under continuous contention.
5. The implementation must bound setup, accumulator initialization, pipeline fill/drain, reservation release and retirement overhead to no more than 16 additional cycles beyond the above memory-service bounds.

The conservative contract budget is therefore 128 + 3 + 256 + 4 + 16 = 407 cycles, below the unchanged 512-cycle watchdog with 105 cycles of analytical margin. This is an architectural worst-case budget under the stated arbitration and parallel-datapath assumptions, not a measured result or a completed proof. RTL simulation must log the actual acceptance-to-retirement count for key_count 1, representative intermediate lengths, and 256; all must be <=512. The watchdog starts at the descriptor-to-engine acceptance edge and completion on the 512th edge retains the inherited completion-wins-over-timeout rule.

### 13.6 Opcode 0x0B address and token-valid constraints

- Slot 1 remains a local Bank-3 byte address. It must be 8-byte aligned and equal to 6144 + 8×base_token_index. The complete span is 8×key_count bytes and must remain within [6144,8192); key_count is 1–256.
- Row k is read from token index base_token_index+k in ascending order. The complete token range must be committed/valid before the reservation is granted. No partially appended, aborted, invalidated or out-of-range token may be consumed.
- The existing probability, feature-count, signed weighted-sum, divide-by-seven ties-away and INT4 saturation semantics in Rev 1.5 §12.5 remain unchanged. No host KV read, KV copy, intermediate host spill or host-visible V-row payload is permitted.

### 13.7 Compatibility and verification status

- Rev 1.4 opcodes 0x01–0x08 and all their descriptor slot maps, address semantics, arithmetic, completion behavior and existing 32-bit SRAM client interfaces are unchanged.
- The 320-bit descriptor-v2 layout and Rev 1.5 opcodes 0x09–0x0B are unchanged except for the stricter 8-byte alignment and valid-token requirements for the 0x0B V-row span, which formalize the existing 8-byte/token layout.
- Rev 1.5 Python golden arithmetic is unchanged. The 64-bit read interface changes only the RTL memory access mechanism, not the reference arithmetic.
- This revision freezes the interface and its analytic cycle budget. It does not claim RTL implementation, synthesis mapping, Icarus regression, watchdog measurement, exact-head CI, full M5.3/M6/M8 execution or hardware validation. Those remain Phase 2A/2B gates as separately authorized.


### 13.8 Rev 1.5.1 non-context opcode pipeline budgets

The 512-cycle execution class also applies to 0x09 and 0x0A. The implementation uses the following schedule bounds under the inherited single-command sequencer dispatch (no other descriptor engine is active concurrently):

- **0x09 REQUANTIZE_INT4, length 256:** four quantization-record reads use eight request/capture cycles; 256 accumulator reads are pipelined at one grant per cycle, with one response-drain edge per packed output word (32 cycles); 32 output-word commits require at most 64 grant slots under two-client Bank-1 write round robin; allow 16 cycles for setup, pipeline and retirement. Analytical bound: 8 + 256 + 32 + 64 + 16 = **376 cycles**.
- **0x0A RESIDUAL_ADD_INT4, length 256:** 32 packed words from each input are read sequentially (64 requests × 2 request/capture cycles = 128 cycles); 32 output-word commits require at most 64 grant slots; allow 16 cycles for setup and retirement. Analytical bound: 128 + 64 + 16 = **208 cycles**.
- These are schedule calculations, not measured RTL results. The single-command assumption must remain true in top-level integration; any future concurrent engine dispatch or additional Bank-1 requester must trigger a renewed arbitration/watchdog analysis. Icarus acceptance-to-retirement logs and the unchanged 512-cycle assertion remain mandatory.


## 14. M11 contract revision 1.5.2 — autonomous score, head slicing and ring staging

**Approval record:** The architectural owner approved Contract Revision 1.5.2 and the three datapath amendments on 2026-12-06 UTC. This revision supplements Rev 1.5.1. The descriptor remains exactly 320 bits, version 2, with the same header and four 64-bit address slots. The 512-cycle watchdog, Rev 1.4 opcode meanings 0x01–0x08, Rev 1.5.1 atomic Bank-3 V-row reservation contract, bank capacities, and existing descriptor-tag semantics are preserved.

### 14.1 Exact 320-bit descriptor layout — unchanged wire format

| Bits | Width | Field | Revision 1.5.2 meaning |
|---|---:|---|---|
| [7:0] | 8 | opcode | Existing registry |
| [15:8] | 8 | version | 2 |
| [19:16] | 4 | tile_mask | Existing tile selection |
| [35:20] | 16 | length | Operation-specific count |
| [43:36] | 8 | op_arg0 | Operation-specific scalar |
| [44] | 1 | op_arg1 | Operation-specific mode/offset bit |
| [60:45] | 16 | descriptor_tag | Unchanged opaque completion tag |
| [63:61] | 3 | flags | Reserved zero except the 0x0B feature-offset extension below |
| [127:64] | 64 | slot0 | Address-space tag [63:62], byte address [61:0] |
| [191:128] | 64 | slot1 | Same |
| [255:192] | 64 | slot2 | Same |
| [319:256] | 64 | slot3 | Same |

All addresses are byte addresses. Local Bank-1, Bank-2 and Bank-3 ranges remain [2048,4096), [4096,6144), and [6144,8192), respectively. Address-space tags retain their Rev 1.3 meanings. Descriptor version stays 2; no field is widened, moved, or removed.

### 14.2 Opcode 0x02 COMPUTE — autonomous Q·K score mode

The legacy MLP COMPUTE descriptor is unchanged: op_arg1=0, op_arg0=0, slot0=Bank-0 weights, slot1=Bank-1 activations, slot2=Bank-1 result, slot3 zero.

The new Q·K mode is selected only when opcode=0x02 and op_arg1=1:
- op_arg0[7:4] = feature_offset (0–15).
- op_arg0[3:0] = feature_count_minus_one (0–15), so feature_count is 1–16.
- length = key_count (1–256).
- slot0 = local Bank-1 query vector base; exactly 8 bytes contain 16 signed INT4 lanes.
- slot1 = local Bank-2 K-cache base; exactly 8×key_count bytes contain consecutive 16-feature signed-INT4 token rows.
- slot2 = local Bank-1 score output base; exactly 4×key_count bytes contain signed 32-bit scores in ascending key order.
- slot3 = local Bank-1 4-byte score-control record: byte 0 is score_shift in [0,30]; bytes 1–3 must be zero.
- feature_offset + feature_count must be <=16. Q and K rows use the same selected feature slice. All local spans must be in their named bank regions; Bank-1 Q, score output and control spans must not overlap.
- For each key row, compute the unbounded mathematical signed dot product over the selected INT4 slice, scale exactly as M8: denom_q8=isqrt(feature_count<<16), scaled=round_divide_away(raw<<8,denom_q8), score=round_shift_away(scaled,score_shift). Store the signed score as a 32-bit two's-complement value. No Python wrap or saturation is permitted.
- The operation is an internal SRAM-to-SRAM/compute datapath. Q, K or score payloads must not cross the host boundary. One key score per accepted service cycle is the required throughput target; the descriptor watchdog remains 512 cycles. Actual acceptance-to-retirement timing must be measured in RTL before claiming the bound.

### 14.3 Opcode 0x0B ATTENTION_CONTEXT_MIX — head-specific feature slice

- op_arg0 remains feature_count (1–16).
- The 4-bit feature_offset is encoded as {flags[2:0], op_arg1}; numeric value = (flags << 1) | op_arg1, range 0–15.
- feature_offset + feature_count must be <=16.
- slot0 probabilities, slot1 Bank-3 V-row span, slot2 output and slot3 zero retain their Rev 1.5.1 meanings and address bounds.
- For each output lane j in [0,feature_count), consume V lane feature_offset+j. Probability quantization, signed weighted accumulation, divide-by-seven ties-away rounding and INT4 saturation are bit-identical to Rev 1.5.1.
- For old Rev 1.5/1.5.1 descriptors, op_arg1=0 and flags=0, so feature_offset=0 and behavior is unchanged. Only opcode 0x0B interprets these four bits; all other opcodes continue to require flags=0 and retain their prior op_arg1 meanings.

### 14.4 Opcode 0x03 RING_TRANSFER — Bank-1 activation staging mode

Legacy ring transfer remains unchanged when slot1=(LOCAL,0): slot0 is the source Bank-1 span, op_arg0 is destination tile ID, op_arg1 retains the legacy compute-result selector, and slots2/3 are zero.

The new activation-staging form is selected when opcode=0x03, op_arg1=0, and slot1 is nonzero:
- tile_mask identifies exactly one source tile; op_arg0 is the destination tile ID 0–3.
- length is the number of 32-bit activation words (1–256).
- slot0 is the source tile's Bank-1 byte base; slot1 is the destination tile's Bank-1 byte base; both spans are length×4 bytes and remain within Bank-1 [2048,4096).
- slots2 and 3 are zero. Source and destination addresses may be numerically equal because they belong to distinct tile-local Bank-1 memories.
- Each flit carries one 32-bit word plus destination tile ID and last marker. The receiver writes the payload into the destination tile's Bank-1 word at slot1 + 4×word_index only on a valid/ready handshake. Backpressure holds the complete flit stable; each accepted word is written exactly once and in order. Completion occurs only after the final destination Bank-1 write commits.
- This path is on-chip. It is not host DMA and may not use host intermediate-activation buffers.

### 14.5 Compatibility, watchdog and verification boundary

- Descriptor version, total width, field positions, four slot encodings, descriptor_tag, and opcode identities are unchanged.
- Rev 1.4 opcodes 0x01–0x08 retain all legacy behavior unless the exact new mode selector above is asserted for opcode 0x02 or 0x03. Old descriptors select legacy behavior by their existing zero-valued mode fields and zero slot1.
- Rev 1.5.1 opcode 0x0B descriptors remain feature_offset=0 by construction and remain bit-exact.
- No change is made to the 512-cycle watchdog or completion-wins-on-terminal-edge policy. The new Q·K and ring staging modes must each demonstrate <=512 cycles for every supported descriptor length; 0x0B remains subject to its separately frozen 407-cycle analytical budget and <=512 measured RTL gate.
- Specification/golden completion does not establish RTL implementation, SAT proof, host-boundary accounting, exact-head CI, full M5.3/M6/M8 inference, or hardware behavior. Those are separate acceptance gates.


### 14.6 Bank-2 atomic K-row read interface required by QK_SCORE

The QK_SCORE mode consumes one complete 8-byte K row per key. Reading the two legacy 32-bit Bank-2 words sequentially would require 512 word-read cycles at key_count=256 before setup, compute and score commits, and therefore cannot satisfy the unchanged 512-cycle watchdog. Revision 1.5.2 consequently adds a dedicated atomic Bank-2 K-row interface, structurally analogous to the Rev 1.5.1 Bank-3 V-row interface.

| Signal | Direction | Width | Contract |
|---|---|---:|---|
| krow_lock_req | input | 1 | Level request to reserve Bank-2 K-cache service for one QK_SCORE descriptor |
| krow_lock_grant | output | 1 | One-cycle synchronous reservation acknowledgement |
| krow_lock_release | input | 1 | Release after final K response is consumed |
| krow_req | input | 1 | Request one complete K row while reserved |
| krow_index | input | 8 | Token-row index 0–255 |
| krow_ready | output | 1 | High only while reservation is active and row request can be accepted |
| krow_valid | output | 1 | One-cycle response-valid pulse |
| krow_data | output | 64 | Atomic {high_word,low_word} for one token row |

- Bank 2 remains the K-cache plane at [4096,6144), 256 rows × 8 bytes. Token t maps to 32-bit word offsets 2t (low) and 2t+1 (high); lane 0 is the least-significant INT4 nibble.
- Legacy 32-bit Bank-2 read/write addresses, data, client IDs and synchronous behavior remain unchanged. The atomic row port is internal only and does not expose data to the host.
- Reservation acquisition must be bounded by at most three intervening successful Bank-2 legacy read grants. While pending, new Bank-2 writes are backpressured. While active, legacy Bank-2 read/write grants are suppressed; requests remain stable. Other banks arbitrate independently.
- A K row is valid only when the corresponding KV token-valid metadata is committed. The QK_SCORE wrapper validates the complete requested key range before requesting the reservation. No partially appended, aborted or invalidated token may be read.
- One accepted row per cycle is required. The 16-lane signed INT4 dot product, inherited M8 scale/round sequence, and one 32-bit score write are pipelined at one key per cycle. The engine releases the lock only after consuming the final response.
- The conservative 256-key budget is: Q row (two Bank-1 word reads) + control record (one Bank-1 word read) + K-row lock (at most three intervening grants) + 256 K-row requests/responses + 256 score writes, with the score pipeline overlapped with K-row service. The implementation must prove a <=512 acceptance-to-retirement bound by cycle-accurate Icarus regression; this arithmetic schedule is a target, not a measured result.
- The K-row read must be included in synthesis resource reporting. Do not claim a free 64-bit read port or a particular DP16KD mapping.


## 15. M11 contract revision 1.5.3 — owner-approved closed-loop workload composition

**Approval record:** The architectural owner approved Revision 1.5.3 on 2026-12-07 UTC to close the four M11.5 Phase 2B integration gaps. This section supplements Rev 1.5.2. It does not change the 320-bit descriptor width/version, field positions, opcode identities, bank capacities, address-space tags, arithmetic/rounding definitions, atomic 64-bit K/V row reservation interfaces, descriptor-tag semantics, or 512-cycle per-descriptor watchdog. These amendments define integrated behavior and acceptance boundaries; they do not themselves establish RTL implementation or validation.

### 15.1 Descriptor-chain execution model

1. The sequencer remains single-command dispatch: descriptor D(n+1) may be accepted into the queue while D(n) executes, but it may not issue until D(n) has completed successfully and all SRAM writes/reservations belonging to D(n) have retired.
2. A producer destination span may be used as a consumer source span only when both refer to the same physical tile-local Bank-1 address space and the producer completion record has been retired. No host DMA read/write may be inserted between those descriptors except WEIGHT_LOAD before inference and OUTPUT_WRITEBACK for final output.
3. Every descriptor has its own tag and completion. A failed descriptor aborts the chain: no dependent descriptor may issue, no partial output is advertised as valid, and the sequencer reports the original failing opcode/tag.
4. All local spans remain disjoint within an operation as required by opcode validation. Across operations, intentional producer-output/consumer-input aliasing is allowed only after producer completion; no simultaneous read/write alias is implied.
5. The unchanged 512-cycle watchdog applies to each descriptor individually. Workload cycle totals are sums of measured descriptor acceptance-to-retirement intervals and explicit handoff cycles; analytical estimates are not measured receipts.

### 15.2 Ring receive to Bank-1 staging

The Rev 1.5.2 opcode 0x03 activation-staging descriptor is normative. Receive-side completion is clarified:

- The destination tile's Bank-1 write client is internal, not host/DMA. A receive flit is consumed only on valid-and-ready; payload, destination and last remain stable under backpressure.
- The receiver derives the destination word address from slot1 plus four times the accepted-word index. It issues exactly one Bank-1 write per accepted flit, preserves order, and increments the index only on the write grant.
- done may assert only after the final write grant. An unexpected last index, wrong destination, duplicate terminal flit, address overflow or aborted transfer fails closed.
- The following COMPUTE descriptor reads the staged span through the normal Bank-1 compute operand interface. tile_ingress is a fabric handshake, not a substitute for SRAM commit.
- Acceptance requires a ring-stall regression proving stable flit fields and exactly-once writes, plus an end-to-end test where changing a ring-transferred activation changes the downstream compute result.

### 15.3 M5.3/M6 on-chip layer chaining

- Each layer follows COMPUTE then REQUANTIZE_INT4. The packed INT4 output span of opcode 0x09 is the activation input span of the next layer's opcode 0x02 legacy MLP descriptor. The parameter record and arithmetic remain those of Rev 1.5.1/1.5.2; multiplier, shift, ReLU selection, signed accumulator interpretation, ties-away rounding and INT4 saturation are not redefined.
- A layer wider than the four result lanes of one compute descriptor is tiled by output-channel descriptors. Tile completion is a prerequisite for the corresponding packed activation span to be marked complete. Ring staging is used only when the topology requires replication to another tile; it is not an external-memory copy.
- M5.3 is the complete signed-INT4 8→8→4 program; M6 is the complete signed-INT4 10→5→3 program. Tests initialize weights/parameters before inference, execute every layer and tile, compare every intermediate packed activation and final output against an independent Python golden, and count all host-boundary handshakes.
- During inference, allowed host-boundary traffic is zero for intermediate activation payloads and zero for KV payloads. Initialization preload and final output egress are separately classified, not counted as intermediate spill.

### 15.4 M8 descriptor-chain schedule and head slicing

For each token and each head, the required logical order is:
1. Q/K/V projection COMPUTE descriptors, with local layer requantization as required;
2. KV_APPEND for the token's K/V rows, followed by committed-token visibility;
3. QK_SCORE using that head's query feature slice and the Bank-2 atomic K-row interface;
4. SOFTMAX over the causal score prefix;
5. ATTENTION_CONTEXT_MIX using the same head's probability vector, Bank-3 atomic V-row interface and that head's feature offset;
6. head-output concatenation/projection and RESIDUAL_ADD_INT4;
7. RMSNORM;
8. first FFN projection, REQUANTIZE_INT4, second FFN projection, REQUANTIZE_INT4, and the final residual/normalization operation required by the frozen M8 golden.

Head 0 and head 1 use disjoint feature slices. Opcode 0x0B feature offset is the Rev 1.5.2 encoding (flags << 1) | op_arg1; selected V features must match the Q/K head slice. The two heads may not reuse the wrong probability vector or feature slice. Causal prefix bounds derive from committed token metadata; no uncommitted token is visible.

The descriptor list must be generated from existing M8 golden layer/head parameters, not hand-authored constants that diverge from the golden. KV rows remain resident in Bank 2/3. No host KV read/write, KV spill or host intermediate activation transfer is permitted between token steps.

### 15.5 Host-boundary accounting and integrated formal obligations

The top-level verification interface shall maintain independent 64-bit saturating counters for:
- external DMA read-address handshakes and read-data bytes;
- external DMA write-address handshakes and write-data bytes;
- initialization preload bytes;
- final OUTPUT_WRITEBACK egress bytes;
- forbidden inference-time intermediate activation bytes;
- forbidden inference-time KV bytes.

Counters are driven only by actual ready/valid handshakes, not descriptor intent or expected byte counts. Counter overflow is a verification failure. Initialization and final egress are classified separately; the two forbidden counters must remain exactly zero for every inference workload, especially M8 sequence length 256. The harness distinguishes preload/egress phases from the inference window and fails if a host transaction occurs in the forbidden window.

Bounded Yosys SAT harnesses shall cover, at minimum:
- no accepted Bank-1 ring flit is lost, duplicated, reordered or written outside its declared destination span within the bounded transfer window;
- downstream compute cannot observe a destination word before its ring write grant;
- no same-address Bank-1 read/write collision is accepted;
- producer/consumer dependency prevents consumer issue before producer completion;
- Bank-2/Bank-3 atomic row reservations are exclusive and expose only committed token rows;
- no forbidden host DMA request is asserted during the inference window;
- watchdog and completion/fault transitions remain bounded and fail closed.

Each proof publishes its exact top module, clock/reset assumptions, bounded depth, constrained and unconstrained inputs, and solver result. A bounded proof is not an unbounded correctness proof and must be labelled accordingly.

### 15.6 Required Phase 2B acceptance matrix

- M5.3 complete 8→8→4 and M6 complete 10→5→3: independent golden comparison for all intermediate layers, all output-channel tiles, ring replication where used, and final output.
- M8: full two-head Q/K/V, causal KV append/prefix, QK score, Softmax, Attn×V, residual, RMSNorm and two-layer FFN at sequence lengths 10, 64 and 256.
- Every workload reports per-descriptor cycles, total cycles, exact source commit, descriptor-program hash, golden-output hash, SRAM/KV occupancy, allowed initialization/final-egress bytes and forbidden intermediate/KV byte counters.
- Sequence-256 acceptance requires exactly zero forbidden intermediate activation bytes and exactly zero forbidden KV bytes.
- All Icarus, Python and Yosys results remain PENDING_LOCAL_EXECUTION until run locally against the exact branch head. No CI workflow may be triggered under the current owner instruction.

### 15.7 Revision status and compatibility

Rev 1.5.3 is an owner-approved architectural contract amendment. Existing Rev 1.5.2 descriptor encodings and arithmetic primitives remain normative. Implementation is incomplete until the ring receiver is connected to Bank-1 write arbitration, complete layer/attention descriptor programs are generated and executed through the top-level sequencer, counters and SAT harnesses are integrated, and the full acceptance matrix passes. No full-workload, zero-spill, formal, synthesis, board or cloud-FPGA pass is claimed by this specification alone.


## 16. Revision 1.5.4 owner-approved amendment — M8 input ingress and context assembly

**Authority:** Owner architectural approval recorded 2026-12-06. This amendment is additive to Revision 1.5.3. It does not relax the prohibition on host transfer of intermediate activations or KV state.

### 16.1 INPUT_TOKEN_LOAD (opcode 0x0C)

- Opcode `0x0C` is `INPUT_TOKEN_LOAD`, a host-to-Bank-1 ingress operation for raw model input tokens only.
- Slot 0 is the external IOVA source; slot 1 is the Bank-1 destination byte address. Slots 2 and 3 are zero.
- Length is a count of 32-bit words. The transfer is bounded to Bank-1 [2048, 4096), aligned to four bytes, and cannot overlap a descriptor's active working-set spans.
- `INPUT_TOKEN_LOAD` is the only post-initialization host-to-Bank-1 ingress operation. It is distinct from `WEIGHT_LOAD` (Bank 0) and `OUTPUT_WRITEBACK` (final output egress).
- Add a dedicated saturating `host_allowed_input_ingress_bytes` counter. Increment it only for accepted DMA read-data handshakes while the active opcode is 0x0C. It is not included in, and must not be conflated with, `host_forbidden_intermediate_bytes` or `host_forbidden_kv_bytes`.
- The raw input ingress counter is an allowed-input receipt, not a zero-spill exemption for any later intermediate or KV transfer. Intermediate activation and KV host traffic remain forbidden and must remain exactly zero at sequence length 256.
- A descriptor program must schedule input loads in bounded tiles so Bank-1 retains space for scores, masks, probabilities, query/context and FFN working data. It must not assume that the full 256-token input tensor and the working set coexist in Bank 1.

### 16.2 ATTENTION_CONTEXT_MIX feature-offset semantics

- For opcode `0x0B`, `op_arg0[3:0]` encodes feature_count minus one; `op_arg0[7:4]` and `op_arg1` together encode the four-bit feature_offset.
- V-row feature lane `i` is selected from Bank-3 lane `feature_offset + i`.
- The resulting INT4 context values are placed at global feature indices `feature_offset + i` in the contiguous Bank-1 context vector.
- Context output assembly is a Bank-1 read-modify-write: read the destination 32-bit word, replace only nibbles belonging to this head's feature interval, preserve all other nibbles, then write the merged word. Head descriptors must execute serially against the same context vector; the second head must preserve the first head's lanes.
- Descriptor queue validation computes the context output span through `feature_offset + feature_count`, not feature_count alone. The full resulting context vector must fit in Bank 1 and must not overlap the probability, QK-score, K/V scratch or other live spans.
- A multi-head context vector is not accepted as complete until every head's feature interval has been assembled. Subsequent RESIDUAL_ADD_INT4 and RMSNORM descriptors consume the contiguous merged vector.

### 16.3 Acceptance and evidence

- M8 top-level acceptance requires closed-loop descriptor execution at sequence lengths 10, 64 and 256; exact comparison with the local-KV integer golden; and zero `host_forbidden_intermediate_bytes` and `host_forbidden_kv_bytes` at every sequence length, especially 256.
- The dedicated allowed-input ingress counter must equal the actual accepted raw-input DMA read-data bytes; it must not be used as a proxy for, or added to, either forbidden counter.
- All unexecuted Python, Icarus, Yosys, synthesis, place-and-route and board checks remain `PENDING_LOCAL_EXECUTION`. Source-level implementation or authored testbenches are not execution receipts.


## 17. M11 contract revision 1.5.5 — Bank-1 INT4 feature-vector assembly

**Approval record:** Architectural owner approval received 2026-12-06. This amendment adds descriptor opcode `0x0D`, `INT4_FEATURE_ASSEMBLE`, without changing the 320-bit descriptor wire layout.

- `length[35:20]` is the feature count, 1..16.
- `tile_mask[19:16]` carries the source INT4 feature offset, 0..15.
- `op_arg0[15:8]` carries the destination INT4 feature offset, 0..15.
- `op_arg1` and `flags[63:61]` are zero.
- Slot 0 is a 4-byte-aligned Bank-1 source byte address; slot 1 is a 4-byte-aligned Bank-1 destination byte address; slots 2 and 3 are zero.
- Source and destination spans are each `ceil((feature_offset + length)/8) * 4` bytes. Both spans must remain within Bank 1's 2,048..4,096 byte working region and must not overlap.
- The engine copies exactly `length` signed INT4 nibbles from source_feature_offset+i to destination_feature_offset+i. It preserves all destination nibbles outside that interval by synchronous destination-word read-modify-write. It does not modify the source.
- Each feature is committed only after the destination Bank-1 write grant. Backpressure holds the current operation and address stable; completion is asserted only after the final feature write grant.
- This operation is an on-chip Bank-1 transformation. It must not issue host DMA and does not relax the zero-intermediate/zero-KV spill boundary.
- Destination ranges from separate descriptors may intentionally populate disjoint feature intervals of the same packed output vector. Within one descriptor, source and destination byte spans must be disjoint. Software compilers must reject overlapping destination feature intervals within one logical assembly program unless an explicit overwrite is intended and documented.

This is a normative descriptor/operation contract. RTL implementation, standalone Icarus validation, full M8 execution, formal verification, synthesis and hardware behavior remain separate evidence gates.

## 18. M11 contract revision 1.5.6 — causal all-valid in-place SOFTMAX

**Approval record:** Architectural owner approval received 2026-12-07. The 320-bit descriptor layout is unchanged. SOFTMAX opcode 0x04 retains its masked mode (op_arg1=0) and adds implicit-causal-all-valid mode (op_arg1=1). In the new mode, the descriptor is valid only when QK_SCORE has already produced exactly the causal committed-prefix score vector; slot 0 is the Bank-1 score base, slot 1 is all-zero (no external mask), and slot 2 is exactly the same Bank-1 base as slot 0. The score vector is fully captured into the vector engine's internal score register before the first output write; therefore packed probability output may safely overwrite the beginning of the original score span. The output occupies ceil(length/8)*4 bytes at the same base. The vector engine initializes its internal allowed mask to all ones, skips external mask reads, computes probabilities from the captured score register, then writes packed probabilities in place. op_arg1=1 is rejected for RMSNORM and all other opcodes. Masked SOFTMAX behavior remains unchanged and continues to require three disjoint spans. Queue and vector-wrapper validation independently enforce exact same-base aliasing, zero mask slot, Bank-1 bounds and output bounds; arbitrary partial overlaps are forbidden. This removes the redundant external mask allocation only when upstream QK_SCORE prefix bounds are guaranteed by the compiled descriptor program; it does not itself prove the complete M8 schedule fits Bank 1. The compiler must still perform aggregate liveness analysis against the 1,024-byte Bank-1 allocation. All unexecuted tests and proofs remain PENDING_LOCAL_EXECUTION.

## 19. Rev 1.5.7 — bounded direct QK_SCORE → SOFTMAX stream (owner-approved; specification freeze)

**Approval:** The architectural owner approved a bounded internal ready/valid score stream. The purpose is to remove the 1,024-byte sequence-256 QK score vector from Bank 1 while preserving the existing standalone QK_SCORE and standalone SOFTMAX descriptor modes.

### 19.1 Fused descriptor and compatibility

- Reserve opcode `0x0E` as `QK_SOFTMAX_STREAM`. It is a fused execution transaction: QK_SCORE produces the causal-prefix score stream and SOFTMAX consumes that stream without a Bank-1 score-vector write/read.
- The 320-bit descriptor retains the existing version-2 header and four 64-bit slots. `op_arg1=1` is required; `op_arg0[7:4]` is the feature offset and `op_arg0[3:0]+1` is the feature count, as in QK_SCORE. `length` is the causal-prefix key count (1..256); `tile_mask` must be nonzero; reserved flags remain zero.
- Slot 0: 8-byte Bank-1 query vector (two 32-bit words).
- Slot 1: Bank-2 K-row base, 8-byte aligned, with `length` committed 64-bit rows.
- Slot 2: Bank-1 packed INT4 probability output, `ceil(length/8)*4` bytes.
- Slot 3: 4-byte Bank-1 score-control record. Its shift field and reserved bits retain the existing QK_SCORE validation.
- All Bank-1 spans must lie inside the 1,024-byte compiler working allocation `[2048,3072)`; query, output and control spans must be pairwise disjoint. Slot 1 must lie within Bank 2 and every requested K row must be committed before the QK reservation is acquired.
- Existing opcode `0x02` QK_SCORE-to-Bank-1 behavior is unchanged. Existing opcode `0x04` masked and Rev 1.5.6 implicit-causal in-place SOFTMAX behavior is unchanged. Opcode `0x0E` is the only fused streaming mode; it does not reinterpret old descriptors.

### 19.2 Internal ready/valid protocol

- QK_SCORE is the sole producer; SOFTMAX is the sole consumer. Signals are `score_stream_valid`, `score_stream_ready`, `score_stream_data[31:0]`, and `score_stream_last`.
- A score transfers exactly on a rising edge where `valid && ready`. The producer must hold valid, data and last stable while valid is high and ready is low. No score may be dropped, duplicated, reordered, or accepted more than once.
- Scores are emitted in strictly increasing causal key index order, beginning at key 0 and ending at key `length-1`. The stream contains exactly `length` signed 32-bit QK score words. The final transfer asserts `last`; no earlier transfer may assert it.
- The consumer is permitted to backpressure. The producer uses a bounded two-entry score FIFO and must stop issuing additional K-row requests when accepting another returned row could overflow that FIFO. It must not overwrite an unconsumed score.
- The consumer captures each accepted word into its internal score register array. It may start the unchanged integer Softmax core only after exactly `length` words have been captured and the correctly positioned `last` handshake has occurred. It uses the existing all-valid mask semantics; causal masking is already enforced by the K-row prefix bounds.
- The fused transaction retires only after the producer has transferred the final score, the consumer has completed integer Softmax, all packed probability writes have been granted, and the QK K-row reservation has been released. A producer/consumer count mismatch, early/missing `last`, invalid committed-token range, or internal protocol violation fails the fused transaction and raises its operation error. Reset clears stream state and both sides' in-flight valid state.
- Completion is exactly once at the existing sequencer completion boundary. A completion for opcode `0x0E` represents completion of both QK_SCORE and SOFTMAX, not merely stream production.

### 19.3 Arithmetic and system boundaries

- The score arithmetic, integer approximation, rounding, saturation behavior and probability allocation remain bit-identical to the existing QK_SCORE and integer SOFTMAX golden models. The stream transports the exact signed 32-bit QK result; it does not quantize or transform scores.
- The K-row prefix is validated against committed Bank-2 metadata before lock acquisition. No future/uncommitted token is visible. K rows are requested and emitted in ascending token order.
- The stream is internal RTL wiring only. It is not a DMA channel, host port, host buffer, Bank-1 intermediate allocation, or host-visible KV path.
- The existing zero-host-intermediate and zero-host-KV requirements remain unchanged. The host-boundary counters must remain zero for forbidden intermediate and KV bytes in successful fused M8 inference.
- This amendment does not claim that the full M8 two-head context/FFN schedule fits Bank 1. The compiler must prove aggregate liveness within the 1,024-byte Bank-1 allocation, including Q/K/V staging, per-head context accumulation, residual and RMSNorm/FFN scratch. A successful Softmax stream alone is not proof of full-block fit.

### 19.4 Verification obligations

- Golden descriptor tests must accept valid opcode `0x0E` descriptors and reject invalid alignment, span overflow, Bank-1 over-allocation, overlapping query/output/control spans, uncommitted K ranges and malformed header fields.
- A standalone Icarus stream regression must force consumer stalls and prove stable producer payload, exactly-once ordered delivery, exact `last` placement, no FIFO overflow/underflow, arithmetic equivalence, completion only after Softmax output writeback, and reset/error recovery.
- The closed-loop M8 Icarus matrix must exercise sequence lengths 10, 64 and 256 against the Python golden; at sequence 256 it must assert `host_forbidden_intermediate_bytes == 0` and `host_forbidden_kv_bytes == 0`.
- Integrated Yosys SAT checks must be bounded and state their assumptions. At minimum prove FIFO occupancy bounds, no stream transfer without valid/ready, payload stability under backpressure, count/last consistency within the bounded transaction, and no host intermediate/KV request path in the fused configuration. SAT results are not substitutes for Icarus arithmetic equivalence.
- Until those checks are executed on the exact feature head, all such tests/builds remain `PENDING_LOCAL_EXECUTION`. No synthesis, timing, power, physical-board or cloud-FPGA result is implied by this contract.

**Freeze status:** Owner-approved architecture/specification only. RTL, golden validator, compiler, Icarus and SAT implementation/verification are separate gates.

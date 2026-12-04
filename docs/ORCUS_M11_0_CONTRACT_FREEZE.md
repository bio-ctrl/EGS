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

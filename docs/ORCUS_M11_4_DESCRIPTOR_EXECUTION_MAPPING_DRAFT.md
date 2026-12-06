# ORCUS M11.4 — Descriptor-to-Engine Execution Mapping (APPROVED / FROZEN BY M11 REVISION 1.3)

**Execution:** EGS-0081  
**Date:** 2026-12-04 UTC  
**Branch:** `research/orcus-m11-e8k-implementation`  
**Status:** Owner-approved execution mapping. Normative authority is `docs/ORCUS_M11_0_CONTRACT_FREEZE.md` Revision 1.3. This document is retained as the mapping rationale and implementation checklist; Revision 1.3 supersedes the earlier v1-only mapping.

## 1. Frozen 64-bit descriptor wire layout

The v1 descriptor layout is fixed by `docs/ORCUS_M11_0_CONTRACT_FREEZE.md §7.4` and implemented by `orcus_v2_descriptor_queue.sv`:

| Bits | Width | Field | Verified behavior |
|---|---:|---|---|
| [7:0] | 8 | opcode | Opcode registry allow-mask lookup |
| [18:8] | 11 | source global word address | Bounds checked with length |
| [29:19] | 11 | destination global word address | Bounds checked with length |
| [39:30] | 10 | length in 32-bit words | Nonzero; address span must not exceed 2,048 words |
| [43:40] | 4 | tile mask | Carried in descriptor; no operation-specific use in current queue |
| [63:44] | 20 | flags/reserved | Must equal zero in v1 |

The current RTL's 11-bit global word address is a logical local-memory address space. It is not a 64-bit host/DRAM address. The queue checks address bounds but does not implement address translation, DMA, region permissions, operation-specific length validation, or engine routing.

## 2. Opcode-by-opcode mapping status

The table separates what is frozen from what is only a possible interpretation. Do not wire the tentative interpretations into RTL without an approved operation contract.

| Opcode | Registered identity | Existing engine/primitive evidence | What descriptor fields can safely mean today | Missing contract required before sequencer issue |
|---|---|---|---|---|
| 0x01 | WEIGHT_LOAD | SRAM write client 1 is documented as DMA/Weight Load; no DMA master/controller RTL in v2 inventory | The descriptor carries a source word, destination word, word count and tile mask; no actual endpoint mapping is frozen | Host/external source interface and address width; local destination bank/address mapping; burst/beat protocol; write response/error; alignment; tile replication/broadcast semantics; completion |
| 0x02 | COMPUTE | 2x2 compute array accepts 128-bit packed weights + 128-bit packed activations; returns four 20-bit accumulators with ready/done | Source/destination/length fields exist but cannot independently describe weight source, activation source and output destination | Three operand/result address roles or a documented packing convention; K length vs descriptor length; tile participation; accumulation/reduction semantics; SRAM read scheduling; output writeback; engine acceptance and completion |
| 0x03 | RING_TRANSFER | Four-node activation ring uses 36-bit flits: payload[31:0], destination tile[33:32], last[34], valid[35]; separate ready | Tile mask is present, but it is not equivalent to a per-flit destination tile ID | Ring source/injection interface; destination selection; payload sourcing; packet length/last semantics; tile-mask interaction; backpressure completion; error/timeout reporting |
| 0x04 | SOFTMAX | Integer Softmax RTL accepts start, key_count, packed 32-bit scores, allowed_mask; returns packed INT4 probabilities, busy/done/error | Source/destination/length could potentially identify score and output spans, but no score/mask/output memory map is specified | Allowed-mask source/encoding; key_count vs length; score packing and signed format; output packing; maximum supported keys/parameter; memory load/store interface; start acceptance and done/error contract |
| 0x05 | RMSNORM | Integer RMSNorm RTL accepts start, length, packed INT4 x and gamma; returns packed INT4 y, busy/done/error | Source/destination/length could potentially identify x and y, but gamma requires a third operand | Gamma address/format; x/gamma/y alignment and packing; length range; output write protocol; start acceptance and done/error contract |
| 0x06 | KV_APPEND | KV controller accepts append token index, 64-bit K and V data, abort; requires two beats and four grants before token valid | The descriptor does not contain an explicit token index or separate K/V source addresses | Token-index encoding; K and V source locations; token/page/head/epoch interpretation; append transaction length; data fetch/packing; abort source; commit/retire condition |
| 0x07 | KV_PREFIX_READ | KV controller accepts token index and prefix_half; returns 32-bit K and V words | The descriptor does not contain explicit token index or prefix_half | Token-index encoding; prefix-half selection or multiword length semantics; output destination(s); simultaneous K/V read behavior; cancellation and completion record |
| 0x08 | OUTPUT_WRITEBACK | SRAM read client 2 is documented as DMA status/output; no DMA master/controller RTL in v2 inventory | Descriptor carries a source and destination word span, but no external destination address/response interface | Local source bank/address; external destination bus/address width; burst protocol; backpressure; error response; byte enables/alignment; completion |

## 3. Engine interface inventory observed in current RTL

- **Descriptor queue:** 4 entries, 64-bit descriptor, host_valid/host_ready, command_valid/command_ready, occupancy, host_error. It performs generic opcode/length/flags/address-span checks.
- **Opcode registry:** authorizes opcodes 0x01–0x08; authorization is identity registration only.
- **Microsequencer:** queue-backed dispatch shell. It holds a descriptor until dispatch_ready. It is not an autonomous operation executor.
- **Compute array:** `req/ready/done`, 128-bit weights, 128-bit activations, 80-bit result. It has no SRAM address interface or output store interface.
- **Activation ring:** four 36-bit flit lanes with local_valid/local_ready and tile_valid/tile_ready. It has no descriptor, token, layer, sample, sequence or epoch tags.
- **Softmax:** `start`, `key_count[8:0]`, packed scores, allowed mask, probabilities, `busy/done/error`. No explicit ready signal; acceptance while idle must be specified.
- **RMSNorm:** `start`, `length[9:0]`, packed x and gamma, packed y, `busy/done/error`. No explicit ready signal; acceptance while idle must be specified.
- **KV append/prefix:** separate append_ready and prefix_req_ready; append and prefix have distinct request and completion outputs. No unified command completion/error bundle.
- **SRAM/KV wrapper:** multi-client request/grant and collision diagnostics; it does not include an address translator, DMA engine, central request scheduler, or sequencer.

## 4. Structural incompatibility to resolve

The frozen v1 descriptor has only two 11-bit addresses and 20 reserved bits that are required to be zero. Several operations need three or more independent data references (COMPUTE needs weights, activations and result; RMSNORM needs x, gamma and y; Softmax may need scores, allowed mask and probabilities; KV operations need token metadata plus K/V or output data). The M10.6 architecture concept also calls for tensor shape/stride, token/head/sequence tags, dependency tokens, completion destinations and epoch metadata. Those fields are not represented by the v1 descriptor.

Therefore, simply assigning ad hoc meanings to the existing source/destination fields would create hidden assumptions and make the executor non-general or ambiguous.

## 5. Recommended contract path (proposal, not approved)

**Preferred:** retain the 64-bit v1 descriptor as a compact command header, but add a versioned operation-specific parameter record referenced through a separately defined local parameter-buffer address or a bounded descriptor extension. Freeze the parameter-record schema and lifetime rules before implementation. The parameter record must not overload the v1 reserved bits while §7.4 requires them to be zero.

The schema must define, for every opcode:
1. exact operand count, role, format, address space, alignment and bounds;
2. exact output role and commit/visibility point;
3. whether `length` is words, lanes, tokens, keys, or another unit (one universal unit must not be assumed);
4. whether tile_mask selects participating tiles, broadcasts data, or is ignored;
5. request/ready/done/error semantics and payload stability;
6. SRAM bank mapping, arbitration reservation, and safe cancellation/rollback;
7. watchdog start edge, completion edge and timeout cancellation;
8. one completion record format with opcode, descriptor tag, status and error details.

A competing option is a new fixed-width v2 descriptor with explicit multi-operand pointers and tags. That requires a version discriminator, queue-width update, compatibility policy, and a migration plan. The architectural owner must select between these options before a normative contract is published.

## 6. Sequencer implementation gate

Do not create a synthesizable autonomous sequencer from the opcode names alone. Implementation begins only when the following are frozen:
- descriptor version and parameter-record (or expanded-descriptor) schema;
- all eight opcode operand and side-effect mappings;
- exact per-engine request/accept/completion/error interfaces;
- SRAM address translation, bank reservation and release rules;
- descriptor-local validation vs global-fatal classification;
- cancellation/rollback and exactly-once completion semantics;
- sticky first-fault capture wiring from SRAM collision sideband;
- top-level ports, reset/epoch behavior and watchdog integration.

**Current decision:** the 320-bit v2 descriptor and all eight opcode execution mappings are approved and frozen by M11 Revision 1.3. The seven formerly open interface areas are resolved at the specification level; RTL implementation and exact-head verification remain open.

## 7. Approved descriptor-v2 contract (M11 Revision 1.3)

To make the field mapping implementable without overloading v1 reserved bits, M11 Revision 1.3 approves a **320-bit descriptor**: a 64-bit common header plus four 64-bit tagged byte-address slots. This is normative for M11 v2 and supersedes the 64-bit v1 queue for M11 execution.

### 7.1 Common header (bits [63:0])

| Bits | Width | Field | Candidate rule |
|---|---:|---|---|
| [7:0] | 8 | opcode | Existing registry values 0x01–0x08 |
| [15:8] | 8 | descriptor_version | Exactly 2 for this layout |
| [19:16] | 4 | tile_mask | Operation-specific tile selection; all-zero when unused |
| [35:20] | 16 | length | Unit fixed by opcode below; zero invalid |
| [43:36] | 8 | op_arg0 | Opcode-specific scalar (e.g. token index or destination tile) |
| [44] | 1 | op_arg1 | Opcode-specific one-bit control (e.g. prefix half) |
| [60:45] | 16 | descriptor_tag | Host-visible exactly-once completion correlation |
| [63:61] | 3 | flags | Reserved-zero in v2 until separately specified |

### 7.2 Four tagged byte-address slots (bits [319:64])

Each 64-bit slot is encoded as {address_space[1:0], byte_address[61:0]}:
- 00: local ORCUS SRAM byte address; 4-byte aligned and within 8,192 bytes. Convert to global 32-bit word index by byte_address >> 2; bank=word[10:9], row=word[8:0].
- 01: external host/DRAM I/O virtual byte address, resolved by the external DMA boundary. It is not a physical address unless the platform contract says so.
- 10: MMIO, only for a separately approved control register aperture.
- 11: invalid; reject descriptor.

A slot marked unused for a particular opcode must be all-zero. Local and external pointers use the same byte-address units; this avoids the v1 ambiguity between local word indices and external byte pointers.

### 7.3 Candidate opcode slot map and length units

| Opcode | slot0 | slot1 | slot2 | slot3 | Header scalar use | Length unit |
|---|---|---|---|---|---|---|
| 0x01 WEIGHT_LOAD | external source | local destination | unused | unused | tile_mask = destination tiles/broadcast set | 32-bit words |
| 0x02 COMPUTE | local weights | local activations | local result | unused | tile_mask = participating compute tiles | K rows of eight INT4 lanes |
| 0x03 RING_TRANSFER | local payload source | unused | unused | unused | tile_mask = exactly one injection tile; op_arg0 = destination tile ID; op_arg1 reserved 0 | 32-bit payload flits |
| 0x04 SOFTMAX | local signed-32 score vector | local allowed-mask bitset | local packed-INT4 probability output | unused | tile_mask must be 0 | keys |
| 0x05 RMSNORM | local packed-INT4 x | local packed-INT4 gamma | local packed-INT4 y | unused | tile_mask must be 0 | INT4 lanes |
| 0x06 KV_APPEND | local K source | local V source | unused | unused | op_arg0 = token index; op_arg1 reserved 0; tile_mask must be 0 | exactly 2 32-bit words per K and per V plane |
| 0x07 KV_PREFIX_READ | local K destination | local V destination | unused | unused | op_arg0 = token index; op_arg1 = prefix_half; tile_mask must be 0 | exactly 1 32-bit word per plane |
| 0x08 OUTPUT_WRITEBACK | local source | external destination | unused | unused | tile_mask must be 0 | 32-bit words |

The candidate preserves the currently implemented engine payload conventions where possible: Softmax consumes signed 32-bit scores and a bit mask; RMSNorm consumes packed INT4 x and gamma; KV append consumes two 32-bit words per K/V plane; KV prefix emits one 32-bit word per plane. These are proposed memory-layout contracts, not currently implemented address-driven datapaths.

### 7.4 Implementation obligations frozen by M11 Revision 1.3

1. **Compute accumulation:** the current compute array accepts one 128-bit weights/activations pair and returns four 20-bit partial sums. The descriptor's K-row count requires a specified accumulator-retention/accumulate loop and result-store or ring-egress path. Current SRAM write clients do not include a compute-result writer.
2. **Ring payload semantics:** the ring currently carries one 32-bit payload per flit. The four-tile compute array returns 80 packed bits. Serialization, tile-result association, ordering and last-flit semantics must be frozen before compute-to-ring integration.
3. **DMA:** no current RTL DMA master exists. The external source/destination address slots require an explicit bus protocol, request/ready/response/error channels, burst/alignment rules and platform IOVA contract.
4. **Address map:** the local byte-address encoding above assumes the existing four-bank linear global word map {bank[1:0], row[8:0]}. The current wrapper ports are packed bank-local requests; an address translator and memory-region allocator are still absent.
5. **Vector engine acceptance:** Softmax/RMSNorm expose start/busy/done/error but no ready. The integration contract must define acceptance as start && !busy or add an explicit ready signal, and must define stable operand capture and output commit.
6. **Descriptor queue:** queue depth is currently four entries and descriptor width is 64 bits. A 320-bit schema requires a versioned queue-width change, host submission protocol, backpressure tests, and compatibility policy for v1. Do not silently widen the existing v1 module.
7. **Validation:** validate each opcode's exact slot address-space tags, alignment, length units, tile-mask rules, unused-slot zeroing, memory-region permissions, and overflow before any side effect.

**Approval:** the architectural owner selected the 320-bit descriptor-v2 direction over an indirect parameter record. The seven interface obligations below are no longer undecided architecture choices; their normative resolutions are in Revision 1.3 §§10.4–10.10. Each remains an implementation and verification obligation. Never overload v1 reserved bits or silently truncate/zero-extend v1 descriptors.


## 8. Owner approval and Rev 1.3 resolution record (2026-12-05)

The architectural owner approved the 320-bit descriptor-v2 direction. The normative contract is Revision 1.3 of `docs/ORCUS_M11_0_CONTRACT_FREEZE.md`. It freezes all eight opcode slot maps, address tags, length units, scalar rules, local address translation and region permissions, compute K-row accumulation and result egress, four-flit 80-bit ring serialization/deserialization, external DMA request/response channels, unified vector command/response handshake, 320-bit four-entry queue and host submission behavior, 64-bit completion record and retirement semantics, and integration with the unchanged Revision 1.2 watchdog thresholds, fault capture and nine-state FSM.

**Important distinction:** "FROZEN" means the architecture contract is no longer open to interpretation. It does not mean the seven corresponding hardware blocks/interfaces are already implemented, tested, synthesized or integrated. The descriptor queue, golden encoder/decoder, vector wrappers, DMA adapter, compute/ring execution wrappers and autonomous sequencer must pass their own tests against Revision 1.3 before M11 integration is called complete.


## 9. Revision 1.5 opcode mapping — Phase 1 specification/golden scope

Normative authority is `docs/ORCUS_M11_0_CONTRACT_FREEZE.md` §12. This section adds three operation identities while preserving every Rev 1.4 mapping for 0x01–0x08.

| Opcode | Operation | Exact operand/result mapping | Semantics and constraints | Phase 1 status |
|---|---|---|---|---|
| 0x09 | REQUANTIZE_INT4 | slot0 Bank-1 signed 32-bit accumulator words; slot1 Bank-1 16-byte quantization record; slot2 Bank-1 packed INT4 output; slot3 zero | length 1–256; op_arg0 selects canonical sign-extended s20 or s32; record = u64 multiplier, u8 shift [0,30], u8 activation (0 none/1 ReLU), six reserved-zero bytes; round-nearest ties-away after multiply/right shift; optional ReLU; saturate [-8,7] | Golden and descriptor contract only; no RTL |
| 0x0A | RESIDUAL_ADD_INT4 | slot0/slot1 Bank-1 packed INT4 inputs; slot2 Bank-1 packed INT4 output; slot3 zero | length 1–256 lanes; elementwise signed add then saturate [-8,7]; no in-place aliasing | Golden and descriptor contract only; no RTL |
| 0x0B | ATTENTION_CONTEXT_MIX | slot0 Bank-1 packed probabilities; slot1 Bank-3 V-cache rows (8 bytes/token); slot2 Bank-1 packed context vector; slot3 zero | length=1–256 keys; op_arg0=1–16 features; probabilities in [0,7] summing to 7; signed weighted sum, divide by 7 ties-away, saturate [-8,7]; V row stores 16 INT4 lanes | Golden and descriptor contract only; no RTL |

**Compatibility:** descriptor remains 320 bits/version 2; Bank-1 remains [2048,4096); existing opcode identities 0x01–0x08, their fields and their Rev 1.4 behavior are unchanged. The inherited watchdog policy is unchanged; no new cycle result is asserted. The new opcodes are not executable until the Phase 2 registry, queue, engines, sequencer and top-level integration are implemented and validated.

**Domain boundaries:** the quantization record constrains multiplier to unsigned 64-bit even though the legacy host helper uses arbitrary-precision integers; the descriptor producer must reject values outside that range. Context mix is bounded by the existing 8-byte/token V-cache row to 16 features per operation. These are explicit Rev 1.5 descriptor constraints, not claims about arbitrary M8 model widths.


## 8. Revision 1.5.1 execution mapping — atomic Bank-3 V-row read

**Normative authority:** `docs/ORCUS_M11_0_CONTRACT_FREEZE.md` Revision 1.5.1 §13. This section supplements the Rev 1.5 opcode map and does not alter the Rev 1.4 opcode mappings 0x01–0x08.

### 8.1 Bank-3 address translation

- Bank-3 byte aperture remains [6144,8192), with 256 rows × 8 bytes.
- For a V-row byte address A, require A >= 6144, A < 8192 and (A−6144) mod 8 = 0. The token index is (A−6144)/8.
- Token t maps to Bank-3 32-bit word offsets 2t (low) and 2t+1 (high), both read atomically by the dedicated V-row port.
- The 64-bit return is {word[2t+1], word[2t]}; low word carries features 0–7 and high word features 8–15, with least-significant nibble first within each word.
- The descriptor slot span remains exactly 8×key_count bytes, checked with 64-bit exclusive-end arithmetic against 8192. Rows are consumed in ascending token order.

### 8.2 SRAM request/response and reservation mapping

The context-mix execution wrapper uses the following internal transaction sequence:

1. Validate the complete Bank-3 V-row span and confirm every token in the requested range is committed/valid.
2. Assert `vrow_lock_req` until `vrow_lock_grant` is observed. The request is the fourth Bank-3 read-arbitration class; it receives a grant after at most three intervening successful Bank-3 read grants under sustained contention.
3. While the reservation request is pending, Bank-3 write grants are withheld. After grant, the V-row client owns Bank-3 service until release; legacy Bank-3 read/write clients are backpressured and must hold requests stable.
4. For each key k, assert `vrow_req` with `vrow_index=base_token_index+k`. A request is accepted on `vrow_req && vrow_ready` at a rising edge. One cycle later, `vrow_valid` accompanies the atomic 64-bit `vrow_data` response. Requests may be issued on consecutive cycles and responses remain ordered.
5. Release the reservation only after consuming the final response. The lock never transfers data to the host.

The existing three legacy Bank-3 read-client IDs and two write-client IDs are unchanged. Outside the reservation, Bank-3 reads use four-way round robin (legacy clients 0–2 plus V-row reservation client 3); the two write clients retain their existing round-robin policy. During the reservation, all legacy Bank-3 read and write grants are suppressed. Other banks remain independently arbitrated.

### 8.3 0x0B cycle-budget mapping

The watchdog remains 512 cycles. The required execution architecture stages up to 32 probability words from Bank 1, then streams up to 256 V rows through the reserved 64-bit interface while updating up to 16 signed feature accumulators in parallel. The maximum output is two Bank-1 words.

| Component | Worst-case contract allowance |
|---|---:|
| Probability prefetch: 32 words × (3 grant slots + 1 response-capture edge) | 128 cycles |
| Bank-3 reservation acquisition | 3 cycles |
| V-row stream: 256 rows × one accepted row/cycle | 256 cycles |
| Output commit: 2 words × at most 2 grant slots | 4 cycles |
| Setup, accumulation initialization, pipeline fill/drain, release and retirement | 16 cycles |
| **Analytical total** | **407 cycles** |
| **Unchanged watchdog** | **512 cycles** |
| **Analytical margin** | **105 cycles** |

These values are a conservative contract budget under the arbitration and 16-lane parallel-MAC assumptions, not measured RTL cycles. Phase 2A must report measured acceptance-to-retirement counts and pass the <=512 assertion at key_count=256 before claiming watchdog compliance.

### 8.4 Backward compatibility and implementation gates

- Rev 1.4 opcodes 0x01–0x08 retain their existing slot mappings, meanings, Bank-3 logical word addresses, 32-bit payloads, request/grant semantics and 8-byte/token KV layout.
- Existing KV append still writes each K/V row as two 32-bit beats; existing KV prefix still returns its selected 32-bit half. The new V-row read is an additional internal path, not a replacement for those clients.
- The SRAM implementation is expected to organize Bank 3 as paired 256×32-bit low/high lanes so a single token index reads both lanes in parallel. Synthesis must establish actual BRAM/memory inference, resources and timing; no physical-port or PPA result is implied by this mapping.
- Phase 2A remains responsible for RTL, descriptor validation, reservation/backpressure integration, 0x09–0x0B engines, standalone/top-level Icarus regressions and exact-head CI. Phase 2B remains separately gated by explicit owner authorization.


### 8.5 0x09 and 0x0A 512-cycle schedule bounds

The sequencer dispatches one descriptor engine at a time. Under that invariant, no other descriptor engine competes for Bank-1 ports during these operations.

| Opcode | Length-256 schedule allowance | Analytical bound |
|---|---|---:|
| 0x09 REQUANTIZE_INT4 | 4 parameter reads × 2 cycles + 256 pipelined accumulator grants + 32 response-drain edges + 32 output words × 2 write-grant slots + 16 setup/retirement | 376 cycles |
| 0x0A RESIDUAL_ADD_INT4 | 64 packed input-word reads × 2 request/capture cycles + 32 output words × 2 write-grant slots + 16 setup/retirement | 208 cycles |

These are architectural schedule estimates, not measured results. The Icarus regression must report actual acceptance-to-retirement cycles at lengths 10, 64 and 256 and assert <=512 for every opcode. Any future concurrent engine dispatch invalidates the no-contention assumption and requires a new arbitration/watchdog budget.


## 10. Revision 1.5.2 — Q·K, head slicing and activation staging execution mapping

Normative authority: docs/ORCUS_M11_0_CONTRACT_FREEZE.md §14. The 320-bit version-2 wire format is unchanged. This mapping is backward-compatible with the zero-mode legacy descriptors and the Rev 1.5.1 atomic Bank-3 V-row interface.

### 10.1 Exact header fields

| Bits | Field | Rule |
|---|---|---|
| [7:0] | opcode | 0x02 COMPUTE, 0x03 RING_TRANSFER, 0x0B ATTENTION_CONTEXT_MIX |
| [15:8] | version | 2 |
| [19:16] | tile_mask | Existing source/target tile policy |
| [35:20] | length | Key count or transfer word count |
| [43:36] | op_arg0 | Legacy scalar or operation-specific packed scalar |
| [44] | op_arg1 | Legacy selector or low feature-offset bit |
| [60:45] | descriptor_tag | Unchanged 16-bit completion tag |
| [63:61] | flags | Zero except 0x0B feature-offset high bits |
| [127:64] | slot0 | Tagged 62-bit byte address |
| [191:128] | slot1 | Tagged 62-bit byte address |
| [255:192] | slot2 | Tagged 62-bit byte address |
| [319:256] | slot3 | Tagged 62-bit byte address |

### 10.2 0x02 Q·K score descriptor

Mode selector: op_arg1=1. op_arg0[7:4]=feature_offset; op_arg0[3:0]=feature_count−1. length=key_count. slot0 is a Bank-1 16-lane Q row (8 B); slot1 is a Bank-2 K-cache row span (8 B/token); slot2 is a Bank-1 signed-32 score vector (4 B/key); slot3 is a Bank-1 four-byte score-control record (score_shift byte followed by three zeros). The engine computes one M8-scaled Q·K score per key row in ascending token order. The independent Python oracle uses unbounded integer dot products, integer square-root scaling, ties-away rounding and signed-32 output validation.

The legacy 0x02 mode (op_arg1=0, op_arg0=0) keeps the Rev 1.4 weight/activation/result mapping unchanged.

### 10.3 0x0B head-specific feature offset

op_arg0=feature_count. feature_offset={flags[2:0],op_arg1}. feature_count is 1–16 and feature_offset+feature_count<=16. slot0 probability span, slot1 aligned Bank-3 V-row span, slot2 Bank-1 context output, slot3 zero remain unchanged. Rev 1.5.1 descriptors have all four offset bits zero and therefore retain the original offset-zero result exactly.

### 10.4 0x03 ring-to-Bank-1 staging

Activation staging is selected by op_arg1=0 and nonzero slot1. slot0 is source Bank-1 byte base, slot1 is destination Bank-1 byte base on op_arg0 destination tile, length is 1–256 32-bit words, and slots2/3 are zero. tile_mask identifies one source tile. Each accepted 36-bit flit is committed exactly once to destination Bank-1 at slot1+4×word_index; valid data remains stable during ready-low stalls. The legacy ring transfer with slot1=(LOCAL,0), including the existing compute-result mode, remains unchanged.

### 10.5 Verification requirements

- Golden descriptor encode/decode round trips must include legacy and new modes, malformed feature ranges, bank-crossing spans, and reserved-field misuse.
- Golden Q·K vectors must match the inherited M8 _scaled_score and score_shift sequence exactly for negative, zero and positive dots, feature offsets 0/5 and key counts 1/10/64/256.
- Context mix must compare nonzero feature offsets against an independently sliced M8 Attn×V oracle.
- Ring staging must verify ordering, exactly-once writes, stable flit under backpressure, correct destination tile and no host activation payloads.
- The 512-cycle watchdog remains normative; measured RTL cycles and top-level SAT evidence are required before implementation acceptance.


### 10.6 Atomic Bank-2 K-row service

QK_SCORE requires one 64-bit K row per key. The two existing 32-bit Bank-2 word reads cannot meet the 256-key throughput target inside the 512-cycle watchdog. The implementation therefore adds a dedicated krow lock/request/response interface to orcus_v2_sram_kv, preserving all legacy 32-bit Bank-2 clients. A committed-token-range check precedes reservation; the 64-bit {high_word,low_word} response returns the same token index on one sampled edge. One row is accepted per cycle, with score computation/writeback pipelined. Lock arbitration, read/write backpressure, reset behavior, and resource cost require RTL tests and synthesis reports.

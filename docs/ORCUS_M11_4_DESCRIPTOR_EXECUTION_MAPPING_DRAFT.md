# ORCUS M11.4 — Descriptor-to-Engine Execution Mapping (DRAFT / NOT FROZEN)

**Execution:** EGS-0081  
**Date:** 2026-12-04 UTC  
**Branch:** `research/orcus-m11-e8k-implementation`  
**Status:** Architecture gap analysis and interface proposal only. This document does not amend or supersede the frozen M11.0 descriptor wire layout or M11 contract revision 1.2. No autonomous sequencer port map is approved by this draft.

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

**Current decision:** descriptor wire layout and opcode identities are frozen; per-opcode execution mapping remains OPEN. This draft is a gap register and recommendation, not a frozen execution-interface contract.

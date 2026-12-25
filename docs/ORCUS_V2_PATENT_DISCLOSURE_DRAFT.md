<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. No public redistribution license is granted. Engineering disclosure draft only; not a legal opinion. -->

# ORCUS v2 — Invention Disclosure and Proposed Claim Draft

**Status:** TECHNICAL DISCLOSURE + ILLUSTRATIVE CLAIM LANGUAGE FOR INVENTOR / QUALIFIED PATENT-COUNSEL REVIEW  
**Project:** EGS / ORCUS  
**Implementation reference:** `research/orcus-m11-e8k-implementation`  
**Technical baseline:** M11 authored RTL; source-level implementation descriptions only  
**Purpose:** Give patent counsel a structured invention disclosure, three separable claim families, and an auditable map to the current RTL/specification.

> **Not a patent application and not legal advice.** Do not file, publish, offer for sale, or disclose externally based on this draft without qualified patent counsel. These are proposed technical claim concepts, not a conclusion that any claim is novel, non-obvious, enabled, patentable, owned by EGS, or clear of third-party rights. Counsel must verify inventorship, applicant/assignee, ownership chain, priority/disclosure dates, prior art, written-description and enablement support, claim unity/restriction, and freedom to operate. No application is claimed filed.

## 1. Working title

**Banked Local State Architecture with Descriptor-Driven Execution and Fused Causal Attention Score Streaming.**

## 2. Technical field and problem

The disclosure concerns digital inference processors, including local memory banking and key/value-cache access, descriptor-driven command scheduling, and attention-score processing between query/key computation and Softmax normalization.

One design motivation is to reduce avoidable movement of intermediate activations and attention state across a host/device boundary. That is a technical objective, not a demonstrated performance, power, thermal, or commercial advantage.

## 3. Disclosed architecture and concrete embodiments

### 3.1 Four-bank local memory and K/V dataflow

The M11 logical address contract defines four separately addressable local banks, each with a 2,048-byte logical capacity, for 8,192 bytes total:

| Logical bank | Address interval | Intended allocation | Capacity / limit |
|---|---:|---|---:|
| Bank 0 | 0x0000–0x07FF | Model-weight storage | 2,048 B bank; current compiler allocation uses 576 B |
| Bank 1 | 0x0800–0x0FFF | Activation, ring, vector, and working storage | 2,048 B bank; current working allocation is capped at 1,024 B |
| Bank 2 | 0x1000–0x17FF | K-cache plane | 2,048 B |
| Bank 3 | 0x1800–0x1FFF | V-cache plane | 2,048 B |

The four-bank map is a logical capacity/address contract. In the authored RTL, Banks 0 and 1 are each represented by a 512-entry × 32-bit array. Bank 2 and Bank 3 each use two 256-entry × 32-bit lanes. The source marks these arrays for block-memory inference; this disclosure does **not** assert that any specific FPGA primitive mapping, ASIC SRAM macro, physical SRAM layout, access energy, or physical capacity has been measured or completed.

The first two banks provide shared local storage for permitted weight, initialization, compute, ring, vector, and output-related clients under the defined address plan. Bank 2 holds K-plane rows and Bank 3 holds V-plane rows. Local requesters use per-bank read/write arbitration and grant interfaces. The RTL detects selected same-address read/write conflicts, suppresses the conflicting grant(s), and exposes bank/client/address fault information rather than silently accepting that collision.

For a K-plane row access, a K-plane reservation request is arbitrated against the ordinary Bank-2 clients. Once granted, the reservation blocks new Bank-2 writes while the reserved row is read from the two 32-bit K lanes at a common row index and presented as a 64-bit K-row value. Bank 3 has a separate V-plane reservation path with corresponding two-lane 64-bit row assembly and write blocking. The K and V reservations are **independent**. The current source does not establish a single atomic transaction that jointly reserves, validates, commits, or rolls back a K-row and a V-row as a pair; no such cross-plane atomicity is claimed here.

The RTL uses different arbitration details across the general-purpose and K/V banks. The disclosure claims per-bank selection/grant and conflict handling only to the extent shown in the source. It does not claim starvation freedom or a universal arbitration-latency bound.

### 3.2 320-bit descriptor format and bounded sequencer

A descriptor-v2 command is 320 bits wide and is represented in the RTL as a 64-bit common header followed by four 64-bit address slots:

- Header bits [7:0]: opcode.
- Header bits [15:8]: descriptor version.
- Header bits [19:16]: tile mask.
- Header bits [35:20]: operation length.
- Header bits [43:36] and bit [44]: operation-specific arguments.
- Header bits [60:45]: completion tag.
- Header bits [63:61]: flags / reserved bits.
- Address slots: [127:64], [191:128], [255:192], and [319:256]. Each slot includes a two-bit address-space field and a 62-bit address field.

The descriptor queue is a bounded four-entry queue. A host submission is accepted on the valid/ready handshake. The queue validates opcode/version/length/flags and opcode-specific address-space, alignment, bounds, and span-overlap conditions before enqueue; an invalid descriptor is rejected before it can be dispatched to an engine. The sequencer fetches a queued descriptor, validates and decodes it, waits for the selected resource/engine to be ready, issues the descriptor, waits for the corresponding engine completion or error, and retires the operation or enters an error path.

Operation-specific ready/done/error interfaces connect the sequencer to weight/input loading, compute, ring transfer, Softmax, RMSNorm, KV append/prefix, output writeback, and postprocessing engines. The active 320-bit descriptor is retained as the engine command during dispatch/execution. The implementation is a bounded command sequencer; it should not be described as a completely autonomous model compiler/runtime or as eliminating all host involvement. Host initialization, descriptor submission, final outputs, and status/debug remain permitted boundaries.

### 3.3 Fused QK-to-Softmax causal score stream

The authored `QK_SOFTMAX_STREAM` operation uses opcode `0x0E`. In this mode:

1. The QK score engine accepts a 320-bit descriptor, validates the configured query/key ranges and bounds, and loads the query data from local storage.
2. It requests a K-row reservation from Bank 2 and traverses the requested causal-prefix K rows.
3. For each returned K row, it computes a scaled query/key score and places the score into a bounded, two-entry score FIFO.
4. The score producer exposes a 32-bit score through `score_stream_valid`, `score_stream_data`, and `score_stream_last`; the consumer applies `score_stream_ready`. A score is transferred only on the valid/ready handshake.
5. The Softmax wrapper receives the streamed scores into its internal score-storage arrays. On acceptance of the final-score indication, it starts the integer Softmax core using that stored score set.

This is a producer/consumer streaming path into the Softmax wrapper, followed by Softmax normalization. It is **not** a claim that the current implementation completes a fully online/one-pass Softmax reduction while each score arrives. The streaming path avoids writing the intermediate QK score vector through the shared Bank-1 SRAM workspace in this operation; the consumer still stores the received scores in its own internal score storage.

The QK engine holds its K-row reservation while scores are being produced and consumed. In stream mode, it drains the score FIFO and waits for the Softmax consumer's completion before normal release; the error path also advances to release. The precise cycle-level behavior, stability under all backpressure combinations, reset handling, and numerical equivalence require exact-head verification and are not asserted as passed by this disclosure.

### 3.4 Intended operation

A representative sequence is:

1. Initialize permitted weights, input, and parameters in the local address map.
2. Submit validated descriptors to the bounded descriptor queue.
3. The sequencer dispatches operations through operation-specific ready/done/error interfaces.
4. Compute and activation transport use local interfaces; KV append and prefix-read operations address the K and V planes.
5. For a causal attention operation using opcode `0x0E`, the QK engine streams score values through the two-entry FIFO into the Softmax wrapper, which performs integer normalization after the final score is accepted.
6. Return final output and status through permitted egress.

This sequence describes the intended RTL architecture, not an assertion that an integrated end-to-end Transformer workload has passed on physical hardware.

## 4. Proposed claim set for counsel evaluation

The following claims are illustrative technical language intended to help counsel identify claim scope and compare the disclosure with prior art. Counsel should revise terminology, select supported embodiments, determine whether the three groups belong in one application, and add or remove claims after the actual inventor interview and prior-art review.

### Claim family A — Banked local memory and K/V row access

**1. (Independent — system)** An inference-processing system comprising: a local memory subsystem having first, second, third, and fourth separately addressable memory banks; a plurality of processing clients configured to issue memory requests to the local memory subsystem; a per-bank arbitration circuit configured to select, for a respective bank, among eligible read requests and write requests and to provide corresponding grant signals; a key-cache storage plane associated with the third memory bank; a value-cache storage plane associated with the fourth memory bank; a key-plane reservation controller configured, in response to a key-plane reservation request, to prevent a write to the third memory bank while one or more selected key rows are being read; and a value-plane reservation controller configured, independently of the key-plane reservation controller, to prevent a write to the fourth memory bank while a selected value row is being read; wherein each of the key-cache storage plane and the value-cache storage plane comprises first and second data lanes addressable using a common row index, and a reserved-row read provides data from both lanes as a single row value.

**2. (Dependent)** The system of claim 1, wherein each of the four memory banks has a logical capacity of 2,048 bytes and the four memory banks collectively define an 8,192-byte logical local-memory address space.

**3. (Dependent)** The system of claim 1, wherein the first memory bank is allocated to model weights, the second memory bank is allocated to at least one of activation data, inter-client transport buffering, or vector-operation working data, the third memory bank stores key-cache data, and the fourth memory bank stores value-cache data.

**4. (Dependent)** The system of claim 1, wherein each of the first and second data lanes is 32 bits wide, and the reserved-row read returns a 64-bit row value assembled from the first and second data lanes at the common row index.

**5. (Dependent)** The system of claim 1, wherein the per-bank arbitration circuit detects a selected same-address read/write conflict, withholds at least one corresponding grant, and provides fault information identifying at least one of a bank, a requesting client, or a conflicting address.

**6. (Dependent)** The system of claim 1, wherein the key-plane reservation controller and the value-plane reservation controller are independently operable to control write blocking for their respective memory banks.

### Claim family B — 320-bit descriptor queue and sequencer

**7. (Independent — command-control system)** An inference command-control system comprising: a descriptor queue configured to store a plurality of command descriptors, each command descriptor having 320 bits comprising a 64-bit header and four 64-bit address slots; a descriptor validator configured to validate at least an opcode, descriptor version, operation length, reserved fields, and address-span conditions before a command descriptor is accepted into the descriptor queue; and a sequencer coupled to a plurality of operation engines through operation-specific request, ready, completion, and error signals, the sequencer being configured to select a queued command descriptor, retain the selected command descriptor while issuing a corresponding operation request, wait for a corresponding ready indication and then for a completion or error indication, and retire the selected command descriptor or enter an error state.

**8. (Dependent)** The system of claim 7, wherein the 64-bit header comprises an opcode field, a version field, a tile-mask field, a length field, one or more operation-specific argument fields, a completion-tag field, and a flags or reserved field.

**9. (Dependent)** The system of claim 7, wherein each of the four 64-bit address slots comprises a two-bit address-space tag and a 62-bit address.

**10. (Dependent)** The system of claim 7, wherein the descriptor queue has four entries, each entry storing one 320-bit command descriptor, and accepts a host command atomically in response to a host-valid and host-ready handshake.

**11. (Dependent)** The system of claim 7, wherein the descriptor validator rejects a command descriptor before dispatch when an opcode-specific address span is outside a permitted local-memory region, is misaligned, overlaps another specified span, or uses an invalid address-space tag.

**12. (Dependent)** The system of claim 7, wherein the sequencer comprises reset, fetch, validate, decode, resource-wait, issue, execution-wait, retire, and error states and maintains the selected descriptor as an engine command during the issue and execution-wait states.

### Claim family C — Causal QK score streaming into Softmax

**13. (Independent — method)** A method of executing a causal-attention operation in an inference processor, the method comprising: receiving a command descriptor identifying a query and a causal-prefix range of key rows in local memory; acquiring a key-plane read reservation that blocks writes to a key-cache memory bank; reading successive key rows within the causal-prefix range under the key-plane read reservation; computing a query/key score for each read key row; placing the computed scores into a bounded score buffer; transferring the scores from the bounded score buffer to a Softmax-associated consumer over a valid/ready streaming interface; providing a final-score indication with a final transferred score; storing the transferred scores in score storage of the Softmax-associated consumer; performing integer Softmax normalization using the stored scores after the final-score indication is accepted; and releasing the key-plane read reservation after the bounded score buffer has drained in a completion path, or has been cleared in an error path, and the Softmax-associated consumer has completed or has signaled an error.

**14. (Dependent)** The method of claim 13, wherein the bounded score buffer is a two-entry FIFO and a score is transferred only when a score-valid signal and a score-ready signal are concurrently asserted.

**15. (Dependent)** The method of claim 13, wherein the final-score indication is asserted for a score corresponding to the final key row in the causal-prefix range and causes the Softmax-associated consumer to transition from score capture to Softmax execution.

**16. (Dependent)** The method of claim 13, wherein the key-plane read reservation is retained while the score buffer is non-empty or while the Softmax-associated consumer has not completed, and is released through an error-handling path when the Softmax-associated consumer signals an error.

**17. (Dependent)** The method of claim 13, wherein the scores are transferred from the QK score engine to internal score storage of the Softmax-associated consumer without writing the intermediate score vector to the shared Bank-1 SRAM workspace.

**18. (Dependent)** The method of claim 13, wherein the command descriptor identifies a QK-to-Softmax streaming operation using opcode `0x0E` and specifies a bounded key count not exceeding 256 in the disclosed embodiment.

### Claim-scope cautions

- The three claim families address related but separable technical subjects: local memory/KV access; descriptor-driven dispatch; and QK-to-Softmax score streaming. Counsel should assess restriction/unity and whether separate applications or claim groupings are appropriate.
- Claims 1–6 are limited to the disclosed bank and row-access behavior. They do not claim generic SRAM banking, a jointly atomic K/V append, or any particular physical memory macro.
- Claims 7–12 concern the descriptor queue and operation sequencer. The claim language does not claim a complete compiler, complete autonomous Transformer runtime, or elimination of all host setup.
- Claims 13–18 concern the streamed QK-score path and its Softmax consumer. They do not claim a fully online Softmax reduction, a particular latency, or a performance improvement.
- All numerical values and opcode references are embodiment details. Counsel should decide whether to retain them in independent claims, move them to dependent claims, or use broader supported language.

## 5. Claim-support and implementation cross-reference

The following references identify the current source-level disclosure support. Blob hashes identify fetched file contents, not a validation result or legal chain-of-title record.

| Subject | Source reference | Current authored support |
|---|---|---|
| Four banks; general bank arbitration; conflict suppression/fault outputs | `orcus/rtl/v2/orcus_v2_sram_kv.sv` — blob `abcc277b859138cc0db37e832d0c0af64ee7fd53` | Banks 0–1 use 512×32 arrays; Bank 2 uses two 256×32 K lanes; Bank 3 uses two 256×32 V lanes; per-bank grant/conflict logic is present. |
| K-row reservation and dual-lane 64-bit read | Same SRAM/KV source; especially lines 169–363 | Reservation request/grant/release, write blocking, common row addressing, and 64-bit K-row data assembly are represented. |
| V-row reservation and dual-lane 64-bit read | Same SRAM/KV source; especially lines 370 onward | Separate V-plane reservation, write blocking, and 64-bit V-row data assembly are represented. |
| Four-entry 320-bit queue; four tagged slots; semantic address validation | `orcus/rtl/v2/orcus_v2_descriptor_queue.sv` — blob `9d169577a46f4888d097088e95f10c22f113fc12` | Four 320-bit queue entries; 64-bit header plus four 64-bit slots; opcode-specific address-space, span, alignment, and overlap checks. |
| Sequencer and engine handshake states | `orcus/rtl/v2/orcus_v2_sequencer.sv` — blob `30d7d4c1c900512e9bbd5566157e6e344ae36118` | 320-bit host/engine descriptors; reset/fetch/validate/decode/resource-wait/issue/execution-wait/retire/error path; engine request/ready/done/error connections. |
| QK score production, 2-entry FIFO, K-row lock lifecycle, stream valid/ready/last | `orcus/rtl/v2/orcus_v2_qk_score_engine.sv` — blob `1b5b263c39dbfcaf61432d43c6ff91d7d5affe52` | QK score generation; two-element score FIFO; stream signals; K-row reservation; drain/completion/error release states. |
| Softmax stream capture and integer normalization | `orcus/rtl/v2/orcus_v2_vector_wrapper.sv` — blob `315066f38c8ad4431bbf72900c9dc1682564ecf2` | Receives score stream, stores incoming scores in internal score arrays, starts integer Softmax after final score, and returns completion/error. |
| Architecture-level memory and block contracts | `docs/ORCUS_V2_ARCHITECTURE_SPEC.md` — blob `3bbdbaa4e9ae4fa07fe4d4a0fe06e28f4023a782` | M10.6 specification for four-bank local state, ring, vector processing and autonomous sequencer; expressly states logical and unverified limits. |

## 6. Prior-art questions for counsel

Assess the actual protocol combination and implementation details; do not presume that a combination of known techniques is patentable. In particular, search and analyze:

1. Multi-bank local memory architectures with dedicated K/V cache planes, per-bank read/write arbitration, and row reservation that blocks conflicting writes while a multi-lane row is read.
2. Key/value-cache structures with separate key/value row locks, same-index multi-lane reads, collision reporting, and bounded local address spaces.
3. Fixed-width command descriptors with tagged address slots, opcode-specific span validation, bounded command queues, and operation-specific request/ready/completion/error dispatch.
4. Causal query/key score production through a bounded FIFO into a Softmax-associated consumer, final-score signaling, and reservation release conditioned on downstream drain/completion.
5. Whether the particular interaction among bank reservation, score backpressure, descriptor validation, and error/reset handling supplies a specific technical distinction over known attention accelerators and cache/command architectures.

SRAM banking, DMA, ready/valid pipelines, attention, QK score computation, Softmax, descriptor queues, and microsequencers are established techniques. Merely combining known elements is not evidence of novelty or non-obviousness. Counsel should distinguish any potentially claimable implementation protocol from broad architectural goals.

## 7. Figures and inventor-interview material to prepare

Counsel should consider preparing at least:

- **FIG. 1 — Local memory map:** four 2-KiB logical banks, address boundaries, current compiler allocation, and the distinction between logical capacity and physical memory mapping.
- **FIG. 2 — K/V bank access:** per-bank request arbitration, independent K- and V-row reservation controls, dual 32-bit lanes, 64-bit row return, write blocking, and collision/fault paths.
- **FIG. 3 — Descriptor format:** 320-bit word, 64-bit header, four tagged 64-bit address slots, validation path, and four-entry queue.
- **FIG. 4 — Sequencer control:** fetch/validate/decode/resource-wait/issue/execute-wait/retire/error states and the engine ready/done/error interfaces.
- **FIG. 5 — QK-to-Softmax stream:** K-row reservation, QK dot-score producer, two-entry FIFO, ready/valid/last signals, Softmax-associated score storage, Softmax core, and normal/error reservation-release paths.

The inventor interview should identify the human contributor(s) who conceived each claimed feature, when each feature was conceived, the records showing conception, the actual source commits and design revisions, and all employment/contractor/third-party obligations or prior assignments. Do not infer inventorship from repository authorship or the person who typed the RTL.

## 8. Evidence, verification, and legal boundaries

- The 8,192-byte four-bank figure is a logical address/capacity contract. Authored RTL arrays carry block-memory inference attributes, but physical FPGA memory mapping and ASIC SRAM implementation must be established separately.
- The sequence-256 0-byte KV-spill result is a Python architectural-model result. It is not an RTL, FPGA, AWS F2, or physical-silicon observation.
- The disclosure and source modules establish authored design content only. Relevant integrated tests, formal checks, implementation reports, and exact-head regressions must be checked against the current branch before counsel treats a behavior as experimentally demonstrated.
- The QK stream description is score transfer into the Softmax wrapper's internal score storage followed by integer normalization; do not characterize it as a fully online Softmax accumulator.
- No AWS F2 synthesis, implementation, AFI, runtime, live inference, tokens/sec, tokens/watt, power, or thermal measurement is claimed here.
- No patent application, patent-pending status, patentability, inventorship, ownership, assignment, or freedom-to-operate conclusion is claimed.
- No specific human inventor or legal applicant is designated by this draft. Counsel must establish inventorship and the proper applicant/assignee from actual conception and ownership evidence.

## 9. Inventorship and counsel checklist

Before filing, qualified counsel should:

1. Interview each potential inventor separately and map conception contributions to each proposed claim, including who conceived the bank/row-reservation protocol, descriptor-validation/sequencer architecture, and QK-to-Softmax streaming lifecycle.
2. Review source history, contemporaneous notes, architecture specs, RTL, tests, and any external materials. Identify the operative versions and dates rather than relying on the latest branch snapshot alone.
3. Verify inventorship, applicant identity, entity status, contributor/employer obligations, prior assignments, third-party code/materials, and the chain of title.
4. Conduct a targeted prior-art search and decide claim unity/restriction, scope, filing strategy, drawings, and the embodiments necessary to support later nonprovisional claims.
5. Verify every claimed behavior against the exact source and determine which assertions need additional tests, figures, or design records before filing.
6. Approve disclosure timing and all external communications. Do not use “patent-pending” unless counsel confirms that a relevant application has actually been filed.

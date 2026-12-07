<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. No public redistribution license is granted. Engineering disclosure draft only; not a legal opinion. -->

# ORCUS v2 — Invention Disclosure Draft

**Status:** DRAFT FOR INVENTOR / PATENT-COUNSEL REVIEW  
**Project:** EGS / ORCUS  
**Baseline:** M11.0 contract freeze and M11.5 Rev 1.5.7 authored implementation  
**Evidence:** All unrun tests and proofs remain PENDING_LOCAL_EXECUTION as recorded in STATUS.md.

> Do not file, publish, offer for sale, or disclose externally based on this draft without qualified patent counsel. No application is claimed filed. Novelty, non-obviousness, enablement, claim scope, inventorship, ownership, and freedom to operate have not been determined.

## 1. Working title

Banked Local State Architecture with Autonomous Activation Transport and Fused Causal Attention Execution.

## 2. Technical field and problem

Digital inference architectures involving local memory organization, key/value-cache management, inter-tile activation transport, attention score processing, and bounded command sequencing. The design motivation is to reduce avoidable host/device movement of intermediate activations and attention state. This is a hypothesis, not a demonstrated performance advantage.

## 3. Disclosed candidate architecture

### 3.1 Banked local SRAM and KV arbitration

The M11.0 logical organization defines four 2,048-byte banks (8,192 logical bytes total): Bank 0 for weights, Bank 1 for aggregate activation/ring/vector working buffers, Bank 2 for the K plane, and Bank 3 for the V plane. The M11.0 compiler allocation caps Bank 1 working storage at 1,024 bytes. Banks 2 and 3 provide 4,096 bytes combined for the specified 256-token K/V representation.

The design uses per-bank arbitration among compute, KV append/prefix, and permitted initialization/output paths, with explicit collision and fault behavior. The current contract records fixed priorities; starvation freedom is not claimed. The normative contract and RTL revision govern exact behavior.

### 3.2 Atomic 64-bit K/V row reservations

The intended transaction is a paired K/V row reservation: the K and V row locations for a token are reserved and validated as one logical transaction before the token append is committed. A partially accepted pair must not be reported as a completed token. This disclosure item requires RTL-level confirmation of the actual reservation primitive, state transitions, rollback, and error behavior before any atomicity claim is made. The present STATUS.md evidence does not independently establish a verified atomic 64-bit reservation guarantee.

### 3.3 Autonomous ready/valid activation ring

A bounded multi-node activation transport uses ready/valid handshakes and holding capacity. The design intent is to preserve payload and metadata during stalls, maintain ordered delivery, and support downstream backpressure without host orchestration of each intermediate transfer. Earlier subsystem records describe a four-node ring with registered holding slots and a one-bubble occupancy cap. Current implementation-specific claims must be checked against the current RTL and tests.

### 3.4 Direct QK-to-Softmax score stream

Rev 1.5.7 adds fused QK_SOFTMAX_STREAM opcode 0x0E. A bounded two-entry ready/valid score producer sends causal-prefix scores directly to the Softmax consumer's internal score register, avoiding materialization of the full score vector in Bank 1. The authored design specifies stable FIFO-head payload and final-score indication under backpressure; the K-row reservation is released only after Softmax completion or consumer error. Existing standalone QK_SCORE and SOFTMAX paths remain distinct.

This is an authored implementation description, not a verified pass. Stream ordering, backpressure, error, reservation-release, and exact integer Softmax behavior remain pending local execution.

### 3.5 Bounded 320-bit micro-sequencer

The descriptor-v2 candidate uses a 320-bit descriptor with a common header and four tagged 64-bit address slots. A bounded sequencer dispatches operations through operation-specific ready/done/error handshakes and a finite descriptor queue. The M8 compiler is intended to describe QKV projection, KV append, per-head causal attention, context mixing, residual/RMSNorm, FFN stages, and final output writeback without host-managed intermediate or KV transfers.

The M8 compiler, closed-loop top-level Icarus matrix, and bounded Yosys SAT harness are authored. Their acceptance remains PENDING_LOCAL_EXECUTION. The SAT harness abstracts physical SRAM and proves only its encoded bounded control/host-boundary properties.

## 4. Intended operation

1. Load model weights and permitted input/parameter data.
2. Submit bounded descriptors to the sequencer.
3. Execute compute, KV, ring, attention, vector, residual, and FFN operations through local hardware interfaces.
4. Keep intermediate activations and KV state local during successful inference.
5. Return final output and status through permitted egress.

This is the intended architecture. Integrated M5.3, M6, and M8 execution at sequence lengths 10/64/256 has not yet been verified.

## 5. Prior-art questions for counsel

Assess the combination and specific protocol details, without presuming patentability: banked local K/V planes and paired row reservation; bounded ready/valid activation transport with descriptor-driven execution; causal QK-to-Softmax streaming with bounded buffering and delayed KV reservation release; the 320-bit tagged-address descriptor and bounded micro-sequencer; and any implemented liveness, aliasing, buffer-reuse, and completion protocol.

SRAM banking, ready/valid pipelines, attention, softmax, descriptor queues, DMA, and microsequencers are established techniques. Combining known elements does not itself establish novelty or non-obviousness.

## 6. Evidence and legal boundaries

- M11.0 is a logical contract; the 8,192-byte bank map is not a measured BRAM mapping.
- M10.5 zero-KV-spill at sequence 10/64/256 is a Python architectural-model result, not RTL or FPGA evidence.
- Rev 1.5.7 stream RTL, M8 compiler, Icarus matrix, and bounded SAT harness are authored but remain PENDING_LOCAL_EXECUTION.
- No M11.5 exact integrated pass, physical ULX3S bring-up, AWS F2 image/runtime, or M11 performance measurement is claimed.
- No patent filing, patentability, ownership, inventorship, or freedom-to-operate conclusion is claimed.

## 7. Inventorship and counsel checklist

Record each human contributor, specific conception contribution, dates, source commits, notebooks/design records, employment or contractor obligations, prior assignments, and third-party materials. Do not infer inventorship from code authorship or repository ownership. Counsel should review prior art, actual RTL/golden/tests/contract together, claimable protocol details, inventorship, ownership chain, disclosure timing, filing strategy, and freedom to operate.

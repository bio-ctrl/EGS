<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. -->
# ORCUS M11.5 Phase 2B — End-to-End Inference Integration Audit

**Status:** BLOCKED ON ARCHITECTURAL PREREQUISITES — no Phase 2B workload pass is claimed.  
**Execution:** EGS-0108  
**Audit date:** 2026-12-06 UTC  
**Repository:** bio-ctrl/EGS  
**Branch:** research/orcus-m11-e8k-implementation  
**Audited head:** 59f94bfec3ad36982d2e1e561e206a6a64f10cd1  
**PR:** #64 remains Draft/open/unmerged.

## 1. Phase 2A entry gate

Run #351 / ID 47604893370 passed at the exact audited head. The post-processing engine and SRAM/KV Yosys front-end checks passed, along with the existing primitive and top-level regressions. This audit begins Phase 2B only; it does not extend Run #351's evidence into M5.3, M6 or M8 full workloads.

## 2. Required Phase 2B acceptance matrix

| Workload | Required execution | Required evidence |
|---|---|---|
| M5.3 | Complete 8→8→4 signed-INT4 MLP; all layers and inter-tile data movement on-chip | Bit-exact independent Python golden; per-descriptor and end-to-end cycles; host-boundary bytes |
| M6 | Complete 10→5→3 signed-INT4 MLP; all layers on-chip | Bit-exact independent Python golden; per-descriptor and end-to-end cycles; host-boundary bytes |
| M8 seq=10/64/256 | Q/K/V projections, causal append/prefix, per-head scores and Softmax, per-head Attn×V, residuals, RMSNorm and 2-layer FFN | Full tensor-level bit-exact golden; committed KV token range; 0-byte host KV spill and 0-byte host intermediate-activation transfer |
| Formal | Integrated top-level accumulator and bank invariants | Yosys SAT logs, exact assumptions, bounds and proof result |
| CI | Full end-to-end Icarus matrix at exact PR head | Run ID, exact head SHA, job receipts and artifact SHA-256 |

## 3. Concrete integration gaps found in the audited RTL

### 3.1 Compute operand topology does not support dynamic Q·K scoring

orcus/rtl/v2/orcus_v2_compute_engine.sv currently requests weights from Bank 0 read client 0 and activations from Bank 1 read client 0. The Q/K attention-score operation requires both operands to be token-dependent: Q is produced into Bank 1, while K resides in the KV cache (Bank 2) and is fetched through the KV prefix path into Bank 1. The current compute engine has no path to read a dynamic query operand from Bank 1 and a key operand from the KV bank in the same dot-product transaction, nor a Bank-1-to-Bank-0 internal operand staging engine. Therefore the current COMPUTE adapter cannot by itself execute the M8 attention score matrix without a new on-chip operand path or a dedicated score engine.

This is a functional datapath gap, not a test-harness-only issue. Precomputing Q/K outside RTL or initializing token-dependent Q into Bank 0 would violate the requested end-to-end execution boundary.

### 3.2 Context mix does not select an attention-head feature slice

orcus/rtl/v2/orcus_v2_postprocess_engine.sv uses one staged probability vector for all active feature accumulators. The Rev 1.5 descriptor validator in orcus/rtl/v2/orcus_v2_descriptor_queue.sv currently requires op_arg1 == 0 for opcode 0x0B; op_arg0 carries only feature_count. M8's two heads produce independent Softmax probability vectors and require separate Attn×V reductions over their respective feature slices. The existing 0x0B interface cannot select a nonzero feature offset, so invoking it twice would incorrectly reuse the first feature slice.

A versioned descriptor-contract amendment is needed (or an equivalently explicit new descriptor field) to represent a head's feature base/offset without changing the frozen Rev 1.4 meanings of opcodes 0x01–0x08.

### 3.3 RING_TRANSFER is not currently an activation-to-compute-bank path

orcus/rtl/v2/orcus_v2_ring_bridge.sv serializes Bank-1 words into ring flits and consumes the destination tile's returned flit. In compute mode it checks sign extension and assembles four 20-bit payloads into ring_result. orcus/rtl/v2/orcus_v2_top.sv exposes tile_ingress_* and ring_result as top-level ports; the ring receiver is not wired to a Bank-1 SRAM write client or to the compute engine's activation operands. Consequently RING_TRANSFER is a ring transport/serialization regression, not a mechanism that currently replicates intermediate activations into compute tiles.

The Phase 2B design must explicitly connect ring receive or an internal broadcast/copy adapter to the Bank-1 compute operand layout. Merely issuing opcode 0x03 alongside an MLP does not prove that ring data participates in the MLP.

### 3.4 Integrated formal and host-boundary accounting are not yet present

Run #351's formal job proves the existing accumulator bound module; it is not an integrated top-level SAT proof of bank arbitration, write/read exclusion, address containment, or end-to-end accumulator invariants. Existing primitive logs report engine cycle counts, but they do not provide a unified Phase 2B workload ledger for all host-boundary DMA bytes. The new test harness must count external DMA read/write handshakes separately from initialization-time preload and final output egress, and must fail if any intermediate activation or KV payload crosses the host boundary.

## 4. Required implementation sequence before claiming Phase 2B

1. Freeze a small, explicit M11.5.2/Rev 1.5.2 amendment for (a) dynamic Q/K score operand access and (b) head-specific context feature offset. Preserve all Rev 1.4 opcode 0x01–0x08 semantics and the 512-cycle watchdog.
2. Integrate the ring/broadcast receive path with the actual on-chip activation staging path; define whether the compute array consumes staged Bank-1 rows or a dedicated ready/valid operand interface.
3. Add independent golden-driven closed-loop top-level tests for M5.3 and M6, including activation replication and all intermediate layer results.
4. Add the M8 causal test driver. It must execute Q/K/V projections, KV_APPEND, KV_PREFIX_READ, per-head COMPUTE scores, SOFTMAX, per-head 0x0B context mix, residual adds, RMSNorm and FFN entirely through RTL/on-chip SRAM. Test seq=10,64,256; assert 0-byte host KV spill and 0-byte intermediate activation transfer.
5. Add integrated Yosys SAT proof harnesses for the top-level accumulator/bank invariants, documenting assumptions and bounded state.
6. Run the complete matrix at exact PR head, inspect all job logs and artifacts, calculate artifact SHA-256 receipts, and update main STATUS after each action.

## 5. Evidence discipline

- Current verified primitive receipts remain: 0x09 N=10/64/256 = 23/89/329 cycles; 0x0A = 10/40/160; 0x0B = 21/87/327 cycles. Top-level N=256 primitive receipts remain 329/160/327 cycles respectively.
- These are primitive/individual top-level operation tests only. They are not complete M5.3, M6 or M8 inference cycles.
- No Phase 2B full-workload cycle counts, host-boundary byte totals, 0-byte KV-spill proof, integrated top-level SAT result, or Phase 2B artifact receipt exists yet.
- Do not authorize M11.6 from this audit. M11.6 remains gated on exact-head Phase 2B success and separate owner authorization.
- PR #64 stays Draft/open/unmerged. PR #50 untouched; NEM isolated; Ceres untouched; no force-push.

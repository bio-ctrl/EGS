# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.

# ORCUS M11.5 — Full-Workload Integration Gap Analysis

**Status:** DESIGN GAP / NOT A VALIDATION REPORT  
**Date:** 2026-12-05  
**Baseline:** M11 branch tree a17d44509afeb0eb19a4a85fe83f156b5c7a9fc4  
**Contract:** ORCUS M11 Rev 1.4, frozen; do not silently reinterpret descriptor fields or opcodes  
**PR:** #64 remains Draft/open/unmerged

## 1. What is now verified

The exact source tree associated with Run #312 / 47475476023 passed the repository workflow:

- Python compileall and architecture matrix.
- M10.5 benchmark/report generation.
- Yosys 0.52 SAT for the existing accumulator-bound harness.
- All 31 M10 tests and all 42 ORCUS v2 tests.
- Four-bank SRAM RTL, descriptor queue, sequencer, DMA, compute, ring bridge, vector wrapper, KV adapter and integrated top tests.
- Rev 1.4 Bank-1 address spans [2048,4096) in the Python golden, descriptor queue and adapters.
- Top-level compute primitive: two K chunks, four 20-bit results, final DMA writeback, compared with deterministic Python dot-product expectations.
- Top-level SOFTMAX and RMSNORM at lengths 10, 64 and 256, with bit-exact packed output readback through OUTPUT_WRITEBACK.
- Top-level vector cycle monitor:
  - SOFTMAX: 134 / 209 / 459 cycles at N=10 / 64 / 256.
  - RMSNORM: 12 / 36 / 132 cycles at N=10 / 64 / 256.
- Standalone vector-wrapper Icarus regression:
  - SOFTMAX: 136 / 209 / 459 cycles.
  - RMSNORM: 12 / 36 / 132 cycles.
  - The N=10 SOFTMAX two-cycle difference is the testbench start-edge counting convention. Both testbenches remain below the unchanged 512-cycle bound.

These are primitive and top-path regression results. They are not full M5.3, M6 or M8 model-inference results.

## 2. Why M5.3 and M6 are not yet closed-loop workloads

The current compute engine emits four signed 20-bit accumulator results per descriptor and writes them as 32-bit sign-extended words into Bank 1. It does not implement the complete model-layer postprocessing path required to produce the next layer's packed INT4 activations.

The existing model/compiler flows include host-side requantization between compute stages. That is incompatible with the M10.6/M11 host boundary, which forbids host intermediate activation transfers during inference.

The frozen Rev 1.4 compute descriptor currently requires op_arg0=0, op_arg1=0, and an unused zero slot 3. It does not define a hardware-visible per-layer requantization multiplier/shift, zero point, rounding mode or activation mode. Therefore, no bit-exact, descriptor-driven on-chip requantization semantics can be assumed.

Required hardware capability before claiming M5.3 (8→8→4) or M6 (10→5→3) full inference:

1. A hardware requantization/activation stage that consumes signed accumulator results and emits packed INT4 activations.
2. Exact per-layer scale/multiplier/shift parameters and rounding/saturation semantics matching the existing Python golden.
3. A documented way to store and address those parameters locally without host intermediate transfers.
4. Multi-descriptor output-channel scheduling for layer widths that exceed the four result lanes per compute descriptor.
5. Bank-1 result layout and dependency rules that let the next COMPUTE descriptor consume the prior layer's packed outputs entirely on-chip.

## 3. Why M8 is not yet a closed-loop transformer workload

The current RTL has standalone integer SOFTMAX/RMSNORM, local KV append/prefix, compute primitives and an activation ring. It does not yet implement a complete attention-context-mix and transformer-block dataflow through orcus_v2_top.

The M8 path needs at least:

1. Query/key score generation over the supported key sequence.
2. On-chip use of the SOFTMAX probability vector with the corresponding V-cache rows.
3. A bounded weighted-value reduction/context-mix datapath for up to 256 keys.
4. Residual/skip and projection/FFN dataflow with exact integer rounding and saturation.
5. A local schedule that moves K/V between Bank 2/3 and Bank 1 without host KV or intermediate activation payloads.
6. A 256-token top-level test that verifies K/V residency, sequence ordering, no overflow and exactly zero host KV-spill.

The existing M8 software package's host-managed KV path cannot be reused as evidence for the new autonomous host boundary. The present top-level KV regression covers a functional append/prefix/ring transaction for a single test token, not a full 256-token transformer run.

## 4. Contract and implementation gate

Do not modify the frozen Rev 1.4 descriptor semantics in place.

A new contract revision (proposed Rev 1.5) is required before implementing the full-workload features if they need new descriptor fields, new opcode behavior, new local parameter layouts, persistent partial-accumulator modes, attention context-mix, or residual/activation operations.

Candidate design work for Rev 1.5 must specify, before RTL implementation:

- Per-layer requantization metadata encoding and storage.
- INT20 accumulator to INT4 output rounding, saturation and activation semantics.
- Packed result layout and multi-tile/output-channel scheduling.
- Persistent partial-sum semantics and bounds for K/sequence chunking.
- Attention context-mix arithmetic, accumulator widths, overflow proof and V-cache access.
- Residual/skip and FFN scheduling.
- Bank ownership, SRAM client arbitration and deadlock-free ready/valid dependencies.
- Host boundary invariants and exact zero-spill accounting.
- Golden-model APIs and adversarial tests for lengths 10, 64 and 256.

The 320-bit descriptor width may be retained if the new revision assigns fields and slots precisely; no such assignment is approved by this document.

## 5. Remaining M11.5 acceptance matrix

| Gate | Current evidence | Status |
|---|---|---|
| Four engine adapters | Standalone Icarus/golden regressions | Verified |
| Rev 1.4 Bank-1 2 KiB enforcement | Golden, descriptor queue and adapter boundary tests | Verified |
| Vector watchdog | SOFTMAX max 459 cycles; RMSNORM max 132 cycles | Verified |
| Top compute primitive + DMA egress | Two-K-chunk deterministic dot-product test | Verified |
| Top SOFTMAX/RMSNORM + DMA egress | Bit-exact at 10/64/256 | Verified |
| Top ring/KV primitive | Append/prefix/ring transaction test | Verified for tested token |
| Full M5.3 network | No on-chip requantization/activation chain | Not verified |
| Full M6 network | No on-chip requantization/activation chain | Not verified |
| Full M8 transformer | No attention context-mix/residual full-block path | Not verified |
| 256-token top KV capacity / zero host spill | No full top-level workload/accounting test | Not verified |
| Full-top Yosys equivalence/bounds | Existing SAT job proves accumulator harness only | Not verified |
| ULX3S-85F physical bring-up | No physical programming/measurement evidence | Not started |
| AWS F2 hardware run | No exact device/toolchain run evidence | Not started |

## 6. Next action

Prepare a Rev 1.5 architecture proposal and golden-model delta for explicit owner review. After the new semantics are approved and frozen, implement requantization/activation first, then attention context-mix and residual scheduling, and only then generate the full M5.3/M6/M8 descriptor programs and run the complete top-level 10/64/256 matrix.

Until those gates pass, describe ORCUS v2 as an integrated and verified set of hardware primitives with a validated top-level compute/vector/DMA path—not as a completed full transformer inference chip.

# ORCUS M5.1 — Host-Controlled Quantized Inference Interface (Design v0.1)

**Execution:** EGS-0020 / [Issue #43](https://github.com/bio-ctrl/EGS/issues/43)  
**Branch:** `research/orcus-m5-1-host-inference`  
**Starting point:** PR #38's M4.4 validated tile and M4.5 in-progress branch.

## Design

Use a portable 32-bit AXI4-Lite-style interface: independent AW/W acceptance, one outstanding B response, and one outstanding AR/R transaction. The wrapper owns register state, validation, packed-word staging, and bus handshakes. The M4.4 tile remains the datapath.

| Offset | Register | Semantics |
|---:|---|---|
| 0x00 | CONTROL | bit 0 START pulse; bit 1 IRQ_ENABLE |
| 0x04 | STATUS | bit 0 BUSY; bit 1 sticky DONE; bit 2 sticky ERROR; DONE/ERROR W1C |
| 0x08 | ERROR_CODE | 0 none, 1 busy write, 2 invalid K, 3 range, 4 incomplete word, 5 invalid sequence |
| 0x0C | GEOMETRY | `(LANES << 24) | (WORD_BITS << 16) | DEPTH` |
| 0x10 | BASE_ADDR | first scratchpad row |
| 0x14 | K_LENGTH | row count, 1..DEPTH |
| 0x18 | COMMAND_TAG | host transaction tag |
| 0x1C | MEM_ADDR | A/B word address |
| 0x20 | MEM_SELECT | 0=A, 1=B |
| 0x24–0x30 | DATA0–DATA3 | 32-bit packed-word chunks, little-endian |
| 0x34 | MEM_COMMIT | bit 0 commits selected A/B word |
| 0x38 | RESULT_LO | signed 20-bit result, sign-extended to 32 bits |
| 0x3C | RESULT_HI | zero in v1 |
| 0x40 | RESULT_TAG | tag captured for completed command |
| 0x44 | IRQ_STATUS | bit 0 sticky completion interrupt, W1C |

For LANES=4/8/16/32, each operand word is 16/32/64/128 bits and requires 1/1/2/4 full 32-bit DATA chunks. Partial chunk strobes are rejected. A successful commit pulses exactly one of A_WE/B_WE. Host config and memory writes are rejected while BUSY. Scratchpad contents are not reset. Same-address read/write collision remains prohibited.

START validates K nonzero, K≤DEPTH, BASE_ADDR<DEPTH, and BASE_ADDR+K≤DEPTH. No ABORT is exposed because the tile has no separately verified local transaction-cancel/flush contract. First error code remains sticky until W1C.

## Workload

The initial workload is a deterministic two-layer signed-INT4 MLP at LANES=8: 8 inputs → 8 hidden outputs → 4 final outputs. For each output neuron, the host writes its eight weights to A[0] and the current eight activations to B[0], issues K=1, polls DONE, reads RESULT_LO and RESULT_TAG, and applies integer-only requantization on the host. Quantization uses multiplier=1, shift=2, round-to-nearest ties-away-from-zero, ReLU, and signed-INT4 saturation. The Python oracle is `orcus.quantized_mlp.run_int4_mlp`; every raw MAC is checked against RTL, and Python-derived hidden activations are loaded for layer 2.

## Acceptance

- Icarus verifies independent AW/W handling, register reads/writes, memory commits, START/BUSY/DONE, result/tag, K=0 and out-of-range errors, W1C, and complete 8→8→4 execution.
- The deterministic evidence manifest records input, both weight matrices, quantization, all raw accumulators, intermediate activations, final outputs, and simulation cycle count.
- Exact-head CI passes and uploaded evidence is downloaded, inspected, and SHA-256 verified.
- Preserve M4.4 RTL and Dadda core internals; do not merge PR #38 or PR #22 as part of this milestone.

## Scope limit

This is a single-tile host-orchestrated inference demonstration. It is not DMA, autonomous scheduling, a multi-tile runtime, or silicon validation.


## Execution dependency

This M5.1 branch is stacked directly on PR #38's M4.5-validated head `2f79ab992c10e63ea05eea8e331fafc600df0242`. That base supplies the validated M4.4 tile, the 32-lane timing pipeline, and the strict M4.5 100 MHz acceptance evidence. M5.1 does not copy or independently fork those modules. PR #38 and PR #45 remain Draft/open/unmerged until their respective milestone gates are satisfied.


M4.5 dependency validation: PR #38 exact-head Run #318 (2026-11-28) completed successfully at base commit 2f79ab992c10e63ea05eea8e331fafc600df0242. The integrated M4.5 artifact passed all four 100 MHz timing gates with exact DP16KD counts 2/2/4/8. M5.1 must still pass its own exact-head stacked workflow on this base before Issue #43 is closed.

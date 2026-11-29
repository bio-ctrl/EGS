# ORCUS M5.3 — Weight-Stationary Multi-Batch Reuse

**Execution:** EGS-0045 / Issue #49  
**Branch:** `research/orcus-m5-3-weight-stationary-reuse`  
**Base:** validated M5.2 commit `90cff37f7a78fae0c26c625a237d72307db369f9`  
**Array:** 2×2; four unchanged 8-lane inference tiles; 8 operand DP16KD blocks total

## Objective

Demonstrate weight-stationary execution on the validated M5.2 four-tile array. Layer weights are loaded once into tile-local A-scratchpads and retained across four consecutive signed-INT4 8→8→4 MLP samples. Each sample updates the B-activation memories through the existing shared host register interface, broadcasting each packed activation row to all four tiles.

This milestone deliberately does not expand the array to 16 tiles. The previous 16-tile scaling experiment remains archived in PR #50 and its original branch.

## Resident weight layout

Each tile stores three packed eight-lane weight rows in its A-scratchpad:

| A row | Tile 0 | Tile 1 | Tile 2 | Tile 3 |
|---:|---|---|---|---|
| 0 | Layer 1 neuron 0 | neuron 1 | neuron 2 | neuron 3 |
| 1 | Layer 1 neuron 4 | neuron 5 | neuron 6 | neuron 7 |
| 2 | Layer 2 neuron 0 | neuron 1 | neuron 2 | neuron 3 |

This maps the 8-output first layer into two four-tile dispatch groups and the 4-output second layer into one four-tile dispatch group. The A and B memories are read at the same base row by each tile's existing K-loop controller.

## Per-sample activation schedule

For each sample:

1. Pack and broadcast the 8-input vector to B row 0 on all four tiles; dispatch A/B row 0 to compute Layer-1 neurons 0–3.
2. Broadcast the same input vector to B row 1; dispatch row 1 to compute Layer-1 neurons 4–7.
3. Apply the exact Python integer requantization/ReLU/INT4 saturation between layers.
4. Broadcast the eight hidden activations to B row 2; dispatch row 2 to compute Layer-2 neurons 0–3.
5. Drain and compare all 12 raw accumulators/tags and all four final outputs against `orcus.quantized_mlp.run_int4_mlp`.

The activation write uses TILE_MASK=0xF. The regression reads back the four tile-local B memories to verify that the same activation word reached every tile. It checks that all resident A rows remain bit-identical after every sample.

## Baseline and measurement contract

Run both modes against the same four input vectors, weights, RTL, command schedule, and testbench:

- **Naive reload:** rewrite the 12 tile-local A rows before each sample (48 weight commits total).
- **Weight-stationary:** write the 12 A rows once before the four-sample sequence (12 weight commits total).

Each operand commit is modeled as five host register writes (TILE_MASK, MEM_SELECT, MEM_ADDR, DATA, MEM_COMMIT). Each dispatch is five writes (TILE_MASK, COMMAND_TAG, BASE_ADDR, K_LENGTH, CONTROL); each result pop is one write. Both modes issue 12 B commits, 12 dispatches, and 48 result pops.

Expected interface transaction invariants:

| Metric | Naive reload | Weight-stationary |
|---|---:|---:|
| A/weight commits | 48 | 12 |
| Weight-load bus writes | 240 | 60 |
| B/activation commits | 12 | 12 |
| Activation-load bus writes | 60 | 60 |
| Dispatch bus writes | 60 | 60 |
| Result-pop bus writes | 48 | 48 |
| Total host write transactions | 408 | 228 |

The expected reduction is 75% in weight-load bus writes and 44.1176% in total host writes. The test measures complete end-to-end cycles from the first weight preload through the final result pop for each mode. CI output, not this expected-count table, is the source of measured cycle counts and realized throughput.

## Hardware implementation gate

Re-run the actual four-tile hierarchy through Yosys and nextpnr for Lattice ECP5 `LFE5U-85F-6BG381C`, `CABGA381`, speed grade 6, with a 100 MHz target. Require exactly 8 DP16KD blocks for the A/B scratchpads and post-route Fmax ≥100 MHz. Verify that A/B memories do not fall back to distributed RAM. Report the full resource inventory and critical path. External I/O is unconstrained; this remains internal FPGA implementation evidence, not board-level timing or silicon measurement.

## Acceptance

M5.3 is complete only after:
- exact-head Icarus simulation and Python-golden comparisons pass for all four samples;
- A-scratchpad weights remain unchanged across all four samples;
- all B activation broadcasts are verified at all four tile memories;
- naive and stationary bus transactions and complete cycle counts are emitted and compared;
- exact 8-DP16KD mapping and ≥100 MHz ECP5 post-route timing pass;
- all M5.2/M4.5/M4.4 regressions remain passing;
- all uploaded artifact ZIPs are independently SHA-256 checked against GitHub metadata;
- the report and STATUS.md record exact source SHA, tool versions, measurements, reports, and artifact receipts.

Until every gate passes, Issue #49 remains OPEN and M6 remains blocked.

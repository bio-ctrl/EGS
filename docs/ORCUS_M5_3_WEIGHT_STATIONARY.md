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


## Final validation record — exact final branch head

**Acceptance source:** dedicated workflow push Run #3, ID `46319471701`, exact source commit `66fff7d1fd78d361c06895e69183f843f59e2d9d`; overall conclusion SUCCESS. The PR #51 base is the zero-code pointer `research/orcus-m5-2-validated-base` at exact M5.2 commit `90cff37f7a78fae0c26c625a237d72307db369f9`. PR #51 remains Draft and unmerged.

### Functional and oracle results

The exact-head Icarus/Python-golden job passed. The pre-existing M5.2 four-tile RTL regression passed in the same job. The M5.3 regression ran four consecutive signed-INT4 8→8→4 samples and compared every layer's raw accumulators, result tags, and final output with `orcus.quantized_mlp.run_int4_mlp`. It checked that the 12 tile-local A weight rows were bit-identical across all four samples and that each B activation row reached all four tile memories.

| Measured metric | Naive reload-every-sample | Weight-stationary |
|---|---:|---:|
| Weight commits | 48 | 12 |
| Weight-load bus writes | 240 | 60 |
| Activation commits | 12 | 12 |
| Activation-load bus writes | 60 | 60 |
| Total host write transactions | 408 | 228 |
| End-to-end cycles | 2,632 | 1,732 |
| Samples per cycle | 0.00151976 | 0.00230947 |

Weight-load bus transactions fell **75.00%** (240→60); total host writes fell **44.12%** (408→228); cycle count fell **34.19%** (2,632→1,732). The measured cycle ratio is **1.5196×** in favor of weight-stationary execution. Activation traffic is unchanged, as expected. These are cycle and host-register transaction counts from the same RTL simulation/testbench; they are not physical off-chip bandwidth or silicon throughput measurements.

Final outputs for the four samples: `[0,7,0,4]`, `[0,0,0,7]`, `[7,0,5,2]`, `[4,0,0,2]`. Full inputs, intermediate quantized activations, raw accumulators, metrics, and simulator stdout are preserved in the simulation artifact's `results.json`.

### Exact-head ECP5 implementation

The exact-head ECP5 job passed on Lattice `LFE5U-85F-6BG381C`, package `CABGA381`, speed grade 6, 100 MHz target, seed 1. Toolchain: Yosys 0.33 (git SHA `2584903a060`), nextpnr-ecp5 0.6-3build5, Python 3.11.18.

| Resource / metric | Exact-head result |
|---|---:|
| Tiles / lanes | 4 / 8 per tile |
| DP16KD | **8 exactly** |
| LUT4 | 4,584 |
| TRELLIS_FF | 3,559 |
| TRELLIS_COMB | 5,170 |
| CCU2C | 222 |
| PFUMX | 1,018 |
| L6MUX21 | 488 |
| MULT18X18D | 0 |
| TRELLIS_RAM16X2 | 0 |
| TRELLIS_DPR16X4 | 0 |
| Post-route Fmax | **102.8277588 MHz** |
| Routed period | 9.725 ns |

Synthesis inventory and Yosys logs independently confirm exactly eight A/B scratchpad mappings through the ECP5 DP16KD primitive (one A and one B memory per tile), with no distributed-RAM fallback. The detailed 29-step critical path is the result-FIFO reservation feedback path: `reserved_slots` FF → `reservation_total` CCU2C carry chain → `pop_fire` carry/LUT network → tile 3 `result_valid` → `reserved_slots` FF input. Delay: 0.525 ns clk-to-Q + 3.745 ns logic + 5.455 ns routing = 9.725 ns. External I/O is unconstrained in this low-I/O internal timing harness; this is FPGA implementation evidence, not board-level timing or silicon characterization.

### Artifact receipts

All four artifact ZIPs from the final exact-head push Run #3 were downloaded and independently SHA-256 checked against GitHub artifact metadata:

| Artifact | GitHub artifact ID | SHA-256 |
|---|---:|---|
| `orcus-m5-3-weight-stationary-ecp5` | 15333447555 | `68fa6dde09d25db53c5c0510eddb6c65d7e7e79db704f26bfe3f30112493f440` |
| `orcus-m5-3-weight-stationary-simulation` | 15332658300 | `037203636b3da089f01ed2e25f8fa2d790dd998cbcb8cf397f5440b5408ef9cc` |

Earlier duplicate run artifacts were also downloaded and matched their metadata, but the two above are the authoritative final-head receipts. The final ECP5 `results.json` records `source_commit=66fff7d...`; the simulation artifact is from the same exact-head run. The ZIP hashes above are independently computed from the downloaded files.

### Acceptance decision

**M5.3 accepted and complete at exact source SHA `66fff7d1fd78d361c06895e69183f843f59e2d9d`.** The exact-head simulation/golden, weight-retention, activation-broadcast, transaction/cycle comparison, exact 8-DP16KD mapping, ≥100 MHz post-route, and artifact SHA-256 gates passed. PR #51 remains Draft/unmerged pending review; no merge is authorized by this milestone acceptance. Issue #49 may now be closed. M6 may begin from this validated M5.3 head. The old 16-tile scaling audit PR #50 and branch remain historical and untouched.

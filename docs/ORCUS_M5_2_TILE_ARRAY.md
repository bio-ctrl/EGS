# ORCUS M5.2 — 2×2 Multi-Tile Array

**Execution:** EGS-0023 / Issue #46  
**Branch:** research/orcus-m5-2-multi-tile-array  
**Base:** updated M5.1 head c6bb2a97979966ff901c1aa0fa5415ee06bd272e  
**RTL top:** orcus_tile_array_2x2, LANES=8, four tiles, FIFO_DEPTH=16

## Architecture

The array instantiates four unchanged orcus_inference_tile instances, indexed 0–3 in row-major 2×2 order. Every tile owns its A and B 16,384-bit 1R1W operand scratchpads and its own K-loop controller and Dadda pipeline. The array owns the single 32-bit AXI4-Lite-style host register interface, dispatch mask, command tags, per-tile write enables, and result collector.

The shared host bus is intentionally serialized at the register-transaction level. The compute engines are dispatched concurrently: a START with TILE_MASK=0xF asserts all four tile start bits from the same control-register acceptance edge. The tile engines then read their local synchronous memories and execute independently. The M5.2 array opts into one additional A/B operand-output register between the DP16KD read outputs and each Dadda core; the inference-tile default remains unchanged for M4.4/M4.5/M5.1 users, and the valid/tag pipeline advances by the same cycle.

## Host register map

All addresses are byte offsets. Writes use independent AW and W handshakes, one outstanding write response, and one outstanding read response.

| Offset | Register | Meaning |
|---:|---|---|
| 0x00 | CONTROL | bit 0 START; bit 1 IRQ_ENABLE |
| 0x04 | STATUS | bit 0 any tile busy; bit 1 any sticky DONE; bit 2 result FIFO nonempty; bit 3 sticky ERROR; DONE bits are cleared by writing the tile mask to [3:0], ERROR by writing bit 2 |
| 0x08 | ERROR_CODE | sticky first error code |
| 0x0C | TILE_MASK | selected tiles, bits 0–3 |
| 0x10 | COMMAND_TAG | 16-bit command tag captured independently by each selected tile at dispatch |
| 0x14 | BASE_ADDR | shared base row |
| 0x18 | K_LENGTH | shared K row count |
| 0x1C | MEM_ADDR | selected tile-local operand row |
| 0x20 | MEM_SELECT | 0=A weights, 1=B activations |
| 0x24 | DATA | one packed 32-bit eight-lane signed-INT4 word |
| 0x28 | MEM_COMMIT | bit 0 commits DATA to selected tile memory(s) |
| 0x2C | RESULT_STATUS | result FIFO occupancy |
| 0x30 | RESULT_DATA | sign-extended 20-bit head result |
| 0x34 | RESULT_META | bits [17:16] tile ID; bits [15:0] command tag |
| 0x38 | RESULT_POP | write bit 0 to consume head result |
| 0x3C | BUSY_MASK | per-tile busy bits |
| 0x40 | DONE_MASK | per-tile sticky completion bits |
| 0x44 | FIFO_RESERVED | reserved result slots for in-flight commands |

A writes require a one-hot TILE_MASK so each tile can receive independent weights. B writes accept any nonzero mask and broadcast the same activation word to the selected tiles. Any operand commit targeting a busy tile is rejected. The array does not permit host writes to a selected tile while it computes.

## Result backpressure and reservation

The inherited inference tile has a one-cycle result_valid pulse and no result-ready input. The array therefore does not pretend it can stall a tile after completion. Instead, every accepted dispatch reserves one FIFO slot per selected tile before asserting START. The dispatch is rejected if fifo_count + reserved_slots + selected_tile_count would exceed the 16-entry result FIFO. Each tile result converts one reserved slot into one FIFO entry. The FIFO supports up to four simultaneous writes in deterministic ascending tile-ID order and one host pop per cycle. This reservation invariant prevents result loss under arbitrary host read backpressure, provided the tile produces at most one result per accepted command.

Each FIFO record contains tile ID, the command tag captured at dispatch, and the signed 20-bit result. For this v1 mapping, the output-neuron index is recovered from the software schedule's group number plus tile ID.

## MLP mapping and reference

The test uses the deterministic M5.1 signed-INT4 8→8→4 MLP and its integer-only quantization contract. Layer 1 is split into two four-neuron groups; each group loads four distinct A rows, broadcasts the shared B activation vector, and dispatches all four tiles concurrently. Layer 2 loads four distinct A rows and broadcasts the eight hidden activations, then dispatches all four tiles concurrently. The host applies the same Python requantization between layers; the RTL tiles return raw dot-product accumulators.

The independent Python scheduler records layer, group, tile ID, neuron index, command tag, raw accumulator, and activation. The RTL regression compares every returned raw accumulator and tag with the Python oracle, verifies that four same-geometry K=1 tiles assert result_valid on the same clock edge, and compares the final outputs. A separate instrumented M5.1 single-tile simulation measures the same load/execute/drain window so the speedup ratio is based on like-for-like workload cycles. The historical M5.1 end-to-end test count of 1,111 cycles is also reported separately and must not be confused with the isolated workload window.

## Edge-case verification

The RTL regression includes:
- immediate busy-tile operand commit rejection;
- partial mask dispatch to tiles 0 and 2 only;
- holding all four completed results while the host stalls, checking FIFO count and stable head data;
- deterministic tile-ID/tag collection and result draining;
- synchronous reset during active tile execution, verifying busy, FIFO occupancy, and reserved slots clear without stale results.

## ECP5 implementation gate

The ECP5 benchmark generates the validated 8-lane Dadda core and a low-I/O AXI master harness that writes four distinct A words, broadcasts one B word, and dispatches all four tiles. It synthesizes the actual four-tile array hierarchy for LFE5U-85F-6BG381C / CABGA381 / speed grade 6, verifies exactly eight DP16KD blocks in the mapped Yosys netlist and post-route nextpnr utilization, and requires achieved Fmax ≥100 MHz. The external I/O ports are unconstrained by design; this is internal FPGA architecture timing evidence, not board-level timing or silicon validation.

## Acceptance

M5.2 is not validated until exact-head CI passes the M5.1/M4.4 regressions, this four-tile Icarus workload and edge tests, the full-array Yosys/nextpnr gate, and every required artifact ZIP has been downloaded, inspected, and SHA-256 checked against GitHub artifact metadata. Record exact run ID, head SHA, metrics, critical path, cycle counts, and artifact digests in STATUS.md and Issue #46.


## Validated Run #335 results (2026-11-28)

**Exact-head workflow:** Run #335, ID 46195707084, completed SUCCESS on head 8061d2290773f2d12432cd1655146eb5b090da07. Both general and ECP5 jobs passed, including the full unit suite, Python compileall, M4.4 SAT/golden checks, M5.1 host-driven workload, M5.2 four-tile simulation, M4.5 integrated-tile P&R, scratchpad DP16KD inference, 32-lane harness, and M5.2 full-array ECP5 P&R.

**Parallel workload:**
- Array: 704 load/execute/drain cycles.
- Single-tile M5.1 equivalent window measured in the same testbench: 1,003 cycles.
- Like-for-like speedup: 1.4247159× (29.81% of baseline cycles saved; 42.47% more throughput by cycle ratio).
- Historical M5.1 complete test total: 1,111 cycles. Comparing 1,111 to 704 gives 1.578125×, but that is not the like-for-like workload window and is not the reported speedup.
- Layer 1 raw accumulators: [-18, 15, -64, -31, 2, -13, 4, -43].
- Layer 2 raw accumulators: [-14, 28, -10, 16].
- Hidden activations: [0, 4, 0, 0, 1, 0, 1, 0].
- Final outputs: [0, 7, 0, 4].
- All four selected tile result_valid pulses align on the same clock edge for equal-geometry K=1 dispatches. Tile IDs and command tags matched the Python schedule.
- Busy-write rejection, partial mask 0b0101, FIFO head stability under host backpressure, deterministic drain, and reset-mid-flight cleanup all passed.

**ECP5 full-array result:** LFE5U-85F-6BG381C, CABGA381, speed grade 6, seed 1, 100 MHz target. Mapped Yosys: 8 DP16KD exactly, 4,584 LUT4, 3,559 TRELLIS_FF, 222 CCU2C, 1,018 PFUMX. Post-route: 5,170 TRELLIS_COMB, 3,559 TRELLIS_FF, 8 DP16KD, Fmax 102.827759 MHz, period 9.725 ns. Critical path is reservation/FIFO-control feedback: reserved_slots → reservation_total → pop/result-valid control → reserved_slots; clk-to-Q 0.525 ns, logic 3.745 ns, routing 5.455 ns, total 9.725 ns. The optional M5.2 operand-output register removed the previous scratchpad-to-Dadda path from the critical-path maximum.

**Artifact receipts (all 10 Run #335 ZIPs independently downloaded/inspected and SHA-256 matched to GitHub metadata):**
- M5.2 simulation, artifact 15283178829: 250ea62926c7df84c18a02bebc13b93b6e4e649cc06d51f9acbef21baeb628ca
- M5.2 ECP5, artifact 15284100357: eefd6a31a82a2403cc6b6e0871c27378a0192fb9be6906f7bdf1f57675194054
- M5.1 host workload, artifact 15283692271: e5a09b48868fe549408d107c2a8f9f2ebd90183a036f52565052277b5a181202
- M4.5 integrated tile, artifact 15283172672: 05bd3c1bf32af5cdcf99f2b621e6f2f6b93283b02e5aca6ee507222298239c75
- M4.4 inference tile, artifact 15282929886: 787b3050c62f7338043cb0a04e4a18078f57487113ace6167b120b3fb7d5f880
- Pipelined Dadda ECP5, artifact 15283965579: cc73a9e6fcc34f3df6eb54fbf4191093084ccaa2d5a3aeff2643323b0ffe3a76
- Scratchpad ECP5, artifact 15283747330: 045ee880c7d6d2330818374557e2052076144f882c6402fd2b0cc1beeeb9272a
- ECP5 P&R matrix, artifact 15283139462: 83de1c02c3ab1a759a4b9bf7998cfd7c68d92ee59c30a81dc6c1893279365362
- Lane scaling, artifact 15284355057: db059f79c2845b6142297e2e53b4c059c53b6bac3ecf938b0bb216a075985456
- Signed INT4 benchmark, artifact 15284060109: e6557f0394c36c6614c96e10a3fe4e4ca9e1db3329d7e98d598fdd30bc6d4c22

The ECP5 harness has unconstrained external I/O ports. These are internal FPGA architecture timing results, not board-level timing or silicon validation.

**M5.2 status: VALIDATED.** Issue #46 is ready to close after the matching STATUS.md update and M5.3 ledger/branch creation.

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

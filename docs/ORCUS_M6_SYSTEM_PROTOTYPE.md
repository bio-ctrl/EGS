# ORCUS M6 — System-Level Prototype Architecture

**Issue:** #52  
**Branch:** research/orcus-m6-system-prototype  
**Starting commit:** 106145a3e1e74f5d24323e04426b301872891315 (accepted M5.3)  
**Baseline:** four 8-lane tiles, 2×2 array, eight ECP5 DP16KD scratchpad blocks, 102.8277588 MHz prior post-route result.

## 1. Objective and boundary

M6 turns the validated ORCUS array into an executable system prototype. A Python model compiler will lower a declarative sequential signed-INT4 dense network into packed tile-local weight images, shared activation images, and an explicit register-command schedule. A runtime will execute that schedule against the existing four-tile RTL, compare intermediate values with an independent integer oracle, and emit benchmark and hardware-package artifacts.

The first implementation targets the operator already defined by the RTL/oracle contract: output-major signed-INT4 dense layers with integer requantization and ReLU. The existing M5.x golden helper currently enforces ReLU; general activation support must be implemented in the new oracle, not inferred. Unsupported operators must fail closed with explicit errors.

This is a compiler/runtime milestone, not an RTL expansion. Preserve the M5.3 RTL and exact 2×2 physical baseline unless a separately reviewed issue justifies hardware changes.

## 2. Hardware contract to compile against

- Four tiles, IDs 0–3, eight signed-INT4 lanes per tile.
- Each tile has a 16,384-bit A scratchpad and B scratchpad. At 32 bits per packed word, each memory has 512 rows.
- One 32-bit memory word contains eight signed INT4 values, lane 0 in bits [3:0], lane 7 in bits [31:28].
- A-memory writes are one-hot per tile. B-memory writes use the tile mask to broadcast the same word to selected tiles (normally 0xF).
- A and B use the same K-row address range for one dot-product dispatch. The compiler splits a vector into consecutive groups of eight lanes; K_LENGTH = ceil(input_width / 8).
- Register map: CONTROL 0x00, TILE_MASK 0x0c, COMMAND_TAG 0x10, BASE_ADDR 0x14, K_LENGTH 0x18, MEM_ADDR 0x1c, MEM_SELECT 0x20, DATA 0x24, MEM_COMMIT 0x28, RESULT_STATUS 0x2c, RESULT_DATA 0x30, RESULT_META 0x34, RESULT_POP 0x38.
- A dense layer's output neurons are scheduled in groups of four. Within each group, output row group*4 + tile_id is assigned to tile tile_id; the final partial group masks inactive tiles.
- Per-tile A/B row capacity is 512. Therefore the current maximum input width per single dot product is 4096 INT4 values. Larger K dimensions require explicit chunked accumulation or a documented capacity rejection; never silently truncate.
- Each tile produces raw dot-product accumulators. Python/runtime requantization between layers must exactly match the integer golden contract.

## 3. Compiler intermediate representation

The compiler should produce a versioned, deterministic package:

- model.json: validated normalized model metadata and quantization contract.
- weights/: packed A-scratchpad words by layer/output-group/tile/K-row.
- inputs/: optional packed sample activation images.
- schedule.json: ordered command IR with op type, layer/group/tile mask, memory row, packed word, command tag, K length, and dependency metadata.
- golden.json: per-sample/per-layer raw accumulators, quantized activations, and final outputs.
- manifest.json: schema version, source commit, compiler version, input hashes, generated file hashes, dimensions, row occupancy, and transaction counts.

Compiler stages:

1. Parse and validate the declarative model.
2. Validate sequential layer shape compatibility and signed-INT4 ranges.
3. Normalize quantization metadata to integer multiplier/shift parameters.
4. Partition output neurons into groups of four.
5. Pack each output row into ceil(input_width/8) little-lane-first 32-bit words.
6. Produce deterministic A-write, B-broadcast, dispatch, result-collect, and host-requantization schedule records.
7. Evaluate all supplied samples with a standalone Python integer oracle and attach expected intermediates.
8. Verify packing round trips and every schedule address/mask/length/tag before writing the package.

## 4. Runtime contract

The runtime consumes only a validated compiled package. It must:

- replay host register writes in the documented order and honor ready/valid handshakes;
- load A weights once per resident layer/output-group where memory scheduling permits;
- broadcast B activations to all participating tiles;
- dispatch with unique deterministic tags and collect results by tile/tag rather than assuming FIFO arrival order;
- perform exact host-side requantization between layers;
- preserve result FIFO backpressure and only pop results after validating metadata;
- compare every raw accumulator and intermediate activation with the package's Python golden results;
- record command-level and sample-level cycle/transaction metrics.

Initial runtime can use a generated Icarus testbench or a small deterministic driver harness. The choice must be documented and reproducible. The host simulator is not a substitute for physical board I/O.

## 5. Weight-stationary schedule

For a batch of samples, the runtime should retain a layer/output-group's A words while applying successive B activation vectors, then advance to the next output group/layer. Because intermediate activations depend on prior layer outputs, the runtime may need layer-wise batch scheduling: compute a given layer for all samples, retain weights, then proceed to the next layer. Report any reload required by scratchpad capacity or schedule conflicts.

For models whose weight group cannot remain resident while the next group is loaded, use a clearly measured group-wise reuse policy. Do not claim the entire model is resident when only one four-neuron group is.

## 6. Benchmark methodology

Report separately:

- model parse/validation and compile wall time;
- generated schedule command count;
- A-weight commits and host register writes;
- B-activation commits and host register writes;
- dispatch and result-pop transactions;
- simulated end-to-end cycles, per-layer cycles, and samples/cycle;
- tile active cycles/utilization and scratchpad row occupancy;
- golden mismatch count (must be zero);
- Yosys cell inventory, nextpnr post-route Fmax, critical path, and tool versions.

Keep wall-clock runtime, simulated clock cycles, and post-route clock frequency distinct. Do not multiply cycle counts by an unconstrained timing assumption and call the result measured application latency without stating the assumptions.

## 7. Hardware package and bitstream check

The package should include the RTL source manifest, generated model images, schedule, constraints, synthesis JSON/log, nextpnr report/log, routed configuration, device/package/speed grade, exact source SHA, and SHA-256 receipts.

Investigate whether the installed ECP5 flow provides ecppack and whether the selected output is a valid supported input to it. If available, run the packer and verify the produced bitstream file and digest. If the current P&R output is already a routed text configuration or the required board-specific inputs are absent, report that limitation explicitly; do not invent a bitstream or claim board programming.

## 8. M6 staged acceptance

- M6.1 Model schema + golden compiler: deterministic model schema, validation, pack/unpack, generalized independent integer oracle, and compiler unit tests.
- M6.2 Tile/memory planner + command IR: four-tile output grouping, row allocation, exact masks/tags/K lengths, capacity checks, and schedule validation.
- M6.3 RTL runtime: execute at least two different multi-layer models and multiple samples on the unchanged M5.3 RTL; exact intermediate golden match.
- M6.4 System benchmark: machine-readable report with compile/runtime/cycle/transaction/tile/memory metrics.
- M6.5 Hardware package: reproducible ECP5 synthesis/P&R and ecppack availability/result, manifest, logs, and verified SHA-256 artifacts.

Each sub-milestone needs deterministic tests and its own evidence. Keep the M6 PR Draft and unmerged until all gates pass and explicit merge authorization is given.

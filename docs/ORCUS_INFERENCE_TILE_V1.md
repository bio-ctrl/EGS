# ORCUS MAC + Local-Memory Inference Tile v1 — M4.1 Contract

**Status:** M4.1 Python reference model, M4.2 synchronous A/B scratchpads, and M4.3 K-loop controller/tag RTL are implemented; downstream accumulator integration remains later work.

## 1. Scope and baseline

M4.1 defines the signed-INT4 arithmetic reference, fixed parameter relationships, packed-word convention, and host/compute interface contract. The validated Run #267 pipelined Dadda row-dot-product core is reused unchanged in later milestones. It accepts one row of signed INT4 A/B operands per cycle and has execution-verified latency L = 6 / 8 / 10 / 11 cycles for 4 / 8 / 16 / 32 lanes.

The inference tile adds two local operand memories and a K-row full-precision accumulator. The local memories, controller, and accumulator are not implemented in M4.1.

## 2. Fixed v1 parameters

Each operand scratchpad contains exactly 16,384 logical bits (2 KiB). A word stores N signed INT4 values.

| Lanes N | Word width | Depth | Dot width W_DOT | Core latency L | Address width | K-length width | Accumulator width W_ACC |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 16 bits | 1,024 | 10 bits | 6 | 10 bits | 11 bits | 20 bits |
| 8 | 32 bits | 512 | 11 bits | 8 | 9 bits | 10 bits | 20 bits |
| 16 | 64 bits | 256 | 12 bits | 10 | 8 bits | 9 bits | 20 bits |
| 32 | 128 bits | 128 | 13 bits | 11 | 7 bits | 8 bits | 20 bits |

There are two independent scratchpads, A and B: 32,768 logical bits total (4 KiB), or 4,096 INT4 values per operand.

- W_DOT = 8 + ceil(log2(N)).
- K_MAX = memory depth = 16,384 / (4N).
- W_ACC = W_DOT + ceil(log2(K_MAX)) = 20 bits for all supported N.
- result_data is signed 20-bit two's-complement.
- The memory-depth and width relationships are assertions, not synthesis evidence. DP16KD inference and packing are verified in M4.2/M4.5.

## 3. Signed arithmetic reference

Each operand element is a signed two's-complement INT4 value in [-8, 7]. For row r:

    dot(r) = sum(A[r][i] * B[r][i], i = 0 .. N-1)

One product is in [-56, 64], so a row dot product is bounded by:

    -56N <= dot(r) <= 64N

For a request of K rows:

    result = sum(dot(r), r = 0 .. K-1)
    -56NK <= result <= 64NK

At maximum depth, N*K_MAX = 4,096 for every supported configuration. Therefore the full result range is [-229,376, 262,144], which fits in signed 20-bit range [-524,288, 524,287]. V1 performs no truncation, saturation, or rounding in the accumulator.

The Python reference model in orcus/inference_tile.py is the M4.1 golden oracle. It validates lane count, row length, signed INT4 range, K bounds, exact arithmetic, and result-width fit.

## 4. Packed operand word convention

For an N-lane word, lane 0 occupies bits [3:0], lane 1 occupies [7:4], and lane i occupies bits [4i+3:4i]. Each nibble is two's-complement signed INT4. The least-significant nibble is lane 0.

The host write interface uses independent enables for A and B:

- wr_addr: address of the word to write.
- a_we / b_we: independent write enables.
- a_wdata / b_wdata: N*4-bit packed operand words.

The host may write only while busy is low. Compute reads and host writes are not allowed to collide at the same address. V1 does not define read-during-write behavior.

## 5. Compute interface

| Signal | Direction | Width / type | Contract |
|---|---|---|---|
| clk | input | 1 | Rising-edge clock |
| reset | input | 1 | Synchronous active-high reset |
| wr_addr | input | ceil(log2(depth)) | Host write address |
| a_we, b_we | input | 1 each | Independent operand write enables |
| a_wdata, b_wdata | input | N*4 each | Packed signed INT4 words |
| start | input | 1 | Request acceptance when idle |
| base_addr | input | ceil(log2(depth)) | First row address |
| k_length | input | ceil(log2(depth+1)) | Number of rows, 1 through depth |
| busy | output | 1 | High from accepted start through completion |
| done | output | 1 | One-cycle completion pulse |
| result_valid | output | 1 | One-cycle pulse with done |
| result_data | output | signed 20 | Full-precision accumulated result |

A request reads K consecutive addresses: base_addr through base_addr + K - 1. Address wrap is forbidden. The request must satisfy:

- 0 <= base_addr < depth
- 1 <= k_length <= depth
- base_addr + k_length <= depth

A start presented while busy is high is not accepted. Host writes are permitted only while idle. The v1 design has one accumulation context, no DMA, and no interleaved contexts.

On completion, done and result_valid assert together for one cycle. result_data holds the last completed result until the next completion or reset. Reset clears controller state, read/valid/tag pipelines, accumulator, done, busy, and result_valid. Scratchpad contents are not reset and are unspecified after power-up/reset.

Invalid requests and prohibited write/read collisions are outside the legal interface contract and must be caught by M4.1 software assertions and later RTL simulation assertions. The v1 interface has no error output.

## 6. Request-to-result latency correction

The earlier shorthand L+2 is only correct for a one-row request (K = 1). For a general K-row request, rows are issued one per cycle:

1. For 4/8/16 lanes, the first synchronous memory read is issued on the start-acceptance edge. For 32 lanes, request acceptance is registered and the first read is issued on the following edge to break the integrated controller-to-scratchpad timing path.
2. The final of K reads is issued K-1 cycles after acceptance.
3. The synchronous read contributes one cycle before the final row enters the Dadda core.
4. The Dadda core contributes L cycles.
5. The accumulator result register contributes one cycle.

Under this edge-count convention, the target is:

    request_to_result_cycles(K) = K + L + 1 + START_PIPELINE

where `START_PIPELINE = 2` for 32 lanes (one request-acceptance stage plus one DP16KD-output-to-Dadda-input stage) and `0` for 4/8/16 lanes.

For K = 1 this reduces to L + 2. For 32 lanes, L = 11, so the target is 13 cycles for K=1 and 140 cycles for K=128. These are derived design targets, not measured RTL behavior. M4.3/M4.4 must prove the exact edge alignment with cycle-accurate tests and formal checks before any latency claim is promoted to verified evidence.

## 7. M4.2 scratchpad RTL contract

The M4.2 RTL implements each operand store as a synchronous simple-dual-port RAM (one host write port and one compute read port). A and B are independent instances with independent write enables and data buses; both use the same host write address and compute read address in the inference-tile wrapper.

- Word width is exactly N*4 bits; depth is exactly 16,384/(N*4) words.
- Reads are registered on the rising edge when rd_en is high; rd_data holds when rd_en is low.
- Writes commit on the rising edge when the corresponding operand write enable is high.
- A read and write may occur on the same edge only when their addresses differ.
- Same-address read/write collisions are prohibited and are simulation-fatal. No read-first or write-first semantics are specified or relied upon.
- Memory contents are not reset; only read data is registered. The inference tile controller is responsible for preventing reads of uninitialized rows.
- The RTL's block-RAM attribute is an implementation hint, not evidence. M4.2 acceptance requires mapped Yosys JSON to contain exactly 1/1/2/4 DP16KD blocks per operand for 4/8/16/32 lanes, with no distributed-RAM cells or generic memory cells remaining. LUT4 glue logic is reported separately.
- A low-I/O 32-lane harness is used for nextpnr placement because exposing the full two-memory data interface exceeds the selected package's user-I/O count. External IO constraints remain absent; this P&R is not board-level validation.


## 8. M4.3 K-loop controller and tag timing

The M4.3 controller issues one contiguous A/B row read per cycle. It is parameterized by the same four lane geometries and derives `DEPTH`, `ADDR_WIDTH`, and `K_WIDTH` from the fixed 16,384-bit operand capacity.

### Request acceptance and bounds

- `start` is accepted only while idle, or on the exact `pipeline_done` edge of the preceding transaction. A start while busy is ignored; it cannot replace or interleave the active request.
- A request is accepted only when `1 <= k_length <= DEPTH`, `base_addr < DEPTH`, and the widened end-exclusive sum `base_addr + k_length <= DEPTH`. The sum is extended before comparison, so address arithmetic cannot wrap at the address width.
- `K=0`, out-of-range base/end addresses, and a same-cycle host write to the first requested address are rejected without asserting `rd_en` or any tag.
- Host writes are permitted only while `busy=0`. A host write while busy, a read/write same-address collision, or `pipeline_done` before the final row has been issued is simulation-fatal. The v1 interface has no error output.
- There is one accumulation context. A new request may be presented with `start` on the completion edge, allowing the next first-row read on that edge with no additional inter-transaction acceptance bubble.

### Synchronous read and tag edge convention

The controller drives `rd_en` and `rd_addr` combinationally for the upcoming rising edge. The scratchpad captures the addressed word on that edge. In parallel, the controller registers `valid`, `first`, and `last` from the exact same read-issue event. Immediately after the edge, each asserted tag describes the corresponding registered `a_rd_data` / `b_rd_data` word. A read-disabled cycle clears all three tags; scratchpad data itself holds per M4.2.

For row index `i`, addresses are `base_addr + i` for `i=0..K-1`. `first` is true only for `i=0`, `last` only for `i=K-1`, and `valid` is true on every issued row. For `K=1`, first and last assert together on the sole valid beat. Tags are cleared by synchronous reset and cannot survive a rejected request or reset abort.

The controller exposes `pipeline_done` as an integration input from the downstream Dadda-plus-accumulator result path. It holds `busy` through pipeline drain, and clears it on result completion. The request-to-result edge count from acceptance is `K + L + 1` for 4/8/16 lanes and `K + L + 2` for 32 lanes. M4.3/M4.4 regressions cover the geometry-specific first-read schedule and use the execution-verified Dadda `L` values 6/8/10/11. This controller milestone verifies issue/tag alignment and request sequencing, not the complete arithmetic accumulator.

## 9. M4.1 acceptance checklist

- [x] Pure-Python signed INT4 row-dot-product and K-row MAC reference.
- [x] Fixed memory dimensions, W_DOT/W_ACC, address widths, K widths, and Run #267 core latency constants.
- [x] Packed INT4 nibble ordering and round-trip helpers.
- [x] Interface contract, reset/write/collision/address semantics, and latency derivation.
- [x] Run unit tests on the exact branch head (Run #269).
- [x] Open a review PR and obtain an exact-head CI pass (PR #38 / Run #269).

M4.1 contains no memory RTL. M4.2 implements the A/B synchronous 1R1W scratchpads and proves DP16KD inference.


## 10. M4.4 integrated inference tile — implementation candidate

The M4.4 integration candidate is `orcus/rtl/orcus_inference_tile.sv`. It composes the existing A/B scratchpads, M4.3 K-loop controller, and generated `orcus_dadda_pipelined_{4,8,16,32}` core without changing the validated Dadda core internals.

The wrapper sign-extends each row dot product into a signed 20-bit path. For 32 lanes only, a register stage is inserted between the synchronous DP16KD outputs and the Dadda core inputs to close the memory-output-to-first-compressor path; valid travels through that same stage. The companion first/last/valid tag path is extended by one register (L+2 total) for this geometry; 4/8/16-lane data/tag paths are unchanged. The first beat initializes the accumulation context; subsequent beats add; the last beat commits `result_data`, pulses `result_valid` and `done`, and supplies `pipeline_done` to the K-loop controller. Synchronous reset clears the accumulator, result pulse, Dadda pipeline, controller, and companion tags. The memories are not reset.

The 20-bit signed accumulator range is sufficient at every supported maximum K:
- Maximum positive: `32 * 64 * 128 = 262,144`.
- Maximum negative: `32 * (-56) * 128 = -229,376`.
- Signed 20-bit range: `[-524,288, 524,287]`.

The generated Dadda RTL is emitted by `orcus.dadda_pipeline.generate_dadda_pipelined(lanes)` into the test's temporary directory; it is not a checked-in generated source file. `tests/test_inference_tile_rtl.py` is intended to compile that generated core together with the scratchpads, controller, and integration wrapper. Its acceptance workload is 512 memory-fed transactions per geometry, plus full-depth requests, signed extrema, reset flush, invalid request rejection, and completion-edge chaining, with expected results generated directly from `orcus.inference_tile.signed_int4_mac_accumulate`, emitted as literal expected vectors into the SystemVerilog testbench, and compared bit-for-bit with the RTL result. The test also writes `/tmp/orcus-inference-tile-m4-4/results.json`, including a SHA-256 digest of each geometry's 512 expected vectors and the simulator PASS output. A separate Python assertion checks the full-depth arithmetic bounds.

**M4.4 status:** implementation candidate only until the testbench compiles and passes on all four geometries, exact-head CI completes successfully, and every uploaded evidence artifact is downloaded and SHA-256 verified. No M4.4 validation, physical implementation, board-level, or silicon claim is made by this specification update.


## 11. M4.4 SAT proof of 20-bit accumulator bounds

`tests/test_inference_tile_rtl.py` generates one combinational formal miter per supported lane geometry and invokes Yosys SAT with `sat -verify -prove bad 0`. The symbolic 20-bit prefix accumulator is constrained to the mathematically reachable range after at most `K_MAX-1` row results; the symbolic signed row dot product is constrained to its exact INT4 range `[-56N, 64N]`. The miter sign-extends both operands into 21 bits, adds them, and asserts that the result remains within the signed 20-bit interval. Yosys must prove there is no satisfying assignment for `bad` for N=4/8/16/32.

The test emits `formal_bounds.json` alongside the simulation report under `/tmp/orcus-inference-tile-m4-4`; the existing CI upload step includes both files in the dedicated M4.4 artifact. This SAT proof establishes the no-overflow arithmetic invariant under the stated reachable-prefix and legal-row bounds. It does not claim a silicon result or replace the cycle-accurate reset/tag/transaction regression.


## 12. M4.5 integrated-tile ECP5 implementation audit

The dedicated `benchmarks/fpga_ecp5_inference_tile.py` flow instantiates the complete `orcus_inference_tile` at 4/8/16/32 lanes using a deterministic low-I/O wrapper. The wrapper drives variable A/B write data and addresses, starts K=1 requests, and observes the result path through a one-bit status output so the memory, controller, Dadda pipeline, tags, and accumulator remain in the synthesized cone without exposing the full host interface to package pins.

The harness runs Yosys `synth_ecp5` and nextpnr-ecp5 on LFE5U-85F-6BG381C / CABGA381 / speed grade 6, with a 100 MHz constraint and seed 1. It asserts DP16KD counts of 2/2/4/8 total (1/1/2/4 per operand), rejects distributed-RAM and generic-memory fallback, and records Yosys LUT4/TRELLIS_FF plus nextpnr TRELLIS_COMB/TRELLIS_FF/DP16KD utilization. Detailed critical-path logic, routing, and clock-to-Q delay components are extracted from the raw nextpnr `critical_paths` entries; Fmax and the derived clock period are reported separately.

The generated JSON and Markdown reports compare the integrated tile against the immutable M3 Run #267 Dadda-only baseline. The comparison is contextual, not like-for-like: Run #267 did not include scratchpads, the K-loop controller, or the accumulator. External I/O remains unconstrained, so results are architecture-level FPGA implementation evidence, not board-level timing or silicon measurements. M4.5 is not validated until exact-head CI passes and every uploaded artifact is downloaded, inspected, and SHA-256 verified.

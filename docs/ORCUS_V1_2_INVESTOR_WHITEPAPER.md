# ORCUS v1.2 / v1.3 — Technical Progression and Reproducibility Whitepaper

**Project:** ORCUS, EGS  
**Evidence cut:** 2026-11-30 UTC  
**Repository:** [bio-ctrl/EGS](https://github.com/bio-ctrl/EGS)  
**Release scope:** M1–M9 engineering progression; v1.0 system prototype (M3–M6), v1.1 attention kernel (M7), v1.2 full quantized transformer block (M8), and v1.3 board-targeted package (M9).

> **Evidence policy.** This document distinguishes measured RTL simulation, formal checks, synthesis/place-and-route estimates, generated bitstreams, and physical hardware operation. A successful FPGA build does not establish that a board has been programmed, that timing is met at external pins under real loading, or that silicon performance/power has been measured. All numerical results below are tied to the cited run, artifact, source revision, workload, and tool context. Historical milestone records in `STATUS.md` remain the detailed execution ledger.

## Executive summary

ORCUS is a signed-INT4 computational architecture prototype built from a pipelined dot-product datapath, scratchpad-backed inference tiles, a multi-tile execution fabric, a deterministic compiler/planner/runtime, integer attention and transformer kernels, and a board-targeted ECP5 host interface.

The validated progression is:

- **M1–M2:** establish the signed low-precision arithmetic, reference-model, and reproducible RTL/benchmark foundations used by later milestones. These are foundational engineering stages; this whitepaper does not assign unsupported performance claims to them.
- **M3–M4:** implement and formally/simulation-validate pipelined Dadda arithmetic, scratchpad memories, K-loop control, and an inference tile with bounded accumulation.
- **M5:** connect host-driven MLP inference, four 8-lane tiles, and weight-stationary/scaling experiments.
- **M6:** compile quantized dense models into a deterministic memory/command plan, execute that plan against RTL, benchmark it, and produce an ECP5 bitstream-ready system package.
- **M7:** add a bounded integer self-attention path (Q/K/V projection, score, integer softmax, context) with exact Python/Icarus comparisons.
- **M8:** extend to a full quantized transformer block with multi-head attention, FFN, and an incremental host-managed tiled KV cache.
- **M9:** add a ULX3S-85F board wrapper, pin constraints, baud-accurate UART packet bridge, serial-to-RTL inference regression, and compressed ECP5 bitstream package.

The project is an FPGA-oriented prototype, not an ASIC, commercial accelerator, or silicon-validated product.
## Plain-English architecture — the founder and investor view

**Big picture.** EGS is the parent semiconductor company. ORCUS is its custom AI-accelerator architecture and research platform. It is designed to perform the repeated signed multiply-and-accumulate math used in AI models in parallel, while reducing logic area, estimated power, and avoidable data movement against explicit baselines. Today it is an FPGA-oriented prototype and software/RTL system—not an ASIC or silicon-validated commercial accelerator.

1. **The calculator (M1–M3):** a custom signed-INT4 arithmetic engine based on fused Baugh–Wooley/Dadda reduction. In the 32-lane Nangate45 research comparison it reduced mapped area 36.10% and estimated total power 37.57% versus the direct-expression baseline. The pipelined ECP5 4/8/16/32-lane implementations reached 313.283–335.909 MHz. Yosys SAT equivalence and deterministic simulation validate the documented arithmetic behavior. Area/power are pre-layout research estimates, not chip measurements.
2. **The mini-warehouse and traffic cop (M4):** A/B scratchpads hold operands close to the calculator, exact ECP5 DP16KD mapping is 2/2/4/8 blocks for 4/8/16/32 lanes, and the K-loop controller sequences rows and aligns valid/first/last tags. Yosys SAT proves the documented signed 20-bit accumulator bound. The final integrated-tile FPGA matrix reached 101.688/109.325/114.745/115.727 MHz for 4/8/16/32 lanes.
3. **Four tiles and weight reuse (M5):** four 8-lane tiles form a 2×2 array with a host AXI4-Lite interface. The four-tile ECP5 implementation reached 102.827759 MHz with 8 DP16KD. Weight-stationary reuse cut weight-load writes 75% (240→60), total host writes 44.12% (408→228), and simulated cycles 34.19% (2,632→1,732), or a 1.5196× cycle-throughput ratio in the same four-sample testbench.
4. **The translator software (M6–M8):** a Python-to-ORCUS compiler, deterministic memory planner, and closed-loop RTL runtime turn quantized models into hardware command/memory schedules and compare outputs with Python golden models. M7 adds bounded integer self-attention; M8 adds multi-head attention, integer RMSNorm, a two-layer FFN, residual paths, and incremental host-managed KV-cache reuse. The accepted M8 profile is d_model=10, 2 heads, head_dim=5, sequence=10, FFN=12; cached probabilities/context matched independent full-prefix recomputation, with 4,950 fewer host writes versus the documented analytical baseline.
5. **The physical-board blueprint (M9):** a ULX3S-85F / LFE5U-85F-6BG381C board wrapper, reference LPF pin constraints, and 115200-baud USB-UART-to-AXI4-Lite bridge let a laptop issue commands to the 2×2 array. Icarus serial-frame simulation drives real RTL inference and matches the Python MLP oracle. Yosys/nextpnr/ecppack produces a compressed ECP5 bitstream and SHA-256 manifest. This is a board-targeted package; actual board programming and live hardware tests remain unperformed.

These five steps describe the engineering progression, not a claim that all Transformer operations run autonomously in silicon. The quantitative receipts and boundaries below govern every investor-facing claim.

## 1. Architecture overview

### Compute and memory

The core datapath uses signed INT4 operands and pipelined Dadda reduction trees at 4/8/16/32-lane widths. The inference tile couples A/B operand scratchpads, K-loop control, tagged pipeline results, and a bounded accumulator. The four-tile 2×2 fabric executes the validated 8-lane tiles in parallel, with broadcast/one-hot memory operations, dispatch reservation, and result collection/FIFO handling.

### Software/hardware contract

The M6 software stack adds:
1. signed-INT4 model validation and deterministic packing;
2. compiler-generated load/broadcast/dispatch/collect command IR;
3. memory-capacity and traffic planning;
4. an Icarus-backed RTL runtime that checks raw accumulators and result tags against Python golden models;
5. deterministic benchmark and package manifests.

M7 and M8 reuse that architecture for bounded transformer workloads. The attention and transformer software/control portions include integer operations and host-managed orchestration; they should not be described as a fully autonomous on-chip floating-point transformer engine.

### M9 board interface

The M9 board candidate is the Radiona ULX3S v2.x/v3.0 family with Lattice ECP5 **LFE5U-85F-6BG381C**, **CABGA381**, speed grade 6. The top-level wrapper uses the 25 MHz board clock, synchronized FIRE1 reset, FTDI USB-UART, status LEDs, and the existing four-tile ORCUS array.

The UART protocol is deterministic 8N1 at 115200 baud:
- Request: 9 bytes — sync `A5`, opcode, 16-bit address, 32-bit write data, XOR checksum.
- Response: 7 bytes — sync `5A`, status, 32-bit read data, XOR checksum.
- One request is outstanding; AXI4-Lite address and write-data handshakes are handled independently.
- Bad checksums are rejected and an error status is retained.

The LPF uses the ULX3S v2.x/v3.0 reference pin map: 25 MHz clock G2; FTDI UART RX/TX M1/L4; FIRE1 reset R1; LEDs B2/C2/C1/D2/D1/E2/E1/H3. Confirm the actual board revision and connector/pin mapping against the physical board before any programming attempt.

## 2. Milestone progression and evidence

### M1–M2 — arithmetic and reference foundations

These stages established the signed low-precision arithmetic and software/reference conventions on which the later hardware milestones build. Later M3/M4/M5 exact-head CI repeatedly exercises the inherited arithmetic, compile, and golden-model regression paths. This document intentionally does not backfill standalone M1/M2 throughput, area, power, or silicon claims absent a specific accepted receipt.

### M3 — pipelined Dadda arithmetic

Implemented generated pipelined Dadda reduction cores for 4, 8, 16, and 32 lanes, with streaming/valid-tag alignment and Yosys formal/synthesis validation. The consolidated ORCUS v1.0 exact-head general CI receipt is Run #359 (Actions ID `46344968208`, source `537c962db2e5ed31f155702e676431a926fe7c30`), which passed the Dadda formal/streaming/ECP5 chain alongside the later tile and system checks. The accepted 32-lane Nangate45 comparison measured mapped area 3,595.522 versus 5,626.698 for direct expression (**−36.10%**) and VCD-annotated total-power estimate 643.7901 versus 1,031.2530 µW (**−37.57%**); the Dadda critical-path delay was 1.57 ns. These are pre-layout standard-cell-library estimates, not silicon measurements. The ECP5 post-route Fmax values for 4/8/16/32 lanes were **335.9086 / 313.2832 / 313.6763 / 324.1491 MHz**. Yosys SAT equivalence, streaming/reset/valid-tag checks, and deterministic 512-vector simulations passed in the accepted regression chain.

### M4 — inference tile, scratchpads, K-loop, accumulator

M4 introduced the operand scratchpads, K-loop controller, inference tile integration, and accumulator-bound proof. The documented full-depth 20-bit accumulator bound is **[-229,376, +262,144]**, inside signed 20-bit range **[-524,288, +524,287]**. M4.4 uses Yosys SAT to prove accumulator bounds; M4.5 performs integrated inference-tile ECP5 implementation across 4/8/16/32 lanes. The consolidated exact-head Run #359 passed the M4.4 SAT and M4.5 ECP5 regression chain.

The final accepted M4.5 integrated-tile ECP5 report recorded (lanes: LUT4 / FF / DP16KD / Fmax):
- 4: 297 / 364 / 2 / 101.688026 MHz
- 8: 485 / 706 / 2 / 109.325455 MHz
- 16: 896 / 1,396 / 4 / 114.744690 MHz
- 32: 1,648 / 2,601 / 8 / 115.727348 MHz

All four integrated configurations met the 100 MHz target in this final accepted report. These are FPGA implementation results from the documented architecture-level harness, not physical-board measurements.

### M5 — host inference, 2×2 array, scaling

**M5.1 host-driven MLP.** The signed-INT4 8→8→4 MLP produced raw accumulators matching `orcus.quantized_mlp.run_int4_mlp`; the accepted workload recorded 1,111 cycles in its standalone host test.

**M5.2 four-tile array.** Four 8-lane tiles executed the same MLP in 704 array load/execute/drain cycles versus 1,003 cycles for the single-tile baseline measured in the same testbench (**1.4247159×**, or 42.47% cycle-ratio improvement). The historical 1,111-cycle M5.1 run is a different measurement window and is not the speedup denominator. Raw outputs were layer 1 `[-18,15,-64,-31,2,-13,4,-43]`, layer 2 `[-14,28,-10,16]`, hidden activations `[0,4,0,0,1,0,1,0]`, final outputs `[0,7,0,4]`. Edge tests covered same-edge tile completion/tags, busy-write rejection, partial masks, FIFO backpressure/stability, deterministic draining, and reset-mid-flight.

M5.2 ECP5 on LFE5U-85F-6BG381C / CABGA381 / speed grade 6 mapped exactly 8 DP16KD, 4,584 LUT4, 3,559 FF; post-route 5,170 TRELLIS_COMB, 3,559 FF, 8 DP16KD; Fmax **102.827759 MHz** at a 100 MHz target (9.725 ns). The reported critical path was reservation/FIFO-control feedback, not the Dadda datapath. External I/O was unconstrained in this internal architecture timing harness.

**M5.3 multi-tile scaling.** The accepted scaling study includes 1/2/4/16-tile centralized and grouped RTL profiles. Its recorded simulation workload cycles (load/compute/drain) were:
- 1 tile: 840 / 228 / 144 = 1,212
- 2 tiles: 570 / 120 / 150 = 840
- 4 tiles: 435 / 66 / 153 = 654
- 16 centralized: 390 / 48 / 154 = 592
- 16 grouped: 390 / 48 / 154 = 592

At 16 tiles, compute-only speedup was 4.75× at 128 lanes (29.6875% parallel efficiency); total MLP workload speedup versus one tile was 2.0473×. These are RTL simulation cycles, not physical throughput. The small ECP5 partition passed 1/2/4 tile configurations with DP16KD 2/4/8 and post-route Fmax 130.958618 / 127.048660 / 118.680283 MHz. The 16-tile reports and critical-path/resource diagnostics are recorded in `STATUS.md`; do not generalize a single profile's timing to a different placement or workload.

**M5.3 weight-stationary reuse (four 8-lane tiles).** Across four consecutive 8→8→4 samples, the Icarus/Python-golden regression compared naive weight reload against weights retained in A scratchpads. The naive path used 2,632 cycles and 408 host-write transactions; weight-stationary used 1,732 cycles and 228 host writes. This is **1.5196305×** cycle-throughput ratio (**34.1945% fewer cycles**), **44.1176% fewer total host writes**, and **75% fewer weight-load writes** (240→60). Activation writes remained 60 in both modes; weight commits fell 48→12. All four samples' raw accumulators, final outputs, tile tags, retained A weights, and B-bank activation broadcasts matched the golden model. These are simulated RTL/interface counts, not physical bandwidth measurements.

### M6 — compiler, planner, RTL runtime, system package

M6 adds deterministic model schema/packing, compiler IR, four-tile memory planning, closed-loop Icarus runtime, system benchmark, and ECP5/ecppack packaging. A documented two-layer 10→5→3 INT4 network with two samples exercised 13 A words, 10 B broadcast words, 6 dispatches, 16 results, and 161 host writes in the runtime regression; the generated schedule's raw results/tags were compared with the Python golden oracle. The final consolidated M6 source was included in ORCUS v1.0 and passed exact-head Run #359 (Actions ID `46344968208`) and M6 Run `46344968183` at source `537c962db2e5ed31f155702e676431a926fe7c30`. The recorded M6 package artifact ZIP digest is `cf65e58d9e71c507c6d752bd9de4533e2a648df568161ed640714a6b85f9a8e1`.

### M7 — integer self-attention kernel (ORCUS v1.1)

M7 adds Q/K/V projections, Q×Kᵀ scores, deterministic integer softmax/requantization, and attention-context multiplication. The accepted bounded profile was single-head, d_model≤4 and sequence length≤8; the softmax is a Q0.12 host/control approximation, not a dedicated RTL exponential unit.

Exact-head Run `46349781335` passed at source `084e8f2fccf301a86088c789231311a0cbf667c3`; the general, M5.3, and M6 stacked PR checks also passed. Artifact ID `15344844356` ZIP SHA-256: `b75aeb2d0ba7d50587ef70731ac864e16833c5a828ecfd5cc8134f19ae3a465b`. The d_model=4, sequence=4 benchmark recorded 3,652 Icarus simulated cycles, 500 host writes, 20 stationary A words versus 80 in the explicitly defined per-use reload baseline, 60 A-word commits avoided, 300 host-write transactions saved, 32 dispatches, 80 result pops, and 32 B broadcasts. Exact numerical equivalence and causal-mode regression passed. These are simulated RTL and host-transaction metrics.

### M8 — full quantized transformer block (ORCUS v1.2)

M8 extends attention to a full quantized transformer block with multi-head attention, FFN, and tiled incremental KV-cache support. Accepted profile: d_model=10, 2 heads, head_dim=5, sequence=10, FFN=12. All 5 M8 tests passed; closed-loop Icarus and all 12 golden comparisons passed. Incremental cached K/V probabilities and context matched independent full-prefix recomputation exactly. Benchmark: 35,510 simulated cycles, 4,990 host-write transactions, and 4,950 fewer host writes under the documented analytical M6 traffic baseline. The 4,950 figure is an analytical comparison, not a separately timed baseline run. KV cache remains host-managed.

Final source-head artifact ID `15346524466`; ZIP SHA-256 `4d769192e097a32ce9b5cc473cc39f6b3b94cffe63c643b902b81ba8e4dbddaa`; 37 internal files were independently re-hashed with zero mismatches; manifest SHA-256 `6d838da255a4eb3c47e67a198192ab40916a9858b78a3f1cfd85e2eb940cdfb8`. M8 was merged as ORCUS v1.2 by PR #57; Issue #56 closed completed.

### M9 — ULX3S board package and serial inference path (ORCUS v1.3)

M9 implementation adds:
- `orcus/rtl/orcus_ulx3s_top.sv`: board-level wrapper around the existing 2×2 array, 25 MHz clock, synchronized reset, LEDs.
- `orcus/rtl/orcus_uart_axi4_lite_bridge.sv`: deterministic 115200-baud 8N1 receiver/transmitter and one-outstanding-request AXI4-Lite-style bridge.
- `boards/ulx3s/ulx3s_v20.lpf`: ULX3S reference pin constraints.
- `tests/test_ulx3s_uart_rtl.py`: serial-byte-frame Icarus end-to-end test against the 2×2 MLP Python oracle.
- `benchmarks/fpga_ecp5_ulx3s.py`: Yosys synthesis, board-constrained nextpnr-ecp5, ecppack bitstream, SHA-256 manifest.
- Dedicated workflow `.github/workflows/orcus-m9-board-whitepaper.yml`.

**Exact PR-head UART simulation receipt (Run #41, ID 46361385809; branch head `f116f34c5e5cd647abc1460c0693cee556fd0f4a`).** Both UART and board jobs completed SUCCESS. UART artifact ID `15351345647`, ZIP SHA-256 `eb6a5835258febdc730e5a8b41632f3293e7982708dcf6d16aa4d2eedfa19723`; the downloaded ZIP was independently hashed and matched GitHub metadata. `results.json` reports PASS, 3,248,787 simulation cycles, 132 host frames, actual baud 115,207.373 baud (217 clocks/bit at 25 MHz), serial write/read replies checked, malformed checksum rejected, raw accumulators and tags matched, and final outputs `[0,7,0,4]` against `orcus.quantized_mlp.run_int4_mlp`. The workload is a 2×2 array, four 8-lane tiles, signed INT4 8→8→4 MLP. This is an Icarus serial simulation, not a physical UART measurement.

**Board implementation receipt (Run #41, ID 46361385809; PR source head `f116f34c5e5cd647abc1460c0693cee556fd0f4a`).** Board-constrained Yosys + nextpnr-ecp5 + ecppack job completed SUCCESS. Artifact ID `15350134866`, ZIP digest `6b1cc9be32ac0ecd1f254086001e5d233320bf2f1fc37021315e4b8f7a2d4c74`, independently computed from the downloaded ZIP. Its manifest contains 17 file entries; every file's size and SHA-256 matched, zero mismatches. Manifest SHA-256 `02c8cd1a1d42ad118e7540b9f4dc1154eee06c32a0c74b13af8d3715b376fa64`. Compressed bitstream `orcus_ulx3s_85f.bit`: 399,369 bytes; SHA-256 `c2ffa6d8d92fa5f8e3b477538abe18225343e36e9677fff81e5a6101125c5073`.

Board P&R metrics: Yosys mapped 5,520 LUT4, 4,911 TRELLIS_FF, 8 DP16KD; post-route 6,222 TRELLIS_COMB, 4,911 FF, 8 DP16KD. nextpnr achieved Fmax **78.003120 MHz** against the board 25 MHz clock constraint (12.82 ns routed period); timing_met=true. Build tools: Yosys 0.33, nextpnr-ecp5 0.6-3build5, Project Trellis ecppack 1.4-2build4; deterministic seed 1. This result has substantial frequency margin over the 25 MHz clock constraint in the reported implementation, but it is not a measured physical-board clock or external-interface timing result.

**Exact-head status qualification.** Run #41 tested PR source head `f116f34c5e5cd647abc1460c0693cee556fd0f4a`; both jobs completed SUCCESS. The board artifact's embedded build metadata records `source_commit=0d2b82c59e1bd3d86a007cfbd618229d67978d41`, the GitHub pull-request merge ref used by the workflow checkout, while the workflow run itself records PR head `f116f34...`. The subsequent whitepaper and STATUS founder-guide changes are documentation-only; the final exact-head M9/general/stacked PR workflows must still complete on the resulting documentation head before PR #59 is marked ready or merged.

## 3. Reproducibility and artifact receipts

| Evidence | Run / artifact | ZIP SHA-256 |
|---|---|---|
| M6 system package | M6 artifact 15343038768 | `cf65e58d9e71c507c6d752bd9de4533e2a648df568161ed640714a6b85f9a8e1` |
| M7 attention | 15344844356 | `b75aeb2d0ba7d50587ef70731ac864e16833c5a828ecfd5cc8134f19ae3a465b` |
| M8 transformer block | 15346524466 | `4d769192e097a32ce9b5cc473cc39f6b3b94cffe63c643b902b81ba8e4dbddaa` |
| M9 UART E2E (Run #41) | 15351345647 | `eb6a5835258febdc730e5a8b41632f3293e7982708dcf6d16aa4d2eedfa19723` |
| M9 UART E2E predecessor (Run #32) | 15350561157 | `deccced5bcd435bc6393921e439f6c7d916b987d9c9828d00340edbf1567a860` |
| M9 ULX3S bitstream predecessor (Run #32) | 15349968099 | `e2ff781f90e31833239ddd3dbd7d1bd80f753e2c6df01117c2eec01701116072` |
| M9 ULX3S bitstream package (Run #41) | 15350134866 | `6b1cc9be32ac0ecd1f254086001e5d233320bf2f1fc37021315e4b8f7a2d4c74` |

For the M9 board packages from Runs #32 and #41, the ZIP digests matched GitHub metadata, each 17-entry internal file manifest was independently checked for size and SHA-256, and each manifest-file SHA-256 matched the actual manifest bytes. The UART ZIPs from Runs #32 and #41 were independently hashed against GitHub metadata and their result payloads inspected. Run #32's board bitstream SHA-256 is `876f55bc83d26da4cc49ba014b0879df5808aaf78e28567acae77139be8c372a` (421,008 bytes); Run #41's bitstream SHA-256 is `c2ffa6d8d92fa5f8e3b477538abe18225343e36e9677fff81e5a6101125c5073` (399,369 bytes). M7/M8 internal-manifest audit receipts are preserved above and in `STATUS.md`. Earlier milestone artifacts and formal/P&R logs are indexed in the execution ledger and the dedicated milestone documents.

## 4. Hardware boundary, risks, and next validation

**What is established**
- RTL simulation and Python golden-model agreement for the documented MLP, attention, transformer, KV-cache, and UART workloads.
- Yosys formal SAT proofs for the documented arithmetic/accumulator properties.
- ECP5 synthesis/place-and-route results and generated compressed bitstreams for the specified device/package/constraints.
- Reproducible CI runs, benchmark outputs, ZIP digests, and internal file manifests.

**What is not established**
- The physical ULX3S board revision has not been independently confirmed by inspection.
- `board_programmed=false` and `silicon_validated=false` are explicit in the M9 artifact.
- No live physical UART loopback, board programming, on-board inference, power/thermal measurement, or silicon characterization is claimed.
- No ASIC PPA, commercial-grade throughput, production yield, or production readiness is claimed.
- nextpnr timing is tool- and constraint-specific; the M9 board flow's 25 MHz constraint and internal P&R report do not replace board-level timing closure with real I/O conditions.

**Bring-up sequence after board revision confirmation**
1. Verify the physical ULX3S revision and FPGA marking against LFE5U-85F-6BG381C / CABGA381.
2. Confirm the official pin map and USB-UART routing for that exact revision.
3. Program the generated bitstream using the board vendor's documented procedure.
4. Confirm reset/LED behavior and perform a low-risk UART loopback/identity transaction before inference.
5. Run the documented UART write/read and MLP inference vectors; compare returned tags and outputs with the golden results.
6. Record board revision, tool versions, bitstream digest, serial transcript, measured clock, and any deviations in a separate hardware bring-up receipt.

## 5. Source of truth and project boundaries

The authoritative execution ledger is `STATUS.md` on `main`. The milestone-specific source, tests, workflows, and artifacts are linked from that ledger and the dedicated docs. This whitepaper is a synthesis of those receipts, not a replacement for the underlying logs and manifests.

- **PR #50 remains untouched**; its historical 16-tile scaling audit branch was not modified or merged by M9.
- **Ceres remains untouched** and outside this ORCUS repository work.
- **NEM remains isolated** and is not folded into ORCUS.
- No force-push was used for the M9 branch work.

**Current release classification:** ORCUS v1.2 is the validated full quantized transformer block. ORCUS v1.3 is a board-targeted RTL/FPGA package with simulated serial inference and an ECP5-generated bitstream. Physical hardware bring-up remains a separately gated activity.

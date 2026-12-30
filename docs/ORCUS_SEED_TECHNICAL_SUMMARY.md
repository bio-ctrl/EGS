<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. Evidence-bounded diligence draft; not an investment offer, legal opinion, performance claim, or representation of patentability. -->

# ORCUS v2 — Seed Technical Summary

**Status:** PRE-VC TECHNICAL DILIGENCE / EVIDENCE-BOUNDED DRAFT  
**Refresh checkpoint:** EGS-0198 (2026-12-25 local)  
**Source baseline:** `bio-ctrl/EGS`; main and `research/orcus-m11-e8k-implementation`; ORCUS M11 branch HEAD immediately before reconciliation: `e3f7aa3fd54ee1ba9c297e9eff080d9a34e8de27`  
**Purpose:** Summarize EGS-0176 and later engineering, platform, IP, and commercial diligence facts without promoting unexecuted plans or founder-reported results into verified hardware claims.

## 1. Executive overview

EGS is developing ORCUS, an advanced-computing research platform. ORCUS v1 is an FPGA-oriented signed-INT4 accelerator prototype. ORCUS v2 is an in-development memory-local inference architecture combining a four-bank logical local-memory/KV map, a ready/valid activation ring, integer vector operations, descriptor-driven execution, and a causal query/key (QK) score-stream path into a Softmax-associated consumer.

The central engineering hypothesis is that keeping selected model state and intermediate data local may reduce avoidable host/device data movement. That hypothesis has not yet been demonstrated as a measured system-level power, throughput, latency, or thermal advantage. The current evidence spans historical RTL simulation, formal checks, library mapping, ECP5 implementation reports, an archived local regression log, and AWS F2 source/interface work. It does not establish an AWS F2 implementation, live FPGA inference, physical SRAM implementation, ASIC PPA, production readiness, customer acceptance, or commercial performance.

## 2. Historical M1–M9 baseline

The following are historical repository-recorded results. Their stated measurement stages matter:

- **M1–M3 signed-INT4 arithmetic:** A fused Baugh–Wooley/Dadda design reduced mapped area by 36.10% and estimated total power by 37.57% versus the documented direct-expression baseline in a 32-lane Nangate45 research comparison. These are pre-layout library estimates with simulated switching activity, not measured silicon area or power.
- **M4 integrated tile:** Accepted ECP5 implementation results recorded 101.688 / 109.325 / 114.745 / 115.727 MHz for 4/8/16/32 lanes. Yosys SAT proves the documented accumulator no-overflow bound under the harness assumptions.
- **M5.3 four-tile array:** The accepted ECP5 implementation used 8 DP16KD and reported 102.827759 MHz at a 100 MHz target. In the recorded four-sample testbench, weight-load writes fell 75%, total host writes fell 44.12%, and simulated cycles fell 34.19% after weight-stationary reuse. Transaction and cycle reductions are testbench results; they are not application tokens/second or measured physical bandwidth.
- **M6–M8 software/model path:** The repository contains model preparation, quantized packing, command generation, memory planning, and RTL-simulation tooling. The recorded M8 profile used d_model=10, two heads, head_dim=5, sequence length 10, and FFN width 12; cached execution matched independent full-prefix recomputation for the tested probabilities/context. This does not establish a complete production compiler SDK, a fully autonomous on-chip Transformer runtime, or long-context physical execution.
- **M9 ULX3S-85F target:** The accepted board-targeted ECP5 build reported 8 DP16KD, 5,520 LUT4, 4,911 flip-flops, and 78.003120 MHz routed Fmax against a 25 MHz board-clock constraint. Build and UART-to-MLP RTL simulation evidence do not prove physical board programming or live board inference.

## 3. E-8KiB / M11 architecture

M10.6 selected Candidate E-8KiB as the M11 architecture hypothesis. The logical address map comprises four separately addressed 2,048-byte banks (8,192 logical bytes total):

- Bank 0: model weights; the documented compiler allocation uses 576 bytes.
- Bank 1: activation, ring, vector, and working storage; the current working allocation is capped at 1,024 bytes.
- Bank 2: K-cache plane, 2,048 logical bytes.
- Bank 3: V-cache plane, 2,048 logical bytes.

The sequence-256 K/V working set is 4,096 bytes under the specified 16-byte-per-token representation. The Python architectural model reports zero modeled KV spill for the documented sequence-256 case. This is a model/address-contract result, not evidence of physical SRAM capacity, inferred FPGA memory utilization, memory bandwidth, or live inference.

The M11 RTL disclosure and source describe:

- Per-bank read/write selection and collision/fault handling, with separate K- and V-plane row reservation/write-blocking controls. The K and V reservations are independent; a joint atomic K/V reservation or transaction is not claimed.
- A 320-bit descriptor-v2 format with a 64-bit header and four 64-bit address slots, a bounded four-entry descriptor queue, opcode/version/length/address validation, and operation-specific engine ready/done/error handshakes.
- A QK score producer with a bounded two-entry score FIFO and valid/ready streaming interface into a Softmax-associated consumer. The consumer stores incoming scores before running integer Softmax; this is not a fully online one-pass Softmax reduction.
- Host initialization, descriptor submission, final outputs, and status/debug remain permitted host boundaries. The sequencer should not be characterized as an entirely host-independent model compiler/runtime.

These are logical architecture and source-level RTL descriptions. They do not demonstrate physical SRAM macros or completed ASIC/FPGA implementation.

## 4. M11.5 local validation — archived, historical receipt

The repository includes `artifacts/m11_5/console_19of19.log`. The archived log itself was inspected and records:

- Logged source commit: `90ccb0303d3e7788daa557204db31214f87712cd`.
- Python 3.11.13, Icarus Verilog 11.0, and Yosys 0.23.
- `PASS: 19`, `FAIL: 0`, and `OVERALL: PASS`.
- Elapsed time: 340 seconds.
- Three optional board tools (nextpnr-ecp5, ecppack, openFPGALoader) were unavailable; the log explicitly describes the run as simulation/formal/synthesis tests, not physical-board validation.
- Recorded simulation-cycle lines include `QK_SCORE_CYCLES keys=256 cycles=268` and `QK_TOP_CYCLES keys=256 cycles=275`; the log also records a length-256 vector Softmax run at 459 cycles.

This is an archived local validation receipt for the logged source revision. It is not a fresh run against the current PR head, not an AWS F2 result, and not a measurement of application tokens/second, user-visible latency, or power. Other 19/19 results mentioned in older ledger entries without a corresponding raw log should remain identified as founder-reported.

## 5. M11.6 ULX3S-85F diagnostic

The EGS-0173 through EGS-0176 status records describe a registered collision-abort correction intended to remove a combinational feedback-loop blocker. The nextpnr loop-analysis pass and subsequent capacity result are recorded as founder-reported local tool output:

- Target: LFE5U-85F-6BG381C.
- Reported nextpnr combinational utilization: 125,518 / 83,640 TRELLIS_COMB (150%).
- Placement stopped at the device's utilization ceiling.

The raw nextpnr logs were not attached as independently inspected evidence in this summary refresh. No legal placement, completed routing, 25 MHz timing closure, ecppack bitstream, physical board programming, or live board inference is established for this M11.6 full design. The earlier M9 board-targeted build remains a separate historical result and must not be conflated with M11.6.

The founder-supplied approximately 89% vector-area-reduction figure remains unsupported by an inspectable before/after report set, exact metric definition, source SHAs, tool versions, and reproducible commands. Do not use it as an investor-facing metric until those artifacts are attached and independently reviewed.

## 6. AWS F2 / Small Shell workstream — source integration, not hardware completion

### F2-0 platform contract

The AWS public `aws/aws-fpga` source was pinned in the repository to commit `c0671419010779e0ebcc136987ba2c8fd167b063`, with Small Shell version `0x10212415`. The selected initial Vivado target is 2025.2 because it is listed by the pinned HDK; the actual installed Vivado build, license state, Developer AMI, OS/kernel, exact device part/package, and shell checkpoint hash remain to be verified in the authorized build environment.

The pinned Small Shell interface distinguishes:
- `clk_main_a0` and active-low synchronous `rst_main_n`;
- OCL AXI-Lite control/status;
- 512-bit PCIM outbound host-memory traffic;
- inbound PCIS / DMA-PCIS, interrupt, and function-level-reset interfaces;
- DDR and HBM-related interface/control signals, which must not be represented as an implemented datapath merely because shell ports exist.

The selected first host-memory path is customer-implemented DMA over PCIM. ORCUS's internal DMA interface is 32-bit while PCIM is 512-bit, so direct wiring/renaming is invalid. A protocol-safe 16:1 packing/unpacking boundary or a deliberately revised 512-bit-native DMA interface is required, including alignment, byte enables, 64-byte beat handling, 4-KiB burst splitting, physical host-address ownership, response IDs/errors, backpressure, and bounded timeout behavior.

### F2-1 source artifacts

The research branch added:
- `orcus/rtl/v2/cl_orcus_v2.sv`, a Small Shell top source mapping OCL BAR0, PCIM, reset, FLR, interrupt, and inactive/unused interfaces against the pinned Small Shell template;
- `orcus/rtl/v2/orcus_v2_aws_f2_cl.sv`, the CL boundary;
- updates to `orcus/rtl/v2/orcus_v2_dma_engine.sv` and `orcus/rtl/v2/orcus_v2_pcim_dma_bridge.sv` for 32-to-512-bit packing/unpacking, beat/page boundaries, response/error handling, and malformed framing behavior;
- `tests/rtl/orcus_v2_pcim_dma_bridge_tb.sv` and `scripts/run_f2_pcim_smoke.sh` for standalone bridge-level protocol checks;
- `tests/test_cl_orcus_v2_shell.py`, a full Small Shell hierarchy elaboration/handshake test source covering reset, OCL STATUS read/CLEAR write, CL_TEMPLATE FLR-done behavior, and core DMA reachability/lane packing at the PCIM boundary.

These artifacts establish source and testbench preparation only. A prior standalone 32-to-512-bit bridge pass (one test, 0.052 seconds, marker `PASS_PCIM_BRIDGE_32_TO_512`) is recorded as founder-reported in the ledger; the raw execution receipt was not independently inspected for this refresh. The full Small Shell test's Icarus execution remains **NOT RUN** in EGS-0194/0198. No full-shell elaboration/simulation pass is asserted.

**Test environment note:** the current Python test treats `AWS_FPGA_HDK_DIR` as the aws-fpga repository root and appends `hdk/common/shell_stable/design/interfaces`. To satisfy the current resolver, use `AWS_FPGA_HDK_DIR=/tmp/aws-fpga`; exporting `/tmp/aws-fpga/hdk` without updating the resolver would append an extra `hdk/` path and may cause a skip. Any resolver correction must continue verifying the exact pinned Git commit and must not weaken simulation assertions.

### Explicit F2 evidence boundary

No Vivado synthesis, Vivado implementation/place-and-route, timing closure, AFI build/register/load, authorized F2 instance runtime, live F2 telemetry, measured throughput/latency/power/thermal result, or physical hardware result is claimed. The benchmark scripts define receipt validation and workload matching; they do not themselves run workloads or generate physical measurements. Paid AWS execution requires a separately authorized budget and properly authorized AWS contracting/account authority.

## 7. Compiler, IP, and corporate diligence

The Python model/compiler workflow is an evolving software path for model preparation, quantized packing, descriptor generation, memory planning, and simulation. It should not be represented as a complete, qualified, generally available Python-to-RTL compiler SDK or an autonomous deployed Transformer runtime without separate implementation and validation evidence.

The patent disclosure draft identifies three proposed technical subject areas: banked local memory and K/V plane reservation; the 320-bit descriptor queue/sequencer; and QK-to-Softmax score streaming. It is a technical invention-disclosure draft, not a patent application or legal opinion. The compiler requires a separate inventor-supported disclosure and counsel coverage review before EGS can claim the compiler is included in any provisional filing. Inventorship, chain of title, prior art, written description/enablement, claim scope, ownership and freedom to operate remain qualified-counsel matters. No USPTO filing receipt or patent-pending status is claimed.

Delaware corporation formation, Texas foreign qualification, founder/contributor IP assignment, EIN, corporate bank account, and related securities/tax steps remain planned legal workstreams. No incorporation, executed assignment, bank account, or securities issuance is claimed complete.

## 8. Commercial objectives and diligence gaps

All financing and facility figures are founder targets, not commitments, forecasts, or secured resources:

- Q1 2027: $5M–$12M rolling SAFE/Seed target; a preferred no-angel-check approach; 85%–90%+ founder ownership before Seed dilution as an objective.
- Late 2027: $15M–$25M Series A target, dependent on actual F2 implementation evidence, licensed PDK access, signoff-quality post-layout PPA, credible MPW plan, and customer validation.
- 2028–2029: $50M–$100M+ Series B scale objective, dependent on tapeout, silicon bring-up, measured tokens/sec and tokens/watt, and production-oriented product development.
- Allen / DFW facility sizes and phases remain site-selection and capital-dependent targets only.

No financing, customer LOI, foundry/PDK access, MPW allocation, lease, hire, or revenue is claimed secured.

## 9. Investor-safe positioning

**Supportable:** “ORCUS v2 is an in-development signed-INT4, memory-local inference architecture with a four-bank 8-KiB logical address map, a 320-bit descriptor-based execution controller, and a QK score-stream path into a Softmax-associated consumer. An archived M11.5 local validation log records 19/19 simulation/formal validation steps on its logged source revision. The research branch includes an AWS F2 Small Shell top and 32-to-512-bit PCIM bridge source plus testbench collateral, but the full Small Shell test remains unexecuted and no Vivado implementation, AFI, or live F2 inference telemetry is established.”

**Not currently supportable:** “ORCUS v2 has proven live F2 performance,” “the AWS F2 port is synthesized or timing-closed,” “ORCUS is faster or more energy-efficient than NVIDIA,” “the 8-KiB logical map is placed physical SRAM,” “the compiler is a production-qualified SDK,” “the design is production-ready,” “ORCUS has silicon PPA,” “patent rights are secured,” or any claim that financing/customer/foundry commitments are closed.

## 10. Immediate diligence checklist

- [ ] Preserve and reference the archived M11.5 log with its logged source SHA, versions, 19/19 summary, and optional-tool limitations.
- [ ] Attach raw nextpnr / Yosys reports and reproducible commands for M11.6 loop analysis and capacity diagnostics.
- [ ] Reproduce the claimed ~89% vector-area comparison or remove it from external materials.
- [ ] Resolve the Small Shell test's HDK environment-root convention, then execute the exact pinned full-shell Icarus test and retain raw output/elapsed time.
- [ ] Run the local CI on the exact research-branch head and distinguish historical logs from current-head receipts.
- [ ] Verify actual Vivado build/license, exact device part/package, Developer AMI/OS, shell checkpoint and resource limits.
- [ ] Complete Vivado synthesis and implementation; archive utilization, timing, constraints, and critical-path reports.
- [ ] Only after implementation acceptance, authorize AFI and F2 runtime activity; retain raw telemetry, model/workload hashes, measured power methodology, and SHA-256 manifests.
- [ ] Obtain independent architecture/benchmark review and validate a specific customer problem/buyer.
- [ ] Complete counsel-led inventorship, chain-of-title, patent disclosure (including the compiler), filing, micro-entity, corporate formation, and securities/tax review.
- [ ] Build a milestone-linked use-of-proceeds, team, schedule, and budget plan.

**Evidence rule:** classify every item as archived local log, founder-reported receipt, source-level artifact, model result, synthesis result, implementation result, or live-runtime measurement. Do not promote one evidence class into another.

## EGS-0200 energy-infrastructure application thesis (2026-12-30)

EGS is exploring oilfield and broader energy-infrastructure applications as a possible commercial vertical for ORCUS. This is a market thesis, not a change to the validated technical scope described above. The initial software artifact is an offline, read-only telemetry validator; it does not establish an oilfield inference model, drilling-dysfunction prediction, autonomous control, sub-10-ms end-to-end latency, hardware deployment, customer traction, or commercial savings. Any future customer evaluation begins with authorized data access and read-only shadow mode. The ORCUS architecture evidence and the energy application hypothesis must remain separately labelled in technical and investor materials. See `docs/EGS_ENERGY_EDGE_STRATEGY.md` for the full strategy and evidence gates.

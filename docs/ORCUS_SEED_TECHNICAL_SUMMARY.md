<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. Evidence-bounded diligence draft; not an investment offer, legal opinion, or performance claim. -->

# ORCUS v2 — Seed Technical Summary

**Status:** PRE-VC TECHNICAL DILIGENCE DRAFT / EVIDENCE-BOUNDED  
**Refresh checkpoint:** EGS-0176; source baseline `research/orcus-m11-e8k-implementation` at `bb6e6cbec1c854bd78efe14c893bf45027145286`  
**Date:** 2026-12-20 local  
**Source of truth:** `STATUS.md` on `main`, read before this documentation branch was created; this document is staged for review and is not yet merged.

## 1. Executive overview

EGS is developing ORCUS, an advanced-computing research platform. ORCUS v1 is an FPGA-oriented signed-INT4 accelerator prototype. ORCUS v2 investigates a more autonomous, memory-local inference architecture using banked local SRAM/KV, a ready/valid activation ring, integer vector operations, fused causal-attention score streaming and a bounded descriptor sequencer.

The engineering thesis is that reducing avoidable data movement may improve inference efficiency. That remains a hypothesis until matched hardware/runtime measurements support it. This document separates historical M1–M9 evidence, M11 software/RTL regression evidence, FPGA implementation status and future AWS F2 work. It does not claim an ASIC, customer traction, production readiness, cloud-FPGA performance or silicon advantage.

## 2. M1–M9 engineering baseline

- **M1–M3 signed-INT4 arithmetic:** the fused Baugh–Wooley/Dadda design reduced mapped area by 36.10% and estimated total power by 37.57% against the documented direct-expression baseline in a 32-lane Nangate45 research comparison. These are pre-layout library estimates with simulated switching activity, not measured silicon area or power.
- **M4 integrated tile:** accepted ECP5 implementation results recorded 101.688 / 109.325 / 114.745 / 115.727 MHz for 4/8/16/32 lanes; Yosys SAT proves the documented accumulator no-overflow bound under its stated model assumptions.
- **M5.3 four-tile array:** accepted ECP5 implementation used 8 DP16KD and reached 102.827759 MHz at a 100 MHz target. In the same four-sample testbench, weight-load writes fell 75%, total host writes fell 44.12%, and simulated cycles fell 34.19% after weight-stationary reuse. These are testbench and FPGA implementation results, not application tokens/sec or measured physical bandwidth.
- **M6–M8 compiler/runtime:** the software path validates and packs quantized models, generates commands and memory plans, and supports closed-loop RTL simulation. The recorded M8 profile used d_model=10, two heads, head_dim=5, sequence length 10 and FFN width 12; cached execution matched independent full-prefix recomputation for the tested probabilities and context. This does not establish production Transformer throughput or a fully autonomous silicon implementation.
- **M9 ULX3S-85F board blueprint:** the accepted board-targeted build reported 8 DP16KD, 5,520 LUT4, 4,911 flip-flops and 78.003120 MHz routed Fmax against a 25 MHz board-clock constraint. The build and UART-to-MLP RTL simulation do not prove physical programming or live board inference.

## 3. M10–M11 architecture and latest verification

M10.6 selected Candidate E-8KiB as the M11 RTL hypothesis. The logical organization uses four 2,048-byte banks (8,192 logical bytes total), including separate K and V planes. The sequence-256 4,096-byte K/V working set and zero-spill result are model/contract facts under the specified representation; they are not proof of physical SRAM capacity, FPGA mapping or runtime performance.

**M11.5 regression checkpoint — founder-reported:**
- Feature source commit: `bb6e6cbec1c854bd78efe14c893bf45027145286`.
- Command: `bash scripts/run_local_ci.sh`.
- Result reported by founder: **19 PASS / 0 FAIL**, elapsed **279 seconds**.
- Supplied local log: `/tmp/egs-orcus-local-ci/run-20261221T024909Z.log`; the raw local log was not independently retrieved during this documentation refresh.
- Reported cycle outputs: `QK_SCORE_CYCLES keys=256 cycles=268` and `QK_TOP_CYCLES keys=256 cycles=275`.
- This receipt supports the stated local regression checkpoint only. It is not an AWS F2 synthesis, implementation, AFI, physical-board or `LIVE_RUNTIME` receipt.

**M11.6 ULX3S diagnostic — founder-reported local tool output:**
- The registered KV collision-abort change is reported to remove the combinational feedback-loop blocker; nextpnr passed loop analysis.
- Placement then failed at **125,518 / 83,640 TRELLIS_COMB (150%)** on device `LFE5U-85F-6BG381C`.
- There is no accepted legal placement, completed route, 25 MHz timing closure, ecppack bitstream, physical-board programming or live inference result for this M11.6 build.
- The ~89% vector-area reduction figure supplied by the founder is not substantiated by the currently inspected report set. Before investor use, attach the before/after synthesis reports, source SHAs, target/tool versions, exact metric definition, command lines and resource counts.

## 4. AWS F2 Cloud-FPGA direction

**Decision:** prioritize the AWS F2 Cloud-FPGA port instead of spending the immediate engineering cycle trying to fit the full untrimmed design under the ULX3S-85F combinational-cell ceiling.

Current source audit:
- `orcus/rtl/v2/orcus_v2_cloud_shell_wrapper.sv` currently contains a generic AXI4-Lite control + AXI DMA wrapper. Its comments explicitly state that it is not an AWS AFI-ready top.
- The module `orcus_v2_aws_f2_hdk_adapter_stub` is a stub and hard-wires `binding_complete=0`. Real HDK `cl_ports.vh`, shell clock/reset, DDR and DMA / Streaming Data Engine connections still need to be implemented against one pinned HDK release.
- `benchmarks/orcus_v2_fpga_benchmark.py` defines the matched matrix M5.3, M6 and M8 × sequence lengths 10/64/256. It supports `SIMULATION`, `SYNTHESIS`, `IMPLEMENTATION` and `LIVE_RUNTIME` evidence classes. It computes throughput only from positive measured runtime and token-count receipts; cross-platform comparisons require identical workload IDs and input hashes.
- `docs/ORCUS_AWS_F2_CLOUD_FPGA_PLAN.md` remains a plan, not a completed port. Exact HDK release, Small Shell interfaces, Vivado environment, device resource envelope and supported host transfer path must be pinned and checked before fit/headroom is claimed.

Required gates:
1. Pin the AWS F2 HDK release/commit, Small Shell version, Vivado build, exact instance/region and target device. Review current interface headers, clocks/resets, interrupts, memory aperture and supported host transfer path.
2. Select and document either a supported customer DMA design or AWS Streaming Data Engine path. Do not infer the interface from a generic AXI wrapper.
3. Implement the actual Custom Logic shell adapter and run interface checks and deterministic RTL regressions.
4. Run Vivado synthesis; archive source SHA, tool versions, resource/memory reports and constraints.
5. Complete Vivado implementation and archive achieved clock, timing slack, critical paths and implementation status.
6. Build/register/load an AFI on an explicitly authorized F2 instance.
7. Execute golden-matched M5.3, M6 and M8 workloads, where supported, at sequence lengths 10/64/256; preserve raw logs, input/model hashes and SHA-256 manifests. Label only measured F2 execution as `LIVE_RUNTIME`.

No AWS instance, paid resource launch, Vivado synthesis/implementation, AFI, F2 runtime, power measurement or live benchmark has been performed. Paid execution requires explicit budget authorization. The claim that F2 will provide enough resource headroom remains a hypothesis until exact implementation reports demonstrate it.

## 5. Commercial targets and capital plan

All figures below are founder objectives, not financing commitments or forecasts.

- **Q1 2027 — $5M–$12M rolling SAFE / Seed target.** Founder preference: no angel checks. Ownership objective: 85%–90%+ founder ownership immediately before Seed dilution. Contingent hiring objective: 2–3 veteran DFW/Austin ASIC or physical-design architects, with contemplated 1%–3% equity terms activated only upon Seed close. No funding, offers or hires are claimed.
- **Late 2027 — $15M–$25M Series A target.** The 3×–5× step-up is a thesis, not a present valuation or promised outcome. Proposed evidence gates include a licensed foundry PDK port, signoff post-layout PPA across corners, MPW shuttle tapeout plan and 2–3 commercial customer LOIs.
- **2028–2029 — $50M–$100M+ Series B scale target.** Intended milestones include MPW test-chip tapeout, first-silicon bring-up with measured tokens/sec and tokens/watt, compiler/runtime SDK and production-oriented ORCUS v3 silicon.

## 6. Allen / DFW headquarters plan

- **Q1 2027:** 2,500–4,000 sq ft launch war room and hardware bring-up bench in Allen, Texas.
- **Post-Seed, Q2–Q4 2027:** 10,000–15,000 sq ft Class-A office and clean-power silicon bring-up lab; explore potential incentives with the Allen Economic Development Corporation.
- **Post-Series A, 2028+:** 30,000–50,000+ sq ft flagship EGS headquarters and customer-validation campus in Allen.

These are phased site and facility targets only. No lease, property, incentive, construction or facility commitment is claimed.

## 7. IP and corporate diligence

The invention-disclosure draft should be reviewed by qualified patent counsel before external investor disclosure. Counsel should assess inventorship, ownership chain, prior art, novelty, claim scope, filing timing and freedom to operate, and verify micro-entity eligibility. No patent application or legal conclusion is claimed.

The proposed corporate path is a Delaware C-Corporation, followed by properly documented IP assignments and corporate banking. Qualified legal and accounting advisers should determine required formation, securities, tax and signature steps, including parent/guardian or authorized-adult co-signatures wherever legally required. No entity, bank account, assignment or securities issuance is claimed complete.

## 8. Evidence classes and diligence gaps

| Area | Current evidence | Does not establish |
|---|---|---|
| M1–M9 | Historical RTL simulation, SAT, library mapping and ECP5 implementation receipts | Silicon PPA, physical-board live inference or commercial performance |
| M10.5 | Python architectural model reports zero modeled KV spill at sequence 10/64/256 under the frozen logical memory map | RTL/FPGA/physical KV behavior |
| M11.5 | Founder-reported 19/19 local CI at `bb6e6cb` | Independently inspected raw log, AWS F2, physical board or live runtime |
| M11.6 ECP5 | Founder-reported loop-analysis pass and 150% combinational capacity diagnostic | Legal placement, routing, timing closure or bitstream |
| AWS F2 | Generic AXI wrapper, adapter stub and benchmark contract | HDK integration, synthesis, implementation, AFI, runtime or measured throughput |
| IP / corporate | Draft disclosure and proposed entity strategy | Patent filing, patentability, ownership clearance, incorporation or banking |
| Commercial | Capital, LOI, hiring and HQ targets | Funds raised, signed customers, hires or facilities |

## 9. Investor-safe positioning

**Supportable:** “ORCUS v2 is an in-development memory-local accelerator architecture. The founder reports that the M11.5 local regression suite passed 19/19 checks at source commit `bb6e6cb`. The current M11.6 ULX3S implementation passed combinational-loop analysis but exceeds the target board's reported combinational-cell capacity. EGS is prioritizing an AWS F2 Custom Logic port; the existing wrapper still requires real HDK shell integration, and no AWS implementation or live-runtime performance result is yet established.”

**Not currently supportable:** “ORCUS v2 has proven cloud-FPGA performance,” “ORCUS is faster or more energy-efficient than NVIDIA,” “the AWS F2 port fits with headroom,” “ORCUS is production-ready,” “ORCUS has silicon PPA,” “ORCUS has a patentable moat,” or any statement that capital, customer LOIs, a foundry relationship, patent rights or company formation are secured.

## 10. Immediate diligence checklist

- [ ] Attach the raw M11.5 local CI log and source/toolchain manifest.
- [ ] Attach raw Yosys and nextpnr reports for the M11.6 loop-analysis and capacity result.
- [ ] Reproduce the ~89% vector-area comparison or remove it from external materials.
- [ ] Pin exact AWS F2 HDK / Small Shell / Vivado versions and implement the real adapter.
- [ ] Produce Vivado synthesis and implementation reports before claiming F2 fit or timing.
- [ ] Produce AFI and hashed `LIVE_RUNTIME` workload receipts before claiming throughput.
- [ ] Obtain independent architecture/benchmark review and validate customer problem/buyer interest.
- [ ] Complete patent-counsel, inventorship, ownership and micro-entity review.
- [ ] Prepare a milestone-linked use-of-proceeds, hiring budget, runway and facility plan.


## EGS-0200 energy-infrastructure application thesis (2026-12-30)

EGS is exploring oilfield and broader energy-infrastructure applications as a possible commercial vertical for ORCUS. This is a market thesis, not a change to the validated technical scope described above. The initial software artifact is an offline, read-only telemetry validator; it does not establish an oilfield inference model, drilling-dysfunction prediction, autonomous control, sub-10-ms end-to-end latency, hardware deployment, customer traction, or commercial savings. Any future customer evaluation begins with authorized data access and read-only shadow mode. The ORCUS architecture evidence and the energy application hypothesis must remain separately labelled in technical and investor materials. See `docs/EGS_ENERGY_EDGE_STRATEGY.md` for the full strategy and evidence gates.

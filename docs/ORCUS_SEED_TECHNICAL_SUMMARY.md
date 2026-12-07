<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. Evidence-bounded technical summary; not an investment offer or performance claim. -->

# ORCUS v2 — Seed Technical Summary

**Status:** PRE-VC TECHNICAL SUMMARY / EVIDENCE-BOUNDED DRAFT  
**Source of truth:** repository-root STATUS.md on main, read at session start  
**Engineering checkpoint:** EGS-0144 / M11.5 Rev 1.5.7 authoring checkpoint  
**Verification:** M11.5 implementation authored; required local execution remains pending.

## 1. Executive overview

EGS is developing ORCUS, an advanced-computing research platform. ORCUS v1 is an FPGA-oriented signed-INT4 accelerator prototype. ORCUS v2 investigates a more autonomous, memory-local inference architecture: banked local SRAM/KV storage, a ready/valid activation ring, integer vector operations, fused causal attention score streaming, and a bounded descriptor sequencer.

The investment thesis is that reducing avoidable data movement may improve inference efficiency. This remains a hypothesis. No ORCUS v2 performance advantage, customer traction, production readiness, or silicon advantage is established.

## 2. Historical baseline recorded in STATUS.md (M1–M9)

- A fused Baugh–Wooley/Dadda signed-INT4 design reduced mapped area by 36.10% and estimated total power by 37.57% against the documented direct-expression baseline in a 32-lane Nangate45 research comparison. These are pre-layout library estimates, not measured silicon area or power.
- Pipelined 4/8/16/32-lane ECP5 implementations reached 313.283–335.909 MHz in accepted architecture-level runs. These are FPGA implementation results, not ASIC frequency.
- The integrated M4 tile matrix reached 101.688 / 109.325 / 114.745 / 115.727 MHz for 4/8/16/32 lanes under its recorded harness constraints. Yosys SAT proves the documented accumulator no-overflow bound.
- The four-tile M5.3 implementation reached 102.827759 MHz at a 100 MHz target and used 8 DP16KD in its accepted ECP5 implementation. In the same four-sample testbench, weight-load writes fell 75%, total host writes fell 44.12%, and simulated cycles fell 34.19% after weight-stationary reuse. These are implementation/testbench receipts, not application throughput or physical bandwidth.
- M6–M8 provide a software compiler/runtime and RTL simulation path. The recorded M8 profile used d_model=10, two heads, head_dim=5, sequence length 10, and FFN width 12. Cached execution matched independent full-prefix recomputation for tested probabilities and context. This does not establish an autonomous on-chip Transformer engine.
- M9 produced a ULX3S-85F-targeted ECP5 bitstream. Its accepted board-targeted build reported 8 DP16KD, 5,520 LUT4, 4,911 flip-flops, and 78.003120 MHz routed Fmax against a 25 MHz board clock constraint. Recorded workflows validated bitstream generation and UART-to-MLP RTL simulation, not physical programming or live board inference.

## 3. ORCUS v2 architecture hypothesis

M10.6 selected Candidate E-8KiB as the M11 RTL hypothesis. M11.0 froze a four-bank logical map of 8,192 bytes: 576 bytes of model weights in Bank 0, a 1,024-byte aggregate working allocation in Bank 1, and 2,048-byte K and V planes in Banks 2 and 3. The sequence-256 K/V capacity is 4,096 bytes under the specified representation.

M11.5 Rev 1.5.7 adds a fused QK_SOFTMAX_STREAM path, descriptor validation and sequencer dispatch, plus the M8 block compiler and top-level verification harness. The compiler is intended to express QKV, KV append, causal attention, context mixing, residual/RMSNorm, FFN, and final writeback.

## 4. Evidence classification

| Area | Recorded evidence | Does not establish |
|---|---|---|
| M1–M4 arithmetic/tile | Historical simulation, SAT, library mapping and ECP5 P&R receipts | Silicon PPA or product efficiency |
| M5.3 reuse | Same-testbench transactions and simulated cycles; ECP5 implementation receipt | Application tokens/sec or measured memory bandwidth |
| M6–M8 | Software compiler/runtime and sequence-10 RTL simulation receipt | Fully autonomous v2 execution or long-context on-chip KV |
| M10.5 E-8KiB | Python model reports 0 modeled KV spill at seq 10/64/256 | RTL, FPGA, physical SRAM, power, or timing proof |
| M11.0 | Written logical memory/descriptor contract | Physical mapping or complete arbitration proof |
| M11.5 Rev 1.5.7 | Code, tests, Icarus matrix, and bounded SAT harness authored | Any local test/formal pass until run and reviewed |
| M11.6 | Not established by EGS-0144 | Board bitstream, physical bring-up, AWS F2 image/runtime |

## 5. Immediate technical gates

1. Run authored M11.5 Python tests, M8 top-level Icarus matrix (10/64/256), and bounded Yosys SAT harness in the user's local environment when explicitly authorized and after the Actions billing reset. Record exact commands, tool versions, logs, source SHA, and raw receipts.
2. Resolve failures without weakening assertions or silently changing the frozen contract.
3. Establish RTL-level zero-forbidden-intermediate and zero-forbidden-KV counters at sequence 256 and bit-exact golden output for each supported workload.
4. Implement and validate the ULX3S-85F board path; distinguish a generated bitstream from physical USB/UART live inference.
5. Implement the AWS F2 shell-compatible Custom Logic port against a pinned AWS HDK release and verified shell interfaces. Obtain explicit budget authorization before paid cloud execution.
6. Produce same-workload M5.3, M6, and M8 seq 10/64/256 evidence across simulation, ECP5, and F2 with hashes and strict evidence labels.

## 6. Commercial and diligence gaps

The repository STATUS.md identifies a $5,000,000 Seed target, not capital raised or committed. It also records that no customer LOIs, TSMC PDK access, post-layout ASIC PPA, MPW/tapeout, company formation, bank account, hires, or provisional patent filing are claimed. These are diligence gaps, not implied achievements.

A credible financing package still needs reproducible M11.5 correctness evidence; physical board and cloud-FPGA implementation receipts; independent architecture and benchmark review; a defined customer problem and validated buyer interest; IP ownership/inventorship/freedom-to-operate review with qualified counsel; and a milestone-linked budget, team plan, and schedule.

## 7. Investor-safe positioning

**Accurate:** “ORCUS v2 is an in-development memory-local accelerator architecture. Its Python model predicts 0-byte KV spill under the frozen 8-KiB logical memory map at sequence length 256. The M11.5 RTL and integrated verification harness have been authored; local execution and FPGA validation remain pending.”

**Not currently supportable:** “ORCUS v2 has proven zero-spill hardware inference,” “ORCUS is faster or more energy-efficient than NVIDIA,” “ORCUS is production-ready,” “ORCUS has silicon PPA,” or “ORCUS has a patentable moat.”

## 8. Funding status

The $5M Seed is a target. M11.6 hardware gates and M11.7 ASIC/MPW feasibility are not complete. No financing, customer, foundry, or patent outcome is represented as secured.

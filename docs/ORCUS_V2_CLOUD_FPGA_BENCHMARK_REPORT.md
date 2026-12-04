<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation. No open-source or public redistribution license. -->

# ORCUS v2 Cloud-FPGA Benchmark Report — Evidence Register

**Status:** PRE-MEASUREMENT / NOT AN INVESTOR PERFORMANCE CLAIM  
**Revision:** 0.1  
**Date:** 2026-12-04  
**Target platform:** AWS EC2 F2 (AMD Virtex UltraScale+ HBM VU47P)  
**Source of truth:** exact RTL commit, workflow artifacts and runtime manifests recorded below

## Executive summary

ORCUS v2 has a frozen M11.0 logical memory map and partial RTL foundations for bank arbitration/KV append-prefix access, an activation ring, integer vector units and bounded descriptor dispatch. The integrated design has not yet passed exact-head CI, full closed-loop M5.3/M6/M8 verification, Yosys SAT, synthesis/implementation, AFI creation or live AWS F2 execution.

The only current sequence-256 capacity statement is a **logical architectural-model result**: the frozen M11.0 map allocates 4,096 bytes to K/V (16 bytes/token × 256 tokens) and therefore predicts 0 bytes of KV spill at sequence 256. It is not an RTL, BRAM, HBM, F2 or physical measurement.

No measured ORCUS v2 tokens/sec, end-to-end latency, clock frequency, resource use, power or performance advantage is available. These fields remain explicitly unreported rather than estimated from unrelated model outputs.

## 1. Versioned design boundary

M11.0 normative map:
- 8,192 logical bytes total across four 512×32-bit banks.
- Bank 0: weights, 576 bytes used.
- Bank 1: aggregate activation/ring/vector working buffers, 1,024-byte cap.
- Bank 2: K plane, 2,048 bytes.
- Bank 3: V plane, 2,048 bytes.
- Sequence 256 K+V allocation: 4,096 bytes; modeled KV spill: 0 bytes.
- M11.0 used footprint: 5,696 bytes.

The prior M10.6 Candidate E-8KiB model used a 1,536-byte non-KV activation/ring/vector allocation and reported a 6,208-byte sequence-256 working set. That historical report is preserved, but its cycle outputs are **not carried forward as predictions** for the revised M11.0 1,024-byte Bank 1 allocation. The revised model and integrated RTL must be recalculated and validated before any v2 latency estimate is published.

## 2. Available evidence — strict classification

| Item | Value / state | Evidence class | Interpretation |
|---|---:|---|---|
| M8 v1 sequence-10 RTL receipt | 35,510 cycles | RTL simulation receipt | Exact recovered M8 package-cycle sum; not wall-clock latency |
| M8 v1 host-write receipt | 4,990 writes | RTL simulation receipt | M8 runtime/host-managed cache/control transactions |
| M8 v1 packed KV append + prefix-read traffic | 1,040 bytes at seq=10 | Software accounting reconstructed from M8 trace | 160 B append + 880 B reads; not measured DRAM bytes |
| v1 on-chip KV spill at seq=256 | N/A | Architecture boundary | v1 KV was host-managed, not a resident on-chip KV plane |
| v2 M11.0 sequence-256 KV capacity | 4,096 B | Logical capacity arithmetic | 16 B/token × 256 tokens |
| v2 M11.0 sequence-256 KV spill | 0 B | Architectural-model result | Logical capacity fit only; not hardware verified |
| v2 M11.0 used footprint | 5,696 B | Logical memory-map arithmetic | 576 + 1,024 + 4,096 |
| v2 M11.1–M11.3 integration | In progress | Source-code state | Exact-head CI, closed-loop, formal and implementation gates remain |
| v2 AWS F2 tokens/sec | NOT MEASURED | No runtime receipt | No F2 AFI or live workload run |
| v2 AWS F2 latency | NOT MEASURED | No runtime receipt | No elapsed-time or device-cycle receipt |
| v2 AWS F2 clock / timing | NOT MEASURED | No synthesis/implementation receipt | No Vivado reports |
| v2 AWS F2 resources | NOT MEASURED | No synthesis receipt | No LUT/FF/DSP/BRAM/URAM reports |
| v2 power / energy | NOT MEASURED | No instrumented receipt | No power claim |

### Important non-comparison

The M10.6 pre-revision Candidate E/8-KiB software model produced cycle outputs of 8,429 / 53,716 / 214,736 for sequence 10/64/256. Those outputs belong to the old 6,208-byte allocation and are not presented as M11.0 or RTL cycle results. A matched v1 sequence-256 cycle baseline is also unavailable. Therefore, no v1-versus-v2 sequence-256 speedup or latency ratio is reported.

## 3. Required benchmark matrix

All future rows must use identical model/input hashes, signed-INT4 semantics, batch size, sequence length, warmup policy and output-correctness checks.

| Workload | Sequence | v1 RTL cycles | v2 RTL cycles | v1 wall latency | v2 wall latency | v1 tokens/sec | v2 tokens/sec | v2 KV spill |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| M5.3 INT4 MLP | N/A | Pending | Pending | Pending | Pending | Pending | Pending | N/A |
| M6 compiled model | N/A | Pending | Pending | Pending | Pending | Pending | Pending | N/A |
| M8 Transformer | 10 | 35,510 receipt | Pending | Pending | Pending | Pending | Pending | Model: 0 B |
| M8 Transformer | 64 | Pending | Pending | Pending | Pending | Pending | Pending | Model: 0 B |
| M8 Transformer | 256 | Pending | Pending | Pending | Pending | Pending | Pending | Model: 0 B |

The 64/256 zero-spill entries refer only to the M11.0 logical capacity arithmetic (K/V storage at 16 bytes/token). They must be replaced with measured/integrated evidence labels when the controller is verified.

## 4. Metrics and calculation rules

- **RTL cycles:** count exact accepted workload cycles from a frozen testbench; report start/end boundaries and all stall cycles.
- **Latency:** use device-side elapsed time and end-to-end host elapsed time separately. Report p50/p95, sample count, warmups and variance.
- **Tokens/sec:** completed output tokens divided by measured elapsed seconds. Do not infer measured throughput from simulation cycles or a synthesis clock.
- **KV spill:** count actual KV bytes serviced outside the designated on-chip K/V banks. Report append/read/refill traffic separately; 0 B only when instrumented and verified for the exact workload.
- **Synthesis:** report LUT/FF/DSP/BRAM/URAM/HBM mapping, inferred RAM modes, and tool versions.
- **Implementation:** report clock constraints, achieved clock, WNS/TNS, critical path, congestion and implementation status.
- **Runtime:** report AFI ID, F2 instance type, region, shell release, host SDK/driver, DMA path, workload hash and raw logs.

## 5. AWS F2 implementation boundary

AWS F2 uses an AWS Shell plus customer Custom Logic. The F2 HDK Small Shell requires shell-compatible integration; a generic AXI/PCIe wrapper alone is not an F2-ready accelerator image. The current AWS documentation describes a Small Shell without a built-in DMA engine, so the design must integrate a supported customer DMA path or an approved Streaming Data Engine path.

The current AWS F2 documentation lists supported Vivado 2025.2/2025.1 HDK toolchains and F2 FPGA Developer AMIs. Tool and AMI versions must be rechecked at build time.

References:
- AWS F2 Developer Documentation: https://awsdocs-fpga-f2.readthedocs-hosted.com/latest/
- AWS F2 HDK guide: https://awsdocs-fpga-f2.readthedocs-hosted.com/latest/User-Guide-AWS-EC2-FPGA-Development-Kit.html
- AWS official F2 HDK repository: https://github.com/aws/aws-fpga/tree/f2
- AWS EC2 F2 overview: https://aws.amazon.com/ec2/instance-types/f2/

## 6. Acceptance gates before publication

1. Exact-head M11 CI passes all M10/M11 Python tests and all Icarus tests (no skips).
2. Yosys SAT accumulator-bound proof passes; separate proofs/equivalence checks cover ring, queue, SRAM collision and arithmetic invariants.
3. M5.3/M6/M8 closed-loop RTL workloads at sequence 10/64/256 match Python goldens exactly with no dropped/duplicated/reordered flits, no silent queue overflow and no deadlock under the declared backpressure tests.
4. Revised M11.0 capacity model and RTL address map agree; KV append/prefix reads are instrumented and prove 0 B external KV spill at sequence 256.
5. AWS F2 shell-compatible CL wrapper, DMA path and Vivado build complete; synthesis and implementation reports are archived.
6. AFI is created and loaded on an authorized F2 instance; live workloads match the golden outputs.
7. Repeated benchmark runs produce raw logs, environment manifests and SHA-256 hashes. Only then may measured tokens/sec, latency or comparative performance claims be populated.

## 7. Current decision

This report is an evidence register and pre-measurement benchmark specification, not a completed investor performance report. The only publishable current v2 advantage statement is: **the M11.0 logical bank map has capacity for the modeled 4,096-byte sequence-256 K/V plane with 0 bytes of modeled KV spill**. All hardware, throughput, latency and comparative performance claims remain pending.

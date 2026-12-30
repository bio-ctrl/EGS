<!-- PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP. Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation. No open-source or public redistribution license. -->

# ORCUS v2 — AWS EC2 F2 Cloud-FPGA Port and Benchmark Plan

**Status:** PLANNED / NOT EXECUTED  
**Target family:** AWS EC2 F2, AMD Virtex UltraScale+ HBM VU47P  
**Design flow:** AWS F2 FPGA Development Kit HDK + AMD Vivado; F2 Small Shell  
**Reference date:** 2026-12-04

## 1. Platform facts and integration boundary

AWS F2 is not a generic PCIe FPGA board. Each FPGA is partitioned into the AWS Shell (platform management and host-facing infrastructure) and Custom Logic (customer accelerator). The HDK Small Shell must be integrated through the AWS-provided interfaces and constraints. AWS documentation describes the Small Shell as exposing 88% usable FPGA resources and notes that it has no built-in DMA engine; the CL design must supply a supported DMA path or use the Streaming Data Engine integration path. A generic AXI/PCIe wrapper alone is therefore not an AWS F2-compatible image.

The F2 HDK supports Vivado 2025.2 and 2025.1 in the current documentation. The current AWS FPGA Developer AMI listing includes 2025.2 images for Rocky Linux 8.10 and Ubuntu 24.04. AMD tool flows require x86-64 EC2 instances; Graviton is not compatible with the HDK toolchain. These versions must be rechecked at execution time.

References:
- AWS F2 Developer Documentation: https://awsdocs-fpga-f2.readthedocs-hosted.com/latest/
- AWS F2 development kit / Shell and HDK guide: https://awsdocs-fpga-f2.readthedocs-hosted.com/latest/User-Guide-AWS-EC2-FPGA-Development-Kit.html
- AWS official F2 HDK repository: https://github.com/aws/aws-fpga/tree/f2
- AWS F2 instance overview: https://aws.amazon.com/ec2/instance-types/f2/

## 2. Port architecture

1. Keep the ORCUS compute and memory subsystems independent of the AWS shell.
2. Add an AWS Custom Logic integration layer using the exact F2 HDK release's `cl_ports.vh`, shell interfaces, clock/reset, interrupt and DMA conventions.
3. Choose and document one host transfer path:
   - customer-implemented DMA engine, or
   - AWS-supported Streaming Data Engine integration, if its supported interface and licensing fit the design.
4. Map ORCUS initialization, status and final-output transfers to the selected host path. Do not expose intermediate activation/KV traffic to the host during the claimed autonomous inference path.
5. Keep the ECP5 ULX3S board wrapper and F2 CL wrapper separate. Do not contaminate the ECP5 baseline with AWS shell dependencies.

## 3. Reproducible build manifest

Every F2 build must record:
- AWS F2 HDK release/tag and commit SHA;
- exact FPGA Developer AMI ID, OS/kernel and architecture;
- exact EC2 instance type and region;
- Vivado version/build and all license/tool environment details;
- Small Shell release/version and shell checkpoint hash;
- RTL source commit, top-level module, constraints, clock targets and generated IP versions;
- synthesis and implementation logs, resource/timing reports, DCP/AFI identifiers and SHA-256 hashes;
- host runtime/SDK version, DMA path, driver/runtime logs and test workload manifest.

A source-level wrapper or successful simulation is not a synthesis, implementation, AFI, or on-cloud execution receipt.

## 4. Benchmark protocol

Use the same frozen ORCUS workloads and input/model hashes for:
- M5.3 INT4 MLP;
- M6 compiled model path;
- M8 quantized Transformer block;
- sequence lengths 10, 64 and 256 where the workload semantics support them.

Capture independently:
- cycle-accurate simulation: exact cycles, tokens completed, queue stalls, deadlocks/timeouts and golden-output comparison;
- synthesis: LUT/FF/DSP/BRAM/HBM/URAM resources and inferred memory mapping;
- implementation: achieved clock, worst negative slack, critical path and implementation status;
- live F2 runtime: host-to-device and device-to-host transfer time, kernel latency, end-to-end latency, tokens/sec, batch size, warmup, repetitions, variance and thermal/power data only where directly measured;
- ECP5 baseline: same workload semantics and golden hashes, with board build and physical-board execution reported separately.

Do not compute measured tokens/sec from simulated cycles or synthesis timing. A projection may be reported separately, explicitly labeled as a model estimate.

## 5. Acceptance gates

- F2-0: shell/toolchain compatibility and supported host transfer path reviewed.
- F2-1: shell-compatible CL wrapper compiles and passes AWS-provided interface checks.
- F2-2: Vivado synthesis completes; resource and inferred-memory reports are archived.
- F2-3: Vivado implementation completes with explicit timing constraints and reports.
- F2-4: AFI build/register/load succeeds on an authorized F2 instance.
- F2-5: runtime executes deterministic workload vectors and matches the Python golden exactly.
- F2-6: repeated end-to-end benchmarks produce raw logs and SHA-256 manifests; ECP5 comparison uses identical workloads and clearly separated evidence categories.

## 6. Current blockers and restrictions

- No AWS account/instance execution, paid resource launch, Vivado run, AFI, or F2 runtime result has been performed in this task.
- Actual cloud execution requires an authorized AWS account, an approved budget and explicit approval before incurring charges.
- The current ORCUS v2 RTL is not yet a complete integrated accelerator. The M11.1 arbiter/KV controller and M11.2 ring are in development; vector units, sequencer integration, top-level shell adapter, formal proofs and end-to-end workloads remain incomplete.
- No tokens/sec, latency, resource, timing, HBM bandwidth, power or performance advantage is claimed for AWS F2.

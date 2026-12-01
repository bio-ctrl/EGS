# ORCUS M10.1 — Competitive Architecture & Data-Movement Bottleneck Baseline

**Execution:** EGS-0052  
**Tracking issue:** [#60 — ORCUS M10 — Memory-Centric Computing Architecture Discovery](https://github.com/bio-ctrl/EGS/issues/60)  
**Status:** M10.1 research baseline drafted; source-backed specifications and ORCUS simulation baseline recorded. No new hardware measurements or candidate superiority claims are made.

## 1. Executive finding

The strongest conclusion is not that incumbents have ignored data movement. They have invested heavily in it:

- NVIDIA combines large off-package HBM with large shared caches, per-SM shared memory/register files, asynchronous transfer mechanisms, and high-bandwidth GPU-to-GPU fabrics.
- Google TPU7x (Ironwood) combines HBM with on-chip SRAM vector memory, TensorCores/SparseCores, and high-bandwidth inter-chip links.
- AWS Trainium3 combines HBM with software-managed on-chip SRAM (SBUF), DMA engines, near-memory accumulation, heterogeneous compute engines, and NeuronLink.
- Cerebras WSE-3 takes a more radical wafer-scale approach: a very large distributed on-wafer compute fabric with a large aggregate on-chip memory and extremely high aggregate on-chip bandwidth.

Therefore, “put compute closer to memory” is not, by itself, a novel EGS thesis. Existing systems already use caching, scratchpads/SRAM, dataflow scheduling, DMA, local reuse, and large fabrics. EGS must find a specific workload/communication regime where a different organization produces a measurable advantage after accounting for capacity, movement, synchronization, physical implementation, and software cost.

## 2. Competitive architecture comparison

Published product specifications are generation-specific and often vendor-reported theoretical maxima. They are not directly comparable application throughput. The table is an orientation baseline, not a benchmark ranking.

| Platform / reference generation | Memory hierarchy and data movement | Published memory / interconnect figures | Architectural implication |
|---|---|---|---|
| **NVIDIA Hopper H100 SXM** | Off-package HBM3 is device memory; 50 MB L2 caches HBM accesses; each SM has configurable shared memory/L1 and register file. CUDA exposes explicit/asynchronous movement and thread-block-cluster distributed shared-memory mechanisms. Data is staged/reused through registers, shared memory, L1/L2 and HBM. | 80 GB HBM3; 3.35 TB/s HBM bandwidth; 50 MB L2; up to 228 KB shared memory per SM; NVLink up to 900 GB/s (product configuration dependent). | A hierarchical cached GPU, not a “compute-only” architecture. Data reuse and asynchronous staging can reduce repeated HBM traffic, but capacity misses, cache behavior, layout and inter-GPU communication still matter. |
| **NVIDIA Blackwell B200 SXM / GB200 family** | Retains hierarchical HBM/cache/register/shared-memory model; Blackwell adds two-die package-level integration and high-bandwidth die-to-die connection in Blackwell GPUs. GB200 platform figures must not be conflated with a single B200 GPU. | NVIDIA reference architecture lists B200 SXM at 180 GB HBM3e and up to 8 TB/s per GPU. NVIDIA describes 10 TB/s die-to-die for the two-die Blackwell GPU. | Demonstrates that incumbent GPUs are already evolving memory capacity, bandwidth and intra-package communication. A new EGS design must compare at a clearly defined device/system boundary. |
| **Google TPU7x (Ironwood)** | HBM is the large-capacity device-memory tier. On-chip VMEM SRAM supplies data to TensorCores at higher bandwidth; TensorCores handle dense matrix operations and SparseCores handle sparse/embedding work. XLA/compiler scheduling and TPU interconnect coordinate data placement and movement. | 192 GiB HBM per chip; 7,380 GB/s HBM bandwidth; 2 TensorCores and 4 SparseCores; 1,200 GB/s bidirectional ICI per chip. | A specialized matrix/dataflow architecture with a hierarchy of HBM and on-chip SRAM. Memory-bound vector operations or poor locality can remain limiting despite high HBM bandwidth. |
| **AWS Trainium3** | Each NeuronCore-v4 contains software-managed on-chip SRAM (SBUF), Tensor/Vector/Scalar/GPSIMD engines, and DMA. AWS documents a near-memory accumulation operation allowing DMA read-add-write into SRAM in one transfer. HBM supplies large capacity; NeuronLink supports scale-out/pooling. | 144 GiB HBM per chip; 4.9 TB/s HBM and DMA bandwidth; 256 MiB SBUF per chip; 2.56 TB/s NeuronLink-v4 per device (AWS documentation's per-device figure). NeuronCore-v4 has 32 MiB on-chip SRAM per core. | Explicitly demonstrates that SRAM-locality and near-memory operations are already commercial design strategies. A competing idea must beat a well-scheduled scratchpad/DMA baseline, not an intentionally naive host-fed design. |
| **Cerebras WSE-3 / CS-3** | Wafer-scale distributed processing and on-wafer memory/fabric reduce the need to move activations and partial results across separate accelerator packages. Compiler maps computation/dataflow across many processing elements; system-level memory and networking remain part of the complete deployment boundary. | Cerebras/SEC disclosures report 900,000 cores, 44 GB on-chip memory and 21 PB/s aggregate on-chip memory bandwidth for WSE-3. These are aggregate wafer-scale figures, not per-core bandwidth and not directly comparable with a single HBM interface. | A strong counterexample to simplistic “memory is always off-chip” framing. It trades wafer-scale manufacturing, yield, packaging, power delivery, cooling and system complexity for enormous local fabric/memory capacity and bandwidth. |

### Interpretation cautions

1. **Bandwidth boundaries differ.** HBM bandwidth, SRAM/VMEM/SBUF bandwidth, DMA bandwidth, die-to-die bandwidth, chip-to-chip bandwidth, and aggregate wafer fabric bandwidth are distinct quantities.
2. **Capacity is not bandwidth.** A large HBM capacity does not establish that a workload is compute-bound; a high bandwidth does not guarantee useful bandwidth under a particular access pattern.
3. **Peak figures are not sustained application rates.** M10.2 must model utilization, burst/transaction efficiency, bank conflicts, contention, synchronization, and compiler schedule.
4. **Different precision and sparsity assumptions invalidate naive TOPS/W comparisons.** M10.4 must match workload, numerical precision, sparsity, batch/sequence shape, and counting convention.
5. **Cerebras aggregate on-wafer figures are not a like-for-like single-device HBM metric.** Report their boundary exactly as published.

## 3. ORCUS evidence baseline

### 3.1 M5.3: 16-tile signed-INT4 MLP simulation

The accepted M5.3 deterministic 8→8→4 signed-INT4 MLP cycle decomposition for both 16-tile centralized and grouped configurations is:

| Phase | Cycles | Share of 592 cycles |
|---|---:|---:|
| Host load | 390 | 65.88% |
| Active compute | 48 | 8.11% |
| Result drain | 154 | 26.01% |
| **Total** | **592** | **100%** |

Host load plus result drain = 544/592 = **91.89%** of the measured MLP simulation cycles. This is the basis for the shorthand “about 92% data movement.” Important precision: the 91.89% includes **both input loading and result draining**; it is not a direct measurement of scratchpad write time alone, bytes moved, energy, or physical bandwidth. The 16-tile compute phase achieved 4.75× compute-only speedup relative to one tile, corresponding to 29.6875% parallel efficiency for this specific configuration/workload. Total-workload speedup was 2.0473×. Centralized and grouped variants had identical cycle counts for this tested workload.

These numbers are cycle counts from RTL simulation, not measured silicon or FPGA application throughput.

### 3.2 M8: quantized Transformer block

Accepted M8 profile:
- d_model=10, 2 attention heads, head_dim=5
- sequence length 10, FFN hidden width 12
- 35,510 simulated RTL cycles
- 4,990 host-write transactions
- 4,950 fewer host-write transactions versus the documented analytical full-prefix recomputation traffic baseline

The 4,950 figure is an analytical traffic comparison, not a separately timed competing RTL implementation. The KV cache is host-managed, not on-chip SRAM. The M8 profile is small and bounded; it is not representative of large production transformer workloads.

### 3.3 What the ORCUS baseline does and does not establish

It establishes that the tested 16-tile MLP's end-to-end simulated schedule is dominated by host load and result drain cycle windows. It does **not** yet isolate:
- host-to-scratchpad bytes versus scratchpad-to-compute reads;
- scratchpad bank/port utilization or effective data bandwidth;
- AXI/UART protocol overhead versus actual payload transfer;
- memory access energy versus arithmetic energy;
- whether a better schedule, larger/banked SRAM, local interconnect, or compute-in-memory would improve total performance;
- whether the same bottleneck persists for larger batch, longer sequence, larger layers, or different precisions.

M10.2 must split these effects before architecture selection.

## 4. M10.2–M10.4 quantitative metric contract

Every comparison must publish workload shape, precision, tensor sizes, batch/sequence, tile/PE count, memory capacities, technology assumptions, and whether each value is measured, simulated, modeled, or taken from a vendor source.

### 4.1 Workload and computation

For each layer/operator, record:
- (N_{MAC}): multiply-accumulate count, with the convention that one MAC is either one MAC or two operations stated explicitly.
- (B_W, B_X, B_Y): bytes of weights, input activations and output activations at the selected precision.
- (B_{KV}): key/value cache bytes and read/write traffic where applicable.
- Reuse factors for weights, activations, partial sums, and KV elements.
- Useful operations, padding/wasted operations, and arithmetic utilization.

Arithmetic intensity:
[
AI = \frac{\text{useful operations}}{\text{bytes transferred across the specified boundary}}
\quad [\text{ops/byte}]
]
Compute separate intensities for host↔accelerator, HBM↔on-chip SRAM, SRAM↔compute array, and inter-tile/interconnect boundaries. Do not combine them into one unlabeled number.

### 4.2 Data movement and latency

Record:
- bytes and transactions read/written at each hierarchy boundary;
- payload bytes versus protocol/control bytes;
- load, compute, synchronization/stall, and result-drain cycles;
- total cycles and cycles per token/sample/output;
- effective bandwidth = payload bytes / measured or simulated transfer time;
- utilization = effective bandwidth / stated sustainable bandwidth, with direction and accounting boundary;
- data reuse per fetched byte and bytes moved per useful MAC;
- queue depth, bank conflicts, port occupancy, arbitration wait, interconnect hops, and backpressure;
- end-to-end latency and steady-state throughput separately.

For ORCUS M5.3, preserve the existing 390/48/154 cycle decomposition as a regression baseline, then add counters that distinguish actual host input writes, scratchpad reads, result writes, result reads, and idle/stall cycles. M8 should add explicit bytes/transactions per tensor and distinguish host-managed KV operations.

### 4.3 Energy and physical cost model

Do not infer energy from cycle share. For each memory level and compute class, use explicit energy-per-access or energy-per-bit ranges sourced from a named process/technology/reference, and run sensitivity sweeps. Report:
- modeled memory energy by hierarchy boundary;
- modeled arithmetic energy;
- interconnect/clock/control energy where available;
- total modeled energy per inference and per useful operation;
- energy-delay product (EDP) and energy per token/sample;
- area/capacity budget and density assumptions;
- clock target, timing margin, thermal/power envelope, and packaging assumptions.

Energy model template:
[
E_{total}=\sum_i (N_{read,i}E_{read,i}+N_{write,i}E_{write,i})+
N_{op}E_{op}+E_{interconnect}+E_{control}
]
Every (E_i) must carry units, provenance, and a low/nominal/high sensitivity range. A model-only energy result must be labeled **analytical estimate**, never measured power.

### 4.4 Roofline / communication lower bound

For a defined compute peak (P_{peak}), boundary bandwidths (BW_i), and arithmetic intensities (AI_i), use a multi-level lower-bound model:
[
T_{bound} \ge \max\left(\frac{N_{ops}}{P_{peak}},\max_i\frac{B_i}{BW_i}\right)
]
Then explicitly add non-overlapped synchronization, launch, arbitration and dependency costs. Where transfers overlap compute, use a schedule model rather than simply summing times. Report ideal bound, modeled schedule, and RTL-simulated cycles separately.

### 4.5 Required M10.4 comparison set

At minimum, compare on identical deterministic workloads:
1. Existing ORCUS M5.3 16-tile schedule (measured RTL cycle baseline).
2. ORCUS optimized local-dataflow schedule (if implemented; preserve function and correctness).
3. Candidate compute-near/in-memory architecture model.
4. Candidate banked/distributed local-scratchpad + explicit dataflow architecture model.
5. Candidate hybrid hierarchy model.
6. Published reference-system envelope for NVIDIA, TPU, Trainium and WSE only where public metrics and workload boundaries permit a defensible mapping. Otherwise mark “not comparable / insufficient public data”; do not manufacture equivalent cycle numbers.

Report normalized outcomes: cycles/inference, useful ops/cycle, bytes/useful op by boundary, modeled energy/useful op, EDP, SRAM capacity, area estimate, sustainable bandwidth, and sensitivity to memory latency/bandwidth/energy.

## 5. Research hypotheses to test (not conclusions)

- **H1 — Locality-first dataflow:** a statically scheduled distributed scratchpad fabric may reduce repeated host/interconnect transfers for workloads with predictable reuse, but could lose to a mature cache/DMA system on irregular or dynamic shapes.
- **H2 — Near-memory accumulation:** moving partial-sum accumulation closer to operand storage may reduce round trips, but introduces write-port, precision, atomicity, bank-conflict, and thermal constraints.
- **H3 — Hybrid memory hierarchy:** a small high-bandwidth local store plus larger shared/off-chip memory may improve energy-delay for a bounded workload family, but the compiler's tiling and data-layout overhead may erase the gains.
- **H4 — Compute-in-memory:** analog or digital in-memory operations may reduce data movement for suitable matrix operations, but must account for ADC/DAC or peripheral overhead, precision/noise, write endurance (where relevant), density, yield, and mapping overhead. It is not presumed to be the winner.

## 6. M10.1 deliverables and exit criteria

M10.1 is complete when:
- the competitor memory hierarchy and public figures are source-attributed and boundary-labeled;
- ORCUS M5.3/M8 evidence is accurately reproduced with scope limitations;
- the ~92% shorthand is explicitly defined as host-load plus result-drain cycles in the 16-tile MLP simulation;
- M10.2–M10.4 metrics, equations, comparison rules, and evidence labels are specified;
- unresolved data requirements are recorded rather than filled with assumptions.

**M10.1 status:** Documentation baseline drafted. No new simulation, architecture prototype, energy measurement, or physical hardware test was performed in this phase.

## 7. Primary sources

### NVIDIA
- NVIDIA H100 Architecture Whitepaper — HBM3, 50 MB L2, shared memory/register hierarchy, async execution and distributed shared memory: https://resources.nvidia.com/en-us-hopper-architecture
- NVIDIA HGX H100/H200/B200 reference architecture specs — B200 SXM HBM capacity/bandwidth: https://docs.nvidia.com/reference-architectures/hgx-ai-factory-h100-h200-b200/components
- NVIDIA Blackwell Architecture Technical Brief: https://resources.nvidia.com/en-us-blackwell-architecture

### Google
- Google Cloud TPU machines — TPU7x, v6e and v5p specifications: https://docs.cloud.google.com/compute/docs/tpus/tpu-machines
- TPU7x (Ironwood) architecture and memory hierarchy (HBM, VMEM, TensorCore/SparseCore): https://docs.cloud.google.com/tpu/docs/tpu7x
- Understanding TPUs — system overview and programming/dataflow context: https://docs.cloud.google.com/docs/compute-area/tpus

### AWS
- AWS Neuron Trainium3 Architecture — HBM, SBUF, DMA and NeuronLink specifications: https://awsdocs-neuron.readthedocs-hosted.com/en/latest/about-neuron/arch/neuron-hardware/trainium3.html
- AWS NeuronCore-v4 Architecture — software-managed 32 MiB SRAM/core and near-memory accumulation: https://awsdocs-neuron.readthedocs-hosted.com/en/latest/about-neuron/arch/neuron-hardware/neuron-core-v4.html

### Cerebras
- Cerebras SEC filing (2026) — WSE-3 disclosures including 900,000 cores, 44 GB on-chip memory and 21 PB/s aggregate bandwidth: https://www.sec.gov/Archives/edgar/data/2021728/000162828026035214/cerebras-424b4.htm
- Cerebras investor filing / WSE-3 comparison: https://investors.cerebras.ai/static-files/87311ea8-cc8f-4f21-98f5-f24efa18d9ca

## 8. Open data requirements for M10.2

- Obtain raw M5.3 simulation artifact and confirm the exact testbench counter definitions for load/compute/drain; add byte-level instrumentation before treating cycles as bytes or energy.
- Define representative larger MLP and Transformer inference shapes and batch/sequence sweeps.
- Select process/technology-specific SRAM, HBM, DRAM, interconnect and arithmetic energy/area assumptions with citations and uncertainty ranges.
- Establish comparable sustained bandwidth assumptions rather than relying only on advertised peak bandwidth.
- Decide whether initial candidate models are cycle-accurate discrete-event simulations, analytical roofline models, or both; preserve a deterministic seed/configuration and raw JSON output.

---
**Evidence boundary:** This document is a source-attributed competitive review and a specification for future experiments. It does not establish that ORCUS or a proposed EGS architecture outperforms NVIDIA, Google, AWS, Cerebras, or any other system.

# ORCUS M10.5 — Falsification Resolution & Competitive Benchmark v2

**Execution:** EGS-0053  
**Branch:** `research/orcus-m10-architecture-discovery`  
**Implementation:** `orcus/m10_benchmark_v2.py`  
**Tests:** `tests/test_m10_benchmark_v2.py`  
**Status:** Deterministic software benchmark authored; exact-head CI validation pending. No candidate RTL or new physical implementation is claimed.

## 1. Executive decision

**Advance Candidate E with an 8,192-B logical local-SRAM budget (four 2,048-B DP16KD-equivalent capacity blocks) as the M11 RTL implementation hypothesis.** The M10.5 model shows that this budget can hold the complete modeled sequence-256 working set and eliminate the prior 406,112-B spill/refill path. This is a capacity and traffic-model result, not a mapped memory implementation or measured speedup.

Two falsification outcomes are important:

1. **M5.3 cold-start compression FAILS.** The exact canonical 48-B M5.3 8→8→4 packed weight image is SHA-256 hashed. The existing zero-run/literal-run codec is lossless but expands the image to 50 B. With the ring's 4-B first-layer input, cold-start transfer is 54 B against a 28-B threshold. No 2:1 lossless compression claim is supportable.
2. **M8 RTL receipt reproduction PASSES at zero-cycle tolerance; causal allocation of the aggregate-model residual remains unresolved.** The recovered M8 artifact lists eight subpackage cycle receipts that sum exactly to 35,510. The M10.2 aggregate equation is 27,266, leaving 8,244 cycles (23.2% of the RTL receipt) unallocated by that aggregate model. The artifact does not expose a separate host-orchestration boundary counter. The benchmark therefore preserves the 8,244-cycle residual as unallocated rather than mislabeling it as measured host overhead.

## 2. M5.3 exact weight-image falsification

The image is recreated from the canonical deterministic fixture `tests/test_host_tile_rtl.py::workload`:

- Layer 1: eight rows × eight signed INT4 values.
- Layer 2: four rows × eight signed INT4 values.
- Each eight-value row is packed into one 32-bit word in nibble order, serialized little-endian.
- Total: 12 words = 48 bytes.

| Test | Result |
|---|---:|
| Raw image length | 48 B |
| Raw image SHA-256 | `6c0cdd9ff2edc9e3f96b719625821ddb77d2a2c0070feea733808ae9ac079cb1` |
| Zero-run/literal-run encoded length | 50 B |
| Encoded SHA-256 | `526fe62d52023c03e03cb431733d216d0212741caf30b8fea37b3c6eda9d0fa1` |
| Decode equals original | PASS |
| Candidate E cold-start weight + ring input | 50 + 4 = 54 B |
| Cold-start threshold | 28 B |
| **Compression gate** | **FAIL** |

The codec has no assumed compression ratio. It expands this actual fixture by 2 B. Candidate E can still preload the uncompressed 48-B weights once and reuse them locally, but it does not meet the M5.3 cold-start transfer gate. The steady-state 4-B input-only case is a different boundary and must not be substituted for cold-start.

## 3. M8 seq=10 receipt reconciliation

Recovered evidence:

- Workflow run: `46363024053`
- Artifact: `15350719062`
- Artifact ZIP SHA-256: `b063f596542d1da895a6f5fef48e88dede03f96d4bab066f9a21288747383c85`
- RTL runtime source commit: `7e8907270d5b386df3aecc73b5843e344df6962d`

| Subpackage | RTL-simulated cycles |
|---|---:|
| Q projection | 4,530 |
| K projection | 4,530 |
| V projection | 4,530 |
| Score head 0 | 3,530 |
| Score head 1 | 3,530 |
| Context head 0 | 2,720 |
| Context head 1 | 2,720 |
| FFN (two layers) | 9,420 |
| **Sum** | **35,510** |
| RTL receipt | 35,510 |
| Receipt error | **0 cycles** |

The independent subpackage sum reproduces the RTL receipt exactly. The aggregate M10.2 equation gives 27,266 cycles; the difference is 8,244 cycles. The receipt artifact contains package totals, dispatch counts and host-write totals, but not a separately instrumented count for host orchestration between subpackages. Therefore:

- The strict receipt reproduction check passes at 0-cycle tolerance.
- The 8,244-cycle aggregate-model residual is explicitly retained.
- It is not valid to assert that 8,244 cycles are exclusively host-orchestration overhead.
- M10.5 does not use the 27,266-cycle equation as if it were an RTL receipt. Candidate cycle values remain model outputs pending M11 RTL.

## 4. Candidate E local-SRAM capacity experiment

The M10.4 2-KiB configuration reserves 576 B for weights and 512 B for activation buffering, leaving 960 B for KV. The packed KV append image is 16 B/token.

| M8 sequence | KV image | E / 2-KiB spill | E / 2-KiB spill+refill | E / 8-KiB spill+refill |
|---:|---:|---:|---:|---:|
| 10 | 160 B | 0 B | 0 B | 0 B |
| 64 | 1,024 B | 64 B | 2,144 B | 0 B |
| 256 | 4,096 B | 3,136 B | 406,112 B | 0 B |

At 8,192 B capacity, the modeled full sequence-256 working set is 6,208 B:

- Weights: 576 B
- Activation buffer: 512 B
- Ring buffer: 512 B
- Vector working buffers: 512 B
- KV cache: 4,096 B
- Remaining capacity: 1,984 B

The modeled arithmetic intensity is:

| M8 sequence | Candidate E / 2-KiB | Candidate E / 8-KiB |
|---:|---:|---:|
| 10 | 16.818 ops/B | 16.818 ops/B |
| 64 | 12.898 ops/B | 18.215 ops/B |
| 256 | 0.888 ops/B | 18.428 ops/B |

The 8-KiB configuration removes modeled KV spill/refill at all three tested sequence lengths and retains higher arithmetic intensity at long context. Its modeled cycle outputs are 8,429 / 53,716 / 214,736 cycles for seq=10/64/256, versus 8,429 / 54,262 / 316,274 for E / 2-KiB. These are software-model outputs, not RTL measurements. This is conditional on the capacity and access assumptions in the simulator. It does not prove simultaneous SRAM port availability, conflict-free banking, or achievable clock frequency.

## 5. Reproducible benchmark matrix

`orcus/m10_benchmark_v2.py` emits 35 deterministic rows:

- Architectures: Baseline, A, B, C, D, Candidate E / 2-KiB, Candidate E / 8-KiB.
- Workloads: M5.3 signed-INT4 8→8→4, M6 10→5→3, M8 sequence 10, 64 and 256.
- Metrics: modeled cycles, external bytes, KV resident/spill/refill bytes, arithmetic intensity, working-set bytes, DP16KD-equivalent capacity blocks, host-write transactions, communication share and gate outcomes.
- Integrity: actual M5.3 weight image SHA-256, encoded image SHA-256 and exact decode comparison.
- M8 receipt: subpackage-level receipt sum plus separate aggregate-equation residual.

The isolated CI workflow runs `python -m orcus.m10_benchmark_v2`, runs all `test_m10*.py` tests, and uploads the JSON matrix as `orcus-m10-benchmark-v2`.

### M10.1 competitive reference framework

| Reference | Published memory hierarchy figures | Comparison boundary |
|---|---|---|
| NVIDIA H100 SXM | 80 GB HBM3; 3.35 TB/s HBM3; 50 MB L2 | Single GPU HBM/cache hierarchy |
| NVIDIA Blackwell B200 SXM | 180 GB HBM3e; up to 8 TB/s HBM3e | B200 GPU; do not conflate with GB200 system |
| Google TPU7x Ironwood | 192 GiB HBM; 7,380 GB/s HBM; on-chip VMEM | Per-chip HBM and ICI are distinct |
| AWS Trainium3 | 144 GiB HBM; 256 MiB SBUF; 4.9 TB/s HBM/DMA | HBM, SBUF/DMA and NeuronLink are distinct |
| Cerebras WSE-3 | 44 GB on-wafer memory; 21 PB/s aggregate on-wafer bandwidth | Wafer-scale aggregate, not single-device HBM |

These are source-attributed vendor/product-generation reference figures inherited from `docs/ORCUS_M10_1_COMPETITIVE_BOTTLENECK.md`. They are not directly comparable to ORCUS's small INT4 software-model workloads. No competitor cycle count, energy, throughput, or normalized ranking is invented. A credible comparison requires matched model, precision, batch/sequence, software stack, memory boundary and measured workload traces.

## 6. Remaining physical and implementation risks

1. **Ring backpressure:** ready/valid propagation, elastic buffering, multi-hop congestion, deadlock freedom and tag/order preservation are unproven in RTL.
2. **SRAM port arbitration:** four logical banks and 6,208-B modeled occupancy do not establish a conflict-free physical macro schedule. Simultaneous KV append/read and vector/ring access require explicit arbitration and stall accounting.
3. **DMA descriptor queues:** descriptor depth, starvation, burst boundaries, completion ordering, reset/error recovery and host cold-start sequencing remain unimplemented.
4. **ECP5 area/timing:** four DP16KD-equivalent blocks describe nominal capacity, not a completed Yosys/nextpnr mapping. Ring fanout, vector logic, queues and arbitration may exceed available resources or timing.
5. **ASIC area/timing:** no SRAM compiler, process node, macro aspect ratio, floorplan, wire RC, clock tree, power grid or signoff budget has been selected. No ASIC area, frequency, power or thermal result exists.
6. **Vector arithmetic:** the exact bit widths, rounding, saturation and approximation contract for Softmax/RMSNorm must be locked against the M8 software golden before RTL equivalence can pass.
7. **Cold-start compression:** the exact M5.3 fixture fails the 28-B gate; no codec-based remedy is claimed.

## 7. M10.5 acceptance ledger

| Criterion | Result |
|---|---|
| Actual M5.3 image exported and SHA-256 checked | PASS |
| Lossless compression checked against 24-B weight limit | FAIL — encoded image is 50 B |
| M8 RTL receipt reproduced from package receipts | PASS — 0-cycle error |
| M8 8,244-cycle aggregate-model residual assigned to a measured host boundary | NOT PROVEN — preserved as unallocated |
| E / 2-KiB vs E / 8-KiB tested at seq=10/64/256 | MODEL PASS — 8-KiB eliminates modeled spill |
| 35-row Baseline/A–D/E matrix authored | PASS; exact-head CI pending |
| Full unit test suite and artifact generation | PASS — Run #45 / `46585136793`, check `142429121578`; all 31 M10 tests passed and artifact `15456472117` was hash-verified |
| Physical RTL/P&R/ASIC advantage | NOT CLAIMED |

**M10.5 decision:** Candidate E-8KiB is the lead M11 RTL hypothesis. The actual-weight compression gate is a documented failure, and the causal attribution of the M8 model residual remains open. Neither issue is hidden by the architecture selection.

**Evidence boundary:** This report combines a recovered RTL-simulation receipt, a deterministic byte-exact fixture export, and an architectural Python model. Final exact-head CI Run #45 / `46585136793` passed on `fe417112f209dd58d22f5d784d96dd4c186ecf90`; all 31 M10 tests passed. The 35-row benchmark artifact `15456472117` was uploaded and downloaded; ZIP SHA-256 `239e59b18d232f8f401560d3586352574f01af4df3236ed3e0c028c683b7dcf6`. The artifact confirms M8 seq=10 reported baseline 35,510, equation output 27,266, receipt error 0. It contains no new RTL simulation, FPGA P&R, physical memory measurement, ASIC result, silicon result, power, energy or thermal measurement.

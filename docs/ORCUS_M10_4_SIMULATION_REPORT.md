# ORCUS M10.4 — Executable Architecture Simulation & Falsification

**Execution:** EGS-0052 / GitHub Issue #60  
**Branch:** `research/orcus-m10-architecture-discovery`  
**Simulator:** `orcus/m10_architecture_sim.py`  
**Tests:** `tests/test_m10_architecture_sim.py` plus all M10.2 tests  
**Comparison:** Baseline + Candidates A/B/C/D/E; 30 deterministic rows  
**Status:** Architectural-model simulation only. No candidate RTL, FPGA P&R, ASIC, board, or silicon result.

## 1. Executive result

Candidate E (Unified Autonomous Ring + Local KV-Cache Fabric) is the best *modeled* architecture across all five workloads in this comparison: it has the lowest modeled cycle count and highest modeled dense arithmetic intensity in M5.3, M6, and M8 at sequence lengths 10, 64, and 256. It combines A's direct inter-layer ring, B's local KV/vector unit, and C's autonomous sequencer/broadcast interface.

That result is not yet a 10× architectural moat. It is a software-model hypothesis with important unresolved gates:

- **M5.3 cold-start weight gate still fails.** The real 48-B weight image was not supplied to the codec. With weights preloaded for steady-state, Candidate E transfers 4 B of new input; cold-start is 52 B (48 B weights + 4 B input), above the 28-B limit. The RLE codec is proven lossless on synthetic inputs only; the actual M5.3 weights must compress to ≤24 B before the cold-start gate can pass.
- **M8 sequence 10 fits locally:** 160 B KV append image is resident; modeled host KV append/read traffic is zero.
- **M8 sequence 64 and 256 spill:** with a 2,048-B shared local SRAM pool, only 960 B remains for KV after 576 B weights and 512 B activation buffer. Sequence 64 spills 64 B of the 1,024-B KV image, producing 2,144 B of explicit spill/refill traffic. Sequence 256 spills 3,136 B of the 4,096-B image, producing 406,112 B of explicit spill/refill traffic. Both exceed the 260-B low-traffic gate.
- **M8 model/receipt discrepancy:** the M10.2 equations produce 27,266 cycles for seq=10, while the prior RTL simulation receipt is 35,510 cycles. The simulator exactly reproduces the M10.2 equation output when features are disabled; it does not explain the 8,244-cycle (23.2%) gap to the prior RTL receipt. Candidate cycle reductions below are against the M10.2 equation control, not against a candidate RTL implementation.

**Decision:** advance Candidate E as the lead architecture hypothesis, but do not declare a win or moat. M10.5 should first close the real-weight compression test, validate the M8 cycle-model discrepancy, and run RTL-level ring/DMA/KV stress tests. For long-context operation, budget at least 6,208 B of local SRAM for the modeled E working set at seq=256 (4 DP16KD-equivalent 2,048-B blocks), versus the current 3,072-B resident allocation (2 block-equivalents); the 3,136-B difference is the current KV residency shortfall.

## 2. Executable model and comparison contract

The simulator imports the validated M10.2 workload and byte-accounting equations. It models:

- signed-INT4 A/B payloads and final-result FIFO data plus metadata;
- intermediate activation forwarding and final-output-only egress for ring candidates;
- M10.3 host-write budgets (A/B/D: M6 41, M8 480; C/E: M6 37, M8 320);
- explicit DMA setup and arbitration (8 + 2 cycles per stream descriptor) for sequencer candidates C/E;
- M10.2 host-control costs retained for A/B/D rather than charging them fictitious DMA descriptors;
- 4-B/cycle DMA payload transfer, one adjacent ring hop by default, and local vector work;
- 2,048-B shared SRAM pool, 576-B M8 weight residency, 512-B activation buffer, bounded KV residency, and explicit spill/refill bytes/cycles;
- lossless zero-run/literal-run encoding on caller-supplied bytes; compression is never assumed.

The fixed matrix uses 16 tiles for M5.3 and 4 tiles for M6/M8 to match their M10.2 accounting receipts. Candidate matrix rows model a **steady-state** invocation with weights already resident; the cold-start weight image is reported separately. Baseline rows use the existing host-managed weight/KV behavior.

The candidate resource figures are structural estimates, not mapped FPGA resources: one DP16KD-equivalent block is rounded as 2,048 B; LUT figures are architecture overhead proxies. They do not include placement, port conflicts, routing, timing closure, clock-tree effects, power, or thermal behavior.

## 3. Cycle comparison

Modeled cycles; candidate percentage reduction is relative to the M10.2 equation control for that workload. These are not RTL timing measurements.

| Workload | Baseline | A | B | C | D | E |
|---|---:|---:|---:|---:|---:|---:|
| M5.3 8→8→4 | 592 | 566 | 580 | 94 | 724 | **80** |
| M6 10→5→3 | 874 | 842 | 861 | 198 | 1,287 | **181** |
| M8 seq=10 | 27,266 | 25,187 | 26,962 | 9,744 | 51,054 | **8,429** |
| M8 seq=64 | 178,326 | 159,408 | 170,782 | 62,692 | 324,972 | **54,262** |
| M8 seq=256 | 951,586 | 877,420 | 922,922 | 350,000 | 1,539,676 | **316,274** |

| Workload | A reduction | B reduction | C reduction | D reduction | E reduction |
|---|---:|---:|---:|---:|---:|
| M5.3 | 4.4% | 2.0% | 84.1% | -22.3% | **86.5%** |
| M6 | 3.7% | 1.5% | 77.3% | -47.3% | **79.3%** |
| M8 seq=10 | 7.6% | 1.1% | 64.3% | -87.2% | **69.1%** |
| M8 seq=64 | 10.6% | 4.2% | 64.8% | -82.2% | **69.6%** |
| M8 seq=256 | 7.8% | 3.0% | 63.2% | -61.8% | **66.8%** |

Candidate D's four-cycle bit-serial compute penalty loses against the baseline in every workload. Candidates A/B improve data locality but do not remove enough host-control work to approach C/E. C is a strong sequencer/broadcast-only control, but E's ring and vector/KV integration improves the modeled M8 result further.

## 4. Arithmetic-intensity comparison

Dense arithmetic intensity uses (2\times MAC) operations divided by all modeled external bytes, including final output drain and KV spill/refill. Host softmax/RMSNorm operation counts are not added because their exact integer operation schedule is not yet defined.

| Workload | Baseline | A | B | C | D | E |
|---|---:|---:|---:|---:|---:|---:|
| M5.3 | 1.263 | 5.333 | 1.846 | 1.846 | 1.846 | **5.333** |
| M6 | 1.182 | 3.250 | 1.548 | 1.806 | 1.548 | **4.063** |
| M8 seq=10 | 1.490 | 9.737 | 1.779 | 2.229 | 1.779 | **16.818** |
| M8 seq=64 | 1.075 | 7.978 | 1.710 | 2.143 | 1.710 | **12.898** |
| M8 seq=256 | 0.509 | 0.851 | 0.612 | 0.660 | 0.612 | **0.888** |

Candidate E leads the modeled matrix. Its highest absolute arithmetic intensity occurs at M8 seq=10 (16.818 ops/B). At seq=256, all architectures suffer the large causal KV spill/read penalty; E still leads at 0.888 ops/B, but this is not a high-efficiency long-context result.

## 5. Host-write gates

| Workload | M10.2 baseline | A | B | C | D | E | Gate |
|---|---:|---:|---:|---:|---:|---:|---|
| M6 10→5→3 | 161 | 41 | 41 | 37 | 41 | 37 | ≤80 |
| M8 seq=10 | 4,990 | 480 | 480 | 320 | 480 | 320 | ≤2,495 |

All five candidates pass the modeled M6 and M8 host-write thresholds. A/B/D use the A/B/D transaction contract; C/E use the broadcast contract. The host-write counts are M10.3 interface estimates, not observed RTL bus transactions. The simulator separately counts payload bytes, final FIFO egress, DMA descriptor setup, and KV spill/refill.

## 6. M5.3 weight-compression falsification

The M5.3 A-weight image is 48 B. The M10.2 host-to-array gate is 28 B, and the first-layer B input is 4 B. Therefore cold-start requires:

[
B_{A,encoded} + 4 \le 28
\quad\Rightarrow\quad
B_{A,encoded} \le 24\text{ B}
]

- Uncompressed cold-start: 48 + 4 = **52 B**, fails.
- Steady-state with weights already resident: 0 + 4 = **4 B**, passes the per-inference input gate.
- The lossless zero-run/literal-run codec round-trips both a synthetic sparse 48-B payload and an incompressible 48-B payload. The sparse test compresses; the incompressible test expands. Neither payload is the actual M5.3 A-weight tensor.
- No 2:1 lossless compression result is claimed for the real weight image. Until the actual bytes are supplied and hashed, the cold-start M5.3 ≤28-B gate remains **unproven / failed**.

M5.3 cycle and communication-share gates:
- A: 566 cycles, 91.5% communication — fails both.
- B: 580 cycles, 91.7% communication — fails both.
- C: 94 cycles, 48.9% communication — passes both, but cold-start weight payload fails.
- D: 724 cycles, 73.5% communication — fails both.
- E: 80 cycles, 40.0% communication — passes both, but cold-start weight payload fails.

## 7. KV-cache capacity and spill/refill

The modeled packed KV append image is 16 B/token. The 2,048-B shared local SRAM pool reserves 576 B for weights and 512 B for activation buffers, leaving 960 B for KV.

| M8 sequence | KV append image | KV resident | KV spill | Modeled host spill/refill | ≤260-B traffic gate |
|---|---:|---:|---:|---:|---|
| 10 | 160 B | 160 B | 0 B | 0 B | **Pass** |
| 64 | 1,024 B | 960 B | 64 B | 2,144 B | **Fail** |
| 256 | 4,096 B | 960 B | 3,136 B | 406,112 B | **Fail** |

The spill/refill figure includes the append spill and the proportional causal-prefix reads of spilled data; it is not just the one-time spilled append image. It is counted in external bytes and cycles. At seq=256, Candidate E needs 3,136 B more SRAM to keep the complete KV image resident. The estimated complete E working set is 6,208 B: 576 B weights + 512 B activation buffers + 512 B ring buffer + 512 B vector buffers + 4,096 B KV. That is four 2,048-B DP16KD-equivalent capacity blocks by simple rounding. Actual banking, port count, and usable DP16KD capacity require RTL synthesis and P&R.

## 8. Candidate-by-candidate falsification

| Candidate | Passes | Fails / unresolved |
|---|---|---|
| A — ring | M6/M8 host-write limits; M8 seq=10 KV; improved AI | M5.3 cycle and communication gates; M5.3 cold-start weight gate; M8 seq=64/256 KV traffic gate |
| B — local KV + vector | M6/M8 host-write limits; M8 seq=10 KV | M5.3 cycle and communication gates; M5.3 cold-start weight gate; M8 seq=64/256 KV traffic gate; no ring so high M8 egress |
| C — broadcast + sequencer | M5.3 cycle and communication gates; M6/M8 host-write limits; M8 seq=10 KV | M5.3 cold-start weight gate; M8 seq=64/256 KV traffic gate; intermediate layer outputs still egress because Candidate C has no A ring |
| D — bit-serial | M6/M8 host-write limits; bounded resource proxy | M5.3 cycle/communication gates; slower than baseline in every tested workload; M5.3 cold-start weight gate; M8 seq=64/256 KV traffic gate |
| E — unified fabric | M5.3 cycle/communication gates; M6/M8 host-write limits; M8 seq=10 KV; highest modeled AI and lowest modeled cycles in all matrix rows | M5.3 cold-start weight gate; M8 seq=64/256 ≤260-B KV traffic gate; no RTL correctness, DMA, ring-stall, vector arithmetic, or PPA proof |

## 9. Resource estimates

| Candidate | Added SRAM structure | LUT overhead proxy |
|---|---|---:|
| A | 512-B ring buffer + bounded local KV | 1,200 |
| B | 512-B vector working buffers + bounded local KV | 1,800 |
| C | 512-B activation/control buffers + bounded local KV | 1,400 |
| D | bounded local KV; bit-serial staging | 250 |
| E | 512-B ring + 512-B vector buffers + bounded local KV | 4,400 |

The simulator's resource output includes resident weight/activation/KV bytes and computes DP16KD-equivalent capacity. These figures are capacity estimates and LUT-overhead proxies only. They are not Yosys counts, mapped BRAM counts, routed resources, or physical ASIC estimates.

## 10. Validation, evidence and next gates

- Exact M10.2 baseline-equivalence tests compare disabled-feature simulator outputs against the M10.2 equation model.
- Receipt checks preserve M5.3's 592-cycle / 390-48-154 phase receipt and M6/M8 host-write receipts (161 / 4,990).
- Deterministic tests cover byte conservation, lossless codec round-trip, incompressible expansion, explicit DMA setup sensitivity, ring forwarding, KV residency/spill, host-write thresholds, full-residency SRAM floor, and D's bit-serial cycle penalty.
- The CI workflow emits the full 30-row JSON matrix, runs `compileall`, all `test_m10*.py` tests, and `git diff --check`.

**Required M10.5 work:**
1. Export the actual M5.3 A-weight bytes from the validated compiler fixture; hash them; run the codec on that exact tensor; reject if encoded size exceeds 24 B or if unpacked INT4 values differ.
2. Reconcile the M8 seq=10 27,266-cycle equation output against the 35,510-cycle RTL receipt before treating any model cycle reduction as predictive.
3. Add explicit layer-ring ready/valid stall and arbitration models; add cache-bank port conflicts and simultaneous KV append/read tests.
4. Increase Candidate E's KV SRAM allocation and rerun seq=64/256, or accept and optimize spill/refill. No zero-host-roundtrip claim is allowed while spills remain.
5. Implement the lead E architecture in RTL only after its software-model assumptions are frozen; then run bit-exact M5.3/M6/M8 simulation, Yosys resource mapping, and ECP5 P&R. Keep those results separate from ASIC/silicon claims.

**Evidence boundary:** This is a deterministic executable Python architecture model calibrated to M10.2 equations and selected receipts. It does not prove architectural novelty, actual bandwidth, physical area, frequency, power, energy, thermal performance, ASIC feasibility, or a 10× hardware advantage.

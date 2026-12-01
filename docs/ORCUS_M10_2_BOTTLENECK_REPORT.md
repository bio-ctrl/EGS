# ORCUS M10.2 — Mathematical & Byte-Level Communication Bottleneck Model

**Execution:** EGS-0052 / Issue #60  
**Branch:** \`research/orcus-m10-architecture-discovery\`  
**Status:** Executable analytical model and deterministic tests passed on exact PR #61 head `f38080d5ea5f65bbfddb258f6ab7166beb69dfa2` (dedicated workflow Run #1 / `46577496827`; all steps SUCCESS). M10.2 validated.  
**M10.1:** CI-validated at source head \`ba1655496b7f7fd93906bd78e21a2a2d331a7e3c\`. All six PR-triggered workflow runs completed successfully on that exact SHA. PR #61 remains Draft and unmerged.

## 1. Executive result

The existing ORCUS system has three distinct communication problems:

1. **Host-mediated layer handoff.** RTL returns raw accumulators to the host. Host software checks/collects results, performs integer requantization and saturation, and writes the next layer's activations into B-scratchpad. The current RTL runtime does not directly forward an activation from one tile/layer to the next.
2. **Repeated activation broadcast across output groups.** The M6 command schedule broadcasts a B-scratchpad activation K-row set for each output group. This is visible in the deterministic transaction model: M6's two-sample 10→5→3 workload has 13 A words and 10 B words, not merely one copy of each input vector per layer.
3. **Host-resident Transformer KV cache.** M8 appends and reads K/V cache data in host-managed reference storage. It is not an on-chip SRAM cache, so cache reuse still involves host-side storage and orchestration.

These are architecture/control-path observations from the documented RTL/compiler/runtime and simulation receipts. The exact packed payload counts below are reconstructed from the documented tensor dimensions and eight-INT4-per-32-bit-word layout. The old RTL receipts did not expose byte counters. Consequently, byte counts are deterministic format-derived accounting, not retroactively measured bus traces.

## 2. Reproduction

Run:

\`\`\`bash
python -m unittest discover -s tests -p 'test_m10_bottleneck_model.py' -v
python -m orcus.m10_bottleneck_model
\`\`\`

The model is dependency-free Python. The test suite directly checks the M5.3 phase-cycle receipt, M6 transaction receipt, M8 cycle/transaction receipt, byte counts, bus-width/latency sensitivity, tile scaling, and optional hypothetical inter-tile forwarding.

Primary implementation: \`orcus/m10_bottleneck_model.py\`  
Tests: \`tests/test_m10_bottleneck_model.py\`

## 3. Accounting contract and equations

### 3.1 Packed INT4 payload

The existing ORCUS scratchpad format packs eight signed INT4 values into one 32-bit word:

\[
W(I)=\left\lceil I/8\right\rceil,\qquad B_{\mathrm{packed}}(I)=4W(I)\ \text{bytes}
\]

Unused lanes in the final word are padding. Logical tensor bytes are \(\lceil N_{\mathrm{INT4}}/2\rceil\); transferred scratchpad payload bytes are based on whole 32-bit words.

For a dense stage \(l\), input width \(I_l\), output width \(O_l\), sample count \(N_l\), and tile count \(T\):

\[
A_{\mathrm{words}}=\sum_l O_l W(I_l)
\]

\[
B_{\mathrm{words}}=\sum_l N_l\left\lceil O_l/T\right\rceil W(I_l)
\]

The B expression reflects the compiler schedule: each sample's activation K-row set is broadcast once for each output group. This output-group replication is essential to matching the observed M8 write count. A words are loaded once for each output row in the compiled package and retained across samples where the schedule allows.

\[
R=\sum_l N_lO_l,\qquad MAC=\sum_l N_lI_lO_l
\]

\[
Ops=2MAC
\]

The model uses the two-operations-per-MAC convention. It does not count host softmax/RMSNorm integer operations as RTL MACs.

### 3.2 Host register transactions

The existing M6 RTL runtime performs five AXI-style register writes per operand-word commit (tile mask, memory select, memory address, data, commit), five writes per dispatch, and one write per result pop:

\[
W_{\mathrm{host}}=5(A_{\mathrm{words}}+B_{\mathrm{words}})
+5D+R
\]

where \(D\) is the number of dispatches:

\[
D=\sum_l N_l\left\lceil O_l/T\right\rceil
\]

Each returned result is read as a 32-bit data word and a 32-bit metadata word. Therefore:

\[
B_{\mathrm{FIFO\rightarrow host}}=8R
\]

This includes 4 bytes of result data plus 4 bytes of result metadata per pop. It excludes AXI handshake wires and physical bus encoding. The 4-byte result data word is a 32-bit register read carrying a signed 20-bit accumulator.

Host requantization is reported as a **subset** of these flows, not added a second time:
- raw accumulator read: \(4R\) bytes;
- intermediate activation repack: four bytes per packed B word for intermediate layer outputs.

The activation repack bytes are included in host-to-B; raw result bytes are included in FIFO-to-host. For M8, Q/K/V projection inputs are marked as external inputs; score, context and FFN stage inputs are counted as host-mediated intermediate repacks. Do not sum the subtotal again when calculating total traffic.

### 3.3 Arithmetic intensity

For each explicit boundary:

\[
AI_{\mathrm{host\rightarrow array}}=
\frac{Ops}{B_{A}+B_{B}}
\]

\[
AI_{\mathrm{host\rightarrow array+drain}}=
\frac{Ops}{B_A+B_B+B_{\mathrm{FIFO\rightarrow host}}}
\]

These are workload/accounting-boundary ratios, not achieved bandwidth or performance. M8's dense MAC count excludes host-side softmax, residual, RMSNorm, and cache-management integer work. SRAM-to-compute intensity is not inferred because the prior receipts do not provide internal scratchpad read counters.

### 3.4 Scratchpad occupancy

Each A and B scratchpad has 512 rows. The conservative per-tile row bounds are:

\[
Rows_A=\max_l\left(\left\lceil O_l/T\right\rceil W(I_l)\right)
\]

\[
Rows_B=\max_l W(I_l)
\]

Occupancy is each bound divided by 512. It is a compiler-layout capacity estimate, not a measured bank-utilization figure.

### 3.5 Host bus cycle model

The parameterized bus service estimate is:

\[
C_{\mathrm{phase}}=C_{\mathrm{fixed}}+
\left\lceil B_{\mathrm{payload}}/W_{\mathrm{bus}}\right\rceil+
N_{\mathrm{transactions}}L_{\mathrm{bus}}
\]

where bus width is bytes/cycle and transaction latency is cycles/transaction.

For M5.3 only, fixed phase terms are fitted to reproduce the historical 16-tile receipt:
- load: 56 packed payload bytes, 70 operand-register writes, 4-byte bus, 3-cycle transaction latency, 166 fitted residual cycles → 390 cycles;
- drain: 96 data+metadata bytes, 36 read/pop transactions, 4-byte bus, 3-cycle latency, 22 fitted residual cycles → 154 cycles.

The 166- and 22-cycle residual terms are calibration residuals. They are **not** measured pure controller latency and must not be attributed to one physical cause. The fitted terms expose how much of the receipt is not explained by payload beats and transaction count under this simplified model.

Compute scaling is interpolated between the M5.3 one-tile and 16-tile compute-only endpoints: 228 and 48 cycles (4.75× ratio). A power-law interpolation is used for tile sweeps. It is an analytical fit, not a new RTL result. Values above 16 tiles are extrapolations.

The Roofline-style overlap test is:

\[
C_{\mathrm{comm}}=C_{\mathrm{load}}+C_{\mathrm{drain}}+
C_{\mathrm{KV}}+C_{\mathrm{intertile}}
\]

Communication dominates when \(C_{\mathrm{comm}}\ge C_{\mathrm{compute}}\). If communication and compute could overlap ideally, the modeled compute-starvation window is \(\max(0,C_{\mathrm{comm}}-C_{\mathrm{compute}})\). This is a bottleneck indicator, not a claim that the current sequential RTL runtime actually overlaps these phases.

## 4. Workload results

### 4.1 M5.3 — signed-INT4 8→8→4 MLP, 16-tile cycle receipt

| Quantity | Model/accounting result |
|---|---:|
| MACs / operations | 96 / 192 |
| A-scratchpad words / bytes | 12 / 48 B |
| B-scratchpad words / bytes | 2 / 8 B |
| Result values | 12 |
| FIFO data + metadata drain | 48 B + 48 B = 96 B |
| Host-to-array arithmetic intensity | 3.43 ops/B |
| Host-to-array + FIFO drain intensity | 1.26 ops/B |
| Receipt load / compute / drain | 390 / 48 / 154 cycles |
| Receipt total | 592 cycles |
| Load + drain share | 544/592 = 91.89% |

The 91.89% result is the cycle share of load **plus** result drain, not pure host-to-scratchpad write time. The byte counts are reconstructed from the INT4/32-bit packing contract; the receipt did not record byte counters.

At 16 tiles, communication is 544 modeled/receipt cycles versus 48 compute cycles. Even at the one-tile compute endpoint (228 cycles), the fixed M5.3 communication receipt remains larger. The current M5.3 workload is therefore communication-dominated throughout the 1–16 tile sweep in this calibrated model. Wider/faster host buses reduce the payload/transaction terms but cannot remove the fitted 188-cycle combined residual without a changed control/dataflow schedule.

### 4.2 M6 — two-sample 10→5→3 MLP

| Quantity | Model/accounting result |
|---|---:|
| A words / payload | 13 / 52 B |
| B words / payload | 10 / 40 B |
| Dispatches | 6 |
| Result values / FIFO data+metadata | 16 / 128 B |
| Operand writes | 115 |
| Dispatch writes | 30 |
| Result-pop writes | 16 |
| Total host writes | **161** |
| Host-to-array operations/bytes | 260 ops / 92 B |
| Host-to-array arithmetic intensity | 2.83 ops/B |
| Host-to-array + FIFO drain intensity | 1.18 ops/B |

The 161-write result matches the existing M6 runtime/compiler regression receipt exactly. The test fixture contains two samples and the 10→5→3 model. The prior M6 test asserts a positive simulated cycle count but does not pin one immutable cycle total; this report does not invent one. The model emits a bus-cycle estimate separately from the receipt.

### 4.3 M8 — d_model=10, sequence=10, two heads, FFN=12

The dense packages are Q/K/V projections, two per-head score packages, two per-head context packages, and the two FFN projections.

| Quantity | Model/accounting result |
|---|---:|
| A words / packed bytes | 144 / 576 B |
| B words / packed bytes | 440 / 1,760 B |
| Dense result values | 820 |
| FIFO data + metadata drain | 3,280 B + 3,280 B = 6,560 B |
| MACs / operations | 7,400 / 14,800 |
| Host-to-array arithmetic intensity | 6.34 ops/B |
| Host-to-array + FIFO drain intensity | 1.66 ops/B |
| Existing RTL receipt cycles | 35,510 |
| Existing host-write receipt | 4,990 transactions |
| Dense-package transaction formula | 4,990 transactions |
| Unattributed receipt residual | 0 transactions |

Including output-group replication in B-scratchpad broadcasts makes the dense-package transaction equation reconcile the 4,990-write receipt exactly: 720 A-word writes + 2,200 B-word writes + 1,250 dispatch writes + 820 result-pop writes = 4,990. No residual remains in this accounting model. This is a strong internal consistency check against the receipt, not an independent physical byte-counter measurement.

**Host-managed KV cache:**

| KV quantity | Elements | Logical INT4 bytes | Packed 32-bit transfer bytes |
|---|---:|---:|---:|
| K/V append, once per token | 200 | 100 B | 160 B |
| Causal-prefix K/V reads | 1,100 | 550 B | 880 B |

The 1,100 read elements and 200 append elements match the M8 golden trace. Packed transfer bytes include the unused lanes in the final eight-INT4 word. These bytes describe the documented host-managed cache layout, not measured DRAM traffic or an on-chip cache implementation.

## 5. Roofline inflection and architectural root causes

### Root cause A — host-mediated layer handoff

The M6 runtime reads raw result and metadata registers, pops the result FIFO, requantizes the raw accumulators in host software, then broadcasts the next layer's B-scratchpad activations. This imposes a round trip at layer boundaries. The model explicitly identifies raw result bytes and intermediate activation repack bytes so candidate architectures can remove or overlap the correct boundary rather than merely increasing MAC count.

### Root cause B — no inter-tile activation forwarding

The existing design has no direct tile-to-tile activation-forwarding path. The current model therefore assigns zero bytes to an implemented inter-tile forwarding link and keeps the intermediate activation handoff in the host-to-B flow. The optional \`intertile_forwarding=True\` switch is explicitly hypothetical: it moves those intermediate activation bytes to a parameterized inter-tile link and reduces host-to-B bytes. It is not a claim that such RTL exists.

### Root cause C — host-resident KV cache

M8's K/V cache is held in host-managed reference storage. M8 reuses cached projections and matches full-prefix recomputation for the tested sequence, but the cache itself is not on-chip SRAM. The model accounts separately for packed append and causal-prefix read traffic. A future local-cache design must budget SRAM capacity, banking, ports, retention, and refill paths rather than treating cache hits as free.

### Roofline interpretation

For the M5.3 16-tile receipt, load+drain is 544 cycles and compute is 48 cycles. Communication is already dominant at one tile under the calibrated compute endpoint and becomes more dominant as tile count rises. In the fitted phase model, the 188-cycle residual component means bus-width increases alone cannot reach the 48-cycle compute window. The inflection requires structural reduction/overlap of serialized phase overhead, fewer host-mediated transactions, local activation forwarding, or a different dataflow—not simply adding more tiles.

This is a workload-specific finding. It does not establish that all ORCUS or commercial accelerator workloads are communication-bound.

## 6. M10.3 candidate acceptance thresholds

A candidate must use identical workload shapes, signed-INT4 semantics, output correctness, tensor accounting boundaries, and declared memory capacity. It must be compared against the relevant baseline, not a deliberately weakened schedule.

| Gate | Required M10.3 target |
|---|---|
| M5.3 end-to-end cycle count | At least 2.0× improvement over 592 cycles (≤296 cycles), or a documented Pareto trade-off with a stronger independently measured benefit |
| M5.3 communication share | ≤50% of total modeled/measured cycles, with load, compute, drain, and overlap separately reported |
| M5.3 host payload | At least 50% fewer host↔array payload bytes than the reconstructed 56-B A+B baseline, without dropping required results |
| M6 host writes | At least 50% fewer than 161 writes on the exact two-sample 10→5→3 regression |
| M8 host writes | At least 50% fewer than 4,990 receipt writes, with per-stage A/B/dispatch/pop accounting reconciled to the baseline |
| M8 KV-cache traffic | At least 75% fewer host-managed packed cache bytes than the 1,040-B append+read reference, or demonstrate a capacity-correct local cache with measured refill traffic |
| Correctness | Zero raw accumulator, quantized activation, output, attention probability, or cache-context mismatches against existing golden references |
| Scratchpad/local-memory capacity | Every tensor, bank, double buffer, metadata structure, and in-flight partial sum must fit the stated physical capacity; no implicit unbounded storage |
| Reproducibility | Deterministic tests, raw outputs, exact source SHA, tool versions, configuration, and SHA-256 manifest |

The 2× M5.3 cycle target and percentage reductions are research gates, not predictions. A candidate that misses them may still be worth pursuing only if it demonstrates a clearly quantified Pareto advantage (for example, much lower modeled energy at a justified physical implementation point) and does not hide a latency or capacity regression.

## 7. Limitations and next work

- No prior M5.3/M6/M8 receipt contains complete per-boundary byte counters. This model reconstructs exact packed payload from the published package layout and preserves receipt counters separately.
- M8's dense-package write equation reconciles the 4,990-write receipt exactly after counting per-output-group B broadcasts. Future instrumentation should still confirm the model's per-stage breakdown against raw runtime logs.
- M5.3 fixed phase terms and compute scaling are calibrated/interpolated from existing simulation endpoints; they are not a substitute for a new cycle-accurate RTL run with explicit counters.
- Inter-tile forwarding is a hypothetical candidate mode only.
- No energy-per-access, physical bandwidth, power, thermal, ASIC PPA, board programming, or silicon metric is produced.
- The next strongest experiment is instrumentation of exact A/B commit words, host register writes, result FIFO reads/pops, layer-boundary requantization, and cycle windows in the M5.3/M6/M8 RTL runtime receipts, followed by batch/tile/bus sensitivity sweeps.

**M10.2 decision:** the current ORCUS implementation has a measurable, workload-specific host/control/dataflow communication bottleneck. The evidence supports testing local activation forwarding and host-round-trip reduction as M10.3 hypotheses. It does not yet support a new chip architecture claim or a performance/energy advantage over NVIDIA, Google, AWS, or Cerebras.

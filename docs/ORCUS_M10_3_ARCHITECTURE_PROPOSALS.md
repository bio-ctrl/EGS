# ORCUS M10.3 — Four Original Architecture Proposals

**Execution:** EGS-0052 / Issue #60  
**Branch:** `research/orcus-m10-architecture-discovery`  
**Status:** Four falsifiable architecture hypotheses; no candidate RTL or PPA claim yet.  
**M10.2 gate:** Validated on exact PR #61 head `f38080d5ea5f65bbfddb258f6ab7166beb69dfa2`; dedicated workflow Run #1 / `46577496827` completed SUCCESS, including every M10 unit test and `compileall`. The proposal report is rerun through the same workflow on each relevant branch update.  
**Decision:** Research candidates only. M10.4 must implement and compare the candidates against the same workload and evidence boundary before selecting one.

## 1. Design objective and non-negotiable comparison rules

M10.2 established the following acceptance gates:

| Gate | Baseline | Candidate acceptance target |
|---|---:|---:|
| M5.3 16-tile 8→8→4 total cycles | 592 cycles | ≤296 cycles |
| M5.3 communication share | 91.89% load + drain in the receipt | ≤50% of candidate total cycles |
| M5.3 host-to-array payload | 56 B A+B | ≤28 B |
| M6 two-sample 10→5→3 host writes | 161 | ≤80 |
| M8 d_model=10 / seq=10 host writes | 4,990 | ≤2,495 |
| M8 host-managed KV append + read traffic | 1,040 packed B | ≤260 packed B, or a capacity-correct local cache with measured refill traffic |
| Correctness | Existing Python/RTL golden references | Zero mismatch |

Every candidate is evaluated with the same signed-INT4 semantics, tensor shapes, output contract, tile count, and declared memory capacity. A proposal cannot improve its score by omitting final results, reducing numerical precision, dropping metadata without an explicit interface change, or moving traffic outside the accounting boundary.

### 1.1 Shared execution envelope

The four proposals are alternatives for the compute/dataflow core, but all must include the minimum system capabilities needed to attack the measured bottlenecks:

1. **Autonomous command sequencing:** host submits compact tensor/layer descriptors; the local sequencer performs operand setup, dispatch, layer completion, and result scheduling.
2. **Burst-capable transfer path:** payload is transferred by a DMA/burst interface, not one AXI4-Lite register transaction per 32-bit operand word. Payload bytes and payload beats remain counted separately from descriptor/MMIO writes.
3. **Local layer handoff:** intermediate quantized activations are requantized and forwarded on-chip; only final model outputs return to the host.
4. **Local KV storage:** the M8 reference sequence's K/V append and causal-prefix reads are served from bounded on-chip SRAM, with explicit overflow/refill behavior.
5. **Lossless weight-image compression test:** the M5.3 56-byte host-input gate requires the 48-byte A image to compress to at most 24 bytes while preserving every signed-INT4 weight. This 2:1 ratio is a *required hypothesis*, not an observed property of the existing weights. If the actual weight images do not compress losslessly to this bound, the M5.3 50% payload gate fails. No candidate receives credit for assumed compressibility.

The shared shell is intentional: a fast MAC array cannot fix host transaction overhead or host-resident KV traffic by itself. The candidates differ in how they implement local forwarding, cache/vector work, array distribution, and arithmetic.

## 2. Common equations and projected target case

All numerical projections in this section are analytical target cases, not measured or synthesized results.

### 2.1 M5.3 cycle target

For the existing 16-tile M5.3 workload, the M10.2 compute endpoint is 48 cycles. Under the shared-shell target:

- compressed A image: \(B_A'=24\) B (requires verified 2:1 lossless compression of the existing 48-B A image);
- external first-layer B input: \(B_{B,\mathrm{ext}}=4\) B;
- final four results, data plus metadata: \(B_{\mathrm{out}}=8\times4=32\) B;
- bus width: \(W=4\) B/cycle;
- descriptor latency: \(L=3\) cycles per DMA stream;
- two input streams (A and B), one final output stream;
- local ring forwarding: \(C_{\mathrm{ring}}\le3\) cycles for the mapped adjacent-tile route;
- lossless weight decode: \(C_{\mathrm{decode}}\le2\) cycles.

\[
C_{\mathrm{in}}=
\left\lceil\frac{24+4}{4}\right\rceil+2(3)=13
\]

\[
C_{\mathrm{out}}=
\left\lceil\frac{32}{4}\right\rceil+3=11
\]

For a non-bit-serial candidate:

\[
C_{\mathrm{candidate}}=
C_{\mathrm{in}}+C_{\mathrm{ring}}+C_{\mathrm{compute}}+
C_{\mathrm{out}}+C_{\mathrm{decode}}
=13+3+48+11+2=77
\]

\[
C_{\mathrm{comm}}=13+3+11+2=29,\qquad
S_{\mathrm{comm}}=\frac{29}{77}=37.7\%
\]

The projected 77 cycles is 7.69× below the 592-cycle receipt and below the 296-cycle gate. It depends on eliminating the old fitted host polling/controller residuals through autonomous execution; M10.2's 166-cycle load and 22-cycle drain residuals are not silently carried forward as unavoidable physics. M10.4 must replace this target assumption with a deterministic cycle model and then RTL measurements.

For Candidate D, a conservative four-cycle bit-serial compute schedule gives:

\[
C_{\mathrm{compute,D}}=4(48)=192
\]

\[
C_{\mathrm{total,D}}=13+3+192+11+2=221,\qquad
S_{\mathrm{comm,D}}=29/221=13.1\%
\]

This still fits the ≤296-cycle target in the idealized shared-shell case, but has much less timing margin.

### 2.2 Host-write accounting

M10.2's current count includes five register writes per operand-word commit, five per dispatch, and one result-pop write per returned result:

\[
W_{\mathrm{M10.2}}=5(A+B)+5D+R
\]

The candidate interface replaces per-word MMIO commits with burst payload transfers. To avoid hiding traffic, candidate host writes count:
- one 32-bit payload beat per transferred packed word;
- three descriptor writes for each A/B DMA stream per layer;
- two global start/completion doorbell writes;
- one final result-pop transaction per final output value.

Thus:

\[
W_{\mathrm{candidate}}=
A_{\mathrm{words}}+B_{\mathrm{external,words}}+6S+2+R_{\mathrm{final}}
\]

where \(S\) is the number of dense stages. DMA payload bytes and burst counts are reported separately; no payload is treated as free.

For M6, the first layer's activation is external (8 B words); the second layer's two B words are local forwarded activations. \(A=13\), \(B_{\mathrm{external}}=8\), \(S=2\), and \(R_{\mathrm{final}}=6\):

\[
W_{\mathrm{M6,candidate}}=13+8+12+2+6=41
\]

\[
1-41/161=74.5\%\ \text{fewer host writes}
\]

Candidate C's broadcast mesh further reduces the first-layer external B words from 8 to 4:

\[
W_{\mathrm{M6,C}}=13+4+12+2+6=37
\]

\[
1-37/161=77.0\%\ \text{fewer host writes}
\]

For M8, the dense-stage count is \(S=9\), \(A=144\), final outputs \(R_{\mathrm{final}}=100\). Candidates A/B/D preserve separate Q/K/V external projection feeds, \(B_{\mathrm{external}}=180\):

\[
W_{\mathrm{M8,A/B/D}}=144+180+54+2+100=480
\]

\[
1-480/4990=90.4\%\ \text{fewer host writes}
\]

Candidate C broadcasts the same input vector to Q/K/V projection engines once per sample, so \(B_{\mathrm{external}}=20\):

\[
W_{\mathrm{M8,C}}=144+20+54+2+100=320
\]

\[
1-320/4990=93.6\%\ \text{fewer host writes}
\]

These equations are proposed interface accounting, not observed transactions. M10.4 must count actual descriptor writes, DMA payload beats, bursts, completions, final result transfers, and backpressure separately.

### 2.3 Local KV-cache capacity and traffic

For M8, \(d_{\mathrm{model}}=10\), sequence length \(S=10\), and signed INT4 K/V:

\[
B_{\mathrm{KV,append}}=
S\cdot2\left\lceil d_{\mathrm{model}}/8\right\rceil\cdot4
=160\ \mathrm{B}
\]

The M10.2 causal-prefix read volume is 880 packed bytes, giving 1,040 B host-managed append+read traffic. A local cache stores the 160-B packed K/V image; double-buffering the cache image requires 320 B before tags/alignment. With local reads, host-managed KV traffic during the tested sequence is targeted at zero, a 100% reduction. Local SRAM read traffic still exists and must be reported; it is not free and must not be counted as host traffic.

### 2.4 Candidate arithmetic intensity targets

Use \(Ops=2MAC\), consistent with M10.2. Only dense MAC operations are included; host softmax/RMSNorm work is not added until its exact integer operation model is defined.

| Workload | Candidate host→array bytes | Final FIFO bytes | Candidate AI host→array | Candidate AI including final drain |
|---|---:|---:|---:|---:|
| M5.3, lossless 2:1 A compression | 28 B | 32 B | 6.86 ops/B | 3.20 ops/B |
| M6, A/B/D local chaining | 84 B | 48 B | 3.10 ops/B | 1.97 ops/B |
| M6, C broadcast mesh | 68 B | 48 B | 3.82 ops/B | 2.24 ops/B |
| M8, A/B/D local chaining | 1,296 B | 800 B | 11.42 ops/B | 7.07 ops/B |
| M8, C Q/K/V shared broadcast | 656 B | 800 B | 22.56 ops/B | 10.16 ops/B |

The M5.3 projection depends on lossless compression of the actual 48-byte weight image to ≤24 bytes. If it does not compress, host→array bytes are 52 B and the 50% payload target is not met. Arithmetic intensity is a ratio at the stated boundary, not achieved bandwidth or performance.

## 3. Candidate A — Autonomous Layer-Chaining & Inter-Tile Activation Ring

### A.1 Mechanism

- Add a per-tile microsequencer with a bounded command FIFO and layer-completion state.
- Add a 32-bit activation-forwarding ring between adjacent tiles, with valid/ready backpressure and explicit hop arbitration.
- Add a local requantize/saturate stage between a tile's accumulator output and the next layer's B-scratchpad input.
- Bypass the host-visible result FIFO for intermediate layers. Only final model outputs enter the host result stream.
- Keep the model's A-scratchpad weights resident across the layer chain. The shared lossless weight-image compressor is tested on cold load; the decoder writes the original exact INT4 values into A SRAM.
- Allocate a bounded local K/V SRAM region for M8; Candidate A does not add a dedicated softmax engine.

### A.2 Quantitative hypothesis

For M5.3, use the common 77-cycle target equation. The ring transfer term is:

\[
C_{\mathrm{ring}}=
\left\lceil B_{\mathrm{intermediate}}/W_{\mathrm{ring}}\right\rceil+
H L_{\mathrm{hop}}
\]

with \(B_{\mathrm{intermediate}}=4\) B, \(W_{\mathrm{ring}}=16\) B/cycle, \(L_{\mathrm{hop}}=2\), and a mapped adjacent route \(H=1\), giving 3 cycles. The proposal is falsified for this target if placement requires enough hops or stalls to push the total above 296 cycles or communication above 50%.

M6 and M8 use the shared host-write equations: 41 writes for M6 and 480 for M8, corresponding to 74.5% and 90.4% reductions. The M8 KV SRAM targets 160 B capacity and zero host-managed append/read bytes during the tested sequence.

### A.3 Trade-offs

- **Logic/LUT:** moderate increase for the ring routers, valid/ready control, local requantization, bypass muxes, and command state.
- **BRAM:** a 16-tile ring with 16 entries × 32 bits per tile needs 1,024 B of FIFO storage before pointers/tags. The aggregate raw capacity is below one 18-Kbit ECP5 DP16KD block; a centralized/time-multiplexed implementation has a one-block capacity lower bound, while fully independent per-tile FIFOs could require up to 16 banks/blocks. The actual count depends on port concurrency and banking, and must be measured in synthesis. M8's 160-B KV image is additional capacity unless banked with an existing scratchpad.
- **Control:** deadlock-free credit/backpressure and deterministic layer-completion semantics are mandatory.
- **Compiler:** emit layer dependency edges, tile routes, requantization parameters, SRAM lifetime intervals, and a final-output-only drain schedule.

### A.4 M10.4 falsification

1. Prove bit-exact intermediate activations and final outputs against M5.3/M6/M8 golden references.
2. Sweep ring depth, hop count, and tile placement; reject unbounded buffering or a route whose worst-case stalls exceed the 296-cycle gate.
3. Count intermediate result pops and B reloads; they must disappear from the host trace, not merely be relabeled.
4. Verify 160-B KV capacity and all tags/valid bits under sequence-10 append/read.
5. Test the actual M5.3 A weights. If lossless compression exceeds 24 B, Candidate A fails the 50% M5.3 host-payload gate unless a different measured mechanism replaces it.

## 4. Candidate B — Scratchpad-Coupled KV Cache & Vector Softmax/RMSNorm Engine

### B.1 Mechanism

- Partition a banked local SRAM into K and V cache regions with explicit token/head/feature addressing.
- Append each newly computed K/V vector directly from the projection stage; read causal prefixes locally for attention.
- Add an integer vector unit adjacent to the scratchpad for max-reduction, exponent approximation/lookup, sum-reduction, normalization, residual addition, and RMSNorm scale application.
- Keep attention scores, probabilities, context vectors, and normalization intermediates in local SRAM/register banks. No host round-trip between attention and FFN stages.
- Use the same descriptor sequencer and final-output-only stream as the shared envelope. Candidate B's distinguishing feature is the memory-coupled attention/normalization datapath, not a new MAC array.

### B.2 Quantitative hypothesis

For M8 sequence 10, allocate 160 B for packed K/V and at least 80 B for a two-head, ten-position score/intermediate region; a double-buffered working set is approximately 480 B before alignment/tags. The host KV traffic target is:

\[
B_{\mathrm{KV,host}}'=0\le0.25(1040)=260\ \mathrm{B}
\]

If the cache spills, all refill bytes count against the 260-B limit. No assumption of an infinite cache is allowed.

The dense-stage host-write target follows A/B/D: 480 M8 writes (90.4% fewer) and 41 M6 writes (74.5% fewer). The common M5.3 execution shell projects 77 cycles and 37.7% communication share; the vector engine is idle for M5.3 and does not receive credit for M5.3 compute speedup.

Arithmetic intensity for dense M8 stages is the A/B/D value, 11.42 ops/B host→array and 7.07 ops/B including final drain. The vector engine's softmax/RMSNorm operations must be separately counted in M10.4 before any combined attention-block intensity is reported.

### B.3 Trade-offs

- **Logic/LUT:** moderate-to-high increase for reduction trees, max tracking, fixed-point exponent approximation, reciprocal/normalization, rounding, saturation, and control.
- **BRAM:** 160 B K/V plus ≥80 B score/intermediate storage; a 480-B double-buffer target fits in one 18-Kbit block by capacity, but independent K/V read/write ports and conflict-free banks may require 2–3 DP16KD blocks.
- **Control:** causal masks, head boundaries, sequence wrap, cache-valid length, and deterministic overflow behavior.
- **Compiler:** new local-memory allocation classes, attention/normalization opcodes, fixed-point scale metadata, and cache lifetime management.
- **Numerics:** fixed-point softmax and RMSNorm must match the current integer reference exactly; approximation tolerance cannot be silently loosened.

### B.4 M10.4 falsification

1. Compare every attention probability, context element, normalized value, and final output bit-for-bit with the current M8 reference.
2. Stress all sequence positions, both heads, cache wrap, reset, and partial final groups.
3. Demonstrate no more than 260 B host KV traffic at sequence 10, including refill and eviction.
4. Report local SRAM read/write bytes, bank conflicts, and stalls separately from host traffic.
5. If vector reductions serialize enough to exceed the measured M8 cycle baseline or fail exact numerical equivalence, reject or redesign the unit.

## 5. Candidate C — Weight-Stationary Systolic/Broadcast Mesh & Autonomous Micro-Sequencer

### C.1 Mechanism

- Retain signed-INT4 Dadda MAC tiles but connect them with a deterministic row/column broadcast mesh.
- Load each activation K-row set once per sample and broadcast it to all output groups that consume it; do not reissue the same B vector for each output group.
- Keep weights stationary in A SRAM, and use a local microsequencer to issue layer descriptors, K-loop bounds, tile masks, requantization parameters, and completion dependencies.
- Replace per-word AXI4-Lite register commits with an AXI4 burst/DMA payload interface and compact descriptors. Count every payload beat and descriptor write.
- Route intermediate outputs through the mesh to the next layer and return only the final output stream.
- Include the same bounded local KV SRAM as the shared envelope; the mesh does not make cache storage free.

### C.2 Quantitative hypothesis

Candidate C's distinctive B-word rule is:

\[
B_{\mathrm{words,C}}=
\sum_l N_l W(I_l)
\]

for an external activation vector shared across all output groups, rather than M10.2's:

\[
B_{\mathrm{words,baseline}}=
\sum_l N_l\left\lceil O_l/T\right\rceil W(I_l)
\]

For M6, this changes external B words from 8 to 4 and produces 37 host writes (77.0% fewer). For M8, the shared Q/K/V input is loaded once: external B words fall from 440 dense-package words to 20 input words, with all subsequent layer activations local. The host-write target is 320 (93.6% fewer), and host→array payload is 656 B rather than 2,336 B. Dense M8 arithmetic intensity rises from 6.34 to a projected 22.56 ops/B at the host→array boundary, or 10.16 ops/B including the final 800-B FIFO stream.

The M5.3 cycle target remains the common 77-cycle target (or ≤296 hard gate), with 37.7% projected communication share. The 28-B M5.3 host-payload target still depends on verified 2:1 lossless A-weight compression.

### C.3 Trade-offs

- **Logic/LUT:** high routing/control overhead from broadcast fanout, mesh switches, arbitration, local sequencer, DMA control, and distributed completion tracking.
- **BRAM:** a 64-entry × 64-bit command queue is 512 B; 1–2 DP16KD blocks may be needed for command buffering and banked local cache/forwarding queues, depending on port requirements.
- **Timing:** long broadcast wires and fanout can dominate ECP5 routing; pipeline stages and mesh segmentation add latency and state.
- **Control:** mesh credit flow, multicast destination masks, replay after backpressure, and deterministic ordering.
- **Compiler:** map each stage to a tile group, generate multicast masks, schedule weight residency, and prove that simultaneous Q/K/V consumers see the same correctly tagged activation.

### C.4 M10.4 falsification

1. Verify B words and host writes against instrumented traces; expected M6 4 external B words and M8 20 external B words.
2. Run fanout/placement sweeps at 4/8/16 tiles and record LUT, FF, DP16KD, routed Fmax, congestion, and stalls.
3. Confirm multicast does not duplicate data at destination or lose/ reorder tokens under backpressure.
4. Prove exact M5.3/M6/M8 outputs and cache state.
5. Reject if mesh routing or multicast stalls push M5.3 above 296 cycles, communication share above 50%, or any host-write target is missed.

## 6. Candidate D — Hybrid SRAM-Coupled Bit-Serial Accumulation Tile

### D.1 Mechanism

- Keep a conventional digital SRAM array; do not assume analog compute-in-memory behavior on ECP5.
- Place a four-bit-plane serial multiply/accumulate datapath immediately adjacent to the A/B scratchpad ports. Each signed-INT4 operand is decomposed into bit planes, partial products are accumulated locally, and the existing exact signed result format is reconstructed.
- Reuse the fused Baugh–Wooley/Dadda reduction structure as a local partial-product compressor where it is beneficial; evaluate whether reducing replicated multiplier logic offsets the added shift/accumulate cycles.
- Add local activation chaining, descriptor DMA, and the bounded KV SRAM from the shared envelope. This candidate tests arithmetic/memory coupling rather than assuming a faster conventional MAC array.

### D.2 Quantitative hypothesis

A conservative four-cycle-per-MAC-group model is used:

\[
C_{\mathrm{compute,D}}=4C_{\mathrm{compute,M5.3}}=192
\]

With the same 29-cycle communication target:

\[
C_{\mathrm{D}}=192+29=221\le296
\]

\[
S_{\mathrm{comm,D}}=29/221=13.1\%
\]

The host-write and KV targets follow the shared layer-chain/DMA shell: M6 41 writes, M8 480 writes, and ≤260 B host KV traffic (target 0 B while the sequence-10 cache remains resident). This candidate does not claim better arithmetic intensity than A/B; its thesis is lower datapath area or switching activity at an acceptable cycle penalty.

### D.3 Trade-offs

- **Logic/LUT:** potentially fewer parallel multiplier partial-product resources, but more shift registers, bit-plane control, sign handling, accumulator muxing, and cycle sequencing. No LUT reduction is assumed before synthesis.
- **BRAM:** a 256-B bit-plane staging region plus accumulator state may fit in one DP16KD by raw capacity; banking and simultaneous operand access may require more.
- **Timing:** shorter combinational multiply path may improve routed frequency, but serial accumulation increases cycle count and control fanout.
- **Numerics:** exact signed-INT4 two's-complement behavior, rounding, saturation, and accumulator bounds must be preserved.
- **ASIC distinction:** SRAM bitline coupling, sense-amplifier timing, read disturb, write energy, and process-specific memory behavior require a real memory macro and circuit-level characterization. FPGA LUT/BRAM results cannot validate an ASIC in-memory-compute claim.

### D.4 M10.4 falsification

1. Prove bit-exact results across all signed INT4 extrema and all legal K depths.
2. Measure cycles per dot product; reject if the complete M5.3 run exceeds 296 cycles.
3. Synthesize the same tile count and constraints against the existing Dadda baseline; compare LUT, FF, DP16KD, routed Fmax, and a clearly labeled switching proxy.
4. Check accumulator range and formal equivalence; reject any overflow or golden mismatch.
5. If the architecture only moves logic around without a meaningful resource/timing/energy-proxy benefit, stop the branch rather than describing it as compute-in-memory.

## 7. Candidate comparison matrix

All values below are **target-case projections** from the equations above, not implementation results.

| Candidate | M5.3 cycles | M5.3 comm share | M5.3 host bytes | M6 writes | M8 writes | M8 KV host bytes |
|---|---:|---:|---:|---:|---:|---:|
| A — layer ring | 77 | 37.7% | ≤28 B* | 41 | 480 | 0 B* |
| B — KV/vector | 77 | 37.7% | ≤28 B* | 41 | 480 | 0 B* |
| C — broadcast mesh | 77 | 37.7% | ≤28 B* | 37 | 320 | 0 B* |
| D — bit-serial | 221 | 13.1% | ≤28 B* | 41 | 480 | 0 B* |
| M10.2 baseline | 592 | 91.89% load+drain | 56 B | 161 | 4,990 | 1,040 B |

\*Conditional targets: M5.3 ≤28 B requires lossless compression of the actual A image from 48 B to ≤24 B. Zero M8 host KV traffic requires the entire sequence-10 cache to remain resident; any spill/refill must be counted. If either assumption fails, the relevant candidate misses that gate. The 77/221-cycle estimates also assume descriptor DMA removes the old fitted host polling residuals and that the local schedule has no unexpected stalls. These are explicit M10.4 falsification points, not promises.

## 8. M10.4 experiment contract

M10.4 must turn these proposals into an executable comparison rather than selecting by narrative:

1. **Freeze baselines:** exact M5.3/M6/M8 tensor shapes, INT4 values, batch sizes, tile counts, output/golden hashes, and the M10.2 accounting version.
2. **Implement models independently:** each candidate gets a separate configuration and resource/traffic model. No hidden shared optimizations unless the same shared shell is explicitly enabled for all.
3. **Sweep:** tile count 1/2/4/8/16, batch size 1/2/4/8, host width 4/8/16 B per cycle, descriptor latency 1/2/3/6 cycles, ring hop count, queue depth, KV capacity, and weight-compression ratio measured from actual tensors.
4. **Report all boundaries:** host MMIO writes, DMA descriptors, payload beats/bytes, A/B SRAM reads/writes, inter-tile bytes/hops, FIFO data and metadata, KV append/read/refill bytes, stalls, compute cycles, total cycles, occupancy, LUT/FF/BRAM, and routed timing where the toolchain supports it.
5. **Correctness:** bit-exact M5.3/M6/M8 outputs and intermediate activations; M8 attention probabilities/context/cache state; formal assertions for no overflow, no FIFO loss, no deadlock, and bounded memory.
6. **Select only on evidence:** a candidate must meet every applicable hard gate or be rejected. A Pareto exception requires a separately justified metric and cannot be used to relabel a missed hard gate as passed.

## 9. M10.3 conclusion

The four candidates explore distinct physical organizations: distributed layer chaining, near-memory attention/cache compute, systolic multicast with autonomous control, and SRAM-coupled bit-serial arithmetic. The strongest first implementation experiment is **Candidate C's transfer/command model**, because M10.2 directly measures excessive per-word/per-dispatch host transactions and output-group B replication. Candidate A's ring is the most direct test of host-mediated layer handoff. Candidate B addresses the unique M8 cache/normalization boundary. Candidate D is a higher-risk area/energy hypothesis with a strict cycle ceiling.

No candidate is selected or validated yet. The M5.3 weight-compression assumption is particularly uncertain and must be tested on the actual signed-INT4 weight image before any claim that all thresholds are reachable. No RTL, FPGA P&R, physical bandwidth, energy, power, ASIC, board, or silicon advantage is claimed by this proposal document.

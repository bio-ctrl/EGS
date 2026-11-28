# ORCUS M5.1 — Host-Controlled Quantized Inference Interface (Design v0.1)

**Execution:** EGS-0020 / [Issue #43](https://github.com/bio-ctrl/EGS/issues/43)  
**Branch:** `research/orcus-m5-1-host-inference`  
**Starting implementation:** validated M4.4 tile; M4.5 physical implementation audit remains a separate open gate.

## 1. M5 sequence decision

Approved execution order:

1. **M5.1 — host-driven inference workload:** define and validate a complete command/load/execute/read path and an end-to-end quantized MLP against an independent Python oracle.
2. **M5.2 — multi-tile architecture:** only after M5.1, specify and prove a 2×2 tile array, operand distribution, result collection, arbitration, and backpressure.
3. **M5.3 — scaling audit:** measure 1/2/4/16 tile scaling and isolate compute, memory, and interconnect bottlenecks.

The sequence is dependency-driven: do not multiply unvalidated single-tile assumptions across a tile array.

## 2. Design choice

Use a **32-bit AXI4-Lite-style control/status register interface**. The first implementation should be portable and protocol-correct without a vendor-specific interconnect dependency. AW/W channels are independently accepted; B response follows a completed write. AR/R provides one outstanding read transaction. All register accesses are 32-bit little-endian words.

The existing M4.4 compute tile remains the datapath. A thin bus wrapper owns register state, validation, packed-word staging, and handshakes. It maps a committed host memory word to the existing A/B write ports and maps START to the tile's start/base/K signals. No changes to the Dadda core or scratchpad internals are part of this interface design.

## 3. Register map

| Offset | Register | Access | Definition |
|---:|---|---|---|
| 0x00 | CONTROL | RW | bit 0 START (write-one pulse); bit 1 IRQ_ENABLE |
| 0x04 | STATUS | RO/W1C | bit 0 BUSY; bit 1 DONE sticky; bit 2 ERROR sticky |
| 0x08 | ERROR_CODE | RO | 0=none, 1=write-while-busy, 2=invalid K/range, 3=address overflow, 4=incomplete packed word, 5=unsupported access/sequence |
| 0x0C | GEOMETRY | RO | LANES, WORD_BITS, DEPTH encoded for the elaborated instance |
| 0x10 | BASE_ADDR | RW | first row for the compute request |
| 0x14 | K_LENGTH | RW | row count; 1..DEPTH |
| 0x18 | COMMAND_TAG | RW | host-provided transaction identifier |
| 0x1C | MEM_ADDR | RW | target scratchpad word address |
| 0x20 | MEM_SELECT | RW | 0=A, 1=B |
| 0x24 | DATA0 | RW | packed word bits [31:0] |
| 0x28 | DATA1 | RW | packed word bits [63:32] |
| 0x2C | DATA2 | RW | packed word bits [95:64] |
| 0x30 | DATA3 | RW | packed word bits [127:96] |
| 0x34 | MEM_COMMIT | WO | bit 0 commits staged packed word to selected operand memory |
| 0x38 | RESULT_LO | RO | result_data[31:0], sign-extended |
| 0x3C | RESULT_HI | RO | reserved; zero for the signed 20-bit v1 result |
| 0x40 | RESULT_TAG | RO | COMMAND_TAG captured at accepted START |
| 0x44 | IRQ_STATUS | RO/W1C | bit 0 completion interrupt pending |

GEOMETRY is compile-time: LANES is a parameter (4/8/16/32), not a runtime-reconfigurable mode. WORD_BITS=4×LANES and DEPTH=16384/WORD_BITS. The bus wrapper must reject writes to read-only/reserved registers and unsupported bit patterns.

## 4. Packed-word staging and memory loading

Each memory word is 16/32/64/128 bits for N=4/8/16/32. DATA0..DATA3 stage the word in little-endian 32-bit chunks. The required chunk count is 1/1/2/4 respectively. For N=4, only DATA0[15:0] is meaningful and upper bits must be zero; for N=8, DATA0 is the full word; N=16 uses DATA0..DATA1; N=32 uses DATA0..DATA3.

Writing a DATA register sets its corresponding staging-valid bit. MEM_COMMIT succeeds only when all required chunks are valid, the selected address is in range, and BUSY=0. A successful commit produces exactly one cycle of A_WE or B_WE with the assembled word and MEM_ADDR. Staging-valid bits clear after commit. A/B are independent and are never written simultaneously by one commit. The bus wrapper must not permit same-address read/write overlap; host memory writes are accepted only while the compute tile is idle.

The wrapper must not clear scratchpad contents on reset. It resets control state, staging-valid bits, sticky status, and bus responses only.

## 5. Compute command and status semantics

Before START, host software writes BASE_ADDR, K_LENGTH, and COMMAND_TAG. START is a write-one pulse. The wrapper validates:

- 0 ≤ BASE_ADDR < DEPTH;
- 1 ≤ K_LENGTH ≤ DEPTH;
- BASE_ADDR + K_LENGTH ≤ DEPTH (no address wrap);
- no START while BUSY;
- no host memory commit while BUSY.

A valid START is pulsed into the existing tile. BUSY reflects the tile's accepted operation. On tile completion, DONE and IRQ_STATUS become sticky until W1C-cleared; RESULT_LO and RESULT_TAG capture the completed result and command tag. ERROR is sticky and records the first error code until cleared. Invalid commands do not pulse START. Interrupt output is IRQ_ENABLE AND IRQ_STATUS[0].

Do **not** implement ABORT in v0.1: the current tile's reset is global/synchronous, and a local abort would require a proven flush/transaction-cancellation contract. Do not imply per-command cancellation semantics.

## 6. Initial end-to-end workload

Start with a deterministic two-layer signed-INT4 MLP at LANES=8:

- Layer 1: 8 inputs → 8 outputs.
- Layer 2: 8 inputs → 4 outputs.
- Weights and activations are symmetric signed INT4 values in [-8,7].
- For each output neuron, load its eight weights into A word 0 and the current eight activations into B word 0; issue K_LENGTH=1; wait for DONE; read the exact signed 20-bit accumulator result.
- The host-side Python reference applies a fully specified integer requantization and ReLU/clamp step between layers. The initial hardware claim is only the exact raw INT4 MAC; requantization/activation is explicitly host-orchestrated in v0.1.
- After Layer 1, the eight quantized outputs become Layer 2's activations. Run all four Layer 2 neurons and compare every raw accumulator and requantized output.

The workload manifest must include fixed seed, exact weight matrices, input vector, scale/multiplier/shift parameters, rounding rule, expected raw accumulators, expected intermediate activations, and final outputs. Include hand-selected negative/extreme cases and seeded randomized cases. Do not use floating-point math in the golden requantization path.

## 7. Validation plan and acceptance gates

1. Unit-test register decode, write/read channel independence, response timing, W1C behavior, staging masks, geometry-specific commit width, and error codes.
2. Simulate the bus wrapper with Icarus and the existing M4.4 tile; verify host memory loading, START acceptance, BUSY/DONE, result/tag capture, back-to-back output-neuron commands, and reset.
3. Run the complete 8→8→4 MLP through the bus driver in simulation and compare each neuron/layer against the independent Python oracle.
4. Test illegal K=0, out-of-bounds base+K, write-while-busy, start-while-busy, incomplete packed word, invalid register writes, and sticky error clearing.
5. Preserve M4.4 RTL behavior with the existing 512-transaction integration regression and SAT proof.
6. Exact-head CI must pass; all output artifacts must be downloaded, inspected, and SHA-256 checked against GitHub before M5.1 validation.

## 8. Explicit limits

This is a single-tile, host-orchestrated workload. It is not DMA, autonomous scheduling, multi-tile execution, or a commercial inference runtime. The 32-bit register interface is a proposed portable control contract; no bus wrapper RTL or bus-level simulation is claimed complete by this document alone.
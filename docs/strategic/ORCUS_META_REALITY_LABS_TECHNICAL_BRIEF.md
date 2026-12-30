# ORCUS — Local-State Inference for Always-Available AI Devices

**Technical evaluation brief · Prepared for Meta Reality Labs — Silicon Architecture Leadership**  
**EGS / ORCUS · December 25, 2026 · Confidential discussion draft**

## The opportunity

Personal AI experiences are moving beyond the phone into glasses and dedicated companion devices. Meta's December 3, 2026 announcement positions Muse Charm as a dedicated, connected Muse device and describes Muse as part of a broader personal-assistant experience. The public announcement lists 5G, Wi-Fi, Bluetooth, cameras and up to 24 hours of battery life; it does not disclose device compute power, memory traffic, or an internal silicon power budget.[1]

For always-available AI, the design question is not only peak TOPS. It is how much energy, memory traffic and thermal headroom are consumed while maintaining useful local state between and during interactions. Repeatedly moving attention state and intermediate tensors across a constrained memory hierarchy is one workload pattern worth measuring—not an asserted bottleneck in any Meta product.

## What ORCUS brings to an evaluation

ORCUS is an in-development signed-INT4 inference architecture with a four-bank, 8-KiB logical memory map; its documented sequence-256 model fits the specified 4-KiB KV working set without modeled KV spill.

The current RTL work combines:

- **Banked local state:** four logically addressed 2-KiB banks, including separate K- and V-cache planes with dual-lane row access and independent reservation/write-blocking controls.
- **Descriptor-driven execution:** a 320-bit command format, a four-entry descriptor queue, opcode/address validation and operation-specific engine handshakes.
- **Attention dataflow:** a QK score producer streams scores through a two-entry FIFO into a Softmax-associated consumer. The current consumer stores the received scores before running integer Softmax; this is not claimed to be a fully online Softmax reduction.
- **External data boundary:** a 32-bit ORCUS DMA path is being adapted to the 512-bit AWS F2 PCIM interface, with 64-byte beat-boundary handling and response/error checks.

The 8-KiB map is a **logical capacity contract**, not proof of a placed physical SRAM macro. The zero-spill sequence-256 result is from an architectural software model, not a live FPGA or silicon inference measurement.

## Proposed evaluation gates — targets, not results

| Metric | Proposed test gate | Current ORCUS evidence |
|---|---:|---|
| Active accelerator power | **<100 mW** | Not measured |
| Standby / retained-state power | **<2 mW** | Not measured |
| KV-cache spill | 0 B for the agreed sequence-256 / 4-KiB test case | Software model only |
| Throughput efficiency | Tokens/s/W on an agreed model and precision | Not measured |
| Thermal behavior | Sustained workload under agreed device thermal envelope | Not measured |
| Latency | P50 / P95 time-to-first-token and inter-token latency | Not measured |

The power thresholds above are EGS-proposed evaluation criteria, **not published Meta specifications**. A valid comparison needs the same model, sequence length, precision, batch, memory policy, workload trace, measurement boundary and temperature conditions.

## Suggested joint technical evaluation

Select one representative on-device Muse / glasses workload and its model trace. Establish a baseline for K/V movement, intermediate-score traffic, active and standby power, sustained temperature, latency and tokens/s/W. Then map the trace to ORCUS's logical bank allocation and QK-to-Softmax stream; measure the resulting RTL/FPGA behavior, physical memory inference, power and thermal effects independently. Agree in advance on pass/fail thresholds and what must be demonstrated in an integrated target-device implementation.

## Evidence fields to populate only after verification

- **USPTO provisional application:** [Application number — insert only after counsel confirms filing] · [Filing date]
- **AWS F2 implementation:** [HDK / shell version] · [AFI ID] · [build/run identifier] · [exact RTL commit]
- **Measured inference:** [model / sequence / precision] · [tokens/s] · [measured W] · [tokens/s/W] · [P50/P95 latency]
- **Power and thermal method:** [instrument / rail boundary / sampling interval / ambient / sustained duration]
- **Memory result:** [physical bank implementation] · [measured bytes transferred] · [spill definition and trace]

**Current maturity disclosure:** no provisional filing number, AFI, live AWS F2 inference run, tokens/W result, measured power, or thermal result is asserted in this draft. The Small Shell RTL binding and local handshake testbench are development artifacts pending tool-based simulation, HDK integration, synthesis and hardware validation. A source-level interface is not evidence of live F2 telemetry.

**Proposed next step:** a confidential architecture review with Meta Reality Labs silicon and memory-architecture engineers, followed—if the workload fit is credible—by a scoped, instrumented evaluation against an agreed workload and device power envelope.

---

[1] Meta, “Meet Muse Charm, the First Device Made Just for Your Muse,” December 3, 2026: https://www.meta.com/blog/meet-muse-charm-the-first-device-made-for-your-muse/

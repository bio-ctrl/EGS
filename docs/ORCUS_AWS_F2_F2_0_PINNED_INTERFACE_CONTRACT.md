# ORCUS v2 — AWS F2 F2-0 HDK Pin and Interface Contract

**Record:** EGS-0177  
**State:** F2-0 interface research / architecture decision recorded; exact device part and executable tool environment still pending.  
**Scope:** Documentation and interface selection only. No RTL changed, no Vivado build run, no AWS resources launched.

## 1. Pinned public HDK reference

The AWS-maintained `aws/aws-fpga` repository's `f2` branch was inspected at immutable commit:

- **HDK repository:** https://github.com/aws/aws-fpga
- **Branch:** `f2`
- **Commit:** `c0671419010779e0ebcc136987ba2c8fd167b063`
- **Shell interface header:** `hdk/common/shell_stable/design/interfaces/cl_ports.vh`
- **Shell version reported by current F2 documentation and the Small-Shell SDE example:** `0x10212415` (F2 Small Shell)
- **HDK Vivado versions listed at this pinned reference:** 2025.2, 2025.1, 2024.2 and 2024.1. Use **Vivado 2025.2** as the initial target because it is the newest version listed; verify the actual installed build and the exact HDK/AMI compatibility before synthesis.

The public platform documentation identifies the FPGA family as **AMD Virtex UltraScale+ HBM VU47P**. The exact Vivado `DEVICE_TYPE` part/package string must still be captured from the pinned HDK build environment and generated project; do not guess it from the family name.

## 2. Shell facts verified from the pinned interface

The pinned `cl_ports.vh` declares:

- `clk_main_a0` and active-low synchronous `rst_main_n`; shell/CL AXI interfaces are synchronous to `clk_main_a0`.
- `clk_hbm_ref` as the 100 MHz HBM reference clock.
- OCL AXI-Lite signals (`ocl_cl_*` / `cl_ocl_*`) for AppPF BAR0 register access.
- PCIM AXI4 signals (`cl_sh_pcim_*) / `sh_cl_pcim_*`) for CL-mastered outbound transactions to host memory. The data path is 512 bits.
- PCIS / DMA-PCIS signals (`sh_cl_dma_pcis_*` / `cl_sh_dma_pcis_*`) for inbound host transactions to the CL.
- User interrupt request/acknowledge signals and function-level-reset signals.
- DDR DIMM pins and DDR statistics signals; the AWS template instantiates `sh_ddr` even when DDR is disabled, using its documented disable parameter.
- HBM monitor APB signals; HBM datapath IP is separately instantiated/configured by the CL design rather than inferred from the monitor ports.

The F2 Shell Interface Specification states that PCIM outbound transactions require physical host addresses, full-width 512-bit transfers (`AxSIZE=6`), and must obey AXI/PCIe byte-enable and 4-KiB boundary rules. The PCIM path has strict completion timeouts; the adapter must preserve backpressure and drain responses correctly.

## 3. Host-transfer architecture decision

**Selected for the first ORCUS integration: a customer-implemented DMA datapath over the Small Shell PCIM interface.**

Reasons:

1. The selected Small Shell has no built-in DMA engine.
2. ORCUS already exposes a descriptor-driven host-memory DMA request/response boundary.
3. PCIM is the documented CL-mastered path for transfers to/from host memory.
4. The AWS SDE example is tied to the Virtual Ethernet application and has a distinct stream/control integration; AWS documents that Virtual Ethernet/SDE is not supported by Vitis XRT. It is not the shortest fit for ORCUS's current descriptor-driven memory interface.

This is a design selection, not an implemented or validated DMA engine. It does **not** imply the generic wrapper can connect directly to PCIM.

## 4. Required width/protocol adaptation

The current ORCUS generic wrapper exposes a 32-bit AXI DMA datapath with 62-bit internal addresses. The F2 PCIM interface is 512-bit and requires full-width transfers. Therefore:

- Direct signal renaming or direct wiring is invalid.
- A reviewed 16:1 (32-bit to 512-bit) data aggregation / disaggregation boundary is required, or the ORCUS DMA engine must be deliberately revised to emit a 512-bit-native protocol.
- The bridge must define 64-byte beat packing, alignment, byte enables, partial-word handling, burst splitting at 4-KiB boundaries, address translation/physical-address ownership, response/error propagation, ID handling, and bounded outstanding transactions.
- The bridge must obey PCIM's 8-us channel timeout constraints and must never leave issued transactions or responses stranded.
- The first integration should keep HBM datapath use out of scope until the host-DMA path is correct. HBM is a separate local-memory workstream with its own IP, clocks, address map, and resource/timing implications.

No such width converter, PCIM master, HBM controller, or shell binding has been implemented by this EGS-0177 record.

## 5. Control, reset, and interrupt mapping

- Map ORCUS control/status registers to the F2 OCL AXI-Lite interface (AppPF BAR0), not to guessed generic PCIe ports.
- Use `clk_main_a0` for the first shell-facing integration domain.
- Apply `rst_main_n` with the documented active-low synchronous semantics; separately handle function-level reset and assert `cl_sh_flr_done` only after the CL has safely quiesced/reset.
- Map completion/fault notification to one selected `cl_sh_apppf_irq_req[n]` vector and obey its acknowledge handshake.
- Drive all mandatory shell status/ID/flow-control ports according to the pinned AWS template and ID definitions.
- Instantiate and connect `sh_ddr` exactly as required by the AWS template, even if DDR is disabled for the first milestone.

## 6. Relevant AWS reference examples

Use only examples whose shell version matches the selected Small Shell:

- `hdk/cl/examples/CL_TEMPLATE` — canonical shell-top structure, `cl_ports.vh`, `sh_ddr`, mandatory shell outputs and build scripts.
- `hdk/cl/examples/cl_demo/cl_axil_reg_access` — OCL AXI-Lite host register-control example.
- `hdk/cl/examples/cl_sde` — Small-Shell SDE example; reference only if the DMA architecture decision is reopened.

**Do not copy the `cl_dram_hbm_dma` example as the Small-Shell integration template.** Its published metadata identifies the XDMA Shell (version `0x10052623`), not the selected Small Shell (`0x10212415`).

## 7. Remaining F2-0 closure checklist

- [x] Pin AWS HDK source commit `c0671419010779e0ebcc136987ba2c8fd167b063`.
- [x] Identify Small Shell version `0x10212415`.
- [x] Select Vivado 2025.2 as the initial supported tool target (installation/build compatibility still to verify).
- [x] Select customer DMA over PCIM as the first host-transfer architecture.
- [ ] Capture exact Vivado `DEVICE_TYPE` part/package from the pinned HDK environment.
- [ ] Capture exact AWS FPGA Developer AMI ID, OS/kernel, x86-64 environment and Vivado build/license state.
- [ ] Verify the pinned HDK setup resolves the same Small Shell release and obtain/check the shell checkpoint hash.
- [ ] Freeze the ORCUS 32-to-512-bit bridge contract and add independent protocol tests before RTL integration.

F2-1 must not be marked started until the remaining platform identity/build-environment items are resolved and the width-conversion contract is testable.

## 8. EGS source baseline inspected

- Repository: `bio-ctrl/EGS`
- Main documentation baseline: `9b49adec06c1f3245f7295d395735bc9e91203a0`
- ORCUS M11 source branch: `research/orcus-m11-e8k-implementation`
- M11 source commit: `bb6e6cbec1c854bd78efe14c893bf45027145286`
- Generic wrapper blob: `9528d4d1a51a7c04cc48aec1da60693ce4db29c7`
- Shell-neutral F2 CL boundary blob: `02beb517277449b0582b92044d07fd7a76e2be19`
- Existing AWS adapter stub remains deliberately incomplete. PR #64 remains OPEN / Draft / unmerged.

## 9. Evidence and cost boundary

This record is source/documentation inspection only. No Vivado synthesis, implementation, timing closure, AFI creation, AWS instance launch, paid cloud usage, runtime, throughput, latency, or power measurement occurred. Obtain explicit budget authorization before any paid AWS execution.

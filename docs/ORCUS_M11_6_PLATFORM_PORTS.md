# ORCUS M11.6 — ULX3S-85F and Cloud-FPGA Port Artifacts

**Status:** SOURCE AUTHORED — all synthesis, place-and-route, physical-board and cloud execution checks are PENDING_LOCAL_EXECUTION.

## ULX3S-85F

Target: LFE5U-85F-6BG381C, CABGA381, speed grade 6, 25 MHz reference clock.

- RTL top: `orcus/rtl/v2/orcus_v2_ulx3s85f_top.sv`
- Pin constraints: `boards/ulx3s/orcus_v2_ulx3s85f.lpf`
- Build: `scripts/build_m11_6_ulx3s.sh`
- Live UART loader: `scripts/orcus_m11_6_uart_inference.py`

The board wrapper provides a bounded 16K-word on-board host-memory aperture for the top-level DMA interface: the 0x00100000 input window and 0x00400000 output window each map 8K words. The UART protocol is 115200 8N1, little-endian:

| Frame | Payload | Response |
|---|---|---|
| A5 01 | 40-byte descriptor | 81 accepted |
| A5 02 | uint64 IOVA + uint32 word | 82 written; E2 range error |
| A5 03 | uint64 IOVA | 83 + uint32 word; E3 range error |
| A5 04 | uint16 global word + uint32 word | 84 initialized |
| A5 05 | none | 01 + 64-bit completion record, or 00 busy |

The board wrapper is a board-targeted integration artifact, not proof that a physical ULX3S has been programmed or that live inference has run. Verify the UART framing, reset behavior, BRAM inference, DMA burst behavior, and completion/error sequencing with Icarus before board use. The local build script records tool versions, source hashes, nextpnr report and bitstream hash; none are available until the script is executed.

## AWS EC2 F2 / cloud FPGA

- Shell-neutral CL boundary: `orcus/rtl/v2/orcus_v2_aws_f2_cl.sv`
- Evidence-gated receipt validator: `benchmarks/orcus_m11_6_cloud_fpga.py`
- Existing platform research: `docs/ORCUS_AWS_F2_CLOUD_FPGA_PLAN.md`

The CL adapter exposes descriptor/init streams, the ORCUS DMA master boundary, completion/fault reporting and forbidden-host-traffic counters. It deliberately does not pretend to instantiate AWS shell interfaces: exact `cl_ports.vh`, HDK release, supported DMA/SDE integration, shell constraints and clock/reset wiring must be bound against the selected F2 HDK version before it can be called an AFI-ready Custom Logic top.

No AWS account, instance, paid resource, Vivado run, AFI, physical board, throughput or power result is claimed. Cloud execution requires separate budget and owner authorization.

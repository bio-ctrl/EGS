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

## Requested M11.6 integration names (additional source entry points)

- Board top alias: `orcus/rtl/v2/orcus_v2_ulx3s_top.sv`. It delegates to the existing `orcus_v2_ulx3s85f_top` UART/control implementation so UART framing and the host-memory aperture are not forked.
- Requested board constraints path: `boards/ulx3s/ulx3s_v20.lpf` (existing board reference pinout: 25 MHz G2, FTDI RX M1 / TX L4).
- Requested build entry point: `scripts/build_m11_6_ulx3s.sh`; generates a compressed bitstream and SHA-256 manifest only. It does not flash the board.
- Requested live verifier: `scripts/verify_ulx3s_live.py`; physical programming is opt-in via `--flash`; it records `board_programmed=true` only after the programmer returns successfully and live UART inference/output checks pass. No live receipt exists until the script is run.
- Generic cloud wrapper: `orcus/rtl/v2/orcus_v2_cloud_shell_wrapper.sv`; AXI4-Lite descriptor/init/status control and AXI4 DMA boundary. The `orcus_v2_aws_f2_hdk_adapter_stub` deliberately reports binding incomplete. Select and pin an AWS FPGA HDK release, then implement its adapter from that release's actual headers and shell design; no AWS shell ports are guessed.
- Matched-workload harness: `benchmarks/orcus_v2_fpga_benchmark.py`; requires explicit receipts for M5.3/M6/M8 at seq 10/64/256 and only compares matched live-runtime receipts with identical input hashes.
- The new script syntax checks are included in `scripts/run_local_ci.sh`; none were executed in this authoring session.

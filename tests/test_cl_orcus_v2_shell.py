"""Fast Icarus smoke test for the pinned AWS F2 Small Shell top.

Set AWS_FPGA_HDK_DIR to aws/aws-fpga at c0671419010779e0ebcc136987ba2c8fd167b063.
This elaborates the real ORCUS v2 hierarchy. The unused vendor sh_ddr
implementation is ignored because unused_ddr_template.inc ties DDR AXI off.
This is RTL elaboration / Icarus simulation only, not Vivado or AFI validation.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PINNED_HDK_COMMIT = "c0671419010779e0ebcc136987ba2c8fd167b063"
REPO_ROOT = Path(__file__).resolve().parents[1]
RTL_DIR = REPO_ROOT / "orcus" / "rtl" / "v2"


def _hdk_interface_dir() -> Path:
    raw = os.environ.get("AWS_FPGA_HDK_DIR")
    if not raw:
        raise unittest.SkipTest(
            "Set AWS_FPGA_HDK_DIR to the pinned aws/aws-fpga checkout "
            f"({PINNED_HDK_COMMIT})"
        )
    root = Path(raw).expanduser().resolve()
    interface_dir = root / "hdk" / "common" / "shell_stable" / "design" / "interfaces"
    if not (interface_dir / "cl_ports.vh").is_file():
        raise unittest.SkipTest(f"Pinned cl_ports.vh not found under {root}")
    if not (interface_dir / "unused_ddr_template.inc").is_file():
        raise unittest.SkipTest(f"unused_ddr_template.inc not found under {root}")
    try:
        head = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            text=True, stderr=subprocess.STDOUT, timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise unittest.SkipTest(f"Cannot verify AWS HDK checkout: {exc}") from exc
    if head != PINNED_HDK_COMMIT:
        raise unittest.SkipTest(
            f"AWS HDK checkout is {head}; expected {PINNED_HDK_COMMIT}"
        )
    return interface_dir


TB = r"""
\`timescale 1ns/1ps
module tb;
  reg clk_main_a0 = 1'b0;
  always #5 clk_main_a0 = ~clk_main_a0;
  reg rst_main_n = 1'b0;
  reg sh_cl_flr_assert = 1'b0;

  reg [31:0] ocl_cl_awaddr = 0;
  reg [54:0] ocl_cl_awuser = 0;
  reg ocl_cl_awvalid = 0;
  reg [31:0] ocl_cl_wdata = 0;
  reg [3:0] ocl_cl_wstrb = 4'hF;
  reg ocl_cl_wvalid = 0;
  wire cl_ocl_awready, cl_ocl_wready;
  wire [1:0] cl_ocl_bresp;
  wire cl_ocl_bvalid;
  reg ocl_cl_bready = 1'b1;
  reg [31:0] ocl_cl_araddr = 0;
  reg [54:0] ocl_cl_aruser = 0;
  reg ocl_cl_arvalid = 0;
  wire cl_ocl_arready;
  wire [31:0] cl_ocl_rdata;
  wire [1:0] cl_ocl_rresp;
  wire cl_ocl_rvalid;
  reg ocl_cl_rready = 1'b1;

  wire cl_sh_flr_done;
  wire [63:0] cl_sh_pcim_awaddr;
  wire [7:0] cl_sh_pcim_awlen;
  wire [2:0] cl_sh_pcim_awsize;
  wire cl_sh_pcim_awvalid;
  wire [511:0] cl_sh_pcim_wdata;
  wire [63:0] cl_sh_pcim_wstrb;
  wire cl_sh_pcim_wvalid;
  wire [63:0] cl_sh_pcim_araddr;
  wire [2:0] cl_sh_pcim_arsize;
  wire cl_sh_pcim_arvalid;

  reg sh_cl_pcim_awready = 0;
  reg sh_cl_pcim_wready = 0;
  reg [15:0] sh_cl_pcim_bid = 0;
  reg [1:0] sh_cl_pcim_bresp = 0;
  reg sh_cl_pcim_bvalid = 0;
  reg sh_cl_pcim_arready = 0;
  reg [15:0] sh_cl_pcim_rid = 0;
  reg [511:0] sh_cl_pcim_rdata = 0;
  reg [1:0] sh_cl_pcim_rresp = 0;
  reg sh_cl_pcim_rlast = 0;
  reg [63:0] sh_cl_pcim_ruser = 0;
  reg sh_cl_pcim_rvalid = 0;

  cl_orcus_v2 dut (
    .clk_main_a0(clk_main_a0), .rst_main_n(rst_main_n),
    .sh_cl_flr_assert(sh_cl_flr_assert), .cl_sh_flr_done(cl_sh_flr_done),
    .ocl_cl_awaddr(ocl_cl_awaddr), .ocl_cl_awuser(ocl_cl_awuser),
    .ocl_cl_awvalid(ocl_cl_awvalid), .cl_ocl_awready(cl_ocl_awready),
    .ocl_cl_wdata(ocl_cl_wdata), .ocl_cl_wstrb(ocl_cl_wstrb),
    .ocl_cl_wvalid(ocl_cl_wvalid), .cl_ocl_wready(cl_ocl_wready),
    .cl_ocl_bresp(cl_ocl_bresp), .cl_ocl_bvalid(cl_ocl_bvalid),
    .ocl_cl_bready(ocl_cl_bready),
    .ocl_cl_araddr(ocl_cl_araddr), .ocl_cl_aruser(ocl_cl_aruser),
    .ocl_cl_arvalid(ocl_cl_arvalid), .cl_ocl_arready(cl_ocl_arready),
    .cl_ocl_rdata(cl_ocl_rdata), .cl_ocl_rresp(cl_ocl_rresp),
    .cl_ocl_rvalid(cl_ocl_rvalid), .ocl_cl_rready(ocl_cl_rready),
    .cl_sh_pcim_awaddr(cl_sh_pcim_awaddr),
    .cl_sh_pcim_awlen(cl_sh_pcim_awlen),
    .cl_sh_pcim_awsize(cl_sh_pcim_awsize),
    .cl_sh_pcim_awvalid(cl_sh_pcim_awvalid),
    .sh_cl_pcim_awready(sh_cl_pcim_awready),
    .cl_sh_pcim_wdata(cl_sh_pcim_wdata),
    .cl_sh_pcim_wstrb(cl_sh_pcim_wstrb),
    .cl_sh_pcim_wvalid(cl_sh_pcim_wvalid),
    .sh_cl_pcim_wready(sh_cl_pcim_wready),
    .sh_cl_pcim_bid(sh_cl_pcim_bid), .sh_cl_pcim_bresp(sh_cl_pcim_bresp),
    .sh_cl_pcim_bvalid(sh_cl_pcim_bvalid),
    .cl_sh_pcim_araddr(cl_sh_pcim_araddr),
    .cl_sh_pcim_arsize(cl_sh_pcim_arsize),
    .cl_sh_pcim_arvalid(cl_sh_pcim_arvalid),
    .sh_cl_pcim_arready(sh_cl_pcim_arready),
    .sh_cl_pcim_rid(sh_cl_pcim_rid), .sh_cl_pcim_rdata(sh_cl_pcim_rdata),
    .sh_cl_pcim_rresp(sh_cl_pcim_rresp), .sh_cl_pcim_rlast(sh_cl_pcim_rlast),
    .sh_cl_pcim_ruser(sh_cl_pcim_ruser), .sh_cl_pcim_rvalid(sh_cl_pcim_rvalid)
  );

  task automatic ocl_read_status;
    begin
      @(negedge clk_main_a0);
      ocl_cl_araddr = 0;
      ocl_cl_arvalid = 1;
      while (!cl_ocl_arready) @(negedge clk_main_a0);
      @(posedge clk_main_a0);
      @(negedge clk_main_a0);
      ocl_cl_arvalid = 0;
      if (!cl_ocl_rvalid) wait (cl_ocl_rvalid === 1'b1);
      if (cl_ocl_rresp !== 2'b00) $fatal(1, "OCL STATUS read error");
      if ((^cl_ocl_rdata) === 1'bx) $fatal(1, "OCL STATUS read is unknown");
      @(posedge clk_main_a0);
    end
  endtask

  task automatic ocl_write_clear;
    begin
      @(negedge clk_main_a0);
      ocl_cl_awaddr = 32'h20;
      ocl_cl_wdata = 32'h1;
      ocl_cl_wstrb = 4'hF;
      ocl_cl_awvalid = 1;
      ocl_cl_wvalid = 1;
      while (!(cl_ocl_awready && cl_ocl_wready)) @(negedge clk_main_a0);
      @(posedge clk_main_a0);
      @(negedge clk_main_a0);
      ocl_cl_awvalid = 0;
      ocl_cl_wvalid = 0;
      if (!cl_ocl_bvalid) wait (cl_ocl_bvalid === 1'b1);
      if (cl_ocl_bresp !== 2'b00) $fatal(1, "OCL CLEAR write error");
      @(posedge clk_main_a0);
    end
  endtask

  initial begin
    repeat (2) @(posedge clk_main_a0);
    #1;
    if (cl_sh_flr_done !== 1'b1) $fatal(1, "CL_TEMPLATE FLR done must be high");
    if (cl_sh_pcim_awvalid !== 0 || cl_sh_pcim_wvalid !== 0 ||
        cl_sh_pcim_arvalid !== 0) $fatal(1, "PCIM valid outputs not reset");
    @(negedge clk_main_a0);
    rst_main_n = 1;
    repeat (2) @(posedge clk_main_a0);

    @(negedge clk_main_a0);
    sh_cl_flr_assert = 1;
    @(posedge clk_main_a0); #1;
    if (cl_sh_flr_done !== 1'b1) $fatal(1, "FLR completion did not assert");
    @(negedge clk_main_a0);
    sh_cl_flr_assert = 0;

    ocl_read_status();
    ocl_write_clear();

    // Real core DMA request -> 32/512 bridge -> AWS shell PCIM.
    force dut.u_orcus_boundary.u_orcus.dma_engine.ar_valid = 1'b1;
    force dut.u_orcus_boundary.u_orcus.dma_engine.ar_addr = 62'h104;
    force dut.u_orcus_boundary.u_orcus.dma_engine.ar_burst_words = 5'd1;
    @(posedge clk_main_a0); #1;
    if (cl_sh_pcim_arvalid !== 1'b1)
      $fatal(1, "ORCUS read request did not reach shell PCIM ARVALID");
    if (cl_sh_pcim_araddr !== 64'h100 || cl_sh_pcim_arsize !== 3'b110)
      $fatal(1, "PCIM read address/beat width mismatch");
    @(negedge clk_main_a0);
    sh_cl_pcim_arready = 1;
    @(posedge clk_main_a0); #1;
    release dut.u_orcus_boundary.u_orcus.dma_engine.ar_valid;
    release dut.u_orcus_boundary.u_orcus.dma_engine.ar_addr;
    release dut.u_orcus_boundary.u_orcus.dma_engine.ar_burst_words;
    @(negedge clk_main_a0);
    sh_cl_pcim_arready = 0;

    // Verify a 32-bit DMA write is packed into the expected 512-bit lane.
    force dut.u_orcus_boundary.u_orcus.dma_engine.aw_valid = 1'b1;
    force dut.u_orcus_boundary.u_orcus.dma_engine.aw_addr = 62'h108;
    force dut.u_orcus_boundary.u_orcus.dma_engine.aw_burst_words = 5'd1;
    force dut.u_orcus_boundary.u_orcus.dma_engine.w_valid = 1'b1;
    force dut.u_orcus_boundary.u_orcus.dma_engine.w_data = 32'hA1B2C3D4;
    force dut.u_orcus_boundary.u_orcus.dma_engine.w_last = 1'b1;
    @(posedge clk_main_a0);
    repeat (2) @(posedge clk_main_a0);
    #1;
    if (cl_sh_pcim_awvalid !== 1'b1 || cl_sh_pcim_wvalid !== 1'b1)
      $fatal(1, "ORCUS write request did not reach shell PCIM");
    if (cl_sh_pcim_awaddr !== 64'h100 || cl_sh_pcim_awlen !== 8'd0)
      $fatal(1, "PCIM write address/length mismatch");
    if (cl_sh_pcim_wdata[95:64] !== 32'hA1B2C3D4 ||
        cl_sh_pcim_wstrb[11:8] !== 4'hF)
      $fatal(1, "32-to-512 PCIM write lane packing mismatch");

    $display("PASS: F2 Small Shell reset, OCL, FLR, and 512-bit PCIM boundary");
    $finish;
  end

  initial begin
    #900;
    $fatal(1, "shell smoke test timed out");
  end
endmodule
"""


class TestClOrcusV2Shell(unittest.TestCase):
    def test_small_shell_elaboration_and_handshakes(self) -> None:
        iverilog = shutil.which("iverilog")
        vvp = shutil.which("vvp")
        if not iverilog or not vvp:
            self.skipTest("Icarus Verilog (iverilog and vvp) is not installed")

        include_dir = _hdk_interface_dir()
        sources = sorted(RTL_DIR.glob("*.sv"))
        required = {
            "cl_orcus_v2.sv", "orcus_v2_aws_f2_cl.sv", "orcus_v2_top.sv",
            "orcus_v2_pcim_dma_bridge.sv", "orcus_v2_dma_engine.sv",
        }
        missing = sorted(required - {p.name for p in sources})
        self.assertFalse(missing, f"Missing RTL sources: {missing}")

        with tempfile.TemporaryDirectory(prefix="orcus-f2-shell-") as tmp:
            tmpdir = Path(tmp)
            tb_file = tmpdir / "tb_cl_orcus_v2_shell.sv"
            image_file = tmpdir / "shell_smoke.vvp"
            tb_file.write_text(TB, encoding="utf-8")
            command = [
                iverilog, "-g2012", "-i", "-I", str(include_dir),
                "-s", "tb", "-o", str(image_file), str(tb_file),
                *[str(p) for p in sources],
            ]
            compiled = subprocess.run(
                command, cwd=REPO_ROOT, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=8,
            )
            self.assertEqual(compiled.returncode, 0, "Icarus elaboration failed:\n" + compiled.stdout)
            simulated = subprocess.run(
                [vvp, str(image_file)], cwd=REPO_ROOT, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=2,
            )
            self.assertEqual(simulated.returncode, 0, "Icarus simulation failed:\n" + simulated.stdout)
            self.assertIn(
                "PASS: F2 Small Shell reset, OCL, FLR, and 512-bit PCIM boundary",
                simulated.stdout,
            )


if __name__ == "__main__":
    unittest.main()

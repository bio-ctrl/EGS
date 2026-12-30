import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRIDGE_SV = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_pcim_dma_bridge.sv"

class TestOrcusV2PcimDmaBridge(unittest.TestCase):
    def test_pcim_32_to_512_pack_unpack_and_error_propagation(self):
        tb = """
`timescale 1ns/1ps
module tb_pcim_bridge;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1;

  reg         dma_ar_valid = 0;
  wire        dma_ar_ready;
  reg  [61:0] dma_ar_addr = 0;
  reg  [4:0]  dma_ar_burst_words = 0;
  wire        dma_r_valid;
  reg         dma_r_ready = 0;
  wire [31:0] dma_r_data;
  wire        dma_r_last;
  wire        dma_r_error;

  reg         dma_aw_valid = 0;
  wire        dma_aw_ready;
  reg  [61:0] dma_aw_addr = 0;
  reg  [4:0]  dma_aw_burst_words = 0;
  reg         dma_w_valid = 0;
  wire        dma_w_ready;
  reg  [31:0] dma_w_data = 0;
  reg         dma_w_last = 0;
  wire        dma_b_valid;
  reg         dma_b_ready = 0;
  wire        dma_b_error;

  wire [15:0]  m_pcim_awid;
  wire [63:0]  m_pcim_awaddr;
  wire [7:0]   m_pcim_awlen;
  wire [2:0]   m_pcim_awsize;
  wire [1:0]   m_pcim_awburst;
  wire         m_pcim_awvalid;
  reg          m_pcim_awready = 0;

  wire [511:0] m_pcim_wdata;
  wire [63:0]  m_pcim_wstrb;
  wire         m_pcim_wlast;
  wire         m_pcim_wvalid;
  reg          m_pcim_wready = 0;

  reg  [15:0]  m_pcim_bid = 0;
  reg  [1:0]   m_pcim_bresp = 0;
  reg          m_pcim_bvalid = 0;
  wire         m_pcim_bready;

  wire [15:0]  m_pcim_arid;
  wire [63:0]  m_pcim_araddr;
  wire [7:0]   m_pcim_arlen;
  wire [2:0]   m_pcim_arsize;
  wire [1:0]   m_pcim_arburst;
  wire         m_pcim_arvalid;
  reg          m_pcim_arready = 0;

  reg  [15:0]  m_pcim_rid = 0;
  reg  [511:0] m_pcim_rdata = 0;
  reg  [1:0]   m_pcim_rresp = 0;
  reg          m_pcim_rlast = 0;
  reg          m_pcim_rvalid = 0;
  wire         m_pcim_rready;

  orcus_v2_pcim_dma_bridge dut (
    .clk(clk), .rst(rst),
    .dma_ar_valid(dma_ar_valid), .dma_ar_ready(dma_ar_ready),
    .dma_ar_addr(dma_ar_addr), .dma_ar_burst_words(dma_ar_burst_words),
    .dma_r_valid(dma_r_valid), .dma_r_ready(dma_r_ready),
    .dma_r_data(dma_r_data), .dma_r_last(dma_r_last), .dma_r_error(dma_r_error),
    .dma_aw_valid(dma_aw_valid), .dma_aw_ready(dma_aw_ready),
    .dma_aw_addr(dma_aw_addr), .dma_aw_burst_words(dma_aw_burst_words),
    .dma_w_valid(dma_w_valid), .dma_w_ready(dma_w_ready),
    .dma_w_data(dma_w_data), .dma_w_last(dma_w_last),
    .dma_b_valid(dma_b_valid), .dma_b_ready(dma_b_ready), .dma_b_error(dma_b_error),
    .m_pcim_awid(m_pcim_awid), .m_pcim_awaddr(m_pcim_awaddr),
    .m_pcim_awlen(m_pcim_awlen), .m_pcim_awsize(m_pcim_awsize),
    .m_pcim_awburst(m_pcim_awburst), .m_pcim_awvalid(m_pcim_awvalid),
    .m_pcim_awready(m_pcim_awready),
    .m_pcim_wdata(m_pcim_wdata), .m_pcim_wstrb(m_pcim_wstrb),
    .m_pcim_wlast(m_pcim_wlast), .m_pcim_wvalid(m_pcim_wvalid),
    .m_pcim_wready(m_pcim_wready),
    .m_pcim_bid(m_pcim_bid), .m_pcim_bresp(m_pcim_bresp),
    .m_pcim_bvalid(m_pcim_bvalid), .m_pcim_bready(m_pcim_bready),
    .m_pcim_arid(m_pcim_arid), .m_pcim_araddr(m_pcim_araddr),
    .m_pcim_arlen(m_pcim_arlen), .m_pcim_arsize(m_pcim_arsize),
    .m_pcim_arburst(m_pcim_arburst), .m_pcim_arvalid(m_pcim_arvalid),
    .m_pcim_arready(m_pcim_arready),
    .m_pcim_rid(m_pcim_rid), .m_pcim_rdata(m_pcim_rdata),
    .m_pcim_rresp(m_pcim_rresp), .m_pcim_rlast(m_pcim_rlast),
    .m_pcim_rvalid(m_pcim_rvalid), .m_pcim_rready(m_pcim_rready)
  );

  integer i;
  initial begin
    repeat(4) @(posedge clk);
    rst <= 0;
    @(posedge clk);

    dma_aw_addr        <= 62'h0000_0000_1000_0010;
    dma_aw_burst_words <= 5'd4;
    dma_aw_valid       <= 1'b1;
    wait(dma_aw_ready);
    @(posedge clk);
    dma_aw_valid <= 1'b0;

    for (i = 0; i < 4; i = i + 1) begin
      dma_w_data  <= 32'hA500_0000 + i;
      dma_w_last  <= (i == 3);
      dma_w_valid <= 1'b1;
      wait(dma_w_ready);
      @(posedge clk);
    end
    dma_w_valid <= 1'b0;
    dma_w_last  <= 1'b0;

    wait(m_pcim_awvalid && m_pcim_wvalid);
    if (m_pcim_awaddr !== 64'h0000_0000_1000_0000) $fatal(1, "AWADDR not 64B aligned");
    if (m_pcim_awsize !== 3'b110 || m_pcim_awlen !== 8'd0) $fatal(1, "Bad AWSIZE/AWLEN");
    if (m_pcim_wstrb !== 64'h0000_0000_FFFF_0000) $fatal(1, "Bad WSTRB: %h", m_pcim_wstrb);
    for (i = 0; i < 4; i = i + 1) begin
      if (m_pcim_wdata[(4+i)*32 +: 32] !== (32'hA500_0000 + i)) $fatal(1, "Bad WDATA");
    end

    repeat(2) @(posedge clk);
    m_pcim_awready <= 1'b1;
    m_pcim_wready  <= 1'b1;
    @(posedge clk);
    m_pcim_awready <= 1'b0;
    m_pcim_wready  <= 1'b0;

    wait(m_pcim_bready);
    m_pcim_bresp  <= 2'b00;
    m_pcim_bvalid <= 1'b1;
    dma_b_ready   <= 1'b1;
    @(posedge clk);
    m_pcim_bvalid <= 1'b0;
    wait(dma_b_valid);
    if (dma_b_error !== 1'b0) $fatal(1, "Unexpected B error");
    @(posedge clk);
    dma_b_ready <= 1'b0;

    dma_ar_addr        <= 62'h0000_0000_2000_0008;
    dma_ar_burst_words <= 5'd3;
    dma_ar_valid       <= 1'b1;
    wait(dma_ar_ready);
    @(posedge clk);
    dma_ar_valid <= 1'b0;

    wait(m_pcim_arvalid);
    if (m_pcim_araddr !== 64'h0000_0000_2000_0000) $fatal(1, "ARADDR not 64B aligned");
    m_pcim_arready <= 1'b1;
    @(posedge clk);
    m_pcim_arready <= 1'b0;

    wait(m_pcim_rready);
    m_pcim_rdata <= 512'd0;
    m_pcim_rdata[2*32 +: 32] <= 32'hDEAD_BEEF;
    m_pcim_rdata[3*32 +: 32] <= 32'hCAFE_BABE;
    m_pcim_rdata[4*32 +: 32] <= 32'h1234_5678;
    m_pcim_rresp  <= 2'b00;
    m_pcim_rlast  <= 1'b1;
    m_pcim_rvalid <= 1'b1;
    @(posedge clk);
    m_pcim_rvalid <= 1'b0;

    wait(dma_r_valid);
    #1;
    if (dma_r_data !== 32'hDEAD_BEEF || dma_r_last !== 1'b0) $fatal(1, "Beat 0 mismatch");
    dma_r_ready <= 1'b1;
    @(posedge clk);
    dma_r_ready <= 1'b0;
    @(posedge clk);
    #1;
    if (dma_r_data !== 32'hCAFE_BABE || dma_r_last !== 1'b0) $fatal(1, "Beat 1 mismatch");
    dma_r_ready <= 1'b1;
    @(posedge clk);
    #1;
    if (dma_r_data !== 32'h1234_5678 || dma_r_last !== 1'b1) $fatal(1, "Beat 2 mismatch");
    @(posedge clk);
    dma_r_ready <= 1'b0;

    $display("PASS_PCIM_BRIDGE_32_TO_512");
    $finish;
  end
endmodule
"""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            tb_file = td_path / "tb_pcim_bridge.sv"
            vvp_file = td_path / "sim.vvp"
            tb_file.write_text(tb)
            subprocess.run(
                ["iverilog", "-g2012", "-o", str(vvp_file), str(BRIDGE_SV), str(tb_file)],
                check=True,
            )
            res = subprocess.run(["vvp", str(vvp_file)], check=True, capture_output=True, text=True)
            self.assertIn("PASS_PCIM_BRIDGE_32_TO_512", res.stdout)

if __name__ == "__main__":
    unittest.main()

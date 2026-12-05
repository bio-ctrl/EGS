# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus + Rev 1.4 golden regression for raw and 80-bit activation-ring packets."""
from __future__ import annotations
import shutil, subprocess, tempfile, unittest
from pathlib import Path
from orcus.orcus_v2_golden import encode_descriptor_v2

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_ring_bridge.sv"
RING = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_activation_ring.sv"
SRAM = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_sram_kv.sv"

RAW_WORDS = (0x01234567, 0x89ABCDEF, 0x55AA55AA)
RESULTS = (-1, 0x12345, -524288, 524287)
RESULT_WORDS = (0xFFFFFFFF, 0x00012345, 0xFFF80000, 0x0007FFFF)
RESULT_PACKED = sum((v & ((1 << 20) - 1)) << (20 * i) for i, v in enumerate(RESULTS))
RAW_DESC = encode_descriptor_v2(0x03, 0x1, 3,
    ((0, 3500), (0, 0), (0, 0), (0, 0)), op_arg0=2, descriptor_tag=0x3301)
RESULT_DESC = encode_descriptor_v2(0x03, 0x2, 4,
    ((0, 4000), (0, 0), (0, 0), (0, 0)), op_arg0=3, op_arg1=1,
    descriptor_tag=0x3302)

def init_writes() -> str:
    words = list(enumerate(RAW_WORDS, start=363)) + list(enumerate(RESULT_WORDS, start=488))
    return "\n    ".join(f"write_bank1(9'd{row},32'h{word:08x});" for row, word in words)

TB = r"""module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, cmd_valid=0; reg [319:0] descriptor=0;
  wire cmd_ready, done, error; wire [15:0] completed_units;
  wire [11:0] dma_rd_req; wire [107:0] dma_rd_addr;
  wire [7:0] dma_wr_req=0; wire [71:0] dma_wr_addr=0; wire [255:0] dma_wr_data=0;
  reg [7:0] ext_wr_req=0; reg [71:0] ext_wr_addr=0; reg [255:0] ext_wr_data=0;
  wire [7:0] wr_req=dma_wr_req | ext_wr_req;
  wire [71:0] wr_addr=dma_wr_addr | ext_wr_addr;
  wire [255:0] wr_data=dma_wr_data | ext_wr_data;
  wire [7:0] wr_grant;
  wire [11:0] rd_grant; wire [383:0] rd_data;
  wire [3:0] collision_fault; wire [11:0] fault_client_id; wire [71:0] fault_address_bus;
  wire [3:0] local_valid, local_ready, tile_valid, tile_ready;
  wire [143:0] local_flit, tile_flit, link_flit;
  wire [3:0] link_valid, link_ready;
  reg rx_ready=0, rx_result_ready=0;
  wire rx_valid; wire [31:0] rx_payload; wire [1:0] rx_destination; wire rx_last;
  wire rx_result_valid; wire [79:0] rx_result;

  orcus_v2_sram_kv mem(.clk(clk),.rst(rst),.wr_req(wr_req),.wr_addr(wr_addr),.wr_data(wr_data),
    .wr_grant(wr_grant),.rd_req(dma_rd_req),.rd_addr(dma_rd_addr),.rd_grant(rd_grant),
    .rd_client_data(rd_data),.collision_fault(collision_fault),
    .fault_client_id(fault_client_id),.fault_address_bus(fault_address_bus));
  orcus_v2_activation_ring ring(.clk(clk),.rst(rst),.local_valid(local_valid),
    .local_ready(local_ready),.local_flit(local_flit),.tile_valid(tile_valid),
    .tile_ready(tile_ready),.tile_flit(tile_flit),.link_valid(link_valid),
    .link_flit(link_flit),.link_ready(link_ready));
  orcus_v2_ring_bridge dut(.clk(clk),.rst(rst),.cmd_valid(cmd_valid),.cmd_ready(cmd_ready),
    .descriptor(descriptor),.done(done),.error(error),.completed_units(completed_units),
    .rd_req(dma_rd_req),.rd_addr(dma_rd_addr),.rd_grant(rd_grant),.rd_client_data(rd_data),
    .local_valid(local_valid),.local_ready(local_ready),.local_flit(local_flit),
    .tile_valid(tile_valid),.tile_ready(tile_ready),.tile_flit(tile_flit),
    .rx_valid(rx_valid),.rx_ready(rx_ready),.rx_payload(rx_payload),
    .rx_destination(rx_destination),.rx_last(rx_last),
    .rx_result_valid(rx_result_valid),.rx_result_ready(rx_result_ready),.rx_result(rx_result));

  task write_bank1(input [8:0] row, input [31:0] value);
    begin
      @(negedge clk); ext_wr_req=0; ext_wr_addr=0; ext_wr_data=0;
      ext_wr_req[3]=1; ext_wr_addr[27 +: 9]=row; ext_wr_data[96 +: 32]=value; #1;
      if(wr_grant[3] !== 1'b1) $fatal(1,"Bank1 init write grant missing");
      @(posedge clk); #1; ext_wr_req=0; ext_wr_addr=0; ext_wr_data=0;
    end
  endtask
  task consume_raw(input [31:0] expected, input last_bit);
    begin
      wait(rx_valid===1'b1); #1;
      if(rx_payload !== expected || rx_destination !== 2'd2 || rx_last !== last_bit)
        $fatal(1,"raw ring flit mismatch payload=%h dest=%0d last=%b",rx_payload,rx_destination,rx_last);
      @(negedge clk); rx_ready=1;
      @(posedge clk); #1; rx_ready=0;
    end
  endtask

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    INIT_WORDS

    descriptor=320'hRAW_DESC_HEX; cmd_valid=1;
    @(posedge clk); #1; cmd_valid=0;
    wait(rx_valid===1'b1); #1;
    if(rx_payload !== 32'h01234567 || rx_destination !== 2'd2 || rx_last !== 1'b0)
      $fatal(1,"first raw flit mismatch");
    repeat(2) begin @(posedge clk); #1;
      if(rx_valid !== 1'b1 || rx_payload !== 32'h01234567 || rx_last !== 1'b0)
        $fatal(1,"raw flit changed while destination was backpressured");
    end
    @(negedge clk); rx_ready=1; @(posedge clk); #1; rx_ready=0;
    consume_raw(32'h89abcdef,1'b0);
    consume_raw(32'h55aa55aa,1'b1);
    wait(done===1'b1); #1;
    if(error !== 1'b0 || completed_units !== 16'd3)
      $fatal(1,"raw packet completion mismatch error=%b units=%0d",error,completed_units);

    @(negedge clk); descriptor=320'hRESULT_DESC_HEX; cmd_valid=1;
    @(posedge clk); #1; cmd_valid=0;
    wait(rx_result_valid===1'b1); #1;
    if(rx_result !== 80'hRESULT_PACKED_HEX)
      $fatal(1,"80-bit result reconstruction mismatch got=%h",rx_result);
    repeat(2) begin @(posedge clk); #1;
      if(rx_result_valid !== 1'b1 || rx_result !== 80'hRESULT_PACKED_HEX)
        $fatal(1,"80-bit result changed while consumer was backpressured");
    end
    @(negedge clk); rx_result_ready=1; @(posedge clk); #1; rx_result_ready=0;
    wait(done===1'b1); #1;
    if(error !== 1'b0 || completed_units !== 16'd4)
      $fatal(1,"compute-result packet completion mismatch error=%b units=%0d",error,completed_units);
    $display("PASS M11.4 raw ring delivery, ready/valid stall and 80-bit result reconstruction");
    $finish;
  end
endmodule
"""

@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is required")
class OrcusV2RingBridgeTests(unittest.TestCase):
    def test_raw_and_compute_result_packets_match_rev13_golden(self) -> None:
        tb_text = (TB.replace("INIT_WORDS", init_writes())
                     .replace("RAW_DESC_HEX", f"{RAW_DESC:080x}")
                     .replace("RESULT_DESC_HEX", f"{RESULT_DESC:080x}")
                     .replace("RESULT_PACKED_HEX", f"{RESULT_PACKED:020x}"))
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp); tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(tb_text)
            c = subprocess.run(["iverilog", "-g2012", "-s", "tb", "-o", str(sim),
                                str(SRAM), str(RING), str(BRIDGE), str(tb)],
                               cwd=ROOT, text=True, capture_output=True, check=False)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
            r = subprocess.run(["vvp", str(sim)], cwd=ROOT, text=True,
                               capture_output=True, check=False)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS M11.4 raw ring delivery, ready/valid stall and 80-bit result reconstruction",
                          r.stdout)

if __name__ == "__main__":
    unittest.main()

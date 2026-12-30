# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus test for Rev 1.5.3 ring receive -> Bank-1 SRAM commit semantics."""
from __future__ import annotations
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2"
SOURCES = [RTL / "orcus_v2_sram_kv.sv", RTL / "orcus_v2_ring_sram_stager.sv"]

TB = r"""
module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, start=0, rx_valid=0;
  reg [61:0] destination_byte_address=62'd2100;
  reg [7:0] destination_tile=0;
  reg [15:0] word_count=2;
  reg [31:0] rx_payload=0;
  reg [1:0] rx_destination=0;
  reg rx_last=0;
  wire rx_ready, error;
  wire [7:0] st_wr_req;
  wire [71:0] st_wr_addr;
  wire [255:0] st_wr_data;
  wire [7:0] wr_grant;
  wire [11:0] rd_grant;
  wire [383:0] rd_data;
  wire [3:0] collision_fault;
  wire [11:0] fault_client_id;
  wire [71:0] fault_address_bus;
  reg [11:0] rd_req=0;
  reg [107:0] rd_addr=0;

  orcus_v2_sram_kv mem(
    .clk(clk),.rst(rst),.wr_req(st_wr_req),.wr_addr(st_wr_addr),.wr_data(st_wr_data),
    .wr_grant(wr_grant),.rd_req(rd_req),.rd_addr(rd_addr),.rd_grant(rd_grant),
    .rd_client_data(rd_data),.collision_fault(collision_fault),
    .fault_client_id(fault_client_id),.fault_address_bus(fault_address_bus));
  orcus_v2_ring_sram_stager dut(
    .clk(clk),.rst(rst),.start(start),
    .destination_byte_address(destination_byte_address),.destination_tile(destination_tile),
    .word_count(word_count),.rx_valid(rx_valid),.rx_payload(rx_payload),
    .rx_destination(rx_destination),.rx_last(rx_last),.rx_ready(rx_ready),
    .wr_grant(wr_grant),.wr_req(st_wr_req),.wr_addr(st_wr_addr),
    .wr_data(st_wr_data),.error(error));

  task send_word(input [31:0] value,input last_bit);
    begin
      @(negedge clk); rx_payload=value; rx_last=last_bit; rx_valid=1;
      #1;
      if(st_wr_req[2] !== 1'b1) $fatal(1,"Bank-1 stager did not request write");
      if(st_wr_addr[18 +: 9] !== (9'd13 + (last_bit ? 9'd1 : 9'd0)))
        $fatal(1,"unexpected destination row %0d",st_wr_addr[18 +: 9]);
      wait(rx_ready===1'b1);
      @(posedge clk); #1;
      @(negedge clk); rx_valid=0;
    end
  endtask

  task read_word(input [8:0] row,input [31:0] expected);
    begin
      @(negedge clk); rd_req=0; rd_addr=0;
      rd_req[3]=1; rd_addr[27 +: 9]=row;
      wait(rd_grant[3]===1'b1);
      @(posedge clk); #1;
      if(rd_data[96 +: 32] !== expected)
        $fatal(1,"Bank-1 staged readback row=%0d got=%h expected=%h",row,rd_data[96 +: 32],expected);
      @(negedge clk); rd_req=0;
    end
  endtask

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    start=1; @(posedge clk); #1; @(negedge clk); start=0;
    send_word(32'h12345678,1'b0);
    send_word(32'h89abcdef,1'b1);
    if(error) $fatal(1,"unexpected stager error");
    read_word(9'd13,32'h12345678);
    read_word(9'd14,32'h89abcdef);
    $display("PASS Rev 1.5.3 ring receive committed exactly once to Bank-1");
    $finish;
  end
endmodule
"""

@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is required")
class RingSramStagerTests(unittest.TestCase):
    def test_ring_words_commit_to_bank1_before_receive_completion(self):
        with tempfile.TemporaryDirectory() as temp:
            tb_path = Path(temp) / "tb.sv"
            sim_path = Path(temp) / "sim.out"
            tb_path.write_text(TB)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                 *map(str, SOURCES), str(tb_path)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0,
                             compile_result.stdout + compile_result.stderr)
            run_result = subprocess.run(
                ["vvp", str(sim_path)], cwd=ROOT, text=True,
                capture_output=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0,
                             run_result.stdout + run_result.stderr)
            self.assertIn("PASS Rev 1.5.3 ring receive committed exactly once to Bank-1",
                          run_result.stdout)

if __name__ == "__main__":
    unittest.main()

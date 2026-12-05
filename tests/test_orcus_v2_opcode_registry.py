# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus tests for the frozen M11.3 opcode registry and default fail-closed policy."""
from __future__ import annotations
import shutil, subprocess, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
REG=ROOT/"orcus"/"rtl"/"v2"/"orcus_v2_opcode_registry.sv"
SEQ=ROOT/"orcus"/"rtl"/"v2"/"orcus_v2_microsequencer.sv"
QUEUE=ROOT/"orcus"/"rtl"/"v2"/"orcus_v2_descriptor_queue.sv"
TB=r"""`timescale 1ns/1ps
module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, host_valid=0, dispatch_ready=0;
  reg [319:0] descriptor=0;
  wire [255:0] mask;
  wire host_ready, host_error, dispatch_valid, busy;
  wire [319:0] dispatch_descriptor;
  wire [2:0] queued;
  orcus_v2_opcode_registry registry(.allow_mask(mask));
  orcus_v2_microsequencer dut(
    .clk(clk),.rst(rst),.host_descriptor_valid(host_valid),
    .host_descriptor_ready(host_ready),.host_descriptor(descriptor),
    .host_error(host_error),.dispatch_valid(dispatch_valid),
    .dispatch_ready(dispatch_ready),.dispatch_descriptor(dispatch_descriptor),
    .queued_descriptors(queued),.busy(busy));
  initial begin
    if(mask[1]!==1'b1 || mask[2]!==1'b1 || mask[3]!==1'b1 ||
       mask[4]!==1'b1 || mask[5]!==1'b1 || mask[6]!==1'b1 ||
       mask[7]!==1'b1 || mask[8]!==1'b1 || mask[9]!==1'b0)
      $fatal(1,"opcode registry mask mismatch");
    repeat(2) @(posedge clk);
    @(negedge clk); rst=0;
    descriptor=320'd0;
    descriptor[7:0]=8'h01; descriptor[15:8]=8'd2;
    descriptor[19:16]=4'h1; descriptor[35:20]=16'd1;
    descriptor[60:45]=16'h0077;
    descriptor[127:64]={2'b01,62'h1000};
    descriptor[191:128]={2'b00,62'd0};
    host_valid=1;
    @(posedge clk); #1; host_valid=0;
    if(!dispatch_valid || queued!==1 || dispatch_descriptor!==descriptor)
      $fatal(1,"registered WEIGHT_LOAD opcode not accepted");
    @(negedge clk); descriptor[7:0]=8'h09; host_valid=1;
    @(posedge clk); #1; host_valid=0;
    if(!host_error || queued!==1)
      $fatal(1,"unregistered opcode not rejected");
    $display("PASS M11.3 concrete opcode registry");
    $finish;
  end
endmodule
"""
class OpcodeRegistryTests(unittest.TestCase):
  @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),"Icarus required")
  def test_registered_opcodes_and_unknown_rejection(self):
    with tempfile.TemporaryDirectory() as td:
      tb=Path(td)/"tb.sv"; sim=Path(td)/"sim.out"; tb.write_text(TB)
      c=subprocess.run(["iverilog","-g2012","-s","tb","-o",str(sim),str(REG),str(QUEUE),str(SEQ),str(tb)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(c.returncode,0,c.stdout+c.stderr)
      r=subprocess.run(["vvp",str(sim)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(r.returncode,0,r.stdout+r.stderr)
      self.assertIn("PASS M11.3 concrete opcode registry",r.stdout)
if __name__=="__main__": unittest.main()

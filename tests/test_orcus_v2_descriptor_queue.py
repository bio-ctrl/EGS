# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus checks for the bounded, fail-closed M11.3 descriptor queue."""
from __future__ import annotations
import shutil, subprocess, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RTL=ROOT/"orcus"/"rtl"/"v2"/"orcus_v2_descriptor_queue.sv"
SEQ_RTL=ROOT/"orcus"/"rtl"/"v2"/"orcus_v2_microsequencer.sv"
TB=r"""`timescale 1ns/1ps
module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, flush=0, host_valid=0, command_ready=0;
  reg [319:0] host_descriptor=0;
  wire host_ready, host_error, command_valid;
  wire [319:0] command_descriptor;
  wire [2:0] occupancy;
  localparam [255:0] OPCODES = 256'h000000000000000000000000000001FE;
  orcus_v2_descriptor_queue #(.OPCODE_ALLOW_MASK(OPCODES)) dut(
    .clk(clk),.rst(rst),.flush(flush),.host_valid(host_valid),.host_ready(host_ready),
    .host_descriptor(host_descriptor),.host_error(host_error),
    .command_valid(command_valid),.command_ready(command_ready),
    .command_descriptor(command_descriptor),.occupancy(occupancy));
  initial begin
    repeat(2) @(posedge clk);
    @(negedge clk); rst=0;
    // Valid v2 WEIGHT_LOAD: 16 IOVA words into the Bank-0 weight region.
    host_descriptor = 320'd0;
    host_descriptor[7:0]=8'h01; host_descriptor[15:8]=8'd2;
    host_descriptor[19:16]=4'h1; host_descriptor[35:20]=16'd16;
    host_descriptor[60:45]=16'h0055;
    host_descriptor[127:64]={2'b01,62'h1000};
    host_descriptor[191:128]={2'b00,62'd0};
    host_valid=1;
    if(!host_ready) $fatal(1,"queue should accept first descriptor");
    @(posedge clk); #1; host_valid=0;
    if(occupancy!==1 || !command_valid || command_descriptor!==host_descriptor)
      $fatal(1,"descriptor enqueue/dequeue view mismatch");
    // Unknown opcode is rejected and reported, never queued.
    @(negedge clk); host_descriptor[7:0]=8'h09; host_valid=1;
    @(posedge clk); #1; host_valid=0;
    if(!host_error || occupancy!==1)
      $fatal(1,"unknown opcode was not rejected fail-closed");
    // Invalid address span is rejected.
    @(negedge clk); host_descriptor[7:0]=8'h01; host_descriptor[191:128]={2'b00,62'd520};
    host_valid=1;
    @(posedge clk); #1; host_valid=0;
    if(!host_error || occupancy!==1)
      $fatal(1,"out-of-range descriptor was not rejected");
    // Pop the accepted descriptor.
    @(negedge clk); command_ready=1;
    @(posedge clk); #1; command_ready=0;
    if(occupancy!==0 || command_valid)
      $fatal(1,"descriptor dequeue failed");
    $display("PASS M11.4 320-bit descriptor queue");
    $finish;
  end
endmodule
"""
class DescriptorQueueTests(unittest.TestCase):
  @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),"Icarus required")
  def test_queue_bounds_and_fail_closed_validation(self):
    with tempfile.TemporaryDirectory() as td:
      tb=Path(td)/"tb.sv"; sim=Path(td)/"sim.out"; tb.write_text(TB)
      c=subprocess.run(["iverilog","-g2012","-s","tb","-o",str(sim),str(RTL),str(tb)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(c.returncode,0,c.stdout+c.stderr)
      r=subprocess.run(["vvp",str(sim)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(r.returncode,0,r.stdout+r.stderr)
      self.assertIn("PASS M11.4 320-bit descriptor queue",r.stdout)

  def test_microsequencer_holds_dispatch_until_ready(self):
    tb_text=r"""`timescale 1ns/1ps
module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, host_valid=0, dispatch_ready=0;
  reg [319:0] host_descriptor=0;
  wire host_ready, host_error, dispatch_valid, busy;
  wire [319:0] dispatch_descriptor;
  wire [2:0] queued;
  localparam [255:0] OPCODES=256'h000000000000000000000000000001FE;
  orcus_v2_microsequencer #(.OPCODE_ALLOW_MASK(OPCODES)) dut(
    .clk(clk),.rst(rst),.host_descriptor_valid(host_valid),
    .host_descriptor_ready(host_ready),.host_descriptor(host_descriptor),
    .host_error(host_error),.dispatch_valid(dispatch_valid),
    .dispatch_ready(dispatch_ready),.dispatch_descriptor(dispatch_descriptor),
    .queued_descriptors(queued),.busy(busy));
  initial begin
    repeat(2) @(posedge clk);
    @(negedge clk); rst=0;
    host_descriptor=320'd0;
    host_descriptor[7:0]=8'h01; host_descriptor[15:8]=8'd2;
    host_descriptor[19:16]=4'h1; host_descriptor[35:20]=16'd1;
    host_descriptor[60:45]=16'h0066;
    host_descriptor[127:64]={2'b01,62'h1000};
    host_descriptor[191:128]={2'b00,62'd0};
    host_valid=1;
    @(posedge clk); #1; host_valid=0;
    if(!dispatch_valid || queued!==1 || !busy) $fatal(1,"descriptor not dispatched");
    repeat(3) begin
      @(posedge clk); #1;
      if(!dispatch_valid || dispatch_descriptor!==host_descriptor)
        $fatal(1,"dispatch descriptor not held stable under backpressure");
    end
    @(negedge clk); dispatch_ready=1;
    @(posedge clk); #1; dispatch_ready=0;
    if(dispatch_valid || queued!==0 || busy) $fatal(1,"dispatch handshake did not retire descriptor");
    $display("PASS M11.4 microsequencer dispatch handshake");
    $finish;
  end
endmodule
"""
    with tempfile.TemporaryDirectory() as td:
      tb=Path(td)/"tb.sv"; sim=Path(td)/"sim.out"; tb.write_text(tb_text)
      c=subprocess.run(["iverilog","-g2012","-s","tb","-o",str(sim),str(RTL),str(SEQ_RTL),str(tb)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(c.returncode,0,c.stdout+c.stderr)
      r=subprocess.run(["vvp",str(sim)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(r.returncode,0,r.stdout+r.stderr)
      self.assertIn("PASS M11.4 microsequencer dispatch",r.stdout)

if __name__=="__main__": unittest.main()

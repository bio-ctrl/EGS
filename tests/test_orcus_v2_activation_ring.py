# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus closed-loop regressions for the M11.2 four-node activation ring."""
from __future__ import annotations
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_activation_ring.sv"
TB = r"""`timescale 1ns/1ps
module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1;
  reg [3:0] local_valid=0, tile_ready=0;
  reg [143:0] local_flit=0;
  wire [3:0] local_ready, tile_valid, link_valid, link_ready;
  wire [143:0] tile_flit, link_flit;
  orcus_v2_activation_ring dut(.clk(clk),.rst(rst),
    .local_valid(local_valid),.local_ready(local_ready),.local_flit(local_flit),
    .tile_valid(tile_valid),.tile_ready(tile_ready),.tile_flit(tile_flit),
    .link_valid(link_valid),.link_flit(link_flit),.link_ready(link_ready));
  integer cycles;
  initial begin
    repeat(2) @(posedge clk);
    @(negedge clk); rst=0;
    // Tile 0 injects a packet for tile 2; hold the destination under backpressure.
    local_flit[0 +: 36] = {1'b1,1'b1,2'd2,32'h12345678};
    local_valid[0]=1;
    wait(local_ready[0]); @(posedge clk); #1; local_valid[0]=0;
    cycles=0;
    while(!tile_valid[2] && cycles<12) begin @(posedge clk); #1; cycles=cycles+1; end
    if(!tile_valid[2]) $fatal(1,"packet failed to reach destination");
    repeat(3) begin
      @(posedge clk); #1;
      if(!tile_valid[2] || tile_flit[72 +: 36] !== {1'b1,1'b1,2'd2,32'h12345678})
        $fatal(1,"destination flit changed or was lost under stall");
    end
    @(negedge clk); tile_ready[2]=1;
    @(posedge clk); #1;
    if(tile_valid[2]) $fatal(1,"destination did not consume flit");

    // Occupy tile 1, then prove tile 0 holds a transit flit stable until space opens.
    @(negedge clk);
    local_flit[36 +: 36] = {1'b1,1'b0,2'd1,32'hAABBCCDD};
    local_valid[1]=1;
    wait(local_ready[1]); @(posedge clk); #1; local_valid[1]=0;
    @(negedge clk);
    local_flit[0 +: 36] = {1'b1,1'b0,2'd3,32'hDEADBEEF};
    local_valid[0]=1;
    wait(local_ready[0]); @(posedge clk); #1; local_valid[0]=0;
    repeat(3) begin
      @(posedge clk); #1;
      if(!link_valid[0] || link_flit[0 +: 36] !== {1'b1,1'b0,2'd3,32'hDEADBEEF})
        $fatal(1,"ring did not hold stalled transit flit stable");
    end
    @(negedge clk); tile_ready[1]=1;
    @(posedge clk); #1;
    cycles=0;
    while(!tile_valid[3] && cycles<16) begin @(posedge clk); #1; cycles=cycles+1; end
    if(!tile_valid[3] || tile_flit[108 +: 36] !== {1'b1,1'b0,2'd3,32'hDEADBEEF})
      $fatal(1,"transit packet failed after downstream backpressure cleared");
    $display("PASS M11.2 activation ring ready/valid, stable stall, delivery");
    $finish;
  end
endmodule
"""
class ActivationRingTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus required")
    def test_ring_backpressure_and_exact_delivery(self):
        with tempfile.TemporaryDirectory() as td:
            tb=Path(td)/"tb.sv"; sim=Path(td)/"sim.out"; tb.write_text(TB)
            c=subprocess.run(["iverilog","-g2012","-s","tb","-o",str(sim),str(RTL),str(tb)],
                             cwd=ROOT,text=True,capture_output=True)
            self.assertEqual(c.returncode,0,c.stdout+c.stderr)
            r=subprocess.run(["vvp",str(sim)],cwd=ROOT,text=True,capture_output=True)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            self.assertIn("PASS M11.2 activation ring",r.stdout)
if __name__=="__main__": unittest.main()

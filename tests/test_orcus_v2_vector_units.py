# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus bit-exact smoke tests for M11.3 integer vector units."""
from __future__ import annotations
import shutil, subprocess, tempfile, unittest
from pathlib import Path
from orcus.attention_kernel import integer_softmax_int4
from orcus.transformer_block import rms_norm_int4
ROOT=Path(__file__).resolve().parents[1]
RTL=ROOT/"orcus"/"rtl"/"v2"/"orcus_v2_vector_units.sv"
TB=r"""`timescale 1ns/1ps
module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1;
  reg sm_start=0; reg [8:0] key_count=4;
  reg [127:0] scores=0; reg [3:0] mask=4'b1011;
  wire [15:0] probs; wire sm_busy,sm_done,sm_error;
  orcus_v2_integer_softmax #(.MAX_KEYS(4)) sm(
    .clk(clk),.rst(rst),.start(sm_start),.key_count(key_count),
    .scores_packed(scores),.allowed_mask(mask),
    .probabilities_packed(probs),.busy(sm_busy),.done(sm_done),.error(sm_error));

  reg rms_start=0; reg [9:0] rms_length=4;
  reg [39:0] x=40'h00000002F1, gamma=40'h0000000111;
  wire [39:0] y; wire rms_busy,rms_done,rms_error;
  orcus_v2_integer_rmsnorm #(.MAX_LANES(10)) rms(
    .clk(clk),.rst(rst),.start(rms_start),.length(rms_length),
    .x_packed(x),.gamma_packed(gamma),.y_packed(y),
    .busy(rms_busy),.done(rms_done),.error(rms_error));
  integer timeout;
  reg sm_seen=0, rms_seen=0;
  always @(posedge clk) begin if(sm_done) sm_seen<=1; if(rms_done) rms_seen<=1; end
  initial begin
    repeat(2) @(posedge clk);
    @(negedge clk); rst=0;
    // M7/M8 integer Softmax golden: [4,3,9,-8], mask [1,1,0,1] -> [5,2,0,0].
    scores[31:0]=32'sd4; scores[63:32]=32'sd3;
    scores[95:64]=32'sd9; scores[127:96]=-32'sd8;
    sm_start=1; rms_start=1;
    @(posedge clk); #1; sm_start=0; rms_start=0;
    timeout=0;
    while((!sm_seen || !rms_seen) && timeout<10000) begin
      @(posedge clk); #1; timeout=timeout+1;
    end
    if(!sm_seen || !rms_seen) $fatal(1,"vector unit timeout");
    if(sm_error || probs !== 16'h0025)
      $fatal(1,"Softmax mismatch error=%b probs=%h",sm_error,probs);
    if(rms_error || y[15:0] !== 16'h07D3) begin
      $display("RMS debug: sum_sq=%0d denom_q8=%0d x0=%0d x1=%0d x2=%0d x3=%0d gamma0=%0d numerator=%0d result=%0d y=%h", rms.sum_sq, rms.denom_q8, rms.x_mem[0], rms.x_mem[1], rms.x_mem[2], rms.x_mem[3], rms.gamma_mem[0], rms.numerator_tmp, rms.result_tmp, y);
      $fatal(1,"RMSNorm mismatch error=%b y=%h",rms_error,y);
    end
    // Exercise the full signed INT4 range, including -8, to guard magnitude sizing.
    @(negedge clk); rms_seen=0; x=40'h000000072F8; gamma=40'h00000001111; rms_start=1;
    @(posedge clk); #1; rms_start=0;
    timeout=0;
    while(!rms_seen && timeout<10000) begin
      @(posedge clk); #1; timeout=timeout+1;
    end
    if(!rms_seen) $fatal(1,"RMSNorm full-range vector timeout");
    if(rms_error || y[15:0] !== 16'h51FA)
      $fatal(1,"RMSNorm full-range mismatch error=%b y=%h",rms_error,y);
    $display("PASS M11.3 integer Softmax and RMSNorm golden vectors");
    $finish;
  end
endmodule
"""
class VectorUnitTests(unittest.TestCase):
  @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),"Icarus required")
  def test_integer_softmax_and_rmsnorm(self):
    with tempfile.TemporaryDirectory() as td:
      tb=Path(td)/"tb.sv"; sim=Path(td)/"sim.out"; tb.write_text(TB)
      c=subprocess.run(["iverilog","-g2012","-s","tb","-o",str(sim),str(RTL),str(tb)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(c.returncode,0,c.stdout+c.stderr)
      r=subprocess.run(["vvp",str(sim)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(r.returncode,0,r.stdout+r.stderr)
      self.assertIn("PASS M11.3 integer Softmax",r.stdout)

  def test_expected_rtl_vectors_are_exact_m7_m8_golden_outputs(self):
    self.assertEqual(integer_softmax_int4((4,3,9,-8),(True,True,False,True)),(5,2,0,0))
    self.assertEqual(rms_norm_int4((1,-1,2,0)),(3,-3,7,0))

if __name__=="__main__": unittest.main()

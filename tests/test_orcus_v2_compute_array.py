# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus regression for the 2x2 signed-INT4 compute array against M6/M8 golden."""
from __future__ import annotations
import shutil, subprocess, tempfile, unittest
from pathlib import Path
from orcus.orcus_v2_golden import dot_int4, pack_int4
ROOT=Path(__file__).resolve().parents[1]
RTL=ROOT/"orcus"/"rtl"/"v2"/"orcus_v2_compute_array.sv"
WEIGHTS=((1,2,-1,3,0,-2,4,-3),(-8,7,-6,5,-4,3,-2,1),(0,0,0,0,0,0,0,0),(7,7,7,7,-8,-8,-8,-8))
ACTIVATIONS=((2,-1,3,1,7,-2,1,2),(-1,2,1,-3,2,0,-4,5),(1,2,3,4,5,6,7,-8),(-8,7,-6,5,-4,3,-2,1))
def pack_rows(rows):
    return sum(pack_int4(row) << (32*i) for i,row in enumerate(rows))
def pack_results(values):
    return sum((value & ((1<<20)-1)) << (20*i) for i,value in enumerate(values))
TB=r"""\`timescale 1ns/1ps
module tb;
  reg [127:0] weights;
  reg [127:0] activations;
  wire [79:0] results;
  orcus_v2_compute_array_2x2 dut(
    .weights_packed(weights),.activations_packed(activations),
    .accumulators_packed(results));
  initial begin
    // Drive inputs after the simulator has entered the active region. This
    // guarantees an input transition wakes the combinational DUT in Icarus.
    weights=128'hWEIGHTS_HEX;
    activations=128'hACTIVATIONS_HEX;
    #1;
    if(results !== 80'hEXPECTED_HEX)
      $fatal(1,"2x2 INT4 compute mismatch got=%h expected=%h",results,80'hEXPECTED_HEX);
    $display("PASS M11.3 2x2 signed-INT4 compute array");
    $finish;
  end
endmodule
"""
class ComputeArrayTests(unittest.TestCase):
  @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),"Icarus required")
  def test_2x2_int4_compute_matches_golden(self):
    expected=tuple(dot_int4(w,a) for w,a in zip(WEIGHTS,ACTIVATIONS))
    tb_text=(TB.replace("WEIGHTS_HEX",f"{pack_rows(WEIGHTS):032x}")
               .replace("ACTIVATIONS_HEX",f"{pack_rows(ACTIVATIONS):032x}")
               .replace("EXPECTED_HEX",f"{pack_results(expected):020x}"))
    with tempfile.TemporaryDirectory() as td:
      tb=Path(td)/"tb.sv"; sim=Path(td)/"sim.out"; tb.write_text(tb_text)
      c=subprocess.run(["iverilog","-g2012","-s","tb","-o",str(sim),str(RTL),str(tb)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(c.returncode,0,c.stdout+c.stderr)
      r=subprocess.run(["vvp",str(sim)],cwd=ROOT,text=True,capture_output=True)
      self.assertEqual(r.returncode,0,r.stdout+r.stderr)
      self.assertIn("PASS M11.3 2x2 signed-INT4 compute array",r.stdout)
if __name__=="__main__": unittest.main()

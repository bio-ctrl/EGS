# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Standalone Icarus regression for Rev 1.5.5 Bank-1 INT4 feature assembly."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import (
    assemble_int4_features_v2,
    encode_descriptor_v2,
)

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_postprocess_engine.sv"


class Rev155AssemblerTests(unittest.TestCase):
    def test_golden_scatter_preserves_neighbor_nibbles(self):
        source = (0x76543210, 0xFEDCBA98)
        destination = (0x11111111, 0x22222222)
        result = assemble_int4_features_v2(
            source, destination, source_offset=3, destination_offset=5,
            feature_count=7,
        )
        self.assertEqual(result, (0x54311111, 0x22229987))

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                         "Icarus Verilog is required")
    def test_standalone_rtl_nibble_read_modify_write(self):
        descriptor = encode_descriptor_v2(
            0x0D, 3, 7,
            ((0, 2048), (0, 2088), (0, 0), (0, 0)),
            op_arg0=5, descriptor_tag=0xD155,
        )
        expected = assemble_int4_features_v2(
            (0x76543210, 0xFEDCBA98), (0x11111111, 0x22222222),
            source_offset=3, destination_offset=5, feature_count=7,
        )
        tb = r"""module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, cmd_valid=0; wire cmd_ready; reg [319:0] descriptor=320'hDESC;
  wire done,error; wire [15:0] completed_units;
  wire [11:0] rd_req; wire [107:0] rd_addr; reg [11:0] rd_grant=0;
  reg [383:0] rd_client_data=0;
  wire [7:0] wr_req; wire [71:0] wr_addr; wire [255:0] wr_data;
  reg [7:0] wr_grant=0;
  wire vrow_lock_req,vrow_lock_release,vrow_req; wire [7:0] vrow_index;
  wire [63:0] vrow_data=64'd0; wire vrow_range_valid=1'b0;
  reg [31:0] mem[0:511]; reg [31:0] read_q=0; integer cycles=0;
  always @* begin
    rd_grant=0; rd_grant[5]=rd_req[5];
    wr_grant=0; wr_grant[3]=wr_req[3];
    rd_client_data=0; rd_client_data[160 +: 32]=read_q;
  end
  always @(posedge clk) begin
    if(rd_req[5] && rd_grant[5]) read_q <= mem[rd_addr[45 +: 9]];
    if(wr_req[3] && wr_grant[3]) mem[wr_addr[27 +: 9]] <= wr_data[96 +: 32];
  end
  orcus_v2_postprocess_engine dut(
    .clk(clk),.rst(rst),.cmd_valid(cmd_valid),.cmd_ready(cmd_ready),
    .descriptor(descriptor),.done(done),.error(error),.completed_units(completed_units),
    .rd_req(rd_req),.rd_addr(rd_addr),.rd_grant(rd_grant),.rd_client_data(rd_client_data),
    .wr_req(wr_req),.wr_addr(wr_addr),.wr_data(wr_data),.wr_grant(wr_grant),
    .vrow_lock_req(vrow_lock_req),.vrow_lock_grant(1'b0),
    .vrow_lock_release(vrow_lock_release),.vrow_req(vrow_req),
    .vrow_index(vrow_index),.vrow_ready(1'b0),.vrow_valid(1'b0),
    .vrow_data(vrow_data),.vrow_range_valid(vrow_range_valid)
  );
  initial begin
    mem[0]=32'h76543210; mem[1]=32'hfedcba98;
    mem[10]=32'h11111111; mem[11]=32'h22222222;
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    @(negedge clk); cmd_valid=1;
    @(posedge clk); #1; cmd_valid=0;
    while(done!==1'b1 && cycles<200) begin @(posedge clk); #1; cycles=cycles+1; end
    if(done!==1'b1) $fatal(1,"assembler completion timeout state=%0d",dut.state);
    if(error!==1'b0) $fatal(1,"assembler reported error");
    if(completed_units!==16'd7) $fatal(1,"completed_units=%0d",completed_units);
    if(mem[10]!==32'hEXPECTED0 || mem[11]!==32'hEXPECTED1)
      $fatal(1,"assembled words got=%h,%h",mem[10],mem[11]);
    if(mem[0]!==32'h76543210 || mem[1]!==32'hfedcba98)
      $fatal(1,"source words were modified");
    $display("PASS Rev 1.5.5 standalone Bank-1 INT4 assembler cycles=%0d",cycles);
    $finish;
  end
endmodule
"""
        tb = tb.replace("DESC", f"{descriptor:080x}")
        tb = tb.replace("EXPECTED0", f"{expected[0]:08x}")
        tb = tb.replace("EXPECTED1", f"{expected[1]:08x}")
        with tempfile.TemporaryDirectory() as temp:
            tb_path = Path(temp) / "tb.sv"
            sim_path = Path(temp) / "sim.out"
            tb_path.write_text(tb)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                 str(RTL), str(tb_path)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0,
                             compile_result.stdout + compile_result.stderr)
            run_result = subprocess.run(
                ["vvp", str(sim_path)], cwd=ROOT,
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0,
                             run_result.stdout + run_result.stderr)
            self.assertIn("PASS Rev 1.5.5 standalone Bank-1 INT4 assembler", run_result.stdout)


if __name__ == "__main__":
    unittest.main()

"""Icarus tests for the first M11.1 four-bank SRAM wrapper."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_sram_kv.sv"

TB = r"""\`timescale 1ns/1ps
module tb;
    reg clk = 0;
    always #5 clk = ~clk;
    reg [7:0] wr_req = 0;
    reg [71:0] wr_addr = 0;
    reg [255:0] wr_data = 0;
    wire [7:0] wr_grant;
    reg [11:0] rd_req = 0;
    reg [107:0] rd_addr = 0;
    wire [11:0] rd_grant;
    wire [383:0] rd_data;
    orcus_v2_sram_kv dut(.clk(clk), .wr_req(wr_req), .wr_addr(wr_addr),
        .wr_data(wr_data), .wr_grant(wr_grant), .rd_req(rd_req),
        .rd_addr(rd_addr), .rd_grant(rd_grant), .rd_client_data(rd_data));
    initial begin
        if ($test$plusargs("COLLISION")) begin
            @(negedge clk);
            wr_req[4] = 1; rd_req[6] = 1;
            wr_addr[36 +: 9] = 9'd7; rd_addr[54 +: 9] = 9'd7;
            @(posedge clk); #1;
            $fatal(1, "collision guard failed to trigger");
        end
        @(negedge clk);
        wr_req = 8'b01010101;
        wr_addr[0 +: 9]=3; wr_addr[18 +: 9]=3;
        wr_addr[36 +: 9]=3; wr_addr[54 +: 9]=3;
        wr_data[0 +: 32]=32'h01020304; wr_data[64 +: 32]=32'h11121314;
        wr_data[128 +: 32]=32'h21222324; wr_data[192 +: 32]=32'h31323334;
        @(posedge clk); #1;
        @(negedge clk);
        wr_req=0; rd_req=12'b001001001001;
        rd_addr[0 +: 9]=3; rd_addr[27 +: 9]=3;
        rd_addr[54 +: 9]=3; rd_addr[81 +: 9]=3;
        @(posedge clk); #1;
        if (rd_data[0 +: 32] !== 32'h01020304 ||
            rd_data[96 +: 32] !== 32'h11121314 ||
            rd_data[192 +: 32] !== 32'h21222324 ||
            rd_data[288 +: 32] !== 32'h31323334)
            $fatal(1, "four-bank read mismatch");
        @(negedge clk);
        rd_req=0; wr_req=0; wr_req[0]=1; wr_req[1]=1;
        wr_addr[0 +: 9]=4; wr_addr[9 +: 9]=5;
        wr_data[0 +: 32]=32'hcafef00d; wr_data[32 +: 32]=32'hbad0bad0;
        #1;
        if (wr_grant[1:0] !== 2'b01) $fatal(1, "write priority mismatch");
        @(posedge clk); #1;
        @(negedge clk);
        wr_req=0; rd_req=0;
        rd_req[3]=1; rd_req[4]=1; rd_req[5]=1;
        rd_addr[27 +: 9]=3; rd_addr[36 +: 9]=4; rd_addr[45 +: 9]=5;
        #1;
        if (rd_grant[5:3] !== 3'b001) $fatal(1, "read priority mismatch");
        @(posedge clk); #1;
        $display("PASS M11.1 fixed-priority four-bank arbiter");
        $finish;
    end
endmodule
"""


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                     "Icarus Verilog is required")
class OrcusV2SramRTLTests(unittest.TestCase):
    def _compile(self, sim: Path, tb: Path) -> None:
        result = subprocess.run(
            ["iverilog", "-g2012", "-s", "tb", "-o", str(sim), str(RTL), str(tb)],
            cwd=ROOT, text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_four_bank_read_write_hold_and_independent_overlap(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(TB)
            self._compile(sim, tb)
            result = subprocess.run(["vvp", str(sim)], cwd=ROOT,
                                    text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS M11.1 fixed-priority four-bank arbiter", result.stdout)

    def test_same_address_collision_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(TB)
            self._compile(sim, tb)
            result = subprocess.run(["vvp", str(sim), "+COLLISION"], cwd=ROOT,
                                    text=True, capture_output=True, check=False)
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("same-address read/write collision is prohibited",
                          result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

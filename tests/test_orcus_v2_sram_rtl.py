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
    reg [3:0] wr_en = 0, rd_en = 0;
    reg [35:0] wr_addr = 0, rd_addr = 0;
    reg [127:0] wr_data = 0;
    wire [127:0] rd_data;
    orcus_v2_sram_kv dut(
        .clk(clk), .bank_wr_en(wr_en), .bank_wr_addr(wr_addr),
        .bank_wr_data(wr_data), .bank_rd_en(rd_en),
        .bank_rd_addr(rd_addr), .bank_rd_data(rd_data)
    );
    initial begin
        if ($test$plusargs("COLLISION")) begin
            @(negedge clk);
            wr_en[2] = 1; rd_en[2] = 1;
            wr_addr[18 +: 9] = 9'd7; rd_addr[18 +: 9] = 9'd7;
            wr_data[64 +: 32] = 32'hdeadbeef;
            @(posedge clk); #1;
            $fatal(1, "collision guard failed to trigger");
        end

        // Write a distinct word into the same row of all four banks.
        @(negedge clk);
        wr_en = 4'b1111;
        wr_addr[0 +: 9] = 9'd3; wr_addr[9 +: 9] = 9'd3;
        wr_addr[18 +: 9] = 9'd3; wr_addr[27 +: 9] = 9'd3;
        wr_data[0 +: 32] = 32'h01020304;
        wr_data[32 +: 32] = 32'h11121314;
        wr_data[64 +: 32] = 32'h21222324;
        wr_data[96 +: 32] = 32'h31323334;
        @(posedge clk); #1;

        // Synchronous reads on all banks.
        @(negedge clk);
        wr_en = 0; rd_en = 4'b1111;
        rd_addr[0 +: 9] = 9'd3; rd_addr[9 +: 9] = 9'd3;
        rd_addr[18 +: 9] = 9'd3; rd_addr[27 +: 9] = 9'd3;
        @(posedge clk); #1;
        if (rd_data[0 +: 32] !== 32'h01020304 ||
            rd_data[32 +: 32] !== 32'h11121314 ||
            rd_data[64 +: 32] !== 32'h21222324 ||
            rd_data[96 +: 32] !== 32'h31323334)
            $fatal(1, "four-bank synchronous read mismatch");

        // Read disabled: registered outputs hold.
        @(negedge clk);
        rd_en = 0; rd_addr[0 +: 9] = 9'd9;
        @(posedge clk); #1;
        if (rd_data[64 +: 32] !== 32'h21222324)
            $fatal(1, "read data did not hold");

        // Independent-address 1R1W overlap on bank 0.
        @(negedge clk);
        wr_en = 4'b0001; rd_en = 4'b0001;
        wr_addr[0 +: 9] = 9'd4; rd_addr[0 +: 9] = 9'd3;
        wr_data[0 +: 32] = 32'hcafef00d;
        @(posedge clk); #1;
        if (rd_data[0 +: 32] !== 32'h01020304)
            $fatal(1, "independent read/write overlap mismatch");
        @(negedge clk);
        wr_en = 0; rd_en = 4'b0001; rd_addr[0 +: 9] = 9'd4;
        @(posedge clk); #1;
        if (rd_data[0 +: 32] !== 32'hcafef00d)
            $fatal(1, "write/readback mismatch");

        $display("PASS M11.1 four-bank 8-KiB SRAM wrapper");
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
            self.assertIn("PASS M11.1 four-bank 8-KiB SRAM wrapper", result.stdout)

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

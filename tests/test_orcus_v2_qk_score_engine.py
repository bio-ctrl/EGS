# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Cycle-accurate Rev 1.5.2 QK_SCORE engine regression against the Python golden oracle."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import qk_score_int4

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_qk_score_engine.sv"


def pack_int4(values: tuple[int, ...]) -> int:
    return sum((value & 0xF) << (4 * index) for index, value in enumerate(values))


QUERY = (1, -2, 3, -4, 5, -6, 7, -8, 1, 2, 3, 4, 5, 6, 7, -8)
KEY_ROWS = tuple(
    tuple(((key * 3 + lane * 5 + 7) % 16) - 8 for lane in range(16))
    for key in range(256)
)
EXPECTED = qk_score_int4(QUERY, KEY_ROWS, feature_offset=5, feature_count=5, score_shift=1)


def build_tb() -> str:
    lines = [
        "    bank1[0] = 32'h%08x;" % (pack_int4(QUERY) & 0xFFFFFFFF),
        "    bank1[1] = 32'h%08x;" % ((pack_int4(QUERY) >> 32) & 0xFFFFFFFF),
        "    bank1[2] = 32'h00000001;",
    ]
    lines += [f"    key_rows[{i}] = 64'h{pack_int4(row):016x};" for i, row in enumerate(KEY_ROWS)]
    lines += [f"    expected[{i}] = 32'h{score & 0xFFFFFFFF:08x};" for i, score in enumerate(EXPECTED)]
    return TB.replace("/*BANK1_INIT*/", "\n".join(lines[:3])).replace(
        "/*KEY_INIT*/", "\n".join(lines[3:259])
    ).replace("/*EXPECTED_INIT*/", "\n".join(lines[259:]))


TB = r"""`timescale 1ns/1ps
module tb;
    reg clk=0; always #5 clk=~clk;
    reg rst=1, cmd_valid=0;
    wire cmd_ready, done, error;
    reg [319:0] descriptor=0;
    wire [15:0] completed_units;
    wire [11:0] rd_req; wire [107:0] rd_addr;
    wire [11:0] rd_grant=12'h008;
    reg [383:0] rd_client_data=0;
    wire [7:0] wr_req; wire [71:0] wr_addr; wire [255:0] wr_data;
    wire [7:0] wr_grant = wr_req[3] ? 8'h08 : 8'h00;

    wire krow_lock_req, krow_lock_release, krow_req;
    wire [7:0] krow_index;
    reg lock_active=0, krow_valid_q=0;
    reg [63:0] krow_data_q=0;
    wire krow_lock_grant = krow_lock_req && !lock_active;
    wire krow_ready = lock_active;
    wire krow_valid = krow_valid_q;
    wire [63:0] krow_data = krow_data_q;
    wire krow_range_valid=1'b1;

    reg [31:0] bank1 [0:511];
    reg [63:0] key_rows [0:255];
    reg [31:0] expected [0:255];
    integer cycle_count=0, start_cycle=0, elapsed=0, timeout=0, i;

    orcus_v2_qk_score_engine dut(
        .clk(clk),.rst(rst),.cmd_valid(cmd_valid),.cmd_ready(cmd_ready),
        .descriptor(descriptor),.done(done),.error(error),.completed_units(completed_units),
        .rd_req(rd_req),.rd_addr(rd_addr),.rd_grant(rd_grant),.rd_client_data(rd_client_data),
        .wr_req(wr_req),.wr_addr(wr_addr),.wr_data(wr_data),.wr_grant(wr_grant),
        .krow_lock_req(krow_lock_req),.krow_lock_grant(krow_lock_grant),
        .krow_lock_release(krow_lock_release),.krow_req(krow_req),.krow_index(krow_index),
        .krow_ready(krow_ready),.krow_valid(krow_valid),.krow_data(krow_data),
        .krow_range_valid(krow_range_valid)
    );

    always @(posedge clk) begin
        if (rst) begin
            cycle_count <= 0;
            rd_client_data <= 0;
            lock_active <= 0;
            krow_valid_q <= 0;
        end else begin
            cycle_count <= cycle_count + 1;
            rd_client_data <= 0;
            if (rd_req[3] && rd_grant[3])
                rd_client_data[96 +: 32] <= bank1[rd_addr[27 +: 9]];
            if (wr_req[3] && wr_grant[3])
                bank1[wr_addr[27 +: 9]] <= wr_data[96 +: 32];

            if (krow_lock_grant) lock_active <= 1;
            if (krow_lock_release) lock_active <= 0;
            krow_valid_q <= krow_req && krow_ready;
            if (krow_req && krow_ready)
                krow_data_q <= key_rows[krow_index];
        end
    end

    initial begin
        for (i=0;i<512;i=i+1) bank1[i]=0;
        for (i=0;i<256;i=i+1) begin key_rows[i]=0; expected[i]=0; end
        /*BANK1_INIT*/
        /*KEY_INIT*/
        /*EXPECTED_INIT*/

        descriptor=320'd0;
        descriptor[7:0]=8'h02; descriptor[15:8]=8'd2;
        descriptor[19:16]=4'h1; descriptor[35:20]=16'd256;
        descriptor[43:36]=8'h54; descriptor[44]=1'b1;
        descriptor[127:64]={2'b00,62'd2048};
        descriptor[191:128]={2'b00,62'd4096};
        descriptor[255:192]={2'b00,62'd2064};
        descriptor[319:256]={2'b00,62'd2056};

        repeat(3) @(posedge clk); @(negedge clk); rst=0;
        if (cmd_ready !== 1'b1) $fatal(1,"QK engine not ready after reset");
        cmd_valid=1;
        @(posedge clk); #1; cmd_valid=0;
        start_cycle=cycle_count;
        while(done !== 1'b1 && error !== 1'b1 && timeout<600) begin
            @(posedge clk); #1; timeout=timeout+1;
        end
        elapsed=cycle_count-start_cycle;
        if(error) $fatal(1,"QK engine rejected valid 256-key descriptor");
        if(done !== 1'b1) $fatal(1,"QK engine did not retire within 600 cycles");
        if(completed_units !== 16'd256)
            $fatal(1,"QK completed_units mismatch %0d",completed_units);
        if(lock_active !== 1'b0 || krow_lock_req || krow_lock_release)
            $fatal(1,"QK engine did not release K-row reservation");
        if(elapsed > 512)
            $fatal(1,"QK 256-key acceptance-to-retirement exceeded 512 cycles: %0d",elapsed);
        for(i=0;i<256;i=i+1) begin
            if(bank1[4+i] !== expected[i])
                $fatal(1,"QK score mismatch key=%0d got=%h expected=%h",i,bank1[4+i],expected[i]);
        end
        $display("QK_SCORE_CYCLES keys=256 cycles=%0d",elapsed);
        $display("PASS Rev 1.5.2 QK_SCORE 256-key golden and 512-cycle bound");
        $finish;
    end
endmodule
"""


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                     "Icarus Verilog is required")
class OrcusV2QKScoreEngineTests(unittest.TestCase):
    def test_qk_score_256_keys_matches_python_golden_within_512_cycles(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            tb_path, sim_path = temp_path / "tb.sv", temp_path / "sim.out"
            tb_path.write_text(build_tb())
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path), str(RTL), str(tb_path)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0,
                             compile_result.stdout + compile_result.stderr)
            run_result = subprocess.run(
                ["vvp", str(sim_path)], cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0,
                             run_result.stdout + run_result.stderr)
            self.assertIn("PASS Rev 1.5.2 QK_SCORE 256-key", run_result.stdout)
            print(run_result.stdout, end="")
            print(run_result.stdout, end="")

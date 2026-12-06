# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus tests for the first M11.1 four-bank SRAM wrapper."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_sram_kv.sv"

TB = r"""`timescale 1ns/1ps
module tb;
    reg clk = 0;
    always #5 clk = ~clk;
    reg rst = 1;
    reg [7:0] ext_wr_req = 0;
    reg [71:0] ext_wr_addr = 0;
    reg [255:0] ext_wr_data = 0;
    wire [7:0] ctrl_wr_req;
    wire [71:0] ctrl_wr_addr;
    wire [255:0] ctrl_wr_data;
    wire [7:0] wr_grant;
    wire [7:0] wr_req = ext_wr_req | ctrl_wr_req;
    wire [71:0] wr_addr = ext_wr_addr | ctrl_wr_addr;
    wire [255:0] wr_data = ext_wr_data | ctrl_wr_data;
    reg [11:0] ext_rd_req = 0;
    reg [107:0] ext_rd_addr = 0;
    wire [11:0] ctrl_rd_req;
    wire [107:0] ctrl_rd_addr;
    wire [11:0] rd_grant;
    wire [11:0] rd_req = ext_rd_req | ctrl_rd_req;
    wire [107:0] rd_addr = ext_rd_addr | ctrl_rd_addr;
    wire [383:0] rd_data;
    wire [3:0] collision_fault;
    wire [11:0] fault_client_id;
    wire [71:0] fault_address_bus;
    reg krow_lock_req = 0, krow_lock_release = 0, krow_req = 0;
    reg [7:0] krow_index = 0;
    wire krow_lock_grant, krow_ready, krow_valid;
    wire [63:0] krow_data;
    reg krow_lock_pending = 0;
    reg [7:0] krow_base_index = 0;
    reg [8:0] krow_count = 0;
    wire krow_range_valid;
    integer krow_intervening = 0;
    reg krow_grant_seen = 0;
    reg vrow_lock_req = 0, vrow_lock_release = 0, vrow_req = 0;
    reg [7:0] vrow_index = 0;
    wire vrow_lock_grant, vrow_ready, vrow_valid;
    wire [63:0] vrow_data;
    reg abort_append = 0;
    reg invalidate_token = 0;
    reg [7:0] invalidate_token_index = 0;
    reg append_valid = 0;
    wire append_ready, append_done;
    reg [7:0] append_index = 0;
    reg [63:0] append_k = 0, append_v = 0;
    reg prefix_req_valid = 0;
    wire prefix_req_ready, prefix_out_valid;
    reg [7:0] prefix_index = 0;
    reg prefix_half = 0;
    wire [31:0] prefix_k, prefix_v;

    orcus_v2_sram_kv dut(.clk(clk), .rst(rst), .wr_req(wr_req), .wr_addr(wr_addr),
        .wr_data(wr_data), .wr_grant(wr_grant), .rd_req(rd_req),
        .rd_addr(rd_addr), .rd_grant(rd_grant), .rd_client_data(rd_data),
        .collision_fault(collision_fault), .fault_client_id(fault_client_id),
        .fault_address_bus(fault_address_bus),
        .krow_lock_req(krow_lock_req), .krow_lock_release(krow_lock_release),
        .krow_req(krow_req), .krow_index(krow_index),
        .krow_lock_grant(krow_lock_grant), .krow_ready(krow_ready),
        .krow_valid(krow_valid), .krow_data(krow_data),
        .vrow_lock_req(vrow_lock_req), .vrow_lock_grant(vrow_lock_grant),
        .vrow_lock_release(vrow_lock_release), .vrow_req(vrow_req),
        .vrow_index(vrow_index), .vrow_ready(vrow_ready),
        .vrow_valid(vrow_valid), .vrow_data(vrow_data));
    orcus_v2_kv_append_prefix kv(.clk(clk), .rst(rst),
        .append_valid(append_valid), .append_ready(append_ready),
        .append_token_index(append_index), .abort_append(abort_append),
        .invalidate_token(invalidate_token), .invalidate_token_index(invalidate_token_index),
        .vrow_lock_pending(vrow_lock_req), .krow_lock_pending(krow_lock_pending),
        .krow_base_index(krow_base_index), .krow_count(krow_count),
        .krow_range_valid(krow_range_valid), .vrow_base_index(append_index),
        .vrow_count(9'd1), .vrow_range_valid(),
        .append_k_data(append_k),
        .append_v_data(append_v), .append_done(append_done),
        .prefix_req_valid(prefix_req_valid), .prefix_req_ready(prefix_req_ready),
        .prefix_token_index(prefix_index), .prefix_half(prefix_half),
        .prefix_out_valid(prefix_out_valid), .prefix_k_word(prefix_k),
        .prefix_v_word(prefix_v), .wr_req(ctrl_wr_req), .wr_addr(ctrl_wr_addr),
        .wr_data(ctrl_wr_data), .wr_grant(wr_grant), .rd_req(ctrl_rd_req),
        .rd_addr(ctrl_rd_addr), .rd_grant(rd_grant), .rd_client_data(rd_data));

    initial begin
        if ($test$plusargs("COLLISION")) begin
            @(negedge clk); rst=0;
            ext_wr_req[4]=1; ext_rd_req[6]=1;
            ext_wr_addr[36 +: 9]=9'd7; ext_rd_addr[54 +: 9]=9'd7;
            #1;
            if (collision_fault[2] !== 1'b1)
                $fatal(1, "collision_fault[2] did not assert");
            if (wr_grant[5:4] !== 2'b00 || rd_grant[8:6] !== 3'b000)
                $fatal(1, "colliding bank grants were not both suppressed");
            if (fault_client_id[8:6] !== 3'b000)
                $fatal(1, "collision client diagnostic mismatch: %h", fault_client_id[8:6]);
            if (fault_address_bus[53:36] !== {9'd7,9'd7})
                $fatal(1, "collision address diagnostic mismatch: %h", fault_address_bus[53:36]);
            @(posedge clk); #1;
            $display("PASS M11 collision fault and fail-closed grant suppression");
            $finish;
        end else if ($test$plusargs("ABORT_FIRST_BEAT")) begin
            @(negedge clk); rst=0;
            append_index=8'd9; append_k=64'h0102030405060708;
            append_v=64'h1112131415161718; append_valid=1;
            @(posedge clk); #1; append_valid=0;
            @(negedge clk); abort_append=1; #1;
            if (ctrl_wr_req[4] !== 1'b0 || ctrl_wr_req[6] !== 1'b0)
                $fatal(1, "abort did not mask both KV write clients");
            @(posedge clk); #1; abort_append=0; #1;
            if (append_ready !== 1'b1 || append_done !== 1'b0 || ctrl_wr_req[4] !== 1'b0 || ctrl_wr_req[6] !== 1'b0)
                $fatal(1, "abort did not return append controller to idle with write requests low");
            prefix_index=8'd9; prefix_req_valid=1; #1;
            if (prefix_req_ready !== 1'b0)
                $fatal(1, "aborted token incorrectly became prefix-readable");
            $display("PASS M11 KV append abort masking and invalid-token suppression");
            $finish;
        end else if ($test$plusargs("ABORT_BEAT1")) begin
            @(negedge clk); rst=0;
            append_index=8'd10; append_k=64'h2122232425262728;
            append_v=64'h3132333435363738; append_valid=1;
            @(posedge clk); #1; append_valid=0;
            @(posedge clk); #1; // beat zero granted; controller is on beat one
            @(negedge clk); abort_append=1; #1;
            if (ctrl_wr_req[4] !== 1'b0 || ctrl_wr_req[6] !== 1'b0)
                $fatal(1, "beat-one abort did not mask both KV write clients");
            @(posedge clk); #1; abort_append=0; #1;
            if (append_ready !== 1'b1 || append_done !== 1'b0 || ctrl_wr_req[4] !== 1'b0 || ctrl_wr_req[6] !== 1'b0)
                $fatal(1, "beat-one abort did not return append controller to idle with write requests low");
            prefix_index=8'd10; prefix_req_valid=1; #1;
            if (prefix_req_ready !== 1'b0)
                $fatal(1, "beat-one aborted token incorrectly became prefix-readable");
            $display("PASS M11 KV beat-one abort masking and invalid-token suppression");
            $finish;
        end
        repeat (2) @(posedge clk);
        @(negedge clk); rst=0;
        // Append one K/V token (two 32-bit words per plane).
        append_index=8'd5; append_k=64'h1122334455667788;
        append_v=64'h99aabbccddeeff00; append_valid=1;
        @(posedge clk); #1; append_valid=0;
        wait (append_done); #1;
        // The append controller must stop accepting new tokens while a K-row
        // reservation is pending, even before the SRAM grants exclusive access.
        @(negedge clk); krow_lock_pending=1; #1;
        if (append_ready !== 1'b0)
            $fatal(1, "KV append remained ready during pending K-row reservation");
        krow_lock_pending=0;

        // Commit a second token so the dedicated port can prove consecutive
        // atomic 64-bit row reads without dropping or reordering responses.
        @(negedge clk); append_index=8'd6;
        append_k=64'h8877665544332211; append_v=64'h0101010102020202;
        append_valid=1;
        @(posedge clk); #1; append_valid=0;
        wait (append_done); #1;
        // The KV metadata must authorize only fully committed in-range K rows.
        krow_base_index=8'd5; krow_count=9'd2; #1;
        if (krow_range_valid !== 1'b1)
            $fatal(1, "committed K-row span was not validated");
        krow_base_index=8'd5; krow_count=9'd3; #1;
        if (krow_range_valid !== 1'b0)
            $fatal(1, "K-row span included an uncommitted token but validated");
        krow_base_index=8'd255; krow_count=9'd2; #1;
        if (krow_range_valid !== 1'b0)
            $fatal(1, "out-of-range K-row span validated");
        krow_base_index=8'd5; krow_count=9'd2;

        // Exercise four-way Bank-2 read arbitration under three continuously
        // asserted legacy readers. The K-row reservation must win within
        // three intervening successful legacy read grants.
        @(negedge clk);
        ext_rd_req[6]=1; ext_rd_req[7]=1; ext_rd_req[8]=1;
        ext_wr_req[4]=1; ext_wr_addr[36 +: 9]=9'd30;
        krow_lock_req=1; krow_grant_seen=0; krow_intervening=0;
        for (integer k=0; k<4; k=k+1) begin
            #1;
            if (!krow_grant_seen) begin
                if (krow_lock_grant) begin
                    @(posedge clk); #1; krow_grant_seen=1;
                end else begin
                    if (|rd_grant[8:6]) krow_intervening=krow_intervening+1;
                    if (wr_grant[5:4] !== 2'b00)
                        $fatal(1, "Bank-2 write was not blocked while K-row lock pending");
                    @(posedge clk); #1;
                end
            end
        end
        if (!krow_grant_seen || krow_intervening > 3 || krow_ready !== 1'b1)
            $fatal(1, "K-row lock fairness/ready failure intervening=%0d grant=%b ready=%b",
                krow_intervening,krow_grant_seen,krow_ready);
        krow_lock_req=0;
        #1;
        if (wr_grant[5:4] !== 2'b00 || rd_grant[8:6] !== 3'b000)
            $fatal(1, "legacy Bank-2 clients were not backpressured during K-row lock");

        @(negedge clk); krow_index=8'd5; krow_req=1;
        @(posedge clk); #1;
        if (krow_valid !== 1'b1 || krow_data !== 64'h1122334455667788)
            $fatal(1, "atomic K-row read mismatch token5 valid=%b data=%h",krow_valid,krow_data);
        @(negedge clk); krow_index=8'd6;
        @(posedge clk); #1;
        if (krow_valid !== 1'b1 || krow_data !== 64'h8877665544332211)
            $fatal(1, "back-to-back K-row read mismatch token6 valid=%b data=%h",krow_valid,krow_data);
        @(negedge clk); krow_req=0; ext_rd_req[8:6]=0; ext_wr_req[4]=0;
        krow_lock_release=1;
        @(posedge clk); #1; krow_lock_release=0;
        if (krow_ready !== 1'b0)
            $fatal(1, "K-row reservation did not release");

        // Reserve Bank 3 and atomically read both V words for token 5.
        @(negedge clk); vrow_index=8'd5; vrow_lock_req=1;
        #1;
        if (vrow_lock_grant !== 1'b1)
            $fatal(1, "idle Bank-3 V-row reservation was not granted");
        @(posedge clk); #1; vrow_lock_req=0;
        if (vrow_ready !== 1'b1)
            $fatal(1, "V-row interface did not enter reserved state");
        ext_wr_req[6]=1; ext_rd_req[9]=1;
        #1;
        if (wr_grant[7:6] !== 2'b00 || rd_grant[11:9] !== 3'b000)
            $fatal(1, "legacy Bank-3 clients were not backpressured during V-row lock");
        @(negedge clk); vrow_req=1;
        @(posedge clk); #1; vrow_req=0;
        if (vrow_valid !== 1'b1 || vrow_data !== 64'h99AABBCCDDEEFF00)
            $fatal(1, "atomic V-row read mismatch valid=%b data=%h",vrow_valid,vrow_data);
        @(negedge clk); ext_wr_req[6]=0; ext_rd_req[9]=0; vrow_lock_release=1;
        @(posedge clk); #1; vrow_lock_release=0;
        if (vrow_ready !== 1'b0)
            $fatal(1, "V-row reservation did not release");
        // Read lower 32-bit word from both K and V planes.
        @(negedge clk); prefix_index=8'd5; prefix_half=0; prefix_req_valid=1;
        @(posedge clk); #1; prefix_req_valid=0;
        wait (prefix_out_valid); #1;
        if (prefix_k !== 32'h55667788 || prefix_v !== 32'hDDEEFF00)
            $fatal(1, "KV prefix low-word mismatch K=%h V=%h", prefix_k, prefix_v);
        // Read upper 32-bit word from both planes.
        @(negedge clk); prefix_half=1; prefix_req_valid=1;
        @(posedge clk); #1; prefix_req_valid=0;
        wait (prefix_out_valid); #1;
        if (prefix_k !== 32'h11223344 || prefix_v !== 32'h99AABBCC)
            $fatal(1, "KV prefix high-word mismatch K=%h V=%h", prefix_k, prefix_v);
        @(negedge clk); invalidate_token_index=8'd5; invalidate_token=1;
        @(posedge clk); #1; invalidate_token=0;
        prefix_index=8'd5; prefix_req_valid=1; #1;
        if (prefix_req_ready !== 1'b0)
            $fatal(1, "explicitly invalidated token remained prefix-readable");
        prefix_req_valid=0;
        // Bank 0 write RR begins at client 0 after reset; then rotates to client 1.
        @(negedge clk);
        ext_wr_req[0]=1; ext_wr_req[1]=1;
        ext_wr_addr[0 +: 9]=4; ext_wr_addr[9 +: 9]=5;
        ext_wr_data[0 +: 32]=32'hcafef00d; ext_wr_data[32 +: 32]=32'hbad0bad0;
        #1;
        if (wr_grant[1:0] !== 2'b01) $fatal(1, "write priority mismatch");
        @(posedge clk); #1;
        #1;
        if (wr_grant[1:0] !== 2'b10) $fatal(1, "write RR did not rotate to client 1");
        @(posedge clk); #1; ext_wr_req=0;
        // Bank 1 read RR rotates compute -> prefix -> DMA under contention.
        @(negedge clk);
        ext_rd_req[3]=1; ext_rd_req[4]=1; ext_rd_req[5]=1;
        ext_rd_addr[27 +: 9]=3; ext_rd_addr[36 +: 9]=4; ext_rd_addr[45 +: 9]=5;
        #1;
        if (rd_grant[5:3] !== 3'b001) $fatal(1, "read priority mismatch");
        @(posedge clk); #1;
        if (rd_grant[5:3] !== 3'b010) $fatal(1, "read RR did not rotate to client 1");
        @(posedge clk); #1;
        if (rd_grant[5:3] !== 3'b100) $fatal(1, "read RR did not rotate to client 2");
        @(posedge clk); #1;
        $display("PASS M11 round-robin arbiter and KV append/prefix controller");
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
            self.assertIn("PASS M11 round-robin arbiter and KV append/prefix controller", result.stdout)

    def test_abort_masks_append_and_invalidates_token(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(TB)
            self._compile(sim, tb)
            result = subprocess.run(["vvp", str(sim), "+ABORT_FIRST_BEAT"], cwd=ROOT,
                                    text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS M11 KV append abort masking and invalid-token suppression",
                          result.stdout)

    def test_abort_during_second_append_beat(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(TB)
            self._compile(sim, tb)
            result = subprocess.run(["vvp", str(sim), "+ABORT_BEAT1"], cwd=ROOT,
                                    text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS M11 KV beat-one abort masking and invalid-token suppression",
                          result.stdout)

    def test_same_address_collision_exports_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(TB)
            self._compile(sim, tb)
            result = subprocess.run(["vvp", str(sim), "+COLLISION"], cwd=ROOT,
                                    text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS M11 collision fault and fail-closed grant suppression",
                          result.stdout)


if __name__ == "__main__":
    unittest.main()

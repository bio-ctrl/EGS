# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus regression for the M11 Revision 1.5 320-bit descriptor queue."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_descriptor_queue.sv"

TB = r"""`timescale 1ns/1ps
module tb;
    reg clk = 0;
    always #5 clk = ~clk;
    reg rst = 1, flush = 0;
    reg host_valid = 0;
    wire host_ready;
    reg [319:0] host_descriptor = 0;
    wire host_error;
    wire command_valid;
    reg command_ready = 0;
    wire [319:0] command_descriptor;
    wire [2:0] occupancy;

    orcus_v2_descriptor_queue dut(
        .clk(clk), .rst(rst), .flush(flush), .host_valid(host_valid),
        .host_ready(host_ready), .host_descriptor(host_descriptor),
        .host_error(host_error), .command_valid(command_valid),
        .command_ready(command_ready), .command_descriptor(command_descriptor),
        .occupancy(occupancy)
    );

    function [319:0] make_desc;
        input [7:0] op;
        input [3:0] mask;
        input [15:0] len;
        input [7:0] arg0;
        input arg1;
        input [15:0] tag;
        input [63:0] s0, s1, s2, s3;
        reg [319:0] d;
        begin
            d = 320'd0;
            d[7:0] = op; d[15:8] = 8'd2; d[19:16] = mask;
            d[35:20] = len; d[43:36] = arg0; d[44] = arg1;
            d[60:45] = tag;
            d[127:64] = s0; d[191:128] = s1;
            d[255:192] = s2; d[319:256] = s3;
            make_desc = d;
        end
    endfunction

    task send_desc;
        input [319:0] d;
        input integer should_accept;
        begin
            @(negedge clk); host_descriptor = d; host_valid = 1;
            if (host_ready !== 1'b1) $fatal(1, "host unexpectedly not ready");
            @(posedge clk); #1;
            if (should_accept) begin
                if (host_error !== 1'b0 || occupancy !== 3'd1 || command_valid !== 1'b1)
                    $fatal(1, "valid descriptor not enqueued op=%h error=%b occupancy=%d semantic=%b known=%b tile=%h arg0=%0d arg1=%b len=%0d addr0=%0d addr1=%0d addr2=%0d bpack=%0d bctx=%0d bout=%0d span0=%b span1=%b span2=%b span_overlap=%b",
                        d[7:0],host_error,occupancy,dut.semantic_valid,dut.opcode_known,
                        dut.tile_mask,dut.op_arg0,dut.op_arg1,dut.length,dut.addr0,dut.addr1,dut.addr2,
                        dut.bytes_packed_int4,dut.bytes_context_values,dut.bytes_context_output,
                        dut.local_span(dut.addr0,dut.bytes_packed_int4,14'd2048,14'd4096),
                        dut.local_span(dut.addr1,dut.bytes_context_values,14'd6144,14'd8192),
                        dut.local_span(dut.addr2,dut.bytes_context_output,14'd2048,14'd4096),
                        dut.spans_overlap(dut.addr0,dut.bytes_packed_int4,dut.addr2,dut.bytes_context_output));
                if (command_descriptor !== d)
                    $fatal(1, "queued descriptor was not preserved atomically");
            end else begin
                if (host_error !== 1'b1 || occupancy !== 3'd0 || command_valid !== 1'b0)
                    $fatal(1, "invalid descriptor was not rejected fail-closed op=%h", d[7:0]);
            end
            host_valid = 0;
            if (should_accept) begin
                @(negedge clk); command_ready = 1;
                @(posedge clk); #1; command_ready = 0;
                if (occupancy !== 3'd0) $fatal(1, "queue pop did not retire entry");
            end
        end
    endtask

    initial begin
        repeat (2) @(posedge clk);
        @(negedge clk); rst = 0;

        // All eight normative opcode layouts.
        send_desc(make_desc(8'h01,4'hf,16'd144,0,0,16'h0001,
            {2'b01,62'h1000},{2'b00,62'd0},0,0),1);
        send_desc(make_desc(8'h02,4'hf,16'd2,0,0,16'h0002,
            {2'b00,62'd0},{2'b00,62'd3500},{2'b00,62'd4000},0),1);
        // Rev 1.5.2 QK_SCORE: 5-feature slice beginning at feature 5.
        // Rev 1.5.7 fused QK_SCORE -> SOFTMAX: no Bank-1 score vector.
        send_desc(make_desc(8'h0E,4'h1,16'd256,8'h54,1,16'h1570,
            {2'b00,62'd2048},{2'b00,62'd4096},{2'b00,62'd2080},{2'b00,62'd2056}),1);
        send_desc(make_desc(8'h02,4'h1,16'd2,8'h54,1,16'h0021,
            {2'b00,62'd2048},{2'b00,62'd4096},{2'b00,62'd2064},{2'b00,62'd2056}),1);
        send_desc(make_desc(8'h03,4'h1,16'd4,8'd2,1,16'h0003,
            {2'b00,62'd3500},0,0,0),1);
        send_desc(make_desc(8'h04,0,16'd256,0,0,16'h0004,
            {2'b00,62'd2048},{2'b00,62'd3072},{2'b00,62'd3104},0),1);
        send_desc(make_desc(8'h05,0,16'd256,0,0,16'h0005,
            {2'b00,62'd2048},{2'b00,62'd2176},{2'b00,62'd3968},0),1);
        send_desc(make_desc(8'h06,0,16'd2,8'd7,0,16'h0006,
            {2'b00,62'd4000},{2'b00,62'd4008},0,0),1);
        send_desc(make_desc(8'h07,0,16'd1,8'd7,1,16'h0007,
            {2'b00,62'd4088},{2'b00,62'd4092},0,0),1);
        send_desc(make_desc(8'h08,0,16'd2,0,0,16'h0008,
            {2'b00,62'd4088},{2'b01,62'h4000},0,0),1);
        // Rev 1.5 post-processing descriptor contracts.
        send_desc(make_desc(8'h09,0,16'd16,0,0,16'h0009,
            {2'b00,62'd2048},{2'b00,62'd2112},{2'b00,62'd2128},0),1);
        send_desc(make_desc(8'h0A,0,16'd16,0,0,16'h000A,
            {2'b00,62'd2048},{2'b00,62'd2056},{2'b00,62'd2064},0),1);
        send_desc(make_desc(8'h0B,0,16'd10,8'd4,0,16'h000B,
            {2'b00,62'd2048},{2'b00,62'd6144},{2'b00,62'd2056},0),1);

        // Rev 1.5.2: op_arg1 is feature-offset bit 0; flags[2:0] are bits [3:1].
        send_desc(make_desc(8'h0B,0,16'd1,8'd4,1,16'h000C,
            {2'b00,62'd2048},{2'b00,62'd6144},{2'b00,62'd2056},0),1);
        begin : feature_offset_cases
            reg [319:0] d;
            // Offset 6 + four features = 10: valid nonzero descriptor flags.
            d = make_desc(8'h0B,0,16'd1,8'd4,0,16'h000D,
                {2'b00,62'd2048},{2'b00,62'd6144},{2'b00,62'd2056},0);
            d[63:61] = 3'b011; send_desc(d,1);
            // Offset 15 + one feature = 16: highest valid slice.
            d = make_desc(8'h0B,0,16'd1,8'd1,1,16'h000E,
                {2'b00,62'd2048},{2'b00,62'd6144},{2'b00,62'd2056},0);
            d[63:61] = 3'b111; send_desc(d,1);
        end

        // Fail-closed schema, address-space, alignment, span and overlap cases.
        begin : invalid_cases
            reg [319:0] d;
            d = make_desc(8'h01,4'hf,16'd1,0,0,16'h0010,
                {2'b01,62'h1000},{2'b00,62'd0},0,0);
            d[15:8] = 8'd1; send_desc(d,0);
            d = make_desc(8'h01,4'hf,16'd1,0,0,16'h0011,
                {2'b01,62'h1000},{2'b00,62'd0},0,0);
            d[61] = 1'b1; send_desc(d,0);
            send_desc(make_desc(8'h01,4'hf,16'd1,0,0,16'h0012,
                {2'b10,62'h1000},{2'b00,62'd0},0,0),0);
            send_desc(make_desc(8'h01,4'hf,16'd1,0,0,16'h0013,
                {2'b01,62'h1001},{2'b00,62'd0},0,0),0);
            send_desc(make_desc(8'h01,4'hf,16'd145,0,0,16'h0014,
                {2'b01,62'h1000},{2'b00,62'd0},0,0),0);
            send_desc(make_desc(8'h02,4'hf,16'd2,0,0,16'h0015,
                {2'b00,62'd0},{2'b00,62'd2048},{2'b00,62'd2056},0),0);
            // QK_SCORE rejects feature overflow, misaligned K rows, and output/control aliasing.
            // Fused stream rejects Bank-1 output outside the 1-KiB working allocation and query/output overlap.
            send_desc(make_desc(8'h0E,4'h1,16'd256,8'h54,1,16'h1571,
                {2'b00,62'd2048},{2'b00,62'd4096},{2'b00,62'd3000},{2'b00,62'd2056}),0);
            send_desc(make_desc(8'h0E,4'h1,16'd10,8'h54,1,16'h1572,
                {2'b00,62'd2048},{2'b00,62'd4096},{2'b00,62'd2048},{2'b00,62'd2056}),0);
            send_desc(make_desc(8'h02,4'h1,16'd2,8'hF1,1,16'h0022,
                {2'b00,62'd2048},{2'b00,62'd4096},{2'b00,62'd2064},{2'b00,62'd2056}),0);
            send_desc(make_desc(8'h02,4'h1,16'd2,8'h54,1,16'h0023,
                {2'b00,62'd2048},{2'b00,62'd4100},{2'b00,62'd2064},{2'b00,62'd2056}),0);
            send_desc(make_desc(8'h02,4'h1,16'd2,8'h54,1,16'h0024,
                {2'b00,62'd2048},{2'b00,62'd4096},{2'b00,62'd2064},{2'b00,62'd2064}),0);
            send_desc(make_desc(8'h08,0,16'd1,0,0,16'h0016,
                {2'b00,62'd2048},{2'b10,62'h4000},0,0),0);
            send_desc(make_desc(8'h08,0,16'd1,0,0,16'h0017,
                {2'b00,62'd4096},{2'b01,62'h4000},0,0),0);
            // Offset 15 + two features exceeds the 16-feature vector.
            d = make_desc(8'h0B,0,16'd1,8'd2,1,16'h0019,
                {2'b00,62'd2048},{2'b00,62'd6144},{2'b00,62'd2056},0);
            d[63:61] = 3'b111; send_desc(d,0);
            // Descriptor flags remain reserved-zero for every opcode except 0x0B.
            d = make_desc(8'h09,0,16'd1,8'd0,0,16'h001A,
                {2'b00,62'd2048},{2'b00,62'd2112},{2'b00,62'd2128},0);
            d[61] = 1'b1; send_desc(d,0);
            // A 4-byte-aligned half-row address is invalid for atomic V-row reads.
            send_desc(make_desc(8'h0B,0,16'd1,8'd1,0,16'h0018,
                {2'b00,62'd2048},{2'b00,62'd6148},{2'b00,62'd2056},0),0);
        end
        // Queue flush is the sequencer's sticky-ERROR cancellation mechanism.
        @(negedge clk);
        host_descriptor=make_desc(8'h01,4'h1,16'd1,0,0,16'h0020,
            {2'b01,62'h1000},{2'b00,62'd0},0,0);
        host_valid=1;
        @(posedge clk); #1; host_valid=0;
        if(occupancy !== 3'd1 || command_valid !== 1'b1)
            $fatal(1, "flush setup descriptor was not enqueued");
        @(negedge clk); flush=1;
        @(posedge clk); #1; flush=0;
        if(occupancy !== 3'd0 || command_valid !== 1'b0)
            $fatal(1, "ERROR flush did not discard queued descriptors");
        $display("PASS M11 Rev 1.5 320-bit descriptor queue validation and atomic FIFO");
        $finish;
    end
endmodule
"""


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                     "Icarus Verilog is required")
class OrcusV2DescriptorQueueRTLTests(unittest.TestCase):
    def test_descriptor_v2_queue_accepts_all_opcodes_and_rejects_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(TB)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim), str(RTL), str(tb)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0,
                             compile_result.stdout + compile_result.stderr)
            result = subprocess.run(
                ["vvp", str(sim)], cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS M11 Rev 1.5 320-bit descriptor queue validation and atomic FIFO",
                          result.stdout)


if __name__ == "__main__":
    unittest.main()

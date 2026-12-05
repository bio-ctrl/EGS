# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Standalone Icarus/Python-golden regressions for the M11 Rev 1.3 sequencer."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import encode_descriptor_v2, decode_descriptor_v2

ROOT = Path(__file__).resolve().parents[1]
SEQ = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_sequencer.sv"
QUEUE = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_descriptor_queue.sv"

TB = r"""`timescale 1ns/1ps
module tb;
    reg clk=0; always #5 clk=~clk;
    reg rst=1;
    reg host_valid=0;
    wire host_ready, host_error;
    reg [319:0] host_descriptor=0;
    reg engine_ready=1, engine_done=0, engine_error=0;
    reg [15:0] engine_completed_units=1;
    reg [3:0] collision_fault=0;
    reg [11:0] fault_client_id=0;
    reg [71:0] fault_address_bus=0;
    wire [319:0] engine_descriptor;
    wire weight_load_req, compute_req, ring_transfer_req, softmax_req;
    wire rmsnorm_req, kv_append_req, kv_prefix_req, output_writeback_req;
    wire completion_valid;
    reg completion_ready=0;
    wire [63:0] completion_record;
    wire fault_valid;
    wire [3:0] fault_code;
    wire [7:0] fault_opcode;
    wire [10:0] fault_global_word_addr;
    wire [1:0] fault_bank;
    wire [2:0] fault_client;
    wire [3:0] state_debug;
    wire any_req = weight_load_req | compute_req | ring_transfer_req |
                   softmax_req | rmsnorm_req | kv_append_req |
                   kv_prefix_req | output_writeback_req;

    orcus_v2_sequencer dut(
        .clk(clk), .rst(rst),
        .host_valid(host_valid), .host_ready(host_ready),
        .host_descriptor(host_descriptor), .host_error(host_error),
        .engine_descriptor(engine_descriptor),
        .weight_load_req(weight_load_req), .weight_load_ready(engine_ready),
        .weight_load_done(engine_done), .weight_load_error(engine_error),
        .compute_req(compute_req), .compute_ready(engine_ready),
        .compute_done(engine_done), .compute_error(engine_error),
        .ring_transfer_req(ring_transfer_req), .ring_transfer_ready(engine_ready),
        .ring_transfer_done(engine_done), .ring_transfer_error(engine_error),
        .softmax_req(softmax_req), .softmax_ready(engine_ready),
        .softmax_done(engine_done), .softmax_error(engine_error),
        .rmsnorm_req(rmsnorm_req), .rmsnorm_ready(engine_ready),
        .rmsnorm_done(engine_done), .rmsnorm_error(engine_error),
        .kv_append_req(kv_append_req), .kv_append_ready(engine_ready),
        .kv_append_done(engine_done), .kv_append_error(engine_error),
        .kv_prefix_req(kv_prefix_req), .kv_prefix_ready(engine_ready),
        .kv_prefix_done(engine_done), .kv_prefix_error(engine_error),
        .output_writeback_req(output_writeback_req),
        .output_writeback_ready(engine_ready),
        .output_writeback_done(engine_done),
        .output_writeback_error(engine_error),
        .engine_completed_units(engine_completed_units),
        .collision_fault(collision_fault), .fault_client_id(fault_client_id),
        .fault_address_bus(fault_address_bus),
        .completion_valid(completion_valid), .completion_ready(completion_ready),
        .completion_record(completion_record), .fault_valid(fault_valid),
        .fault_code(fault_code), .fault_opcode(fault_opcode),
        .fault_global_word_addr(fault_global_word_addr), .fault_bank(fault_bank),
        .fault_client(fault_client), .state_debug(state_debug)
    );

    function [319:0] make_desc;
        input [7:0] op;
        input [3:0] mask;
        input [15:0] len;
        input [7:0] arg0;
        input arg1;
        input [15:0] tag;
        input [63:0] s0,s1,s2,s3;
        reg [319:0] d;
        begin
            d=320'd0; d[7:0]=op; d[15:8]=8'd2; d[19:16]=mask;
            d[35:20]=len; d[43:36]=arg0; d[44]=arg1; d[60:45]=tag;
            d[127:64]=s0; d[191:128]=s1; d[255:192]=s2; d[319:256]=s3;
            make_desc=d;
        end
    endfunction

    task submit;
        input [319:0] d;
        begin
            @(negedge clk); host_descriptor=d; host_valid=1;
            if(host_ready!==1'b1) $fatal(1,"host not ready before submission");
            @(posedge clk); #1; host_valid=0;
        end
    endtask

    task run_normal;
        input [7:0] op;
        input [319:0] d;
        input [15:0] tag;
        input [15:0] len;
        begin
            submit(d);
            wait(any_req===1'b1);
            case(op)
                8'h01: if(!weight_load_req) $fatal(1,"wrong engine selected for 01");
                8'h02: if(!compute_req) $fatal(1,"wrong engine selected for 02");
                8'h03: if(!ring_transfer_req) $fatal(1,"wrong engine selected for 03");
                8'h04: if(!softmax_req) $fatal(1,"wrong engine selected for 04");
                8'h05: if(!rmsnorm_req) $fatal(1,"wrong engine selected for 05");
                8'h06: if(!kv_append_req) $fatal(1,"wrong engine selected for 06");
                8'h07: if(!kv_prefix_req) $fatal(1,"wrong engine selected for 07");
                8'h08: if(!output_writeback_req) $fatal(1,"wrong engine selected for 08");
                default: $fatal(1,"invalid test opcode");
            endcase
            @(posedge clk); #1; // engine accepts request on this edge
            engine_done=1;
            @(posedge clk); #1; engine_done=0;
            wait(completion_valid===1'b1); #1;
            if(completion_record[15:0]!==tag ||
               completion_record[23:16]!==op ||
               completion_record[25:24]!==2'd0 ||
               completion_record[31:26]!==6'd0 ||
               completion_record[47:32]!==len)
                $fatal(1,"bad success completion op=%h record=%h",op,completion_record);
            @(negedge clk); completion_ready=1;
            @(posedge clk); #1; completion_ready=0;
            wait(state_debug==4'd1);
        end
    endtask

    initial begin
        repeat(2) @(posedge clk);
        @(negedge clk); rst=0;
        wait(state_debug==4'd1);

        run_normal(8'h01,make_desc(8'h01,4'h1,16'd1,0,0,16'h1101,
            {2'b01,62'h1000},{2'b00,62'd0},0,0),16'h1101,16'd1);
        run_normal(8'h02,make_desc(8'h02,4'h1,16'd1,0,0,16'h1102,
            {2'b00,62'd0},{2'b00,62'd2048},{2'b00,62'd2064},0),16'h1102,16'd1);
        run_normal(8'h03,make_desc(8'h03,4'h1,16'd1,8'd2,0,16'h1103,
            {2'b00,62'd2048},0,0,0),16'h1103,16'd1);
        run_normal(8'h04,make_desc(8'h04,0,16'd1,0,0,16'h1104,
            {2'b00,62'd2048},{2'b00,62'd2052},{2'b00,62'd2056},0),16'h1104,16'd1);
        run_normal(8'h05,make_desc(8'h05,0,16'd1,0,0,16'h1105,
            {2'b00,62'd2048},{2'b00,62'd2052},{2'b00,62'd2056},0),16'h1105,16'd1);
        run_normal(8'h06,make_desc(8'h06,0,16'd2,8'd3,0,16'h1106,
            {2'b00,62'd2048},{2'b00,62'd2056},0,0),16'h1106,16'd2);
        run_normal(8'h07,make_desc(8'h07,0,16'd1,8'd3,1,16'h1107,
            {2'b00,62'd2048},{2'b00,62'd2052},0,0),16'h1107,16'd1);
        run_normal(8'h08,make_desc(8'h08,0,16'd1,0,0,16'h1108,
            {2'b00,62'd2048},{2'b01,62'h4000},0,0),16'h1108,16'd1);

        // Watchdog timeout: COMPUTE class is exactly 512 active execution edges.
        submit(make_desc(8'h02,4'h1,16'd1,0,0,16'h2202,
            {2'b00,62'd0},{2'b00,62'd2048},{2'b00,62'd2064},0));
        wait(compute_req===1'b1);
        @(posedge clk); #1; // request accepted, watchdog starts at zero
        repeat(512) @(posedge clk);
        #1;
        if(state_debug!==4'd8 || !fault_valid || fault_code!==4'h2 ||
           fault_opcode!==8'h02)
            $fatal(1,"watchdog did not enter sticky ERROR with timeout diagnostics");
        wait(completion_valid===1'b1); #1;
        if(completion_record[25:24]!==2'd2 || completion_record[31:26]!==6'd2 ||
           completion_record[23:16]!==8'h02)
            $fatal(1,"timeout completion record mismatch %h",completion_record);

        // Reset must clear sticky ERROR, diagnostics and queue/control validity.
        @(negedge clk); rst=1;
        @(posedge clk); #1; rst=0;
        @(posedge clk); #1;
        if(state_debug!==4'd1 || fault_valid!==1'b0 || host_ready!==1'b1)
            $fatal(1,"reset did not recover sequencer from timeout");

        // Collision preemption selects lowest asserted bank and captures
        // the packed Rev 1.2 client/address sideband atomically.
        submit(make_desc(8'h02,4'h1,16'd1,0,0,16'h3302,
            {2'b00,62'd0},{2'b00,62'd2048},{2'b00,62'd2064},0));
        wait(compute_req===1'b1);
        @(posedge clk); #1;
        collision_fault=4'b0101; // banks 0 and 2 simultaneously; bank 0 wins
        fault_client_id[2:0]=3'b101;
        fault_address_bus[17:0]={9'd7,9'd7};
        @(posedge clk); #1; collision_fault=0;
        if(state_debug!==4'd8 || !fault_valid || fault_code!==4'h1 ||
           fault_opcode!==8'h02 || fault_bank!==2'd0 ||
           fault_client!==3'b101 || fault_global_word_addr!==11'd7)
            $fatal(1,"collision first-fault capture mismatch");
        wait(completion_valid===1'b1); #1;
        if(completion_record[25:24]!==2'd2 || completion_record[31:26]!==6'd1 ||
           completion_record[63:61]!==3'b101 ||
           completion_record[60:59]!==2'd0 ||
           completion_record[58:48]!==11'd7)
            $fatal(1,"collision completion record mismatch %h",completion_record);

        @(negedge clk); rst=1;
        @(posedge clk); #1; rst=0;
        @(posedge clk); #1;
        if(state_debug!==4'd1 || fault_valid!==1'b0 || fault_code!==0)
            $fatal(1,"reset did not recover sequencer from collision ERROR");

        $display("PASS M11 Rev 1.3 autonomous sequencer: opcodes 01-08, timeout, collision and reset");
        $finish;
    end
endmodule
"""


class OrcusV2SequencerTests(unittest.TestCase):
    def test_python_golden_sequencer_descriptor_vectors(self) -> None:
        vectors = [
            (0x01, 1, 1, ((1, 0x1000), (0, 0), (0, 0), (0, 0))),
            (0x02, 1, 1, ((0, 0), (0, 2048), (0, 2064), (0, 0))),
            (0x03, 1, 1, ((0, 2048), (0, 0), (0, 0), (0, 0))),
            (0x04, 0, 1, ((0, 2048), (0, 2052), (0, 2056), (0, 0))),
            (0x05, 0, 1, ((0, 2048), (0, 2052), (0, 2056), (0, 0))),
            (0x06, 0, 2, ((0, 2048), (0, 2056), (0, 0), (0, 0))),
            (0x07, 0, 1, ((0, 2048), (0, 2052), (0, 0), (0, 0))),
            (0x08, 0, 1, ((0, 2048), (1, 0x4000), (0, 0), (0, 0))),
        ]
        for opcode, mask, length, slots in vectors:
            word = encode_descriptor_v2(opcode, mask, length, slots,
                                        op_arg0=2 if opcode == 0x03 else 0,
                                        op_arg1=0, descriptor_tag=0x5151)
            decoded = decode_descriptor_v2(word)
            self.assertEqual(decoded["opcode"], opcode)
            self.assertEqual(decoded["length"], length)
            self.assertEqual(decoded["slots"], slots)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                         "Icarus Verilog is required")
    def test_autonomous_sequencer_opcodes_watchdog_collision_and_reset(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(TB)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim),
                 str(QUEUE), str(SEQ), str(tb)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0,
                             compile_result.stdout + compile_result.stderr)
            result = subprocess.run(
                ["vvp", str(sim)], cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS M11 Rev 1.3 autonomous sequencer", result.stdout)


if __name__ == "__main__":
    unittest.main()

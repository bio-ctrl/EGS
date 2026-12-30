# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus top-level assembly smoke test and initialization-only host-boundary check."""
from __future__ import annotations
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from orcus.orcus_v2_golden import encode_descriptor_v2, pack_int4, qk_score_int4

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2"
SOURCES = [
    RTL / "orcus_v2_compute_array.sv",
    RTL / "orcus_v2_sram_kv.sv",
    RTL / "orcus_v2_descriptor_queue.sv",
    RTL / "orcus_v2_sequencer.sv",
    RTL / "orcus_v2_dma_engine.sv",
    RTL / "orcus_v2_compute_engine.sv",
    RTL / "orcus_v2_qk_score_engine.sv",
    RTL / "orcus_v2_vector_units.sv",
    RTL / "orcus_v2_vector_wrapper.sv",
    RTL / "orcus_v2_ring_bridge.sv",
    RTL / "orcus_v2_ring_sram_stager.sv",
    RTL / "orcus_v2_activation_ring.sv",
    RTL / "orcus_v2_kv_engine.sv",
    RTL / "orcus_v2_postprocess_engine.sv",
    RTL / "orcus_v2_top.sv",
]


TB = r"""module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1;
  reg host_valid=0; wire host_ready; reg [319:0] host_descriptor=0; wire host_error;
  reg init_enable=0, init_valid=0; wire init_ready;
  reg [10:0] init_global_word_addr=0; reg [31:0] init_data=0;

  wire dma_ar_valid; reg dma_ar_ready=1; wire [61:0] dma_ar_addr; wire [4:0] dma_ar_burst_words;
  reg dma_r_valid=0; wire dma_r_ready; reg [31:0] dma_r_data=0; reg dma_r_last=0; reg dma_r_error=0;
  wire dma_aw_valid; reg dma_aw_ready=1; wire [61:0] dma_aw_addr; wire [4:0] dma_aw_burst_words;
  wire dma_w_valid; reg dma_w_ready=1; wire [31:0] dma_w_data; wire dma_w_last;
  reg dma_b_valid=0; wire dma_b_ready; reg dma_b_error=0;

  wire completion_valid; reg completion_ready=0; wire [63:0] completion_record;
  wire fault_valid; wire [3:0] fault_code; wire [7:0] fault_opcode;
  wire [10:0] fault_global_word_addr; wire [1:0] fault_bank; wire [2:0] fault_client;
  wire [3:0] state_debug;

  wire tile_ingress_valid; reg tile_ingress_ready=1; wire [31:0] tile_ingress_payload;
  wire [1:0] tile_ingress_destination; wire tile_ingress_last;
  wire ring_result_valid; reg ring_result_ready=1; wire [79:0] ring_result;
  integer timeout;

  orcus_v2_top dut(
    .clk(clk),.rst(rst),
    .host_valid(host_valid),.host_ready(host_ready),.host_descriptor(host_descriptor),.host_error(host_error),
    .init_enable(init_enable),.init_valid(init_valid),.init_ready(init_ready),
    .init_global_word_addr(init_global_word_addr),.init_data(init_data),
    .dma_ar_valid(dma_ar_valid),.dma_ar_ready(dma_ar_ready),.dma_ar_addr(dma_ar_addr),
    .dma_ar_burst_words(dma_ar_burst_words),.dma_r_valid(dma_r_valid),.dma_r_ready(dma_r_ready),
    .dma_r_data(dma_r_data),.dma_r_last(dma_r_last),.dma_r_error(dma_r_error),
    .dma_aw_valid(dma_aw_valid),.dma_aw_ready(dma_aw_ready),.dma_aw_addr(dma_aw_addr),
    .dma_aw_burst_words(dma_aw_burst_words),.dma_w_valid(dma_w_valid),.dma_w_ready(dma_w_ready),
    .dma_w_data(dma_w_data),.dma_w_last(dma_w_last),.dma_b_valid(dma_b_valid),
    .dma_b_ready(dma_b_ready),.dma_b_error(dma_b_error),
    .completion_valid(completion_valid),.completion_ready(completion_ready),
    .completion_record(completion_record),
    .fault_valid(fault_valid),.fault_code(fault_code),.fault_opcode(fault_opcode),
    .fault_global_word_addr(fault_global_word_addr),.fault_bank(fault_bank),
    .fault_client(fault_client),.state_debug(state_debug),
    .tile_ingress_valid(tile_ingress_valid),.tile_ingress_ready(tile_ingress_ready),
    .tile_ingress_payload(tile_ingress_payload),.tile_ingress_destination(tile_ingress_destination),
    .tile_ingress_last(tile_ingress_last),.ring_result_valid(ring_result_valid),
    .ring_result_ready(ring_result_ready),.ring_result(ring_result)
  );

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    wait(state_debug==4'd1);
    init_enable=1; init_valid=1; init_global_word_addr=11'd512; init_data=32'h12345678; #1;
    if(host_ready !== 1'b0 || init_ready !== 1'b1)
      $fatal(1,"initialization-only host window did not open correctly");
    @(posedge clk); #1; init_valid=0;

    host_descriptor=320'hDESC_HEX;
    host_valid=1; #1;
    if(host_ready !== 1'b0) $fatal(1,"descriptor submission must be blocked during init mode");
    @(negedge clk); init_enable=0; #1;
    if(host_ready !== 1'b1) $fatal(1,"host descriptor interface not ready after init mode");
    @(posedge clk); #1; host_valid=0;

    // First descriptor permanently closes the initialization aperture.
    @(negedge clk); init_enable=1; init_valid=1; init_global_word_addr=11'd512; init_data=32'hDEADBEEF; #1;
    if(init_ready !== 1'b0) $fatal(1,"host initialization aperture reopened during inference");
    @(posedge clk); #1; init_valid=0; init_enable=0;

    timeout=0;
    while(tile_ingress_valid !== 1'b1 && timeout<80) begin @(posedge clk); #1; timeout=timeout+1; end
    if(tile_ingress_valid !== 1'b1) $fatal(1,"ring tile ingress did not receive packet");
    if(tile_ingress_payload !== 32'h12345678 || tile_ingress_destination !== 2'd0 || tile_ingress_last !== 1'b1)
      $fatal(1,"top ring payload mismatch payload=%h dest=%0d last=%b",tile_ingress_payload,tile_ingress_destination,tile_ingress_last);
    @(posedge clk); #1;

    timeout=0;
    while(completion_valid !== 1'b1 && timeout<80) begin @(posedge clk); #1; timeout=timeout+1; end
    if(completion_valid !== 1'b1) $fatal(1,"top completion FIFO did not retire ring descriptor");
    if(completion_record[15:0] !== 16'h1234 || completion_record[23:16] !== 8'h03 ||
       completion_record[25:24] !== 2'd0 || completion_record[31:26] !== 6'd0)
      $fatal(1,"top completion record mismatch: %h",completion_record);
    if(fault_valid || host_error) $fatal(1,"unexpected top fault or host error");
    $display("PASS ORCUS v2 top ring transaction, completion and initialization lock");
    $finish;
  end
endmodule
"""


TB_KV = r"""module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, host_valid=0; wire host_ready; reg [319:0] host_descriptor=0; wire host_error;
  reg init_enable=0, init_valid=0; wire init_ready; reg [10:0] init_global_word_addr=0; reg [31:0] init_data=0;
  wire dma_ar_valid; reg dma_ar_ready=1; wire [61:0] dma_ar_addr; wire [4:0] dma_ar_burst_words;
  reg dma_r_valid=0; wire dma_r_ready; reg [31:0] dma_r_data=0; reg dma_r_last=0; reg dma_r_error=0;
  wire dma_aw_valid; reg dma_aw_ready=1; wire [61:0] dma_aw_addr; wire [4:0] dma_aw_burst_words;
  wire dma_w_valid; reg dma_w_ready=1; wire [31:0] dma_w_data; wire dma_w_last;
  reg dma_b_valid=0; wire dma_b_ready; reg dma_b_error=0;
  wire completion_valid; reg completion_ready=0; wire [63:0] completion_record;
  wire fault_valid; wire [3:0] fault_code; wire [7:0] fault_opcode;
  wire [10:0] fault_global_word_addr; wire [1:0] fault_bank; wire [2:0] fault_client; wire [3:0] state_debug;
  wire tile_ingress_valid; reg tile_ingress_ready=1; wire [31:0] tile_ingress_payload;
  wire [1:0] tile_ingress_destination; wire tile_ingress_last;
  wire ring_result_valid; reg ring_result_ready=1; wire [79:0] ring_result;
  integer timeout; integer rx_count=0; integer cycle_count=0, qk_start_cycle=0, qk_elapsed=0; reg [31:0] rx_payloads[0:3]; reg [1:0] rx_destinations[0:3]; reg rx_lasts[0:3];
  always @(posedge clk) begin
    if(rst) begin rx_count <= 0; cycle_count <= 0; end
    else begin
      cycle_count <= cycle_count + 1;
      if(tile_ingress_valid && tile_ingress_ready && rx_count<4) begin
        rx_payloads[rx_count] <= tile_ingress_payload;
        rx_destinations[rx_count] <= tile_ingress_destination;
        rx_lasts[rx_count] <= tile_ingress_last;
        rx_count <= rx_count + 1;
      end
    end
  end

  orcus_v2_top dut(
    .clk(clk),.rst(rst),.host_valid(host_valid),.host_ready(host_ready),
    .host_descriptor(host_descriptor),.host_error(host_error),
    .init_enable(init_enable),.init_valid(init_valid),.init_ready(init_ready),
    .init_global_word_addr(init_global_word_addr),.init_data(init_data),
    .dma_ar_valid(dma_ar_valid),.dma_ar_ready(dma_ar_ready),.dma_ar_addr(dma_ar_addr),
    .dma_ar_burst_words(dma_ar_burst_words),.dma_r_valid(dma_r_valid),.dma_r_ready(dma_r_ready),
    .dma_r_data(dma_r_data),.dma_r_last(dma_r_last),.dma_r_error(dma_r_error),
    .dma_aw_valid(dma_aw_valid),.dma_aw_ready(dma_aw_ready),.dma_aw_addr(dma_aw_addr),
    .dma_aw_burst_words(dma_aw_burst_words),.dma_w_valid(dma_w_valid),.dma_w_ready(dma_w_ready),
    .dma_w_data(dma_w_data),.dma_w_last(dma_w_last),.dma_b_valid(dma_b_valid),
    .dma_b_ready(dma_b_ready),.dma_b_error(dma_b_error),
    .completion_valid(completion_valid),.completion_ready(completion_ready),
    .completion_record(completion_record),.fault_valid(fault_valid),.fault_code(fault_code),
    .fault_opcode(fault_opcode),.fault_global_word_addr(fault_global_word_addr),
    .fault_bank(fault_bank),.fault_client(fault_client),.state_debug(state_debug),
    .tile_ingress_valid(tile_ingress_valid),.tile_ingress_ready(tile_ingress_ready),
    .tile_ingress_payload(tile_ingress_payload),.tile_ingress_destination(tile_ingress_destination),
    .tile_ingress_last(tile_ingress_last),.ring_result_valid(ring_result_valid),
    .ring_result_ready(ring_result_ready),.ring_result(ring_result)
  );

  task init_word(input [8:0] row,input [31:0] value);
    begin
      @(negedge clk); init_enable=1; init_valid=1;
      init_global_word_addr=11'd512+row; init_data=value; #1;
      if(init_ready !== 1'b1) $fatal(1,"init word not accepted row=%0d",row);
      @(posedge clk); #1; init_valid=0;
    end
  endtask

  task submit_wait(input [319:0] desc,input [15:0] tag,input [7:0] opcode);
    begin
      @(negedge clk); init_enable=0; host_descriptor=desc; host_valid=1; #1;
      if(host_ready !== 1'b1) $fatal(1,"host descriptor not ready opcode=%h",opcode);
      @(posedge clk); #1; host_valid=0;
      if (opcode == 8'h02) qk_start_cycle=cycle_count;
      timeout=0;
      while(completion_valid !== 1'b1 &&
            timeout < ((opcode == 8'h02) ? 600 : 120)) begin
        @(posedge clk); #1; timeout=timeout+1;
      end
      if(completion_valid !== 1'b1) $fatal(1,"completion timeout opcode=%h",opcode);
      if (opcode == 8'h02) qk_elapsed=cycle_count-qk_start_cycle;
      if(completion_record[15:0] !== tag || completion_record[23:16] !== opcode ||
         completion_record[25:24] !== 0 || completion_record[31:26] !== 0)
        $fatal(1,"completion mismatch opcode=%h record=%h",opcode,completion_record);
      @(negedge clk); completion_ready=1;
      @(posedge clk); #1; completion_ready=0;
    end
  endtask

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    wait(state_debug==4'd1);
    init_word(0,32'h11223344);
    init_word(1,32'h55667788);
    init_word(2,32'h99aabbcc);
    init_word(3,32'hddeeff00);

    submit_wait(320'hAPPEND_DESC,16'h1111,8'h06);
    submit_wait(320'hPREFIX_DESC,16'h2222,8'h07);
    submit_wait(320'hRING_DESC,16'h3333,8'h03);

    if(rx_count !== 2) $fatal(1,"expected two accepted ring flits, got %0d",rx_count);
    if(rx_payloads[0] !== 32'h11223344 || rx_destinations[0] !== 0 || rx_lasts[0] !== 0)
      $fatal(1,"KV K-prefix ring readback mismatch got=%h",rx_payloads[0]);
    if(rx_payloads[1] !== 32'h99aabbcc || rx_destinations[1] !== 0 || rx_lasts[1] !== 1)
      $fatal(1,"KV V-prefix ring readback mismatch got=%h",rx_payloads[1]);
    if(fault_valid || host_error) $fatal(1,"unexpected KV top fault");
    $display("PASS top local KV append/prefix and ring readback");
    $finish;
  end
endmodule
"""


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is required")
class OrcusV2TopTests(unittest.TestCase):
    def test_top_local_kv_append_prefix_and_ring_readback(self):
        append_desc = encode_descriptor_v2(
            0x06, 0, 2, ((0, 2048), (0, 2056), (0, 0), (0, 0)),
            op_arg0=3, descriptor_tag=0x1111,
        )
        prefix_desc = encode_descriptor_v2(
            0x07, 0, 1, ((0, 2064), (0, 2068), (0, 0), (0, 0)),
            op_arg0=3, op_arg1=0, descriptor_tag=0x2222,
        )
        ring_desc = encode_descriptor_v2(
            0x03, 0x1, 2, ((0, 2064), (0, 0), (0, 0), (0, 0)),
            op_arg0=0, descriptor_tag=0x3333,
        )
        tb = (TB_KV.replace("APPEND_DESC", f"{append_desc:080x}")
                       .replace("PREFIX_DESC", f"{prefix_desc:080x}")
                       .replace("RING_DESC", f"{ring_desc:080x}"))
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            tb_path, sim_path = temp_path / "tb.sv", temp_path / "sim.out"
            tb_path.write_text(tb)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                 *map(str, SOURCES), str(tb_path)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0, compile_result.stdout + compile_result.stderr)
            run_result = subprocess.run(
                ["vvp", str(sim_path)], cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0, run_result.stdout + run_result.stderr)
            self.assertIn("PASS top local KV append/prefix", run_result.stdout)


    def test_top_qk_score_uses_committed_bank2_rows_and_writes_scores(self):
        query = (1, -2, 3, -4, 5, -6, 7, -8, 1, 2, 3, 4, 5, 6, 7, -8)
        key_rows = (
            (7, -6, 5, -4, 3, -2, 1, 0, -1, 2, -3, 4, -5, 6, -7, 1),
            (-8, 7, -6, 5, -4, 3, -2, 1, 0, -1, 2, -3, 4, -5, 6, -7),
        )
        expected = qk_score_int4(query, key_rows, feature_offset=5,
                                 feature_count=5, score_shift=1)
        pack16 = lambda values: pack_int4(values[:8]) | (pack_int4(values[8:]) << 32)
        packed_query = pack16(query)
        packed_keys = [pack16(row) for row in key_rows]
        v_source = (0x1020304050607080, 0x8877665544332211)
        words = [
            packed_keys[0] & 0xFFFFFFFF, (packed_keys[0] >> 32) & 0xFFFFFFFF,
            packed_keys[1] & 0xFFFFFFFF, (packed_keys[1] >> 32) & 0xFFFFFFFF,
            v_source[0] & 0xFFFFFFFF, (v_source[0] >> 32) & 0xFFFFFFFF,
            v_source[1] & 0xFFFFFFFF, (v_source[1] >> 32) & 0xFFFFFFFF,
            packed_query & 0xFFFFFFFF, (packed_query >> 32) & 0xFFFFFFFF,
            1, 0, 0, 0,
        ]
        append_desc = encode_descriptor_v2(
            0x06, 0, 2, ((0, 2048), (0, 2064), (0, 0), (0, 0)),
            op_arg0=0, descriptor_tag=0x4401,
        )
        append1_desc = encode_descriptor_v2(
            0x06, 0, 2, ((0, 2056), (0, 2072), (0, 0), (0, 0)),
            op_arg0=1, descriptor_tag=0x4404,
        )
        qk_desc = encode_descriptor_v2(
            0x02, 0x1, 2, ((0, 2080), (0, 4096), (0, 2096), (0, 2088)),
            op_arg0=0x54, op_arg1=1, descriptor_tag=0x4402,
        )
        ring_desc = encode_descriptor_v2(
            0x03, 0x1, 2, ((0, 2096), (0, 0), (0, 0), (0, 0)),
            op_arg0=0, descriptor_tag=0x4403,
        )

        old_init = """    init_word(0,32'h11223344);
    init_word(1,32'h55667788);
    init_word(2,32'h99aabbcc);
    init_word(3,32'hddeeff00);

    submit_wait(320'hAPPEND_DESC,16'h1111,8'h06);
    submit_wait(320'hPREFIX_DESC,16'h2222,8'h07);
    submit_wait(320'hRING_DESC,16'h3333,8'h03);

    if(rx_count !== 2) $fatal(1,"expected two accepted ring flits, got %0d",rx_count);
    if(rx_payloads[0] !== 32'h11223344 || rx_destinations[0] !== 0 || rx_lasts[0] !== 0)
      $fatal(1,"KV K-prefix ring readback mismatch got=%h",rx_payloads[0]);
    if(rx_payloads[1] !== 32'h99aabbcc || rx_destinations[1] !== 0 || rx_lasts[1] !== 1)
      $fatal(1,"KV V-prefix ring readback mismatch got=%h",rx_payloads[1]);
    if(fault_valid || host_error) $fatal(1,"unexpected KV top fault");
    $display("PASS top local KV append/prefix and ring readback");"""
        new_init = "\n".join(
            [f"    init_word({i},32'h{word:08x});" for i, word in enumerate(words[:11])]
            + [
                "    submit_wait(320'hAPPEND_DESC,16'h4401,8'h06);",
                "    submit_wait(320'hAPPEND1_DESC,16'h4404,8'h06);",
                "    submit_wait(320'hPREFIX_DESC,16'h4402,8'h02);",
                "    submit_wait(320'hRING_DESC,16'h4403,8'h03);",
                "    if(rx_count !== 2) $fatal(1,\"QK score ring readback count=%0d\",rx_count);",
                f"    if(rx_payloads[0] !== 32'h{expected[0] & 0xFFFFFFFF:08x} || rx_destinations[0] !== 0 || rx_lasts[0] !== 0)",
                "      $fatal(1,\"QK score[0] mismatch got=%h\",rx_payloads[0]);",
                f"    if(rx_payloads[1] !== 32'h{expected[1] & 0xFFFFFFFF:08x} || rx_destinations[1] !== 0 || rx_lasts[1] !== 1)",
                "      $fatal(1,\"QK score[1] mismatch got=%h\",rx_payloads[1]);",
                "    if(fault_valid || host_error) $fatal(1,\"unexpected QK top fault\");",
                "    $display(\"PASS top QK_SCORE committed Bank-2 K rows and score writeback\");",
            ]
        )
        tb = TB_KV.replace(old_init, new_init)
        self.assertNotEqual(tb, TB_KV, "QK top testbench insertion point was not found")
        tb = (tb.replace("APPEND_DESC", f"{append_desc:080x}")
                .replace("APPEND1_DESC", f"{append1_desc:080x}")
                .replace("PREFIX_DESC", f"{qk_desc:080x}")
                .replace("RING_DESC", f"{ring_desc:080x}"))
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            tb_path, sim_path = temp_path / "tb.sv", temp_path / "sim.out"
            tb_path.write_text(tb)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                 *map(str, SOURCES), str(tb_path)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0,
                             compile_result.stdout + compile_result.stderr)
            run_result = subprocess.run(
                ["vvp", str(sim_path)], cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0,
                             run_result.stdout + run_result.stderr)
            self.assertIn("PASS top QK_SCORE committed Bank-2 K rows", run_result.stdout)
            print(run_result.stdout, end="")

    def test_top_qk_score_256_keys_through_real_bank2_within_512_cycles(self):
        query = (1, -2, 3, -4, 5, -6, 7, -8, 1, 2, 3, 4, 5, 6, 7, -8)
        key = (7, -6, 5, -4, 3, -2, 1, 0, -1, 2, -3, 4, -5, 6, -7, 1)
        value = (0, 1, -2, 3, -4, 5, -6, 7, -8, 7, -6, 5, -4, 3, -2, 1)
        pack16 = lambda values: pack_int4(values[:8]) | (pack_int4(values[8:]) << 32)
        packed_key, packed_value, packed_query = pack16(key), pack16(value), pack16(query)
        words = [
            packed_key & 0xFFFFFFFF, (packed_key >> 32) & 0xFFFFFFFF,
            packed_value & 0xFFFFFFFF, (packed_value >> 32) & 0xFFFFFFFF,
            packed_query & 0xFFFFFFFF, (packed_query >> 32) & 0xFFFFFFFF,
            1,
        ]
        expected = qk_score_int4(query, [key] * 4, feature_offset=5,
                                 feature_count=5, score_shift=1)[0] & 0xFFFFFFFF
        qk_desc = encode_descriptor_v2(
            0x02, 0x1, 256, ((0, 2064), (0, 4096), (0, 2080), (0, 2072)),
            op_arg0=0x54, op_arg1=1, descriptor_tag=0x55FE,
        )
        ring_desc = encode_descriptor_v2(
            0x03, 0x1, 4, ((0, 2080), (0, 0), (0, 0), (0, 0)),
            op_arg0=0, descriptor_tag=0x55FF,
        )
        append_lines = []
        for token in range(256):
            append_desc = encode_descriptor_v2(
                0x06, 0, 2, ((0, 2048), (0, 2056), (0, 0), (0, 0)),
                op_arg0=token, descriptor_tag=0x5000 + token,
            )
            append_lines.append(
                f"    submit_wait(320'h{append_desc:080x},16'h{0x5000 + token:04x},8'h06);"
            )
        old_init = """    init_word(0,32'h11223344);
    init_word(1,32'h55667788);
    init_word(2,32'h99aabbcc);
    init_word(3,32'hddeeff00);

    submit_wait(320'hAPPEND_DESC,16'h1111,8'h06);
    submit_wait(320'hPREFIX_DESC,16'h2222,8'h07);
    submit_wait(320'hRING_DESC,16'h3333,8'h03);

    if(rx_count !== 2) $fatal(1,"expected two accepted ring flits, got %0d",rx_count);
    if(rx_payloads[0] !== 32'h11223344 || rx_destinations[0] !== 0 || rx_lasts[0] !== 0)
      $fatal(1,"KV K-prefix ring readback mismatch got=%h",rx_payloads[0]);
    if(rx_payloads[1] !== 32'h99aabbcc || rx_destinations[1] !== 0 || rx_lasts[1] !== 1)
      $fatal(1,"KV V-prefix ring readback mismatch got=%h",rx_payloads[1]);
    if(fault_valid || host_error) $fatal(1,"unexpected KV top fault");
    $display("PASS top local KV append/prefix and ring readback");"""
        new_lines = [f"    init_word({i},32'h{word:08x});" for i, word in enumerate(words)]
        new_lines.extend(append_lines)
        new_lines.extend([
            f"    submit_wait(320'h{qk_desc:080x},16'h55FE,8'h02);",
            "    if(qk_elapsed > 512) $fatal(1,\"top QK 256-key watchdog exceeded: %0d\",qk_elapsed);",
            f"    submit_wait(320'h{ring_desc:080x},16'h55FF,8'h03);",
            "    if(rx_count !== 4) $fatal(1,\"expected four QK score flits, got %0d\",rx_count);",
            *[f"    if(rx_payloads[{i}] !== 32'h{expected:08x} || rx_destinations[{i}] !== 0 || rx_lasts[{i}] !== {1 if i == 3 else 0}) $fatal(1,\"QK score readback mismatch word={i} got=%h\",rx_payloads[{i}]);" for i in range(4)],
            "    if(fault_valid || host_error) $fatal(1,\"unexpected top QK 256-key fault\");",
            "    $display(\"QK_TOP_CYCLES keys=256 cycles=%0d\",qk_elapsed);",
            "    $display(\"PASS top QK_SCORE 256 committed Bank-2 rows, score writes and ring readback\");",
        ])
        tb = TB_KV.replace(old_init, "\n".join(new_lines))
        self.assertNotEqual(tb, TB_KV, "QK 256-key top testbench insertion point was not found")
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            tb_path, sim_path = temp_path / "tb.sv", temp_path / "sim.out"
            tb_path.write_text(tb)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                 *map(str, SOURCES), str(tb_path)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0,
                             compile_result.stdout + compile_result.stderr)
            run_result = subprocess.run(
                ["vvp", str(sim_path)], cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0,
                             run_result.stdout + run_result.stderr)
            self.assertIn("PASS top QK_SCORE 256 committed Bank-2 rows", run_result.stdout)
            print(run_result.stdout, end="")

    def test_top_assembly_ring_transaction_and_host_boundary(self):
        descriptor = encode_descriptor_v2(
            0x03, 0x1, 1, ((0, 2048), (0, 0), (0, 0), (0, 0)),
            op_arg0=0, descriptor_tag=0x1234,
        )
        tb = TB.replace("DESC_HEX", f"{descriptor:080x}")
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            tb_path, sim_path = temp_path / "tb.sv", temp_path / "sim.out"
            tb_path.write_text(tb)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                 *map(str, SOURCES), str(tb_path)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0, compile_result.stdout + compile_result.stderr)
            run_result = subprocess.run(
                ["vvp", str(sim_path)], cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0, run_result.stdout + run_result.stderr)
            self.assertIn("PASS ORCUS v2 top ring transaction", run_result.stdout)

        top_text = (RTL / "orcus_v2_top.sv").read_text()
        self.assertNotIn("host_kv", top_text.lower())
        self.assertNotIn("host_activation_read", top_text.lower())
        self.assertNotIn("host_activation_write", top_text.lower())


if __name__ == "__main__":
    unittest.main()

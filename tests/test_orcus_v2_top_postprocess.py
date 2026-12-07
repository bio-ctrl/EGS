# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Top-level M11 Rev 1.5 ATTENTION_CONTEXT_MIX at 256 keys, with real KV commits."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import (
    attention_context_mix_int4,
    encode_descriptor_v2,
    pack_int4,
)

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


def build_tb() -> tuple[str, list[int]]:
    length = 256
    vrow = (-8, -7, -6, -5, -4, -3, -2, -1, 0, 1, 2, 3, 4, 5, 6, 7)
    probabilities = [0] * length
    probabilities[:3] = [1, 2, 4]
    head0 = attention_context_mix_int4(probabilities, [vrow] * length, 5, feature_offset=0)
    head1 = attention_context_mix_int4(probabilities, [vrow] * length, 5, feature_offset=5)
    expected = tuple(head0) + tuple(head1)
    expected_words = [
        pack_int4(expected[i:i + 8]) for i in range(0, len(expected), 8)
    ]

    init_lines = []
    # One reusable K/V source pair is appended into every token row. All rows
    # are therefore identical, while the KV controller's valid bits are real.
    k_words = (pack_int4((1, -1, 2, -2, 3, -3, 4, -4)),
               pack_int4((5, -5, 6, -6, 7, -7, 0, 1)))
    v_words = (pack_int4(vrow[:8]), pack_int4(vrow[8:]))
    for i, word in enumerate(k_words):
        init_lines.append(f"init_word(11'd{512 + 464 + i},32'h{word:08x});")
    for i, word in enumerate(v_words):
        init_lines.append(f"init_word(11'd{512 + 466 + i},32'h{word:08x});")

    # Destination context words begin as zero; the two head descriptors
    # must preserve each other's already-written nibbles.
    init_lines.append("init_word(11'd544,32'd0);")
    init_lines.append("init_word(11'd545,32'd0);")
    probability_words = [
        pack_int4(probabilities[i:i + 8]) for i in range(0, length, 8)
    ]
    for i, word in enumerate(probability_words):
        init_lines.append(f"init_word(11'd{512 + i},32'h{word:08x});")

    append_commands = []
    for token in range(length):
        desc = encode_descriptor_v2(
            0x06, 0, 2,
            ((0, 3904), (0, 3912), (0, 0), (0, 0)),
            op_arg0=token, descriptor_tag=0x6000 + token,
        )
        append_commands.append(
            f"submit_wait(320'h{desc:080x},16'h{0x6000+token:04x},8'h06);"
        )

    context_desc0 = encode_descriptor_v2(
        0x0B, 0, length,
        ((0, 2048), (0, 6144), (0, 2176), (0, 0)),
        op_arg0=5, descriptor_tag=0xB250,
    )
    context_desc1 = encode_descriptor_v2(
        0x0B, 0, length,
        ((0, 2048), (0, 6144), (0, 2176), (0, 0)),
        op_arg0=5, op_arg1=1, flags=0b010, descriptor_tag=0xB251,
    )
    output_desc = encode_descriptor_v2(
        0x08, 0, 2,
        ((0, 2176), (1, 0x2000), (0, 0), (0, 0)),
        descriptor_tag=0x8256,
    )
    expected_checks = "\n".join(
        f'if(observed[{i}] !== 32\'h{word:08x}) '
        f'$fatal(1,"top context DMA golden mismatch word {i}: got=%h",observed[{i}]);'
        for i, word in enumerate(expected_words)
    )

    tb = r"""module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, host_valid=0; wire host_ready; reg [319:0] host_descriptor=0; wire host_error;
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
  wire tile_ingress_valid; wire [31:0] tile_ingress_payload;
  wire [1:0] tile_ingress_destination; wire tile_ingress_last;
  wire ring_result_valid; wire [79:0] ring_result;

  integer observed_count=0; reg [31:0] observed[0:3];
  integer timeout; reg vrow_range_valid_seen=0;
  always @(posedge clk) begin
    if(rst) begin observed_count<=0; vrow_range_valid_seen<=0; end
    else begin
      if(dma_w_valid && dma_w_ready) begin
        observed[observed_count] <= dma_w_data;
        observed_count <= observed_count + 1;
      end
      if(dut.postprocess_req && dut.postprocess_ready && dut.vrow_range_valid)
        vrow_range_valid_seen <= 1;
    end
  end

  always @(negedge clk) begin
    if(rst) dma_b_valid=0;
    else dma_b_valid=dma_b_ready;
  end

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
    .completion_record(completion_record),.fault_valid(fault_valid),.fault_code(fault_code),
    .fault_opcode(fault_opcode),.fault_global_word_addr(fault_global_word_addr),
    .fault_bank(fault_bank),.fault_client(fault_client),.state_debug(state_debug),
    .tile_ingress_valid(tile_ingress_valid),.tile_ingress_ready(1'b1),
    .tile_ingress_payload(tile_ingress_payload),.tile_ingress_destination(tile_ingress_destination),
    .tile_ingress_last(tile_ingress_last),.ring_result_valid(ring_result_valid),
    .ring_result_ready(1'b1),.ring_result(ring_result)
  );

  task init_word(input [10:0] global_word,input [31:0] value);
    begin
      @(negedge clk); init_enable=1; init_valid=1;
      init_global_word_addr=global_word; init_data=value; #1;
      if(init_ready !== 1'b1) $fatal(1,"top initialization write not granted word=%0d",global_word);
      @(posedge clk); #1; init_valid=0;
    end
  endtask

  task submit_wait(input [319:0] desc,input [15:0] tag,input [7:0] opcode);
    begin
      @(negedge clk); init_enable=0; host_descriptor=desc; host_valid=1; #1;
      if(host_ready !== 1'b1) $fatal(1,"top descriptor not ready opcode=%h",opcode);
      @(posedge clk); #1; host_valid=0;
      timeout=0;
      while(completion_valid !== 1'b1 && timeout<1200) begin @(posedge clk); #1; timeout=timeout+1; end
      if(completion_valid !== 1'b1) $fatal(1,"top completion timeout opcode=%h",opcode);
      if(completion_record[15:0] !== tag || completion_record[23:16] !== opcode ||
         completion_record[25:24] !== 0 || completion_record[31:26] !== 0)
        $fatal(1,"top completion mismatch opcode=%h record=%h",opcode,completion_record);
      @(negedge clk); completion_ready=1;
      @(posedge clk); #1; completion_ready=0;
    end
  endtask

  task submit_context_wait(input [319:0] desc,input [15:0] tag);
    begin
      @(negedge clk); host_descriptor=desc; host_valid=1; #1;
      if(host_ready !== 1'b1) $fatal(1,"context-mix descriptor not ready");
      @(posedge clk); #1; host_valid=0;
      if(host_error) $fatal(1,"context-mix descriptor rejected by queue at acceptance");
      timeout=0;
      while(!(dut.postprocess_req && dut.postprocess_ready) &&
            completion_valid !== 1'b1 && timeout<40) begin
        @(negedge clk); #1; timeout=timeout+1;
      end
      if(!(dut.postprocess_req && dut.postprocess_ready))
        $fatal(1,"context-mix engine was not issued state=%0d active_opcode=%h active_desc=%h host_error=%b completion=%b record=%h fault=%b pp_ready=%b pp_state=%0d range_valid=%b queue_occ=%0d queue_valid=%b queue_ready=%b accept_enable=%b",
          state_debug,dut.engine_descriptor[7:0],dut.engine_descriptor,
          host_error,completion_valid,completion_record,fault_valid,
          dut.postprocess_ready,dut.postprocess_engine.state,dut.vrow_range_valid,
          dut.sequencer.queue_occupancy,dut.sequencer.queue_command_valid,
          dut.sequencer.queue_command_ready,dut.sequencer.host_accept_enable);
      @(posedge clk); #1; timeout=0;
      while(dut.postprocess_done !== 1'b1 && timeout<520) begin
        @(posedge clk); #1; timeout=timeout+1;
      end
      if(dut.postprocess_done !== 1'b1) $fatal(1,"context-mix engine exceeded watchdog");
      if(timeout > 512) $fatal(1,"context-mix engine cycle count exceeded 512: %0d",timeout);
      $display("TOP_CONTEXT_ACCEPT_TO_DONE cycles=%0d",timeout);
      timeout=0;
      while(completion_valid !== 1'b1 && timeout<100) begin @(posedge clk); #1; timeout=timeout+1; end
      if(completion_valid !== 1'b1) $fatal(1,"context-mix completion record missing");
      if(completion_record[15:0] !== tag || completion_record[23:16] !== 8'h0B ||
         completion_record[25:24] !== 0)
        $fatal(1,"context-mix completion mismatch record=%h",completion_record);
      @(negedge clk); completion_ready=1;
      @(posedge clk); #1; completion_ready=0;
    end
  endtask

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    wait(state_debug==4'd1);
    INIT_WORDS
    @(negedge clk); init_enable=0;
    APPEND_COMMANDS
    submit_context_wait(320'hCONTEXT_DESC0,16'hB250);
    submit_context_wait(320'hCONTEXT_DESC1,16'hB251);
    submit_wait(320'hOUTPUT_DESC,16'h8256,8'h08);
    if(observed_count !== 2) $fatal(1,"context output DMA word count=%0d expected=2",observed_count);
    EXPECTED_READBACK
    if(fault_valid || host_error) $fatal(1,"unexpected top-level context-mix fault");
    if(vrow_range_valid_seen !== 1'b1) $fatal(1,"KV token-valid range was not validated at dispatch");
    $display("PASS top-level Rev 1.5.4 two-head ATTENTION_CONTEXT_MIX N=256");
    $finish;
  end
endmodule
"""
    tb = tb.replace("INIT_WORDS", "\n    ".join(init_lines))
    tb = tb.replace("APPEND_COMMANDS", "\n    ".join(append_commands))
    tb = tb.replace("CONTEXT_DESC0", f"{context_desc0:080x}")
    tb = tb.replace("CONTEXT_DESC1", f"{context_desc1:080x}")
    tb = tb.replace("OUTPUT_DESC", f"{output_desc:080x}")
    tb = tb.replace("EXPECTED_READBACK", expected_checks)
    return tb, expected_words


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                     "Icarus Verilog is required")
class OrcusV2TopPostprocessTests(unittest.TestCase):
    def test_top_context_mix_256_keys_uses_internal_committed_v_cache(self):
        tb_text, _ = build_tb()
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            tb_path, sim_path = temp_path / "tb.sv", temp_path / "sim.out"
            tb_path.write_text(tb_text)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                 *map(str, SOURCES), str(tb_path)],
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
            print(run_result.stdout)
            self.assertIn("PASS top-level Rev 1.5.4 two-head ATTENTION_CONTEXT_MIX N=256", run_result.stdout)
            self.assertIn("TOP_CONTEXT_ACCEPT_TO_DONE cycles=", run_result.stdout)


if __name__ == "__main__":
    unittest.main()

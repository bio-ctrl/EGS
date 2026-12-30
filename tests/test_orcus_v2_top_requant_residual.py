# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Top-level queue/sequencer/DMA golden regressions for Rev 1.5 opcodes 0x09 and 0x0A."""
from __future__ import annotations

import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import (
    encode_descriptor_v2,
    pack_int4,
    requantize_accumulators_int4,
    saturating_residual_add_int4,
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


def build_tb(opcode: int) -> str:
    rng = random.Random(0x15A000 + opcode)
    init_lines: list[str] = []
    if opcode == 0x09:
        length = 256
        accumulators = [rng.randint(-(1 << 31), (1 << 31) - 1) for _ in range(length)]
        multiplier, shift, relu = 0x0000000100000003, 30, False
        expected = list(requantize_accumulators_int4(
            accumulators, multiplier, shift, relu=relu, accumulator_bits=32
        ))
        source0, source1, source2 = 2048, 3072, 3088
        for i, value in enumerate(accumulators):
            init_lines.append(f"init_word(11'd{512+i},32'h{value & 0xffffffff:08x});")
        params = [multiplier & 0xffffffff, (multiplier >> 32) & 0xffffffff,
                  shift | (int(relu) << 8), 0]
        for i, value in enumerate(params):
            init_lines.append(f"init_word(11'd{768+i},32'h{value:08x});")
        post_desc = encode_descriptor_v2(
            opcode, 0, length,
            ((0, source0), (0, source1), (0, source2), (0, 0)),
            op_arg0=1, descriptor_tag=0x9009,
        )
    elif opcode == 0x0A:
        length = 256
        left = [rng.randint(-8, 7) for _ in range(length)]
        right = [rng.randint(-8, 7) for _ in range(length)]
        expected = list(saturating_residual_add_int4(left, right))
        left_words = [pack_int4(left[i:i+8]) for i in range(0, length, 8)]
        right_words = [pack_int4(right[i:i+8]) for i in range(0, length, 8)]
        source0, source1, source2 = 2048, 2176, 2304
        for i, value in enumerate(left_words):
            init_lines.append(f"init_word(11'd{512+i},32'h{value:08x});")
        for i, value in enumerate(right_words):
            init_lines.append(f"init_word(11'd{544+i},32'h{value:08x});")
        post_desc = encode_descriptor_v2(
            opcode, 0, length,
            ((0, source0), (0, source1), (0, source2), (0, 0)),
            descriptor_tag=0x900A,
        )
    else:
        raise ValueError(opcode)

    output_words = [pack_int4(expected[i:i+8]) for i in range(0, len(expected), 8)]
    output_desc = encode_descriptor_v2(
        0x08, 0, len(output_words),
        ((0, source2), (1, 0x2000), (0, 0), (0, 0)),
        descriptor_tag=0x8000 + opcode,
    )
    expected_checks = "\n".join(
        f'if(observed[{i}] !== 32\'h{word:08x}) '
        f'$fatal(1,"top output golden mismatch opcode={opcode:02x} word={i}: got=%h",observed[{i}]);'
        for i, word in enumerate(output_words)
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

  integer observed_count=0; reg [31:0] observed[0:63];
  integer timeout;
  always @(posedge clk) begin
    if(rst) observed_count<=0;
    else if(dma_w_valid && dma_w_ready) begin
      observed[observed_count] <= dma_w_data;
      observed_count <= observed_count + 1;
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

  task submit_postprocess_wait(input [319:0] desc,input [15:0] tag,input [7:0] opcode);
    begin
      @(negedge clk); init_enable=0; host_descriptor=desc; host_valid=1; #1;
      if(host_ready !== 1'b1) $fatal(1,"top post-process descriptor not ready opcode=%h",opcode);
      @(posedge clk); #1; host_valid=0;
      if(host_error) $fatal(1,"top post-process descriptor rejected opcode=%h",opcode);
      timeout=0;
      while(!(dut.postprocess_req && dut.postprocess_ready) && timeout<40) begin
        @(negedge clk); #1; timeout=timeout+1;
      end
      if(!(dut.postprocess_req && dut.postprocess_ready))
        $fatal(1,"top post-process engine not issued opcode=%h state=%0d active=%h",
          opcode,state_debug,dut.engine_descriptor);
      @(posedge clk); #1; timeout=0;
      while(dut.postprocess_done !== 1'b1 && dut.postprocess_error !== 1'b1 && timeout<520) begin
        @(posedge clk); #1; timeout=timeout+1;
      end
      if(dut.postprocess_error) $fatal(1,"top post-process engine error opcode=%h",opcode);
      if(dut.postprocess_done !== 1'b1 || timeout>512)
        $fatal(1,"top post-process watchdog exceeded opcode=%h cycles=%0d",opcode,timeout);
      $display("TOP_POSTPROCESS_ACCEPT_TO_DONE opcode=%h cycles=%0d",opcode,timeout);
      timeout=0;
      while(completion_valid !== 1'b1 && timeout<100) begin @(posedge clk); #1; timeout=timeout+1; end
      if(completion_valid !== 1'b1) $fatal(1,"top post-process completion missing opcode=%h",opcode);
      if(completion_record[15:0] !== tag || completion_record[23:16] !== opcode ||
         completion_record[25:24] !== 0)
        $fatal(1,"top post-process completion mismatch opcode=%h record=%h",opcode,completion_record);
      @(negedge clk); completion_ready=1;
      @(posedge clk); #1; completion_ready=0;
    end
  endtask

  task submit_writeback_wait(input [319:0] desc,input [15:0] tag);
    begin
      @(negedge clk); host_descriptor=desc; host_valid=1; #1;
      if(host_ready !== 1'b1) $fatal(1,"top OUTPUT_WRITEBACK descriptor not ready");
      @(posedge clk); #1; host_valid=0;
      if(host_error) $fatal(1,"top OUTPUT_WRITEBACK descriptor rejected");
      timeout=0;
      while(completion_valid !== 1'b1 && timeout<1200) begin @(posedge clk); #1; timeout=timeout+1; end
      if(completion_valid !== 1'b1) $fatal(1,"top OUTPUT_WRITEBACK completion timeout");
      if(completion_record[15:0] !== tag || completion_record[23:16] !== 8'h08 ||
         completion_record[25:24] !== 0)
        $fatal(1,"top OUTPUT_WRITEBACK completion mismatch record=%h",completion_record);
      @(negedge clk); completion_ready=1;
      @(posedge clk); #1; completion_ready=0;
    end
  endtask

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    wait(state_debug==4'd1);
    INIT_WORDS
    @(negedge clk); init_enable=0;
    submit_postprocess_wait(320'hPOSTPROCESS_DESC,16'hPOSTPROCESS_TAG,8'hPOSTPROCESS_OPCODE);
    submit_writeback_wait(320'hOUTPUT_DESC,16'hOUTPUT_TAG);
    if(observed_count !== OUTPUT_WORDS)
      $fatal(1,"top output DMA word count=%0d expected=%0d",observed_count,OUTPUT_WORDS);
    EXPECTED_READBACK
    if(fault_valid || host_error) $fatal(1,"unexpected top-level post-process fault");
    $display("PASS top-level Rev 1.5 opcode=POSTPROCESS_OPCODE N=256");
    $finish;
  end
endmodule
"""
    tb = tb.replace("INIT_WORDS", "\n    ".join(init_lines))
    tb = tb.replace("POSTPROCESS_DESC", f"{post_desc:080x}")
    tb = tb.replace("POSTPROCESS_TAG", f"{0x9000 + opcode:04x}")
    tb = tb.replace("POSTPROCESS_OPCODE", f"{opcode:02x}")
    tb = tb.replace("OUTPUT_DESC", f"{output_desc:080x}")
    tb = tb.replace("OUTPUT_TAG", f"{0x8000 + opcode:04x}")
    tb = tb.replace("OUTPUT_WORDS", str(len(output_words)))
    tb = tb.replace("EXPECTED_READBACK", expected_checks)
    return tb


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                     "Icarus Verilog is required")
class OrcusV2TopRequantResidualTests(unittest.TestCase):
    def _run_top_case(self, opcode: int):
        tb_text = build_tb(opcode)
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
            self.assertIn(f"PASS top-level Rev 1.5 opcode={opcode:02x} N=256", run_result.stdout)
            self.assertIn(f"TOP_POSTPROCESS_ACCEPT_TO_DONE opcode={opcode:02x}", run_result.stdout)

    def test_top_requantize_int4_256_matches_python_golden(self):
        self._run_top_case(0x09)

    def test_top_residual_add_int4_256_matches_python_golden(self):
        self._run_top_case(0x0A)


if __name__ == "__main__":
    unittest.main()

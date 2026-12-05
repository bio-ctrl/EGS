# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Closed-loop top-level SOFTMAX/RMSNORM + DMA readback at Rev 1.4 Bank-1 bounds."""
from __future__ import annotations
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import (
    dot_int4, encode_descriptor_v2, integer_softmax_int4, pack_int4, rms_norm_int4,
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
    RTL / "orcus_v2_vector_units.sv",
    RTL / "orcus_v2_vector_wrapper.sv",
    RTL / "orcus_v2_ring_bridge.sv",
    RTL / "orcus_v2_activation_ring.sv",
    RTL / "orcus_v2_kv_engine.sv",
    RTL / "orcus_v2_top.sv",
]


def make_case(length: int, seed: int) -> dict:
    rng = random.Random(seed + length)
    weights = tuple(tuple(((k * 3 + tile * 2 + lane * 5) % 16) - 8 for lane in range(8))
                    for k in range(2) for tile in range(4))
    activations = tuple(tuple(((k * 7 + tile * 3 + lane * 2 + 1) % 16) - 8 for lane in range(8))
                        for k in range(2) for tile in range(4))
    compute_acc = tuple(sum(dot_int4(weights[k * 4 + tile], activations[k * 4 + tile])
                            for k in range(2)) for tile in range(4))
    compute_words = [value & 0xFFFFFFFF for value in compute_acc]
    scores = [rng.randint(-12, 12) for _ in range(length)]
    mask = [True] + [rng.random() > 0.2 for _ in range(length - 1)]
    probabilities = integer_softmax_int4(scores, mask)
    x = [rng.randint(-8, 7) for _ in range(length)]
    gamma = [rng.randint(-8, 7) for _ in range(length)]
    normalized = rms_norm_int4(x, gamma)

    mask_words = []
    for base in range(0, length, 32):
        mask_words.append(sum(
            1 << bit for bit in range(min(32, length - base)) if mask[base + bit]
        ))
    softmax_words = [
        pack_int4(probabilities[base:base + 8])
        for base in range(0, length, 8)
    ]
    rms_words = [
        pack_int4(normalized[base:base + 8])
        for base in range(0, length, 8)
    ]
    x_words = [pack_int4(x[base:base + 8]) for base in range(0, length, 8)]
    gamma_words = [pack_int4(gamma[base:base + 8]) for base in range(0, length, 8)]

    scores_addr = 2048
    mask_addr = scores_addr + 4 * length
    softmax_out_addr = mask_addr + 4 * len(mask_words)
    span = 4 * ((length + 7) // 8)
    x_addr = softmax_out_addr + span
    gamma_addr = x_addr + span
    rms_out_addr = 4096 - span

    compute_desc = encode_descriptor_v2(
        0x02, 0xF, 2, ((0, 0), (0, 3600), (0, 4000), (0, 0)),
        descriptor_tag=0xA200 + length,
    )
    compute_wb = encode_descriptor_v2(
        0x08, 0, 4, ((0, 4000), (1, 0x2200), (0, 0), (0, 0)),
        descriptor_tag=0xA300 + length,
    )
    softmax_desc = encode_descriptor_v2(
        0x04, 0, length,
        ((0, scores_addr), (0, mask_addr), (0, softmax_out_addr), (0, 0)),
        descriptor_tag=0xA400 + length,
    )
    rms_desc = encode_descriptor_v2(
        0x05, 0, length,
        ((0, x_addr), (0, gamma_addr), (0, rms_out_addr), (0, 0)),
        descriptor_tag=0xA500 + length,
    )
    softmax_wb = encode_descriptor_v2(
        0x08, 0, len(softmax_words),
        ((0, softmax_out_addr), (1, 0x2000), (0, 0), (0, 0)),
        descriptor_tag=0xA800 + length,
    )
    rms_wb = encode_descriptor_v2(
        0x08, 0, len(rms_words),
        ((0, rms_out_addr), (1, 0x2100), (0, 0), (0, 0)),
        descriptor_tag=0xA900 + length,
    )

    init = []
    for row, values in enumerate(weights):
        init.append((row, pack_int4(values)))
    activation_row = (3600 - 2048) // 4
    init.extend((512 + activation_row + row, pack_int4(values))
                for row, values in enumerate(activations))
    init.extend((512 + row, value & 0xFFFFFFFF) for row, value in enumerate(scores))
    mask_row = (mask_addr - 2048) // 4
    init.extend((512 + mask_row + i, value) for i, value in enumerate(mask_words))
    x_row = (x_addr - 2048) // 4
    gamma_row = (gamma_addr - 2048) // 4
    init.extend((512 + x_row + i, value) for i, value in enumerate(x_words))
    init.extend((512 + gamma_row + i, value) for i, value in enumerate(gamma_words))

    return {
        "length": length,
        "init": init,
        "compute_desc": compute_desc,
        "compute_wb": compute_wb,
        "compute_words": compute_words,
        "softmax_desc": softmax_desc,
        "rms_desc": rms_desc,
        "softmax_wb": softmax_wb,
        "rms_wb": rms_wb,
        "softmax_words": softmax_words,
        "rms_words": rms_words,
    }


TB = r"""module tb;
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
  wire tile_ingress_valid; wire [31:0] tile_ingress_payload; wire [1:0] tile_ingress_destination;
  wire tile_ingress_last; wire ring_result_valid; wire [79:0] ring_result;

  integer observed_count=0; reg [31:0] observed[0:31]; integer timeout;
  integer vector_cycles=0; reg vector_active=0;
  always @(posedge clk) begin
    if(rst) begin observed_count<=0; vector_cycles<=0; vector_active<=0; end
    else begin
      if(dma_w_valid && dma_w_ready) begin
        observed[observed_count] <= dma_w_data;
        observed_count <= observed_count + 1;
      end
      if(dut.vector_cmd_valid && dut.vector_cmd_ready) begin
        vector_active <= 1;
        vector_cycles <= 0;
      end else if(vector_active && dut.vector_done_i) begin
        if(vector_cycles > 512) $fatal(1,"top vector execution exceeded 512 cycles: %0d",vector_cycles);
        vector_active <= 0;
      end else if(vector_active) begin
        vector_cycles <= vector_cycles + 1;
        if(vector_cycles >= 512) $fatal(1,"top vector execution watchdog exceeded 512 cycles");
      end
    end
  end

  always @(posedge clk) begin
    if(!rst && host_valid && host_ready)
      $display("TRACE host_accept opcode=%h descriptor=%h",host_descriptor[7:0],host_descriptor);
    if(!rst && dut.sequencer.queue_command_valid && dut.sequencer.queue_command_ready)
      $display("TRACE dispatch opcode=%h descriptor=%h",dut.engine_descriptor[7:0],dut.engine_descriptor);
    if(!rst && dut.compute_req && dut.compute_ready)
      $display("TRACE compute_accept desc=%h",dut.engine_descriptor);
    if(!rst && dut.compute_done)
      $display("TRACE compute_done units=%0d error=%b",dut.compute_completed_units,dut.compute_error);
    if(!rst && dut.vector_cmd_valid && dut.vector_cmd_ready)
      $display("TRACE vector_accept opcode=%h sm_valid=%b rms_valid=%b descriptor=%h",
        dut.engine_descriptor[7:0],dut.vector_wrapper.sm_descriptor_valid,
        dut.vector_wrapper.rms_descriptor_valid,dut.engine_descriptor);
    if(!rst && (dut.vector_done_i || dut.vector_error_i))
      $display("TRACE vector_terminal done=%b error=%b sm_done=%b sm_error=%b rms_done=%b rms_error=%b sm_state=%0d key_count=%0d mask=%h total=%0d score0=%0d exp0=%0d",
        dut.vector_done_i,dut.vector_error_i,dut.vector_wrapper.sm_done,dut.vector_wrapper.sm_error,
        dut.vector_wrapper.rms_done,dut.vector_wrapper.rms_error,dut.vector_wrapper.softmax_core.state,
        dut.vector_wrapper.softmax_core.key_count_q,dut.vector_wrapper.softmax_core.mask_mem,
        dut.vector_wrapper.softmax_core.total_exp,dut.vector_wrapper.softmax_core.score_mem[0],
        dut.vector_wrapper.softmax_core.exp_mem[0]);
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
      if(init_ready !== 1'b1) $fatal(1,"Bank-1 init rejected global_word=%0d",global_word);
      @(posedge clk); #1; init_valid=0;
    end
  endtask

  task submit_wait(input [319:0] desc,input [15:0] tag,input [7:0] opcode);
    begin
      @(negedge clk); init_enable=0; host_descriptor=desc; host_valid=1; #1;
      if(host_ready !== 1'b1) $fatal(1,"top descriptor not ready opcode=%h",opcode);
      @(posedge clk); #1; host_valid=0;
      timeout=0;
      while(completion_valid !== 1'b1 && timeout<700) begin @(posedge clk); #1; timeout=timeout+1; end
      if(completion_valid !== 1'b1) begin
        $display("DBG opcode=%h state=%0d seq_state=%0d active=%b activeop=%h queue=%0d qvalid=%b comp_count=%0d comp_pending=%b watchdog=%0d/%0d compute_state=%0d compute_req=%b compute_ready=%b compute_done=%b compute_error=%b vec_state=%0d vec_valid=%b vec_ready=%b vec_done=%b vec_error=%b capture_pending=%b rd_grant5=%b fault=%b code=%h host_error=%b",
          opcode,state_debug,dut.sequencer.state,dut.sequencer.active_valid,dut.sequencer.active_opcode,
          dut.sequencer.queue_occupancy,dut.sequencer.queue_command_valid,dut.sequencer.completion_count,
          dut.sequencer.completion_pending,dut.sequencer.watchdog_count,dut.sequencer.watchdog_limit,
          dut.compute_engine.state,dut.compute_req,dut.compute_ready,dut.compute_done,dut.compute_error,
          dut.vector_wrapper.state,dut.vector_cmd_valid,dut.vector_cmd_ready,dut.vector_done_i,
          dut.vector_error_i,dut.vector_wrapper.capture_pending,dut.rd_grant[5],fault_valid,fault_code,host_error);
        $fatal(1,"top completion timeout opcode=%h",opcode);
      end
      if(completion_record[15:0] !== tag || completion_record[23:16] !== opcode ||
         completion_record[25:24] !== 0 || completion_record[31:26] !== 0)
        begin
          $display("DBG completion opcode=%h record=%h wrapper_state=%0d sm_valid=%b rms_valid=%b sm_done=%b sm_error=%b rms_done=%b rms_error=%b",
            opcode,completion_record,dut.vector_wrapper.state,dut.vector_wrapper.sm_descriptor_valid,
            dut.vector_wrapper.rms_descriptor_valid,dut.vector_wrapper.sm_done,dut.vector_wrapper.sm_error,
            dut.vector_wrapper.rms_done,dut.vector_wrapper.rms_error);
          $fatal(1,"top completion/fault mismatch opcode=%h record=%h",opcode,completion_record);
        end
      @(negedge clk); completion_ready=1;
      @(posedge clk); #1; completion_ready=0;
    end
  endtask

  task expect_observed(input integer count,input integer rms_mode);
    begin
      if(observed_count !== count)
        $fatal(1,"DMA readback count mismatch got=%0d expected=%0d",observed_count,count);
      if(rms_mode==2) begin
        EXPECT_COMPUTE_WORDS
      end else if(rms_mode==0) begin
        EXPECT_SOFTMAX_WORDS
      end else begin
        EXPECT_RMS_WORDS
      end
      observed_count=0;
    end
  endtask

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    wait(state_debug==4'd1);
    INIT_WORDS
    submit_wait(320'hCOMPUTE_DESC,16'hTAG_COMPUTE,8'h02);
    submit_wait(320'hCOMPUTE_WB,16'hTAG_COMPUTEWB,8'h08);
    expect_observed(COMPUTE_COUNT,2);
    submit_wait(320'hSOFTMAX_DESC,16'hTAG_SM,8'h04);
    submit_wait(320'hSOFTMAX_WB,16'hTAG_SMWB,8'h08);
    expect_observed(SOFTMAX_COUNT,0);
    submit_wait(320'hRMS_DESC,16'hTAG_RMS,8'h05);
    submit_wait(320'hRMS_WB,16'hTAG_RMSWB,8'h08);
    expect_observed(RMS_COUNT,1);
    if(fault_valid || host_error) $fatal(1,"unexpected top-level vector fault");
    $display("PASS top-level SOFTMAX/RMSNORM length=LEN full-Bank1 and DMA golden readback");
    $finish;
  end
endmodule
"""


def build_tb(case: dict) -> str:
    length = case["length"]
    body = []
    for row, value in case["init"]:
        body.append(f"init_word(11'd{row},32'h{value:08x});")
    softmax_expected = [
        f"if(observed[{i}] !== 32'h{value:08x}) $fatal(1,\"SOFTMAX DMA golden mismatch word {i}\");"
        for i, value in enumerate(case["softmax_words"])
    ]
    compute_expected = [
        f"if(observed[{i}] !== 32'h{value:08x}) $fatal(1,\"COMPUTE DMA golden mismatch word {i}\");"
        for i, value in enumerate(case["compute_words"])
    ]
    rms_expected = [
        f"if(observed[{i}] !== 32'h{value:08x}) $fatal(1,\"RMSNORM DMA golden mismatch word {i}\");"
        for i, value in enumerate(case["rms_words"])
    ]
    tb = TB.replace("INIT_WORDS", "\n    ".join(body))
    tb = tb.replace("EXPECT_COMPUTE_WORDS", "\n        ".join(compute_expected))
    tb = tb.replace("EXPECT_SOFTMAX_WORDS", "\n        ".join(softmax_expected))
    tb = tb.replace("EXPECT_RMS_WORDS", "\n        ".join(rms_expected))
    replacements = {
        "COMPUTE_DESC": f"{case['compute_desc']:080x}",
        "COMPUTE_WB": f"{case['compute_wb']:080x}",
        "TAG_COMPUTEWB": f"{0xA300 + length:04x}",
        "TAG_COMPUTE": f"{0xA200 + length:04x}",
        "COMPUTE_COUNT": str(len(case["compute_words"])),
        "SOFTMAX_DESC": f"{case['softmax_desc']:080x}",
        "SOFTMAX_WB": f"{case['softmax_wb']:080x}",
        "RMS_DESC": f"{case['rms_desc']:080x}",
        "RMS_WB": f"{case['rms_wb']:080x}",
        "TAG_SMWB": f"{0xA800 + length:04x}",
        "TAG_SM": f"{0xA400 + length:04x}",
        "TAG_RMSWB": f"{0xA900 + length:04x}",
        "TAG_RMS": f"{0xA500 + length:04x}",
        "SOFTMAX_COUNT": str(len(case["softmax_words"])),
        "RMS_COUNT": str(len(case["rms_words"])),
        "LEN": str(length),
    }
    for key, value in replacements.items():
        tb = tb.replace(key, value)
    return tb


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is required")
class OrcusV2TopVectorTests(unittest.TestCase):
    def test_top_softmax_rmsnorm_all_supported_lengths(self):
        for length in (10, 64, 256):
            with self.subTest(length=length):
                case = make_case(length, 0x5EED)
                with tempfile.TemporaryDirectory() as temp:
                    temp_path = Path(temp)
                    tb_path, sim_path = temp_path / "tb.sv", temp_path / "sim.out"
                    tb_path.write_text(build_tb(case))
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
                    self.assertIn(f"PASS top-level SOFTMAX/RMSNORM length={length}", run_result.stdout)


if __name__ == "__main__":
    unittest.main()

# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Closed-loop M5.3/M6 descriptor programs through orcus_v2_top."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import compile_int4_chain_descriptors_v2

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


def _weights(rows: int, columns: int, seed: int):
    return tuple(
        tuple(((seed + out * 5 + feature * 3) % 16) - 8
              for feature in range(columns))
        for out in range(rows)
    )


def make_case(name: str) -> dict:
    if name == "M5.3":
        activations = (-4, 3, 7, -2, 1, -6, 5, 2)
        layers = (
            (_weights(8, 8, 3), 1 << 30, 30, False),
            (_weights(4, 8, 9), 1 << 30, 30, True),
        )
    elif name == "M6":
        activations = (-4, 3, 7, -2, 1, -6, 5, 2, -1, 4)
        layers = (
            (_weights(5, 10, 5), 1 << 30, 30, False),
            (_weights(3, 5, 11), 1 << 30, 30, True),
        )
    else:
        raise ValueError(name)
    return compile_int4_chain_descriptors_v2(
        activations, layers, output_iova=0x120000,
        tag_base=0x5300 if name == "M5.3" else 0x5600,
    )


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
  wire tile_ingress_valid; wire [31:0] tile_ingress_payload;
  wire [1:0] tile_ingress_destination; wire tile_ingress_last;
  wire ring_result_valid; wire [79:0] ring_result;
  wire [63:0] forbidden_intermediate_bytes, forbidden_kv_bytes;
  wire [63:0] final_output_egress_bytes, dma_write_bytes, dma_read_bytes;
  wire traffic_overflow;

  integer observed_count=0; reg [31:0] observed[0:15]; integer timeout;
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
    .ring_result_ready(1'b1),.ring_result(ring_result),
    .host_forbidden_intermediate_bytes(forbidden_intermediate_bytes),
    .host_forbidden_kv_bytes(forbidden_kv_bytes),
    .host_final_output_egress_bytes(final_output_egress_bytes),
    .host_dma_write_bytes(dma_write_bytes),.host_dma_read_bytes(dma_read_bytes),
    .host_traffic_counter_overflow(traffic_overflow)
  );

  task init_word(input [10:0] global_word,input [31:0] value);
    begin
      @(negedge clk); init_enable=1; init_valid=1;
      init_global_word_addr=global_word; init_data=value; #1;
      if(init_ready !== 1'b1) $fatal(1,"initialization write not granted global_word=%0d",global_word);
      @(posedge clk); #1; init_valid=0;
    end
  endtask

  task submit_wait(input [319:0] desc,input [15:0] tag,input [7:0] opcode);
    begin
      @(negedge clk); init_enable=0; host_descriptor=desc; host_valid=1; #1;
      if(host_ready !== 1'b1) $fatal(1,"descriptor not ready opcode=%h",opcode);
      @(posedge clk); #1; host_valid=0;
      if(host_error) $fatal(1,"descriptor rejected opcode=%h tag=%h",opcode,tag);
      timeout=0;
      while(completion_valid !== 1'b1 && timeout<1600) begin
        @(posedge clk); #1; timeout=timeout+1;
      end
      if(completion_valid !== 1'b1)
        $fatal(1,"completion timeout opcode=%h tag=%h state=%0d active=%h fault=%b",
          opcode,tag,state_debug,dut.engine_descriptor,fault_valid);
      if(completion_record[15:0] !== tag || completion_record[23:16] !== opcode ||
         completion_record[25:24] !== 0 || completion_record[31:26] !== 0)
        $fatal(1,"completion mismatch opcode=%h tag=%h record=%h",opcode,tag,completion_record);
      @(negedge clk); completion_ready=1;
      @(posedge clk); #1; completion_ready=0;
    end
  endtask

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    wait(state_debug==4'd1);
    INIT_WORDS
    PROGRAM_DESCRIPTORS
    if(observed_count !== FINAL_WORD_COUNT)
      $fatal(1,"final DMA word count=%0d expected=%0d",observed_count,FINAL_WORD_COUNT);
    FINAL_WORD_CHECKS
    if(forbidden_intermediate_bytes !== 64'd0 || forbidden_kv_bytes !== 64'd0)
      $fatal(1,"forbidden host traffic intermediate=%0d kv=%0d",
        forbidden_intermediate_bytes,forbidden_kv_bytes);
    if(final_output_egress_bytes !== FINAL_BYTES || dma_write_bytes !== FINAL_BYTES ||
       dma_read_bytes !== 64'd0 || traffic_overflow)
      $fatal(1,"host traffic ledger mismatch final=%0d write=%0d read=%0d overflow=%b",
        final_output_egress_bytes,dma_write_bytes,dma_read_bytes,traffic_overflow);
    if(fault_valid || host_error) $fatal(1,"unexpected top-level fault");
    $display("PASS TOP_LAYER_CHAIN CASE=CASE_NAME DESCRIPTORS=DESCRIPTOR_COUNT FINAL_BYTES=FINAL_BYTES");
    $finish;
  end
endmodule
"""


def build_tb(case: dict, name: str) -> str:
    init_lines = []
    for address, value in case["bank0_init"]:
        init_lines.append(
            f"init_word(11'd{address // 4},32'h{value & 0xffffffff:08x});"
        )
    for address, value in case["bank1_init"]:
        global_word = 512 + (address - 2048) // 4
        init_lines.append(
            f"init_word(11'd{global_word},32'h{value & 0xffffffff:08x});"
        )

    program_lines = []
    for item in case["descriptors"]:
        program_lines.append(
            f"submit_wait(320'h{item['descriptor']:080x},"
            f"16'h{item['tag']:04x},8'h{item['opcode']:02x});"
        )
        if item["kind"] == "compute":
            values = list(item["expected_accumulators"])
            values.extend([0] * (4 - len(values)))
            for lane, value in enumerate(values):
                row = (item["accumulator_base"] - 2048) // 4 + lane
                program_lines.append(
                    f"if(dut.local_sram.g_legacy_bank[1].mem[9'd{row}] !== "
                    f"32'h{value & 0xffffffff:08x}) "
                    f"$fatal(1,\"Bank1 accumulator mismatch layer={item['layer']} group={item['group']} lane={lane}\");"
                )
        elif item["kind"] == "requantize":
            for word_index, value in enumerate(item["expected_packed_words"]):
                row = (item["output_base"] - 2048) // 4 + word_index
                program_lines.append(
                    f"if(dut.local_sram.g_legacy_bank[1].mem[9'd{row}] !== "
                    f"32'h{value:08x}) "
                    f"$fatal(1,\"Bank1 requantized activation mismatch layer={item['layer']} word={word_index}\");"
                )
        elif item["kind"] == "activation_stage":
            row = (item["destination_address"] - 2048) // 4
            program_lines.append(
                f"if(dut.local_sram.g_legacy_bank[1].mem[9'd{row}] !== "
                f"32'h{item['expected_word']:08x}) "
                f"$fatal(1,\"Bank1 ring activation mismatch layer={item['layer']} tile={item['tile']} k={item['k_row']}\");"
            )

    final_checks = []
    for index, word in enumerate(case["final_output_words"]):
        final_checks.append(
            f"if(observed[{index}] !== 32'h{word:08x}) "
            f"$fatal(1,\"final DMA output mismatch word={index}\");"
        )

    replacements = {
        "INIT_WORDS": "\n    ".join(init_lines),
        "PROGRAM_DESCRIPTORS": "\n    ".join(program_lines),
        "FINAL_WORD_CHECKS": "\n    ".join(final_checks),
        "FINAL_WORD_COUNT": str(len(case["final_output_words"])),
        "FINAL_BYTES": str(len(case["final_output_words"]) * 4),
        "CASE_NAME": name,
        "DESCRIPTOR_COUNT": str(len(case["descriptors"])),
    }
    tb = TB
    for key, value in replacements.items():
        tb = tb.replace(key, value)
    return tb


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                     "Icarus Verilog is required")
class OrcusV2TopLayerChainTests(unittest.TestCase):
    def _run_case(self, name: str):
        case = make_case(name)
        tb_text = build_tb(case, name)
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
            self.assertIn(f"PASS TOP_LAYER_CHAIN CASE={name}", run_result.stdout)

    def test_top_m53_8_to_8_to_4_descriptor_chain(self):
        self._run_case("M5.3")

    def test_top_m6_10_to_5_to_3_descriptor_chain(self):
        self._run_case("M6")


if __name__ == "__main__":
    unittest.main()

# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Closed-loop ORCUS top-level M8 sequence matrix with real descriptor/DMA/SRAM paths."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import compile_m8_block_descriptors_v2
from orcus.transformer_block import TransformerBlock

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


def _identity(width=16):
    return tuple(tuple(1 if row == col else 0 for col in range(width))
                 for row in range(width))


def _block():
    return TransformerBlock(
        name="M8-CLOSED-LOOP-REV157",
        num_heads=2,
        q_weights=_identity(),
        k_weights=_identity(),
        v_weights=_identity(),
        ffn1_weights=_identity(),
        ffn2_weights=_identity(),
        projection_shift=1,
        score_shift=0,
        ffn1_shift=1,
        ffn2_shift=1,
        gamma_attn=(1,) * 16,
        gamma_ffn=(1,) * 16,
        causal=True,
    )


def _tokens(sequence):
    return tuple(tuple(((token * 3 + feature * 5) % 16) - 8
                       for feature in range(16))
                 for token in range(sequence))


def _render_tb(compiled):
    descriptors = compiled["descriptor_words"]
    host_base = compiled["host_iova_base"]
    host_end = compiled["host_iova_end"]
    host_count = (host_end - host_base) // 4
    host_words = [0] * host_count
    for address, word in compiled["host_memory_words"]:
        host_words[(address - host_base) // 4] = word
    output_base = compiled["output_iova_base"]
    sequence = compiled["shape"]["sequence"]
    expected_words = [word for pair in compiled["expected_output_words"] for word in pair]
    init_words = compiled["bank1_init"]

    descriptor_init = "\n".join(
        f"    descriptor_mem[{i}]=320'h{word:080x};"
        for i, word in enumerate(descriptors)
    )
    host_init = "\n".join(
        f"    host_mem[{i}]=32'h{word:08x};"
        for i, word in enumerate(host_words)
    )
    expected_init = "\n".join(
        f"    expected_mem[{i}]=32'h{word:08x};"
        for i, word in enumerate(expected_words)
    )
    init_calls = "\n".join(
        f"    init_word(11'd{global_word},32'h{word:08x});"
        for global_word, word in init_words
    )
    tb = f"""`timescale 1ns/1ps
module tb;
  localparam integer DESC_COUNT={len(descriptors)};
  localparam integer HOST_WORD_COUNT={host_count};
  localparam integer OUTPUT_WORD_COUNT={sequence*2};
  localparam integer SEQUENCE_LENGTH={sequence};
  localparam [61:0] HOST_BASE=62'h{host_base:016x};
  localparam [61:0] OUTPUT_BASE=62'h{output_base:016x};

  reg clk=0; always #5 clk=~clk;
  reg rst=1;
  reg host_valid=0; wire host_ready; reg [319:0] host_descriptor=0; wire host_error;
  reg init_enable=0, init_valid=0; wire init_ready;
  reg [10:0] init_global_word_addr=0; reg [31:0] init_data=0;

  wire dma_ar_valid; reg dma_ar_ready=1; wire [61:0] dma_ar_addr; wire [4:0] dma_ar_burst_words;
  reg dma_r_valid=0; wire dma_r_ready; reg [31:0] dma_r_data=0; reg dma_r_last=0; reg dma_r_error=0;
  wire dma_aw_valid; reg dma_aw_ready=1; wire [61:0] dma_aw_addr; wire [4:0] dma_aw_burst_words;
  wire dma_w_valid; reg dma_w_ready=1; wire [31:0] dma_w_data; wire dma_w_last;
  wire dma_b_valid; wire dma_b_ready; reg dma_b_error=0;

  wire completion_valid; reg completion_ready=1; wire [63:0] completion_record;
  wire fault_valid; wire [3:0] fault_code; wire [7:0] fault_opcode;
  wire [10:0] fault_global_word_addr; wire [1:0] fault_bank; wire [2:0] fault_client;
  wire [3:0] state_debug;
  wire tile_ingress_valid; reg tile_ingress_ready=1; wire [31:0] tile_ingress_payload;
  wire [1:0] tile_ingress_destination; wire tile_ingress_last;
  wire ring_result_valid; reg ring_result_ready=1; wire [79:0] ring_result;

  wire [63:0] host_dma_read_address_handshakes, host_dma_read_bytes;
  wire [63:0] host_dma_write_address_handshakes, host_dma_write_bytes;
  wire [63:0] host_initialization_preload_bytes, host_allowed_input_ingress_bytes;
  wire [63:0] host_final_output_egress_bytes, host_forbidden_intermediate_bytes;
  wire [63:0] host_forbidden_kv_bytes; wire host_traffic_counter_overflow;

  reg [319:0] descriptor_mem[0:DESC_COUNT-1];
  reg [31:0] host_mem[0:HOST_WORD_COUNT-1];
  reg [31:0] out_mem[0:OUTPUT_WORD_COUNT-1];
  reg [31:0] expected_mem[0:OUTPUT_WORD_COUNT-1];

  reg read_pending=0; reg [61:0] read_addr_q=0; reg [4:0] read_remaining_q=0;
  reg [61:0] write_addr_q=0; reg write_response_pending=0;
  integer read_index, output_index, i, timeout;

  assign dma_b_valid = write_response_pending;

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
    .completion_valid(completion_valid),.completion_ready(completion_ready),.completion_record(completion_record),
    .fault_valid(fault_valid),.fault_code(fault_code),.fault_opcode(fault_opcode),
    .fault_global_word_addr(fault_global_word_addr),.fault_bank(fault_bank),.fault_client(fault_client),
    .state_debug(state_debug),.tile_ingress_valid(tile_ingress_valid),.tile_ingress_ready(tile_ingress_ready),
    .tile_ingress_payload(tile_ingress_payload),.tile_ingress_destination(tile_ingress_destination),
    .tile_ingress_last(tile_ingress_last),.ring_result_valid(ring_result_valid),
    .ring_result_ready(ring_result_ready),.ring_result(ring_result),
    .host_dma_read_address_handshakes(host_dma_read_address_handshakes),
    .host_dma_read_bytes(host_dma_read_bytes),
    .host_dma_write_address_handshakes(host_dma_write_address_handshakes),
    .host_dma_write_bytes(host_dma_write_bytes),
    .host_initialization_preload_bytes(host_initialization_preload_bytes),
    .host_allowed_input_ingress_bytes(host_allowed_input_ingress_bytes),
    .host_final_output_egress_bytes(host_final_output_egress_bytes),
    .host_forbidden_intermediate_bytes(host_forbidden_intermediate_bytes),
    .host_forbidden_kv_bytes(host_forbidden_kv_bytes),
    .host_traffic_counter_overflow(host_traffic_counter_overflow)
  );

  always @(posedge clk) begin
    if(rst) begin
      dma_r_valid<=0; dma_r_data<=0; dma_r_last<=0; read_pending<=0;
      read_addr_q<=0; read_remaining_q<=0; write_addr_q<=0; write_response_pending<=0;
    end else begin
      if(dma_ar_valid && dma_ar_ready) begin
        if(read_pending) $fatal(1,"overlapping host read bursts");
        read_pending<=1; read_addr_q<=dma_ar_addr; read_remaining_q<=dma_ar_burst_words;
      end
      if(!dma_r_valid && read_pending) begin
        read_index=(read_addr_q-HOST_BASE)>>2;
        if(read_index<0 || read_index>=HOST_WORD_COUNT) $fatal(1,"host read outside input image: %h",read_addr_q);
        dma_r_valid<=1; dma_r_data<=host_mem[read_index];
        dma_r_last<=(read_remaining_q==1);
      end
      if(dma_r_valid && dma_r_ready) begin
        dma_r_valid<=0; read_addr_q<=read_addr_q+4;
        read_remaining_q<=read_remaining_q-1'b1;
        if(read_remaining_q==1) read_pending<=0;
      end
      if(dma_aw_valid && dma_aw_ready) write_addr_q<=dma_aw_addr;
      if(dma_w_valid && dma_w_ready) begin
        output_index=(write_addr_q-OUTPUT_BASE)>>2;
        if(output_index<0 || output_index>=OUTPUT_WORD_COUNT) $fatal(1,"output write outside final-output image: %h",write_addr_q);
        out_mem[output_index]<=dma_w_data;
        write_addr_q<=write_addr_q+4;
        if(dma_w_last) write_response_pending<=1;
      end
      if(write_response_pending && dma_b_ready) write_response_pending<=0;
    end
  end

  task init_word(input [10:0] address,input [31:0] value);
    begin
      @(negedge clk); init_enable=1; init_valid=1;
      init_global_word_addr=address; init_data=value;
      while(init_ready!==1'b1) @(negedge clk);
      @(posedge clk); #1; init_valid=0;
    end
  endtask

  task submit_wait(input [319:0] descriptor);
    reg [15:0] expected_tag; reg [7:0] expected_opcode;
    begin
      expected_tag=descriptor[60:45]; expected_opcode=descriptor[7:0];
      @(negedge clk); host_descriptor=descriptor; host_valid=1;
      while(host_ready!==1'b1) @(negedge clk);
      @(posedge clk); #1; host_valid=0;
      timeout=0;
      while(completion_valid!==1'b1 && fault_valid!==1'b1 && timeout<200000) begin
        @(posedge clk); #1; timeout=timeout+1;
      end
      if(fault_valid) $fatal(1,"M8 descriptor fault opcode=%h code=%h address=%h seq_state=%0d pp_state=%0d asm_idx=%0d len=%0d",fault_opcode,fault_code,fault_global_word_addr,dut.state_debug,dut.postprocess_engine.state,dut.postprocess_engine.asm_feature_index_q,dut.postprocess_engine.length_q);
      if(completion_valid!==1'b1) $fatal(1,"M8 descriptor timeout opcode=%h tag=%h",expected_opcode,expected_tag);
      if(completion_record[15:0]!==expected_tag || completion_record[23:16]!==expected_opcode)
        $fatal(1,"completion mismatch got=%h expected_tag=%h expected_opcode=%h",completion_record,expected_tag,expected_opcode);
    end
  endtask

  initial begin
    for(i=0;i<HOST_WORD_COUNT;i=i+1) host_mem[i]=0;
    for(i=0;i<OUTPUT_WORD_COUNT;i=i+1) begin out_mem[i]=0; expected_mem[i]=0; end
    DESCRIPTOR_INIT
    HOST_INIT
    EXPECTED_INIT
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    wait(state_debug==4'd1);
    INIT_CALLS
    @(negedge clk); init_enable=0; init_valid=0;
    for(i=0;i<DESC_COUNT;i=i+1) submit_wait(descriptor_mem[i]);
    for(i=0;i<OUTPUT_WORD_COUNT;i=i+1)
      if(out_mem[i] !== expected_mem[i]) $fatal(1,"M8 final output mismatch word=%0d got=%h expected=%h",i,out_mem[i],expected_mem[i]);
    if(host_forbidden_intermediate_bytes !== 0 || host_forbidden_kv_bytes !== 0)
      $fatal(1,"M8 zero-spill boundary violated intermediate=%0d kv=%0d",host_forbidden_intermediate_bytes,host_forbidden_kv_bytes);
    if(host_traffic_counter_overflow) $fatal(1,"M8 host-boundary counter overflow");
    if(host_final_output_egress_bytes !== SEQUENCE_LENGTH*8)
      $fatal(1,"final output egress count mismatch got=%0d expected=%0d",host_final_output_egress_bytes,SEQUENCE_LENGTH*8);
    if(host_allowed_input_ingress_bytes == 0 || host_initialization_preload_bytes == 0)
      $fatal(1,"expected weight/input ingress handshakes were not observed");
    if(fault_valid || host_error) $fatal(1,"unexpected M8 top-level fault");
    $display("PASS M8 top-level closed-loop sequence=%0d descriptors=%0d forbidden_intermediate_bytes=%0d forbidden_kv_bytes=%0d",
             SEQUENCE_LENGTH,DESC_COUNT,host_forbidden_intermediate_bytes,host_forbidden_kv_bytes);
    $finish;
  end
endmodule
"""
    return (
        tb.replace("DESCRIPTOR_INIT", descriptor_init)
          .replace("HOST_INIT", host_init)
          .replace("EXPECTED_INIT", expected_init)
          .replace("INIT_CALLS", init_calls)
    )


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is required")
class M8TopClosedLoopMatrixTests(unittest.TestCase):
    def test_m8_top_level_seq10_64_256_zero_spill(self):
        for sequence in (10, 64, 256):
            with self.subTest(sequence=sequence):
                compiled = compile_m8_block_descriptors_v2(_block(), _tokens(sequence))
                tb = _render_tb(compiled)
                with tempfile.TemporaryDirectory() as temp:
                    tb_path, sim_path = Path(temp) / "m8_top_tb.sv", Path(temp) / "m8_top_sim.out"
                    tb_path.write_text(tb)
                    comp = subprocess.run(
                        ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                         *map(str, SOURCES), str(tb_path)],
                        cwd=ROOT, text=True, capture_output=True, check=False,
                    )
                    self.assertEqual(comp.returncode, 0, comp.stdout + comp.stderr)
                    run = subprocess.run(
                        ["vvp", str(sim_path)], cwd=ROOT, text=True,
                        capture_output=True, check=False,
                    )
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                    self.assertIn("PASS M8 top-level closed-loop", run.stdout)
                    self.assertIn("forbidden_intermediate_bytes=0 forbidden_kv_bytes=0", run.stdout)

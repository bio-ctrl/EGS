# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Rev 1.5.7 QK score-stream producer backpressure and Softmax consumer regressions."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import (
    encode_descriptor_v2, integer_softmax_int4, pack_int4, qk_score_int4,
)

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2"
QK = RTL / "orcus_v2_qk_score_engine.sv"
VECTOR = RTL / "orcus_v2_vector_wrapper.sv"
UNITS = RTL / "orcus_v2_vector_units.sv"
SRAM = RTL / "orcus_v2_sram_kv.sv"


def _pack16(values):
    return pack_int4(values[:8]) | (pack_int4(values[8:16]) << 32)


QUERY = (1, -2, 3, -4, 5, -6, 7, -8, 1, 2, 3, 4, 5, 6, 7, -8)
KEY_ROWS = tuple(
    tuple(((key * 3 + lane * 5 + 7) % 16) - 8 for lane in range(16))
    for key in range(256)
)
EXPECTED_SCORES = qk_score_int4(
    QUERY, KEY_ROWS, feature_offset=5, feature_count=5, score_shift=1
)
QK_DESC = encode_descriptor_v2(
    0x0E, 1, 256,
    ((0, 2048), (0, 4096), (0, 2080), (0, 2056)),
    op_arg0=0x54, op_arg1=1, descriptor_tag=0x1570,
)

PROB_SCORES = (-2, 4, 1, 7, -8, 0, 3, -1, 2, 6)
PROBABILITIES = integer_softmax_int4(PROB_SCORES)
PROB_DESC = encode_descriptor_v2(
    0x0E, 1, len(PROB_SCORES),
    ((0, 2048), (0, 4096), (0, 2064), (0, 2056)),
    op_arg0=0x54, op_arg1=1, descriptor_tag=0x1571,
)


QK_TB = r"""`timescale 1ns/1ps
module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, cmd_valid=0; reg [319:0] descriptor=320'hQK_DESC;
  wire cmd_ready, done, error; wire [15:0] completed_units;
  wire [11:0] rd_req; wire [107:0] rd_addr; wire [11:0] rd_grant=12'h008;
  reg [383:0] rd_client_data=0;
  wire [7:0] wr_req; wire [71:0] wr_addr; wire [255:0] wr_data;
  wire [7:0] wr_grant=8'h00;
  wire krow_lock_req, krow_lock_release, krow_req;
  wire [7:0] krow_index; reg lock_active=0, krow_valid_q=0;
  reg [63:0] krow_data_q=0;
  wire krow_lock_grant=krow_lock_req && !lock_active;
  wire krow_ready=lock_active, krow_valid=krow_valid_q;
  wire [63:0] krow_data=krow_data_q;
  wire krow_range_valid=1'b1;
  wire score_stream_valid, score_stream_last;
  wire [31:0] score_stream_data;
  reg score_stream_ready=0, softmax_done=0, softmax_error=0;
  reg [31:0] bank1[0:255]; reg [63:0] key_rows[0:255];
  reg [31:0] expected[0:255];
  integer i, cycles=0, accepted=0, timeout=0; reg stalled=0; reg [31:0] held_data=0; reg held_last=0;
  wire qk_stream_fire=score_stream_valid && score_stream_ready;

  orcus_v2_qk_score_engine dut(
    .clk(clk),.rst(rst),.cmd_valid(cmd_valid),.cmd_ready(cmd_ready),
    .descriptor(descriptor),.done(done),.error(error),.completed_units(completed_units),
    .rd_req(rd_req),.rd_addr(rd_addr),.rd_grant(rd_grant),.rd_client_data(rd_client_data),
    .wr_req(wr_req),.wr_addr(wr_addr),.wr_data(wr_data),.wr_grant(wr_grant),
    .krow_lock_req(krow_lock_req),.krow_lock_grant(krow_lock_grant),
    .krow_lock_release(krow_lock_release),.krow_req(krow_req),.krow_index(krow_index),
    .krow_ready(krow_ready),.krow_valid(krow_valid),.krow_data(krow_data),
    .krow_range_valid(krow_range_valid),
    .score_stream_valid(score_stream_valid),.score_stream_ready(score_stream_ready),
    .score_stream_data(score_stream_data),.score_stream_last(score_stream_last),
    .softmax_done(softmax_done),.softmax_error(softmax_error)
  );

  always @(posedge clk) begin
    if(rst) begin
      cycles<=0; rd_client_data<=0; lock_active<=0; krow_valid_q<=0;
    end else begin
      cycles<=cycles+1;
      rd_client_data<=0;
      if(rd_req[3] && rd_grant[3])
        rd_client_data[96 +: 32] <= bank1[rd_addr[27 +: 9]];
      if(wr_req[3]) $fatal(1,"fused QK stream illegally materialized scores in Bank 1");
      if(krow_lock_grant) lock_active<=1;
      if(krow_lock_release) lock_active<=0;
      krow_valid_q<=krow_req && krow_ready;
      if(krow_req && krow_ready) krow_data_q<=key_rows[krow_index];
      // Deliberately insert periodic downstream stalls. The producer must
      // retain valid/data/last and must not advance its FIFO head until ready.
      score_stream_ready <= ((cycles % 7) != 0);
      if(stalled && (!score_stream_valid || score_stream_data !== held_data || score_stream_last !== held_last))
        $fatal(1,"score stream valid/data/last changed under backpressure");
      if(score_stream_valid && !score_stream_ready) begin
        if(!stalled) begin held_data=score_stream_data; held_last=score_stream_last; end
        stalled=1;
      end else if(qk_stream_fire) begin
        stalled=0;
      end
      if(qk_stream_fire) begin
        if(score_stream_data !== expected[accepted])
          $fatal(1,"score stream mismatch index=%0d got=%h expected=%h",accepted,score_stream_data,expected[accepted]);
        if(score_stream_last !== (accepted==255))
          $fatal(1,"score_stream_last misplaced at index=%0d",accepted);
        accepted=accepted+1;
        if(accepted==256) softmax_done<=1;
      end
    end
  end

  initial begin
    for(i=0;i<256;i=i+1) begin bank1[i]=0; key_rows[i]=0; expected[i]=0; end
    bank1[0]=32'hQ0; bank1[1]=32'hQ1; bank1[2]=32'h00000001;
    KEY_INIT
    EXPECTED_INIT
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    if(!cmd_ready) $fatal(1,"QK stream engine not ready after reset");
    cmd_valid=1; @(posedge clk); #1; cmd_valid=0;
    while(done!==1'b1 && error!==1'b1 && timeout<700) begin
      @(posedge clk); #1; timeout=timeout+1;
    end
    if(error) $fatal(1,"fused QK stream engine error");
    if(done!==1'b1) $fatal(1,"fused QK stream did not complete");
    if(accepted!=256 || completed_units!=256)
      $fatal(1,"stream count/completion mismatch accepted=%0d units=%0d",accepted,completed_units);
    if(lock_active || krow_lock_req || krow_lock_release)
      $fatal(1,"K-row reservation not released after Softmax completion");
    if(wr_req!=0) $fatal(1,"unexpected Bank-1 score write request");
    $display("PASS Rev 1.5.7 QK stream: 256 ordered scores, backpressure, exact last, zero score writes");
    $finish;
  end
endmodule
"""


VECTOR_TB = r"""`timescale 1ns/1ps
module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, cmd_valid=0; reg [319:0] descriptor=320'hPROB_DESC;
  wire cmd_ready, done, error; wire [15:0] completed_units;
  wire [7:0] vwr; wire [71:0] vwa; wire [255:0] vwd;
  wire [11:0] vrd; wire [107:0] vra;
  wire [7:0] wr_grant; wire [11:0] rd_grant; wire [383:0] rd_data;
  wire [3:0] collision_fault; wire [11:0] fault_client_id; wire [71:0] fault_address_bus;
  reg stream_valid=0; wire stream_ready; reg [31:0] stream_data=0; reg stream_last=0;
  reg [7:0] ext_wr=0; reg [71:0] ext_wa=0; reg [255:0] ext_wd=0;
  reg [11:0] ext_rd=0; reg [107:0] ext_ra=0;
  wire [7:0] wr_req=vwr|ext_wr; wire [71:0] wr_addr=vwa|ext_wa; wire [255:0] wr_data=vwd|ext_wd;
  wire [11:0] rd_req=vrd|ext_rd; wire [107:0] rd_addr=vra|ext_ra;
  integer i, timeout=0; reg [31:0] got;
  orcus_v2_sram_kv mem(.clk(clk),.rst(rst),.wr_req(wr_req),.wr_addr(wr_addr),.wr_data(wr_data),
    .wr_grant(wr_grant),.rd_req(rd_req),.rd_addr(rd_addr),.rd_grant(rd_grant),
    .rd_client_data(rd_data),.collision_fault(collision_fault),
    .fault_client_id(fault_client_id),.fault_address_bus(fault_address_bus));
  orcus_v2_vector_wrapper dut(.clk(clk),.rst(rst),.cmd_valid(cmd_valid),.cmd_ready(cmd_ready),
    .descriptor(descriptor),.done(done),.error(error),.completed_units(completed_units),
    .wr_req(vwr),.wr_addr(vwa),.wr_data(vwd),.wr_grant(wr_grant),
    .rd_req(vrd),.rd_addr(vra),.rd_grant(rd_grant),.rd_client_data(rd_data),
    .score_stream_valid(stream_valid),.score_stream_ready(stream_ready),
    .score_stream_data(stream_data),.score_stream_last(stream_last));
  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    if(!cmd_ready) $fatal(1,"vector stream consumer not ready");
    cmd_valid=1; @(posedge clk); #1; cmd_valid=0;
    for(i=0;i<10;i=i+1) begin
      @(negedge clk); stream_valid=1; stream_data=STREAM_SCORE_i; stream_last=(i==9);
      while(!stream_ready) @(negedge clk);
      @(posedge clk); #1; stream_valid=0;
    end
    timeout=0;
    while(done!==1'b1 && error!==1'b1 && timeout<512) begin
      @(posedge clk); #1; timeout=timeout+1;
    end
    if(error) $fatal(1,"vector Softmax stream consumer error");
    if(done!==1'b1 || completed_units!=10) $fatal(1,"vector stream Softmax did not complete");
    for(i=0;i<2;i=i+1) begin
      @(negedge clk); ext_rd=0; ext_ra=0; ext_rd[3]=1; ext_ra[27 +: 9]=((2064-2048)/4)+i; #1;
      if(!rd_grant[3]) $fatal(1,"output readback grant missing");
      @(posedge clk); #1; got=rd_data[96 +: 32]; ext_rd=0;
      if(got !== EXPECTED_WORD_i) $fatal(1,"Softmax output mismatch row=%0d got=%h expected=%h",i,got,EXPECTED_WORD_i);
    end
    $display("PASS Rev 1.5.7 Softmax consumer: stream capture, integer golden and output writeback");
    $finish;
  end
endmodule
"""


def _replace_tokens(template: str, values: dict[str, str]) -> str:
    for token, value in values.items():
        template = template.replace(token, value)
    return template


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is required")
class OrcusV2QKSoftmaxStreamTests(unittest.TestCase):
    def test_descriptor_golden_acceptance_and_fail_closed_rules(self):
        # encode_descriptor_v2 itself validates the accepted canonical layout.
        from orcus.orcus_v2_golden import decode_descriptor_v2
        decoded = decode_descriptor_v2(QK_DESC)
        self.assertEqual(decoded["opcode"], 0x0E)
        self.assertEqual(decoded["length"], 256)
        with self.assertRaises(ValueError):
            encode_descriptor_v2(0x0E, 1, 256,
                ((0, 2048), (0, 4096), (0, 2056), (0, 2056)),
                op_arg0=0x54, op_arg1=1)
        with self.assertRaises(ValueError):
            encode_descriptor_v2(0x0E, 1, 256,
                ((0, 2048), (0, 4096), (0, 3000), (0, 2056)),
                op_arg0=0x54, op_arg1=1)

    def test_qk_producer_backpressure_and_exact_ordered_stream(self):
        key_init = "\n".join(
            f"    key_rows[{i}]=64'h{_pack16(row):016x};" for i, row in enumerate(KEY_ROWS)
        )
        expected_init = "\n".join(
            f"    expected[{i}]=32'h{score & 0xffffffff:08x};" for i, score in enumerate(EXPECTED_SCORES)
        )
        tb = _replace_tokens(QK_TB, {
            "QK_DESC": f"{QK_DESC:080x}",
            "Q0": f"{pack_int4(QUERY[:8]):08x}",
            "Q1": f"{pack_int4(QUERY[8:]):08x}",
            "KEY_INIT": key_init,
            "EXPECTED_INIT": expected_init,
        })
        with tempfile.TemporaryDirectory() as temp:
            tb_path, sim_path = Path(temp) / "tb.sv", Path(temp) / "sim.out"
            tb_path.write_text(tb)
            comp = subprocess.run(["iverilog","-g2012","-s","tb","-o",str(sim_path),str(QK),str(tb_path)],
                                  cwd=ROOT,text=True,capture_output=True,check=False)
            self.assertEqual(comp.returncode,0,comp.stdout+comp.stderr)
            run = subprocess.run(["vvp",str(sim_path)],cwd=ROOT,text=True,capture_output=True,check=False)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            self.assertIn("PASS Rev 1.5.7 QK stream",run.stdout)

    def test_softmax_consumer_captures_stream_and_writes_integer_golden(self):
        score_init = "\n".join(
            f"      @(negedge clk); stream_valid=1; stream_data=32'h{score & 0xffffffff:08x}; stream_last=(i=={len(PROB_SCORES)-1});"
            for i, score in enumerate(PROB_SCORES)
        )
        expected_words = [
            pack_int4(PROBABILITIES[:8]),
            pack_int4(PROBABILITIES[8:]),
        ]
        tb = _replace_tokens(VECTOR_TB, {
            "PROB_DESC": f"{PROB_DESC:080x}",
            "STREAM_SCORE_i": "stream_score[i]",
            "EXPECTED_WORD_i": "expected_words[i]",
        })
        # Replace the simple stream loop with an indexed, generated score array.
        tb = tb.replace("integer i, timeout=0; reg [31:0] got;",
                         "integer i, timeout=0; reg [31:0] got; reg [31:0] stream_score[0:9]; reg [31:0] expected_words[0:1];")
        init = "\n".join(
            [f"    stream_score[{i}]=32'h{score & 0xffffffff:08x};" for i,score in enumerate(PROB_SCORES)] +
            [f"    expected_words[{i}]=32'h{word:08x};" for i,word in enumerate(expected_words)]
        )
        tb = tb.replace("    repeat(3) @(posedge clk);", init+"\n    repeat(3) @(posedge clk);")
        tb = tb.replace("stream_data=STREAM_SCORE_i;", "stream_data=stream_score[i];")
        tb = tb.replace("if(got !== EXPECTED_WORD_i)", "if(got !== expected_words[i])")
        with tempfile.TemporaryDirectory() as temp:
            tb_path, sim_path = Path(temp) / "tb.sv", Path(temp) / "sim.out"
            tb_path.write_text(tb)
            comp = subprocess.run(["iverilog","-g2012","-s","tb","-o",str(sim_path),
                                   str(SRAM),str(UNITS),str(VECTOR),str(tb_path)],
                                  cwd=ROOT,text=True,capture_output=True,check=False)
            self.assertEqual(comp.returncode,0,comp.stdout+comp.stderr)
            run = subprocess.run(["vvp",str(sim_path)],cwd=ROOT,text=True,capture_output=True,check=False)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            self.assertIn("PASS Rev 1.5.7 Softmax consumer",run.stdout)

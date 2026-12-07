# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus + Python-golden tests for Rev 1.4 vector SRAM wrapper and watchdog bound."""
from __future__ import annotations
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from orcus.orcus_v2_golden import encode_descriptor_v2, integer_softmax_int4, rms_norm_int4

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2"
SRAM = RTL / "orcus_v2_sram_kv.sv"
UNITS = RTL / "orcus_v2_vector_units.sv"
WRAPPER = RTL / "orcus_v2_vector_wrapper.sv"


def pack_int4_word(values):
    result = 0
    for lane, value in enumerate(values[:8]):
        result |= (value & 0xF) << (4 * lane)
    return result


def make_case(length, seed):
    rng = random.Random(seed + length)
    scores = [rng.randint(-12, 12) for _ in range(length)]
    mask = [True] + [rng.random() > 0.2 for _ in range(length - 1)]
    probabilities = integer_softmax_int4(scores, mask)
    x = [rng.randint(-8, 7) for _ in range(length)]
    gamma = [rng.randint(-8, 7) for _ in range(length)]
    y = rms_norm_int4(x, gamma)
    mask_words = []
    for base in range(0, length, 32):
        word = sum((1 << bit) for bit in range(min(32, length - base)) if mask[base + bit])
        mask_words.append(word)
    softmax_words = [pack_int4_word(probabilities[base:base + 8]) for base in range(0, length, 8)]
    x_words = [pack_int4_word(x[base:base + 8]) for base in range(0, length, 8)]
    gamma_words = [pack_int4_word(gamma[base:base + 8]) for base in range(0, length, 8)]
    rms_words = [pack_int4_word(y[base:base + 8]) for base in range(0, length, 8)]

    scores_addr = 2048
    mask_addr = scores_addr + 4 * length
    output_addr = mask_addr + 4 * len(mask_words)
    span = 4 * ((length + 7) // 8)
    x_addr, gamma_addr, y_addr = 2048, 2048 + span, 2048 + 2 * span
    softmax_desc = encode_descriptor_v2(
        0x04, 0, length,
        ((0, scores_addr), (0, mask_addr), (0, output_addr), (0, 0)),
        descriptor_tag=0x4400 + length,
    )
    rms_desc = encode_descriptor_v2(
        0x05, 0, length,
        ((0, x_addr), (0, gamma_addr), (0, y_addr), (0, 0)),
        descriptor_tag=0x5500 + length,
    )

    softmax_writes = [(row, value & 0xFFFFFFFF) for row, value in enumerate(scores)]
    mask_row = (mask_addr - 2048) // 4
    softmax_writes.extend((mask_row + i, value) for i, value in enumerate(mask_words))
    x_row = (x_addr - 2048) // 4
    gamma_row = (gamma_addr - 2048) // 4
    rms_writes = [(x_row + i, value) for i, value in enumerate(x_words)]
    rms_writes.extend((gamma_row + i, value) for i, value in enumerate(gamma_words))
    softmax_readbacks = [((output_addr - 2048) // 4 + i, value) for i, value in enumerate(softmax_words)]
    rms_readbacks = [((y_addr - 2048) // 4 + i, value) for i, value in enumerate(rms_words)]
    return {
        "length": length, "softmax_desc": softmax_desc, "rms_desc": rms_desc,
        "softmax_writes": softmax_writes, "rms_writes": rms_writes, "softmax_readbacks": softmax_readbacks, "rms_readbacks": rms_readbacks,
    }


TB = r"""module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, cmd_valid=0; reg [319:0] descriptor=0;
  wire cmd_ready, done, error; wire [15:0] completed_units;
  wire [7:0] vec_wr_req; wire [71:0] vec_wr_addr; wire [255:0] vec_wr_data;
  wire [11:0] vec_rd_req; wire [107:0] vec_rd_addr;
  reg [7:0] ext_wr_req=0; reg [71:0] ext_wr_addr=0; reg [255:0] ext_wr_data=0;
  reg [11:0] ext_rd_req=0; reg [107:0] ext_rd_addr=0;
  wire [7:0] wr_req=vec_wr_req | ext_wr_req;
  wire [71:0] wr_addr=vec_wr_addr | ext_wr_addr;
  wire [255:0] wr_data=vec_wr_data | ext_wr_data;
  wire [11:0] rd_req=vec_rd_req | ext_rd_req;
  wire [107:0] rd_addr=vec_rd_addr | ext_rd_addr;
  wire [7:0] wr_grant; wire [11:0] rd_grant; wire [383:0] rd_data;
  wire [3:0] collision_fault; wire [11:0] fault_client_id; wire [71:0] fault_address_bus;
  integer cycles; reg [31:0] read_value;

  orcus_v2_sram_kv mem(.clk(clk),.rst(rst),.wr_req(wr_req),.wr_addr(wr_addr),.wr_data(wr_data),
    .wr_grant(wr_grant),.rd_req(rd_req),.rd_addr(rd_addr),.rd_grant(rd_grant),
    .rd_client_data(rd_data),.collision_fault(collision_fault),
    .fault_client_id(fault_client_id),.fault_address_bus(fault_address_bus));
  orcus_v2_vector_wrapper dut(.clk(clk),.rst(rst),.cmd_valid(cmd_valid),.cmd_ready(cmd_ready),
    .descriptor(descriptor),.done(done),.error(error),.completed_units(completed_units),
    .wr_req(vec_wr_req),.wr_addr(vec_wr_addr),.wr_data(vec_wr_data),.wr_grant(wr_grant),
    .rd_req(vec_rd_req),.rd_addr(vec_rd_addr),.rd_grant(rd_grant),.rd_client_data(rd_data));

  task write_bank1(input [8:0] row, input [31:0] value);
    begin
      @(negedge clk); ext_wr_req=0; ext_wr_addr=0; ext_wr_data=0;
      ext_wr_req[3]=1; ext_wr_addr[27 +: 9]=row; ext_wr_data[96 +: 32]=value; #1;
      if(wr_grant[3] !== 1'b1) $fatal(1,"Bank1 initialization write grant missing");
      @(posedge clk); #1; ext_wr_req=0; ext_wr_addr=0; ext_wr_data=0;
    end
  endtask

  task read_bank1(input [8:0] row, output [31:0] value);
    begin
      @(negedge clk); ext_rd_req=0; ext_rd_addr=0;
      ext_rd_req[5]=1; ext_rd_addr[45 +: 9]=row; #1;
      if(rd_grant[5] !== 1'b1) $fatal(1,"Bank1 readback grant missing");
      @(posedge clk); #1; value=rd_data[160 +: 32];
      ext_rd_req=0; ext_rd_addr=0;
    end
  endtask

  task run_command(input [319:0] desc);
    begin
      @(negedge clk); descriptor=desc; cmd_valid=1;
      @(posedge clk); #1; cmd_valid=0;
      cycles=0;
      while(done !== 1'b1 && error !== 1'b1 && cycles < 512) begin
        @(posedge clk); #1; cycles=cycles+1;
      end
      if(error !== 1'b0) $fatal(1,"vector wrapper error opcode=%h",desc[7:0]);
      if(done !== 1'b1) $fatal(1,"vector wrapper exceeded 512-cycle watchdog opcode=%h",desc[7:0]);
      if(completed_units !== desc[35:20])
        $fatal(1,"completed_units mismatch opcode=%h got=%0d expected=%0d",desc[7:0],completed_units,desc[35:20]);
      if(cycles > 512) $fatal(1,"watchdog boundary exceeded: %0d",cycles);
      $display("CYCLES opcode=%h length=%0d cycles=%0d",desc[7:0],desc[35:20],cycles);
      @(negedge clk);
    end
  endtask

  task expect_word(input [8:0] row, input [31:0] expected);
    begin
      read_bank1(row,read_value);
      if(read_value !== expected)
        $fatal(1,"Bank1 golden mismatch row=%0d got=%h expected=%h",row,read_value,expected);
    end
  endtask

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    CASE_BODY
    $display("PASS Rev 1.4 vector SRAM wrapper M7/M8 golden and <=512-cycle watchdog");
    $finish;
  end
endmodule
"""


def build_tb(cases):
    body = []
    for case in cases:
        for row, value in case["softmax_writes"]:
            body.append(f"write_bank1(9'd{row},32'h{value:08x});")
        body.append(f"run_command(320'h{case['softmax_desc']:080x});")
        for row, value in case["softmax_readbacks"]:
            body.append(f"expect_word(9'd{row},32'h{value:08x});")
        for row, value in case["rms_writes"]:
            body.append(f"write_bank1(9'd{row},32'h{value:08x});")
        body.append(f"run_command(320'h{case['rms_desc']:080x});")
        for row, value in case["rms_readbacks"]:
            body.append(f"expect_word(9'd{row},32'h{value:08x});")
    return TB.replace("CASE_BODY", "\n    ".join(body))


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is required")
class OrcusV2VectorWrapperTests(unittest.TestCase):
    def test_softmax_rmsnorm_lengths_and_512_cycle_watchdog(self):
        cases = [make_case(length, 0xC0FFEE) for length in (10, 64, 256)]
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            tb_path = temp_path / "tb.sv"
            sim_path = temp_path / "sim.out"
            tb_path.write_text(build_tb(cases))
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                 str(SRAM), str(UNITS), str(WRAPPER), str(tb_path)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0, compile_result.stdout + compile_result.stderr)
            run_result = subprocess.run(
                ["vvp", str(sim_path)], cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0, run_result.stdout + run_result.stderr)
            print(run_result.stdout, end="")
            self.assertIn("PASS Rev 1.4 vector SRAM wrapper", run_result.stdout)
            cycles = [int(value) for value in re.findall(r"cycles=(\d+)", run_result.stdout)]
            self.assertEqual(len(cycles), 6, run_result.stdout)
            self.assertTrue(all(value <= 512 for value in cycles), run_result.stdout)


    def test_implicit_causal_softmax_in_place_seq256(self):
        rng = random.Random(0x156256)
        scores = [rng.randint(-20, 20) for _ in range(256)]
        probabilities = integer_softmax_int4(scores, implicit_causal_all_valid=True)
        desc = encode_descriptor_v2(
            0x04, 0, 256,
            ((0, 2048), (0, 0), (0, 2048), (0, 0)),
            op_arg1=1, descriptor_tag=0x1560,
        )
        score_words = [(i, value & 0xFFFFFFFF) for i, value in enumerate(scores)]
        output_words = [
            (i, pack_int4_word(probabilities[i * 8:(i + 1) * 8]))
            for i in range(32)
        ]
        # The tail of the 256-word score source lies outside the packed output
        # and must remain unchanged after the in-place writeback.
        body = []
        for row, value in score_words:
            body.append(f"write_bank1(9'd{row},32'h{value:08x});")
        body.append(f"run_command(320'h{desc:080x});")
        for row, value in output_words:
            body.append(f"expect_word(9'd{row},32'h{value:08x});")
        for row, value in score_words[32:]:
            body.append(f"expect_word(9'd{row},32'h{value:08x});")
        tb = TB.replace("CASE_BODY", "\\n    ".join(body))
        with tempfile.TemporaryDirectory() as temp:
            temp_path = Path(temp)
            tb_path = temp_path / "tb.sv"
            sim_path = temp_path / "sim.out"
            tb_path.write_text(tb)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                 str(SRAM), str(UNITS), str(WRAPPER), str(tb_path)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0, compile_result.stdout + compile_result.stderr)
            run_result = subprocess.run(
                ["vvp", str(sim_path)], cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0, run_result.stdout + run_result.stderr)
            self.assertIn("CYCLES opcode=04 length=256", run_result.stdout)


if __name__ == "__main__":
    unittest.main()

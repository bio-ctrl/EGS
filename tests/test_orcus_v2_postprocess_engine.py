# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus bit-exact regressions for the Rev 1.5 post-processing primitive engine."""
from __future__ import annotations

import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.orcus_v2_golden import (
    attention_context_mix_int4,
    encode_descriptor_v2,
    pack_int4,
    requantize_accumulators_int4,
    saturating_residual_add_int4,
)

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2"


def _packed_words(values: tuple[int, ...] | list[int]) -> list[int]:
    return [pack_int4(values[i:i + 8]) for i in range(0, len(values), 8)]


TB = r"""module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1;
  reg cmd_valid=0; wire cmd_ready; reg [319:0] descriptor=0;
  wire done,error; wire [15:0] completed_units;
  wire [11:0] eng_rd_req; wire [107:0] eng_rd_addr;
  wire [7:0] eng_wr_req; wire [71:0] eng_wr_addr; wire [255:0] eng_wr_data;
  wire vrow_lock_req,vrow_lock_grant,vrow_lock_release,vrow_req,vrow_ready,vrow_valid;
  wire [7:0] vrow_index; wire [63:0] vrow_data;

  reg [7:0] init_wr_req=0; reg [71:0] init_wr_addr=0; reg [255:0] init_wr_data=0;
  reg [11:0] init_rd_req=0; reg [107:0] init_rd_addr=0;
  wire [7:0] wr_req=init_wr_req|eng_wr_req;
  wire [71:0] wr_addr=init_wr_addr|eng_wr_addr;
  wire [255:0] wr_data=init_wr_data|eng_wr_data;
  wire [11:0] rd_req=init_rd_req|eng_rd_req;
  wire [107:0] rd_addr=init_rd_addr|eng_rd_addr;
  wire [7:0] wr_grant; wire [11:0] rd_grant; wire [383:0] rd_client_data;
  wire [3:0] collision_fault; wire [11:0] fault_client_id; wire [71:0] fault_address_bus;

  orcus_v2_postprocess_engine engine(
    .clk(clk),.rst(rst),.cmd_valid(cmd_valid),.cmd_ready(cmd_ready),
    .descriptor(descriptor),.done(done),.error(error),.completed_units(completed_units),
    .rd_req(eng_rd_req),.rd_addr(eng_rd_addr),.rd_grant(rd_grant),.rd_client_data(rd_client_data),
    .wr_req(eng_wr_req),.wr_addr(eng_wr_addr),.wr_data(eng_wr_data),.wr_grant(wr_grant),
    .vrow_lock_req(vrow_lock_req),.vrow_lock_grant(vrow_lock_grant),
    .vrow_lock_release(vrow_lock_release),.vrow_req(vrow_req),.vrow_index(vrow_index),
    .vrow_ready(vrow_ready),.vrow_valid(vrow_valid),.vrow_data(vrow_data),
    .vrow_range_valid(1'b1)
  );
  orcus_v2_sram_kv sram(
    .clk(clk),.rst(rst),.wr_req(wr_req),.wr_addr(wr_addr),.wr_data(wr_data),
    .wr_grant(wr_grant),.rd_req(rd_req),.rd_addr(rd_addr),.rd_grant(rd_grant),
    .rd_client_data(rd_client_data),.vrow_lock_req(vrow_lock_req),
    .vrow_lock_grant(vrow_lock_grant),.vrow_lock_release(vrow_lock_release),
    .vrow_req(vrow_req),.vrow_index(vrow_index),.vrow_ready(vrow_ready),
    .vrow_valid(vrow_valid),.vrow_data(vrow_data),
    .collision_fault(collision_fault),.fault_client_id(fault_client_id),
    .fault_address_bus(fault_address_bus)
  );

  task write_bank1(input [8:0] word_addr,input [31:0] value);
    begin
      @(negedge clk); init_wr_req=0; init_wr_addr=0; init_wr_data=0;
      init_wr_req[3]=1; init_wr_addr[27 +: 9]=word_addr; init_wr_data[96 +: 32]=value;
      #1; if(wr_grant[3] !== 1'b1) $fatal(1,"Bank-1 initialization write not granted");
      @(posedge clk); #1; init_wr_req=0; init_wr_addr=0; init_wr_data=0;
    end
  endtask

  task write_bank3(input [8:0] word_addr,input [31:0] value);
    begin
      @(negedge clk); init_wr_req=0; init_wr_addr=0; init_wr_data=0;
      init_wr_req[7]=1; init_wr_addr[63 +: 9]=word_addr; init_wr_data[224 +: 32]=value;
      #1; if(wr_grant[7] !== 1'b1) $fatal(1,"Bank-3 initialization write not granted");
      @(posedge clk); #1; init_wr_req=0; init_wr_addr=0; init_wr_data=0;
    end
  endtask

  task read_bank1(input [8:0] word_addr,output [31:0] value);
    begin
      @(negedge clk); init_rd_req=0; init_rd_addr=0;
      init_rd_req[3]=1; init_rd_addr[27 +: 9]=word_addr;
      #1; if(rd_grant[3] !== 1'b1) $fatal(1,"Bank-1 result read not granted");
      @(posedge clk); #1; value=rd_client_data[96 +: 32]; init_rd_req=0;
      $display("RESULT_READ addr=%0d port=%h memory=%h",word_addr,value,sram.g_legacy_bank[1].mem[word_addr]);
    end
  endtask

  always @(posedge clk) begin
    if(!rst && eng_wr_req[3] && wr_grant[3]) begin
      #1 $display("ENGINE_WRITE state=%0d addr=%0d data=%h output_word=%h src2=%0d",
        engine.state,eng_wr_addr[27 +: 9],eng_wr_data[96 +: 32],
        engine.output_word_q,engine.source2_base_q);
    end
  end

  integer cycles;
  reg [31:0] observed;
  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    INIT_WRITES
    @(negedge clk); descriptor=320'hDESCRIPTOR; cmd_valid=1; #1;
    if(cmd_ready !== 1'b1) $fatal(1,"post-process engine not ready");
    @(posedge clk); #1; cmd_valid=0; cycles=0;
    while(done !== 1'b1 && error !== 1'b1 && cycles < 520) begin
      @(posedge clk); #1; cycles=cycles+1;
    end
    if(error) $fatal(1,"post-process opcode error");
    if(done !== 1'b1) $fatal(1,"post-process watchdog exceeded 512 cycles");
    $display("ENGINE_DONE opcode=%h src0=%0d src1=%0d src2=%0d out=%h",
      engine.opcode_q,engine.source0_base_q,engine.source1_base_q,
      engine.source2_base_q,engine.output_word_q);
    if(cycles > 512) $fatal(1,"post-process cycle bound exceeded: %0d",cycles);
    if(completed_units !== EXPECTED_UNITS)
      $fatal(1,"completed_units mismatch got=%0d expected=%0d",completed_units,EXPECTED_UNITS);
    EXPECTED_READBACK
    $display("POSTPROCESS_CYCLES opcode=OPCODE length=LEN cycles=%0d",cycles);
    $display("PASS ORCUS Rev 1.5 post-process primitive opcode=OPCODE length=LEN");
    $finish;
  end
endmodule
"""


def build_case(opcode: int, length: int) -> tuple[str, list[int], int]:
    rng = random.Random(0x51A7 + opcode * 1000 + length)
    init_lines: list[str] = []
    if opcode == 0x09:
        accumulator_bits = 20 if length == 10 else 32
        accumulator_min = -(1 << (accumulator_bits - 1))
        accumulator_max = (1 << (accumulator_bits - 1)) - 1
        accumulators = [rng.randint(accumulator_min, accumulator_max) for _ in range(length)]
        multiplier, shift, relu = 0x0000000100000003, 30, False
        expected = list(requantize_accumulators_int4(
            accumulators, multiplier, shift, relu=relu, accumulator_bits=accumulator_bits
        ))
        source0 = 2048
        source1 = source0 + length * 4
        source2 = source1 + 16
        for i, value in enumerate(accumulators):
            init_lines.append(f"write_bank1(9'd{(source0-2048)//4+i},32'h{value & 0xffffffff:08x});")
        params = [multiplier & 0xffffffff, (multiplier >> 32) & 0xffffffff,
                  shift | (int(relu) << 8), 0]
        for i, value in enumerate(params):
            init_lines.append(f"write_bank1(9'd{(source1-2048)//4+i},32'h{value:08x});")
        descriptor = encode_descriptor_v2(
            opcode, 0, length,
            ((0, source0), (0, source1), (0, source2), (0, 0)),
            op_arg0=0 if accumulator_bits == 20 else 1, descriptor_tag=0x9000 + length,
        )
        expected_units = length
    elif opcode == 0x0A:
        left = [rng.randint(-8, 7) for _ in range(length)]
        right = [rng.randint(-8, 7) for _ in range(length)]
        expected = list(saturating_residual_add_int4(left, right))
        left_words, right_words = _packed_words(left), _packed_words(right)
        span = len(left_words) * 4
        source0, source1, source2 = 2048, 2048 + span, 2048 + 2 * span
        for i, value in enumerate(left_words):
            init_lines.append(f"write_bank1(9'd{(source0-2048)//4+i},32'h{value:08x});")
        for i, value in enumerate(right_words):
            init_lines.append(f"write_bank1(9'd{(source1-2048)//4+i},32'h{value:08x});")
        descriptor = encode_descriptor_v2(
            opcode, 0, length,
            ((0, source0), (0, source1), (0, source2), (0, 0)),
            descriptor_tag=0xA000 + length,
        )
        expected_units = length
    elif opcode == 0x0B:
        probabilities = [0] * length
        if length == 1:
            probabilities[0] = 7
        else:
            probabilities[0:3] = [1, 2, 4]
        rows = [tuple(rng.randint(-8, 7) for _ in range(16)) for _ in range(length)]
        expected = list(attention_context_mix_int4(probabilities, rows, 16))
        probability_words = _packed_words(probabilities)
        for i, value in enumerate(probability_words):
            init_lines.append(f"write_bank1(9'd{(2048//4)+i},32'h{value:08x});")
        for token, row in enumerate(rows):
            low = pack_int4(row[:8])
            high = pack_int4(row[8:])
            init_lines.append(f"write_bank3(9'd{2*token},32'h{low:08x});")
            init_lines.append(f"write_bank3(9'd{2*token+1},32'h{high:08x});")
        source0, source1, source2 = 2048, 6144, 2048 + len(probability_words)*4
        descriptor = encode_descriptor_v2(
            opcode, 0, length,
            ((0, source0), (0, source1), (0, source2), (0, 0)),
            op_arg0=16, descriptor_tag=0xB000 + length,
        )
        expected_units = 16
    else:
        raise ValueError(opcode)

    output_words = _packed_words(expected)
    readback = [
        f"read_bank1(9'd{(source2-2048)//4+i},observed); if(observed !== 32'h{word:08x}) "
        f"$fatal(1,\"golden output mismatch opcode=OPCODE word={i} got=%h expected=32'h{word:08x}\",observed);"
        for i, word in enumerate(output_words)
    ]
    tb = TB.replace("INIT_WRITES", "\n    ".join(init_lines))
    tb = tb.replace("DESCRIPTOR", f"{descriptor:080x}")
    tb = tb.replace("EXPECTED_UNITS", str(expected_units))
    tb = tb.replace("EXPECTED_READBACK", "\n    ".join(readback))
    tb = tb.replace("OPCODE", f"{opcode:02x}").replace("LEN", str(length))
    return tb, output_words, expected_units


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),
                     "Icarus Verilog is required")
class OrcusV2PostprocessEngineTests(unittest.TestCase):
    def test_rev15_postprocess_matches_python_golden_through_256(self):
        sources = [
            RTL / "orcus_v2_sram_kv.sv",
            RTL / "orcus_v2_postprocess_engine.sv",
        ]
        for opcode in (0x09, 0x0A, 0x0B):
            for length in (10, 64, 256):
                with self.subTest(opcode=opcode, length=length):
                    tb_text, _, _ = build_case(opcode, length)
                    with tempfile.TemporaryDirectory() as temp:
                        temp_path = Path(temp)
                        tb_path, sim_path = temp_path / "tb.sv", temp_path / "sim.out"
                        tb_path.write_text(tb_text)
                        compile_result = subprocess.run(
                            ["iverilog", "-g2012", "-s", "tb", "-o", str(sim_path),
                             *map(str, sources), str(tb_path)],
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
                        self.assertIn(f"PASS ORCUS Rev 1.5 post-process primitive opcode={opcode:02x} length={length}",
                                      run_result.stdout)


if __name__ == "__main__":
    unittest.main()

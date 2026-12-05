# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Icarus + Python-golden regression for K-loop accumulation and SRAM result egress."""
from __future__ import annotations
import shutil, subprocess, tempfile, unittest
from pathlib import Path
from orcus.orcus_v2_golden import dot_int4, encode_descriptor_v2, pack_int4

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_compute_engine.sv"
ARRAY = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_compute_array.sv"
SRAM = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_sram_kv.sv"

WEIGHTS = tuple(tuple(((k * 3 + tile * 2 + lane * 5) % 16) - 8 for lane in range(8))
                for k in range(2) for tile in range(4))
ACTIVATIONS = tuple(tuple(((k * 7 + tile * 3 + lane * 2 + 1) % 16) - 8 for lane in range(8))
                    for k in range(2) for tile in range(4))
EXPECTED = tuple(sum(dot_int4(WEIGHTS[k * 4 + tile], ACTIVATIONS[k * 4 + tile])
                     for k in range(2)) for tile in range(4))
EXPECTED_MASKED = tuple(value if tile in (0, 2) else 0
                        for tile, value in enumerate(EXPECTED))
DESC_ALL = encode_descriptor_v2(0x02, 0xF, 2,
    ((0, 0), (0, 2048), (0, 2848), (0, 0)), descriptor_tag=0x2201)
DESC_MASKED = encode_descriptor_v2(0x02, 0x5, 2,
    ((0, 0), (0, 2048), (0, 2864), (0, 0)), descriptor_tag=0x2202)

def sv_init_words() -> str:
    statements = []
    for k in range(2):
        for tile in range(4):
            row = k * 4 + tile
            w = pack_int4(WEIGHTS[row])
            a = pack_int4(ACTIVATIONS[row])
            statements.append(
                f"write_bank0(9'd{row},32'h{w:08x}); write_bank1(9'd{row},32'h{a:08x});")
    return "\n    ".join(statements)

def sv_read_checks(values: tuple[int, ...], base: int) -> str:
    return "\n    ".join(
        f"read_bank1(9'd{base + i},32'h{(v & 0xffffffff):08x});"
        for i, v in enumerate(values)
    )

TB = r"""module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, cmd_valid=0; reg [319:0] descriptor=0;
  wire cmd_ready, done, error; wire [15:0] completed_units;
  wire [11:0] dma_rd_req; wire [107:0] dma_rd_addr;
  wire [7:0] dma_wr_req; wire [71:0] dma_wr_addr; wire [255:0] dma_wr_data;
  reg [11:0] ext_rd_req=0; reg [107:0] ext_rd_addr=0;
  reg [7:0] ext_wr_req=0; reg [71:0] ext_wr_addr=0; reg [255:0] ext_wr_data=0;
  wire [11:0] rd_req=dma_rd_req | ext_rd_req;
  wire [107:0] rd_addr=dma_rd_addr | ext_rd_addr;
  wire [7:0] wr_req=dma_wr_req | ext_wr_req;
  wire [71:0] wr_addr=dma_wr_addr | ext_wr_addr;
  wire [255:0] wr_data=dma_wr_data | ext_wr_data;
  wire [11:0] rd_grant; wire [7:0] wr_grant; wire [383:0] rd_data;
  wire [3:0] collision_fault; wire [11:0] fault_client_id; wire [71:0] fault_address_bus;

  orcus_v2_sram_kv mem(.clk(clk),.rst(rst),.wr_req(wr_req),.wr_addr(wr_addr),.wr_data(wr_data),
    .wr_grant(wr_grant),.rd_req(rd_req),.rd_addr(rd_addr),.rd_grant(rd_grant),
    .rd_client_data(rd_data),.collision_fault(collision_fault),
    .fault_client_id(fault_client_id),.fault_address_bus(fault_address_bus));
  orcus_v2_compute_engine dut(.clk(clk),.rst(rst),.cmd_valid(cmd_valid),
    .cmd_ready(cmd_ready),.descriptor(descriptor),.done(done),.error(error),
    .completed_units(completed_units),.rd_req(dma_rd_req),.rd_addr(dma_rd_addr),
    .rd_grant(rd_grant),.rd_client_data(rd_data),.wr_req(dma_wr_req),
    .wr_addr(dma_wr_addr),.wr_data(dma_wr_data),.wr_grant(wr_grant));

  task write_bank0(input [8:0] row, input [31:0] value);
    begin
      @(negedge clk); ext_wr_req=0; ext_wr_addr=0; ext_wr_data=0;
      ext_wr_req[1]=1; ext_wr_addr[9 +: 9]=row; ext_wr_data[32 +: 32]=value; #1;
      if(wr_grant[1] !== 1'b1) $fatal(1,"Bank0 init grant missing");
      @(posedge clk); #1; ext_wr_req=0;
    end
  endtask
  task write_bank1(input [8:0] row, input [31:0] value);
    begin
      @(negedge clk); ext_wr_req=0; ext_wr_addr=0; ext_wr_data=0;
      ext_wr_req[3]=1; ext_wr_addr[27 +: 9]=row; ext_wr_data[96 +: 32]=value; #1;
      if(wr_grant[3] !== 1'b1) $fatal(1,"Bank1 init grant missing");
      @(posedge clk); #1; ext_wr_req=0;
    end
  endtask
  task read_bank1(input [8:0] row, input [31:0] expected);
    begin
      @(negedge clk); ext_rd_req=0; ext_rd_addr=0;
      ext_rd_req[5]=1; ext_rd_addr[45 +: 9]=row; #1;
      if(rd_grant[5] !== 1'b1) $fatal(1,"Bank1 readback grant missing");
      @(posedge clk); #1;
      if(rd_data[160 +: 32] !== expected)
        $fatal(1,"Bank1 result row %0d got=%h expected=%h",row,rd_data[160 +: 32],expected);
      @(negedge clk); ext_rd_req=0;
    end
  endtask

  always @(posedge clk) begin
    if (dma_rd_req[0] || dma_rd_req[3])
      $display("DBG_RD k=%0d tile=%0d req=%h addr0=%0d addr1=%0d grant=%h data0=%h data1=%h",
        dut.k_index_q,dut.tile_index_q,dma_rd_req,dma_rd_addr[0 +: 9],dma_rd_addr[27 +: 9],
        rd_grant,rd_data[0 +: 32],rd_data[96 +: 32]);
    if (dma_wr_req[3])
      $display("DBG_WR state=%0d row=%0d data=%h grant=%b accum=%h",
        dut.state,dma_wr_addr[27 +: 9],dma_wr_data[96 +: 32],wr_grant[3],dut.accum_q);
    if (done)
      $display("DBG_DONE error=%b units=%0d accum=%h result_base=%0d",
        error,completed_units,dut.accum_q,dut.result_base_row_q);
  end

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    INIT_WORDS

    descriptor=320'hDESC_ALL_HEX; cmd_valid=1;
    @(posedge clk); #1; cmd_valid=0;
    wait(done===1'b1); #1;
    if(error !== 1'b0 || completed_units !== 16'd2)
      $fatal(1,"full-mask compute completion mismatch done=%b error=%b units=%0d",done,error,completed_units);
    READ_ALL

    @(negedge clk); descriptor=320'hDESC_MASKED_HEX; cmd_valid=1;
    @(posedge clk); #1; cmd_valid=0;
    wait(done===1'b1); #1;
    if(error !== 1'b0 || completed_units !== 16'd2)
      $fatal(1,"masked compute completion mismatch error=%b units=%0d",error,completed_units);
    READ_MASKED
    $display("PASS M11.4 K-loop accumulation, tile mask and Bank-1 result egress");
    $finish;
  end
endmodule
"""

@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is required")
class OrcusV2ComputeEngineTests(unittest.TestCase):
    def test_k_loop_accumulation_matches_python_golden(self) -> None:
        tb_text = (TB.replace("INIT_WORDS", sv_init_words())
                     .replace("DESC_ALL_HEX", f"{DESC_ALL:080x}")
                     .replace("DESC_MASKED_HEX", f"{DESC_MASKED:080x}")
                     .replace("READ_ALL", sv_read_checks(EXPECTED, 200))
                     .replace("READ_MASKED", sv_read_checks(EXPECTED_MASKED, 204)))
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp); tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(tb_text)
            c = subprocess.run(["iverilog", "-g2012", "-s", "tb", "-o", str(sim),
                                str(SRAM), str(ARRAY), str(RTL), str(tb)],
                               cwd=ROOT, text=True, capture_output=True, check=False)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
            r = subprocess.run(["vvp", str(sim)], cwd=ROOT, text=True,
                               capture_output=True, check=False)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS M11.4 K-loop accumulation, tile mask and Bank-1 result egress",
                          r.stdout)

if __name__ == "__main__":
    unittest.main()

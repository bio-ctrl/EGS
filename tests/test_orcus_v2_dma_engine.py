# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Standalone Icarus + Rev 1.4 golden regression for the M11.4 DMA adapter."""
from __future__ import annotations
import shutil, subprocess, tempfile, unittest
from pathlib import Path
from orcus.orcus_v2_golden import decode_descriptor_v2, encode_descriptor_v2

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_dma_engine.sv"
SRAM = ROOT / "orcus" / "rtl" / "v2" / "orcus_v2_sram_kv.sv"
WEIGHT_DESC = encode_descriptor_v2(0x01, 1, 3, ((1, 0x0FFC), (0, 0), (0, 0), (0, 0)), descriptor_tag=0x1101)
INPUT_DESC = encode_descriptor_v2(0x0C, 0, 2, ((1, 0x3000), (0, 2048), (0, 0), (0, 0)), descriptor_tag=0xC002)
WRITEBACK_DESC = encode_descriptor_v2(0x08, 0, 2, ((0, 4088), (1, 0x2000), (0, 0), (0, 0)), descriptor_tag=0x8802)
assert decode_descriptor_v2(WEIGHT_DESC)["length"] == 3
assert decode_descriptor_v2(WRITEBACK_DESC)["length"] == 2
OVERFLOW_DESC = (WRITEBACK_DESC & ~(((1 << 62) - 1) << 64)) | (4096 << 64)

TB = r"""module tb;
  reg clk=0; always #5 clk=~clk;
  reg rst=1, cmd_valid=0; reg [319:0] descriptor=0;
  wire cmd_ready, done, error; wire [15:0] completed_units;
  wire ar_valid; reg ar_ready=1; wire [61:0] ar_addr; wire [4:0] ar_burst_words;
  reg r_valid=0; wire r_ready; reg [31:0] r_data=0; reg r_last=0; reg r_error=0;
  wire aw_valid; reg aw_ready=1; wire [61:0] aw_addr; wire [4:0] aw_burst_words;
  wire w_valid; reg w_ready=0; wire [31:0] w_data; wire w_last;
  reg b_valid=0; wire b_ready; reg b_error=0;
  wire [7:0] dma_wr_req; wire [71:0] dma_wr_addr; wire [255:0] dma_wr_data;
  reg [7:0] ext_wr_req=0; reg [71:0] ext_wr_addr=0; reg [255:0] ext_wr_data=0;
  wire [7:0] wr_req=dma_wr_req | ext_wr_req;
  wire [71:0] wr_addr=dma_wr_addr | ext_wr_addr;
  wire [255:0] wr_data=dma_wr_data | ext_wr_data;
  wire [7:0] wr_grant;
  wire [11:0] dma_rd_req; wire [107:0] dma_rd_addr;
  reg [11:0] ext_rd_req=0; reg [107:0] ext_rd_addr=0;
  wire [11:0] rd_req=dma_rd_req | ext_rd_req;
  wire [107:0] rd_addr=dma_rd_addr | ext_rd_addr;
  wire [11:0] rd_grant; wire [383:0] rd_data;
  wire [3:0] collision_fault; wire [11:0] fault_client_id; wire [71:0] fault_address_bus;

  orcus_v2_sram_kv mem(.clk(clk),.rst(rst),.wr_req(wr_req),.wr_addr(wr_addr),.wr_data(wr_data),
    .wr_grant(wr_grant),.rd_req(rd_req),.rd_addr(rd_addr),.rd_grant(rd_grant),
    .rd_client_data(rd_data),.collision_fault(collision_fault),
    .fault_client_id(fault_client_id),.fault_address_bus(fault_address_bus));
  orcus_v2_dma_engine dut(.clk(clk),.rst(rst),.cmd_valid(cmd_valid),.cmd_ready(cmd_ready),
    .descriptor(descriptor),.done(done),.error(error),.completed_units(completed_units),
    .ar_valid(ar_valid),.ar_ready(ar_ready),.ar_addr(ar_addr),.ar_burst_words(ar_burst_words),
    .r_valid(r_valid),.r_ready(r_ready),.r_data(r_data),.r_last(r_last),.r_error(r_error),
    .aw_valid(aw_valid),.aw_ready(aw_ready),.aw_addr(aw_addr),.aw_burst_words(aw_burst_words),
    .w_valid(w_valid),.w_ready(w_ready),.w_data(w_data),.w_last(w_last),
    .b_valid(b_valid),.b_ready(b_ready),.b_error(b_error),
    .wr_req(dma_wr_req),.wr_addr(dma_wr_addr),.wr_data(dma_wr_data),.wr_grant(wr_grant),
    .rd_req(dma_rd_req),.rd_addr(dma_rd_addr),.rd_grant(rd_grant),.rd_client_data(rd_data));

  task send_r(input [31:0] data_word, input last_bit);
    begin
      @(negedge clk); r_data=data_word; r_last=last_bit; r_valid=1;
      wait(r_ready===1'b1); @(posedge clk); #1; r_valid=0;
    end
  endtask
  task read_bank0(input [8:0] row, input [31:0] expected);
    begin
      @(negedge clk); ext_rd_req=0; ext_rd_addr=0; ext_rd_req[2]=1;
      ext_rd_addr=0; ext_rd_addr[18 +: 9]=row; #1;
      if (rd_grant[2] !== 1'b1) $fatal(1,"bank0 read grant missing");
      @(posedge clk); #1;
      if (rd_data[64 +: 32] !== expected)
        $fatal(1,"bank0 row %0d got=%h expected=%h",row,rd_data[64 +: 32],expected);
      @(negedge clk); ext_rd_req=0; ext_rd_addr=0;
    end
  endtask
  task read_bank1(input [8:0] row, input [31:0] expected);
    begin
      @(negedge clk); ext_rd_req=0; ext_rd_addr=0; ext_rd_req[5]=1;
      ext_rd_addr=0; ext_rd_addr[45 +: 9]=row; #1;
      if (rd_grant[5] !== 1'b1) $fatal(1,"bank1 read grant missing");
      @(posedge clk); #1;
      if (rd_data[160 +: 32] !== expected)
        $fatal(1,"bank1 row %0d got=%h expected=%h",row,rd_data[160 +: 32],expected);
      @(negedge clk); ext_rd_req=0; ext_rd_addr=0;
    end
  endtask
  task init_bank1(input [8:0] row, input [31:0] value);
    begin
      @(negedge clk); ext_wr_req=0; ext_wr_addr=0; ext_wr_data=0;
      ext_wr_req[3]=1; ext_wr_addr[27 +: 9]=row; ext_wr_data[96 +: 32]=value; #1;
      if (wr_grant[3] !== 1'b1) $fatal(1,"bank1 init write grant missing");
      @(posedge clk); #1; ext_wr_req=0; ext_wr_addr=0; ext_wr_data=0;
    end
  endtask

  initial begin
    repeat(3) @(posedge clk); @(negedge clk); rst=0;
    descriptor=320'hWEIGHT_DESC_HEX; cmd_valid=1;
    @(posedge clk); #1; cmd_valid=0;
    wait(ar_valid===1'b1); #1;
    if (ar_addr !== 62'h0ffc || ar_burst_words !== 5'd1)
      $fatal(1,"first read burst did not stop at 4-KiB boundary");
    @(posedge clk); #1;
    send_r(32'h11223344,1'b1);
    wait(ar_valid===1'b1); #1;
    if (ar_addr !== 62'h1000 || ar_burst_words !== 5'd2)
      $fatal(1,"second read burst address/length mismatch");
    @(posedge clk); #1;
    send_r(32'h55667788,1'b0);
    send_r(32'h99aabbcc,1'b1);
    wait(done===1'b1); #1;
    if (error !== 1'b0 || completed_units !== 16'd3)
      $fatal(1,"WEIGHT_LOAD completion mismatch units=%0d error=%b",completed_units,error);
    read_bank0(0,32'h11223344); read_bank0(1,32'h55667788); read_bank0(2,32'h99aabbcc);


    @(negedge clk); descriptor=320'hINPUT_DESC_HEX; cmd_valid=1;
    @(posedge clk); #1; cmd_valid=0;
    wait(ar_valid===1'b1); #1;
    if (ar_addr !== 62'h3000 || ar_burst_words !== 5'd2)
      $fatal(1,"INPUT_TOKEN_LOAD read address/length mismatch");
    @(posedge clk); #1;
    send_r(32'h89abcdef,1'b0);
    send_r(32'h76543210,1'b1);
    wait(done===1'b1); #1;
    if (error !== 1'b0 || completed_units !== 16'd2)
      $fatal(1,"INPUT_TOKEN_LOAD completion mismatch units=%0d error=%b",completed_units,error);
    read_bank1(0,32'h89abcdef); read_bank1(1,32'h76543210);

    init_bank1(510,32'hdeadbeef); init_bank1(511,32'h01234567);
    @(negedge clk); descriptor=320'hWRITEBACK_DESC_HEX; cmd_valid=1;
    @(posedge clk); #1; cmd_valid=0;
    wait(aw_valid===1'b1); #1;
    if (aw_addr !== 62'h2000 || aw_burst_words !== 5'd2)
      $fatal(1,"write address/length mismatch");
    @(posedge clk); #1;
    wait(w_valid===1'b1); #1;
    if (w_data !== 32'hdeadbeef || w_last !== 1'b0)
      $fatal(1,"first W beat mismatch data=%h last=%b",w_data,w_last);
    repeat(2) begin @(posedge clk); #1;
      if (w_valid !== 1'b1 || w_data !== 32'hdeadbeef || w_last !== 1'b0)
        $fatal(1,"W payload changed while stalled");
    end
    @(negedge clk); w_ready=1; @(posedge clk); #1; w_ready=0;
    wait(w_valid===1'b1); #1;
    if (w_data !== 32'h01234567 || w_last !== 1'b1)
      $fatal(1,"last W beat mismatch data=%h last=%b",w_data,w_last);
    @(negedge clk); w_ready=1; @(posedge clk); #1; w_ready=0;
    wait(b_ready===1'b1);
    @(negedge clk); b_valid=1; b_error=0; @(posedge clk); #1; b_valid=0;
    wait(done===1'b1); #1;
    if (error !== 1'b0 || completed_units !== 16'd2)
      $fatal(1,"OUTPUT_WRITEBACK completion mismatch units=%0d error=%b",completed_units,error);
    @(negedge clk); descriptor=320'hOVERFLOW_DESC_HEX; cmd_valid=1;
    @(posedge clk); #1; cmd_valid=0;
    wait(error===1'b1); #1;
    if(done !== 1'b0) $fatal(1,"OUTPUT_WRITEBACK at exclusive Bank-1 end unexpectedly completed");
    $display("PASS Rev 1.5.4 DMA weight/input/writeback, 4-KiB split and SRAM grants");
    $finish;
  end
endmodule
"""

@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is required")
class OrcusV2DmaEngineTests(unittest.TestCase):
    def test_dma_read_and_write_match_rev14_golden(self) -> None:
        tb_text = TB.replace("WEIGHT_DESC_HEX", f"{WEIGHT_DESC:080x}").replace("INPUT_DESC_HEX", f"{INPUT_DESC:080x}").replace(
            "WRITEBACK_DESC_HEX", f"{WRITEBACK_DESC:080x}").replace("OVERFLOW_DESC_HEX", f"{OVERFLOW_DESC:080x}")
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp); tb, sim = p / "tb.sv", p / "sim.out"
            tb.write_text(tb_text)
            compile_result = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb", "-o", str(sim), str(SRAM), str(RTL), str(tb)],
                cwd=ROOT, text=True, capture_output=True, check=False)
            self.assertEqual(compile_result.returncode, 0, compile_result.stdout + compile_result.stderr)
            result = subprocess.run(["vvp", str(sim)], cwd=ROOT, text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS Rev 1.5.4 DMA weight/input/writeback, 4-KiB split and SRAM grants", result.stdout)

if __name__ == "__main__":
    unittest.main()

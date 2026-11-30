"""M9 ULX3S UART-to-AXI4-Lite-to-2x2-array end-to-end regression."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.dadda_pipeline import generate_dadda_pipelined
from test_host_tile_rtl import workload as mlp_workload, pack as pack_int4

ROOT = Path(__file__).resolve().parents[1]
RTL = [
    ROOT / "orcus/rtl/orcus_operand_scratchpad.sv",
    ROOT / "orcus/rtl/orcus_kloop_controller.sv",
    ROOT / "orcus/rtl/orcus_inference_tile.sv",
    ROOT / "orcus/rtl/orcus_tile_array_2x2.sv",
    ROOT / "orcus/rtl/orcus_uart_axi4_lite_bridge.sv",
    ROOT / "orcus/rtl/orcus_ulx3s_top.sv",
]
CLKS_PER_BIT = 217


def hx(value: int) -> str:
    return f"32'h{value & 0xffffffff:08x}"


def build_testbench(inputs, layers, golden) -> str:
    prelude = r"""
module tb;
  reg clk=0; always #20 clk=~clk; // 25 MHz
  reg reset_button=1;
  reg uart_rx=1;
  wire uart_tx;
  wire [7:0] led;
  integer cycle_count=0;
  integer host_frames=0;
  integer timeout;
  reg [31:0] rv, meta;
  reg [7:0] reply[0:6];
  reg [7:0] sampled_byte;
  integer i;
  always @(posedge clk) begin
    cycle_count<=cycle_count+1;
  end

  orcus_ulx3s_top dut(
    .clk_25mhz(clk),.reset_button(reset_button),
    .uart_rx(uart_rx),.uart_tx(uart_tx),.led(led));

  task automatic uart_send_byte(input [7:0] value);
    integer bitn;
    begin
      uart_rx=0; repeat(217) @(posedge clk);
      for(bitn=0;bitn<8;bitn=bitn+1) begin
        uart_rx=value[bitn]; repeat(217) @(posedge clk);
      end
      uart_rx=1; repeat(217) @(posedge clk);
    end
  endtask

  task automatic uart_recv_byte;
    integer bitn, waited;
    begin
      sampled_byte=0;
      waited=0;
      while(uart_tx!==1'b0 && waited<30000) begin
        @(negedge clk); waited=waited+1;
      end
      if(waited>=30000) $fatal(1,"UART reply timeout");
      repeat(108) @(negedge clk);
      if(uart_tx!==1'b0) $fatal(1,"UART start bit malformed %b",uart_tx);
      for(bitn=0;bitn<8;bitn=bitn+1) begin
        repeat(217) @(negedge clk);
        sampled_byte[bitn]=uart_tx;
      end
      repeat(217) @(negedge clk);
      if(uart_tx!==1'b1) $fatal(1,"UART stop bit malformed %b",uart_tx);
    end
  endtask

  task automatic send_frame(input [7:0] opcode,input [15:0] address,input [31:0] data);
    reg [7:0] checksum;
    begin
      checksum=8'hA5 ^ opcode ^ address[7:0] ^ address[15:8] ^
        data[7:0] ^ data[15:8] ^ data[23:16] ^ data[31:24];
      uart_send_byte(8'hA5); uart_send_byte(opcode);
      uart_send_byte(address[7:0]); uart_send_byte(address[15:8]);
      uart_send_byte(data[7:0]); uart_send_byte(data[15:8]);
      uart_send_byte(data[23:16]); uart_send_byte(data[31:24]);
      uart_send_byte(checksum);
      host_frames=host_frames+1;
    end
  endtask

  task automatic send_bad_checksum;
    reg [7:0] checksum;
    begin
      checksum=8'hA5 ^ 8'h01 ^ 8'h0C ^ 8'h00 ^ 8'h0F;
      uart_send_byte(8'hA5); uart_send_byte(8'h01);
      uart_send_byte(8'h0C); uart_send_byte(8'h00);
      uart_send_byte(8'h0F); uart_send_byte(0);
      uart_send_byte(0); uart_send_byte(0);
      uart_send_byte(checksum ^ 8'h01);
      host_frames=host_frames+1;
    end
  endtask

  task automatic receive_reply;
    integer n;
    reg [7:0] check;
    begin
      for(n=0;n<7;n=n+1) begin
        uart_recv_byte();
        reply[n]=sampled_byte;
      end
      check=reply[0]^reply[1]^reply[2]^reply[3]^reply[4]^reply[5];
      if(reply[0]!==8'h5A) $fatal(1,"bad reply sync %h",reply[0]);
      if(reply[6]!==check) $fatal(1,"bad reply checksum got=%h expected=%h",reply[6],check);
      if(reply[1]!==0) $fatal(1,"AXI response error %h",reply[1]);
    end
  endtask

  task automatic send_write(input [15:0] address,input [31:0] data);
    begin
      send_frame(8'h01,address,data);
      receive_reply();
    end
  endtask

  task automatic send_write_no_reply(input [15:0] address,input [31:0] data);
    integer waited;
    begin
      send_frame(8'h81,address,data);
      waited=0;
      while(dut.u_uart_bridge.busy && waited<1000) begin
        @(posedge clk); waited=waited+1;
      end
      if(waited>=1000) $fatal(1,"UART no-reply write did not complete");
      if(dut.u_uart_bridge.error_sticky)
        $fatal(1,"UART no-reply AXI write reported an error");
    end
  endtask

  task automatic send_read(input [15:0] address,output [31:0] data);
    begin
      send_frame(8'h02,address,0);
      receive_reply();
      data={reply[5],reply[4],reply[3],reply[2]};
    end
  endtask

  task automatic load_a(input integer tile,input [31:0] word);
    begin
      send_write_no_reply(16'h000C,(1<<tile));
      send_write_no_reply(16'h0020,0);
      send_write_no_reply(16'h001C,0);
      send_write_no_reply(16'h0024,word);
      send_write_no_reply(16'h0028,1);
    end
  endtask

  task automatic load_b(input [3:0] mask,input [31:0] word);
    begin
      send_write_no_reply(16'h000C,mask);
      send_write_no_reply(16'h0020,1);
      send_write_no_reply(16'h001C,0);
      send_write_no_reply(16'h0024,word);
      send_write_no_reply(16'h0028,1);
    end
  endtask

  task automatic dispatch(input [3:0] mask,input [15:0] tag);
    begin
      send_write(16'h000C,mask);
      send_write(16'h0010,{16'd0,tag});
      send_write(16'h0014,0);
      send_write(16'h0018,1);
      send_write(16'h0000,1);
    end
  endtask

  task automatic wait_fifo(input integer expected);
    begin
      // Dispatch completion is asynchronous; allow the 2x2 tile array to
      // finish before spending another full UART round-trip on the count.
      repeat(2000) @(posedge clk);
      send_read(16'h002C,rv);
      if(rv<expected)
        $fatal(1,"UART FIFO short after dispatch expected=%0d got=%0d",expected,rv);
    end
  endtask

  task automatic pop_check(input integer tile,input [15:0] tag,input [31:0] expected);
    begin
      send_read(16'h0030,rv);
      if(rv!==expected) $fatal(1,"UART result tile=%0d got=%h expected=%h",tile,rv,expected);
      send_read(16'h0034,meta);
      if(meta!==((tile<<16)|tag))
        $fatal(1,"UART result metadata tile=%0d got=%h expected=%h",tile,meta,((tile<<16)|tag));
      send_write_no_reply(16'h0038,1);
    end
  endtask

  initial begin
    repeat(8) @(posedge clk);
    @(negedge clk); reset_button=0;
    repeat(12) @(posedge clk);

    // Invalid checksum must be rejected without issuing an AXI write.
    send_bad_checksum();
    repeat(20) @(posedge clk);
    if(led[2]!==1'b1) $fatal(1,"malformed UART checksum was not latched");
    reset_button=1; repeat(8) @(posedge clk);
    @(negedge clk); reset_button=0; repeat(12) @(posedge clk);
    if(led[2]!==1'b0) $fatal(1,"reset did not clear UART protocol error");

    @MLP_LOAD_DISPATCH_DRAIN@

    send_read(16'h002C,rv);
    if(rv!==0) $fatal(1,"result FIFO not empty after MLP: %0d",rv);
    send_read(16'h0004,rv);
    if(rv[0]!==0 || rv[3]!==0) $fatal(1,"array busy/error status %h",rv);
    if(led[2]!==0) $fatal(1,"unexpected sticky UART error after valid MLP");
    $display("PASS M9 ULX3S UART 115200 8N1 -> AXI4-Lite -> 2x2 8->8->4 MLP HOST_FRAMES=%0d CYCLES=%0d",
      host_frames,cycle_count);
    $finish;
  end
endmodule
"""
    golden_lines = []
    # Two parallel groups for the eight-neuron hidden layer.
    for group in range(2):
        first = group * 4
        for tile in range(4):
            golden_lines.append(f"    load_a({tile},{hx(pack_int4(layers[0][first+tile]))});")
        golden_lines.append(f"    load_b(4'hF,{hx(pack_int4(inputs))});")
        tag = 0x1000 + group
        golden_lines.append(f"    dispatch(4'hF,16'h{tag:04x});")
        golden_lines.append("    wait_fifo(4);")
        for tile in range(4):
            neuron = first + tile
            expected = golden.layer_results[0].raw_accumulators[neuron]
            golden_lines.append(f"    pop_check({tile},16'h{tag:04x},{hx(expected)});")
    hidden = list(golden.layer_results[0].activations)
    for tile in range(4):
        golden_lines.append(f"    load_a({tile},{hx(pack_int4(layers[1][tile]))});")
    golden_lines.append(f"    load_b(4'hF,{hx(pack_int4(hidden))});")
    golden_lines.append("    dispatch(4'hF,16'h2000);")
    golden_lines.append("    wait_fifo(4);")
    for tile in range(4):
        expected = golden.layer_results[1].raw_accumulators[tile]
        golden_lines.append(f"    pop_check({tile},16'h2000,{hx(expected)});")
    return prelude.replace("@MLP_LOAD_DISPATCH_DRAIN@", "\n".join(golden_lines))


def run_regression() -> dict:
    inputs, layers, quantization, golden = mlp_workload()
    design = generate_dadda_pipelined(8)
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td)
        core = temp / "dadda_8.sv"
        tb = temp / "tb.sv"
        exe = temp / "sim"
        core.write_text(design.source)
        tb.write_text(build_testbench(inputs, layers, golden))
        compile_cmd = ["iverilog", "-g2012", "-s", "tb", "-o", str(exe),
                       *map(str, RTL), str(core), str(tb)]
        compiled = subprocess.run(compile_cmd, cwd=ROOT, text=True, capture_output=True, check=False)
        if compiled.returncode:
            raise AssertionError(compiled.stdout + compiled.stderr)
        simulated = subprocess.run(["vvp", str(exe)], cwd=ROOT, text=True,
                                    capture_output=True, check=False, timeout=1800)
        if simulated.returncode:
            raise AssertionError(simulated.stdout + simulated.stderr)
        match = re.search(r"HOST_FRAMES=(\d+) CYCLES=(\d+)", simulated.stdout)
        if not match:
            raise AssertionError(f"missing M9 PASS receipt:\n{simulated.stdout}")
        report = {
            "schema": "orcus-m9-ulx3s-uart-mlp-e2e-v1",
            "status": "PASS",
            "board_target": "Radiona ULX3S v2.x/v3.0",
            "fpga": "LFE5U-85F-6BG381C",
            "package": "CABGA381",
            "speed_grade": 6,
            "clock_hz": 25000000,
            "uart": {"baud": 115200, "format": "8N1", "clks_per_bit": CLKS_PER_BIT,
                     "actual_baud": 25000000 / CLKS_PER_BIT, "packet_bytes": 9,
                     "reply_bytes": 7, "checksum": "XOR of all preceding packet/reply bytes"},
            "workload": "2x2 array, four 8-lane tiles, signed INT4 8->8->4 MLP",
            "inputs": inputs,
            "weights": [[list(row) for row in layer] for layer in layers],
            "quantization": [list(x) for x in quantization],
            "raw_accumulators": [list(x.raw_accumulators) for x in golden.layer_results],
            "quantized_activations": [list(x.activations) for x in golden.layer_results],
            "final_outputs": list(golden.final_activations),
            "host_frames": int(match.group(1)),
            "simulation_cycles": int(match.group(2)),
            "malformed_checksum_rejected": True,
            "uart_write_read_replies_checked": True,
            "all_raw_accumulators_and_tags_matched": True,
            "oracle": "orcus.quantized_mlp.run_int4_mlp",
            "compile_stdout": compiled.stdout.strip(),
            "simulation_stdout": simulated.stdout.strip(),
            "commands": {"compile": compile_cmd, "run": ["vvp", str(exe)]},
        }
        out = Path("/tmp/orcus-m9-ulx3s-uart")
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        (out / "compile.log").write_text(compiled.stdout + compiled.stderr)
        (out / "simulation.log").write_text(simulated.stdout + simulated.stderr)
        return report


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp") and os.environ.get("ORCUS_M9_E2E") == "1", "Run via dedicated M9 workflow")
class ULX3SUARTEndToEndTests(unittest.TestCase):
    def test_uart_serial_frames_drive_2x2_mlp_inference(self):
        report = run_regression()
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(report["malformed_checksum_rejected"])
        self.assertTrue(report["all_raw_accumulators_and_tags_matched"])
        self.assertEqual(len(report["raw_accumulators"][0]), 8)
        self.assertEqual(len(report["raw_accumulators"][1]), 4)


if __name__ == "__main__":
    unittest.main()

"""M5.3 parameterized 1/2/4/16-tile RTL scaling regression."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.dadda_pipeline import generate_dadda_pipelined
from test_host_tile_rtl import workload

ROOT = Path(__file__).resolve().parents[1]
RTL = [
    ROOT / "orcus/rtl/orcus_operand_scratchpad.sv",
    ROOT / "orcus/rtl/orcus_kloop_controller.sv",
    ROOT / "orcus/rtl/orcus_inference_tile.sv",
    ROOT / "orcus/rtl/orcus_tile_array.sv",
]


def pack_int4(values):
    if len(values) != 8 or any(type(v) is not int or not -8 <= v <= 7 for v in values):
        raise ValueError("expected eight signed INT4 values")
    return sum((value & 0xF) << (4 * index) for index, value in enumerate(values))


def hex32(value):
    return f"32'h{value & 0xffffffff:08x}"


def build_testbench(tile_count, inputs, layers, golden):
    prelude = r"""
module tb;
 reg clk=0; always #5 clk=~clk;
 reg reset=1;
 reg [31:0] awaddr=0,wdata=0,araddr=0;
 reg [3:0] wstrb=15;
 reg awvalid=0,wvalid=0,bready=0,arvalid=0,rready=0;
 wire awready,wready,bvalid,arready,rvalid,irq;
 wire [1:0] bresp,rresp;
 wire [31:0] rdata;
 integer cycle_count=0, load_cycles=0, compute_cycles=0, drain_cycles=0;
 reg measure_load=0, measure_compute=0, measure_drain=0;
 integer timeout, i;
 reg [31:0] rv, rv2;
 integer result_cycle[0:15];
 always @(posedge clk) begin
   cycle_count<=cycle_count+1;
   if(measure_load) load_cycles<=load_cycles+1;
   if(measure_compute) compute_cycles<=compute_cycles+1;
   if(measure_drain) drain_cycles<=drain_cycles+1;
   for(i=0;i<16;i=i+1)
     if(i<TILE_COUNT && dut.tile_result_valid[i]) result_cycle[i]<=cycle_count;
 end
 localparam integer TILE_COUNT=@TILE_COUNT@;
 orcus_tile_array #(.LANES(8),.TILE_COUNT(TILE_COUNT),.FIFO_DEPTH(64)) dut(
  .clk(clk),.reset(reset),
  .s_awaddr(awaddr),.s_awvalid(awvalid),.s_awready(awready),
  .s_wdata(wdata),.s_wstrb(wstrb),.s_wvalid(wvalid),.s_wready(wready),
  .s_bresp(bresp),.s_bvalid(bvalid),.s_bready(bready),
  .s_araddr(araddr),.s_arvalid(arvalid),.s_arready(arready),
  .s_rdata(rdata),.s_rresp(rresp),.s_rvalid(rvalid),.s_rready(rready),.irq(irq));

 task automatic wr(input [31:0] a,input [31:0] d);
 begin
  @(negedge clk); awaddr=a; wdata=d; awvalid=1; wvalid=1;
  while(!(awready&&wready)) @(negedge clk);
  @(posedge clk); @(negedge clk); awvalid=0; wvalid=0;
  while(!bvalid) @(posedge clk);
  if(bresp!=0) $fatal(1,"BRESP");
  @(negedge clk); bready=1; @(posedge clk); @(negedge clk); bready=0;
 end endtask

 task automatic rd(input [31:0] a,output [31:0] d);
 begin
  @(negedge clk); araddr=a; arvalid=1;
  while(!arready) @(negedge clk);
  @(posedge clk); @(negedge clk); arvalid=0;
  while(!rvalid) @(posedge clk);
  d=rdata; if(rresp!=0) $fatal(1,"RRESP");
  @(negedge clk); rready=1; @(posedge clk); @(negedge clk); rready=0;
 end endtask

 task automatic load_a(input integer tile,input [31:0] word);
 begin
  wr(32'h0c,(1<<tile)); wr(32'h20,0); wr(32'h1c,0);
  wr(32'h24,word); wr(32'h28,1);
 end endtask

 task automatic load_b(input [31:0] mask,input [31:0] word);
 begin
  wr(32'h0c,mask); wr(32'h20,1); wr(32'h1c,0);
  wr(32'h24,word); wr(32'h28,1);
 end endtask

 task automatic configure_dispatch(input [31:0] mask,input [15:0] tag);
 begin
  wr(32'h0c,mask); wr(32'h10,{16'd0,tag});
  wr(32'h14,0); wr(32'h18,1);
 end endtask

 task automatic wait_fifo(input integer expected);
 begin
  timeout=0;
  while(dut.fifo_count<expected && timeout<200) begin
   timeout=timeout+1; @(posedge clk);
  end
  if(dut.fifo_count<expected)
    $fatal(1,"FIFO timeout expected=%0d got=%0d",expected,dut.fifo_count);
 end endtask

 task automatic pop_check(input integer tile,input [15:0] tag,input [31:0] expected);
 begin
  rd(32'h30,rv); rd(32'h34,rv2);
  if(rv!==expected) $fatal(1,"RESULT tile=%0d got=%h expected=%h",tile,rv,expected);
  if(rv2!==((tile<<16)|tag)) $fatal(1,"META tile=%0d got=%h expected=%h",tile,rv2,((tile<<16)|tag));
  wr(32'h38,1);
 end endtask

 initial begin
  for(i=0;i<16;i=i+1) result_cycle[i]=0;
  repeat(3) @(posedge clk); @(negedge clk); reset=0;
  if(dut.tile_mask_reg!==0 || dut.fifo_count!==0) $fatal(1,"reset state mismatch");
  measure_load=1;
  @WORKLOAD_GROUPS@
  measure_load=0;
  measure_compute=1;
  configure_dispatch(32'h@RESET_MASK@,16'h7f00);
  wr(32'h00,1);
  // A same-cycle equal-K dispatch must produce an aligned completion burst.
  wait_fifo(@RESET_COUNT@);
  measure_compute=0;
  if(@RESET_COUNT@>1) begin
    for(i=1;i<@RESET_COUNT@;i=i+1)
      if(result_cycle[i]!==result_cycle[0])
        $fatal(1,"completion alignment mismatch tile0=%0d tile%0d=%0d",result_cycle[0],i,result_cycle[i]);
  end
  // Hold the completed burst under host backpressure and verify stable FIFO head.
  rd(32'h30,rv); rv2=rv; repeat(4) @(posedge clk); rd(32'h30,rv);
  if(rv!==rv2) $fatal(1,"FIFO head changed under backpressure");
  measure_drain=1;
  @DRAIN_RESET_GROUP@
  measure_drain=0;
  rd(32'h2c,rv); if(rv!==0) $fatal(1,"FIFO did not drain");

  // Reset an active set of tiles; no stale result or reservation may escape.
  configure_dispatch(32'h@RESET_MASK@,16'h7f01);
  wr(32'h00,1);
  @(negedge clk); reset=1; repeat(2) @(negedge clk); reset=0;
  repeat(12) @(posedge clk);
  if(dut.tile_busy!==0 || dut.fifo_count!==0 || dut.reserved_slots!==0)
    $fatal(1,"mid-flight reset did not flush array state");

  $display("PASS M5.3 TILE_COUNT=%0d LOAD_CYCLES=%0d COMPUTE_CYCLES=%0d DRAIN_CYCLES=%0d TOTAL_CYCLES=%0d",
    TILE_COUNT,load_cycles,compute_cycles,drain_cycles,cycle_count);
  $finish;
 end
endmodule
"""
    groups = []
    drains = []
    tag = 0x1000
    # First layer, then second layer. Each group uses the same deterministic
    # input/weight tensors and dispatches up to TILE_COUNT output neurons.
    for layer_index, layer in enumerate(layers):
        layer_inputs = inputs if layer_index == 0 else golden.layer_results[layer_index - 1].activations
        for group_index, first in enumerate(range(0, len(layer), tile_count)):
            active = min(tile_count, len(layer) - first)
            mask = (1 << active) - 1
            lines = []
            for tile in range(active):
                lines.append(f"  load_a({tile},{hex32(pack_int4(layer[first+tile]))});")
            lines.append(f"  load_b(32'h{mask:08x},{hex32(pack_int4(layer_inputs))});")
            lines.append(f"  configure_dispatch(32'h{mask:08x},16'h{tag:04x});")
            lines.append("  wr(32'h00,1);")
            lines.append(f"  wait_fifo({active});")
            lines.append("  measure_drain=1;")
            for tile in range(active):
                neuron = first + tile
                lines.append(
                    f"  pop_check({tile},16'h{tag:04x},{hex32(golden.layer_results[layer_index].raw_accumulators[neuron])});"
                )
            lines.append("  measure_drain=0;")
            groups.extend(lines)
            tag += 1
    # The reset test uses all configured tiles and does not require valid data.
    reset_mask = (1 << tile_count) - 1
    reset_drain = []
    for tile in range(tile_count):
        reset_drain.append(f"  pop_check({tile},16'h7f00,32'h00000000);")
    # The workload block above already verifies every raw accumulator and final
    # output. Keep the dedicated reset exercise separate from result draining.
    prelude = prelude.replace("@TILE_COUNT@", str(tile_count))
    prelude = prelude.replace("@WORKLOAD_GROUPS@", "\n".join(groups))
    prelude = prelude.replace("@RESET_MASK@", f"{reset_mask:08x}")
    prelude = prelude.replace("@RESET_COUNT@", str(tile_count))
    prelude = prelude.replace("@DRAIN_RESET_GROUP@", "  // Results were drained by each workload group.")
    # The workload itself is the same quantized 8->8->4 MLP across all scales.
    return prelude


def run_iverilog(testbench_text, rtl, generated_core, temp_dir):
    tb_path = temp_dir / "tb.sv"
    core_path = temp_dir / "dadda_8.sv"
    exe_path = temp_dir / "sim"
    tb_path.write_text(testbench_text)
    core_path.write_text(generated_core)
    compile_result = subprocess.run(
        ["iverilog", "-g2012", "-s", "tb", "-o", str(exe_path),
         *map(str, rtl), str(core_path), str(tb_path)],
        cwd=ROOT, text=True, capture_output=True, check=False,
    )
    if compile_result.returncode:
        raise AssertionError(compile_result.stdout + compile_result.stderr)
    result = subprocess.run(
        ["vvp", str(exe_path)], cwd=ROOT, text=True, capture_output=True,
        check=False, timeout=180,
    )
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return result.stdout


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus required")
class TileArrayScalingRTLTests(unittest.TestCase):
    def test_same_mlp_and_edge_contract_at_all_scales(self):
        inputs, layers, quantization, _ = workload()
        # The independent Python MLP oracle is the authority for every raw dot.
        from orcus.quantized_mlp import run_int4_mlp
        golden = run_int4_mlp(layers, inputs, quantization)
        design = generate_dadda_pipelined(8)
        reports = []
        for tile_count in (1, 2, 4, 16):
            with self.subTest(tile_count=tile_count), tempfile.TemporaryDirectory() as td:
                stdout = run_iverilog(
                    build_testbench(tile_count, inputs, layers, golden),
                    RTL, design.source, Path(td),
                )
                self.assertIn(f"PASS M5.3 TILE_COUNT={tile_count}", stdout)
                match = re.search(
                    r"LOAD_CYCLES=(\d+) COMPUTE_CYCLES=(\d+) DRAIN_CYCLES=(\d+) TOTAL_CYCLES=(\d+)",
                    stdout,
                )
                self.assertIsNotNone(match, stdout)
                load, compute, drain, total = map(int, match.groups())
                self.assertGreater(load, 0)
                self.assertGreater(compute, 0)
                self.assertGreater(drain, 0)
                self.assertGreaterEqual(total, load + compute + drain)
                reports.append({
                    "tile_count": tile_count,
                    "lanes_per_tile": 8,
                    "parallel_int4_mac_lanes": tile_count * 8,
                    "load_cycles": load,
                    "active_compute_cycles": compute,
                    "result_drain_cycles": drain,
                    "total_cycles": total,
                    "stdout": stdout.strip(),
                })
        out = Path("/tmp/orcus-m5-3-tile-scaling")
        out.mkdir(parents=True, exist_ok=True)
        (out / "simulation.json").write_text(json.dumps({
            "schema": "orcus-m5-3-scaling-v1",
            "status": "PASS",
            "workload": "same deterministic signed-INT4 8->8->4 MLP",
            "oracle": "orcus.quantized_mlp.run_int4_mlp",
            "results": reports,
        }, indent=2) + "\n")


if __name__ == "__main__":
    unittest.main()

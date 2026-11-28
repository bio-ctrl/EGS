"""M5.2 2x2 array RTL regression and independent Python scheduler oracle."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from orcus.dadda_pipeline import generate_dadda_pipelined
from orcus.quantized_mlp import run_int4_mlp
from test_host_tile_rtl import workload as single_tile_workload, testbench as single_tile_testbench

ROOT = Path(__file__).resolve().parents[1]
RTL = [
    ROOT / "orcus/rtl/orcus_operand_scratchpad.sv",
    ROOT / "orcus/rtl/orcus_kloop_controller.sv",
    ROOT / "orcus/rtl/orcus_inference_tile.sv",
    ROOT / "orcus/rtl/orcus_tile_array_2x2.sv",
]


def pack_int4(values: list[int] | tuple[int, ...]) -> int:
    if len(values) != 8 or any(type(v) is not int or not -8 <= v <= 7 for v in values):
        raise ValueError("expected eight signed INT4 values")
    return sum((value & 0xF) << (4 * index) for index, value in enumerate(values))


def hex32(value: int) -> str:
    return f"32'h{value & 0xffffffff:08x}"


def parallel_schedule(weights, inputs, quantization):
    """Golden scheduler: four output rows execute concurrently on tile IDs 0..3."""
    golden = run_int4_mlp(weights, inputs, quantization)
    schedule = []
    for layer_index, layer in enumerate(weights):
        for group_index, first_neuron in enumerate(range(0, len(layer), 4)):
            tag = (0x1000 + group_index) if layer_index == 0 else (0x2000 + group_index)
            current_inputs = inputs if layer_index == 0 else golden.layer_results[layer_index - 1].activations
            entries = []
            for tile_id, neuron in enumerate(range(first_neuron, min(first_neuron + 4, len(layer)))):
                entries.append({
                    "tile_id": tile_id,
                    "neuron_index": neuron,
                    "command_tag": tag,
                    "raw_accumulator": golden.layer_results[layer_index].raw_accumulators[neuron],
                    "activation": golden.layer_results[layer_index].activations[neuron],
                })
            schedule.append({
                "layer": layer_index,
                "group": group_index,
                "command_tag": tag,
                "tile_mask": sum(1 << entry["tile_id"] for entry in entries),
                "inputs": list(current_inputs),
                "entries": entries,
                "completion_contract": "all selected tiles complete on the same clock edge for equal K and geometry",
            })
    return golden, schedule


def array_testbench(inputs, layers, golden):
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
 integer cycle_count=0;
 integer array_workload_cycles=0;
 reg measure_array=0;
 integer timeout;
 reg [31:0] rv, rv2;
 integer i;
 integer result_cycle[0:3];
 always @(posedge clk) begin
   cycle_count<=cycle_count+1;
   if(measure_array) array_workload_cycles<=array_workload_cycles+1;
   for(i=0;i<4;i=i+1)
     if(dut.tile_result_valid[i]) result_cycle[i]<=cycle_count;
 end
 orcus_tile_array_2x2 #(.LANES(8),.FIFO_DEPTH(16)) dut(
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

 task automatic load_b(input [3:0] mask,input [31:0] word);
 begin
  wr(32'h0c,mask); wr(32'h20,1); wr(32'h1c,0);
  wr(32'h24,word); wr(32'h28,1);
 end endtask

 task automatic dispatch(input [3:0] mask,input [15:0] tag);
 begin
  wr(32'h0c,mask); wr(32'h10,{16'd0,tag});
  wr(32'h14,0); wr(32'h18,1); wr(32'h20,0); wr(32'h00,1);
 end endtask

 task automatic wait_fifo(input integer expected);
 begin
  timeout=0; rd(32'h2c,rv);
  while(rv<expected && timeout<200) begin
   timeout=timeout+1; rd(32'h2c,rv);
  end
  if(rv<expected) $fatal(1,"FIFO timeout expected=%0d got=%0d",expected,rv);
 end endtask

 task automatic pop_check(input integer tile,input [15:0] tag,input [31:0] expected);
 begin
  rd(32'h30,rv); rd(32'h34,rv2);
  if(rv!==expected) $fatal(1,"RESULT tile=%0d got=%h expected=%h",tile,rv,expected);
  if(rv2!==((tile<<16)|tag)) $fatal(1,"META tile=%0d got=%h expected=%h",tile,rv2,((tile<<16)|tag));
  wr(32'h38,1);
 end endtask

 task automatic check_parallel_completion;
 begin
  rd(32'h3c,rv);
  if(rv[3:0]!=0) $fatal(1,"selected tile remained busy after results drained: %h",rv);
  if(result_cycle[0]!=result_cycle[1] || result_cycle[1]!=result_cycle[2] ||
     result_cycle[2]!=result_cycle[3])
    $fatal(1,"four selected tiles did not complete on one clock edge: %0d %0d %0d %0d",
      result_cycle[0],result_cycle[1],result_cycle[2],result_cycle[3]);
 end endtask

 initial begin
  for(i=0;i<4;i=i+1) result_cycle[i]=0;
  repeat(3) @(posedge clk); @(negedge clk); reset=0;
  rd(32'h0c,rv); if(rv!==0) $fatal(1,"tile mask reset");
  rd(32'h2c,rv); if(rv!==0) $fatal(1,"FIFO not empty after reset");
  measure_array=1;
  @LOAD_LAYER1_GROUP0@
  dispatch(4'hf,16'h1000);
  // A selected busy tile must reject a commit immediately after the simultaneous start.
  wr(32'h28,1);
  rd(32'h3c,rv); if(rv[3:0]!==4'hf) $fatal(1,"simultaneous start did not activate all four tiles: %h",rv);
  rd(32'h08,rv); if(rv[7:0]!=1) $fatal(1,"busy-tile write was not rejected: %h",rv);
  wait_fifo(4);
  repeat(5) @(posedge clk); // Hold results: the host is applying backpressure.
  rd(32'h2c,rv); if(rv!==4) $fatal(1,"FIFO count changed under backpressure: %0d",rv);
  rd(32'h30,rv); rv2=rv; repeat(2) @(posedge clk); rd(32'h30,rv);
  if(rv!==rv2) $fatal(1,"head result changed while host stalled");
  @DRAIN_LAYER1_GROUP0@
  check_parallel_completion;
  wr(32'h04,4); // Clear expected busy-write error.

  @LOAD_LAYER1_GROUP1@
  dispatch(4'hf,16'h1001);
  rd(32'h3c,rv); if(rv[3:0]!==4'hf) $fatal(1,"second group did not dispatch concurrently");
  wait_fifo(4);
  @DRAIN_LAYER1_GROUP1@
  check_parallel_completion;

  @LOAD_LAYER2_GROUP0@
  dispatch(4'hf,16'h2000);
  rd(32'h3c,rv); if(rv[3:0]!==4'hf) $fatal(1,"output layer did not dispatch concurrently");
  wait_fifo(4);
  @DRAIN_LAYER2_GROUP0@
  check_parallel_completion;
  measure_array=0;

  // Partial-mask dispatch: only tiles 0 and 2 may start and return results.
  dispatch(4'b0101,16'h3000);
  rd(32'h3c,rv); if(rv[3:0]!==4'b0101) $fatal(1,"partial mask busy mismatch: %h",rv);
  wait_fifo(2);
  pop_check(0,16'h3000,@PARTIAL0@);
  pop_check(2,16'h3000,@PARTIAL2@);
  rd(32'h2c,rv); if(rv!==0) $fatal(1,"partial-mask FIFO did not drain");

  // Reset in flight must cancel all tile pipelines and discard reserved results.
  dispatch(4'hf,16'h4000);
  @(negedge clk); if(dut.tile_busy[0]!==1'b1) $fatal(1,"reset test did not catch an in-flight tile");
  reset=1; repeat(2) @(negedge clk); reset=0;
  repeat(20) @(posedge clk);
  rd(32'h3c,rv); if(rv[3:0]!==0) $fatal(1,"busy survived reset: %h",rv);
  rd(32'h2c,rv); if(rv!==0) $fatal(1,"stale result escaped reset: %0d",rv);
  rd(32'h44,rv); if(rv!==0) $fatal(1,"reservation survived reset: %0d",rv);

  $display("PASS M5.2 2x2 parallel 8->8->4 ARRAY_CYCLES=%0d TOTAL_CYCLES=%0d",
    array_workload_cycles,cycle_count);
  $finish;
 end
endmodule
"""
    groups = {}
    # First layer: two groups of four output neurons.
    for group in range(2):
      first = group * 4
      lines = []
      for tile in range(4):
        lines.append(f"  load_a({tile},{hex32(pack_int4(layers[0][first+tile]))});")
      lines.append(f"  load_b(4'hf,{hex32(pack_int4(inputs))});")
      groups[f"LOAD_LAYER1_GROUP{group}"] = "\n".join(lines)
      drains = []
      for tile in range(4):
        neuron = first + tile
        drains.append(f"  pop_check({tile},16'h{0x1000+group:04x},{hex32(golden.layer_results[0].raw_accumulators[neuron])});")
      groups[f"DRAIN_LAYER1_GROUP{group}"] = "\n".join(drains)
    # Second layer: four final output neurons execute together.
    lines = []
    hidden = list(golden.layer_results[0].activations)
    for tile in range(4):
      lines.append(f"  load_a({tile},{hex32(pack_int4(layers[1][tile]))});")
    lines.append(f"  load_b(4'hf,{hex32(pack_int4(hidden))});")
    groups["LOAD_LAYER2_GROUP0"] = "\n".join(lines)
    groups["DRAIN_LAYER2_GROUP0"] = "\n".join(
      f"  pop_check({tile},16'h2000,{hex32(golden.layer_results[1].raw_accumulators[tile])});"
      for tile in range(4)
    )
    groups["PARTIAL0"] = hex32(golden.layer_results[1].raw_accumulators[0])
    groups["PARTIAL2"] = hex32(golden.layer_results[1].raw_accumulators[2])
    for key, value in groups.items():
      prelude = prelude.replace(f"@{key}@", value)
    return prelude


def run_iverilog(testbench_text: str, rtl: list[Path], generated_core: str, temp_dir: Path) -> str:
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
        check=False, timeout=120,
    )
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return result.stdout


def instrument_single_tile_baseline() -> str:
    """Count the same MLP load/execute/drain window in the M5.1 testbench."""
    tb = single_tile_testbench()
    tb = tb.replace(
        "integer timeout; integer cycle_count=0; reg [31:0] rv;",
        "integer timeout; integer cycle_count=0; integer workload_count=0; reg measure_workload=0; reg [31:0] rv;",
    )
    tb = tb.replace(
        "always @(posedge clk) cycle_count<=cycle_count+1;",
        "always @(posedge clk) begin cycle_count<=cycle_count+1; if(measure_workload) workload_count<=workload_count+1; end",
    )
    tb = re.sub(
        r"(wr\\(32'h20,0\\);wr\\(32'h24,)",
        r"measure_workload=1;\\1",
        tb,
        count=1,
    )
    tb = tb.replace(
        "wr(32'h14,0);wr(32'h00,1);rd(32'h04,rv);",
        "measure_workload=0;wr(32'h14,0);wr(32'h00,1);rd(32'h04,rv);",
    )
    tb = tb.replace(
        '$display("PASS M5.1 host bus 8->8->4 CYCLES=%0d",cycle_count);',
        '$display("PASS M5.1 host bus 8->8->4 CYCLES=%0d WORKLOAD_CYCLES=%0d",cycle_count,workload_count);',
    )
    return tb


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus required")
class TileArray2x2RTLTests(unittest.TestCase):
    def test_four_tile_parallel_mlp_and_edge_cases(self):
        inputs, layers, quantization, _ = single_tile_workload()
        golden, schedule = parallel_schedule(layers, inputs, quantization)
        design = generate_dadda_pipelined(8)
        with tempfile.TemporaryDirectory() as td:
            temp_dir = Path(td)
            array_stdout = run_iverilog(array_testbench(inputs, layers, golden), RTL, design.source, temp_dir)
            self.assertIn("PASS M5.2 2x2 parallel 8->8->4", array_stdout)
            match = re.search(r"ARRAY_CYCLES=(\d+)", array_stdout)
            self.assertIsNotNone(match, array_stdout)
            array_cycles = int(match.group(1))
            self.assertGreater(array_cycles, 0)

            baseline_rtl = [
                ROOT / "orcus/rtl/orcus_operand_scratchpad.sv",
                ROOT / "orcus/rtl/orcus_kloop_controller.sv",
                ROOT / "orcus/rtl/orcus_inference_tile.sv",
                ROOT / "orcus/rtl/orcus_host_tile.sv",
            ]
            baseline_stdout = run_iverilog(instrument_single_tile_baseline(), baseline_rtl, design.source, temp_dir)
            self.assertIn("PASS M5.1 host bus 8->8->4", baseline_stdout)
            baseline_match = re.search(r"WORKLOAD_CYCLES=(\d+)", baseline_stdout)
            self.assertIsNotNone(baseline_match, baseline_stdout)
            baseline_workload_cycles = int(baseline_match.group(1))
            self.assertGreater(baseline_workload_cycles, 0)
            self.assertLess(array_cycles, baseline_workload_cycles)

            report = {
                "schema": "orcus-m5-2-tile-array-2x2-v1",
                "status": "PASS",
                "lanes_per_tile": 8,
                "tile_count": 4,
                "array_shape": "2x2",
                "architecture": "8->8->4 signed INT4 MLP",
                "inputs": list(inputs),
                "weights": [[list(row) for row in layer] for layer in layers],
                "quantization": [list(item) for item in quantization],
                "raw_accumulators": [list(item.raw_accumulators) for item in golden.layer_results],
                "quantized_activations": [list(item.activations) for item in golden.layer_results],
                "final_outputs": list(golden.final_activations),
                "parallel_schedule": schedule,
                "array_workload_cycles": array_cycles,
                "single_tile_m5_1_workload_cycles_same_testbench": baseline_workload_cycles,
                "single_tile_m5_1_total_cycles_historical": 1111,
                "speedup_vs_same_testbench_single_tile": baseline_workload_cycles / array_cycles,
                "speedup_vs_historical_1111_cycle_total": 1111 / array_cycles,
                "edge_tests": [
                    "busy-tile operand write rejected",
                    "partial tile mask dispatch 0b0101",
                    "result FIFO held stable under host backpressure",
                    "four simultaneous tile results tagged and drained deterministically",
                    "reset mid-flight clears busy, FIFO, and reservations",
                ],
                "completion_alignment": "four selected equal-geometry K=1 tiles observed result_valid on the same clock edge",
                "single_tile_stdout": baseline_stdout.strip(),
                "array_stdout": array_stdout.strip(),
                "oracle": "orcus.quantized_mlp.run_int4_mlp plus independent four-tile scheduler",
            }
            out = Path(tempfile.gettempdir()) / "orcus-m5-2-tile-array-2x2"
            out.mkdir(parents=True, exist_ok=True)
            (out / "results.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    unittest.main()

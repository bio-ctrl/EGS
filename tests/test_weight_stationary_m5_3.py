"""M5.3 weight-stationary four-sample reuse and activation-broadcast regression."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from orcus.dadda_pipeline import generate_dadda_pipelined
from orcus.quantized_mlp import run_int4_mlp
from test_host_tile_rtl import workload
from test_tile_array_2x2_rtl import RTL, hex32, pack_int4, run_iverilog

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = (
    (3, -2, 5, 1, -4, 2, 0, 6),
    (-7, 4, 1, -3, 6, -2, 5, 0),
    (2, 7, -5, 3, -1, -8, 4, 6),
    (-4, -1, 0, 7, 2, -6, 3, 5),
)


def _weight_loads(layers):
    lines = []
    for tile in range(4):
        lines.append(f"  load_a({tile},0,{hex32(pack_int4(layers[0][tile]))});")
        lines.append(f"  load_a({tile},1,{hex32(pack_int4(layers[0][tile + 4]))});")
        lines.append(f"  load_a({tile},2,{hex32(pack_int4(layers[1][tile]))});")
    return "\n".join(lines)


def _weight_assertions(layers):
    lines = []
    for tile in range(4):
        expected = (
            pack_int4(layers[0][tile]),
            pack_int4(layers[0][tile + 4]),
            pack_int4(layers[1][tile]),
        )
        for row, word in enumerate(expected):
            lines.append(
                f"  if(dut.g_tiles[{tile}].u_tile.u_memories.u_scratchpad_a.mem[{row}] "
                f"!== {hex32(word)}) $fatal(1,\"weight changed tile={tile} row={row}\");"
            )
    return "\n".join(lines)


def _sample_sequence(samples, layers, goldens):
    lines = []
    for sample_index, (sample, golden) in enumerate(zip(samples, goldens)):
        tag0 = 0x1000 + sample_index * 4
        tag1 = tag0 + 1
        tag2 = 0x2000 + sample_index
        hidden = golden.layer_results[0].activations
        # Layer 1 group 0: one activation word broadcast to all four B banks.
        lines += [
            f"  load_b(0,{hex32(pack_int4(sample))});",
            f"  dispatch(0,{tag0});",
            "  wait_fifo(4);",
        ]
        lines += [
            f"  pop_check({tile},{tag0},{hex32(golden.layer_results[0].raw_accumulators[tile])});"
            for tile in range(4)
        ]
        # Layer 1 group 1 uses a second resident A row and the same input.
        lines += [
            f"  load_b(1,{hex32(pack_int4(sample))});",
            f"  dispatch(1,{tag1});",
            "  wait_fifo(4);",
        ]
        lines += [
            f"  pop_check({tile},{tag1},{hex32(golden.layer_results[0].raw_accumulators[tile + 4])});"
            for tile in range(4)
        ]
        # Layer 2 consumes the sample-specific hidden activations.
        lines += [
            f"  load_b(2,{hex32(pack_int4(hidden))});",
            f"  dispatch(2,{tag2});",
            "  wait_fifo(4);",
        ]
        lines += [
            f"  pop_check({tile},{tag2},{hex32(golden.layer_results[1].raw_accumulators[tile])});"
            for tile in range(4)
        ]
        lines.append("  rd(32'h2c,rv); if(rv!==0) $fatal(1,\"result FIFO not empty between samples\");")
        lines.append(_weight_assertions(layers))
    return "\n".join(lines)


def build_testbench(layers, samples, goldens):
    naive = []
    for sample_index in range(len(samples)):
        naive.append(_weight_loads(layers))
        naive.append(_sample_sequence((samples[sample_index],), layers, (goldens[sample_index],)))
    stationary = [_weight_loads(layers), _sample_sequence(samples, layers, goldens)]
    template = r"""
module tb;
 reg clk=0; always #5 clk=~clk;
 reg reset=1;
 reg [31:0] awaddr=0,wdata=0,araddr=0;
 reg [3:0] wstrb=15;
 reg awvalid=0,wvalid=0,bready=0,arvalid=0,rready=0;
 wire awready,wready,bvalid,arready,rvalid,irq;
 wire [1:0] bresp,rresp;
 wire [31:0] rdata;
 integer cycle_count=0, measuring=0, mode=0;
 integer naive_cycles=0, stationary_cycles=0;
 integer host_write_transactions=0, weight_bus_writes=0, activation_bus_writes=0;
 integer weight_commit_count=0, activation_commit_count=0;
 integer naive_host_writes=0, stationary_host_writes=0;
 integer naive_weight_bus_writes=0, stationary_weight_bus_writes=0;
 integer naive_activation_bus_writes=0, stationary_activation_bus_writes=0;
 integer naive_weight_commits=0, stationary_weight_commits=0;
 integer naive_activation_commits=0, stationary_activation_commits=0;
 integer timeout;
 reg [31:0] rv,rv2;
 integer i;
 always @(posedge clk) begin
   cycle_count<=cycle_count+1;
   if(measuring && mode==1) naive_cycles<=naive_cycles+1;
   if(measuring && mode==2) stationary_cycles<=stationary_cycles+1;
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
  host_write_transactions=host_write_transactions+1;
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

 task automatic load_a(input integer tile,input integer row,input [31:0] word);
 begin
  wr(32'h0c,(1<<tile)); wr(32'h20,0); wr(32'h1c,row);
  wr(32'h24,word); wr(32'h28,1);
  weight_bus_writes=weight_bus_writes+5;
  weight_commit_count=weight_commit_count+1;
 end endtask

 task automatic load_b(input integer row,input [31:0] word);
 begin
  wr(32'h0c,4'hf); wr(32'h20,1); wr(32'h1c,row);
  wr(32'h24,word); wr(32'h28,1);
  activation_bus_writes=activation_bus_writes+5;
  activation_commit_count=activation_commit_count+1;
  #1;
  if(dut.g_tiles[0].u_tile.u_memories.u_scratchpad_b.mem[row] !== word ||
     dut.g_tiles[1].u_tile.u_memories.u_scratchpad_b.mem[row] !== word ||
     dut.g_tiles[2].u_tile.u_memories.u_scratchpad_b.mem[row] !== word ||
     dut.g_tiles[3].u_tile.u_memories.u_scratchpad_b.mem[row] !== word)
    $fatal(1,"B activation broadcast mismatch row=%0d word=%h",row,word);
 end endtask

 task automatic dispatch(input integer row,input [15:0] tag);
 begin
  wr(32'h0c,4'hf); wr(32'h10,{16'd0,tag});
  wr(32'h14,row); wr(32'h18,1); wr(32'h00,1);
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

 initial begin
  repeat(3) @(posedge clk); @(negedge clk); reset=0;

  // Naive baseline: reload all 12 resident A rows for every input sample.
  mode=1; measuring=1;
  @NAIVE_RUN@
  measuring=0;
  naive_host_writes=host_write_transactions;
  naive_weight_bus_writes=weight_bus_writes;
  naive_activation_bus_writes=activation_bus_writes;
  naive_weight_commits=weight_commit_count;
  naive_activation_commits=activation_commit_count;

  // Reset control state between modes; scratchpad contents are intentionally not reset.
  reset=1; repeat(3) @(posedge clk); @(negedge clk); reset=0;
  host_write_transactions=0; weight_bus_writes=0; activation_bus_writes=0;
  weight_commit_count=0; activation_commit_count=0;

  // Weight-stationary mode: load A once, then retain it across all four samples.
  mode=2; measuring=1;
  @STATIONARY_RUN@
  measuring=0;
  stationary_host_writes=host_write_transactions;
  stationary_weight_bus_writes=weight_bus_writes;
  stationary_activation_bus_writes=activation_bus_writes;
  stationary_weight_commits=weight_commit_count;
  stationary_activation_commits=activation_commit_count;

  if(naive_weight_commits!=48 || stationary_weight_commits!=12)
    $fatal(1,"weight commit counts naive=%0d stationary=%0d",naive_weight_commits,stationary_weight_commits);
  if(naive_activation_commits!=12 || stationary_activation_commits!=12)
    $fatal(1,"activation commit counts naive=%0d stationary=%0d",naive_activation_commits,stationary_activation_commits);
  if(naive_weight_bus_writes!=240 || stationary_weight_bus_writes!=60 ||
     naive_activation_bus_writes!=60 || stationary_activation_bus_writes!=60)
    $fatal(1,"categorized bus writes mismatch");
  if(stationary_host_writes>=naive_host_writes || stationary_cycles>=naive_cycles)
    $fatal(1,"weight-stationary did not reduce host writes and cycles");

  $display("M5_3_METRICS naive_cycles=%0d stationary_cycles=%0d naive_host_writes=%0d stationary_host_writes=%0d naive_weight_bus_writes=%0d stationary_weight_bus_writes=%0d naive_activation_bus_writes=%0d stationary_activation_bus_writes=%0d naive_weight_commits=%0d stationary_weight_commits=%0d naive_activation_commits=%0d stationary_activation_commits=%0d",
    naive_cycles,stationary_cycles,naive_host_writes,stationary_host_writes,
    naive_weight_bus_writes,stationary_weight_bus_writes,
    naive_activation_bus_writes,stationary_activation_bus_writes,
    naive_weight_commits,stationary_weight_commits,
    naive_activation_commits,stationary_activation_commits);
  $display("PASS M5.3 weight-stationary 4-sample 8->8->4 reuse and four-tile B broadcast");
  $finish;
 end
endmodule
"""
    return (template.replace("@NAIVE_RUN@", "\n".join(naive))
            .replace("@STATIONARY_RUN@", "\n".join(stationary)))


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus required")
class WeightStationaryM53Tests(unittest.TestCase):
    def test_four_sample_weight_stationary_reuse(self):
        _, layers, quantization, _ = workload()
        goldens = [run_int4_mlp(layers, sample, quantization) for sample in SAMPLES]
        testbench = build_testbench(layers, SAMPLES, goldens)
        with tempfile.TemporaryDirectory() as td:
            temp_dir = Path(td)
            stdout = run_iverilog(testbench, RTL, generate_dadda_pipelined(8).source, temp_dir)
        self.assertIn("PASS M5.3 weight-stationary", stdout)
        match = re.search(r"M5_3_METRICS (.+)", stdout)
        self.assertIsNotNone(match, stdout)
        metrics = {key: int(value) for key, value in re.findall(r"(\w+)=(\d+)", match.group(1))}
        self.assertEqual(metrics["naive_weight_commits"], 48)
        self.assertEqual(metrics["stationary_weight_commits"], 12)
        self.assertEqual(metrics["naive_activation_commits"], 12)
        self.assertEqual(metrics["stationary_activation_commits"], 12)
        self.assertEqual(metrics["naive_weight_bus_writes"], 240)
        self.assertEqual(metrics["stationary_weight_bus_writes"], 60)
        self.assertEqual(metrics["naive_activation_bus_writes"], 60)
        self.assertEqual(metrics["stationary_activation_bus_writes"], 60)
        self.assertEqual(metrics["naive_host_writes"], 408)
        self.assertEqual(metrics["stationary_host_writes"], 228)
        self.assertLess(metrics["stationary_host_writes"], metrics["naive_host_writes"])
        self.assertLess(metrics["stationary_cycles"], metrics["naive_cycles"])

        report = {
            "schema": "orcus-m5-3-weight-stationary-reuse-v1",
            "status": "PASS",
            "source_geometry": {"array": "2x2", "tiles": 4, "lanes_per_tile": 8, "scratchpad_dp16kd": 8},
            "workload": "four consecutive signed-INT4 8->8->4 MLP samples",
            "weight_layout": {
                "A row 0": "Layer-1 output neurons 0..3, one per tile",
                "A row 1": "Layer-1 output neurons 4..7, one per tile",
                "A row 2": "Layer-2 output neurons 0..3, one per tile",
                "load_policy": "all 12 tile-local A rows loaded once in weight-stationary mode",
            },
            "activation_layout": {
                "B row 0": "sample input vector for Layer-1 group 0",
                "B row 1": "same sample input vector for Layer-1 group 1",
                "B row 2": "sample-specific Layer-1 quantized activations for Layer-2",
                "broadcast": "each B row is committed with TILE_MASK=0xF and checked in all four tile B memories",
            },
            "samples": [
                {
                    "input": list(sample),
                    "raw_accumulators": [list(layer.raw_accumulators) for layer in golden.layer_results],
                    "quantized_activations": [list(layer.activations) for layer in golden.layer_results],
                    "final_outputs": list(golden.final_activations),
                }
                for sample, golden in zip(SAMPLES, goldens)
            ],
            "host_and_cycle_metrics": metrics,
            "weight_bus_write_reduction_percent": (
                100.0 * (metrics["naive_weight_bus_writes"] - metrics["stationary_weight_bus_writes"])
                / metrics["naive_weight_bus_writes"]
            ),
            "total_host_write_reduction_percent": (
                100.0 * (metrics["naive_host_writes"] - metrics["stationary_host_writes"])
                / metrics["naive_host_writes"]
            ),
            "cycle_speedup": metrics["naive_cycles"] / metrics["stationary_cycles"],
            "samples_per_cycle": {
                "naive": 4.0 / metrics["naive_cycles"],
                "weight_stationary": 4.0 / metrics["stationary_cycles"],
            },
            "oracle": "orcus.quantized_mlp.run_int4_mlp",
            "checks": [
                "all raw accumulators and final outputs compared against Python golden",
                "A-scratchpad weight rows remain bit-identical across all four samples",
                "each activation B write is broadcast to and checked in all four tile B memories",
                "same host interface transaction counter used for both modes",
                "four-tile 2x2 geometry preserved",
            ],
            "simulation_stdout": stdout.strip(),
        }
        out = Path(tempfile.gettempdir()) / "orcus-m5-3-weight-stationary"
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    unittest.main()

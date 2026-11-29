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
from orcus.quantized_mlp import run_int4_mlp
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


def build_testbench(tile_count, inputs, layers, golden, arbitration_mode=0):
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
 integer write_pipeline_wait_cycles=0;
 reg measure_load=0, measure_compute=0, measure_drain=0;
 integer timeout, i;
 reg [31:0] rv, rv2;
 integer result_cycle[0:15];
 localparam integer TILE_COUNT=@TILE_COUNT@;
 localparam integer ARBITRATION_MODE=@ARBITRATION_MODE@;
 localparam integer REGISTER_BUSY_SNAPSHOT=(TILE_COUNT==16);
 localparam integer REGISTER_TILE_WRITE_FANOUT=(TILE_COUNT==16);
 always @(posedge clk) begin
   cycle_count<=cycle_count+1;
   if(measure_load) load_cycles<=load_cycles+1;
   if(measure_compute) compute_cycles<=compute_cycles+1;
   if(measure_drain) drain_cycles<=drain_cycles+1;
   for(i=0;i<TILE_COUNT;i=i+1)
     if(dut.tile_result_valid[i]) result_cycle[i]<=cycle_count;
   if(REGISTER_TILE_WRITE_FANOUT && dut.write_response_pending) begin
     write_pipeline_wait_cycles<=write_pipeline_wait_cycles+1;
     if(bvalid) $fatal(1,"write response asserted before grouped tile-write stage completed");
     if(awready || wready) $fatal(1,"AW/W accepted while pipelined MEM_COMMIT response was pending");
   end
 end
 orcus_tile_array #(.LANES(8),.TILE_COUNT(TILE_COUNT),.FIFO_DEPTH(64),.ARBITRATION_MODE(ARBITRATION_MODE),.GROUP_SIZE(4),.REGISTER_BUSY_SNAPSHOT(REGISTER_BUSY_SNAPSHOT),.REGISTER_TILE_WRITE_FANOUT(REGISTER_TILE_WRITE_FANOUT)) dut(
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
  if(REGISTER_TILE_WRITE_FANOUT && a==32'h28 && d[0]) begin
    if(dut.write_response_pending || dut.write_commit_pending || (dut.group_write_pending!=0))
      $fatal(1,"MEM_COMMIT response returned with pipeline state still pending");
  end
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

 function integer popcount32(input [31:0] value);
   integer bit_index;
   begin
     popcount32=0;
     for(bit_index=0;bit_index<32;bit_index=bit_index+1)
       if(value[bit_index]) popcount32=popcount32+1;
   end
 endfunction

 task automatic check_registered_mask_properties(input [31:0] mask);
   reg expected_nonzero, expected_onehot;
 begin
   expected_nonzero=(mask!=0);
   expected_onehot=(mask!=0) && ((mask & (mask-1))==0);
   if(dut.tile_mask_nonzero !== expected_nonzero)
     $fatal(1,"registered tile_mask_nonzero mismatch mask=%h got=%b expected=%b",mask,dut.tile_mask_nonzero,expected_nonzero);
   if(dut.tile_mask_onehot !== expected_onehot)
     $fatal(1,"registered tile_mask_onehot mismatch mask=%h got=%b expected=%b",mask,dut.tile_mask_onehot,expected_onehot);
   if(dut.selected_count !== popcount32(mask))
     $fatal(1,"registered selected_count mismatch mask=%h got=%0d expected=%0d",mask,dut.selected_count,popcount32(mask));
 end endtask

 task automatic check_registered_dispatch_bounds(input [31:0] base,input [31:0] k,input expected_base_valid,input expected_k_valid,input expected_range_valid,input [10:0] expected_end);
 begin
   if(dut.base_addr_valid_q !== expected_base_valid)
     $fatal(1,"registered base_addr_valid mismatch base=%h got=%b expected=%b",base,dut.base_addr_valid_q,expected_base_valid);
   if(dut.k_length_valid_q !== expected_k_valid)
     $fatal(1,"registered k_length_valid mismatch k=%h got=%b expected=%b",k,dut.k_length_valid_q,expected_k_valid);
   if(dut.dispatch_end_q !== expected_end)
     $fatal(1,"registered dispatch_end mismatch base=%h k=%h got=%0d expected=%0d",base,k,dut.dispatch_end_q,expected_end);
   if(dut.dispatch_range_valid_q !== expected_range_valid)
     $fatal(1,"registered dispatch_range_valid mismatch base=%h k=%h got=%b expected=%b",base,k,dut.dispatch_range_valid_q,expected_range_valid);
 end endtask

 task automatic configure_dispatch(input [31:0] mask,input [15:0] tag);
 begin
  wr(32'h0c,mask);
  check_registered_mask_properties(mask);
  wr(32'h10,{16'd0,tag});
  wr(32'h14,0); wr(32'h18,1);
 end endtask

 task automatic wait_fifo(input integer expected);
 begin
  timeout=0;
  while(dut.fifo_count<expected && timeout<300) begin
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
  for(i=0;i<TILE_COUNT;i=i+1) result_cycle[i]=0;
  repeat(3) @(posedge clk); @(negedge clk); reset=0;
  if(dut.tile_mask_reg!==0 || dut.selected_count!==0 || dut.fifo_count!==0 || dut.free_slots!==64) $fatal(1,"reset state mismatch");
  if(dut.tile_mask_nonzero!==0 || dut.tile_mask_onehot!==0) $fatal(1,"registered tile-mask properties did not reset");
  check_registered_dispatch_bounds(0,0,1,0,0,0);
  if(dut.effective_busy_q!==0) $fatal(1,"registered busy snapshot did not reset");
  // Exercise registered mask-property transitions independently of dispatch:
  // one-hot, multi-hot, zero, then one-hot again.
  wr(32'h0c,32'h00000001); check_registered_mask_properties(32'h00000001);
  if(TILE_COUNT>1) begin
    wr(32'h0c,32'h00000003); check_registered_mask_properties(32'h00000003);
  end
  wr(32'h0c,32'h00000000); check_registered_mask_properties(32'h00000000);
  wr(32'h0c,32'h00000001); check_registered_mask_properties(32'h00000001);
  if(dut.write_response_pending || dut.write_commit_pending || (dut.group_write_pending!=0))
    $fatal(1,"write-fanout pipeline did not reset cleanly");

  // Registered parent-side dispatch bounds update atomically with either
  // BASE_ADDR or K_LENGTH writes. DEPTH is 512 for the 8-lane tile geometry.
  wr(32'h14,0); wr(32'h18,512);
  check_registered_dispatch_bounds(0,512,1,1,1,512); // K=MAX_DEPTH is legal.
  wr(32'h14,1);
  check_registered_dispatch_bounds(1,512,1,1,0,513); // base+K exceeds depth.
  wr(32'h18,1);
  check_registered_dispatch_bounds(1,1,1,1,1,2); // valid pair restored by K write.
  wr(32'h14,511);
  check_registered_dispatch_bounds(511,1,1,1,1,512); // exact end-exclusive boundary.
  wr(32'h14,512);
  check_registered_dispatch_bounds(512,1,0,1,0,1); // invalid high base bits; dispatch_end retains the original low-field sum.
  wr(32'h14,0); wr(32'h18,0);
  check_registered_dispatch_bounds(0,0,1,0,0,0); // K=0 invalid.
  wr(32'h18,513);
  check_registered_dispatch_bounds(0,513,1,0,0,513); // K above MAX_DEPTH invalid.
  wr(32'h14,32'h00000200);
  wr(32'h18,1);
  check_registered_dispatch_bounds(32'h200,1,0,1,0,1); // high base bits invalid.
  wr(32'h14,0); wr(32'h18,1);
  check_registered_dispatch_bounds(0,1,1,1,1,1);

  // Parent-side narrow bounds checks must reject invalid host requests before
  // any tile controller is started (the controllers use the validated-parent
  // parameter to remove their duplicated per-tile base+K adder).
  wr(32'h0c,1); wr(32'h14,0); wr(32'h18,0); wr(32'h00,1);
  rd(32'h08,rv); if(rv[7:0]!==2) $fatal(1,"array K=0 rejection failed: %h",rv);
  wr(32'h04,4);
  wr(32'h14,511); wr(32'h18,2); wr(32'h00,1);
  rd(32'h08,rv); if(rv[7:0]!==3) $fatal(1,"array base+K overflow rejection failed: %h",rv);
  wr(32'h04,4);

  measure_load=1;
  @WORKLOAD_GROUPS@
  measure_load=0;

  // A one-tile partial-mask command checks sparse dispatch and tag routing.
  load_a(0,32'h00000000);
  load_b(32'h00000001,32'h00000000);
  configure_dispatch(32'h00000001,16'h7e00);
  wr(32'h00,1); wait_fifo(1);
  pop_check(0,16'h7e00,32'h00000000);

  // Load 16 independent A memories and broadcast B to all 16 tiles.
  // Equal K=1 work must create a 16-result completion burst on one edge.
  @STRESS_LOAD@
  configure_dispatch(32'h@FULL_MASK@,16'h7f00);
  measure_load=0; wr(32'h00,1);
  // The opt-in 16-tile control-plane cut must capture the tile_start pulse
  // into the registered busy snapshot before the next host write is accepted.
  if(REGISTER_BUSY_SNAPSHOT && (dut.effective_busy_q !== {TILE_COUNT{1'b1}}))
    $fatal(1,"registered busy snapshot missed dispatch: %h",dut.effective_busy_q);
  // Reject a write to busy tiles while the completion pipeline is active.
  wr(32'h28,1);
  rd(32'h08,rv); if(rv[7:0]!==1) $fatal(1,"busy write was not rejected: %h",rv);
  rd(32'h48,rv); if(rv!==32'h@FULL_MASK@) $fatal(1,"per-tile busy error mask mismatch: %h",rv);
  wait_fifo(TILE_COUNT);
  if(dut.free_slots!==(64-TILE_COUNT)) $fatal(1,"free-slot accounting mismatch after completion: %0d",dut.free_slots);
  for(i=1;i<TILE_COUNT;i=i+1)
    if(result_cycle[i]!==result_cycle[0])
      $fatal(1,"16-way completion alignment mismatch tile0=%0d tile%0d=%0d",result_cycle[0],i,result_cycle[i]);
  rd(32'h30,rv); rv2=rv; repeat(4) @(posedge clk); rd(32'h30,rv);
  if(rv!==rv2) $fatal(1,"FIFO head changed under host backpressure");
  wr(32'h04,4); // Clear the expected busy-write error and per-tile error mask.
  rd(32'h48,rv); if(rv!==0) $fatal(1,"per-tile error mask did not clear: %h",rv);
  @STRESS_DRAIN@
  measure_drain=0;
  rd(32'h2c,rv); if(rv!==0) $fatal(1,"FIFO did not drain");
  if(dut.free_slots!==64) $fatal(1,"free-slot accounting did not recover after drain: %0d",dut.free_slots);

  // Reset while a fresh all-tile command is in flight.
  configure_dispatch(32'h@FULL_MASK@,16'h7f01);
  wr(32'h00,1);
  @(negedge clk); reset=1; repeat(2) @(negedge clk); reset=0;
  repeat(12) @(posedge clk);
  if(dut.tile_busy!==0 || dut.fifo_count!==0 || dut.reserved_slots!==0 || dut.free_slots!==64 || dut.pending_valid!==0 || dut.collector_valid!==0 || dut.effective_busy_q!==0 || dut.write_response_pending || dut.write_commit_pending || (dut.group_write_pending!=0))
    $fatal(1,"mid-flight reset did not flush array state");
  if(dut.tile_mask_nonzero!==0 || dut.tile_mask_onehot!==0 || dut.tile_mask_reg!==0 || dut.selected_count!==0)
    $fatal(1,"mid-flight reset did not clear registered tile-mask properties");
  check_registered_dispatch_bounds(0,0,1,0,0,0);

  if(REGISTER_TILE_WRITE_FANOUT && write_pipeline_wait_cycles==0)
    $fatal(1,"16-tile configuration did not exercise delayed MEM_COMMIT response path");
  $display("PASS M5.3 TILE_COUNT=%0d ARBITRATION_MODE=%0d LOAD_CYCLES=%0d COMPUTE_CYCLES=%0d DRAIN_CYCLES=%0d TOTAL_CYCLES=%0d",
    TILE_COUNT,ARBITRATION_MODE,load_cycles,compute_cycles,drain_cycles,cycle_count);
  $finish;
 end
endmodule
"""
    groups = []
    tag = 0x1000
    for layer_index, layer in enumerate(layers):
        layer_inputs = inputs if layer_index == 0 else golden.layer_results[layer_index - 1].activations
        for first in range(0, len(layer), tile_count):
            active = min(tile_count, len(layer) - first)
            mask = (1 << active) - 1
            lines = []
            for tile in range(active):
                lines.append(f"  load_a({tile},{hex32(pack_int4(layer[first+tile]))});")
            lines.append(f"  load_b(32'h{mask:08x},{hex32(pack_int4(layer_inputs))});")
            lines.append(f"  configure_dispatch(32'h{mask:08x},16'h{tag:04x});")
            lines.append("  measure_load=0; measure_compute=1;")
            lines.append("  wr(32'h00,1);")
            lines.append(f"  wait_fifo({active});")
            lines.append("  measure_compute=0; measure_drain=1;")
            for tile in range(active):
                neuron = first + tile
                expected = golden.layer_results[layer_index].raw_accumulators[neuron]
                lines.append(f"  pop_check({tile},16'h{tag:04x},{hex32(expected)});")
            lines.append("  measure_drain=0; measure_load=1;")
            groups.extend(lines)
            tag += 1

    stress_load = []
    stress_drain = []
    for tile in range(tile_count):
        stress_load.append(f"  load_a({tile},32'h00000000);")
        stress_drain.append(f"  pop_check({tile},16'h7f00,32'h00000000);")
    stress_load.append(f"  load_b(32'h{(1 << tile_count)-1:08x},32'h00000000);")

    prelude = prelude.replace("@TILE_COUNT@", str(tile_count))
    prelude = prelude.replace("@ARBITRATION_MODE@", str(arbitration_mode))
    prelude = prelude.replace("@FULL_MASK@", f"{(1 << tile_count)-1:08x}")
    prelude = prelude.replace("@WORKLOAD_GROUPS@", "\n".join(groups))
    prelude = prelude.replace("@FULL_MASK@", f"{(1 << tile_count)-1:08x}")
    prelude = prelude.replace("@STRESS_LOAD@", "\n".join(stress_load))
    prelude = prelude.replace("@STRESS_DRAIN@", "\n".join(stress_drain))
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
        golden = run_int4_mlp(layers, inputs, quantization)
        design = generate_dadda_pipelined(8)
        reports = []
        configurations = ((1, 0), (2, 0), (4, 0), (16, 0), (16, 1))
        for tile_count, arbitration_mode in configurations:
            with self.subTest(tile_count=tile_count, arbitration_mode=arbitration_mode), tempfile.TemporaryDirectory() as td:
                stdout = run_iverilog(
                    build_testbench(tile_count, inputs, layers, golden, arbitration_mode),
                    RTL, design.source, Path(td),
                )
                self.assertIn(f"PASS M5.3 TILE_COUNT={tile_count} ARBITRATION_MODE={arbitration_mode}", stdout)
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
                    "arbitration_mode": arbitration_mode,
                    "arbitration": "centralized" if arbitration_mode == 0 else "four-tile grouped",
                    "lanes_per_tile": 8,
                    "parallel_int4_mac_lanes": tile_count * 8,
                    "mlp_load_cycles": load,
                    "mlp_active_compute_cycles": compute,
                    "mlp_result_drain_cycles": drain,
                    "testbench_total_cycles": total,
                    "stdout": stdout.strip(),
                })
        baseline_compute = reports[0]["mlp_active_compute_cycles"]
        baseline_total = reports[0]["mlp_load_cycles"] + baseline_compute + reports[0]["mlp_result_drain_cycles"]
        for row in reports:
            row["compute_speedup_vs_1_tile"] = baseline_compute / row["mlp_active_compute_cycles"]
            row["parallel_efficiency"] = row["compute_speedup_vs_1_tile"] / row["tile_count"]
            row["mlp_total_cycles"] = row["mlp_load_cycles"] + row["mlp_active_compute_cycles"] + row["mlp_result_drain_cycles"]
            row["total_speedup_vs_1_tile"] = baseline_total / row["mlp_total_cycles"]
        out = Path("/tmp/orcus-m5-3-tile-scaling")
        out.mkdir(parents=True, exist_ok=True)
        (out / "simulation.json").write_text(json.dumps({
            "schema": "orcus-m5-3-scaling-v1",
            "status": "PASS",
            "workload": "same deterministic signed-INT4 8->8->4 MLP",
            "oracle": "orcus.quantized_mlp.run_int4_mlp",
            "golden_raw_accumulators": [list(x.raw_accumulators) for x in golden.layer_results],
            "golden_quantized_activations": [list(x.activations) for x in golden.layer_results],
            "golden_final_outputs": list(golden.final_activations),
            "cycle_measurement_scope": "MLP workload only; stress/reset checks excluded",
            "cycle_definitions": {"load": "host A/B loads and dispatch configuration", "active_compute": "dispatch acceptance through expected result availability", "result_drain": "host result reads and FIFO pops"},
            "results": reports,
        }, indent=2) + "\n")


if __name__ == "__main__":
    unittest.main()

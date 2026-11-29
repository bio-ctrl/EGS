"""Icarus runtime for executing compiled M6 command IR on the M5.3 2x2 RTL."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from orcus.dadda_pipeline import generate_dadda_pipelined

ROOT = Path(__file__).resolve().parents[1]
RTL = [
    ROOT / "orcus/rtl/orcus_operand_scratchpad.sv",
    ROOT / "orcus/rtl/orcus_kloop_controller.sv",
    ROOT / "orcus/rtl/orcus_inference_tile.sv",
    ROOT / "orcus/rtl/orcus_tile_array_2x2.sv",
]


def _hex32(value: int) -> str:
    return f"32'h{value & 0xffffffff:08x}"


def build_testbench(package: dict) -> str:
    lines = []
    for item in package["schedule"]:
        op = item["op"]
        if op == "LOAD_A":
            lines.append(
                f"  load_a({item['tile']},{item['row']},{_hex32(item['word'])});"
            )
        elif op == "BROADCAST_B":
            lines.append(f"  load_b({item['row']},{_hex32(item['word'])});")
        elif op == "DISPATCH":
            active_count = item["tile_mask"].bit_count()
            lines.append(
                f"  dispatch({item['tile_mask']},{item['command_tag']},{item['k_length']});"
            )
            lines.append(f"  wait_fifo({active_count});")
        elif op == "COLLECT":
            first_tile = item["group"] * 4
            for offset, expected in enumerate(item["expected_raw_accumulators"]):
                tile = offset
                lines.append(
                    f"  pop_check({tile},{item['command_tag']},{_hex32(expected)});"
                )
        elif op == "HOST_REQUANTIZE":
            # Host arithmetic is represented by the compiler's exact golden values;
            # subsequent BROADCAST_B records carry those requantized activations.
            continue
        else:
            raise ValueError(f"unsupported runtime command: {op}")
    command_text = "\n".join(lines)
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
 integer cycles=0, measured_cycles=0, measuring=0;
 integer host_write_transactions=0, weight_load_words=0, activation_load_words=0;
 integer dispatch_count=0, result_count=0, timeout;
 reg [31:0] rv,rv2;
 always @(posedge clk) begin
   cycles<=cycles+1;
   if(measuring) measured_cycles<=measured_cycles+1;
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
  if(bresp!=0) $fatal(1,"BRESP addr=%h",a);
  @(negedge clk); bready=1; @(posedge clk); @(negedge clk); bready=0;
  host_write_transactions=host_write_transactions+1;
 end endtask

 task automatic rd(input [31:0] a,output [31:0] d);
 begin
  @(negedge clk); araddr=a; arvalid=1;
  while(!arready) @(negedge clk);
  @(posedge clk); @(negedge clk); arvalid=0;
  while(!rvalid) @(posedge clk);
  d=rdata; if(rresp!=0) $fatal(1,"RRESP addr=%h",a);
  @(negedge clk); rready=1; @(posedge clk); @(negedge clk); rready=0;
 end endtask

 task automatic load_a(input integer tile,input integer row,input [31:0] word);
 begin
  wr(32'h0c,(1<<tile)); wr(32'h20,0); wr(32'h1c,row);
  wr(32'h24,word); wr(32'h28,1);
  weight_load_words=weight_load_words+1;
 end endtask

 task automatic load_b(input integer row,input [31:0] word);
 begin
  wr(32'h0c,4'hf); wr(32'h20,1); wr(32'h1c,row);
  wr(32'h24,word); wr(32'h28,1);
  activation_load_words=activation_load_words+1;
 end endtask

 task automatic dispatch(input integer mask,input [15:0] tag,input integer k);
 begin
  wr(32'h0c,mask); wr(32'h10,{16'd0,tag});
  wr(32'h14,0); wr(32'h18,k); wr(32'h00,1);
  dispatch_count=dispatch_count+1;
 end endtask

 task automatic wait_fifo(input integer expected);
 begin
  timeout=0; rd(32'h2c,rv);
  while(rv<expected && timeout<500) begin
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
  result_count=result_count+1;
 end endtask

 initial begin
  repeat(3) @(posedge clk); @(negedge clk); reset=0;
  measuring=1;
  @COMMANDS@
  measuring=0;
  rd(32'h2c,rv); if(rv!==0) $fatal(1,"result FIFO not empty at end");
  $display("M6_RUNTIME_METRICS cycles=%0d host_writes=%0d weight_words=%0d activation_words=%0d dispatches=%0d results=%0d",
    measured_cycles,host_write_transactions,weight_load_words,activation_load_words,dispatch_count,result_count);
  $display("PASS M6 RTL runtime exact raw-accumulator/tag comparison");
  $finish;
 end
endmodule
"""
    return template.replace("@COMMANDS@", command_text)


def run_compiled_package(package: dict, output_dir: str | Path | None = None) -> dict:
    if not shutil.which("iverilog") or not shutil.which("vvp"):
        raise RuntimeError("Icarus Verilog (iverilog and vvp) is required for the ORCUS RTL runtime")
    if output_dir is None:
        temp_context = tempfile.TemporaryDirectory(prefix="orcus-m6-runtime-")
        workdir = Path(temp_context.name)
    else:
        temp_context = None
        workdir = Path(output_dir)
        workdir.mkdir(parents=True, exist_ok=True)
    try:
        tb_path = workdir / "tb.sv"
        core_path = workdir / "dadda_8.sv"
        exe_path = workdir / "sim"
        tb_path.write_text(build_testbench(package), encoding="utf-8")
        core_path.write_text(generate_dadda_pipelined(8).source, encoding="utf-8")
        compile_result = subprocess.run(
            ["iverilog", "-g2012", "-s", "tb", "-o", str(exe_path),
             *map(str, RTL), str(core_path), str(tb_path)],
            cwd=ROOT, text=True, capture_output=True, check=False, timeout=120,
        )
        if compile_result.returncode:
            raise RuntimeError("Icarus compile failed:\n" + compile_result.stdout + compile_result.stderr)
        result = subprocess.run(
            ["vvp", str(exe_path)], cwd=ROOT, text=True, capture_output=True,
            check=False, timeout=180,
        )
        if result.returncode:
            raise RuntimeError("Icarus runtime failed:\n" + result.stdout + result.stderr)
        match = re.search(r"M6_RUNTIME_METRICS (.+)", result.stdout)
        if not match or "PASS M6 RTL runtime" not in result.stdout:
            raise RuntimeError("runtime did not emit its PASS marker and metrics:\n" + result.stdout)
        metrics = {key: int(value) for key, value in re.findall(r"(\w+)=(\d+)", match.group(1))}
        expected_dispatches = sum(1 for item in package["schedule"] if item["op"] == "DISPATCH")
        expected_results = sum(
            len(item["expected_raw_accumulators"])
            for item in package["schedule"] if item["op"] == "COLLECT"
        )
        if metrics["dispatches"] != expected_dispatches or metrics["results"] != expected_results:
            raise RuntimeError(f"runtime command/result count mismatch: {metrics}")
        report = {
            "schema": "orcus-m6-rtl-runtime-v1",
            "status": "PASS",
            "source_commit": package.get("source_commit", ""),
            "compiler_schema": package["schema"],
            "model": package["model"]["name"],
            "metrics": metrics,
            "expected_dispatches": expected_dispatches,
            "expected_results": expected_results,
            "simulation_stdout": result.stdout.strip(),
        }
        if output_dir is not None:
            (workdir / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        return report
    finally:
        if temp_context is not None:
            temp_context.cleanup()

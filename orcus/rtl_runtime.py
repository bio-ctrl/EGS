"""Layer-staged Icarus runtime for compiled M6 schedules.

Each layer is simulated independently. Raw outputs are captured from RTL,
compared with the Python oracle, requantized in Python, and then fed as the
next layer's actual activation inputs. This avoids feeding golden hidden
activations into later RTL layers without validating the RTL-to-host boundary.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from orcus.dadda_pipeline import generate_dadda_pipelined
from orcus.model_compiler import pack_int4, requantize_int4

ROOT = Path(__file__).resolve().parents[1]
RTL = [
    ROOT / "orcus/rtl/orcus_operand_scratchpad.sv",
    ROOT / "orcus/rtl/orcus_kloop_controller.sv",
    ROOT / "orcus/rtl/orcus_inference_tile.sv",
    ROOT / "orcus/rtl/orcus_tile_array_2x2.sv",
]


def _hex32(value: int) -> str:
    return f"32'h{value & 0xffffffff:08x}"


def _activation_word(values: tuple[int, ...] | list[int], row: int) -> int:
    start = row * 8
    return pack_int4(values[start:start + 8])


def build_layer_testbench(package: dict, layer_index: int, activation_samples: list[tuple[int, ...]]) -> str:
    lines = []
    for item in package["schedule"]:
        if item["layer"] != layer_index:
            continue
        op = item["op"]
        if op == "LOAD_A":
            lines.append(
                f"  load_a({item['tile']},{item['row']},{_hex32(item['word'])});"
            )
        elif op == "BROADCAST_B":
            sample = item["sample"]
            word = _activation_word(activation_samples[sample], item["row"])
            lines.append(f"  load_b({item['row']},{_hex32(word)});")
        elif op == "DISPATCH":
            active_count = item["tile_mask"].bit_count()
            lines.append(
                f"  dispatch({item['tile_mask']},{item['command_tag']},{item['k_length']});"
            )
            lines.append(f"  wait_fifo({active_count});")
        elif op == "COLLECT":
            first_output = item["group"] * 4
            for offset, _expected in enumerate(item["expected_raw_accumulators"]):
                output_index = first_output + offset
                tile = offset
                lines.append(
                    f"  pop_capture({tile},{item['command_tag']},{layer_index},"
                    f"{item['sample']},{output_index});"
                )
        elif op == "HOST_REQUANTIZE":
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

 task automatic pop_capture(input integer tile,input [15:0] tag,
                            input integer layer,input integer sample,input integer output_index);
 begin
  rd(32'h30,rv); rd(32'h34,rv2);
  if(rv2!==((tile<<16)|tag)) $fatal(1,"META tile=%0d got=%h expected=%h",tile,rv2,((tile<<16)|tag));
  $display("M6_RAW layer=%0d sample=%0d output=%0d value=%0d",
    layer,sample,output_index,$signed(rv));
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
  $display("PASS M6 RTL layer runtime");
  $finish;
 end
endmodule
"""
    return template.replace("@COMMANDS@", command_text)


def _run_layer_simulation(testbench: str, workdir: Path, layer_index: int) -> str:
    tb_path = workdir / f"layer_{layer_index}.sv"
    core_path = workdir / "dadda_8.sv"
    exe_path = workdir / f"layer_{layer_index}.sim"
    tb_path.write_text(testbench, encoding="utf-8")
    if not core_path.exists():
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
    if "PASS M6 RTL layer runtime" not in result.stdout:
        raise RuntimeError("layer simulation did not emit PASS marker:\n" + result.stdout)
    return result.stdout


def run_compiled_package(package: dict, output_dir: str | Path | None = None) -> dict:
    """Execute each layer on RTL, then feed actual RTL outputs through Python requantization."""
    if not shutil.which("iverilog") or not shutil.which("vvp"):
        raise RuntimeError("Icarus Verilog (iverilog and vvp) is required for the ORCUS RTL runtime")
    temp_context = None
    if output_dir is None:
        temp_context = tempfile.TemporaryDirectory(prefix="orcus-m6-runtime-")
        workdir = Path(temp_context.name)
    else:
        workdir = Path(output_dir)
        workdir.mkdir(parents=True, exist_ok=True)
    try:
        activation_samples = [tuple(row) for row in package["input_samples"]]
        combined = {
            "cycles": 0, "host_writes": 0, "weight_words": 0,
            "activation_words": 0, "dispatches": 0, "results": 0,
        }
        layer_reports = []
        all_stdout = []
        for layer_index, layer in enumerate(package["model"]["layers"]):
            testbench = build_layer_testbench(package, layer_index, activation_samples)
            stdout = _run_layer_simulation(testbench, workdir, layer_index)
            all_stdout.append(stdout.strip())
            metrics_match = re.search(r"M6_RUNTIME_METRICS (.+)", stdout)
            if not metrics_match:
                raise RuntimeError(f"layer {layer_index} did not emit runtime metrics")
            layer_metrics = {
                key: int(value) for key, value in re.findall(r"(\w+)=(\d+)", metrics_match.group(1))
            }
            raw_results = {}
            for match in re.finditer(
                r"M6_RAW layer=(\d+) sample=(\d+) output=(\d+) value=(-?\d+)", stdout
            ):
                parsed_layer, sample, output_index, value = map(int, match.groups())
                if parsed_layer != layer_index:
                    raise RuntimeError("RTL emitted a raw result for the wrong layer")
                key = (sample, output_index)
                if key in raw_results:
                    raise RuntimeError(f"duplicate RTL raw result for sample/output {key}")
                raw_results[key] = value

            expected_outputs = len(layer["weights"])
            expected_raw_count = len(activation_samples) * expected_outputs
            if len(raw_results) != expected_raw_count:
                raise RuntimeError(
                    f"layer {layer_index}: expected {expected_raw_count} raw results, got {len(raw_results)}"
                )
            next_activations = []
            for sample_index in range(len(activation_samples)):
                actual_raw = [raw_results[(sample_index, output)] for output in range(expected_outputs)]
                expected_raw = package["golden"][sample_index]["layers"][layer_index]["raw_accumulators"]
                if actual_raw != expected_raw:
                    raise RuntimeError(
                        f"layer {layer_index} sample {sample_index} raw mismatch: "
                        f"RTL={actual_raw} Python={expected_raw}"
                    )
                next_activations.append(tuple(
                    requantize_int4(value, layer["multiplier"], layer["shift"], layer["relu"])
                    for value in actual_raw
                ))
            expected_activations = [
                tuple(sample["layers"][layer_index]["activations"])
                for sample in package["golden"]
            ]
            if next_activations != expected_activations:
                raise RuntimeError(f"layer {layer_index}: host requantization differs from Python golden")
            for key in combined:
                combined[key] += layer_metrics[key]
            layer_reports.append({
                "layer_index": layer_index,
                "layer_name": layer["name"],
                "metrics": layer_metrics,
                "raw_results": [
                    [raw_results[(sample, output)] for output in range(expected_outputs)]
                    for sample in range(len(activation_samples))
                ],
                "requantized_activations": [list(row) for row in next_activations],
                "golden_match": True,
            })
            activation_samples = next_activations

        expected_dispatches = sum(1 for item in package["schedule"] if item["op"] == "DISPATCH")
        expected_results = sum(
            len(item["expected_raw_accumulators"])
            for item in package["schedule"] if item["op"] == "COLLECT"
        )
        if combined["dispatches"] != expected_dispatches or combined["results"] != expected_results:
            raise RuntimeError(f"runtime command/result count mismatch: {combined}")
        report = {
            "schema": "orcus-m6-rtl-runtime-v2",
            "status": "PASS",
            "source_commit": package.get("source_commit", ""),
            "compiler_schema": package["schema"],
            "model": package["model"]["name"],
            "metrics": combined,
            "expected_dispatches": expected_dispatches,
            "expected_results": expected_results,
            "layers": layer_reports,
            "simulation_stdout": "\n".join(all_stdout),
        }
        if output_dir is not None:
            (workdir / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        return report
    finally:
        if temp_context is not None:
            temp_context.cleanup()


def _build_attention_stage_testbench(operations: list[dict]) -> str:
    """Build one isolated Icarus phase using the existing four-tile AXI-style RTL."""
    commands = []
    stage_ids = {"projection_q": 1, "projection_k": 2, "projection_v": 3, "score": 4, "context": 5}
    for item in operations:
        op = item["op"]
        if op == "LOAD_A":
            commands.append(f"  load_a({item['tile']},{item['row']},32'h{item['word']:08x});")
        elif op == "BROADCAST_B":
            commands.append(f"  load_b({item['row']},32'h{item['word']:08x});")
        elif op == "DISPATCH":
            commands.append(f"  dispatch({item['tile_mask']},{item['command_tag']},{item['k_length']});")
            commands.append(f"  wait_fifo({item['tile_mask'].bit_count()});")
        elif op == "COLLECT":
            stage_id = stage_ids[item["stage"]]
            for tile in item["expected_tiles"]:
                commands.append(
                    f"  pop_capture({stage_id},{item['query']},{item['token']},{tile},{item['command_tag']});"
                )
        else:
            raise ValueError(f"unsupported M7 runtime operation {op!r}")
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
 integer measured_cycles=0, measuring=0, host_write_transactions=0;
 integer a_weight_words=0, b_activation_words=0, dispatches=0, results=0, timeout;
 reg [31:0] rv,rv2;
 always @(posedge clk) if(measuring) measured_cycles<=measured_cycles+1;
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
  wr(32'h24,word); wr(32'h28,1); a_weight_words=a_weight_words+1;
 end endtask

 task automatic load_b(input integer row,input [31:0] word);
 begin
  wr(32'h0c,4'hf); wr(32'h20,1); wr(32'h1c,row);
  wr(32'h24,word); wr(32'h28,1); b_activation_words=b_activation_words+1;
 end endtask

 task automatic dispatch(input integer mask,input [15:0] tag,input integer k);
 begin
  wr(32'h0c,mask); wr(32'h10,{16'd0,tag});
  wr(32'h14,0); wr(32'h18,k); wr(32'h00,1); dispatches=dispatches+1;
 end endtask

 task automatic wait_fifo(input integer expected);
 begin
  timeout=0; rd(32'h2c,rv);
  while(rv<expected && timeout<500) begin timeout=timeout+1; rd(32'h2c,rv); end
  if(rv<expected) $fatal(1,"FIFO timeout expected=%0d got=%0d",expected,rv);
 end endtask

 task automatic pop_capture(input integer stage,input integer query,input integer token,
                            input integer tile,input [15:0] tag);
 begin
  rd(32'h30,rv); rd(32'h34,rv2);
  if(rv2!==((tile<<16)|tag)) $fatal(1,"M7 result metadata mismatch");
  $display("M7_RAW stage=%0d query=%0d token=%0d tile=%0d value=%0d",
           stage,query,token,tile,$signed(rv));
  wr(32'h38,1); results=results+1;
 end endtask

 initial begin
  repeat(3) @(posedge clk); @(negedge clk); reset=0; measuring=1;
  @COMMANDS@
  measuring=0;
  rd(32'h2c,rv); if(rv!==0) $fatal(1,"M7 result FIFO not empty");
  $display("M7_METRICS cycles=%0d host_writes=%0d a_weight_words=%0d b_activation_words=%0d dispatches=%0d results=%0d",
    measured_cycles,host_write_transactions,a_weight_words,b_activation_words,dispatches,results);
  $display("PASS M7 attention RTL stage");
  $finish;
 end
endmodule
"""
    return template.replace("@COMMANDS@", "\n".join(commands))


def _run_attention_stage(operations: list[dict], workdir: Path, stage_name: str) -> tuple[str, dict, dict]:
    tb_path = workdir / f"m7_{stage_name}.sv"
    core_path = workdir / "m7_dadda_8.sv"
    exe_path = workdir / f"m7_{stage_name}.sim"
    tb_path.write_text(_build_attention_stage_testbench(operations), encoding="utf-8")
    if not core_path.exists():
        core_path.write_text(generate_dadda_pipelined(8).source, encoding="utf-8")
    compile_result = subprocess.run(
        ["iverilog", "-g2012", "-s", "tb", "-o", str(exe_path),
         *map(str, RTL), str(core_path), str(tb_path)],
        cwd=ROOT, text=True, capture_output=True, check=False, timeout=120,
    )
    if compile_result.returncode:
        raise RuntimeError("M7 Icarus compile failed:\n" + compile_result.stdout + compile_result.stderr)
    result = subprocess.run(
        ["vvp", str(exe_path)], cwd=ROOT, text=True, capture_output=True,
        check=False, timeout=180,
    )
    if result.returncode or "PASS M7 attention RTL stage" not in result.stdout:
        raise RuntimeError("M7 Icarus runtime failed:\n" + result.stdout + result.stderr)
    match = re.search(r"M7_METRICS (.+)", result.stdout)
    if not match:
        raise RuntimeError("M7 runtime metrics are missing")
    metrics = {key: int(value) for key, value in re.findall(r"(\w+)=(\d+)", match.group(1))}
    stage_ids = {"projection_q": 1, "projection_k": 2, "projection_v": 3, "score": 4, "context": 5}
    raw = {}
    for found in re.finditer(r"M7_RAW stage=(\d+) query=(\d+) token=(\d+) tile=(\d+) value=(-?\d+)", result.stdout):
        stage, query, token, tile, value = map(int, found.groups())
        raw[(stage, query, token, tile)] = value
    return result.stdout, metrics, raw


def run_attention_package(package: dict, output_dir: str | Path | None = None) -> dict:
    """Run Q/K/V, score, and context phases on the 2x2 RTL with closed-loop host stages."""
    if not shutil.which("iverilog") or not shutil.which("vvp"):
        raise RuntimeError("Icarus Verilog (iverilog and vvp) is required for M7 attention runtime")
    from orcus.attention_kernel import (
        AttentionBlock, integer_softmax_int4, requantize_projection,
        round_divide_away, round_shift_away, run_attention_golden,
    )
    from orcus.model_compiler import INT4_MAX, INT4_MIN, pack_int4

    model = package["attention"]
    block = AttentionBlock(
        name=model["name"], q_weights=tuple(tuple(x) for x in model["q_weights"]),
        k_weights=tuple(tuple(x) for x in model["k_weights"]),
        v_weights=tuple(tuple(x) for x in model["v_weights"]),
        projection_shift=model["projection_shift"], score_shift=model["score_shift"],
        causal=model["causal"],
    )
    tokens = tuple(tuple(row) for row in package["input_tokens"])
    golden = run_attention_golden(block, tokens)
    if golden != package.get("golden"):
        raise ValueError("M7 package golden oracle does not match its canonical attention configuration")
    sequence, width = len(tokens), len(tokens[0])

    temp_context = None
    if output_dir is None:
        temp_context = tempfile.TemporaryDirectory(prefix="orcus-m7-attention-")
        workdir = Path(temp_context.name)
    else:
        workdir = Path(output_dir)
        workdir.mkdir(parents=True, exist_ok=True)
    try:
        combined = {"cycles": 0, "host_writes": 0, "a_weight_words": 0,
                    "b_activation_words": 0, "dispatches": 0, "results": 0}
        stdout_all = []
        raw_stage = {}

        def run_stage(name: str, ops: list[dict]) -> dict:
            stdout, metrics, raw = _run_attention_stage(ops, workdir, name)
            stdout_all.append(stdout.strip())
            for key in combined:
                combined[key] += metrics[{
                    "cycles": "cycles", "host_writes": "host_writes",
                    "a_weight_words": "a_weight_words", "b_activation_words": "b_activation_words",
                    "dispatches": "dispatches", "results": "results"
                }[key]]
            raw_stage[name] = raw
            return raw

        tag = 1
        projected = {}
        matrices = {"q": block.q_weights, "k": block.k_weights, "v": block.v_weights}
        for name, matrix in matrices.items():
            stage = f"projection_{name}"
            ops = []
            for feature, row in enumerate(matrix):
                ops.append({"op": "LOAD_A", "tile": feature, "row": 0, "word": pack_int4(row)})
            for token_index, token in enumerate(tokens):
                ops.append({"op": "BROADCAST_B", "row": 0, "word": pack_int4(token)})
                ops.append({"op": "DISPATCH", "tile_mask": (1 << width) - 1, "command_tag": tag, "k_length": 1})
                ops.append({"op": "COLLECT", "stage": stage, "query": token_index, "token": token_index,
                            "command_tag": tag, "expected_tiles": list(range(width))})
                tag += 1
            raw = run_stage(stage, ops)
            actual_raw = [[raw[( {"projection_q":1,"projection_k":2,"projection_v":3}[stage],
                                  token_index, token_index, feature)] for feature in range(width)]
                          for token_index in range(sequence)]
            if actual_raw != golden["projected_raw"][name]:
                raise RuntimeError(f"M7 {name.upper()} projection RTL mismatch: {actual_raw}")
            projected[name] = [[requantize_projection(value, block.projection_shift) for value in row]
                               for row in actual_raw]
            if projected[name] != golden[name]:
                raise RuntimeError(f"M7 {name.upper()} projection requantization mismatch")

        score_ops = []
        allowed_by_query = []
        for query in range(sequence):
            score_ops.append({"op": "LOAD_A", "tile": 0, "row": 0, "word": pack_int4(projected["q"][query])})
            allowed = [not block.causal or key <= query for key in range(sequence)]
            allowed_by_query.append(allowed)
            for key in range(sequence):
                if not allowed[key]:
                    continue
                score_ops.append({"op": "BROADCAST_B", "row": 0, "word": pack_int4(projected["k"][key])})
                score_ops.append({"op": "DISPATCH", "tile_mask": 1, "command_tag": tag, "k_length": 1})
                score_ops.append({"op": "COLLECT", "stage": "score", "query": query, "token": key,
                                  "command_tag": tag, "expected_tiles": [0]})
                tag += 1
        score_raw_map = run_stage("score", score_ops)
        score_raw, scores, probabilities = [], [], []
        for query in range(sequence):
            raw_row = [0] * sequence
            score_row = [0] * sequence
            for key, allowed in enumerate(allowed_by_query[query]):
                if allowed:
                    raw_value = score_raw_map[(4, query, key, 0)]
                    raw_row[key] = raw_value
                    score_row[key] = round_shift_away(raw_value, block.score_shift)
            if raw_row != golden["score_raw"][query]:
                raise RuntimeError(f"M7 QK score RTL mismatch for query {query}")
            probs = integer_softmax_int4(score_row, allowed_by_query[query])
            if probs != tuple(golden["probabilities_int4"][query]):
                raise RuntimeError(f"M7 integer softmax mismatch for query {query}")
            score_raw.append(raw_row)
            scores.append(score_row)
            probabilities.append(list(probs))

        context_ops = []
        for feature in range(width):
            values = [projected["v"][token][feature] for token in range(sequence)]
            context_ops.append({"op": "LOAD_A", "tile": feature, "row": 0, "word": pack_int4(values)})
        for query in range(sequence):
            context_ops.append({"op": "BROADCAST_B", "row": 0, "word": pack_int4(probabilities[query])})
            context_ops.append({"op": "DISPATCH", "tile_mask": (1 << width) - 1,
                                "command_tag": tag, "k_length": 1})
            context_ops.append({"op": "COLLECT", "stage": "context", "query": query, "token": query,
                                "command_tag": tag, "expected_tiles": list(range(width))})
            tag += 1
        context_raw_map = run_stage("context", context_ops)
        context_raw, context = [], []
        for query in range(sequence):
            raw_row = [context_raw_map[(5, query, query, feature)] for feature in range(width)]
            output_row = [max(INT4_MIN, min(INT4_MAX, round_divide_away(value, 7))) for value in raw_row]
            if raw_row != golden["context_raw"][query] or output_row != golden["context_int4"][query]:
                raise RuntimeError(f"M7 Attn×V context mismatch for query {query}")
            context_raw.append(raw_row)
            context.append(output_row)

        plan = package["memory_plan"]
        naive_a = plan["naive_a_weight_words"]
        actual_a = combined["a_weight_words"]
        naive_host_writes = combined["host_writes"] + (naive_a - actual_a) * 5
        report = {
            "schema": "orcus-m7-attention-runtime-v1", "status": "PASS",
            "source_commit": package.get("source_commit", ""),
            "attention": model, "simulated_cycles": combined["cycles"],
            "host_write_transactions": combined["host_writes"],
            "stationary_a_weight_words": actual_a, "naive_a_weight_words": naive_a,
            "naive_host_write_transactions": naive_host_writes,
            "host_write_transactions_saved": naive_host_writes - combined["host_writes"],
            "metrics": combined,
            "projected_q": projected["q"], "projected_k": projected["k"], "projected_v": projected["v"],
            "score_raw": score_raw, "scores": scores, "probabilities_int4": probabilities,
            "context_raw": context_raw, "context_int4": context,
            "golden_match": True, "stage_stdout": "\n".join(stdout_all),
            "weight_stationary_reuse": {
                "projection_weights_loaded_once_per_projection_across_tokens": True,
                "query_vector_reused_across_allowed_keys": True,
                "value_rows_reused_across_queries": True,
                "a_weight_words_saved": naive_a - actual_a,
            },
        }
        if output_dir is not None:
            (workdir / "runtime_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        return report
    finally:
        if temp_context is not None:
            temp_context.cleanup()

def run_transformer_package(package: dict, output_dir: str | Path | None = None) -> dict:
    """Execute tiled M8 QKV, per-head scores/context and FFN on the existing RTL."""
    import math
    import tempfile
    from orcus.transformer_block import (
        TransformerBlock, compile_transformer_block, rms_norm_int4,
        saturate_int4, _scaled_score,
    )
    from orcus.model_compiler import DenseLayer, Network, compile_network
    from orcus.attention_kernel import integer_softmax_int4, round_divide_away, round_shift_away

    if package.get("schema") != "orcus-m8-transformer-block-v1":
        raise ValueError("unsupported M8 package schema")
    c = package["config"]
    block = TransformerBlock(
        name=c["name"], num_heads=c["num_heads"],
        q_weights=tuple(tuple(x) for x in c["q_weights"]),
        k_weights=tuple(tuple(x) for x in c["k_weights"]),
        v_weights=tuple(tuple(x) for x in c["v_weights"]),
        ffn1_weights=tuple(tuple(x) for x in c["ffn1_weights"]),
        ffn2_weights=tuple(tuple(x) for x in c["ffn2_weights"]),
        projection_shift=c["projection_shift"], score_shift=c["score_shift"],
        ffn1_shift=c["ffn1_shift"], ffn2_shift=c["ffn2_shift"],
        gamma_attn=tuple(c["gamma_attn"]), gamma_ffn=tuple(c["gamma_ffn"]), causal=c["causal"])
    tokens = tuple(tuple(x) for x in package["input_tokens"])
    canonical = compile_transformer_block(block, tokens, package.get("source_commit", ""))
    if canonical["golden"] != package.get("golden") or canonical["memory_plan"] != package.get("memory_plan"):
        raise ValueError("M8 package differs from canonical golden or memory plan")
    seq, width = len(tokens), len(tokens[0])
    hd = width // block.num_heads
    temp = None
    if output_dir is None:
        temp = tempfile.TemporaryDirectory(prefix="orcus-m8-runtime-")
        root = Path(temp.name)
    else:
        root = Path(output_dir)
        root.mkdir(parents=True, exist_ok=True)
    reports = {}
    totals = {"cycles": 0, "host_writes": 0, "weight_words": 0,
              "activation_words": 0, "dispatches": 0, "results": 0}

    def execute(name, sub):
        rep = run_compiled_package(sub, output_dir=root / name)
        if rep["status"] != "PASS":
            raise RuntimeError(f"M8 subpackage {name} did not pass")
        for key in totals:
            totals[key] += rep["metrics"][key]
        reports[name] = rep
        return rep

    try:
        actual = {}
        for stage in ("q", "k", "v"):
            rep = execute("projection_" + stage, package["subpackages"]["projection_" + stage])
            actual[stage] = rep["layers"][0]["requantized_activations"]
        qrows, krows, vrows = actual["q"], actual["k"], actual["v"]
        # Append each K/V token once; later score/context packages consume this cache.
        cache_k, cache_v, trace = [], [], []
        for t in range(seq):
            cache_k.append(tuple(krows[t]))
            cache_v.append(tuple(vrows[t]))
            trace.append({"token": t, "cache_length": t + 1,
                          "appended_k_features": width, "appended_v_features": width,
                          "read_k_features": (t + 1) * width, "read_v_features": (t + 1) * width})
        scores = [[[0] * seq for _ in range(seq)] for _ in range(block.num_heads)]
        probabilities = [[[0] * seq for _ in range(seq)] for _ in range(block.num_heads)]
        contexts = [[0] * width for _ in range(seq)]
        for head in range(block.num_heads):
            lo, hi = head * hd, (head + 1) * hd
            score_net = Network(f"{block.name}-score-h{head}", (
                DenseLayer("score", tuple(tuple(r[lo:hi]) for r in cache_k), 1, 0, False),))
            score_pkg = compile_network(score_net, [tuple(r[lo:hi]) for r in qrows],
                                        source_commit=package.get("source_commit", ""))
            score_rep = execute(f"score_head_{head}", score_pkg)
            raw_scores = score_rep["layers"][0]["raw_results"]
            for query in range(seq):
                allowed = [not block.causal or key <= query for key in range(seq)]
                scaled = [0] * seq
                for key in range(seq):
                    if allowed[key]:
                        scaled[key] = round_shift_away(_scaled_score(raw_scores[query][key], hd),
                                                       block.score_shift)
                probabilities[head][query] = list(integer_softmax_int4(scaled, allowed))
                scores[head][query] = scaled
            vhead = [tuple(r[lo:hi]) for r in cache_v]
            context_weights = tuple(tuple(vhead[t][f] for t in range(seq)) for f in range(hd))
            context_net = Network(f"{block.name}-context-h{head}", (
                DenseLayer("context", context_weights, 1, 0, False),))
            context_pkg = compile_network(context_net, probabilities[head],
                                          source_commit=package.get("source_commit", ""))
            context_rep = execute(f"context_head_{head}", context_pkg)
            raw_context = context_rep["layers"][0]["raw_results"]
            for query in range(seq):
                for f in range(hd):
                    contexts[query][lo + f] = saturate_int4(round_divide_away(raw_context[query][f], 7))

        residual1 = [[saturate_int4(x + y) for x, y in zip(t, ctx)] for t, ctx in zip(tokens, contexts)]
        norm1 = [tuple(rms_norm_int4(row, block.gamma_attn)) for row in residual1]
        ffn_net = Network(block.name + "-FFN", (
            DenseLayer("ffn_expand_relu", block.ffn1_weights, 1, block.ffn1_shift, True),
            DenseLayer("ffn_contract", block.ffn2_weights, 1, block.ffn2_shift, False)))
        ffn_pkg = compile_network(ffn_net, norm1, source_commit=package.get("source_commit", ""))
        ffn_rep = execute("ffn", ffn_pkg)
        ffn_hidden = ffn_rep["layers"][0]["requantized_activations"]
        ffn_output = ffn_rep["layers"][-1]["requantized_activations"]
        residual2 = [[saturate_int4(x + y) for x, y in zip(a, b)] for a, b in zip(norm1, ffn_output)]
        output = [list(rms_norm_int4(row, block.gamma_ffn)) for row in residual2]
        g = package["golden"]
        checks = {
            "q_projection": actual["q"] == g["q"], "k_projection": actual["k"] == g["k"],
            "v_projection": actual["v"] == g["v"], "scores": scores == g["scores"],
            "probabilities": probabilities == g["probabilities"], "context": contexts == g["context"], "full_prefix_recompute": g["full_prefix_recompute_match"],
            "residual1": residual1 == g["residual1"], "norm1": [list(x) for x in norm1] == g["norm1"],
            "ffn_hidden": ffn_hidden == g["ffn_hidden"], "ffn_output": ffn_output == g["ffn_output"],
            "residual2": residual2 == g["residual2"], "output": output == g["output"],
        }
        if not all(checks.values()):
            raise RuntimeError("M8 closed-loop RTL/golden mismatch: " + repr(checks))
        triangular = seq * (seq + 1) // 2
        groups, kwords = math.ceil(width / 4), math.ceil(width / 8)
        a_words = width * kwords
        writes_for_prefix = lambda n: a_words * 5 + n * kwords * 5 + n * groups * 5 + n * width
        cached_kv_writes = 2 * writes_for_prefix(seq)
        baseline_kv_writes = 2 * sum(writes_for_prefix(n) for n in range(1, seq + 1))
        report = {
            "schema": "orcus-m8-transformer-runtime-v1", "status": "PASS",
            "source_commit": package.get("source_commit", ""), "shape": g["shape"],
            "checks": checks, "simulated_cycles": totals["cycles"],
            "host_write_transactions": totals["host_writes"], "metrics": totals,
            "q": actual["q"], "k": actual["k"], "v": actual["v"],
            "scores": scores, "probabilities": probabilities, "context": contexts,
            "residual1": residual1, "norm1": [list(x) for x in norm1],
            "ffn_hidden": ffn_hidden, "ffn_output": ffn_output,
            "residual2": residual2, "output": output,
            "kv_cache": {
                "placement": "host-managed reference cache; not on-chip SRAM",
                "append_elements": 2 * seq * width,
                "read_elements": sum(2 * width * (i + 1 if block.causal else seq) for i in range(seq)),
                "tokens_projected_once": seq, "baseline_full_prefix_tokens_projected": triangular,
                "kv_projection_host_writes_cached": cached_kv_writes,
                "kv_projection_host_writes_full_prefix_baseline": baseline_kv_writes,
                "host_write_transactions_saved": baseline_kv_writes - cached_kv_writes,
                "cache_trace": trace,
            },
            "subpackages": {n: {"metrics": r["metrics"], "layers": len(r["layers"])} for n, r in reports.items()},
            "golden_match": True,
        }
        if output_dir is not None:
            (root / "runtime_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        return report
    finally:
        if temp is not None:
            temp.cleanup()


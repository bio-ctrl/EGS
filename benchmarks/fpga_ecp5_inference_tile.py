"""M4.5 complete ORCUS inference-tile ECP5 synthesis and place-and-route audit."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Running this file directly sets sys.path[0] to benchmarks/, not the repo root.
# Add ROOT explicitly so the generator package is importable in CI.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
LANES = (4, 8, 16, 32)
GEOMETRY = {
    4: {"depth": 1024, "word_width": 16, "dp16kd": 2},
    8: {"depth": 512, "word_width": 32, "dp16kd": 2},
    16: {"depth": 256, "word_width": 64, "dp16kd": 4},
    32: {"depth": 128, "word_width": 128, "dp16kd": 8},
}
# Immutable M3 / Run #267 Dadda-only baseline. Do not rewrite from current-run data.
RUN267 = {
    4: {"fmax_mhz": 335.9086, "lut4": 186, "trellis_ff": 259,
        "logic_delay_ns": 1.134, "routing_delay_ns": 1.318, "clk_to_q_ns": 0.525,
        "dp16kd": 2, "mult18x18d": 0},
    8: {"fmax_mhz": 313.2832, "lut4": 393, "trellis_ff": 568,
        "logic_delay_ns": 1.174, "routing_delay_ns": 1.493, "clk_to_q_ns": 0.525,
        "dp16kd": 2, "mult18x18d": 0},
    16: {"fmax_mhz": 313.6763, "lut4": 799, "trellis_ff": 1193,
         "logic_delay_ns": 1.174, "routing_delay_ns": 1.489, "clk_to_q_ns": 0.525,
         "dp16kd": 4, "mult18x18d": 0},
    32: {"fmax_mhz": 324.1491, "lut4": 1655, "trellis_ff": 2012,
         "logic_delay_ns": 1.245, "routing_delay_ns": 1.315, "clk_to_q_ns": 0.525,
         "dp16kd": 8, "mult18x18d": 0},
}
DEVICE = "LFE5U-85F-6BG381C"
PACKAGE = "CABGA381"
SPEED_GRADE = 6
TARGET_MHZ = 100.0


def run(command: list[str], log: Path, timeout: int) -> float:
    start = time.perf_counter()
    try:
        proc = subprocess.run(command, cwd=ROOT, text=True, capture_output=True,
                              timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        log.write_text(out + "\n" + err)
        raise TimeoutError(f"timed out after {timeout}s: {' '.join(command)}") from exc
    elapsed = time.perf_counter() - start
    log.write_text(proc.stdout + "\n" + proc.stderr)
    if proc.returncode:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(command)}\n"
                           + (proc.stdout + proc.stderr)[-8000:])
    return elapsed


def version(binary: str) -> str:
    proc = subprocess.run([binary, "--version"], text=True, capture_output=True, check=False)
    value = (proc.stdout + proc.stderr).strip()
    if not value:
        raise RuntimeError(f"cannot determine version for {binary}")
    return value.splitlines()[0]


def build_low_io_wrapper(lanes: int) -> str:
    if lanes not in LANES:
        raise ValueError(f"unsupported lane geometry: {lanes}")
    width = lanes * 4
    depth = GEOMETRY[lanes]["depth"]
    aw = (depth - 1).bit_length()
    kw = depth.bit_length()
    top = f"orcus_inference_tile_ecp5_top_{lanes}"
    return f"""// Generated deterministic low-I/O implementation wrapper for M4.5.
module {top}(input wire clk, input wire reset, input wire enable, output wire status);
  localparam integer LANES = {lanes};
  localparam integer WORD_WIDTH = {width};
  localparam integer ADDR_WIDTH = {aw};
  localparam integer K_WIDTH = {kw};
  reg [1:0] reset_sync = 2'b11;
  wire tile_reset = reset_sync[1];
  always @(posedge clk) begin
    if (reset) reset_sync <= 2'b11;
    else reset_sync <= {{reset_sync[0], 1'b0}};
  end
  reg [ADDR_WIDTH-1:0] wr_addr = {{ADDR_WIDTH{{1'b0}}}};
  wire [ADDR_WIDTH-1:0] base_addr = wr_addr + 1'b1;
  reg [WORD_WIDTH-1:0] a_pattern = {{WORD_WIDTH{{1'b1}}}};
  reg [WORD_WIDTH-1:0] b_pattern = {{{{(WORD_WIDTH-1){{1'b0}}}}, 1'b1}};
  wire busy;
  wire done;
  wire result_valid;
  wire signed [19:0] result_data;
  wire host_we = enable && !busy;

  always @(posedge clk) begin
    if (enable) begin
      wr_addr <= wr_addr + 1'b1;
      a_pattern <= {{a_pattern[WORD_WIDTH-2:0],
                    a_pattern[WORD_WIDTH-1] ^ a_pattern[WORD_WIDTH-2] ^
                    a_pattern[WORD_WIDTH-5] ^ a_pattern[WORD_WIDTH-7]}};
      b_pattern <= {{b_pattern[WORD_WIDTH-2:0],
                    b_pattern[WORD_WIDTH-1] ^ b_pattern[WORD_WIDTH-3] ^
                    b_pattern[WORD_WIDTH-4] ^ b_pattern[WORD_WIDTH-6]}};
    end
  end

  orcus_inference_tile #(.LANES(LANES)) u_tile (
    .clk(clk), .reset(tile_reset),
    .wr_addr(wr_addr), .a_we(host_we), .b_we(host_we),
    .a_wdata(a_pattern), .b_wdata(b_pattern),
    .start(enable), .base_addr(base_addr),
    .k_length(K_WIDTH'd1),
    .busy(busy), .done(done), .result_valid(result_valid),
    .result_data(result_data)
  );
  assign status = done ^ result_valid ^ (^result_data);
endmodule
"""


def count_cells(netlist: dict, top: str) -> dict[str, int]:
    modules = netlist.get("modules", {})
    if top not in modules:
        raise ValueError(f"mapped netlist has no top module {top}; modules={list(modules)}")
    counts: dict[str, int] = {}
    for cell in modules[top].get("cells", {}).values():
        kind = cell.get("type", "UNKNOWN")
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def utilization_value(util: dict, key: str) -> int:
    item = util.get(key)
    if not isinstance(item, dict) or not isinstance(item.get("used"), int):
        raise ValueError(f"nextpnr utilization missing integer {key}.used")
    return item["used"]


def critical_path_metrics(report: dict) -> dict:
    paths = report.get("critical_paths")
    if not isinstance(paths, list) or not paths:
        raise ValueError("nextpnr report has no critical_paths array")
    parsed = []
    for path in paths:
        steps = path.get("path", [])
        totals = {"logic": 0.0, "routing": 0.0, "clk-to-q": 0.0, "other": 0.0}
        for step in steps:
            kind = step.get("type", "other")
            key = kind if kind in totals else "other"
            totals[key] += float(step.get("delay", 0.0))
        total = sum(totals.values())
        parsed.append({"from": path.get("from"), **totals, "total_delay_ns": total,
                       "step_count": len(steps)})
    return max(parsed, key=lambda item: item["total_delay_ns"])


def run_one(lanes: int, outdir: Path, yosys: str, nextpnr: str,
            freq: float, seed: int, timeout: int) -> dict:
    from orcus.dadda_pipeline import generate_dadda_pipelined

    outdir.mkdir(parents=True, exist_ok=True)
    design = generate_dadda_pipelined(lanes)
    all_designs = [generate_dadda_pipelined(width) for width in LANES]
    generated_core = outdir / "dadda_core.v"
    wrapper = outdir / "implementation_wrapper.sv"
    netlist_path = outdir / "synth.json"
    synth_log = outdir / "yosys-synth.log"
    report_path = outdir / "nextpnr-report.json"
    route_log = outdir / "nextpnr.log"
    config_path = outdir / "routed.config"
    manifest = outdir / "dadda-manifest.json"
    generated_core.write_text("\n".join(item.source for item in all_designs) + "\n")
    wrapper.write_text(build_low_io_wrapper(lanes))
    manifest.write_text(json.dumps({"selected_geometry": design.manifest, "synthesis_included_cores": [{"lanes": item.lanes, "module": f"orcus_dadda_pipelined_{item.lanes}", "latency_cycles": item.latency} for item in all_designs]}, indent=2, sort_keys=True) + "\n")

    tile_rtl = ROOT / "orcus/rtl/orcus_inference_tile.sv"
    memory_rtl = ROOT / "orcus/rtl/orcus_operand_scratchpad.sv"
    controller_rtl = ROOT / "orcus/rtl/orcus_kloop_controller.sv"
    top = f"orcus_inference_tile_ecp5_top_{lanes}"
    command_script = (
        f'read_verilog -sv -D SYNTHESIS "{memory_rtl}" "{controller_rtl}" '
        f'"{tile_rtl}" "{generated_core}" "{wrapper}"; '
        f'hierarchy -check -top {top}; '
        f'synth_ecp5 -top {top} -json "{netlist_path}"; stat; check'
    )
    synth_seconds = run([yosys, "-p", command_script], synth_log, timeout)
    netlist = json.loads(netlist_path.read_text())
    cells = count_cells(netlist, top)
    expected_dp = GEOMETRY[lanes]["dp16kd"]
    actual_dp = cells.get("DP16KD", 0)
    if actual_dp != expected_dp:
        raise AssertionError(f"{lanes}-lane complete tile inferred {actual_dp} DP16KD, expected {expected_dp}; {cells}")
    distributed = {k: v for k, v in cells.items()
                   if any(token in k.upper() for token in ("DPR16", "RAM16", "RAM32", "SPRAM"))}
    if distributed:
        raise AssertionError(f"{lanes}-lane complete tile used distributed RAM: {distributed}")
    if any(k.startswith("$mem") for k in cells):
        raise AssertionError(f"{lanes}-lane netlist retained generic memory cells")
    if cells.get("TRELLIS_FF", 0) <= 0 or cells.get("LUT4", 0) <= 0:
        raise AssertionError(f"{lanes}-lane tile has missing mapped logic/registers: {cells}")

    route_command = [
        nextpnr, "--85k", "--package", PACKAGE, "--speed", str(SPEED_GRADE),
        "--freq", str(freq), "--seed", str(seed),
        "--json", str(netlist_path), "--textcfg", str(config_path),
        "--report", str(report_path), "--detailed-timing-report",
        "--lpf-allow-unconstrained", "--timing-allow-fail",
    ]
    route_seconds = run(route_command, route_log, timeout)
    pnr = json.loads(report_path.read_text())
    util = pnr.get("utilization", {})
    fmax_map = pnr.get("fmax", {})
    clock = fmax_map.get("clk") or (next(iter(fmax_map.values())) if len(fmax_map) == 1 else None)
    if not isinstance(clock, dict):
        raise ValueError(f"nextpnr report has no clk timing domain: {fmax_map}")
    achieved = float(clock["achieved"])
    constraint = float(clock["constraint"])
    path = critical_path_metrics(pnr)
    dp_post = utilization_value(util, "DP16KD")
    if dp_post != expected_dp:
        raise AssertionError(f"{lanes}-lane post-route DP16KD={dp_post}, expected {expected_dp}")
    post_comb = utilization_value(util, "TRELLIS_COMB")
    post_ff = utilization_value(util, "TRELLIS_FF")
    if post_ff != cells.get("TRELLIS_FF", 0):
        raise AssertionError(f"{lanes}-lane FF count mismatch Yosys={cells.get('TRELLIS_FF')} nextpnr={post_ff}")

    baseline = RUN267[lanes]
    return {
        "lanes": lanes,
        "top": top,
        "tile_top": "orcus_inference_tile",
        "depth_per_operand": GEOMETRY[lanes]["depth"],
        "word_width_bits": GEOMETRY[lanes]["word_width"],
        "yosys_mapped": {
            "lut4": cells.get("LUT4", 0),
            "trellis_ff": cells.get("TRELLIS_FF", 0),
            "dp16kd": actual_dp,
            "mult18x18d": cells.get("MULT18X18D", 0),
            "distributed_ram_cells": distributed,
            "cell_inventory": dict(sorted(cells.items())),
        },
        "nextpnr_post_route": {
            "trellis_comb": post_comb,
            "trellis_ff": post_ff,
            "dp16kd": dp_post,
            "achieved_fmax_mhz": achieved,
            "constraint_mhz": constraint,
            "timing_met": achieved >= constraint,
            "fmax_period_ns": 1000.0 / achieved,
            "critical_path": path,
        },
        "run267_dadda_only_baseline": baseline,
        "delta_vs_run267": {
            "lut4_percent": 100.0 * (cells.get("LUT4", 0) - baseline["lut4"]) / baseline["lut4"],
            "trellis_ff_percent": 100.0 * (cells.get("TRELLIS_FF", 0) - baseline["trellis_ff"]) / baseline["trellis_ff"],
            "fmax_percent": 100.0 * (achieved - baseline["fmax_mhz"]) / baseline["fmax_mhz"],
        },
        "timings_seconds": {"yosys_synth_ecp5": synth_seconds,
                            "nextpnr_place_and_route": route_seconds},
        "commands": {"yosys": [yosys, "-p", command_script], "nextpnr": route_command},
        "files": {"wrapper": wrapper.name, "generated_dadda_core": generated_core.name,
                  "dadda_manifest": manifest.name, "netlist": netlist_path.name,
                  "yosys_log": synth_log.name, "nextpnr_report": report_path.name,
                  "nextpnr_log": route_log.name, "routed_config": config_path.name},
    }


def render_markdown(report: dict) -> str:
    lines = [
        "# ORCUS M4.5 — integrated inference tile ECP5 audit",
        "",
        f"- Exact source commit: `{report['source_commit']}`",
        f"- Target: {DEVICE}, {PACKAGE}, speed grade {SPEED_GRADE}",
        f"- Clock constraint: {report['target']['clock_target_mhz']} MHz; seed {report['target']['seed']}",
        "- External I/O: unconstrained; architecture-level P&R only, not board timing or silicon evidence.",
        "- Baseline: immutable Run #267 validated Dadda-only design.",
        "",
        "| Lanes | LUT4 | TRELLIS_COMB | FF | DP16KD | Critical logic ns | Routing ns | clk-to-Q ns | Path total ns | Fmax MHz | 100 MHz | Δ Fmax vs #267 |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|---:|",
    ]
    for row in report["matrix"]:
        p = row["nextpnr_post_route"]
        cp = p["critical_path"]
        lines.append(
            f"| {row['lanes']} | {row['yosys_mapped']['lut4']} | {p['trellis_comb']} | "
            f"{p['trellis_ff']} | {p['dp16kd']} | {cp['logic']:.3f} | {cp['routing']:.3f} | "
            f"{cp['clk-to-q']:.3f} | {cp['total_delay_ns']:.3f} | {p['achieved_fmax_mhz']:.4f} | "
            f"{'PASS' if p['timing_met'] else 'MISS'} | {row['delta_vs_run267']['fmax_percent']:+.2f}% |"
        )
    lines += ["", "## Run #267 Dadda-only baseline", "",
              "| Lanes | LUT4 | FF | DP16KD | Fmax MHz |",
              "|---:|---:|---:|---:|---:|"]
    for n in LANES:
        b = RUN267[n]
        lines.append(f"| {n} | {b['lut4']} | {b['trellis_ff']} | {b['dp16kd']} | {b['fmax_mhz']:.4f} |")
    lines += ["", "All post-route metrics are taken from the raw nextpnr JSON report. Critical-path component delays are summed from the detailed path entries by type; Fmax period is reported separately as 1000/Fmax.",
              "DP16KD is asserted in both the mapped Yosys netlist and nextpnr utilization. The Dadda-only baseline is not a full inference tile and is a contextual architecture comparison, not a like-for-like design comparison.",
              ""]
    return "\n".join(lines)


def run_matrix(outdir: Path, output: Path | None, yosys: str, nextpnr: str,
               freq: float, seed: int, timeout: int, source_commit: str) -> dict:
    missing = [tool for tool in (yosys, nextpnr) if not shutil.which(tool)]
    if missing:
        raise RuntimeError("required ECP5 tools missing: " + ", ".join(missing))
    outdir.mkdir(parents=True, exist_ok=True)
    report = {
        "schema": "orcus-m4-5-integrated-inference-tile-ecp5-v1",
        "status": "running",
        "source_commit": source_commit,
        "baseline": {"name": "M3 pipelined Dadda-only", "workflow_run_id": 46114719350,
                     "branch_head": "1c65a44fbfe099a0f383494dbbdfe06f5e9bf60a",
                     "data": RUN267},
        "target": {"device": DEVICE, "package": PACKAGE, "speed_grade": SPEED_GRADE,
                   "clock_target_mhz": freq, "seed": seed, "external_io": "unconstrained"},
        "tools": {"yosys": version(yosys), "nextpnr_ecp5": version(nextpnr),
                  "python": sys.version, "platform": platform.platform()},
        "matrix": [],
    }
    json_path = output or outdir / "results.json"
    md_path = outdir / "comparison.md"
    try:
        for lanes in LANES:
            row = run_one(lanes, outdir / f"{lanes}-lane-integrated-tile",
                          yosys, nextpnr, freq, seed, timeout)
            report["matrix"].append(row)
            report["status"] = "running"
            json_path.parent.mkdir(parents=True, exist_ok=True)
            json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        expected_dp16kd = {4: 2, 8: 2, 16: 4, 32: 8}
        acceptance_failures = []
        for row in report["matrix"]:
            lanes = row["lanes"]
            post_route = row["nextpnr_post_route"]
            if post_route["dp16kd"] != expected_dp16kd[lanes]:
                acceptance_failures.append(
                    f"{lanes}-lane DP16KD={post_route['dp16kd']} expected {expected_dp16kd[lanes]}"
                )
            if not post_route["timing_met"]:
                acceptance_failures.append(
                    f"{lanes}-lane Fmax={post_route['achieved_fmax_mhz']:.4f} MHz below {freq:.1f} MHz"
                )
        if acceptance_failures:
            raise RuntimeError("M4.5 acceptance gates failed: " + "; ".join(acceptance_failures))
        report["status"] = "complete"
        report["comparison_markdown"] = md_path.name
        json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        md_path.write_text(render_markdown(report))
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        md_path.write_text(render_markdown(report))
        raise
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--outdir", type=Path, default=Path("artifacts/orcus-m4-5-ecp5"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--yosys", default="yosys")
    parser.add_argument("--nextpnr", default="nextpnr-ecp5")
    parser.add_argument("--freq", type=float, default=TARGET_MHZ)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--source-commit", default="unknown")
    args = parser.parse_args()
    report = run_matrix(args.outdir, args.output, args.yosys, args.nextpnr,
                        args.freq, args.seed, args.timeout, args.source_commit)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

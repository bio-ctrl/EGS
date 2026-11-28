"""M5.2 four-tile 2x2 ORCUS array ECP5 synthesis and place-and-route gate."""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEVICE = "LFE5U-85F-6BG381C"
PACKAGE = "CABGA381"
SPEED_GRADE = 6
EXPECTED_DP16KD = 8


def run(command: list[str], log: Path, timeout: int) -> float:
    started = time.perf_counter()
    try:
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        log.write_text(stdout + "\n" + stderr)
        raise TimeoutError(f"timeout after {timeout}s: {' '.join(command)}") from exc
    elapsed = time.perf_counter() - started
    log.write_text(result.stdout + "\n" + result.stderr)
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(command)}\n"
                           + (result.stdout + result.stderr)[-10000:])
    return elapsed


def version(binary: str) -> str:
    result = subprocess.run([binary, "--version"], cwd=ROOT, text=True,
                            capture_output=True, check=False)
    value = (result.stdout + result.stderr).strip()
    if not value:
        raise RuntimeError(f"cannot determine version: {binary}")
    return value.splitlines()[0]


def script_transactions() -> list[tuple[int, int]]:
    """One deterministic four-tile A load, shared B broadcast, and four-way dispatch."""
    tx: list[tuple[int, int]] = []
    for tile in range(4):
        tx.extend([
            (0x0C, 1 << tile), (0x20, 0), (0x1C, 0),
            (0x24, (0x11111111 ^ (tile * 0x01010101)) & 0xFFFFFFFF),
            (0x28, 1),
        ])
    tx.extend([
        (0x0C, 0xF), (0x20, 1), (0x1C, 0),
        (0x24, 0x76543210), (0x28, 1),
        (0x0C, 0xF), (0x10, 0x00002000), (0x14, 0), (0x18, 1), (0x00, 1),
    ])
    return tx


def build_low_io_wrapper() -> str:
    transactions = script_transactions()
    cases = "\n".join(
        f"      6'd{index}: begin script_addr=32'h{address:08x}; script_data=32'h{data:08x}; end"
        for index, (address, data) in enumerate(transactions)
    )
    return f"""// M5.2 deterministic low-I/O harness. It drives the actual array AXI-style bus.
module orcus_tile_array_2x2_ecp5_top(
  input wire clk, input wire reset, input wire enable, output wire status
);
  reg [1:0] reset_sync=2'b11;
  wire local_reset=reset_sync[1];
  always @(posedge clk) begin
    if(reset) reset_sync<=2'b11;
    else reset_sync<={{reset_sync[0],1'b0}};
  end

  reg [5:0] script_index=0;
  reg [1:0] master_state=0;
  reg [31:0] script_addr, script_data;
  reg [31:0] awaddr=0, wdata=0;
  reg awvalid=0, wvalid=0;
  wire awready, wready, bvalid;
  wire [1:0] bresp;
  always @* begin
    script_addr=0; script_data=0;
    case(script_index)
{cases}
      default: begin script_addr=0; script_data=0; end
    endcase
  end

  always @(posedge clk) begin
    if(local_reset) begin
      script_index<=0; master_state<=0; awaddr<=0; wdata<=0;
      awvalid<=0; wvalid<=0;
    end else if(enable) begin
      case(master_state)
        2'd0: if(script_index < {len(transactions)}) begin
          awaddr<=script_addr; wdata<=script_data;
          awvalid<=1; wvalid<=1; master_state<=2'd1;
        end
        2'd1: begin
          if(awvalid && awready) awvalid<=0;
          if(wvalid && wready) wvalid<=0;
          if((!awvalid || awready) && (!wvalid || wready)) master_state<=2'd2;
        end
        2'd2: if(bvalid) begin
          script_index<=script_index+1'b1; master_state<=2'd0;
        end
        default: master_state<=2'd0;
      endcase
    end
  end

  wire [31:0] rdata;
  wire arready, rvalid, irq;
  wire [1:0] rresp;
  orcus_tile_array_2x2 #(.LANES(8),.FIFO_DEPTH(16)) u_array(
    .clk(clk),.reset(local_reset),
    .s_awaddr(awaddr),.s_awvalid(awvalid),.s_awready(awready),
    .s_wdata(wdata),.s_wstrb(4'hf),.s_wvalid(wvalid),.s_wready(wready),
    .s_bresp(bresp),.s_bvalid(bvalid),.s_bready(1'b1),
    .s_araddr(32'h00000030),.s_arvalid(enable),.s_arready(arready),
    .s_rdata(rdata),.s_rresp(rresp),.s_rvalid(rvalid),.s_rready(1'b1),
    .irq(irq)
  );
  assign status=irq ^ bvalid ^ (^bresp) ^ (^rdata);
endmodule
"""


def count_cells(netlist: dict, top: str) -> dict[str, int]:
    modules = netlist.get("modules", {})
    if top not in modules:
        raise ValueError(f"missing mapped top {top}; modules={list(modules)}")
    counts: dict[str, int] = {}
    for cell in modules[top].get("cells", {}).values():
        kind = cell.get("type", "UNKNOWN")
        counts[kind] = counts.get(kind, 0) + 1
    return dict(sorted(counts.items()))


def critical_path_metrics(report: dict) -> dict:
    paths = report.get("critical_paths")
    if not isinstance(paths, list) or not paths:
        raise ValueError("nextpnr report has no critical_paths")
    parsed = []
    for path in paths:
        totals = {"logic": 0.0, "routing": 0.0, "clk-to-q": 0.0, "other": 0.0}
        for step in path.get("path", []):
            kind = step.get("type", "other")
            totals[kind if kind in totals else "other"] += float(step.get("delay", 0.0))
        parsed.append({"from": path.get("from"), **totals,
                       "total_delay_ns": sum(totals.values()),
                       "step_count": len(path.get("path", []))})
    return max(parsed, key=lambda row: row["total_delay_ns"])


def utilization(report: dict, key: str) -> int:
    value = report.get("utilization", {}).get(key, {}).get("used")
    if not isinstance(value, int):
        raise ValueError(f"nextpnr report missing utilization {key}.used")
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--freq", type=float, default=100.0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--yosys", default=shutil.which("yosys") or "yosys")
    parser.add_argument("--nextpnr", default=shutil.which("nextpnr-ecp5") or "nextpnr-ecp5")
    parser.add_argument("--source-commit", default="unknown")
    parser.add_argument("--outdir", type=Path, default=Path("/tmp/orcus-m5-2-ecp5"))
    parser.add_argument("--output", type=Path, default=Path("/tmp/orcus-m5-2-ecp5/results.json"))
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)

    report = {
        "schema": "orcus-m5-2-tile-array-ecp5-v1",
        "status": "running",
        "source_commit": args.source_commit,
        "device": DEVICE,
        "package": PACKAGE,
        "speed_grade": SPEED_GRADE,
        "lanes_per_tile": 8,
        "tile_count": 4,
        "expected_dp16kd": EXPECTED_DP16KD,
        "target_fmax_mhz": args.freq,
        "seed": args.seed,
        "environment": {"python": platform.python_version()},
        "commands": {},
    }
    try:
        yosys_version = version(args.yosys)
        nextpnr_version = version(args.nextpnr)
        report["environment"].update({"yosys": yosys_version, "nextpnr_ecp5": nextpnr_version})
        from orcus.dadda_pipeline import generate_dadda_pipelined
        all_designs = [generate_dadda_pipelined(width) for width in (4, 8, 16, 32)]
        design = next(item for item in all_designs if item.lanes == 8)
        core = args.outdir / "dadda_cores_4_8_16_32.sv"
        core_manifest = args.outdir / "dadda-core-manifest.json"
        wrapper = args.outdir / "array_low_io_wrapper.sv"
        netlist_path = args.outdir / "synth.json"
        synth_log = args.outdir / "yosys-synth.log"
        route_log = args.outdir / "nextpnr.log"
        pnr_report_path = args.outdir / "nextpnr-report.json"
        config_path = args.outdir / "routed.config"
        core.write_text("\n".join(item.source for item in all_designs) + "\n")
        core_manifest.write_text(json.dumps({
            "selected_array_geometry": design.manifest,
            "included_hierarchy_modules": [
                {"lanes": item.lanes, "module": f"orcus_dadda_pipelined_{item.lanes}",
                 "latency_cycles": item.latency}
                for item in all_designs
            ],
            "reason": "The parameterized inference-tile hierarchy references all lane-specific generated modules during Yosys hierarchy elaboration; the array instantiates four 8-lane tiles."
        }, indent=2, sort_keys=True) + "\n")
        wrapper.write_text(build_low_io_wrapper())
        rtl_files = [
            ROOT / "orcus/rtl/orcus_operand_scratchpad.sv",
            ROOT / "orcus/rtl/orcus_kloop_controller.sv",
            ROOT / "orcus/rtl/orcus_inference_tile.sv",
            ROOT / "orcus/rtl/orcus_tile_array_2x2.sv",
            core, wrapper,
        ]
        script = (
            "read_verilog -sv -D SYNTHESIS " + " ".join(f'"{path}"' for path in rtl_files) + "; "
            f"hierarchy -check -top orcus_tile_array_2x2_ecp5_top; "
            f'synth_ecp5 -top orcus_tile_array_2x2_ecp5_top -json "{netlist_path}"; stat; check'
        )
        report["commands"]["yosys"] = [args.yosys, "-p", script]
        report["timings_seconds"] = {}
        report["timings_seconds"]["yosys_synthesis"] = run(
            [args.yosys, "-p", script], synth_log, args.timeout
        )
        mapped = json.loads(netlist_path.read_text())
        cells = count_cells(mapped, "orcus_tile_array_2x2_ecp5_top")
        report["yosys_mapped"] = {
            "lut4": cells.get("LUT4", 0),
            "trellis_ff": cells.get("TRELLIS_FF", 0),
            "dp16kd": cells.get("DP16KD", 0),
            "mult18x18d": cells.get("MULT18X18D", 0),
            "cell_inventory": cells,
        }
        if cells.get("DP16KD", 0) != EXPECTED_DP16KD:
            raise AssertionError(f"Yosys mapped {cells.get('DP16KD',0)} DP16KD; expected exactly {EXPECTED_DP16KD}")
        if cells.get("TRELLIS_FF", 0) <= 0 or cells.get("LUT4", 0) <= 0:
            raise AssertionError("mapped array is missing logic or sequential cells")

        route_command = [
            args.nextpnr, "--85k", "--package", PACKAGE, "--speed", str(SPEED_GRADE),
            "--freq", str(args.freq), "--seed", str(args.seed),
            "--json", str(netlist_path), "--textcfg", str(config_path),
            "--report", str(pnr_report_path), "--detailed-timing-report",
            "--lpf-allow-unconstrained", "--timing-allow-fail",
        ]
        report["commands"]["nextpnr"] = route_command
        report["timings_seconds"]["nextpnr_place_and_route"] = run(route_command, route_log, args.timeout)
        pnr = json.loads(pnr_report_path.read_text())
        fmax_domains = pnr.get("fmax", {})
        clock = fmax_domains.get("clk") or (next(iter(fmax_domains.values())) if len(fmax_domains) == 1 else None)
        if not isinstance(clock, dict):
            raise ValueError(f"nextpnr report has no unique clock timing domain: {fmax_domains}")
        achieved = float(clock["achieved"])
        post_dp = utilization(pnr, "DP16KD")
        if post_dp != EXPECTED_DP16KD:
            raise AssertionError(f"post-route DP16KD={post_dp}; expected exactly {EXPECTED_DP16KD}")
        critical = critical_path_metrics(pnr)
        report["nextpnr_post_route"] = {
            "trellis_comb": utilization(pnr, "TRELLIS_COMB"),
            "trellis_ff": utilization(pnr, "TRELLIS_FF"),
            "dp16kd": post_dp,
            "achieved_fmax_mhz": achieved,
            "constraint_mhz": float(clock["constraint"]),
            "timing_met": achieved >= args.freq,
            "period_ns": 1000.0 / achieved,
            "critical_path": critical,
            "external_io_constraints": "unconstrained; low-I/O internal timing harness",
        }
        report["status"] = "complete" if achieved >= args.freq else "failed"
        report["acceptance"] = {
            "four_8_lane_tiles": True,
            "exact_dp16kd_8": post_dp == EXPECTED_DP16KD and cells.get("DP16KD", 0) == EXPECTED_DP16KD,
            "fmax_target_met": achieved >= args.freq,
        }
        report["artifacts"] = [core.name, core_manifest.name, wrapper.name, netlist_path.name,
                               synth_log.name, route_log.name, pnr_report_path.name, config_path.name]
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(json.dumps(report, indent=2, sort_keys=True))
        if achieved < args.freq:
            raise AssertionError(f"array Fmax {achieved:.6f} MHz is below target {args.freq:.3f} MHz")
        return 0
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(json.dumps(report, indent=2, sort_keys=True), file=sys.stderr)
        raise


if __name__ == "__main__":
    raise SystemExit(main())

"""M5.3 1/2/4/16-tile ECP5 synthesis and place-and-route audit."""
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
CONFIGURATIONS = ((1, 0), (2, 0), (4, 0), (16, 0), (16, 1))
CONFIGURATION_SETS = {"all": CONFIGURATIONS, "small": ((1, 0), (2, 0), (4, 0)), "16_centralized": ((16, 0),), "16_grouped": ((16, 1),)}


def run(command, log, timeout):
    started = time.perf_counter()
    try:
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        log.write_text(stdout + "\n" + stderr)
        raise TimeoutError(f"timeout after {timeout}s: {' '.join(map(str, command))}") from exc
    elapsed = time.perf_counter() - started
    log.write_text(result.stdout + "\n" + result.stderr)
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(map(str, command))}\n"
                           + (result.stdout + result.stderr)[-12000:])
    return elapsed


def version(binary):
    result = subprocess.run([binary, "--version"], cwd=ROOT, text=True,
                            capture_output=True, check=False)
    value = (result.stdout + result.stderr).strip()
    if not value:
        raise RuntimeError(f"cannot determine version: {binary}")
    return value.splitlines()[0]


def transactions(tile_count):
    tx = []
    for tile in range(tile_count):
        word = (0x11111111 ^ (tile * 0x01010101)) & 0xffffffff
        tx.extend([(0x0c, 1 << tile), (0x20, 0), (0x1c, 0),
                   (0x24, word), (0x28, 1)])
    mask = (1 << tile_count) - 1
    tx.extend([(0x0c, mask), (0x20, 1), (0x1c, 0),
               (0x24, 0x76543210), (0x28, 1),
               (0x0c, mask), (0x10, 0x00002000),
               (0x14, 0), (0x18, 1), (0x00, 1)])
    return tx


def build_low_io_wrapper(tile_count, arbitration_mode):
    return f"""// M5.3 deterministic low-I/O bus harness for {tile_count} tiles.
module orcus_tile_array_ecp5_top(
  input wire clk, input wire reset, input wire enable, output wire status
);
  localparam integer TILE_COUNT={tile_count};
  localparam integer ARBITRATION_MODE={arbitration_mode};
  reg [1:0] reset_sync=2'b11;
  wire local_reset=reset_sync[1];
  always @(posedge clk) begin
    if(reset) reset_sync<=2'b11;
    else reset_sync<={{reset_sync[0],1'b0}};
  end

  // The host-script generator is deliberately counter-based. The prior
  // script_index / 5, script_index % 5, variable shift, and 32-bit multiply
  // created a multi-thousand-step path in the timing harness itself.
  reg [3:0] script_tile=0;
  reg [2:0] script_phase=0;
  reg script_tail=0;
  reg [3:0] tail_index=0;
  reg [TILE_COUNT-1:0] script_tile_mask=1;
  reg [7:0] script_tile_byte=0;
  reg [1:0] master_state=0;
  reg [31:0] script_addr, script_data;
  reg [31:0] awaddr=0, wdata=0;
  reg awvalid=0, wvalid=0;
  wire awready, wready, bvalid;
  wire [1:0] bresp;
  always @* begin
    script_addr=0; script_data=0;
    if (!script_tail) begin
      case (script_phase)
        0: begin script_addr=32'h0000000c; script_data=script_tile_mask; end
        1: begin script_addr=32'h00000020; script_data=0; end
        2: begin script_addr=32'h0000001c; script_data=0; end
        3: begin script_addr=32'h00000024; script_data=32'h11111111 ^ {{4{{script_tile_byte}}}}; end
        4: begin script_addr=32'h00000028; script_data=1; end
        default: begin script_addr=0; script_data=0; end
      endcase
    end else begin
      case (tail_index)
        0: begin script_addr=32'h0000000c; script_data=(32'd1 << TILE_COUNT)-1; end
        1: begin script_addr=32'h00000020; script_data=1; end
        2: begin script_addr=32'h0000001c; script_data=0; end
        3: begin script_addr=32'h00000024; script_data=32'h76543210; end
        4: begin script_addr=32'h00000028; script_data=1; end
        5: begin script_addr=32'h0000000c; script_data=(32'd1 << TILE_COUNT)-1; end
        6: begin script_addr=32'h00000010; script_data=32'h00002000; end
        7: begin script_addr=32'h00000014; script_data=0; end
        8: begin script_addr=32'h00000018; script_data=1; end
        9: begin script_addr=32'h00000000; script_data=1; end
        default: begin script_addr=0; script_data=0; end
      endcase
    end
  end

  always @(posedge clk) begin
    if(local_reset) begin
      script_tile<=0; script_phase<=0; script_tail<=0; tail_index<=0;
      script_tile_mask<=1; script_tile_byte<=0;
      master_state<=0; awaddr<=0; wdata<=0;
      awvalid<=0; wvalid<=0;
    end else if(enable) begin
      case(master_state)
        2'd0: if(!script_tail || tail_index < 10) begin
          awaddr<=script_addr; wdata<=script_data;
          awvalid<=1; wvalid<=1; master_state<=2'd1;
        end
        2'd1: begin
          if(awvalid && awready) awvalid<=0;
          if(wvalid && wready) wvalid<=0;
          if((!awvalid || awready) && (!wvalid || wready)) master_state<=2'd2;
        end
        2'd2: if(bvalid) begin
          if(!script_tail) begin
            if(script_phase==4) begin
              script_phase<=0;
              if(script_tile==TILE_COUNT-1) begin
                script_tail<=1; tail_index<=0;
              end else begin
                script_tile<=script_tile+1'b1;
                script_tile_mask<=script_tile_mask<<1;
                script_tile_byte<=script_tile_byte+1'b1;
              end
            end else script_phase<=script_phase+1'b1;
          end else tail_index<=tail_index+1'b1;
          master_state<=0;
        end
        default: master_state<=0;
      endcase
    end
  end

  wire [31:0] rdata;
  wire arready, rvalid, irq;
  wire [1:0] rresp;
  orcus_tile_array #(.LANES(8),.TILE_COUNT(TILE_COUNT),.FIFO_DEPTH(64),.ARBITRATION_MODE(ARBITRATION_MODE),.GROUP_SIZE(4),
    .REGISTER_BUSY_SNAPSHOT((TILE_COUNT==16) ? 1 : 0),
    .REGISTER_TILE_WRITE_FANOUT((TILE_COUNT==16) ? 1 : 0)) u_array(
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

def count_cells(netlist, top):
    modules = netlist.get("modules", {})
    if top not in modules:
        raise ValueError(f"missing mapped top {top}; modules={list(modules)}")
    counts = {}
    for cell in modules[top].get("cells", {}).values():
        kind = cell.get("type", "UNKNOWN")
        counts[kind] = counts.get(kind, 0) + 1
    return dict(sorted(counts.items()))


def critical_path_metrics(report):
    paths = report.get("critical_paths")
    if not isinstance(paths, list) or not paths:
        raise ValueError("nextpnr report has no critical_paths")
    parsed = []
    for path in paths:
        totals = {"logic": 0.0, "routing": 0.0, "clk-to-q": 0.0, "other": 0.0}
        steps = path.get("path", [])
        for step in steps:
            kind = step.get("type", "other")
            totals[kind if kind in totals else "other"] += float(step.get("delay", 0.0))
        parsed.append({
            "from": path.get("from"), "to": path.get("to"),
            **totals, "total_delay_ns": sum(totals.values()), "step_count": len(steps),
        })
    return max(parsed, key=lambda row: row["total_delay_ns"])


def utilization(report, key):
    value = report.get("utilization", {}).get(key, {}).get("used")
    if not isinstance(value, int):
        raise ValueError(f"nextpnr report missing utilization {key}.used")
    available = report.get("utilization", {}).get(key, {}).get("available")
    return {"used": value, "available": available}


def run_configuration(tile_count, arbitration_mode, args, all_designs):
    arbitration = "centralized" if arbitration_mode == 0 else "grouped"
    outdir = args.outdir / f"tiles-{tile_count}-{arbitration}"
    outdir.mkdir(parents=True, exist_ok=True)
    expected_dp = tile_count * 2
    core = outdir / "dadda_cores_4_8_16_32.sv"
    wrapper = outdir / "array_low_io_wrapper.sv"
    netlist_path = outdir / "synth.json"
    synth_log = outdir / "yosys-synth.log"
    route_log = outdir / "nextpnr.log"
    pnr_report_path = outdir / "nextpnr-report.json"
    config_path = outdir / "routed.config"
    core.write_text("\n".join(item.source for item in all_designs) + "\n")
    wrapper.write_text(build_low_io_wrapper(tile_count, arbitration_mode))

    rtl_files = [
        ROOT / "orcus/rtl/orcus_operand_scratchpad.sv",
        ROOT / "orcus/rtl/orcus_kloop_controller.sv",
        ROOT / "orcus/rtl/orcus_inference_tile.sv",
        ROOT / "orcus/rtl/orcus_tile_array.sv",
        core, wrapper,
    ]
    script = (
        "read_verilog -sv -D SYNTHESIS " + " ".join(f'"{path}"' for path in rtl_files) + "; "
        "hierarchy -check -top orcus_tile_array_ecp5_top; "
        f'synth_ecp5 -top orcus_tile_array_ecp5_top -json "{netlist_path}"; stat; check'
    )
    synth_seconds = run([args.yosys, "-p", script], synth_log, args.timeout)
    mapped = json.loads(netlist_path.read_text())
    cells = count_cells(mapped, "orcus_tile_array_ecp5_top")
    mapped_dp = cells.get("DP16KD", 0)
    if mapped_dp != expected_dp:
        raise AssertionError(f"{tile_count} tiles mapped {mapped_dp} DP16KD; expected exactly {expected_dp}")
    if cells.get("TRELLIS_FF", 0) <= 0 or cells.get("LUT4", 0) <= 0:
        raise AssertionError("mapped fabric is missing logic or sequential cells")

    route_command = [
        args.nextpnr, "--85k", "--package", PACKAGE, "--speed", str(SPEED_GRADE),
        "--freq", str(args.freq), "--seed", str(args.seed),
        "--json", str(netlist_path), "--textcfg", str(config_path),
        "--report", str(pnr_report_path), "--detailed-timing-report",
        "--lpf-allow-unconstrained", "--timing-allow-fail",
    ]
    route_seconds = run(route_command, route_log, args.timeout)
    pnr = json.loads(pnr_report_path.read_text())
    fmax_domains = pnr.get("fmax", {})
    clock = fmax_domains.get("clk") or (next(iter(fmax_domains.values())) if len(fmax_domains) == 1 else None)
    if not isinstance(clock, dict):
        raise ValueError(f"nextpnr report has no unique clock timing domain: {fmax_domains}")
    achieved = float(clock["achieved"])
    post_dp = utilization(pnr, "DP16KD")["used"]
    if post_dp != expected_dp:
        raise AssertionError(f"{tile_count} tiles post-route DP16KD={post_dp}; expected exactly {expected_dp}")
    critical = critical_path_metrics(pnr)
    result = {
        "tile_count": tile_count,
        "arbitration_mode": arbitration_mode,
        "arbitration": arbitration,
        "group_size": 4 if arbitration_mode == 1 else None,
        "array_shape": {1: "1x1", 2: "1x2", 4: "2x2", 16: "4x4"}[tile_count],
        "lanes_per_tile": 8,
        "parallel_int4_mac_lanes": tile_count * 8,
        "expected_dp16kd": expected_dp,
        "yosys_mapped": {
            "lut4": cells.get("LUT4", 0),
            "trellis_ff": cells.get("TRELLIS_FF", 0),
            "dp16kd": mapped_dp,
            "ccu2c": cells.get("CCU2C", 0),
            "pfumx": cells.get("PFUMX", 0),
            "mult18x18d": cells.get("MULT18X18D", 0),
            "cell_inventory": cells,
        },
        "nextpnr_post_route": {
            "trellis_comb": utilization(pnr, "TRELLIS_COMB"),
            "trellis_ff": utilization(pnr, "TRELLIS_FF"),
            "dp16kd": post_dp,
            "achieved_fmax_mhz": achieved,
            "constraint_mhz": float(clock["constraint"]),
            "timing_met": achieved >= args.freq,
            "period_ns": 1000.0 / achieved,
            "critical_path": critical,
            "external_io_constraints": "unconstrained; low-I/O internal timing harness",
        },
        "timings_seconds": {"yosys_synthesis": synth_seconds, "nextpnr_place_and_route": route_seconds},
        "commands": {"yosys": [args.yosys, "-p", script], "nextpnr": route_command},
        "artifacts": [str(path.relative_to(args.outdir)) for path in
                      (core, wrapper, netlist_path, synth_log, route_log, pnr_report_path, config_path)],
        "status": "PASS" if achieved >= args.freq else "TIMING_FAIL",
    }
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", choices=tuple(CONFIGURATION_SETS), default="all")
    parser.add_argument("--freq", type=float, default=100.0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--yosys", default=shutil.which("yosys") or "yosys")
    parser.add_argument("--nextpnr", default=shutil.which("nextpnr-ecp5") or "nextpnr-ecp5")
    parser.add_argument("--source-commit", default="unknown")
    parser.add_argument("--outdir", type=Path, default=Path("/tmp/orcus-m5-3-ecp5"))
    parser.add_argument("--output", type=Path, default=Path("/tmp/orcus-m5-3-ecp5/results.json"))
    args = parser.parse_args()
    selected_configurations = CONFIGURATION_SETS[args.configs]
    args.outdir.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "schema": "orcus-m5-3-multi-tile-ecp5-v1",
        "status": "running",
        "source_commit": args.source_commit,
        "device": DEVICE,
        "package": PACKAGE,
        "speed_grade": SPEED_GRADE,
        "target_fmax_mhz": args.freq,
        "config_set": args.configs,
        "seed": args.seed,
        "environment": {"python": platform.python_version()},
        "configurations": [],
    }
    try:
        report["environment"]["yosys"] = version(args.yosys)
        report["environment"]["nextpnr_ecp5"] = version(args.nextpnr)
        from orcus.dadda_pipeline import generate_dadda_pipelined
        all_designs = [generate_dadda_pipelined(width) for width in (4, 8, 16, 32)]
        for tile_count, arbitration_mode in selected_configurations:
            print(f"M5.3 ECP5: starting {tile_count}-tile {('centralized' if arbitration_mode == 0 else 'grouped')} configuration", flush=True)
            try:
                config = run_configuration(tile_count, arbitration_mode, args, all_designs)
            except Exception as config_exc:
                config = {
                    "tile_count": tile_count,
                    "arbitration_mode": arbitration_mode,
                    "arbitration": "centralized" if arbitration_mode == 0 else "four-tile grouped",
                    "expected_dp16kd": tile_count * 2,
                    "status": "FAILED",
                    "error": f"{type(config_exc).__name__}: {config_exc}",
                }
            report["configurations"].append(config)
            report["status"] = "running"
            args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
            print(json.dumps(config, indent=2, sort_keys=True), flush=True)
        report["status"] = (
            "complete" if len(report["configurations"]) == len(selected_configurations)
            and all(x["status"] == "PASS" for x in report["configurations"])
            else "failed_or_timing_limited"
        )
        report["acceptance"] = {
            "all_selected_configurations_attempted": len(report["configurations"]) == len(selected_configurations),
            "all_selected_tile_counts_synthesized": all(x.get("yosys_mapped", {}).get("dp16kd", 0) == x.get("expected_dp16kd") for x in report["configurations"]),
            "exact_dp16kd_scaling": all(
                x.get("yosys_mapped", {}).get("dp16kd") == x.get("expected_dp16kd")
                and x.get("nextpnr_post_route", {}).get("dp16kd") == x.get("expected_dp16kd")
                for x in report["configurations"]
            ),
            "all_selected_configurations_meet_100mhz": all(
                x.get("nextpnr_post_route", {}).get("achieved_fmax_mhz", 0) >= args.freq
                for x in report["configurations"]
            ),
            "16_tile_grouped_vs_centralized_comparison": (None if args.configs != "all" else len([
                x for x in report["configurations"] if x.get("tile_count") == 16
            ]) == 2),
        }
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(json.dumps(report, indent=2, sort_keys=True))
        if report["status"] != "complete":
            raise AssertionError("one or more M5.3 configurations failed synthesis, routing, exact-memory, or timing gates")
        return 0
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(json.dumps(report, indent=2, sort_keys=True), file=sys.stderr)
        raise


if __name__ == "__main__":
    raise SystemExit(main())

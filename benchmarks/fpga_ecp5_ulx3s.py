"""M9 board-constrained ULX3S ECP5 synthesis, P&R, ecppack and SHA-256 package."""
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEVICE = "LFE5U-85F-6BG381C"
PACKAGE = "CABGA381"
SPEED_GRADE = 6
EXPECTED_DP16KD = 8
RTL = [
    ROOT / "orcus/rtl/orcus_operand_scratchpad.sv",
    ROOT / "orcus/rtl/orcus_kloop_controller.sv",
    ROOT / "orcus/rtl/orcus_inference_tile.sv",
    ROOT / "orcus/rtl/orcus_tile_array_2x2.sv",
    ROOT / "orcus/rtl/orcus_uart_axi4_lite_bridge.sv",
    ROOT / "orcus/rtl/orcus_ulx3s_top.sv",
]
LPF = ROOT / "boards/ulx3s/ulx3s_v20.lpf"


def run(command: list[str], log: Path, timeout: int) -> float:
    started = time.perf_counter()
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True,
                            timeout=timeout, check=False)
    elapsed = time.perf_counter() - started
    log.write_text(result.stdout + "\n" + result.stderr)
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(command)}\n"
                           + (result.stdout + result.stderr)[-12000:])
    return elapsed


def version(binary: str) -> str:
    result = subprocess.run([binary, "--version"], cwd=ROOT, text=True,
                            capture_output=True, check=False)
    value = (result.stdout + result.stderr).strip()
    if not value:
        raise RuntimeError(f"cannot determine version: {binary}")
    return value.splitlines()[0]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def count_cells(netlist: dict) -> dict[str, int]:
    cells: dict[str, int] = {}
    for cell in netlist["modules"]["orcus_ulx3s_top"].get("cells", {}).values():
        kind = cell.get("type", "UNKNOWN")
        cells[kind] = cells.get(kind, 0) + 1
    return dict(sorted(cells.items()))


def utilization(report: dict, name: str) -> int:
    value = report.get("utilization", {}).get(name, {}).get("used")
    if not isinstance(value, int):
        raise ValueError(f"nextpnr report missing utilization {name}.used")
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-commit", default="unknown")
    parser.add_argument("--freq", type=float, default=25.0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--outdir", type=Path, default=Path("/tmp/orcus-m9-ulx3s"))
    args = parser.parse_args()
    out = args.outdir
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "schema": "orcus-m9-ulx3s-board-build-v1",
        "status": "running",
        "source_commit": args.source_commit,
        "board": "Radiona ULX3S v2.x.x/v3.0.x",
        "device": DEVICE, "package": PACKAGE, "speed_grade": SPEED_GRADE,
        "clock_constraint_mhz": args.freq, "seed": args.seed,
        "constraints": str(LPF.relative_to(ROOT)),
        "physical_pin_map": {
            "clk_25mhz": "G2 / 25 MHz",
            "uart_tx": "L4 / FTDI RXD",
            "uart_rx": "M1 / FTDI TXD",
            "reset_button": "R1 / FIRE1 active-high",
            "led": ["B2", "C2", "C1", "D2", "D1", "E2", "E1", "H3"],
        },
        "environment": {"python": platform.python_version()},
        "commands": {}, "timings_seconds": {},
        "physical_board_programmed": False,
        "silicon_validated": False,
    }
    try:
        yosys = shutil.which("yosys") or "yosys"
        nextpnr = shutil.which("nextpnr-ecp5") or "nextpnr-ecp5"
        ecppack = shutil.which("ecppack") or "ecppack"
        report["environment"].update({
            "yosys": version(yosys),
            "nextpnr_ecp5": version(nextpnr),
            "ecppack": version(ecppack),
        })

        from orcus.dadda_pipeline import generate_dadda_pipelined
        cores = [generate_dadda_pipelined(width) for width in (4, 8, 16, 32)]
        core_path = out / "dadda_cores_4_8_16_32.sv"
        core_path.write_text("\n".join(core.source for core in cores) + "\n")
        (out / "dadda_core_manifest.json").write_text(json.dumps({
            "included_modules": [f"orcus_dadda_pipelined_{core.lanes}" for core in cores],
            "selected_geometry": next(core.manifest for core in cores if core.lanes == 8),
        }, indent=2, sort_keys=True) + "\n")

        source_dir = out / "source"
        source_dir.mkdir(exist_ok=True)
        for source in RTL + [LPF]:
            destination = source_dir / source.relative_to(ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)

        netlist = out / "synth.json"
        synth_log = out / "yosys-synth.log"
        route_log = out / "nextpnr.log"
        route_report = out / "nextpnr-report.json"
        config = out / "routed.config"
        bitstream = out / "orcus_ulx3s_85f.bit"
        synth_script = (
            "read_verilog -sv -D SYNTHESIS " +
            " ".join(f'"{path}"' for path in RTL + [core_path]) + "; " +
            "hierarchy -check -top orcus_ulx3s_top; " +
            f'synth_ecp5 -top orcus_ulx3s_top -json "{netlist}"; stat; check'
        )
        report["commands"]["yosys"] = [yosys, "-p", synth_script]
        report["timings_seconds"]["yosys_synthesis"] = run(
            [yosys, "-p", synth_script], synth_log, args.timeout
        )
        mapped = json.loads(netlist.read_text())
        cells = count_cells(mapped)
        report["yosys_mapped"] = {
            "dp16kd": cells.get("DP16KD", 0),
            "lut4": cells.get("LUT4", 0),
            "trellis_ff": cells.get("TRELLIS_FF", 0),
            "cell_inventory": cells,
        }
        if cells.get("DP16KD", 0) != EXPECTED_DP16KD:
            raise AssertionError(f"Yosys DP16KD={cells.get('DP16KD',0)}; expected {EXPECTED_DP16KD}")

        route_cmd = [
            nextpnr, "--85k", "--package", PACKAGE, "--speed", str(SPEED_GRADE),
            "--freq", str(args.freq), "--seed", str(args.seed),
            "--json", str(netlist), "--lpf", str(LPF),
            "--textcfg", str(config), "--report", str(route_report),
            "--detailed-timing-report",
        ]
        report["commands"]["nextpnr"] = route_cmd
        report["timings_seconds"]["nextpnr_place_and_route"] = run(
            route_cmd, route_log, args.timeout
        )
        pnr = json.loads(route_report.read_text())
        fmax = pnr.get("fmax", {})
        clock = fmax.get("clk_25mhz") or (next(iter(fmax.values())) if len(fmax) == 1 else None)
        if not isinstance(clock, dict):
            raise ValueError(f"nextpnr did not report one 25 MHz clock domain: {fmax}")
        achieved = float(clock["achieved"])
        post_dp = utilization(pnr, "DP16KD")
        if post_dp != EXPECTED_DP16KD:
            raise AssertionError(f"post-route DP16KD={post_dp}; expected {EXPECTED_DP16KD}")
        report["nextpnr_post_route"] = {
            "trellis_comb": utilization(pnr, "TRELLIS_COMB"),
            "trellis_ff": utilization(pnr, "TRELLIS_FF"),
            "dp16kd": post_dp,
            "achieved_fmax_mhz": achieved,
            "constraint_mhz": float(clock["constraint"]),
            "timing_met": achieved >= args.freq,
            "period_ns": 1000.0 / achieved,
            "external_io_constraints": "all top-level ports constrained by ULX3S v2/v3 LPF",
        }
        if achieved < args.freq:
            raise AssertionError(f"post-route Fmax {achieved:.6f} MHz < {args.freq:.3f} MHz")

        pack_cmd = [ecppack, "--compress", str(config), str(bitstream)]
        report["commands"]["ecppack"] = pack_cmd
        report["timings_seconds"]["ecppack"] = run(
            pack_cmd, out / "ecppack.log", args.timeout
        )
        if not bitstream.is_file() or bitstream.stat().st_size == 0:
            raise AssertionError("ecppack did not produce a nonempty bitstream")
        report["bitstream"] = {
            "path": bitstream.name,
            "size_bytes": bitstream.stat().st_size,
            "sha256": sha256(bitstream),
            "board_programmed": False,
        }
        report["status"] = "PASS"
        (out / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")

        evidence_files = sorted(
            path for path in out.rglob("*")
            if path.is_file() and path.name not in {"manifest.json", "manifest.sha256"}
        )
        manifest = {
            "schema": "orcus-m9-evidence-manifest-v1",
            "source_commit": args.source_commit,
            "board": report["board"], "device": DEVICE, "package": PACKAGE,
            "speed_grade": SPEED_GRADE,
            "physical_board_programmed": False,
            "silicon_validated": False,
            "files": [{"path": str(path.relative_to(out)), "size_bytes": path.stat().st_size,
                       "sha256": sha256(path)} for path in evidence_files],
        }
        manifest_path = out / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        (out / "manifest.sha256").write_text(sha256(manifest_path) + "  manifest.json\n")
        print(json.dumps(report, indent=2, sort_keys=True))
        print(f"MANIFEST_SHA256={sha256(manifest_path)}")
        return 0
    except Exception as exc:
        report["status"] = "FAILED"
        report["error"] = f"{type(exc).__name__}: {exc}"
        (out / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(json.dumps(report, indent=2, sort_keys=True), file=sys.stderr)
        raise


if __name__ == "__main__":
    raise SystemExit(main())

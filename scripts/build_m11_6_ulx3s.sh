#!/usr/bin/env bash
# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Source-to-bitstream only. Does not flash or validate a physical board.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
OUT="${OUT_DIR:-build/m11_6_ulx3s}"
mkdir -p "$OUT/sub"
for tool in yosys nextpnr-ecp5 ecppack sha256sum; do
  command -v "$tool" >/dev/null 2>&1 || { echo "ERROR: missing tool: $tool" >&2; exit 2; }
done
SOURCES=(
  orcus/rtl/v2/orcus_v2_compute_array.sv orcus/rtl/v2/orcus_v2_sram_kv.sv
  orcus/rtl/v2/orcus_v2_descriptor_queue.sv orcus/rtl/v2/orcus_v2_sequencer.sv
  orcus/rtl/v2/orcus_v2_dma_engine.sv orcus/rtl/v2/orcus_v2_compute_engine.sv
  orcus/rtl/v2/orcus_v2_qk_score_engine.sv orcus/rtl/v2/orcus_v2_vector_units.sv
  orcus/rtl/v2/orcus_v2_vector_wrapper.sv orcus/rtl/v2/orcus_v2_ring_bridge.sv
  orcus/rtl/v2/orcus_v2_ring_sram_stager.sv orcus/rtl/v2/orcus_v2_activation_ring.sv
  orcus/rtl/v2/orcus_v2_kv_engine.sv orcus/rtl/v2/orcus_v2_postprocess_engine.sv
  orcus/rtl/v2/orcus_v2_top.sv orcus/rtl/v2/orcus_v2_ulx3s85f_top.sv
  orcus/rtl/v2/orcus_v2_ulx3s_top.sv
)
for source in "${SOURCES[@]}"; do
  [[ -f "$source" ]] || { echo "ERROR: missing RTL source $source" >&2; exit 2; }
done
echo "Target: ULX3S-85F / LFE5U-85F-6BG381C / CABGA381"
echo "Clock: 25 MHz; FTDI USB-UART RX=M1 TX=L4"
echo "Source revision: $(git rev-parse HEAD 2>/dev/null || echo unknown)"

SUBMODS=(
  orcus_v2_sequencer
  orcus_v2_dma_engine
  orcus_v2_compute_engine
  orcus_v2_qk_score_engine
  orcus_v2_ring_sram_stager
  orcus_v2_ring_bridge
  orcus_v2_vector_wrapper
  orcus_v2_postprocess_engine
  orcus_v2_kv_engine
  orcus_v2_activation_ring
  orcus_v2_sram_kv
)
: > "$OUT/yosys.log"
GATE_SUBS=()
for mod in "${SUBMODS[@]}"; do
  echo "Synthesizing sub-module: $mod" | tee -a "$OUT/yosys.log"
  yosys -Q -p "read_verilog -sv ${SOURCES[*]}; synth_ecp5 -noflatten -top $mod -noiopad -run begin:map_ffs; abc -lut 4; synth_ecp5 -noflatten -top $mod -noiopad -run map_cells:json -json $OUT/sub/${mod}.json; write_verilog -noattr $OUT/sub/${mod}_gate.v" >> "$OUT/yosys.log" 2>&1
  GATE_SUBS+=("$OUT/sub/${mod}_gate.v")
done
echo "Synthesizing sub-module: orcus_v2_top (blackbox engines)" | tee -a "$OUT/yosys.log"
yosys -Q -p "read_verilog -sv ${SOURCES[*]}; hierarchy -top orcus_v2_top; blackbox ${SUBMODS[*]}; synth_ecp5 -noflatten -top orcus_v2_top -noiopad; write_verilog -noattr $OUT/sub/orcus_v2_top_gate.v" >> "$OUT/yosys.log" 2>&1
GATE_SUBS+=("$OUT/sub/orcus_v2_top_gate.v")

echo "Synthesizing sub-module: orcus_v2_ulx3s85f_top (blackbox orcus_v2_top)" | tee -a "$OUT/yosys.log"
yosys -Q -p "read_verilog -sv orcus/rtl/v2/orcus_v2_top.sv orcus/rtl/v2/orcus_v2_ulx3s85f_top.sv; hierarchy -top orcus_v2_ulx3s85f_top; blackbox orcus_v2_top; synth_ecp5 -noflatten -top orcus_v2_ulx3s85f_top -noiopad -run begin:map_ffs; abc -lut 4; synth_ecp5 -noflatten -top orcus_v2_ulx3s85f_top -noiopad -run map_cells:json -json $OUT/sub/orcus_v2_ulx3s85f_top.json; write_verilog -noattr $OUT/sub/orcus_v2_ulx3s85f_top_gate.v" >> "$OUT/yosys.log" 2>&1
GATE_SUBS+=("$OUT/sub/orcus_v2_ulx3s85f_top_gate.v")

echo "Linking top: orcus_v2_ulx3s_top" | tee -a "$OUT/yosys.log"
yosys -Q -p "read_verilog ${GATE_SUBS[*]}; read_verilog -sv orcus/rtl/v2/orcus_v2_ulx3s_top.sv; hierarchy -top orcus_v2_ulx3s_top; proc; opt_clean; check; write_json $OUT/orcus.json" >> "$OUT/yosys.log" 2>&1

nextpnr-ecp5 --85k --package CABGA381 --speed 6 --freq 25 --json "$OUT/orcus.json" \
  --lpf boards/ulx3s/ulx3s_v20.lpf --textcfg "$OUT/orcus.config" \
  --report "$OUT/nextpnr-report.json" 2>&1 | tee "$OUT/nextpnr.log"
ecppack --compress --input "$OUT/orcus.config" --bit "$OUT/orcus.bit" 2>&1 | tee "$OUT/ecppack.log"
sha256sum "${SOURCES[@]}" boards/ulx3s/ulx3s_v20.lpf "$OUT/orcus.bit" > "$OUT/SHA256SUMS"
cat > "$OUT/BUILD_MANIFEST.txt" <<MANIFEST
target=LFE5U-85F-6BG381C
package=CABGA381
speed_grade=6
top=orcus_v2_ulx3s_top
clock_constraint_mhz=25
uart_rx_site=M1
uart_tx_site=L4
yosys=$(yosys -V)
nextpnr=$(nextpnr-ecp5 --version 2>&1 | head -n 1)
bitstream_sha256=$(sha256sum "$OUT/orcus.bit" | awk '{print $1}')
physical_board_programmed=false
evidence_class=SOURCE_BUILD_ONLY
MANIFEST
echo "Bitstream and manifest written to $OUT"

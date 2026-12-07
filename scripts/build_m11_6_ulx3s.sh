#!/usr/bin/env bash
# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Source-to-bitstream only. Does not flash or validate a physical board.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
OUT="${OUT_DIR:-build/m11_6_ulx3s}"
mkdir -p "$OUT"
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
yosys -Q -p "read_verilog -sv ${SOURCES[*]}; synth_ecp5 -top orcus_v2_ulx3s_top -json $OUT/orcus.json" | tee "$OUT/yosys.log"
nextpnr-ecp5 --85k --package CABGA381 --speed 6 --freq 25 --json "$OUT/orcus.json" \
  --lpf boards/ulx3s/ulx3s_v20.lpf --textcfg "$OUT/orcus.config" \
  --report "$OUT/nextpnr-report.json" 2>&1 | tee "$OUT/nextpnr.log"
ecppack --compress --input "$OUT/orcus.config" --bit "$OUT/orcus.bit" 2>&1 | tee "$OUT/ecppack.log"
sha256sum "${SOURCES[@]}" boards/ulx3s/ulx3s_v20.lpf "$OUT/orcus.bit" > "$OUT/SHA256SUMS"
cat > "$OUT/BUILD_MANIFEST.txt" <<EOF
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
EOF
echo "Bitstream and manifest written to $OUT"

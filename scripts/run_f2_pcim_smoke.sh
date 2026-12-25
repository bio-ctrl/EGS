#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RTL="$ROOT/orcus/rtl/v2"
TB="$ROOT/tests/rtl/orcus_v2_pcim_dma_bridge_tb.sv"
OUT="${TMPDIR:-/tmp}/orcus_v2_pcim_dma_bridge_tb.vvp"

for tool in iverilog vvp; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "ERROR: required local tool '$tool' is not installed." >&2
    echo "Install Icarus Verilog, then rerun: $0" >&2
    exit 127
  fi
done

iverilog -g2012 -Wall -s orcus_v2_pcim_dma_bridge_tb \
  -o "$OUT" \
  "$RTL/orcus_v2_pcim_dma_bridge.sv" \
  "$RTL/orcus_v2_dma_engine.sv" \
  "$TB"

vvp "$OUT"

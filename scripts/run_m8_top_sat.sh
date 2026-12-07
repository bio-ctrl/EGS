#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RTL="$ROOT/orcus/rtl/v2"
FORMAL="$ROOT/formal"

RTL_SOURCES=(
  "$RTL/orcus_v2_compute_array.sv"
  "$RTL/orcus_v2_descriptor_queue.sv"
  "$RTL/orcus_v2_sequencer.sv"
  "$RTL/orcus_v2_dma_engine.sv"
  "$RTL/orcus_v2_compute_engine.sv"
  "$RTL/orcus_v2_qk_score_engine.sv"
  "$RTL/orcus_v2_vector_units.sv"
  "$RTL/orcus_v2_vector_wrapper.sv"
  "$RTL/orcus_v2_ring_bridge.sv"
  "$RTL/orcus_v2_ring_sram_stager.sv"
  "$RTL/orcus_v2_activation_ring.sv"
  "$RTL/orcus_v2_kv_engine.sv"
  "$RTL/orcus_v2_postprocess_engine.sv"
  "$RTL/orcus_v2_top.sv"
)

command -v yosys >/dev/null 2>&1 || {
  echo "ERROR: yosys is required for the bounded M8 top-level SAT check" >&2
  exit 127
}

yosys -Q -p "read_verilog -formal -sv ${RTL_SOURCES[*]} $FORMAL/orcus_v2_m8_sat_sram_stub.sv $FORMAL/orcus_v2_m8_stream_sat.sv; prep -top orcus_v2_m8_stream_sat -flatten; memory_map; opt_clean; sat -seq 12 -prove-asserts -verify -set-init-zero"

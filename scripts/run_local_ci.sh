#!/usr/bin/env bash
# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Run inside the EGS Codespace; this script never invokes GitHub Actions.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

LOG_DIR="${TMPDIR:-/tmp}/egs-orcus-local-ci"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/run-$(date -u +%Y%m%dT%H%M%SZ).log"
exec > >(tee "$LOG_FILE") 2>&1

START_EPOCH="$(date +%s)"
PASS=0
FAIL=0
SKIP=0
FAILED_STEPS=()

run_step() {
  local name="$1"; shift
  printf '\n===== STEP: %s =====\n' "$name"
  if "$@"; then
    PASS=$((PASS + 1))
    printf 'RESULT: PASS — %s\n' "$name"
  else
    local rc=$?
    FAIL=$((FAIL + 1))
    FAILED_STEPS+=("$name (exit $rc)")
    printf 'RESULT: FAIL — %s (exit %s)\n' "$name" "$rc"
  fi
}

required_tools=(python3 iverilog vvp yosys)
optional_board_tools=(nextpnr-ecp5 ecppack openFPGALoader)
missing=()
for tool in "${required_tools[@]}"; do
  command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if (("${#missing[@]}" > 0)); then
  printf 'ERROR: missing required tools: %s\n' "${missing[*]}"
  printf 'Rebuild the Codespace or run the documented postCreateCommand.\n'
  exit 2
fi

printf 'EGS ORCUS local validation\n'
printf 'Commit: '; git rev-parse HEAD 2>/dev/null || printf 'unknown (source archive)\n'
printf 'Python: '; python3 --version
printf 'Icarus: '; iverilog -V 2>&1 | sed -n '1p'
printf 'Yosys: '; yosys -V
for tool in "${optional_board_tools[@]}"; do
  if command -v "$tool" >/dev/null 2>&1; then
    printf 'BOARD TOOL AVAILABLE: %s -> %s\n' "$tool" "$(command -v "$tool")"
  else
    printf 'BOARD TOOL MISSING: %s (board build remains unavailable)\n' "$tool"
    SKIP=$((SKIP + 1))
  fi
done

run_step "Python compileall" python3 -m compileall -q orcus tests
run_step "M11 accumulator bounded-width Yosys SAT" yosys -Q -p "read_verilog -formal -sv formal/orcus_v2_accumulator_bounds.sv; prep -top orcus_v2_accumulator_bounds; sat -prove proof_ok 1 -verify"
run_step "Rev 1.5.3 ring-stager bounded address Yosys SAT" yosys -Q -p "read_verilog -formal -sv formal/orcus_v2_ring_stager_bounds.sv; prep -top orcus_v2_ring_stager_bounds; sat -prove proof_ok 1 -verify"
run_step "Rev 1.5.3 ring-to-Bank-1 SRAM Icarus regression" python3 -m unittest discover -s tests -p 'test_orcus_v2_ring_sram_stager.py' -v
run_step "Rev 1.5.3 golden layer-chain and traffic-ledger tests" python3 -m unittest discover -s tests -p 'test_orcus_v2_golden.py' -v
run_step "Rev 1.5.3 M5.3/M6 descriptor compiler and top-level chained Icarus regressions" python3 -m unittest discover -s tests -p 'test_orcus_v2_*layer_chain*.py' -v
run_step "M8 local Bank-2/Bank-3 KV golden matrix (seq 10/64/256)" python3 -m unittest discover -s tests -p 'test_orcus_v2_m8_local_kv.py' -v
run_step "Rev 1.5.4 input ingress and multi-head context descriptor contract" python3 -m unittest discover -s tests -p 'test_orcus_v2_rev154_contract.py' -v
run_step "Rev 1.5.5 standalone Bank-1 INT4 feature assembly Icarus regression" python3 -m unittest discover -s tests -p 'test_orcus_v2_int4_assembler.py' -v
run_step "Rev 1.5.6 causal all-valid in-place SOFTMAX golden/descriptor regression" python3 -m unittest discover -s tests -p 'test_orcus_v2_softmax_reuse.py' -v
run_step "Rev 1.5.6 causal all-valid in-place SOFTMAX seq-256 Icarus regression" python3 -m unittest discover -s tests -p 'test_orcus_v2_vector_wrapper.py' -v
run_step "Rev 1.5.7 QK-to-SOFTMAX ready/valid stream and backpressure regressions" python3 -m unittest discover -s tests -p 'test_orcus_v2_qk_softmax_stream.py' -v
run_step "M8 Rev 1.5.7 descriptor compiler and 1-KiB liveness proof" python3 -m unittest discover -s tests -p 'test_orcus_v2_m8_compiler.py' -v
run_step "M8 closed-loop top-level seq-10/64/256 zero-spill Icarus matrix" python3 -m unittest discover -s tests -p 'test_orcus_v2_m8_top_matrix.py' -v
run_step "M8 integrated top-level bounded Yosys SAT invariants" bash scripts/run_m8_top_sat.sh
run_step "M11.6 cloud benchmark receipt evidence tests" python3 -m unittest discover -s tests -p 'test_orcus_m11_6_cloud_fpga.py' -v
run_step "M11.6 ULX3S and cloud wrapper source syntax" bash -c "bash -n scripts/build_m11_6_ulx3s.sh && python3 -m py_compile scripts/orcus_m11_6_uart_inference.py scripts/verify_ulx3s_live.py benchmarks/orcus_m11_6_cloud_fpga.py benchmarks/orcus_v2_fpga_benchmark.py"
run_step "All M10 unit tests" python3 -m unittest discover -s tests -p 'test_m10*.py' -v
run_step "All ORCUS v2 golden and RTL tests (includes direct and top-level QK 256-key tests)" python3 -m unittest discover -s tests -p 'test_orcus_v2*.py' -v

printf '\n===== RECEIPT EXTRACTION =====\n'
if grep -E 'QK_SCORE_CYCLES|QK_TOP_CYCLES|PASS Rev 1\.5\.2 QK_SCORE' "$LOG_FILE"; then
  :
else
  printf 'No QK cycle receipt lines were emitted; inspect test output before accepting the run.\n'
fi

ELAPSED=$(( $(date +%s) - START_EPOCH ))
printf '\n========== EGS ORCUS LOCAL CI SUMMARY ==========\n'
printf 'PASS: %s\nFAIL: %s\nSKIPPED OPTIONAL BOARD TOOLS: %s\nELAPSED_SECONDS: %s\n' "$PASS" "$FAIL" "$SKIP" "$ELAPSED"
printf 'LOG: %s\n' "$LOG_FILE"
if (("${#FAILED_STEPS[@]}" > 0)); then
  printf 'FAILED STEPS:\n'
  printf ' - %s\n' "${FAILED_STEPS[@]}"
  printf 'OVERALL: FAIL\n'
  exit 1
fi
printf 'OVERALL: PASS (simulation/formal/synthesis tests above only; not physical-board validation)\n'

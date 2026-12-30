# PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
# Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
# No open-source or public redistribution license is granted. All rights reserved.
"""Yosys generic synthesis checks for Rev 1.5 post-process and Bank-3 SRAM RTL."""
from __future__ import annotations
import re

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "orcus" / "rtl" / "v2"


@unittest.skipUnless(shutil.which("yosys"), "Yosys is required")
class OrcusV2PostprocessSynthesisTests(unittest.TestCase):
    def _synthesize(self, source: Path, top: str):
        script = (
            f"read_verilog -sv {source}; "
            f"hierarchy -check -top {top}; "
            "proc; opt; check; "
            f"synth -top {top}; check; stat"
        )
        result = subprocess.run(
            ["yosys", "-Q", "-p", script],
            cwd=ROOT, text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue("Number of cells" in result.stdout or re.search(r"\b[1-9]\d*\s+cells\b", result.stdout), result.stdout)

    def test_postprocess_execution_engine_is_yosys_synthesizable(self):
        self._synthesize(RTL / "orcus_v2_postprocess_engine.sv",
                         "orcus_v2_postprocess_engine")

    def test_four_bank_sram_with_64bit_vrow_port_is_yosys_synthesizable(self):
        self._synthesize(RTL / "orcus_v2_sram_kv.sv", "orcus_v2_sram_kv")

    def test_qk_score_execution_engine_is_yosys_synthesizable(self):
        self._synthesize(RTL / "orcus_v2_qk_score_engine.sv",
                         "orcus_v2_qk_score_engine")


if __name__ == "__main__":
    unittest.main()

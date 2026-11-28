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
# Running this file directly sets sys.path[0] to benchmarks/, not the repo
# root. Add ROOT explicitly so the generator package is importable in CI.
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

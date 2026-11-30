import unittest

from benchmarks.fpga_ecp5_inference_tile import (
    DEVICE, LANES, RUN267, build_low_io_wrapper, critical_path_metrics,
    render_markdown,
)


class InferenceTileECP5Tests(unittest.TestCase):
    def test_all_supported_geometries_and_immutable_baseline(self):
        self.assertEqual(LANES, (4, 8, 16, 32))
        self.assertEqual(DEVICE, "LFE5U-85F-6BG381C")
        self.assertEqual([RUN267[n]["fmax_mhz"] for n in LANES],
                         [335.9086, 313.2832, 313.6763, 324.1491])
        self.assertEqual([RUN267[n]["lut4"] for n in LANES], [186, 393, 799, 1655])
        self.assertEqual([RUN267[n]["trellis_ff"] for n in LANES],
                         [259, 568, 1193, 2012])

    def test_wrapper_instantiates_complete_tile_with_low_io(self):
        for lanes in LANES:
            with self.subTest(lanes=lanes):
                source = build_low_io_wrapper(lanes)
                self.assertIn(f"module orcus_inference_tile_ecp5_top_{lanes}", source)
                self.assertIn("orcus_inference_tile #(.LANES(LANES))", source)
                self.assertIn(".a_wdata(a_pattern)", source)
                self.assertIn(".b_wdata(b_pattern)", source)
                self.assertIn(".result_data(result_data)", source)
                self.assertIn("output wire status", source)
                self.assertIn(".k_length(K_WIDTH'd1)", source)

    def test_critical_path_components_are_summed_by_type(self):
        report = {"critical_paths": [{
            "from": "clock",
            "path": [
                {"type": "clk-to-q", "delay": 0.5},
                {"type": "routing", "delay": 1.25},
                {"type": "logic", "delay": 2.0},
                {"type": "routing", "delay": 0.75},
            ],
        }]}
        path = critical_path_metrics(report)
        self.assertAlmostEqual(path["clk-to-q"], 0.5)
        self.assertAlmostEqual(path["routing"], 2.0)
        self.assertAlmostEqual(path["logic"], 2.0)
        self.assertAlmostEqual(path["total_delay_ns"], 4.5)

    def test_markdown_report_labels_baseline_and_io_limitation(self):
        report = {
            "source_commit": "abc123",
            "target": {"clock_target_mhz": 100.0, "seed": 1},
            "matrix": [{
                "lanes": 4,
                "yosys_mapped": {"lut4": 10},
                "nextpnr_post_route": {
                    "trellis_comb": 12, "trellis_ff": 20, "dp16kd": 2,
                    "achieved_fmax_mhz": 120.0, "timing_met": True,
                    "critical_path": {"logic": 1.0, "routing": 1.0,
                                      "clk-to-q": 0.5, "total_delay_ns": 2.5},
                },
                "delta_vs_run267": {"fmax_percent": -64.27},
            }],
        }
        rendered = render_markdown(report)
        self.assertIn("Run #267 Dadda-only baseline", rendered)
        self.assertIn("unconstrained", rendered)
        self.assertIn("TRELLIS_COMB", rendered)
        self.assertIn("120.0000", rendered)


if __name__ == "__main__":
    unittest.main()

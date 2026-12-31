import unittest

from orcus.energy_rules import (
    DysfunctionRule, SensorDriftRule, evaluate_configured_rules,
    parse_rule_configuration,
)


class EnergyRuleTests(unittest.TestCase):
    def test_dysfunction_rule_emits_one_candidate_after_consecutive_match(self):
        rules, drift = parse_rule_configuration({
            "dysfunction_rules": [{
                "rule_id": "high-torque-low-rop",
                "description": "Synthetic high torque / low ROP pattern",
                "conditions": {"torque": {"min": 35}, "rate_of_penetration": {"max": 5}},
                "min_consecutive_samples": 2,
            }]
        })
        rows = [
            {"torque": 38, "rate_of_penetration": 4},
            {"torque": 40, "rate_of_penetration": 3},
            {"torque": 42, "rate_of_penetration": 2},
            {"torque": 20, "rate_of_penetration": 8},
        ]
        result = evaluate_configured_rules(rows, rules, drift)
        self.assertEqual(len(result["dysfunction_findings"]), 1)
        self.assertEqual(result["dysfunction_findings"][0]["row"], 2)
        self.assertEqual(result["dysfunction_findings"][0]["code"], "DRILLING_DYSFUNCTION_CANDIDATE")

    def test_sensor_drift_uses_wall_clock_linear_slope_and_one_transition_flag(self):
        drift = [SensorDriftRule(
            rule_id="pressure-trend", channel="standpipe_pressure",
            window_samples=3, max_abs_slope_per_second=0.5, unit_label="MPa",
        )]
        rows = [
            {"timestamp": f"2026-12-30T00:00:0{i}Z", "standpipe_pressure": 10 + i}
            for i in range(4)
        ]
        result = evaluate_configured_rules(rows, (), drift)
        self.assertEqual(len(result["sensor_drift_findings"]), 1)
        self.assertAlmostEqual(result["sensor_drift_findings"][0]["slope_per_second"], 1.0)
        self.assertEqual(result["rule_status"]["sensor_drift_rules"][0]["status"], "evaluated")

    def test_drift_skips_depth_index_data_without_timestamp(self):
        drift = [SensorDriftRule(
            rule_id="rpm-drift", channel="rotary_rpm",
            window_samples=3, max_abs_slope_per_second=0.5,
        )]
        rows = [{"timestamp": "", "rotary_rpm": 90 + i} for i in range(4)]
        result = evaluate_configured_rules(rows, (), drift)
        self.assertEqual(result["sensor_drift_findings"], [])
        self.assertEqual(
            result["rule_status"]["sensor_drift_rules"][0]["status"],
            "skipped_no_wall_clock_time_basis",
        )

    def test_invalid_channel_or_threshold_is_rejected(self):
        with self.assertRaises(ValueError):
            DysfunctionRule("bad", {"actuator": {"min": 1}})
        with self.assertRaises(ValueError):
            SensorDriftRule("bad", "rpm", 2, 0.0)


if __name__ == "__main__":
    unittest.main()

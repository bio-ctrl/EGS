import json
import tempfile
import unittest
from pathlib import Path

from orcus.energy_batch import run_batch


CSV = (
    "timestamp,hookload,weight_on_bit,rotary_rpm,standpipe_pressure,torque,rate_of_penetration\n"
    "2026-12-30T00:00:00Z,300,60,90,10,40,4\n"
    "2026-12-30T00:00:01Z,301,61,91,11,41,3\n"
    "2026-12-30T00:00:02Z,302,62,92,12,42,2\n"
)


class EnergyBatchTests(unittest.TestCase):
    def test_multi_well_fleet_aggregation_and_hash_are_deterministic(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a.csv").write_text(CSV, encoding="utf-8")
            (root / "b.csv").write_text(
                CSV.replace("40,4", "20,10").replace("41,3", "21,9").replace("42,2", "22,8"),
                encoding="utf-8",
            )
            manifest = {
                "schema_version": "egs.energy.batch.v1",
                "policy": {
                    "dysfunction_rules": [{
                        "rule_id": "high-torque-low-rop",
                        "conditions": {"torque": {"min": 35}, "rate_of_penetration": {"max": 5}},
                        "min_consecutive_samples": 2,
                    }],
                    "sensor_drift_rules": [{
                        "rule_id": "pressure-drift",
                        "channel": "standpipe_pressure",
                        "window_samples": 3,
                        "max_abs_slope_per_second": 0.5,
                        "unit_label": "MPa",
                    }],
                },
                "runs": [
                    {"well_id": "PERMIAN-02", "run_id": "RUN-02", "path": "b.csv"},
                    {"well_id": "PERMIAN-01", "run_id": "RUN-01", "path": "a.csv"},
                    {"well_id": "PERMIAN-01", "run_id": "RUN-02", "path": "a.csv"},
                ],
            }
            manifest_path = root / "batch.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            first = run_batch(manifest_path)
            second = run_batch(manifest_path)
        self.assertEqual(first["receipt_sha256"], second["receipt_sha256"])
        self.assertEqual(first["fleet"]["well_count"], 2)
        self.assertEqual(first["fleet"]["run_count"], 3)
        self.assertEqual(first["fleet"]["sample_count"], 9)
        self.assertEqual(first["fleet"]["dysfunction_candidate_count"], 2)
        self.assertEqual(first["fleet"]["sensor_drift_candidate_count"], 3)
        self.assertEqual([item["well_id"] for item in first["wells"]], ["PERMIAN-01", "PERMIAN-02"])
        self.assertTrue(all(len(item["receipt_sha256"]) == 64 for item in first["runs"]))

    def test_duplicate_well_run_pair_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a.csv").write_text(CSV, encoding="utf-8")
            manifest = {
                "runs": [
                    {"well_id": "A", "run_id": "1", "path": "a.csv"},
                    {"well_id": "A", "run_id": "1", "path": "a.csv"},
                ]
            }
            path = root / "batch.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate"):
                run_batch(path)

    def test_network_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "batch.json"
            path.write_text(json.dumps({
                "runs": [{"well_id": "A", "run_id": "1", "path": "https://example.invalid/log.csv"}]
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "local paths"):
                run_batch(path)


if __name__ == "__main__":
    unittest.main()

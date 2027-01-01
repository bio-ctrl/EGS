import json
import tempfile
import unittest
from pathlib import Path

from benchmarks.energy_fleet_benchmark import run_fleet_benchmark


CSV = (
    "timestamp,hookload,weight_on_bit,rotary_rpm,standpipe_pressure,torque,rate_of_penetration\n"
    "2026-12-31T00:00:00Z,300,60,90,12,40,4\n"
    "2026-12-31T00:00:01Z,301,61,91,12.1,41,3\n"
)

JSON_ROWS = {
    "samples": [
        {
            "timestamp": "2026-12-31T00:00:00Z",
            "hookload": 310,
            "weight_on_bit": 62,
            "rotary_rpm": 92,
            "standpipe_pressure": 13,
            "torque": 42,
            "rate_of_penetration": 8,
        },
        {
            "timestamp": "2026-12-31T00:00:01Z",
            "hookload": 311,
            "weight_on_bit": 63,
            "rotary_rpm": 93,
            "standpipe_pressure": 13.1,
            "torque": 43,
            "rate_of_penetration": 7,
        },
    ]
}

WITSML = {
    "logData": {
        "mnemonicList": "timestamp,hookload,weight_on_bit,rotary_rpm,standpipe_pressure,torque,rate_of_penetration",
        "data": [
            "2026-12-31T00:00:00Z,320,64,94,14,44,6",
            "2026-12-31T00:00:01Z,321,65,95,14.1,45,5",
        ],
    }
}

LAS20_PSI_NON_MONOTONIC = """~Version Information
VERS. 2.0
WRAP. NO
~Well Information
WELL. SYNTHETIC WELL TWO
UWI. SYNTH-002
NULL. -999.25
~Curve Information
DEPT.M : Measured depth
HKLD.KN : Hookload
WOB.KN : Weight on bit
RPM.RPM : Rotary speed
SPPA.PSI : Standpipe pressure
TORQ.KN.M : Surface torque
ROP.M/H : Rate of penetration
~ASCII Log Data
1000.0 330 66 96 1500 46 8
999.5 331 67 97 1501 47 7
"""

LAS30 = """~Version
VERS. 3.0
WRAP. NO
~Well
WELL. SYNTHETIC LAS THREE
UWI. SYNTH-003
DLM.COMMA : Comma-delimited data
NULL. -999.25
~Log_Definition[1]
DEPT.M
HKLD.KN
WOB.KN
RPM.RPM
SPPA.MPA
TORQ.KN.M
ROP.M/H
~Log_Data[1] | Log_Definition[1]
2000,340,68,98,15,48,9
2001,341,69,99,15.1,49,8
"""


class EnergyFleetBenchmarkTests(unittest.TestCase):
    def _fixture_manifest(self, root: Path) -> Path:
        (root / "well_a.csv").write_text(CSV, encoding="utf-8")
        (root / "well_a.json").write_text(json.dumps(JSON_ROWS), encoding="utf-8")
        (root / "well_b_witsml.json").write_text(json.dumps(WITSML), encoding="utf-8")
        (root / "well_b.las").write_text(LAS20_PSI_NON_MONOTONIC, encoding="utf-8")
        (root / "well_c.las").write_text(LAS30, encoding="utf-8")
        manifest = {
            "schema_version": "egs.energy.batch.v1",
            "runs": [
                {"well_id": "WELL-A", "run_id": "CSV-01", "path": "well_a.csv"},
                {"well_id": "WELL-A", "run_id": "JSON-01", "path": "well_a.json"},
                {"well_id": "WELL-B", "run_id": "WITSML-01", "path": "well_b_witsml.json"},
                {"well_id": "WELL-B", "run_id": "LAS20-01", "path": "well_b.las"},
                {"well_id": "WELL-C", "run_id": "LAS30-01", "path": "well_c.las"},
            ],
        }
        path = root / "fleet_manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return path

    def test_mixed_format_fleet_summary_and_deterministic_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = self._fixture_manifest(Path(directory))
            first = run_fleet_benchmark(manifest)
            second = run_fleet_benchmark(manifest)

        self.assertEqual(first["fleet"]["well_count"], 3)
        self.assertEqual(first["fleet"]["run_count"], 5)
        self.assertEqual(first["fleet"]["sample_count"], 10)
        self.assertEqual(first["provenance_manifest_sha256"], second["provenance_manifest_sha256"])
        self.assertEqual(first["receipt_sha256"], first["provenance_manifest_sha256"])
        self.assertEqual(
            {item["source_format"] for item in first["runs"]},
            {"CSV", "JSON", "WITSML_LOGDATA", "LAS_2.0", "LAS_3.0"},
        )
        self.assertEqual(
            [item["well_id"] for item in first["wells"]],
            ["WELL-A", "WELL-B", "WELL-C"],
        )
        self.assertEqual(
            first["fleet"]["host_cpu_latency_ms"]["sample_count"],
            first["fleet"]["sample_count"],
        )
        latency = first["fleet"]["host_cpu_latency_ms"]
        self.assertGreaterEqual(latency["p50"], 0)
        self.assertGreaterEqual(latency["p95"], latency["p50"])
        self.assertGreaterEqual(latency["p99"], latency["p95"])
        self.assertEqual(first["control_interfaces"], [])
        self.assertEqual(first["evidence_class"], "OFFLINE_SOFTWARE_FLEET_BENCHMARK")
        print(f"fleet_provenance_sha256={first['provenance_manifest_sha256']}")

    def test_mixed_unit_las_csv_and_non_monotonic_index_are_not_misread_as_time(self):
        with tempfile.TemporaryDirectory() as directory:
            result = run_fleet_benchmark(self._fixture_manifest(Path(directory)))
        las_run = next(item for item in result["runs"] if item["run_id"] == "LAS20-01")
        self.assertEqual(las_run["source_format"], "LAS_2.0")
        self.assertEqual(las_run["timestamp_basis"], "index_only")
        self.assertEqual(las_run["sample_count"], 2)
        self.assertNotIn("INVALID_TIMESTAMP", las_run["continuity_counts"])
        self.assertNotIn("OUT_OF_ORDER", las_run["continuity_counts"])
        # LAS pressure is PSI; the built-in MPa envelope must not be applied.
        self.assertNotIn("OUTSIDE_CONFIGURED_ENVELOPE", las_run["anomaly_counts"])
        self.assertEqual(las_run["host_cpu_latency_ms"]["sample_count"], 2)

    def test_malformed_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad_manifest.json"
            path.write_text(json.dumps({"schema_version": "wrong", "runs": []}), encoding="utf-8")
            with self.assertRaises(ValueError):
                run_fleet_benchmark(path)

    def test_network_manifest_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad_manifest.json"
            path.write_text(json.dumps({
                "runs": [{"well_id": "A", "run_id": "1", "path": "https://example.invalid/log.csv"}]
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "local paths"):
                run_fleet_benchmark(path)


if __name__ == "__main__":
    unittest.main()

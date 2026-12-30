import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from orcus.energy_benchmark import (
    CHANNELS,
    DEFAULT_ENVELOPES,
    _load_envelopes,
    run_benchmark,
)


class EnergyBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, name, content):
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_csv_volve_aliases_and_receipt_metrics(self):
        path = self._write(
            "volve.csv",
            "DateTime,HKLD,WOB,RPM,SPPA,TORQUE,ROP\n"
            "2026-12-30T10:00:00Z,500,100,100,10,25,20\n"
            "2026-12-30T10:00:01Z,550,110,105,11,30,22\n",
        )
        receipt = run_benchmark(path)
        self.assertEqual(receipt["total_samples_processed"], 2)
        self.assertEqual(receipt["evidence_class"], "OFFLINE_SOFTWARE_BENCHMARK")
        self.assertEqual(receipt["mode"], "READ_ONLY_SHADOW_REPLAY")
        self.assertEqual(receipt["control_interfaces"], [])
        self.assertEqual(set(receipt["latency_ms"]), {"method", "p50", "p95", "p99"})
        self.assertGreater(receipt["throughput_samples_per_second"], 0)
        self.assertEqual(receipt["anomaly_flags"], 0)
        self.assertEqual(receipt["input_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(len(receipt["output_sha256"]), 64)
        self.assertEqual(receipt["model"]["feature_order"], list(CHANNELS))

    def test_json_row_records_are_supported(self):
        payload = [{
            "timestamp": "2026-12-30T10:00:00Z",
            "hookload": 300, "weight_on_bit": 60, "rotary_rpm": 90,
            "standpipe_pressure": 12, "torque": 20, "rate_of_penetration": 15,
        }]
        path = self._write("samples.json", json.dumps(payload))
        receipt = run_benchmark(path)
        self.assertEqual(receipt["total_samples_processed"], 1)
        self.assertEqual(receipt["quality_flags"], 0)

    def test_witsml_logdata_mnemonic_rows_are_supported(self):
        payload = {
            "logData": {
                "mnemonicList": "DateTime,HKLD,WOB,RPM,SPPA,TORQUE,ROP",
                "data": [[
                    "2026-12-30T10:00:00Z", "300", "60", "90", "12", "20", "15",
                ]],
            }
        }
        path = self._write("witsml.json", json.dumps(payload))
        receipt = run_benchmark(path)
        self.assertEqual(receipt["total_samples_processed"], 1)
        self.assertEqual(receipt["anomaly_flags"], 0)

    def test_missing_and_out_of_envelope_values_are_flagged(self):
        path = self._write(
            "flags.csv",
            "timestamp,hookload,weight_on_bit,rotary_rpm,standpipe_pressure,torque,rop\n"
            "2026-12-30T10:00:00Z,2500,60,90,12,20,\n",
        )
        receipt = run_benchmark(path, envelopes=DEFAULT_ENVELOPES)
        self.assertEqual(receipt["anomaly_flags"], 1)
        self.assertGreaterEqual(receipt["quality_flags"], 1)
        codes = {item["code"] for item in receipt["flags"]}
        self.assertIn("OUTSIDE_CONFIGURED_ENVELOPE", codes)
        self.assertIn("MISSING_VALUE", codes)

    def test_hashes_are_stable_across_replays(self):
        path = self._write(
            "repeat.csv",
            "timestamp,hookload,weight_on_bit,rotary_rpm,standpipe_pressure,torque,rate_of_penetration\n"
            "2026-12-30T10:00:00Z,400,70,95,14,22,18\n",
        )
        first = run_benchmark(path)
        second = run_benchmark(path)
        self.assertEqual(first["input_sha256"], second["input_sha256"])
        self.assertEqual(first["output_sha256"], second["output_sha256"])
        self.assertEqual(first["total_samples_processed"], second["total_samples_processed"])

    def test_custom_envelope_json_is_loaded(self):
        path = self._write(
            "envelopes.json",
            json.dumps({"hookload": {"min": 10, "max": 500}}),
        )
        result = _load_envelopes(path)
        self.assertEqual(result["hookload"].minimum, 10)
        self.assertEqual(result["hookload"].maximum, 500)


if __name__ == "__main__":
    unittest.main()

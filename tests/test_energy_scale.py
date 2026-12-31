import csv
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from orcus.energy_benchmark import run_benchmark

class EnergyScaleTests(unittest.TestCase):
    def test_synthetic_16384_sample_replay_is_complete_and_deterministic(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"fleet.csv"
            with path.open("w",newline="",encoding="utf-8") as handle:
                writer=csv.writer(handle)
                writer.writerow(("timestamp","hookload","weight_on_bit","rotary_rpm","standpipe_pressure","torque","rate_of_penetration"))
                origin=datetime(2026,12,30,tzinfo=timezone.utc)
                for index in range(16384):
                    timestamp=(origin+timedelta(seconds=index)).strftime("%Y-%m-%dT%H:%M:%SZ")
                    writer.writerow((timestamp,300+index%25,60+index%10,90+index%20,12+index%3,20+index%5,15+index%4))
            first=run_benchmark(path);second=run_benchmark(path)
            self.assertEqual(first["total_samples_processed"],16384)
            self.assertEqual(first["output_sha256"],second["output_sha256"])
            self.assertEqual(first["control_interfaces"],[])
            self.assertGreater(first["throughput_samples_per_second"],0)
            self.assertEqual(first["evidence_class"],"OFFLINE_SOFTWARE_BENCHMARK")

if __name__=="__main__":unittest.main()

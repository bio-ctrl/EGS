import tempfile
import unittest
from pathlib import Path

from orcus.energy_las import parse_las_bytes
from orcus.energy_benchmark import run_benchmark


LAS20 = """~Version Information
VERS. 2.0 : CWLS LOG ASCII STANDARD - VERSION 2.0
WRAP. NO : ONE LINE PER DEPTH STEP
~Well Information
WELL. TEST WELL : Well name
UWI. 12345678901234 : Unique well id
NULL. -999.25 : Null value
~Curve Information
DEPT.M : Measured depth
HKLD.KN : Hookload
WOB.KN : Weight on bit
RPM.RPM : Rotary speed
SPPA.MPA : Standpipe pressure
TORQ.KN.M : Surface torque
ROP.M/H : Rate of penetration
~ASCII Log Data
1000.0 300 60 90 12 20 15
1000.5 301 61 91 12.1 20.5 15.5
1001.0 -999.25 62 92 12.2 21 16
"""

LAS20_WRAPPED = """~V
VERS. 2.0
WRAP. YES
~W
WELL. WRAPPED
NULL. -999.25
~C
DEPT.M
HKLD.KN
WOB.KN
RPM.RPM
SPPA.MPA
TORQ.KN.M
ROP.M/H
~A
1000 300 60 90
12 20 15 1001
301 61 91 12.1
20.5 15.5
"""

LAS30 = """~Version
VERS. 3.0
WRAP. NO
~Well
WELL. LAS30 WELL
UWI. 987654321
NULL. -999.25
~Log_Definition[1]
DEPT.M
HKLD.KN
WOB.KN
RPM.RPM
SPPA.MPA
TORQ.KN.M
ROP.M/H
~Log_Data[1]
2000 400 80 100 15 25 18
2001 401 81 101 15.1 25.1 18.1
"""


LAS30_COMMA = """~Version
VERS. 3.0
WRAP. NO
~Well
WELL. LAS30 COMMA WELL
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
2000,400,80,100,15,25,18
2001,401,81,101,15.1,25.1,18.1
"""


class LasAdapterTests(unittest.TestCase):
    def test_las_20_unwrapped_parses_curves_nulls_and_well_metadata(self):
        rows, metadata = parse_las_bytes(LAS20.encode())
        self.assertEqual(metadata["version"], "2.0")
        self.assertEqual(metadata["well"], "TEST WELL")
        self.assertEqual(metadata["uwi"], "12345678901234")
        self.assertEqual(metadata["index_curve"], "DEPT")
        self.assertEqual(rows[0]["hookload"], 300.0)
        self.assertIsNone(rows[2]["hookload"])
        self.assertEqual(rows[1]["rate_of_penetration"], 15.5)
        self.assertEqual(metadata["timestamp_basis"], "index_only")

    def test_las_20_wrapped_flattens_values_in_curve_order(self):
        rows, metadata = parse_las_bytes(LAS20_WRAPPED.encode())
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["hookload"], 301.0)
        self.assertEqual(rows[1]["rate_of_penetration"], 15.5)

    def test_las_30_log_definition_and_log_data_sections(self):
        rows, metadata = parse_las_bytes(LAS30.encode())
        self.assertEqual(metadata["version"], "3.0")
        self.assertEqual(metadata["data_section"], "log_data[1]")
        self.assertEqual(rows[1]["rotary_rpm"], 101.0)

    def test_las_30_comma_delimiter_and_multiword_well_name(self):
        rows, metadata = parse_las_bytes(LAS30_COMMA.encode())
        self.assertEqual(metadata["well"], "LAS30 COMMA WELL")
        self.assertEqual(rows[0]["hookload"], 400.0)
        self.assertEqual(metadata["index_unit"], "M")

    def test_las_noncanonical_units_do_not_receive_builtin_envelopes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "well_psi.las"
            psi_las = LAS20.replace("SPPA.MPA", "SPPA.PSI").replace("12 20 15", "1500 20 15").replace("12.1 20.5 15.5", "1501 20.5 15.5").replace("12.2 21 16", "1502 21 16")
            path.write_text(psi_las, encoding="utf-8")
            receipt = run_benchmark(path)
        pressure_flags = [
            item for item in receipt["flags"]
            if item["channel"] == "standpipe_pressure" and item["code"] == "OUTSIDE_CONFIGURED_ENVELOPE"
        ]
        self.assertEqual(pressure_flags, [])
        self.assertTrue(receipt["source_metadata"]["unit_warnings"])

    def test_rejects_unsupported_version_and_malformed_data(self):
        invalid = LAS20.replace("VERS. 2.0", "VERS. 4.0")
        with self.assertRaisesRegex(ValueError, "Only LAS 2.0 and LAS 3.0"):
            parse_las_bytes(invalid.encode())
        malformed = LAS20.replace("1000.0 300 60 90 12 20 15", "1000.0 300 60")
        with self.assertRaisesRegex(ValueError, "expected 7"):
            parse_las_bytes(malformed.encode())

    def test_benchmark_ingests_las_without_fabricating_timestamps(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "well.las"
            path.write_text(LAS20, encoding="utf-8")
            receipt = run_benchmark(path)
        self.assertEqual(receipt["total_samples_processed"], 3)
        self.assertEqual(receipt["source_metadata"]["format"], "LAS")
        self.assertEqual(receipt["source_metadata"]["timestamp_basis"], "index_only")
        self.assertEqual(receipt["quality_flags"], 1)  # The intentional LAS NULL hookload is reported.
        self.assertIn("MISSING_VALUE", receipt["flag_counts"])
        self.assertNotIn("INVALID_TIMESTAMP", receipt["flag_counts"])
        self.assertEqual(receipt["control_interfaces"], [])


if __name__ == "__main__":
    unittest.main()

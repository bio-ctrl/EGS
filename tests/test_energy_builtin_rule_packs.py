import json
import tempfile
import unittest
from pathlib import Path

from orcus.builtin_rule_packs import (
    PACK_FILES, list_builtin_rule_packs, load_builtin_rule_pack, rule_pack_to_batch_policy,
)
from orcus.energy_batch import run_batch
from orcus.rule_pack_registry import verify_rule_pack_manifest

CSV_HEADER = (
    "timestamp,hookload,weight_on_bit,rotary_rpm,standpipe_pressure,"
    "torque,rate_of_penetration,packet_sequence\n"
)


def rows_to_csv(rows):
    return CSV_HEADER + "".join(
        ",".join(str(value) for value in row) + "\n" for row in rows
    )


def run_pack_audit(pack_id, rows):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "telemetry.csv").write_text(rows_to_csv(rows), encoding="utf-8")
        pack = load_builtin_rule_pack(pack_id)
        manifest = {
            "schema_version": "egs.energy.batch.v1",
            "runs": [{"well_id": "PERMIAN-SYNTH-01", "run_id": "REPLAY-01", "path": "telemetry.csv"}],
            "policy": rule_pack_to_batch_policy(pack),
        }
        manifest_path = root / "batch.json"
        manifest_path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
        return run_batch(manifest_path), pack


def make_row(second, hookload=300, wob=60, rpm=90, pressure=12,
             torque=20, rop=15, sequence=1):
    return (
        f"2026-12-30T00:00:{second:02d}Z", hookload, wob, rpm,
        pressure, torque, rop, sequence,
    )


class BuiltinRulePackTests(unittest.TestCase):
    def test_all_three_bundled_manifests_verify_and_expose_metadata(self):
        listed = list_builtin_rule_packs()
        self.assertEqual({item["filename"] for item in listed}, set(PACK_FILES.values()))
        self.assertEqual(len(listed), 3)
        for pack_id in PACK_FILES:
            manifest = load_builtin_rule_pack(pack_id)
            self.assertTrue(verify_rule_pack_manifest(manifest)["valid"])
            self.assertEqual(manifest["pack_id"], pack_id)
            self.assertEqual(len(manifest["content_sha256"]), 64)
            self.assertEqual(len(manifest["manifest_sha256"]), 64)
            self.assertIn("units", manifest)
            self.assertIn("rules", manifest)

    def test_continuity_and_sensor_health_pack_flags_all_required_cases(self):
        sequences = [1, 2, 4, 4, 3, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
        pressures = [12, 14, 12, 14, 12, 14, 12, 14, 12, 14, 12, 14, 12, 14, 12]
        rows = [
            make_row(index, pressure=pressures[index], sequence=sequences[index])
            for index in range(len(sequences))
        ]
        receipt, pack = run_pack_audit("permian-continuity-sensor-health", rows)
        flags = receipt["fleet"]["flag_counts"]
        for code in (
            "DROPPED_PACKETS", "DUPLICATE_PACKET_SEQUENCE",
            "OUT_OF_ORDER_PACKET_SEQUENCE", "SENSOR_FREEZE", "IN_ENVELOPE_JITTER",
        ):
            self.assertIn(code, flags, msg=f"{code} missing from {flags}")
        self.assertEqual(pack["pack_id"], "permian-continuity-sensor-health")
        self.assertEqual(receipt["control_interfaces"], [])

    def test_dysfunction_pack_emits_candidate_for_engineer_review(self):
        rows = [
            make_row(i, hookload=300, wob=90, rpm=100, pressure=16,
                     torque=42, rop=3, sequence=i + 1)
            for i in range(3)
        ]
        receipt, pack = run_pack_audit("drilling-dysfunction-screening", rows)
        self.assertEqual(pack["pack_id"], "drilling-dysfunction-screening")
        self.assertEqual(receipt["fleet"]["dysfunction_candidate_count"], 1)
        self.assertIn("DRILLING_DYSFUNCTION_CANDIDATE", receipt["fleet"]["flag_counts"])
        finding = receipt["runs"][0]["rule_receipt"]["dysfunction_findings"][0]
        self.assertEqual(finding["rule_id"], "high-torque-low-rop-elevated-wob")
        self.assertIn("review", finding["description"].lower())

    def test_canonical_envelope_and_rate_of_change_pack(self):
        rows = [
            make_row(0, hookload=100, wob=40, rpm=80, pressure=10, torque=20, rop=12, sequence=1),
            make_row(1, hookload=150, wob=45, rpm=90, pressure=15, torque=25, rop=13, sequence=2),
            make_row(2, hookload=510, wob=50, rpm=110, pressure=50, torque=30, rop=14, sequence=3),
        ]
        receipt, pack = run_pack_audit("standpipe-hookload-envelope", rows)
        flags = receipt["fleet"]["flag_counts"]
        self.assertEqual(pack["units"]["standpipe_pressure"], "MPa")
        self.assertEqual(pack["units"]["hookload"], "kN")
        self.assertIn("OUTSIDE_CONFIGURED_ENVELOPE", flags)
        self.assertIn("RATE_OF_CHANGE_EXCEEDED", flags)
        self.assertEqual(receipt["control_interfaces"], [])

    def test_unknown_pack_id_cannot_resolve_to_an_arbitrary_path(self):
        with self.assertRaisesRegex(ValueError, "unknown built-in rule pack"):
            load_builtin_rule_pack("../../outside-file")


if __name__ == "__main__":
    unittest.main()

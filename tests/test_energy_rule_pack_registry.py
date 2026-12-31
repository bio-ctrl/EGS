import copy
import tempfile
import unittest
from pathlib import Path

from orcus.rule_pack_registry import (
    build_rule_pack_manifest,
    load_rule_pack,
    serialize_rule_pack_manifest,
    verify_rule_pack_manifest,
    write_rule_pack,
)


DEFINITION = {
    "pack_id": "sample-permian-pack",
    "name": "Sample Permian Review Pack",
    "version": "1.2.0",
    "description": "Synthetic declarative review candidates for parser and manifest tests.",
    "engine_compatibility": {"min_version": "1.0.0", "max_version": "2.0.0"},
    "author": {"name": "Example Petroleum Engineer", "organization": "Example Engineering"},
    "publisher": {"name": "Example Rule Publisher", "organization": "Example Engineering"},
    "created_utc": "2026-12-31T12:00:00Z",
    "units": {
        "torque": "kN.m",
        "rate_of_penetration": "m/h",
        "standpipe_pressure": "MPa",
    },
    "rules": {
        "dysfunction_rules": [
            {
                "rule_id": "high-torque-low-rop",
                "conditions": {"torque": {"min": 35}, "rate_of_penetration": {"max": 5}},
                "min_consecutive_samples": 2,
                "description": "Synthetic high torque and low rate pattern for expert review.",
            }
        ],
        "sensor_drift_rules": [
            {
                "rule_id": "pressure-drift",
                "channel": "standpipe_pressure",
                "window_samples": 3,
                "max_abs_slope_per_second": 0.5,
                "unit_label": "MPa",
            }
        ],
    },
}


class RulePackRegistryTests(unittest.TestCase):
    def test_manifest_hashes_are_deterministic_and_round_trip_offline(self):
        first = build_rule_pack_manifest(DEFINITION)
        second = build_rule_pack_manifest(copy.deepcopy(DEFINITION))
        self.assertEqual(first, second)
        verification = verify_rule_pack_manifest(first)
        self.assertTrue(verification["valid"])
        self.assertEqual(verification["content_sha256"], first["content_sha256"])
        self.assertEqual(verification["manifest_sha256"], first["manifest_sha256"])
        self.assertEqual(serialize_rule_pack_manifest(first), serialize_rule_pack_manifest(second))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample-rule-pack.json"
            written = write_rule_pack(path, DEFINITION)
            loaded = load_rule_pack(path)
        self.assertEqual(written["manifest_sha256"], loaded["manifest_sha256"])
        self.assertEqual(loaded["pack_id"], "sample-permian-pack")
        print(f"rule_pack_content_sha256={written['content_sha256']}")
        print(f"rule_pack_manifest_sha256={written['manifest_sha256']}")

    def test_tampered_rule_content_is_rejected(self):
        manifest = build_rule_pack_manifest(DEFINITION)
        tampered = copy.deepcopy(manifest)
        tampered["rules"]["dysfunction_rules"][0]["conditions"]["torque"]["min"] = 999
        with self.assertRaisesRegex(ValueError, "content_sha256 mismatch"):
            verify_rule_pack_manifest(tampered)

    def test_tampered_publisher_metadata_is_rejected(self):
        manifest = build_rule_pack_manifest(DEFINITION)
        tampered = copy.deepcopy(manifest)
        tampered["publisher"]["name"] = "Unverified Publisher Replacement"
        with self.assertRaisesRegex(ValueError, "manifest_sha256 mismatch"):
            verify_rule_pack_manifest(tampered)

    def test_noncanonical_mixed_unit_declaration_is_rejected(self):
        definition = copy.deepcopy(DEFINITION)
        definition["units"]["standpipe_pressure"] = "psi"
        with self.assertRaisesRegex(ValueError, "must be declared exactly as MPa"):
            build_rule_pack_manifest(definition)

    def test_sensor_drift_unit_must_match_declared_channel_unit(self):
        definition = copy.deepcopy(DEFINITION)
        definition["rules"]["sensor_drift_rules"][0]["unit_label"] = "psi"
        with self.assertRaisesRegex(ValueError, "must match declared unit MPa"):
            build_rule_pack_manifest(definition)

    def test_unknown_execution_fields_are_rejected(self):
        definition = copy.deepcopy(DEFINITION)
        definition["rules"]["plc_actions"] = [{"tag": "test", "value": 1}]
        with self.assertRaisesRegex(ValueError, "exactly dysfunction_rules and sensor_drift_rules"):
            build_rule_pack_manifest(definition)

    def test_malformed_json_and_duplicate_keys_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad-pack.json"
            path.write_text('{"schema_version":"egs.energy.rule-pack.v1","schema_version":"tampered"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate JSON object key"):
                load_rule_pack(path)
            path.write_text("{not-json", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cannot read rule-pack manifest"):
                load_rule_pack(path)


if __name__ == "__main__":
    unittest.main()

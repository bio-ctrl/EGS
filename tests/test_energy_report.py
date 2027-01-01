import copy
import hashlib
import json
import unittest

from orcus.builtin_rule_packs import load_builtin_rule_pack
from orcus.energy_report import build_audit_exports, verify_audit_exports


def make_receipt():
    stable = {
        "schema_version": "egs.energy.fleet-replay.v1",
        "evidence_class": "OFFLINE_SOFTWARE_BATCH_REPLAY",
        "mode": "READ_ONLY_SHADOW_REPLAY",
        "control_interfaces": [],
        "fleet": {
            "well_count": 1, "run_count": 1, "sample_count": 3,
            "flag_counts": {"DROPPED_PACKETS": 1, "SENSOR_FREEZE": 1,
                            "DRILLING_DYSFUNCTION_CANDIDATE": 1},
            "dysfunction_candidate_count": 1, "sensor_drift_candidate_count": 0,
        },
        "wells": [{
            "well_id": "PERMIAN-DEMO-01", "run_count": 1, "sample_count": 3,
            "flag_counts": {"DROPPED_PACKETS": 1, "SENSOR_FREEZE": 1,
                            "DRILLING_DYSFUNCTION_CANDIDATE": 1},
        }],
        "runs": [{
            "well_id": "PERMIAN-DEMO-01", "run_id": "REPLAY-2026-01",
            "rule_receipt": {
                "dysfunction_findings": [{
                    "row": 3, "rule_id": "test-rule",
                    "code": "DRILLING_DYSFUNCTION_CANDIDATE",
                    "description": "Synthetic review candidate.",
                }],
                "sensor_drift_findings": [],
            },
            "benchmark_receipt": {"findings": []},
        }],
    }
    digest = hashlib.sha256(json.dumps(
        stable, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")).hexdigest()
    return {**stable, "receipt_sha256": digest}


class EnergyReportTests(unittest.TestCase):
    def test_html_markdown_receipt_and_integrity_manifest_verify(self):
        receipt = make_receipt()
        pack = load_builtin_rule_pack("drilling-dysfunction-screening")
        exports = build_audit_exports(receipt, pack, generated_utc="2026-12-31T00:00:00Z")
        result = verify_audit_exports(exports)
        self.assertTrue(result["valid"], result)
        self.assertTrue(result["manifest_valid"])
        self.assertTrue(result["receipt_internal_verified"])
        self.assertIn("PERMIAN-DEMO-01", exports["html_report"])
        self.assertIn("DRILLING_DYSFUNCTION_CANDIDATE", exports["html_report"])
        self.assertIn("Executive Audit Report", exports["markdown_report"])
        self.assertIn("SHA-256", exports["integrity_json"])
        self.assertIn("not-a-digital-signature", exports["integrity_json"])

    def test_html_is_self_contained_and_escapes_untrusted_finding_text(self):
        receipt = make_receipt()
        receipt["runs"][0]["rule_receipt"]["dysfunction_findings"][0]["description"] = "<script>alert(1)</script>"
        stable = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
        receipt["receipt_sha256"] = hashlib.sha256(json.dumps(
            stable, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")).hexdigest()
        exports = build_audit_exports(receipt, generated_utc="2026-12-31T00:00:00Z")
        html = exports["html_report"].lower()
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>alert", html)
        self.assertNotIn("<script src=", html)
        self.assertNotIn("fonts.googleapis.com", html)
        self.assertNotIn("cdn.", html)
        self.assertNotIn("<link rel=\"stylesheet\"", html)

    def test_modified_report_or_receipt_fails_integrity_verification(self):
        exports = build_audit_exports(make_receipt(), generated_utc="2026-12-31T00:00:00Z")
        changed = copy.deepcopy(exports)
        changed["html_report"] += "<!-- modified -->"
        self.assertFalse(verify_audit_exports(changed)["valid"])
        changed = copy.deepcopy(exports)
        changed["receipt_json"] = changed["receipt_json"].replace("PERMIAN-DEMO-01", "PERMIAN-DEMO-02")
        self.assertFalse(verify_audit_exports(changed)["valid"])

    def test_invalid_internal_receipt_gets_failed_verification_badge(self):
        receipt = make_receipt()
        receipt["fleet"]["sample_count"] = 999
        exports = build_audit_exports(receipt, generated_utc="2026-12-31T00:00:00Z")
        self.assertFalse(verify_audit_exports(exports)["valid"])
        self.assertIn("RECEIPT HASH MISMATCH", exports["html_report"])


if __name__ == "__main__":
    unittest.main()

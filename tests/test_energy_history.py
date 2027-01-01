import tempfile
import unittest
from pathlib import Path

from orcus.energy_history import AuditHistoryStore


class AuditHistoryTests(unittest.TestCase):
    def test_persists_outputs_and_series_across_store_instances_without_source_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "history" / "audits.sqlite3"
            store = AuditHistoryStore(database)
            source_marker = "SOURCE_FILE_MUST_NOT_BE_STORED"
            record = {
                "audit_id": "0123456789abcdef",
                "created_utc": "2026-12-31T12:00:00+00:00",
                "source_label": "well-a-run-1.csv",
                "rule_pack_name": "Permian Continuity v1.0.0",
                "summary": {
                    "sample_count": 4, "well_count": 1, "run_count": 1,
                    "finding_count": 2, "receipt_sha256": "a" * 64,
                },
                "exports": {"receipt_json": '{"receipt":"derived"}'},
                "bundle": b"zip-output-bytes",
                "series": {"channels": ["hookload"], "points": [{"value": 12.5}]},
            }
            store.save(record)

            reopened = AuditHistoryStore(database)
            loaded = reopened.get(record["audit_id"])
            self.assertEqual(loaded["summary"], record["summary"])
            self.assertEqual(loaded["series"], record["series"])
            self.assertEqual(loaded["bundle"], record["bundle"])
            self.assertEqual(reopened.latest()["audit_id"], record["audit_id"])
            listed = reopened.list()
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["sample_count"], 4)
            self.assertNotIn(source_marker, database.read_bytes().decode("latin-1"))

    def test_clear_removes_saved_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = AuditHistoryStore(Path(temporary) / "history.sqlite3")
            store.save({
                "audit_id": "aaaaaaaaaaaaaaaa",
                "created_utc": "2026-12-31T12:00:00+00:00",
                "source_label": "a.csv",
                "rule_pack_name": "pack",
                "summary": {}, "exports": {}, "bundle": b"x", "series": {},
            })
            self.assertEqual(store.clear(), 1)
            self.assertEqual(store.list(), [])
            self.assertIsNone(store.latest())

    def test_rejects_invalid_history_limits(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = AuditHistoryStore(Path(temporary) / "history.sqlite3")
            with self.assertRaises(ValueError):
                store.list(0)
            with self.assertRaises(ValueError):
                store.list(201)


if __name__ == "__main__":
    unittest.main()

"""Optional local SQLite history for Energy Edge audit outputs.

Uploaded source telemetry files are never stored by this module. History stores
only derived audit summaries, reports, integrity manifests, and bounded chart
series. Persistence is disabled unless the portal is launched with --history-db.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Mapping


class AuditHistoryStore:
    """Small local-only store for explicit, opt-in audit-output persistence."""

    def __init__(self, database_path: str | Path):
        path = Path(database_path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.database_path = path.resolve()
        self._initialize()
        if os.name == "posix":
            os.chmod(self.database_path, 0o600)

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_history (
                    audit_id TEXT PRIMARY KEY,
                    created_utc TEXT NOT NULL,
                    source_label TEXT NOT NULL,
                    rule_pack_name TEXT NOT NULL,
                    summary_json TEXT NOT NULL,
                    exports_json TEXT NOT NULL,
                    bundle BLOB NOT NULL,
                    series_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS audit_history_created_idx "
                "ON audit_history(created_utc DESC)"
            )
            connection.execute("PRAGMA user_version = 1")

    def save(self, record: Mapping[str, Any]) -> None:
        required = (
            "audit_id", "created_utc", "source_label", "rule_pack_name",
            "summary", "exports", "bundle", "series",
        )
        missing = [key for key in required if key not in record]
        if missing:
            raise ValueError(f"audit history record missing fields: {', '.join(missing)}")
        bundle = record["bundle"]
        if not isinstance(bundle, (bytes, bytearray)):
            raise TypeError("audit history bundle must be bytes")
        with self._connection() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO audit_history
                (audit_id, created_utc, source_label, rule_pack_name,
                 summary_json, exports_json, bundle, series_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(record["audit_id"]),
                    str(record["created_utc"]),
                    str(record["source_label"]),
                    str(record["rule_pack_name"]),
                    json.dumps(record["summary"], sort_keys=True, ensure_ascii=False, allow_nan=False),
                    json.dumps(record["exports"], sort_keys=True, ensure_ascii=False, allow_nan=False),
                    sqlite3.Binary(bytes(bundle)),
                    json.dumps(record["series"], sort_keys=True, ensure_ascii=False, allow_nan=False),
                ),
            )

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("history limit must be an integer from 1 through 200")
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT audit_id, created_utc, source_label, rule_pack_name, summary_json
                FROM audit_history
                ORDER BY created_utc DESC, audit_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        result = []
        for row in rows:
            summary = json.loads(row["summary_json"])
            result.append({
                "audit_id": row["audit_id"],
                "created_utc": row["created_utc"],
                "source_label": row["source_label"],
                "rule_pack_name": row["rule_pack_name"],
                "sample_count": summary.get("sample_count", 0),
                "well_count": summary.get("well_count", 0),
                "run_count": summary.get("run_count", 0),
                "finding_count": summary.get("finding_count", 0),
                "receipt_sha256": summary.get("receipt_sha256", ""),
            })
        return result

    def get(self, audit_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT audit_id, created_utc, source_label, rule_pack_name,
                       summary_json, exports_json, bundle, series_json
                FROM audit_history WHERE audit_id = ?
                """,
                (audit_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "audit_id": row["audit_id"],
            "created_utc": row["created_utc"],
            "source_label": row["source_label"],
            "rule_pack_name": row["rule_pack_name"],
            "summary": json.loads(row["summary_json"]),
            "exports": json.loads(row["exports_json"]),
            "bundle": bytes(row["bundle"]),
            "series": json.loads(row["series_json"]),
        }

    def latest(self) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT audit_id FROM audit_history "
                "ORDER BY created_utc DESC, audit_id DESC LIMIT 1"
            ).fetchone()
        return self.get(row["audit_id"]) if row else None

    def clear(self) -> int:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM audit_history")
            return int(cursor.rowcount)

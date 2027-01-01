"""Local-first node telemetry ingestion, fleet rollups, and alert lifecycle.

This module accepts real node events submitted to the SENTINET loopback API.
It does not connect outward to rigs, WITSML servers, PLCs, SCADA, or actuators.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import statistics
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

SCHEMA_VERSION = "egs.sentinet.node.v1"
MAX_EVENTS_PER_INGEST = 500
MAX_EVENT_METRICS = 32
DEFAULT_OFFLINE_AFTER_SECONDS = 120.0
HEALTH_STATES = {"healthy", "degraded", "critical"}
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
METRIC_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_timestamp(value: Any, field: str = "observed_utc") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO-8601 timestamp with a timezone")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must include a timezone offset")
    return parsed.astimezone(timezone.utc)


def _identifier(value: Any, field: str, pattern: re.Pattern[str] = IDENTIFIER_RE) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    value = value.strip()
    if not pattern.fullmatch(value):
        raise ValueError(f"{field} contains invalid characters or length")
    return value


def _number(value: Any, field: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{field} must be a finite number")
    if minimum is not None and result < minimum:
        raise ValueError(f"{field} must be at least {minimum}")
    return result


def normalize_node_event(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the versioned node-event contract and normalize its metrics."""
    if not isinstance(raw, Mapping):
        raise ValueError("each node event must be a JSON object")
    version = raw.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise ValueError(f"unsupported node event schema_version: {version}")
    event_id = _identifier(raw.get("event_id"), "event_id", EVENT_ID_RE)
    site_id = _identifier(raw.get("site_id"), "site_id")
    node_id = _identifier(raw.get("node_id"), "node_id")
    observed = _parse_timestamp(raw.get("observed_utc"))
    health = str(raw.get("health_status", "")).strip().lower()
    if health not in HEALTH_STATES:
        raise ValueError("health_status must be healthy, degraded, or critical")
    uptime = _number(raw.get("uptime_seconds"), "uptime_seconds", minimum=0)

    metrics_raw = raw.get("metrics", {})
    if not isinstance(metrics_raw, Mapping):
        raise ValueError("metrics must be an object")
    metrics: dict[str, float] = {}
    flattened = dict(metrics_raw)
    for key in ("power_kw", "energy_kwh", "temperature_c"):
        if key in raw and key not in flattened:
            flattened[key] = raw[key]
    if len(flattened) > MAX_EVENT_METRICS:
        raise ValueError(f"metrics may contain at most {MAX_EVENT_METRICS} values")
    for key, value in flattened.items():
        if not isinstance(key, str) or not METRIC_KEY_RE.fullmatch(key):
            raise ValueError(f"invalid metric key: {key!r}")
        numeric = _number(value, f"metrics.{key}")
        if key in {"power_kw", "energy_kwh"} and numeric < 0:
            raise ValueError(f"metrics.{key} must be non-negative")
        metrics[key] = numeric

    for required_metric in ("power_kw", "energy_kwh", "temperature_c"):
        if required_metric in metrics and not math.isfinite(metrics[required_metric]):
            raise ValueError(f"metrics.{required_metric} must be finite")

    labels: dict[str, str] = {}
    for key in ("device_model", "firmware_version", "well_id", "run_id"):
        value = raw.get(key)
        if value is not None:
            if not isinstance(value, str) or len(value.strip()) > 120:
                raise ValueError(f"{key} must be a string no longer than 120 characters")
            labels[key] = value.strip()

    return {
        "event_id": event_id,
        "schema_version": SCHEMA_VERSION,
        "site_id": site_id,
        "node_id": node_id,
        "observed_utc": _iso_utc(observed),
        "health_status": health,
        "uptime_seconds": uptime,
        "metrics": metrics,
        "labels": labels,
    }


class FleetIntelligenceStore:
    """SQLite-backed event store and alert engine sharing SENTINET's local DB."""

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path).expanduser().resolve()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    @contextmanager
    def _connection(self):
        """Commit a unit of work and always close its SQLite connection."""
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS fleet_events (
                    event_id TEXT PRIMARY KEY,
                    site_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    observed_utc TEXT NOT NULL,
                    received_utc TEXT NOT NULL,
                    health_status TEXT NOT NULL,
                    uptime_seconds REAL NOT NULL,
                    metrics_json TEXT NOT NULL,
                    labels_json TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS fleet_events_node_time_idx
                    ON fleet_events(site_id, node_id, observed_utc DESC);
                CREATE INDEX IF NOT EXISTS fleet_events_received_idx
                    ON fleet_events(received_utc DESC);

                CREATE TABLE IF NOT EXISTS fleet_nodes (
                    site_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    latest_event_id TEXT NOT NULL,
                    last_seen_utc TEXT NOT NULL,
                    health_status TEXT NOT NULL,
                    uptime_seconds REAL NOT NULL,
                    metrics_json TEXT NOT NULL,
                    labels_json TEXT NOT NULL,
                    PRIMARY KEY(site_id, node_id),
                    FOREIGN KEY(latest_event_id) REFERENCES fleet_events(event_id)
                );

                CREATE TABLE IF NOT EXISTS fleet_policies (
                    site_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    offline_after_seconds REAL NOT NULL DEFAULT 120,
                    max_power_kw REAL,
                    max_temperature_c REAL,
                    drift_threshold_ratio REAL,
                    drift_window INTEGER NOT NULL DEFAULT 12,
                    updated_utc TEXT NOT NULL,
                    PRIMARY KEY(site_id, node_id)
                );

                CREATE TABLE IF NOT EXISTS fleet_alerts (
                    alert_id TEXT PRIMARY KEY,
                    active_key TEXT,
                    site_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    code TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    message TEXT NOT NULL,
                    first_seen_utc TEXT NOT NULL,
                    last_seen_utc TEXT NOT NULL,
                    created_utc TEXT NOT NULL,
                    updated_utc TEXT NOT NULL,
                    value REAL,
                    threshold REAL,
                    occurrence_count INTEGER NOT NULL DEFAULT 1,
                    acknowledged_by TEXT,
                    acknowledged_utc TEXT,
                    triage_note TEXT,
                    resolved_by TEXT,
                    resolved_utc TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS fleet_alerts_active_key_idx
                    ON fleet_alerts(active_key) WHERE active_key IS NOT NULL;
                CREATE INDEX IF NOT EXISTS fleet_alerts_status_time_idx
                    ON fleet_alerts(status, updated_utc DESC);
            """)
            db.execute("PRAGMA user_version = 2")

    @staticmethod
    def _effective_policy(db: sqlite3.Connection, site_id: str, node_id: str) -> dict[str, Any]:
        result: dict[str, Any] = {
            "offline_after_seconds": DEFAULT_OFFLINE_AFTER_SECONDS,
            "max_power_kw": None,
            "max_temperature_c": None,
            "drift_threshold_ratio": None,
            "drift_window": 12,
        }
        rows = db.execute(
            "SELECT * FROM fleet_policies WHERE site_id=? AND node_id IN ('*', ?) ORDER BY node_id",
            (site_id, node_id),
        ).fetchall()
        for row in rows:
            for key in result:
                value = row[key]
                if value is not None:
                    result[key] = value
        return result

    @staticmethod
    def _upsert_alert(
        db: sqlite3.Connection, *, site_id: str, node_id: str, code: str,
        severity: str, message: str, observed_utc: str,
        value: float | None = None, threshold: float | None = None,
    ) -> bool:
        active_key = f"{site_id}:{node_id}:{code}"
        existing = db.execute(
            "SELECT alert_id FROM fleet_alerts WHERE active_key=?", (active_key,)
        ).fetchone()
        now = _iso_utc(_utc_now())
        if existing:
            db.execute(
                """UPDATE fleet_alerts SET severity=?, message=?, last_seen_utc=?,
                   updated_utc=?, value=?, threshold=?, occurrence_count=occurrence_count+1
                   WHERE alert_id=?""",
                (severity, message, observed_utc, now, value, threshold, existing["alert_id"]),
            )
            return False
        db.execute(
            """INSERT INTO fleet_alerts
               (alert_id, active_key, site_id, node_id, code, severity, status, message,
                first_seen_utc, last_seen_utc, created_utc, updated_utc, value, threshold)
               VALUES (?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?, ?, ?, ?, ?)""",
            (uuid.uuid4().hex, active_key, site_id, node_id, code, severity, message,
             observed_utc, observed_utc, now, now, value, threshold),
        )
        return True

    @staticmethod
    def _resolve_code(db: sqlite3.Connection, site_id: str, node_id: str, code: str) -> None:
        active_key = f"{site_id}:{node_id}:{code}"
        db.execute(
            """UPDATE fleet_alerts SET status='RESOLVED', active_key=NULL,
               resolved_utc=?, updated_utc=?
               WHERE active_key=? AND status IN ('ACTIVE','ACKNOWLEDGED')""",
            (_iso_utc(_utc_now()), _iso_utc(_utc_now()), active_key),
        )

    def set_policy(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(raw, Mapping):
            raise ValueError("fleet policy must be an object")
        site_id = _identifier(raw.get("site_id"), "site_id")
        raw_node_id = raw.get("node_id", "*")
        node_id = "*" if raw_node_id == "*" else _identifier(raw_node_id, "node_id")
        defaults = {
            "offline_after_seconds": DEFAULT_OFFLINE_AFTER_SECONDS,
            "max_power_kw": None,
            "max_temperature_c": None,
            "drift_threshold_ratio": None,
            "drift_window": 12,
        }
        with self._connection() as db:
            existing = db.execute(
                "SELECT * FROM fleet_policies WHERE site_id=? AND node_id=?",
                (site_id, node_id),
            ).fetchone()
            values = {key: (existing[key] if existing else default) for key, default in defaults.items()}
            for key in values:
                if key not in raw:
                    continue
                value = raw[key]
                if key in {"max_power_kw", "max_temperature_c", "drift_threshold_ratio"} and value is None:
                    values[key] = None
                    continue
                if key == "drift_window":
                    if type(value) is not int or not 3 <= value <= 100:
                        raise ValueError("drift_window must be an integer from 3 through 100")
                    values[key] = value
                elif key == "offline_after_seconds":
                    value = _number(value, key, minimum=10)
                    if value > 86400:
                        raise ValueError("offline_after_seconds must not exceed 86400")
                    values[key] = value
                elif key == "drift_threshold_ratio":
                    value = _number(value, key, minimum=0.05)
                    if value > 10:
                        raise ValueError("drift_threshold_ratio must not exceed 10")
                    values[key] = value
                elif key == "max_temperature_c":
                    values[key] = _number(value, key)
                else:
                    values[key] = _number(value, key, minimum=0)
            now = _iso_utc(_utc_now())
            db.execute(
                """INSERT INTO fleet_policies
                   (site_id,node_id,offline_after_seconds,max_power_kw,max_temperature_c,
                    drift_threshold_ratio,drift_window,updated_utc)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(site_id,node_id) DO UPDATE SET
                    offline_after_seconds=excluded.offline_after_seconds,
                    max_power_kw=excluded.max_power_kw,
                    max_temperature_c=excluded.max_temperature_c,
                    drift_threshold_ratio=excluded.drift_threshold_ratio,
                    drift_window=excluded.drift_window,
                    updated_utc=excluded.updated_utc""",
                (site_id,node_id,values["offline_after_seconds"],values["max_power_kw"],
                 values["max_temperature_c"],values["drift_threshold_ratio"],
                 values["drift_window"],now),
            )
        return {"site_id": site_id, "node_id": node_id, **values, "updated_utc": now}

    def list_policies(self, site_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM fleet_policies"
        params: tuple[Any, ...] = ()
        if site_id:
            query += " WHERE site_id=?"
            params = (site_id,)
        query += " ORDER BY site_id,node_id"
        with self._connection() as db:
            rows = db.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def ingest(self, events: list[Mapping[str, Any]], *, received_at: datetime | None = None) -> dict[str, Any]:
        if not isinstance(events, list) or not events:
            raise ValueError("events must be a non-empty array")
        if len(events) > MAX_EVENTS_PER_INGEST:
            raise ValueError(f"one ingest request is limited to {MAX_EVENTS_PER_INGEST} events")
        now_dt = received_at or _utc_now()
        if now_dt.tzinfo is None:
            raise ValueError("received_at must be timezone-aware")
        received_utc = _iso_utc(now_dt)
        normalized = [normalize_node_event(event) for event in events]
        future_limit = now_dt.astimezone(timezone.utc).timestamp() + 300
        for event in normalized:
            if _parse_timestamp(event["observed_utc"]).timestamp() > future_limit:
                raise ValueError("observed_utc is more than five minutes ahead of the local receiver clock")
        accepted = duplicates = alerts_created = 0
        event_results = []

        with self._connection() as db:
            for event in normalized:
                event_payload = json.dumps(event, sort_keys=True, separators=(",", ":"), allow_nan=False)
                digest = __import__("hashlib").sha256(event_payload.encode("utf-8")).hexdigest()
                cursor = db.execute(
                    """INSERT OR IGNORE INTO fleet_events
                       (event_id,site_id,node_id,observed_utc,received_utc,health_status,
                        uptime_seconds,metrics_json,labels_json,payload_sha256)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (event["event_id"],event["site_id"],event["node_id"],event["observed_utc"],
                     received_utc,event["health_status"],event["uptime_seconds"],
                     json.dumps(event["metrics"],sort_keys=True),json.dumps(event["labels"],sort_keys=True),digest),
                )
                if cursor.rowcount == 0:
                    prior = db.execute(
                        "SELECT payload_sha256 FROM fleet_events WHERE event_id=?",
                        (event["event_id"],),
                    ).fetchone()
                    if prior is None or prior["payload_sha256"] != digest:
                        raise ValueError("event_id was reused with a different event payload")
                    duplicates += 1
                    event_results.append({"event_id": event["event_id"], "accepted": False, "duplicate": True})
                    continue

                accepted += 1
                site_id, node_id = event["site_id"], event["node_id"]
                previous = db.execute(
                    "SELECT * FROM fleet_nodes WHERE site_id=? AND node_id=?",
                    (site_id,node_id),
                ).fetchone()
                is_latest = previous is None or event["observed_utc"] > previous["last_seen_utc"]
                policy = self._effective_policy(db, site_id, node_id)
                metrics = event["metrics"]
                codes_created = 0

                if is_latest:
                    db.execute(
                        """INSERT INTO fleet_nodes
                           (site_id,node_id,latest_event_id,last_seen_utc,health_status,
                            uptime_seconds,metrics_json,labels_json)
                           VALUES (?,?,?,?,?,?,?,?)
                           ON CONFLICT(site_id,node_id) DO UPDATE SET
                            latest_event_id=excluded.latest_event_id,
                            last_seen_utc=excluded.last_seen_utc,
                            health_status=excluded.health_status,
                            uptime_seconds=excluded.uptime_seconds,
                            metrics_json=excluded.metrics_json,
                            labels_json=excluded.labels_json""",
                        (site_id,node_id,event["event_id"],event["observed_utc"],
                         event["health_status"],event["uptime_seconds"],
                         json.dumps(metrics,sort_keys=True),json.dumps(event["labels"],sort_keys=True)),
                    )

                if is_latest:
                    if event["health_status"] == "critical":
                        codes_created += int(self._upsert_alert(
                            db,site_id=site_id,node_id=node_id,code="DEVICE_HEALTH_CRITICAL",
                            severity="CRITICAL",message="Node reported critical device health.",
                            observed_utc=event["observed_utc"],
                        ))
                        self._resolve_code(db,site_id,node_id,"DEVICE_HEALTH_DEGRADED")
                    elif event["health_status"] == "degraded":
                        codes_created += int(self._upsert_alert(
                            db,site_id=site_id,node_id=node_id,code="DEVICE_HEALTH_DEGRADED",
                            severity="WARNING",message="Node reported degraded device health.",
                            observed_utc=event["observed_utc"],
                        ))
                        self._resolve_code(db,site_id,node_id,"DEVICE_HEALTH_CRITICAL")
                    else:
                        self._resolve_code(db,site_id,node_id,"DEVICE_HEALTH_CRITICAL")
                        self._resolve_code(db,site_id,node_id,"DEVICE_HEALTH_DEGRADED")
    
                    power = metrics.get("power_kw")
                    max_power = policy["max_power_kw"]
                    if max_power is None:
                        self._resolve_code(db,site_id,node_id,"POWER_LIMIT_BREACH")
                    elif power is not None:
                        if power > max_power:
                            codes_created += int(self._upsert_alert(
                                db,site_id=site_id,node_id=node_id,code="POWER_LIMIT_BREACH",
                                severity="WARNING",message="Reported node power exceeds its configured limit.",
                                observed_utc=event["observed_utc"],value=power,threshold=max_power,
                            ))
                        else:
                            self._resolve_code(db,site_id,node_id,"POWER_LIMIT_BREACH")

                    temperature = metrics.get("temperature_c")
                    max_temperature = policy["max_temperature_c"]
                    if max_temperature is None:
                        self._resolve_code(db,site_id,node_id,"TEMPERATURE_LIMIT_BREACH")
                    elif temperature is not None:
                        if temperature > max_temperature:
                            codes_created += int(self._upsert_alert(
                                db,site_id=site_id,node_id=node_id,code="TEMPERATURE_LIMIT_BREACH",
                                severity="CRITICAL",message="Reported node temperature exceeds its configured limit.",
                                observed_utc=event["observed_utc"],value=temperature,threshold=max_temperature,
                            ))
                        else:
                            self._resolve_code(db,site_id,node_id,"TEMPERATURE_LIMIT_BREACH")

                    drift_ratio = policy["drift_threshold_ratio"]
                    if drift_ratio is None:
                        self._resolve_code(db,site_id,node_id,"POWER_DRIFT_CANDIDATE")
                    elif power is not None:
                        baseline_rows = db.execute(
                            """SELECT json_extract(metrics_json,'$.power_kw') AS power
                               FROM fleet_events WHERE site_id=? AND node_id=? AND event_id<>?
                               AND observed_utc<? AND json_type(metrics_json,'$.power_kw') IN ('integer','real')
                               ORDER BY observed_utc DESC LIMIT ?""",
                            (site_id,node_id,event["event_id"],event["observed_utc"],policy["drift_window"]),
                        ).fetchall()
                        baseline_values = [float(row["power"]) for row in baseline_rows if row["power"] is not None]
                        minimum_samples = min(5, int(policy["drift_window"]))
                        if len(baseline_values) >= minimum_samples:
                            baseline = float(statistics.median(baseline_values))
                            deviation = abs(power - baseline) / max(abs(baseline), 1e-9)
                            if deviation >= drift_ratio:
                                codes_created += int(self._upsert_alert(
                                    db,site_id=site_id,node_id=node_id,code="POWER_DRIFT_CANDIDATE",
                                    severity="WARNING",
                                    message="Power reading deviates from the configured rolling-median baseline.",
                                    observed_utc=event["observed_utc"],value=power,threshold=baseline,
                                ))
                            else:
                                self._resolve_code(db,site_id,node_id,"POWER_DRIFT_CANDIDATE")
    
                if is_latest and previous and event["uptime_seconds"] + 1 < float(previous["uptime_seconds"]):
                    codes_created += int(self._upsert_alert(
                        db,site_id=site_id,node_id=node_id,code="UPTIME_COUNTER_RESET",
                        severity="INFO",message="Node uptime counter decreased; a restart or counter reset may have occurred.",
                        observed_utc=event["observed_utc"],
                        value=event["uptime_seconds"],threshold=float(previous["uptime_seconds"]),
                    ))
                elif is_latest:
                    self._resolve_code(db,site_id,node_id,"UPTIME_COUNTER_RESET")

                if is_latest:
                    self._resolve_code(db,site_id,node_id,"NODE_OFFLINE")
                alerts_created += codes_created
                event_results.append({"event_id": event["event_id"], "accepted": True,
                                      "duplicate": False, "latest_for_node": is_latest,
                                      "alerts_created": codes_created})

        return {"accepted": accepted, "duplicates": duplicates,
                "alerts_created": alerts_created, "events": event_results,
                "received_utc": received_utc}

    def _refresh_offline_alerts(self, now: datetime) -> None:
        now_utc = _iso_utc(now)
        with self._connection() as db:
            rows = db.execute("SELECT * FROM fleet_nodes").fetchall()
            for row in rows:
                policy = self._effective_policy(db,row["site_id"],row["node_id"])
                last_seen = _parse_timestamp(row["last_seen_utc"])
                age = max(0.0,(now.astimezone(timezone.utc)-last_seen).total_seconds())
                if age > float(policy["offline_after_seconds"]):
                    active_key = f'{row["site_id"]}:{row["node_id"]}:NODE_OFFLINE'
                    existing = db.execute(
                        "SELECT alert_id FROM fleet_alerts WHERE active_key=?",
                        (active_key,),
                    ).fetchone()
                    if existing is None:
                        self._upsert_alert(
                            db,site_id=row["site_id"],node_id=row["node_id"],
                            code="NODE_OFFLINE",severity="CRITICAL",
                            message="No node event received within the configured offline window.",
                            observed_utc=now_utc,value=age,threshold=float(policy["offline_after_seconds"]),
                        )

    def _node_rows(self, now: datetime, site_id: str | None = None) -> list[dict[str, Any]]:
        self._refresh_offline_alerts(now)
        query = "SELECT * FROM fleet_nodes"
        params: tuple[Any, ...] = ()
        if site_id:
            query += " WHERE site_id=?"
            params = (site_id,)
        query += " ORDER BY site_id,node_id"
        with self._connection() as db:
            rows = db.execute(query,params).fetchall()
            result = []
            for row in rows:
                policy = self._effective_policy(db,row["site_id"],row["node_id"])
                last_seen = _parse_timestamp(row["last_seen_utc"])
                age = max(0.0,(now.astimezone(timezone.utc)-last_seen).total_seconds())
                status = "offline" if age > float(policy["offline_after_seconds"]) else row["health_status"]
                result.append({
                    "site_id": row["site_id"], "node_id": row["node_id"],
                    "last_seen_utc": row["last_seen_utc"], "seconds_since_last_seen": round(age,3),
                    "status": status, "reported_health": row["health_status"],
                    "uptime_seconds": row["uptime_seconds"],
                    "metrics": json.loads(row["metrics_json"]),
                    "labels": json.loads(row["labels_json"]),
                    "offline_after_seconds": policy["offline_after_seconds"],
                })
            return result

    def snapshot(self, *, site_id: str | None = None,
                 now: datetime | None = None) -> dict[str, Any]:
        current = now or _utc_now()
        nodes = self._node_rows(current,site_id)
        rollup_map: dict[str, dict[str, Any]] = {}
        for node in nodes:
            site = rollup_map.setdefault(node["site_id"],{
                "site_id":node["site_id"],"node_count":0,"healthy_count":0,
                "degraded_count":0,"critical_count":0,"offline_count":0,
                "total_power_kw":0.0,"nodes_reporting_power":0,
                "total_energy_kwh":0.0,"nodes_reporting_energy":0,
                "average_uptime_seconds":0.0,"active_alert_count":0,
            })
            site["node_count"] += 1
            if node["status"] == "offline":
                site["offline_count"] += 1
            elif node["status"] == "critical":
                site["critical_count"] += 1
            elif node["status"] == "degraded":
                site["degraded_count"] += 1
            else:
                site["healthy_count"] += 1
            metrics = node["metrics"]
            if "power_kw" in metrics:
                site["total_power_kw"] += metrics["power_kw"]
                site["nodes_reporting_power"] += 1
            if "energy_kwh" in metrics:
                site["total_energy_kwh"] += metrics["energy_kwh"]
                site["nodes_reporting_energy"] += 1
            site["average_uptime_seconds"] += node["uptime_seconds"]
        for site in rollup_map.values():
            count = site["node_count"]
            site["total_power_kw"] = round(site["total_power_kw"],3)
            site["total_energy_kwh"] = round(site["total_energy_kwh"],3)
            site["average_uptime_seconds"] = round(site["average_uptime_seconds"]/count,3) if count else 0
        alerts = [item for item in self.list_alerts(site_id=site_id,status="ALL")
                  if item["status"] in {"ACTIVE","ACKNOWLEDGED"}]
        for site in rollup_map.values():
            site["active_alert_count"] = sum(1 for alert in alerts if alert["site_id"]==site["site_id"] and alert["status"]=="ACTIVE")
            site["acknowledged_alert_count"] = sum(1 for alert in alerts if alert["site_id"]==site["site_id"] and alert["status"]=="ACKNOWLEDGED")
        return {
            "generated_utc":_iso_utc(current),
            "mode":"LOCAL_SQLITE_NODE_INGEST",
            "site_count":len(rollup_map),
            "node_count":len(nodes),
            "sites":sorted(rollup_map.values(),key=lambda item:item["site_id"]),
            "nodes":nodes,
            "active_alert_count":sum(1 for alert in alerts if alert["status"]=="ACTIVE"),
            "open_alert_count":len(alerts),
            "alerts":alerts,
        }

    def node_detail(self, site_id: str, node_id: str, *, limit: int = 50) -> dict[str, Any] | None:
        site_id = _identifier(site_id,"site_id")
        node_id = _identifier(node_id,"node_id")
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("node event limit must be an integer from 1 through 200")
        snapshot = self.snapshot(site_id=site_id)
        node = next((item for item in snapshot["nodes"] if item["node_id"]==node_id),None)
        if node is None:
            return None
        with self._connection() as db:
            rows = db.execute(
                """SELECT event_id,observed_utc,received_utc,health_status,
                          uptime_seconds,metrics_json,labels_json,payload_sha256
                   FROM fleet_events WHERE site_id=? AND node_id=?
                   ORDER BY observed_utc DESC LIMIT ?""",
                (site_id,node_id,limit),
            ).fetchall()
        return {
            "node":node,
            "events":[{
                "event_id":row["event_id"],"observed_utc":row["observed_utc"],
                "received_utc":row["received_utc"],"health_status":row["health_status"],
                "uptime_seconds":row["uptime_seconds"],
                "metrics":json.loads(row["metrics_json"]),
                "labels":json.loads(row["labels_json"]),
                "payload_sha256":row["payload_sha256"],
            } for row in rows],
        }

    def list_alerts(self, *, site_id: str | None = None,
                    status: str = "ACTIVE", limit: int = 200) -> list[dict[str, Any]]:
        allowed = {"ACTIVE","ACKNOWLEDGED","RESOLVED","ALL"}
        if status not in allowed:
            raise ValueError("alert status must be ACTIVE, ACKNOWLEDGED, RESOLVED, or ALL")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("alert limit must be an integer from 1 through 500")
        query = "SELECT * FROM fleet_alerts"
        clauses: list[str] = []
        params: list[Any] = []
        if site_id:
            clauses.append("site_id=?");params.append(_identifier(site_id,"site_id"))
        if status != "ALL":
            clauses.append("status=?");params.append(status)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY CASE severity WHEN 'CRITICAL' THEN 0 WHEN 'WARNING' THEN 1 ELSE 2 END, updated_utc DESC LIMIT ?"
        params.append(limit)
        with self._connection() as db:
            rows = db.execute(query,params).fetchall()
        return [dict(row) for row in rows]

    def triage_alert(self, alert_id: str, action: str, *, actor: str = "local-operator",
                     note: str = "") -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{32}", alert_id):
            raise ValueError("invalid alert_id")
        if action not in {"acknowledge","resolve"}:
            raise ValueError("alert action must be acknowledge or resolve")
        actor = _identifier(actor,"actor",re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@:-]{0,79}$"))
        if not isinstance(note,str) or len(note)>1000:
            raise ValueError("triage note must be a string no longer than 1000 characters")
        now = _iso_utc(_utc_now())
        with self._connection() as db:
            row = db.execute("SELECT * FROM fleet_alerts WHERE alert_id=?",(alert_id,)).fetchone()
            if row is None:
                raise KeyError("alert not found")
            if row["status"] == "RESOLVED":
                raise ValueError("resolved alerts cannot be changed")
            if action == "acknowledge":
                status="ACKNOWLEDGED"
                db.execute(
                    """UPDATE fleet_alerts SET status=?,acknowledged_by=?,acknowledged_utc=?,
                       triage_note=?,updated_utc=? WHERE alert_id=?""",
                    (status,actor,now,note,now,alert_id),
                )
            else:
                db.execute(
                    """UPDATE fleet_alerts SET status='RESOLVED',active_key=NULL,
                       resolved_by=?,resolved_utc=?,triage_note=?,updated_utc=?
                       WHERE alert_id=?""",
                    (actor,now,note,now,alert_id),
                )
            updated = db.execute("SELECT * FROM fleet_alerts WHERE alert_id=?",(alert_id,)).fetchone()
        return dict(updated)

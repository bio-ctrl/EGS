"""Zero-dependency localhost-only Energy Edge upload and audit portal."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import threading
import zipfile
from datetime import datetime, timedelta, timezone
from email import policy as email_policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import urlsplit

from orcus.builtin_rule_packs import (
    list_builtin_rule_packs, load_builtin_rule_pack, rule_pack_to_batch_policy,
)
from orcus.energy_batch import run_batch
from orcus.energy_report import build_audit_exports
from orcus.energy_benchmark import CHANNELS, ENERGY_CHANNELS, load_telemetry_with_metadata
from orcus.energy_history import AuditHistoryStore
from orcus.energy_fleet import FleetIntelligenceStore

LOOPBACK_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_REQUEST_BYTES = 50 * 1024 * 1024
MAX_BATCH_FILES = 50
MAX_CHART_POINTS = 600
MAX_CHART_POINTS_PER_AUDIT = 20000
ALLOWED_SUFFIXES = {".csv", ".json", ".las"}


PORTAL_HTML = (Path(__file__).with_name("energy_portal_ui.html")).read_text(encoding="utf-8")

CHANNEL_UNITS = {
    "hookload": "kN", "weight_on_bit": "kN", "rotary_rpm": "rpm",
    "standpipe_pressure": "MPa", "torque": "kN·m", "rate_of_penetration": "m/h",
    "grid_price_usd_per_mwh": "USD/MWh", "grid_load_mw": "MW",
    "site_power_demand_kw": "kW", "site_power_available_kw": "kW",
    "backup_power_available_kw": "kW",
}
CHANNEL_LABELS = {
    "hookload": "Hookload", "weight_on_bit": "Weight on bit",
    "rotary_rpm": "Rotary speed", "standpipe_pressure": "Standpipe pressure",
    "torque": "Torque", "rate_of_penetration": "Rate of penetration",
    "grid_price_usd_per_mwh": "Grid price", "grid_load_mw": "Grid load",
    "site_power_demand_kw": "Site power demand",
    "site_power_available_kw": "Site power available",
    "backup_power_available_kw": "Backup power available",
}


def _safe_identifier(value: Any, field_name: str) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 80 or any(ord(char) < 32 for char in text):
        raise ValueError(f"{field_name} must be 1-80 printable characters")
    if "/" in text or "\\" in text or text in {".", ".."}:
        raise ValueError(f"{field_name} must not contain a path")
    return text


def _make_series(path: Path, *, source_id: str, well_id: str,
                 run_id: str, source_label: str,
                 max_points: int = MAX_CHART_POINTS) -> dict[str, Any]:
    """Build bounded channel charts from parsed input rows; never store source bytes."""
    _, rows, metadata = load_telemetry_with_metadata(path)
    channels = []
    for channel in CHANNELS + ENERGY_CHANNELS:
        values = [row.get(channel) for row in rows]
        if not any(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)) for value in values
        ):
            continue
        unit = CHANNEL_UNITS.get(channel, "")
        if metadata.get("format") == "LAS":
            unit = str(metadata.get("curve_units", {}).get(channel) or "")
        indices = list(range(len(rows)))
        if len(indices) > max_points:
            stride = (len(indices) - 1) / (max_points - 1)
            indices = sorted({round(index * stride) for index in range(max_points)})
        points = []
        for index in indices:
            row = rows[index]
            value = row.get(channel)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            number = float(value)
            if not math.isfinite(number):
                continue
            raw_index = row.get("index_value")
            index_value = (
                float(raw_index)
                if isinstance(raw_index, (int, float)) and not isinstance(raw_index, bool)
                and math.isfinite(float(raw_index))
                else None
            )
            points.append({
                "sample": index + 1,
                "timestamp": str(row.get("timestamp") or ""),
                "index_value": index_value,
                "value": number,
            })
        if points:
            channels.append({
                "channel": channel,
                "label": CHANNEL_LABELS.get(channel, channel.replace("_", " ").title()),
                "unit": unit,
                "point_count": len(points),
                "points": points,
            })
    return {
        "source_id": source_id, "well_id": well_id, "run_id": run_id,
        "source_label": source_label, "format": str(metadata.get("format", "")),
        "sample_count": len(rows), "channels": channels,
    }


def _series_sources(series: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{
        "source_id": item["source_id"], "well_id": item["well_id"],
        "run_id": item["run_id"], "source_label": item["source_label"],
        "sample_count": item["sample_count"],
        "channels": [
            {"channel": channel["channel"], "label": channel["label"],
             "unit": channel["unit"], "point_count": channel["point_count"]}
            for channel in item["channels"]
        ],
    } for item in series]


def _audit_public_record(audit_id: str, saved: dict[str, Any], port: int) -> dict[str, Any]:
    return {
        "audit_id": audit_id, "created_utc": saved.get("created_utc", ""),
        "source_label": saved.get("source_label", ""),
        "summary": saved["summary"],
        "receipt_sha256": saved["summary"]["receipt_sha256"],
        "demo": bool(saved.get("demo", False)),
        "rule_pack_name": saved["rule_pack_name"],
        "series_sources": _series_sources(saved.get("series", [])),
        "preview_url": f"http://127.0.0.1:{port}/preview/{audit_id}",
        "downloads": {
            "receipt": f"/download/{audit_id}/receipt",
            "html": f"/download/{audit_id}/html",
            "markdown": f"/download/{audit_id}/markdown",
            "integrity": f"/download/{audit_id}/integrity",
            "bundle": f"/download/{audit_id}/bundle.zip",
        },
    }




def _synthetic_demo_csv(run_offset: int, start: datetime) -> bytes:
    """Generate a clearly synthetic, repeatable telemetry sample for the UI demo."""
    headers = (
        "timestamp,packet_sequence,hookload,weight_on_bit,rotary_rpm,"
        "standpipe_pressure,torque,rate_of_penetration"
    )
    rows = [headers]
    for index in range(24):
        timestamp = (start + timedelta(seconds=index)).isoformat(timespec="seconds").replace("+00:00", "Z")
        sequence = 1000 + run_offset * 100 + index + (1 if index >= 12 else 0)
        hookload = 310 + run_offset * 4 if index < 14 else 312 + run_offset * 4 + (index % 3) * 0.4
        wob = 56 + run_offset * 2 + (index % 5) * 0.6
        rpm = 92 + run_offset * 3 + (index % 4)
        spp = (10.0 if index % 2 == 0 else 13.0) if 4 <= index <= 16 else 11.0 + (index % 3) * 0.2
        torque = 24 + run_offset * 1.5 + (index % 6) * 0.7
        rop = 15 + run_offset + (index % 7) * 0.35
        rows.append(
            f"{timestamp},{sequence},{hookload:.2f},{wob:.2f},{rpm:.2f},"
            f"{spp:.2f},{torque:.2f},{rop:.2f}"
        )
    return ("\n".join(rows) + "\n").encode("utf-8")


def _mark_synthetic_demo(receipt: dict[str, Any]) -> dict[str, Any]:
    """Set a synthetic evidence class and recompute the canonical receipt self-hash."""
    stable = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
    stable["evidence_class"] = "SYNTHETIC_DEMO"
    canonical = json.dumps(
        stable, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    return {**stable, "receipt_sha256": hashlib.sha256(canonical).hexdigest()}


def _audit_summary(receipt: dict[str, Any]) -> dict[str, Any]:
    """Return a compact dashboard projection derived only from the audit receipt."""
    fleet = receipt.get("fleet", {})
    raw_counts = fleet.get("flag_counts", {})
    counts = {
        str(code): int(count)
        for code, count in raw_counts.items()
        if isinstance(count, int) and count >= 0
    }
    continuity = {
        "INVALID_TIMESTAMP", "OUT_OF_ORDER", "DUPLICATE_TIMESTAMP",
        "PACKET_TIME_GAP", "TELEMETRY_INTERVAL_DEVIATION",
        "PACKET_SEQUENCE_MISSING", "PACKET_SEQUENCE_INVALID",
        "DROPPED_PACKETS", "DUPLICATE_PACKET_SEQUENCE",
        "OUT_OF_ORDER_PACKET_SEQUENCE",
    }
    anomaly = {
        "OUTSIDE_CONFIGURED_ENVELOPE", "IN_ENVELOPE_JITTER", "SENSOR_FREEZE",
        "RATE_OF_CHANGE_EXCEEDED", "DRILLING_DYSFUNCTION_CANDIDATE",
        "SENSOR_DRIFT_CANDIDATE",
    }
    advisory = {
        "GRID_PRICE_SPIKE", "GRID_LOAD_SPIKE", "COMPUTE_THROTTLE_ADVISORY",
        "POWER_FAILOVER_ADVISORY", "POWER_SUPPLY_AT_RISK",
    }
    totals = {
        "Continuity": sum(value for code, value in counts.items() if code in continuity),
        "Anomaly / rule": sum(value for code, value in counts.items() if code in anomaly),
        "Energy advisory": sum(value for code, value in counts.items() if code in advisory),
        "Data quality": sum(
            value for code, value in counts.items()
            if code not in continuity and code not in anomaly and code not in advisory
        ),
    }
    wells = [
        {
            "well_id": str(well.get("well_id", "")),
            "sample_count": int(well.get("sample_count", 0)),
            "run_count": int(well.get("run_count", 0)),
            "finding_count": sum(
                int(value) for value in well.get("flag_counts", {}).values()
                if isinstance(value, int) and value >= 0
            ),
        }
        for well in receipt.get("wells", [])
    ]
    return {
        "well_count": int(fleet.get("well_count", 0)),
        "run_count": int(fleet.get("run_count", 0)),
        "sample_count": int(fleet.get("sample_count", 0)),
        "finding_count": sum(counts.values()),
        "flag_counts": counts,
        "finding_categories": [
            {"label": label, "count": count}
            for label, count in totals.items()
        ],
        "wells": wells,
        "receipt_sha256": str(receipt.get("receipt_sha256", "")),
        "evidence_class": str(receipt.get("evidence_class", "UNSPECIFIED")),
        "mode": str(receipt.get("mode", "UNSPECIFIED")),
    }



class EnergyPortalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler] | None = None, history_db: str | None = None):
        if address[0] != LOOPBACK_HOST:
            raise ValueError("Energy Edge portal may bind only to 127.0.0.1")
        super().__init__(address, handler or EnergyPortalHandler)
        self.audit_bundles: dict[str, dict[str, Any]] = {}
        self.audit_lock = threading.Lock()
        self.history_store = AuditHistoryStore(history_db) if history_db else None
        self.fleet_store = FleetIntelligenceStore(history_db) if history_db else None


class EnergyPortalHandler(BaseHTTPRequestHandler):
    server: EnergyPortalServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _host_allowed(self) -> bool:
        try:
            parsed = urlsplit("//" + self.headers.get("Host", ""))
            return (
                parsed.hostname in {"127.0.0.1", "localhost"}
                and parsed.port in (None, self.server.server_address[1])
            )
        except ValueError:
            return False

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        try:
            parsed = urlsplit(origin)
            return (
                parsed.scheme == "http"
                and parsed.hostname in {"127.0.0.1", "localhost"}
                and parsed.port == self.server.server_address[1]
            )
        except ValueError:
            return False

    def _send(self, status: int, body: bytes, content_type: str,
              *, filename: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        if urlsplit(self.path).path == "/":
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                "connect-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'none'",
            )
        else:
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'",
            )
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: Any) -> None:
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        self._send(status, encoded, "application/json; charset=utf-8")

    def _get_saved_audit(self, audit_id: str) -> dict[str, Any] | None:
        with self.server.audit_lock:
            saved = self.server.audit_bundles.get(audit_id)
        if saved is not None:
            return saved
        if self.server.history_store is not None:
            return self.server.history_store.get(audit_id)
        return None

    def _latest_saved_audit(self) -> tuple[str, dict[str, Any]] | None:
        with self.server.audit_lock:
            if self.server.audit_bundles:
                audit_id = next(reversed(self.server.audit_bundles))
                return audit_id, self.server.audit_bundles[audit_id]
        if self.server.history_store is not None:
            saved = self.server.history_store.latest()
            if saved is not None:
                return saved["audit_id"], saved
        return None


    def do_GET(self) -> None:
        if not self._host_allowed():
            self._json(403, {"error": "Host header is not allowed"})
            return
        path = urlsplit(self.path).path
        if path == "/":
            self._send(200, PORTAL_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path.startswith("/api/fleet"):
            if self.server.fleet_store is None:
                self._json(503, {"error": "Fleet event storage is disabled. Restart the local portal with --history-db."})
                return
            from urllib.parse import parse_qs
            query = parse_qs(urlsplit(self.path).query)
            site_id = query.get("site_id", [None])[0]
            try:
                if path == "/api/fleet":
                    self._json(200, self.server.fleet_store.snapshot(site_id=site_id))
                    return
                if path == "/api/fleet/alerts":
                    status = query.get("status", ["ACTIVE"])[0].upper()
                    self._json(200, {
                        "items": self.server.fleet_store.list_alerts(site_id=site_id,status=status),
                    })
                    return
                if path == "/api/fleet/policies":
                    self._json(200, {"items": self.server.fleet_store.list_policies(site_id=site_id)})
                    return
                node_match = re.fullmatch(r"/api/fleet/nodes/([A-Za-z0-9_.:-]{1,80})", path)
                if node_match:
                    if not site_id:
                        self._json(400, {"error": "site_id query parameter is required"})
                        return
                    detail = self.server.fleet_store.node_detail(site_id,node_match.group(1))
                    if detail is None:
                        self._json(404, {"error": "fleet node not found"})
                    else:
                        self._json(200, detail)
                    return
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self._json(400, {"error": str(exc)})
                return
        if path == "/api/rule-packs":
            try:
                self._json(200, {"rule_packs": list_builtin_rule_packs()})
            except (OSError, ValueError, TypeError) as exc:
                self._json(500, {"error": str(exc)})
            return
        if path == "/api/settings":
            self._json(200, {
                "history_persistence": self.server.history_store is not None,
                "history_mode": "LOCAL_DATABASE" if self.server.history_store else "SESSION_ONLY",
                "fleet_event_ingestion": self.server.fleet_store is not None,
                "fleet_event_persistence": "LOCAL_SQLITE" if self.server.fleet_store else "DISABLED",
                "source_files_persisted": False,
                "max_batch_files": MAX_BATCH_FILES,
                "max_file_bytes": MAX_UPLOAD_BYTES,
                "max_chart_points_per_run": MAX_CHART_POINTS,
                "max_chart_points_per_audit": MAX_CHART_POINTS_PER_AUDIT,
            })
            return
        if path == "/api/audits/latest":
            latest = self._latest_saved_audit()
            self._json(200, {"audit": None if latest is None else _audit_public_record(
                latest[0], latest[1], self.server.server_address[1]
            )})
            return
        audit_match = re.fullmatch(r"/api/audits/([a-f0-9]{16})", path)
        if audit_match:
            saved = self._get_saved_audit(audit_match.group(1))
            if saved is None:
                self._json(404, {"error": "audit not found"})
            else:
                self._json(200, _audit_public_record(
                    audit_match.group(1), saved, self.server.server_address[1]
                ))
            return
        if path == "/api/history":
            if self.server.history_store is not None:
                items = self.server.history_store.list(100)
                mode = "LOCAL_DATABASE"
            else:
                with self.server.audit_lock:
                    saved_items = list(self.server.audit_bundles.items())
                items = [{
                    "audit_id": audit_id, "created_utc": saved.get("created_utc", ""),
                    "source_label": saved.get("source_label", ""),
                    "rule_pack_name": saved.get("rule_pack_name", ""),
                    "sample_count": saved["summary"]["sample_count"],
                    "well_count": saved["summary"]["well_count"],
                    "run_count": saved["summary"]["run_count"],
                    "finding_count": saved["summary"]["finding_count"],
                    "receipt_sha256": saved["summary"]["receipt_sha256"],
                } for audit_id, saved in reversed(saved_items)]
                mode = "SESSION_ONLY"
            self._json(200, {"mode": mode, "items": items})
            return
        series_match = re.fullmatch(r"/api/audits/([a-f0-9]{16})/series", path)
        if series_match:
            saved = self._get_saved_audit(series_match.group(1))
            if saved is None:
                self._json(404, {"error": "audit not found"})
                return
            from urllib.parse import parse_qs
            query = parse_qs(urlsplit(self.path).query)
            source_id = query.get("source", [""])[0]
            channel_id = query.get("channel", [""])[0]
            selected = next((item for item in saved.get("series", [])
                             if item.get("source_id") == source_id), None)
            if selected is None:
                self._json(404, {"error": "telemetry source not found"})
                return
            channel = next((item for item in selected.get("channels", [])
                            if item.get("channel") == channel_id), None)
            if channel is None:
                self._json(404, {"error": "channel not available for this source"})
                return
            self._json(200, {
                "well_id": selected["well_id"], "run_id": selected["run_id"],
                "source_label": selected["source_label"], "format": selected["format"],
                "channel": channel["channel"], "label": channel["label"],
                "unit": channel["unit"], "sample_count": selected["sample_count"],
                "point_count": channel["point_count"], "points": channel["points"],
            })
            return
        preview = re.fullmatch(r"/preview/([a-f0-9]{16})", path)
        if preview:
            saved = self._get_saved_audit(preview.group(1))
            if saved is None:
                self._json(404, {"error": "audit not found"})
                return
            self._send(200, saved["exports"]["html_report"].encode("utf-8"),
                       "text/html; charset=utf-8")
            return
        download = re.fullmatch(r"/download/([a-f0-9]{16})/(receipt|html|markdown|integrity|bundle\.zip)", path)
        if download:
            saved = self._get_saved_audit(download.group(1))
            if saved is None:
                self._json(404, {"error": "audit not found"})
                return
            key = download.group(2)
            if key == "receipt":
                self._send(200, saved["exports"]["receipt_json"].encode(), "application/json; charset=utf-8",
                           filename="audit-receipt.json")
            elif key == "html":
                self._send(200, saved["exports"]["html_report"].encode(), "text/html; charset=utf-8",
                           filename="executive-report.html")
            elif key == "markdown":
                self._send(200, saved["exports"]["markdown_report"].encode(), "text/markdown; charset=utf-8",
                           filename="executive-report.md")
            elif key == "integrity":
                self._send(200, saved["exports"]["integrity_json"].encode(), "application/json; charset=utf-8",
                           filename="integrity-manifest.json")
            else:
                self._send(200, saved["bundle"], "application/zip", filename="energy-edge-audit-bundle.zip")
            return
        self._json(404, {"error": "not found"})

    @staticmethod
    def _parse_multipart(content_type: str, body: bytes) -> dict[str, tuple[str | None, bytes]]:
        header = (f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n").encode("ascii", errors="strict")
        message = BytesParser(policy=email_policy.default).parsebytes(header + body)
        if not message.is_multipart():
            raise ValueError("request must use multipart/form-data")
        fields: dict[str, tuple[str | None, bytes]] = {}
        for part in message.iter_parts():
            if part.get_content_disposition() != "form-data":
                continue
            name = part.get_param("name", header="content-disposition")
            if not isinstance(name, str) or name in fields:
                raise ValueError("multipart fields must have unique names")
            fields[name] = (part.get_filename(), part.get_payload(decode=True) or b"")
        return fields

    def _read_json_body(self, *, limit: int = 2 * 1024 * 1024) -> Any:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("invalid Content-Length") from exc
        if length <= 0 or length > limit:
            raise ValueError(f"JSON request must be between 1 byte and {limit} bytes")
        content_type = self.headers.get("Content-Type", "").split(";",1)[0].strip().lower()
        if content_type != "application/json":
            raise ValueError("request Content-Type must be application/json")
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid UTF-8 JSON body: {exc}") from exc

    def do_POST(self) -> None:
        if not self._host_allowed() or not self._origin_allowed():
            self._json(403, {"error": "request origin or Host is not allowed"})
            return
        request_path = urlsplit(self.path).path
        if request_path.startswith("/api/fleet/"):
            if self.server.fleet_store is None:
                self._json(503, {"error": "Fleet event storage is disabled. Restart the local portal with --history-db."})
                return
            try:
                body = self._read_json_body()
                if request_path == "/api/fleet/ingest":
                    if isinstance(body,list):
                        events = body
                    elif isinstance(body,dict) and isinstance(body.get("events"),list):
                        events = body["events"]
                    elif isinstance(body,dict):
                        events = [body]
                    else:
                        raise ValueError("fleet ingest body must be an event object or an events array")
                    result = self.server.fleet_store.ingest(events)
                    self._json(202, result)
                    return
                if request_path == "/api/fleet/policies":
                    result = self.server.fleet_store.set_policy(body)
                    self._json(200, result)
                    return
                triage_match = re.fullmatch(
                    r"/api/fleet/alerts/([a-f0-9]{32})/(acknowledge|resolve)", request_path
                )
                if triage_match:
                    if not isinstance(body,dict):
                        raise ValueError("alert triage body must be an object")
                    result = self.server.fleet_store.triage_alert(
                        triage_match.group(1),triage_match.group(2),
                        actor=body.get("actor","local-operator"),note=body.get("note",""),
                    )
                    self._json(200,result)
                    return
                self._json(404, {"error":"not found"})
            except KeyError as exc:
                self._json(404, {"error":str(exc)})
            except (OSError, ValueError, TypeError) as exc:
                self._json(400, {"error":str(exc)})
            return
        if request_path == "/api/history/clear":
            try:
                with self.server.audit_lock:
                    session_removed = len(self.server.audit_bundles)
                    self.server.audit_bundles.clear()
                if self.server.history_store is not None:
                    database_removed = self.server.history_store.clear()
                    removed = max(session_removed, database_removed)
                    mode = "LOCAL_DATABASE"
                else:
                    removed = session_removed
                    mode = "SESSION_ONLY"
                self._json(200, {"cleared": removed, "mode": mode})
            except (OSError, ValueError) as exc:
                self._json(500, {"error": str(exc)})
            return
        if request_path == "/api/audit/demo":
            try:
                pack_id = "permian-continuity-sensor-health"
                pack = load_builtin_rule_pack(pack_id)
                batch_policy = rule_pack_to_batch_policy(pack)
                now = datetime.now(timezone.utc)
                runs = [
                    ("PERMIAN-DEMO-01", "RUN-A", 0, now),
                    ("PERMIAN-DEMO-01", "RUN-B", 1, now + timedelta(hours=1)),
                    ("PERMIAN-DEMO-02", "RUN-A", 2, now + timedelta(hours=2)),
                ]
                with TemporaryDirectory(prefix="egs-sentinet-synthetic-demo-") as temporary:
                    root = Path(temporary)
                    manifest_runs = []
                    prepared = []
                    for index, (well_id, run_id, offset, start) in enumerate(runs):
                        filename = f"synthetic_{well_id.lower()}_{run_id.lower()}.csv"
                        data_path = root / filename
                        data_path.write_bytes(_synthetic_demo_csv(offset, start))
                        manifest_runs.append({
                            "well_id": well_id, "run_id": run_id, "path": filename,
                        })
                        prepared.append((data_path, well_id, run_id, filename))
                    manifest_path = root / "batch.json"
                    manifest_path.write_text(json.dumps({
                        "schema_version": "egs.energy.batch.v1",
                        "runs": manifest_runs,
                        "policy": batch_policy,
                    }, sort_keys=True), encoding="utf-8")
                    receipt = _mark_synthetic_demo(run_batch(manifest_path))
                    channel_count = len(CHANNELS + ENERGY_CHANNELS)
                    per_channel_budget = max(
                        2, min(
                            MAX_CHART_POINTS,
                            MAX_CHART_POINTS_PER_AUDIT // max(1, len(prepared) * channel_count),
                        )
                    )
                    series = [
                        _make_series(
                            data_path, source_id=f"run-{index + 1}",
                            well_id=well_id, run_id=run_id, source_label=source_label,
                            max_points=per_channel_budget,
                        )
                        for index, (data_path, well_id, run_id, source_label)
                        in enumerate(prepared)
                    ]
                exports = build_audit_exports(receipt, pack)
                archive_buffer = io.BytesIO()
                with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr("audit-receipt.json", exports["receipt_json"])
                    archive.writestr("executive-report.html", exports["html_report"])
                    archive.writestr("executive-report.md", exports["markdown_report"])
                    archive.writestr("integrity-manifest.json", exports["integrity_json"])
                audit_id = __import__("secrets").token_hex(8)
                created_utc = datetime.now(timezone.utc).isoformat(timespec="microseconds")
                summary = _audit_summary(receipt)
                source_label = "SYNTHETIC DEMO · Permian-style recorded telemetry fixtures"
                pack_name = f"{pack.get('name', pack_id)} · v{pack.get('version', '')}"
                bundle = archive_buffer.getvalue()
                saved = {
                    "exports": exports, "bundle": bundle, "summary": summary,
                    "series": series, "created_utc": created_utc,
                    "source_label": source_label, "rule_pack_name": pack_name,
                    "demo": True,
                }
                if self.server.history_store is not None:
                    self.server.history_store.save({
                        "audit_id": audit_id, "created_utc": created_utc,
                        "source_label": source_label, "rule_pack_name": pack_name,
                        "summary": summary, "exports": exports,
                        "bundle": bundle, "series": series,
                    })
                with self.server.audit_lock:
                    self.server.audit_bundles[audit_id] = saved
                    while len(self.server.audit_bundles) > 10:
                        oldest = next(iter(self.server.audit_bundles))
                        self.server.audit_bundles.pop(oldest, None)
                response_record = _audit_public_record(
                    audit_id, saved, self.server.server_address[1]
                )
                response_record["rule_pack_manifest_sha256"] = pack.get("manifest_sha256", "")
                self._json(200, response_record)
            except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile) as exc:
                self._json(400, {"error": str(exc)})
            return

        if request_path != "/api/audit":
            self._json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._json(400, {"error": "invalid Content-Length"})
            return
        if length <= 0 or length > MAX_REQUEST_BYTES:
            self._json(413, {"error": "request must be between 1 byte and 50 MB"})
            return
        try:
            fields = self._parse_multipart(
                self.headers.get("Content-Type", ""), self.rfile.read(length)
            )
            pack_id = fields.get("rule_pack", (None, b""))[1].decode("utf-8").strip()
            raw_runs = fields.get("runs_json")
            if raw_runs is None:
                filename, uploaded = fields.get("file", (None, b""))
                if not filename or not uploaded:
                    raise ValueError("one or more non-empty telemetry files are required")
                requested_runs = [{
                    "file_field": "file", "well_id": "local-upload",
                    "run_id": "single-file-audit",
                }]
            else:
                requested_runs = json.loads(raw_runs[1].decode("utf-8"))
                if not isinstance(requested_runs, list) or not requested_runs:
                    raise ValueError("runs_json must be a non-empty array")
            if len(requested_runs) > MAX_BATCH_FILES:
                raise ValueError(f"batch is limited to {MAX_BATCH_FILES} files")
            pack = load_builtin_rule_pack(pack_id)
            batch_policy = rule_pack_to_batch_policy(pack)
            prepared = []
            seen_fields, seen_ids = set(), set()
            total_bytes, source_labels = 0, []
            with TemporaryDirectory(prefix="egs-energy-edge-") as temporary:
                root = Path(temporary)
                manifest_runs = []
                for index, item in enumerate(requested_runs):
                    if not isinstance(item, dict):
                        raise ValueError("each batch item must be an object")
                    field_name = str(item.get("file_field", ""))
                    if field_name in seen_fields:
                        raise ValueError("each uploaded file field must be unique")
                    seen_fields.add(field_name)
                    filename, uploaded = fields.get(field_name, (None, b""))
                    if not filename or not uploaded:
                        raise ValueError(f"missing uploaded file for batch item {index + 1}")
                    if len(uploaded) > MAX_UPLOAD_BYTES:
                        raise ValueError(f"{filename}: file exceeds the 10 MB per-file limit")
                    total_bytes += len(uploaded)
                    if total_bytes > MAX_REQUEST_BYTES:
                        raise ValueError("combined uploads exceed the 50 MB request limit")
                    safe_name = PurePosixPath(filename.replace("\\", "/")).name
                    suffix = Path(safe_name).suffix.lower()
                    if suffix not in ALLOWED_SUFFIXES:
                        raise ValueError(f"{filename}: extension must be .csv, .json, or .las")
                    well_id = _safe_identifier(item.get("well_id"), "well_id")
                    run_id = _safe_identifier(item.get("run_id"), "run_id")
                    identity = (well_id, run_id)
                    if identity in seen_ids:
                        raise ValueError(f"duplicate well_id/run_id pair: {well_id}/{run_id}")
                    seen_ids.add(identity)
                    data_path = root / f"telemetry_{index:03d}{suffix}"
                    data_path.write_bytes(uploaded)
                    manifest_runs.append({
                        "well_id": well_id, "run_id": run_id, "path": data_path.name,
                    })
                    source_labels.append(safe_name)
                    prepared.append((data_path, well_id, run_id, safe_name))
                manifest_path = root / "batch.json"
                batch_manifest = {
                    "schema_version": "egs.energy.batch.v1",
                    "runs": manifest_runs, "policy": batch_policy,
                }
                manifest_path.write_text(
                    json.dumps(batch_manifest, sort_keys=True), encoding="utf-8"
                )
                receipt = run_batch(manifest_path)
                channel_count = len(CHANNELS + ENERGY_CHANNELS)
                per_channel_budget = max(
                    2, min(
                        MAX_CHART_POINTS,
                        MAX_CHART_POINTS_PER_AUDIT // max(1, len(prepared) * channel_count),
                    )
                )
                series = [
                    _make_series(
                        data_path, source_id=f"run-{index + 1}",
                        well_id=well_id, run_id=run_id, source_label=source_label,
                        max_points=per_channel_budget,
                    )
                    for index, (data_path, well_id, run_id, source_label)
                    in enumerate(prepared)
                ]
            exports = build_audit_exports(receipt, pack)
            archive_buffer = io.BytesIO()
            with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("audit-receipt.json", exports["receipt_json"])
                archive.writestr("executive-report.html", exports["html_report"])
                archive.writestr("executive-report.md", exports["markdown_report"])
                archive.writestr("integrity-manifest.json", exports["integrity_json"])
            audit_id = __import__("secrets").token_hex(8)
            created_utc = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            summary = _audit_summary(receipt)
            source_label = ", ".join(source_labels)
            pack_name = f"{pack.get('name', pack_id)} · v{pack.get('version', '')}"
            bundle = archive_buffer.getvalue()
            saved = {
                "exports": exports, "bundle": bundle, "summary": summary,
                "series": series, "created_utc": created_utc,
                "source_label": source_label, "rule_pack_name": pack_name,
            }
            if self.server.history_store is not None:
                self.server.history_store.save({
                    "audit_id": audit_id, "created_utc": created_utc,
                    "source_label": source_label, "rule_pack_name": pack_name,
                    "summary": summary, "exports": exports,
                    "bundle": bundle, "series": series,
                })
            with self.server.audit_lock:
                self.server.audit_bundles[audit_id] = saved
                while len(self.server.audit_bundles) > 10:
                    oldest = next(iter(self.server.audit_bundles))
                    self.server.audit_bundles.pop(oldest, None)
            response_record = _audit_public_record(
                audit_id, saved, self.server.server_address[1]
            )
            response_record["rule_pack_manifest_sha256"] = pack.get("manifest_sha256", "")
            self._json(200, response_record)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError,
                TypeError, KeyError, zipfile.BadZipFile) as exc:
            self._json(400, {"error": str(exc)})
def create_server(host: str = LOOPBACK_HOST, port: int = DEFAULT_PORT,
                  history_db: str | None = None) -> EnergyPortalServer:
    if host != LOOPBACK_HOST:
        raise ValueError("Energy Edge portal may bind only to 127.0.0.1")
    if not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer from 0 through 65535")
    return EnergyPortalServer((host, port), EnergyPortalHandler, history_db=history_db)


def serve(host: str = LOOPBACK_HOST, port: int = DEFAULT_PORT,
          history_db: str | None = None) -> None:
    server = create_server(host, port, history_db=history_db)
    print(f"Energy Edge local portal: http://127.0.0.1:{server.server_address[1]}")
    print("Offline / read-only mode. Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Energy Edge local portal.")
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the localhost-only Energy Edge upload and audit portal")
    parser.add_argument("--serve", action="store_true", help="start the local browser portal")
    parser.add_argument("--host", default=LOOPBACK_HOST, help="must be 127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--history-db", help="Optional local SQLite path for audit outputs; uploaded source files are never stored")
    args = parser.parse_args(argv)
    if not args.serve:
        parser.print_help()
        return 0
    try:
        serve(args.host, args.port, history_db=args.history_db)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

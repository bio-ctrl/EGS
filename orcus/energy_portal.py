"""Zero-dependency localhost-only Energy Edge upload and audit portal."""
from __future__ import annotations

import argparse
import io
import json
import re
import threading
import zipfile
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

LOOPBACK_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_SUFFIXES = {".csv", ".json", ".las"}


PORTAL_HTML = (Path(__file__).with_name("energy_portal_ui.html")).read_text(encoding="utf-8")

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

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler] | None = None):
        if address[0] != LOOPBACK_HOST:
            raise ValueError("Energy Edge portal may bind only to 127.0.0.1")
        super().__init__(address, handler or EnergyPortalHandler)
        self.audit_bundles: dict[str, dict[str, Any]] = {}
        self.audit_lock = threading.Lock()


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

    def do_GET(self) -> None:
        if not self._host_allowed():
            self._json(403, {"error": "Host header is not allowed"})
            return
        path = urlsplit(self.path).path
        if path == "/":
            self._send(200, PORTAL_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/api/rule-packs":
            try:
                self._json(200, {"rule_packs": list_builtin_rule_packs()})
            except (OSError, ValueError, TypeError) as exc:
                self._json(500, {"error": str(exc)})
            return
        if path == "/api/audits/latest":
            with self.server.audit_lock:
                latest_id = next(reversed(self.server.audit_bundles), None)
                saved = self.server.audit_bundles.get(latest_id) if latest_id else None
            if saved is None:
                self._json(200, {"audit": None})
                return
            root_url = f"http://127.0.0.1:{self.server.server_address[1]}"
            self._json(200, {
                "audit": {
                    "audit_id": latest_id,
                    "summary": saved["summary"],
                    "receipt_sha256": saved["summary"]["receipt_sha256"],
                    "rule_pack_name": saved["rule_pack_name"],
                    "preview_url": root_url + f"/preview/{latest_id}",
                    "downloads": {
                        "receipt": f"/download/{latest_id}/receipt",
                        "html": f"/download/{latest_id}/html",
                        "markdown": f"/download/{latest_id}/markdown",
                        "integrity": f"/download/{latest_id}/integrity",
                        "bundle": f"/download/{latest_id}/bundle.zip",
                    },
                }
            })
            return
        preview = re.fullmatch(r"/preview/([a-f0-9]{16})", path)
        if preview:
            with self.server.audit_lock:
                saved = self.server.audit_bundles.get(preview.group(1))
            if saved is None:
                self._json(404, {"error": "audit not found"})
                return
            self._send(200, saved["exports"]["html_report"].encode("utf-8"),
                       "text/html; charset=utf-8")
            return
        download = re.fullmatch(r"/download/([a-f0-9]{16})/(receipt|html|markdown|integrity|bundle\.zip)", path)
        if download:
            with self.server.audit_lock:
                saved = self.server.audit_bundles.get(download.group(1))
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

    def do_POST(self) -> None:
        if not self._host_allowed() or not self._origin_allowed():
            self._json(403, {"error": "request origin or Host is not allowed"})
            return
        if urlsplit(self.path).path != "/api/audit":
            self._json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._json(400, {"error": "invalid Content-Length"})
            return
        if length <= 0 or length > MAX_UPLOAD_BYTES:
            self._json(413, {"error": "request must be between 1 byte and 10 MB"})
            return
        try:
            content_type = self.headers.get("Content-Type", "")
            fields = self._parse_multipart(content_type, self.rfile.read(length))
            pack_id = fields.get("rule_pack", (None, b""))[1].decode("utf-8").strip()
            filename, uploaded = fields.get("file", (None, b""))
            if not filename or not uploaded:
                raise ValueError("one non-empty telemetry file is required")
            safe_name = PurePosixPath(filename.replace("\\", "/")).name
            suffix = Path(safe_name).suffix.lower()
            if suffix not in ALLOWED_SUFFIXES:
                raise ValueError("file extension must be .csv, .json, or .las")
            if len(uploaded) > MAX_UPLOAD_BYTES:
                raise ValueError("uploaded file exceeds the 10 MB limit")
            pack = load_builtin_rule_pack(pack_id)
            batch_policy = rule_pack_to_batch_policy(pack)
            with TemporaryDirectory(prefix="egs-energy-edge-") as temporary:
                root = Path(temporary)
                data_path = root / ("telemetry" + suffix)
                data_path.write_bytes(uploaded)
                manifest_path = root / "batch.json"
                batch_manifest = {
                    "schema_version": "egs.energy.batch.v1",
                    "runs": [{"well_id": "local-upload", "run_id": "single-file-audit",
                              "path": data_path.name}],
                    "policy": batch_policy,
                }
                manifest_path.write_text(json.dumps(batch_manifest, sort_keys=True), encoding="utf-8")
                receipt = run_batch(manifest_path)
            exports = build_audit_exports(receipt, pack)
            archive_buffer = io.BytesIO()
            with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("audit-receipt.json", exports["receipt_json"])
                archive.writestr("executive-report.html", exports["html_report"])
                archive.writestr("executive-report.md", exports["markdown_report"])
                archive.writestr("integrity-manifest.json", exports["integrity_json"])
            audit_id = __import__("secrets").token_hex(8)
            with self.server.audit_lock:
                self.server.audit_bundles[audit_id] = {
                    "exports": exports, "bundle": archive_buffer.getvalue(),
                    "summary": _audit_summary(receipt),
                    "rule_pack_name": f"{pack.get('name', pack_id)} · v{pack.get('version', '')}",
                }
                while len(self.server.audit_bundles) > 10:
                    oldest = next(iter(self.server.audit_bundles))
                    self.server.audit_bundles.pop(oldest, None)
            root_url = f"http://127.0.0.1:{self.server.server_address[1]}"
            self._json(200, {
                "audit_id": audit_id,
                "receipt_sha256": receipt.get("receipt_sha256", ""),
                "rule_pack_manifest_sha256": pack.get("manifest_sha256", ""),
                "summary": _audit_summary(receipt),
                "rule_pack_name": f"{pack.get('name', pack_id)} · v{pack.get('version', '')}",
                "preview_url": root_url + f"/preview/{audit_id}",
                "downloads": {
                    "receipt": f"/download/{audit_id}/receipt",
                    "html": f"/download/{audit_id}/html",
                    "markdown": f"/download/{audit_id}/markdown",
                    "integrity": f"/download/{audit_id}/integrity",
                    "bundle": f"/download/{audit_id}/bundle.zip",
                },
            })
        except (OSError, UnicodeDecodeError, ValueError, TypeError, KeyError, zipfile.BadZipFile) as exc:
            self._json(400, {"error": str(exc)})


def create_server(host: str = LOOPBACK_HOST, port: int = DEFAULT_PORT) -> EnergyPortalServer:
    if host != LOOPBACK_HOST:
        raise ValueError("Energy Edge portal may bind only to 127.0.0.1")
    if not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer from 0 through 65535")
    return EnergyPortalServer((host, port), EnergyPortalHandler)


def serve(host: str = LOOPBACK_HOST, port: int = DEFAULT_PORT) -> None:
    server = create_server(host, port)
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
    args = parser.parse_args(argv)
    if not args.serve:
        parser.print_help()
        return 0
    try:
        serve(args.host, args.port)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

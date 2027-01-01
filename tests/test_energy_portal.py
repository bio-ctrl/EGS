import hashlib
import io
import json
import threading
import tempfile
import subprocess
import sys
import time
import socket
import unittest
from datetime import datetime, timezone
from pathlib import Path
import urllib.error
import urllib.request
import zipfile

from orcus.energy_portal import create_server


CSV = (
    "timestamp,hookload,weight_on_bit,rotary_rpm,standpipe_pressure,torque,rate_of_penetration\n"
    "2026-12-30T00:00:00Z,300,60,90,10,20,15\n"
    "2026-12-30T00:00:01Z,301,61,91,11,21,14\n"
    "2026-12-30T00:00:02Z,302,62,92,12,22,13\n"
)


class EnergyPortalTests(unittest.TestCase):
    def setUp(self):
        self.server = create_server("127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    @staticmethod
    def multipart(file_name="sample.csv", file_bytes=CSV.encode("utf-8"),
                  pack_id="standpipe-hookload-envelope"):
        boundary = "----EGSEnergyEdgeBoundary7MA4YWxk"
        chunks = []
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"rule_pack\"\r\n\r\n"
            f"{pack_id}\r\n".encode("utf-8")
        )
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{file_name}\"\r\n"
            "Content-Type: text/csv\r\n\r\n".encode("utf-8") + file_bytes + b"\r\n"
        )
        chunks.append(f"--{boundary}--\r\n".encode("ascii"))
        return boundary, b"".join(chunks)



    @staticmethod
    def multipart_batch(files, pack_id="permian-continuity-sensor-health"):
        boundary = "----EGSEnergyFleetBoundary9X1P"
        chunks = []
        runs = []
        for index, (filename, file_bytes, well_id, run_id) in enumerate(files):
            field = f"file_{index}"
            runs.append({"file_field": field, "well_id": well_id, "run_id": run_id})
            chunks.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
                f"filename=\"{filename}\"\r\nContent-Type: text/csv\r\n\r\n".encode("utf-8")
                + file_bytes + b"\r\n"
            )
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"runs_json\"\r\n\r\n"
            f"{json.dumps(runs)}\r\n".encode("utf-8")
        )
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"rule_pack\"\r\n\r\n"
            f"{pack_id}\r\n".encode("utf-8")
        )
        chunks.append(f"--{boundary}--\r\n".encode("ascii"))
        return boundary, b"".join(chunks)

    def request(self, path, *, body=None, headers=None, method=None):
        request = urllib.request.Request(
            self.base + path, data=body, headers=headers or {}, method=method,
        )
        return urllib.request.urlopen(request, timeout=5)

    def test_local_ui_pack_list_upload_audit_preview_and_download_bundle(self):
        with self.request("/") as response:
            page = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn("drilling data", page)
            self.assertIn("127.0.0.1", page)
            self.assertIn("SENTINET WORKSPACE", page)
            self.assertIn("Telemetry samples by well", page)
            self.assertIn("Market position &amp; competitive landscape", page)
            self.assertIn("Recorded telemetry · adaptive channel view", page)
            self.assertIn("Audit history", page)
            self.assertIn("Local workspace settings", page)
            self.assertIn("Fleet command", page)
            self.assertIn("Node roster", page)
            self.assertIn("Alert triage", page)
            self.assertIn("/api/fleet/ingest", page)
            self.assertIn("multiple required aria-label=", page)
            self.assertIn("Run Instant Demo Audit", page)
            self.assertIn("clearly labelled synthetic evidence", page)
        with self.request("/api/audits/latest") as response:
            self.assertIsNone(json.loads(response.read())["audit"])
        with self.request("/api/rule-packs") as response:
            packs = json.loads(response.read())
            self.assertEqual(len(packs["rule_packs"]), 3)
        with self.request("/api/settings") as response:
            settings = json.loads(response.read())
            self.assertFalse(settings["history_persistence"])
            self.assertFalse(settings["source_files_persisted"])
            self.assertEqual(settings["max_chart_points_per_audit"], 20000)

        boundary, body = self.multipart()
        with self.request("/api/audit", body=body, method="POST", headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        }) as response:
            result = json.loads(response.read())
            self.assertEqual(response.status, 200)
        self.assertEqual(len(result["receipt_sha256"]), 64)
        self.assertEqual(len(result["rule_pack_manifest_sha256"]), 64)
        self.assertEqual(result["summary"]["sample_count"], 3)
        self.assertEqual(result["summary"]["well_count"], 1)
        self.assertEqual(result["summary"]["run_count"], 1)
        self.assertEqual(result["summary"]["finding_count"], sum(result["summary"]["flag_counts"].values()))
        self.assertEqual(sum(x["count"] for x in result["summary"]["finding_categories"]), result["summary"]["finding_count"])
        with self.request("/api/audits/latest") as response:
            latest = json.loads(response.read())["audit"]
            self.assertEqual(latest["audit_id"], result["audit_id"])
            self.assertEqual(latest["summary"]["sample_count"], 3)
        with self.request("/api/audits/" + result["audit_id"]) as response:
            detail = json.loads(response.read())
            self.assertEqual(detail["audit_id"], result["audit_id"])
            self.assertEqual(detail["series_sources"][0]["source_id"], "run-1")
        with self.request(
            "/api/audits/" + result["audit_id"] + "/series?source=run-1&channel=hookload"
        ) as response:
            series = json.loads(response.read())
            self.assertEqual(series["point_count"], 3)
            self.assertEqual([point["value"] for point in series["points"]], [300.0, 301.0, 302.0])
            self.assertEqual(series["unit"], "kN")
        with self.request("/api/history") as response:
            history = json.loads(response.read())
            self.assertEqual(history["mode"], "SESSION_ONLY")
            self.assertEqual(len(history["items"]), 1)
        with urllib.request.urlopen(result["preview_url"], timeout=5) as response:
            preview = response.read().decode("utf-8")
            self.assertIn("Executive Fleet Audit", preview)
            self.assertIn("RECEIPT HASH VERIFIED", preview)
        with self.request(result["downloads"]["receipt"]) as response:
            receipt = json.loads(response.read())
            self.assertEqual(receipt["mode"], "READ_ONLY_SHADOW_REPLAY")
        with self.request(result["downloads"]["integrity"]) as response:
            integrity = json.loads(response.read())
            self.assertEqual(integrity["hash_algorithm"], "SHA-256")
        with self.request(result["downloads"]["bundle"]) as response:
            archive = zipfile.ZipFile(io.BytesIO(response.read()))
            self.assertEqual(set(archive.namelist()), {
                "audit-receipt.json", "executive-report.html",
                "executive-report.md", "integrity-manifest.json",
            })






    def test_local_fleet_ingest_rollup_node_detail_and_alert_triage(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "sentinet.sqlite3"
            server = create_server("127.0.0.1", 0, history_db=str(database))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                def request(path, *, payload=None, method="GET"):
                    data = None if payload is None else json.dumps(payload).encode("utf-8")
                    headers = {"Content-Type":"application/json"} if data is not None else {}
                    req = urllib.request.Request(base+path,data=data,headers=headers,method=method)
                    return urllib.request.urlopen(req,timeout=5)

                with request("/api/settings") as response:
                    settings=json.loads(response.read())
                    self.assertTrue(settings["fleet_event_ingestion"])
                    self.assertEqual(settings["fleet_event_persistence"],"LOCAL_SQLITE")
                with request("/api/fleet") as response:
                    self.assertEqual(json.loads(response.read())["node_count"],0)

                with request("/api/fleet/policies",payload={
                    "site_id":"SITE-HTTP","node_id":"*","offline_after_seconds":30,
                    "max_power_kw":50,"max_temperature_c":80,
                },method="POST") as response:
                    policy=json.loads(response.read())
                    self.assertEqual(policy["site_id"],"SITE-HTTP")

                event={
                    "schema_version":"egs.sentinet.node.v1",
                    "event_id":"portal-event-001",
                    "site_id":"SITE-HTTP",
                    "node_id":"EDGE-01",
                    "observed_utc":datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),
                    "health_status":"degraded",
                    "uptime_seconds":9000,
                    "metrics":{"power_kw":75.5,"energy_kwh":1200.0,"temperature_c":55.0},
                }
                with request("/api/fleet/ingest",payload={"events":[event]},method="POST") as response:
                    ingest=json.loads(response.read())
                    self.assertEqual(response.status,202)
                    self.assertEqual(ingest["accepted"],1)
                    self.assertEqual(ingest["duplicates"],0)
                with request("/api/fleet/ingest",payload=event,method="POST") as response:
                    duplicate=json.loads(response.read())
                    self.assertEqual(duplicate["duplicates"],1)
                with request("/api/fleet?site_id=SITE-HTTP") as response:
                    snapshot=json.loads(response.read())
                    self.assertEqual(snapshot["node_count"],1)
                    site=snapshot["sites"][0]
                    self.assertEqual(site["total_power_kw"],75.5)
                    self.assertEqual(site["total_energy_kwh"],1200.0)
                    self.assertEqual(site["degraded_count"],1)
                with request("/api/fleet/nodes/EDGE-01?site_id=SITE-HTTP") as response:
                    detail=json.loads(response.read())
                    self.assertEqual(detail["node"]["node_id"],"EDGE-01")
                    self.assertEqual(detail["events"][0]["metrics"]["power_kw"],75.5)

                with request("/api/fleet/alerts") as response:
                    alerts=json.loads(response.read())["items"]
                    self.assertEqual({item["code"] for item in alerts},{
                        "DEVICE_HEALTH_DEGRADED","POWER_LIMIT_BREACH"
                    })
                power_alert=next(item for item in alerts if item["code"]=="POWER_LIMIT_BREACH")
                with request("/api/fleet/alerts/"+power_alert["alert_id"]+"/acknowledge",
                             payload={"actor":"field-ops","note":"Reviewing local node"},method="POST") as response:
                    self.assertEqual(json.loads(response.read())["status"],"ACKNOWLEDGED")
                with request("/api/fleet?site_id=SITE-HTTP") as response:
                    self.assertEqual(json.loads(response.read())["open_alert_count"],2)
                with request("/api/fleet/alerts/"+power_alert["alert_id"]+"/resolve",
                             payload={"actor":"field-ops","note":"Reviewed"},method="POST") as response:
                    self.assertEqual(json.loads(response.read())["status"],"RESOLVED")

                changed=dict(event)
                changed["metrics"]={"power_kw":10.0,"energy_kwh":1200.0,"temperature_c":55.0}
                with self.assertRaises(urllib.error.HTTPError) as context:
                    request("/api/fleet/ingest",payload=changed,method="POST")
                self.assertEqual(context.exception.code,400)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_portal_cli_server_boots_and_serves_fleet_api_with_history_db(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "cli-sentinet.sqlite3"
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            process = subprocess.Popen(
                [
                    sys.executable, "-m", "orcus.energy_portal", "--serve",
                    "--host", "127.0.0.1", "--port", str(port),
                    "--history-db", str(database),
                ],
                cwd=Path(__file__).resolve().parents[1],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
            )
            base = f"http://127.0.0.1:{port}"
            deadline = time.monotonic() + 10.0
            try:
                response = None
                last_error = None
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        self.fail(f"Portal CLI exited before HTTP readiness (exit {process.returncode})")
                    try:
                        with urllib.request.urlopen(base + "/api/settings", timeout=1) as ready:
                            response = json.loads(ready.read())
                        break
                    except (OSError, urllib.error.URLError) as exc:
                        last_error = exc
                        time.sleep(0.1)
                self.assertIsNotNone(response, f"Portal CLI did not become HTTP-ready: {last_error}")
                self.assertTrue(response["fleet_event_ingestion"])
                with urllib.request.urlopen(base + "/api/fleet", timeout=3) as fleet:
                    self.assertEqual(json.loads(fleet.read())["node_count"], 0)
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)

    def test_fleet_api_requires_explicit_persistent_sqlite_mode(self):
        with self.assertRaises(urllib.error.HTTPError) as context:
            self.request("/api/fleet")
        self.assertEqual(context.exception.code,503)
        with self.assertRaises(urllib.error.HTTPError) as context:
            self.request("/api/fleet/ingest",body=b'{"events":[]}',headers={
                "Content-Type":"application/json",
            },method="POST")
        self.assertEqual(context.exception.code,503)

    def test_instant_demo_audit_is_labelled_synthetic_and_has_valid_receipt(self):
        with self.request("/api/audit/demo", method="POST") as response:
            demo = json.loads(response.read())
            self.assertEqual(response.status, 200)
        self.assertTrue(demo["demo"])
        self.assertEqual(demo["summary"]["evidence_class"], "SYNTHETIC_DEMO")
        self.assertEqual(demo["summary"]["well_count"], 2)
        self.assertEqual(demo["summary"]["run_count"], 3)
        self.assertEqual(demo["summary"]["sample_count"], 72)
        self.assertGreater(demo["summary"]["finding_count"], 0)
        self.assertEqual(len(demo["series_sources"]), 3)

        with self.request(demo["downloads"]["receipt"]) as response:
            receipt = json.loads(response.read())
        self.assertEqual(receipt["evidence_class"], "SYNTHETIC_DEMO")
        stable = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
        canonical = json.dumps(
            stable, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
        self.assertEqual(
            hashlib.sha256(canonical).hexdigest(), receipt["receipt_sha256"]
        )

        with urllib.request.urlopen(demo["preview_url"], timeout=5) as response:
            report = response.read().decode("utf-8")
        self.assertIn("SYNTHETIC_DEMO", report)
        with self.request("/api/audits/latest") as response:
            latest = json.loads(response.read())["audit"]
        self.assertTrue(latest["demo"])
        self.assertEqual(latest["audit_id"], demo["audit_id"])
        with self.request(
            "/api/audits/" + demo["audit_id"] + "/series?source=run-1&channel=hookload"
        ) as response:
            series = json.loads(response.read())
        self.assertEqual(series["point_count"], 24)

    def test_multi_well_multi_run_upload_and_adaptive_series(self):
        second = CSV.replace(
            "2026-12-30T00:00:00Z,300,60,90,10,20,15",
            "2026-12-30T00:00:00Z,410,70,100,12,25,18",
        ).replace(
            "2026-12-30T00:00:01Z,301,61,91,11,21,14",
            "2026-12-30T00:00:01Z,411,71,101,13,26,17",
        ).replace(
            "2026-12-30T00:00:02Z,302,62,92,12,22,13",
            "2026-12-30T00:00:02Z,412,72,102,14,27,16",
        ).encode("utf-8")
        boundary, body = self.multipart_batch([
            ("well-a-run-1.csv", CSV.encode("utf-8"), "WELL-A", "RUN-1"),
            ("well-a-run-2.csv", second, "WELL-A", "RUN-2"),
            ("well-b-run-1.csv", CSV.encode("utf-8"), "WELL-B", "RUN-1"),
        ])
        with self.request("/api/audit", body=body, method="POST", headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        }) as response:
            audit = json.loads(response.read())
            self.assertEqual(response.status, 200)
        summary = audit["summary"]
        self.assertEqual(summary["well_count"], 2)
        self.assertEqual(summary["run_count"], 3)
        self.assertEqual(summary["sample_count"], 9)
        self.assertEqual(len(audit["series_sources"]), 3)
        self.assertEqual(
            {item["run_id"] for item in audit["series_sources"]},
            {"RUN-1", "RUN-2"},
        )
        with self.request(
            "/api/audits/" + audit["audit_id"] + "/series?source=run-2&channel=hookload"
        ) as response:
            series = json.loads(response.read())
        self.assertEqual([point["value"] for point in series["points"]], [410.0, 411.0, 412.0])





    def test_batch_rejects_duplicate_well_run_identity(self):
        boundary, body = self.multipart_batch([
            ("first.csv", CSV.encode("utf-8"), "WELL-A", "RUN-1"),
            ("second.csv", CSV.encode("utf-8"), "WELL-A", "RUN-1"),
        ])
        request = urllib.request.Request(
            self.base + "/api/audit", data=body, method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(caught.exception.code, 400)
        payload = json.loads(caught.exception.read())
        self.assertIn("duplicate well_id/run_id pair", payload["error"])

    def test_adaptive_chart_series_is_bounded_and_includes_endpoints(self):
        rows = ["timestamp,hookload,weight_on_bit,rotary_rpm,standpipe_pressure,torque,rate_of_penetration"]
        for index in range(1201):
            rows.append(
                f"2026-12-30T00:{index // 60:02d}:{index % 60:02d}Z,{300 + (index % 40)},60,90,10,20,15"
            )
        data = ("\n".join(rows) + "\n").encode("utf-8")
        boundary, body = self.multipart("long-run.csv", data)
        with self.request("/api/audit", body=body, method="POST", headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        }) as response:
            audit = json.loads(response.read())
        with self.request(
            "/api/audits/" + audit["audit_id"] + "/series?source=run-1&channel=hookload"
        ) as response:
            series = json.loads(response.read())
        self.assertEqual(series["sample_count"], 1201)
        self.assertLessEqual(series["point_count"], 600)
        self.assertEqual(series["points"][0]["sample"], 1)
        self.assertEqual(series["points"][-1]["sample"], 1201)

    def test_opt_in_sqlite_history_survives_restart_without_persisting_source_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "history" / "sentinet.sqlite3"
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=2)

            self.server = create_server("127.0.0.1", 0, history_db=str(database))
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

            with self.request("/api/settings") as response:
                settings = json.loads(response.read())
                self.assertTrue(settings["history_persistence"])
                self.assertFalse(settings["source_files_persisted"])

            boundary, body = self.multipart()
            with self.request("/api/audit", body=body, method="POST", headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            }) as response:
                audit = json.loads(response.read())
            audit_id = audit["audit_id"]
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=2)

            self.server = create_server("127.0.0.1", 0, history_db=str(database))
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

            with self.request("/api/history") as response:
                history = json.loads(response.read())
                self.assertEqual(history["mode"], "LOCAL_DATABASE")
                self.assertEqual(history["items"][0]["audit_id"], audit_id)
            with self.request("/api/audits/latest") as response:
                latest = json.loads(response.read())["audit"]
                self.assertEqual(latest["audit_id"], audit_id)
            with self.request(
                "/api/audits/" + audit_id + "/series?source=run-1&channel=hookload"
            ) as response:
                series = json.loads(response.read())
                self.assertEqual(series["point_count"], 3)
            with self.request("/api/history/clear", method="POST") as response:
                cleared = json.loads(response.read())
                self.assertEqual(cleared["cleared"], 1)
            with self.request("/api/history") as response:
                self.assertEqual(json.loads(response.read())["items"], [])
            self.assertNotIn(CSV.encode("utf-8"), database.read_bytes())

    def test_non_loopback_bind_and_untrusted_hosts_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "only to 127.0.0.1"):
            create_server("0.0.0.0", 0)
        request = urllib.request.Request(self.base + "/", headers={"Host": "example.invalid"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(caught.exception.code, 403)

    def test_cross_origin_post_and_unsupported_file_extension_are_rejected(self):
        boundary, body = self.multipart()
        request = urllib.request.Request(
            self.base + "/api/audit", data=body, method="POST",
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Origin": "http://example.invalid",
            },
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(caught.exception.code, 403)

        boundary, body = self.multipart(file_name="input.exe")
        request = urllib.request.Request(
            self.base + "/api/audit", data=body, method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(caught.exception.code, 400)


if __name__ == "__main__":
    unittest.main()

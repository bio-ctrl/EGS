import io
import json
import threading
import unittest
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
        with self.request("/api/audits/latest") as response:
            self.assertIsNone(json.loads(response.read())["audit"])
        with self.request("/api/rule-packs") as response:
            packs = json.loads(response.read())
            self.assertEqual(len(packs["rule_packs"]), 3)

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

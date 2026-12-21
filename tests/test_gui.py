"""اختبارات واجهة سطح المكتب: PIN، الإعدادات، المصادر، المفاتيح، والتحليل.

بتشغل السيرفر الحقيقي على بورت عشوائي، وبتستخدم سيرفر مزودات وهمي،
فمفيش إنترنت ومفيش أي مفتاح حقيقي.
"""
from __future__ import annotations

import http.cookiejar
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import make_demo_vault  # noqa: E402
import mock_providers  # noqa: E402
from analyzer.gui.server import create_server  # noqa: E402
from analyzer.gui.store import Store  # noqa: E402


class Client:
    """عميل HTTP صغير بكوكيز."""

    def __init__(self, base: str) -> None:
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, method: str, path: str, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("X-Requested-With", "vna")
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with self.opener.open(req, timeout=20) as res:
                return res.status, json.loads(res.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            payload = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(payload or "{}")
            except json.JSONDecodeError:
                return exc.code, {}

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, body=None):
        return self.request("POST", path, body or {})

    def delete(self, path):
        return self.request("DELETE", path)


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.vault = make_demo_vault.build(root / "vault")
        cls.store = Store(root / "settings.json")

        cls.mock = HTTPServer(("127.0.0.1", 0), mock_providers.Handler)
        cls.mock_port = cls.mock.server_address[1]
        threading.Thread(target=cls.mock.serve_forever, daemon=True).start()

        cls.server, cls.app = create_server("127.0.0.1", 0, cls.store)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.mock.shutdown()
        cls.tmp.cleanup()

    # ---------------------------------------------------------------- مساعدات
    def client(self) -> Client:
        return Client(self.base)

    def login(self, pin: str = "441988") -> Client:
        client = self.client()
        status, data = client.post("/api/login", {"pin": pin})
        self.assertEqual(status, 200, data)
        return client

    def configure(self, client: Client) -> None:
        status, data = client.post("/api/settings", {
            "obsidian": {"vault_path": str(self.vault), "reports_dir": "_reports"},
            "providers": {
                "gemini": {"model": "gemini-2.5-flash"},
                "grok": {"model": "grok-4.7"},
            },
        })
        self.assertEqual(status, 200, data)
        settings = self.store.load()
        base = f"http://127.0.0.1:{self.mock_port}"
        settings["providers"]["gemini"]["api_base"] = base + "/gemini/v1beta"
        settings["providers"]["grok"]["api_base"] = base + "/xai/v1"
        self.store.save(settings)

    # -------------------------------------------------------------- الاختبارات
    def test_1_pin_lock(self):
        client = self.client()
        status, _ = client.get("/api/settings")
        self.assertEqual(status, 401)

        status, _ = client.post("/api/login", {"pin": "000000"})
        self.assertEqual(status, 401)

        status, data = client.post("/api/login", {"pin": "441988"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])

        status, data = client.get("/api/settings")
        self.assertEqual(status, 200)
        self.assertTrue(data["settings"]["pin_is_default"])
        self.assertNotIn("pin", data["settings"])

    def test_2_settings_and_sources(self):
        client = self.login()
        self.configure(client)

        status, data = client.get("/api/sources")
        self.assertEqual(status, 200)
        obsidian = data["sources"]["obsidian"]
        self.assertTrue(obsidian["ok"])
        kinds = {group["kind"] for group in obsidian["groups"]}
        self.assertIn("folder", kinds)
        folders = [item for group in obsidian["groups"] if group["kind"] == "folder" for item in group["items"]]
        self.assertIn("Projects/nile-tracker", [item["id"] for item in folders])

        notion = data["sources"]["notion"]
        self.assertFalse(notion["configured"])
        self.assertIn("توكن", notion["message"])

    def test_3_keys_test_and_fallback(self):
        client = self.login()
        self.configure(client)

        status, _ = client.post("/api/keys", {"provider": "gemini", "key": "bad-key-1234567890", "label": "وحش"})
        self.assertEqual(status, 200)
        status, _ = client.post("/api/keys", {"provider": "gemini", "key": "good-key-1234567890", "label": "شغال"})
        self.assertEqual(status, 200)

        status, data = client.get("/api/settings")
        keys = data["settings"]["providers"]["gemini"]["keys"]
        self.assertEqual(len(keys), 2)
        self.assertTrue(keys[0]["primary"])
        self.assertNotIn("key", keys[0])
        self.assertIn("•", keys[0]["hint"])

        bad_id = keys[0]["id"]
        status, data = client.post("/api/keys/test", {"provider": "gemini", "id": bad_id})
        self.assertEqual(status, 200)
        self.assertFalse(data["result"]["ok"])

        good_id = keys[1]["id"]
        status, data = client.post("/api/keys/test", {"provider": "gemini", "id": good_id})
        self.assertEqual(status, 200)
        self.assertTrue(data["result"]["ok"])

        status, data = client.post("/api/analyze", {
            "source": "obsidian", "kind": "folder", "id": "Projects/nile-tracker",
        })
        self.assertEqual(status, 200, data)
        job_id = data["job_id"]

        job = None
        for _ in range(60):
            status, payload = client.get("/api/jobs/" + job_id)
            self.assertEqual(status, 200)
            job = payload["job"]
            if job["status"] != "running":
                break
            time.sleep(0.2)

        self.assertEqual(job["status"], "done", job.get("error"))
        result = job["result"]
        self.assertEqual(result["analysis"]["progress_percent"], 62)
        self.assertEqual(len(result["analysis"]["tasks"]), 3)
        self.assertTrue(result["analysis"]["next_task"]["title"])
        self.assertTrue(result["analysis"]["explanation"]["sections"])
        self.assertEqual(result["meta"]["files"], 6)
        self.assertTrue(result["attempts"], "لازم يكون فيه محاولة فاشلة مسجلة")
        self.assertIn("وحش", [a["key"] for a in result["attempts"]])

        reports = list((self.vault / "_reports").glob("nile-tracker-*.md"))
        self.assertTrue(reports)
        newest = max(reports, key=lambda path: path.stat().st_mtime)
        text = newest.read_text(encoding="utf-8")
        self.assertIn("المهمة الجاية", text)

    def test_4_switch_primary_key(self):
        client = self.login()
        self.configure(client)
        status, data = client.get("/api/settings")
        keys = data["settings"]["providers"]["gemini"]["keys"]
        if len(keys) < 2:
            self.skipTest("محتاج مفتاحين")
        status, data = client.post("/api/keys/primary", {"provider": "gemini", "id": keys[1]["id"]})
        self.assertEqual(status, 200)
        new_keys = data["settings"]["providers"]["gemini"]["keys"]
        self.assertEqual(new_keys[0]["id"], keys[1]["id"])

    def test_5_change_pin(self):
        client = self.login()
        status, _ = client.post("/api/pin", {"current": "999999", "new": "552211"})
        self.assertEqual(status, 400)

        status, data = client.post("/api/pin", {"current": "441988", "new": "552211"})
        self.assertEqual(status, 200)
        self.assertTrue(data["relogin"])

        status, _ = client.get("/api/settings")
        self.assertEqual(status, 401)

        fresh = self.client()
        status, _ = fresh.post("/api/login", {"pin": "552211"})
        self.assertEqual(status, 200)

        status, _ = fresh.post("/api/pin", {"current": "552211", "new": "441988"})
        self.assertEqual(status, 200)

    def test_6_docs_folder_scan_and_analysis(self):
        client = self.login()
        self.configure(client)
        # نبني شجرة فيها توثيق وكود وصور وفولدر مستثنى
        import os
        root = Path(self.tmp.name) / "mixed"
        (root / "docs").mkdir(parents=True)
        (root / "src").mkdir()
        (root / "node_modules").mkdir()
        (root / "docs" / "a.md").write_text("# توثيق\nنص", encoding="utf-8")
        (root / "docs" / "b.md").write_text("# تاني\nنص", encoding="utf-8")
        (root / "src" / "app.py").write_text("print(1)", encoding="utf-8")
        (root / "node_modules" / "lib.md").write_text("# مكتبة", encoding="utf-8")

        status, data = client.post("/api/obsidian/scan", {"path": str(root), "excludes": []})
        self.assertEqual(status, 200)
        scan = data["scan"]
        self.assertEqual(scan["total_docs"], 2)
        self.assertEqual([(f["path"], f["docs"]) for f in scan["folders"]], [("docs", 2)])
        self.assertEqual([e["path"] for e in scan["excluded"]], ["node_modules"])

        # استثناء إضافي بيشيل فولدر التوثيق نفسه
        status, data = client.post("/api/obsidian/scan", {"path": str(root), "excludes": ["docs"]})
        self.assertEqual(data["scan"]["total_docs"], 0)
        self.assertIn("docs", [e["path"] for e in data["scan"]["excluded"]])

        # تحليل فولدر التوثيق بنفس مسار التحليل
        status, job = client.post("/api/analyze", {"source": "local", "kind": "docs-folder", "id": str(root / "docs")})
        self.assertEqual(status, 200, job)
        job_id = job["job_id"]
        for _ in range(60):
            status, payload = client.get("/api/jobs/" + job_id)
            if payload["job"]["status"] != "running":
                break
            time.sleep(0.2)
        result = payload["job"]["result"]
        self.assertEqual(payload["job"]["status"], "done")
        self.assertEqual(result["meta"]["files"], 2)
        self.assertEqual(result["analysis"]["progress_percent"], 62)

    def test_7_folder_picker_reports_cleanly(self):
        client = self.login()
        status, data = client.post("/api/obsidian/pick", {})
        self.assertEqual(status, 200)
        # في بيئة الاختبار مفيش شاشة، فالمتوقع رسالة واضحة أو إلغاء
        self.assertTrue(data.get("cancelled") or data.get("path"))
        if data.get("error"):
            self.assertIsInstance(data["error"], str)

    def test_8_obsidian_rest_errors_are_clear(self):
        client = self.login()
        status, data = client.post("/api/obsidian/test", {"base_url": "http://127.0.0.1:9", "api_key": "x"})
        self.assertEqual(status, 200)
        self.assertFalse(data["connected"])
        self.assertIn("مش قادر أوصل", data["error"])

    def test_9_obsidian_rest_client_against_mock_plugin(self):
        """مسار النجاح: سيرفر بيحاكي إضافة Local REST API."""
        from http.server import BaseHTTPRequestHandler, HTTPServer as _HTTPServer

        files = {"Projects/med/README.md": "# Med\n\nتوثيق", "Projects/med/notes.md": "# ملاحظات"}

        class PluginHandler(BaseHTTPRequestHandler):
            def _json(self, payload, status=200):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.headers.get("Authorization") != "Bearer secret-key":
                    return self._json({"error": "unauthorized"}, 401)
                if self.path == "/":
                    return self._json({"service": "Obsidian Local REST API", "vaultName": "خزنة الاختبار"})
                if self.path == "/vault/":
                    return self._json({"files": {name: "v1" for name in files}})
                if self.path.startswith("/vault/"):
                    name = urllib.parse.unquote(self.path[len("/vault/"):])
                    if name in files:
                        body = files[name].encode()
                        self.send_response(200)
                        self.send_header("Content-Type", "text/markdown")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    return self._json({"error": "not found"}, 404)
                return self._json({"files": {name: "v1" for name in files}})

            def log_message(self, *args):
                pass

        plugin = _HTTPServer(("127.0.0.1", 0), PluginHandler)
        threading.Thread(target=plugin.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{plugin.server_address[1]}"

        client = self.login()
        status, data = client.post("/api/obsidian/test", {"base_url": base, "api_key": "secret-key"})
        self.assertEqual(status, 200)
        self.assertTrue(data["connected"], data)
        self.assertEqual(data["vault_name"], "خزنة الاختبار")
        self.assertEqual(data["files"], 2)

        status, data = client.post("/api/obsidian/vault", {"base_url": base, "api_key": "secret-key"})
        self.assertTrue(data["connected"])
        self.assertEqual(data["folders"], [{"path": "Projects/med", "docs": 2}])

        status, data = client.post("/api/obsidian/test", {"base_url": base, "api_key": "wrong"})
        self.assertFalse(data["connected"])
        self.assertIn("المفتاح غلط", data["error"])

        status, job = client.post("/api/analyze", {"source": "obsidian-rest", "kind": "folder",
                                                   "id": "Projects/med"})
        self.assertEqual(status, 200, job)
        job_id = job["job_id"]
        for _ in range(60):
            status, payload = client.get("/api/jobs/" + job_id)
            if payload["job"]["status"] != "running":
                break
            time.sleep(0.2)
        self.assertEqual(payload["job"]["status"], "done", payload["job"].get("error"))
        self.assertEqual(payload["job"]["result"]["meta"]["files"], 2)
        plugin.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)

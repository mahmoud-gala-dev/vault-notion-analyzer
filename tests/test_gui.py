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


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""سيرفر الواجهة: http.server من المكتبة القياسية، محلي بس (127.0.0.1).

كل المسارات تحت /api محتاجة جلسة بعد الـPIN، وكل طلبات التعديل محتاجة
هيدر X-Requested-With، والكوكيز HttpOnly + SameSite=Strict.
"""
from __future__ import annotations

import json
import mimetypes
import os
import secrets
import threading
import time
import urllib.parse
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .. import __version__
from . import service
from .auth import LoginThrottle, Sessions, hash_pin, validate_pin_format, verify_pin
from .providers import PROVIDERS, ProviderError, ProviderPool
from .store import Store, new_key_id, public_settings

WEB_DIR = Path(__file__).resolve().parent.parent.parent / "web"
COOKIE_NAME = "vna_session"
MAX_BODY = 1_000_000
MAX_JOBS = 3


class App:
    """حالة التطبيق المشتركة."""

    def __init__(self, store: Optional[Store] = None) -> None:
        self.store = store or Store()
        self.settings = self.store.load()
        self.sessions = Sessions()
        self.throttle = LoginThrottle()
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.jobs_lock = threading.Lock()
        self.running = 0

    def reload(self) -> Dict[str, Any]:
        self.settings = self.store.load()
        return self.settings

    def save(self) -> None:
        self.store.save(self.settings)

    # ------------------------------------------------------------------ jobs
    def start_job(self, source: str, kind: str, item_id: str, provider: Optional[str]) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self.jobs_lock:
            if self.running >= MAX_JOBS:
                raise RuntimeError("فيه تحليلات شغالة كتير دلوقتي، استنى شوية وجرب تاني.")
            self.running += 1
            self.jobs[job_id] = {"status": "running", "stage": "بدأنا…", "percent": 0, "result": None, "error": ""}

        snapshot = json.loads(json.dumps(self.settings))  # نسخة مستقلة للثيرد

        def worker() -> None:
            def progress(stage: str, percent: int) -> None:
                with self.jobs_lock:
                    job = self.jobs.get(job_id)
                    if job:
                        job["stage"] = stage
                        job["percent"] = percent

            try:
                result = service.analyze(snapshot, source, kind, item_id, provider, progress)
                with self.jobs_lock:
                    self.jobs[job_id].update({"status": "done", "percent": 100, "result": result, "stage": "خلص"})
            except (ValueError, ProviderError) as exc:
                with self.jobs_lock:
                    self.jobs[job_id].update({"status": "error", "error": str(exc), "stage": "وقف"})
            except Exception as exc:  # noqa: BLE001
                with self.jobs_lock:
                    self.jobs[job_id].update({"status": "error", "error": f"خطأ غير متوقع: {exc}", "stage": "وقف"})
            finally:
                with self.jobs_lock:
                    self.running = max(0, self.running - 1)
                    self.jobs[job_id]["finished_at"] = time.time()

        threading.Thread(target=worker, daemon=True).start()
        return job_id


class Handler(BaseHTTPRequestHandler):
    server_version = "vault-notion-analyzer"
    sys_version = ""

    app: App = None  # type: ignore[assignment]

    # --------------------------------------------------------------- أدوات
    def log_message(self, fmt: str, *args: Any) -> None:  # من غير أي بيانات حساسة
        pass

    def _send(self, status: int, body: bytes, content_type: str, extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: Dict[str, Any], extra: Optional[Dict[str, str]] = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra)

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"ok": False, "error": message})

    def _cookie_token(self) -> str:
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE_NAME:
                return value
        return ""

    def _authed(self) -> bool:
        return self.app.sessions.valid(self._cookie_token())

    def _check_origin(self) -> bool:
        """يسمح بالطلبات من نفس الصفحة المحلية بس."""
        origin = self.headers.get("Origin")
        if origin:
            parsed = urllib.parse.urlparse(origin)
            if parsed.hostname not in ("127.0.0.1", "localhost"):
                return False
        return True

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise ValueError("الطلب كبير جدًا.")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("الطلب مش JSON صالح.")
        if not isinstance(data, dict):
            raise ValueError("الطلب لازم يكون كائن JSON.")
        return data

    # ---------------------------------------------------------------- التوجيه
    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            return self._serve_file("index.html")
        if path.startswith("/static/"):
            return self._serve_file(path[len("/static/"):])
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")

        if path == "/api/status":
            settings = self.app.reload()
            return self._json(200, {
                "ok": True,
                "version": __version__,
                "authenticated": self._authed(),
                "pin_is_default": bool((settings.get("pin") or {}).get("is_default", True)),
            })

        if path.startswith("/api/") and not self._authed():
            return self._error(401, "الجلسة انتهت. ادخل بالـPIN تاني.")

        if path == "/api/settings":
            return self._json(200, {"ok": True, "settings": public_settings(self.app.reload())})

        if path == "/api/sources":
            return self._json(200, {"ok": True, "sources": service.list_items(self.app.reload())})

        if path == "/api/notion/rows":
            database = (query.get("database") or [""])[0]
            if not database:
                return self._error(400, "مفيش قاعدة بيانات محددة.")
            try:
                rows = service.notion_rows(self.app.reload(), database)
                return self._json(200, {"ok": True, "items": rows})
            except Exception as exc:  # noqa: BLE001
                return self._error(400, str(exc))

        if path.startswith("/api/jobs/"):
            job_id = path.rsplit("/", 1)[-1]
            with self.app.jobs_lock:
                job = self.app.jobs.get(job_id)
                if not job:
                    return self._error(404, "التحليل مش موجود.")
                payload = {k: v for k, v in job.items() if k != "finished_at"}
            return self._json(200, {"ok": True, "job": payload})

        return self._error(404, "مش موجود.")

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if self.headers.get("X-Requested-With") != "vna":
            return self._error(400, "طلب غير صالح.")
        if not self._check_origin():
            return self._error(403, "مصدر الطلب مرفوض.")

        try:
            body = self._read_json()
        except ValueError as exc:
            return self._error(400, str(exc))

        if path == "/api/login":
            return self._login(body)

        if path == "/api/logout":
            self.app.sessions.destroy(self._cookie_token())
            return self._json(200, {"ok": True}, {"Set-Cookie": f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"})

        if path.startswith("/api/") and not self._authed():
            return self._error(401, "الجلسة انتهت. ادخل بالـPIN تاني.")

        try:
            if path == "/api/settings":
                return self._save_settings(body)
            if path == "/api/pin":
                return self._change_pin(body)
            if path == "/api/keys":
                return self._add_key(body)
            if path == "/api/keys/primary":
                return self._primary_key(body)
            if path == "/api/keys/test":
                return self._test_key(body)
            if path == "/api/models":
                return self._fetch_models(body)
            if path == "/api/analyze":
                return self._analyze(body)
        except (ValueError, ProviderError) as exc:
            return self._error(400, str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._error(500, f"خطأ غير متوقع: {exc}")

        return self._error(404, "مش موجود.")

    def do_DELETE(self) -> None:  # noqa: N802
        if self.headers.get("X-Requested-With") != "vna":
            return self._error(400, "طلب غير صالح.")
        if not self._authed():
            return self._error(401, "الجلسة انتهت. ادخل بالـPIN تاني.")
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/keys":
            return self._error(404, "مش موجود.")
        query = urllib.parse.parse_qs(parsed.query)
        provider = (query.get("provider") or [""])[0]
        key_id = (query.get("id") or [""])[0]
        settings = self.app.reload()
        provider_cfg = (settings.get("providers") or {}).get(provider)
        if not provider_cfg:
            return self._error(400, "مزود غير معروف.")
        before = len(provider_cfg.get("keys") or [])
        provider_cfg["keys"] = [k for k in (provider_cfg.get("keys") or []) if k.get("id") != key_id]
        if len(provider_cfg["keys"]) == before:
            return self._error(404, "المفتاح مش موجود.")
        self.app.save()
        return self._json(200, {"ok": True, "settings": public_settings(self.app.settings)})

    # ----------------------------------------------------------------- المنطق
    def _login(self, body: Dict[str, Any]) -> None:
        allowed, wait = self.app.throttle.check()
        if not allowed:
            return self._error(429, f"محاولات كتير. استنى {wait} ثانية.")

        pin = str(body.get("pin") or "")
        settings = self.app.reload()
        stored = (settings.get("pin") or {}).get("hash", "")
        if not verify_pin(pin, stored):
            self.app.throttle.fail()
            return self._error(401, "الـPIN غلط.")

        self.app.throttle.reset()
        token = self.app.sessions.create()
        cookie = f"{COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200"
        self._json(200, {
            "ok": True,
            "pin_is_default": bool((settings.get("pin") or {}).get("is_default", True)),
        }, {"Set-Cookie": cookie})

    def _save_settings(self, body: Dict[str, Any]) -> None:
        settings = self.app.reload()

        obsidian = body.get("obsidian") or {}
        if "vault_path" in obsidian:
            settings["obsidian"]["vault_path"] = str(obsidian["vault_path"]).strip()
        if "reports_dir" in obsidian:
            settings["obsidian"]["reports_dir"] = str(obsidian["reports_dir"]).strip() or "_reports"

        notion = body.get("notion") or {}
        if notion.get("clear_token"):
            settings["notion"]["token"] = ""
        elif notion.get("token"):
            settings["notion"]["token"] = str(notion["token"]).strip()
        if "pages" in notion:
            settings["notion"]["pages"] = [p.strip() for p in (notion["pages"] or []) if str(p).strip()]
        if "databases" in notion:
            settings["notion"]["databases"] = [d.strip() for d in (notion["databases"] or []) if str(d).strip()]

        providers = body.get("providers") or {}
        for name in PROVIDERS:
            incoming = providers.get(name) or {}
            target = settings["providers"].setdefault(name, {"model": "", "keys": []})
            if incoming.get("model"):
                target["model"] = str(incoming["model"]).strip()

        if body.get("active_provider") in PROVIDERS:
            settings["active_provider"] = body["active_provider"]
        if body.get("theme") in ("light", "dark", "auto"):
            settings["theme"] = body["theme"]

        self.app.save()
        return self._json(200, {"ok": True, "settings": public_settings(self.app.settings)})

    def _change_pin(self, body: Dict[str, Any]) -> None:
        current = str(body.get("current") or "")
        new = str(body.get("new") or "")
        settings = self.app.reload()
        if not verify_pin(current, (settings.get("pin") or {}).get("hash", "")):
            return self._error(400, "الـPIN الحالي غلط.")
        valid, message = validate_pin_format(new)
        if not valid:
            return self._error(400, message)
        settings["pin"] = {"hash": hash_pin(new), "is_default": False,
                           "updated_at": time.strftime("%Y-%m-%d %H:%M")}
        self.app.save()
        self.app.sessions.clear()  # كل الجلسات القديمة تخرج
        return self._json(200, {"ok": True, "relogin": True})

    def _add_key(self, body: Dict[str, Any]) -> None:
        provider = str(body.get("provider") or "")
        key_value = str(body.get("key") or "").strip()
        label = str(body.get("label") or "").strip()
        if provider not in PROVIDERS:
            return self._error(400, "مزود غير معروف.")
        if len(key_value) < 12:
            return self._error(400, "المفتاح قصير جدًا، اتأكد إنك نسخته كامل.")

        settings = self.app.reload()
        target = settings["providers"].setdefault(provider, {"model": "", "keys": []})
        if any(k.get("key") == key_value for k in target.get("keys", [])):
            return self._error(400, "المفتاح ده متسجل بالفعل.")
        target.setdefault("keys", []).append({
            "id": new_key_id(),
            "label": label or f"مفتاح {len(target.get('keys', [])) + 1}",
            "key": key_value,
            "added": time.strftime("%Y-%m-%d %H:%M"),
        })
        self.app.save()
        return self._json(200, {"ok": True, "settings": public_settings(self.app.settings)})

    def _primary_key(self, body: Dict[str, Any]) -> None:
        provider = str(body.get("provider") or "")
        key_id = str(body.get("id") or "")
        settings = self.app.reload()
        target = (settings.get("providers") or {}).get(provider)
        if not target:
            return self._error(400, "مزود غير معروف.")
        keys = target.get("keys") or []
        index = next((i for i, k in enumerate(keys) if k.get("id") == key_id), -1)
        if index < 0:
            return self._error(404, "المفتاح مش موجود.")
        keys.insert(0, keys.pop(index))
        self.app.save()
        return self._json(200, {"ok": True, "settings": public_settings(self.app.settings)})

    def _test_key(self, body: Dict[str, Any]) -> None:
        provider = str(body.get("provider") or "")
        key_id = str(body.get("id") or "")
        settings = self.app.reload()
        pool = ProviderPool(settings)
        try:
            info = pool.test_key(provider, key_id)
        except ProviderError as exc:
            self._update_key_status(provider, key_id, False, str(exc))
            return self._json(200, {"ok": True, "result": {"ok": False, "message": str(exc)}})
        message = f"شغال — {info['model_count']} موديل متاح"
        if not info.get("model_ok"):
            message += " (الموديل المختار مش في القائمة، غيّره من الإعدادات)"
        self._update_key_status(provider, key_id, True, message)
        return self._json(200, {"ok": True, "result": {
            "ok": True, "message": message, "models": info.get("models", []),
            "latency_ms": info.get("latency_ms", 0), "model_ok": info.get("model_ok", False),
        }})

    def _fetch_models(self, body: Dict[str, Any]) -> None:
        provider = str(body.get("provider") or "")
        pool = ProviderPool(self.app.reload())
        try:
            data = pool.fetch_models(provider)
        except ProviderError as exc:
            return self._json(200, {"ok": True, "models": [], "error": str(exc)})
        return self._json(200, {"ok": True, **data})

    def _update_key_status(self, provider: str, key_id: str, ok: bool, message: str) -> None:
        settings = self.app.reload()
        for key in (settings.get("providers", {}).get(provider, {}).get("keys") or []):
            if key.get("id") == key_id:
                key["last_test"] = {"ok": ok, "message": message, "at": time.strftime("%Y-%m-%d %H:%M")}
                break
        self.app.save()

    def _analyze(self, body: Dict[str, Any]) -> None:
        source = str(body.get("source") or "")
        kind = str(body.get("kind") or "")
        item_id = str(body.get("id") or "")
        provider = body.get("provider") or None
        if source not in ("obsidian", "notion"):
            return self._error(400, "اختار مصدر أول.")
        if not item_id:
            return self._error(400, "اختار عنصر للتحليل.")
        if provider and provider not in PROVIDERS:
            provider = None
        try:
            job_id = self.app.start_job(source, kind, item_id, provider)
        except RuntimeError as exc:
            return self._error(429, str(exc))
        return self._json(200, {"ok": True, "job_id": job_id})

    # --------------------------------------------------------------- الملفات
    def _serve_file(self, relative: str) -> None:
        target = (WEB_DIR / relative).resolve()
        if WEB_DIR.resolve() not in target.parents and target != WEB_DIR.resolve():
            return self._error(403, "غير مسموح.")
        if not target.is_file():
            return self._error(404, "مش موجود.")
        content_type, _ = mimetypes.guess_type(str(target))
        content_type = content_type or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
            content_type += "; charset=utf-8"
        body = target.read_bytes()
        extra = {}
        if target.name == "index.html":
            extra["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline' "
                "https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
                "script-src 'self'; connect-src 'self'"
            )
        self._send(200, body, content_type, extra)


def create_server(host: str = "127.0.0.1", port: int = 8765, store: Optional[Store] = None
                  ) -> Tuple[ThreadingHTTPServer, App]:
    app = App(store)
    handler = type("BoundHandler", (Handler,), {"app": app})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server, app

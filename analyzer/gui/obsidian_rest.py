"""اتصال بـObsidian عن طريق إضافة Local REST API (محلي على الجهاز).

الإضافة: https://community.obsidian.md/plugins/obsidian-local-rest-api
- HTTPS افتراضيًا على البورت 27124، وHTTP (لازم تفعّله من إعدادات الإضافة) على 27123.
- المصادقة: هيدر Authorization: Bearer <المفتاح> (المفتاح في Settings → Local REST API).
- GET / بيرجع حالة السيرفر، وGET /vault/ بيرجع خريطة ملفات الخزنة، وGET /vault/{path} بيرجع الملف.
"""
from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List

DEFAULT_BASE_URL = "http://127.0.0.1:27123"
INSTALL_URL = "https://community.obsidian.md/plugins/obsidian-local-rest-api"


class ObsidianRestError(RuntimeError):
    """خطأ في الاتصال بالإضافة، برسالة عربية واضحة."""


class ObsidianRestClient:
    def __init__(self, base_url: str = DEFAULT_BASE_URL, api_key: str = "", timeout: int = 15) -> None:
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.api_key = (api_key or "").strip()
        self.timeout = timeout

    # ------------------------------------------------------------------ HTTP
    def _request(self, path: str, raw: bool = False):
        url = self.base_url + path
        request = urllib.request.Request(url, method="GET")
        if self.api_key:
            request.add_header("Authorization", f"Bearer {self.api_key}")
        request.add_header("Accept", "application/json")
        context = None
        if url.startswith("https://"):
            # الإضافة بتعمل شهادة موقعة بنفسها؛ بنقبلها محليًا بس
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        try:
            with urllib.request.urlopen(request, timeout=self.timeout, context=context) as response:
                data = response.read()
                return data if raw else json.loads(data.decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise ObsidianRestError(
                    "المفتاح غلط أو مش متسجل. افتح Obsidian → Settings → Local REST API وانسخ الـAPI key تاني."
                ) from exc
            if exc.code == 403:
                raise ObsidianRestError("الإضافة مش بتسمح بالمسار ده (مجلد إعدادات Obsidian محظور).") from exc
            if exc.code == 429:
                raise ObsidianRestError("محاولات كتير بمفتاح غلط. استنى دقيقة وجرب تاني.")
            raise ObsidianRestError(f"الإضافة رجعت خطأ {exc.code}.") from exc
        except urllib.error.URLError as exc:
            raise ObsidianRestError(
                "مش قادر أوصل للإضافة. اتأكد إن Obsidian مفتوح، وإن إضافة Local REST API مفعّلة، "
                f"وإن العنوان صح ({self.base_url})."
            ) from exc
        except json.JSONDecodeError as exc:
            raise ObsidianRestError("رد الإضافة مش JSON — اتأكد من العنوان والبورت.") from exc

    # -------------------------------------------------------------- الواجهة
    def status(self) -> Dict[str, Any]:
        data = self._request("/")
        return data if isinstance(data, dict) else {}

    def vault_name(self) -> str:
        data = self.status()
        for key in ("vaultName", "vault", "name"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        service = data.get("service")
        return service if isinstance(service, str) else ""

    def list_paths(self) -> List[str]:
        return _flatten_paths(self._request("/vault/"))

    def read_text(self, path: str) -> str:
        quoted = urllib.parse.quote(path.lstrip("/"))
        return self._request(f"/vault/{quoted}", raw=True).decode("utf-8", errors="replace")


def _flatten_paths(data: Any, prefix: str = "") -> List[str]:
    """يقبل أكتر من شكل لخريطة الملفات اللي الإضافة بترجعها."""
    paths: List[str] = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, str):
                paths.append(item)
            elif isinstance(item, dict) and item.get("path"):
                paths.append(str(item["path"]))
        return paths
    if not isinstance(data, dict):
        return paths

    for key in ("files", "paths", "children", "items"):
        if key in data:
            nested = _flatten_paths(data[key], prefix)
            if nested:
                return nested

    for key, value in data.items():
        full = f"{prefix}/{key}".lstrip("/") if prefix else key
        if isinstance(value, dict):
            nested = _flatten_paths(value, full)
            if nested:
                paths.extend(nested)
            else:
                paths.append(full)
        elif isinstance(value, str):
            paths.append(full)
    return paths

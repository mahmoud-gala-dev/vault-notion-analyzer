"""تخزين إعدادات الواجهة والمفاتيح في ملف محلي بره الريبو.

المسار الافتراضي: ~/.vault-notion-analyzer/settings.json
صلاحيات الفولدر 0700 والملف 0600، والكتابة بتبقى ذرية (ملف مؤقت ثم استبدال).
"""
from __future__ import annotations

import copy
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .auth import hash_pin

APP_DIR_ENV = "VNA_HOME"
DEFAULT_DIR = Path.home() / ".vault-notion-analyzer"
DEFAULT_PIN = "441988"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "version": 1,
    "pin": {"hash": "", "is_default": True, "updated_at": ""},
    "theme": "auto",
    "obsidian": {"vault_path": "", "reports_dir": "_reports", "excludes": []},
    "obsidian_rest": {"base_url": "http://127.0.0.1:27123", "api_key": ""},
    "notion": {"token": "", "pages": [], "databases": []},
    "providers": {
        "gemini": {"model": "gemini-2.5-flash", "keys": []},
        "grok": {"model": "grok-4.7", "keys": []},
    },
    "active_provider": "gemini",
}


def app_dir() -> Path:
    override = os.environ.get(APP_DIR_ENV, "").strip()
    return Path(override).expanduser() if override else DEFAULT_DIR


class Store:
    """قراءة وكتابة الإعدادات."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else app_dir() / "settings.json"

    # ---------------------------------------------------------------- أساسيات
    def _ensure_dir(self) -> None:
        directory = self.path.parent
        directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass

    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> Dict[str, Any]:
        if not self.path.exists():
            data = copy.deepcopy(DEFAULT_SETTINGS)
            data["pin"] = {
                "hash": hash_pin(DEFAULT_PIN),
                "is_default": True,
                "updated_at": time.strftime("%Y-%m-%d %H:%M"),
            }
            self.save(data)
            return data

        with open(self.path, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        # دمج المفاتيح الناقصة (ترقية من نسخة أقدم)
        merged = copy.deepcopy(DEFAULT_SETTINGS)
        for key, value in data.items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key].update(value)
            else:
                merged[key] = value
        return merged

    def save(self, data: Dict[str, Any]) -> None:
        self._ensure_dir()
        tmp = self.path.with_suffix(".tmp")
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass


# ------------------------------------------------------------------ مساعدات
def mask_key(value: str) -> str:
    """آخر 4 حروف بس، عشان الواجهة تعرض حاجة تعرفها من غير ما تكشف المفتاح."""
    value = (value or "").strip()
    if len(value) <= 4:
        return "•" * len(value)
    return "•" * 6 + value[-4:]


def public_settings(data: Dict[str, Any]) -> Dict[str, Any]:
    """نسخة آمنة للإرسال للواجهة: من غير أي مفتاح كامل."""
    out = copy.deepcopy(data)
    out.pop("pin", None)
    out["pin_is_default"] = bool(data.get("pin", {}).get("is_default", True))
    out["pin_updated_at"] = data.get("pin", {}).get("updated_at", "")

    rest = out.setdefault("obsidian_rest", {})
    rest["api_key_set"] = bool((data.get("obsidian_rest") or {}).get("api_key"))
    rest["api_key_hint"] = mask_key((data.get("obsidian_rest") or {}).get("api_key", "")) if rest["api_key_set"] else ""
    rest.pop("api_key", None)

    notion = out.setdefault("notion", {})
    notion["token_set"] = bool((data.get("notion") or {}).get("token"))
    notion["token_hint"] = mask_key((data.get("notion") or {}).get("token", "")) if notion["token_set"] else ""
    notion.pop("token", None)

    for name, provider in (out.get("providers") or {}).items():
        keys = []
        for index, item in enumerate(provider.get("keys", [])):
            keys.append({
                "id": item.get("id", ""),
                "label": item.get("label", ""),
                "hint": mask_key(item.get("key", "")),
                "added": item.get("added", ""),
                "primary": index == 0,
                "last_test": item.get("last_test") or {},
            })
        provider["keys"] = keys
        provider["has_keys"] = bool(keys)
    return out


def new_key_id() -> str:
    return "k_" + secrets.token_hex(4)

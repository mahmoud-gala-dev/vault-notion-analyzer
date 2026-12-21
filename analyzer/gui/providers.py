"""مزودات الذكاء الاصطناعي: Gemini و Grok، بأكتر من مفتاح وتبديل وfallback.

- كل مزود ليه قائمة مفاتيح، الأول في القائمة هو الأساسي.
- لو مفتاح رجع خطأ مصادقة أو خلصت حصته أو رجع خطأ سيرفر، بنجرب اللي بعده.
- لو كل مفاتيح المزود فشلت، بنروح للمزود التاني لو عنده مفاتيح.
- المفتاح اللي بيفشل بيتحط في تهدئة 10 دقايق، فمش بنضرب عليه في كل قطعة.
- المفاتيح عمرها ما بتتطبع في أي لوج أو رد.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GROK_BASE = "https://api.x.ai/v1"

COOLDOWN_SECONDS = 600
_COOLDOWN: Dict[str, float] = {}

# موديلات مش هتنفع للتحليل: embedding / صور / صوت / TTS
_SKIP_MODEL = re.compile(r"embedding|embed|aqa|tts|imagen|image|veo|audio|live|native-audio", re.I)
# مؤشرات إن الموديل قديم (بياخد وقت أطول أو بيتشال)
_OLD_MODEL = re.compile(r"(^|[-/])(1\.0|1\.5|pro-vision|-00\d)([-/]|$)", re.I)


class ProviderError(RuntimeError):
    """خطأ من مزود، مع نوعه عشان نعرف نكمل ولا نوقف."""

    def __init__(self, message: str, kind: str = "error", status: int = 0) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = status

    @property
    def retry_next_key(self) -> bool:
        return self.kind in ("auth", "quota", "rate", "server", "network", "bad_response")


@dataclass
class ProviderResult:
    data: Dict[str, Any]
    provider: str
    key_label: str
    model: str
    attempts: List[Dict[str, str]] = field(default_factory=list)
    usage: Dict[str, Any] = field(default_factory=dict)


def parse_json(text: str) -> Dict[str, Any]:
    """يستخرج JSON من رد الموديل."""
    text = (text or "").strip()
    if not text:
        raise ProviderError("رد الموديل فاضي.", "bad_response")
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                pass
    raise ProviderError("رد الموديل مش JSON صالح.", "bad_response")


def _request(method: str, url: str, headers: Dict[str, str],
             body: Optional[Dict[str, Any]] = None, timeout: int = 180) -> Dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    for key, value in headers.items():
        request.add_header(key, value)
    if body is not None:
        request.add_header("Content-Type", "application/json")

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", "replace")
        message = payload
        try:
            parsed = json.loads(payload)
            message = (parsed.get("error") or {}).get("message") or parsed.get("message") or payload
        except json.JSONDecodeError:
            pass
        if exc.code in (401, 403):
            raise ProviderError("المفتاح مرفوض أو مش عنده صلاحية.", "auth", exc.code) from exc
        if exc.code == 429:
            raise ProviderError("المفتاح خلصت حصته أو اتحط عليه حد للطلبات.", "quota", exc.code) from exc
        if exc.code == 404:
            raise ProviderError(f"الموديل أو المسار مش موجود: {message}", "model", exc.code) from exc
        if exc.code >= 500:
            raise ProviderError(f"خطأ من السيرفر ({exc.code}).", "server", exc.code) from exc
        raise ProviderError(f"خطأ {exc.code}: {str(message)[:300]}", "error", exc.code) from exc
    except urllib.error.URLError as exc:
        raise ProviderError(f"مش قادر أوصل للمزود: {exc.reason}", "network") from exc
    except json.JSONDecodeError as exc:
        raise ProviderError("رد المزود مش JSON.", "bad_response") from exc


# --------------------------------------------------------------------- Gemini
class GeminiProvider:
    name = "gemini"
    label = "Gemini"

    def generate(self, api_key: str, model: str, prompt: str, schema: Dict[str, Any],
                 api_base: str = "") -> Dict[str, Any]:
        base = (api_base or GEMINI_BASE).rstrip("/")
        url = f"{base}/models/{urllib.parse.quote(model)}:generateContent"
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 8192,
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }
        try:
            data = _request("POST", url, {"x-goog-api-key": api_key}, body)
        except ProviderError as exc:
            if exc.status == 400:
                # بعض الموديلات بترفض responseSchema: نعيد من غيرها
                body["generationConfig"].pop("responseSchema", None)
                data = _request("POST", url, {"x-goog-api-key": api_key}, body)
            else:
                raise

        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason")
            raise ProviderError(f"مفيش رد من الموديل{(' (' + reason + ')') if reason else ''}.", "bad_response")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts)
        parsed = parse_json(text)
        parsed["_usage"] = data.get("usageMetadata", {})
        return parsed

    def list_models(self, api_key: str, api_base: str = "") -> Dict[str, Any]:
        """موديلات Gemini اللي بتدعم generateContent بس."""
        base = (api_base or GEMINI_BASE).rstrip("/")
        data = _request("GET", f"{base}/models?pageSize=1000", {"x-goog-api-key": api_key})
        names = []
        for model in data.get("models", []):
            name = (model.get("name") or "").replace("models/", "")
            methods = model.get("supportedGenerationMethods") or []
            if not name or "generateContent" not in methods or _SKIP_MODEL.search(name):
                continue
            names.append(name)
        return {"models": names}

    def test(self, api_key: str, model: str, api_base: str = "") -> Dict[str, Any]:
        base = (api_base or GEMINI_BASE).rstrip("/")
        data = _request("GET", f"{base}/models?pageSize=100", {"x-goog-api-key": api_key})
        names = [
            m.get("name", "").replace("models/", "")
            for m in data.get("models", [])
            if "generateContent" in (m.get("supportedGenerationMethods") or [])
        ]
        return {"models": names, "model_ok": model in names}


# ----------------------------------------------------------------------- Grok
class GrokProvider:
    name = "grok"
    label = "Grok (xAI)"

    def generate(self, api_key: str, model: str, prompt: str, schema: Dict[str, Any],
                 api_base: str = "") -> Dict[str, Any]:
        base = (api_base or GROK_BASE).rstrip("/")
        headers = {"Authorization": f"Bearer {api_key}"}

        # المسار الأساسي: Responses API مع JSON Schema
        body = {
            "model": model,
            "input": prompt,
            "text": {"format": {"type": "json_schema", "name": "analysis", "schema": schema}},
        }
        try:
            data = _request("POST", f"{base}/responses", headers, body)
            return self._parse_responses(data)
        except ProviderError as exc:
            if exc.kind not in ("model", "error"):
                raise
        # مسار احتياطي: Chat Completions
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }
        data = _request("POST", f"{base}/chat/completions", headers, body)
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError("مفيش رد من Grok.", "bad_response")
        text = (choices[0].get("message") or {}).get("content", "")
        parsed = parse_json(text)
        parsed["_usage"] = data.get("usage", {})
        return parsed

    def _parse_responses(self, data: Dict[str, Any]) -> Dict[str, Any]:
        texts: List[str] = []
        for item in data.get("output") or []:
            if item.get("type") == "message":
                for part in item.get("content") or []:
                    if part.get("type") in ("output_text", "text") and part.get("text"):
                        texts.append(part["text"])
        if not texts and isinstance(data.get("output_text"), str):
            texts.append(data["output_text"])
        if not texts:
            raise ProviderError("رد Grok فاضي.", "bad_response")
        parsed = parse_json("".join(texts))
        parsed["_usage"] = data.get("usage", {})
        return parsed


    def list_models(self, api_key: str, api_base: str = "") -> Dict[str, Any]:
        """موديلات xAI المتاحة للمفتاح ده."""
        base = (api_base or GROK_BASE).rstrip("/")
        data = _request("GET", f"{base}/models", {"Authorization": f"Bearer {api_key}"})
        names = []
        for model in data.get("data", []):
            name = model.get("id") or ""
            if name and not _SKIP_MODEL.search(name):
                names.append(name)
        return {"models": names}

    def test(self, api_key: str, model: str, api_base: str = "") -> Dict[str, Any]:
        base = (api_base or GROK_BASE).rstrip("/")
        data = _request("GET", f"{base}/models", {"Authorization": f"Bearer {api_key}"})
        names = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
        return {"models": names, "model_ok": model in names}


PROVIDERS = {"gemini": GeminiProvider(), "grok": GrokProvider()}


# ----------------------------------------------------------------------- pool
def _suggest_model(models: List[Dict[str, Any]]) -> str:
    """يفضّل موديل flash سريع، وإلا أول واحد مش قديم."""
    if not models:
        return ""
    fresh = [m["id"] for m in models if not m["deprecated"]]
    for name in fresh:
        if "flash" in name.lower():
            return name
    if fresh:
        return fresh[0]
    return models[0]["id"]


class ProviderPool:
    """بيدير المفاتيح والتبديل بين المزودين."""

    def __init__(self, settings: Dict[str, Any]) -> None:
        self.settings = settings

    def _provider_cfg(self, name: str) -> Dict[str, Any]:
        return (self.settings.get("providers") or {}).get(name) or {}

    def _keys(self, name: str) -> List[Dict[str, Any]]:
        keys = [k for k in (self._provider_cfg(name).get("keys") or []) if (k.get("key") or "").strip()]
        now = time.time()
        warm = [k for k in keys if _COOLDOWN.get(f"{name}:{k.get('id')}", 0) < now]
        return warm or keys  # لو كله في تهدئة، نجرب برضه بدل ما نستسلم

    def has_any_key(self) -> bool:
        return any(self._keys(name) for name in PROVIDERS)

    def order(self, preferred: Optional[str]) -> List[str]:
        active = preferred or self.settings.get("active_provider") or "gemini"
        names = [active] + [n for n in PROVIDERS if n != active]
        return [n for n in names if n in PROVIDERS]

    def generate(self, prompt: str, schema: Dict[str, Any],
                 preferred: Optional[str] = None) -> ProviderResult:
        attempts: List[Dict[str, str]] = []
        last_error: Optional[ProviderError] = None

        for name in self.order(preferred):
            provider = PROVIDERS[name]
            cfg = self._provider_cfg(name)
            model = cfg.get("model") or ("gemini-2.5-flash" if name == "gemini" else "grok-4.7")
            api_base = cfg.get("api_base") or ""
            keys = self._keys(name)
            if not keys:
                attempts.append({"provider": name, "key": "—", "result": "مفيش مفاتيح"})
                continue

            for key in keys:
                label = key.get("label") or key.get("id", "")
                try:
                    data = provider.generate(key["key"], model, prompt, schema, api_base)
                    _COOLDOWN.pop(f"{name}:{key.get('id')}", None)
                    return ProviderResult(data, name, label, model, attempts)
                except ProviderError as exc:
                    last_error = exc
                    attempts.append({"provider": name, "key": label, "result": str(exc)})
                    _COOLDOWN[f"{name}:{key.get('id')}"] = time.time() + COOLDOWN_SECONDS
                    if not exc.retry_next_key:
                        break
                    continue

        if last_error is None:
            raise ProviderError("مفيش أي مفتاح متسجل. ضيف مفتاح من الإعدادات.", "auth")
        raise ProviderError(f"كل المفاتيح فشلت. آخر خطأ: {last_error}", last_error.kind, last_error.status)

    def fetch_models(self, provider: str) -> Dict[str, Any]:
        """قائمة الموديلات المتاحة على أول مفتاح للمزود."""
        if provider not in PROVIDERS:
            raise ProviderError("مزود غير معروف.", "error")
        cfg = self._provider_cfg(provider)
        keys = self._keys(provider)
        if not keys:
            raise ProviderError("مفيش مفتاح متسجل للمزود ده. ضيف مفتاح الأول.", "auth")
        key = keys[0]
        info = PROVIDERS[provider].list_models(key["key"], cfg.get("api_base") or "")
        models = [{"id": name, "deprecated": bool(_OLD_MODEL.search(name))} for name in info.get("models", [])]
        models.sort(key=lambda item: (item["deprecated"], item["id"]))
        return {
            "models": models,
            "suggested": _suggest_model(models),
            "key_label": key.get("label") or key.get("id", ""),
            "count": len(models),
        }

    def test_key(self, provider: str, key_id: str) -> Dict[str, Any]:
        if provider not in PROVIDERS:
            raise ProviderError("مزود غير معروف.", "error")
        cfg = self._provider_cfg(provider)
        key = next((k for k in cfg.get("keys", []) if k.get("id") == key_id), None)
        if not key:
            raise ProviderError("المفتاح مش موجود.", "error")
        model = cfg.get("model") or ""
        started = time.time()
        info = PROVIDERS[provider].test(key["key"], model, cfg.get("api_base") or "")
        return {
            "ok": True,
            "models": info.get("models", [])[:12],
            "model_count": len(info.get("models", [])),
            "model_ok": info.get("model_ok", False),
            "latency_ms": int((time.time() - started) * 1000),
        }

"""عميل Gemini: إرسال المحتوى للموديل واستلام تحليل JSON منظم.

بيستخدم urllib من المكتبة القياسية، فمفيش أي اعتماديات خارجية.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from .config import AiConfig


class GeminiError(RuntimeError):
    """خطأ من Gemini برسالة مفهومة."""


def _extract_json(text: str) -> Dict[str, Any]:
    """يستخرج JSON من رد الموديل حتى لو حاطه بين ```."""
    text = (text or "").strip()
    if not text:
        raise GeminiError("رد الموديل فاضي.")
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start:end + 1])
        raise


class GeminiClient:
    """غلاف بسيط على generateContent."""

    def __init__(self, cfg: AiConfig, api_key: str) -> None:
        self.cfg = cfg
        self.api_key = api_key

    def _post(self, model: str, body: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.cfg.api_base.rstrip('/')}/models/{urllib.parse.quote(model)}:generateContent"
        data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(url, data=data, method="POST")
        request.add_header("Content-Type", "application/json")
        request.add_header("x-goog-api-key", self.api_key)

        delay = 2.0
        last_error: Optional[Exception] = None
        for attempt in range(max(1, self.cfg.retries)):
            try:
                with urllib.request.urlopen(request, timeout=self.cfg.timeout_seconds) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                payload = exc.read().decode("utf-8", "replace")
                message = payload
                try:
                    message = json.loads(payload).get("error", {}).get("message", payload)
                except json.JSONDecodeError:
                    pass

                if exc.code in (429, 500, 502, 503, 504):
                    last_error = GeminiError(f"Gemini مشغول ({exc.code}): {message}")
                    if attempt + 1 < self.cfg.retries:
                        print(f"  … الموديل مشغول ({exc.code})، هستنى {delay:.0f} ثانية وأعيد")
                        time.sleep(delay)
                        delay *= 2
                        continue
                    raise last_error
                if exc.code == 400 and "schema" in message.lower():
                    raise GeminiError("SCHEMA:" + message)
                if exc.code in (401, 403):
                    raise GeminiError(
                        "مفتاح Gemini مرفوض. اتأكد إن المفتاح صح وإن Gemini API مفعّل في المشروع بتاعك."
                    )
                if exc.code == 404:
                    raise GeminiError(
                        f"الموديل «{model}» مش موجود على مفتاحك (404): {message}\n"
                        "شغّل: python3 analyze.py --list-models وشوف الأسماء المتاحة، وبعدين --model <name>."
                    )
                raise GeminiError(f"Gemini رجع خطأ {exc.code}: {message}")
            except urllib.error.URLError as exc:
                last_error = GeminiError(f"مش قادر أوصل لـGemini: {exc.reason}")
                if attempt + 1 < self.cfg.retries:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise last_error
        raise last_error or GeminiError("فشل الاتصال بـGemini.")

    def generate_json(self, prompt: str, schema: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """يرسل prompt ويطلب رد JSON منظم."""
        generation: Dict[str, Any] = {
            "temperature": self.cfg.temperature,
            "maxOutputTokens": self.cfg.max_output_tokens,
            "responseMimeType": "application/json",
        }
        if schema:
            generation["responseSchema"] = schema

        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": generation,
        }

        try:
            data = self._post(self.cfg.model, body)
        except GeminiError as exc:
            if str(exc).startswith("SCHEMA:"):
                # بعض الموديلات بترفض responseSchema، بنعيد من غيرها
                generation.pop("responseSchema", None)
                body["generationConfig"] = generation
                data = self._post(self.cfg.model, body)
            else:
                raise

        if data.get("promptFeedback", {}).get("blockReason"):
            raise GeminiError(f"الموديل رفض المحتوى: {data['promptFeedback']['blockReason']}")

        candidates = data.get("candidates") or []
        if not candidates:
            raise GeminiError("مفيش رد من الموديل (candidates فاضية).")

        candidate = candidates[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts)
        finish = candidate.get("finishReason")
        if not text:
            raise GeminiError(f"رد الموديل فاضي (finishReason={finish}).")

        parsed = _extract_json(text)
        if finish == "MAX_TOKENS":
            parsed.setdefault("_warnings", []).append("الرد اتقص بسبب حد التوكنز، جرّب تقلل حجم القطعة.")
        parsed["_usage"] = data.get("usageMetadata", {})
        return parsed

    def list_models(self) -> List[str]:
        """أسماء الموديلات المتاحة على المفتاح ده."""
        url = f"{self.cfg.api_base.rstrip('/')}/models?pageSize=100"
        request = urllib.request.Request(url, method="GET")
        request.add_header("x-goog-api-key", self.api_key)
        try:
            with urllib.request.urlopen(request, timeout=self.cfg.timeout_seconds) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            payload = exc.read().decode("utf-8", "replace")
            raise GeminiError(f"مش قادر أجيب قائمة الموديلات ({exc.code}): {payload[:300]}")
        except urllib.error.URLError as exc:
            raise GeminiError(f"مش قادر أوصل لـGemini: {exc.reason}")

        names: List[str] = []
        for model in data.get("models", []):
            methods = model.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            name = model.get("name", "").replace("models/", "")
            if name:
                names.append(name)
        return sorted(names)

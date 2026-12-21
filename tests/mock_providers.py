#!/usr/bin/env python3
"""سيرفر وهمي لـGemini و Grok معًا، لاختبار واجهة سطح المكتب.

بيحاكي أخطاء كمان حسب المفتاح:
- مفتاح فيه "bad" → 401 (مفتاح مرفوض)
- مفتاح فيه "quota" → 429 (خلصت الحصة)
- أي مفتاح تاني → رد ناجح

الاستخدام:
    python3 tests/mock_providers.py --port 8767
"""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

ANALYSIS = {
    "summary": "مشروع Nile Tracker نظام لإدارة مخزون قطع غيار محطات المعالجة، فيه واجهة React وAPI بـNode.js وقاعدة PostgreSQL.",
    "progress_percent": 62,
    "progress_reason": "خلصت شاشة الأصناف واستلام أمر الشراء، وتقارير PDF مكتملة 60%.",
    "next_task": {
        "title": "إنهاء تقارير PDF واختبارها",
        "detail": "الوحدة مكتملة 60% ومحتاجة استكمال القوالب.",
        "why": "هي الحاجة الوحيدة اللي واقفة قبل التسليم.",
    },
    "tasks": [
        {"title": "إنهاء تقارير PDF", "detail": "استكمال القوالب الثلاثة.", "priority": "عالية"},
        {"title": "متابعة بيانات بوابة الموردين", "detail": "واقف على العميل.", "priority": "عالية"},
        {"title": "جدولة نسخ احتياطي", "detail": "النسخ يدوي حاليًا.", "priority": "متوسطة"},
    ],
    "risks": [
        {"title": "بطء استعلامات الحركات", "detail": "بعد 200 ألف صف.", "severity": "عالية"},
    ],
    "contradictions": [
        {"title": "حالة FEFO", "detail": "ملف بيقول افتراضي وملف بيقول اتأجل.", "sources": ["status.md", "decisions.md"]},
    ],
    "explanation": {
        "simple": "تخيل مخزن قطع غيار كبير، الفني بيطلب القطعة من على الكمبيوتر بدل ما ينزل يدور عليها.",
        "sections": [
            {"title": "اللي بيشتغل", "text": "الأصناف والطلبات.", "example": "طلب فلتر زيت بيتخصم من رصيد طنطا."},
            {"title": "اللي ناقص", "text": "التقارير والصلاحيات.", "example": "مفيش تقرير استهلاك شهري PDF."},
        ],
    },
    "suggestions": [{"title": "فهرس على جدول الحركات", "detail": "على (part_id, created_at)."}],
}


def _key_from(headers, provider):
    if provider == "gemini":
        return headers.get("x-goog-api-key", "")
    return headers.get("Authorization", "").replace("Bearer ", "")


def _key_error(key):
    if "bad" in key:
        return 401, {"error": {"message": "API key not valid. Please pass a valid API key."}}
    if "quota" in key:
        return 429, {"error": {"message": "Quota exceeded for this key."}}
    return None


class Handler(BaseHTTPRequestHandler):
    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/gemini/"):
            key = _key_from(self.headers, "gemini")
            err = _key_error(key)
            if err:
                return self._json(err[1], err[0])
            return self._json({"models": [
                {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-1.5-pro", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                {"name": "models/imagen-3.0", "supportedGenerationMethods": ["predict"]},
            ]})
        if path.startswith("/xai/"):
            key = _key_from(self.headers, "grok")
            err = _key_error(key)
            if err:
                return self._json(err[1], err[0])
            return self._json({"data": [{"id": "grok-4.7"}, {"id": "grok-4"}, {"id": "grok-3-mini"}]})
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            body = {}

        if path.startswith("/gemini/"):
            key = _key_from(self.headers, "gemini")
            err = _key_error(key)
            if err:
                return self._json(err[1], err[0])
            return self._json({
                "candidates": [{"content": {"parts": [{"text": json.dumps(ANALYSIS, ensure_ascii=False)}]},
                                "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 400},
            })

        if path.startswith("/xai/v1/responses"):
            key = _key_from(self.headers, "grok")
            err = _key_error(key)
            if err:
                return self._json(err[1], err[0])
            return self._json({
                "output": [{"type": "message", "content": [
                    {"type": "output_text", "text": json.dumps(ANALYSIS, ensure_ascii=False)}]}],
                "usage": {"input_tokens": 100, "output_tokens": 400},
            })

        if path.startswith("/xai/v1/chat/completions"):
            key = _key_from(self.headers, "grok")
            err = _key_error(key)
            if err:
                return self._json(err[1], err[0])
            return self._json({"choices": [{"message": {"content": json.dumps(ANALYSIS, ensure_ascii=False)}}]})

        self._json({"error": "not found"}, 404)

    def log_message(self, fmt, *args):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    server = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"mock providers على http://127.0.0.1:{args.port}/gemini و /xai")
    server.serve_forever()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""سيرفر Gemini وهمي للاختبار المحلي (من غير أي مفتاح حقيقي).

الاستخدام:
    python3 tests/mock_gemini.py --port 8765
    GEMINI_API_KEY=test python3 analyze.py --api-base http://127.0.0.1:8765/v1beta ...
"""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

ANALYSIS = {
    "summary": "مشروع Nile Tracker نظام لإدارة مخزون قطع غيار محطات المعالجة، فيه واجهة React وAPI بـNode.js وقاعدة PostgreSQL، وبيدير الأصناف وأوامر الشغل وأوامر الشراء بثلاثة أدوار.",
    "status": "خلصت شاشة الأصناف واستلام أمر الشراء بند بند، وتقارير PDF لسه شغالة (60%)، وصلاحيات المشرف تحت الاختبار، وربط بوابة الموردين واقف على بيانات العميل.",
    "risks": [
        {"title": "بطء استعلامات جدول الحركات", "detail": "الاستعلام بطيء بعد 200 ألف صف حسب شكوى فرع طنطا (risks.md).", "severity": "عالية"},
        {"title": "مفيش نسخ احتياطي مجدول", "detail": "النسخ يدوي بالكامل، وده خطر على البيانات (risks.md).", "severity": "عالية"},
        {"title": "مفيش rate limit على المسارات العامة", "detail": "المسارات العامة مفتوحة من غير حد للطلبات (api-notes.md).", "severity": "متوسطة"},
    ],
    "tasks": [
        {"title": "إنهاء تقارير PDF", "detail": "الوحدة مكتملة 60% ومحتاجة استكمال القوالب (status.md).", "priority": "عالية"},
        {"title": "متابعة بيانات بوابة الموردين", "detail": "المشروع واقف لحد ما العميل يبعت بيانات الوصول (status.md).", "priority": "عالية"},
        {"title": "جدولة نسخ احتياطي تلقائي", "detail": "تحويل النسخ من يدوي لمجدول (risks.md).", "priority": "متوسطة"},
    ],
    "contradictions": [
        {"title": "حالة FEFO متعارضة", "detail": "status.md بتقول إن FEFO بقى افتراضي في الصرف، لكن decisions.md بتقول القرار اتأجل للنسخة 1.2.", "sources": ["Projects/nile-tracker/status.md", "Projects/nile-tracker/decisions.md"]},
    ],
    "suggestions": [
        {"title": "فهرس على جدول الحركات", "detail": "إضافة فهرس مركب على (part_id, created_at) لحل البطء."},
        {"title": "تفعيل حد للطلبات", "detail": "rate limit بسيط على المسارات العامة قبل الإطلاق."},
    ],
}


class Handler(BaseHTTPRequestHandler):
    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if "/models" in self.path:
            self._json({"models": [
                {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
            ]})
            return
        self._json({"error": {"message": "not found"}}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        prompt = body.get("contents", [{}])[0].get("parts", [{}])[0].get("text", "")
        response = dict(ANALYSIS)
        match = re.search(r"القطعة (\d+) من (\d+)", prompt)
        if match:
            index = int(match.group(1))
            response["summary"] = f"{ANALYSIS['summary']} (ملخص القطعة {index})."
        self._json({
            "candidates": [{
                "content": {"parts": [{"text": json.dumps(response, ensure_ascii=False)}]},
                "finishReason": "STOP",
            }],
            "usageMetadata": {"promptTokenCount": len(prompt) // 4, "candidatesTokenCount": 400},
        })

    def log_message(self, fmt, *args):  # هدوء
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"mock gemini على http://127.0.0.1:{args.port}/v1beta")
    server.serve_forever()


if __name__ == "__main__":
    main()

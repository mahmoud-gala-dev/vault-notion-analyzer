#!/usr/bin/env python3
"""سيرفر Notion وهمي للاختبار المحلي (من غير توكن حقيقي).

بيحاكي: GET /pages/{id}، GET /blocks/{id}/children، GET /databases/{id}،
POST /databases/{id}/query، POST /search.
"""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

PAGE_ID = "11111111-1111-1111-1111-111111111111"
DB_ID = "22222222-2222-2222-2222-222222222222"

PAGE = {
    "object": "page",
    "id": PAGE_ID,
    "url": "https://www.notion.so/demo",
    "properties": {
        "الاسم": {"type": "title", "title": [{"plain_text": "خطة مشروع Nile Tracker", "type": "text"}]},
        "الحالة": {"type": "select", "select": {"name": "شغال"}},
        "المراجعة": {"type": "date", "date": {"start": "2026-12-20"}},
    },
}

PAGE_BLOCKS = [
    {"object": "block", "id": "b1", "type": "heading_1", "has_children": False,
     "heading_1": {"rich_text": [{"plain_text": "نظرة عامة", "type": "text"}]}},
    {"object": "block", "id": "b2", "type": "paragraph", "has_children": False,
     "paragraph": {"rich_text": [{"plain_text": "المشروع بيغطي المخزون وأوامر الشغل والتقارير.", "type": "text"}]}},
    {"object": "block", "id": "b3", "type": "bulleted_list_item", "has_children": False,
     "bulleted_list_item": {"rich_text": [{"plain_text": "النسخة 1.1 هتضيف تصدير Excel.", "type": "text"}]}},
    {"object": "block", "id": "b4", "type": "to_do", "has_children": False,
     "to_do": {"rich_text": [{"plain_text": "مراجعة صلاحيات المشرف", "type": "text"}], "checked": False}},
    {"object": "block", "id": "b5", "type": "code", "has_children": False,
     "code": {"rich_text": [{"plain_text": "SELECT * FROM parts;", "type": "text"}], "language": "sql"}},
    {"object": "block", "id": "table1", "type": "table", "has_children": True, "table": {}},
]

TABLE_ROWS = [
    {"object": "block", "id": "r1", "type": "table_row", "has_children": False,
     "table_row": {"cells": [[{"plain_text": "البند", "type": "text"}], [{"plain_text": "المسؤول", "type": "text"}]]}},
    {"object": "block", "id": "r2", "type": "table_row", "has_children": False,
     "table_row": {"cells": [[{"plain_text": "تقارير PDF", "type": "text"}], [{"plain_text": "محمود", "type": "text"}]]}},
]

DB = {"object": "database", "id": DB_ID, "url": "https://www.notion.so/db",
      "title": [{"plain_text": "مهام المشروع", "type": "text"}]}

DB_ROWS = [
    {
        "object": "page", "id": "row-1", "url": "https://www.notion.so/row-1",
        "properties": {
            "المهمة": {"type": "title", "title": [{"plain_text": "إنهاء تقارير PDF", "type": "text"}]},
            "الحالة": {"type": "status", "status": {"name": "شغال"}},
            "الأولوية": {"type": "multi_select", "multi_select": [{"name": "عالية"}]},
        },
    },
    {
        "object": "page", "id": "row-2", "url": "https://www.notion.so/row-2",
        "properties": {
            "المهمة": {"type": "title", "title": [{"plain_text": "ربط بوابة الموردين", "type": "text"}]},
            "الحالة": {"type": "status", "status": {"name": "واقف"}},
            "الأولوية": {"type": "multi_select", "multi_select": [{"name": "متوسطة"}]},
        },
    },
]

ROW_BLOCKS = {
    "row-1": [{"object": "block", "id": "rb1", "type": "paragraph", "has_children": False,
               "paragraph": {"rich_text": [{"plain_text": "محتاجة استكمال القوالب والاختبار.", "type": "text"}]}}],
    "row-2": [{"object": "block", "id": "rb2", "type": "paragraph", "has_children": False,
               "paragraph": {"rich_text": [{"plain_text": "مستنية بيانات الوصول من العميل.", "type": "text"}]}}],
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
        path = self.path.split("?")[0]
        if re.fullmatch(r"/v1/pages/[^/]+", path):
            self._json(PAGE)
            return
        if re.fullmatch(r"/v1/databases/[^/]+", path):
            self._json(DB)
            return
        match = re.fullmatch(r"/v1/blocks/([^/]+)/children", path)
        if match:
            block_id = match.group(1)
            if block_id == "table1":
                blocks = TABLE_ROWS
            elif block_id in ROW_BLOCKS:
                blocks = ROW_BLOCKS[block_id]
            else:
                blocks = PAGE_BLOCKS
            self._json({"results": blocks, "has_more": False, "next_cursor": None})
            return
        self._json({"error": "not found", "message": self.path}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        if path.endswith("/query"):
            self._json({"results": DB_ROWS, "has_more": False})
            return
        if path == "/v1/search":
            self._json({"results": [PAGE], "has_more": False})
            return
        self._json({"error": "not found", "message": self.path}, 404)

    def log_message(self, fmt, *args):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    server = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"mock notion على http://127.0.0.1:{args.port}/v1")
    server.serve_forever()


if __name__ == "__main__":
    main()

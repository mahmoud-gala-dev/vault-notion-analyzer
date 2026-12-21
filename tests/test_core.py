"""اختبارات الأداة (من غير إنترنت ومن غير أي مفتاح حقيقي).

التشغيل:
    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import mock_gemini  # noqa: E402
import mock_notion  # noqa: E402
import make_demo_vault  # noqa: E402
from analyzer import cli  # noqa: E402
from analyzer.chunking import build_chunks  # noqa: E402
from analyzer.config import Config, NotionConfig, ObsidianConfig  # noqa: E402
from analyzer.report import build_markdown  # noqa: E402
from analyzer.sources import Document  # noqa: E402
from analyzer.sources import notion as notion_source  # noqa: E402
from analyzer.sources import obsidian as obsidian_source  # noqa: E402
from analyzer.textutil import extract_tags, split_frontmatter, split_text  # noqa: E402


class TextUtilTests(unittest.TestCase):
    def test_frontmatter_and_tags(self):
        text = "---\ntags: [alpha, beta]\nstatus: ok\n---\n# عنوان\n\nنص #gamma\n"
        meta, body = split_frontmatter(text)
        self.assertEqual(meta["tags"], ["alpha", "beta"])
        self.assertIn("# عنوان", body)
        self.assertEqual(extract_tags(text), ["alpha", "beta", "gamma"])

    def test_frontmatter_list_form(self):
        text = "---\ntags:\n  - one\n  - two\n---\nنص\n"
        meta, _ = split_frontmatter(text)
        self.assertEqual(meta["tags"], ["one", "two"])

    def test_split_text_keeps_lines(self):
        text = "\n".join(f"سطر {i}" for i in range(500))
        pieces = split_text(text, 500)
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(piece) <= 500 for piece in pieces))
        self.assertEqual("".join(pieces).replace("\n", ""), text.replace("\n", ""))


class ChunkTests(unittest.TestCase):
    def test_chunks_respect_limit(self):
        docs = [Document("obsidian", f"f{i}.md", f"f{i}.md", "ا" * 2500) for i in range(4)]
        chunks = build_chunks(docs, 4000)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(chunk.chars, 4000)

    def test_single_big_document_is_split(self):
        doc = Document("obsidian", "big.md", "big.md", "ب" * 9000)
        chunks = build_chunks([doc], 4000)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(chunk.chars <= 4000 for chunk in chunks))


class ObsidianTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.vault = make_demo_vault.build(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def cfg(self):
        return ObsidianConfig(vault_path=str(self.vault), reports_dir="_reports")

    def test_folder_selection(self):
        result = obsidian_source.collect(self.cfg(), folder="Projects/nile-tracker", project="nile-tracker")
        refs = [doc.ref for doc in result.documents]
        self.assertEqual(len(refs), 6)
        self.assertNotIn("Projects/other-app/notes.md", refs)

    def test_tag_selection(self):
        result = obsidian_source.collect(self.cfg(), tags=["nile-tracker"], project="nile-tracker")
        refs = [doc.ref for doc in result.documents]
        # ملف الـCSV مفيش عليه وسم، فبيتجاهل لما نفلتر بالوسم
        self.assertEqual(len(refs), 5)
        self.assertIn("Projects/nile-tracker/status.md", refs)
        self.assertNotIn("Projects/nile-tracker/data/parts.csv", refs)
        self.assertFalse(any(ref.startswith("Inbox/") for ref in refs))

    def test_path_keyword_selection(self):
        result = obsidian_source.collect(self.cfg(), path_contains=["nile"], project="nile-tracker")
        self.assertEqual(len(result.documents), 6)

    def test_skips_reports_folder_and_dot_dirs(self):
        result = obsidian_source.collect(self.cfg(), folder="", project="nile-tracker")
        refs = [doc.ref for doc in result.documents]
        self.assertFalse(any(ref.startswith("_reports/") for ref in refs))
        self.assertFalse(any(".obsidian" in ref for ref in refs))

    def test_auto_folder_detection(self):
        result = obsidian_source.collect(self.cfg(), project="nile-tracker")
        self.assertEqual(len(result.documents), 6)


class NotionTests(unittest.TestCase):
    def make_client(self):
        client = notion_source.NotionClient(NotionConfig(), "test-token")
        blocks = [
            {"type": "heading_1", "id": "1", "heading_1": {"rich_text": [{"plain_text": "عنوان", "type": "text"}]}},
            {"type": "paragraph", "id": "2", "paragraph": {"rich_text": [
                {"plain_text": "نص عادي ", "type": "text", "annotations": {}},
                {"plain_text": "بولد", "type": "text", "annotations": {"bold": True}},
            ]}},
            {"type": "bulleted_list_item", "id": "3", "bulleted_list_item": {"rich_text": [{"plain_text": "نقطة", "type": "text"}]}},
            {"type": "to_do", "id": "4", "to_do": {"rich_text": [{"plain_text": "مهمة", "type": "text"}], "checked": True}},
            {"type": "code", "id": "5", "code": {"rich_text": [{"plain_text": "print(1)", "type": "text"}], "language": "python"}},
            {"type": "table_row", "id": "6", "table_row": {"cells": [[{"plain_text": "أ", "type": "text"}], [{"plain_text": "ب", "type": "text"}]]}},
        ]
        client.children = lambda block_id: iter(blocks)  # type: ignore[assignment]
        return client

    def test_blocks_to_markdown(self):
        md = self.make_client().blocks_to_markdown(self.make_client().children("x"))
        self.assertIn("# عنوان", md)
        self.assertIn("**بولد**", md)
        self.assertIn("- نقطة", md)
        self.assertIn("- [x] مهمة", md)
        self.assertIn("```python", md)
        self.assertIn("| أ | ب |", md)

    def test_property_value(self):
        prop = {"type": "multi_select", "multi_select": [{"name": "أ"}, {"name": "ب"}]}
        self.assertEqual(notion_source._property_value(prop), "أ، ب")


class ReportTests(unittest.TestCase):
    def test_markdown_has_all_sections(self):
        analysis = {
            "summary": "ملخص", "status": "حالة",
            "risks": [{"title": "خطر", "detail": "تفاصيل", "severity": "عالية"}],
            "tasks": [{"title": "مهمة", "detail": "تفاصيل", "priority": "متوسطة"}],
            "contradictions": [{"title": "تناقض", "detail": "تفاصيل", "sources": ["a.md"]}],
            "suggestions": [{"title": "اقتراح", "detail": "تفاصيل"}],
        }
        meta = {"generated_at": "2026-12-21 19:00", "model": "gemini-2.5-flash",
                "total_chars": 100, "chunks": 1, "warnings": []}
        result = obsidian_source.SourceResult(name="obsidian")
        result.documents.append(Document("obsidian", "a.md", "a.md", "نص"))
        md = build_markdown("demo", analysis, meta, [result])
        for heading in ("## ملخص المشروع", "## الحالة الحالية", "## المخاطر",
                        "## المهام والخطوات التالية", "## التناقضات", "## اقتراحات"):
            self.assertIn(heading, md)
        self.assertIn("خطر", md)
        self.assertIn("a.md", md)


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.vault = make_demo_vault.build(Path(cls.tmp.name) / "vault")
        cls.out = Path(cls.tmp.name) / "reports"
        cls.server = HTTPServer(("127.0.0.1", 0), mock_gemini.Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.tmp.cleanup()

    def run_cli(self, argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(argv)
        return code, buffer.getvalue()

    def base_args(self):
        return ["--vault", str(self.vault), "--project", "nile-tracker",
                "--source", "obsidian", "--output-dir", str(self.out)]

    def test_dry_run(self):
        code, output = self.run_cli(self.base_args() + ["--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("وضع التجربة", output)
        self.assertIn("القطع: 1", output)
        self.assertFalse(self.out.exists() and any(self.out.iterdir()))

    def test_full_run_writes_report(self):
        os.environ["GEMINI_API_KEY"] = "test-key"
        try:
            code, output = self.run_cli(
                self.base_args() + ["--api-base", f"http://127.0.0.1:{self.port}/v1beta",
                                    "--max-chars", "900"]
            )
        finally:
            os.environ.pop("GEMINI_API_KEY", None)
        self.assertEqual(code, 0, output)

        reports = sorted(self.out.glob("nile-tracker-*.md"))
        raws = sorted(self.out.glob("nile-tracker-*.json"))
        self.assertEqual(len(reports), 1)
        self.assertEqual(len(raws), 1)

        markdown = reports[0].read_text(encoding="utf-8")
        self.assertIn("تحليل مشروع «nile-tracker»", markdown)
        self.assertIn("## المخاطر", markdown)
        self.assertIn("بطء استعلامات جدول الحركات", markdown)

        payload = json.loads(raws[0].read_text(encoding="utf-8"))
        self.assertEqual(payload["meta"]["project"], "nile-tracker")
        self.assertGreaterEqual(payload["meta"]["chunks"], 2)  # لازم يكون قسّم وجمّع
        self.assertTrue(payload["analysis"]["risks"])
        self.assertTrue(payload["sources"]["obsidian"]["documents"])

    def test_missing_key_returns_3(self):
        os.environ.pop("GEMINI_API_KEY", None)
        code, output = self.run_cli(self.base_args())
        self.assertEqual(code, 3)
        self.assertIn("مفيش مفتاح Gemini", output)

    def test_list_models_against_mock(self):
        os.environ["GEMINI_API_KEY"] = "test-key"
        try:
            code, output = self.run_cli(["--list-models",
                                         "--api-base", f"http://127.0.0.1:{self.port}/v1beta"])
        finally:
            os.environ.pop("GEMINI_API_KEY", None)
        self.assertEqual(code, 0)
        self.assertIn("gemini-2.5-flash", output)
        self.assertNotIn("text-embedding", output)

    def test_unknown_project_returns_2(self):
        code, output = self.run_cli(["--vault", str(self.vault), "--project", "does-not-exist",
                                     "--source", "obsidian", "--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("مفيش أي ملفات", output)


class NotionPipelineTests(unittest.TestCase):
    """اختبار مسار Notion كامل عبر سيرفر وهمي."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.out = root / "reports"

        cls.notion_server = HTTPServer(("127.0.0.1", 0), mock_notion.Handler)
        cls.notion_port = cls.notion_server.server_address[1]
        threading.Thread(target=cls.notion_server.serve_forever, daemon=True).start()

        cls.gemini_server = HTTPServer(("127.0.0.1", 0), mock_gemini.Handler)
        cls.gemini_port = cls.gemini_server.server_address[1]
        threading.Thread(target=cls.gemini_server.serve_forever, daemon=True).start()

        cls.config_path = root / "config.json"
        cls.config_path.write_text(json.dumps({
            "notion": {
                "api_base": f"http://127.0.0.1:{cls.notion_port}/v1",
                "pages": [mock_notion.PAGE_ID],
                "databases": [mock_notion.DB_ID],
                "max_items": 10,
            },
            "ai": {"model": "gemini-2.5-flash"},
        }, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.notion_server.shutdown()
        cls.gemini_server.shutdown()
        cls.tmp.cleanup()

    def test_notion_only_run(self):
        os.environ["NOTION_TOKEN"] = "test-token"
        os.environ["GEMINI_API_KEY"] = "test-key"
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer):
                code = cli.main([
                    "--config", str(self.config_path),
                    "--project", "notion-test",
                    "--source", "notion",
                    "--output-dir", str(self.out),
                    "--api-base", f"http://127.0.0.1:{self.gemini_port}/v1beta",
                ])
        finally:
            os.environ.pop("NOTION_TOKEN", None)
            os.environ.pop("GEMINI_API_KEY", None)

        self.assertEqual(code, 0, buffer.getvalue())

        reports = sorted(self.out.glob("notion-test-*.md"))
        raws = sorted(self.out.glob("notion-test-*.json"))
        self.assertEqual(len(reports), 1)
        markdown = reports[0].read_text(encoding="utf-8")
        self.assertIn("خطة مشروع Nile Tracker", markdown)
        self.assertIn("مهام المشروع", markdown)
        self.assertIn("## التناقضات", markdown)

        payload = json.loads(raws[0].read_text(encoding="utf-8"))
        notion_docs = payload["sources"]["notion"]["documents"]
        self.assertEqual(len(notion_docs), 2)
        self.assertEqual({doc["ref"] for doc in notion_docs},
                         {mock_notion.PAGE_ID, mock_notion.DB_ID})


if __name__ == "__main__":
    unittest.main(verbosity=2)

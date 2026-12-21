"""واجهة سطر الأوامر."""
from __future__ import annotations

import argparse
import copy
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .ai import GeminiClient, GeminiError
from .chunking import build_chunks
from .config import (
    Config,
    ProjectConfig,
    config_summary,
    load_config,
    merge_cli_overrides,
    resolve_gemini_key,
    resolve_notion_token,
)
from .prompts import analysis_schema, chunk_prompt, synthesis_prompt
from .report import build_markdown, terminal_summary, write_outputs
from .sources import Document, SourceResult
from .sources import notion as notion_source
from .sources import obsidian as obsidian_source
from .textutil import estimate_tokens, human_chars


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="analyze.py",
        description="تحليل ملفات مشروع من Obsidian و Notion بالذكاء الاصطناعي (Gemini).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "أمثلة:\n"
            "  python3 analyze.py --project med-cmms --dry-run\n"
            "  python3 analyze.py --project med-cmms\n"
            "  python3 analyze.py --project med-cmms --source obsidian --tag med-cmms\n"
            "  python3 analyze.py --project med-cmms --source both --model gemini-2.5-pro\n"
            "  python3 analyze.py --list-models\n"
        ),
    )
    parser.add_argument("--config", help="مسار ملف الإعدادات (الافتراضي: config.json في نفس الفولدر)")
    parser.add_argument("--project", help="اسم المشروع (فولدر أو وسم أو اسم في config.json)")
    parser.add_argument("--source", choices=["obsidian", "notion", "both"], help="مصدر المحتوى")
    parser.add_argument("--model", help="موديل Gemini (مثال: gemini-2.5-flash)")
    parser.add_argument("--dry-run", action="store_true", help="يجمع المحتوى ويعرض الحجم من غير إرسال للموديل")
    parser.add_argument("--list-models", action="store_true", help="يعرض موديلات Gemini المتاحة على مفتاحك")
    parser.add_argument("--show-config", action="store_true", help="يعرض الإعدادات الحالية من غير أي أسرار")

    parser.add_argument("--vault", help="مسار خزنة Obsidian (يغلب الإعدادات)")
    parser.add_argument("--folder", help="فولدر المشروع جوه الخزنة")
    parser.add_argument("--tag", action="append", default=[], help="وسم المشروع (يتكرر)")
    parser.add_argument("--path-contains", action="append", default=[], help="كلمة لازم تكون في مسار الملف (يتكرر)")

    parser.add_argument("--notion-page", action="append", default=[], help="id صفحة Notion (يتكرر)")
    parser.add_argument("--notion-database", action="append", default=[], help="id قاعدة بيانات Notion (يتكرر)")
    parser.add_argument("--notion-search", help="بحث في Notion بكلمة")

    parser.add_argument("--output-dir", help="فولدر التقارير (الافتراضي: فولدر التقارير جوه الخزنة)")
    parser.add_argument("--max-chars", type=int, help="أقصى حجم للقطعة الواحدة بالحروف")
    parser.add_argument("--max-file-chars", type=int, help="أقصى حجم للملف الواحد قبل القص")
    parser.add_argument("--api-base", help="عنوان Gemini API (للاختبار فقط)")
    parser.add_argument("--no-obsidian", action="store_true", help="اتجاهل Obsidian")
    parser.add_argument("--version", action="version", version=f"vault-notion-analyzer {__version__}")
    return parser


def _resolve_project(config: Config, args: argparse.Namespace) -> ProjectConfig:
    name = args.project or ""
    project = copy.deepcopy(config.projects.get(name, ProjectConfig())) if name in config.projects else ProjectConfig()

    if args.folder:
        project.folder = args.folder
    if args.tag:
        project.tags = list(args.tag)
    if args.path_contains:
        project.path_contains = list(args.path_contains)
    if args.notion_page:
        project.notion_pages = list(args.notion_page)
    if args.notion_database:
        project.notion_databases = list(args.notion_database)
    if args.notion_search:
        project.notion_search = args.notion_search
    if args.source:
        project.source = args.source
    if not project.source:
        project.source = "both"
    return project


def _collect(config: Config, project: ProjectConfig, name: str,
             include_obsidian: bool, include_notion: bool) -> List[SourceResult]:
    results: List[SourceResult] = []

    if include_obsidian:
        folder, tags, path_contains = project.folder, project.tags, project.path_contains
        if name and name != "all" and not (folder or tags or path_contains):
            detected = obsidian_source.find_project_folder(config.obsidian, name)
            if detected:
                folder = detected
            else:
                path_contains = [name]
        results.append(obsidian_source.collect(
            config.obsidian, folder=folder, tags=tags,
            path_contains=path_contains, project=name or "all",
        ))

    if include_notion:
        token = resolve_notion_token(config)
        warnings: List[str] = []
        if not (project.notion_pages or project.notion_databases or project.notion_search):
            if not token:
                pass  # رسالة التوكن الناقص بتيجي من المصدر نفسه
            elif config.notion.pages or config.notion.databases or config.notion.search_query:
                project = copy.deepcopy(project)
                project.notion_pages = project.notion_pages or list(config.notion.pages)
                project.notion_databases = project.notion_databases or list(config.notion.databases)
                project.notion_search = project.notion_search or config.notion.search_query
            else:
                warnings.append(
                    "مفيش صفحات Notion محددة (--notion-page أو --notion-database أو --notion-search)، "
                    "فاتخطى Notion."
                )
        results.append(notion_source.collect(
            config.notion, token,
            pages=project.notion_pages,
            databases=project.notion_databases,
            search_query=project.notion_search,
            warnings=warnings,
        ))

    return results


def _documents(results: Sequence[SourceResult]) -> List[Document]:
    docs: List[Document] = []
    for result in results:
        docs.extend(result.documents)
    return docs


def _normalize_analysis(data: Dict[str, Any]) -> Dict[str, Any]:
    def text(value: Any) -> str:
        return str(value or "").strip()

    def items(key: str, extra_keys: Sequence[str] = ()) -> List[Dict[str, Any]]:
        raw = data.get(key) or []
        if isinstance(raw, dict):
            raw = [raw]
        cleaned: List[Dict[str, Any]] = []
        for item in raw:
            if isinstance(item, str):
                item = {"title": item, "detail": ""}
            if not isinstance(item, dict):
                continue
            entry = {"title": text(item.get("title")), "detail": text(item.get("detail"))}
            if not entry["title"] and not entry["detail"]:
                continue
            for extra in extra_keys:
                value = item.get(extra)
                if extra == "sources":
                    entry["sources"] = [text(v) for v in (value or []) if text(v)] if isinstance(value, list) else []
                else:
                    entry[extra] = text(value)
            cleaned.append(entry)
        return cleaned

    return {
        "summary": text(data.get("summary")),
        "status": text(data.get("status")),
        "risks": items("risks", ("severity",)),
        "tasks": items("tasks", ("priority",)),
        "contradictions": items("contradictions", ("sources",)),
        "suggestions": items("suggestions"),
    }


def _output_dir(config: Config, args: argparse.Namespace) -> Path:
    if args.output_dir:
        return Path(args.output_dir).expanduser()
    if config.obsidian.vault_path:
        return Path(config.obsidian.vault_path).expanduser() / config.obsidian.reports_dir
    return Path.cwd() / "reports"


def _print_collection(results: Sequence[SourceResult], chunks, project_name: str) -> None:
    print("")
    print("جمع المحتوى:")
    for result in results:
        if result.documents:
            print(f"  {result.name}: {len(result.documents)} مستند، {human_chars(result.chars)}")
        else:
            print(f"  {result.name}: مفيش محتوى")
        for warning in result.warnings:
            print(f"    • {warning}")

    documents = _documents(results)
    total = sum(doc.chars for doc in documents)
    print(f"  الإجمالي: {len(documents)} مستند، {human_chars(total)} ≈ {estimate_tokens(total)} توكن")
    print(f"  القطع: {len(chunks)}" + (f" (أحجام: {', '.join(human_chars(c.chars) for c in chunks)})" if chunks else ""))


def run(args: argparse.Namespace) -> int:
    config = merge_cli_overrides(load_config(args.config), args)

    if args.show_config:
        print(config_summary(config))
        return 0

    api_key = resolve_gemini_key(config)

    if args.list_models:
        if not api_key:
            print("مفيش مفتاح Gemini. حط GEMINI_API_KEY في البيئة الأول.")
            return 3
        client = GeminiClient(config.ai, api_key)
        models = client.list_models()
        print("الموديلات المتاحة على مفتاحك:")
        for model in models:
            print(f"  - {model}")
        return 0

    project_config = _resolve_project(config, args)
    project_name = args.project or "all"
    source = project_config.source or "both"
    include_obsidian = source in ("obsidian", "both") and not args.no_obsidian
    include_notion = source in ("notion", "both")

    results = _collect(config, project_config, project_name if args.project else "", include_obsidian, include_notion)
    documents = _documents(results)
    warnings: List[str] = []
    for result in results:
        warnings.extend(result.warnings)

    if not documents:
        print("مفيش أي ملفات أو صفحات طابقت المشروع ده.")
        for warning in warnings:
            print(f"  - {warning}")
        print("\nجرّب: --vault <مسار الخزنة> و --folder <فولدر المشروع> أو --tag <وسم>.")
        return 2

    try:
        chunks = build_chunks(documents, config.ai.max_chars_per_chunk)
    except ValueError as exc:
        print(f"خطأ: {exc}")
        return 1

    if args.dry_run:
        print("وضع التجربة (--dry-run): جمعت المحتوى بس، مفيش إرسال للموديل.")
        _print_collection(results, chunks, project_name)
        print(f"\n  الموديل المختار: {config.ai.model}")
        print(f"  مفتاح Gemini: {'موجود' if api_key else 'مش موجود (التحليل الحقيقي محتاج GEMINI_API_KEY)'}")
        print(f"  فولدر التقارير: {_output_dir(config, args)}")
        return 0

    if not api_key:
        print("مفيش مفتاح Gemini، فمش هينفع أعمل التحليل.")
        _print_collection(results, chunks, project_name)
        print("\nحط المفتاح في متغير البيئة وأعد المحاولة:")
        print("  export GEMINI_API_KEY='...'        # على Windows PowerShell:")
        print("  $env:GEMINI_API_KEY='...'")
        print("أو تقدر تشوف الحجم بس بـ --dry-run.")
        return 3

    client = GeminiClient(config.ai, api_key)
    schema = analysis_schema()
    partials: List[Dict[str, Any]] = []
    chunk_payloads: List[Dict[str, Any]] = []

    try:
        for index, chunk in enumerate(chunks, start=1):
            print(f"ببعت القطعة {index}/{len(chunks)} ({human_chars(chunk.chars)}, {len(chunk.documents)} ملف)…")
            prompt = chunk_prompt(project_name, index, len(chunks), chunk.render())
            response = client.generate_json(prompt, schema)
            usage = response.pop("_usage", {})
            extra_warnings = response.pop("_warnings", [])
            warnings.extend(extra_warnings)
            partials.append(response)
            chunk_payloads.append({
                "index": index,
                "chars": chunk.chars,
                "files": [doc.ref for doc, _text in chunk.documents],
                "tokens": usage,
                "response": response,
            })

        if len(partials) == 1:
            analysis = partials[0]
        else:
            print(f"بجمّع {len(partials)} تحليل في تقرير واحد…")
            prompt = synthesis_prompt(project_name, partials, len(documents), len(chunks))
            analysis = client.generate_json(prompt, schema)
            usage = analysis.pop("_usage", {})
            warnings.extend(analysis.pop("_warnings", []))
            chunk_payloads.append({"index": 0, "kind": "synthesis", "tokens": usage, "response": analysis})
    except GeminiError as exc:
        print(f"\nفشل التحليل: {exc}")
        return 4

    analysis = _normalize_analysis(analysis)
    now = datetime.now()
    timestamp = now.strftime("%Y-%m-%d-%H%M")
    total_chars = sum(doc.chars for doc in documents)

    meta = {
        "project": project_name,
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "model": config.ai.model,
        "total_chars": total_chars,
        "documents": len(documents),
        "chunks": len(chunks),
        "warnings": warnings,
        "version": __version__,
    }

    sources_payload: Dict[str, Any] = {}
    for result in results:
        sources_payload[result.name] = {
            "documents": [
                {"ref": doc.ref, "title": doc.title, "chars": doc.chars, "tags": doc.meta.get("tags", [])}
                for doc in result.documents
            ],
            "chars": result.chars,
            "warnings": result.warnings,
        }

    payload = {
        "meta": meta,
        "sources": sources_payload,
        "chunks": chunk_payloads,
        "analysis": analysis,
        "warnings": warnings,
    }

    markdown = build_markdown(project_name, analysis, meta, results)
    output_dir = _output_dir(config, args)
    paths = write_outputs(output_dir, project_name, markdown, payload, timestamp)

    print("")
    print(terminal_summary(project_name, analysis, meta, results, paths))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except KeyboardInterrupt:
        print("\nاتلغى.")
        return 130
    except FileNotFoundError as exc:
        print(f"خطأ: {exc}")
        return 1
    except GeminiError as exc:
        print(f"خطأ من Gemini: {exc}")
        return 4
    except Exception as exc:  # noqa: BLE001 - رسالة واضحة بدل traceback
        print(f"خطأ غير متوقع: {exc}")
        return 1

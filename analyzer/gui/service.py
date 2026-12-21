"""خدمات الواجهة: قوائم المصادر، جمع المحتوى، وتشغيل التحليل."""
from __future__ import annotations

import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..chunking import build_chunks
from ..config import NotionConfig, ObsidianConfig
from ..prompts import gui_prompt, gui_schema, gui_synthesis_prompt
from ..sources import Document
from ..sources import notion as notion_source
from .docs_scan import scan_folder
from .obsidian_rest import ObsidianRestClient, ObsidianRestError
from ..sources import obsidian as obsidian_source
from .providers import ProviderError, ProviderPool

Progress = Optional[Callable[[str, int], None]]

TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".csv", ".json", ".yaml", ".yml"}
EXCLUDED_DIRS = {".obsidian", ".trash", ".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
MAX_CHARS_PER_CHUNK = 60000

_NOTION_TITLE_CACHE: Dict[str, Tuple[str, float]] = {}


# ------------------------------------------------------------------ مساعدات
def _vault(settings: Dict[str, Any]) -> Optional[Path]:
    raw = ((settings.get("obsidian") or {}).get("vault_path") or "").strip()
    if not raw:
        return None
    return Path(raw).expanduser()


def _reports_dir(settings: Dict[str, Any], vault: Path) -> Path:
    rel = ((settings.get("obsidian") or {}).get("reports_dir") or "_reports").strip() or "_reports"
    return vault / rel


def _safe_path(vault: Path, rel: str) -> Path:
    """يمنع الخروج من الخزنة بأي مسار ملتوٍ."""
    target = (vault / rel).resolve()
    root = vault.resolve()
    if target != root and root not in target.parents:
        raise ValueError("مسار غير مسموح.")
    return target


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _item(rel: str, title: str, kind: str, size: int, mtime: float) -> Dict[str, Any]:
    return {
        "id": rel,
        "title": title or rel,
        "subtitle": rel,
        "kind": kind,
        "chars": size,
        "mtime": _iso(mtime),
    }


# ------------------------------------------------------------- قائمة Obsidian
def _list_obsidian(settings: Dict[str, Any]) -> Dict[str, Any]:
    vault = _vault(settings)
    if vault is None:
        return {"configured": False, "ok": False,
                "message": "مسار الخزنة مش متظبط. افتح الإعدادات وحط مسار فولدر Obsidian."}
    if not vault.is_dir():
        return {"configured": True, "ok": False,
                "message": f"المسار مش موجود: {vault}"}

    reports = _reports_dir(settings, vault)
    try:
        reports_rel = str(reports.relative_to(vault)).replace(os.sep, "/")
    except ValueError:
        reports_rel = "_reports"

    report_items: List[Dict[str, Any]] = []
    if reports.is_dir():
        for path in sorted(reports.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]:
            stat = path.stat()
            report_items.append(_item(f"{reports_rel}/{path.name}", path.stem, "report", stat.st_size, stat.st_mtime))

    folders: List[Dict[str, Any]] = []
    files: List[Dict[str, Any]] = []

    for root, dirs, names in os.walk(vault):
        rel_root = os.path.relpath(root, vault).replace(os.sep, "/")
        rel_root = "" if rel_root == "." else rel_root
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in EXCLUDED_DIRS]
        if rel_root == reports_rel:
            dirs[:] = []
            continue
        depth = rel_root.count("/") + 1 if rel_root else 0

        if rel_root and any(name.lower().endswith((".md", ".markdown")) for name in names):
            total = 0
            newest = 0.0
            for name in names:
                if name.lower().endswith((".md", ".markdown", ".txt")):
                    try:
                        stat = (Path(root) / name).stat()
                        total += stat.st_size
                        newest = max(newest, stat.st_mtime)
                    except OSError:
                        pass
            folders.append(_item(rel_root, rel_root.split("/")[-1], "folder", total, newest))

        if depth >= 3:
            dirs[:] = []

        for name in names:
            suffix = Path(name).suffix.lower()
            if suffix not in TEXT_SUFFIXES:
                continue
            rel = f"{rel_root}/{name}" if rel_root else name
            if rel.startswith(reports_rel + "/"):
                continue
            try:
                stat = (Path(root) / name).stat()
            except OSError:
                continue
            files.append(_item(rel, Path(name).stem, "file", stat.st_size, stat.st_mtime))

    folders.sort(key=lambda x: (-x["chars"], x["title"]))
    files.sort(key=lambda x: x["mtime"], reverse=True)

    return {
        "configured": True,
        "ok": True,
        "path": str(vault),
        "groups": [
            {"kind": "report", "title": "التقارير", "items": report_items[:40]},
            {"kind": "folder", "title": "مجلدات المشاريع", "items": folders[:60]},
            {"kind": "file", "title": "ملفات", "items": files[:150]},
        ],
    }


# -------------------------------------------------------------- قائمة Notion
def _notion_title(settings: Dict[str, Any], page_id: str) -> str:
    cached = _NOTION_TITLE_CACHE.get(page_id)
    if cached and time.time() - cached[1] < 600:
        return cached[0]
    token = ((settings.get("notion") or {}).get("token") or "").strip()
    if not token:
        return ""
    try:
        client = notion_source.NotionClient(NotionConfig(), token)
        page = client.get_page(page_id)
        title = ""
        for prop in (page.get("properties") or {}).values():
            if prop.get("type") == "title":
                title = notion_source._plain(prop.get("title"))
                break
        if not title:
            title = notion_source._plain(page.get("title"))
        if title:
            _NOTION_TITLE_CACHE[page_id] = (title, time.time())
        return title
    except Exception:
        return ""


def _list_notion(settings: Dict[str, Any]) -> Dict[str, Any]:
    notion = settings.get("notion") or {}
    token = (notion.get("token") or "").strip()
    pages = [p for p in (notion.get("pages") or []) if p]
    databases = [d for d in (notion.get("databases") or []) if d]

    if not token:
        return {"configured": False, "ok": False,
                "message": "توكن Notion مش متسجل. ضيفه من الإعدادات وشارك الصفحات مع الـintegration."}

    page_items = []
    for page_id in pages[:40]:
        title = _notion_title(settings, page_id) or f"صفحة {page_id[:8]}"
        page_items.append({"id": page_id, "title": title, "subtitle": page_id, "kind": "page",
                           "chars": 0, "mtime": ""})

    database_items = [
        {"id": db_id, "title": f"قاعدة بيانات {db_id[:8]}", "subtitle": db_id, "kind": "database",
         "chars": 0, "mtime": ""}
        for db_id in databases[:20]
    ]

    return {
        "configured": True,
        "ok": True,
        "groups": [
            {"kind": "page", "title": "الصفحات", "items": page_items},
            {"kind": "database", "title": "قواعد البيانات", "items": database_items},
        ],
        "message": "" if (pages or databases) else
                   "مفيش صفحات متضافة. ضيف ID صفحة أو قاعدة بيانات من الإعدادات.",
    }


def list_items(settings: Dict[str, Any]) -> Dict[str, Any]:
    return {"obsidian": _list_obsidian(settings), "notion": _list_notion(settings)}


def notion_rows(settings: Dict[str, Any], database_id: str) -> List[Dict[str, Any]]:
    """صفوف قاعدة بيانات Notion كـ«مهام» قابلة للتحليل."""
    token = ((settings.get("notion") or {}).get("token") or "").strip()
    if not token:
        raise ValueError("توكن Notion مش متسجل.")
    client = notion_source.NotionClient(NotionConfig(), token)
    rows = client.query_database(database_id, limit=50)
    items: List[Dict[str, Any]] = []
    for row in rows:
        title = ""
        extra: List[str] = []
        for name, prop in (row.get("properties") or {}).items():
            if prop.get("type") == "title":
                title = notion_source._plain(prop.get("title"))
            elif prop.get("type") in ("status", "select"):
                value = (prop.get(prop.get("type")) or {}).get("name")
                if value:
                    extra.append(value)
        items.append({
            "id": row.get("id", ""),
            "title": title or "صف بدون عنوان",
            "subtitle": " · ".join(extra),
            "kind": "task",
            "chars": 0,
            "mtime": "",
        })
    return items


# -------------------------------------------------------------- جمع المحتوى
def collect(settings: Dict[str, Any], source: str, kind: str, item_id: str
            ) -> Tuple[List[Document], List[str], str]:
    """يرجع (مستندات، تحذيرات، اسم العنصر)."""
    if source == "obsidian":
        vault = _vault(settings)
        if vault is None or not vault.is_dir():
            raise ValueError("مسار الخزنة مش متظبط.")
        cfg = ObsidianConfig(vault_path=str(vault),
                             reports_dir=(settings.get("obsidian") or {}).get("reports_dir") or "_reports")

        if kind in ("file", "report"):
            path = _safe_path(vault, item_id)
            if not path.is_file():
                raise ValueError("الملف مش موجود.")
            document = obsidian_source.read_document(path, vault, cfg.max_file_chars)
            if document is None:
                raise ValueError("مش قادر أقرا الملف.")
            return [document], [], document.title

        if kind == "folder":
            result = obsidian_source.collect(cfg, folder=item_id)
            label = item_id.split("/")[-1]
            return result.documents, result.warnings, label

        if kind == "vault":
            result = obsidian_source.collect(cfg, folder="")
            return result.documents, result.warnings, vault.name

        raise ValueError("نوع العنصر مش معروف.")

    if source == "notion":
        token = ((settings.get("notion") or {}).get("token") or "").strip()
        if not token:
            raise ValueError("توكن Notion مش متسجل.")
        client = notion_source.NotionClient(NotionConfig(), token)
        if kind in ("page", "task"):
            document = client.page_markdown(item_id)
            return [document], [], document.title
        if kind == "database":
            document = client.database_markdown(item_id)
            return [document], [], document.title
        raise ValueError("نوع العنصر مش معروف.")

    if source == "local":
        path = item_id
        if kind == "docs-file":
            target = Path(path).expanduser()
            if not target.is_file():
                raise ValueError("الملف مش موجود.")
            if target.suffix.lower() == ".pdf":
                from ..pdf import extract_text
                text, method = extract_text(str(target))
                if not text.strip():
                    raise ValueError("الـPDF ده من غير نص (صور).")
            else:
                text = target.read_text(encoding="utf-8", errors="replace")
            document = Document("local", str(target), target.name, text, {"path": str(target)})
            return [document], [], target.stem

        scan = scan_folder(path, excludes=(settings.get("obsidian") or {}).get("excludes") or [])
        if not scan["documents"]:
            raise ValueError("مفيش توثيق (md أو pdf) في الفولدر ده.")
        documents = [
            Document("local", item["path"], Path(item["path"]).name, item["text"],
                     {"path": item["path"], "kind": item["kind"]})
            for item in scan["documents"]
        ]
        label = Path(path).expanduser().name or "فولدر"
        return documents, scan["warnings"], label

    if source == "obsidian-rest":
        cfg = settings.get("obsidian_rest") or {}
        client = ObsidianRestClient(cfg.get("base_url") or "", cfg.get("api_key") or "")
        try:
            paths = client.list_paths()
            if kind == "rest-file":
                text = client.read_text(item_id)
                return [Document("obsidian", item_id, Path(item_id).name, text, {})], [], Path(item_id).stem
            prefix = item_id.strip("/")
            selected = [p for p in paths if p.lower().endswith((".md", ".markdown"))
                        and (not prefix or prefix == "." or p.startswith(prefix + "/") or p.startswith(prefix))]
            documents = []
            for path in selected[:200]:
                try:
                    documents.append(Document("obsidian", path, Path(path).name, client.read_text(path), {}))
                except ObsidianRestError:
                    continue
            if not documents:
                raise ValueError("مفيش ملفات Markdown في الفولدر ده على الخزنة.")
            return documents, [], prefix or "الخزنة"
        except ObsidianRestError as exc:
            raise ValueError(str(exc))

    raise ValueError("المصدر مش معروف.")


# ------------------------------------------------------------------ التطبيع
def _text(value: Any) -> str:
    return str(value or "").strip()


def normalize_gui(data: Dict[str, Any]) -> Dict[str, Any]:
    def items(key: str, extra: Tuple[str, ...] = ()) -> List[Dict[str, Any]]:
        raw = data.get(key) or []
        if isinstance(raw, dict):
            raw = [raw]
        out: List[Dict[str, Any]] = []
        for entry in raw:
            if isinstance(entry, str):
                entry = {"title": entry, "detail": ""}
            if not isinstance(entry, dict):
                continue
            item = {"title": _text(entry.get("title")), "detail": _text(entry.get("detail"))}
            if not item["title"] and not item["detail"]:
                continue
            for name in extra:
                if name == "sources":
                    value = entry.get("sources")
                    item["sources"] = [_text(v) for v in value] if isinstance(value, list) else []
                else:
                    item[name] = _text(entry.get(name))
            out.append(item)
        return out

    try:
        progress = int(float(data.get("progress_percent") or 0))
    except (TypeError, ValueError):
        progress = 0
    progress = max(0, min(100, progress))

    next_task = data.get("next_task") or {}
    if not isinstance(next_task, dict):
        next_task = {}
    tasks = items("tasks", ("priority",))
    if not next_task.get("title") and tasks:
        next_task = {"title": tasks[0]["title"], "detail": tasks[0].get("detail", ""), "why": ""}

    explanation = data.get("explanation") or {}
    if not isinstance(explanation, dict):
        explanation = {}
    sections = []
    for section in explanation.get("sections") or []:
        if isinstance(section, dict):
            sections.append({
                "title": _text(section.get("title")),
                "text": _text(section.get("text")),
                "example": _text(section.get("example")),
            })

    return {
        "summary": _text(data.get("summary")),
        "progress_percent": progress,
        "progress_reason": _text(data.get("progress_reason")),
        "next_task": {
            "title": _text(next_task.get("title")),
            "detail": _text(next_task.get("detail")),
            "why": _text(next_task.get("why")),
        },
        "tasks": tasks,
        "risks": items("risks", ("severity",)),
        "contradictions": items("contradictions", ("sources",)),
        "explanation": {"simple": _text(explanation.get("simple")), "sections": sections},
        "suggestions": items("suggestions"),
    }


# --------------------------------------------------------------- حفظ التقرير
def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^\w\u0621-\u064A\-]+", "-", value, flags=re.UNICODE)
    return re.sub(r"-{2,}", "-", cleaned).strip("-") or "report"


def _markdown(result: Dict[str, Any]) -> str:
    analysis = result["analysis"]
    meta = result["meta"]
    lines = [f"# تحليل «{result['item']['title']}»", ""]
    lines.append(f"> {meta['generated_at']} — {meta['provider_label']} ({meta['model']}) — "
                 f"{meta['files']} مستند — {meta['progress_percent']}% تقدم")
    lines.append("")
    if analysis["progress_reason"]:
        lines += [f"**سبب النسبة:** {analysis['progress_reason']}", ""]
    if analysis["next_task"]["title"]:
        lines += ["## المهمة الجاية", "", f"**{analysis['next_task']['title']}**", "",
                  analysis["next_task"]["detail"], ""]
        if analysis["next_task"]["why"]:
            lines += [f"_ليه:_ {analysis['next_task']['why']}", ""]
    if analysis["tasks"]:
        lines += ["## المهام", ""]
        for task in analysis["tasks"]:
            lines.append(f"- **{task['title']}**" + (f" — {task['priority']}" if task.get("priority") else ""))
            if task.get("detail"):
                lines.append(f"  {task['detail']}")
        lines.append("")
    if analysis["explanation"]["simple"]:
        lines += ["## شرح مبسط", "", analysis["explanation"]["simple"], ""]
    for section in analysis["explanation"]["sections"]:
        lines += [f"### {section['title']}", "", section["text"], ""]
        if section["example"]:
            lines += [f"> مثال: {section['example']}", ""]
    if analysis["risks"]:
        lines += ["## المخاطر", ""]
        for risk in analysis["risks"]:
            lines.append(f"- **{risk['title']}**" + (f" — {risk['severity']}" if risk.get("severity") else ""))
            if risk.get("detail"):
                lines.append(f"  {risk['detail']}")
        lines.append("")
    if analysis["contradictions"]:
        lines += ["## التناقضات", ""]
        for item in analysis["contradictions"]:
            lines.append(f"- **{item['title']}**: {item['detail']}")
        lines.append("")
    if result.get("files"):
        lines += ["## الملفات", ""]
        for doc in result["files"]:
            lines.append(f"- `{doc['ref']}` ({doc['chars']} حرف)")
        lines.append("")
    return "\n".join(lines)


def save_report(settings: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, str]:
    vault = _vault(settings)
    if vault is None or not vault.is_dir():
        return {}
    out_dir = _reports_dir(settings, vault)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
    stem = f"{_safe_name(result['item']['title'])}-{stamp}"
    md_path = out_dir / f"{stem}.md"
    json_path = out_dir / f"{stem}.json"
    md_path.write_text(_markdown(result), encoding="utf-8")
    import json as _json
    json_path.write_text(_json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"markdown": str(md_path), "json": str(json_path)}


# ------------------------------------------------------------------ التحليل
def analyze(settings: Dict[str, Any], source: str, kind: str, item_id: str,
            provider: Optional[str] = None, progress: Progress = None) -> Dict[str, Any]:
    def step(stage: str, percent: int) -> None:
        if progress:
            progress(stage, percent)

    step("بقرا المحتوى…", 4)
    documents, warnings, label = collect(settings, source, kind, item_id)
    if not documents:
        raise ValueError("مفيش محتوى في العنصر ده.")

    step(f"جهزت {len(documents)} مستند ({sum(d.chars for d in documents)} حرف)", 10)
    chunks = build_chunks(documents, MAX_CHARS_PER_CHUNK)

    pool = ProviderPool(settings)
    if not pool.has_any_key():
        raise ProviderError("مفيش أي مفتاح متسجل. ضيف مفتاح Gemini أو Grok من الإعدادات.", "auth")

    schema = gui_schema()
    partials: List[Dict[str, Any]] = []
    attempts: List[Dict[str, str]] = []
    used: Dict[str, str] = {}

    for index, chunk in enumerate(chunks, start=1):
        step(f"ببعت القطعة {index} من {len(chunks)} للموديل…", 10 + int((index - 1) / len(chunks) * 75))
        result = pool.generate(gui_prompt(label, chunk.render(), index, len(chunks)), schema, provider)
        attempts.extend(result.attempts)
        used = {"provider": result.provider, "model": result.model, "key": result.key_label}
        data = dict(result.data)
        data.pop("_usage", None)
        partials.append(data)

    if len(partials) > 1:
        step("بجمّع التحليلات في تقرير واحد…", 90)
        result = pool.generate(gui_synthesis_prompt(label, partials, len(documents), len(chunks)), schema, provider)
        attempts.extend(result.attempts)
        used = {"provider": result.provider, "model": result.model, "key": result.key_label}
        analysis = dict(result.data)
        analysis.pop("_usage", None)
    else:
        analysis = partials[0]

    step("بجهز النتيجة…", 97)
    normalized = normalize_gui(analysis)
    provider_label = "Gemini" if used.get("provider") == "gemini" else "Grok"

    result_payload: Dict[str, Any] = {
        "item": {"source": source, "kind": kind, "id": item_id, "title": label},
        "meta": {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "provider": used.get("provider", ""),
            "provider_label": provider_label,
            "model": used.get("model", ""),
            "key_label": used.get("key", ""),
            "files": len(documents),
            "chars": sum(doc.chars for doc in documents),
            "chunks": len(chunks),
            "progress_percent": normalized["progress_percent"],
        },
        "analysis": normalized,
        "files": [{"ref": doc.ref, "title": doc.title, "chars": doc.chars} for doc in documents],
        "warnings": warnings,
        "attempts": attempts,
    }

    try:
        result_payload["saved"] = save_report(settings, result_payload)
    except OSError as exc:
        result_payload["warnings"].append(f"مش قادر أحفظ التقرير في الخزنة: {exc}")

    step("خلص", 100)
    return result_payload

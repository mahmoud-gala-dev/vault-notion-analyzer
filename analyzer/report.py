"""بناء تقرير Markdown وملف JSON وملخص التيرمنال."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Sequence

from . import __version__
from .sources import SourceResult
from .textutil import estimate_tokens, human_chars


def _bullets(items: Sequence[Dict[str, Any]], label_key: str = "", sources_key: str = "") -> str:
    if not items:
        return "_مفيش._"
    lines: List[str] = []
    for item in items:
        title = str(item.get("title", "")).strip() or "بدون عنوان"
        detail = str(item.get("detail", "")).strip()
        label = str(item.get(label_key, "")).strip() if label_key else ""
        sources = item.get(sources_key) if sources_key else None
        head = f"**{title}**"
        if label:
            head += f" — {label}"
        lines.append(f"- {head}")
        if detail:
            for line in detail.splitlines():
                lines.append(f"  {line}".rstrip())
        if sources:
            joined = "، ".join(str(s) for s in sources if s)
            if joined:
                lines.append(f"  _المصادر: {joined}_")
    return "\n".join(lines)


def _files_section(sources: Sequence[SourceResult]) -> str:
    lines: List[str] = []
    for source in sources:
        if not source.documents:
            continue
        lines.append(f"**{source.name}** — {len(source.documents)} مستند، {human_chars(source.chars)}")
        lines.append("")
        lines.append("<details><summary>قائمة الملفات</summary>")
        lines.append("")
        for document in source.documents:
            tags = document.meta.get("tags") or []
            suffix = f" — وسوم: {', '.join('#' + str(t) for t in tags)}" if tags else ""
            if document.title and document.title != document.ref:
                name = f"{document.title} (`{document.ref}`)"
            else:
                name = f"`{document.ref}`"
            lines.append(f"- {name} ({human_chars(document.chars)}){suffix}")
        lines.append("")
        lines.append("</details>")
        lines.append("")
    return "\n".join(lines).strip() or "_مفيش._"


def build_markdown(project: str, analysis: Dict[str, Any], meta: Dict[str, Any],
                   sources: Sequence[SourceResult]) -> str:
    """تقرير Markdown بالعربي."""
    generated = meta.get("generated_at", "")
    model = meta.get("model", "")
    source_names = " + ".join(
        f"{s.name} ({len(s.documents)})" for s in sources if s.documents
    ) or "—"

    parts: List[str] = []
    parts.append(f"# تحليل مشروع «{project}»")
    parts.append("")
    parts.append(f"> تقرير آلي اتعمل بتاريخ {generated} — الموديل: `{model}`")
    parts.append(f"> المصادر: {source_names} — إجمالي المحتوى: {human_chars(meta.get('total_chars', 0))}"
                 f" — القطع: {meta.get('chunks', 0)}")
    parts.append("")
    parts.append("## ملخص المشروع")
    parts.append("")
    parts.append(str(analysis.get("summary") or "_مفيش._").strip())
    parts.append("")
    parts.append("## الحالة الحالية")
    parts.append("")
    parts.append(str(analysis.get("status") or "_مفيش._").strip())
    parts.append("")
    parts.append("## المخاطر")
    parts.append("")
    parts.append(_bullets(analysis.get("risks") or [], "severity"))
    parts.append("")
    parts.append("## المهام والخطوات التالية")
    parts.append("")
    parts.append(_bullets(analysis.get("tasks") or [], "priority"))
    parts.append("")
    parts.append("## التناقضات")
    parts.append("")
    parts.append(_bullets(analysis.get("contradictions") or [], "", "sources"))
    parts.append("")
    parts.append("## اقتراحات")
    parts.append("")
    parts.append(_bullets(analysis.get("suggestions") or []))
    parts.append("")
    parts.append("## الملفات المشمولة")
    parts.append("")
    parts.append(_files_section(sources))
    parts.append("")

    warnings = meta.get("warnings") or []
    if warnings:
        parts.append("## ملاحظات التشغيل")
        parts.append("")
        for warning in warnings:
            parts.append(f"- {warning}")
        parts.append("")

    parts.append("---")
    parts.append(f"_اتعمل بـvault-notion-analyzer v{__version__}_")
    parts.append("")
    return "\n".join(parts)


def safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^\w\u0621-\u064A\-]+", "-", name.strip(), flags=re.UNICODE)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    return cleaned or "project"


def write_outputs(output_dir: Path, project: str, markdown: str,
                  payload: Dict[str, Any], timestamp: str) -> Dict[str, Path]:
    """يحفظ التقرير الـMarkdown وملف الـJSON الخام."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{safe_filename(project)}-{timestamp}"
    md_path = output_dir / f"{stem}.md"
    json_path = output_dir / f"{stem}.json"
    md_path.write_text(markdown, encoding="utf-8")
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"markdown": md_path, "json": json_path}


def terminal_summary(project: str, analysis: Dict[str, Any], meta: Dict[str, Any],
                     sources: Sequence[SourceResult], paths: Dict[str, Path]) -> str:
    """ملخص قصير يتطبع في التيرمنال."""
    line = "─" * 64
    out: List[str] = [line, f"تحليل مشروع: {project}", line]

    for source in sources:
        if source.documents:
            out.append(f"  {source.name}: {len(source.documents)} مستند، {human_chars(source.chars)}")
        elif source.warnings:
            out.append(f"  {source.name}: اتخطى")

    out.append(f"  الإجمالي: {human_chars(meta.get('total_chars', 0))} ≈ "
               f"{estimate_tokens(meta.get('total_chars', 0))} توكن")
    out.append(f"  القطع: {meta.get('chunks', 0)} — الموديل: {meta.get('model', '')}")
    out.append("")

    summary = str(analysis.get("summary") or "").strip()
    if summary:
        out.append("الملخص:")
        for chunk in [summary[i:i + 78] for i in range(0, min(len(summary), 390), 78)]:
            out.append(f"  {chunk}")
        out.append("")

    risks = analysis.get("risks") or []
    tasks = analysis.get("tasks") or []
    contradictions = analysis.get("contradictions") or []

    out.append(f"المخاطر: {len(risks)} — المهام: {len(tasks)} — التناقضات: {len(contradictions)}")
    for item in risks[:3]:
        out.append(f"  ⚠ {item.get('title', '')} ({item.get('severity', '')})")
    for item in tasks[:3]:
        out.append(f"  → {item.get('title', '')} ({item.get('priority', '')})")
    out.append("")

    out.append(f"التقرير: {paths['markdown']}")
    out.append(f"الخام:   {paths['json']}")

    warnings = meta.get("warnings") or []
    if warnings:
        out.append("")
        out.append("ملاحظات:")
        for warning in warnings:
            out.append(f"  - {warning}")
    out.append(line)
    return "\n".join(out)

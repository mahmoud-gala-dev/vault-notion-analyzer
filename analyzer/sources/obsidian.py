"""قراءة ملفات المشروع من خزنة Obsidian المحلية.

الخزنة عند Obsidian مجرد فولدر فيه ملفات Markdown. الأداة بتقرا منه:
- كل الملفات النصية (Markdown + المرفقات النصية زي csv/json/yaml).
- بتختار ملفات المشروع بالفولدر، أو بالوسم (#tag أو tags في الـfrontmatter)،
  أو بكلمة في مسار الملف.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional, Sequence

from ..config import ObsidianConfig
from ..textutil import extract_tags, human_chars, truncate
from . import Document, SourceResult


def _normalize_rel(path: str) -> str:
    return path.replace(os.sep, "/").strip("/")


def _is_text_file(path: Path, extensions: Sequence[str]) -> bool:
    return path.suffix.lower() in set(extensions)


def _looks_binary(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            chunk = fh.read(2048)
        return b"\x00" in chunk
    except OSError:
        return True


def iter_files(cfg: ObsidianConfig) -> List[Path]:
    """كل الملفات النصية في الخزنة، بعد استبعاد المجلدات المهملة وفولدر التقارير."""
    vault = Path(cfg.vault_path).expanduser()
    if not vault.exists() or not vault.is_dir():
        raise FileNotFoundError(f"مسار الخزنة مش موجود: {vault}")

    excluded = {d.lower() for d in cfg.exclude_dirs}
    reports = _normalize_rel(cfg.reports_dir).lower()
    extensions = [e.lower() if e.startswith(".") else "." + e.lower() for e in cfg.include_extensions]
    found: List[Path] = []

    for root, dirs, files in os.walk(vault):
        rel_root = _normalize_rel(os.path.relpath(root, vault))
        dirs[:] = [
            d for d in dirs
            if d.lower() not in excluded
            and not d.startswith(".")
            and not (reports and _normalize_rel(f"{rel_root}/{d}" if rel_root != "." else d).lower() == reports)
        ]
        for name in files:
            path = Path(root) / name
            if not _is_text_file(path, extensions):
                continue
            if _looks_binary(path):
                continue
            found.append(path)
    return sorted(found)


def read_document(path: Path, vault: Path, max_file_chars: int) -> Optional[Document]:
    rel = _normalize_rel(os.path.relpath(path, vault))
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    text, truncated = truncate(text, max_file_chars)
    if truncated:
        text += f"\n\n[... الملف أطول من {human_chars(max_file_chars)} فتم قصه ...]\n"

    meta = {
        "path": rel,
        "extension": path.suffix.lower(),
        "tags": extract_tags(text),
        "truncated": truncated,
        "size_chars": len(text),
    }
    return Document(source="obsidian", ref=rel, title=rel, text=text, meta=meta)


def find_project_folder(cfg: ObsidianConfig, project: str) -> Optional[str]:
    """يدور على فولدر بنفس اسم المشروع في الخزنة (لو المستخدم ماحددش فولدر)."""
    vault = Path(cfg.vault_path).expanduser()
    if not vault.exists():
        return None
    target = project.strip().lower()
    for root, dirs, _files in os.walk(vault):
        for name in dirs:
            if name.startswith(".") or name.lower() in {d.lower() for d in cfg.exclude_dirs}:
                continue
            if name.lower() == target:
                return _normalize_rel(os.path.relpath(Path(root) / name, vault))
    return None


def collect(
    cfg: ObsidianConfig,
    folder: str = "",
    tags: Optional[Sequence[str]] = None,
    path_contains: Optional[Sequence[str]] = None,
    project: str = "all",
) -> SourceResult:
    """يجمع ملفات المشروع من الخزنة حسب الفولدر/الوسوم/كلمة في المسار."""
    result = SourceResult(name="obsidian")
    tags = [t for t in (tags or []) if t]
    path_contains = [k for k in (path_contains or []) if k]

    if not cfg.vault_path:
        result.warnings.append("مسار الخزنة مش محدد (vault_path)، فاتخطى Obsidian.")
        return result

    vault = Path(cfg.vault_path).expanduser()
    try:
        files = iter_files(cfg)
    except FileNotFoundError as exc:
        result.warnings.append(str(exc))
        return result

    folder = _normalize_rel(folder) if folder else ""
    if not folder and not tags and not path_contains and project and project != "all":
        detected = find_project_folder(cfg, project)
        if detected:
            folder = detected
            result.warnings.append(f"مفيش فلاتر محددة، فاستخدمت فولدر المشروع: {detected}")

    if not (folder or tags or path_contains):
        if len(files) > 200:
            result.warnings.append(
                f"مفيش فلاتر للمشروع، فهيتم تحليل كل ملفات الخزنة ({len(files)} ملف). حدد فولدر أو وسم لتقليل الحجم."
            )

    wanted_tags = {t.strip().lstrip("#").lower() for t in tags}
    keywords = [k.lower() for k in path_contains]

    for path in files:
        rel = _normalize_rel(os.path.relpath(path, vault))
        if folder and not (rel == folder or rel.startswith(folder + "/")):
            result.skipped += 1
            continue
        if keywords and not any(k in rel.lower() for k in keywords):
            result.skipped += 1
            continue
        doc = read_document(path, vault, cfg.max_file_chars)
        if doc is None:
            result.skipped += 1
            continue
        if wanted_tags:
            doc_tags = {str(t).lower() for t in doc.meta.get("tags", [])}
            if not (doc_tags & wanted_tags):
                result.skipped += 1
                continue
        result.documents.append(doc)

    if not result.documents and not result.warnings:
        result.warnings.append("مفيش ملفات طابقت فلاتر المشروع في الخزنة.")
    return result

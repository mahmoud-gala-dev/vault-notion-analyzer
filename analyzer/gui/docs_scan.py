"""تحميل التوثيق من فولدر على الجهاز (md + pdf) مع استثناء فولدرات.

بيتمشي على الفولدر، وبياخد بس الملفات اللي هي توثيق: Markdown و PDF.
أي فولدر مفيهوش توثيق مش بيظهر خالص، والفولدرات المستثناة بتظهر كـ«مستثنى»
عشان المستخدم يشوف إن القاعدة اشتغلت.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ..pdf import extract_text

DOC_EXTENSIONS = {".md", ".markdown", ".pdf"}
DEFAULT_EXCLUDES = [
    "node_modules", ".git", ".obsidian", ".trash", "dist", "build",
    "__pycache__", ".venv", "venv", ".idea", ".vscode",
]
MAX_FILES = 400
MAX_CHARS = 3_000_000


def _norm(value: str) -> str:
    return value.replace("\\", "/").strip().strip("/").lower()


def _matches_exclude(rel_path: str, name: str, excludes: Sequence[str]) -> bool:
    """يطابق اسم الفولدر أو مساره النسبي (وأي حاجة تحته)."""
    rel = _norm(rel_path)
    folder = _norm(name)
    for item in excludes:
        candidate = _norm(item)
        if not candidate:
            continue
        if "/" in candidate:
            if rel == candidate or rel.startswith(candidate + "/"):
                return True
        elif folder == candidate or rel == candidate or rel.startswith(candidate + "/"):
            return True
    return False


def scan_folder(root_path: str, excludes: Optional[Sequence[str]] = None,
                max_files: int = MAX_FILES) -> Dict[str, Any]:
    """يمشي على الفولدر ويرجع الفولدرات اللي فيها توثيق + اللي اتخطى."""
    root = Path(root_path).expanduser()
    result: Dict[str, Any] = {
        "root": str(root),
        "exists": root.is_dir(),
        "folders": [],
        "documents": [],
        "excluded": [],
        "skipped_files": [],
        "total_docs": 0,
        "total_chars": 0,
        "warnings": [],
    }
    if not root.is_dir():
        result["warnings"].append(f"المسار مش موجود: {root}")
        return result

    exclude_list = list(DEFAULT_EXCLUDES) + [e for e in (excludes or []) if str(e).strip()]
    folders: Dict[str, Dict[str, Any]] = {}
    doc_count = 0
    total_chars = 0

    for current, dirs, files in os.walk(root):
        rel_dir = os.path.relpath(current, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir

        kept: List[str] = []
        for name in sorted(dirs):
            rel_child = f"{rel_dir}/{name}" if rel_dir else name
            if _matches_exclude(rel_child, name, exclude_list):
                docs_under = _count_docs(Path(current) / name, exclude_list)
                result["excluded"].append({
                    "path": rel_child,
                    "name": name,
                    "docs_inside": docs_under,
                    "reason": "مستثنى",
                })
                continue
            kept.append(name)
        dirs[:] = kept

        for name in sorted(files):
            suffix = Path(name).suffix.lower()
            rel_file = f"{rel_dir}/{name}" if rel_dir else name
            if suffix not in DOC_EXTENSIONS:
                continue
            if doc_count >= max_files or total_chars >= MAX_CHARS:
                result["warnings"].append(f"وصلنا للحد الأقصى ({max_files} ملف) ووقفنا.")
                break

            path = Path(current) / name
            if suffix == ".pdf":
                text, method = extract_text(str(path))
                if not text.strip():
                    result["skipped_files"].append({"path": rel_file, "reason": "PDF من غير نص (صور)"})
                    continue
            else:
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                    method = "markdown"
                except OSError:
                    result["skipped_files"].append({"path": rel_file, "reason": "مش قادر أقرا الملف"})
                    continue

            key = rel_dir or "."
            bucket = folders.setdefault(key, {
                "path": rel_dir,
                "name": Path(current).name if rel_dir else root.name,
                "docs": 0,
                "chars": 0,
                "files": [],
            })
            bucket["docs"] += 1
            bucket["chars"] += len(text)
            bucket["files"].append(rel_file)
            result["documents"].append({
                "path": rel_file,
                "chars": len(text),
                "kind": "pdf" if suffix == ".pdf" else "markdown",
                "method": method,
                "text": text,
            })
            doc_count += 1
            total_chars += len(text)

    result["folders"] = sorted(
        (folder for folder in folders.values() if folder["docs"] > 0),
        key=lambda item: (-item["docs"], item["path"]),
    )
    result["total_docs"] = doc_count
    result["total_chars"] = total_chars
    return result


def _count_docs(folder: Path, excludes: Sequence[str], limit: int = 500) -> int:
    """عدد ملفات التوثيق جوه فولدر مستثنى (للعرض بس)."""
    count = 0
    for current, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git")]
        count += sum(1 for name in files if Path(name).suffix.lower() in DOC_EXTENSIONS)
        if count >= limit:
            break
    return count

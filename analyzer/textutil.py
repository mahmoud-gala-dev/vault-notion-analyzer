"""أدوات نصية: frontmatter، الوسوم، التقسيم، والقَص."""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
INLINE_TAG_RE = re.compile(r"(?<![\w/#])#([\w\u0621-\u064A][\w\u0621-\u064A\-/]*)")
MD_LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|([^\]]+))?\]\]")


def split_frontmatter(text: str) -> Tuple[Dict[str, object], str]:
    """يفصل بلوك الـfrontmatter عن نص الملاحظة."""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    raw = match.group(1)
    body = text[match.end():]
    data: Dict[str, object] = {}
    key = None
    for line in raw.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        if line[:1] in (" ", "\t", "-") and key:
            item = line.strip().lstrip("-").strip()
            if isinstance(data.get(key), list):
                if item:
                    data[key].append(item)
            else:
                data[key] = [item] if item else []
            continue
        if ":" in line:
            key, _, value = line.partition(":")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if value.startswith("[") and value.endswith("]"):
                data[key] = [v.strip().strip('"').strip("'") for v in value[1:-1].split(",") if v.strip()]
            elif value == "":
                data[key] = []
            else:
                data[key] = value
    return data, body


def normalize_tag(tag: str) -> str:
    return tag.strip().lstrip("#").strip().lower()


def extract_tags(text: str) -> List[str]:
    """كل الوسوم في الملاحظة: من الـfrontmatter + الوسوم السطرية #tag."""
    meta, body = split_frontmatter(text)
    tags: List[str] = []
    for key in ("tags", "tag", "keywords", "وسوم"):
        value = meta.get(key)
        if isinstance(value, str):
            tags.extend(v.strip() for v in value.replace("،", ",").split(",") if v.strip())
        elif isinstance(value, list):
            tags.extend(str(v) for v in value)
    tags.extend(INLINE_TAG_RE.findall(body))
    seen = set()
    result = []
    for tag in tags:
        norm = normalize_tag(tag)
        if norm and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


def strip_frontmatter(text: str) -> str:
    return split_frontmatter(text)[1]


def wikilinks(text: str) -> List[str]:
    """أسماء الملاحظات المربوطة بـ[[...]] (للسياق، مش للتحليل)."""
    return [m.group(1).strip() for m in MD_LINK_RE.finditer(text)]


def human_chars(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M حرف"
    if count >= 1000:
        return f"{count / 1000:.1f}K حرف"
    return f"{count} حرف"


def truncate(text: str, limit: int) -> Tuple[str, bool]:
    """يقص النص عند حد معين على حدود السطور."""
    if limit <= 0 or len(text) <= limit:
        return text, False
    cut = text[:limit]
    newline = cut.rfind("\n")
    if newline > limit * 0.6:
        cut = cut[:newline]
    return cut, True


def split_text(text: str, limit: int) -> List[str]:
    """يقسم نص كبير لقطع أقل من حد معين، محافظًا على السطور."""
    if limit <= 0:
        return [text]
    pieces: List[str] = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining[:limit]
        newline = cut.rfind("\n")
        if newline > limit * 0.5:
            cut = cut[:newline]
        pieces.append(cut)
        remaining = remaining[len(cut):].lstrip("\n")
    if remaining.strip():
        pieces.append(remaining)
    return pieces


def estimate_tokens(chars: int) -> int:
    """تقدير تقريبي لحجم التوكنز (4 حروف ≈ توكن)."""
    return max(1, chars // 4)

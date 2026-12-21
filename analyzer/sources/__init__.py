"""مصادر المحتوى: Obsidian و Notion."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class Document:
    """مستند واحد جاهز للتحليل."""

    source: str          # obsidian | notion
    ref: str             # مسار الملف أو id الصفحة
    title: str
    text: str
    meta: Dict[str, object] = field(default_factory=dict)

    @property
    def chars(self) -> int:
        return len(self.text)


@dataclass
class SourceResult:
    """نتيجة قراءة مصدر واحد."""

    name: str
    documents: List[Document] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    skipped: int = 0

    @property
    def chars(self) -> int:
        return sum(doc.chars for doc in self.documents)

    @property
    def enabled(self) -> bool:
        return True

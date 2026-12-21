"""تقسيم المحتوى لقطع بحجم مناسب قبل الإرسال للموديل."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Sequence, Tuple

from .sources import Document
from .textutil import split_text


@dataclass
class Chunk:
    """قطعة واحدة هتتبعت للموديل."""

    index: int
    documents: List[Tuple[Document, str]] = field(default_factory=list)

    @property
    def chars(self) -> int:
        return sum(len(text) for _doc, text in self.documents)

    @property
    def refs(self) -> List[str]:
        return [doc.ref for doc, _text in self.documents]

    def render(self) -> str:
        return "\n\n".join(text for _doc, text in self.documents)


def render_document(document: Document, part: int = 0, total_parts: int = 0) -> str:
    """يحول المستند لنص واحد بترويسة واضحة للموديل."""
    header = f"=== [{document.source}] {document.title} ==="
    if total_parts > 1:
        header += f" (جزء {part} من {total_parts})"
    return f"{header}\n{document.text.strip()}\n"


def build_chunks(documents: Sequence[Document], max_chars: int) -> List[Chunk]:
    """يوزع المستندات على قطع، ويقسّم المستند الواحد الكبير على أكتر من قطعة."""
    if max_chars <= 500:
        raise ValueError("حد القطعة صغير جدًا، خليه 1000 حرف على الأقل.")

    chunks: List[Chunk] = []
    current = Chunk(index=1)

    def flush() -> None:
        nonlocal current
        if current.documents:
            chunks.append(current)
            current = Chunk(index=len(chunks) + 1)

    for document in documents:
        block = render_document(document)
        if len(block) <= max_chars:
            if current.chars + len(block) > max_chars:
                flush()
            current.documents.append((document, block))
            continue

        # مستند واحد أكبر من الحد: بنقسمه
        flush()
        pieces = split_text(document.text, max(400, max_chars - 400))
        for position, piece in enumerate(pieces, start=1):
            partial = Document(
                source=document.source,
                ref=document.ref,
                title=document.title,
                text=piece,
                meta=document.meta,
            )
            text = render_document(partial, position, len(pieces))
            if current.chars + len(text) > max_chars and current.documents:
                flush()
            current.documents.append((partial, text))
        flush()

    flush()
    return chunks or [Chunk(index=1)]

"""قراءة صفحات وقواعد بيانات Notion عبر الـAPI الرسمي وتحويلها لـMarkdown.

المطلوب قبل التشغيل:
1. تعمل integration من https://www.notion.so/my-integrations
2. تشارك الصفحات/قواعد البيانات مع الـintegration (Share → Invite)
3. تحط التوكن في متغير البيئة NOTION_TOKEN أو في config.json المحلي
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, List, Optional, Sequence

from ..config import NotionConfig
from ..textutil import truncate
from . import Document, SourceResult


class NotionError(RuntimeError):
    """خطأ من Notion مع رسالة مفهومة بالعربي."""


def _rich_text(items: Optional[Sequence[Dict[str, Any]]]) -> str:
    """يحول rich_text array لنص Markdown."""
    if not items:
        return ""
    out: List[str] = []
    for item in items:
        text = item.get("plain_text")
        if text is None:
            text = "".join(part.get("content", "") for part in item.get("text", {}).values() if isinstance(part, str))
        if not text:
            continue
        annotations = item.get("annotations") or {}
        if annotations.get("code"):
            text = f"`{text}`"
        if annotations.get("bold"):
            text = f"**{text}**"
        if annotations.get("italic"):
            text = f"*{text}*"
        if annotations.get("strikethrough"):
            text = f"~~{text}~~"
        href = item.get("href")
        if not href and isinstance(item.get("text"), dict):
            href = (item["text"].get("link") or {}).get("url")
        if href:
            text = f"[{text}]({href})"
        out.append(text)
    return "".join(out)


def _plain(items: Optional[Sequence[Dict[str, Any]]]) -> str:
    if not items:
        return ""
    return "".join(item.get("plain_text", "") for item in items).strip()


def _property_value(prop: Dict[str, Any]) -> str:
    """قيمة خاصية في قاعدة بيانات كنص."""
    kind = prop.get("type")
    value = prop.get(kind) if kind else None
    if kind == "title":
        return _plain(value)
    if kind == "rich_text":
        return _plain(value)
    if kind == "number":
        return "" if value is None else str(value)
    if kind in ("select", "status"):
        return (value or {}).get("name", "") if isinstance(value, dict) else ""
    if kind == "multi_select":
        return "، ".join(item.get("name", "") for item in (value or []))
    if kind == "date":
        if not value:
            return ""
        start = value.get("start", "")
        end = value.get("end")
        return f"{start} → {end}" if end else start
    if kind == "checkbox":
        return "نعم" if value else "لا"
    if kind in ("url", "email", "phone_number"):
        return value or ""
    if kind == "people":
        return "، ".join(person.get("name", "") for person in (value or []))
    if kind == "files":
        return "، ".join((f.get("name") or "ملف") for f in (value or []))
    if kind in ("formula", "rollup"):
        if isinstance(value, dict):
            inner = value.get(value.get("type", ""), "")
            if isinstance(inner, list):
                return "، ".join(_plain(i.get("rich_text") or [i]) for i in inner)
            return str(inner or "")
        return ""
    if kind in ("created_time", "last_edited_time"):
        return value or ""
    if kind == "relation":
        return f"{len(value or [])} عنصر مرتبط"
    return ""


class NotionClient:
    """عميل بسيط لـNotion API باستخدام urllib بس (من غير مكتبات خارجية)."""

    def __init__(self, cfg: NotionConfig, token: str) -> None:
        self.cfg = cfg
        self.token = token
        self.timeout = 60

    # ------------------------------------------------------------------ HTTP
    def _request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None,
                 params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = self.cfg.api_base.rstrip("/") + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self.token}")
        request.add_header("Notion-Version", self.cfg.version)
        request.add_header("Content-Type", "application/json")

        last_error: Optional[Exception] = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                payload = exc.read().decode("utf-8", "replace")
                if exc.code == 401:
                    raise NotionError(
                        "Notion رفض التوكن (401). اتأكد إن التوكن صح ومش منتهي."
                    ) from exc
                if exc.code == 404:
                    raise NotionError(
                        "Notion رجع 404: الصفحة مش موجودة أو مش متشاركة مع الـintegration. "
                        "افتح الصفحة → Share → Invite وضيف الـintegration."
                    ) from exc
                if exc.code == 429:
                    last_error = NotionError("Notion حدد معدل الطلبات (429). هستنى وأعيد.")
                    time.sleep(2 * (attempt + 1))
                    continue
                raise NotionError(f"Notion رجع خطأ {exc.code}: {payload[:400]}") from exc
            except urllib.error.URLError as exc:
                last_error = NotionError(f"مش قادر أوصل لـNotion: {exc.reason}")
                time.sleep(1 + attempt)
        raise last_error or NotionError("فشل الاتصال بـNotion.")

    # ------------------------------------------------------------- retrieval
    def search(self, query: str, limit: int = 20) -> List[Dict[str, Any]]:
        body: Dict[str, Any] = {"page_size": min(max(limit, 1), 100)}
        if query:
            body["query"] = query
        data = self._request("POST", "/search", body)
        return list(data.get("results") or [])[:limit]

    def get_page(self, page_id: str) -> Dict[str, Any]:
        return self._request("GET", f"/pages/{page_id}")

    def get_database(self, database_id: str) -> Dict[str, Any]:
        return self._request("GET", f"/databases/{database_id}")

    def query_database(self, database_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        body = {"page_size": min(max(limit, 1), 100)}
        data = self._request("POST", f"/databases/{database_id}/query", body)
        return list(data.get("results") or [])[:limit]

    def children(self, block_id: str) -> Iterable[Dict[str, Any]]:
        cursor: Optional[str] = None
        seen = 0
        while True:
            params: Dict[str, Any] = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor
            data = self._request("GET", f"/blocks/{block_id}/children", params=params)
            for block in data.get("results") or []:
                yield block
                seen += 1
                if seen >= self.cfg.max_blocks_per_page:
                    return
            if not data.get("has_more"):
                return
            cursor = data.get("next_cursor")
            if not cursor:
                return

    # ----------------------------------------------------------- conversion
    def block_to_markdown(self, block: Dict[str, Any], depth: int = 0) -> str:
        kind = block.get("type", "")
        payload = block.get(kind, {}) if isinstance(block.get(kind), dict) else {}
        indent = "  " * depth
        lines: List[str] = []

        if kind == "paragraph":
            text = _rich_text(payload.get("rich_text"))
            if text:
                lines.append(f"{indent}{text}")
        elif kind in ("heading_1", "heading_2", "heading_3"):
            level = {"heading_1": 1, "heading_2": 2, "heading_3": 3}[kind]
            text = _rich_text(payload.get("rich_text"))
            if text:
                lines.append(f"{'#' * level} {text}")
        elif kind == "bulleted_list_item":
            text = _rich_text(payload.get("rich_text"))
            if text:
                lines.append(f"{indent}- {text}")
        elif kind == "numbered_list_item":
            text = _rich_text(payload.get("rich_text"))
            if text:
                lines.append(f"{indent}1. {text}")
        elif kind == "to_do":
            text = _rich_text(payload.get("rich_text"))
            mark = "x" if payload.get("checked") else " "
            lines.append(f"{indent}- [{mark}] {text}")
        elif kind == "toggle":
            text = _rich_text(payload.get("rich_text"))
            lines.append(f"{indent}- {text}")
        elif kind == "quote":
            text = _rich_text(payload.get("rich_text"))
            if text:
                lines.extend(f"> {line}" for line in text.splitlines())
        elif kind == "callout":
            text = _rich_text(payload.get("rich_text"))
            emoji = (payload.get("icon") or {}).get("emoji", "💡")
            if text:
                lines.append(f"> {emoji} {text}")
        elif kind == "code":
            text = _plain(payload.get("rich_text"))
            language = payload.get("language", "")
            lines.append(f"```{language}\n{text}\n```")
        elif kind == "divider":
            lines.append("---")
        elif kind == "equation":
            lines.append(f"$$ {payload.get('expression', '')} $$")
        elif kind in ("image", "video", "file", "pdf"):
            url = ""
            for key in ("external", "file"):
                if isinstance(payload.get(key), dict):
                    url = payload[key].get("url", "")
                    break
            caption = _plain(payload.get("caption"))
            label = {"image": "صورة", "video": "فيديو", "file": "ملف", "pdf": "PDF"}[kind]
            lines.append(f"[{label}{': ' + caption if caption else ''}]({url})")
        elif kind == "bookmark":
            lines.append(f"[{payload.get('url', '')}]({payload.get('url', '')})")
        elif kind == "child_page":
            lines.append(f"### صفحة فرعية: {payload.get('title', '')}")
        elif kind == "child_database":
            lines.append(f"### قاعدة بيانات فرعية: {payload.get('title', '')}")
        elif kind == "table":
            table = self.table_markdown(block)
            if table:
                lines.append(table)
        elif kind == "table_row":
            cells = [_plain(cell) for cell in payload.get("cells", [])]
            lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
        elif kind == "synced_block":
            pass
        elif kind == "link_to_page":
            lines.append(f"[صفحة مرتبطة]({payload.get('page_id', '')})")

        if block.get("has_children") and kind not in ("child_page", "child_database", "table"):
            child_md = self.blocks_to_markdown(self.children(block["id"]), depth + 1)
            if child_md:
                lines.append(child_md)

        return "\n".join(lines)

    def table_markdown(self, block: Dict[str, Any]) -> str:
        """يحول جدول Notion لجدول Markdown بصف فاصل بعد العنوان."""
        rows = [row for row in self.children(block["id"]) if row.get("type") == "table_row"]
        if not rows:
            return ""
        out: List[str] = []
        for index, row in enumerate(rows):
            cells = [_plain(cell) for cell in (row.get("table_row") or {}).get("cells", [])]
            if not cells:
                continue
            rendered = [cell.replace("|", "\\|").replace("\n", " ") for cell in cells]
            out.append("| " + " | ".join(rendered) + " |")
            if index == 0:
                out.append("|" + "|".join(["---"] * len(rendered)) + "|")
        return "\n".join(out)

    def blocks_to_markdown(self, blocks: Iterable[Dict[str, Any]], depth: int = 0) -> str:
        parts: List[str] = []
        for block in blocks:
            md = self.block_to_markdown(block, depth)
            if not md:
                continue
            # صفوف الجدول بتتلزق في بعضها عشان الجدول يترسم صح في Markdown
            if block.get("type") == "table_row" and parts:
                parts[-1] = parts[-1] + "\n" + md
            else:
                parts.append(md)
        return "\n\n".join(parts).strip()

    def page_markdown(self, page_id: str) -> Document:
        page = self.get_page(page_id)
        props = page.get("properties") or {}
        title = ""
        for prop in props.values():
            if prop.get("type") == "title":
                title = _plain(prop.get("title"))
                break
        title = title or f"صفحة {page_id[:8]}"

        lines = [f"# {title}", ""]
        extra = []
        for name, prop in props.items():
            if prop.get("type") == "title":
                continue
            value = _property_value(prop)
            if value:
                extra.append(f"- **{name}**: {value}")
        if extra:
            lines.extend(extra)
            lines.append("")

        body = self.blocks_to_markdown(self.children(page_id))
        lines.append(body)
        text = "\n".join(lines).strip()
        text, truncated = truncate(text, 120000)
        if truncated:
            text += "\n\n[... الصفحة أطول من الحد فتم قصها ...]"
        return Document(
            source="notion",
            ref=page_id,
            title=title,
            text=text,
            meta={"id": page_id, "type": "page", "url": page.get("url", "")},
        )

    def database_markdown(self, database_id: str) -> Document:
        database = self.get_database(database_id)
        title = _plain(database.get("title")) or f"قاعدة بيانات {database_id[:8]}"
        rows = self.query_database(database_id, limit=self.cfg.max_items)

        lines = [f"# {title}", "", f"عدد الصفوف المقروءة: {len(rows)}", ""]
        if rows:
            columns: List[str] = []
            for row in rows:
                for name in (row.get("properties") or {}).keys():
                    if name not in columns:
                        columns.append(name)
            lines.append("| " + " | ".join(columns) + " |")
            lines.append("|" + "|".join(["---"] * len(columns)) + "|")
            for row in rows:
                values = []
                for column in columns:
                    prop = (row.get("properties") or {}).get(column) or {}
                    values.append(_property_value(prop).replace("|", "\\|").replace("\n", " "))
                lines.append("| " + " | ".join(values) + " |")
            lines.append("")
            for index, row in enumerate(rows[:10], start=1):
                lines.append(f"## صف {index}")
                try:
                    lines.append(self.blocks_to_markdown(self.children(row["id"])))
                except NotionError:
                    continue
                lines.append("")

        text, truncated = truncate("\n".join(lines).strip(), 120000)
        if truncated:
            text += "\n\n[... قاعدة البيانات أطول من الحد فتم قصها ...]"
        return Document(
            source="notion",
            ref=database_id,
            title=title,
            text=text,
            meta={"id": database_id, "type": "database", "url": database.get("url", "")},
        )


def collect(cfg: NotionConfig, token: Optional[str], pages: Sequence[str] = (),
            databases: Sequence[str] = (), search_query: str = "",
            warnings: Optional[List[str]] = None) -> SourceResult:
    """يجمع صفحات وقواعد بيانات Notion كـDocuments."""
    result = SourceResult(name="notion")
    if warnings:
        result.warnings.extend(warnings)

    if not token:
        result.warnings.append(
            "توكن Notion مش موجود، فاتخطى Notion واشتغلت على Obsidian بس. "
            "لو عايز Notion: حط NOTION_TOKEN في البيئة أو في config.json."
        )
        return result

    client = NotionClient(cfg, token)
    pages = [p for p in pages if p]
    databases = [d for d in databases if d]

    if not pages and not databases and not search_query:
        result.warnings.append("مفيش صفحات أو قواعد بيانات محددة لـNotion، فاتخطى المصدر ده.")
        return result

    for page_id in pages:
        try:
            result.documents.append(client.page_markdown(page_id))
        except NotionError as exc:
            result.warnings.append(f"صفحة {page_id}: {exc}")

    for database_id in databases:
        try:
            result.documents.append(client.database_markdown(database_id))
        except NotionError as exc:
            result.warnings.append(f"قاعدة بيانات {database_id}: {exc}")

    if search_query:
        try:
            results = client.search(search_query, limit=cfg.max_items)
        except NotionError as exc:
            result.warnings.append(f"بحث Notion: {exc}")
            results = []
        for item in results:
            try:
                if item.get("object") == "database":
                    result.documents.append(client.database_markdown(item["id"]))
                else:
                    result.documents.append(client.page_markdown(item["id"]))
            except NotionError as exc:
                result.warnings.append(f"عنصر {item.get('id', '')}: {exc}")

    if not result.documents and not result.warnings:
        result.warnings.append("Notion مرجعش أي محتوى.")
    return result

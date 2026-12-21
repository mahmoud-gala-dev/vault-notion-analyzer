"""قوالب البرومبت والمخطط اللي بيرجع من الموديل."""
from __future__ import annotations

from typing import Any, Dict, List

SEVERITY = ["عالية", "متوسطة", "منخفضة"]


def analysis_schema() -> Dict[str, Any]:
    """مخطط JSON اللي بنطلب من الموديل يرجعه."""
    def item(extra: Dict[str, Any] = None, required: List[str] = None) -> Dict[str, Any]:
        properties = {
            "title": {"type": "string", "description": "عنوان قصير"},
            "detail": {"type": "string", "description": "شرح مختصر مع دليل من الملفات"},
        }
        if extra:
            properties.update(extra)
        return {
            "type": "object",
            "properties": properties,
            "required": required or ["title", "detail"],
        }

    return {
        "type": "object",
        "properties": {
            "summary": {
                "type": "string",
                "description": "ملخص المشروع: هو إيه، بيعمل إيه، وأهم مكوناته (٣-٦ أسطر)",
            },
            "status": {
                "type": "string",
                "description": "الحالة الحالية: اللي خلص واللي لسه شغال واللي واقف",
            },
            "risks": {
                "type": "array",
                "description": "المخاطر والمشاكل الفنية أو التنظيمية",
                "items": item({"severity": {"type": "string", "description": "عالية أو متوسطة أو منخفضة"}},
                              ["title", "detail", "severity"]),
            },
            "tasks": {
                "type": "array",
                "description": "المهام والخطوات التالية المستخلصة من الملفات",
                "items": item({"priority": {"type": "string", "description": "عالية أو متوسطة أو منخفضة"}},
                              ["title", "detail", "priority"]),
            },
            "contradictions": {
                "type": "array",
                "description": "التناقضات: معلومة في ملف بتخالف معلومة في ملف تاني",
                "items": item({"sources": {"type": "array", "items": {"type": "string"}}},
                              ["title", "detail"]),
            },
            "suggestions": {
                "type": "array",
                "description": "اقتراحات عملية للتحسين",
                "items": item(),
            },
        },
        "required": ["summary", "status", "risks", "tasks", "contradictions", "suggestions"],
    }


RULES = """قواعد لازم تلتزم بيها:
- اكتب كل حاجة بالعربي الفصيح البسيط.
- اعتمد على الملفات اللي تحت بس. متخترعش تفاصيل ولا تفترض مميزات مش مكتوبة.
- كل نقطة تذكر فيها اسم الملف اللي جبت منها المعلومة (بين قوسين).
- لو قسم مفيش فيه حاجة واضحة، ارجع مصفوفة فاضية [] بدل ما تألف.
- رتب المخاطر والمهام بالأهم أولًا.
- رجّع JSON صالح بس، من غير أي كلام قبله أو بعده."""


def chunk_prompt(project: str, index: int, total: int, content: str) -> str:
    """برومبت تحليل قطعة واحدة."""
    scope = (
        f"دي القطعة {index} من {total} من ملفات مشروع «{project}»."
        if total > 1
        else f"دي كل ملفات مشروع «{project}» المتاحة."
    )
    return f"""أنت محلل مشاريع ومهندس برمجيات خبير. هتقرا ملفات المشروع وتحللها.

{scope}

المطلوب منك:
1. summary: ملخص المشروع (هو إيه، بيعمل إيه، أهم مكوناته).
2. status: الحالة الحالية (اللي خلص، اللي شغال، اللي واقف).
3. risks: المخاطر والمشاكل (كل واحدة بعنوان + شرح + خطورة).
4. tasks: المهام والخطوات التالية (كل واحدة بعنوان + شرح + أولوية).
5. contradictions: أي تناقض بين الملفات (مع أسماء الملفات).
6. suggestions: اقتراحات عملية.

{RULES}

ملفات المشروع:
{content}
"""


def synthesis_prompt(project: str, partials: List[Dict[str, Any]], files_count: int, chunks: int) -> str:
    """برومبت تجميع تحليلات القطع في تقرير واحد."""
    import json

    body = json.dumps(partials, ensure_ascii=False, indent=1)
    return f"""أنت محلل مشاريع ومهندس برمجيات خبير. تحت تلاقي تحليلات جزئية لمشروع «{project}»
اتعملت على {chunks} قطع من الملفات ({files_count} مستند إجمالًا).

مهمتك: تدمجهم في تحليل واحد متماسك من غير تكرار.

- ادمج النقاط المتشابهة في نقطة واحدة، وكمّل التفاصيل الناقصة من القطع التانية.
- لو نقطة ظهرت في قطعة واحدة بس، سيبها زي ما هي.
- خلي summary و status شاملين للمشروع كله مش لقطعة واحدة.
- لو فيه تناقض بين تحليلين، اذكره في contradictions.
- حافظ على نفس الشكل والمفاتيح.

{RULES}

التحليلات الجزئية:
{body}
"""

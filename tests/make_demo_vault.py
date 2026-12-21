#!/usr/bin/env python3
"""يبني خزنة Obsidian تجريبية بملفات وهمية لمشروع، عشان تجربة الأداة.

الاستخدام:
    python3 tests/make_demo_vault.py /tmp/demo-vault
"""
import sys
from pathlib import Path

FILES = {
    "Projects/nile-tracker/README.md": """---
tags: [nile-tracker, docs]
project: Nile Tracker
status: active
---
# Nile Tracker

نظام بسيط لإدارة مخزون قطع الغيار لمحطات المعالجة.

## المكونات
- واجهة React + TypeScript (Vite).
- API بـNode.js وExpress، قاعدة بيانات PostgreSQL.
- وحدة تقارير PDF.

## الأدوار
- مدير المخزون: يضيف الأصناف ويعدل الكميات.
- فني الصيانة: يطلب قطعة برقم أمر الشغل.
- المشرف: يعتمد الطلبات.

#nile-tracker #architecture
""",
    "Projects/nile-tracker/status.md": """---
tags: [nile-tracker]
updated: 2026-12-18
---
# حالة المشروع

## اللي خلص
- شاشة الأصناف مع البحث والفلترة.
- استلام أمر الشراء بند بند (F3) — اتسلم في 15 ديسمبر.
- لوت FEFO بقى افتراضي في شاشة الصرف.

## اللي شغال
- تقارير PDF (60%).
- صلاحيات المشرف لسه تحت الاختبار.

## اللي واقف
- ربط بوابة الموردين — مستني بيانات الوصول من العميل.
""",
    "Projects/nile-tracker/risks.md": """---
tags: [nile-tracker, risks]
---
# مخاطر معروفة

- الاستعلامات على جدول الحركات بطيئة لما يتعدى 200 ألف صف (شكوى من فرع طنطا).
- مفيش نسخ احتياطي مجدول لقاعدة البيانات؛ النسخ يدوي.
- ملفات التصدير Excel بتفشل لو الأصناف فيها رموز عربية مختلطة.
- الاعتماد على مزود SMS واحد لإشعارات الطلبات.
""",
    "Projects/nile-tracker/decisions.md": """---
tags: [nile-tracker, decisions]
---
# سجل القرارات

- 2026-12-02: نستخدم FEFO في الصرف، لكن القرار اتأجل للنسخة 1.2.
- 2026-12-09: نستبعد تطبيق موبايل في النسخة الأولى.
- 2026-12-14: استلام أمر الشراء هيتم بند بند مش بالكمية الإجمالية.
- 2026-12-16: التقارير هتطلع PDF بس، مفيش Excel.
""",
    "Projects/nile-tracker/api-notes.md": """---
tags: [nile-tracker, api]
---
# ملاحظات الـAPI

- `GET /api/parts` — قائمة الأصناف، فيها فلترة `q` و `warehouse_id`.
- `POST /api/work-orders/{id}/parts` — طلب قطعة لأمر شغل.
- `POST /api/purchases/{id}/receive` — استلام أمر شراء (بند بند).
- المصادقة بـJWT، والتوكن صالح 8 ساعات.
- مفيش rate limit على المسارات العامة.
""",
    "Projects/nile-tracker/data/parts.csv": """sku,name,warehouse,qty,expiry
NP-1001,فلتر زيت,طنطا,42,2027-04-30
NP-1002,سير ماكينة,المحلة,7,2026-09-01
NP-1003,حساس ضغط,طنطا,0,2027-01-15
NP-1004,طلمبة مياه,القاهرة,3,2028-02-20
""",
    "Projects/other-app/notes.md": """---
tags: [other-app]
---
# تطبيق تاني

ملاحظات مشروع مختلف خالص، المفروض متظهرش في تحليل nile-tracker.
""",
    "Inbox/scratch.md": """# مسودة

أفكار متفرقة من غير أي وسم، المفروض متظهرش في تحليل المشروع.
""",
    "_reports/nile-tracker-2026-12-01-0900.md": """# تقرير قديم

تقرير قديم المفروض الأداة تتجاهله وهي بتقرا الخزنة.
""",
}


def build(target: str) -> Path:
    root = Path(target).expanduser()
    for rel, content in FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    (root / ".obsidian").mkdir(exist_ok=True)
    (root / ".obsidian" / "app.json").write_text('{"legacyEditor": false}', encoding="utf-8")
    return root


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "/tmp/demo-vault"
    print(f"اتعملت الخزنة التجريبية في: {build(target)}")

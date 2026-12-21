# vault-notion-analyzer

أداة بتقرا ملفات مشروع من **Obsidian** ومن **Notion**، وبتحللها بالذكاء الاصطناعي،
وترجّع تقرير عربي منظم: مهام، المهمة الجاية، نسبة تقدم، وشرح مبسط بأمثلة.

فيها **تلات نسخ** شغالة على نفس الفكرة:

| النسخة | التشغيل | المناسب لإيه |
| --- | --- | --- |
| **واجهة الويب** | <https://mahmoud-gala-dev.github.io/vault-notion-analyzer/> | من أي جهاز أو موبايل، من غير تنصيب |
| **واجهة سطح المكتب** | `python3 app.py` | Notion بالتوكن، وقراءة الخزنة تلقائيًا |
| **سطر الأوامر** | `python3 analyze.py` | تشغيل مجدول أو من سكربت |

مفيش مكتبات خارجية في أي نسخة: بايثون 3 في المحلي، وVanilla JS في الويب.

---

## 1) واجهة الويب (GitHub Pages)

اللينك: **<https://mahmoud-gala-dev.github.io/vault-notion-analyzer/>**

- **PIN**: الافتراضي `441988`، بيتغيّر من الإعدادات، ومتخزن hashed (PBKDF2) في المتصفح.
- **Obsidian**: بتختار مجلد الخزنة من المتصفح (File System Access API)، والملفات بتتقرا **محليًا** ومش بتترفع لأي سيرفر.
  لو المتصفح مش داعم، اسحب الملفات أو ملف zip وأفلته.
- **الملفات المقروءة**: `md` و `pdf` بس (نص الـPDF بيتستخرج في المتصفح نفسه). أي كود أو صور أو بيانات بيتخطى.
- **عدّاد الفولدرات**: كل فولدر بيظهر جنبه عدد ملفات التوثيق اللي جواه، والفولدرات المستثناة بتظهر تحت
  «مستثنى» ومعاها عدد الملفات اللي اتخطت. **استثناء فولدرات** فيه خانة: كل سطر فولدر بيتخطى هو وكل اللي تحته
  (الافتراضي: `node_modules`, `.git`, `.obsidian`, `dist`, `build` … وبتضيف عليها).
- **Notion**: الـAPI بتاع Notion مش مسموح من المتصفح (CORS)، فاستخدم **Export → Markdown & CSV** من Notion
  وارفع الـzip أو الصق المحتوى. للـNotion بالتوكن استخدم نسخة سطح المكتب.
- **المزودات**: Gemini و Grok بمفاتيح متعددة، اختبار لكل مفتاح، تبديل، وfallback تلقائي.
  المفاتيح بتتخزن في `localStorage` على جهازك بس.
- **الخصوصية**: مفيش سيرفر في النص. المتصفح بيكلم Google/xAI على طول، والملفات بتفضل على جهازك.

> **تنبيه أمني**: قفل الـPIN في نسخة الويب بيمنع اللي بيستخدم جهازك من فتح الصفحة،
> لكنه **مش تشفير**: أي حد يفتح أدوات المطور في نفس المتصفح يقدر يشوف المفاتيح.
> على جهاز مشترك استخدم نسخة سطح المكتب.

---

## 2) واجهة سطح المكتب (`app.py`)

```bash
python3 app.py
```

- بتفتح `http://127.0.0.1:8765` في المتصفح، والسيرفر بيسمع على `127.0.0.1` بس (مش متاح على الشبكة).
- نفس الـPIN، ونفس المزودات، بس المفاتيح بتتخزن في ملف بره الريبو: `~/.vault-notion-analyzer/settings.json`
  بصلاحيات `0600`.
- **Notion بالتوكن** شغال هنا: حط التوكن و IDs الصفحات/قواعد البيانات، والأداة بتقرا الصفحات
  وقواعد البيانات وتحولها Markdown.
- بيقرا مجلد الخزنة من مسار في الإعدادات، وبيحفظ التقارير في `<الخزنة>/_reports`.
- **فولدر توثيق من الجهاز**: زرار «اختار فولدر» بيفتح نافذة اختيار المجلد من النظام، وبعدها «تحميل»
  بياخد ملفات `.md` و `.pdf` بس (الكود والصور والمرفقات والفولدرات الفاضية مش بتظهر)، مع عدّ لكل فولدر
  وحقل استثناءات (سطر لكل فولدر بيتخطى هو وكل اللي تحته).
- **PDF**: بيتقرا بـ`pdftotext` لو موجود، وإلا بقارئ مدمج ببايثون القياسي (فك ضغط الـstreams وقراءة أوامر النص).
- **اتصال Obsidian مباشر** بإضافة [Local REST API](https://community.obsidian.md/plugins/obsidian-local-rest-api):
  عنوان (افتراضي `http://127.0.0.1:27123`) + API key، و«اختبار الاتصال» بيوري اسم الخزنة وعدد الملفات.
- خيارات: `--port`, `--no-browser`, `--data-dir`.

---

## 3) سطر الأوامر (`analyze.py`)

أداة CLI ببايثون: بتجمع ملفات المشروع، بتقسمها لو كبيرة، بتحللها، وبتكتب تقرير Markdown + JSON في الخزنة.

مفيش مكتبات خارجية: بايثون 3 بس.

---

## المميزات

- **مصدرين، كل واحد شغال لوحده**: Obsidian من مجلد الخزنة، وNotion من الـAPI الرسمي.
  لو توكن Notion مش موجود، الأداة بتشتغل على Obsidian بس وبتقولك كده.
- **اختيار ملفات المشروع** بالفولدر، أو بالوسم (`#tag` أو `tags` في الـfrontmatter)، أو بكلمة في مسار الملف.
- **تحليل عربي منظم**: ملخص المشروع، الحالة، المخاطر، المهام، التناقضات، اقتراحات.
- **تقسيم تلقائي**: لو المحتوى كبير، بيتقسم لقطع، كل قطعة بتتحلل لوحدها، وبعدين بيتجمعوا في تقرير واحد.
- **مخرجات جاهزة**: تقرير `.md` في فولدر التقارير جوه الخزنة، وملف `.json` فيه الرد الخام، وملخص في التيرمنال.
- **وضع تجربة `--dry-run`**: بيجمع ويحسب الحجم والتكلفة التقريبية من غير ما يبعت حاجة للموديل.
- **مفيش أسرار في الكود**: المفاتيح من متغيرات البيئة أو من `config.json` المحلي اللي الـ`.gitignore` بيغطيه.

---

## المتطلبات

- Python 3.8 أو أحدث (اتظبط على 3.10 و3.12).
- مفتاح Gemini API (مجاني للاستخدام الخفيف): <https://aistudio.google.com/apikey>
- اختياري: توكن Notion integration (لو عايز تقرا من Notion كمان).

---

## التنصيب

```bash
git clone https://github.com/mahmoud-gala-dev/vault-notion-analyzer.git
cd vault-notion-analyzer
cp examples/config.example.json config.json
```

بعد كده عدّل `config.json` وحط مسار الخزنة. `config.json` مستثنى من Git، فمش هيتعمله كوميت بالغلط.

على ويندوز (PowerShell) نفس الخطوات، وبدّل `cp` بـ`copy`.

---

## إعداد سريع (5 خطوات)

1. **مفتاح Gemini**: اعمل مفتاح من <https://aistudio.google.com/apikey>، وحطه في متغير بيئة:

   ```bash
   # Linux / macOS
   export GEMINI_API_KEY="المفتاح-بتاعك"

   # Windows PowerShell
   $env:GEMINI_API_KEY="المفتاح-بتاعك"
   ```

   لو عايزه دائم على ويندوز: `setx GEMINI_API_KEY "المفتاح"` وبعدها افتح تيرمنال جديد.

2. **مسار الخزنة**: في `config.json`:

   ```json
   { "obsidian": { "vault_path": "C:/Users/mrbea/Documents/Obsidian/MyVault" } }
   ```

   المسار هو الفولدر اللي فيه ملفات Obsidian بتاعتك (الفولدر اللي فيه `.obsidian`).

3. **جرّب من غير ما تبعت حاجة**:

   ```bash
   python3 analyze.py --project med-cmms --dry-run
   ```

4. **شغّل التحليل**:

   ```bash
   python3 analyze.py --project med-cmms
   ```

5. **التقرير** هتلاقيه في `<الخزنة>/_reports/med-cmms-YYYY-MM-DD-HHMM.md` ومعه `.json`.

---

## إعداد Notion (اختياري)

Notion محتاج **integration** تشتركها مع الصفحات اللي عايز تقراها. من غير المشاركة دي، الـAPI بيرجع 404.

### 1. اعمل integration

1. افتح <https://www.notion.so/my-integrations> واضغط **New integration**.
2. اختار الاسم والـworkspace، ونوعه **Internal**.
3. من صفحة الـintegration، انسخ **Internal Integration Secret** (بيبدأ بـ`ntn_` أو `secret_`).

### 2. شارك الصفحات مع الـintegration

دي أهم خطوة وبتتنسى كتير:

1. افتح الصفحة أو قاعدة البيانات في Notion.
2. من فوق على اليمين: **•••** → **Connections** (أو **Add connections**) → اختار الـintegration بتاعك → **Confirm**.
3. كررها مع كل صفحة أو قاعدة بيانات عايز الأداة تقراها، أو شارك الصفحة الأم وهي بتنزل للصفحات اللي جواها.

### 3. حط التوكن

```bash
# Linux / macOS
export NOTION_TOKEN="ntn_xxxxxxxx"

# Windows PowerShell
$env:NOTION_TOKEN="ntn_xxxxxxxx"
```

أو في `config.json` (الملف ده مستثنى من Git):

```json
{ "notion": { "token": "ntn_xxxxxxxx" } }
```

### 4. هات الـID

افتح الصفحة في المتصفح، والـID هو آخر 32 حرف في الرابط:

```
https://www.notion.so/My-Page-1a2b3c4d5e6f7890a1b2c3d4e5f67890
                              └──────────── الـID ────────────┘
```

تحطه في `config.json` تحت المشروع، أو على سطر الأوامر بـ`--notion-page`.

---

## الإعدادات (`config.json`)

| المفتاح | المعنى |
| --- | --- |
| `obsidian.vault_path` | مسار مجلد الخزنة |
| `obsidian.reports_dir` | فولدر التقارير جوه الخزنة (افتراضي `_reports`) |
| `obsidian.include_extensions` | امتدادات الملفات النصية اللي تتقرا |
| `obsidian.exclude_dirs` | مجلدات تتجاهل (`.obsidian`, `node_modules` ...) |
| `obsidian.max_file_chars` | أقصى حجم للملف الواحد قبل القص (افتراضي 40000) |
| `notion.token_env` | اسم متغير البيئة اللي فيه التوكن (افتراضي `NOTION_TOKEN`) |
| `notion.token` | التوكن مباشرة (يفضل متغير البيئة) |
| `notion.pages` / `notion.databases` | IDs افتراضية |
| `notion.max_items` | أقصى عدد صفحات/صفوف من Notion |
| `ai.model` | موديل Gemini (افتراضي `gemini-2.5-flash`) |
| `ai.max_chars_per_chunk` | أقصى حجم للقطعة الواحدة (افتراضي 60000 حرف) |
| `ai.temperature` | درجة الإبداع (افتراضي 0.2) |
| `projects` | قاموس المشاريع: كل مشروع وفلتره |

شكل المشروع في `projects`:

```json
{
  "projects": {
    "med-cmms": {
      "source": "obsidian",
      "folder": "Projects/med-cmms",
      "tags": ["med-cmms"],
      "path_contains": []
    },
    "mazadat": {
      "source": "both",
      "path_contains": ["mazadat"],
      "notion_pages": ["1a2b3c4d5e6f7890a1b2c3d4e5f67890"],
      "notion_databases": [],
      "notion_search": ""
    }
  }
}
```

---

## أمثلة أوامر

```bash
# تجربة من غير إرسال: يجمع ويعرض الحجم وعدد القطع
python3 analyze.py --project med-cmms --dry-run

# تحليل كامل (المصدر من الإعدادات)
python3 analyze.py --project med-cmms

# Obsidian بس، بفلتر وسم
python3 analyze.py --project med-cmms --source obsidian --tag med-cmms

# Notion بس، بصفحة معينة
python3 analyze.py --source notion --notion-page 1a2b3c4d5e6f7890a1b2c3d4e5f67890

# الاتنين مع بعض
python3 analyze.py --project mazadat --source both

# موديل تاني
python3 analyze.py --project med-cmms --model gemini-2.5-pro

# إيه الموديلات المتاحة على مفتاحك؟
python3 analyze.py --list-models

# الإعدادات الحالية (من غير أي أسرار)
python3 analyze.py --show-config

# تحليل كل الخزنة من غير مشروع
python3 analyze.py --vault "D:/Obsidian/MyVault" --dry-run
```

### كل الخيارات

| الخيار | الوظيفة |
| --- | --- |
| `--project NAME` | اسم المشروع (من `config.json`، أو فولدر/كلمة في الخزنة) |
| `--source obsidian\|notion\|both` | مصدر المحتوى |
| `--model NAME` | موديل Gemini |
| `--dry-run` | يجمع ويعرض الحجم من غير إرسال |
| `--list-models` | موديلات Gemini المتاحة على مفتاحك |
| `--show-config` | يعرض الإعدادات (بدون أسرار) |
| `--vault PATH` | مسار الخزنة (يغلب الإعدادات) |
| `--folder PATH` | فولدر المشروع جوه الخزنة |
| `--tag TAG` | وسم (يتكرر) |
| `--path-contains WORD` | كلمة في مسار الملف (يتكرر) |
| `--notion-page ID` / `--notion-database ID` | عناصر Notion (تتكرر) |
| `--notion-search WORD` | بحث في Notion |
| `--output-dir PATH` | فولدر التقارير |
| `--max-chars N` | أقصى حجم للقطعة |
| `--max-file-chars N` | أقصى حجم للملف الواحد |
| `--no-obsidian` | تجاهل Obsidian |

---

## إزاي بتختار ملفات المشروع؟

بالترتيب:

1. **فولدر**: كل الملفات اللي تحت `Projects/med-cmms`.
2. **وسم**: أي ملف فيه `#med-cmms` أو `tags: [med-cmms]` في الـfrontmatter.
3. **كلمة في المسار**: أي ملف مساره فيه كلمة معينة (مثلًا `med`).

لو المشروع مش موجود في `config.json` ومحددتش فولدر ولا وسم، الأداة بتدوّر على فولدر بنفس اسم المشروع،
ولو ملقتهوش بتستخدم اسم المشروع ككلمة في المسار.

الفلاتر بتتجمع مع بعض (فولدر **و** وسم **و** كلمة في المسار)، فلو النتيجة فاضية خفف الشروط.

المستبعد دايمًا: `.obsidian`، `.git`، `node_modules`، فولدر التقارير، وأي ملف باين إنه binary.

---

## المخرجات

```
<الخزنة>/_reports/med-cmms-2026-12-21-1930.md     ← التقرير
<الخزنة>/_reports/med-cmms-2026-12-21-1930.json   ← الرد الخام + الإحصاءات
```

التقرير فيه: ملخص المشروع، الحالة الحالية، المخاطر (بدرجة خطورة)، المهام والخطوات التالية،
التناقضات (بأسماء الملفات)، اقتراحات، وقائمة الملفات اللي اتقرت.

ملف الـJSON فيه كمان: الموديل، عدد الحروف والقطع، رد كل قطعة لوحده، والتحذيرات.

---

## التقسيم والحدود

- المحتوى بيتقسم لقطع بحجم `ai.max_chars_per_chunk` (افتراضي 60 ألف حرف ≈ 15 ألف توكن).
- كل قطعة بتتحلل لوحدها، وبعدين طلب تاني بيجمع التحليلات في تقرير واحد (بيدمج المتكرر).
- الملف الواحد الأكبر من `max_file_chars` بيتقص وبيتعلم عليه في التقرير.
- تقدير التوكنز في `--dry-run` تقريبي (4 حروف ≈ توكن).

---

## الأمان

- مفيش أي مفتاح أو توكن في الكود ولا في الريبو.
- `config.json` و`.env` وملفات التوكنز كلها في `.gitignore`.
- المفاتيح بتتقري من `GEMINI_API_KEY` و`NOTION_TOKEN`.
- كل الاتصالات HTTPS: `generativelanguage.googleapis.com` و`api.notion.com`.
- الأداة بتقرا بس من Notion، مش بتكتب فيه.
- لو شاركت توكن بالغلط في شات أو في كوميت، اعمل واحد جديد فورًا وامسح القديم.

---

## حل المشاكل الشائعة

**`404` من Gemini / الموديل مش موجود**
الموديلات بتتغير. شغّل:

```bash
python3 analyze.py --list-models
python3 analyze.py --project med-cmms --model <اسم-موديل-من-القائمة>
```

**`401` أو `403` من Gemini**
المفتاح غلط أو Gemini API مش مفعّل في المشروع بتاعك.

**Notion بيرجع `404`**
الصفحة مش متشاركة مع الـintegration. افتح الصفحة → **•••** → **Connections** → ضيف الـintegration.

**Notion بيرجع `401`**
التوكن غلط أو اتعمله revoke.

**`مفيش أي ملفات أو صفحات طابقت المشروع`**
الفلاتر ضيقة أو المسار غلط. جرّب `--dry-run --folder ""` أو `--path-contains جزء-من-الاسم`،
وشوف `--show-config` للتأكد من مسار الخزنة.

**التحليل بيرجع تحذير إن الرد اتقص**
قلل `--max-chars` (مثلًا 40000) عشان كل قطعة تطلع تحليل كامل.

**بيبطأ أو بيستهلك توكنز كتير**
ضيّق الفلتر (فولدر أو وسم)، أو زوّد `--max-file-chars` أقل.

---

## الاختبارات

```bash
python3 -m unittest discover -s tests -v
```

الاختبارات بتشتغل من غير إنترنت ومن غير أي مفتاح حقيقي:

- تبني خزنة تجريبية بملفات وهمية (`tests/make_demo_vault.py`).
- بتشغّل سيرفر Gemini وهمي محلي (`tests/mock_gemini.py`) للتأكد إن التحليل والتقرير بيكتبوا صح.

تجربة يدوية كاملة:

```bash
python3 tests/make_demo_vault.py /tmp/demo-vault
python3 analyze.py --vault /tmp/demo-vault --project nile-tracker --dry-run

python3 tests/mock_gemini.py --port 8765 &
GEMINI_API_KEY=test python3 analyze.py --vault /tmp/demo-vault --project nile-tracker \
  --source obsidian --api-base http://127.0.0.1:8765/v1beta
```

---

## بنية المشروع

```
analyze.py            # CLI
app.py                # واجهة سطح المكتب (سيرفر محلي)
analyzer/             # منطق CLI المشترك: مصادر، تقسيم، برومبت، تقارير
analyzer/gui/         # واجهة سطح المكتب: سيرفر، PIN، مزودات، خدمات
web/                  # صفحات واجهة سطح المكتب
webapp/               # نسخة الويب اللي بتتنشر على gh-pages
tests/                # اختبارات + سيرفرات وهمية (Gemini / Notion)
```

نسخة الويب بتتنشر من فولدر `webapp/` على فرع `gh-pages`.

---

## الرخصة

MIT — شوف [LICENSE](LICENSE).

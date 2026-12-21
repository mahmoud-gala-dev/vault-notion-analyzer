/* محلل المشاريع — منطق الواجهة */
(() => {
  "use strict";

  const state = {
    settings: null,
    sources: { obsidian: null, notion: null },
    source: "obsidian",
    selected: null,
    rows: [],
    localScan: null,
    jobId: null,
    timer: null,
    result: null,
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  // ---------------------------------------------------------------- أدوات
  function el(tag, props = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "html") node.innerHTML = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else if (value !== null && value !== undefined) node.setAttribute(key, value);
    }
    for (const child of [].concat(children)) {
      if (child === null || child === undefined) continue;
      node.append(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  function humanChars(count) {
    if (count >= 1e6) return (count / 1e6).toFixed(1) + "M";
    if (count >= 1000) return (count / 1000).toFixed(1) + "K";
    return String(count);
  }

  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

  let toastTimer = null;
  function toast(message, ms = 3200) {
    const box = $("#toast");
    box.textContent = message;
    box.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { box.hidden = true; }, ms);
  }

  async function api(path, options = {}) {
    const opts = Object.assign({ credentials: "same-origin", headers: {} }, options);
    opts.headers = Object.assign({ "X-Requested-With": "vna" }, opts.headers || {});
    if (opts.body && typeof opts.body !== "string") {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(path, opts);
    let data = {};
    try { data = await res.json(); } catch (_) { /* رد فاضي */ }
    if (!res.ok) {
      if (res.status === 401 && path !== "/api/login") showPin();
      throw new Error(data.error || "حصل خطأ (" + res.status + ")");
    }
    return data;
  }

  // ---------------------------------------------------------------- الثيم
  function applyTheme(theme) {
    const root = document.documentElement;
    if (theme === "auto") {
      const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
      root.dataset.theme = dark ? "dark" : "light";
    } else {
      root.dataset.theme = theme;
    }
  }

  async function toggleTheme() {
    const current = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
    const next = current === "dark" ? "light" : "dark";
    applyTheme(next);
    try {
      const data = await api("/api/settings", { method: "POST", body: { theme: next } });
      state.settings = data.settings;
    } catch (err) { toast(err.message); }
  }

  // ---------------------------------------------------------------- القفل
  function showPin() {
    $("#pin-screen").hidden = false;
    $("#app").hidden = true;
    $("#pin-input").value = "";
    setTimeout(() => $("#pin-input").focus(), 80);
  }

  async function showApp() {
    $("#pin-screen").hidden = true;
    $("#app").hidden = false;
    await loadSettings();
    await loadSources();
  }

  async function submitPin(event) {
    event.preventDefault();
    const pin = $("#pin-input").value.trim();
    const error = $("#pin-error");
    error.hidden = true;
    if (!pin) return;
    $("#pin-submit").disabled = true;
    try {
      const data = await api("/api/login", { method: "POST", body: { pin } });
      $("#pin-hint").hidden = !data.pin_is_default;
      await showApp();
      if (data.pin_is_default) toast("انت داخل بالـPIN الافتراضي — غيّره من الإعدادات");
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      $("#pin-input").value = "";
      $("#pin-input").focus();
    } finally {
      $("#pin-submit").disabled = false;
    }
  }

  // -------------------------------------------------------------- الإعدادات
  async function loadSettings() {
    const data = await api("/api/settings");
    state.settings = data.settings;
    applyTheme(state.settings.theme || "auto");
    const vault = (state.settings.obsidian || {}).vault_path || "";
    $("#vault-caption").textContent = vault || "مسار الخزنة مش متظبط — افتح الإعدادات";
    fillSettingsForm();
  }

  async function loadSources() {
    const data = await api("/api/sources");
    state.sources = data.sources;
    renderItems();
  }

  // ------------------------------------------------------------ قائمة العناصر
  const KIND_META = {
    report: { icon: "▤", label: "تقرير" },
    folder: { icon: "▸", label: "مجلد" },
    file: { icon: "≡", label: "ملف" },
    page: { icon: "◇", label: "صفحة" },
    database: { icon: "▦", label: "قاعدة بيانات" },
    task: { icon: "☑", label: "مهمة" },
  };

  function renderItems() {
    const box = $("#items");
    const notice = $("#source-message");
    clear(box);

    if (state.source === "obsidian" && state.localScan) {
      renderLocalScan(box);
    }

    const source = state.sources[state.source];
    if (!source) return;

    if (!source.ok) {
      notice.hidden = false;
      notice.className = "notice warn";
      notice.textContent = source.message || "المصدر مش متظبط.";
      return;
    }
    if (source.message) {
      notice.hidden = false;
      notice.className = "notice";
      notice.textContent = source.message;
    } else {
      notice.hidden = true;
    }

    const query = $("#search").value.trim().toLowerCase();
    let shown = 0;

    for (const group of source.groups || []) {
      let items = group.items || [];
      if (query) {
        items = items.filter((item) =>
          (item.title || "").toLowerCase().includes(query) ||
          (item.subtitle || "").toLowerCase().includes(query));
      }
      if (!items.length) continue;

      box.append(el("div", { class: "group-title", text: `${group.title} · ${items.length}` }));
      for (const item of items) {
        const meta = KIND_META[item.kind] || KIND_META.file;
        const button = el("button", {
          class: "item" + (state.selected && state.selected.id === item.id ? " selected" : ""),
          type: "button",
          onclick: () => selectItem(item),
          ondblclick: () => { selectItem(item); analyze(); },
        }, [
          el("span", { class: "item-icon", text: meta.icon }),
          el("span", { class: "item-text" }, [
            el("span", { class: "item-title", text: item.title }),
            el("span", { class: "item-sub", text: item.subtitle || "" }),
          ]),
        ]);
        box.append(button);
        shown += 1;
      }
    }

    if (state.rows.length) {
      box.append(el("div", { class: "group-title", text: `مهام قاعدة البيانات · ${state.rows.length}` }));
      for (const row of state.rows) {
        const button = el("button", {
          class: "item" + (state.selected && state.selected.id === row.id ? " selected" : ""),
          type: "button",
          onclick: () => selectItem(row),
        }, [
          el("span", { class: "item-icon", text: KIND_META.task.icon }),
          el("span", { class: "item-text" }, [
            el("span", { class: "item-title", text: row.title }),
            el("span", { class: "item-sub", text: row.subtitle || "" }),
          ]),
        ]);
        box.append(button);
        shown += 1;
      }
    }

    if (!shown && !query) {
      box.append(el("p", { class: "muted small", text: "مفيش عناصر هنا." }));
    }
    if (!shown && query) {
      box.append(el("p", { class: "muted small", text: "مفيش نتائج للبحث ده." }));
    }
  }

  async function selectItem(item) {
    state.selected = item;
    if (item.kind !== "database") state.rows = [];
    renderItems();
    $("#selection-bar").hidden = false;
    $("#sel-title").textContent = item.title;
    $("#sel-sub").textContent = (KIND_META[item.kind] || {}).label + " · " + (item.subtitle || "");

    if (item.kind === "database") {
      state.rows = [];
      try {
        const data = await api("/api/notion/rows?database=" + encodeURIComponent(item.id));
        state.rows = data.items || [];
        renderItems();
        if (state.rows.length) toast(`فيه ${state.rows.length} مهمة في القاعدة — اختار واحدة منها`);
      } catch (err) {
        toast(err.message);
      }
    }
  }

  // ---------------------------------------------------------------- التحليل
  async function analyze() {
    if (!state.selected) return;
    const provider = $("#provider-select").value || null;
    $("#empty").hidden = true;
    $("#analysis").hidden = true;
    $("#running").hidden = false;
    $("#running-stage").textContent = "بجهز…";
    $("#running-bar").style.width = "4%";
    $("#analyze-btn").disabled = true;

    try {
      const data = await api("/api/analyze", {
        method: "POST",
        body: {
          source: state.selected.source || state.source,
          kind: state.selected.kind,
          id: state.selected.id,
          provider,
        },
      });
      state.jobId = data.job_id;
      pollJob();
    } catch (err) {
      $("#running").hidden = true;
      $("#empty").hidden = false;
      $("#analyze-btn").disabled = false;
      toast(err.message, 5000);
    }
  }

  function pollJob() {
    clearTimeout(state.timer);
    state.timer = setTimeout(async () => {
      try {
        const data = await api("/api/jobs/" + state.jobId);
        const job = data.job;
        $("#running-stage").textContent = job.stage || "…";
        $("#running-bar").style.width = Math.max(4, job.percent || 0) + "%";
        if (job.status === "running") return pollJob();
        $("#analyze-btn").disabled = false;
        if (job.status === "error") {
          $("#running").hidden = true;
          $("#empty").hidden = false;
          toast(job.error || "التحليل فشل", 6000);
          return;
        }
        $("#running").hidden = true;
        state.result = job.result;
        renderResult(job.result);
      } catch (err) {
        $("#running").hidden = true;
        $("#empty").hidden = false;
        $("#analyze-btn").disabled = false;
        toast(err.message, 5000);
      }
    }, 600);
  }

  function priorityClass(value) {
    const text = (value || "").toString();
    if (text.includes("عالي")) return "pill high";
    if (text.includes("متوسط")) return "pill mid";
    if (text.includes("منخفض")) return "pill low";
    return "pill";
  }

  function renderResult(result) {
    const analysis = result.analysis;
    $("#analysis").hidden = false;

    $("#analysis-source").textContent = (result.item.kind === "folder" ? "مجلد مشروع" : (KIND_META[result.item.kind] || {}).label || "") +
      " · " + (result.item.source === "obsidian" ? "Obsidian" : "Notion");
    $("#analysis-title").textContent = result.item.title;

    const meta = $("#analysis-meta");
    clear(meta);
    [
      `${result.meta.files} مستند`,
      `${result.meta.chars.toLocaleString("ar-EG")} حرف`,
      result.meta.provider_label,
      result.meta.model,
      result.meta.generated_at,
    ].forEach((text) => meta.append(el("span", { class: "chip", text })));

    const percent = Math.max(0, Math.min(100, analysis.progress_percent || 0));
    $("#progress-value").textContent = percent + "%";
    $("#ring-value").style.strokeDashoffset = String(327 * (1 - percent / 100));
    $("#progress-note").textContent = analysis.progress_reason || "";

    $("#next-title").textContent = analysis.next_task.title || "—";
    $("#next-detail").textContent = analysis.next_task.detail || "";
    $("#next-why").textContent = analysis.next_task.why ? "ليه: " + analysis.next_task.why : "";

    $("#summary-text").textContent = analysis.summary || "";

    const tasks = analysis.tasks || [];
    $("#tasks-count").textContent = tasks.length;
    const list = $("#tasks-list");
    clear(list);
    if (!tasks.length) {
      list.append(el("li", { class: "muted" }, [el("span", { text: "مفيش مهام واضحة في الملفات." })]));
    }
    tasks.forEach((task) => {
      list.append(el("li", {}, [
        el("div", {}, [
          el("div", { class: "t-title", text: task.title }),
          task.detail ? el("div", { class: "t-detail", text: task.detail }) : null,
        ]),
        el("span", { class: priorityClass(task.priority), text: task.priority || "—" }),
      ]));
    });

    $("#explain-simple").textContent = analysis.explanation.simple || "";
    const sections = $("#explain-sections");
    clear(sections);
    (analysis.explanation.sections || []).forEach((section, index) => {
      const details = el("details", { open: index === 0 ? "open" : null }, [
        el("summary", { text: section.title }),
        el("p", { text: section.text }),
        section.example ? el("div", { class: "example", text: "مثال: " + section.example }) : null,
      ]);
      sections.append(details);
    });

    fillPlainList("#risks-list", analysis.risks, "severity", "risk");
    fillPlainList("#contradictions-list", analysis.contradictions, null, "");

    const files = result.files || [];
    $("#files-count").textContent = files.length;
    const fileBox = $("#files-list");
    clear(fileBox);
    files.slice(0, 60).forEach((file) => fileBox.append(el("span", { text: file.ref })));
    if (files.length > 60) fileBox.append(el("span", { text: `+${files.length - 60}` }));

    $("#saved-path").textContent = result.saved && result.saved.markdown
      ? "اتحفظ في: " + result.saved.markdown
      : "";

    if ((result.warnings || []).length) {
      toast(result.warnings[0], 5000);
    }
    $("#analysis").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function fillPlainList(selector, items, labelKey, extraClass) {
    const list = $(selector);
    clear(list);
    if (!items || !items.length) {
      list.append(el("li", { class: "empty-line", text: "مفيش." }));
      return;
    }
    items.forEach((item) => {
      list.append(el("li", { class: extraClass || null }, [
        el("div", { class: "l-title", text: item.title + (labelKey && item[labelKey] ? " — " + item[labelKey] : "") }),
        item.detail ? el("div", { class: "l-detail", text: item.detail }) : null,
      ]));
    });
  }

  function downloadJson() {
    if (!state.result) return;
    const blob = new Blob([JSON.stringify(state.result, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = el("a", { href: url, download: "analysis-" + Date.now() + ".json" });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }


  // ------------------------------------------------------------ جلب الموديلات
  async function fetchModels(provider) {
    const hint = $("#model-hint-" + provider);
    const select = $("#model-select-" + provider);
    hint.hidden = false;
    hint.textContent = "بجيب الموديلات…";
    select.hidden = true;
    try {
      const data = await api("/api/models", { method: "POST", body: { provider } });
      if (data.error) throw new Error(data.error);
      if (!data.models || !data.models.length) throw new Error("المزود رجع قائمة فاضية.");
      hint.textContent = data.count + " موديل من مفتاح «" + (data.key_label || "") + "»";
      renderModelSelect(provider, data.models, data.suggested);
    } catch (err) {
      hint.textContent = "مش قادر أجيب الموديلات: " + err.message + " — تقدر تكتب اسم الموديل بإيدك عادي.";
    }
  }

  function renderModelSelect(provider, models, suggested) {
    const select = $("#model-select-" + provider);
    const input = $("#model-" + provider);
    clear(select);
    select.append(el("option", { value: "", text: "اختار موديل…" }));
    models.forEach((model) => {
      const suffix = (model.deprecated ? " (قديم)" : "") + (model.id === suggested ? " — مقترح" : "");
      select.append(el("option", { value: model.id, text: model.id + suffix }));
    });
    select.hidden = false;
    const current = (input.value || "").trim();
    const exists = models.some((model) => model.id === current);
    if (!exists && suggested) {
      input.value = suggested;
      state.settings.providers[provider].model = suggested;
      saveSettings();
    }
    select.value = input.value.trim();
    select.onchange = () => {
      if (!select.value) return;
      input.value = select.value;
      state.settings.providers[provider].model = select.value;
      saveSettings();
      toast("الموديل اتغير لـ" + select.value);
    };
  }


  // ------------------------------------------------- فولدر توثيق من الجهاز
  function renderLocalScan(box) {
    const scan = state.localScan;
    if (!scan) return;
    const folders = scan.folders || [];
    if (folders.length) {
      box.append(el("div", {
        class: "group-title",
        text: `فولدرات فيها توثيق · ${scan.total_docs} ملف · ${humanChars(scan.total_chars)}`,
      }));
      for (const folder of folders) {
        const item = {
          id: folder.path || ".",
          title: folder.name || folder.path,
          subtitle: `${folder.docs} مستند · ${humanChars(folder.chars)} حرف`,
          kind: "docs-folder",
          source: "local",
        };
        box.append(el("button", {
          class: "item" + (state.selected && state.selected.id === item.id ? " selected" : ""),
          type: "button",
          onclick: () => selectItem(item),
          ondblclick: () => { selectItem(item); analyze(); },
        }, [
          el("span", { class: "item-icon", text: "▸" }),
          el("span", { class: "item-text" }, [
            el("span", { class: "item-title", text: item.title }),
            el("span", { class: "item-sub", text: item.subtitle }),
          ]),
          el("span", { class: "folder-badge docs", text: folder.docs + " ملف" }),
        ]));
      }
    }

    const excluded = scan.excluded || [];
    if (excluded.length) {
      box.append(el("div", { class: "group-title", text: `مستثنى · ${excluded.length}` }));
      for (const folder of excluded) {
        box.append(el("div", { class: "item", title: "اتخطى بقائمة الاستثناء" }, [
          el("span", { class: "item-icon", text: "✕" }),
          el("span", { class: "item-text" }, [
            el("span", { class: "item-title", text: folder.path }),
            el("span", { class: "item-sub", text: folder.docs_inside ? `${folder.docs_inside} ملف توثيق جواه (اتخطى)` : "مفيش توثيق جواه" }),
          ]),
          el("span", { class: "folder-badge excluded", text: "مستثنى" }),
        ]));
      }
    }
  }

  async function pickFolder() {
    const status = $("#folder-status");
    status.hidden = false;
    status.textContent = "بفتح نافذة اختيار الفولدر…";
    try {
      const data = await api("/api/obsidian/pick", { method: "POST", body: {} });
      if (data.cancelled) {
        status.textContent = data.error || "اتلغى الاختيار.";
        return;
      }
      $("#folder-path").value = data.path;
      $("#folder-chosen").hidden = false;
      $("#folder-chosen").textContent = "المسار: " + data.path;
      $("#folder-load").disabled = false;
      status.hidden = true;
    } catch (err) {
      status.textContent = err.message;
    }
  }

  async function loadFolder() {
    const path = $("#folder-path").value.trim();
    const status = $("#folder-status");
    if (!path) return toast("اكتب مسار الفولدر الأول.");
    const excludes = $("#folder-excludes").value.split("\n").map((line) => line.trim()).filter(Boolean);
    status.hidden = false;
    status.textContent = "بقرا الفولدر…";
    try {
      const data = await api("/api/obsidian/scan", { method: "POST", body: { path, excludes } });
      state.localScan = data.scan;
      const scan = data.scan;
      if (!scan.exists) {
        status.textContent = "المسار مش موجود: " + scan.root;
        return;
      }
      status.textContent = `${scan.total_docs} مستند في ${scan.folders.length} فولدر · ${humanChars(scan.total_chars)} حرف` +
        (scan.excluded.length ? ` · ${scan.excluded.length} فولدر مستثنى` : "");
      state.selected = null;
      $("#selection-bar").hidden = true;
      renderItems();
    } catch (err) {
      status.textContent = err.message;
    }
  }

  async function saveRest() {
    try {
      await saveSettings({ obsidian_rest: { base_url: $("#rest-url").value.trim(), api_key: $("#rest-key").value.trim() } });
      await loadSettings();
      toast("اتحفظ");
    } catch (err) { toast(err.message); }
  }

  async function testRest() {
    const box = $("#rest-result");
    box.hidden = false;
    box.textContent = "بجرب الاتصال…";
    try {
      const data = await api("/api/obsidian/test", {
        method: "POST",
        body: { base_url: $("#rest-url").value.trim(), api_key: $("#rest-key").value.trim() },
      });
      if (!data.connected) {
        box.textContent = "مش متصل: " + data.error;
        box.className = "tiny error";
        return;
      }
      box.className = "tiny";
      box.textContent = `متصل بخزنة «${data.vault_name}» — ${data.files} ملف.`;
    } catch (err) {
      box.textContent = err.message;
      box.className = "tiny error";
    }
  }

  // ---------------------------------------------------------------- إعدادات
  function fillSettingsForm() {
    const s = state.settings || {};
    $("#vault-path").value = (s.obsidian || {}).vault_path || "";
    $("#reports-dir").value = (s.obsidian || {}).reports_dir || "_reports";
    $("#rest-url").value = (s.obsidian_rest || {}).base_url || "http://127.0.0.1:27123";
    $("#rest-key").value = "";
    $("#rest-state").textContent = (s.obsidian_rest || {}).api_key_set
      ? "متسجل: " + (s.obsidian_rest.api_key_hint || "") + " — سيب الخانة فاضية لو مش عايز تغيّره"
      : "مفيش مفتاح متسجل";
    $("#notion-token").value = "";
    $("#notion-token-state").textContent = (s.notion || {}).token_set
      ? "متسجل: " + (s.notion.token_hint || "") + " — سيب الخانة فاضية لو مش عايز تغيّره"
      : "مفيش توكن متسجل";
    $("#notion-pages").value = ((s.notion || {}).pages || []).join("\n");
    $("#notion-dbs").value = ((s.notion || {}).databases || []).join("\n");
    $("#model-gemini").value = ((s.providers || {}).gemini || {}).model || "";
    $("#model-grok").value = ((s.providers || {}).grok || {}).model || "";
    $("#active-provider").value = s.active_provider || "gemini";
    $("#pin-state").textContent = s.pin_is_default
      ? "انت لسه على الـPIN الافتراضي (441988). غيّره دلوقتي."
      : "آخر تغيير للـPIN: " + (s.pin_updated_at || "—");
    $("#about-version").textContent = "الإصدار " + (window.VNA_VERSION || "") ;
    renderKeys("gemini");
    renderKeys("grok");
  }

  function renderKeys(provider) {
    const box = $("#keys-" + provider);
    clear(box);
    const providerCfg = ((state.settings.providers || {})[provider]) || {};
    const keys = providerCfg.keys || [];
    if (!keys.length) {
      box.append(el("p", { class: "muted small", text: "مفيش مفاتيح. ضيف واحد تحت." }));
      return;
    }
    keys.forEach((key) => {
      const test = key.last_test || {};
      const badges = [];
      if (key.primary) badges.push(el("span", { class: "badge primary", text: "الأساسي" }));
      if (test.ok === true) badges.push(el("span", { class: "badge ok", text: "شغال" }));
      if (test.ok === false) badges.push(el("span", { class: "badge bad", text: "فيه مشكلة" }));

      box.append(el("div", { class: "key-row" }, [
        el("div", { class: "key-main" }, [
          el("span", { text: key.label }),
          el("span", { class: "key-hint", text: key.hint }),
          ...badges,
        ]),
        el("div", { class: "key-actions" }, [
          el("button", {
            class: "btn ghost", type: "button", text: "اختبار",
            onclick: () => testKey(provider, key.id),
          }),
          key.primary ? null : el("button", {
            class: "btn ghost", type: "button", text: "خليه الأساسي",
            onclick: () => setPrimary(provider, key.id),
          }),
          el("button", {
            class: "btn danger", type: "button", text: "حذف",
            onclick: () => deleteKey(provider, key.id),
          }),
        ]),
      ]));
      if (test.message) {
        box.append(el("p", { class: "muted tiny", text: "آخر اختبار: " + test.message + (test.at ? " — " + test.at : "") }));
      }
    });
  }

  async function saveSettings(payload) {
    const data = await api("/api/settings", { method: "POST", body: payload });
    state.settings = data.settings;
    return data.settings;
  }

  async function addKey(provider) {
    const input = document.querySelector(`.key-input[data-provider="${provider}"]`);
    const label = document.querySelector(`.key-label[data-provider="${provider}"]`);
    const value = input.value.trim();
    if (!value) return toast("الصق المفتاح الأول");
    try {
      await saveSettings({ provider, keys: undefined });
      const data = await api("/api/keys", { method: "POST", body: { provider, key: value, label: label.value.trim() } });
      state.settings = data.settings;
      input.value = "";
      label.value = "";
      renderKeys(provider);
      toast("المفتاح اتضاف — جرّب اختباره");
    } catch (err) {
      toast(err.message, 5000);
    }
  }

  async function testKey(provider, id) {
    toast("بختبر المفتاح…", 1500);
    try {
      const data = await api("/api/keys/test", { method: "POST", body: { provider, id } });
      const result = data.result || {};
      toast(result.ok ? result.message : "المفتاح مش شغال: " + result.message, 5000);
      await loadSettings();
    } catch (err) {
      toast(err.message, 5000);
    }
  }

  async function setPrimary(provider, id) {
    try {
      const data = await api("/api/keys/primary", { method: "POST", body: { provider, id } });
      state.settings = data.settings;
      renderKeys(provider);
      toast("المفتاح ده بقى الأساسي");
    } catch (err) { toast(err.message); }
  }

  async function deleteKey(provider, id) {
    if (!confirm("تحذف المفتاح ده؟")) return;
    try {
      const data = await api(`/api/keys?provider=${encodeURIComponent(provider)}&id=${encodeURIComponent(id)}`, { method: "DELETE" });
      state.settings = data.settings;
      renderKeys(provider);
      toast("المفتاح اتحذف");
    } catch (err) { toast(err.message); }
  }

  async function savePin() {
    const current = $("#pin-current").value.trim();
    const next = $("#pin-new").value.trim();
    const confirmPin = $("#pin-confirm").value.trim();
    const msg = $("#pin-msg");
    msg.hidden = true;
    if (next !== confirmPin) {
      msg.textContent = "التأكيد مش مطابق.";
      msg.hidden = false;
      return;
    }
    try {
      await api("/api/pin", { method: "POST", body: { current, new: next } });
      toast("الـPIN اتغير. ادخل بيه تاني.");
      closeSettings();
      showPin();
    } catch (err) {
      msg.textContent = err.message;
      msg.hidden = false;
    }
  }

  function openSettings(tab = "security") {
    $("#settings-modal").hidden = false;
    switchTab(tab);
    fillSettingsForm();
  }
  function closeSettings() { $("#settings-modal").hidden = true; }

  function switchTab(tab) {
    $$("#settings-tabs button").forEach((button) => button.classList.toggle("active", button.dataset.tab === tab));
    $$(".pane").forEach((pane) => pane.classList.toggle("active", pane.dataset.pane === tab));
  }

  // ------------------------------------------------------------------ ربط
  function bind() {
    $("#pin-form").addEventListener("submit", submitPin);
    $("#theme-btn").addEventListener("click", toggleTheme);
    $("#settings-btn").addEventListener("click", () => openSettings("security"));
    $("#settings-close").addEventListener("click", closeSettings);
    $("#settings-modal").addEventListener("click", (event) => {
      if (event.target === $("#settings-modal")) closeSettings();
    });
    $("#logout-btn").addEventListener("click", async () => {
      try { await api("/api/logout", { method: "POST", body: {} }); } catch (_) {}
      showPin();
    });

    $$("#source-tabs button").forEach((button) => {
      button.addEventListener("click", () => {
        state.source = button.dataset.source;
        state.selected = null;
        state.rows = [];
        $("#selection-bar").hidden = true;
        $$("#source-tabs button").forEach((b) => b.classList.toggle("active", b === button));
        renderItems();
      });
    });

    $("#search").addEventListener("input", renderItems);
    $("#analyze-btn").addEventListener("click", analyze);
    $("#reanalyze").addEventListener("click", analyze);
    $("#download-json").addEventListener("click", downloadJson);

    $$("#settings-tabs button").forEach((button) => {
      button.addEventListener("click", () => switchTab(button.dataset.tab));
    });

    $("#folder-pick").addEventListener("click", pickFolder);
    $("#folder-load").addEventListener("click", loadFolder);
    $("#folder-path").addEventListener("input", () => {
      $("#folder-load").disabled = !$("#folder-path").value.trim();
    });
    $("#folder-path").addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault(); loadFolder(); }
    });
    $("#rest-save").addEventListener("click", saveRest);
    $("#rest-test").addEventListener("click", testRest);

    $("#vault-save").addEventListener("click", async () => {
      try {
        await saveSettings({ obsidian: { vault_path: $("#vault-path").value.trim(), reports_dir: $("#reports-dir").value.trim() } });
        await loadSettings();
        await loadSources();
        toast("اتحفظ");
      } catch (err) { toast(err.message, 5000); }
    });

    $("#notion-save").addEventListener("click", async () => {
      const token = $("#notion-token").value.trim();
      const pages = $("#notion-pages").value.split("\n").map((v) => v.trim()).filter(Boolean);
      const databases = $("#notion-dbs").value.split("\n").map((v) => v.trim()).filter(Boolean);
      try {
        const payload = { notion: { pages, databases } };
        if (token) payload.notion.token = token;
        await saveSettings(payload);
        await loadSettings();
        await loadSources();
        toast("اتحفظ");
      } catch (err) { toast(err.message, 5000); }
    });

    $("#notion-clear").addEventListener("click", async () => {
      try {
        await saveSettings({ notion: { clear_token: true } });
        await loadSettings();
        toast("التوكن اتمسح");
      } catch (err) { toast(err.message); }
    });

    $$(".model-input").forEach((input) => {
      input.addEventListener("change", async () => {
        const provider = input.id.replace("model-", "");
        try {
          await saveSettings({ providers: { [provider]: { model: input.value.trim() } } });
          toast("الموديل اتحفظ");
        } catch (err) { toast(err.message); }
      });
    });

    $("#active-provider").addEventListener("change", async (event) => {
      try {
        await saveSettings({ active_provider: event.target.value });
        toast("المزود الأساسي اتغير");
      } catch (err) { toast(err.message); }
    });

    $$("[data-fetch-models]").forEach((button) => {
      button.addEventListener("click", () => fetchModels(button.dataset.fetchModels));
    });

    $$("[data-add-key]").forEach((button) => {
      button.addEventListener("click", () => addKey(button.dataset.addKey));
    });

    $("#pin-save").addEventListener("click", savePin);

    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
      if ((state.settings || {}).theme === "auto") applyTheme("auto");
    });
  }

  // ---------------------------------------------------------------- بداية
  async function init() {
    bind();
    try {
      const status = await api("/api/status");
      window.VNA_VERSION = status.version;
      if (status.authenticated) await showApp();
      else {
        $("#pin-hint").hidden = !status.pin_is_default;
        showPin();
      }
    } catch (err) {
      showPin();
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();

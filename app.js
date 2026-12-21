/* محلل المشاريع — نسخة الويب (بتشتغل بالكامل في المتصفح) */
(() => {
  "use strict";

  // =================================================================== ثوابت
  const STORAGE_KEY = "vna.web.settings.v1";
  const SESSION_KEY = "vna.web.session.v1";
  const SESSION_TTL = 12 * 3600 * 1000;
  const DEFAULT_PIN = "441988";
  const GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta";
  const GROK_BASE = "https://api.x.ai/v1";
  const MAX_CHARS_PER_CHUNK = 60000;
  const MAX_FILE_BYTES = 2_000_000;
  const MAX_DOCS = 800;
  const EXCLUDED_DIRS = new Set([".obsidian", ".trash", ".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".idea", ".vscode"]);
  const TEXT_EXT = /\.(md|markdown|txt|csv|json|ya?ml)$/i;
  const COOLDOWN_MS = 10 * 60 * 1000;

  const state = {
    settings: null,
    docs: { obsidian: [], notion: [] },
    source: "obsidian",
    selected: null,
    excluded: [],
    skippedFiles: [],
    result: null,
    cooldown: new Map(),
  };

  // =================================================================== أدوات
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function el(tag, props = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value === null || value === undefined) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    }
    for (const child of [].concat(children)) {
      if (child === null || child === undefined) continue;
      node.append(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

  let toastTimer = null;
  function toast(message, ms = 3400) {
    const box = $("#toast");
    box.textContent = message;
    box.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { box.hidden = true; }, ms);
  }

  function bytesToB64(bytes) {
    let binary = "";
    bytes.forEach((b) => { binary += String.fromCharCode(b); });
    return btoa(binary);
  }
  function b64ToBytes(value) {
    const binary = atob(value);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    return bytes;
  }
  function randomId(prefix) {
    const bytes = crypto.getRandomValues(new Uint8Array(6));
    return prefix + Array.from(bytes).map((b) => b.toString(16).padStart(2, "0")).join("");
  }
  function humanChars(count) {
    if (count >= 1e6) return (count / 1e6).toFixed(1) + "M";
    if (count >= 1000) return (count / 1000).toFixed(1) + "K";
    return String(count);
  }

  // =================================================================== الـPIN
  async function derive(pin, saltB64, iterations) {
    const material = await crypto.subtle.importKey("raw", new TextEncoder().encode(pin), "PBKDF2", false, ["deriveBits"]);
    const bits = await crypto.subtle.deriveBits(
      { name: "PBKDF2", salt: b64ToBytes(saltB64), iterations, hash: "SHA-256" },
      material, 256
    );
    return bytesToB64(new Uint8Array(bits));
  }

  async function makePinRecord(pin, isDefault) {
    const salt = bytesToB64(crypto.getRandomValues(new Uint8Array(16)));
    const iterations = 150000;
    const hash = await derive(pin, salt, iterations);
    return { salt, hash, iterations, isDefault: !!isDefault, updatedAt: new Date().toISOString() };
  }

  async function verifyPin(pin, record) {
    if (!record || !record.hash) return false;
    const hash = await derive(pin, record.salt, record.iterations || 150000);
    if (hash.length !== record.hash.length) return false;
    let diff = 0;
    for (let i = 0; i < hash.length; i++) diff |= hash.charCodeAt(i) ^ record.hash.charCodeAt(i);
    return diff === 0;
  }

  function hasSession() {
    try {
      const raw = sessionStorage.getItem(SESSION_KEY);
      if (!raw) return false;
      const data = JSON.parse(raw);
      return data && Date.now() - data.at < SESSION_TTL;
    } catch (_) { return false; }
  }
  function startSession() { sessionStorage.setItem(SESSION_KEY, JSON.stringify({ at: Date.now() })); }
  function endSession() { sessionStorage.removeItem(SESSION_KEY); }

  // ================================================================ التخزين
  function defaultSettings() {
    return {
      version: 1,
      theme: "auto",
      providers: {
        gemini: { model: "gemini-2.5-flash", keys: [] },
        grok: { model: "grok-4.7", keys: [] },
      },
      activeProvider: "gemini",
    };
  }

  function loadSettings() {
    let data = null;
    try { data = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null"); } catch (_) { data = null; }
    if (!data || typeof data !== "object") data = defaultSettings();
    const base = defaultSettings();
    data.providers = data.providers || base.providers;
    for (const name of ["gemini", "grok"]) {
      data.providers[name] = Object.assign({}, base.providers[name], data.providers[name] || {});
      data.providers[name].keys = Array.isArray(data.providers[name].keys) ? data.providers[name].keys : [];
    }
    data.activeProvider = data.activeProvider || "gemini";
    data.theme = data.theme || "auto";
    data.obsidian = data.obsidian || {};
    data.obsidian.excludes = Array.isArray(data.obsidian.excludes) ? data.obsidian.excludes : [];
    return data;
  }

  function saveSettings() {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state.settings));
  }

  // ================================================================== الثيم
  function applyTheme(theme) {
    const dark = theme === "dark" || (theme === "auto" && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  }

  const DOC_EXT = /\.(md|markdown|pdf)$/i;
  const PDF_MAX_BYTES = 8_000_000;

  function makeDoc(path, text, source) {
    return { path, title: path.split("/").pop().replace(/\.[^.]+$/, ""), text, chars: text.length, source };
  }

  // ---------------------------------------------------------- استخراج نص PDF
  async function inflate(bytes, format) {
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream(format));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }

  function unescapePdfString(raw) {
    const body = raw.slice(1, -1);
    const out = [];
    for (let i = 0; i < body.length; i++) {
      let code = body.charCodeAt(i);
      if (code === 0x5C && i + 1 < body.length) {
        const nxt = body[i + 1];
        const map = { n: 10, r: 13, t: 9, b: 8, f: 12, "(": 40, ")": 41, "\\": 92 };
        if (map[nxt] !== undefined) { out.push(String.fromCharCode(map[nxt])); i += 1; continue; }
        if (/[0-7]/.test(nxt)) {
          let oct = "";
          let j = i + 1;
          while (j < body.length && oct.length < 3 && /[0-7]/.test(body[j])) { oct += body[j]; j++; }
          out.push(String.fromCharCode(parseInt(oct || "0", 8) & 0xff));
          i = j - 1;
          continue;
        }
        i += 1;
        continue;
      }
      out.push(String.fromCharCode(code));
    }
    return out.join("");
  }

  async function extractPdfText(bytes) {
    const latin = new TextDecoder("latin1");
    const text = latin.decode(bytes);
    const pieces = [];
    const marker = /stream\r?\n/g;
    let found;
    while ((found = marker.exec(text)) !== null) {
      const dataStart = found.index + found[0].length;
      const endAt = text.indexOf("endstream", dataStart);
      if (endAt < 0) break;
      let dataEnd = endAt;
      if (text[dataEnd - 1] === "\n") dataEnd -= 1;
      if (text[dataEnd - 1] === "\r") dataEnd -= 1;
      const raw = bytes.subarray(dataStart, dataEnd);
      let content = null;
      for (const format of ["deflate", "deflate-raw"]) {
        try {
          content = latin.decode(await inflate(raw, format));
          break;
        } catch (_) { /* مش مضغوط بالطريقة دي */ }
      }
      if (content === null) content = latin.decode(raw);
      marker.lastIndex = endAt;
      if (!/Tj|TJ/.test(content)) continue;
      const opRe = /\((?:\\.|[^\\()])*\)\s*Tj|\[(?:[^\[\]]|\\.)*\]\s*TJ/g;
      let op;
      while ((op = opRe.exec(content)) !== null) {
        const strRe = /\((?:\\.|[^\\()])*\)/g;
        let str;
        while ((str = strRe.exec(op[0])) !== null) {
          const value = unescapePdfString(str[0]).trim();
          if (value) pieces.push(value);
        }
      }
      pieces.push("\n");
    }
    return pieces.join(" ").replace(/[ \t]{2,}/g, " ").replace(/\n{3,}/g, "\n\n").trim();
  }

  // --------------------------------------------------------------- zip
  async function readZip(file) {
    const buffer = new Uint8Array(await file.arrayBuffer());
    const view = new DataView(buffer.buffer);
    let eocd = -1;
    const floor = Math.max(0, buffer.length - 66000);
    for (let i = buffer.length - 22; i >= floor; i--) {
      if (view.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) throw new Error("ملف الـzip مش سليم.");
    const count = view.getUint16(eocd + 10, true);
    let offset = view.getUint32(eocd + 16, true);
    const entries = [];
    for (let i = 0; i < count; i++) {
      if (view.getUint32(offset, true) !== 0x02014b50) break;
      const method = view.getUint16(offset + 10, true);
      const compSize = view.getUint32(offset + 20, true);
      const nameLen = view.getUint16(offset + 28, true);
      const extraLen = view.getUint16(offset + 30, true);
      const commentLen = view.getUint16(offset + 32, true);
      const localOffset = view.getUint32(offset + 42, true);
      const name = new TextDecoder("utf-8").decode(buffer.subarray(offset + 46, offset + 46 + nameLen));
      entries.push({ name, method, compSize, localOffset });
      offset += 46 + nameLen + extraLen + commentLen;
    }
    const files = [];
    for (const entry of entries) {
      if (entry.name.endsWith("/")) continue;
      if (!DOC_EXT.test(entry.name)) continue;
      const nameLen = view.getUint16(entry.localOffset + 26, true);
      const extraLen = view.getUint16(entry.localOffset + 28, true);
      const startAt = entry.localOffset + 30 + nameLen + extraLen;
      const raw = buffer.subarray(startAt, startAt + entry.compSize);
      let bytes;
      if (entry.method === 0) {
        bytes = raw;
      } else if (entry.method === 8) {
        if (typeof DecompressionStream !== "function") throw new Error("المتصفح مش بيدعم فك ضغط zip.");
        bytes = await inflate(raw, "deflate-raw");
      } else {
        continue;
      }
      if (bytes.length > PDF_MAX_BYTES) continue;
      files.push({ path: entry.name, bytes });
    }
    return files;
  }

  // ------------------------------------------------------- الاستثناءات
  function excludeList() {
    const custom = ((state.settings.obsidian || {}).excludes || []).map((v) => String(v).trim().toLowerCase()).filter(Boolean);
    return new Set([...EXCLUDED_DIRS, ...custom]);
  }

  function isExcluded(path) {
    const parts = path.toLowerCase().split("/");
    const list = excludeList();
    return parts.some((part) => list.has(part));
  }

  // -------------------------------------------------- تحويل المدخلات لمستندات
  async function ingestEntries(entries, source) {
    const docs = [];
    const skipped = [];
    for (const entry of entries) {
      if (docs.length >= MAX_DOCS) break;
      if (!DOC_EXT.test(entry.path)) continue;
      if (isExcluded(entry.path)) continue;
      try {
        let text = "";
        if (/\.pdf$/i.test(entry.path)) {
          text = await extractPdfText(entry.bytes);
          if (!text.trim()) { skipped.push({ path: entry.path, reason: "PDF من غير نص (صور)" }); continue; }
        } else {
          text = new TextDecoder("utf-8").decode(entry.bytes);
        }
        docs.push(makeDoc(entry.path, text, source));
      } catch (err) {
        skipped.push({ path: entry.path, reason: "مش قادر أقرا الملف" });
      }
    }
    return { docs, skipped };
  }

  function folderStats(docs) {
    const map = new Map();
    for (const doc of docs) {
      const folder = doc.path.includes("/") ? doc.path.slice(0, doc.path.lastIndexOf("/")) : ".";
      if (!map.has(folder)) map.set(folder, { path: folder, docs: 0, chars: 0 });
      const item = map.get(folder);
      item.docs += 1;
      item.chars += doc.chars;
    }
    return [...map.values()].sort((a, b) => b.docs - a.docs || a.path.localeCompare(b.path));
  }

  function collectExcluded(entries) {
    const list = excludeList();
    const map = new Map();
    for (const entry of entries) {
      const parts = entry.path.split("/");
      for (let i = 0; i < parts.length - 1; i++) {
        if (!list.has(parts[i].toLowerCase())) continue;
        const dir = parts.slice(0, i + 1).join("/");
        if (!map.has(dir)) map.set(dir, 0);
        if (DOC_EXT.test(entry.path)) map.set(dir, map.get(dir) + 1);
        break;
      }
    }
    return [...map.entries()].map(([path, docs_inside]) => ({ path, docs_inside }));
  }

  async function addEntries(entries, source, label, excluded) {
    const { docs, skipped } = await ingestEntries(entries, source);
    if (!docs.length) {
      toast("مفيش توثيق (md أو pdf) في اللي اخترته.", 4500);
      return;
    }
    state.docs[source] = docs;
    state.skippedFiles = skipped;
    state.excluded = excluded || collectExcluded(entries);
    state.scanLabel = label || "";
    $("#vault-caption").textContent = `${label || "مستندات"} — ${docs.length} مستند في ${folderStats(docs).length} فولدر`;
    refreshSource();
    toast(`اتحمّل ${docs.length} مستند` + (skipped.length ? ` · ${skipped.length} PDF اتخطى` : ""));
  }

  async function addFiles(fileList, source) {
    const entries = [];
    for (const file of Array.from(fileList || [])) {
      try {
        if (/\.zip$/i.test(file.name)) {
          entries.push(...await readZip(file));
        } else if (DOC_EXT.test(file.name) && file.size <= PDF_MAX_BYTES) {
          entries.push({ path: file.webkitRelativePath || file.name, bytes: new Uint8Array(await file.arrayBuffer()) });
        }
      } catch (err) { /* ملف مش مقروء */ }
    }
    await addEntries(entries, source, entries.length ? "ملفات مختارة" : "");
  }

  // ------------------------------------------------------------ اختيار فولدر
  async function pickFolder() {
    if (typeof window.showDirectoryPicker !== "function") {
      toast("المتصفح مش بيدعم اختيار مجلد. استخدم السحب والإفلات أو zip.", 5000);
      return;
    }
    let handle;
    try {
      handle = await window.showDirectoryPicker({ mode: "read" });
    } catch (err) {
      return;
    }
    const entries = [];
    const excluded = [];
    await walkDirectory(handle, "", entries, excluded, 0);
    state.excluded = excluded;
    await addEntries(entries, "obsidian", handle.name, excluded);
  }

  async function walkDirectory(handle, prefix, entries, excluded, depth) {
    if (entries.length >= MAX_DOCS || depth > 4) return;
    for await (const [name, child] of handle.entries()) {
      const path = prefix ? prefix + "/" + name : name;
      if (child.kind === "directory") {
        if (isExcluded(path)) {
          excluded.push({ path, docs_inside: await countDocs(child, 0) });
          continue;
        }
        await walkDirectory(child, path, entries, excluded, depth + 1);
      } else if (DOC_EXT.test(name)) {
        try {
          const file = await child.getFile();
          if (file.size > PDF_MAX_BYTES) continue;
          entries.push({ path, bytes: new Uint8Array(await file.arrayBuffer()) });
        } catch (_) { /* ملف مش مقروء */ }
      }
    }
  }

  async function countDocs(handle, depth) {
    if (depth > 3) return 0;
    let count = 0;
    for await (const [name, child] of handle.entries()) {
      if (child.kind === "directory") {
        count += await countDocs(child, depth + 1);
      } else if (DOC_EXT.test(name)) {
        count += 1;
      }
      if (count >= 200) break;
    }
    return count;
  }

  // ============================================================ قائمة العناصر
  function refreshSource() {
    const docs = state.docs[state.source];
    const stats = $("#stats-" + state.source);
    if (stats) {
      clear(stats);
      const chars = docs.reduce((sum, doc) => sum + doc.chars, 0);
      stats.append(el("span", { text: `${docs.length} مستند` }));
      stats.append(el("span", { text: `${humanChars(chars)} حرف` }));
      if (docs.length) stats.append(el("span", { text: `${folderStats(docs).length} فولدر` }));
    }
    renderItems();
  }

  function renderItems() {
    const box = $("#items");
    const notice = $("#source-message");
    clear(box);

    const docs = state.docs[state.source];
    const query = $("#search").value.trim().toLowerCase();

    if (!docs.length) {
      notice.hidden = false;
      notice.className = "notice";
      notice.textContent = state.source === "obsidian"
        ? "اختار مجلد الخزنة أو اسحب ملفات/zip عشان تبدأ."
        : "استورد ملفات Notion أو الصق محتوى عشان تبدأ.";
      return;
    }
    notice.hidden = true;

    const folders = folderStats(docs);
    let shown = 0;

    box.append(el("div", { class: "group-title", text: `فولدرات فيها توثيق · ${folders.length}` }));
    for (const folder of folders) {
      const matching = docs.filter((doc) => {
        const dir = doc.path.includes("/") ? doc.path.slice(0, doc.path.lastIndexOf("/")) : ".";
        if (dir !== folder.path) return false;
        return !query || doc.path.toLowerCase().includes(query) || doc.title.toLowerCase().includes(query);
      });
      if (!matching.length) continue;

      const subtitle = `${folder.docs} مستند · ${humanChars(folder.chars)} حرف`;
      const item = { kind: "folder", id: "folder:" + folder.path, title: folder.path === "." ? "ملفات في الجذر" : folder.path, subtitle };
      box.append(el("button", {
        class: "item" + (state.selected && state.selected.id === item.id ? " selected" : ""),
        type: "button",
        onclick: () => selectItem(item),
        ondblclick: () => { selectItem(item); analyze(); },
      }, [
        el("span", { class: "item-icon", text: "▸" }),
        el("span", { class: "item-text" }, [
          el("span", { class: "item-title", text: item.title }),
          el("span", { class: "item-sub", text: subtitle }),
        ]),
        el("span", { class: "folder-badge docs", text: folder.docs + " ملف" }),
      ]));
      shown += 1;

      for (const doc of matching) {
        const fileItem = { kind: "file", id: "doc:" + doc.path, title: doc.title, subtitle: doc.path };
        box.append(el("button", {
          class: "item" + (state.selected && state.selected.id === fileItem.id ? " selected" : ""),
          type: "button",
          onclick: () => selectItem(fileItem),
          ondblclick: () => { selectItem(fileItem); analyze(); },
        }, [
          el("span", { class: "item-icon", text: doc.path.toLowerCase().endsWith(".pdf") ? "▤" : "≡" }),
          el("span", { class: "item-text" }, [
            el("span", { class: "item-title", text: doc.title }),
            el("span", { class: "item-sub", text: doc.path }),
          ]),
        ]));
        shown += 1;
      }
    }

    const excluded = state.excluded || [];
    if (excluded.length) {
      box.append(el("div", { class: "group-title", text: `مستثنى · ${excluded.length}` }));
      for (const folder of excluded) {
        box.append(el("div", { class: "item" }, [
          el("span", { class: "item-icon", text: "✕" }),
          el("span", { class: "item-text" }, [
            el("span", { class: "item-title", text: folder.path }),
            el("span", { class: "item-sub", text: folder.docs_inside ? `${folder.docs_inside} ملف توثيق جواه (اتخطى)` : "مفيش توثيق جواه" }),
          ]),
          el("span", { class: "folder-badge excluded", text: "مستثنى" }),
        ]));
      }
    }

    if (!shown) box.append(el("p", { class: "muted small", text: "مفيش نتائج." }));
  }

  function selectItem(item) {
    state.selected = item;
    renderItems();
    $("#selection-bar").hidden = false;
    $("#sel-title").textContent = item.title;
    $("#sel-sub").textContent = (item.kind === "folder" ? "مجلد" : "ملف") + " · " + (item.subtitle || "");
  }

  function selectedDocs() {
    if (!state.selected) return [];
    const docs = state.docs[state.source];
    if (state.selected.kind === "folder") {
      const folder = state.selected.id.replace(/^folder:/, "");
      return docs.filter((doc) => {
        const dir = doc.path.includes("/") ? doc.path.slice(0, doc.path.lastIndexOf("/")) : ".";
        return dir === folder;
      });
    }
    const path = state.selected.id.replace(/^doc:/, "");
    return docs.filter((doc) => doc.path === path);
  }

  // ================================================================= المزودات
  function providerError(status, message) {
    const err = new Error(message || ("خطأ " + status));
    if (status === 401 || status === 403) err.kind = "auth";
    else if (status === 429) err.kind = "quota";
    else if (status === 404) err.kind = "model";
    else if (status >= 500) err.kind = "server";
    else err.kind = "error";
    err.status = status;
    return err;
  }

  function parseJsonLoose(text) {
    let value = (text || "").trim();
    if (!value) throw Object.assign(new Error("رد الموديل فاضي."), { kind: "bad_response" });
    const fenced = value.match(/```(?:json)?\s*([\s\S]*?)```/);
    if (fenced) value = fenced[1].trim();
    try {
      return JSON.parse(value);
    } catch (_) {
      const start = value.indexOf("{");
      const end = value.lastIndexOf("}");
      if (start >= 0 && end > start) {
        try { return JSON.parse(value.slice(start, end + 1)); } catch (_) { /* فشل */ }
      }
      throw Object.assign(new Error("رد الموديل مش JSON صالح."), { kind: "bad_response" });
    }
  }

  async function readError(res) {
    let message = "";
    try {
      const data = await res.json();
      message = (data.error && (data.error.message || data.error)) || data.message || "";
      if (typeof message === "object") message = JSON.stringify(message);
    } catch (_) {
      message = await res.text().catch(() => "");
    }
    return String(message || "").slice(0, 300);
  }

  async function geminiGenerate(key, model, prompt, schema) {
    const url = `${GEMINI_BASE}/models/${encodeURIComponent(model)}:generateContent`;
    const body = {
      contents: [{ role: "user", parts: [{ text: prompt }] }],
      generationConfig: {
        temperature: 0.2,
        maxOutputTokens: 8192,
        responseMimeType: "application/json",
        responseSchema: schema,
      },
    };
    let res;
    try {
      res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "x-goog-api-key": key },
        body: JSON.stringify(body),
      });
    } catch (err) {
      throw Object.assign(new Error("مش قادر أوصل لـGemini (شبكة أو CORS)."), { kind: "network" });
    }
    if (!res.ok) {
      const message = await readError(res);
      if (res.status === 400 && /response_schema|responseSchema|schema/i.test(message)) {
        delete body.generationConfig.responseSchema;
        res = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json", "x-goog-api-key": key },
          body: JSON.stringify(body),
        });
        if (!res.ok) throw providerError(res.status, await readError(res));
      } else {
        throw providerError(res.status, message);
      }
    }
    const data = await res.json();
    const parts = (data.candidates && data.candidates[0] && data.candidates[0].content && data.candidates[0].content.parts) || [];
    const text = parts.map((part) => part.text || "").join("");
    return parseJsonLoose(text);
  }

  async function grokGenerate(key, model, prompt, schema) {
    const headers = { "Content-Type": "application/json", Authorization: "Bearer " + key };
    let res;
    try {
      res = await fetch(`${GROK_BASE}/responses`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          model,
          input: prompt,
          text: { format: { type: "json_schema", name: "analysis", schema } },
        }),
      });
    } catch (err) {
      throw Object.assign(new Error("مش قادر أوصل لـGrok (شبكة أو CORS)."), { kind: "network" });
    }

    if (res.ok) {
      const data = await res.json();
      const texts = [];
      for (const item of data.output || []) {
        if (item.type === "message") {
          for (const part of item.content || []) {
            if (part.text) texts.push(part.text);
          }
        }
      }
      if (!texts.length && typeof data.output_text === "string") texts.push(data.output_text);
      return parseJsonLoose(texts.join(""));
    }

    const message = await readError(res);
    if (/api key/i.test(message)) throw providerError(401, message);
    if (res.status === 404 || res.status === 400) {
      const alt = await fetch(`${GROK_BASE}/chat/completions`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          model,
          messages: [{ role: "user", content: prompt }],
          response_format: { type: "json_object" },
          temperature: 0.2,
        }),
      });
      if (!alt.ok) throw providerError(alt.status, await readError(alt));
      const data = await alt.json();
      const text = data.choices && data.choices[0] && data.choices[0].message ? data.choices[0].message.content : "";
      return parseJsonLoose(text);
    }
    throw providerError(res.status, message);
  }

  function keysOf(provider) {
    const cfg = state.settings.providers[provider] || { keys: [] };
    const keys = (cfg.keys || []).filter((key) => key.key);
    const now = Date.now();
    const warm = keys.filter((key) => (state.cooldown.get(provider + ":" + key.id) || 0) < now);
    return warm.length ? warm : keys;
  }

  function providerOrder(preferred) {
    const active = preferred || state.settings.activeProvider || "gemini";
    return active === "grok" ? ["grok", "gemini"] : ["gemini", "grok"];
  }

  async function generate(prompt, schema, preferred) {
    const attempts = [];
    let lastError = null;
    for (const provider of providerOrder(preferred)) {
      const cfg = state.settings.providers[provider] || {};
      const model = cfg.model || (provider === "gemini" ? "gemini-2.5-flash" : "grok-4.7");
      const keys = keysOf(provider);
      if (!keys.length) { attempts.push({ provider, key: "—", result: "مفيش مفاتيح" }); continue; }

      for (const key of keys) {
        try {
          const data = provider === "gemini"
            ? await geminiGenerate(key.key, model, prompt, schema)
            : await grokGenerate(key.key, model, prompt, schema);
          state.cooldown.delete(provider + ":" + key.id);
          return { data, provider, model, keyLabel: key.label || key.id, attempts };
        } catch (err) {
          lastError = err;
          attempts.push({ provider, key: key.label || key.id, result: err.message });
          state.cooldown.set(provider + ":" + key.id, Date.now() + COOLDOWN_MS);
          if (err.kind === "bad_response") continue;
          if (err.kind === "error") continue;
          continue;
        }
      }
    }
    const error = new Error(lastError ? "كل المفاتيح فشلت. آخر خطأ: " + lastError.message : "مفيش أي مفتاح متسجل. ضيف مفتاح من الإعدادات.");
    error.attempts = attempts;
    throw error;
  }

  async function testKey(provider, id) {
    const cfg = state.settings.providers[provider] || {};
    const key = (cfg.keys || []).find((item) => item.id === id);
    if (!key) return toast("المفتاح مش موجود.");
    const started = Date.now();
    try {
      const url = provider === "gemini" ? `${GEMINI_BASE}/models?pageSize=100` : `${GROK_BASE}/models`;
      const headers = provider === "gemini" ? { "x-goog-api-key": key.key } : { Authorization: "Bearer " + key.key };
      const res = await fetch(url, { headers });
      if (!res.ok) throw providerError(res.status, await readError(res));
      const data = await res.json();
      const models = provider === "gemini"
        ? (data.models || []).filter((m) => (m.supportedGenerationMethods || []).includes("generateContent")).map((m) => m.name.replace("models/", ""))
        : (data.data || []).map((m) => m.id);
      const modelOk = models.includes(cfg.model);
      key.lastTest = {
        ok: true,
        message: `شغال — ${models.length} موديل${modelOk ? "" : " (الموديل المختار مش في القائمة)"}`,
        at: new Date().toLocaleString("ar-EG"),
        latency: Date.now() - started,
      };
      saveSettings();
      renderKeys(provider);
      toast(key.lastTest.message, 4000);
    } catch (err) {
      key.lastTest = { ok: false, message: err.message, at: new Date().toLocaleString("ar-EG") };
      saveSettings();
      renderKeys(provider);
      toast("المفتاح مش شغال: " + err.message, 5000);
    }
  }

  // ================================================================ البرومبت
  function schema() {
    const item = (extra, required) => ({
      type: "object",
      properties: Object.assign({ title: { type: "string" }, detail: { type: "string" } }, extra || {}),
      required: required || ["title", "detail"],
    });
    return {
      type: "object",
      properties: {
        summary: { type: "string" },
        progress_percent: { type: "integer" },
        progress_reason: { type: "string" },
        next_task: {
          type: "object",
          properties: { title: { type: "string" }, detail: { type: "string" }, why: { type: "string" } },
          required: ["title", "detail", "why"],
        },
        tasks: { type: "array", items: item({ priority: { type: "string" } }, ["title", "detail", "priority"]) },
        risks: { type: "array", items: item({ severity: { type: "string" } }, ["title", "detail", "severity"]) },
        contradictions: { type: "array", items: item({ sources: { type: "array", items: { type: "string" } } }) },
        explanation: {
          type: "object",
          properties: {
            simple: { type: "string" },
            sections: {
              type: "array",
              items: {
                type: "object",
                properties: { title: { type: "string" }, text: { type: "string" }, example: { type: "string" } },
                required: ["title", "text", "example"],
              },
            },
          },
          required: ["simple", "sections"],
        },
        suggestions: { type: "array", items: item() },
      },
      required: ["summary", "progress_percent", "progress_reason", "next_task", "tasks", "risks", "contradictions", "explanation", "suggestions"],
    };
  }

  const RULES = `قواعد لازم تلتزم بيها:
- اكتب بالعربي المصري البسيط، من غير كلام منمق ولا مصطلحات معقدة.
- اعتمد على المحتوى اللي تحت بس، ومتخترعش حاجة مش موجودة.
- نسبة التقدم لازم يكون ليها سبب مكتوب في الملفات.
- الشرح المبسط لشخص مش تقني: جمل قصيرة، وأمثلة من الحياة أو من المشروع.
- كل قسم في الشرح لازم معاه مثال ملموس.
- رجّع JSON صالح بس.`;

  function chunkPrompt(name, content, index, total) {
    const scope = total > 1 ? `دي القطعة ${index} من ${total} من ملفات «${name}».` : `دي ملفات «${name}».`;
    return `أنت مساعد بيشرح حالة مشروع لصاحبه. ${scope}

المطلوب:
1. summary: ملخص المشروع.
2. progress_percent من 0 لـ100، و progress_reason: سبب النسبة.
3. next_task: أهم خطوة واحدة جاية (عنوان + تفاصيل + ليه هي الأهم).
4. tasks: قائمة المهام مرتبة بأولوية.
5. risks و contradictions و suggestions.
6. explanation: شرح مبسط جدًا + أقسام كل قسم عنوان وشرح ومثال.

${RULES}

المحتوى:
${content}`;
  }

  function synthesisPrompt(name, partials, filesCount, chunks) {
    return `أنت مساعد بيشرح حالة مشروع لصاحبه. تحت ${chunks} تحليلات جزئية لمشروع «${name}» من ${filesCount} مستند.
ادمجهم في تحليل واحد متماسك من غير تكرار.
- نسبة التقدم للمشروع كله، مش لقطعة.
- المهمة الجاية واحدة بس وهي الأهم على مستوى المشروع.
- ادمج المهام المتشابهة.

${RULES}

التحليلات الجزئية:
${JSON.stringify(partials)}`;
  }

  function buildChunks(docs) {
    const chunks = [];
    let current = [];
    let size = 0;
    for (const doc of docs) {
      const block = `=== [${doc.path}] ===\n${doc.text.trim()}\n`;
      if (block.length > MAX_CHARS_PER_CHUNK) {
        if (current.length) { chunks.push(current); current = []; size = 0; }
        let rest = block;
        let part = 1;
        const totalParts = Math.ceil(rest.length / (MAX_CHARS_PER_CHUNK - 400));
        while (rest.length) {
          const piece = rest.slice(0, MAX_CHARS_PER_CHUNK - 400);
          rest = rest.slice(piece.length);
          chunks.push([`=== [${doc.path}] (جزء ${part} من ${totalParts}) ===\n${piece}\n`]);
          part += 1;
        }
        continue;
      }
      if (size + block.length > MAX_CHARS_PER_CHUNK && current.length) {
        chunks.push(current);
        current = [];
        size = 0;
      }
      current.push(block);
      size += block.length;
    }
    if (current.length) chunks.push(current);
    return chunks;
  }

  // ================================================================= التحليل
  function normalize(data) {
    const text = (value) => String(value || "").trim();
    const list = (key, extra = []) => {
      const raw = Array.isArray(data[key]) ? data[key] : (data[key] ? [data[key]] : []);
      return raw.map((entry) => {
        if (typeof entry === "string") return { title: entry, detail: "" };
        const item = { title: text(entry.title), detail: text(entry.detail) };
        for (const name of extra) {
          item[name] = name === "sources"
            ? (Array.isArray(entry.sources) ? entry.sources.map(text) : [])
            : text(entry[name]);
        }
        return item;
      }).filter((item) => item.title || item.detail);
    };

    let progress = parseInt(data.progress_percent, 10);
    if (Number.isNaN(progress)) progress = 0;
    progress = Math.max(0, Math.min(100, progress));

    const nextTask = data.next_task || {};
    const tasks = list("tasks", ["priority"]);
    const explanation = data.explanation || {};

    return {
      summary: text(data.summary),
      progress_percent: progress,
      progress_reason: text(data.progress_reason),
      next_task: {
        title: text(nextTask.title) || (tasks[0] ? tasks[0].title : ""),
        detail: text(nextTask.detail) || (tasks[0] ? tasks[0].detail : ""),
        why: text(nextTask.why),
      },
      tasks,
      risks: list("risks", ["severity"]),
      contradictions: list("contradictions", ["sources"]),
      explanation: {
        simple: text(explanation.simple),
        sections: (Array.isArray(explanation.sections) ? explanation.sections : []).map((section) => ({
          title: text(section.title),
          text: text(section.text),
          example: text(section.example),
        })),
      },
      suggestions: list("suggestions"),
    };
  }

  function setProgress(stage, percent) {
    $("#running-stage").textContent = stage;
    $("#running-bar").style.width = Math.max(4, percent) + "%";
  }

  async function analyze() {
    if (!state.selected) return;
    const docs = selectedDocs();
    if (!docs.length) return toast("مفيش ملفات في العنصر ده.");

    $("#empty").hidden = true;
    $("#analysis").hidden = true;
    $("#running").hidden = false;
    $("#analyze-btn").disabled = true;
    setProgress("بجهز الملفات…", 6);

    try {
      const chunks = buildChunks(docs);
      const partials = [];
      let used = null;
      const attempts = [];

      for (let index = 0; index < chunks.length; index++) {
        setProgress(`ببعت القطعة ${index + 1} من ${chunks.length} للموديل…`, 10 + Math.round((index / chunks.length) * 75));
        const result = await generate(
          chunkPrompt(state.selected.title, chunks[index].join("\n\n"), index + 1, chunks.length),
          schema(),
          $("#provider-select").value || null
        );
        used = result;
        attempts.push(...result.attempts);
        partials.push(result.data);
      }

      let analysisData;
      if (partials.length > 1) {
        setProgress("بجمّع التحليلات في تقرير واحد…", 90);
        const result = await generate(synthesisPrompt(state.selected.title, partials, docs.length, chunks.length), schema(), $("#provider-select").value || null);
        used = result;
        attempts.push(...result.attempts);
        analysisData = result.data;
      } else {
        analysisData = partials[0];
      }

      const analysis = normalize(analysisData);
      state.result = {
        item: { title: state.selected.title, kind: state.selected.kind, source: state.source, id: state.selected.id },
        meta: {
          files: docs.length,
          chars: docs.reduce((sum, doc) => sum + doc.chars, 0),
          chunks: chunks.length,
          provider: used.provider,
          provider_label: used.provider === "gemini" ? "Gemini" : "Grok",
          model: used.model,
          key_label: used.keyLabel,
          generated_at: new Date().toLocaleString("ar-EG"),
        },
        analysis,
        files: docs.map((doc) => ({ ref: doc.path, chars: doc.chars })),
        attempts,
      };

      $("#running").hidden = true;
      renderResult(state.result);
      if (attempts.length) toast("اتجربت مفاتيح قبل ما ينجح: " + attempts.map((a) => a.key).join(", "), 4000);
    } catch (err) {
      $("#running").hidden = true;
      $("#empty").hidden = false;
      toast(err.message, 6500);
    } finally {
      $("#analyze-btn").disabled = false;
    }
  }

  // ================================================================= العرض
  function priorityClass(value) {
    const text = String(value || "");
    if (text.includes("عالي")) return "pill high";
    if (text.includes("متوسط")) return "pill mid";
    if (text.includes("منخفض")) return "pill low";
    return "pill";
  }

  function fillList(selector, items, labelKey, extraClass) {
    const list = $(selector);
    clear(list);
    if (!items.length) {
      list.append(el("li", { class: "empty-line", text: "مفيش." }));
      return;
    }
    items.forEach((item) => {
      list.append(el("li", { class: extraClass }, [
        el("div", { class: "l-title", text: item.title + (labelKey && item[labelKey] ? " — " + item[labelKey] : "") }),
        item.detail ? el("div", { class: "l-detail", text: item.detail }) : null,
      ]));
    });
  }

  function renderResult(result) {
    const analysis = result.analysis;
    $("#analysis").hidden = false;
    $("#analysis-source").textContent = (result.item.kind === "folder" ? "مجلد مشروع" : "ملف") +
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

    const percent = analysis.progress_percent;
    $("#progress-value").textContent = percent + "%";
    $("#ring-value").style.strokeDashoffset = String(327 * (1 - percent / 100));
    $("#progress-note").textContent = analysis.progress_reason;

    $("#next-title").textContent = analysis.next_task.title || "—";
    $("#next-detail").textContent = analysis.next_task.detail;
    $("#next-why").textContent = analysis.next_task.why ? "ليه: " + analysis.next_task.why : "";
    $("#summary-text").textContent = analysis.summary;

    $("#tasks-count").textContent = analysis.tasks.length;
    const list = $("#tasks-list");
    clear(list);
    if (!analysis.tasks.length) list.append(el("li", { class: "muted" }, [el("span", { text: "مفيش مهام واضحة." })]));
    analysis.tasks.forEach((task) => {
      list.append(el("li", {}, [
        el("div", {}, [
          el("div", { class: "t-title", text: task.title }),
          task.detail ? el("div", { class: "t-detail", text: task.detail }) : null,
        ]),
        el("span", { class: priorityClass(task.priority), text: task.priority || "—" }),
      ]));
    });

    $("#explain-simple").textContent = analysis.explanation.simple;
    const sections = $("#explain-sections");
    clear(sections);
    analysis.explanation.sections.forEach((section, index) => {
      sections.append(el("details", { open: index === 0 ? "open" : null }, [
        el("summary", { text: section.title }),
        el("p", { text: section.text }),
        section.example ? el("div", { class: "example", text: "مثال: " + section.example }) : null,
      ]));
    });

    fillList("#risks-list", analysis.risks, "severity", "risk");
    fillList("#contradictions-list", analysis.contradictions, null, "");

    $("#files-count").textContent = result.files.length;
    const fileBox = $("#files-list");
    clear(fileBox);
    result.files.slice(0, 60).forEach((file) => fileBox.append(el("span", { text: file.ref })));
    if (result.files.length > 60) fileBox.append(el("span", { text: "+" + (result.files.length - 60) }));

    $("#saved-path").textContent = "";
    $("#analysis").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function download(filename, content, type) {
    const blob = new Blob([content], { type });
    const url = URL.createObjectURL(blob);
    const link = el("a", { href: url, download: filename });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  function toMarkdown(result) {
    const a = result.analysis;
    const lines = [`# تحليل «${result.item.title}»`, ""];
    lines.push(`> ${result.meta.generated_at} — ${result.meta.provider_label} (${result.meta.model}) — ${result.meta.files} مستند — ${a.progress_percent}% تقدم`);
    lines.push("");
    if (a.progress_reason) lines.push(`**سبب النسبة:** ${a.progress_reason}`, "");
    if (a.next_task.title) {
      lines.push("## المهمة الجاية", "", `**${a.next_task.title}**`, "", a.next_task.detail, "");
      if (a.next_task.why) lines.push(`_ليه:_ ${a.next_task.why}`, "");
    }
    if (a.tasks.length) {
      lines.push("## المهام", "");
      a.tasks.forEach((task) => {
        lines.push(`- **${task.title}**${task.priority ? " — " + task.priority : ""}`);
        if (task.detail) lines.push(`  ${task.detail}`);
      });
      lines.push("");
    }
    if (a.explanation.simple) lines.push("## شرح مبسط", "", a.explanation.simple, "");
    a.explanation.sections.forEach((section) => {
      lines.push(`### ${section.title}`, "", section.text, "");
      if (section.example) lines.push(`> مثال: ${section.example}`, "");
    });
    if (a.risks.length) {
      lines.push("## المخاطر", "");
      a.risks.forEach((risk) => lines.push(`- **${risk.title}**${risk.severity ? " — " + risk.severity : ""}${risk.detail ? ": " + risk.detail : ""}`));
      lines.push("");
    }
    if (a.contradictions.length) {
      lines.push("## التناقضات", "");
      a.contradictions.forEach((item) => lines.push(`- **${item.title}**: ${item.detail}`));
      lines.push("");
    }
    lines.push("## الملفات", "");
    result.files.forEach((file) => lines.push(`- \`${file.ref}\` (${file.chars} حرف)`));
    lines.push("");
    return lines.join("\n");
  }


  // ------------------------------------------------------------ جلب الموديلات
  const SKIP_MODEL = /embedding|embed|aqa|tts|imagen|image|veo|audio|live|native-audio/i;
  const OLD_MODEL = /(^|[-/])(1\.0|1\.5|pro-vision|-00\d)([-/]|$)/i;

  async function fetchModels(provider) {
    const hint = $("#model-hint-" + provider);
    const select = $("#model-select-" + provider);
    hint.hidden = false;
    hint.textContent = "بجيب الموديلات…";
    select.hidden = true;
    try {
      const key = ((state.settings.providers[provider] || {}).keys || [])[0];
      if (!key) throw new Error("ضيف مفتاح للمزود ده الأول.");
      let models = [];
      if (provider === "gemini") {
        const res = await fetch(GEMINI_BASE + "/models?pageSize=1000&key=" + encodeURIComponent(key.key));
        if (!res.ok) throw new Error(await readError(res));
        const data = await res.json();
        models = (data.models || [])
          .filter((m) => (m.supportedGenerationMethods || []).includes("generateContent"))
          .map((m) => String(m.name || "").replace("models/", ""))
          .filter((name) => name && !SKIP_MODEL.test(name))
          .map((name) => ({ id: name, deprecated: OLD_MODEL.test(name) }));
      } else {
        const res = await fetch(GROK_BASE + "/models", { headers: { Authorization: "Bearer " + key.key } });
        if (!res.ok) throw new Error(await readError(res));
        const data = await res.json();
        models = (data.data || [])
          .map((m) => String(m.id || ""))
          .filter((id) => id && !SKIP_MODEL.test(id))
          .map((id) => ({ id, deprecated: OLD_MODEL.test(id) }));
      }
      if (!models.length) throw new Error("المزود رجع قائمة فاضية.");
      models.sort((a, b) => Number(a.deprecated) - Number(b.deprecated) || a.id.localeCompare(b.id));
      const suggested = models.find((m) => !m.deprecated && /flash/i.test(m.id)) || models.find((m) => !m.deprecated) || models[0];
      hint.textContent = models.length + " موديل من مفتاح «" + (key.label || key.id) + "»";
      renderModelSelect(provider, models, suggested ? suggested.id : "");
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
    if (!models.some((model) => model.id === current) && suggested) {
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

  // =============================================================== الإعدادات
  function renderKeys(provider) {
    const box = $("#keys-" + provider);
    clear(box);
    const cfg = state.settings.providers[provider] || { keys: [] };
    if (!cfg.keys.length) {
      box.append(el("p", { class: "muted small", text: "مفيش مفاتيح. ضيف واحد تحت." }));
      return;
    }
    cfg.keys.forEach((key, index) => {
      const test = key.lastTest || {};
      const badges = [];
      if (index === 0) badges.push(el("span", { class: "badge primary", text: "الأساسي" }));
      if (test.ok === true) badges.push(el("span", { class: "badge ok", text: "شغال" }));
      if (test.ok === false) badges.push(el("span", { class: "badge bad", text: "فيه مشكلة" }));

      box.append(el("div", { class: "key-row" }, [
        el("div", { class: "key-main" }, [
          el("span", { text: key.label || "مفتاح" }),
          el("span", { class: "key-hint", text: "••••" + String(key.key).slice(-4) }),
          ...badges,
        ]),
        el("div", { class: "key-actions" }, [
          el("button", { class: "btn ghost", type: "button", text: "اختبار", onclick: () => testKey(provider, key.id) }),
          index === 0 ? null : el("button", {
            class: "btn ghost", type: "button", text: "خليه الأساسي",
            onclick: () => {
              const keys = state.settings.providers[provider].keys;
              keys.splice(0, 0, keys.splice(index, 1)[0]);
              saveSettings();
              renderKeys(provider);
              toast("المفتاح ده بقى الأساسي");
            },
          }),
          el("button", {
            class: "btn danger", type: "button", text: "حذف",
            onclick: () => {
              if (!confirm("تحذف المفتاح ده؟")) return;
              const keys = state.settings.providers[provider].keys.filter((item) => item.id !== key.id);
              state.settings.providers[provider].keys = keys;
              saveSettings();
              renderKeys(provider);
            },
          }),
        ]),
      ]));
      if (test.message) box.append(el("p", { class: "muted tiny", text: "آخر اختبار: " + test.message + (test.at ? " — " + test.at : "") }));
    });
  }

  function fillExcludesField() {
    const box = $("#web-excludes");
    if (!box) return;
    box.value = ((state.settings.obsidian || {}).excludes || []).join("\n");
  }

  function fillSettings() {
    $("#model-gemini").value = state.settings.providers.gemini.model;
    $("#model-grok").value = state.settings.providers.grok.model;
    $("#active-provider").value = state.settings.activeProvider;
    $("#pin-state").textContent = state.settings.pin && !state.settings.pin.isDefault
      ? "آخر تغيير للـPIN: " + new Date(state.settings.pin.updatedAt).toLocaleString("ar-EG")
      : "انت لسه على الـPIN الافتراضي (441988). غيّره دلوقتي.";
    $("#about-version").textContent = "الإصدار 2.0 — نسخة الويب";
    renderKeys("gemini");
    renderKeys("grok");
  }

  function openSettings(tab) {
    $("#settings-modal").hidden = false;
    switchTab(tab || "security");
    fillSettings();
  }
  function closeSettings() { $("#settings-modal").hidden = true; }
  function switchTab(tab) {
    $$("#settings-tabs button").forEach((button) => button.classList.toggle("active", button.dataset.tab === tab));
    $$(".pane").forEach((pane) => pane.classList.toggle("active", pane.dataset.pane === tab));
  }

  async function changePin() {
    const current = $("#pin-current").value.trim();
    const next = $("#pin-new").value.trim();
    const confirmPin = $("#pin-confirm").value.trim();
    const msg = $("#pin-msg");
    msg.hidden = true;
    if (!(await verifyPin(current, state.settings.pin))) {
      msg.textContent = "الـPIN الحالي غلط.";
      msg.hidden = false;
      return;
    }
    if (!/^\d{4,12}$/.test(next)) {
      msg.textContent = "الـPIN الجديد لازم يكون من 4 لـ12 رقم.";
      msg.hidden = false;
      return;
    }
    if (next !== confirmPin) {
      msg.textContent = "التأكيد مش مطابق.";
      msg.hidden = false;
      return;
    }
    state.settings.pin = await makePinRecord(next, false);
    saveSettings();
    endSession();
    closeSettings();
    toast("الـPIN اتغير — ادخل بيه تاني");
    showPin();
  }

  // ================================================================== الشاشة
  function showPin() {
    $("#pin-screen").hidden = false;
    $("#app").hidden = true;
    $("#pin-input").value = "";
    setTimeout(() => $("#pin-input").focus(), 80);
  }

  function showApp() {
    $("#pin-screen").hidden = true;
    $("#app").hidden = false;
    applyTheme(state.settings.theme);
    fillExcludesField();
    refreshSource();
    if (state.settings.pin && state.settings.pin.isDefault) {
      toast("انت داخل بالـPIN الافتراضي — غيّره من الإعدادات", 5000);
    }
  }

  async function submitPin(event) {
    event.preventDefault();
    const pin = $("#pin-input").value.trim();
    const error = $("#pin-error");
    error.hidden = true;
    if (!pin) return;
    $("#pin-submit").disabled = true;
    try {
      if (await verifyPin(pin, state.settings.pin)) {
        startSession();
        showApp();
      } else {
        error.textContent = "الـPIN غلط.";
        error.hidden = false;
        $("#pin-input").value = "";
        $("#pin-input").focus();
      }
    } finally {
      $("#pin-submit").disabled = false;
    }
  }

  // ==================================================================== ربط
  function bind() {
    $("#pin-form").addEventListener("submit", submitPin);

    $("#theme-btn").addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      state.settings.theme = next;
      saveSettings();
      applyTheme(next);
    });

    $("#settings-btn").addEventListener("click", () => openSettings("security"));
    $("#settings-close").addEventListener("click", closeSettings);
    $("#settings-modal").addEventListener("click", (event) => {
      if (event.target === $("#settings-modal")) closeSettings();
    });
    $$("#settings-tabs button").forEach((button) => button.addEventListener("click", () => switchTab(button.dataset.tab)));

    $("#logout-btn").addEventListener("click", () => { endSession(); showPin(); });

    $$("#source-tabs button").forEach((button) => {
      button.addEventListener("click", () => {
        state.source = button.dataset.source;
        state.selected = null;
        $("#selection-bar").hidden = true;
        $$("#source-tabs button").forEach((b) => b.classList.toggle("active", b === button));
        $("#panel-obsidian").hidden = state.source !== "obsidian";
        $("#panel-notion").hidden = state.source !== "notion";
        refreshSource();
      });
    });

    $("#search").addEventListener("input", renderItems);
    $("#analyze-btn").addEventListener("click", analyze);
    $("#reanalyze").addEventListener("click", analyze);
    $("#download-json").addEventListener("click", () => {
      if (state.result) download("analysis-" + Date.now() + ".json", JSON.stringify(state.result, null, 2), "application/json");
    });
    $("#download-md").addEventListener("click", () => {
      if (state.result) download("analysis-" + Date.now() + ".md", toMarkdown(state.result), "text/markdown");
    });

    $("#pick-folder").addEventListener("click", pickFolder);
    $("#web-excludes").addEventListener("change", () => {
      const lines = $("#web-excludes").value.split("\n").map((line) => line.trim()).filter(Boolean);
      state.settings.obsidian.excludes = lines;
      saveSettings();
      toast("الاستثناءات اتحفظت — أعد التحميل لتطبيقها");
    });
    $("#clear-files").addEventListener("click", () => {
      state.docs.obsidian = [];
      state.excluded = [];
      state.selected = null;
      $("#selection-bar").hidden = true;
      $("#vault-caption").textContent = "ابدأ باختيار مجلد الخزنة أو استيراد ملفات";
      refreshSource();
    });
    $("#notion-clear").addEventListener("click", () => {
      state.docs.notion = [];
      state.selected = null;
      $("#selection-bar").hidden = true;
      refreshSource();
    });

    // السحب والإفلات + الاختيار
    const fileInput = $("#file-input");
    let pendingSource = "obsidian";
    const openPicker = (source) => {
      pendingSource = source;
      fileInput.value = "";
      fileInput.click();
    };
    $("#dropzone").addEventListener("click", () => openPicker("obsidian"));
    $("#notion-drop").addEventListener("click", () => openPicker("notion"));
    fileInput.addEventListener("change", () => addFiles(fileInput.files, pendingSource));

    for (const [selector, source] of [["#dropzone", "obsidian"], ["#notion-drop", "notion"]]) {
      const zone = $(selector);
      ["dragenter", "dragover"].forEach((name) => zone.addEventListener(name, (event) => {
        event.preventDefault();
        zone.classList.add("drag");
      }));
      ["dragleave", "drop"].forEach((name) => zone.addEventListener(name, (event) => {
        event.preventDefault();
        zone.classList.remove("drag");
      }));
      zone.addEventListener("drop", (event) => {
        const files = event.dataTransfer && event.dataTransfer.files;
        if (files && files.length) addFiles(files, source);
      });
    }

    $("#paste-add").addEventListener("click", () => {
      const text = $("#paste-text").value.trim();
      if (!text) return toast("الصق نص الأول.");
      const title = "ملصوق " + new Date().toLocaleTimeString("ar-EG");
      state.docs.notion.push(makeDoc(title, text, "notion"));
      $("#paste-text").value = "";
      refreshSource();
      toast("اتضاف المستند الملصوق");
    });

    $$(".model-input").forEach((input) => {
      input.addEventListener("change", () => {
        const provider = input.id.replace("model-", "");
        state.settings.providers[provider].model = input.value.trim();
        saveSettings();
        toast("الموديل اتحفظ");
      });
    });

    $("#active-provider").addEventListener("change", (event) => {
      state.settings.activeProvider = event.target.value;
      saveSettings();
      toast("المزود الأساسي اتغير");
    });

    $$("[data-fetch-models]").forEach((button) => {
      button.addEventListener("click", () => fetchModels(button.dataset.fetchModels));
    });

    $$("[data-add-key]").forEach((button) => {
      button.addEventListener("click", () => {
        const provider = button.dataset.addKey;
        const input = document.querySelector(`.key-input[data-provider="${provider}"]`);
        const label = document.querySelector(`.key-label[data-provider="${provider}"]`);
        const value = input.value.trim();
        if (value.length < 12) return toast("المفتاح قصير جدًا، اتأكد إنك نسخته كامل.");
        if (state.settings.providers[provider].keys.some((key) => key.key === value)) return toast("المفتاح ده متسجل بالفعل.");
        state.settings.providers[provider].keys.push({
          id: randomId("k_"),
          label: label.value.trim() || "مفتاح " + (state.settings.providers[provider].keys.length + 1),
          key: value,
          added: new Date().toISOString(),
        });
        saveSettings();
        input.value = "";
        label.value = "";
        renderKeys(provider);
        toast("المفتاح اتضاف — جرّب اختباره");
      });
    });

    $("#pin-save").addEventListener("click", changePin);

    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
      if (state.settings.theme === "auto") applyTheme("auto");
    });
  }

  // =================================================================== بداية
  async function init() {
    state.settings = loadSettings();
    if (!state.settings.pin) {
      state.settings.pin = await makePinRecord(DEFAULT_PIN, true);
      saveSettings();
      $("#pin-hint").hidden = false;
    }
    applyTheme(state.settings.theme);
    bind();
    if (hasSession()) showApp();
    else {
      $("#pin-hint").hidden = !(state.settings.pin && state.settings.pin.isDefault);
      showPin();
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();

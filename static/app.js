(() => {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const chat = $("#chat");
  const input = $("#input");
  const sendBtn = $("#send");
  const fileInput = $("#file");
  const attachRow = $("#attachRow");
  const webToggle = $("#webToggle");
  const openToggle = $("#openToggle");
  const statusList = $("#statusList");
  const modelSelect = $("#modelSelect");
  const modelPill = $("#modelPill");
  const historyEl = $("#history");
  const historyFilter = $("#historyFilter");
  const topTitle = $("#topTitle");
  const toastEl = $("#toast");
  const sidebar = $("#sidebar");
  const scrim = $("#scrim");
  const menuBtn = $("#menuBtn");
  const sideClose = $("#sideClose");
  const themeBtn = $("#themeBtn");
  const clearHistoryBtn = $("#clearHistory");
  const dropZone = $("#dropZone");
  const counter = $("#counter");
  const kindSelect = $("#kindSelect");

  const STORE_HISTORY = "pp_history_v1";
  const STORE_THEME = "pp_theme";
  const STORE_MODEL = "pp_model";

  const state = { busy: false, spec: null, models: [], status: null, lastPayload: null, activeId: null };
  const mdStore = new WeakMap();

  const KIND_LABEL = {
    paper: "Position paper",
    speech: "Discurso (GSL)",
    press: "Preguntas de prensa",
    clauses: "Cláusulas de resolución",
  };

  const STEP_LABEL = {
    spec: "Leer especificaciones",
    context: "Recoger contexto",
    web: "Buscar fuentes reales",
    draft: "Redactar documento",
    verify: "Verificar fuentes y extensión",
    genoffice: "Generar docx/pdf",
    styp: "Publicar en styp",
    google: "Publicar en Google",
  };

  /* ---------- utilidades ---------- */
  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function scroll() { chat.scrollTop = chat.scrollHeight; }

  let toastTimer;
  function toast(msg) {
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2800);
  }

  function fmtBytes(n) {
    if (!n && n !== 0) return "";
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
    return (n / (1024 * 1024)).toFixed(1) + " MB";
  }

  function fmtDate(iso) {
    try {
      const d = new Date(iso);
      return d.toLocaleDateString("es", { day: "2-digit", month: "short" }) + " · " +
        d.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" });
    } catch (e) { return ""; }
  }

  /* ---------- markdown ---------- */
  function inlineFmt(s) {
    let t = esc(s);
    const stash = [];
    const put = (html) => { stash.push(html); return "\u0000" + (stash.length - 1) + "\u0000"; };

    t = t.replace(/`([^`]+)`/g, (_, c) => put("<code>" + c + "</code>"));
    t = t.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      (_, text, url) => put('<a href="' + url + '" target="_blank" rel="noopener">' + text + "</a>"));
    t = t.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g,
      (_, pre, url) => pre + put('<a href="' + url + '" target="_blank" rel="noopener">' + url + "</a>"));

    t = t.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    t = t.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    t = t.replace(/(^|[^_])_([^_\n]+)_/g, "$1<em>$2</em>");
    t = t.replace(/\u0000(\d+)\u0000/g, (_, i) => stash[+i]);
    return t;
  }

  function splitRow(line) {
    return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
  }

  function mdToHtml(md) {
    const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
    let html = "";
    let inUl = false, inOl = false, inCode = false;
    let codeBuf = [];

    const closeLists = () => {
      if (inUl) { html += "</ul>"; inUl = false; }
      if (inOl) { html += "</ol>"; inOl = false; }
    };

    for (let i = 0; i < lines.length; i++) {
      const raw = lines[i];

      if (/^\s*```/.test(raw)) {
        if (inCode) {
          html += "<pre><code>" + esc(codeBuf.join("\n")) + "</code></pre>";
          codeBuf = []; inCode = false;
        } else { closeLists(); inCode = true; }
        continue;
      }
      if (inCode) { codeBuf.push(raw); continue; }

      const line = raw;
      if (!line.trim()) { closeLists(); continue; }

      // Tabla markdown: fila |...| seguida de separador |---|
      if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1]) && lines[i + 1].includes("-")) {
        closeLists();
        const header = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { rows.push(splitRow(lines[i])); i++; }
        i--;
        html += "<table><thead><tr>" + header.map((h) => "<th>" + inlineFmt(h) + "</th>").join("") + "</tr></thead><tbody>";
        rows.forEach((r) => { html += "<tr>" + r.map((c) => "<td>" + inlineFmt(c) + "</td>").join("") + "</tr>"; });
        html += "</tbody></table>";
        continue;
      }

      let m;
      if ((m = line.match(/^(#{1,4})\s+(.*)$/))) {
        closeLists();
        const lvl = m[1].length;
        html += "<h" + lvl + ">" + inlineFmt(m[2]) + "</h" + lvl + ">";
        continue;
      }
      if (/^\s*(?:---|\*\*\*|___)\s*$/.test(line)) { closeLists(); html += "<hr>"; continue; }
      if ((m = line.match(/^\s*>\s?(.*)$/))) { closeLists(); html += "<blockquote>" + inlineFmt(m[1]) + "</blockquote>"; continue; }
      if ((m = line.match(/^\s*[-*+]\s+(.*)$/))) {
        if (!inUl) { closeLists(); html += "<ul>"; inUl = true; }
        html += "<li>" + inlineFmt(m[1]) + "</li>"; continue;
      }
      if ((m = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
        if (!inOl) { closeLists(); html += "<ol>"; inOl = true; }
        html += "<li>" + inlineFmt(m[1]) + "</li>"; continue;
      }
      closeLists();
      html += "<p>" + inlineFmt(line) + "</p>";
    }
    if (inCode) html += "<pre><code>" + esc(codeBuf.join("\n")) + "</code></pre>";
    closeLists();
    return html;
  }

  /* ---------- mensajes ---------- */
  function clearChat() { chat.innerHTML = ""; }

  function addUser(text) {
    const d = document.createElement("div");
    d.className = "msg user";
    d.innerHTML = '<div class="bubble">' + esc(text).replace(/\n/g, "<br>") + "</div>";
    chat.appendChild(d);
    scroll();
  }

  function addAssistant() {
    const d = document.createElement("div");
    d.className = "msg assistant";
    d.innerHTML =
      '<div class="avatar">PP</div>' +
      '<div class="bubble"><div class="steps"></div><div class="content"></div>' +
      '<div class="msg-actions">' +
        '<button data-copy title="Copiar Markdown">⧉ Copiar</button>' +
        '<button data-regen title="Regenerar">↻ Regenerar</button>' +
        '<button data-download title="Descargar .md">↓ .md</button>' +
      "</div></div>";
    chat.appendChild(d);
    scroll();
    return { msg: d, steps: d.querySelector(".steps"), content: d.querySelector(".content") };
  }

  function renderStep(stepsEl, ev) {
    let el = stepsEl.querySelector('[data-step="' + ev.name + '"]');
    if (!el) {
      el = document.createElement("div");
      el.dataset.step = ev.name;
      stepsEl.appendChild(el);
    }
    const label = STEP_LABEL[ev.name] || ev.name;
    const detail = typeof ev.detail === "string" && ev.detail ? " · " + esc(ev.detail) : "";
    if (ev.status === "start") {
      el.className = "step run";
      el.innerHTML = '<span class="step-icon"><span class="spinner"></span></span>' + esc(label) + detail;
    } else if (ev.status === "done") {
      el.className = "step ok";
      el.innerHTML = '<span class="step-icon">✓</span>' + esc(label) + detail;
    } else {
      el.className = "step err";
      el.innerHTML = '<span class="step-icon">✗</span>' + esc(label) + detail;
    }
    scroll();
  }

  /* ---------- fuentes usadas ---------- */
  function extractUrls(text) {
    const out = [];
    const seen = new Set();
    (String(text || "").match(/https?:\/\/[^\s)\]<>"']+/g) || []).forEach((u) => {
      const clean = u.replace(/[.,;]+$/, "");
      if (!seen.has(clean)) { seen.add(clean); out.push(clean); }
    });
    return out;
  }

  function sourcesPanel(sources) {
    const munUrls = extractUrls(sources && sources.mun);
    const webUrls = extractUrls(sources && sources.web);
    const total = munUrls.length + webUrls.length;
    if (!total) return "";
    const col = (title, urls) =>
      '<div class="sources-col"><h5>' + esc(title) + " (" + urls.length + ")</h5>" +
      (urls.length
        ? "<ul>" + urls.slice(0, 40).map((u) => '<li><a href="' + esc(u) + '" target="_blank" rel="noopener">' + esc(u) + "</a></li>").join("") + "</ul>"
        : '<div class="sources-empty">sin enlaces</div>') + "</div>";
    return '<details class="sources"><summary>Fuentes y contexto usados (' + total + ")</summary>" +
      '<div class="sources-body">' + col("Base MUN / fuentes", munUrls) + col("Búsqueda web", webUrls) + "</div></details>";
  }

  /* ---------- resultado ---------- */
  function resultCard(d) {
    const doc = (d.google && d.google.doc) || {};
    const draft = (d.google && d.google.draft) || {};
    const st = d.styp || {};
    const docs = d.docs || {};

    const actions = [];
    if (docs.docx) actions.push('<button class="btn primary" data-open="' + esc(docs.docx) + '">Abrir docx</button>');
    if (doc.webViewLink) actions.push('<a class="btn" href="' + esc(doc.webViewLink) + '" target="_blank" rel="noopener">Abrir Google Doc</a>');
    actions.push('<button class="btn" data-copy="1">Copiar Markdown</button>');

    const checks = d.checks || {};
    const links = checks.links || [];
    const dead = links.filter((l) => !l.ok);

    const meta = [];
    if (d.model) meta.push('<span class="chip">modelo: ' + esc(d.model) + "</span>");
    if (checks.words) meta.push('<span class="chip">' + checks.words + " palabras</span>");
    if (links.length && !dead.length) meta.push('<span class="chip ok">' + links.length + " enlaces verificados</span>");
    if (docs.docx) meta.push('<span class="chip ok">DOCX</span>');
    if (docs.pdf) meta.push('<span class="chip ok">PDF</span>');
    if (st.note && st.note.slug) meta.push('<span class="chip ok">styp nota</span>');
    if (st.annotation && st.annotation.id) meta.push('<span class="chip ok">calendario #' + esc(st.annotation.id) + "</span>");
    if (st.reminder && st.reminder.id) meta.push('<span class="chip ok">recordatorio #' + esc(st.reminder.id) + "</span>");
    if (draft.id) meta.push('<span class="chip">borrador Gmail · sin enviar</span>');
    if (docs.dir) meta.push('<span class="chip">' + esc(docs.dir) + "</span>");

    const errs = [];
    ["note", "annotation", "reminder"].forEach((k) => { if (st[k] && st[k].error) errs.push("styp " + k + ": " + st[k].error); });
    ["doc", "pdf", "draft"].forEach((k) => { const o = d.google && d.google[k]; if (o && o.error) errs.push("google " + k + ": " + o.error); });
    if (docs.errors && docs.errors.length) errs.push.apply(errs, docs.errors);
    if (dead.length) errs.push("enlaces caídos: " + dead.slice(0, 4).map((l) => l.url).join(", ") + (dead.length > 4 ? "…" : ""));

    return '<div class="result" data-result>' +
      '<div class="result-head"><span class="checkmark">✓</span> ' + esc(KIND_LABEL[d.kind] || "Documento") + " generado</div>" +
      '<div class="meta">' + meta.join("") + "</div>" +
      '<div class="result-actions">' + actions.join("") + "</div>" +
      (errs.length ? '<div class="warn">' + esc(errs.join(" · ")) + "</div>" : "") +
      sourcesPanel(d.sources) +
      "</div>";
  }

  function bindResult(content, md) {
    const r = content.querySelector("[data-result]");
    if (r) mdStore.set(r, md || "");
    mdStore.set(content, md || "");
  }

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); toast("Markdown copiado"); }
    catch (e) {
      const ta = document.createElement("textarea");
      ta.value = text; document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); toast("Markdown copiado"); }
      catch (err) { toast("No se pudo copiar"); }
      ta.remove();
    }
  }

  function downloadMd(md, title) {
    const blob = new Blob([md || ""], { type: "text/markdown;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = (title || "position-paper").replace(/[^\w\-]+/g, "_").slice(0, 60) + ".md";
    document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
    toast("Descargando .md");
  }

  async function openDoc(path, quiet) {
    try {
      const r = await fetch("/api/open", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path }),
      });
      const j = await r.json();
      if (j.ok) { if (!quiet) toast("Abriendo en GenOffice…"); }
      else toast("No se pudo abrir: " + (j.stderr || j.error || ""));
    } catch (e) { toast("No se pudo abrir: " + e.message); }
  }

  chat.addEventListener("click", (e) => {
    const copyBtn = e.target.closest("[data-copy]");
    if (copyBtn) {
      const r = copyBtn.closest("[data-result]");
      const holder = r || copyBtn.closest(".content");
      copyText(mdStore.get(holder) || mdStore.get(copyBtn.closest(".msg")) || "");
      return;
    }
    const dlBtn = e.target.closest("[data-download]");
    if (dlBtn) {
      const holder = dlBtn.closest(".content");
      downloadMd(mdStore.get(holder) || "", topTitle.textContent);
      return;
    }
    const regenBtn = e.target.closest("[data-regen]");
    if (regenBtn) { regenerate(regenBtn.closest(".msg")); return; }
    const openBtn = e.target.closest("[data-open]");
    if (openBtn) openDoc(openBtn.dataset.open);
  });

  /* ---------- historial ---------- */
  function loadHistory() {
    try { return JSON.parse(localStorage.getItem(STORE_HISTORY) || "[]"); }
    catch (e) { return []; }
  }
  function saveHistory(h) {
    try { localStorage.setItem(STORE_HISTORY, JSON.stringify(h.slice(0, 40))); }
    catch (e) { toast("Historial lleno; borra alguno"); }
  }
  function addHistory(entry) {
    const h = loadHistory();
    h.unshift(entry);
    saveHistory(h);
    renderHistory();
  }
  function renderHistory() {
    const q = (historyFilter.value || "").trim().toLowerCase();
    const h = loadHistory().filter((e) => !q || (e.title || "").toLowerCase().includes(q));
    if (!h.length) {
      historyEl.innerHTML = '<div class="history-empty">' + (q ? "Sin coincidencias." : "Aún no hay papers generados.") + "</div>";
      return;
    }
    historyEl.innerHTML = "";
    h.forEach((e) => {
      const b = document.createElement("button");
      b.className = "history-item" + (e.id === state.activeId ? " active" : "");
      b.innerHTML =
        '<span class="h-title">' + esc(e.title || "Sin título") + "</span>" +
        '<span class="h-date">' + esc(fmtDate(e.date)) + "</span>";
      b.onclick = () => { openEntry(e); closeSidebar(); };
      historyEl.appendChild(b);
    });
  }
  function openEntry(e) {
    clearChat();
    state.activeId = e.id;
    const { steps, content } = addAssistant();
    steps.remove();
    content.innerHTML = mdToHtml(e.markdown || "");
    content.insertAdjacentHTML("beforeend", resultCard(e));
    bindResult(content, e.markdown || "");
    topTitle.textContent = e.title || "Position paper";
    renderHistory();
    scroll();
  }

  /* ---------- bienvenida ---------- */
  function renderSysPanel(s) {
    const panel = $("#sysPanel");
    if (!panel) return;
    const rt = s.runtime || {};
    const models = (s.model && s.model.data) || [];
    const current = models.find((m) => m.id === (modelSelect.value || rt.model)) || models[0] || {};
    const ctx = current.context_length ? Math.round(current.context_length / 1024) + "k" : "—";
    const where = (rt.model_base || "").replace(/^https?:\/\//, "");
    const isOr = String(current.id || "").startsWith("or:");
    const prov = isOr ? "OpenRouter · gratis" : (rt.local ? "local · tu máquina" : "remoto");

    const sr = rt.search || {};
    const search = sr.api_key
      ? "API " + (sr.providers || []).join(", ") + " + respaldo RSS"
      : (sr.searx ? "SearXNG local + respaldo RSS" : "Bing News · Google News · ONU (sin API key)");

    const stypN = s.styp && s.styp.notes_count;
    const gmail = s.google && s.google.emailAddress;
    const munN = rt.mun_kb && rt.mun_kb.total;
    const munSrc = rt.mun_kb && rt.mun_kb.by_type && rt.mun_kb.by_type.fuente;
    const munEd = rt.mun_kb && rt.mun_kb.by_type && rt.mun_kb.by_type["edición"];

    const cards = [
      { k: "Modelo de redacción", v: (current.id || rt.model || "—") + " · " + ctx, d: prov + " — " + where },
      { k: "Búsqueda web", v: sr.api_key ? "API key activa" : "Fuentes gratuitas", d: search },
      { k: "RAG híbrido", v: "Base MUN + vault + styp", d: (munN ? munN + " entradas" + (munSrc ? " (" + munSrc + " fuentes" + (munEd ? " · " + munEd + " agendas" : "") + ")" : "") + " · " : "") + (rt.vault || "~/SegundoCerebro") + (stypN != null ? " · " + stypN + " notas" : "") },
      { k: "Dónde publica", v: "docx/pdf · styp · Google", d: (gmail || "Google") + " · " + (rt.docs_dir || "~/Documentos") },
    ];
    panel.innerHTML = cards.map((c) =>
      '<div class="sys-card"><div class="sys-k">' + esc(c.k) + "</div>" +
      '<div class="sys-v">' + esc(c.v) + "</div>" +
      '<div class="sys-d">' + esc(c.d) + "</div></div>"
    ).join("");
  }

  function renderWelcome() {
    chat.innerHTML =
      '<div class="welcome">' +
        '<div class="hero-badge">Modelos de Naciones Unidas</div>' +
        "<h1>Un position paper <em>serio</em>, listo para debatir.</h1>" +
        "<p>Pega las especificaciones o adjunta el documento. Elige position paper, discurso GSL, preguntas de prensa o cláusulas: busco fuentes reales, redacto con tu modelo y lo entrego en docx/pdf, styp y Google —el correo queda como borrador.</p>" +

        '<div class="welcome-label">Con qué trabajo</div>' +
        '<div class="sys-panel" id="sysPanel"><div class="sys-card"><div class="sys-k">Estado</div>' +
          '<div class="sys-v">comprobando…</div><div class="sys-d">leyendo modelo, styp y Google</div></div></div>' +

        '<div class="welcome-label">Temas reales de la base MUN Quito</div>' +
        '<div class="suggestions" id="suggestions"></div>' +

        '<div class="data-cols">' +
          '<div class="data-col">' +
            '<div class="data-h">Datos que puede usar</div>' +
            '<ul class="data-list">' +
              "<li>Tus especificaciones: texto o documento <b>docx / pdf / md / txt</b>.</li>" +
              "<li><b>Base MUN Quito</b> (RAG): conferencias, comités, temas, Escuela Álamos, <b>54 fuentes</b> y <b>37 fichas de edición</b> (CAMINU XXV/XXIX/XXXI, TOMONU, AIMUN).</li>" +
              "<li>Tu vault <b>~/SegundoCerebro</b> y notas de <b>styp</b>.</li>" +
              "<li>Web oficial: <b>ONU</b>, UNESCO, UNICEF y prensa (Bing/Google News).</li>" +
            "</ul>" +
          "</div>" +
          '<div class="data-col">' +
            '<div class="data-h">Qué entrega</div>' +
            '<ul class="data-list">' +
              "<li><b>DOCX + PDF</b> en ~/Documentos (opcional abrir en GenOffice).</li>" +
              "<li><b>styp</b>: nota + anotación de calendario + recordatorio.</li>" +
              "<li><b>Google Doc</b> en Drive y <b>borrador de Gmail</b> — nunca se envía solo.</li>" +
              "<li>Fuentes con enlaces reales, visibles al final del paper.</li>" +
            "</ul>" +
          "</div>" +
        "</div>" +
      "</div>";

    loadSuggestions();
    renderSysPanel(state.status || {});
  }

  async function loadSuggestions() {
    const box = $("#suggestions");
    if (!box) return;
    box.innerHTML = '<div class="history-empty">Cargando temas reales de la base MUN…</div>';
    let items = [];
    try {
      const r = await fetch("/api/suggestions?n=40");
      const j = await r.json();
      items = j.suggestions || [];
    } catch (e) { items = []; }
    if (!items.length) {
      box.innerHTML = '<div class="history-empty">No se pudieron cargar los temas de la base MUN.</div>';
      return;
    }
    let expanded = false;
    const draw = () => {
      const shown = expanded ? items : items.slice(0, 8);
      box.innerHTML = "";
      shown.forEach((s) => {
        const b = document.createElement("button");
        b.className = "suggestion";
        b.title = s.topic;
        b.innerHTML =
          "<strong>" + esc(s.committee) + "</strong>" +
          '<span class="sug-topic">' + esc(s.topic) + "</span>" +
          '<em class="sug-meta">' + esc(s.conference) + (s.year ? " · " + esc(s.year) : "") +
          " · " + esc(s.language) + "</em>";
        b.onclick = () => {
          input.value = s.spec; autoResize(); updateCounter(); input.focus();
          toast("Tema cargado: " + s.committee);
        };
        box.appendChild(b);
      });
      if (!expanded && items.length > 8) {
        const more = document.createElement("button");
        more.className = "suggestion suggestions-more";
        more.innerHTML = "<strong>Ver " + (items.length - 8) + " temas más</strong>" +
          "<span>Todos los de la base MUN Quito, con comité y conferencia reales</span>";
        more.onclick = () => { expanded = true; draw(); };
        box.appendChild(more);
      }
    };
    draw();
  }

  function ensureChat() { if (chat.querySelector(".welcome")) clearChat(); }

  /* ---------- adjuntos ---------- */
  function toB64(buf) {
    const bytes = new Uint8Array(buf);
    let bin = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    return btoa(bin);
  }
  function renderAttachment() {
    if (!state.spec) { attachRow.innerHTML = ""; return; }
    attachRow.innerHTML =
      '<div class="attach-chip">📎 ' + esc(state.spec.name) +
      ' <span style="color:var(--muted)">' + esc(fmtBytes(state.spec.bytes)) + "</span>" +
      ' <button id="removeAttach" title="Quitar">✕</button></div>';
    $("#removeAttach").onclick = clearAttachment;
  }
  function clearAttachment() { state.spec = null; attachRow.innerHTML = ""; fileInput.value = ""; }

  async function uploadFile(file) {
    if (!file) return;
    if (file.size > 15 * 1024 * 1024) { toast("Archivo demasiado grande (máx 15 MB)"); return; }
    attachRow.innerHTML = '<div class="attach-chip">Subiendo ' + esc(file.name) + "…</div>";
    try {
      const b64 = toB64(await file.arrayBuffer());
      const res = await fetch("/api/upload", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: file.name, data_b64: b64 }),
      });
      const j = await res.json();
      if (!j.path) throw new Error(j.error || "no se pudo subir");
      state.spec = { path: j.path, name: file.name, bytes: j.bytes };
      renderAttachment(); toast("Documento adjuntado");
    } catch (e) { attachRow.innerHTML = ""; toast("Error al subir: " + e.message); }
  }

  fileInput.addEventListener("change", () => { const f = fileInput.files[0]; if (f) uploadFile(f); });
  ["dragenter", "dragover"].forEach((ev) => dropZone.addEventListener(ev, (e) => { e.preventDefault(); dropZone.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) => dropZone.addEventListener(ev, (e) => { e.preventDefault(); dropZone.classList.remove("drag"); }));
  dropZone.addEventListener("drop", (e) => { const f = e.dataTransfer.files && e.dataTransfer.files[0]; if (f) uploadFile(f); });
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  /* ---------- streaming ---------- */
  async function stream(url, body, onEvent) {
    const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!res.ok || !res.body) throw new Error("HTTP " + res.status);
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
        const line = chunk.split("\n").find((l) => l.startsWith("data:"));
        if (line) { try { onEvent(JSON.parse(line.slice(5).trim())); } catch (e) {} }
      }
    }
  }

  async function generateInto(payload, asst) {
    state.busy = true; sendBtn.disabled = true;
    asst.steps.innerHTML = ""; asst.content.innerHTML = "";
    let final = null, streamed = "", frame = false;
    const paint = () => {
      if (frame) return; frame = true;
      requestAnimationFrame(() => {
        frame = false;
        asst.content.innerHTML = mdToHtml(streamed) + '<span class="cursor"></span>';
        scroll();
      });
    };
    try {
      await stream("/api/position-paper", payload, (ev) => {
        if (ev.type === "step") renderStep(asst.steps, ev);
        else if (ev.type === "token") { streamed += ev.text; paint(); }
        else if (ev.type === "result") final = ev.data;
        else if (ev.type === "error") asst.steps.insertAdjacentHTML("beforeend", '<div class="step err"><span class="step-icon">✗</span>' + esc(ev.message) + "</div>");
      });
      if (final) {
        const md = final.markdown || streamed;
        asst.content.innerHTML = mdToHtml(md);
        asst.content.insertAdjacentHTML("beforeend", resultCard(final));
        bindResult(asst.content, md);
        topTitle.textContent = final.title || "Position paper";
        const id = "pp_" + Date.now();
        state.activeId = id;
        addHistory({ id, kind: final.kind || "paper", title: final.title || "Position paper", date: new Date().toISOString(), markdown: md, model: final.model, docs: final.docs, styp: final.styp, google: final.google, sources: final.sources, checks: final.checks });
        if (openToggle.checked && final.docs && final.docs.docx) openDoc(final.docs.docx, true);
      } else if (!streamed) {
        asst.steps.insertAdjacentHTML("beforeend", '<div class="error-box">El modelo no devolvió texto.</div>');
      }
    } catch (e) {
      asst.steps.insertAdjacentHTML("beforeend", '<div class="error-box">' + esc(String(e)) + "</div>");
    } finally {
      state.busy = false; sendBtn.disabled = false; scroll();
    }
  }

  async function send() {
    if (state.busy) return;
    const text = input.value.trim();
    if (!text && !state.spec) { input.focus(); return; }

    ensureChat();
    addUser(text || "Documento: " + (state.spec ? state.spec.name : ""));
    input.value = ""; autoResize(); updateCounter();

    const payload = {
      spec_text: text,
      spec_path: state.spec ? state.spec.path : null,
      model: modelSelect.value || undefined,
      kind: kindSelect ? kindSelect.value : "paper",
      web: webToggle.checked,
      open: openToggle.checked,
    };
    state.lastPayload = payload;
    clearAttachment();

    const asst = addAssistant();
    await generateInto(payload, asst);
  }

  async function regenerate(msgEl) {
    if (state.busy || !state.lastPayload) { toast("No hay nada que regenerar"); return; }
    const asst = { msg: msgEl, steps: msgEl.querySelector(".steps"), content: msgEl.querySelector(".content") };
    if (!asst.steps) { const a = addAssistant(); asst.steps = a.steps; asst.content = a.content; msgEl.remove(); }
    await generateInto(state.lastPayload, asst);
  }

  sendBtn.addEventListener("click", send);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } });

  function autoResize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 220) + "px"; }
  function updateCounter() { if (counter) counter.textContent = input.value.length; }
  input.addEventListener("input", () => { autoResize(); updateCounter(); });

  /* ---------- estado / modelos ---------- */
  function updateModelPill() {
    const m = state.models.find((x) => x.id === modelSelect.value);
    modelPill.textContent = m ? m.id + (m.context_length ? " · " + Math.round(m.context_length / 1024) + "k" : "") : (modelSelect.value || "modelo");
  }

  function fillModelSelect(models) {
    const local = models.filter((m) => !String(m.id).startsWith("or:"));
    const or = models.filter((m) => String(m.id).startsWith("or:"));
    const opt = (m) => '<option value="' + esc(m.id) + '">' + esc(m.id) + (m.context_length ? " · " + Math.round(m.context_length / 1024) + "k" : "") + "</option>";
    let html = "";
    if (local.length) html += '<optgroup label="Locales">' + local.map(opt).join("") + "</optgroup>";
    if (or.length) html += '<optgroup label="OpenRouter (gratis)">' + or.map(opt).join("") + "</optgroup>";
    modelSelect.innerHTML = html || '<option value="">sin modelos</option>';
    const saved = localStorage.getItem(STORE_MODEL);
    if (saved && models.some((m) => m.id === saved)) modelSelect.value = saved;
  }

  async function loadStatus() {
    try {
      const s = await (await fetch("/api/status")).json();
      state.status = s;
      const rows = [];
      const stypOk = s.styp && s.styp.status === "ok";
      rows.push('<div class="status-row"><span class="dot ' + (stypOk ? "ok" : "bad") + '"></span> styp ' + (stypOk ? "· " + (s.styp.notes_count || 0) + " notas" : "no disponible") + "</div>");
      const models = (s.model && s.model.data) || [];
      state.models = models;
      const nLocal = models.filter((m) => !String(m.id).startsWith("or:")).length;
      const nOr = models.length - nLocal;
      rows.push('<div class="status-row"><span class="dot ' + (models.length ? "ok" : "bad") + '"></span> ' + (models.length ? nLocal + " locales" + (nOr ? " · " + nOr + " gratis" : "") : "modelo no disponible") + "</div>");
      const g = s.google && s.google.emailAddress;
      rows.push('<div class="status-row"><span class="dot ' + (g ? "ok" : "bad") + '"></span> ' + (g ? esc(g) : "Google no conectado") + "</div>");
      statusList.innerHTML = rows.join("");

      fillModelSelect(models);
      updateModelPill();
      renderSysPanel(s);
    } catch (e) {
      statusList.innerHTML = '<div class="status-row"><span class="dot bad"></span> sin conexión</div>';
    }
  }

  modelSelect.addEventListener("change", () => { localStorage.setItem(STORE_MODEL, modelSelect.value); updateModelPill(); renderSysPanel(state.status || {}); });
  historyFilter.addEventListener("input", renderHistory);

  /* ---------- tema / navegación ---------- */
  function setTheme(t) { document.documentElement.dataset.theme = t; localStorage.setItem(STORE_THEME, t); }
  themeBtn.addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));

  function openSidebar() { sidebar.classList.add("open"); scrim.classList.add("show"); }
  function closeSidebar() { sidebar.classList.remove("open"); scrim.classList.remove("show"); }
  menuBtn.addEventListener("click", openSidebar);
  sideClose.addEventListener("click", closeSidebar);
  scrim.addEventListener("click", closeSidebar);

  $("#newChat").addEventListener("click", () => {
    clearChat(); renderWelcome(); topTitle.textContent = "Nuevo position paper";
    clearAttachment(); input.value = ""; autoResize(); updateCounter(); closeSidebar(); input.focus();
  });

  clearHistoryBtn.addEventListener("click", () => {
    if (!loadHistory().length) { toast("El historial ya está vacío"); return; }
    if (confirm("¿Borrar todo el historial local? Los archivos generados no se borran.")) {
      localStorage.removeItem(STORE_HISTORY); state.activeId = null; renderHistory(); toast("Historial borrado");
    }
  });

  /* ---------- inicio ---------- */
  setTheme(localStorage.getItem(STORE_THEME) || "dark");
  renderHistory();
  renderWelcome();
  loadStatus();
  autoResize();
  updateCounter();
})();
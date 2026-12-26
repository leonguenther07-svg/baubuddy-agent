"use strict";
// BauBuddy Web-App – Chat mit Streaming (SSE über fetch), Upload, Markdown-Rendering.
// Alle Inhalte werden per textContent eingefügt (kein innerHTML) – Schutz vor XSS.

const $ = (id) => document.getElementById(id);
const TOOL_LABELS = {
  list_documents: "Unterlagen auflisten",
  search_documents: "Vektorsuche",
  lookup_lv_position: "LV-Abfrage",
  get_schedule: "Bauzeitenplan",
  check_schedule_conflicts: "Terminkonflikte",
  list_open_points: "Offene Punkte",
};
let threadId = sessionStorage.getItem("baubuddy-thread") || null;
let busy = false;
let ctl = null;

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

// ---------------------------------------------------------------- Markdown (Teilmenge)
function inline(e, t) {
  t.split(/(\*\*[^*]+\*\*|`[^`]+`)/).forEach((p) => {
    if (/^\*\*[^*]+\*\*$/.test(p)) e.append(el("strong", p.slice(2, -2)));
    else if (/^`[^`]+`$/.test(p)) e.append(el("code", p.slice(1, -1)));
    else if (p) e.append(p);
  });
  return e;
}

function copyBtn(label, text) {
  const b = el("button", label, "copy");
  b.type = "button";
  b.onclick = async () => {
    try { await navigator.clipboard.writeText(text); b.textContent = "Kopiert"; }
    catch { b.textContent = "Kopieren nicht möglich"; }
  };
  return b;
}

function gantt(lines) {
  const day = (s) => (/^\d{4}-\d\d-\d\d$/.test(s) ? Date.parse(s) : NaN);
  const v = lines.map((l) => l.split(";").map((x) => x.trim()))
    .map((a) => ({ n: a[0], s: day(a[1]), e: day(a[2]) }))
    .filter((x) => x.e >= x.s);
  if (!v.length) return null;
  const min = Math.min(...v.map((x) => x.s));
  const span = Math.max(...v.map((x) => x.e)) + 864e5 - min;
  const de = (n) => new Date(n).toLocaleDateString("de-DE", { timeZone: "UTC", day: "2-digit", month: "2-digit", year: "2-digit" });
  const box = el("div", undefined, "scroll");
  v.forEach((x) => {
    const r = el("div", undefined, "g");
    const l = el("div", x.n);
    l.append(el("div", de(x.s) + " – " + de(x.e), "n"));
    const t = el("div", undefined, "track");
    const b = el("div", undefined, "bar");
    b.style.left = ((x.s - min) / span) * 100 + "%";
    b.style.width = ((x.e + 864e5 - x.s) / span) * 100 + "%";
    t.append(b); r.append(l, t); box.append(r);
  });
  return box;
}

/* Manche Antworten enthalten LaTeX ("$d = 30\text{ cm}$"); hier genügt normaler Text. */
function plainMath(t) {
  const signs = { times: "×", cdot: "·", le: "≤", leq: "≤", ge: "≥", geq: "≥", approx: "≈", pm: "±" };
  return t.replace(/\$([^$\n]{1,80})\$/g, (_, m) => m
    .replace(/\\(?:text|mathrm)\{([^}]*)\}/g, "$1")
    .replace(/\\([a-z]+)\s?/g, (all, name) => signs[name] ? signs[name] + " " : all)
    .replace(/\^\{?2\}?/g, "²").replace(/\^\{?3\}?/g, "³").replace(/_\{?(\w+)\}?/g, "$1").replace(/\\ /g, " ").replace(/\{,\}/g, ","));
}

function md(box, text) {
  text = plainMath(text);
  box.textContent = "";
  const L = text.split("\n");
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  let i = 0, list = null;
  while (i < L.length) {
    const l = L[i].trim();
    if (l.startsWith("```")) {
      const body = []; i++;
      while (i < L.length && !L[i].trim().startsWith("```")) body.push(L[i++]);
      const closed = i < L.length; i++; list = null;
      const g = l.includes("zeitplan") && closed && gantt(body);
      box.append(g || el("pre", body.join("\n")));
      continue;
    }
    const next = (L[i + 1] || "").trim();
    if (l.startsWith("|") && /^\|?[\s:|-]+$/.test(next) && next.includes("-")) {
      const rows = [cells(l)]; i += 2;
      while (i < L.length && L[i].trim().startsWith("|")) rows.push(cells(L[i++]));
      const w = el("div", undefined, "scroll"), t = el("table");
      rows.forEach((r, n) => { const tr = el("tr"); r.forEach((c) => tr.append(inline(el(n ? "td" : "th"), c))); t.append(tr); });
      w.append(t);
      box.append(w, copyBtn("Tabelle kopieren", rows.map((r) => r.join("\t").replace(/\*\*/g, "")).join("\n")));
      list = null; continue;
    }
    const li = /^(?:[-*•]|\d+\.)\s+(.*)/.exec(l);
    if (li) {
      const kind = /^\d/.test(l) ? "OL" : "UL";
      if (!list || list.tagName !== kind) { list = el(kind); if (kind === "OL") list.start = parseInt(l, 10); box.append(list); }
      list.append(inline(el("li"), li[1]));
    } else {
      list = null;
      const hd = /^#{1,4}\s+(.*)/.exec(l);
      if (hd) box.append(inline(el("h3"), hd[1]));
      else if (l) box.append(inline(el("p"), l));
    }
    i++;
  }
}

// ---------------------------------------------------------------- Chat
function bubble(text, user) {
  const d = el("div", undefined, "m" + (user ? " u" : ""));
  const body = el("div");
  if (user) body.textContent = text; else md(body, text);
  d.append(body);
  $("chat").append(d);
  $("chat").scrollTop = 1e9;
  return { root: d, body };
}

// ---------------------------------------------------------------- Bewertung
function showRating(s) {
  $("rating").textContent = s.count
    ? "Bewertung bisher: " + s.average.toLocaleString("de-DE") + " von 5 (" + s.count + ")" : "";
}

function stars(runId, question) {
  const box = el("div", undefined, "stars"), label = el("span", "War das hilfreich?", "n");
  box.setAttribute("role", "group"); box.setAttribute("aria-label", "Antwort bewerten");
  box.append(label);
  const buttons = [1, 2, 3, 4, 5].map((n) => {
    const b = el("button", "★"); b.type = "button";
    b.setAttribute("aria-label", n + " von 5 Sternen");
    b.onclick = async () => {
      buttons.forEach((x, i) => { x.classList.toggle("on", i < n); x.setAttribute("aria-pressed", i === n - 1); });
      try {
        const r = await fetch("/api/feedback", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ run_id: runId, stars: n, question }),
        });
        if (!r.ok) throw new Error("HTTP " + r.status);
        label.textContent = "Danke für die Bewertung"; showRating(await r.json());
      } catch { label.textContent = "Bewertung nicht gespeichert – bitte erneut versuchen"; }
    };
    box.append(b);
    return b;
  });
  return box;
}

function setStatus(t) { $("status").textContent = t || ""; }

async function ask(q) {
  if (busy || !q.trim()) return;
  busy = true; $("send").disabled = true; $("stop").hidden = false; setStatus("");
  bubble(q, true);
  const a = bubble("Suche in den Unterlagen …");
  const meta = el("div", undefined, "meta");
  a.root.append(meta);
  let text = "", tools = new Map();
  ctl = new AbortController();
  try {
    const res = await fetch("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q, thread_id: threadId }), signal: ctl.signal,
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const raw = buf.slice(0, idx); buf = buf.slice(idx + 2);
        if (!raw.startsWith("data: ")) continue;
        const ev = JSON.parse(raw.slice(6));
        if (ev.type === "token") { text += ev.text; md(a.body, text); }
        else if (ev.type === "reset") { text = ""; md(a.body, "Prüfe Unterlagen …"); }
        else if (ev.type === "replace") { text = ev.text; md(a.body, text); }
        else if (ev.type === "tool_start") {
          const t = el("span", "⏳ " + (TOOL_LABELS[ev.name] || ev.name), "tag run");
          t.title = JSON.stringify(ev.args);
          tools.set(ev.name + tools.size, t); meta.append(t);
        } else if (ev.type === "tool_end") {
          for (const t of tools.values()) {
            if (t.classList.contains("run") && t.textContent.endsWith(TOOL_LABELS[ev.name] || ev.name)) {
              t.className = "tag"; t.textContent = "✓ " + (TOOL_LABELS[ev.name] || ev.name); break;
            }
          }
        } else if (ev.type === "verification" && ev.data && ev.data.quotes) {
          const v = ev.data, ok = !v.unverified.length;
          meta.append(el("span", (ok ? "✓ " : "⚠ ") + v.verified + "/" + v.quotes + " Zitate wörtlich belegt", "tag " + (ok ? "ok" : "warn")));
          if (!ok) a.root.append(el("div", "Nicht wörtlich in den Unterlagen gefunden – bitte am Original prüfen: " + v.unverified.join(" | "), "warnbox"));
        } else if (ev.type === "verification" && ev.data && tools.size && !/keinen ausreichenden Beleg/.test(text)) {
          meta.append(el("span", "⚠ ohne wörtlichen Auszug – am Original prüfen", "tag warn"));
        } else if (ev.type === "done") {
          threadId = ev.thread_id; sessionStorage.setItem("baubuddy-thread", threadId);
          a.root.append(stars(ev.run_id, q));
        } else if (ev.type === "error") {
          md(a.body, ev.message);
        }
        $("chat").scrollTop = 1e9;
      }
    }
  } catch (e) {
    md(a.body, e.name === "AbortError" ? "Abgebrochen." : "Verbindung fehlgeschlagen: " + e.message);
  } finally {
    busy = false; $("send").disabled = false; $("stop").hidden = true; ctl = null;
  }
}

// ---------------------------------------------------------------- Unterlagen
const TYPE_LABELS = {
  leistungsverzeichnis: "Leistungsverzeichnis", bauzeitenplan: "Bauzeitenplan", protokoll: "Protokoll",
  plan: "Plan", baubeschreibung: "Baubeschreibung", sonstiges: "Sonstiges",
};

async function loadDocs() {
  const docs = await (await fetch("/api/documents")).json();
  $("count").textContent = docs.length ? docs.length + " Unterlage(n) geladen" : "Keine Unterlagen geladen";
  $("docs").textContent = "";
  showChips(docs);
  docs.forEach((d) => {
    const row = el("div", undefined, "doc");
    row.append(el("b", d.name), el("small", (TYPE_LABELS[d.doc_type] || d.doc_type) + " · " + d.sections + " Abschnitte"));
    const show = el("button", "Inhalt"), del = el("button", "Entfernen");
    show.type = del.type = "button";
    const pre = el("pre"); pre.hidden = true;
    show.onclick = async () => {
      if (pre.hidden && !pre.textContent) {
        const full = await (await fetch("/api/documents/" + encodeURIComponent(d.name))).json();
        pre.textContent = full.content.map((s) => "[" + s.location + "] " + s.text).join("\n");
      }
      pre.hidden = !pre.hidden;
    };
    del.onclick = async () => { await fetch("/api/documents/" + encodeURIComponent(d.name), { method: "DELETE" }); loadDocs(); };
    row.append(show, del, pre);
    $("docs").append(row);
  });
}

async function upload(files) {
  if (!files.length) return;
  setStatus("Lese " + files.length + " Datei(en) ein und erstelle Embeddings …");
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  try {
    const r = await (await fetch("/api/documents", { method: "POST", body: fd })).json();
    setStatus((r.added.length ? r.added.length + " Datei(en) geladen. " : "") + r.errors.join(" · "));
  } catch (e) { setStatus("Upload fehlgeschlagen: " + e.message); }
  loadDocs();
}

// ---------------------------------------------------------------- Navigation & Init
const VIEWS = { ask: "Assistent", files: "Unterlagen" };
function show(v) {
  for (const k in VIEWS) $(k).hidden = k !== v;
  $("title").textContent = VIEWS[v];
  [...$("nav").children].forEach((b) => b.setAttribute("aria-current", b.dataset.v === v));
}

$("nav").onclick = (e) => { if (e.target.dataset.v) show(e.target.dataset.v); };
$("f").onsubmit = (e) => { e.preventDefault(); const q = $("q").value; $("q").value = ""; ask(q); };
$("stop").onclick = () => ctl && ctl.abort();
$("file").onchange = (e) => { upload([...e.target.files]); e.target.value = ""; };
$("drop").ondragover = (e) => { e.preventDefault(); $("drop").classList.add("over"); };
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = (e) => { e.preventDefault(); $("drop").classList.remove("over"); upload([...e.dataTransfer.files]); };
document.querySelectorAll("[data-demo]").forEach((b) => {
  b.onclick = async () => {
    setStatus("Lade Beispielprojekt …");
    const r = await fetch("/api/demo?project=" + b.dataset.demo, { method: "POST" });
    setStatus(r.ok ? b.textContent + " geladen (frei erfundene Unterlagen)." : "Laden fehlgeschlagen.");
    $("newchat").click();
    loadDocs();
  };
});
$("newchat").onclick = () => {
  threadId = null; sessionStorage.removeItem("baubuddy-thread");
  $("chat").textContent = ""; bubble("Neuer Chat gestartet. Was möchtest du wissen?");
};

const CHIPS = {
  lindenweg: ["Betongüte Bodenplatte?", "Farbe der Fenster?", "Und innen?", "Welche Punkte sind noch offen?",
    "Wann ist das Mauerwerk EG fertig?", "Erstelle einen Zeitplan als Tabelle."],
  grundschule: ["Wie dick ist die Bodenplatte im EG?", "Welche Punkte sind noch offen?", "Bodenbelag Bücherei?",
    "Wann ist die Decke über Erdgeschoss fertig?", "Folgen der späten Fenstermontage?", "Was kostet der Aufzug?"],
};
function showChips(docs) {
  $("chips").textContent = "";
  CHIPS[docs.some((d) => d.name === "Raumbuch.xlsx") ? "grundschule" : "lindenweg"].forEach((t) => {
    const b = el("button", t); b.type = "button"; b.onclick = () => ask(t); $("chips").append(b);
  });
}

(async () => {
  show("ask");
  bubble("Hallo! Ich bin BauBuddy. Lade Pläne, Leistungsverzeichnis, Bauzeitenplan oder Protokolle hoch – oder das Beispielprojekt – und stell mir deine Frage.");
  try {
    const h = await (await fetch("/api/health")).json();
    $("mode").textContent = "KI-Agent: " + h.model;
    $("sideinfo").textContent = "LangGraph-Agent · Chroma-Vektor-DB (" + h.embeddings + ")" +
      (h.tracing ? " · LangSmith: " + h.langsmith_project : " · Tracing aus") +
      (h.llm_configured ? "" : " · ⚠ kein Sprachmodell konfiguriert");
    $("privacy").textContent = "Zum Beantworten werden relevante Textauszüge an " +
      (h.provider === "google" ? "Google (Gemini)" : "Claude") + " gesendet.";
    showRating(await (await fetch("/api/feedback")).json());
  } catch { $("mode").textContent = "Server nicht erreichbar"; }
  loadDocs();
})();

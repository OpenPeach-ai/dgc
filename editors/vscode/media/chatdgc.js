// ChatDGC's screen: one conversation, the way a chat app shows one. The extension host (src/chatdgc.ts)
// speaks to dgc serve; this page only draws what it is told and posts what the user does. Everything a
// person or a model wrote is text or rendered Markdown (DgcMarkdown: no HTML, inert links), never markup.
(() => {
  "use strict";
  const vscode = acquireVsCodeApi();
  // (What this page holds, a picture or a chart, is saved by the host, which knows how this editor saves a file.)
  window.DgcDownload?.connect((message) => vscode.postMessage(message));
  // A control's `title` shows as DGC's own label, inside the tab (media/shared/tip.js; Work's look, from main.css).
  window.DgcTip?.install({ look: "tip" });
  // Plugins' cards in a reply (MCP Apps, media/mcpApps.js): what one asks goes to the extension host from here.
  window.DgcMcpApps?.setup({ post: (message) => vscode.postMessage(message), surface: "chat" });
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; };
  const IMAGE_DATA = /^data:image\/(?:png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/;
  // ``cards``: a ```dgc-ui card is live only in the chat's own reply; anywhere else it stays code.
  const md = (text, cards = false) => (window.DgcMarkdown?.render ? window.DgcMarkdown.render(String(text || ""), { cards, previews: cards }) : null);
  // A link in a reply wears its site's favicon, as in Work, once dgc.linkFavicons says so (the `favicons` message); until
  // then, and with it off, no image loads from a link's site.
  window.DgcMarkdown?.setFavicons?.(false);
  // An icon that cannot load (the icon service unreachable, or nothing for that host) gives the link its bundled glyph
  // back: the one fallback Work's page and a Pip's chat use (media/mentions.js, "links").
  window.DgcMentions?.watchFavicons(document);
  // A link's preview card under the pointer, as in Work and a Pip's chat (media/shared/linkpreview.js).
  window.DgcLinkPreview?.connect((message) => vscode.postMessage(message));
  // Maths: the Markdown leaves each formula as TeX in a placeholder, and KaTeX (loaded the first
  // time one shows) draws it in the conversation. A copied reply is built afresh, so it carries the TeX as written.
  window.DgcMarkdown?.setMath?.(true);
  let katexAsked = false;
  function renderMath(root) {
    const waiting = root.querySelectorAll(".md-math:not([data-drawn])");
    if (!waiting.length) return;
    if (!window.katex) { loadKatex(); return; }
    for (const node of waiting) {
      node.dataset.drawn = "";
      try {
        window.katex.render(node.dataset.tex || "", node, { displayMode: node.classList.contains("md-math-display"), throwOnError: false,
                                                          output: "htmlAndMathml", strict: "ignore", trust: false, maxSize: 20, maxExpand: 500 });
      } catch { /* it stays as written */ }
    }
  }
  function loadKatex() {
    if (katexAsked) return;
    katexAsked = true;
    const js = document.body.dataset.katex, css = document.body.dataset.katexCss;
    if (!js) return;
    if (css) { const link = document.createElement("link"); link.rel = "stylesheet"; link.href = css; document.head.append(link); }
    const script = document.createElement("script");
    script.src = js;
    script.addEventListener("load", () => { const log = document.getElementById("cd-log"); if (log) renderMath(log); });
    document.head.append(script);
  }

  const log = $("cd-log"), scroller = $("cd-scroll"), input = $("cd-input"), send = $("cd-send"), stop = $("cd-stop");
  if (window.DgcComposer) stop.innerHTML = window.DgcComposer.STOP;   // a square inside a spinning arc, as in Work and a Pip's chat
  // The box holds marks (@plugins, @Outputs, @Pips, @files) where they were typed, so it is the same kind of box as
  // Work's, answering this page as the <textarea> it was written against (media/mentions.js).
  const M = window.DgcMentions;
  const field = M.box(input, {
    maxLength: Number(input.dataset.maxlength) || 0,
    edit: (change) => edit(change),
    pillOptions: (part) => markLook(part),
    removed: () => dropUnmarkedFiles(),
    holdsPaste: () => state.pending.some((item) => item.pasted === true),
    cleanedChanged: () => trayView(),
    // Pasted back, a mark this chat can still use is a mark again; any other is the words it was copied as.
    pasteBack: (part) => {
      if (part.kind === "plugin") return mentionData.plugins.some((row) => row.id === part.identity);
      if (part.kind === "artifact") return !!artifactsOffer;
      if (part.kind === "pip") return M.PIP_TYPES.includes(part.pipType);
      if (part.kind === "file" && part.identity && state.pending.length < MAX_PENDING) {
        fileMarkPending(part.identity, part.label);
        return true;
      }
      return false;
    },
  });
  // What a paste was cleaned of is a pill on the bar above the box (ui-09: it was a row of its own there); its words
  // wait here, out of sight, until the pill opens them.
  if (field.note) $("cd-tray-home").append(field.note);
  document.addEventListener("click", (event) => {
    const button = event.target?.closest?.("button.genui-send");
    if (!button || !button.closest("#cd-log .cd-msg.cd-assistant")) return;
    const prompt = String(button.dataset.genuiSend || "").slice(0, 500);
    if (prompt) sendText(prompt);
  });
  // A formula drawn as soon as its reply is (or streams) on screen.
  let mathFrame = 0;
  new MutationObserver(() => { if (!mathFrame) mathFrame = requestAnimationFrame(() => { mathFrame = 0; renderMath(log); }); })
    .observe(log, { childList: true, subtree: true });
  const modelPick = $("cd-model"), thinkingPick = $("cd-thinking"), notice = $("cd-notice");
  // Web search is always there: the model looks things up whenever an answer depends on it, so the box
  // has no switch for it (reported 2026-10-18: "it anyway uses web, so let's not confuse users"). Settings -> Web
  // search -> Search in ChatDGC turns it off for every chat.
  const searchMode = () => "auto";
  // modelCaps: what each connection's provider says its models can do ("" the host DGC is on): id -> {model: {thinks,
  // images, tools}} (src/modelcaps.ts), the picker's marks.
  const state = { fallback: "", fallbackOn: null, fallbackOffered: false, cliFacts: {}, host: null, modelCaps: new Map(),
                  conversation: null, messages: [], earlier: 0, busy: false, maxAttachments: 10, replyId: "", models: [], defaultModel: "", modelProfiles: [], providerModels: {}, providerErrors: {}, menuProvider: "", menuProviders: false, windows: [], breakdown: null,
                  model: "", thinking: "", opened: false, unavailable: "", searching: {}, pending: [], editing: "",
                  context: null, compacting: false, editingSummary: false, picks: {},
                  research: false, planAsked: false, countdowns: {}, lastSent: null, forgotten: new Set(), planEditing: "", steerDraft: "", open: new Set(),
                  projects: [], projectChats: null, projectChatsAsked: "", cardBusy: Object.create(null), cardEdit: Object.create(null), draftEdit: {}, outline: null,
                  elsewhere: null, output: "auto", folderOn: false, folder: "", folderBusy: false, briefing: false };
  // Another window's DGC writes to this chat (Open here there, or it was open there first): it shows as last saved,
  // read-only, with Open here, as Work's session does. {state: "elsewhere" | "moved", conversation}.
  const readOnly = () => !!state.elsewhere && state.elsewhere.conversation === (state.conversation?.id || state.elsewhere.conversation);
  /** A control that would change this chat (send, answer, edit, retry, a card's choice, a widget's delete…): off while
   *  the chat is read-only. Copy, read aloud, opening links, files and widgets are not marked: they stay usable. */
  const changes = (node) => { node.dataset.changes = "1"; return node; };
  /** Every control that would change the chat, held off while it is read-only: disabled (out of the tab order, and
   *  aria-disabled said too) in the page's muted look; a field you typed in stays readable, read-only. Released, each
   *  is as it was, and controls() and a redraw work out the rest again. */
  function holdChanges(root, locked) {
    for (const node of root.querySelectorAll(locked ? "[data-changes], [data-while-idle]" : '[data-held="1"]')) {
      const text = node.tagName === "TEXTAREA" || (node.tagName === "INPUT" && !["radio", "checkbox"].includes(node.type));
      if (locked) {
        if (node.dataset.held !== "1") { node.dataset.held = "1"; node.dataset.heldWas = (text ? node.readOnly : node.disabled) ? "1" : ""; }
        if (text) node.readOnly = true; else node.disabled = true;
        node.setAttribute("aria-disabled", "true");
      } else {
        if (text) node.readOnly = node.dataset.heldWas === "1"; else node.disabled = node.dataset.heldWas === "1";
        node.removeAttribute("aria-disabled");
        delete node.dataset.held; delete node.dataset.heldWas;
      }
    }
  }
  const PASTE_AS_FILE = 5000;          // characters: a longer paste becomes an attachment, as in the coding chat
  const IMAGE_SIDE = 2048;             // a pasted image is scaled to this, so it fits one frame
  const KIND_ICON = { image: "file-media", document: "file-text", text: "file-text", file: "file" };
  // How much the model thinks first: what each level is called, and what it costs, as the dial says it.
  const LEVELS = [["off", "Off", "Answers right away"], ["low", "Low", "Thinks briefly first"], ["medium", "Medium", "Thinks it through"],
                  ["high", "High", "Thinks hard: slower, more careful"], ["xhigh", "Extra high", "Thinks longest: slowest, most careful"]];

  // ---- scrolling: follow the reply while the reader is at the bottom
  let pinned = true;
  // Reading back without losing the end, as in Work (media/main.js renderToLatest) and a Pip's chat: Latest shows only
  // while you are away from the end (Work's 60px), says New once something arrived that you haven't seen, and a click
  // goes to the end and puts the keyboard back in the box.
  const toLatest = $("cd-to-latest"), LATEST_AWAY_PX = 60;
  let unread = false;
  function paintLatest() {
    if (!toLatest) return;
    const away = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight >= LATEST_AWAY_PX && !document.body.classList.contains("cd-blank");
    if (!away) unread = false;
    toLatest.hidden = !away;
    toLatest.classList.toggle("unread", away && unread);
    $("cd-to-latest-label").textContent = away && unread ? "New" : "Latest";
    const title = away && unread ? "ChatDGC has written more since you scrolled up. Jump to it" : "Jump to the newest message";
    toLatest.title = title; toLatest.setAttribute("aria-label", title);
  }
  /** Something new was written at the end: if you're reading back, the pill says so. */
  const noteNew = () => { if (!pinned) unread = true; };
  // Following stops as soon as the reader moves up, by any amount. A smooth scroll (the wheel's, a link's) moves a few
  // pixels in its first frame, still "at the bottom", and the reply's next part pulled the reader back to the end: a
  // deep research run sends a part every moment while it writes and checks, so its report couldn't be scrolled up
  // (0.52.5). At the bottom and not going up, it follows again; a page grown shorter under a reader at its very end
  // (the browser moves them up to the new end) still follows.
  // The scroll event of following itself comes a frame later and decides nothing: a wheel turned up in between
  // would otherwise be undone by it (a reply streaming follows every frame, so that frame is nearly always there).
  let lastTop = scroller.scrollTop, followedTo = null;
  scroller.addEventListener("scroll", () => {
    const top = scroller.scrollTop, away = scroller.scrollHeight - top - scroller.clientHeight;
    const own = followedTo !== null && Math.abs(top - followedTo) < 1;
    followedTo = null;
    if (own) { /* following's own move */ }
    else if (top < lastTop - 1 && away > 2) pinned = false;
    else if (away < 48) pinned = true;
    lastTop = top;
    paintLatest();
  });
  // The wheel and the keys say "up" before the browser's smooth scroll takes its first step: a part drawn in between
  // would set the place and so cancel that scroll.
  scroller.addEventListener("wheel", (e) => { if (e.deltaY < 0) pinned = false; }, { passive: true });
  scroller.addEventListener("keydown", (e) => {
    if (["PageUp", "ArrowUp", "Home"].includes(e.key) && !e.target.closest?.("input, textarea, [contenteditable]")) pinned = false;
  });
  // Already at the end: the place isn't set at all (setting it, even to where it is, cancels a smooth scroll the
  // reader has begun).
  const follow = () => {
    if (pinned && scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight > 0.5) {
      scroller.scrollTop = scroller.scrollHeight;
      followedTo = scroller.scrollTop;
    }
    paintLatest();
  };
  if (toLatest) toLatest.addEventListener("click", () => { pinned = true; unread = false; scroller.scrollTop = scroller.scrollHeight; paintLatest(); input.focus(); });
  if (typeof ResizeObserver === "function") new ResizeObserver(() => paintLatest()).observe(scroller);
  // An open thinking box scrolls on its own (wheel, trackpad, or the keys once it has focus), and follows its words
  // while it's at its end. Moved off its end by the reader, it stays where they put it, and so does the chat: the
  // reply going on below doesn't pull what they're reading away. At its end, the wheel goes on to the chat as usual.
  const atEnd = (box) => box.scrollHeight - box.clientHeight - box.scrollTop < 4;
  log.addEventListener("scroll", (e) => {
    if (e.target instanceof HTMLElement && e.target.classList.contains("cd-thought") && !atEnd(e.target)) pinned = false;
  }, true);

  // ---- messages
  const hostOf = (url) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; } };
  // ---- sources: only at the end of a reply, as a user asked (2026-10-18): "mid-response source chips make it
  // difficult to read the responses". The words read as prose; a reply that used the web ends with its sources
  // (favicons and "Sources · N"), which open beside the chat. A favicon comes from Google's icon service, asked about
  // the origin only, as Work's panel does; with dgc.linkFavicons off (or when one fails) it's a globe, and nothing is asked.
  let favicons = false;
  const siteOf = (url) => hostOf(url).replace(/^www\./, "");
  function faviconNode(url) {
    const box = el("span", "cd-fav");
    const src = favicons ? window.DgcMarkdown?.faviconUrl?.(url) : "";
    if (!src) { box.append(icon("globe")); return box; }
    const img = el("img");
    img.alt = ""; img.width = img.height = 16; img.decoding = "async"; img.referrerPolicy = "no-referrer"; img.src = src;
    img.addEventListener("error", () => img.replaceWith(icon("globe")));
    box.append(img);
    return box;
  }
  // The model cites as it writes ("…in 1961 [2]."): the marks stay in the reply as kept, so its sources can say which
  // were cited, but they are taken out of what's read, with the space before them, and out of what's copied. A group
  // ("[1][3]", "[2, 4]") goes when any number in it is one of the reply's sources; a number in brackets in a reply
  // with no sources, or one that names none ("array[0]"), is the reply's own and stays. Never inside code.
  const CITE_MARKS = /([ \t ]*)(\[\d{1,3}(?:\s*,\s*\d{1,3})*\](?:[ \t ]*\[\d{1,3}(?:\s*,\s*\d{1,3})*\])*)([ \t ]*)/g;
  const knownSources = (sources) => new Set((Array.isArray(sources) ? sources : []).map((x) => String(x?.n)));
  const namesSource = (marks, known) => (marks.match(/\d{1,3}/g) || []).some((n) => known.has(n));
  /** What takes a mark's place, from the words on either side of it in its paragraph: nothing at the start or the end,
   *  or before punctuation ("Paris [1]." -> "Paris."); else one space where there was space ("Paris [1] and"). */
  function citeGap(before, after, spaced) {
    if (!before.trim() || !after.trim() || /^[.,;:!?)\]}”’"'…%]/.test(after)) return "";
    return spaced || (/\w$/.test(before) && /^\w/.test(after)) ? " " : "";
  }
  /** A table's columns with words in a body cell. */
  function filledColumns(table) {
    const out = new Set();
    for (const row of [...table.rows].slice(1)) [...row.cells].forEach((cell, i) => { if (cell.textContent.trim()) out.add(i); });
    return out;
  }
  /** A column that held only citation marks ("Source basis") is empty once they go (a Reel take, 1 Dec): it goes too. */
  function dropEmptiedColumns(tables) {
    for (const { table, had } of tables) {
      const now = filledColumns(table), gone = [...had].filter((i) => !now.has(i)).sort((a, b) => b - a);
      for (const i of gone) for (const row of table.rows) row.cells[i]?.remove();
    }
  }
  /** The marks out of a rendered reply: text outside code, links and maths, judged within its paragraph. */
  function uncite(node, sources) {
    const known = knownSources(sources);
    if (!known.size) return;
    const tables = [...node.querySelectorAll("table")].map((table) => ({ table, had: filledColumns(table) }));
    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT, { acceptNode: (t) =>
      t.parentElement?.closest("pre, code, .md-link, .md-math") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
    const texts = [];
    for (let t = walker.nextNode(); t; t = walker.nextNode()) if (/\[\d/.test(t.nodeValue)) texts.push(t);
    const range = document.createRange();
    for (const t of texts) {
      const block = t.parentElement.closest("p, li, td, th, h1, h2, h3, h4, h5, h6, blockquote, dt, dd") || node;
      const found = [...t.nodeValue.matchAll(CITE_MARKS)].filter((m) => namesSource(m[2], known));
      for (const m of found.reverse()) {           // from the last, so each one's place is still where it was found
        range.setStart(block, 0); range.setEnd(t, m.index);
        const before = range.toString();
        range.setStart(t, m.index + m[0].length); range.setEnd(block, block.childNodes.length);
        t.replaceData(m.index, m[0].length, citeGap(before, range.toString(), !!(m[1] || m[3])));
      }
    }
    dropEmptiedColumns(tables);
  }
  /** The same, for a reply's Markdown as written (a report's Copy): outside code fences and code spans, by the line. */
  function uncitedText(text, sources) {
    const words = String(text || ""), known = knownSources(sources);
    if (!known.size) return words;
    const code = [...words.matchAll(/```[\s\S]*?(?:```|$)|`[^`\n]*`/g)].map((m) => [m.index, m.index + m[0].length]);
    return withoutEmptiedColumns(words, words.replace(CITE_MARKS, (all, pre, marks, post, at) => {
      if (!namesSource(marks, known) || code.some(([from, to]) => at < to && at + all.length > from)) return all;
      const before = words.slice(words.lastIndexOf("\n", at - 1) + 1, at), after = words.slice(at + all.length).split("\n")[0];
      return citeGap(before, after, !!(pre || post));
    }));
  }
  /** A Markdown table row's cells (the outer pipes off; an escaped \| stays in its cell). */
  const rowCells = (line) => line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "").split(/(?<!\\)\|/);
  /** uncitedText's tables as dropEmptiedColumns leaves them on screen: a column the marks alone filled goes. The two
   *  texts have the same lines (a mark never spans one). */
  function withoutEmptiedColumns(before, after) {
    const was = before.split("\n"), now = after.split("\n");
    if (was.length !== now.length) return after;
    const isRow = (line) => /^\s*\|/.test(line), isRule = (line) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line);
    for (let i = 0; i < now.length; i++) {
      if (!isRow(now[i]) || !isRule(now[i + 1] || "")) continue;
      let end = i + 2;
      while (end < now.length && isRow(now[end])) end++;
      const filled = (lines) => { const out = new Set(); for (const line of lines) rowCells(line).forEach((c, k) => { if (c.trim()) out.add(k); }); return out; };
      const had = filled(was.slice(i + 2, end)), has = filled(now.slice(i + 2, end));
      const gone = new Set([...had].filter((k) => !has.has(k)));
      if (gone.size) for (let j = i; j < end; j++) now[j] = "| " + rowCells(now[j]).filter((_, k) => !gone.has(k)).map((c) => c.trim()).join(" | ") + " |";
      i = end - 1;
    }
    return now.join("\n");
  }
  /** One source as a card row: its favicon and site, its title (opens the page), and what the page says. */
  function sourceRow(source, tag = "li") {
    const row = el(tag, "cd-source");
    const top = el("div", "cd-source-site");
    top.append(faviconNode(source.url), el("span", "", siteOf(source.url)));
    const open = el("button", "cd-source-open", source.title || source.url);
    open.type = "button"; open.dataset.url = source.url; open.title = source.url;
    row.append(top, open);
    if (source.snippet) row.append(el("p", "cd-source-snippet", source.snippet));
    return row;
  }
  // Links in the Sources panel and the reader: they live outside the conversation.
  document.addEventListener("click", (e) => {
    const open = e.target.closest?.(".cd-panel [data-url], .cd-reader [data-url]");
    if (open) vscode.postMessage({ type: "openLink", target: open.dataset.url || "" });
  });
  function body(message, drafts, cards = message.role === "assistant") {
    const node = el("div", "text cd-body");
    const html = md(message.text, cards);
    if (html === null) node.textContent = message.text || ""; else node.innerHTML = html;
    uncite(node, message.sources);
    if (drafts) { draftBlocks(node, message, drafts.live); chartBlocks(node, drafts.live); widgetBlocks(node, message, drafts.live); }
    return node;
  }

  /** The queries a reply ran on the chat's spreadsheets ("View analysis"): each SQL and what it returned. */
  function analysisNode(message) {
    const queries = Array.isArray(message.queries) ? message.queries.filter((q) => q && typeof q.sql === "string") : [];
    if (!queries.length) return null;
    const box = el("details", "cd-analysis");
    if (state.open.has(`analysis:${message.id}`)) box.open = true;
    box.addEventListener("toggle", () => { if (box.open) state.open.add(`analysis:${message.id}`); else state.open.delete(`analysis:${message.id}`); });
    const summary = el("summary", "cd-analysis-summary");
    summary.append(icon("table"), el("span", "", `Analyzed the data \u00b7 ${queries.length} ${queries.length === 1 ? "query" : "queries"}`));
    box.append(summary);
    for (const q of queries) {
      const item = el("div", "cd-analysis-item");
      const code = el("pre", "cd-analysis-sql");
      code.textContent = q.sql;
      item.append(code);
      if (q.error) item.append(el("div", "cd-analysis-error", q.error));
      else if (Array.isArray(q.columns) && Array.isArray(q.rows)) {
        const table = el("table", "cd-analysis-table"), head = el("tr");
        for (const c of q.columns) head.append(el("th", "", String(c)));
        table.append(head);
        for (const row of q.rows.slice(0, 20)) {
          const tr = el("tr");
          for (const v of Array.isArray(row) ? row : []) tr.append(el("td", typeof v === "number" ? "num" : "", v === null ? "" : String(v)));
          table.append(tr);
        }
        item.append(table);
        const count = Number(q.count) || 0;
        if (q.more || count > 20) item.append(el("div", "cd-analysis-more", q.more ? `More than ${count} rows; the first 20 shown.` : `${count} rows; the first 20 shown.`));
      }
      box.append(item);
    }
    return box;
  }

  // ---- interactive answers: a widget, one self-contained HTML page, in a tab of its own beside the chat
  // (VS Code runs nothing in a frame inside this page, and this page runs only its own code). The card says what it
  // is, opens it, and shows its page.
  const hashOf = (text) => { let h = 5381; for (let i = 0; i < text.length; i++) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0; return h.toString(36); };
  function widgetTitle(html) {
    const m = /<title>([^<]{1,80})<\/title>/i.exec(html) || /<h[1-3][^>]*>([^<]{1,80})</i.exec(html);
    return (m?.[1] || "Interactive").replace(/\s+/g, " ").trim();
  }
  // The palette each chat's and each widget's mark wears: the host keeps them (src/dock.ts) and says every one in
  // "dock"; one with none yet is given it here and the host is asked to keep it (media/shared/marks.js `keeper`).
  const chatMarks = window.DgcMarks?.keeper((message) => vscode.postMessage(message)) || null;
  /** A widget's Folio in its holder (data-folio: the widget's id, or its card's ref while it has none). */
  function paintFolio(holder) {
    const M = window.DgcMarks, id = holder.dataset.folio || "";
    if (!M) { if (!holder.firstChild) holder.append(icon("play-circle")); return; }
    const html = /^wg_[a-f0-9]{16}$/.test(id) && chatMarks ? chatMarks.mark("widget", id) : M.of("widget", M.fallback("widget", id));
    if (holder.dataset.drawn !== html) { holder.dataset.drawn = html; holder.innerHTML = html; }
  }
  function widgetBlocks(node, message, live) {
    for (const pre of node.querySelectorAll('pre.code[data-language="widget"]')) {
      const html = decodeURIComponent(pre.querySelector(".copy[data-c]")?.dataset.c || "").replace(/\n$/, "");
      pre.replaceWith(live ? el("div", "cd-chart-pending", "Building an interactive answer…")
                           : widgetCard(message, html, { ref: `${message.id}:${hashOf(html)}`, title: widgetTitle(html), code: pre }));
    }
  }
  function widgetCard(message, html, { ref, title, id = "", code: pre, removed = false }) {
    // Laid out as a file or canvas card is: what it is, then Show code and Open; its page below when shown.
    const box = el("div", "cd-widget");
    box.dataset.ref = ref;
    const row = el("div", "cd-file cd-widget-card");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", `Interactive: ${title}`);
    // Its Folio, in the palette the widget wears (a stored widget keeps one, by its id; a block with no id yet takes
    // the one its page gives it): the same in the chat's Widgets list, the Library, its tab and the dock.
    const mark = el("span", "cd-file-badge cd-widget-badge");
    mark.dataset.folio = id || ref;
    paintFolio(mark);
    if (removed) {
      // Deleted from the Library: its name stays, as a deleted file's does; nothing to open or show.
      row.dataset.removed = "";
      const gone = el("div", "cd-file-words");
      gone.append(el("strong", "cd-file-name cd-widget-title", title), el("small", "cd-file-meta cd-widget-note", "Deleted from your Library"));
      row.append(mark, gone);
      box.append(row);
      return box;
    }
    const words = el("div", "cd-file-words");
    words.append(el("strong", "cd-file-name cd-widget-title", title),
                 el("small", "cd-file-meta cd-widget-note", "Interactive \u00b7 opens in a tab beside the chat, with no network and nothing from your chats or VS Code"));
    const buttons = el("div", "cd-file-actions");
    const codeShown = state.open.has(`widgetcode:${ref}`);
    const show = el("button", "cd-chart-tool", codeShown ? "Hide code" : "Show code");
    show.type = "button";
    show.addEventListener("click", () => {
      if (state.open.has(`widgetcode:${ref}`)) state.open.delete(`widgetcode:${ref}`); else state.open.add(`widgetcode:${ref}`);
      update(message.id);
    });
    const open = el("button", "cd-continue cd-widget-open", "Open");
    open.type = "button";
    open.addEventListener("click", () => vscode.postMessage({ type: "widgetOpen", ...(id ? { id } : {}), html, title }));
    buttons.append(show, open);
    row.append(mark, words, buttons);
    box.append(row);
    if (codeShown) {
      if (pre) box.append(pre.cloneNode(true));
      else { const code = el("pre", "code"); code.append(el("code", "", html)); box.append(code); }
    }
    return box;
  }

  // ---- interactive charts: a ```chart block of JSON, drawn by chart.js
  function chartBlocks(node, live) {
    if (!window.DgcChart) return;
    for (const pre of node.querySelectorAll('pre.code[data-language="chart"]')) {
      let spec = null;
      try { spec = JSON.parse(decodeURIComponent(pre.querySelector(".copy[data-c]")?.dataset.c || "")); } catch { spec = null; }
      const chart = spec && window.DgcChart.render(spec, {
        copy: (text) => vscode.postMessage({ type: "copy", text }),
        // A chart as a PNG: this page saves it on the person's computer (media/shared/download.js).
        save: (name, data, from) => (data && window.DgcDownload ? window.DgcDownload.here(from || document.activeElement, { name: /\.png$/i.test(name || "") ? name : `${name || "chart"}.png`, data, mime: "image/png" })
          : data ? vscode.postMessage({ type: "saveImage", name, data }) : showNotice("The chart couldn't be made into an image.", "info")),
      });
      if (chart) pre.replaceWith(chart);
      else if (live) pre.replaceWith(el("div", "cd-chart-pending", "Drawing a chart…"));   // its JSON is still coming
    }
  }

  // ---- writing blocks: a draft the user will send as it is, which the model writes in an ```email or
  // ```draft block. It reads as the email it is, with Copy (plain text), Open in mail app, and Edit in place.
  const DRAFT_KINDS = ["email", "draft"];
  /** A rendered fence that is a draft: its kind and words. The label may sit on the line after the backticks. */
  function draftOf(pre) {
    const words = decodeURIComponent(pre.querySelector(".copy[data-c]")?.dataset.c || "").replace(/\n$/, "");
    const kind = String(pre.dataset.language || "").toLowerCase();
    if (DRAFT_KINDS.includes(kind)) return { kind, words };
    const [first, ...rest] = words.split("\n");
    if (kind === "text" && DRAFT_KINDS.includes(first.trim().toLowerCase())) return { kind: first.trim().toLowerCase(), words: rest.join("\n") };
    return null;
  }
  function parseDraft(kind, words) {
    const lines = String(words || "").replace(/\r\n/g, "\n").replace(/\n+$/, "").split("\n");
    const head = {};
    let i = 0;
    if (kind === "email") {
      for (; i < lines.length; i++) {
        const m = /^(to|cc|bcc|subject)\s*:\s*(.*)$/i.exec(lines[i]);
        if (!m) break;
        head[m[1].toLowerCase()] = m[2].trim();
      }
      while (i < lines.length && !lines[i].trim()) i++;
    }
    return { to: head.to || "", cc: head.cc || "", bcc: head.bcc || "", subject: head.subject || "", body: lines.slice(i).join("\n") };
  }
  /** Back to the block's words, for an edit: an email's headers, a blank line, its body. */
  function draftWords(kind, d) {
    if (kind !== "email") return d.body;
    return [d.to && `To: ${d.to}`, d.cc && `Cc: ${d.cc}`, d.bcc && `Bcc: ${d.bcc}`, `Subject: ${d.subject}`].filter(Boolean).join("\n")
      + "\n\n" + d.body;
  }
  /** What goes on the clipboard or into a mail app: no ** or __ or heading marks, if the model left any. */
  const plainDraft = (text) => String(text || "").replace(/\*\*(.+?)\*\*/g, "$1").replace(/__(.+?)__/g, "$1").replace(/^#{1,6} +/gm, "");
  function draftBlocks(node, message, live) {
    for (const pre of node.querySelectorAll("pre.code")) {
      const found = draftOf(pre);
      if (found) pre.replaceWith(draftBlock(message, found.kind, found.words, live));
    }
  }
  function draftBlock(message, kind, words, live) {
    const d = parseDraft(kind, words);
    const key = `${message.id}\u0000${words}`;
    const editing = state.draftEdit[key];
    const box = el("div", "cd-draft");
    box.dataset.kind = kind;
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", kind === "email" ? `Email draft${d.subject ? `: ${d.subject}` : ""}` : "Draft");
    const head = el("div", "cd-draft-head");
    head.append(icon(kind === "email" ? "mail" : "edit"), el("span", "cd-draft-kind", kind === "email" ? "Email" : "Draft"));
    const tools = el("div", "cd-draft-tools");
    const tool = (glyph, label, onClick) => {
      const b = el("button", "cd-draft-tool");
      b.type = "button"; b.title = label;
      b.append(icon(glyph), el("span", "", label));
      b.addEventListener("click", onClick);
      return b;
    };
    if (!editing) {
      tools.append(tool("copy", "Copy", () => vscode.postMessage({ type: "copy", text: plainDraft(d.body) })));
      if (kind === "email") {
        tools.append(tool("mail", "Open in mail app", () => vscode.postMessage({ type: "openMail", to: d.to, cc: d.cc, bcc: d.bcc,
                                                                                 subject: plainDraft(d.subject), body: plainDraft(d.body) })));
      }
      if (!live && !message.partial) {
        tools.append(changes(tool("edit", "Edit", () => {
          state.draftEdit[key] = { ...d, subject: plainDraft(d.subject), body: plainDraft(d.body) };   // as it reads
          update(message.id);
        })));
      }
    }
    head.append(tools);
    box.append(head);
    if (kind === "email" && (d.to || d.cc)) box.append(el("div", "cd-draft-to", [d.to && `To: ${d.to}`, d.cc && `Cc: ${d.cc}`].filter(Boolean).join(" \u00b7 ")));
    if (editing) {
      const form = el("div", "cd-draft-form");
      const id = `cd-draft-${message.id}-${box.dataset.kind}-${Math.abs([...words].reduce((h, c) => (h * 31 + c.charCodeAt(0)) | 0, 7))}`;
      if (kind === "email") {
        const label = el("label", "cd-field-label", "Subject");
        const subject = el("input", "cd-field cd-draft-subject-input");
        subject.id = `${id}-subject`; label.htmlFor = subject.id; subject.value = editing.subject; subject.dataset.keep = subject.id;
        subject.addEventListener("input", () => { editing.subject = subject.value; });
        form.append(label, changes(subject));
      }
      const label = el("label", "cd-field-label", kind === "email" ? "Message" : "Draft");
      const text = el("textarea", "cd-field cd-draft-text");
      text.id = `${id}-body`; label.htmlFor = text.id; text.value = editing.body; text.dataset.keep = text.id;
      text.rows = Math.min(18, Math.max(4, editing.body.split("\n").length + 1));
      text.addEventListener("input", () => { editing.body = text.value; });
      const buttons = el("div", "cd-draft-buttons");
      const save = changes(el("button", "cd-continue", editing.saving ? "Saving…" : "Save"));
      save.type = "button"; save.disabled = !!editing.saving;
      save.addEventListener("click", () => {
        if (!editing.body.trim()) { showNotice("A draft can't be empty.", "info"); return; }
        editing.saving = true; update(message.id);
        vscode.postMessage({ type: "draftEdit", messageId: message.id, original: words, text: draftWords(kind, editing) });
      });
      const cancel = el("button", "cd-edit-cancel", "Cancel");
      cancel.type = "button"; cancel.disabled = !!editing.saving;
      cancel.addEventListener("click", () => { delete state.draftEdit[key]; update(message.id); });
      buttons.append(save, cancel);
      form.append(label, changes(text), buttons);
      box.append(form);
    } else {
      if (kind === "email" && d.subject) box.append(el("div", "cd-draft-subject", plainDraft(d.subject)));
      box.append(el("div", "cd-draft-body", plainDraft(d.body)));
    }
    return box;
  }
  /** Plugin logos for "Used [logo] Aave", by plugin id: the host reads each once (a data: URI; "" when it has none). */
  const PLUGIN_ID = /^[a-z0-9][a-z0-9-]{0,63}$/;
  const pluginLogos = new Map(), pluginLogosAsked = new Set();
  let logosWanted = [];
  function wantLogo(id) {
    if (pluginLogos.has(id) || pluginLogosAsked.has(id)) return;
    pluginLogosAsked.add(id);
    if (!logosWanted.length) setTimeout(() => {
      const plugins = logosWanted; logosWanted = [];
      for (let i = 0; i < plugins.length; i += 16) vscode.postMessage({ type: "pluginLogos", plugins: plugins.slice(i, i + 16) });
    }, 0);
    logosWanted.push(id);
  }
  function logoImage(src) { const img = document.createElement("img"); img.alt = ""; img.src = src; return img; }
  /** The plugins a reply read from ("Used [logo] Aave"), each by name: what came from a plugin
   *  did. A logo not here yet shows a plug until the host sends it; a bare name (an earlier build's) keeps the plug. */
  function pluginsNote(message) {
    const used = (Array.isArray(message.plugins) ? message.plugins : [])
      .map((p) => typeof p === "string" ? { plugin: "", name: p } : p)
      .filter((p) => p && typeof p.name === "string" && p.name && typeof p.plugin === "string").slice(0, 8);
    if (!used.length) return null;
    const line = el("div", "cd-plugins-used");
    line.append(el("span", "", "Used"));
    used.forEach((p, i) => {
      const mark = el("span", "cd-plugin-mark");
      if (PLUGIN_ID.test(p.plugin)) { mark.dataset.pluginMark = p.plugin; wantLogo(p.plugin); }
      const src = pluginLogos.get(p.plugin);
      mark.append(src ? logoImage(src) : icon("plug"));
      const chip = el("span", "cd-plugin");
      chip.append(mark, el("span", "", p.name + (i < used.length - 1 ? "," : "")));
      line.append(" ", chip);         // a space a flex row doesn't draw, for its words (copied, read aloud)
    });
    line.title = used.length === 1 ? "This reply used this plugin" : "This reply used these plugins";
    return line;
  }
  /** What a reply saved to (or deleted from) the user's memory, each with Forget, and the way to all of it. */
  function memoryNote(message) {
    const ops = Array.isArray(message.memory) ? message.memory.filter((op) => op && typeof op.text === "string") : [];
    if (!ops.length) return null;
    const box = el("div", "cd-memory");
    for (const op of ops) {
      const gone = op.op === "forgot" || state.forgotten.has(op.id);
      const row = el("div", "cd-memory-row");
      row.append(icon(op.op === "forgot" ? "trash" : gone ? "circle-slash" : "bookmark"),
                 el("span", "cd-memory-text", `${op.op === "forgot" ? "Forgot" : gone ? "Forgotten" : "Remembered"}: ${op.text}`));
      if (op.op === "saved" && !gone) {
        const forget = el("button", "cd-memory-forget", "Forget");
        forget.type = "button"; forget.title = "Delete this from what DGC remembers about you";
        forget.addEventListener("click", () => {
          vscode.postMessage({ type: "forgetMemory", id: op.id });
          state.forgotten.add(op.id); update(message.id); announce("Forgotten.");
        });
        row.append(forget);
      }
      box.append(row);
    }
    const manage = el("button", "cd-memory-manage", "Manage memory");
    manage.type = "button"; manage.title = "See, change or delete everything DGC remembers about you";
    manage.addEventListener("click", () => vscode.postMessage({ type: "openMemory" }));
    box.append(manage);
    return box;
  }
  /** A place in a reply's words as the backend counts it (characters, as Python does) in this page's string, where a
   *  character beyond the first 65,536 (an emoji) is two. */
  function unitsAt(text, points) {
    if (!/[\ud800-\udfff]/.test(text)) return Math.min(points, text.length);
    let units = 0;
    for (let n = 0; n < points && units < text.length; n++) units += text.codePointAt(units) > 0xffff ? 2 : 1;
    return units;
  }
  const pointsIn = (text) => text.length - (text.match(/[\ud800-\udbff][\udc00-\udfff]/g) || []).length;
  /** The Markdown blocks a card can't sit inside of, as [start, end) in the words: a code fence, a list (all its items,
   *  and what is under each), a table, a quote and a display formula. Cut inside one, the words on either side would
   *  no longer read as the reply wrote them (half a fence shows as code to the end; a list starts again at 1). */
  function solidBlocks(text) {
    const lines = [];
    for (let s = 0; ;) { const nl = text.indexOf("\n", s); lines.push([s, nl < 0 ? text.length : nl]); if (nl < 0) break; s = nl + 1; }
    const line = (k) => text.slice(lines[k][0], lines[k][1]);
    const blank = (k) => k >= lines.length || !line(k).trim();
    const ITEM = /^ {0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)/, QUOTE = /^ {0,3}>/, PIPE = /^ {0,3}\|/;
    const RULE = /^ {0,3}\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/;
    const blocks = [];
    for (let i = 0; i < lines.length;) {
      const t = line(i);
      let j = i, m;
      if ((m = /^ {0,3}(`{3,}|~{3,})/.exec(t))) {
        const close = new RegExp(`^ {0,3}${m[1][0] === "`" ? "`" : "~"}{${m[1].length},}\\s*$`);
        j = i + 1;
        while (j < lines.length && !close.test(line(j))) j++;
        j = Math.min(j, lines.length - 1);
      } else if (/^\s*\$\$/.test(t) && !/^\s*\$\$.*\S.*\$\$\s*$/.test(t)) {
        j = i + 1;
        while (j < lines.length && !line(j).includes("$$")) j++;
        j = Math.min(j, lines.length - 1);
      } else if (ITEM.test(t)) {
        // A list goes on through its items' own lines, and past a blank line to another item or an indented line.
        while (j + 1 < lines.length) {
          if (!blank(j + 1)) { j++; continue; }
          let k = j + 1;
          while (k < lines.length && blank(k)) k++;
          if (k < lines.length && (ITEM.test(line(k)) || /^(?: {2,}|\t)\S/.test(line(k)))) { j = k; continue; }
          break;
        }
      } else if (QUOTE.test(t) || PIPE.test(t) || (t.includes("|") && i + 1 < lines.length && RULE.test(line(i + 1)) && line(i + 1).includes("-"))) {
        while (!blank(j + 1)) j++;
      }
      if (j > i) blocks.push([lines[i][0], lines[j][1]]);
      i = j + 1;
    }
    return blocks;
  }
  /** Where a card or a question made at `at` goes in the words: past the sentence's own punctuation ("let's do it"
   *  [card] "." keeps its full stop above the card), and at the end of a block it would cut (solidBlocks). */
  function cutAt(text, at, blocks) {
    while (at < text.length && /[.,;:!?…)\]"'”’]/.test(text[at])) at++;
    for (const [start, end] of blocks) if (start < at && at < end) return end;
    return at;
  }
  /** The plugin cards a reply's words have a place for: made at a character of the words it has (`at`). A card with
   *  none (an earlier build's, or a place past the end) is drawn after the reply's other parts, as it always was. */
  function cardsInWords(message) {
    const text = message.text || "";
    if (!text) return [];
    const length = pointsIn(text);
    return (Array.isArray(message.actions) ? message.actions : [])
      .filter((card) => typeof card?.at === "number" && Number.isSafeInteger(card.at) && card.at >= 0 && card.at <= length);
  }
  /** A reply's words, with each question it asked and each plugin card it made where it happened, in order. */
  function replyParts(message, live, cards = [], apps = new Map()) {
    const questions = Array.isArray(message.questions) ? message.questions : [];
    if (!questions.length && !cards.length) return [body(message, { live })];
    const text = message.text || "";
    const blocks = solidBlocks(text);
    const places = [
      ...cards.map((card) => ({ at: unitsAt(text, card.at), draw: () => actionNode(message, card, live, apps.get(card.id)) })),
      ...questions.map((q, i) => ({ at: unitsAt(text, Math.max(0, Number(q.at) || 0)), draw: () => questionCard(message, q, i, live) })),
    ].map((p, i) => ({ ...p, i })).sort((a, b) => a.at - b.at || a.i - b.i);
    const parts = [];
    let done = 0;
    for (const place of places) {
      const at = Math.max(done, cutAt(text, Math.min(text.length, place.at), blocks));
      if (text.slice(done, at).trim()) parts.push(body({ ...message, text: text.slice(done, at) }, { live }));
      parts.push(place.draw());
      done = at;
    }
    if (text.slice(done).trim()) parts.push(body({ ...message, text: text.slice(done) }, { live }));
    return parts;
  }
  const OTHER = "\u0000other";
  /** A question the reply asked: its options and a box for your own answer. Continue sends the message the model
   *  wrote for it, with your choice in. Answerable while the reply is the last thing said; then it shows what you
   *  chose, or that you moved on. What you pick survives the reply re-drawing as it streams. */
  function questionCard(message, q, index, live) {
    if (Array.isArray(q.questions) && q.questions.length > 1) return formCard(message, q, q.questions, index, live);
    const key = `${message.id}:${index}`;
    const at = state.messages.findIndex((m) => m.id === message.id);
    const next = at >= 0 ? state.messages[at + 1] : undefined;
    const said = next?.role === "user" && next.answers?.message === message.id && Number(next.answers.question) === index
      ? String(next.answers.choice || "") : null;
    const open = !next && !live;
    const options = (Array.isArray(q.options) ? q.options : []).map(String);
    const pick = state.picks[key] || (state.picks[key] = { value: "", other: "" });
    const theirs = said !== null && !options.includes(said);
    const card = el("form", "cd-question");
    card.dataset.state = said !== null ? "answered" : next ? "passed" : "open";
    const title = el("p", "cd-question-text", String(q.question || ""));
    title.id = `cd-q-${message.id}-${index}`;
    const list = el("div", "cd-options");
    list.setAttribute("role", "radiogroup");
    list.setAttribute("aria-labelledby", title.id);
    const go = changes(el("button", "cd-continue cd-question-go", "Continue"));
    go.type = "submit";
    const other = changes(el("input", "cd-other"));
    const choice = () => (pick.value === OTHER ? pick.other.trim() : pick.value);
    const drafted = open ? pick : { value: "", other: "" };       // a pick you didn't send isn't shown after
    const sync = () => {
      other.hidden = !(theirs || drafted.value === OTHER);
      go.disabled = !open || state.busy || state.compacting || readOnly() || !choice();
    };
    const row = (value, label) => {
      const item = el("label", "cd-option");
      const radio = changes(el("input"));
      radio.type = "radio"; radio.name = title.id; radio.value = value;
      radio.checked = said !== null ? (value === OTHER ? theirs : value === said) : drafted.value === value;
      radio.disabled = !open;
      radio.addEventListener("change", () => {
        pick.value = value; sync();
        if (value === OTHER) other.focus();
      });
      item.append(radio, el("span", "", label));
      return item;
    };
    for (const option of options) list.append(row(option, option));
    list.append(row(OTHER, "Something else"));
    other.type = "text"; other.maxLength = 500; other.placeholder = "Your answer";
    other.setAttribute("aria-label", "Your own answer");
    other.value = theirs ? said : drafted.other;
    other.disabled = !open;
    other.addEventListener("input", () => { pick.other = other.value; sync(); });
    list.append(other);
    card.append(title, list);
    if (open) card.append(go);
    else card.append(el("p", "cd-question-note", said !== null ? "Answered" : next ? "Not answered" : "Answer when the reply finishes"));
    card.addEventListener("submit", (e) => {
      e.preventDefault();
      const value = choice();
      if (!open || !value || state.busy || state.compacting || readOnly()) return;
      vscode.postMessage({ type: "answer", messageId: message.id, question: index, choice: value, model: modelPick.value || "",
                           thinking: thinkingPick.value || "", search: searchMode() });
      state.busy = true; controls(); sync();
    });
    sync();
    return card;
  }
  /** A card of several questions answered together: numbered, each with its options and the
   *  first chosen until you change it, and one button, in the model's words, that sends them all. Answerable while
   *  the reply is the last thing said; then it shows what was sent, or that you moved on. */
  function formCard(message, q, form, index, live) {
    const key = `${message.id}:${index}`;
    const at = state.messages.findIndex((m) => m.id === message.id);
    const next = at >= 0 ? state.messages[at + 1] : undefined;
    const answers = next?.role === "user" && next.answers?.message === message.id && Number(next.answers.question) === index
      ? next.answers : null;
    const sent = answers ? (Array.isArray(answers.choices) ? answers.choices : [answers.choice]).map((c) => String(c ?? "")) : null;
    const open = !next && !live;
    const options = (item) => (Array.isArray(item?.options) ? item.options : []).map(String);
    const pick = state.picks[key] || (state.picks[key] = { values: form.map((item) => options(item)[0] || "") });
    const card = el("form", "cd-question cd-form");
    card.dataset.state = sent ? "answered" : next ? "passed" : "open";
    form.forEach((item, n) => {
      const group = el("div", "cd-form-q");
      const title = el("p", "cd-question-text", `${n + 1}. ${String(item?.question || "")}`);
      title.id = `cd-q-${message.id}-${index}-${n}`;
      group.append(title);
      const list = el("div", "cd-options");
      list.setAttribute("role", "radiogroup");
      list.setAttribute("aria-labelledby", title.id);
      for (const option of options(item)) {
        const row = el("label", "cd-option");
        const radio = changes(el("input"));
        radio.type = "radio"; radio.name = `cd-f-${message.id}-${index}-${n}`; radio.value = option;
        radio.checked = sent ? sent[n] === option : open && pick.values[n] === option;
        radio.disabled = !open;
        radio.addEventListener("change", () => { pick.values[n] = option; });
        row.append(radio, el("span", "", option));
        list.append(row);
      }
      group.append(list);
      card.append(group);
    });
    if (open) {
      const go = changes(el("button", "cd-continue cd-question-go", String(q.submit || "") || "Continue"));
      go.type = "submit";
      go.disabled = state.busy || state.compacting || readOnly();
      card.append(go);
    } else card.append(el("p", "cd-question-note", sent ? "Answered" : next ? "Not answered" : "Answer when the reply finishes"));
    card.addEventListener("submit", (e) => {
      e.preventDefault();
      const values = pick.values.map((v) => String(v || "").trim());
      if (!open || values.some((v) => !v) || state.busy || state.compacting || readOnly()) return;
      vscode.postMessage({ type: "answer", messageId: message.id, question: index, choice: values[0], choices: values,
                           model: modelPick.value || "", thinking: thinkingPick.value || "", search: searchMode() });
      state.busy = true; controls();
      for (const control of card.querySelectorAll("input, button")) control.disabled = true;
    });
    return card;
  }
  /** A summary as the model wrote it: models write Markdown even when asked for plain text. */
  function summaryText(text) {
    const node = el("div", "text cd-summary-text");
    const html = md(text);
    if (html === null) node.textContent = text || ""; else node.innerHTML = html;
    return node;
  }
  /** What a reply looked up: the queries, and the pages it may cite, numbered as it cites them. */
  /** The numbers a reply's words cite. */
  const citedIn = (message) => new Set(String(message.text || "").match(/\[(\d{1,2})\]/g)?.map((m) => m.slice(1, -1)) || []);
  /** Every source of a reply: what it searched for, the ones it cited, then the rest it found. */
  function sourcesList(message) {
    const sources = Array.isArray(message.sources) ? message.sources : [];
    const searches = Array.isArray(message.searches) ? message.searches : [];
    const cited = citedIn(message);
    const box = el("div", "cd-sources-list");
    if (searches.length) box.append(el("p", "cd-searched", `Searched for ${searches.map((q) => `“${q}”`).join(", ")}`));
    const used = sources.filter((x) => cited.has(String(x.n))), more = sources.filter((x) => !cited.has(String(x.n)));
    for (const [label, group] of [["Cited", used], ["More results", more]]) {
      if (!group.length) continue;
      box.append(el("h3", "cd-sources-heading", `${label} · ${group.length}`));
      const list = el("ul", "cd-source-cards");
      for (const source of group) list.append(sourceRow(source));
      box.append(list);
    }
    return box;
  }
  /** Under a reply that used the web: its sources' favicons and a count, opening them all beside the chat. */
  function sourcesBlock(message) {
    const sources = Array.isArray(message.sources) ? message.sources : [];
    const searches = Array.isArray(message.searches) ? message.searches : [];
    if (!sources.length && !searches.length) return null;
    const button = el("button", "cd-sources-button");
    button.type = "button";
    const cited = citedIn(message);
    const shown = [...sources.filter((x) => cited.has(String(x.n))), ...sources.filter((x) => !cited.has(String(x.n)))];
    const stack = el("span", "cd-fav-stack");
    const hosts = new Set();
    for (const source of shown) {
      if (hosts.size >= 3) break;
      if (hosts.has(siteOf(source.url))) continue;
      hosts.add(siteOf(source.url)); stack.append(faviconNode(source.url));
    }
    if (hosts.size) button.append(stack);
    button.append(el("span", "", sources.length ? `Sources · ${sources.length}` : "Searched the web"));
    button.setAttribute("aria-haspopup", "dialog");
    button.addEventListener("click", () => openSources(message));
    return button;
  }
  /** The Sources panel, beside the conversation. */
  function openSources(message) {
    $("cd-sources-panel")?.remove();
    const panel = el("aside", "cd-panel");
    panel.id = "cd-sources-panel";
    panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", "Sources");
    const top = el("header", "cd-panel-head");
    const close = action("close", "Close", () => { panel.remove(); input.focus(); });
    top.append(el("h2", "cd-panel-title", "Sources"), close);
    panel.append(top, sourcesList(message));
    panel.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); panel.remove(); input.focus(); } });
    document.body.append(panel);
    close.focus();
  }
  // What it's doing while it works, as Work's status row says it (main.js): DGC's three slashes lighting one after
  // another, then the words. The slashes' rules are Work's own (main.css names .cd-wave beside .thinking), still for a
  // reader who asked for less motion. Drawn once per line: a redraw keeps the line, so the wave never restarts.
  const MARK = '<svg class="tmark" viewBox="0 0 90 90" fill="currentColor" aria-hidden="true">'
    + '<path class="s1" d="M32 24 L20 30 L13 72 L25 66 Z"/><path class="s2" d="M54 18 L42 24 L35 72 L47 66 Z"/>'
    + '<path class="s3" d="M76 24 L64 30 L57 66 L69 60 Z"/></svg>';
  function wave(words, tag = "span", cls = "") {
    const line = el(tag, `cd-wave${cls ? ` ${cls}` : ""}`);
    line.innerHTML = MARK;
    line.append(el("span", "verb", words));
    return line;
  }
  // ---- the moment you press Enter (as Work does): your message, and under it a reply waiting for the model with its
  // clock, "Waiting for deepseek-v4.1-flash… (4s · usually starts within 12s)", until the model starts (then
  // Thinking, a search, or its words). The usual wait is the backend's (chatdgc_waiting: dgc/model_pace.py, what
  // "No response from the model" waits for). A send refused before it started says so, with Retry; your text is back
  // in the box. Before, nothing showed until the first word: on a slow or cold model, the send looked lost.
  let localSeq = 0, waitClock = 0;
  const waitWords = (seconds) => seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  function waitingMeta(message) {
    const w = message.waiting;
    // From the backend (a chat opened mid-wait, or chatdgc_waiting): how long it has waited so far.
    if (!Number.isFinite(w.since)) w.since = Date.now() - Math.max(0, Number(w.elapsed_s) || 0) * 1000;
    const seconds = Math.max(0, Math.floor((Date.now() - w.since) / 1000));
    const usual = Number(w.usual_s) > 0 ? ` · usually starts within ${waitWords(Math.max(1, Math.ceil(w.usual_s)))}` : "";
    return `(${waitWords(seconds)}${usual})`;
  }
  function waitingNode(message) {
    const model = modelName(String(message.waiting.model || "").trim());
    const line = wave(model ? `Waiting for ${model}…` : "Waiting for the model…", "div", "cd-working cd-waiting");
    line.append(" ", el("span", "cd-wait-meta", waitingMeta(message)));
    line.setAttribute("role", "status");
    tickWaiting();
    return line;
  }
  // One clock for every waiting reply: only its numbers change, the reply isn't redrawn.
  function tickWaiting() {
    if (waitClock) return;
    waitClock = setInterval(() => {
      let any = false;
      for (const node of log.querySelectorAll(".cd-waiting .cd-wait-meta")) {
        const message = state.messages.find((m) => m.id === node.closest(".cd-msg")?.dataset.id);
        if (!message?.waiting) continue;
        any = true;
        const text = waitingMeta(message);
        if (node.textContent !== text) node.textContent = text;
      }
      if (!any) { clearInterval(waitClock); waitClock = 0; }
    }, 1000);
  }
  function failedSendNode(message) {
    const box = el("div", "cd-send-failed");
    box.setAttribute("role", "alert");
    const words = window.DgcMarkdown?.modelFailure?.(message.failedSend.reason || "");
    if (words) box.append(...modelWordsNodes(words));
    else box.append(el("span", "", `Didn't send: ${message.failedSend.reason || "ChatDGC couldn't start the reply."}`));
    const retry = changes(el("button", "cd-retry", "Retry"));
    retry.type = "button";
    retry.addEventListener("click", () => {
      const item = message.failedSend.item;
      state.messages = state.messages.filter((m) => m !== message);
      if (input.value === item.text) { edit(() => { input.value = ""; state.pending = []; }); grow(); saveDraft(); chips(); }
      render();
      if (busyNow()) { enqueue(item); controls(); return; }
      dispatch(item);
    });
    box.append(" ", retry);
    return box;
  }
  /** Your message and its waiting reply, drawn at once; the backend's own replace them as they come. */
  function showSending(item) {
    if (!state.conversation || item.research) return;
    const n = ++localSeq;
    const names = item.pending.map((p) => p.name).filter(Boolean);
    const model = item.model || state.conversation?.model || state.defaultModel || "";
    state.messages.push({ id: `local-${n}`, role: "user", local: true, text: item.text || names.join(", "),
                          ...(item.text && item.mentions?.length ? { display_mentions: item.mentions } : {}),
                          created_at: new Date().toISOString() },
                        { id: `local-reply-${n}`, role: "assistant", local: true, text: "", thinking: "",
                          waiting: { model, since: Date.now(), usual_s: 0 }, item });
    pinned = true;
    render();
  }
  const localReply = () => state.messages.find((m) => m.local === true && m.role === "assistant" && !m.failedSend);
  /** What the screen drew itself, gone: the backend's messages are the truth now (or the send was refused). */
  function dropLocal({ keepFailed = true } = {}) {
    const before = state.messages.length;
    state.messages = state.messages.filter((m) => m.local !== true || (keepFailed && m.failedSend));
    return before !== state.messages.length;
  }
  // Collapsed, while it thinks and once it has answered: a click opens it, and what the reader chose holds for that
  // reply, as it streams and after.
  const thinkingChosen = new Map();
  function thinkingBlock(message, live) {
    const box = el("details", "cd-thinking");
    const summary = el("summary", "cd-thinking-label");
    if (live) summary.append(wave("Thinking")); else summary.textContent = "Thought";
    const text = el("div", "cd-thought");
    text.textContent = message.thinking || "";
    // Its own scroller, reached by Tab and scrolled by the keys as well as the wheel.
    text.tabIndex = 0; text.setAttribute("role", "region"); text.setAttribute("aria-label", "The model's thinking");
    box.append(summary, text);
    box.dataset.id = message.id || "";
    box.dataset.live = live ? "1" : "";
    box.open = thinkingChosen.get(message.id) === true;
    // It opens and closes on the press, not the click: a reply that streams redraws every delta, and Chromium drops a
    // click whose pressed element was moved in between. Enter and Space still come as a click (detail 0).
    const toggle = () => { box.open = !box.open; thinkingChosen.set(message.id, box.open); };
    summary.addEventListener("pointerdown", (e) => { if (e.button === 0) toggle(); });
    summary.addEventListener("click", (e) => { e.preventDefault(); if (e.detail === 0) toggle(); });
    return box;
  }
  // ---- copying a reply: formatted for a mail app or a document, clean text for everywhere else (no ** or #)
  /** A reply as it reads: its rendered blocks without the screen's own buttons, links as links. */
  function readable(message) {
    const node = body(message, { live: true });
    node.querySelectorAll(".copy, .code-language, .code-preview-line, .cd-draft-tools, .cd-chart-tools, .cd-chart-legend, .cd-chart-tip").forEach((n) => n.remove());
    node.querySelectorAll(".cd-chart-table").forEach((t) => { t.hidden = false; });      // a chart pastes as its numbers
    node.querySelectorAll("button.md-link").forEach((b) => {
      const a = document.createElement("a");
      a.href = b.dataset.target || ""; a.textContent = b.textContent;
      b.replaceWith(a);
    });
    return node;
  }
  /** Plain text of rendered blocks: paragraphs apart, list items marked, tables by tab, a draft's subject first. */
  function plainOf(node) {
    const out = [];
    const walk = (n, depth) => {
      for (const child of n.children) {
        const tag = child.tagName.toLowerCase();
        if (tag === "p" || /^h[1-6]$/.test(tag) || tag === "blockquote" || child.classList.contains("cd-draft-subject")
            || child.classList.contains("cd-draft-to")) out.push(child.innerText ?? child.textContent, "");
        else if (child.classList.contains("cd-draft-body") || tag === "pre") out.push(child.textContent.replace(/\n$/, ""), "");
        else if (tag === "ul" || tag === "ol") {
          let n2 = Number(child.getAttribute("start")) || 1;
          for (const li of child.children) {
            const own = [...li.childNodes].filter((x) => !(x.nodeType === 1 && /^(UL|OL)$/.test(x.tagName))).map((x) => x.textContent).join("").trim();
            out.push(`${"  ".repeat(depth)}${tag === "ol" ? `${n2++}.` : "-"} ${own}`);
            for (const sub of li.children) if (/^(UL|OL)$/.test(sub.tagName)) walk({ children: [sub] }, depth + 1);
          }
          if (!depth) out.push("");
        } else if (tag === "table") {
          for (const row of child.querySelectorAll("tr")) out.push([...row.children].map((c) => c.textContent.trim()).join("\t"));
          out.push("");
        } else if (tag === "hr") out.push("");
        else walk(child, depth);
      }
    };
    walk(node, 0);
    return out.join("\n").replace(/\n{3,}/g, "\n\n").trim();
  }
  async function copyReply(message) {
    const node = readable(message);
    const plain = plainOf(node), html = node.innerHTML;
    try {
      await navigator.clipboard.write([new ClipboardItem({ "text/html": new Blob([html], { type: "text/html" }),
                                                            "text/plain": new Blob([plain], { type: "text/plain" }) })]);
      announce("Copied.");
    } catch {
      vscode.postMessage({ type: "copy", text: plain });      // no rich clipboard here: the clean text, by the host
    }
  }
  // ---- read aloud (media/readaloud.js): the speaker under a reply plays it in the voice Settings -> Voice chose.
  const reader = window.DgcReadAloud ? window.DgcReadAloud.create({ post: (m) => vscode.postMessage(m) }) : null;
  reader?.onError((text, kind) => showNotice(text, kind));
  // Replies are redrawn as they stream and change: a new speaker shows what's being read.
  if (reader) new MutationObserver(() => reader.sync()).observe(log, { childList: true, subtree: true });
  function readAction(message) {
    const button = el("button", "cd-action cd-read");
    button.type = "button"; button.dataset.readAloud = message.id;
    button.title = "Read aloud"; button.setAttribute("aria-label", "Read aloud"); button.setAttribute("aria-pressed", "false");
    button.innerHTML = '<span class="codicon codicon-unmute ra-play" aria-hidden="true"></span><span class="codicon codicon-debug-stop ra-stop" aria-hidden="true"></span>';
    button.addEventListener("click", () => reader.toggle(message.id, message.text || ""));
    return button;
  }
  /** "msg_7c41f2…" as Trace's title names it: the same short id a run has there. */
  const shortId = (id) => { const [kind, rest] = String(id || "").split("_"); return rest ? `${kind}_${rest.slice(0, 6)}` : String(id || ""); };
  function action(icon, label, onClick) {
    const button = el("button", "cd-action");
    button.type = "button"; button.title = label; button.setAttribute("aria-label", label);
    const glyph = el("span", `codicon codicon-${icon}`); glyph.setAttribute("aria-hidden", "true");
    button.append(glyph);
    button.addEventListener("click", onClick);
    return button;
  }
  function endNote(message) {
    const finish = message.finish;
    const last = state.messages[state.messages.length - 1] === message;
    if (finish === "error" && message.error) {
      const words = window.DgcMarkdown?.modelFailure?.(message.error);
      const line = el("p", "cd-end cd-end-error", words ? "" : message.error);
      if (words) line.replaceChildren(...modelWordsNodes(words));
      return line;
    }
    if ((finish === "length" || finish === "cancelled") && last && !state.busy) {
      const note = el("p", "cd-end");
      note.append(el("span", "", finish === "length" ? "The model reached its length limit here." : "Stopped."));
      const go = changes(el("button", "cd-continue", "Continue"));
      go.type = "button";
      go.addEventListener("click", () => { go.disabled = true; vscode.postMessage({ type: "continue", messageId: message.id }); });
      note.append(go);
      return note;
    }
    if (finish === "cancelled") return el("p", "cd-end", "Stopped.");
    if (finish === "length") return el("p", "cd-end", "The model reached its length limit here.");
    return null;
  }
  const sizeText = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n >= 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`);
  /** One attachment as a chip: an icon for its kind, its name, and its size or length. */
  // An attachment is the prompt box's shared pill (media/shared/composer.js), as in Work and a Pip's chat: a pasted or
  // dropped picture shows itself, and a click opens it large just above the box.
  function chip(item, onRemove) {
    const kind = item.kind === "library" ? item.fileKind
      : item.kind === "file" ? (/\.(png|jpe?g|gif|webp)$/i.test(item.name || "") ? "image" : "file") : item.kind;
    const about = item.removed ? "deleted from your Library"
      : item.kind === "text" && typeof item.text === "string" ? `${item.text.length.toLocaleString()} characters`
      : Number(item.chars) && item.kind !== "image" ? `${Number(item.chars).toLocaleString()} characters`
      : Number(item.size) ? sizeText(Number(item.size)) : "";
    const picture = item.kind === "image" && IMAGE_DATA.test(item.data || "") ? item.data : "";
    const name = item.name || "Attachment";
    const node = window.DgcComposer.pill({ tag: "li", classes: "cd-chip", nameClass: "cd-chip-name", removeClass: "cd-chip-remove",
      name, src: picture, icon: KIND_ICON[kind] || "file", title: [item.name, about].filter(Boolean).join(" · "),
      removeTitle: `Remove ${name}`, removeLabel: `Remove ${name}`, onRemove: onRemove || null,
      onOpen: picture && onRemove ? (pill) => window.DgcComposer.preview(pill, { src: picture, name, box: $("cd-box") }) : null });
    if (about) node.querySelector(".dgc-att-open").append(el("span", "cd-chip-about", about));
    return node;
  }
  function chips() {
    const box = $("cd-chips");
    // Closed by hand is a decision, not an edit: undo does not bring it back.
    // A file marked in the box shows there, not in a chip as well.
    const shown = state.pending.map((item, i) => (item.fromPill ? null : chip(item, () => { history?.dismiss(item); state.pending.splice(i, 1); field.checkCleaned(); chips(); controls(); input.focus(); }))).filter(Boolean);
    box.replaceChildren(...shown);
    box.hidden = !shown.length;
  }
  // ---- images the chat keeps, shown as thumbnails (asked of the backend once each, then remembered)
  const images = new Map();          // attachment id -> {data} | {error} | "asked"
  /** `group`: the pictures of the same message, which the pop-up steps through with the arrows. */
  function thumb(item, group = [item], messageId = "") {
    const button = el("button", "cd-thumb");
    button.type = "button"; button.dataset.att = item.id; button.title = `${item.name || "Image"}: click to open`;
    const picture = el("img"); picture.alt = item.name || "Image"; picture.dataset.att = item.id;
    button.append(picture);
    // A click opens it large in the chat (media/shared/picturepop.js), with Download, Save to Library and Open in editor.
    button.addEventListener("click", () => openChatPicture(group, item, button, messageId));
    const known = images.get(item.id);
    if (known?.data && IMAGE_DATA.test(known.data)) picture.src = known.data;
    else if (known?.error) button.replaceChildren(el("span", "cd-thumb-missing", item.name || "Image"));
    else if (!known) { images.set(item.id, "asked"); vscode.postMessage({ type: "image", id: item.id }); }
    return button;
  }
  /** A reply's block of pictures (or a video) under one header row that folds it (media/pictureFold.js). The key is the
   *  reply's and the block's, so a choice holds through a redraw, a reload and the chat opened again. */
  function foldPictures(key, body, facts, sig = "") {
    if (!window.DgcPictureFold) return body;
    const block = window.DgcPictureFold.element(key, body, facts);
    if (sig) block.dataset.sig = sig;              // what it holds: a redraw keeps the block while this is the same
    return block;
  }
  // ---- pictures from the web above a reply (an image strip). The backend fetched and kept them with the
  // chat, so each is asked for by id like an attached image: the screen never asks an image host itself.
  function webPicture(item) {
    const picture = el("img");
    picture.alt = item.title || `Image from ${item.site || "the web"}`; picture.dataset.att = item.id; picture.decoding = "async";
    const known = images.get(item.id);
    if (known?.data && IMAGE_DATA.test(known.data)) picture.src = known.data;
    else if (!known) { images.set(item.id, "asked"); vscode.postMessage({ type: "image", id: item.id }); }
    return picture;
  }
  function shownPictures(message) {
    const items = Array.isArray(message.images?.items) ? message.images.items : [];
    return items.filter((x) => x && /^att_[a-f0-9]{32}$/.test(x.id || "") && !images.get(x.id)?.error);
  }
  /** Up to four pictures, each with the site it's from; one opens larger, with the page it's on. */
  function picturesStrip(message) {
    const items = shownPictures(message);
    if (!items.length) return null;
    const strip = el("ul", "cd-pictures");
    strip.dataset.count = String(items.length); strip.dataset.key = items.map((x) => x.id).join(",");
    strip.setAttribute("aria-label", `Images from the web for “${message.images.query || ""}”`);
    for (const item of items) {
      const li = el("li", "cd-picture-item");
      const tile = el("button", "cd-picture");
      tile.dataset.picOpen = "";
      tile.type = "button"; tile.title = item.title ? `${item.title} (${item.site || "web"})` : item.site || "Image";
      tile.setAttribute("aria-label", `${item.title || "Image"}, from ${item.site || "the web"}: view larger`);
      tile.append(webPicture(item), el("span", "cd-picture-site", item.site || ""));
      tile.addEventListener("click", () => openPicture(message.id, item.id));
      li.append(tile);
      strip.append(li);
    }
    return strip;
  }
  /** A picture larger, over the chat: what it is, where it's from, the page it's on; arrows for the others. */
  function openPicture(messageId, pictureId) {
    $("cd-picture-view")?.remove();
    const back = document.activeElement;
    const message = state.messages.find((m) => m.id === messageId);
    const items = message ? shownPictures(message) : [];
    let at = items.findIndex((x) => x.id === pictureId);
    if (at < 0) return;
    const view = el("div", "cd-lightbox");
    view.id = "cd-picture-view";
    view.setAttribute("role", "dialog"); view.setAttribute("aria-modal", "true");
    const frame = el("figure", "cd-lightbox-frame");
    const count = el("span", "cd-lightbox-count");
    const done = () => { view.remove(); (back && back.isConnected ? back : input).focus(); };
    const close = action("close", "Close", done);
    const show = (i) => {
      at = (i + items.length) % items.length;
      const item = items[at];
      view.setAttribute("aria-label", item.title || "Image");
      const site = el("div", "cd-source-site");
      site.append(faviconNode(item.url), el("span", "", item.site || siteOf(item.url)));
      const open = el("button", "cd-continue", "Open page");
      open.type = "button"; open.title = item.url;
      open.addEventListener("click", () => vscode.postMessage({ type: "openLink", target: item.url }));
      const row = el("div", "cd-lightbox-row");
      row.append(site, open);
      const caption = el("figcaption", "cd-lightbox-caption");
      if (item.title) caption.append(el("p", "cd-lightbox-title", item.title));
      caption.append(row, el("p", "cd-lightbox-note", `From an image search for “${message.images.query || ""}”: the model hasn't seen it.`));
      frame.replaceChildren(webPicture(item), caption);
      count.textContent = items.length > 1 ? `${at + 1} / ${items.length}` : "";
    };
    const top = el("div", "cd-lightbox-top");
    top.append(count, close);
    const box = el("div", "cd-lightbox-box");
    box.append(top, frame);
    if (items.length > 1) {
      const prev = action("chevron-left", "Previous image", () => show(at - 1));
      const next = action("chevron-right", "Next image", () => show(at + 1));
      prev.classList.add("cd-lightbox-nav"); next.classList.add("cd-lightbox-nav");
      view.append(prev, box, next);
    } else view.append(box);
    view.addEventListener("click", (e) => { if (e.target === view) done(); });
    view.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(); }
      else if (e.key === "ArrowLeft" && items.length > 1) { e.preventDefault(); show(at - 1); }
      else if (e.key === "ArrowRight" && items.length > 1) { e.preventDefault(); show(at + 1); }
      else if (e.key === "Tab") {
        // Focus stays in the view while it's open.
        const stops = [...view.querySelectorAll("button")].filter((b) => !b.disabled);
        const i = stops.indexOf(document.activeElement);
        if (e.shiftKey && i <= 0) { e.preventDefault(); stops[stops.length - 1].focus(); }
        else if (!e.shiftKey && i === stops.length - 1) { e.preventDefault(); stops[0].focus(); }
      }
    });
    show(at);
    document.body.append(view);
    close.focus();
  }
  /** A button that starts or changes a turn: off while one runs (controls() keeps every such button in step). */
  function idleOnly(button) {
    button.dataset.whileIdle = "1";
    button.disabled = state.busy || state.compacting || readOnly() || button.dataset.never === "1";
    return button;
  }
  /** ‹ 2 / 3 ›: which version of the conversation from this point you're looking at. */
  function versionsControl(message) {
    const v = message.versions;
    if (!v || !(Number(v.count) > 1)) return null;
    const box = el("span", "cd-versions");
    const step = (delta, icon, label) => {
      const b = action(icon, label, () => vscode.postMessage({ type: "version", parent: v.parent, index: v.index + delta }));
      if (v.index + delta < 0 || v.index + delta >= v.count) b.dataset.never = "1";
      return idleOnly(b);
    };
    box.append(step(-1, "chevron-left", "Previous version"), el("span", "cd-versions-count", `${v.index + 1} / ${v.count}`),
               step(1, "chevron-right", "Next version"));
    return box;
  }
  /** Your message as a box to change: Send makes a new version from here; the old one stays a click away. */
  function editor(message) {
    const form = el("form", "cd-edit");
    const box = changes(el("textarea", "cd-input cd-edit-input")); box.value = message.text || ""; box.rows = 3;
    box.setAttribute("aria-label", "Edit your message");
    const row = el("div", "cd-edit-actions");
    const cancel = el("button", "cd-edit-cancel", "Cancel"); cancel.type = "button";
    const go = changes(el("button", "cd-continue", "Send")); go.type = "submit";
    row.append(cancel, go);
    form.append(box, row);
    const done = () => { state.editing = ""; render(); input.focus(); };
    cancel.addEventListener("click", done);
    box.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(); }
      else if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
    });
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (readOnly() || (!box.value.trim() && !(message.attachments || []).length)) return;
      vscode.postMessage({ type: "edit", messageId: message.id, text: box.value, model: modelPick.value || "",
                           thinking: thinkingPick.value || "", search: searchMode() });
      state.editing = ""; state.busy = true; controls();
    });
    return form;
  }
  // ---- deep research: a plan to edit or start, the reading as it happens, then the report
  const icon = (name) => { const glyph = el("span", `codicon codicon-${name}`); glyph.setAttribute("aria-hidden", "true"); return glyph; };
  // A menu row's leading icon, in the shared menu's icon box (media/shared/menu.css).
  const menuIcon = (name) => { const glyph = icon(name); glyph.classList.add("dgc-menu-icon"); return glyph; };
  const RESEARCHING = ["planning", "running", "writing", "checking"];
  const COUNTDOWN = 15;                // seconds a new plan waits for Edit before it starts
  /** A <details> that stays as you left it across redraws (research redraws often). */
  function kept(key, cls, label, open = false) {
    const box = el("details", cls);
    box.dataset.keep = key;
    box.open = state.open.has(key) || (open && !state.open.has(`!${key}`));
    box.addEventListener("toggle", () => {
      if (box.open) { state.open.add(key); state.open.delete(`!${key}`); } else { state.open.delete(key); state.open.add(`!${key}`); }
    });
    box.append(el("summary", "", label));
    return box;
  }
  function elapsed(r) {
    const from = Date.parse(r.started_at || ""), to = r.finished_at ? Date.parse(r.finished_at) : Date.now();
    // Once it's over, the time it spent (a run stopped and carried on later doesn't count the pause).
    const spent = !RESEARCHING.includes(r.status) && Number(r.seconds) > 0 ? Math.round(Number(r.seconds)) : null;
    if (spent === null && (!from || !(to >= from))) return "";
    const seconds = spent ?? Math.round((to - from) / 1000);
    return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  }
  /** How far it is: the round and pages read out of its budget (when it has one), sources noted and found, the time. */
  function researchStats(r, { round = true } = {}) {
    const b = r.budget || {};
    // Pages read, never pages being fetched: before the first page was read the count fell back to the pages it had
    // started, and went 4, 1, 2, 4 in round 1 (a Reel take, 1 Dec). Only research from before budgets counts what it
    // started reading, as it always did.
    const reads = Number(r.opened ?? (b.pages ? 0 : r.reads ?? (r.read || []).length)) || 0, notes = (r.notes || []).length;
    const parts = [];
    if (r.round && round) parts.push(b.rounds ? `round ${r.round} of ${b.rounds}` : `round ${r.round}`);
    parts.push(b.pages && RESEARCHING.includes(r.status) ? `${reads} of ${b.pages} pages read` : `${reads} page${reads === 1 ? "" : "s"} read`);
    if (!b.pages) parts.push(`${notes} noted`);                 // research from before budgets said it this way
    if (r.found) parts.push(`${r.found} sources found`);
    const time = elapsed(r);
    if (time) parts.push(time);
    return parts.join(" · ");
  }
  const DEPTHS = { quick: ["Quick", 15, 5], standard: ["Standard", 40, 15], thorough: ["Thorough", 80, 30] };
  /** A depth in words, with the budget the research has for it (a bigger window reads more), else a 32k window's. */
  const depthWords = (depth, budget) => {
    const [name, pages, minutes] = DEPTHS[depth] || DEPTHS.standard;
    const b = budget && Number(budget.pages) > 0 ? budget : { pages, minutes };
    return `${name}: reads up to ${b.pages} pages, in up to ${b.minutes} minutes`;
  };
  /** The plan; while it runs, a tick on each step the sources already cover. */
  function planList(plan, covered = []) {
    const box = el("div", "cd-plan");
    if (plan.title) box.append(el("h3", "cd-plan-title", plan.title));
    const list = el("ol", "cd-plan-steps");
    (plan.steps || []).forEach((step, i) => {
      const item = el("li", "", step);
      if (covered.includes(i + 1)) { item.classList.add("cd-step-covered"); item.title = "Covered by what it has read"; item.append(icon("check")); }
      list.append(item);
    });
    box.append(list);
    if ((plan.sites || []).length) box.append(el("p", "cd-plan-sites", `Only these sites: ${plan.sites.join(", ")}`));
    return box;
  }
  const ACTIVITY = { search: ["search", "Searching"], read: ["globe", "Reading"], note: ["note", "Noted"], skip: ["circle-slash", "Skipped"],
                     round: ["sync", ""], write: ["edit", ""], check: ["checklist", ""], checked: ["pass", ""], steer: ["comment", "You added"],
                     info: ["info", ""], error: ["warning", ""], wait: ["watch", ""], gap: ["question", "Still missing"],
                     conflict: ["git-compare", "To check"], pick: ["filter", ""] };
  function activityList(lines) {
    const list = el("ol", "cd-research-log");
    for (const line of lines) {
      const [glyph, verb] = ACTIVITY[line.kind] || ["circle-small", ""];
      const item = el("li", `cd-research-line cd-line-${line.kind || "info"}`);
      const words = line.kind === "note" && line.n ? `[${line.n}] ${line.text}` : line.text;
      item.append(icon(glyph), el("span", "", verb ? `${verb}: ${words}` : words));
      if (line.url) { item.title = line.url; }
      list.append(item);
    }
    return list;
  }
  function startResearch(message, extra = {}) {
    if (state.busy || state.compacting || readOnly()) return;
    delete state.countdowns[message.id];
    state.planEditing = "";
    vscode.postMessage({ type: "researchStart", messageId: message.id, ...extra });
    state.busy = true;
    controls(); update(message.id);
  }
  let ticking = 0;
  /** A new plan starts by itself after COUNTDOWN seconds unless you edit it (or start it sooner). */
  function tick() {
    clearTimeout(ticking);
    for (const [id, deadline] of Object.entries(state.countdowns)) {
      const message = state.messages.find((m) => m.id === id);
      const last = state.messages[state.messages.length - 1] === message;
      if (!message || message.research?.status !== "planned" || !last || state.planEditing === id) { delete state.countdowns[id]; update(id); continue; }
      const left = Math.ceil((deadline - Date.now()) / 1000);
      if (left <= 0) { startResearch(message); continue; }
      const shown = log.querySelector(`.cd-msg[data-id="${CSS.escape(id)}"] .cd-countdown`);
      if (shown) shown.textContent = `Starting in ${left}s`;
    }
    if (Object.keys(state.countdowns).length) ticking = setTimeout(tick, 250);
  }
  function planEditor(message) {
    const plan = message.research.plan || {};
    const form = el("form", "cd-plan-edit");
    const field = (label, control) => { const row = el("label", "cd-plan-field"); row.append(el("span", "", label), control); return row; };
    const title = changes(el("input", "cd-plan-input")); title.value = plan.title || ""; title.maxLength = 200;
    const steps = changes(el("textarea", "cd-plan-input")); steps.value = (plan.steps || []).join("\n"); steps.rows = Math.max(4, (plan.steps || []).length + 1);
    const sites = changes(el("input", "cd-plan-input")); sites.value = (plan.sites || []).join(", "); sites.placeholder = "Any site (or, for example: rbi.org.in, gov.uk)";
    const was = DEPTHS[message.research.depth] ? message.research.depth : "standard";
    const depth = changes(el("select", "cd-plan-input"));
    for (const value of Object.keys(DEPTHS)) {
      const option = el("option", "", depthWords(value, message.research.depths?.[value])); option.value = value; depth.append(option);
    }
    depth.value = was;
    title.dataset.keep = `plan-title-${message.id}`; steps.dataset.keep = `plan-steps-${message.id}`; sites.dataset.keep = `plan-sites-${message.id}`;
    depth.dataset.keep = `plan-depth-${message.id}`;
    const row = el("div", "cd-edit-actions");
    const cancel = el("button", "cd-edit-cancel", "Cancel"); cancel.type = "button";
    const go = changes(el("button", "cd-continue", "Start research")); go.type = "submit";
    row.append(cancel, go);
    form.append(field("Title", title), field("Steps, one a line", steps), field("Only these sites", sites), field("How deep", depth), row);
    cancel.addEventListener("click", () => { state.planEditing = ""; update(message.id); });
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const edited = { title: title.value.trim(), steps: steps.value.split("\n").map((x) => x.trim()).filter(Boolean),
                       sites: sites.value.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean),
                       ...(depth.value !== was ? { depth: depth.value } : {}) };
      if (!edited.steps.length) { steps.focus(); return; }
      startResearch(message, { plan: edited });
    });
    return form;
  }
  function steerForm(message) {
    const form = el("form", "cd-steer");
    const box = changes(el("input", "cd-steer-input"));
    box.placeholder = "Add to the research: it reads this next"; box.maxLength = 1000; box.value = state.steerDraft;
    box.setAttribute("aria-label", "Add to the research"); box.dataset.keep = `steer-${message.id}`;
    box.addEventListener("input", () => { state.steerDraft = box.value; });
    const add = changes(el("button", "cd-edit-cancel", "Add")); add.type = "submit";
    form.append(box, add);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const text = box.value.trim();
      if (!text || readOnly()) return;
      vscode.postMessage({ type: "steer", messageId: message.id, text });
      state.steerDraft = ""; box.value = "";
      announce("Added to the research.");
    });
    return form;
  }
  /** A research reply: its card (plan, progress, or how it went), then the report once there is one. */
  function researchMessage(node, message, live) {
    const r = message.research;
    const status = r.status || "";
    const last = state.messages[state.messages.length - 1] === message;
    const interrupted = !live && RESEARCHING.includes(status);       // DGC restarted while it ran
    const card = el("section", "cd-research");
    card.dataset.status = interrupted ? "interrupted" : status;
    const head = (label, sub) => {
      const top = el("header", "cd-research-head");
      top.append(icon("telescope"), el("span", "cd-research-label", label));
      if (sub) top.append(el("span", "cd-research-stats", sub));
      card.append(top);
    };
    if (status === "planning" && live) {
      head("Making a research plan…");
    } else if (status === "planned") {
      head("Research plan");
      if (state.planEditing === message.id) card.append(planEditor(message));
      else {
        card.append(planList(r.plan || {}));
        if (r.depth) card.append(el("p", "cd-plan-sites cd-plan-depth", `${depthWords(r.depth, r.budget)}.`));
        if (last && !state.busy) {
          const row = el("div", "cd-research-actions");
          const deadline = state.countdowns[message.id];
          if (deadline) row.append(el("span", "cd-countdown", `Starting in ${Math.max(1, Math.ceil((deadline - Date.now()) / 1000))}s`));
          const edit = changes(el("button", "cd-edit-cancel", "Edit")); edit.type = "button";
          edit.addEventListener("click", () => { delete state.countdowns[message.id]; state.planEditing = message.id; update(message.id); });
          const go = changes(el("button", "cd-continue", deadline ? "Start now" : "Start research")); go.type = "button";
          go.addEventListener("click", () => startResearch(message));
          row.append(edit, go);
          card.append(row);
        } else if (!last) card.append(el("p", "cd-research-note", "Not started."));
      }
    } else if (live && RESEARCHING.includes(status)) {
      head(status === "writing" ? "Writing the report…" : status === "checking" ? "Checking the citations…" : "Researching…", researchStats(r));
      const steps = (r.plan?.steps || []).length, covered = (r.covered || []).filter((n) => n >= 1 && n <= steps);
      const plan = kept(`plan-${message.id}`, "cd-research-more",
                        `Research plan · ${steps} steps${r.covered ? ` · ${covered.length} covered so far` : ""}`);
      plan.append(planList(r.plan || {}, covered));
      card.append(plan);
      const lines = r.activity || [];
      card.append(activityList(lines.slice(-8)));
      if ((r.steers || []).length) card.append(el("p", "cd-research-note", `You added: ${r.steers.join(" · ")}`));
      if (status === "running") card.append(steerForm(message));
    } else if (status === "done") {
      const check = r.check || {};
      head("Deep research", [researchStats(r, { round: false }),
                             check.checked ? `citations: ${check.supported} of ${check.checked} hold up` : ""].filter(Boolean).join(" · "));
      const row = el("div", "cd-research-actions");
      const open = el("button", "cd-continue", ""); open.type = "button";
      open.append(icon("screen-full"), el("span", "", "Open report"));
      open.addEventListener("click", () => openReader(message));
      row.append(open);
      card.append(row);
      const how = kept(`how-${message.id}`, "cd-research-more", "How it was researched");
      how.append(planList(r.plan || {}), activityList(r.activity || []));
      if ((check.unsupported || []).length) {
        how.append(el("p", "cd-research-note", "These claims lost their citation: the notes they cited don't support them."));
        const list = el("ul", "cd-research-unsupported");
        for (const item of check.unsupported) list.append(el("li", "", item.claim));
        how.append(list);
      }
      card.append(how);
    } else {
      const failed = status === "failed";
      head(interrupted ? "Research was interrupted" : failed ? "Research didn't finish" : "Research stopped", researchStats(r));
      if (failed && r.error) {
        const words = window.DgcMarkdown?.modelFailure?.(r.error);
        card.append(el("p", "cd-research-note cd-end-error", words ? `${words.headline} ${words.next}` : r.error));
      }
      if (last && !state.busy) {
        const row = el("div", "cd-research-actions");
        if ((r.notes || []).length) {
          const write = changes(el("button", "cd-continue", `Write the report from ${r.notes.length} source${r.notes.length === 1 ? "" : "s"}`));
          write.type = "button"; write.addEventListener("click", () => startResearch(message, { write: true }));
          row.append(write);
        }
        const more = changes(el("button", "cd-edit-cancel", "Keep researching")); more.type = "button";
        more.addEventListener("click", () => startResearch(message));
        row.append(more);
        card.append(row);
      }
      const trail = kept(`log-${message.id}`, "cd-research-more", "What it did");
      trail.append(activityList(r.activity || []));
      card.append(trail);
    }
    node.append(card);
    // The report: as it streams, then checked.
    if (["writing", "checking", "done"].includes(status) && message.text) {
      node.append(body(message));
      // How it was researched: rounds, searches, sources found and read, minutes, the citation check. When the check
      // corrected or removed claims, the line opens on each of them: what it said, what it says now, and why.
      if (status === "done" && r.how) node.append(howLine(r, message.id));
      if (!live) { const found = sourcesBlock(message); if (found) node.append(found); }
    }
    if (status === "done" && !live) {
      const actions = el("div", "cd-actions");
      const versions = versionsControl(message);
      if (versions) actions.append(versions);
      // The report's Markdown as written, without the citation marks (its sources are listed at its end).
      actions.append(action("copy", "Copy", () => vscode.postMessage({ type: "copy", text: uncitedText(message.text, message.sources) })));
      const branch = branchAction(message);
      if (branch) actions.append(branch);
      node.append(actions);
    }
    return node;
  }
  // A claim the check quotes is a sentence of the report as written, Markdown and all; in these plain lists its marks
  // showed as they are (a Reel take, 1 Dec: "US shipment values (2010–2022, nominal):** $1.96/Wp"). Words only here.
  function claimWords(text) {
    return String(text || "").replace(/\*\*|__|~~|`/g, "")
      .replace(/(^|[\s("“])[*_](?=\S)([^*_\n]*?\S)[*_](?=$|[\s)"”.,;:!?])/g, "$1$2")
      .replace(/\s{2,}/g, " ").trim();
  }
  function howLine(r, id) {
    const check = r.check || {}, fixed = check.corrected || [], gone = check.removed || [], judged = check.judgement || [];
    if (!fixed.length && !gone.length && !judged.length) return el("p", "cd-research-how", r.how);
    const box = kept(`how-line-${id}`, "cd-research-how", r.how);
    if (fixed.length) {
      box.append(el("p", "cd-research-note", "Corrected to what the sources say:"));
      const list = el("ul", "cd-research-corrected");
      for (const item of fixed) list.append(el("li", "", `${claimWords(item.claim)} → ${claimWords(item.now)}${item.why ? ` (${claimWords(item.why)})` : ""}`));
      box.append(list);
    }
    if (gone.length) {
      box.append(el("p", "cd-research-note", "Removed: no source backed them."));
      const list = el("ul", "cd-research-removed");
      for (const item of gone) list.append(el("li", "", item.why && item.why !== "No source backed it." ? `${claimWords(item.claim)} (${claimWords(item.why)})` : claimWords(item.claim)));
      box.append(list);
    }
    if (judged.length) {
      box.append(el("p", "cd-research-note", "Kept as the report's own reasoning, without a citation:"));
      const list = el("ul", "cd-research-judgement");
      for (const item of judged) list.append(el("li", "", claimWords(item.claim)));
      box.append(list);
    }
    return box;
  }
  /** The report on its own, full screen: contents, the report, and its sources. */
  function openReader(message) {
    $("cd-reader")?.remove();
    const title = message.research?.plan?.title || "Report";
    const shell = el("div", "cd-reader");
    shell.id = "cd-reader";
    shell.setAttribute("role", "dialog"); shell.setAttribute("aria-modal", "true"); shell.setAttribute("aria-label", title);
    const top = el("header", "cd-reader-head");
    const exporting = el("button", "cd-edit-cancel", "Export…"); exporting.type = "button";
    exporting.addEventListener("click", () => vscode.postMessage({ type: "exportReport", messageId: message.id, title }));
    const close = action("close", "Close", () => { shell.remove(); input.focus(); });
    top.append(el("span", "cd-reader-title", title), exporting, close);
    const article = body(message, undefined, false);
    article.classList.add("cd-reader-text");
    const toc = el("nav", "cd-reader-toc");
    toc.setAttribute("aria-label", "Contents");
    toc.append(el("p", "cd-reader-label", "Contents"));
    article.querySelectorAll("h1, h2, h3").forEach((heading, i) => {
      heading.id = `cd-reader-h${i}`;
      const link = el("button", `cd-reader-link cd-reader-${heading.tagName.toLowerCase()}`, heading.textContent || "");
      link.type = "button";
      link.addEventListener("click", () => heading.scrollIntoView({ block: "start" }));
      toc.append(link);
    });
    const side = el("aside", "cd-reader-sources");
    if ((message.sources || []).length) side.append(el("p", "cd-reader-label", "Sources"), sourcesList(message));
    const page = el("div", "cd-reader-body");
    page.append(toc, article, side);
    shell.append(top, page);
    shell.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); shell.remove(); input.focus(); } });
    document.body.append(shell);
    close.focus();
  }
  // ---- plugins' cards (MCP Apps): each one a plugin's own page in a sandboxed frame, above the words of the reply
  // that showed it. The frame lives through every redraw of the reply (media/mcpApps.js keeps it).
  const cardOptions = () => ({ sendMessage: sendCardMessage });
  function appsNode(message, shownBy = new Map()) {
    const owned = new Set([...shownBy.values()].flat().map((a) => a.card_id));
    const apps = (Array.isArray(message.apps) ? message.apps : [])
      .filter((a) => a && /^app_[0-9a-f]{24}$/.test(String(a.card_id || "")) && !owned.has(a.card_id));
    if (!apps.length || !window.DgcMcpApps) return null;
    const box = el("div", "cd-apps");
    box.dataset.key = apps.map((a) => a.card_id).join(",");
    for (const a of apps.slice(-8)) box.append(window.DgcMcpApps.slot(a.card_id));
    return box;
  }
  /** The MCP App cards each plugin card's action showed when it was sent, by the card's id: the reply keeps them in
   *  `apps` beside the cards its reads showed, so a card owns one of its own server and tool shown while it was being
   *  sent (from its making to its decision; an app's time is to the second). Each goes to one card, the first decided. */
  function cardApps(message) {
    const owned = new Map();
    const apps = (Array.isArray(message.apps) ? message.apps : []).filter((a) => a && /^app_[0-9a-f]{24}$/.test(String(a.card_id || "")) && !a.call_id);
    const sent = (Array.isArray(message.actions) ? message.actions : [])
      .filter((c) => c && ["done", "failed"].includes(c.status) && c.kind !== "video" && c.kind !== "image" && Date.parse(c.decided_at))
      .sort((a, b) => Date.parse(a.decided_at) - Date.parse(b.decided_at));
    for (const app of apps) {
      const when = Date.parse(app.created_at);
      const card = sent.find((c) => c.server === app.server && c.tool === app.tool
        && when >= Math.floor(Date.parse(c.created_at) / 1000) * 1000 && when <= Date.parse(c.decided_at));
      if (card) owned.set(card.id, [...(owned.get(card.id) || []), app]);
    }
    return owned;
  }
  /** A card asked to send a message as yours (labelled with its plugin): sent as the box sends one, queued behind a
   *  reply that is still being written. */
  function sendCardMessage(text) {
    if (!state.conversation || state.unavailable || readOnly()) return false;
    const item = { text, research: false, model: modelPick.value || "", thinking: thinkingPick.value || "",
                   search: searchMode(), study: !!state.study, pending: [], output: "" };
    if (busyNow()) { enqueue(item); controls(); return true; }
    dispatch(item);
    return true;
  }
  function cardShown(card) {
    window.DgcMcpApps?.remember(card);
    const message = state.messages.find((m) => m.id === card.message_id);
    if (!message) return;
    const kept = { card_id: card.card_id, server: card.server, plugin: card.plugin, tool: card.tool, call_id: card.call_id || null,
                   created_at: card.created_at || "" };
    message.apps = [...(Array.isArray(message.apps) ? message.apps : []).filter((a) => a?.card_id !== card.card_id), kept];
    update(message.id);
  }
  /** A user message that is a wake-up's turn: {wakeup: {id, why, at}}. */
  const isWakeup = (message) => !!message?.wakeup && typeof message.wakeup === "object" && typeof message.wakeup.why === "string" && !!message.wakeup.why.trim();
  /** A wake-up's turn that told the chat a Pip's answer to a job it handed (Pips API 111): its words, "Scout answered". */
  const jobWords = (message) => {
    if (!/^pipjob_[0-9a-f]{32}$/.test(String(message?.wakeup?.id || ""))) return "";
    const said = /^(.{1,200}?) · (answered|couldn't finish|not now|stopped)$/.exec(String(message.wakeup.why || ""));
    return said ? (said[2] === "not now" ? `${said[1]}: not now` : `${said[1]} ${said[2]}`) : String(message.wakeup.why || "").slice(0, 200);
  };
  // ---- @ a Pip (Pips API 111): a job this chat handed a Pip is a card in the reply that handed it (media/shared/pipjob.js,
  // the same card in Work and a Pip's chat). It reads the job through the editor's Pips channel (pipJob / pipJobReply).
  const pipJobAsks = new Map();
  let pipJobSeq = 0;
  function pipJobAsk(type, fields = {}) {
    return new Promise((resolve, reject) => {
      const id = `pipjob-${++pipJobSeq}`;
      const timer = setTimeout(() => { pipJobAsks.delete(id); reject(new Error("DGC didn't answer. Try again.")); }, 20000);
      pipJobAsks.set(id, { resolve, reject, timer });
      vscode.postMessage({ type: "pipJob", id, request: { type, ...fields } });
    });
  }
  const pipJobs = window.DgcPipJob ? window.DgcPipJob.store({
    ask: pipJobAsk, place: "chatdgc", document,
    render: (text) => md(text) ?? `<p>${M.esc(text)}</p>`,
    openChat: (pip, conversation) => vscode.postMessage({ type: "pipJobOpen", pip: { id: pip.id, name: pip.name, pip_type: pip.pip_type },
      ...(conversation ? { conversation } : {}) }),
  }) : null;
  document.addEventListener("click", (e) => { if (pipJobs?.click(e.target)) { e.preventDefault(); e.stopPropagation(); } });
  function messageNode(message) {
    const live = state.busy && (message.id === state.replyId || message.local === true);
    // A wake-up's own turn (the chat woke itself, as it planned): a quiet note where a bubble would be. Its text was
    // written for the model and is never shown, so it has nothing to copy or edit.
    if (message.role === "user" && isWakeup(message)) {
      const note = el("article", "cd-msg cd-wake");
      note.dataset.id = message.id || "";
      const job = jobWords(message);
      if (job) note.classList.add("cd-pip-job");
      note.append(icon(job ? "comment-discussion" : "history"), el("span", "cd-wake-words", job || `Woke up as planned · ${String(message.wakeup.why).slice(0, 200)}`));
      return note;
    }
    const node = el("article", `cd-msg cd-${message.role === "user" ? "user" : "assistant"}`);
    node.dataset.id = message.id || "";
    if (message.role === "user") {
      const sent = Array.isArray(message.attachments) ? message.attachments : [];
      const pictures = sent.filter((item) => item.kind === "image" && !item.removed && /^att_[a-f0-9]{32}$/.test(item.id || ""));
      if (pictures.length) {
        const row = el("div", "cd-thumbs");
        for (const item of pictures) {
          // A picture you attached: its "…" stands on its corner (the file's menu, as on a card).
          const card = el("span", "cd-thumb-card"); card.append(thumb(item, pictures, message.id));
          keptFile(card, message, item, "you");
          row.append(card);
        }
        node.append(row);
      }
      // A file marked in its sentence is there, not in a second chip above it.
      const marks = M.validMarks(String(message.text || ""), message.display_mentions) ? message.display_mentions : [];
      const marked = marks.filter((m) => m.kind === "file").map((m) => m.label.split("/").pop());
      const others = sent.filter((item) => {
        if (pictures.includes(item)) return false;
        const at = marked.indexOf(item.name);
        if (at < 0) return true;
        marked.splice(at, 1);
        return false;
      });
      if (others.length) {
        const list = el("ul", "cd-chips cd-sent");
        list.setAttribute("aria-label", "Attached");
        list.append(...others.map((item) => { const li = chip(item); keptFile(li, message, item, "you"); return li; }));
        node.append(list);
      }
      if (message.vision?.text) {
        const seen = el("details", "cd-seen");
        seen.append(el("summary", "", `Seen by ${message.vision.model || "a vision model"}`), el("div", "cd-seen-text", message.vision.text));
        node.append(seen);
      }
      if (message.research && state.editing !== message.id) {
        const chip = el("span", "cd-research-chip");
        chip.append(icon("telescope"), el("span", "", "Deep research"));
        node.append(chip);
      }
      if (message.canvas && typeof message.canvas === "object") {
        // Asked from a canvas about part of it: which part, above what was asked.
        const c = message.canvas, lines = c.start_line === c.end_line ? `line ${c.start_line}` : `lines ${c.start_line}\u2013${c.end_line}`;
        const about = el("div", "cd-user-canvas");
        about.append(icon("note"), el("span", "", `About ${lines} of ${c.title || "the canvas"}`));
        about.title = String(c.text || "").slice(0, 600);
        node.append(about);
      }
      if (state.editing === message.id) node.append(editor(message));
      else if (message.text) {
        const bubble = el("div", "cd-bubble");
        // A link you sent is a link, with its site's favicon, as in Work and a Pip's chat (media/mentions.js, "links").
        const drawn = M.sentNode(String(message.text), message.display_mentions, { pillFor: markLook, words: (text) => M.linkWords(text) });
        if (drawn) bubble.append(drawn); else bubble.append(...M.linkWords(String(message.text)).childNodes);
        node.append(bubble);
      }
      if (message.local === true) {
        // Shown the moment you press Enter; the backend's copy replaces it once it has it.
        node.classList.add("cd-sending");
        node.append(el("p", "cd-sending-note", "Sending…"));
        return node;
      }
      const actions = el("div", "cd-actions");
      const versions = versionsControl(message);
      if (versions) actions.append(versions);
      if (state.editing !== message.id) {
        actions.append(action("copy", "Copy", () => vscode.postMessage({ type: "copy", text: message.text || "" })));
        actions.append(idleOnly(action("edit", "Edit", () => { state.editing = message.id; state.editingFresh = true; render(); })));
      }
      if (versions) actions.classList.add("cd-actions-shown");
      // When it was sent, at the row's right edge, under the bubble (media/msgtime.js). It stays when the buttons hide.
      const sentAt = window.DgcTime?.node(Date.parse(message.created_at), "cd-time");
      if (sentAt) actions.append(sentAt);
      node.append(actions);
      return node;
    }
    if (message.research && typeof message.research === "object") return researchMessage(node, message, live);
    if (message.thinking) node.append(thinkingBlock(message, live));
    { const strip = picturesStrip(message);
      if (strip) node.append(foldPictures(`chat:${message.id}:web`, strip, { pictures: shownPictures(message).length, label: message.images?.query || "" },
        strip.dataset.key)); }
    const shownBy = cardApps(message);                  // the MCP App cards a plugin card's action showed: in that card
    { const cards = appsNode(message, shownBy); if (cards) node.append(cards); }
    const inWords = message.text || !live || message.questions?.length ? cardsInWords(message) : [];
    if (message.text || !live || message.questions?.length) node.append(...replyParts(message, live, inWords, shownBy));
    { const analysis = analysisNode(message); if (analysis) node.append(analysis); }
    for (const w of Array.isArray(message.widgets) ? message.widgets : []) {
      if (w && /^wg_[a-f0-9]{16}$/.test(String(w.id || "")) && (typeof w.html === "string" || w.removed === true)) {
        node.append(widgetCard(message, w.removed ? "" : w.html, { ref: `${message.id}:${w.id}`, id: w.id, title: String(w.title || "Interactive").slice(0, 80),
                                                                   removed: w.removed === true }));
      }
    }
    { // The pictures the reply made fold away together (media/pictureFold.js); its other files stay cards.
      const files = Array.isArray(message.files) ? message.files : [];
      const made = files.filter((file) => file?.kind === "image" && !file.removed && /^att_[a-f0-9]{32}$/.test(file.id || ""));
      if (made.length) {
        const group = el("div", "cd-made-pictures");
        for (const file of made) group.append(fileCard(message, file));
        node.append(foldPictures(`chat:${message.id}:made`, group,
          { pictures: made.length, label: made.length === 1 ? String(made[0].prompt || made[0].name || "").replace(/\.(png|jpe?g|webp|gif)$/i, "") : "" },
          made.map((file) => `${file.id}:${images.get(file.id)?.data ? 1 : 0}`).join(",")));
      }
      for (const file of files) if (!made.includes(file)) node.append(fileCard(message, file));
    }
    for (const canvas of Array.isArray(message.canvases) ? message.canvases : []) node.append(canvasCard(canvas));
    for (const card of Array.isArray(message.artifacts) ? message.artifacts : []) { const box = artifactCard(card); if (box) node.append(box); }
    if (!live && typeof message.output_note === "string" && message.output_note.trim()) node.append(el("p", "cd-output-note", message.output_note.trim()));
    for (const card of Array.isArray(message.actions) ? message.actions : []) {
      if (!inWords.includes(card)) node.append(actionNode(message, card, live, shownBy.get(card.id)));
    }
    const doing = live && state.searching[message.id];
    if (doing) node.append(wave(doing.kind === "looking"
      ? `Looking at the image with ${doing.text}…` : doing.kind === "plugin" ? `Using ${doing.text}…` : doing.kind === "making" ? `Making ${doing.text || "the file"}…` : doing.kind === "canvas" ? `Writing in the canvas ${doing.text}…` : doing.kind === "analyzing" ? "Analyzing the data…" : doing.kind === "compacting"
      ? "Summarizing earlier messages to fit the context window…" : `Searching the web for “${doing.text}”…`, "div", "cd-working cd-activity"));
    else if (message.failedSend) node.append(failedSendNode(message));
    else if (live && message.waiting && !message.text && !message.thinking) node.append(waitingNode(message));
    else if (live && !message.text && !message.thinking) node.append(wave("Thinking", "div", "cd-working"));
    if (message.partial) node.append(el("p", "cd-end", "This reply is too long to show in full here."));
    if (!live) { const found = sourcesBlock(message); if (found) node.append(found); }
    if (!live) { const kept = memoryNote(message); if (kept) node.append(kept); }
    if (!live) { const used = pluginsNote(message); if (used) node.append(used); }
    const end = endNote(message);
    if (end) node.append(end);
    const next = !live ? followupsNode(message) : null;
    if (!live && (message.text || message.versions)) {
      const actions = el("div", "cd-actions");
      const versions = versionsControl(message);
      if (versions) actions.append(versions);
      actions.append(action("copy", "Copy", () => copyReply(message)));
      if (reader && message.text) actions.append(readAction(message));
      const again = action("refresh", "Try again", () => {
        vscode.postMessage({ type: "regenerate", messageId: message.id, model: modelPick.value || "",
                             thinking: thinkingPick.value || "", search: searchMode() });
        state.busy = true; controls();
      });
      actions.append(idleOnly(again));
      const branch = branchAction(message);
      if (branch) actions.append(branch);
      // The word Trace after the icons, as in Work: only for a reply that recorded its steps (dgc/reply_trace.py).
      const trace = window.DgcTrace?.fromSaved(message.trace, shortId(message.id), message.model);
      if (trace) {
        const replay = el("button", "cd-action cd-trace", "Trace");
        replay.type = "button"; replay.title = "Replay response trace"; replay.setAttribute("aria-label", "Replay response trace");
        replay.addEventListener("click", () => window.DgcTrace.open(trace));
        actions.append(replay);
      }
      if (message.model) actions.append(el("span", "cd-meta", String(message.model)));
      // When it was written, first in the row, where the reply begins (media/msgtime.js).
      const writtenAt = window.DgcTime?.node(Date.parse(message.created_at), "cd-time");
      if (writtenAt) actions.prepend(writtenAt);
      // D14: the first reply its fallback wrote in an outage says so, on a line of its own above the reply's icons (beside
      // them it was squeezed into a column in a narrow chat).
      if (message.fallback?.line) node.append(el("div", "cd-fallback-line", String(message.fallback.line).slice(0, 160)));
      node.append(actions);
    }
    if (next) node.append(next);
    return node;
  }
  // ---- projects: chats, files and instructions together. A chat in one says so in its header; a new
  // chat in one is the project's page (its instructions, files, memory and chats), and what's sent starts a chat.
  function projectOf(conversation) {
    const id = conversation?.project;
    return id ? state.projects.find((p) => p.id === id) || null : null;
  }
  function upsertProject(project) {
    if (!project?.id) return;
    const at = state.projects.findIndex((p) => p.id === project.id);
    if (at >= 0) state.projects[at] = { ...state.projects[at], ...project }; else state.projects.push(project);
  }
  function isProjectPage() {
    return state.opened && !state.messages.length && !state.earlier && !!projectOf(state.conversation);
  }
  function folderIcon(project) {
    const glyph = icon("folder"); glyph.classList.add("project-icon"); glyph.dataset.color = project.color || "purple";
    return glyph;
  }
  function crumb() {
    const button = $("cd-crumb"), project = projectOf(state.conversation);
    button.hidden = !project || isProjectPage();
    if (button.hidden) return;
    button.replaceChildren(folderIcon(project), el("span", "cd-crumb-name", project.name), icon("chevron-right"));
    button.title = `Open the space ${project.name}`;
    button.setAttribute("aria-label", `Space: ${project.name}. Open its page`);
  }
  $("cd-crumb").addEventListener("click", () => {
    const project = projectOf(state.conversation);
    if (project) vscode.postMessage({ type: "openProject", id: project.id });
  });
  const firstWords = (text, n = 220) => { const flat = String(text || "").replace(/\s+/g, " ").trim(); return flat.length > n ? `${flat.slice(0, n - 1)}…` : flat; };
  function projectPage() {
    const project = projectOf(state.conversation);
    const page = el("div", "cd-project");
    const head = el("div", "cd-project-head");
    head.append(folderIcon(project), el("h2", "cd-project-name", project.name),
                action("settings-gear", "Space settings", () => openProjectPanel(project)));
    const instructions = el("button", "cd-project-card");
    instructions.type = "button";
    instructions.append(el("span", "cd-project-card-title", "Instructions"),
      el("span", "cd-project-card-text", project.instructions ? firstWords(project.instructions)
        : "Tell ChatDGC how to answer in this space: a voice, a format, what to keep in mind."));
    instructions.addEventListener("click", () => openProjectPanel(project, "instructions"));
    const files = el("div", "cd-project-card cd-project-files");
    const top = el("div", "cd-project-card-row");
    const count = (project.files || []).length;
    top.append(el("span", "cd-project-card-title", count ? `Files · ${count}` : "Files"));
    const add = el("button", "cd-edit-cancel", "Add files");
    add.type = "button";
    add.addEventListener("click", () => vscode.postMessage({ type: "projectAddFiles", id: project.id }));
    top.append(add);
    files.append(top);
    if (count) {
      const list = el("ul", "cd-chips cd-project-chips");
      list.setAttribute("aria-label", "The space's files");
      for (const file of project.files) list.append(chip(file, () => vscode.postMessage({ type: "projectRemoveFile", id: project.id, fileId: file.id })));
      files.append(list);
    } else files.append(el("span", "cd-project-card-text", "Every chat in this space reads them."));
    const cards = el("div", "cd-project-cards");
    cards.append(instructions, files);
    const memory = el("p", "cd-project-memory", project.memory === "project"
      ? "Memory: this space's only. Its chats don't see your saved memories."
      : "Memory: shared with your other chats, Work and Pips.");
    const chats = el("section", "cd-project-chats");
    chats.setAttribute("aria-label", "Chats in this space");
    chats.append(el("h3", "", "Chats"));
    const known = state.projectChats?.project === project.id ? state.projectChats.items : null;
    if (!known) {
      chats.append(el("p", "cd-project-note", "Loading…"));
      if (state.projectChatsAsked !== project.id) {
        state.projectChatsAsked = project.id;
        vscode.postMessage({ type: "projectChats", id: project.id });
      }
    } else if (!known.length) chats.append(el("p", "cd-project-note", "No chats yet. Write below to start the first one."));
    else {
      const list = el("ul", "cd-project-list");
      for (const chat of known) {
        const row = el("li");
        const open = el("button", "cd-project-chat");
        open.type = "button";
        open.append(el("span", "cd-project-chat-title", chat.title || "New chat"),
                    el("span", "cd-project-chat-preview", firstWords(chat.preview, 140)));
        open.addEventListener("click", () => vscode.postMessage({ type: "openChat", id: chat.id }));
        row.append(open);
        list.append(row);
      }
      chats.append(list);
    }
    page.append(head, cards, memory, chats);
    return page;
  }
  const PROJECT_COLORS = ["purple", "blue", "teal", "green", "yellow", "orange", "red", "pink", "gray"];
  /** Project settings, beside the page as the Sources panel is: name, colour, instructions, memory, Delete. */
  function openProjectPanel(project, focus) {
    $("cd-project-panel")?.remove();
    const panel = el("aside", "cd-panel cd-project-panel");
    panel.id = "cd-project-panel";
    panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", "Space settings");
    const back = document.activeElement;
    const done = () => { panel.remove(); (back && back.isConnected ? back : input).focus(); };
    const top = el("header", "cd-panel-head");
    const close = action("close", "Close", done);
    top.append(el("h2", "cd-panel-title", "Space settings"), close);
    const form = el("form", "cd-project-form");
    const nameLabel = el("label", "cd-field-label", "Name");
    const name = el("input", "cd-field"); name.id = "cd-project-name"; name.value = project.name; name.maxLength = 80;
    nameLabel.htmlFor = name.id;
    const colors = el("fieldset", "cd-project-colors");
    colors.append(el("legend", "cd-field-label", "Colour"));
    for (const color of PROJECT_COLORS) {
      const option = el("label", "cd-swatch");
      const radio = el("input"); radio.type = "radio"; radio.name = "cd-project-color"; radio.value = color;
      radio.checked = (project.color || "purple") === color;
      radio.setAttribute("aria-label", color);
      option.append(radio, folderIcon({ color }));
      option.title = color[0].toUpperCase() + color.slice(1);
      colors.append(option);
    }
    const instLabel = el("label", "cd-field-label", "Instructions");
    const inst = el("textarea", "cd-field cd-project-instructions"); inst.id = "cd-project-instructions"; inst.rows = 8; inst.maxLength = 8000;
    inst.value = project.instructions || ""; inst.placeholder = "How ChatDGC should answer in this space. Your own instructions still apply; these win where they differ.";
    instLabel.htmlFor = inst.id;
    const counter = el("span", "cd-field-note", "");
    const tally = () => { counter.textContent = `${inst.value.length.toLocaleString()} / 8,000`; };
    inst.addEventListener("input", tally); tally();
    const memory = el("fieldset", "cd-project-memory-choice");
    memory.append(el("legend", "cd-field-label", "Memory"));
    for (const [value, label, about] of [
      ["shared", "Shared", "Chats here use the memory you share with your other chats, Work and Pips."],
      ["project", "Space-only", "Chats here don't see your saved memories, and nothing is saved to them. They know this space's other chats."]]) {
      const option = el("label", "cd-radio");
      const radio = el("input"); radio.type = "radio"; radio.name = "cd-project-memory"; radio.value = value;
      radio.checked = (project.memory || "shared") === value;
      option.append(radio, el("span", "cd-radio-label", label), el("span", "cd-radio-about", about));
      memory.append(option);
    }
    const row = el("div", "cd-edit-actions");
    const cancel = el("button", "cd-edit-cancel", "Cancel"); cancel.type = "button"; cancel.addEventListener("click", done);
    const save = el("button", "cd-continue", "Save"); save.type = "submit";
    row.append(cancel, save);
    const remove = el("button", "cd-project-delete", "Delete space…"); remove.type = "button";
    remove.addEventListener("click", () => vscode.postMessage({ type: "projectDelete", id: project.id, name: project.name, chats: Number(project.chats) || 0 }));
    form.append(nameLabel, name, colors, instLabel, inst, counter, memory, row, remove);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (!name.value.trim()) { name.focus(); return; }
      panel.dataset.saving = "1"; save.disabled = true;
      vscode.postMessage({ type: "projectSave", id: project.id, name: name.value.trim(),
        color: form.querySelector('input[name="cd-project-color"]:checked')?.value || project.color,
        instructions: inst.value, memory: form.querySelector('input[name="cd-project-memory"]:checked')?.value || "shared" });
    });
    panel.append(top, form);
    panel.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(); } });
    document.body.append(panel);
    (focus === "instructions" ? inst : name).focus();
  }
  // ---- plugins: a card under a reply for what the model would do in one of your plugins, to confirm.
  // Nothing goes until you choose: Send it now (with your edits), Hand it to a Pip (first for something recurring),
  // or Don't. Its inputs are the model's: text only, and editable here.
  function cardFields(args, composio = false) {
    const keys = composio && Array.isArray(args?.tools) ? ["tools"] : Object.keys(args || {});
    if (keys.length > 20) return [{ key: null, kind: "json", value: JSON.stringify(args, null, 2) }];
    return keys.map((key) => {
      const v = args[key], kind = typeof v === "string" ? "text" : typeof v === "number" ? "number" : typeof v === "boolean" ? "boolean" : "json";
      return { key, kind, value: kind === "text" ? v : kind === "json" ? JSON.stringify(v, null, 2) : String(v) };
    });
  }
  /** The inputs as the user left them; says which one to fix when one won't read. */
  function editedArgs(args, values, composio = false) {
    const out = [];
    for (const [i, f] of cardFields(args, composio).entries()) {
      const raw = String(values[i] ?? "");
      if (f.kind === "text") { out.push([f.key, raw]); continue; }
      if (f.kind === "number") {
        const t = raw.trim(), n = Number(t);
        if (!/^-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(t) || !Number.isFinite(n)) throw new Error(`${f.key} needs a number.`);
        out.push([f.key, n]); continue;
      }
      if (f.kind === "boolean") {
        const b = raw.trim().toLowerCase();
        if (b !== "true" && b !== "false") throw new Error(`${f.key} needs true or false.`);
        out.push([f.key, b === "true"]); continue;
      }
      let parsed;
      try { parsed = JSON.parse(raw); } catch { throw new Error(`${f.key === null ? "The inputs" : f.key} aren't valid JSON. Check the brackets and quotes.`); }
      if (f.key === null) {
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("The inputs need to be one JSON object.");
        return parsed;
      }
      out.push([f.key, parsed]);
    }
    return composio ? { ...args, ...Object.fromEntries(out) } : Object.fromEntries(out);
  }
  const whole = (v) => (typeof v === "string" ? v : JSON.stringify(v));
  const shown = (v) => { const t = whole(v); return t.length > 400 ? `${t.slice(0, 399)}…` : t; };
  /** Each input as name and value. ``full``: every one, each in full: what a waiting card sends is in sight before
   *  Send it now (an email's recipient, subject and body), never cut and never one click away. */
  function inputList(pairs, full) {
    const list = el("dl", "cd-card-inputs");
    for (const [key, value] of full ? pairs : pairs.slice(0, 12)) list.append(el("dt", "", key), el("dd", "", full ? whole(value) : shown(value)));
    return list;
  }
  /** What a card sends, in full, one click away: the list above it is a summary (Edit isn't needed to see it). */
  function sentInputs(tool, args, open = false) {
    const box = el("details", "cd-card-sent");
    box.open = open;
    const text = globalThis.DgcPluginCalls ? globalThis.DgcPluginCalls.sent(tool, args) : JSON.stringify(args || {}, null, 2);
    box.append(el("summary", "", "Inputs as sent"), el("pre", "", text));
    return box;
  }
  function composioAction(call) {
    const slug = typeof call?.tool_slug === "string" ? call.tool_slug : "";
    const [prefix, ...rest] = slug.split("_");
    const app = ({ GMAIL: "Gmail", GOOGLECALENDAR: "Google Calendar", GOOGLEDRIVE: "Google Drive",
      GOOGLECONTACTS: "Google Contacts", OUTLOOK: "Outlook", NOTION: "Notion", FIGMA: "Figma" })[prefix] ||
      (prefix ? prefix[0] + prefix.slice(1).toLowerCase() : "App");
    const action = rest.length ? rest.map(s => s.toLowerCase()).join(" ").replace(/^./, c => c.toUpperCase()) : "Action";
    const args = call?.arguments && typeof call.arguments === "object" && !Array.isArray(call.arguments) ? call.arguments : {};
    const count = Number.isSafeInteger(args.max_results) && args.max_results > 0 ? args.max_results : null;
    const labels = Array.isArray(args.label_ids) ? args.label_ids.filter(s => typeof s === "string" && s.length < 40) : [];
    const detail = slug === "GMAIL_FETCH_EMAILS" && count ? `${count} from ${labels.length === 1 ? labels[0][0] + labels[0].slice(1).toLowerCase() : "mail"}`
      : count ? `up to ${count} results` : "";
    return [app, action, detail, "through Composio"].filter(Boolean).join(" · ");
  }
  // A file the reply made (made.py), such as report.docx: what it is, Open, Save a copy…, and the file's menu.
  const MADE = { docx: ["Word document", "DOCX"], pdf: ["PDF", "PDF"], xlsx: ["Excel workbook", "XLSX"],
                 pptx: ["PowerPoint presentation", "PPTX"], csv: ["CSV", "CSV"], md: ["Markdown", "MD"],
                 png: ["Image", "PNG"], jpg: ["Image", "JPG"], webp: ["Image", "WEBP"] };
  function fileCard(message, file) {
    const [label, badge] = MADE[file.format] || ["File", "FILE"];
    // The shared card (media/shared/doccard.css, ui-04): its tile, its name over a quiet line, and Open over the card.
    const box = el("div", "cd-file dgc-doc-card");
    box.dataset.tone = String(file.format || "");
    // An image the reply made (generate_image): the picture itself, as an attached image shows, then its card.
    if (file.kind === "image" && !file.removed && /^att_[a-f0-9]{32}$/.test(file.id || "")) {
      box.classList.add("cd-file-image");
      const made = (Array.isArray(message.files) ? message.files : []).filter((f) => f?.kind === "image" && !f.removed && /^att_[a-f0-9]{32}$/.test(f.id || ""));
      box.append(thumb(file, made.length ? made : [file], message.id));
    }
    box.dataset.format = String(file.format || "");
    if (file.removed) box.dataset.removed = "true";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", `${file.name || "file"}, ${label}`);
    // Its mark is a small sheet of its kind, its name on a coloured tab (media/shared/filesheet.js).
    const sheets = window.DgcFileSheet, tile = el("span", "cd-file-badge dgc-doc-tile", sheets ? "" : badge);
    if (sheets) { tile.classList.add("has-sheet"); tile.setAttribute("aria-hidden", "true"); tile.innerHTML = sheets.forFile(file.format || file.kind, file.name); }
    box.append(tile);
    const words = el("div", "cd-file-words dgc-doc-words");
    words.append(el("strong", "cd-file-name dgc-doc-name", file.name || "file"));
    const pages = Number(file.pages) || 0;
    const meta = [label, Number(file.size) ? sizeText(Number(file.size)) : "", pages ? `${pages} page${pages === 1 ? "" : "s"}` : ""];
    words.append(el("small", "cd-file-meta dgc-doc-meta", file.removed ? "Deleted from your Library" : meta.filter(Boolean).join(" · ")));
    if (file.note && !file.removed) words.append(el("small", "cd-file-note", String(file.note)));
    box.append(words);
    if (!file.removed) {
      const buttons = el("div", "cd-file-actions dgc-doc-acts");
      const open = el("button", "cd-continue cd-file-open dgc-doc-open", "Open");
      open.type = "button";
      open.setAttribute("aria-label", `Open ${file.name || "the file"}`);
      if (file.kind === "image") open.dataset.picOpen = "";     // a folded block's Open opens the picture, as this does
      // A picture's card opens the picture large in the chat (its pop-up has Open in editor); any other file, in its app.
      open.addEventListener("click", () => {
        if (file.kind === "image" && /^att_[a-f0-9]{32}$/.test(file.id || "") && window.DgcPicturePop) {
          const made = (Array.isArray(message.files) ? message.files : []).filter((f) => f?.kind === "image" && !f.removed && /^att_[a-f0-9]{32}$/.test(f.id || ""));
          openChatPicture(made.length ? made : [file], made.find((f) => f.id === file.id) || file, open, message.id);
        } else vscode.postMessage({ type: "fileOpen", messageId: message.id, fileId: file.id, name: file.name });
      });
      const save = el("button", "cd-edit-cancel cd-file-save", "Save a copy…");
      save.type = "button";
      // Save a copy: the host hands this page the file, which saves it on the person's computer (media/shared/download.js).
      save.addEventListener("click", () => { window.DgcDownload?.ask(save); vscode.postMessage({ type: "fileSave", messageId: message.id, fileId: file.id, name: file.name }); });
      // Save a copy is the round download icon; its words stay for a tip and a screen reader.
      if (sheets) { save.className = "cd-file-save dgc-doc-dl"; save.title = "Save a copy…"; save.innerHTML = `<span class="dgc-doc-dl-word">Save a copy…</span>${sheets.DOWNLOAD}`; }
      buttons.append(open);
      if (sheets) buttons.insertAdjacentHTML("beforeend", sheets.openPill());
      buttons.append(save);
      if (file.kind === "image" && state.libraryOffered) buttons.append(libraryButton(file.id));
      if (file.kind === "image") {
        // A picture the chat made is in DGC's own folder: this puts a copy in the project (assets/, or where you pick).
        const project = el("button", "cd-edit-cancel cd-file-project", "Save to project…");
        project.type = "button"; project.title = "Save a copy into the open project (assets/ unless you choose another place)";
        project.addEventListener("click", () => vscode.postMessage({ type: "fileSave", messageId: message.id, fileId: file.id, name: file.name, project: true }));
        buttons.append(project);
      }
      box.append(buttons);
      keptFile(box, message, file, "dgc", buttons);
    }
    return box;
  }
  // ---- a file's menu on its card in the chat (media/shared/filemenu.js, the Library's own): a "…" on the card and a
  // right-click on it, with the keyboard. Open · Open in editor · Save a copy… · Copy · Copy path · Reveal in file
  // manager; what a kind can't do is shown off, with why. Every file here is one DGC keeps for the chat (what you
  // attached, what a reply made): the host is told the file's id and which of the six, never a place on disk.
  const keptFiles = new WeakMap();
  function keptFile(card, message, file, side, into = null) {
    const FM = window.DgcFileMenu;
    if (!FM || file.removed || !/^att_[a-f0-9]{32}$/.test(String(file.id || ""))) return;
    const name = String(file.name || "file");
    keptFiles.set(card, { name, message: message.id, id: file.id, picture: file.kind === "image" });
    FM.mark(card, { name, side, into });
  }
  // Inline touches in what you type and what you read (media/shared/inline.js), as in Work and a Pip's chat: a colour's
  // swatch, shortcuts as keys, a time with a zone in this computer's time, codes that copy on a click. A chat has no
  // project: a commit's hash and an issue's number stay words.
  window.DgcInline?.watch(document, { rules: [{ sel: ".text.cd-body", times: true }, { sel: ".cd-bubble" }], copy: (text) => vscode.postMessage({ type: "copy", text }) });
  window.DgcFileMenu?.listen(log, (card) => {
    const FM = window.DgcFileMenu, f = keptFiles.get(card);
    if (!f) return null;
    // (A picture is one whatever its name says: one you pasted may have none.)
    const why = (act) => (f.picture ? (act === "editor" ? FM.whyPicture(act, "chat") : act === "path" || act === "reveal" ? FM.KEPT : "") : FM.whyKept(f.name, act));
    return { name: f.name, why, onPick: (act) => {
      fileActFrom = card.querySelector(".dgc-file-more");
      if (act === "save") window.DgcDownload?.ask(fileActFrom);
      vscode.postMessage({ type: "fileAct", act, messageId: f.message, fileId: f.id, name: f.name, ...(f.picture ? { picture: true } : {}) });
    } };
  });
  var fileActFrom = null;               // the "…" whose pick the host answers (a picture to copy, a word to say)

  // ---- a picture of the chat, opened large over it (media/shared/picturepop.js), and Save to Library ----------------
  // A picture is in the Library when DGC made it (generate_image) or someone kept it: the host asks, by its id, once,
  // and the button says "In Library" (off) then. Save to Library keeps it there, kept by you (dgc/image_keep.py).
  const pictureLibrary = new Map();      // attachment id -> "in" | "can" | "saving" | "asked"
  const libraryWaiting = new Map();      // attachment id -> [resolve]
  function libraryState(id) {
    const known = pictureLibrary.get(id);
    if (!known) { pictureLibrary.set(id, "asked"); vscode.postMessage({ type: "libraryPicture", fileId: id, keep: false }); return "can"; }
    return known === "asked" ? "can" : known;
  }
  function libraryButton(id) {
    const button = el("button", "dgc-doc-lib");
    button.type = "button"; button.dataset.libId = id;
    button.innerHTML = window.DgcIcons?.html("library") || "";
    paintLibrary(button, libraryState(id));
    button.addEventListener("click", () => { if (!button.disabled) void keepPicture(id, button); });
    return button;
  }
  function paintLibrary(button, now) {
    const words = now === "in" ? "In Library" : now === "saving" ? "Saving to Library…" : "Save to Library";
    button.disabled = now === "in" || now === "saving";
    button.title = words; button.setAttribute("aria-label", words);
  }
  function keepPicture(id, from) {
    pictureLibrary.set(id, "saving");
    for (const b of document.querySelectorAll(`.dgc-doc-lib[data-lib-id="${CSS.escape(id)}"]`)) paintLibrary(b, "saving");
    vscode.postMessage({ type: "libraryPicture", fileId: id, keep: true });
    return new Promise((resolve) => {
      libraryWaiting.set(id, [...(libraryWaiting.get(id) || []), resolve]);
    }).then((answer) => { if (from?.isConnected && answer.in_library) window.DgcDownload?.said(from, "Saved to Library"); return answer; });
  }
  function libraryAnswer(msg) {
    const id = String(msg.fileId || "");
    if (!/^att_[a-f0-9]{32}$/.test(id)) return;
    const now = msg.in_library === true ? "in" : "can";
    pictureLibrary.set(id, now);
    for (const b of document.querySelectorAll(`.dgc-doc-lib[data-lib-id="${CSS.escape(id)}"]`)) paintLibrary(b, now);
    const pop = window.DgcPicturePop?.current();
    if (pop?.el.dataset.chatPictures) (pop.pictures || []).forEach((p, i) => { if (p.id === id) pop.set(i, { library: now }); });
    for (const resolve of libraryWaiting.get(id) || []) resolve({ in_library: now === "in", kept: msg.kept === true });
    libraryWaiting.delete(id);
    if (msg.error) showNotice(String(msg.error), "info");
  }
  function openChatPicture(group, item, opener, messageId) {
    const Pop = window.DgcPicturePop;
    if (!Pop) return;
    const list = group.filter((f) => /^att_[a-f0-9]{32}$/.test(String(f?.id || "")));
    const pictures = list.map((f) => ({ id: f.id, src: images.get(f.id)?.data || "", name: String(f.name || "Picture"), bytes: Number(f.size) || 0,
                                        mime: String(f.mime || ""), library: state.libraryOffered ? libraryState(f.id) : "" }));
    const pop = Pop.open({ pictures, index: Math.max(0, list.indexOf(item)), opener,
      onLibrary: state.libraryOffered ? (p) => keepPicture(p.id, pop?.el.querySelector('[data-act="library"]')) : null,
      // Open in editor: the old way, a copy in the editor's own picture viewer.
      onEditor: (p) => vscode.postMessage({ type: "fileOpen", messageId, fileId: p.id, name: p.name }) });
    if (pop) { pop.el.dataset.chatPictures = "1"; pop.pictures = pictures; }
  }

  // ---- artifacts a reply made or changed (message.artifacts: a deck, a sheet, a dashboard, a page): a card each, which
  // opens it in its panel or exports it. They're kept with the reply, so they come back with the chat; what each one
  // is now (a later version, a new title, removed) comes from artifactChanged and, after a reload, artifactViews.
  const ARTIFACT_ICON = { doc: "file-text", slides: "preview", sheet: "table", dashboard: "dashboard", page: "browser", checklist: "checklist", design: "symbol-color" };
  const ARTIFACT_KIND = { doc: "Document", slides: "Slides", sheet: "Spreadsheet", dashboard: "Dashboard", page: "Page", checklist: "Checklist", design: "Design" };
  // (A design's own words for its formats: its zip holds a picture of each artboard, its PDF a page for each.)
  const DESIGN_FORMAT = { zip: "Every artboard as pictures (.zip)", pdf: "PDF, an artboard a page", html: "The canvas as a web page (.html)" };
  const ARTIFACT_FORMAT = { docx: "Word document (.docx)", pdf: "PDF", md: "Markdown (.md)", pptx: "PowerPoint (.pptx)", html: "Web page (.html)",
                            xlsx: "Excel workbook (.xlsx)", csv: "CSV (first sheet)", zip: "Zip of its files (.zip)" };
  const artifactsNow = new Map();          // id -> the artifact as last heard (null: removed)
  let artifactsOffer = null;
  function artifactFormats(card) {
    const now = artifactsNow.get(card.id);
    const own = Array.isArray(now?.exports) && now.exports.length ? now.exports : Array.isArray(card.exports) ? card.exports : [];
    return own.length ? own : Array.isArray(artifactsOffer?.exports?.[card.type]) ? artifactsOffer.exports[card.type] : [];
  }
  let artifactMenu = null;
  function closeArtifactMenu(focus) {
    if (!artifactMenu) return;
    artifactMenu.menu.hidden = true; artifactMenu.button.setAttribute("aria-expanded", "false");
    if (focus) artifactMenu.button.focus();
    artifactMenu = null;
  }
  document.addEventListener("click", (e) => {
    if (artifactMenu && !artifactMenu.menu.contains(e.target) && !artifactMenu.button.contains(e.target)) closeArtifactMenu(false);
  });
  function artifactCard(card) {
    if (!card || !/^ar_[a-f0-9]{16}$/.test(String(card.id || "")) || !ARTIFACT_KIND[card.type]) return null;
    const box = el("div", "cd-file cd-artifact dgc-doc-card");
    box.dataset.artifact = card.id;
    box.dataset.type = card.type;
    box.dataset.tone = card.type;
    box.setAttribute("role", "group");
    paintArtifact(box, card);
    return box;
  }
  function paintArtifact(box, card) {
    const now = artifactsNow.get(card.id);
    const removed = now === null;
    const shown = now || card;
    const kind = ARTIFACT_KIND[card.type];
    if (removed) box.dataset.removed = "true"; else delete box.dataset.removed;     // .cd-file[data-removed] dims it
    box.setAttribute("aria-label", `${kind}: ${shown.title || kind}`);
    const sheets = window.DgcFileSheet, mark = el("span", "cd-file-badge cd-artifact-badge dgc-doc-tile");
    if (sheets) { mark.classList.add("has-sheet"); mark.setAttribute("aria-hidden", "true"); mark.innerHTML = sheets.html(card.type); }
    else mark.append(icon(ARTIFACT_ICON[card.type]));
    const words = el("div", "cd-file-words dgc-doc-words");
    words.append(el("strong", "cd-file-name dgc-doc-name", shown.title || kind));
    const did = card.op === "made" ? "made" : card.op === "restored" ? "restored" : "changed";
    const version = Number(shown.version) || Number(card.version) || 1;
    const moved = now && Number(now.version) > Number(card.version);
    words.append(el("small", "cd-file-meta dgc-doc-meta", removed ? `${kind} · removed: it's in DGC's trash, where it can be recovered`
      : moved ? `${kind} · ${did} here as version ${card.version} · now version ${version}` : `${kind} · ${did} · version ${version}`));
    const buttons = el("div", "cd-file-actions dgc-doc-acts");
    if (!removed) {
      const open = el("button", "cd-continue cd-artifact-open dgc-doc-open", "Open");
      open.type = "button";
      open.setAttribute("aria-label", `Open ${shown.title || kind}`);
      open.addEventListener("click", () => vscode.postMessage({ type: "artifactOpen", id: card.id, artifactType: card.type, title: shown.title || "" }));
      buttons.append(open);
      if (sheets) buttons.insertAdjacentHTML("beforeend", sheets.openPill());
      const formats = artifactFormats(card);
      if (formats.length) {
        const wrap = el("span", "cd-artifact-export");
        const button = el("button", "cd-edit-cancel cd-artifact-export-button");
        button.type = "button";
        button.setAttribute("aria-haspopup", "menu"); button.setAttribute("aria-expanded", "false");
        if (sheets) { button.className = "cd-artifact-export-button dgc-doc-dl"; button.title = "Download"; button.innerHTML = `<span class="dgc-doc-dl-word">Download</span>${sheets.DOWNLOAD}`; }
        else button.append(el("span", "", "Download"), icon("chevron-down"));
        const menu = el("span", "cd-artifact-menu dgc-popover");
        menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", "Download as"); menu.hidden = true;
        for (const format of formats) {
          const item = el("button", "cd-artifact-menu-item", (card.type === "design" && DESIGN_FORMAT[format]) || ARTIFACT_FORMAT[format] || format.toUpperCase());
          item.type = "button"; item.setAttribute("role", "menuitem"); item.dataset.format = format;
          item.addEventListener("click", () => {
            closeArtifactMenu(true);
            window.DgcDownload?.ask(button);
            vscode.postMessage({ type: "artifactExport", id: card.id, format, artifactType: card.type, title: shown.title || "", exports: formats });
          });
          menu.append(item);
        }
        menu.addEventListener("keydown", (e) => {
          const items = [...menu.querySelectorAll("button")];
          const at = items.indexOf(document.activeElement);
          if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeArtifactMenu(true); }
          else if (e.key === "ArrowDown") { e.preventDefault(); items[(at + 1) % items.length].focus(); }
          else if (e.key === "ArrowUp") { e.preventDefault(); items[(at - 1 + items.length) % items.length].focus(); }
          else if (e.key === "Tab") closeArtifactMenu(false);
        });
        button.addEventListener("click", (e) => {
          e.stopPropagation();
          if (artifactMenu?.menu === menu) { closeArtifactMenu(true); return; }
          closeArtifactMenu(false);
          menu.hidden = false; button.setAttribute("aria-expanded", "true");
          artifactMenu = { menu, button };
          menu.querySelector("button")?.focus();
        });
        wrap.append(button, menu);
        buttons.append(wrap);
      }
    }
    box.replaceChildren(mark, words, buttons);
  }
  /** What an artifact is now, on every card that shows it. */
  function artifactHeard(id, now) {
    artifactsNow.set(id, now);
    for (const box of document.querySelectorAll(".cd-artifact")) {
      if (box.dataset.artifact !== id) continue;
      const card = state.messages.flatMap((m) => (Array.isArray(m.artifacts) ? m.artifacts : [])).find((a) => a.id === id)
        || { id, type: box.dataset.type, title: now?.title || "", version: now?.version || 1, op: "changed" };
      const focused = box.contains(document.activeElement) ? document.activeElement.className : "";
      paintArtifact(box, card);
      if (focused) box.querySelector(`.${focused.split(" ")[0]}`)?.focus();
    }
  }

  // ---- the Output chip (ready.capabilities.artifacts): what the next reply should make. Auto is never sent; a choice
  // goes with one message and the chip is Auto again, as Deep research is.
  const OUTPUT_CHOICES = [
    ["auto", "Auto", "The model picks what to make, if anything", "sparkle"],
    ["document", "Document", "A document to keep editing", "file-text"],
    ["slides", "Slides", "A deck to present", "preview"],
    ["spreadsheet", "Spreadsheet", "A sheet, formulas and all", "table"],
    ["page", "Page", "One self-contained web page", "browser"],
    ["dashboard", "Dashboard", "Charts over data you allow", "dashboard"],
    ["checklist", "Checklist", "Steps, ticked off as they are done", "checklist"],
    ["design", "Design", "Screens drawn on a canvas", "symbol-color"],
  ];
  const outputButton = $("cd-output"), outputMenu = $("cd-output-menu");
  function outputOffered(offer) {
    artifactsOffer = offer && typeof offer === "object" && Number(offer.version) >= 1 ? offer : null;
    $("cd-output-wrap").hidden = !artifactsOffer;
    if (!artifactsOffer) { closeOutputMenu(false); outputChoice("auto"); }
  }
  function outputChoice(value) {
    const choice = OUTPUT_CHOICES.find(([v]) => v === value) || OUTPUT_CHOICES[0];
    state.output = choice[0];
    const on = state.output !== "auto";
    outputButton.setAttribute("aria-pressed", String(on));
    $("cd-output-icon").className = `codicon codicon-${on ? choice[3] : "output"}`;
    const label = $("cd-output-label");
    label.replaceChildren(...(on ? [el("span", "cd-output-prefix", "Artifact: "), el("span", "", choice[1])] : [el("span", "", "Artifact")]));
    outputButton.setAttribute("aria-label", on ? `Artifact: ${choice[1]}, for the next reply` : "Artifact: Auto. The model picks");
    outputButton.title = on ? `Artifact: ${choice[1]} for the next reply (then Auto again)` : "Artifact: what the next reply should make. Auto lets the model pick";
  }
  function closeOutputMenu(focus) {
    if (outputMenu.hidden) return;
    outputMenu.hidden = true; outputButton.setAttribute("aria-expanded", "false");
    if (focus) outputButton.focus();
  }
  function openOutputMenu() {
    const listed = Array.isArray(artifactsOffer?.outputs) ? artifactsOffer.outputs : [];
    outputMenu.replaceChildren(el("span", "cd-output-head dgc-menu-head", "Make, with the next reply"), ...OUTPUT_CHOICES
      .filter(([value]) => value === "auto" || !listed.length || listed.includes(value))
      .map(([value, label, desc, glyph]) => {
        const row = el("button", "cd-output-item dgc-menu-row");
        row.type = "button"; row.setAttribute("role", "menuitemradio"); row.setAttribute("aria-checked", String(value === state.output));
        row.dataset.output = value;
        row.append(menuIcon(glyph), el("span", "cd-output-name dgc-menu-label", label), el("span", "cd-output-desc dgc-menu-hint", desc));
        row.addEventListener("click", () => { outputChoice(value); closeOutputMenu(true); });
        return row;
      }));
    outputMenu.hidden = false; outputButton.setAttribute("aria-expanded", "true");
    (outputMenu.querySelector('[aria-checked="true"]') || outputMenu.querySelector("button"))?.focus();
  }
  outputButton.addEventListener("click", (e) => { e.stopPropagation(); if (outputMenu.hidden) openOutputMenu(); else closeOutputMenu(true); });
  // The keys every menu answers, as in Work and a Pip's chat (media/shared/menu.js).
  window.DgcMenu?.keys(outputMenu, { close: closeOutputMenu, trigger: outputButton });
  document.addEventListener("click", (e) => { if (!outputMenu.hidden && !outputMenu.contains(e.target) && !outputButton.contains(e.target)) closeOutputMenu(false); });

  // ---- a folder this chat reads (ready.capabilities.chatdgc.folder): the Folder chip beside Output. The chat reads the
  // folder with read-only tools and never writes there. Continue in Work (the chip's menu, and the header once there is
  // something to carry) brings a brief of the chat to a Work session in that folder, in its prompt box, unsent. VS Code's
  // own picker chooses the folder (the host shows it): the page asks for it, and says to take it away, never names one.
  // Function declarations and $() at call time: controls() reaches folderChrome() before this part of the page has run.
  /** The last part of a path, Windows or not: what the chip shows ("uploads"). */
  function folderName(path) {
    const text = String(path || "");
    return text.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || text;
  }
  /** Why Continue in Work can't go now, or "" when it can. */
  function workBlocked() {
    if (!state.folder) return "Choose a folder first";
    if (!state.conversation || !(state.messages.length || state.earlier)) return "Send a message first";
    if (state.briefing) return "Writing the brief…";
    if (busyNow()) return "When the reply finishes";
    if (readOnly()) return "Open here first";
    return "";
  }
  function folderOffered(on) {
    state.folderOn = !!on;
    if (!state.folderOn) { closeFolderMenu(false); state.folderBusy = false; }
    folderChrome();
    placeholder();
  }
  /** The chip and the header's Continue in Work, as the chat is now. controls() calls it on every keystroke: it only
   *  writes what changed. */
  function folderChrome() {
    const button = $("cd-folder"), work = $("cd-work");
    if (!button || !work) return;
    const set = state.folderOn && !!state.folder, name = set ? folderName(state.folder) : "";
    $("cd-folder-wrap").hidden = !state.folderOn;
    const write = (node, key, value) => { if (node.getAttribute(key) !== value) node.setAttribute(key, value); };
    const label = $("cd-folder-label"), glyph = $("cd-folder-icon");
    if (label.textContent !== (set ? name : "Folder")) label.textContent = set ? name : "Folder";
    const shape = `codicon codicon-${set ? "folder-opened" : "folder"}`;
    if (glyph.className !== shape) glyph.className = shape;
    write(button, "aria-pressed", String(set));
    if (set) write(button, "aria-haspopup", "menu");
    else { button.removeAttribute("aria-haspopup"); button.removeAttribute("aria-expanded"); }
    write(button, "aria-label", set ? `Folder: ${name}. This chat reads it` : "Folder: give this chat a folder to read");
    const tip = set ? `${state.folder}\nThis chat reads this folder and never changes it.`
      : "Folder: give this chat a folder to read. It reads the files there and never changes them";
    if (button.title !== tip) button.title = tip;
    write(button, "aria-busy", String(state.folderBusy));
    // Continue in Work in the header: once the chat has a folder and something to carry.
    work.hidden = !(set && !!state.conversation && (state.messages.length > 0 || state.earlier > 0));
    const blocked = workBlocked();
    work.disabled = !!blocked;
    write(work, "aria-busy", String(state.briefing));
    const words = $("cd-work-label");
    if (words.dataset.state !== String(state.briefing)) {
      words.dataset.state = String(state.briefing);
      words.replaceChildren(...(state.briefing ? [el("span", "", "Writing the brief…")]
        : [el("span", "cd-work-more", "Continue in "), el("span", "", "Work")]));
      $("cd-work-icon").className = state.briefing ? "codicon codicon-loading codicon-modifier-spin" : "codicon codicon-arrow-right";
    }
    write(work, "aria-label", state.briefing ? "Writing a brief of this chat for Work" : `Continue in Work, in ${name}`);
    const workTip = state.briefing ? "Writing a brief of this chat for a Work session in its folder…"
      : blocked ? `Continue in Work: ${blocked.toLowerCase()}.`
      : `Continue in Work: a coding session in ${name} that starts from a brief of this chat. You read it and send it.`;
    if (work.title !== workTip) work.title = workTip;
  }
  function closeFolderMenu(focus) {
    const menu = $("cd-folder-menu");
    if (!menu || menu.hidden) return;
    menu.hidden = true;
    $("cd-folder").setAttribute("aria-expanded", "false");
    if (focus) $("cd-folder").focus();
  }
  function folderItem(glyph, name, desc, action, blocked = "") {
    const row = el("button", "cd-output-item cd-folder-item dgc-menu-row");
    row.type = "button"; row.setAttribute("role", "menuitem"); row.dataset.folderAction = action;
    if (blocked) row.setAttribute("aria-disabled", "true");      // focusable, said as unavailable, does nothing
    row.append(menuIcon(glyph), el("span", "cd-output-name dgc-menu-label", name), el("span", "cd-output-desc dgc-menu-hint", blocked || desc));
    row.addEventListener("click", () => {
      if (row.getAttribute("aria-disabled") === "true") return;
      closeFolderMenu(action !== "work");
      if (action === "pick") pickFolder();
      else if (action === "remove") removeFolder();
      else continueInWork();
    });
    return row;
  }
  function openFolderMenu() {
    const menu = $("cd-folder-menu");
    const where = el("span", "cd-folder-path", state.folder);
    where.title = state.folder;
    menu.replaceChildren(el("span", "cd-output-head dgc-menu-head", "This chat reads"), where,
      el("span", "cd-folder-note", "Its files, to answer from. It never changes them."),
      folderItem("arrow-right", "Continue in Work", "Code in that folder", "work", workBlocked()),
      folderItem("folder-opened", "Choose another folder…", "", "pick"),
      folderItem("close", "Remove folder", "It stops reading it", "remove"));
    menu.hidden = false;
    $("cd-folder").setAttribute("aria-expanded", "true");
    menu.querySelector("button")?.focus();
  }
  function pickFolder() {
    if (state.folderBusy || readOnly() || !state.folderOn) return;
    state.folderBusy = true; folderChrome();
    vscode.postMessage({ type: "folderPick" });
  }
  function removeFolder() {
    if (state.folderBusy || readOnly() || !state.folder) return;
    state.folderBusy = true; folderChrome();
    vscode.postMessage({ type: "folderSet", folder: "" });
  }
  /** Continue in Work: the brief is a model's summary of the chat, so the chat is busy with it as with Compact now. */
  function continueInWork() {
    if (workBlocked()) return;
    hideNotice();
    state.briefing = true; state.compacting = true;
    render(); controls();
    vscode.postMessage({ type: "workBrief" });
  }
  $("cd-folder").addEventListener("click", (e) => {
    e.stopPropagation();
    if (!state.folder) { pickFolder(); return; }
    if ($("cd-folder-menu").hidden) openFolderMenu(); else closeFolderMenu(true);
  });
  window.DgcMenu?.keys($("cd-folder-menu"), { close: closeFolderMenu, trigger: () => $("cd-folder") });
  document.addEventListener("click", (e) => {
    const menu = $("cd-folder-menu");
    if (!menu.hidden && !menu.contains(e.target) && !$("cd-folder").contains(e.target)) closeFolderMenu(false);
  });
  $("cd-work").addEventListener("click", continueInWork);

  /** A canvas the reply made or changed: it's open in an editor beside the chat; Open brings it back. */
  function canvasCard(canvas) {
    const box = el("div", "cd-file cd-canvas dgc-doc-card");
    box.dataset.kind = String(canvas.kind || "document");
    box.dataset.tone = canvas.kind === "code" ? "code" : "document";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", `Canvas: ${canvas.title || "Canvas"}`);
    const sheets = window.DgcFileSheet, mark = el("span", "cd-file-badge cd-canvas-badge dgc-doc-tile");
    if (sheets) { mark.classList.add("has-sheet"); mark.setAttribute("aria-hidden", "true"); mark.innerHTML = sheets.html(canvas.kind === "code" ? "code" : "doc"); }
    else mark.append(icon(canvas.kind === "code" ? "code" : "file-text"));
    box.append(mark);
    const words = el("div", "cd-file-words dgc-doc-words");
    words.append(el("strong", "cd-file-name dgc-doc-name", canvas.title || "Canvas"));
    const what = canvas.kind === "code" ? `${canvas.language && canvas.language !== "text" ? canvas.language[0].toUpperCase() + canvas.language.slice(1) + " code" : "Code"}` : "Document";
    words.append(el("small", "cd-file-meta dgc-doc-meta", `Canvas \u00b7 ${what} \u00b7 ${canvas.op === "created" ? "made" : "changed"}, version ${Number(canvas.version) || 1}`));
    box.append(words);
    const buttons = el("div", "cd-file-actions dgc-doc-acts");
    const open = el("button", "cd-continue cd-canvas-open dgc-doc-open", "Open");
    open.type = "button";
    open.setAttribute("aria-label", `Open ${canvas.title || "the canvas"}`);
    open.addEventListener("click", () => vscode.postMessage({ type: "canvasOpen", canvasId: canvas.id }));
    buttons.append(open);
    if (sheets) buttons.insertAdjacentHTML("beforeend", sheets.openPill());
    box.append(buttons);
    return box;
  }

  /** The mark at the head of a plugin's card: its logo, as "Used [logo] Composio" under the reply has it. The logo is
   *  always the plugin DGC calls (Composio's for Composio's tools, never the app inside it); its first letter only
   *  when it has none. */
  function cardMark(card, plugin) {
    const mark = el("span", "cd-card-mark");
    const id = String(card.plugin || "");
    const src = PLUGIN_ID.test(id) && card.kind !== "image" ? pluginLogos.get(id) : "";
    if (PLUGIN_ID.test(id) && card.kind !== "image") { mark.dataset.pluginMark = id; wantLogo(id); }
    if (src) { mark.classList.add("has-logo"); const img = logoImage(src); mark.append(img); globalThis.DgcPluginCalls?.backdrop(img, mark); }
    else mark.textContent = plugin.slice(0, 1).toUpperCase();
    return mark;
  }
  // A video card (generate_video): its price before anything is sent, then its job as the shared player draws it
  // (media/videoPlayer.js). One figure per job, kept across redraws, so a playing video isn't reloaded.
  const videoFigures = new Map();
  function videoJob(card) {
    const view = card.job_view || {};
    const state = card.status === "running" ? (view.state && !["done", "failed", "cancelled"].includes(view.state) ? view.state : "running")
      : card.status === "done" ? "done" : card.status === "cancelled" ? "cancelled" : card.status === "failed" ? "failed" : view.state;
    return { ...view, id: card.job || view.id, state, ...(card.video ? { result: card.video } : {}),
      ...(card.status === "failed" && !view.error ? { error: { message: card.error || "" } } : {}) };
  }
  function videoCard(message, card, live) {
    const box = el("div", "cd-card cd-video-card");
    box.dataset.action = card.id; box.dataset.status = card.status || "waiting";
    box.setAttribute("role", "group");
    const facts = card.card || {};
    const label = facts.label || card.plugin_name || "the video generator";
    box.setAttribute("aria-label", `A video with ${label}`);
    const head = el("div", "cd-card-head");
    head.append(cardMark({ ...card, kind: "image" }, label));
    const words = el("div", "cd-card-words");
    const waiting = card.status === "waiting";
    words.append(el("strong", "", waiting ? `Make this video with ${label}?` : `A video with ${label}`));
    if (waiting) {
      words.append(el("small", "", [facts.facts, facts.this_month ? `this month ${facts.this_month}` : "", facts.minutes,
        "nothing is made until you send it."].filter(Boolean).join(" · ")));
    }
    head.append(words);
    box.append(head);
    if (!waiting && card.job && window.DgcVideo) {
      const job = videoJob(card);
      let fig = videoFigures.get(job.id);
      if (!fig || fig._disposed) { fig = window.DgcVideo.figure(job); videoFigures.set(job.id, fig); }
      else window.DgcVideo.update(job);
      box.append(fig);
      // A made video folds away as pictures do: its card under one header row.
      return foldPictures(`chat:${message.id}:video-${card.id}`, box,
        { videos: 1, label: String(card.arguments?.prompt || facts.prompt || "") });
    }
    if (!waiting) {
      box.append(el("p", `cd-card-status cd-card-${card.status}`, card.status === "dismissed" ? "Not made."
        : card.status === "failed" ? `Didn't go: ${card.error || "no answer."}` : String(card.answer || "")));
      return box;
    }
    const editing = state.cardEdit[card.id];
    const args = card.arguments || {};
    if (editing) {
      const form = el("div", "cd-card-fields");
      const input = changes(el("textarea", "cd-field"));
      input.id = `cd-card-${card.id}-prompt`; input.rows = 3; input.dataset.keep = input.id;
      input.value = editing.values[0] ?? String(args.prompt || "");
      input.addEventListener("input", () => { editing.values[0] = input.value; editing.error = ""; });
      const lab = el("label", "cd-field-label", "The prompt"); lab.htmlFor = input.id;
      form.append(lab, input);
      if (editing.error) form.append(el("p", "cd-card-error", editing.error));
      box.append(form);
    } else if (args.prompt) {
      box.append(el("blockquote", "perm-prompt", String(args.prompt)));
    }
    if (facts.note) box.append(el("p", "cd-card-note", String(facts.note)));
    const busy = state.cardBusy[card.id], off = live || !!busy;
    const row = el("div", "cd-card-actions");
    const send = el("button", "cd-continue", busy === "sending" ? "Starting it…" : `Make it · ${card.price || ""}`.replace(/ · $/, ""));
    send.type = "button"; send.title = `Make it with ${label} now`;
    send.addEventListener("click", () => {
      const edited = state.cardEdit[card.id] ? { ...args, prompt: String(state.cardEdit[card.id].values[0] || "").trim() } : null;
      if (edited && !edited.prompt) { state.cardEdit[card.id].error = "Say what happens in the clip."; update(message.id); return; }
      state.cardBusy[card.id] = "sending"; update(message.id);
      vscode.postMessage({ type: "actionRun", messageId: message.id, actionId: card.id, ...(edited ? { arguments: edited } : {}) });
    });
    const edit = el("button", "cd-edit-cancel", editing ? "Undo changes" : "Edit"); edit.type = "button";
    edit.addEventListener("click", () => {
      if (state.cardEdit[card.id]) delete state.cardEdit[card.id];
      else state.cardEdit[card.id] = { values: [String(args.prompt || "")], error: "" };
      update(message.id);
    });
    const no = el("button", "cd-edit-cancel", "Don't"); no.type = "button";
    no.addEventListener("click", () => { state.cardBusy[card.id] = "dismissing"; update(message.id);
      vscode.postMessage({ type: "actionDismiss", messageId: message.id, actionId: card.id }); });
    row.append(send, edit, no);
    for (const b of row.querySelectorAll("button")) { b.disabled = off; changes(b); }
    if (facts.over_limit) { send.disabled = true; send.title = "It would pass this month's limit"; }
    box.append(row);
    if (live) box.append(el("p", "cd-card-note", "You can choose once the reply is finished."));
    return box;
  }
  // A plugin's card that is finished (sent and done or failed, handed to a Pip, not sent) folds to one row, as Work's
  // tool steps do: its logo, what it did ("Gmail · Fetch emails") and how it went; the chevron opens the card itself
  // under it (its inputs as sent, what the plugin answered, an MCP App card it showed). One that waits for you stays
  // open with its buttons. Folded is how a finished card is drawn, live, after a reload and in a chat opened again;
  // opening one holds while the page is open. A video's card is the player's (its own fold), never a row.
  const FOLDS = new Set(["done", "failed", "dismissed", "handed"]);
  function actionNode(message, card, live, apps) {
    if (card.kind === "pip_job") return pipJobNode(card);
    const box = actionCard(message, card, live, apps);
    return card.kind !== "video" && FOLDS.has(card.status) ? cardRow(card, box, apps) : box;
  }
  /** A job this reply handed a Pip (Pips API 111): its card, kept drawn as the job goes (media/shared/pipjob.js). */
  function pipJobNode(card) {
    if (!pipJobs || !/^pipjob_[0-9a-f]{32}$/.test(String(card.job || ""))) return el("p", "cd-end", "A Pip has a job from this chat.");
    return pipJobs.mount(card.job, { pip: card.pip, words: card.words });
  }
  /** "save_note" -> "Save note", "get-time" -> "Get time", "createEvent" -> "Create event". */
  const toolWords = (tool) => {
    const words = String(tool || "").replace(/^mcp__[a-z0-9_-]+__/, "").replace(/([a-z0-9])([A-Z])/g, "$1 $2")
      .replace(/[_\-\s]+/g, " ").trim().toLowerCase();
    return words ? words[0].toUpperCase() + words.slice(1) : "Action";
  };
  /** What a folded card did, in a few words: "Gmail · Fetch emails" (Composio's app call), "Notes · Save note". */
  function cardWhat(card, plugin) {
    if (card.kind === "image") { const n = Number(card.arguments?.count) || 1; return `${plugin} · ${n === 1 ? "Image" : `${n} images`}`; }
    const calls = globalThis.DgcPluginCalls?.describe(card.tool, card.sent_arguments || card.arguments, plugin);
    if (calls?.length) return `${calls[0].app} · ${calls[0].action}${calls.length > 1 ? ` and ${calls.length - 1} more` : ""}`;
    return `${plugin} · ${toolWords(card.tool)}`;
  }
  function cardState(card) {
    const image = card.kind === "image";
    return card.status === "done" ? (image ? "Made" : "Done") : card.status === "failed" ? "Failed"
      : card.status === "handed" ? `Handed to ${card.pip?.name || "your Pip"}` : image ? "Not made" : "Not sent";
  }
  function cardRow(card, box, apps = []) {
    const plugin = card.plugin_name || card.plugin || "the plugin";
    const key = `card:${card.id}`, what = cardWhat(card, plugin), said = cardState(card);
    const row = el("div", "cd-cardrow");
    row.dataset.cardRow = card.id; row.dataset.status = card.status;
    // What it holds: a redraw (each part of a reply that goes on after it) keeps the row while this is the same, so an
    // MCP App card in it goes on as it is, and so does a focus on its chevron.
    row.dataset.sig = `${card.status}:${hashOf([card.answer, card.error, card.sent_arguments ? 1 : 0, card.pip?.name,
                                               apps.map((a) => a.card_id).join(",")].map((v) => String(v ?? "")).join("\u0000"))}`;
    const toggle = el("button", "cd-cardrow-toggle");
    toggle.type = "button";
    const mark = cardMark(card, plugin);
    mark.classList.add("cd-cardrow-mark");
    const chev = icon("chevron-right"); chev.classList.add("cd-cardrow-chev");
    toggle.append(chev, mark, el("span", "cd-cardrow-what", what), el("span", `cd-cardrow-state cd-card-${card.status}`, said));
    box.id = `cd-card-${card.id}`;
    box.classList.add("cd-card-in-row");
    toggle.setAttribute("aria-controls", box.id);
    const show = (open) => {
      box.hidden = !open;
      row.classList.toggle("open", open);
      toggle.setAttribute("aria-expanded", String(open));
      toggle.setAttribute("aria-label", `${what} · ${said}, ${open ? "hide" : "show"} details`);
      toggle.title = open ? "Fold this card away" : "Show what was sent and what came back";
    };
    show(state.open.has(key));
    // In place, not a redraw: the button keeps the focus, and the keys (Enter, Space) are a button's own.
    toggle.addEventListener("click", () => {
      const open = !state.open.has(key);
      if (open) state.open.add(key); else state.open.delete(key);
      show(open);
    });
    row.append(toggle, box);
    return row;
  }
  function actionCard(message, card, live, apps = []) {
    if (card.kind === "video") return videoCard(message, card, live);
    const box = el("div", "cd-card");
    box.dataset.action = card.id; box.dataset.status = card.status || "waiting";
    box.setAttribute("role", "group");
    const waiting = card.status === "waiting", plugin = card.plugin_name || card.plugin || "the plugin";
    const image = card.kind === "image";       // a paid image generator's card (generate_image): its price, then Make it
    // Composio's multi-execute: its edit form shows one "Actions (JSON)" field and keeps the plumbing as it was (0.50.1).
    const composio = card.plugin === "composio" && card.tool === "COMPOSIO_MULTI_EXECUTE_TOOL";
    box.setAttribute("aria-label", image ? `An image with ${plugin}` : `${card.tool} in ${plugin}`);
    const head = el("div", "cd-card-head");
    head.append(cardMark(card, plugin));
    const words = el("div", "cd-card-words");
    // Composio's multi-execute, in plain words: each app call it makes ("Gmail · Fetch emails · 5 from Inbox ·
    // through Composio"), never its plumbing or raw JSON (media/pluginCalls.js). Edit still edits the real inputs.
    const calls = !image && globalThis.DgcPluginCalls ? globalThis.DgcPluginCalls.describe(card.tool, card.sent_arguments || card.arguments, plugin) : null;
    if (image) {
      const a = card.arguments || {}, count = Number(a.count) || 1;
      words.append(el("strong", "", waiting ? `Make ${count === 1 ? "this image" : `${count} images`} with ${plugin}?`
                                            : `${count === 1 ? "An image" : `${count} images`} with ${plugin}`));
      // This month's spend on its key, as Work's card and the video card say it, once there is any or a limit is set.
      const month = card.card?.this_month ? `this month ${card.card.this_month} · ` : "";
      if (waiting) words.append(el("small", "", `${count} × ${a.size || ""} · ${card.price || "price unknown"} · ${month}nothing is made until you send it.`));
    } else if (calls) {
      const what = calls.map((c) => `${c.app} · ${c.action}`).join(", ");
      words.append(el("strong", "", waiting ? `Do this in ${plugin}?` : `${what} in ${plugin}`));
      if (waiting) words.append(el("small", "", "Nothing happens until you choose."));
    } else {
      words.append(el("strong", "", waiting ? `Do this in ${plugin}?` : `${card.tool} in ${plugin}`));
      if (waiting) words.append(el("small", "", card.money ? `${card.tool} · ${plugin} can move money, so it always asks.`
                                                           : `${card.tool} · nothing happens until you choose.`));
    }
    head.append(words);
    box.append(head);
    // What the money needs said before Make it (this month's limit passed, a price DGC doesn't know).
    if (image && waiting && card.card?.note) box.append(el("p", "cd-card-note", String(card.card.note)));
    const args = card.sent_arguments || card.arguments || {};
    const editing = waiting ? state.cardEdit[card.id] : null;
    if (editing) {
      const form = el("div", "cd-card-fields");
      cardFields(card.arguments, composio).forEach((f, i) => {
        const label = el("label", "cd-field-label", composio && f.key === "tools" ? "Actions (JSON)" : f.key === null ? "Inputs (JSON)" : f.key + (f.kind === "json" ? " (JSON)" : ""));
        const long = f.kind === "json" || f.kind === "text" && (f.value.length > 80 || f.value.includes("\n"));
        const input = changes(el(long ? "textarea" : "input", "cd-field"));
        input.id = `cd-card-${card.id}-${i}`; label.htmlFor = input.id;
        if (long) input.rows = f.kind === "json" ? 4 : 3;
        input.value = editing.values[i] ?? f.value;
        input.dataset.keep = input.id;
        input.addEventListener("input", () => { editing.values[i] = input.value; editing.error = ""; });
        form.append(label, input);
      });
      if (editing.error) form.append(el("p", "cd-card-error", editing.error));
      box.append(form);
    } else if (calls) {
      // Every app call the Allow covers; while it waits, one that sends or changes something shows what it sends.
      const list = el("ul", "cd-card-calls");
      for (const c of calls) {
        const row = list.appendChild(el("li"));
        row.append(el("span", "cd-call-line", c.line));
        if (waiting && c.fields.length) row.append(inputList(c.fields, true));
      }
      box.append(list, sentInputs(card.tool, args));
    } else {
      const keys = Object.keys(args);
      if (composio) {
        const raw = Array.isArray(args.tools) ? args.tools.filter((c) => c && typeof c === "object") : [];
        const list = el("ul", "cd-card-actions-list");
        for (const call of raw) list.append(el("li", "", composioAction(call)));
        if (!raw.length) list.append(el("li", "", "Review this Composio action before sending."));
        box.append(list, sentInputs(card.tool, args, waiting));          // no plain words for it: in full, open
      } else if (keys.length) {
        box.append(inputList(Object.entries(args), waiting), sentInputs(card.tool, args));
      }
    }
    if (waiting) {
      const busy = state.cardBusy[card.id], off = live || !!busy;
      const row = el("div", "cd-card-actions");
      const send = el("button", card.recurring ? "cd-edit-cancel" : "cd-continue",
        busy === "sending" ? (image ? "Making it…" : "Sending…") : image ? `Make it · ${card.price || ""}`.replace(/ · $/, "") : "Send it now");
      send.type = "button"; send.title = image ? `Make it with ${plugin} now` : `Do it in ${plugin} now`;
      send.addEventListener("click", () => {
        let edited;
        if (state.cardEdit[card.id]) {
          try { edited = editedArgs(card.arguments, state.cardEdit[card.id].values, composio); }
          catch (e) { state.cardEdit[card.id].error = e.message; update(message.id); return; }
        }
        state.cardBusy[card.id] = "sending"; update(message.id);
        vscode.postMessage({ type: "actionRun", messageId: message.id, actionId: card.id, ...(edited ? { arguments: edited } : {}) });
      });
      const pip = el("button", card.recurring ? "cd-continue" : "cd-edit-cancel", busy === "handing" ? "Handing it over…" : "Hand it to a Pip");
      pip.type = "button"; pip.title = "One of your Pips takes it on: best for something recurring, or that has to wait";
      pip.addEventListener("click", () => {
        state.cardBusy[card.id] = "handing"; update(message.id);
        vscode.postMessage({ type: "actionHand", messageId: message.id, actionId: card.id });
      });
      const edit = el("button", "cd-edit-cancel", editing ? "Undo changes" : "Edit");
      edit.type = "button";
      edit.addEventListener("click", () => {
        if (state.cardEdit[card.id]) delete state.cardEdit[card.id];
        else state.cardEdit[card.id] = { values: cardFields(card.arguments, composio).map((f) => f.value), error: "" };
        update(message.id);
      });
      const no = el("button", "cd-edit-cancel", "Don't"); no.type = "button";
      no.addEventListener("click", () => { state.cardBusy[card.id] = "dismissing"; update(message.id);
        vscode.postMessage({ type: "actionDismiss", messageId: message.id, actionId: card.id }); });
      // Something recurring, or that has to wait, is a Pip's: that choice comes first.
      row.append(...(card.recurring ? [pip, send] : image ? [send] : [send, pip]),
        ...(Object.keys(card.arguments || {}).length ? [edit] : []), no);
      for (const b of row.querySelectorAll("button")) { b.disabled = off; changes(b); }
      box.append(row);
      if (live) box.append(el("p", "cd-card-note", "You can choose once the reply is finished."));
    } else {
      const said = card.status === "done" && image ? "Made: it's under this reply and in your Library."
        : card.status === "done" ? "Done." + (card.sent_arguments ? " Sent with your changes." : "")
        : card.status === "failed" ? `Didn't go: ${card.error || "no answer."}`
        : card.status === "handed" ? `Handed to ${card.pip?.name || "your Pip"}: it takes it from here.`
        : card.status === "dismissed" ? "Not sent." : "";
      box.append(el("p", `cd-card-status cd-card-${card.status}`, said));
      if (card.status === "done" && card.answer && !image) {
        const more = el("details", "cd-card-answer");
        // Opened from its folded row, what came back is the thing to see: in sight, one click to close.
        more.open = state.open.has(`answer:${card.id}`) || !state.open.has(`!answer:${card.id}`);
        more.addEventListener("toggle", () => {
          if (more.open) { state.open.add(`answer:${card.id}`); state.open.delete(`!answer:${card.id}`); }
          else { state.open.delete(`answer:${card.id}`); state.open.add(`!answer:${card.id}`); }
        });
        more.append(el("summary", "", `What ${plugin} answered`), el("pre", "", String(card.answer)));
        box.append(more);
      }
      // The MCP App card its action showed, in the card that sent it (cardApps); its frame is kept across redraws.
      if (apps.length && window.DgcMcpApps) {
        const shown = el("div", "cd-card-apps");
        for (const a of apps.slice(-4)) shown.append(window.DgcMcpApps.slot(a.card_id));
        box.append(shown);
      }
    }
    return box;
  }
  /** Follow-ups: a few next messages under the chat's last reply; one click sends it. Not under an older
   *  reply (the conversation moved on), and not while a reply is being written. */
  function followupsNode(message) {
    const list = Array.isArray(message.followups) ? message.followups.filter((f) => typeof f === "string" && f.trim()) : [];
    if (!list.length || state.messages[state.messages.length - 1] !== message || state.busy) return null;
    const box = el("div", "cd-followups");
    box.setAttribute("role", "group"); box.setAttribute("aria-label", "Suggested follow-ups");
    for (const text of list.slice(0, 3)) {
      const button = changes(el("button", "cd-followup"));
      button.type = "button"; button.title = "Send this";
      button.append(icon("arrow-right"), el("span", "", text));
      button.addEventListener("click", () => sendText(text));
      box.append(button);
    }
    return box;
  }
  /** Send words that aren't in the box (a follow-up): the box keeps whatever you were typing. */
  function sendText(text) {
    if (!text.trim() || state.busy || !state.conversation || state.unavailable || readOnly()) return;
    vscode.postMessage({ type: "send", text, model: modelPick.value || "", thinking: thinkingPick.value || "", search: searchMode() });
    const item = { text, research: false, model: modelPick.value || "", thinking: thinkingPick.value || "", search: searchMode(),
                   study: !!state.study, pending: [], output: "" };
    state.lastSent = { text, research: false, pending: [], followup: true, item };
    state.busy = true;
    dropLocal({ keepFailed: false });
    showSending(item);
    hideNotice(); controls();
  }
  /** Branch in new chat: this conversation up to here, in a new chat of its own, opened in a tab. */
  function branchAction(message) {
    if (state.conversation?.temporary || !message.id) return null;
    return idleOnly(action("git-branch", "Branch in new chat", () => vscode.postMessage({ type: "branch", messageId: message.id })));
  }
  // ---- the context window: what earlier was summarized, and what a chat carried over from another
  function summaryNode() {
    const summary = state.conversation?.summary;
    const box = el("details", "cd-summary");
    box.open = state.editingSummary;
    const label = el("summary", "cd-summary-label", "Earlier messages summarized" + (summary.edited ? " (edited by you)" : ""));
    box.append(label);
    if (state.editingSummary) {
      const area = changes(el("textarea", "cd-input cd-edit-input")); area.value = summary.text || ""; area.rows = 6;
      area.setAttribute("aria-label", "Edit the summary");
      const row = el("div", "cd-edit-actions");
      const cancel = el("button", "cd-edit-cancel", "Cancel"); cancel.type = "button";
      const save = changes(el("button", "cd-continue", "Save")); save.type = "button";
      cancel.addEventListener("click", () => { state.editingSummary = false; render(); });
      save.addEventListener("click", () => {
        if (!area.value.trim() || readOnly()) return;
        vscode.postMessage({ type: "summary", text: area.value });
        state.editingSummary = false;
      });
      row.append(cancel, save);
      box.append(area, row);
    } else {
      box.append(summaryText(summary.text));
      const note = el("p", "cd-summary-note", "The model reads this in place of the messages above it. They stay here for you.");
      const edit = idleOnly(el("button", "cd-edit-cancel", "Edit summary"));
      edit.type = "button";
      edit.addEventListener("click", () => { state.editingSummary = true; render(); });
      box.append(note, edit);
    }
    return box;
  }
  /** Where a branch leaves the chat it came from: what's above is that chat's, what's below is this one's. */
  function branchedNode() {
    const branched = state.conversation.branched;
    const line = el("div", "cd-branched");
    line.setAttribute("role", "separator");
    const open = el("button", "cd-branched-from", branched.title || "a chat");
    open.type = "button"; open.title = "Open the chat this branch came from";
    open.addEventListener("click", () => vscode.postMessage({ type: "openChat", id: branched.from }));
    const words = el("span", "cd-branched-words");
    words.append(icon("git-branch"), el("span", "", "Branched from "), open);
    line.append(words);
    return line;
  }
  function carriedNode() {
    const carried = state.conversation.carried;
    const box = el("details", "cd-summary cd-carried");
    box.append(el("summary", "cd-summary-label", `Continued from \u201c${carried.title || "a chat"}\u201d`),
               summaryText(carried.text));
    return box;
  }
  /** The CLI this chat's model runs on, by name, when it is a subscription: it keeps its own context window. */
  function subscriptionCli() {
    const value = modelPick.value || state.model || state.defaultModel || "";
    if (!value.startsWith("subscription:")) return "";
    const engine = value.split(":", 3)[1] || "";
    return state.modelProfiles.find((p) => p.kind === "subscription" && p.engine === engine)?.name || (engine === "claude" ? "Claude Code" : "Codex");
  }
  /** The meter: what the chat takes of its window, amber from 70%, red from 85%. On a subscription the CLI's window is its
   *  own and DGC doesn't know its size: no percentage, which would be of a number the CLI never uses. */
  function meter() {
    const c = state.context, button = $("cd-context");
    // No provider: no model anyone chose, so no window to measure against, and no number.
    button.hidden = !c || !c.window || !state.conversation || state.noProvider;
    if (button.hidden) { $("cd-context-pop").hidden = true; return; }
    const cli = subscriptionCli();
    if (cli) {
      $("cd-context-pct").textContent = "";
      button.dataset.level = "low";
      button.title = `${cli} manages its own context window`;
      button.setAttribute("aria-label", `Context window: ${cli} manages its own. Show details`);
      if (!$("cd-context-pop").hidden) popover();
      return;
    }
    const share = Math.min(1, c.used / c.window);
    const percent = Math.round(share * 100);
    $("cd-context-pct").textContent = `${percent}%`;
    button.dataset.level = share >= 0.85 ? "high" : share >= 0.7 ? "mid" : "low";
    button.title = `Context: ${c.used.toLocaleString()} of ${c.window.toLocaleString()} tokens`;
    button.setAttribute("aria-label", `Context window: ${percent}% used. Show details`);
    if (!$("cd-context-pop").hidden) { popover(); vscode.postMessage({ type: "breakdown" }); }
  }
  function popover() {
    const c = state.context, pop = $("cd-context-pop");
    const share = Math.min(1, c.used / c.window);
    const line = (label, value) => { const row = el("div", "cd-pop-row"); row.append(el("span", "", label), el("span", "cd-pop-num", value)); return row; };
    const parts = c.parts || {};
    const names = { instructions: "Instructions", summary: "Summary", files: "Files", conversation: "Conversation" };
    const presets = { "8k": "8k", "32k": "32k", "128k": "128k", max: "the model's maximum" };
    // Compact now keeps the last exchange word for word: with nothing older left to summarize, it says so here
    // rather than failing after the click.
    const compact = el("button", "cd-edit-cancel", state.compacting ? (state.briefing || state.compactingBrief ? "Writing the brief…" : "Summarizing…") : "Compact now");
    compact.type = "button"; compact.dataset.whileIdle = "1";
    if (!c.compactable) compact.dataset.never = "1";
    compact.disabled = state.busy || state.compacting || readOnly() || !c.compactable;
    compact.title = "Summarize everything before the last exchange";
    const why = c.compactable || state.compacting ? null : el("p", "cd-pop-note cd-pop-why", state.conversation?.summary
      ? "Everything before your last exchange is already summarized."
      : "Nothing to compact yet: Compact now keeps your last exchange word for word.");
    compact.addEventListener("click", () => { vscode.postMessage({ type: "compact" }); state.compacting = true; render(); controls(); popover(); });
    const carry = el("button", "cd-edit-cancel", "Continue in a new chat");
    carry.type = "button"; carry.dataset.whileIdle = "1";
    if (!state.messages.length || state.conversation?.temporary) carry.dataset.never = "1";
    carry.disabled = state.busy || state.compacting || readOnly() || !state.messages.length || !!state.conversation?.temporary;
    carry.title = "Start a new chat that carries a summary of this one";
    carry.addEventListener("click", () => { vscode.postMessage({ type: "carry" }); state.compacting = true; render(); controls(); popover(); });
    // As main DGC lays out its own: what's used of the window, a bar, what's left, then what fills it. With the
    // breakdown in, its count is the one shown (the parts add up to it).
    const counted = state.breakdown && state.breakdown.conversation === state.conversation?.id ? state.breakdown.of : null;
    const used = counted ? counted.used : c.used, room = counted ? counted.window : c.window;
    const head = el("div", "context-head"), named = el("div");
    named.append(el("span", "context-kicker", "Context window"), el("strong", "", `${used.toLocaleString()} / ${room.toLocaleString()}`));
    head.append(named, el("span", "cd-pop-pct", `${Math.round(Math.min(1, used / (room || 1)) * 100)}%`));
    // What fills it, part by part (media/breakdown.js), once counted for this chat; until then, the meter's lines.
    const drawn = counted && window.DgcBreakdown ? window.DgcBreakdown.render(counted) : null;
    const track = el("div", "context-track"), fill = el("span");
    fill.style.width = `${(share * 100).toFixed(1)}%`;
    track.append(fill);
    const split = el("div", "context-split");
    split.append(el("span", "", `${Math.max(0, c.window - c.used).toLocaleString()} free`), el("span", "", c.source === "reported" ? "as the model counted them" : "estimated"));
    const rows = el("div", "cd-pop-rows");
    rows.append(...Object.entries(names).filter(([key]) => parts[key]).map(([key, label]) => line(label, Number(parts[key]).toLocaleString())));
    // The window's size, as main DGC's menu sets its own: here, for every chat (a backend that says which it takes).
    const size = el("div", "context-size");
    if (state.windows.length) {
      const label = el("label", "context-kicker", "Window size");
      label.htmlFor = "cd-window-size";
      const pick = el("select", "context-size-select");
      pick.id = "cd-window-size";
      pick.title = "How much of the chat the model is sent, for every chat";
      const names = { "1m": "1M", max: "Model's maximum" };
      for (const preset of state.windows) {
        const option = el("option", "", names[preset] || preset.toUpperCase());
        option.value = preset;
        pick.append(option);
      }
      pick.value = state.windows.includes(c.preset) ? c.preset : "";
      pick.dataset.whileIdle = "1";                  // like Compact now: not while a reply is written
      pick.disabled = state.busy || state.compacting || readOnly();
      pick.addEventListener("change", () => vscode.postMessage({ type: "window", preset: pick.value }));
      const controls = el("div", "context-size-controls");
      controls.append(pick);
      size.append(label, controls);
    }
    const cli = subscriptionCli();
    if (cli) {
      const heading = el("div", "context-head"), title = el("div");
      title.append(el("span", "context-kicker", "Context window"));
      heading.append(title);
      pop.replaceChildren(heading, el("p", "cd-pop-note cd-pop-cli", `${cli} manages its own context window, so there is no size to set here.`),
                          ...(why ? [why] : []), compact, carry);
      compact.className = "context-action"; carry.className = "context-action cd-pop-second";
      if (readOnly()) holdChanges(pop, true);
      return;
    }
    const note = el("div", "context-last");
    note.append(icon("history"), el("span", "", (state.windows.length ? "For every chat" : `Window: ${presets[c.preset] || c.preset} (Settings → ChatDGC)`)
      + (c.limit ? `. This model can take up to ${c.limit.toLocaleString()}.` : ".")
      + " Near the limit, older messages are summarized and the recent ones kept word for word."));
    compact.className = "context-action"; carry.className = "context-action cd-pop-second";
    pop.replaceChildren(head, ...(drawn ? [drawn] : [track, split, rows]), ...(state.windows.length ? [size] : []), note,
                        ...(why ? [why] : []), compact, carry);
    if (readOnly()) holdChanges(pop, true);
  }
  $("cd-context").addEventListener("click", () => {
    const pop = $("cd-context-pop");
    pop.hidden = !pop.hidden;
    $("cd-context").setAttribute("aria-expanded", String(!pop.hidden));
    if (!pop.hidden) { popover(); vscode.postMessage({ type: "breakdown" }); }
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest?.("#cd-context, #cd-context-pop")) { $("cd-context-pop").hidden = true; $("cd-context").setAttribute("aria-expanded", "false"); }
  });
  // ---- the chat's outline: every prompt, when it was sent, and the widgets the replies to it made. What's on screen
  // says it for the pages loaded; for a long chat opened on its latest pages, the backend's outline (chatdgc_outline,
  // asked once the chat opens) says it for the rest. The Widgets list and the prompt rail both read it.
  const reduceMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;
  // (A wake-up's turn is listed by its note's words: its text is the model's.)
  const promptWords = (m) => (isWakeup(m) ? (jobWords(m) || `Woke up as planned · ${m.wakeup.why}`) : String(m.text || "")).replace(/\s+/g, " ").trim()
    || (Array.isArray(m.attachments) ? m.attachments.map((a) => a?.name || "attachment").join(", ") : "");
  const WIDGET_ID = /^wg_[a-f0-9]{16}$/;
  const removedWidgets = new Set();          // deleted from this chat's list (said by the host), its reply maybe not on screen
  function storedWidgets(m) {
    return (Array.isArray(m.widgets) ? m.widgets : []).filter((w) => w && WIDGET_ID.test(String(w.id || "")))
      .map((w) => ({ id: w.id, message_id: m.id, title: String(w.title || "Interactive").slice(0, 80), created_at: w.created_at || m.created_at || "",
                     removed: w.removed === true || removedWidgets.has(w.id), html: typeof w.html === "string" ? w.html : "" }));
  }
  /** A message from before what's on screen: older than the first one shown, or one the outline places earlier. */
  function earlierThanShown(message) {
    const first = Date.parse(state.messages[0]?.created_at || ""), at = Date.parse(message.created_at || "");
    if (Number.isFinite(first) && Number.isFinite(at)) return at < first;
    return (state.outline?.prompts || []).some((p) => (p?.widgets || []).some((w) => w?.message_id === message.id));
  }
  function outlineNow() {
    const loaded = new Set(state.messages.map((m) => m.id));
    const prompts = [];
    const told = state.earlier > 0 && state.outline?.conversation === state.conversation?.id ? state.outline.prompts : [];
    for (const p of told) {
      if (!p || typeof p.id !== "string" || loaded.has(p.id)) break;      // the rest are on screen: read from there
      prompts.push({ id: p.id, text: String(p.text || ""), created_at: String(p.created_at || ""), loaded: false,
                     widgets: (Array.isArray(p.widgets) ? p.widgets : []).filter((w) => w && WIDGET_ID.test(String(w.id || "")) && !loaded.has(w.message_id))
                       .map((w) => ({ id: w.id, message_id: String(w.message_id || ""), title: String(w.title || "Interactive").slice(0, 80),
                                      created_at: String(w.created_at || ""), removed: w.removed === true || removedWidgets.has(w.id), html: "" })) });
    }
    let current = prompts[prompts.length - 1] || null;
    for (const m of state.messages) {
      if (m.role === "user") {
        current = { id: m.id, text: promptWords(m).slice(0, 160), created_at: m.created_at || "", loaded: true, widgets: [] };
        prompts.push(current);
      } else if (current) current.widgets.push(...storedWidgets(m));
    }
    return prompts;
  }
  /** Every widget the chat's replies made, in the order they were made, with the prompt that asked. */
  const chatWidgets = () => outlineNow().flatMap((p) => p.widgets.map((w) => ({ ...w, prompt: p.text })));

  // ---- going to a message: scrolled to (eased, unless the reader asked for less motion) and outlined for a moment.
  // One not on screen yet is reached first: the pages before what's shown are asked for until it's among them.
  let seeking = null;
  function reach(messageId, then) {
    if (state.messages.some((m) => m.id === messageId)) { then(); return; }
    if (!(state.earlier > 0) || !state.messages.length) { showNotice("That part of the chat isn't there any more.", "info"); return; }
    seeking = { id: messageId, then };
    announce("Loading earlier messages…");
    $("cd-earlier").disabled = true;
    vscode.postMessage({ type: "earlier", before: state.messages[0].id });
  }
  function sought() {
    if (!seeking) return;
    const s = seeking;
    if (state.messages.some((m) => m.id === s.id)) { seeking = null; s.then(); }
    else if (state.earlier > 0) { $("cd-earlier").disabled = true; vscode.postMessage({ type: "earlier", before: state.messages[0].id }); }
    else { seeking = null; showNotice("That part of the chat isn't there any more.", "info"); }
  }
  let gliding = 0;
  /** The view moved so `node` sits `at` of the way down it (a little above the middle). */
  function glide(node, at = 0.3) {
    cancelAnimationFrame(gliding);
    const box = scroller.getBoundingClientRect(), r = node.getBoundingClientRect();
    const from = scroller.scrollTop;
    const to = Math.max(0, Math.min(scroller.scrollHeight - scroller.clientHeight, from + r.top - box.top - box.height * at));
    pinned = false;                         // the reader is going somewhere: the reply going on doesn't pull them back
    if (reduceMotion() || Math.abs(to - from) < 2) { scroller.scrollTop = to; return; }
    const t0 = performance.now(), ms = 320;
    const step = (now) => {
      const t = Math.min(1, (now - t0) / ms);
      scroller.scrollTop = from + (to - from) * (1 - (1 - t) ** 3);
      if (t < 1) gliding = requestAnimationFrame(step);
    };
    gliding = requestAnimationFrame(step);
  }
  function flash(node) {
    node.classList.remove("cd-flash");
    void node.offsetWidth;                  // so it plays again on a node that just played it
    node.classList.add("cd-flash");
    setTimeout(() => node.classList.remove("cd-flash"), 1600);
  }

  // ---- widgets in this chat (option C1, the maintainers' pick): a "Widgets N" button in the header while the chat has
  // any, opening a list of them: each one's name, when it was made and the prompt that asked, with Open, Show it in the
  // chat (its earlier pages loaded first when it isn't on screen) and Delete (asked in the row, then the Library's
  // delete: its card stays, marked deleted). Every chat's widgets are in the Library, a click away.
  const widgetsButton = $("cd-widgets");
  let widgetsPanel = null, widgetConfirm = "";
  const widgetDeleting = new Set();
  function widgetsChrome() {
    const all = chatWidgets(), live = all.filter((w) => !w.removed).length;
    widgetsButton.hidden = !state.conversation || (!live && !widgetsPanel);
    $("cd-widgets-count").textContent = String(live);
    const name = `Widgets in this chat: ${live}`;
    if (widgetsButton.getAttribute("aria-label") !== name) widgetsButton.setAttribute("aria-label", name);
    if (widgetsPanel) fillWidgets(all);
  }
  function widgetRow(w) {
    const row = el("li", "cd-wrow");
    row.dataset.widget = w.id;
    if (w.removed) row.dataset.removed = "";
    const badge = el("span", "cd-wbadge");
    badge.dataset.folio = w.id;
    paintFolio(badge);
    const words = el("span", "cd-wwords");
    const when = window.DgcTime?.label(Date.parse(w.created_at)) || "";
    const meta = w.removed ? "Deleted" : [when, w.prompt ? `from “${w.prompt}”` : ""].filter(Boolean).join(" · ");
    words.append(el("span", "cd-wname", w.title), el("span", "cd-wmeta", meta));
    if (w.prompt) words.title = `${w.title}\n${when ? `${when} · ` : ""}from “${w.prompt}”`;
    row.append(badge, words);
    if (w.removed) return row;
    const acts = el("span", "cd-wacts");
    const button = (cls, label, text, glyph, onClick) => {
      const b = el("button", cls, text);
      b.type = "button"; b.dataset.w = `${w.id}:${cls.split(" ")[1] || cls}`;
      b.setAttribute("aria-label", label); b.title = label;
      if (glyph) b.append(icon(glyph));
      b.addEventListener("click", onClick);
      return b;
    };
    if (widgetDeleting.has(w.id)) acts.append(el("span", "cd-wconfirm", "Deleting…"));
    else if (widgetConfirm === w.id) {
      const sure = el("span", "cd-wconfirm", "Delete it?");
      acts.append(sure,
        changes(button("cd-wbtn cd-wdanger", `Delete ${w.title}`, "Delete", "", () => {
          widgetConfirm = ""; widgetDeleting.add(w.id);
          vscode.postMessage({ type: "widgetRemove", id: w.id });
          widgetsChrome(); widgetsPanel?.focus();
          announce(`Deleting ${w.title}.`);
        })),
        button("cd-wbtn cd-wcancel", "Keep it", "Cancel", "", () => { widgetConfirm = ""; widgetsChrome(); focusW(`${w.id}:cd-wdel`); }));
    } else {
      acts.append(button("cd-wbtn cd-wopen", `Open ${w.title} beside the chat`, "Open", "", () => openWidget(w)),
                  button("cd-wicon cd-wgo", `Show ${w.title} in the chat`, undefined, "arrow-right", () => showWidgetInChat(w)));
      if (!state.conversation?.temporary) {
        acts.append(changes(button("cd-wicon cd-wdel", `Delete ${w.title}`, undefined, "trash", () => {
          widgetConfirm = w.id; widgetsChrome(); focusW(`${w.id}:cd-wdanger`);
        })));
      }
    }
    row.append(acts);
    return row;
  }
  const focusW = (key) => widgetsPanel?.querySelector(`[data-w="${CSS.escape(key)}"]`)?.focus();
  function fillWidgets(all = chatWidgets()) {
    const had = document.activeElement?.dataset?.w;
    const live = all.filter((w) => !w.removed).length;
    const head = el("div", "cd-whead");
    const title = el("h2", "cd-wtitle", "Widgets in this chat");
    title.id = "cd-widgets-title";
    head.append(title, el("span", "cd-wcount", all.length ? `${live}, in the order they were made` : ""));
    const list = el("ul", "cd-wlist");
    list.setAttribute("aria-labelledby", title.id);
    // In the order they were made: each without a palette gets the first its neighbours here don't wear.
    chatMarks?.wear("widget", all.map((w) => ({ id: w.id })));
    list.append(...all.map(widgetRow));
    if (!all.length) list.append(el("li", "cd-wempty", "No widgets in this chat."));
    const parts = [head, list];
    if (!state.conversation?.temporary) {
      const foot = el("div", "cd-wfoot");
      const library = el("button", "cd-wlink", "Open the Library");
      library.type = "button"; library.dataset.w = "library";
      library.addEventListener("click", () => { closeWidgets(false); vscode.postMessage({ type: "openLibrary", view: "widgets" }); });
      foot.append(el("span", "", "Every chat's widgets are in the Library."), library);
      parts.push(foot);
    }
    widgetsPanel.replaceChildren(...parts);
    if (readOnly()) holdChanges(widgetsPanel, true);
    if (had) focusW(had);
    placeWidgets();
  }
  function placeWidgets() {
    if (!widgetsPanel) return;
    const b = widgetsButton.getBoundingClientRect(), width = Math.min(400, window.innerWidth - 24);
    widgetsPanel.style.width = `${width}px`;
    widgetsPanel.style.top = `${Math.round(b.bottom + 6)}px`;
    widgetsPanel.style.left = `${Math.round(Math.max(12, Math.min(window.innerWidth - width - 12, b.right - width)))}px`;
  }
  function openWidgets() {
    if (widgetsPanel) return;
    widgetsPanel = el("div", "cd-wpanel dgc-popover");
    widgetsPanel.id = "cd-widgets-panel";
    widgetsPanel.setAttribute("role", "dialog");
    widgetsPanel.tabIndex = -1;
    widgetsPanel.setAttribute("aria-labelledby", "cd-widgets-title");
    widgetsPanel.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      e.preventDefault(); e.stopPropagation();
      if (widgetConfirm) { const id = widgetConfirm; widgetConfirm = ""; widgetsChrome(); focusW(`${id}:cd-wdel`); }
      else closeWidgets(true);
    });
    document.body.append(widgetsPanel);
    widgetsButton.setAttribute("aria-expanded", "true");
    fillWidgets();
    (widgetsPanel.querySelector(".cd-wopen") || widgetsPanel.querySelector("button"))?.focus();
  }
  function closeWidgets(focusButton) {
    if (!widgetsPanel) return;
    widgetsPanel.remove(); widgetsPanel = null; widgetConfirm = "";
    widgetsButton.setAttribute("aria-expanded", "false");
    widgetsChrome();
    if (focusButton && !widgetsButton.hidden) widgetsButton.focus();
  }
  widgetsButton.addEventListener("click", () => (widgetsPanel ? closeWidgets(false) : openWidgets()));
  document.addEventListener("click", (e) => {
    if (widgetsPanel && !e.composedPath().some((n) => n === widgetsPanel || n === widgetsButton)) closeWidgets(false);
  });
  window.addEventListener("resize", placeWidgets);
  function openWidget(w) {
    // Its page from its card when its reply is on screen; else the host asks the backend for it, as the Library does.
    vscode.postMessage({ type: "widgetOpen", id: w.id, title: w.title, ...(w.html ? { html: w.html } : {}) });
  }
  function showWidgetInChat(w) {
    closeWidgets(false);
    reach(w.message_id, () => {
      const card = log.querySelector(`.cd-msg[data-id="${CSS.escape(w.message_id)}"] .cd-widget[data-ref="${CSS.escape(`${w.message_id}:${w.id}`)}"]`);
      if (!card) { showNotice("That widget's card isn't in this version of the chat.", "info"); return; }
      glide(card);
      flash(card.querySelector(".cd-widget-card") || card);
      card.querySelector(".cd-widget-open")?.focus({ preventScroll: true });
    });
  }

  // ---- the prompt rail (a table of contents, media/promptrail.js, the same as the Work chat's): every prompt
  // from the outline, even those on pages not on screen; going to one of those loads the pages before it first.
  const promptNode = (id) => log.querySelector(`.cd-msg.cd-user[data-id="${CSS.escape(id)}"]`);
  const promptRail = window.DgcPromptRail?.create({
    id: "cd-rail", scroller, input,
    visible: () => state.opened && !!state.conversation && !document.body.classList.contains("cd-blank")
      && !document.body.classList.contains("cd-on-project"),
    prompts: () => outlineNow().map((p) => ({ ...p, at: Date.parse(p.created_at) })),
    top: (p) => promptNode(p.id)?.getBoundingClientRect().top ?? null,
    landing: () => { const box = scroller.getBoundingClientRect(); return box.top + box.height * 0.04; },
    go: (p, then) => reach(p.id, then),
    show: (p) => {
      const node = promptNode(p.id);
      if (!node) return false;
      glide(node, 0.04);
      flash(node.querySelector(".cd-bubble") || node);
      return true;
    },
    // A CLI with no outline: the prompts before what's on screen can't be listed until they're loaded.
    more: (list) => (state.earlier > 0 && !list.some((p) => !p.loaded)
      ? { label: "Earlier messages aren't listed yet: load them", run: () => $("cd-earlier").click() } : null),
    announce: (text) => announce(text),
  });
  const railChrome = () => promptRail?.refresh();

  function render() {
    trayView();
    const nodes = state.messages.map(messageNode);
    const upto = state.conversation?.summary?.upto;
    const at = upto ? state.messages.findIndex((m) => m.id === upto) : -1;
    if (at >= 0) nodes.splice(at + 1, 0, summaryNode());
    const branched = state.conversation?.branched;
    if (branched?.at) {
      const after = nodes.findIndex((n) => n.dataset?.id === branched.at);
      if (after >= 0) nodes.splice(after + 1, 0, branchedNode());
    }
    if (state.conversation?.carried?.text) nodes.unshift(carriedNode());
    if (state.compacting) nodes.push(wave(state.briefing || state.compactingBrief ? `Writing a brief of this chat for Work in ${folderName(state.folder) || "its folder"}…`
      : "Summarizing earlier messages to fit the context window…", "div", "cd-working cd-activity"));
    // Each thinking box keeps the reader's place in it, and its focus, through a whole redraw (a reply finishing).
    const places = [...log.querySelectorAll("details.cd-thinking")].map((d) => {
      const words = d.querySelector(".cd-thought");
      return [d.dataset.id, words.scrollTop, words === document.activeElement];
    });
    window.DgcMcpApps?.park();                     // a card's live frame waits out the redraw, then goes back
    log.replaceChildren(...nodes);
    window.DgcMcpApps?.fill(log, cardOptions());
    for (const [id, top, focused] of places) {
      const words = log.querySelector(`details.cd-thinking[data-id="${CSS.escape(id)}"] .cd-thought`);
      if (words && top) words.scrollTop = top;
      if (words && focused) words.focus({ preventScroll: true });
    }
    if (state.editingFresh) {
      // Just opened: the box takes the keys now, with the caret at the end. Doing it a frame later moved the
      // caret under whatever was typed in that frame, so a select-all-and-type appended instead of replacing.
      state.editingFresh = false;
      const box = log.querySelector(".cd-edit-input");
      if (box) { box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
    }
    $("cd-earlier").hidden = !(state.earlier > 0);
    const blank = state.opened && !state.messages.length && !state.earlier, page = blank && isProjectPage();
    document.body.classList.toggle("cd-blank", blank && !page);
    document.body.classList.toggle("cd-on-project", page);
    $("cd-empty").hidden = !blank;
    const empty = page ? projectPage() : welcome();
    if (!$("cd-empty").contains(empty)) $("cd-empty").replaceChildren(empty);      // the welcome stays put: no replayed drawing
    $("cd-title").textContent = page ? projectOf(state.conversation).name : state.conversation?.title || "New chat";
    crumb();
    wearChat();
    controls();
    widgetsChrome();
    follow();
    railChrome();
  }
  /** One message changed (a streamed part): redraw it alone, at most once a frame. */
  let redraw = new Set(), frame = 0;
  function update(id) {
    trayView();
    redraw.add(id);
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      for (const each of redraw) {
        const message = state.messages.find((m) => m.id === each);
        const old = log.querySelector(`.cd-msg[data-id="${CSS.escape(each)}"]`);
        if (!message) continue;
        const fresh = messageNode(message);
        // A field you're typing in (marked data-keep) keeps the keys and the caret: research redraws as it goes.
        const typing = old && old.contains(document.activeElement) ? document.activeElement : null;
        const key = typing?.dataset?.keep;
        const caret = key && typeof typing.selectionStart === "number" ? [typing.selectionStart, typing.selectionEnd] : null;
        if (!old) fresh.classList.add("cd-motion-arrive");
        const shown = old ? redrawIn(old, fresh) : (log.append(fresh), fresh);
        const twin = key ? shown.querySelector(`[data-keep="${CSS.escape(key)}"]`) : null;
        if (twin) { if (twin !== document.activeElement) twin.focus(); if (caret) twin.setSelectionRange(caret[0], caret[1]); }
      }
      redraw.clear();
      window.DgcMcpApps?.fill(log, cardOptions());
      if (readOnly()) holdChanges(log, true);
      document.body.classList.remove("cd-blank");
      $("cd-empty").hidden = true;
      widgetsChrome();
      follow();
      railChrome();
    });
  }
  /** A reply drawn again over what's on screen. A streaming reply is drawn again for every part that comes; what
   *  hasn't changed stays the very same nodes, never taken out of the page and put back: the thinking box (open or
   *  closed, the reader's place in it, the pointer over its label), the pictures, and the line saying what it's doing.
   *  A node taken out and put back loses its hover and restarts its animation: "Thinking" flickered with every part. */
  function redrawIn(old, fresh) {
    const keep = new Map();                         // a fresh node -> the one on screen that stands for it
    const knownCards = new Set([...old.querySelectorAll(":scope > .cd-widget[data-ref], :scope > .cd-artifact[data-artifact]")]
      .map((card) => card.dataset.ref || card.dataset.artifact));
    for (const card of fresh.querySelectorAll(":scope > .cd-widget[data-ref], :scope > .cd-artifact[data-artifact]")) {
      if (!knownCards.has(card.dataset.ref || card.dataset.artifact)) card.classList.add("cd-motion-arrive");
    }
    const was = old.querySelector(":scope > details.cd-thinking"), now = fresh.querySelector(":scope > details.cd-thinking");
    if (was && now) {
      // The same thinking box, its words and label brought up to date.
      if (was.dataset.live !== now.dataset.live) {
        was.dataset.live = now.dataset.live;
        was.querySelector(".cd-thinking-label").replaceChildren(...now.querySelector(".cd-thinking-label").childNodes);
      }
      const words = was.querySelector(".cd-thought"), following = was.open && atEnd(words);
      setText(words, now.querySelector(".cd-thought").textContent);
      if (following) words.scrollTop = words.scrollHeight;     // at its end: it follows the words as they come
      if (was.open !== now.open) was.open = now.open;
      keep.set(now, was);
    }
    // The pictures, unchanged: a picture drawn again would flicker. Each block is in its fold (media/pictureFold.js),
    // kept whole while it holds the same pictures.
    const strip = old.querySelector(":scope > .cd-pictures"), stripNow = fresh.querySelector(":scope > .cd-pictures");
    if (strip && stripNow && strip.dataset.key === stripNow.dataset.key) keep.set(stripNow, strip);
    for (const foldNow of fresh.querySelectorAll(":scope > .pic-fold[data-sig]")) {
      const fold = [...old.querySelectorAll(":scope > .pic-fold[data-sig]")]
        .find((f) => f.dataset.picFold === foldNow.dataset.picFold && f.dataset.sig === foldNow.dataset.sig);
      if (fold) keep.set(foldNow, fold);
    }
    // A folded plugin card, unchanged: the same row, open or not, with an MCP App card in it going on as it is.
    for (const rowNow of fresh.querySelectorAll(":scope > .cd-cardrow[data-sig]")) {
      const row = [...old.querySelectorAll(":scope > .cd-cardrow[data-sig]")]
        .find((r) => r.dataset.cardRow === rowNow.dataset.cardRow && r.dataset.sig === rowNow.dataset.sig);
      if (row) keep.set(rowNow, row);
    }
    // The plugins' cards, unchanged: a card's page goes on as it is (its frame is never reloaded by a part coming).
    const cards = old.querySelector(":scope > .cd-apps"), cardsNow = fresh.querySelector(":scope > .cd-apps");
    if (cards && cardsNow && cards.dataset.key === cardsNow.dataset.key) keep.set(cardsNow, cards);
    // What it's doing, unchanged: its wave goes on where it was.
    const doing = old.querySelector(":scope > .cd-working"), doingNow = fresh.querySelector(":scope > .cd-working");
    if (doing && doingNow && doing.className === doingNow.className && doing.textContent === doingNow.textContent) keep.set(doingNow, doing);
    const order = [...fresh.childNodes].map((n) => keep.get(n) || n);
    const kept = order.filter((n) => n.parentNode === old);
    const onScreen = [...old.childNodes].filter((n) => kept.includes(n));
    if (kept.some((n, i) => onScreen[i] !== n)) {
      // Kept nodes in another order (never expected): the reply drawn afresh, the kept ones moved into it.
      for (const [now2, was2] of keep) now2.replaceWith(was2);
      old.replaceWith(fresh);
      return fresh;
    }
    for (const child of [...old.childNodes]) if (!kept.includes(child)) child.remove();
    let after = null;
    for (const node of order) {
      if (node.parentNode === old) { after = node; continue; }      // kept: already where it belongs
      if (after) after.after(node); else old.prepend(node);
      after = node;
    }
    old.className = fresh.className;
    return old;
  }
  /** A node's text set to `text`; words that came at the end are added, not the whole text written again. */
  function setText(node, text) {
    const now = node.textContent;
    if (now === text) return;
    const only = node.childNodes.length === 1 && node.firstChild.nodeType === Node.TEXT_NODE ? node.firstChild : null;
    if (only && now && text.startsWith(now)) only.appendData(text.slice(now.length));
    else node.textContent = text;
  }

  // ---- the composer
  function controls() {
    trayView();
    if (!readOnly()) holdChanges(document, false);      // as they were, then worked out again below
    for (const button of document.querySelectorAll("[data-while-idle]")) {
      button.disabled = state.busy || state.compacting || readOnly() || button.dataset.never === "1";
    }
    const text = input.value;
    // An empty box offers voice mode where Send is; a word typed, and it's Send again.
    const empty = !text.trim() && !state.pending.length;
    const locked = readOnly();
    const offerVoice = !!voiceMode && empty && !state.busy && !!state.conversation && !state.unavailable && !state.compacting && !locked;
    if (voiceModeButton) voiceModeButton.hidden = !offerVoice;
    // While it answers, Send stays beside Stop for what you've typed: it queues it (the queue, below).
    const queueing = busyNow() && !empty;
    send.hidden = offerVoice || (busyNow() && empty);
    stop.hidden = !(state.busy || state.briefing) || locked;      // Stop ends a reply, or Continue in Work's brief
    send.disabled = empty || !state.conversation || !!state.unavailable;
    const sendLabel = queueing ? "Queue: sends when the reply finishes" : "Send";
    if (send.title !== sendLabel) { send.title = sendLabel; send.setAttribute("aria-label", queueing ? "Queue message" : "Send"); }
    send.classList.toggle("cd-queueing", queueing);
    input.disabled = !!state.unavailable || locked;
    const fresh = !state.conversation || (!state.messages.length && !state.earlier);
    // A chat carried over isn't thrown away, and a project's chat is kept: neither can be temporary.
    const noTemporary = !fresh || !!state.conversation?.carried || !!state.conversation?.project;
    if ($("cd-temp-toggle").hidden !== noTemporary) {
      $("cd-temp-toggle").hidden = noTemporary;
      queueMicrotask(fitModelName);                  // its word had a place in the row, and now it hasn't, or the other way
    }
    placeholder();
    $("cd-temporary").checked = !!state.conversation?.temporary;
    $("cd-temp-badge").hidden = !state.conversation?.temporary;
    $("cd-menu").hidden = !state.conversation || !!state.conversation.temporary || fresh;
    folderChrome();
    if (locked) holdChanges(document, true);            // the box's own too: attach, research, study, model, mic, send
  }
  function grow() {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, Math.round(window.innerHeight * 0.4))}px`;
  }
  input.addEventListener("input", () => { grow(); controls(); saveDraft(); });
  // ---- undo and redo (media/texthistory.js): the box's own history, as the coding chat's box has one.
  // The textarea's would do for typing, but not for what this page does to the box itself -- a message sent or given
  // back, words dictated, a long paste folded into a chip -- which it either never recorded or lost track of.
  const history = window.DgcTextHistory ? window.DgcTextHistory.create({
    box: () => input,
    list: { get: () => state.pending, set: (items) => { state.pending = items; chips(); } },
    changed: () => { grow(); controls(); saveDraft(); },
  }) : null;
  const edit = (change, kind) => (history ? history.record(change, kind) : change());
  input.addEventListener("keydown", (e) => history?.keydown(e), true);
  input.addEventListener("beforeinput", (e) => history?.beforeinput(e), true);
  input.addEventListener("input", () => history?.input(), true);
  input.addEventListener("compositionstart", () => history?.compositionstart());
  input.addEventListener("compositionend", () => history?.compositionend());
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
    else if (e.key === "Enter" && e.shiftKey && !e.isComposing) {
      e.preventDefault();
      const next = window.DgcNumberedList?.continuation(input.value, input.selectionStart, input.selectionEnd) || "\n";
      edit(() => input.setRangeText(next, input.selectionStart, input.selectionEnd, "end"), "insert");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
    else if (e.key === "Escape" && (micState === "recording" || micState === "starting")) { e.preventDefault(); e.stopPropagation(); micCancel(); }
    else if (e.key === "Escape" && state.busy) { e.preventDefault(); stopReply(); }
    else if (e.key === "ArrowUp" && !input.value && !state.pending.length && queued().length && !e.isComposing) {
      e.preventDefault();                       // the last queued message, back to the box to change it
      const taken = queued().pop(); saveQueue(); queueView(); giveBack(taken);
    }
  });
  $("cd-box").addEventListener("submit", (e) => { e.preventDefault(); submit(); });
  // ChatDGC's own mods (media/mods.js, the same as Work's): each band and one status line above the message box, a
  // mod's panel in a drawer beside the chat, its notices in this page's notice, a slash menu of /mods and each running
  // mod's commands (run at once, never sent as a message), and the question about the mods DGC writes.
  const mods = window.DgcMods ? window.DgcMods.create({
    surface: "chat",
    post: (msg) => vscode.postMessage(msg),
    strip: $("cd-mod-strip"),
    // A mod's notice is this page's notice, under its title; it goes again by itself, as the terminal's does.
    notice: (title, text, tone) => {
      const said = `${title}: ${text}`;
      showNotice(said, tone === "bad" ? "error" : "info");
      setTimeout(() => { if (!notice.hidden && notice.textContent === said) hideNotice(); }, 6000);
    },
    transcript: (node) => { log.append(node); follow(); },
    announce: (text) => { const say = $("cd-announce"); if (say) say.textContent = text; },
  }) : null;
  mods?.menu(input, { host: $("cd-box"), cleared: () => { grow(); saveDraft(); } });
  // ---- @ mentions: Work's marks in this box, listing only what a chat can really use. The plugins a reply can call and
  // your Personal Pips are the backend's to say (chatdgc_mentions); the Outputs are the ones its Output chip offers; a
  // file is one this window has open, attached the way the paperclip attaches it.
  const MAX_PENDING = 10;
  const mentionData = { offered: false, plugins: [], pips: [], loading: false, error: "", files: [], askedAt: 0, filesAsked: false };
  function askMentionSources() {
    if (!mentionData.filesAsked) { mentionData.filesAsked = true; vscode.postMessage({ type: "reqFiles" }); }
    if (Date.now() - mentionData.askedAt < 30000) return;
    mentionData.askedAt = Date.now(); mentionData.loading = true;
    vscode.postMessage({ type: "mentionSources" });
  }
  /** How a mark looks: a plugin's own logo (asked for once), an Output's icon from the Output menu. */
  function markLook(part) {
    const kind = part.kind, id = part.identity;
    if (kind === "plugin" && PLUGIN_ID.test(id)) wantLogo(id);
    return { logo: kind === "plugin" ? pluginLogos.get(id) || "" : "",
             glyph: kind === "artifact" ? OUTPUT_CHOICES.find(([value]) => value === id)?.[3] || "output" : "" };
  }
  function fileMarkPending(path, label) {
    vscode.postMessage({ type: "mentionFile", path });
    if (!state.pending.some((item) => item.fromPill && item.path === path)) {
      state.pending = [...state.pending, { kind: "file", path, name: label.split(/[\\/]/).pop() || "file", label, fromPill: true }];
    }
  }
  // A file's mark gone, by Backspace, a selection deleted or an undo: so is what it stood for.
  function dropUnmarkedFiles() {
    const shown = new Set([...input.querySelectorAll(".pill-file")].map((node) => node.textContent));
    const kept = state.pending.filter((item) => !item.fromPill || shown.has(item.label));
    if (kept.length !== state.pending.length) { state.pending = kept; chips(); controls(); }
  }
  input.addEventListener("input", dropUnmarkedFiles);
  const mentionPicker = M.picker(field, $("cd-pop"), {
    edit: (change) => edit(change),
    refresh: askMentionSources,
    pipsDetail: "Your Pips · @ one to hand it a job",
    sources: () => ({
      plugins: mentionData.plugins,
      outputs: artifactsOffer ? OUTPUT_CHOICES.filter(([value]) => !Array.isArray(artifactsOffer.outputs) || !artifactsOffer.outputs.length || artifactsOffer.outputs.includes(value)) : [],
      pips: mentionData.offered ? mentionData.pips.filter((p) => M.PIP_TYPES.includes(p.pip_type)).map((p) => ({ ...p, pip_id: p.id,
        detail: typeof p.folder === "string" && p.folder ? `Works in ${p.folder}` : "No folder" })) : undefined,
      pipsLoading: mentionData.loading, pipsError: mentionData.error, pipsEmpty: "No Pips yet",
      files: mentionData.files,
    }),
    face: (it, i) => {
      const index = it.pipRow ? M.PIP_TYPES.indexOf(it.pipRow.pip_type) : -1;
      if (index < 0 || !window.PipConcepts?.plush) return "";
      M.ensureFaceStyles(document);
      return `<span class="pi-pip-face" aria-hidden="true">${window.PipConcepts.plush.markup({ index, name: it.pipRow.name }, "idle", `pickerPip${i}`, { includeStyles: false })}</span>`;
    },
    icon: (it) => {
      if (it.pluginId) {
        wantLogo(it.pluginId);
        const logo = pluginLogos.get(it.pluginId);
        return `<span class="pi-icon pi-plugin-mark" aria-hidden="true" data-plugin-mark="${M.esc(it.pluginId)}">${logo ? `<img src="${M.esc(logo)}" alt="">` : '<span class="codicon codicon-plug"></span>'}</span>`;
      }
      return it.artifactKind ? `<span class="pi-icon codicon codicon-${M.esc(it.artifactGlyph)}" aria-hidden="true"></span>`
        : `<span class="pi-icon codicon ${M.rowIconClass(it)}" aria-hidden="true"></span>`;
    },
    // The name is the words: the model reads "ask Scout", and what a Pip is comes beside them (chatdgc_send's named Pips).
    pipPart: (p) => { const name = p.name.replace(/\s+/g, " ").trim(); return { kind: "pip", label: name, wire: name, identity: p.id, pipType: p.pip_type }; },
    // Its name stays in the sentence the model reads, as a Pip's does; the file itself rides along as an attachment.
    filePart: (file) => (file.path ? { kind: "file", label: file.label, wire: file.label, identity: file.path } : null),
    allow: (part) => {
      if (part.kind !== "file" || state.pending.length < MAX_PENDING) return true;
      showNotice(`Attach up to ${MAX_PENDING} things to one message.`, "info");
      return false;
    },
    picked: (part) => { if (part.kind === "file") { fileMarkPending(part.identity, part.label); chips(); } },
  });
  /** Stop: the reply ends where it is, and nothing queued goes after it. */
  function stopReply() { state.stopping = true; vscode.postMessage({ type: "stop" }); }
  stop.addEventListener("click", stopReply);

  // ---- dictation: the microphone beside Send records on the computer you're at (DGC Voice). While it records, the
  // box's bottom row is the voice bar (media/voicebar.js): Cancel, the live waveform and time, Stop (what you said
  // goes in the box) and Send (it goes in the box and is sent). The first press with no model opens Settings -> Voice.
  const mic = $("cd-mic"), voiceRow = $("cd-voice"), box = $("cd-box");
  const voice = window.DgcVoiceBar ? window.DgcVoiceBar.create("chatdgc") : null;
  if (voice) voiceRow.innerHTML = voice.markup(); else mic.hidden = true;
  let micState = "idle";
  function micShow(next, action = "") {
    micState = ["starting", "recording", "writing"].includes(next) ? next : "idle";
    voice?.state(micState, action);
    box.classList.toggle("dictating", micState !== "idle");
    if (micState === "recording") announce("Recording. Stop to add it to your message, or press Escape to cancel.");
  }
  function micCancel() {
    micShow("idle");
    vscode.postMessage({ type: "micCancel" });
    announce("Recording cancelled.");
    input.focus();
  }
  mic.addEventListener("click", () => {
    if (micState !== "idle") return;
    hideNotice();
    micShow("starting");
    vscode.postMessage({ type: "micStart" });
  });
  voiceRow.addEventListener("click", (e) => {
    const action = e.target.closest?.("[data-voice-action]")?.dataset.voiceAction;
    if (action === "cancel") micCancel();
    else if ((action === "stop" || action === "send") && micState === "recording") {
      micShow("writing", action);
      vscode.postMessage({ type: "micStop", mode: action === "send" ? "send" : "insert" });
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && voiceMode?.active) { e.preventDefault(); e.stopPropagation(); voiceMode.end(); return; }
    if (e.key === "Escape" && (micState === "recording" || micState === "starting") && e.target !== input) { e.preventDefault(); micCancel(); }
  }, true);

  // ---- voice mode (media/voicemode.js): a spoken conversation. The box's bottom row is its bar: End, the waveform
  // (yours while it listens, the reply's while it speaks) and Done / Stop.
  // (var: controls() may run before these lines do, and reads them as not-yet-made.)
  var voiceModeButton = $("cd-voicemode");
  var voiceTalk = window.DgcVoiceBar ? window.DgcVoiceBar.create("chatdgc-talk") : null;
  var voiceMode = voiceTalk && reader && window.DgcVoiceMode ? window.DgcVoiceMode.create({
    bar: voiceTalk, reader,
    post: (m) => vscode.postMessage(m),
    deliver: (text) => edit(() => { input.value = ""; dictated(text); submit(true); }),
    messages: () => state.messages,
    show: (on) => {
      if (box.classList.contains("talking") === on) return;   // only when voice mode comes or goes
      box.classList.toggle("talking", on);
      voiceRow.innerHTML = on ? voiceTalk.markup("conversation") : (voice ? voice.markup() : "");
      if (on) voiceTalk.refresh();
    },
    notify: (text, kind) => showNotice(text, kind),
  }) : null;
  voiceModeButton.addEventListener("click", () => { hideNotice(); voiceMode?.start(); });
  voiceRow.addEventListener("click", (e) => {
    const action = e.target.closest?.("[data-voice-action]")?.dataset.voiceAction;
    if (voiceMode?.active && (action === "end" || action === "turn")) voiceMode.action(action);
  });
  /** What was said, at the caret (or over the selection), spaced from its neighbours. */
  function dictated(text) {
    const start = input.selectionStart ?? input.value.length, end = input.selectionEnd ?? start;
    const before = input.value.slice(0, start), after = input.value.slice(end);
    // Nobody can say an invisible character, so one in a transcript is the speech model's noise, and goes without a notice.
    const said = window.DgcPasteClean?.classify(text).clean ?? text;
    const piece = (before && !/\s$/.test(before) ? " " : "") + said + (after && !/^\s/.test(after) ? " " : "");
    input.focus();
    edit(() => input.setRangeText(piece, start, end, "end"));
    grow(); controls(); saveDraft();
    announce("Added what you said.");
  }
  function submit(spoken = false) {
    // The box's words as a message: the blank lines around them go, and the first line keeps its indentation.
    const text = window.DgcPasteClean?.trimDraft(input.value) ?? input.value;
    // /mods, or a running mod's own "/name args": run here at once, never sent to the model.
    if (!spoken && !readOnly() && !state.unavailable && !state.pending.length && mods?.intercept(text)) {
      edit(() => { input.value = ""; });
      grow(); saveDraft();
      return;
    }
    if ((!text.trim() && !state.pending.length) || !state.conversation || state.unavailable || readOnly()) return;
    // With no provider nothing is sent: it says so, and what you wrote stays in the box.
    if (state.noProvider) {
      modelNotice(window.DgcMarkdown?.modelWords?.("no_provider") || { headline: "No model provider yet.", next: "Add one to start.", fix: true });
      notice.dataset.noProvider = "1";
      return;
    }
    if (state.research && state.pending.length) { showNotice("Deep research reads the web: send files without it, or turn it off.", "info"); return; }
    if (state.research && !text.trim()) return;
    const item = { text, research: !!state.research, model: modelPick.value || "", thinking: thinkingPick.value || "",
                   search: searchMode(), study: !!state.study, pending: state.pending,
                   output: !state.research && artifactsOffer && state.output !== "auto" ? state.output : "",
                   mentions: state.research ? [] : field.marks(text), parts: field.parts() };
    // One step, so Cmd+Z right after sending brings the message back, chips and all.
    edit(() => { input.value = ""; state.pending = []; });
    grow(); saveDraft(); chips();
    if (state.research) researchMode(false);
    if (state.output !== "auto") outputChoice("auto");
    // While it's answering (or summarizing), the message waits its turn in the queue: it goes when the
    // reply finishes. Voice mode never gets here busy -- it waits for the reply itself.
    if (busyNow()) { enqueue(item); controls(); return; }
    dispatch(item, spoken);
  }
  /** Sends one message the box held (now, or when its turn came). */
  function dispatch(item, spoken = false) {
    if (item.research) {
      vscode.postMessage({ type: "research", text: item.text, model: item.model, thinking: item.thinking });
      state.lastSent = { text: item.text, research: true, pending: [] };
      state.planAsked = true; state.busy = true;
      hideNotice(); controls();
      return;
    }
    vscode.postMessage({ type: "send", text: item.text, model: item.model, thinking: item.thinking,
                         search: item.search, study: item.study, ...(spoken ? { voice: true } : {}),
                         ...(item.mentions?.length ? { display_mentions: item.mentions } : {}),
                         ...(item.output ? { output: item.output } : {}),
                         ...(item.pending.length ? { attachments: item.pending.map(({ kind, path, name, data, text: pasted, conversation_id, project_id, attachment_id }) =>
                           ({ kind, name, ...(path ? { path } : {}), ...(data ? { data } : {}), ...(pasted ? { text: pasted } : {}),
                              ...(kind === "library" ? { ...(conversation_id ? { conversation_id } : { project_id }), attachment_id } : {}) })) } : {}) });
    state.lastSent = { text: item.text, research: false, pending: item.pending, item };
    state.busy = true;        // until the turn says otherwise: no second send in the meantime
    hideNotice();
    dropLocal({ keepFailed: false });
    showSending(item);
    controls();
  }

  // ---- the queue: messages sent while it's answering wait above the box, in order. When the reply
  // finishes, the first goes, and the next when that one's reply finishes. Stop, or a reply that failed, sends
  // none of them: they all come back to the box, for you to decide. Kept per chat with
  // the draft, so a reload doesn't lose them (they come back to the box then, never sent on their own).
  const MAX_QUEUED = 10;
  const queueKey = (id) => `queue:${id || "new"}`;
  const busyNow = () => state.busy || state.compacting;
  function queued() {
    const id = state.conversation?.id || "new";
    if (state.queueFor !== id) {
      state.queueFor = id;
      try { const saved = (vscode.getState() || {})[queueKey(id)]; state.queue = Array.isArray(saved) ? saved : []; } catch { state.queue = []; }
    }
    return state.queue;
  }
  function saveQueue() {
    try {
      // Pasted images and long pastes stay in memory only: the state a webview keeps is small.
      const light = queued().map((item) => {
        const pending = item.pending.filter((p) => !p.data && !p.text);
        return { ...item, pending, lostAttachments: item.pending.length - pending.length };
      });
      vscode.setState({ ...(vscode.getState() || {}), [queueKey(state.queueFor)]: light.length ? light : undefined });
    } catch {}
  }
  function enqueue(item) {
    const list = queued();
    if (list.length >= MAX_QUEUED) {
      giveBack(item);
      showNotice(`${MAX_QUEUED} messages are already waiting: send them first, or remove one.`, "info");
      return;
    }
    list.push(item); saveQueue(); queueView();
    announce(`Queued: it goes when the reply finishes${list.length > 1 ? `, after ${list.length - 1} more` : ""}.`);
  }
  /** One queued message back in the box, below anything typed there. */
  // `replace`: the message takes the draft's place (the queue's Edit, after its row asked: Replace draft). The draft it
  // replaced, its words and its files, is one Undo away.
  function giveBack(item, { replace = false } = {}) {
    const typed = replace ? "" : input.value.trim();
    edit(() => {
      if (!typed && item.parts) field.writeParts(item.parts); else input.value = typed ? `${typed}\n\n${item.text}` : item.text;
      state.pending = replace ? [...item.pending] : [...state.pending, ...item.pending];
    });
    // After a reload the host has forgotten what was let through; a marked file is let through again.
    for (const pending of item.pending) if (pending.fromPill && pending.path) vscode.postMessage({ type: "mentionFile", path: pending.path });
    chips();
    if (item.research && !typed) researchMode(true);
    grow(); saveDraft(); controls();
  }
  /** Every queued message back in the box, in order, after Stop or a reply that failed. */
  function restoreQueue() {
    const list = queued().splice(0);
    if (!list.length) return;
    const lost = list.some((item) => item.lostAttachments > 0);
    const typed = input.value.trim();
    edit(() => {
      input.value = [...list.map((item) => item.text.trim()), ...(typed ? [typed] : [])].filter(Boolean).join("\n\n");
      state.pending = [...list.flatMap((item) => item.pending), ...state.pending];
    });
    chips();
    grow(); saveDraft(); saveQueue(); queueView(); controls();
    announce(list.length === 1 ? "The queued message is back in the box." : `The ${list.length} queued messages are back in the box.`);
    if (lost) showNotice("A queued message had pasted files that could not survive the reload. Review it and attach them again before sending.", "info");
  }
  /** The reply finished: the next queued message goes. */
  function sendNext() {
    if (busyNow() || state.unavailable || !state.conversation || readOnly()) return;
    const list = queued();
    if (!list.length) return;
    const item = list.shift(); saveQueue(); queueView();
    dispatch(item);
  }
  function queueView() {
    const box = $("cd-queue");
    const list = queued();
    box.hidden = !list.length;
    if (!list.length) { box.replaceChildren(); return; }
    const head = el("p", "cd-queue-head", list.length === 1 ? "Queued: sends when the reply finishes" : `${list.length} queued: each sends when the reply before it finishes`);
    const rows = el("ol", "cd-queue-list");
    // Ids are for this drawing only: a queued message has none of its own, and the queue is drawn afresh on each change.
    const byId = new Map(list.map((item, i) => [`q${i}`, item]));
    const take = (id) => { const item = byId.get(id), at = queued().indexOf(item); return at < 0 ? null : queued().splice(at, 1)[0]; };
    window.DgcMessageQueue?.render(rows, [...byId].map(([id, item]) => {
      const words = item.text.trim().replace(/\s+/g, " ") || item.pending.map((p) => p.name).join(", ");
      return { id, text: (item.research ? "Deep research: " : "") + words, title: item.text, files: item.pending.length,
               fileNames: item.pending.map((p) => p.name).join(", ") };
    }), {
      textClass: "cd-queue-text", rowClass: "cd-queue-item", editClass: "cd-queue-edit", removeClass: "cd-queue-remove",
      reorder: list.length > 1 ? (order) => {
        const arranged = order.map((id) => byId.get(id)).filter(Boolean);
        queued().splice(0, queued().length, ...arranged);
        saveQueue(); queueView();
      } : null,
      // Edit: back to the box. A draft already there (words, or a file) is asked about first, on the row (Keep draft /
      // Replace draft, media/messagequeue.js), as Work's queue and a Pip's ask.
      edit: (id) => { const taken = take(id); saveQueue(); queueView(); if (taken) giveBack(taken, { replace: true }); input.focus(); input.setSelectionRange(input.value.length, input.value.length); },
      draft: () => !!(input.value.trim() || state.pending.length),
      remove: (id) => { take(id); saveQueue(); queueView(); input.focus(); },
      copy: (id) => vscode.postMessage({ type: "copy", text: byId.get(id)?.text || "" }),
    });
    box.replaceChildren(head, rows);
    trayView();
  }

  // ---- the bar for what is going on (the tray, media/shared/tray.js: the same bar as Work's and a Pip's chat). One
  // line on the box, in a soft shell round both: the messages you queued, a file or a canvas being made, the chat being
  // summarized, and its fallback model answering are each a pill; a pill opens its detail just above. Nothing going
  // on: no bar. Attachments stay in the box, and the folder it reads stays the box's own Folder button (it is how the
  // chat is set, not something going on).
  const TRAY_TITLES = { queue: "Queued messages", making: "Being made", summarizing: "Summarizing", fallback: "Fallback model", wakeups: "Wake-ups", paste: "Pasted text" };
  // This chat's wake-ups, as Work has them (media/main.js): the host posts {type: "wakeups", items: [{id, at, why}]}
  // when the chat's row changes and when it opens; soonest first. Cancel asks the host to take one back.
  var wakeups = [];                              // (`var`: the bar follows while the page is still starting up)
  const wakeupClock = (iso) => { const d = new Date(String(iso || "")); return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false }); };
  const wakeupsPanel = el("div", "tray-note cd-wakes");
  function setWakeups(items) {
    wakeups = (Array.isArray(items) ? items : []).filter((w) => w && typeof w.id === "string" && typeof w.why === "string" && typeof w.at === "string" && wakeupClock(w.at))
      .sort((a, b) => Date.parse(a.at) - Date.parse(b.at)).slice(0, 8);
    trayView();
    if (tray?.open?.kind === "wakeups") { if (wakeups.length) paintWakeups(); else tray.close(); }
  }
  function paintWakeups() {
    const list = el("ul", "cd-wake-list");
    for (const w of wakeups) {
      const row = el("li", "cd-wake-row"), when = wakeupClock(w.at);
      const cancel = el("button", "tray-note-act", "Cancel"); cancel.type = "button"; cancel.dataset.trayFocus = "";
      cancel.title = `Cancel the wake-up at ${when}`; cancel.setAttribute("aria-label", `Cancel the wake-up at ${when}: ${w.why}`);
      cancel.addEventListener("click", () => { cancel.disabled = true; vscode.postMessage({ type: "cancelWakeup", id: w.id }); });
      const why = el("span", "cd-wake-why", w.why); why.title = w.why;
      row.append(el("span", "cd-wake-when", when), why, cancel);
      list.append(row);
    }
    wakeupsPanel.replaceChildren(list);
    return wakeupsPanel;
  }
  const trayNote = el("div", "tray-note");
  const trayMaking = () => { const doing = state.busy && state.replyId ? state.searching[state.replyId] : null; return doing && (doing.kind === "making" || doing.kind === "canvas") ? doing : null; };
  const trayFallback = () => (state.fallbackOn && state.fallbackOffered ? modelName(state.fallbackOn.model) : "");
  function traySpec(kind) {
    if (kind === "queue") {
      const count = queued().length;
      return { icon: "list-ordered", num: String(count), after: "queued", detail: count === 1 ? "message: it sends when the reply finishes" : "messages: each sends when the reply before it finishes",
        label: `${count} ${count === 1 ? "message" : "messages"} queued for when the reply finishes`, tip: `Queue · ${count} ${count === 1 ? "message" : "messages"} waiting` };
    }
    if (kind === "making") {
      const doing = trayMaking();
      if (!doing) return null;
      const canvas = doing.kind === "canvas", what = doing.text || (canvas ? "the canvas" : "the file");
      return { icon: canvas ? "edit" : "new-file", word: canvas ? "Writing" : "Making", num: what, live: true,
        label: canvas ? `Writing in the canvas ${what}` : `Making ${what}`, tip: canvas ? `Writing in the canvas ${what}` : `Making ${what}` };
    }
    if (kind === "summarizing") {
      const brief = state.briefing || state.compactingBrief;
      return { icon: "fold", num: brief ? "Writing the brief" : "Summarizing", live: true, detail: brief ? "of this chat for Work" : "earlier messages to fit the context window",
        label: brief ? "Writing a brief of this chat for Work" : "Summarizing earlier messages to fit the context window",
        tip: brief ? "Writing a brief of this chat for Work" : "Summarizing earlier messages to fit the context window" };
    }
    if (kind === "wakeups") {
      const next = wakeups[0];
      if (!next) return null;
      return wakeups.length === 1
        ? { icon: "watch", word: "Wakes", num: wakeupClock(next.at), detail: next.why, label: `Wakes at ${wakeupClock(next.at)} to: ${next.why}`, tip: `Wakes at ${wakeupClock(next.at)} · ${next.why}` }
        : { icon: "watch", num: String(wakeups.length), after: "wake-ups", detail: `next at ${wakeupClock(next.at)}`,
          label: `${wakeups.length} wake-ups waiting, the next at ${wakeupClock(next.at)}`, tip: `${wakeups.length} wake-ups · the next at ${wakeupClock(next.at)}` };
    }
    if (kind === "paste") {
      const said = window.DgcPasteClean?.pill(field.cleaned.n, field.cleaned.counts);
      return said ? { icon: "eye-closed", ...said } : null;
    }
    if (kind === "fallback") {
      const on = trayFallback(), main = modelName(modelPick.value) || "Its model";
      if (!on) return null;
      return { icon: "arrow-swap", num: on, need: true, tone: "warn", needWord: "fallback", detail: `is answering: ${main} didn’t`,
        label: `${on}, its fallback, is answering: ${main} didn’t answer`, tip: `${main} didn’t answer, so its fallback ${on} is answering` };
    }
    return null;
  }
  // A kind's detail: the queue's own rows, or what it is in words with the one thing to do about it.
  function trayDetail(kind) {
    if (kind === "queue") return $("cd-queue");
    if (kind === "wakeups") return wakeups.length ? paintWakeups() : null;
    if (kind === "paste") return field.note;
    const lines = [], acts = [];
    if (kind === "making") {
      const spec = traySpec(kind);
      if (!spec) return null;
      lines.push(`${spec.label}. It is in the reply when it is done.`);
      acts.push(["Stop", "Stop the reply where it is", () => { tray.close(); stopReply(); }]);
    } else if (kind === "summarizing") {
      lines.push(state.briefing || state.compactingBrief ? "Writing a brief of this chat for Work." : "Summarizing earlier messages so this chat fits the context window.",
        "What you send meanwhile waits in the queue and goes when it is done.");
    } else if (kind === "fallback") {
      const on = trayFallback(), main = modelName(modelPick.value) || "Its model";
      if (!on) return null;
      lines.push(`${main} didn’t answer, so its fallback ${on} is answering.`, `It tries ${main} again with your next message.`);
      acts.push(["Change model", "Choose this chat's model and its fallback", () => { tray.close({ restore: false }); $("cd-model-pill").click(); }]);
    } else return null;
    trayNote.replaceChildren(...lines.map((text, i) => el("p", i ? "tray-note-more" : "", text)));
    if (acts.length) {
      const row = el("div", "tray-note-acts");
      for (const [text, title, run] of acts) { const b = el("button", "tray-note-act", text); b.type = "button"; b.title = title; b.dataset.trayFocus = ""; b.addEventListener("click", run); row.append(b); }
      trayNote.append(row);
    }
    return trayNote;
  }
  const trayParts = window.DgcTray.build("cd-tray", "Going on in this chat");
  $("cd-box").before(trayParts.line);
  trayParts.popClose.innerHTML = '<span class="codicon codicon-close" aria-hidden="true"></span>';
  // (`var`: the page asks the bar to follow while it is still starting up, before this line has run.)
  var tray = window.DgcTray.create({ ...trayParts, moreId: "cd-tray-more",
    keep: ["queue", "fallback", "summarizing", "making", "wakeups", "paste"], spec: traySpec, detail: trayDetail, title: (kind) => TRAY_TITLES[kind] || "",
    // Alone on the bar, the paste pill has its one action at the end of the line.
    solo: (kind) => (kind === "paste" ? ["Dismiss", "Stop showing this notice", () => field.note?.querySelector("button")?.click()] : null),
    popFocus: (kind, node) => node.querySelector("[data-tray-focus], .dgc-queue-handle, button:not(:disabled)"),
    input, popTop: () => document.querySelector(".cd-head")?.getBoundingClientRect().bottom || 0,
    over: ".dgc-menu, .dgc-queue-menu, dialog",
    words: { more: "Show the rest of what is going on", list: "The rest of what is going on in this chat" } });
  var traySig = "";
  function trayView() {
    if (!tray) return;
    const kinds = [];
    if (queued().length) kinds.push("queue");
    if (trayMaking()) kinds.push("making");
    if (state.compacting) kinds.push("summarizing");
    if (trayFallback()) kinds.push("fallback");
    if (wakeups.length) kinds.push("wakeups");
    if (field?.cleaned.n) kinds.push("paste");
    const sig = JSON.stringify(kinds.map((kind) => [kind, traySpec(kind)]));
    if (sig === traySig) return;
    traySig = sig;
    tray.render(kinds);
    for (const kind of kinds) tray.paint(kind);
    if (tray.open && !["more", "queue", "wakeups", "paste"].includes(tray.open.kind)) trayDetail(tray.open.kind);   // its words follow what it is doing
  }
  const researchToggle = $("cd-research");
  /** Deep research for the next message: a plan first, then the reading. Off again once it's sent. */
  function researchMode(on) {
    state.research = !!on;
    researchToggle.setAttribute("aria-pressed", String(state.research));
    placeholder();
  }
  const studyToggle = $("cd-study");
  /** Study mode: the chat's, on from the next message until it's turned off (the conversation says which). */
  function studyMode(on) {
    state.study = !!on;
    studyToggle.setAttribute("aria-pressed", String(state.study));
    placeholder();
  }
  /** What the box asks for: research, study, a project's new chat, or anything. (Every redraw asks this.) */
  function placeholder() {
    const project = isProjectPage() ? projectOf(state.conversation) : null;
    input.placeholder = readOnly() ? "Open here to carry on in this window"
      : state.research ? "What should I research?" : state.study ? "What do you want to learn?"
      : project ? `New chat in ${project.name}` : state.folderOn && state.folder ? `Ask about ${folderName(state.folder)}` : "Ask anything";
  }
  /** The read-only bar above the box, in Work's words, while another window's DGC writes to this chat. */
  function elsewhereBar() {
    const bar = $("cd-elsewhere");
    if (!bar) return;
    const on = readOnly();
    bar.hidden = !on;
    const button = $("cd-elsewhere-open");
    if (button) button.disabled = false;
    if (!on) return;
    const plain = state.elsewhere.state === "moved" ? "This chat is open in another window now."
      : "This chat is open in another window.";
    // Where it is open, and whether it is writing there, when the DGC holding it said so (holderWords.ts): the head in
    // bold, then the rest. Otherwise the plain sentence. Text only.
    const node = $("cd-elsewhere-text"), note = state.elsewhere.note;
    const head = typeof note?.head === "string" ? note.head.slice(0, 300) : "";
    if (!node) return;
    if (!head) { node.textContent = plain; return; }
    const where = document.createElement("strong");
    where.className = "elsewhere-where";
    where.textContent = head;
    const detail = typeof note.detail === "string" ? note.detail.slice(0, 600) : "";
    node.replaceChildren(where, ...(detail ? [document.createTextNode(` ${detail}`)] : []));
  }
  $("cd-elsewhere-open")?.addEventListener("click", (e) => {
    e.currentTarget.disabled = true;               // one click: the bar goes once this window has it
    vscode.postMessage({ type: "openHere" });
  });
  researchToggle.addEventListener("click", () => { researchMode(!state.research); input.focus(); });
  studyToggle.addEventListener("click", () => { studyMode(!state.study); input.focus(); });
  modelPick.addEventListener("change", () => { state.model = modelPick.value; meter(); });
  thinkingPick.addEventListener("change", () => { state.thinking = thinkingPick.value; });
  $("cd-temporary").addEventListener("change", (e) => vscode.postMessage({ type: "newChat", temporary: e.target.checked }));
  $("cd-new").addEventListener("click", () => vscode.postMessage({ type: "newChat" }));
  // ---- "+": the same menu as Work's, in place of the paperclip that went straight to a file window (U3, 7 Nov): your files
  // through the @ list Work uses, your Library, or the computer's file window when you ask for it.
  const addButton = $("cd-attach"), addMenu = $("cd-add-menu");
  function closeAddMenu(focus) {
    if (addMenu.hidden) return;
    addMenu.hidden = true; addButton.setAttribute("aria-expanded", "false");
    if (focus) addButton.focus();
  }
  function openAddMenu() {
    addMenu.innerHTML = window.DgcMenu.html([{ name: "Add to the message", rows: [
      { id: "files", icon: "file-directory", label: "Files and folders", hint: "@" },
      { id: "library", icon: "library", label: "From your Library", hint: "Recent files" },
      { id: "upload", icon: "cloud-upload", label: "Upload from this computer", hint: "File window" }] }], { data: "add" });
    addMenu.querySelectorAll("[data-add]").forEach((row) => row.addEventListener("click", () => {
      closeAddMenu(false);
      if (row.dataset.add === "files") {
        input.focus();
        const at = input.selectionStart ?? input.value.length, before = input.value.slice(0, at);
        document.execCommand("insertText", false, (before && !/\s$/.test(before) ? " " : "") + "@");
      } else vscode.postMessage({ type: "attach", from: row.dataset.add });
    }));
    addMenu.hidden = false; addButton.setAttribute("aria-expanded", "true");
    addMenu.querySelector(".dgc-menu-row")?.focus();
  }
  addButton.addEventListener("click", (e) => { e.stopPropagation(); if (addMenu.hidden) openAddMenu(); else closeAddMenu(true); });
  window.DgcMenu?.keys(addMenu, { close: closeAddMenu, trigger: addButton });
  document.addEventListener("click", (e) => { if (!addMenu.hidden && !addMenu.contains(e.target) && !addButton.contains(e.target)) closeAddMenu(false); });
  /** A pasted image, scaled so its longer side is at most IMAGE_SIDE; JPEG when that is smaller. */
  function pastedImage(file) {
    return new Promise((resolve) => {
      const reader = new FileReader();
      reader.onload = () => {
        const picture = new Image();
        picture.onload = () => {
          const scale = Math.min(1, IMAGE_SIDE / Math.max(picture.naturalWidth, picture.naturalHeight));
          const canvas = document.createElement("canvas");
          canvas.width = Math.max(1, Math.round(picture.naturalWidth * scale));
          canvas.height = Math.max(1, Math.round(picture.naturalHeight * scale));
          canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
          const png = canvas.toDataURL("image/png"), jpeg = canvas.toDataURL("image/jpeg", 0.88);
          resolve(jpeg.length < png.length ? jpeg : png);
        };
        picture.onerror = () => resolve(null);
        picture.src = String(reader.result || "");
      };
      reader.onerror = () => resolve(null);
      reader.readAsDataURL(file);
    });
  }
  // ---- dropping files: from VS Code's Explorer they come as addresses (the extension checks and reads them);
  // from the system's file manager as files, which the page can read only when they're images or text.
  const TEXT_FILE = /\.(txt|md|markdown|csv|tsv|json|log|ya?ml|xml|html?|css|js|ts|py|sh|sql|toml|ini)$/i;
  const carriesFiles = (e) => [...(e.dataTransfer?.types || [])].some((t) => t === "Files" || /uri-list/.test(t));
  document.addEventListener("dragover", (e) => {
    if (!carriesFiles(e) || state.unavailable || readOnly()) return;
    e.preventDefault();
    document.body.classList.add("cd-dropping");
  });
  document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) document.body.classList.remove("cd-dropping"); });
  // "Drop to attach" over the box, the shared overlay (media/shared/composer.js), while files are anywhere over the tab.
  window.DgcComposer?.dropZone($("cd-box"), { listen: document, accepts: (e) => carriesFiles(e) && !state.unavailable && !readOnly(),
    isFull: () => state.pending.length >= 10, full: "Up to 10 attachments" });
  document.addEventListener("drop", async (e) => {
    if (!carriesFiles(e)) return;
    e.preventDefault();
    document.body.classList.remove("cd-dropping");
    if (readOnly()) return;                            // nothing is attached to a chat another window writes to
    const listed = e.dataTransfer.getData("application/vnd.code.uri-list") || e.dataTransfer.getData("text/uri-list") || "";
    let uris = [];
    try { uris = listed.trim().startsWith("[") ? JSON.parse(listed) : listed.split(/\r?\n/); } catch { uris = []; }
    uris = uris.map((u) => String(u).trim()).filter((u) => u && !u.startsWith("#") && u.startsWith("file:"));
    if (uris.length) { vscode.postMessage({ type: "dropped", uris }); return; }
    let skipped = 0;
    for (const file of [...(e.dataTransfer.files || [])].slice(0, 10 - state.pending.length)) {
      if (/^image\/(png|jpeg|gif|webp)$/.test(file.type)) {
        const data = await pastedImage(file);
        if (data) state.pending.push({ kind: "image", name: file.name || "Image", data, size: Math.round(data.length * 0.75) });
      } else if ((file.type.startsWith("text/") || TEXT_FILE.test(file.name)) && file.size <= 2 * 1024 * 1024) {
        state.pending.push({ kind: "text", name: file.name, text: await file.text() });
      } else skipped++;
    }
    if (skipped) showNotice("Use + to attach that kind of file: Upload from this computer.", "info");
    chips(); controls(); input.focus();
  });
  input.addEventListener("paste", async (e) => {
    const files = [...(e.clipboardData?.files || [])].filter((f) => /^image\/(png|jpeg|gif|webp)$/.test(f.type));
    const paste = M.pasteFrom(e.clipboardData);
    if (files.length) {
      e.preventDefault();
      for (const file of files.slice(0, 10 - state.pending.length)) {
        const data = await pastedImage(file);
        if (data) edit(() => state.pending.push({ kind: "image", name: file.name && file.name !== "image.png" ? file.name : "Pasted image", data,
                                                  size: Math.round(data.length * 0.75) }));
        else showNotice("That image couldn't be read.");
      }
      chips(); controls();
    } else if (paste.clean.length > PASTE_AS_FILE && state.pending.length < 10) {
      // The chip's text is what reaches the model, so it is cleaned as any paste is. Two steps, as in the box: one undo
      // gives back the paste as it was copied, and the next takes it away.
      e.preventDefault();
      const chip = (text) => ({ kind: "text", name: "Pasted text", text, pasted: true });
      if (paste.removed) {
        const asCopied = chip(paste.raw);
        edit(() => state.pending.push(asCopied));
        edit(() => { state.pending[state.pending.indexOf(asCopied)] = chip(paste.clean); });
        field.noteCleaned(paste);
      } else edit(() => state.pending.push(chip(paste.clean)));
      chips(); controls();
    }
  });
  $("cd-menu").innerHTML = window.DgcIcons.html("more");      // the chat's ⋯: the one More glyph (media/shared/icons.js)
  $("cd-menu").addEventListener("click", () => vscode.postMessage({ type: "menu" }));
  $("cd-earlier").addEventListener("click", (e) => {
    const first = state.messages[0];
    if (!first) return;
    e.currentTarget.disabled = true;
    vscode.postMessage({ type: "earlier", before: first.id });
  });
  function fillModels() {
    // A fresh chat inherits the user's saved default. The backend may have
    // created its empty draft before the editor supplied that provider.
    const current = state.model || (state.messages.length
      ? (state.conversation?.model || state.defaultModel || "")
      : (state.defaultModel || state.conversation?.model || ""));
    const ids = state.modelProfiles.length ? [current] : [current, ...state.models];
    for (const profile of state.modelProfiles) {
      // The current host when it isn't a saved provider: its models are plain names.
      if (!profile.id) { ids.push(...(state.hostModels || [])); continue; }
      const models = state.providerModels[profile.id] || [profile.model || ""];
      for (const id of models) {
        // An All models provider has no name to offer until its host has listed them: never an empty one.
        if (!id && profile.kind !== "subscription") continue;
        ids.push(profile.kind === "subscription" ? `subscription:${profile.engine}${id ? `:${id}` : ""}` : `provider:${profile.id}:${id}`);
      }
    }
    const offered = [...new Set(ids.filter(Boolean))];
    modelPick.replaceChildren(...offered.map((id) => { const option = el("option", "", id); option.value = id; return option; }));
    modelPick.value = current;
    modelPick.hidden = !offered.length;
    thinkingPick.value = state.thinking || state.conversation?.thinking || "off";
    updatePill();
    meter();
    refreshPicker();
  }

  // ---- the welcome: ChatDGC's mark, its slashes drawn in one after another, and a line for the time of day,
  // chosen once a chat (a render must never change it under you). A temporary chat says it keeps nothing.
  const GREETINGS = {
    morning: ["Good morning. Where should we start?", "Morning. What's first today?", "A fresh page. What's on your mind?"],
    afternoon: ["Good afternoon. What are we figuring out?", "What can we get done this afternoon?", "Afternoon. Bring me a question."],
    evening: ["Good evening. What's on your mind?", "Evening. Let's think something through.", "Winding down, or just getting going?"],
    night: ["Up late? I'm here.", "Quiet hours. What are you thinking about?", "Night owl mode. Ask away."],
  };
  let greeted = { key: null, text: "", node: null };
  function greeting() {
    const key = `${state.conversation?.id || "new"}:${state.conversation?.temporary ? "t" : ""}`;
    if (greeted.key === key) return greeted.text;
    greeted.node = null;
    const hour = new Date().getHours();
    const part = hour >= 5 && hour < 12 ? "morning" : hour >= 12 && hour < 17 ? "afternoon" : hour >= 17 && hour < 22 ? "evening" : "night";
    const lines = state.conversation?.temporary ? ["Off the record. Nothing here is kept."] : GREETINGS[part];
    greeted = { key, text: lines[Math.floor(Math.random() * lines.length)], node: null };
    return greeted.text;
  }
  function welcome() {
    const text = greeting();
    if (greeted.node) return greeted.node;
    const box = el("div", "cd-welcome");
    const ns = "http://www.w3.org/2000/svg";
    const mark = document.createElementNS(ns, "svg");
    mark.setAttribute("viewBox", "0 0 24 24"); mark.setAttribute("class", "cd-welcome-mark"); mark.setAttribute("aria-hidden", "true");
    const bubble = document.createElementNS(ns, "path");
    bubble.setAttribute("class", "cd-welcome-bubble");
    bubble.setAttribute("d", "M5.5 2.5 H18.5 A4 4 0 0 1 22.5 6.5 V13.5 A4 4 0 0 1 18.5 17.5 H11 L6 21.5 V17.5 H5.5 A4 4 0 0 1 1.5 13.5 V6.5 A4 4 0 0 1 5.5 2.5 Z");
    const slashes = document.createElementNS(ns, "g");
    slashes.setAttribute("transform", "translate(6.53 4.53) scale(0.4560)");
    ["M7.63 4.67 L3.44 6.76 L1 21.43 L5.19 19.33 Z", "M15.32 2.57 L11.13 4.67 L8.68 21.43 L12.87 19.33 Z",
     "M23 4.67 L18.81 6.76 L16.37 19.33 L20.56 17.24 Z"].forEach((d, i) => {
      const slash = document.createElementNS(ns, "path");
      slash.setAttribute("d", d); slash.setAttribute("class", `cd-welcome-slash s${i + 1}`);
      slashes.append(slash);
    });
    mark.append(bubble, slashes);
    box.append(mark, el("h2", "", text));
    greeted.node = box;
    return box;
  }

  // ---- the model and its thinking, as main DGC shows them: one button (the model's name and a small arc for how much it
  // thinks) opening the model picker. The selects underneath are what a send reads.
  const pill = $("cd-model-pill");
  const SVG = "http://www.w3.org/2000/svg";
  const levelOf = (value) => Math.max(0, LEVELS.findIndex(([v]) => v === value));
  const svgEl = (tag, attrs) => { const n = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v)); return n; };
  // The dial: a half circle, Off on the left to Extra high on the right, a mark for each level.
  const DIAL = { cx: 60, cy: 58, r: 42 };
  const angleOf = (level) => -180 + level * 45;
  const at = (angle, r, cx = DIAL.cx, cy = DIAL.cy) => [cx + r * Math.cos(angle * Math.PI / 180), cy + r * Math.sin(angle * Math.PI / 180)];
  const arc = (to, r, cx = DIAL.cx, cy = DIAL.cy) => {
    const [x0, y0] = at(-180, r, cx, cy), [x1, y1] = at(to, r, cx, cy);
    return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 0 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  };
  function updatePill() {
    const level = levelOf(thinkingPick.value), name = modelName(modelPick.value);
    pill.hidden = modelPick.hidden && !state.noProvider;
    $("cd-model-name").textContent = state.noProvider ? "No provider" : name || "Choose a model";
    pill.querySelector(".cd-pill-arc")?.toggleAttribute("hidden", state.noProvider);
    pill.querySelector(".cd-model-chevron")?.toggleAttribute("hidden", state.noProvider);
    pill.toggleAttribute("data-no-provider", state.noProvider);
    if (state.noProvider) {
      pill.title = "No model provider yet. Click to add one in Settings → Models.";
      pill.setAttribute("aria-label", "No model provider yet. Add one in Settings, Models.");
      fitModelName();
      return;
    }
    $("cd-pill-arc-fill").setAttribute("d", level ? arc(angleOf(level), 6, 8, 9) : "");
    pill.dataset.level = LEVELS[level][0];
    pill.title = `${name || "No model"} · thinking: ${LEVELS[level][1]}${pill.classList.contains("on-plan") ? " · Using ChatGPT plan" : ""}. Click to change`;
    pill.setAttribute("aria-label", `Model ${name || "not chosen"}, thinking ${LEVELS[level][1]}. Change model and thinking`);
    // D14: its model didn't answer and its fallback does: the pill names the fallback, in red, with the word.
    const on = state.fallbackOn && state.fallbackOffered ? modelName(state.fallbackOn.model) : "";
    pill.classList.toggle("on-fallback", !!on);
    trayView();
    let word = pill.querySelector(".cd-fallback-word");
    if (on) {
      $("cd-model-name").textContent = on;
      if (!word) { word = el("span", "cd-fallback-word", "fallback"); $("cd-model-name").after(word); }
      pill.title = `${name || "Its model"} didn’t answer, so its fallback ${on} is answering. It tries ${name || "its model"} again with your next message.`;
      pill.setAttribute("aria-label", `${on}, its fallback, is answering. Change model and thinking`);
    } else word?.remove();
    askUsage(false);
    fitModelName();
  }
  // ---- the usage meter (media/shared/usagemeter.js, window.DgcUsageMeter: the one Work, ChatDGC and a Pip's chat share,
  // 0.52): the host says what this chat's model draws on and what that reported, asked when the model changes and when
  // a reply finishes; "Using ChatGPT plan" sits beside the model pill while requests use the plan.
  const UM = window.DgcUsageMeter;
  let usageView = null, usageAskedFor = null;
  function askUsage(fresh) {
    const model = String(modelPick.value || state.model || state.defaultModel || "");
    if (!fresh && model === usageAskedFor) return;
    usageAskedFor = model;
    vscode.postMessage({ type: "usageFor", model, fresh: fresh === true });
  }
  function onUsageMeter(msg) {
    usageView = UM ? UM.view(msg.meter) : null;
    const slot = $("cd-usage-slot");
    if (slot && UM) {
      slot.innerHTML = state.noProvider ? "" : UM.buttonHtml(usageView, { cls: "cd-meter cd-usage", id: "cd-usage" });
      $("cd-usage")?.addEventListener("click", (e) => {
        e.stopPropagation();
        $("cd-context-pop").hidden = true; $("cd-context").setAttribute("aria-expanded", "false");
        UM.toggle($("cd-usage"), usageView, { anchor: () => $("cd-usage"),
          link: (link) => { vscode.postMessage({ type: "openUsagePage", source: usageView?.source || "", page: link.page }); UM.close("link"); } });
      });
      if (UM.isOpen()) UM.update(state.noProvider ? null : usageView);
    }
    $("cd-plan-note").hidden = msg.plan !== true || state.noProvider;
    pill.classList.toggle("on-plan", msg.plan === true);
    fitModelName();
  }
  // The model's name stays readable: when the row is too full for it, the chips give up their words first, a step at a
  // time and no further than it takes (Temporary's, Folder's, all of them, then the meter's figure), never the name down to
  // "dee...". The steps are the box's classes.
  const FIT_STEPS = ["cd-fit-1", "cd-fit-2", "cd-fit-3", "cd-fit-4"];
  function fitModelName() {
    const box = $("cd-box"), name = $("cd-model-name");
    if (!box || !name) return;
    box.classList.remove(...FIT_STEPS);
    if (pill.hidden || getComputedStyle(name).display === "none") return;
    for (const step of FIT_STEPS) {
      if (name.clientWidth >= Math.min(name.scrollWidth, 110)) return;
      box.classList.add(step);
    }
  }
  if (typeof ResizeObserver === "function" && $("cd-box")) new ResizeObserver(() => fitModelName()).observe($("cd-box"));
  // The row can fill in after the first measure, with the box as wide as it was (a window reload: fonts, chips arriving).
  let refit = 0;
  const fitSoon = () => { if (!refit) refit = requestAnimationFrame(() => { refit = 0; fitModelName(); }); };
  if (typeof ResizeObserver === "function" && $("cd-model-name")) new ResizeObserver(fitSoon).observe($("cd-model-name"));
  document.fonts?.ready?.then(fitSoon);
  function modelName(value) {
    if (value.startsWith("subscription:")) {
      const body = value.slice("subscription:".length), cut = body.indexOf(":");
      const engine = cut < 0 ? body : body.slice(0, cut), model = cut < 0 ? "" : body.slice(cut + 1);
      return `${engine === "claude" ? "Claude Code" : "Codex"} ${model || "default"}`;
    }
    if (value.startsWith("provider:")) {
      const cut = value.indexOf(":", "provider:".length);
      return cut < 0 ? "Model" : value.slice(cut + 1);
    }
    return value;
  }
  function providerOf(value) {
    if (value.startsWith("provider:")) return value.split(":", 3)[1] || "";
    if (value.startsWith("subscription:")) return `subscription_${value.split(":", 3)[1] || ""}`;
    return "";
  }
  function setThinking(level) {
    const n = Math.max(0, Math.min(LEVELS.length - 1, level));
    if (levelOf(thinkingPick.value) === n && thinkingPick.value === LEVELS[n][0]) return;
    thinkingPick.value = LEVELS[n][0];
    thinkingPick.dispatchEvent(new Event("change"));
    updatePill();
    refreshPicker();
  }
  // ---- the model picker (media/shared/modelpicker.js, window.DgcModelPicker: the one Work, ChatDGC and a Pip's chat
  // share, 17 Nov). The pill opens it, centred: the saved connections down its rail, the chosen one's models beside it,
  // Thinking under both (ChatDGC has no Ultra: that is Work's and a Pip's). The selects underneath stay what a send reads.
  const MP = window.DgcModelPicker;
  let picker = null;
  const pickerAsked = new Set();           // the connections whose models were asked for since it opened
  const pickerOpen = () => !!picker && picker.isOpen();
  function refreshPicker() { if (pickerOpen()) picker.update(pickerView()); }
  function askModels(id) {            // ("" is the host DGC itself is on, when it isn't a saved provider)
    if (typeof id !== "string" || pickerAsked.has(id)) return;
    pickerAsked.add(id);
    vscode.postMessage({ type: "models", provider: id });
  }
  /** A model's value for a send, as fillModels names them: a subscription's, a saved provider's, or the host's own. */
  const valueOf = (profile, id) => (!profile || !profile.id ? id : profile.kind === "subscription" ? `subscription:${profile.engine}${id ? `:${id}` : ""}` : `provider:${profile.id}:${id}`);
  function pickerView() {
    const current = modelPick.value, at = providerOf(current);
    // D14: Main and Fallback at the row's end, once a fallback is set; every model row has a ⋯ with Use as main and Use
    // as fallback (Claude Code and Codex too, 9 Nov).
    const dress = (row) => {
      const on = row.value === current, isFallback = row.value === state.fallback && !on;
      const more = state.fallbackOffered && fallbackable(row.value) ? { pills: state.fallback ? (on ? [["Main", "main"]] : isFallback ? [["Fallback", "fallback"]] : []) : [],
        actions: [...(on ? [] : [{ id: "main", label: "Use as main" }]), { id: "fallback", label: isFallback ? "Stop using as fallback" : "Use as fallback", disabled: on }] } : {};
      return { ...row, current: on, ...more };
    };
    // A connection's rows: their marks as its provider says them (modelCaps), else as their names do.
    const plain = (profile, ids) => ids.filter(Boolean).map((id) => dress({ id, value: valueOf(profile, id), name: id, caps: MP.marksOf(id, state.modelCaps.get(profile && profile.id ? profile.id : "")) }));
    const sections = (conn, rows) => (conn.mark === "ollama" && conn.badge !== "cloud" ? MP.ollamaSections(rows) : [{ title: "", rows }]);
    const typed = { id: "typed", label: "Enter another model…", icon: "edit", input: { placeholder: "A model’s name, as its host knows it", label: "Model name" } };
    // ChatGPT · your plan (0.52): the shared rail entry (MP.planConnection). Not connected, it offers Connect; connected,
    // its models in the plan's own order, and "Using ChatGPT plan" while this chat uses it.
    const planConn = (profile, conn) => {
      const st = String(profile.plan || "none"), here = !!conn && conn.current;
      if (profile.kind === "plan_offer" || st !== "connected" || state.planWaiting) {
        return { ...MP.planConnection({ id: profile.id || "chatgpt_plan", state: profile.kind === "plan_offer" && st === "connected" ? "ready" : st, waiting: state.planWaiting, error: state.planError, current: here }), profile: profile.kind === "plan_offer" ? null : profile, planProfile: profile };
      }
      const rows = (conn.sections || []).flatMap((section) => section.rows || []);
      return { ...conn, ...MP.planConnection({ id: conn.id, state: st, rows, loaded: conn.loaded !== false, current: here, using: here }), error: conn.error, footer: conn.footer, profile, planProfile: profile };
    };
    const connections = state.modelProfiles.length ? state.modelProfiles.map((profile) => {
      if (profile.kind === "plan_offer") return planConn(profile, null);
      const conn = { id: profile.id || "host", name: MP.tipOf(String(profile.name || "").replace(/^Current host · /, ""), ""), profile, loaded: true, sections: [], current: profile.id === at,
        ...(typeof profile.mark === "string" ? { mark: profile.mark, badge: String(profile.badge || "") } : MP.markOf(profile.kind === "subscription" ? { engine: profile.engine } : { name: profile.name })) };
      if (!profile.id) { conn.sections = sections(conn, plain(null, [...new Set([...(conn.current && current ? [current] : []), ...(state.hostModels || [])])])); return conn; }
      const listed = state.providerModels[profile.id];
      if (profile.kind === "subscription") {
        // The CLI's own default, then its models (Claude Code's by nickname, with the version each last ran as, then
        // its fixed versions), then any other by name: the same rows as Work and a Pip's chat.
        const prefix = `subscription:${profile.engine}`, held = conn.current && current.startsWith(prefix + ":") ? current.slice(prefix.length + 1) : "";
        const first = dress({ value: prefix, name: "CLI default", desc: `Whatever ${conn.name} is set to use` });
        const names = [...new Set([...(listed || [profile.model || ""]), held])].filter(Boolean);
        if (profile.engine === "claude") {
          const facts = state.cliFacts[profile.id] || { versions: {}, fixed: [] };
          const rows = MP.claudeRows({ hints: (listed || []).filter(Boolean).filter((id) => !/^claude-/.test(id)), versions: facts.versions, fixed: [...facts.fixed, ...names.filter((id) => /^claude-/.test(id))], held,
            value: (name) => `${prefix}:${name}`, current: conn.current ? held : null });
          conn.sections = [{ title: "", rows: [first, ...rows.followed.map(dress)] }, ...(rows.fixed.length ? [{ title: "Fixed versions", rows: rows.fixed.map(dress) }] : [])];
        } else conn.sections = [{ title: "", rows: [first, ...plain(profile, names)] }];
        conn.loaded = !!listed;
        conn.footer = [typed];
        return conn;
      }
      const ids = [...new Set([...(listed || [profile.model || ""]), ...(conn.current ? [current.slice(`provider:${profile.id}:`.length)] : [])])];
      conn.sections = sections(conn, plain(profile, ids));
      // (Its own model is there at once; the rest once its host has listed them. One with no model of its own waits.)
      conn.loaded = !!listed || ids.some(Boolean);
      if (listed && state.providerErrors[profile.id] && !ids.some(Boolean)) conn.error = "Couldn’t list its models.";
      conn.footer = [typed];
      return profile.plan ? planConn(profile, conn) : conn;
    }) : [...modelPick.options].length ? [(() => {
      const host = state.host || { name: "Models", mark: "", badge: "" };
      const conn = { id: "host", name: MP.tipOf(host.name, ""), mark: host.mark, badge: host.badge, profile: null, loaded: true, current: true };
      return { ...conn, sections: sections(conn, plain(null, [...modelPick.options].map((option) => option.value))) };
    })()] : [];
    const level = levelOf(thinkingPick.value);
    return { title: "Model", trigger: pill, connections, selected: (connections.find((c) => c.current) || connections[0] || {}).id,
      empty: { title: "No models", text: "Its host listed none." },
      thinking: { levels: LEVELS.map(([value, label]) => ({ value, label })), value: LEVELS[level][0], note: `${LEVELS[level][1]}: ${LEVELS[level][2].toLowerCase()}.` },
      footer: [{ id: "settings", label: "Add provider in Settings…", icon: "add" }] };
  }
  function chooseModel(value) {
    if (![...modelPick.options].some((option) => option.value === value)) { const option = el("option", "", value); option.value = value; modelPick.append(option); }
    modelPick.value = value;
    modelPick.dispatchEvent(new Event("change"));
    updatePill();
  }
  const MODEL_NAME = /^[A-Za-z0-9_][A-Za-z0-9._:/@+\-]{0,199}$/;
  function openPicker() {
    pickerAsked.clear();
    picker = MP.open(document.body, pickerView(), {
      pick: (row) => { chooseModel(row.value); picker.close("picked"); },
      thinking: (value) => setThinking(LEVELS.findIndex(([v]) => v === value)),
      select: (conn) => askModels(conn.profile ? conn.profile.id : null),
      search: () => { for (const profile of state.modelProfiles) if (profile.id && !state.providerModels[profile.id]) askModels(profile.id); },
      action: (id, { connection, row, text }) => {
        if (id === "settings") { picker.close("silent"); vscode.postMessage({ type: "openModels" }); return; }
        if (id === "planConnect") { state.planWaiting = true; state.planError = ""; refreshPicker(); vscode.postMessage({ type: "connectPlan", id: connection?.profile?.id || "" }); return; }
        if (id === "planCancel") { vscode.postMessage({ type: "cancelPlanConnect" }); return; }
        if (id === "main" && row) { chooseModel(row.value); picker.close("picked"); return; }
        if (id === "fallback" && row) { setFallback(row.value === state.fallback ? "" : row.value); return; }
        if (id === "typed" && connection?.profile) {
          if (!MODEL_NAME.test(text) || text.includes("://")) { announce("Enter the model’s name or alias, such as opus."); return; }
          chooseModel(valueOf(connection.profile, text)); picker.close("picked");
        }
      },
      close: () => { picker = null; pill.setAttribute("aria-expanded", "false"); },
    });
    pill.setAttribute("aria-expanded", "true");
    // Its own connection's models as its host lists them now (a subscription's names, a provider's whole list).
    if (state.modelProfiles.length) askModels(providerOf(modelPick.value));
  }
  // D14: a chat's fallback model: any model it can run, Claude Code or Codex included (9 Nov). The host adds it to every
  // turn this chat sends; the chat keeps it with its next reply, and a new chat starts with the last one.
  const fallbackable = (value) => !!value;
  function setFallback(value) {
    state.fallback = value;
    if (!value) state.fallbackOn = null;
    vscode.postMessage({ type: "fallback", value });
    announce(value ? `${modelName(value)} answers when ${modelName(modelPick.value) || "its model"} doesn’t.` : "No fallback model for this chat.");
    updatePill(); refreshPicker();
  }
  function closeModelMenu(focusPill) { if (pickerOpen()) picker.close(focusPill ? "escape" : "silent"); }
  pill.addEventListener("click", () => {
    if (state.noProvider) { vscode.postMessage({ type: "openModels" }); return; }
    if (pickerOpen()) { closeModelMenu(false); return; }
    openPicker();
  });

  // ---- links and copy buttons inside rendered Markdown
  log.addEventListener("click", (e) => {
    const copy = e.target.closest?.(".copy[data-c]");
    if (copy) { vscode.postMessage({ type: "copy", text: decodeURIComponent(copy.dataset.c || "") }); return; }
    // "Preview: <title>" under a reply's HTML or SVG block: the page opens in a tab beside (src/codePreview.ts).
    const preview = e.target.closest?.('.md-link[data-link-kind="preview"]');
    if (preview) {
      e.preventDefault();
      const view = window.DgcMarkdown?.previewOf?.(preview);
      if (view) vscode.postMessage({ type: "codePreview", ...view });
      return;
    }
    const link = e.target.closest?.(".md-link[data-target]");
    if (link) {
      e.preventDefault();
      const target = window.DgcMarkdown?.linkOf?.(link.dataset);
      if (target?.kind === "file") vscode.postMessage({ type: "openLink", kind: "file", target: target.target, line: target.line, endLine: target.endLine });
      else vscode.postMessage({ type: "openLink", target: link.dataset.target || "" });
    }
  });

  // ---- notices
  function showNotice(text, kind = "error") {
    // A failed model request reads plainly, with what fixes it; the provider's own answer is one click away.
    const failure = kind === "error" ? window.DgcMarkdown?.modelFailure?.(text) : null;
    if (failure) { modelNotice(failure); return; }
    notice.textContent = text; notice.dataset.kind = kind; notice.hidden = false;
    delete notice.dataset.noProvider;
  }
  function modelNotice(words) {
    notice.replaceChildren(...modelWordsNodes(words));
    notice.dataset.kind = "error"; notice.hidden = false;
    delete notice.dataset.noProvider;
  }
  /** "The model x isn't available. Choose another one, or add a provider. Settings → Models · Details", as nodes. */
  function modelWordsNodes(words) {
    const nodes = [document.createTextNode(`${words.headline} ${words.next} `)];
    if (words.fix) {
      const fix = el("button", "cd-notice-link", "Settings → Models");
      fix.type = "button";
      fix.addEventListener("click", () => vscode.postMessage({ type: "openModels" }));
      nodes.push(fix);
    }
    if (words.usage) {
      // A plan's limit used up: Manage usage is the way out (its page, named by the host).
      const go = el("button", "cd-notice-link cd-notice-usage", "Manage usage");
      go.type = "button";
      go.addEventListener("click", () => vscode.postMessage({ type: "openUsagePage", source: words.usage, page: "usage" }));
      nodes.push(go);
    }
    if (words.detail) {
      const open = el("button", "cd-notice-link", "Details");
      open.type = "button"; open.setAttribute("aria-expanded", "false");
      const raw = el("span", "cd-notice-detail", words.detail);
      raw.hidden = true;
      open.addEventListener("click", () => { raw.hidden = !raw.hidden; open.setAttribute("aria-expanded", String(!raw.hidden)); });
      nodes.push(document.createTextNode(words.fix || words.usage ? " · " : " "), open, raw);
    }
    return nodes;
  }
  function hideNotice() { notice.hidden = true; notice.textContent = ""; delete notice.dataset.noProvider; }
  // The notice stays until something else is said: its × puts it away (media/shared/dismiss.js), and the next one shows.
  window.DgcDismiss?.watch({ root: notice.parentElement || document, lines: [{ sel: "#cd-notice", focus: () => $("cd-input"), onDismiss: hideNotice }] });
  const announce = (text) => { $("cd-announce").textContent = text; };

  // ---- what the host says
  window.DgcVideo?.host((message) => vscode.postMessage(message));
  // A reply's pictures fold away (media/pictureFold.js): a choice goes to the host, which keeps it.
  window.DgcPictureFold?.setDefault(document.body.dataset.picturesFolded === "1");
  window.DgcPictureFold?.host((message) => vscode.postMessage(message));
  // ---- this chat's mark (a Mote): its editor tab and the dock show it; its header does not (asked 12 Nov night: the
  // header is DGC's logo and the chat's name). Its colour is chosen from its "…" in the list and from the dock. ----
  // The host keeps the palette each chat's mark wears (src/dock.ts) and says every one in "dock". A project's page and
  // an Incognito chat (which is never listed) have none. A chat with no palette yet is given one here, and the host is
  // asked to keep it (media/shared/marks.js `keeper`; the host runs the same code), so its tab's icon and its row agree.
  function wearChat() {
    if (!window.DgcMarks || !chatMarks) return;
    const id = state.conversation?.id && !state.conversation.temporary && !(state.opened && !state.messages.length && !state.earlier && isProjectPage()) ? String(state.conversation.id) : "";
    // Alone in its tab, its neighbours are the chats given a palette most recently.
    if (id) chatMarks.wear("chat", [{ id, born: window.DgcMarks.born("", state.conversation?.created_at || state.conversation?.updated_at) }]);
  }
  window.addEventListener("message", (event) => {
    const msg = event.data || {};
    if (msg.type === "pipJobReply") {
      const asked = pipJobAsks.get(String(msg.id || "")); if (!asked) return;
      pipJobAsks.delete(String(msg.id)); clearTimeout(asked.timer);
      if (msg.ok) asked.resolve(msg.result); else asked.reject(new Error(String(msg.error || "DGC couldn't do that.").slice(0, 300)));
      return;
    }
    if (msg.type === "dock") {
      chatMarks?.said(msg);
      for (const holder of document.querySelectorAll("[data-folio]")) paintFolio(holder);      // each widget's Folio follows
      wearChat(); return;
    }
    if (window.DgcVideo?.message(msg)) return;           // a video card's bytes, state or Stop (src/videoHost.ts)
    if (window.DgcPictureFold?.message(msg)) return;     // which pictures stay folded, and the setting
    if (window.DgcMcpApps?.host(msg)) return;            // a card's link, download, address or message, answered
    if (msg.type === "event" && /^mcp_app_/.test(String(msg.event?.type || ""))) { window.DgcMcpApps?.event(msg.event); return; }
    switch (msg.type) {
      case "mcpAppCard":
        if (msg.card && typeof msg.card === "object") cardShown(msg.card);
        break;
      case "modsReady":
        mods?.ready(msg.capabilities || {});
        break;
      case "modsEvent":
        mods?.event(msg.event);
        break;
      case "voiceReady":
        voiceMode?.receive(msg);
        break;
      case "mic": {
        if (voiceMode?.receive(msg)) break;
        micShow(msg.state, msg.mode === "send" ? "send" : "stop");
        if (msg.error) showNotice(String(msg.error), msg.kind === "info" ? "info" : "error");
        if (typeof msg.text === "string") {
          if (msg.text) {
            dictated(msg.text);
            if (msg.mode === "send") submit();
          } else showNotice("Nothing was heard. Try again, a little closer to the microphone.", "info");
        }
        break;
      }
      case "micLevels":
        if (voiceMode?.receive(msg)) break;
        voice?.push(msg.levels);
        break;
      case "speak":
      case "speakAudio":
        reader?.receive(msg);
        break;
      case "elsewhere": {
        // Another window's DGC writes to this chat now, or this window does again ("none").
        const kind = String(msg.state || "none");
        if (kind !== "elsewhere" && kind !== "moved") state.elsewhere = null;
        else {
          const was = state.elsewhere;
          state.elsewhere = { state: kind, conversation: String(msg.conversation || state.conversation?.id || ""),
                              note: msg.note && typeof msg.note === "object" ? msg.note : null };
          if (was && was.state === kind && was.conversation === state.elsewhere.conversation) {
            elsewhereBar();                          // only the words changed (where it is open, what runs there)
            return;
          }
          if (state.busy) {
            // Taken mid-reply: the reply goes on in the other window, so here it is no longer answering. What was
            // queued behind it comes back to the box, as after Stop, for you to send once you carry on here.
            state.busy = false; state.replyId = ""; state.searching = {}; state.stopping = false; state.failed = false;
            restoreQueue();
          }
          if (voiceMode?.active) voiceMode.end();
          state.countdowns = {};                     // a new research plan never starts by itself from here
          widgetConfirm = "";
        }
        elsewhereBar(); render(); controls();
        return;
      }
      case "artifacts":
        outputOffered(msg.offered);
        return;
      case "folderOffered":
        folderOffered(msg.on === true);
        return;
      case "libraryOffered":
        // Save to Library on a picture (capabilities.chatdgc.library_picture): an older DGC shows none.
        if (state.libraryOffered !== (msg.on === true)) { state.libraryOffered = msg.on === true; render(); }
        return;
      case "libraryPicture": libraryAnswer(msg); return;
      case "fallbackOffered":
        state.fallbackOffered = msg.on === true; updatePill();
        return;
      case "folder": {
        // The folder this chat reads, asked as it opened or changed in any tab on it ("" for none).
        if (!state.conversation || msg.conversation !== state.conversation.id) return;
        const now = typeof msg.folder === "string" ? msg.folder : "";
        state.folderBusy = false;
        if (now !== state.folder) {
          state.folder = now;
          if (!now) closeFolderMenu(false);
          if (state.compacting && state.briefing) render();
        }
        if (msg.mine) announce(now ? `This chat reads ${folderName(now)} now. It never changes it.` : "This chat reads no folder now.");
        controls();
        return;
      }
      case "folderPicked":                              // the picker closed with nothing chosen
        state.folderBusy = false;
        folderChrome();
        return;
      case "folderError":
        state.folderBusy = false;
        folderChrome();
        showNotice(msg.message || "That folder can't be used. Choose another.");
        return;
      case "briefing": {
        // Continue in Work's brief: being written (in any tab on this chat), or done with, or refused.
        if (msg.on === true) {
          if (!state.briefing) { state.briefing = true; state.compacting = true; render(); controls(); }
          return;
        }
        const stopped = state.stopping;
        if (state.briefing) { state.briefing = false; state.compacting = false; state.stopping = false; render(); controls(); }
        if (msg.error) {
          showNotice(stopped ? "Stopped. Nothing went to Work." : msg.error);
          restoreQueue();                               // what you queued meanwhile comes back to the box
        } else sendNext();                              // what you queued meanwhile goes now
        return;
      }
      case "workOpened": {
        const where = folderName(msg.folder) || "its folder";
        if (msg.opened) {
          showNotice(`A Work session in ${where} has the brief in its prompt box. Change it if you like, then send it.`, "info");
          announce(`Opened Work in ${where}, with the brief in its prompt box.`);
        } else showNotice(msg.message ? `Work didn't open: ${msg.message}` : "Work didn't open. Continue in Work again when you're ready.", "info");
        return;
      }
      case "artifactChanged":
        if (msg.artifact?.id) artifactHeard(msg.artifact.id, msg.op === "removed" ? null : msg.artifact);
        return;
      case "artifactViews": {
        // After a reload: what every card's artifact is now. One that isn't listed was removed.
        const items = new Map((Array.isArray(msg.items) ? msg.items : []).filter((a) => a?.id).map((a) => [a.id, a]));
        const ids = new Set([...document.querySelectorAll(".cd-artifact")].map((box) => box.dataset.artifact));
        for (const id of ids) artifactHeard(id, items.get(id) ?? null);
        return;
      }
      case "opened": {
        // keep: the same chat shown again (a new version, or another one chosen): what you're typing and the
        // model and thinking you picked stay, and so does where you were reading.
        const keep = msg.keep === true && state.conversation?.id === msg.conversation?.id;
        if (state.elsewhere && state.elsewhere.conversation !== msg.conversation?.id) { state.elsewhere = null; elsewhereBar(); }
        // D14: the chat's own fallback, and whether its fallback is answering now.
        if (!keep) state.fallback = typeof msg.conversation?.fallback === "string" ? msg.conversation.fallback.slice(0, 200) : "";
        state.fallbackOn = msg.conversation?.fallback_on && typeof msg.conversation.fallback_on.model === "string" ? { model: msg.conversation.fallback_on.model } : null;
        if (state.conversation?.id !== msg.conversation?.id) {
          state.picks = {}; removedWidgets.clear(); closeWidgets(false);
          // Another chat: its own folder is asked for as it opens (the host does), and nothing of this one's carries.
          state.folder = ""; state.folderBusy = false; state.briefing = false; closeFolderMenu(false);
        }
        // A long chat opens on its latest pages: the rest of its prompts and widgets come as its outline.
        state.outline = null; seeking = null;
        if (Number(msg.earlier) > 0 && msg.conversation?.id) vscode.postMessage({ type: "outline" });
        state.conversation = msg.conversation || null;
        state.messages = Array.isArray(msg.messages) ? msg.messages : [];
        state.earlier = Number(msg.earlier) || 0;
        state.busy = msg.busy === true;
        state.replyId = msg.replyId || "";
        if (state.busy && state.replyId && !state.messages.some((m) => m.id === state.replyId)) {
          // A reply still waiting for the model (a DGC that sends nothing of it yet): shown waiting, never as nothing.
          state.messages.push({ id: state.replyId, role: "assistant", text: "", thinking: "",
                                waiting: { model: state.conversation?.model || state.defaultModel || "", elapsed_s: 0, usual_s: 0 } });
        }
        state.opened = true;
        state.editing = "";
        state.editingSummary = false;
        if (!keep) { state.compacting = false; state.context = null; meter(); }
        if (!keep) { state.model = ""; state.thinking = ""; studyMode(state.conversation?.study === true); }
        state.unavailable = "";
        if (msg.project && typeof msg.project === "object") upsertProject(msg.project);
        $("cd-title").textContent = state.conversation?.title || "New chat";
        vscode.setState({ ...(vscode.getState() || {}), conversation: state.conversation?.id || "",
                          temporary: !!state.conversation?.temporary });
        hideNotice();
        if (!keep) {
          restoreDraft();
          // This chat's queue: shown while it answers (it drains when the reply ends); found after a reload with
          // nothing running, it's back in the box rather than sent on its own.
          queueView();
          if (queued().some((item) => item.lostAttachments > 0) || (!state.busy && queued().length)) restoreQueue();
        }
        fillModels();
        if (!keep) pinned = true;
        render();
        if (!keep) input.focus();
        // Its replies' artifact cards say what each artifact is now (changed since, or removed).
        if (artifactsOffer && state.messages.some((m) => Array.isArray(m.artifacts) && m.artifacts.length)) vscode.postMessage({ type: "artifactViews" });
        return;
      }
      case "showMessage": {
        // Opened from the Library or Home at one reply (and one of its charts): there, a little above the middle, and
        // marked for a moment. Earlier than what is loaded, the pages before it are read first.
        const id = typeof msg.id === "string" ? msg.id : "";
        if (!/^msg_[a-f0-9]{32}$/.test(id)) return;
        reach(id, () => {
          const reply = log.querySelector(`.cd-msg[data-id="${CSS.escape(id)}"]`);
          if (!reply) { showNotice("That reply isn't in this version of the chat.", "info"); return; }
          const charts = reply.querySelectorAll(".cd-chart, figure.chart, .dgc-chart"), chart = Number.isInteger(msg.chart) ? charts[msg.chart] : null;
          glide(chart || reply); flash(chart || reply);
        });
        return;
      }
      case "earlier": {
        const older = Array.isArray(msg.messages) ? msg.messages : [];
        const height = scroller.scrollHeight, top = scroller.scrollTop;
        state.messages = [...older, ...state.messages];
        state.earlier = Number(msg.earlier) || 0;
        $("cd-earlier").disabled = false;
        const keep = pinned; pinned = false;
        render();
        scroller.scrollTop = top + (scroller.scrollHeight - height);   // stay on what you were reading
        pinned = keep;
        sought();                                     // a jump to something earlier: there yet, or the next page
        return;
      }
      case "turn":
        if (msg.state === "started") {
          const stopNow = state.stopping && !state.replyId;   // Stop pressed before the backend had started it
          state.busy = true; state.replyId = msg.replyId || ""; state.lastSent = null;
          state.stopping = false; state.failed = false;
          const waiting = localReply();
          if (waiting && state.replyId && !state.messages.some((m) => m.id === state.replyId)) {
            // The reply drawn when you pressed Enter is this one: it keeps its clock and fills in.
            waiting.id = state.replyId; delete waiting.local; delete waiting.item;
            render();
          } else if (waiting) {
            // A continued reply already exists; it fills in where it is.
            state.messages = state.messages.filter((m) => m !== waiting);
            render();
          }
          if (stopNow) stopReply();
        } else {
          state.busy = false; state.replyId = "";      // a later send refused before it starts isn't this turn
          state.searching = {};
          dropLocal();
          for (const m of state.messages) delete m.waiting;
          announce("Reply finished.");
          render();
          askUsage(true);                       // what the reply used of the plan's limits, if it reports them
        }
        controls();
        voiceMode?.check(state.busy);
        if (msg.state !== "started") {
          // What waited goes now -- unless you stopped it or it failed: then it's back in the box for you.
          const held = state.stopping || state.failed;
          state.stopping = false; state.failed = false;
          if (held) restoreQueue(); else sendNext();
        }
        return;
      case "waiting": {
        // The backend asked the model (chatdgc_waiting): which model, and how long it usually takes to start.
        if (typeof msg.messageId !== "string" || !msg.messageId) return;
        let message = state.messages.find((m) => m.id === msg.messageId);
        if (!message && msg.messageId === state.replyId) {
          message = { id: msg.messageId, role: "assistant", text: "", thinking: "" };
          state.messages.push(message);
        }
        // D14: the waiting line names its fallback: its model didn't answer, and the fallback writes this reply.
        if (msg.model && state.fallback && String(msg.model) === state.fallback && msg.model !== modelPick.value) { state.fallbackOn = { model: String(msg.model) }; updatePill(); }
        if (!message || message.text || message.thinking) return;
        const since = message.waiting?.since;
        message.waiting = { model: String(msg.model || message.waiting?.model || "").slice(0, 200),
                            usual_s: Math.max(0, Number(msg.usual_s) || 0), ...(Number.isFinite(since) ? { since } : { elapsed_s: 0 }) };
        update(message.id);
        return;
      }
      case "activity":
        if (msg.kind === "compacting" && msg.messageId !== state.replyId) {
          // Compact now, a summary for a new chat, or (text "brief") Continue in Work asked for in another window.
          state.compacting = true; state.compactingBrief = msg.text === "brief"; render(); controls();
          return;
        }
        if (["searching", "looking", "compacting", "plugin", "making", "canvas", "analyzing"].includes(msg.kind) && msg.messageId) {
          state.searching[msg.messageId] = { kind: msg.kind, text: String(msg.text || "") };
          if (!state.messages.some((m) => m.id === msg.messageId)) state.messages.push({ id: msg.messageId, role: "assistant", text: "", thinking: "" });
          delete state.messages.find((m) => m.id === msg.messageId).waiting;     // it has started: the line says what it does
          update(msg.messageId);
        }
        return;
      case "message": {
        const message = msg.message;
        if (!message?.id) return;
        delete state.searching[message.id];
        // A picture that couldn't be had while the reply was written is asked for once more now it's kept.
        for (const item of Array.isArray(message.images?.items) ? message.images.items : []) {
          if (images.get(item?.id)?.error) images.delete(item.id);
        }
        // D14: a reply its fallback wrote keeps the pill red; one its own model wrote ends the outage.
        if (message.role === "assistant" && ["stop", "length"].includes(message.finish) && !earlierThanShown(message)) {
          state.fallbackOn = message.fallback ? { model: String(message.model || state.fallback) } : null; updatePill();
        }
        const at = state.messages.findIndex((m) => m.id === message.id);
        if (at < 0 && state.earlier > 0 && message.role === "assistant" && earlierThanShown(message)) {
          // A reply on a page not on screen, sent again (a widget of it deleted): not the newest message.
          for (const w of storedWidgets(message)) if (w.removed) removedWidgets.add(w.id);
          widgetsChrome();
          return;
        }
        const mine = message.role === "user" && at < 0 ? state.messages.findIndex((m) => m.local === true && m.role === "user") : -1;
        if (at >= 0) state.messages[at] = message;
        else if (mine >= 0) state.messages[mine] = message;              // what you sent, as the backend kept it
        else state.messages.push(message);
        // A draft edit is saved once the reply comes back with it.
        const saved = Object.keys(state.draftEdit).filter((k) => k.startsWith(`${message.id}\u0000`) && state.draftEdit[k].saving);
        for (const k of saved) delete state.draftEdit[k];
        if (saved.length) announce("Draft saved.");
        // A message of yours new on screen (what you sent, as the backend kept it, or one sent from another window)
        // takes the chat to the end. One already shown, sent again as it ended up when its reply ends, doesn't: every
        // finished reply took the reader to the end of it, a deep research report too (0.52.5, seen live).
        if (message.role === "user") { if (at < 0) pinned = true; render(); } else { if (at < 0) noteNew(); update(message.id); }
        voiceMode?.check(state.busy);
        return;
      }
      case "research": {
        // Progress names notes (their words come with the finished reply); a run that starts clears the plan's words.
        const r = msg.research && typeof msg.research === "object" ? msg.research : null;
        if (!r || typeof msg.messageId !== "string") return;
        let message = state.messages.find((m) => m.id === msg.messageId);
        if (!message) {
          message = { id: msg.messageId, role: "assistant", text: "", thinking: "" };
          state.messages.push(message);
        }
        const before = message.research?.status;
        if (r.status === "running" && !["running", "writing", "checking"].includes(before)) {
          message.text = ""; delete message.sources; delete message.error; message.finish = undefined;
        }
        message.research = { ...(message.research || {}), ...r };
        if (r.status === "planned" && state.planAsked) {
          state.planAsked = false;                 // the tab that asked counts down; another showing it doesn't
          state.countdowns[message.id] = Date.now() + COUNTDOWN * 1000;
          tick();
        }
        update(message.id);
        return;
      }
      case "question": {
        // Asked mid-reply: the card appears where the reply is now, and the reply goes on below it.
        if (!msg.question || typeof msg.question !== "object") return;
        let message = state.messages.find((m) => m.id === msg.messageId);
        if (!message) {
          message = { id: msg.messageId, role: "assistant", text: "", thinking: "" };
          state.messages.push(message);
        }
        message.questions = [...(Array.isArray(message.questions) ? message.questions : []), msg.question];
        update(message.id);
        return;
      }
      case "outline":
        // Every prompt of the chat on screen, and the widgets its replies made (an older one's is dropped).
        if (msg.conversation && msg.conversation === state.conversation?.id && Array.isArray(msg.prompts)) {
          state.outline = { conversation: msg.conversation, prompts: msg.prompts.slice(0, 5000) };
          widgetsChrome(); railChrome();
        }
        return;
      case "widgetRemoved":
        if (WIDGET_ID.test(String(msg.id || ""))) {
          removedWidgets.add(msg.id); widgetDeleting.delete(msg.id);
          widgetsChrome();
          announce("Widget deleted.");
        }
        return;
      case "widgetShown": {
        const w = msg.widget;
        if (!w || typeof w.html !== "string" || !/^wg_[a-f0-9]{16}$/.test(String(w.id || ""))) return;
        let message = state.messages.find((m) => m.id === msg.messageId);
        if (!message) { message = { id: msg.messageId, role: "assistant", text: "", thinking: "" }; state.messages.push(message); }
        const list = Array.isArray(message.widgets) ? message.widgets.filter((x) => x.id !== w.id) : [];
        message.widgets = [...list, w];
        update(message.id);
        return;
      }
      case "canvas": {
        const card = msg.canvas;
        if (!card || typeof card !== "object" || !/^cv_[a-f0-9]{16}$/.test(String(card.id || ""))) return;
        let message = state.messages.find((m) => m.id === msg.messageId);
        if (!message) {
          message = { id: msg.messageId, role: "assistant", text: "", thinking: "" };
          state.messages.push(message);
        }
        const cards = Array.isArray(message.canvases) ? [...message.canvases] : [];
        const at = cards.findIndex((c) => c.id === card.id);
        if (at >= 0) cards[at] = { ...card, op: cards[at].op === "created" ? "created" : card.op }; else cards.push(card);
        message.canvases = cards;
        if (state.searching[message.id]?.kind === "canvas") delete state.searching[message.id];
        update(message.id);
        return;
      }
      case "composeRef": {
        // Ask in chat, from a design's canvas: a reference to an artboard added to what is in the box, unsent.
        if (typeof msg.text !== "string" || !msg.text.trim() || readOnly()) return;
        edit(() => { const now = input.value; input.value = (now && !/\s$/.test(now) ? `${now} ` : now) + msg.text.slice(0, 700); });
        grow(); saveDraft(); input.focus();
        try { input.setSelectionRange(input.value.length, input.value.length); } catch { /* a box without a caret yet */ }
        return;
      }
      case "sendFromEditor": {
        // Asked from a canvas (Ask ChatDGC, a shortcut): sent as if typed here, with this tab's model and thinking.
        if (typeof msg.text !== "string" || !msg.text.trim()) return;
        if (readOnly()) { showNotice("This chat is open in another window. Use Open here to carry on with it in this window.", "info"); return; }
        if (state.busy || !state.conversation || state.unavailable) { showNotice("Let the reply finish first, then ask again.", "info"); return; }
        const picked = msg.canvasSelection && typeof msg.canvasSelection === "object" ? msg.canvasSelection : null;
        vscode.postMessage({ type: "send", text: msg.text, model: modelPick.value || "", thinking: thinkingPick.value || "", search: searchMode(),
                             study: !!state.study, ...(picked ? { canvas_selection: picked } : {}) });
        state.lastSent = { text: msg.text, research: false, pending: [] };
        state.busy = true;
        hideNotice();
        controls();
        return;
      }
      case "made": {
        const file = msg.file;
        if (!file || typeof file !== "object" || !/^att_[a-f0-9]{32}$/.test(String(file.id || ""))) return;
        let message = state.messages.find((m) => m.id === msg.messageId);
        if (!message) {
          message = { id: msg.messageId, role: "assistant", text: "", thinking: "" };
          state.messages.push(message);
        }
        const files = Array.isArray(message.files) ? [...message.files] : [];
        const at = files.findIndex((f) => f.id === file.id);
        if (at >= 0) files[at] = file; else files.push(file);
        message.files = files;
        if (state.searching[message.id]?.kind === "making") delete state.searching[message.id];
        update(message.id);
        announce(`Made ${file.name || "a file"}.`);
        return;
      }
      case "action": {
        const card = msg.action;
        if (!card || typeof card !== "object" || !/^act_[a-f0-9]{32}$/.test(String(card.id || ""))) return;
        let message = state.messages.find((m) => m.id === msg.messageId);
        if (!message) {
          message = { id: msg.messageId, role: "assistant", text: "", thinking: "" };
          state.messages.push(message);
        }
        const cards = Array.isArray(message.actions) ? [...message.actions] : [];
        const at = cards.findIndex((c) => c.id === card.id);
        if (at >= 0) cards[at] = card; else cards.push(card);
        message.actions = cards;
        delete state.cardBusy[card.id];
        if (card.status !== "waiting") delete state.cardEdit[card.id];
        update(message.id);
        if (card.status === "done") announce(`Sent: ${card.tool} in ${card.plugin_name}.`);
        return;
      }
      case "followups": {
        const message = state.messages.find((m) => m.id === msg.messageId);
        if (!message || !Array.isArray(msg.followups)) return;
        message.followups = msg.followups.filter((f) => typeof f === "string").slice(0, 3);
        update(message.id);
        return;
      }
      case "actionIdle":
        delete state.cardBusy[String(msg.actionId || "")];
        for (const m of state.messages) if ((m.actions || []).some((c) => c.id === msg.actionId)) update(m.id);
        return;
      case "images": {
        // Pictures for the reply, kept while it streams: they show above it.
        if (!msg.images || typeof msg.images !== "object" || !Array.isArray(msg.images.items)) return;
        let message = state.messages.find((m) => m.id === msg.messageId);
        if (!message) {
          message = { id: msg.messageId, role: "assistant", text: "", thinking: "" };
          state.messages.push(message);
        }
        message.images = msg.images;
        update(message.id);
        return;
      }
      case "delta": {
        let message = state.messages.find((m) => m.id === msg.messageId);
        if (!message) {
          message = { id: msg.messageId, role: "assistant", text: "", thinking: "" };
          state.messages.push(message);
        }
        if (message.finish && message.finish !== "stop") message.finish = undefined;   // continuing it
        if (msg.text) delete state.searching[message.id];           // it is writing again
        if (msg.text || msg.thinking) delete message.waiting;      // the model has started
        message.text = (message.text || "") + (msg.text || "");
        message.thinking = (message.thinking || "") + (msg.thinking || "");
        if (msg.text || msg.thinking) noteNew();
        update(message.id);
        return;
      }
      case "changed":
        if (msg.summary && state.conversation) {
          state.conversation = { ...state.conversation, ...msg.summary };
          $("cd-title").textContent = state.conversation.title || "New chat";
          if (state.messages.length) crumb(); else render();      // moved: its page, or no longer one
          controls();
        }
        return;
      case "projects":
        // Every change to any project (and how many chats each holds): the header, the page and its list follow.
        state.projects = Array.isArray(msg.projects) ? msg.projects : [];
        state.projectChats = null; state.projectChatsAsked = "";
        if ($("cd-project-panel") && !projectOf(state.conversation)) $("cd-project-panel").remove();
        if (isProjectPage() || (!state.messages.length && state.conversation?.project)) render(); else crumb();
        return;
      case "projectChats":
        state.projectChats = { project: String(msg.project || ""), items: Array.isArray(msg.items) ? msg.items : [] };
        if (isProjectPage()) render();
        return;
      case "projectSaved": {
        const panel = $("cd-project-panel");
        if (panel?.dataset.saving) panel.remove();
        if (msg.project && typeof msg.project === "object") { upsertProject(msg.project); if (isProjectPage()) render(); else crumb(); }
        return;
      }
      case "error": {
        if (widgetDeleting.size) { widgetDeleting.clear(); widgetsChrome(); }     // a delete refused: its row comes back
        if (seeking) { seeking = null; $("cd-earlier").disabled = false; }
        const summarizing = state.compacting;      // Compact now failed: what you queued meanwhile comes back
        if (state.compacting) { state.compacting = false; render(); }
        if (Object.keys(state.cardBusy).length) {        // a card's choice that was refused: its buttons come back
          const busy = Object.keys(state.cardBusy); state.cardBusy = Object.create(null);
          for (const m of state.messages) if ((m.actions || []).some((c) => busy.includes(c.id))) update(m.id);
        }
        for (const [k, edit] of Object.entries(state.draftEdit)) {      // a draft's save refused: back to editing it
          if (edit.saving) { edit.saving = false; update(k.split("\u0000")[0]); }
        }
        { const panel = $("cd-project-panel");       // a save that was refused: the panel stays, to fix and save again
          if (panel?.dataset.saving) { delete panel.dataset.saving; const save = panel.querySelector('button[type="submit"]'); if (save) save.disabled = false; } }
        if (msg.opening && /doesn't exist/i.test(msg.message || "")) {
          vscode.postMessage({ type: "reopenNew" });             // gone (a temporary chat after a restart)
          return;
        }
        // A send refused before it started (no model, a window too small for research): not running, and what
        // was typed comes back to the box rather than being lost.
        if (state.busy && !state.replyId && state.lastSent && !input.value.trim()) {
          const sent = state.lastSent;
          edit(() => { if (sent.item?.parts) field.writeParts(sent.item.parts); else input.value = sent.text; state.pending = sent.pending; });
          grow(); saveDraft(); chips();
          researchMode(state.lastSent.research);
        }
        if (state.busy && !state.replyId) state.planAsked = false;
        if (state.busy && state.replyId) state.failed = true;  // its turn ends next: what's queued waits for you
        const refused = state.busy && !state.replyId;
        { const waiting = refused ? localReply() : null;
          if (waiting) {
            // The reply drawn at Enter: a short error with Retry. Your text is back in the box (above); your bubble goes.
            state.messages = state.messages.filter((m) => !(m.local === true && m.role === "user"));
            waiting.failedSend = { reason: String(msg.message || "").slice(0, 2200), item: waiting.item };
            delete waiting.waiting;
            render();
          } }
        state.lastSent = null;
        state.busy = state.busy && !!state.replyId;           // a send that never started isn't running
        showNotice(msg.message || "ChatDGC hit an error.");
        controls();
        if (refused || summarizing) restoreQueue();           // a queued send refused: the rest come back too
        return;
      }
      case "lost":
        { const waiting = !state.replyId ? localReply() : null;
          if (waiting) {
            state.messages = state.messages.filter((m) => !(m.local === true && m.role === "user"));
            waiting.failedSend = { reason: String(msg.message || "The reply stopped."), item: waiting.item };
            delete waiting.waiting;
          } }
        for (const m of state.messages) delete m.waiting;
        if (state.busy) { state.busy = false; showNotice(msg.message || "The reply stopped."); render(); }
        state.stopping = false; state.failed = false;
        restoreQueue();
        controls();
        return;
      case "unavailable":
        state.unavailable = msg.message || "ChatDGC isn't available.";
        showNotice(state.unavailable, "info");
        controls();
        return;
      case "wakeups":
        setWakeups(msg.items);
        return;
      case "usageMeter":
        onUsageMeter(msg);
        return;
      case "planConnecting":
        state.planWaiting = msg.waiting === true;
        state.planError = typeof msg.error === "string" ? msg.error.slice(0, 300) : "";
        refreshPicker();
        return;
      case "modelCaps":
        if (typeof msg.id === "string" && msg.caps && typeof msg.caps === "object" && !Array.isArray(msg.caps)) { state.modelCaps.set(msg.id, msg.caps); refreshPicker(); }
        return;
      case "models":
        state.models = Array.isArray(msg.ids) ? msg.ids.filter((id) => typeof id === "string").slice(0, 500) : [];
        state.defaultModel = typeof msg.current === "string" ? msg.current : "";
        state.noProvider = msg.noProvider === true;
        if (!state.noProvider && notice.dataset.noProvider) hideNotice();
        meter();
        if (Array.isArray(msg.profiles)) state.modelProfiles = msg.profiles.filter((row) => row && typeof row.id === "string" && typeof row.name === "string").slice(0, 12);
        if (typeof msg.providerId === "string" && msg.providerId) { state.providerModels[msg.providerId] = state.models; state.providerErrors[msg.providerId] = msg.listError === true; }
        else state.hostModels = state.models;
        // The picker's Claude Code rows (the version each nickname last ran as, the versions to pin), and its host's mark.
        if (typeof msg.providerId === "string" && msg.providerId && msg.cli && typeof msg.cli === "object") state.cliFacts[msg.providerId] = { versions: msg.cli.versions && typeof msg.cli.versions === "object" ? msg.cli.versions : {},
          fixed: Array.isArray(msg.cli.fixed) ? msg.cli.fixed.filter((id) => typeof id === "string").slice(0, 64) : [] };
        if (msg.host && typeof msg.host === "object") state.host = { name: String(msg.host.name || "").slice(0, 80), mark: String(msg.host.mark || ""), badge: String(msg.host.badge || "") };
        fillModels();
        return;
      case "breakdown":
        // What fills the window, for the chat on screen (one asked for before a switch is dropped).
        if (msg.conversation && msg.conversation === state.conversation?.id && msg.breakdown && typeof msg.breakdown === "object") {
          state.breakdown = { conversation: msg.conversation, of: msg.breakdown };
          if (!$("cd-context-pop").hidden) popover();
        }
        return;
      case "attachmentLimit":
        // How many things one message may carry, as its backend says (10 from one that doesn't).
        state.maxAttachments = Number.isSafeInteger(msg.count) && msg.count >= 1 && msg.count <= 500 ? msg.count : 10;
        return;
      case "windows":
        // The window sizes its backend takes (none from an older one: the details then point to Settings).
        state.windows = Array.isArray(msg.presets) ? msg.presets.filter((p) => typeof p === "string") : [];
        if (!$("cd-context-pop").hidden) popover();
        return;
      case "mentionSources":
        mentionData.offered = msg.offered === true; mentionData.loading = false;
        mentionData.plugins = (Array.isArray(msg.plugins) ? msg.plugins : []).filter((row) => row && PLUGIN_ID.test(String(row.id || "")) && typeof row.name === "string");
        mentionData.pips = (Array.isArray(msg.pips) ? msg.pips : []).filter((p) => p && /^pip_[a-f0-9]{32}$/.test(String(p.id || "")) && typeof p.name === "string");
        mentionData.error = typeof msg.error === "string" ? msg.error : "";
        mentionPicker.refresh();
        return;
      case "files":
        mentionData.files = (Array.isArray(msg.files) ? msg.files : []).filter((f) => f && typeof f.label === "string" && typeof f.path === "string").slice(0, 600);
        mentionPicker.refresh();
        return;
      case "pluginLogos":
        for (const [id, src] of Object.entries(msg.logos && typeof msg.logos === "object" ? msg.logos : {})) {
          if (!PLUGIN_ID.test(id) || typeof src !== "string" || (src && !/^data:image\/(?:png|svg\+xml|x-icon);base64,[A-Za-z0-9+/=]+$/.test(src))) continue;
          pluginLogos.set(id, src);
          if (src) for (const mark of document.querySelectorAll(`.cd-plugin-mark[data-plugin-mark="${id}"], .composer-plugin-mark[data-plugin-mark="${id}"], .pi-plugin-mark[data-plugin-mark="${id}"]`)) mark.replaceChildren(logoImage(src));
          // A card's mark: the logo in place of the letter (none: the letter stays).
          if (src) for (const mark of document.querySelectorAll(`.cd-card-mark[data-plugin-mark="${id}"]`)) {
            const img = logoImage(src);
            mark.classList.add("has-logo"); mark.replaceChildren(img); globalThis.DgcPluginCalls?.backdrop(img, mark);
          }
        }
        return;
      case "favicons":
        favicons = msg.on === true;
        window.DgcMarkdown?.setFavicons?.(favicons);
        render();
        return;
      case "copied":
        announce("Copied.");
        return;
      case "context":
        state.context = { window: Number(msg.window) || 0, limit: Number(msg.limit) || 0, used: Number(msg.used) || 0,
                          preset: String(msg.preset || ""), source: msg.source === "reported" ? "reported" : "estimated",
                          parts: msg.parts && typeof msg.parts === "object" ? msg.parts : {}, compactable: msg.compactable === true };
        meter();
        return;
      case "compacted":
        state.compacting = false;
        if (state.conversation) state.conversation = { ...state.conversation, summary: msg.summary || null };
        { const keep = pinned; pinned = false; render(); pinned = keep; }
        controls();
        announce("Earlier messages summarized.");
        sendNext();                                   // what you sent while it summarized goes now
        return;
      case "fileCopy":
        // Copy on a picture: the host read it and hands it over; the clipboard is the page's to write.
        window.DgcFileMenu?.copyPicture(document, String(msg.data || "")).then((ok) => window.DgcFileMenu.said(fileActFrom, ok ? "Image copied" : "Couldn't copy here"));
        return;
      case "fileSaid": window.DgcFileMenu?.said(fileActFrom, String(msg.words || "").slice(0, 60)); return;
      case "image": {
        if (!/^att_[a-f0-9]{32}$/.test(String(msg.id || ""))) return;
        const ok = typeof msg.data === "string" && IMAGE_DATA.test(msg.data);
        images.set(msg.id, ok ? { data: msg.data } : { error: String(msg.error || "") });
        // (A picture open in the pop-up before its bytes came shows now.)
        const pop = window.DgcPicturePop?.current();
        if (ok && pop?.el.dataset.chatPictures) (pop.pictures || []).forEach((p, i) => { if (p.id === msg.id) pop.set(i, { src: msg.data }); });
        for (const picture of document.querySelectorAll(`img[data-att="${CSS.escape(msg.id)}"]`)) {
          if (ok && IMAGE_DATA.test(msg.data)) picture.src = msg.data;
          else if (picture.closest(".cd-picture-item")) {
            // Gone from the strip, and the strip says so: the next redraw keeps it rather than drawing it again.
            const strip = picture.closest(".cd-pictures");
            picture.closest(".cd-picture-item").remove();
            const left = [...strip.querySelectorAll("img[data-att]")].map((i) => i.dataset.att);
            strip.dataset.key = left.join(","); strip.dataset.count = String(left.length);
            // Its fold says so too: the same block, one picture fewer (media/pictureFold.js).
            const fold = strip.closest(".pic-fold[data-sig]");
            if (fold) {
              fold.dataset.sig = strip.dataset.key;
              const title = fold.querySelector(".pic-fold-title");
              if (title && window.DgcPictureFold) title.textContent = window.DgcPictureFold.summary({ pictures: left.length,
                label: state.messages.find((m) => m.id === fold.closest(".cd-msg")?.dataset.id)?.images?.query || "" });
            }
            if (!left.length) (fold || strip).remove();
          }
          else if (picture.closest(".cd-lightbox-frame")) picture.replaceWith(el("p", "cd-thumb-missing", "This picture is no longer there."));
          else picture.closest(".cd-thumb")?.replaceChildren(el("span", "cd-thumb-missing", picture.alt || "Image"));
        }
        while (images.size > 200) images.delete(images.keys().next().value);
        return;
      }
      case "attached":
        for (const item of Array.isArray(msg.items) ? msg.items : []) {
          if (state.pending.length >= state.maxAttachments) { showNotice(`Attach up to ${state.maxAttachments} things to one message.`, "info"); break; }
          const same = (p) => (p.path && p.path === item.path) || (item.kind === "library" && p.attachment_id === item.attachment_id);
          if (!state.pending.some(same)) state.pending.push(item);
        }
        chips(); controls(); input.focus();
        return;
    }
  });

  // ---- a draft survives a reload, per chat
  function draftKey() { return `draft:${state.conversation?.id || "new"}`; }
  function saveDraft() {
    try { vscode.setState({ ...(vscode.getState() || {}), [draftKey()]: input.value.slice(0, 100000), [`${draftKey()}:marks`]: field.parts() || undefined }); } catch {}
  }
  // Another chat's draft starts another history: Cmd+Z in it must not bring back the chat that was left.
  function restoreDraft() {
    const kept = vscode.getState() || {}, saved = typeof kept[draftKey()] === "string" ? kept[draftKey()] : "";
    const parts = savedMarks(kept[`${draftKey()}:marks`], saved);
    state.pending = state.pending.filter((item) => !item.fromPill);
    if (parts) {
      for (const part of parts) if (part.kind === "file" && part.identity) fileMarkPending(part.identity, part.label);
      field.writeParts(parts);
    } else field.writeParts(saved ? [saved] : []);
    chips(); history?.reset(); grow();
  }
  /** A draft's marks as they were saved, if they still spell its words. Anything else: the plain words. */
  function savedMarks(parts, text) {
    if (!Array.isArray(parts) || parts.length > 256) return null;
    const fine = parts.every((part) => typeof part === "string" || (part && typeof part === "object" && ["plugin", "artifact", "pip", "file"].includes(part.kind)
      && typeof part.label === "string" && part.label.length <= 8192 && typeof part.wire === "string" && part.wire.length <= 8192 && typeof part.identity === "string" && part.identity.length <= 4096
      && (part.kind !== "pip" || M.PIP_TYPES.includes(part.pipType))));
    return fine && parts.map((part) => (typeof part === "string" ? part : part.wire)).join("") === text ? parts : null;
  }

  // ---- keyboard shortcuts: Ctrl on Windows and Linux, Cmd on a Mac
  const MAC = /Mac/i.test(navigator.platform || navigator.userAgent || "");
  const MOD = MAC ? "⌘" : "Ctrl";
  const SHORTCUTS = [
    [[MOD, "Shift", "O"], "New chat"],
    [[MOD, "Shift", "C"], "Copy the last reply"],
    [[MOD, "Shift", ";"], "Copy the last code block"],
    [["Shift", "Esc"], "Focus the message box"],
    [["Esc"], "Stop the reply"],
    [["Alt", "↑"], "The prompt before"],
    [["Alt", "↓"], "The next prompt"],
    [[MOD, "/"], "Show these shortcuts"],
  ];
  const keysDialog = $("cd-keys");
  $("cd-keys-list").replaceChildren(...SHORTCUTS.flatMap(([keys, what]) => {
    const term = el("dt");
    keys.forEach((k, i) => { if (i) term.append(" "); term.append(el("kbd", "", k)); });
    return [term, el("dd", "", what)];
  }));
  const toggleKeys = () => { if (keysDialog.open) keysDialog.close(); else keysDialog.showModal(); };
  $("cd-keys-open").addEventListener("click", toggleKeys);
  $("cd-keys-close").addEventListener("click", () => keysDialog.close());
  const lastReply = () => [...state.messages].reverse().find((m) => m.role === "assistant" && m.text);
  document.addEventListener("keydown", (e) => {
    const mod = MAC ? e.metaKey : e.ctrlKey;
    let handled = true;
    if (mod && e.shiftKey && e.code === "KeyO") vscode.postMessage({ type: "newChat" });
    else if (mod && e.shiftKey && e.code === "KeyC") {
      const reply = lastReply();
      if (reply) copyReply(reply);
    } else if (mod && e.shiftKey && e.code === "Semicolon") {
      const blocks = [...log.querySelectorAll(".cd-assistant pre.code .copy[data-c]")];
      const last = blocks[blocks.length - 1];
      if (last) vscode.postMessage({ type: "copy", text: decodeURIComponent(last.dataset.c || "") });
    } else if (e.shiftKey && e.key === "Escape") input.focus();
    else if (mod && !e.shiftKey && (e.code === "Slash" || e.key === "/")) toggleKeys();
    else handled = false;
    if (handled) { e.preventDefault(); e.stopPropagation(); }
  }, true);

  controls();
  vscode.postMessage({ type: "ready" });
})();

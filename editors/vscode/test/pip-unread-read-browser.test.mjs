// Unread Pip messages, read and dismissed (reported 2026-11-03, "Pips · 116 unread"), in real Chromium with the real
// panel page, the real Pips bundle and its CSS. On the side bar's Home each Pip with new messages is a card; Clear,
// beside New, marks every message read, so the Pips page's numbers (the same unread) clear too; something new brings a
// card back with only the new count, and if a read is refused the card stays cleared over a reload (the host's store,
// src/pipHomeDismiss.ts). A card's Mark read, and a Pip's dot on the Pips page (Personal and Project, which reads "Read"
// on hover or focus), mark its whole chat read. A project Pip's card in a Work chat, acted on (Dismiss, its ✕, Fix),
// reads its run. (Before the tabs Home's part was a block of rows over the sessions, with Dismiss all in its head.)
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { build, buildSync } from "esbuild";
import { THEMES, panelHtml } from "./support/options-scene.mjs";
import { chatdgcFixtureHtml } from "./support/chatdgc-html.mjs";
import { readStylesheet } from "./support/stylesheet.mjs";

let chromium;
try { ({ chromium } = await import("@playwright/test")); } catch { chromium = null; }
let browser;
const skipOrFail = (t) => {
  const reason = !chromium ? "playwright is not installed (npm ci at the repository root)" : !browser ? "Chromium could not start" : "";
  if (!reason) return false;
  if (process.env.DGC_REQUIRE_CHROMIUM === "1") assert.fail(`DGC_REQUIRE_CHROMIUM=1: ${reason}`);
  t.skip(reason);
  return true;
};
// And one whose scrollbars are drawn over the content, as macOS draws them: scrollbar-gutter reserves nothing there.
let overlay;
before(async () => {
  if (!chromium) return;
  try { browser = await chromium.launch({ args: ["--headless=new", "--no-sandbox"] }); } catch { browser = null; }
  try { overlay = await chromium.launch({ args: ["--headless=new", "--no-sandbox", "--enable-features=OverlayScrollbar"] }); } catch { overlay = null; }
});
after(async () => { await browser?.close(); await overlay?.close(); });

const src = fileURLToPath(new URL("../src/", import.meta.url));
const bundled = await build({ entryPoints: [src + "pipsClient.js"], bundle: true, write: false,
  format: "iife", outdir: "dist", platform: "browser", loader: { ".png": "dataurl", ".svg": "dataurl", ".webp": "dataurl" } });
const pipsJs = bundled.outputFiles.find((f) => f.path.endsWith(".js")).text;
const pipsCss = bundled.outputFiles.filter((f) => f.path.endsWith(".css")).map((f) => f.text).join("\n");
const sprite = readFileSync(new URL("../media/pips/plush-bodies.webp", import.meta.url));
const require = createRequire(import.meta.url);
const load = async (file) => {
  const code = (await build({ entryPoints: [src + file], bundle: true, write: false, platform: "node", format: "cjs", external: ["vscode"] })).outputFiles[0].text;
  const mod = { exports: {} };
  new Function("module", "exports", "require", code)(mod, mod.exports, (name) => (name === "vscode" ? {} : require(name)));
  return mod.exports;
};
const store = await load("pipHomeDismiss.ts").catch(() => ({}));   // missing before 0.35.0: each test then fails on its own
const { PipsEditor } = await load("pipsView.ts");

const P = "ws_" + "1".repeat(32), Q = "ws_" + "2".repeat(32);
const MAIL = "pip_" + "a".repeat(32), AUDIT = "pip_" + "b".repeat(32), RUN = "run_" + "c".repeat(32);
const LINK = "applink_" + "d".repeat(32);
const M1 = "message_" + "1".repeat(32), M2 = "message_" + "2".repeat(32), M3 = "message_" + "3".repeat(32), M4 = "message_" + "4".repeat(32);
const base = { source_ref: "HEAD", status: "active", current_version: 1, lifecycle_revision: 0, policy: "read_only", trigger: "manual", schedule: null,
  proposals: [], pending_review_count: 0, latest_run: null };
const mail = { ...base, id: MAIL, workspace_id: P, pip_type: "scout", name: "Mail watch", goal: "Watch my mail.", source_policy: { mode: "personal" } };
const audit = { ...base, id: AUDIT, workspace_id: Q, pip_type: "rook", name: "Billing audit", goal: "Review billing.py.", source_policy: { mode: "committed_only" } };
const mailUnread = (count, latest, id, at = "2026-11-03T10:00:00Z") => ({ pip_id: MAIL, workspace_id: P, name: "Mail watch", pip_type: "scout",
  count, messages: count, posts: 0, latest, latest_at: at, latest_message_id: id, latest_post_id: null });
const auditUnread = { pip_id: AUDIT, workspace_id: Q, name: "Billing audit", pip_type: "rook", count: 1, messages: 0, posts: 1,
  latest: "2 findings in billing.py", latest_at: "2026-11-03T09:00:00Z", latest_message_id: null, latest_post_id: RUN };
const reply = (id, text, minutes) => ({ id, pip_id: MAIL, workspace_id: P, role: "assistant", text, run_id: "run_" + id.slice(-32), status: "succeeded",
  model: "m", created_at: new Date(Date.UTC(2026, 10, 3, 9, minutes)).toISOString() });
const STATE = () => ({ list: { [P]: [mail], [Q]: [audit] }, unread: { [P]: [mailUnread(2, "Two new mails from OKX.", M2)], [Q]: [auditUnread] },
  messages: { [MAIL]: [reply(M1, "Your first mail is here.", 1), reply(M2, "Two new mails from OKX.", 2)] }, attention: null, appLinks: {} });

// The side bar's Sessions home, its embedded Pips page and a DGC that answers from window.__state (the test changes it).
async function openHome({ state = STATE(), dismissed = "", width = 380, height = 760, theme = "dark-modern", using = browser, opened = "recent" } = {}) {
  const { html, mainJs, markdownJs } = panelHtml();
  const context = await using.newContext({ viewport: { width, height } });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const doc = html.replace("</head>", `<style>${pipsCss}</style></head>`).replace("</body>", `<script src="/ext/dist/pips.js"></script></body>`);
  await page.route("https://home.test/**", (r) => {
    const path = new URL(r.request().url()).pathname;
    if (path === "/ext/dist/pips.js") return r.fulfill({ body: pipsJs, contentType: "text/javascript" });
    if (path === "/ext/dist/pips.css") return r.fulfill({ body: pipsCss, contentType: "text/css" });
    if (path === "/ext/media/pips/plush-bodies.webp") return r.fulfill({ body: sprite, contentType: "image/webp" });
    return r.fulfill({ body: doc, contentType: "text/html" });
  });
  await page.goto("https://home.test/webview/index.html");
  await page.addStyleTag({ content: `:root { --vscode-font-family: system-ui, sans-serif; ${THEMES[theme]} }` });
  await page.evaluate((t) => document.body.classList.add(t.startsWith("light") ? "vscode-light" : "vscode-dark"), theme);
  await page.evaluate(([mjs, mdjs, initial, attr, ids, opened]) => {
    const [P, Q] = ids;
    document.documentElement.dataset.chatPlace = "home";
    document.documentElement.dataset.pipsDocumentId = "doc1";
    document.getElementById("pips-host").dataset.styleUri = "/ext/dist/pips.css";     // the Pips page's own CSS, in its shadow root
    // The attribute exactly as the host writes it into the page (src/pipHomeDismiss.ts), parsed the way a page parses it.
    if (attr) document.documentElement.dataset.pipHomeDismissed = new DOMParser().parseFromString(`<html${attr}><body></body></html>`, "text/html").documentElement.dataset.pipHomeDismissed;
    window.__state = initial; window.__posted = [];
    const S = () => window.__state;
    const types = ["core", "scout", "lens", "patch", "rook", "pulse", "lock", "quill"].map((id, character_index) => ({ id, character_index, name: id[0].toUpperCase() + id.slice(1),
      role: id, description: "Reads the committed code.", available: id !== "core", unavailable_reason: id === "core" ? "Core is the main chat." : null,
      default_name: id, default_goal: "Review the committed code.", engine: id === "patch" ? "patch" : id === "pulse" ? "test" : id === "quill" ? "documentation_draft" : "source_audit" }));
    const controls = { version: 1, mode: "read_only", options: { context_size: 8192, thinking: "off" }, options_source: "last_message", inherited_context_size: 1048576,
      effective_context_size: 8192, context_min: 2048, context_max: 32768, thinking_levels: ["off", "low", "medium", "high", "xhigh"], reasoning_control: "provider_dependent",
      reasoning_note: "n", context_note: "n" };
    const all = () => Object.values(S().list).flat();
    const answers = {
      list_workspaces: () => ({ workspaces: [{ id: P, name: "Your Pips", kind: "personal" }, { id: Q, name: "shop", kind: "git" }], current_workspace_id: Q }),
      list_pip_types: () => ({ types }), list_pip_setups: () => ({ setups: [] }), list_pip_starters: () => ({ starters: [] }),
      list_pips: (r) => ({ pips: S().list[r.workspace_id] || [], total: (S().list[r.workspace_id] || []).length, next_offset: null }),
      get_pip_runner: () => ({ runner: { runner_id: "r", status: "running", online: true, paused: false, counts: { queued: 0, running: 0, cancelling: 0 } } }),
      get_workspace_context: (r) => ({ context: { workspace_id: r.workspace_id, revision: 0, entries: [] } }),
      get_pip_digest: () => ({ digest: { schema_version: 1, since: "2026-11-03T00:00:00.000Z", until: "2026-11-03T12:00:00.000Z", first: false, due: false, reason: null,
        headline: "Your Pips", pips: [], omitted_pips: 0, failed_runs: 0, pending_reviews: 0, pending_setups: 0, truncated: false } }),
      list_pip_attention: () => S().attention || ({ as_of: new Date().toISOString(), total: 0, items: [], truncated: false, counts: {}, by_pip: {} }),
      list_pip_app_links: (r) => ({ pip_id: r.pip_id, links: S().appLinks[r.pip_id] || [], composio: true }),
      list_pip_unread: (r) => { const pips = S().unread[r.workspace_id] || []; return { workspace_id: r.workspace_id, pips, total: pips.reduce((n, p) => n + p.count, 0) }; },
      // DGC's mark_read: everything up to the ids named is read (here: the Pip's unread goes, as nothing newer came).
      mark_pip_read: (r) => { for (const w of Object.keys(S().unread)) S().unread[w] = S().unread[w].filter((p) => p.pip_id !== r.pip_id);
        return { pip_id: r.pip_id, count: 0, messages: 0, posts: 0, latest: "", latest_at: "", latest_message_id: null, latest_post_id: null }; },
      list_pip_models: () => ({ default_model: "deepseek-v4.1-flash:cloud", models: [{ id: "deepseek-v4.1-flash:cloud", name: "deepseek-v4.1-flash:cloud" }], connection: "configured" }),
      get_pip: (r) => ({ pip: all().find((p) => p.id === r.pip_id) }),
      list_pip_messages: (r) => ({ pip_id: r.pip_id, workspace_id: all().find((p) => p.id === r.pip_id)?.workspace_id, messages: S().messages[r.pip_id] || [],
        next_before_id: null, active_run: null, history_context_omitted_count: 0, chat_controls: controls }),
      list_pip_run_posts: (r) => ({ pip_id: r.pip_id, workspace_id: all().find((p) => p.id === r.pip_id)?.workspace_id, posts: [], next_before_id: null }),
      list_pip_run_fixes: (r) => ({ pip_id: r.pip_id, workspace_id: all().find((p) => p.id === r.pip_id)?.workspace_id, fixes: [] }),
      list_pip_reply_stats: (r) => ({ pip_id: r.pip_id, stats: [] }), list_pip_runs: () => ({ runs: [] }),
      list_pip_approvals: () => ({ approvals: [], next_cursor: null }), list_pip_checkpoints: () => ({ checkpoints: [], next_cursor: null }),
      list_pip_notifications: (r) => ({ workspace_id: r.workspace_id, notifications: [], unread_count: 0, next_before_seq: null, sync_pending: false, history_may_be_incomplete: false }),
    };
    const connect = () => window.dispatchEvent(new MessageEvent("message", { data: { type: "pipsConnection", generation: 1, apiVersion: 69, connected: true, supported: true, enabled: true } }));
    window.acquireVsCodeApi = () => ({ getState: () => ({ homeCards: { open: opened } }) /* Home opens on Recent opened whole: what is new (a Pip's unread) is there only, as cards with their answers */, setState() {}, postMessage(m) {
      window.__posted.push(JSON.parse(JSON.stringify(m)));
      if (m?.type === "pipsReady") { setTimeout(connect, 1); return; }          // the host's bridge answers a page that mounts
      const make = m?.type === "pipsRequest" && answers[m.request.type];
      // A DGC from before Needs attention: it has no such command.
      if (m?.type === "pipsRequest" && m.request.type === "list_pip_attention" && S().noAttention) { setTimeout(() => window.dispatchEvent(new MessageEvent("message", { data: { type: "pipsReply", id: m.id, ok: false, error: { code: "unknown_command", message: "Unknown command." } } })), 2); return; }
      if (m?.type === "pipsRequest" && m.request.type === "mark_pip_read" && S().refuseRead) { setTimeout(() => window.dispatchEvent(new MessageEvent("message", { data: { type: "pipsReply", id: m.id, ok: false, error: { code: "busy", message: "Not now." } } })), 2); return; }
      // (A test can make one kind of answer slower, and count the answers given.)
      if (make) setTimeout(() => { const result = make(m.request);
        window.dispatchEvent(new MessageEvent("message", { data: { type: "pipsReply", id: m.id, ok: true, result } }));
        (window.__answered ||= {})[m.request.type] = (window.__answered[m.request.type] || 0) + 1; }, S().delay?.[m.request.type] ?? 2);
    } });
    eval(mdjs + "\nglobalThis.DgcMarkdown = DgcMarkdown;");
    eval(mjs);
    connect();
  }, [mainJs, markdownJs, state, dismissed, [P, Q], opened]);
  const posted = () => page.evaluate(() => window.__posted);
  const requests = async (type) => (await posted()).filter((m) => m.type === "pipsRequest" && m.request.type === type).map((m) => m.request);
  // What Home says of your Pips, in the words its old heading used: how many need you (the Needs you group's number) and
  // how many messages are new (the cards' "N new" chips, added up).
  const head = () => page.evaluate(() => { const hub = document.getElementById("home-hub"), need = Number(hub.querySelector('.dgc-hub-group[data-group="needs"] .dgc-hub-n')?.textContent || 0);
    const fresh = [...hub.querySelectorAll(".dgc-chip")].reduce((n, c) => n + (Number(/^(\d+) new$/.exec(c.textContent)?.[1]) || 0), 0);
    return ["Pips", need ? `${need} ${need === 1 ? "needs" : "need"} you` : "", fresh ? `${fresh} new` : ""].filter(Boolean).join(" · "); });
  // Each card that has messages to read: the Pip, and the sentence on its card.
  const unreadRows = () => page.evaluate(() => [...document.querySelectorAll('#home-hub .dgc-hub-card:has([data-hub-act="read"])')]
    .map((card) => [card.querySelector(".dgc-card-sub").textContent.split(" · ")[0], card.querySelector(".dgc-card-title").textContent]));
  // Every card on Home: the Pip (or what it is), its group, its sentence, its chips.
  // (What needs you first, then what is new: they are drawn in two cards of Home, Needs you and Recent.)
  const cards = () => page.evaluate(() => [...document.querySelectorAll("#home-hub .dgc-hub-card")].sort((a, b) => (a.dataset.group === "needs" ? 0 : 1) - (b.dataset.group === "needs" ? 0 : 1)).map((card) => [card.querySelector(".dgc-card-sub").textContent.split(" · ")[0], card.dataset.group,
    card.querySelector(".dgc-card-title").textContent, [...card.querySelectorAll(".dgc-chip:not([hidden])")].map((c) => c.textContent)]));
  const refresh = () => page.evaluate(() => window.dispatchEvent(new MessageEvent("message", { data: { type: "pipNewsRefresh" } })));
  const active = () => page.evaluate(() => { let e = document.activeElement; while (e?.shadowRoot?.activeElement) e = e.shadowRoot.activeElement;
    return e ? (e.getAttribute("aria-label") || e.textContent.trim()) : null; });
  // (The scene's sessions and chats never load: Home here is your Pips' cards alone.)
  await page.waitForSelector("#home-hub .hc-cards-btn");
  return { page, errors, posted, requests, head, unreadRows, cards, refresh, active, close: () => context.close() };
}
const kept = async (x) => (await x.posted()).filter((m) => m.type === "pipHomeDismissed");
// The Pips page in the side bar: its tab, then a scope (Personal or Project) and its list.
async function openPipsPage(x, tab) {
  await x.page.click("#side-tab-pips");
  await x.page.waitForFunction(() => !document.getElementById("pips-host").hidden);
  await x.page.waitForSelector(".pips-tab[data-pips-tab=personal]");
  if (tab === "project") { await x.page.click(".pips-tab[data-pips-tab=project]"); await x.page.waitForSelector(`[data-job="${AUDIT}"]`); }
  else await x.page.waitForSelector(`[data-job="${MAIL}"]`);
}
const pill = (x, pip) => x.page.evaluate((id) => { const b = document.getElementById("pips-host").shadowRoot.querySelector(`[data-pip-read="${id}"]`);
  return b ? { text: b.innerText.trim(), label: b.getAttribute("aria-label") } : null; }, pip);

test("opening an unread Pip from home keeps its composer at the bottom of the editor", async (t) => {
  if (skipOrFail(t)) return;
  const state = STATE();
  state.messages[MAIL] = Array.from({length:36}, (_, index) => reply(
    `message_${String(index + 1).padStart(32, "0")}`, `A scheduled report ${index + 1}: ${"Read the latest results. ".repeat(18)}`, index + 1));
  state.attention = { as_of: new Date().toISOString(), total: 1, truncated: false, counts: {}, by_pip: { [MAIL]: 1 }, items: [{
    id: `app_link:${LINK}`, kind: "app_link", card: LINK, pip_id: MAIL, pip_name: "Mail watch", pip_type: "scout", workspace_id: P,
    title: "Link Gmail to Mail watch", detail: "Read inbox on schedule.", created_at: "2026-11-03T10:00:00Z", expires_at: null }] };
  state.appLinks[MAIL] = [{ id: LINK, pip_id: MAIL, toolkit: "gmail", app: "Gmail", reason: "Read inbox on schedule.", status: "requested",
    label: null, error: null, updated_at: "2026-11-03T10:00:00Z" }];
  const x = await openHome({ state, width: 1266, height: 760, opened: "needs" });      // (its card waits for you: Needs you opened)
  try {
    await x.page.waitForSelector(`#home-hub .dgc-hub-card[data-key="pip:${MAIL}"] [data-hub-act="open"]`);
    await x.page.click(`#home-hub .dgc-hub-card[data-key="pip:${MAIL}"] [data-hub-act="open"]`);
    await x.page.waitForFunction(() => !!document.getElementById("pips-host")?.shadowRoot?.querySelector(".pip-composer"));
    await x.page.waitForSelector(`#pips-host [data-app-link="${LINK}"]`);
    await x.page.setViewportSize({ width: 1266, height: 1590 });
    await x.page.waitForSelector(`#pips-host [data-app-link="${LINK}"].attention-flash`);
    const geometry = await x.page.evaluate(() => {
      const host = document.getElementById("pips-host");
      const root = host.shadowRoot.querySelector(".pip-app-root");
      const app = root.querySelector("#app");
      const composer = root.querySelector(".pip-composer");
      const log = root.querySelector(".conversation-log");
      const box = element => { const r = element.getBoundingClientRect(); return {top:r.top,bottom:r.bottom,height:r.height}; };
      // The dock (0.52) has its own room at the foot of the side bar, under every screen: the page ends where it begins.
      const dock = document.getElementById("dgc-dock"), foot = dock && dock.checkVisibility() && getComputedStyle(dock).position !== "fixed" ? dock.getBoundingClientRect().height : 0;
      return {viewport:innerHeight,host:box(host),root:box(root),app:box(app),composer:box(composer),logScroll:log.scrollTop,foot};
    });
    assert.ok(geometry.logScroll > 0, `the notification should reveal the card inside the transcript: ${JSON.stringify(geometry)}`);
    assert.ok(geometry.host.top >= 0, `the Pip view must not scroll above the side bar's top: ${JSON.stringify(geometry)}`);
    assert.ok(geometry.host.bottom - geometry.composer.bottom <= 28, JSON.stringify(geometry));
    assert.ok(geometry.viewport - geometry.foot - geometry.composer.bottom <= 28, `the composer must stay at the editor bottom, just above the dock: ${JSON.stringify(geometry)}`);
    assert.ok(Math.abs(geometry.viewport - geometry.foot - geometry.host.bottom) < 1, `the Pip view ends where the dock begins: ${JSON.stringify(geometry)}`);
    if (process.env.DGC_PIP_LAYOUT_SHOT) await x.page.screenshot({ path: process.env.DGC_PIP_LAYOUT_SHOT });
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

test("Clear clears Home's new cards and marks their messages read, so the Pips page's numbers clear too", async (t) => {
  if (skipOrFail(t)) return;
  const x = await openHome();
  try {
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    assert.equal(await x.head(), "Pips · 3 new");
    assert.deepEqual(await x.cards(), [["Mail watch", "new", "Two new mails from OKX.", ["2 new"]], ["Billing audit", "new", "2 findings in billing.py", ["1 new"]]]);
    // (Two cards, both only new: Home's tab shows its quiet dot with no number, and says "2 new". 16 Nov.)
    assert.deepEqual(await x.page.evaluate(() => { const b = document.getElementById("side-tab-home-count"); return [b.hidden, b.textContent, b.hasAttribute("data-news-only"), document.getElementById("side-tab-home").getAttribute("aria-label")]; }),
      [false, "", true, "Home: 2 new"], "the Home tab says the two cards are new, and counts none as needing you");
    const button = x.page.locator("#home-hub .dgc-hub-clear");
    assert.equal(await button.textContent(), "Clear", "one control for everything that is new");
    assert.match(await button.getAttribute("title"), /What needs you stays/);
    await button.focus();
    await x.page.keyboard.press("Enter");
    await x.page.waitForFunction(() => !document.querySelector('#home-hub [data-hub-act="read"]'));
    assert.equal(await x.head(), "Pips", "no count on Home");
    assert.equal(await x.page.locator("#home-hub .dgc-hub-clear").count(), 0, "nothing left to clear");
    assert.equal(await x.active(), "Cards", "the keyboard lands on Home's own button, Cards, never on the page's top");
    assert.equal(await x.page.evaluate(() => document.querySelector("#home-hub .dgc-hub-empty")?.textContent), "Nothing needs you.");
    assert.equal(await x.page.evaluate(() => document.getElementById("side-tab-home-count").hidden), true);
    // The number on the Pips page counts what list_pip_unread counts, the same as the home's: each Pip is read up to what was named.
    const read = (await x.requests("mark_pip_read")).map(({ request_id, ...r }) => r).sort((a, b) => a.pip_id.localeCompare(b.pip_id));
    assert.deepEqual(read, [{ type: "mark_pip_read", pip_id: MAIL, message_id: M2 }, { type: "mark_pip_read", pip_id: AUDIT, post_id: RUN }].sort((a, b) => a.pip_id.localeCompare(b.pip_id)));
    assert.deepEqual(await x.requests("mark_pip_news_seen"), []);
    await x.refresh(); await x.page.waitForTimeout(150);
    assert.equal(await x.head(), "Pips", "the next look at DGC doesn't bring the old count back");
    await openPipsPage(x, "personal");
    await x.page.waitForFunction(() => !document.getElementById("pips-host").shadowRoot.querySelector("[data-pip-read]"));
    assert.equal(await pill(x, MAIL), null, "read on the Pips page too");
    assert.equal(await x.page.locator(".pips-tab[data-pips-tab=personal] :is(.pip-tab-new, .pip-tab-count)").count(), 0);
    assert.equal(await x.page.locator(".pips-tab[data-pips-tab=project] :is(.pip-tab-new, .pip-tab-count)").count(), 0, "and on the project tab");
    await x.page.click(".pips-tab[data-pips-tab=project]"); await x.page.waitForSelector(`[data-job="${AUDIT}"]`);
    assert.equal(await pill(x, AUDIT), null);
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

test("something new brings the card back with only the new count", async (t) => {
  if (skipOrFail(t)) return;
  const x = await openHome();
  try {
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    await x.page.click("#home-hub .dgc-hub-clear");
    await x.page.waitForFunction(() => !document.querySelector('#home-hub [data-hub-act="read"]'));
    // Something new after the reads are answered: this DGC's read takes all of a Pip's unread, a newer one too (a Mac
    // added it first, 29 Nov).
    await x.page.waitForFunction(() => window.__answered?.mark_pip_read === 2);
    await x.page.evaluate(([unread]) => { window.__state.unread["ws_" + "1".repeat(32)] = [unread]; }, [mailUnread(1, "A third mail, from your bank.", M3)]);
    await x.refresh();
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    assert.equal(await x.head(), "Pips · 1 new", "only the one that came after the dismiss");
    assert.deepEqual(await x.unreadRows(), [["Mail watch", "A third mail, from your bank."]]);
    assert.deepEqual((await x.cards())[0][3], ["1 new"], "its card says 1 new");
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

// Clear's reads answered while Home was already reading your Pips asked for a read that never came: the Pip stayed off
// Home with a new message until the next minute's look (a Mac, quicker, did this in the test above every time, 29 Nov).
test("reads answered while Home is reading still bring a Pip's next message back at once", async (t) => {
  if (skipOrFail(t)) return;
  const x = await openHome();
  try {
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    // Clear, and at once a look whose unread answers slowly: both reads are answered while it runs.
    await x.page.evaluate(() => { window.__state.delay = { mark_pip_read: 60, list_pip_unread: 400 }; window.__answered = {};
      document.querySelector("#home-hub .dgc-hub-clear").click();
      window.dispatchEvent(new MessageEvent("message", { data: { type: "pipNewsRefresh" } })); });
    await x.page.waitForFunction(() => window.__answered.mark_pip_read === 2);
    assert.equal(await x.page.evaluate(() => window.__answered.list_pip_unread || 0), 0, "the look was still running");
    await x.page.evaluate(([unread]) => { window.__state.unread["ws_" + "1".repeat(32)] = [unread]; }, [mailUnread(1, "A third mail, from your bank.", M3)]);
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]', { timeout: 5000 });
    assert.equal(await x.head(), "Pips · 1 new");
    assert.deepEqual(await x.unreadRows(), [["Mail watch", "A third mail, from your bank."]]);
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

test("a read DGC refuses leaves the card cleared, also after a reload, and it comes back with only what came after", async (t) => {
  if (skipOrFail(t)) return;
  const state = STATE(); state.refuseRead = true;
  const x = await openHome({ state });
  let attr = "";
  try {
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    await x.page.click("#home-hub .dgc-hub-clear");
    await x.page.waitForFunction(() => !document.querySelector('#home-hub [data-hub-act="read"]'));
    await x.page.waitForFunction(() => window.__posted.filter((m) => m.type === "pipsRequest" && m.request.type === "mark_pip_read").length === 2);
    await x.page.waitForTimeout(60);
    assert.equal(await x.head(), "Pips", "still cleared here");
    const [saved] = await kept(x);
    assert.deepEqual(Object.keys(saved.set).sort(), [MAIL, AUDIT].sort(), "what was dismissed goes to the host, for a reload");
    assert.deepEqual(saved.set[MAIL], { w: P, m: 2, mid: M2, p: 0, pid: null });
    assert.deepEqual(saved.set[AUDIT], { w: Q, m: 0, mid: null, p: 1, pid: RUN });
    assert.equal((await kept(x)).flatMap((m) => m.drop || []).length, 0, "kept, as nothing was read");
    await x.page.evaluate(([m3]) => { const u = window.__state.unread["ws_" + "1".repeat(32)][0];
      Object.assign(u, { count: 3, messages: 3, latest: "A third mail, from your bank.", latest_message_id: m3 }); }, [M3]);
    await x.refresh();
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    assert.equal(await x.head(), "Pips · 1 new", "only the one that came after the dismiss");
    const context = { globalState: { value: {}, get(key) { return this.value[key]; }, update(key, v) { this.value[key] = v; return Promise.resolve(); } } };
    for (const message of await kept(x)) assert.equal(store.rememberPipHomeDismissed(context, message), true);
    attr = store.pipHomeDismissedAttr(context);
    assert.match(attr, /^ data-pip-home-dismissed="\{&quot;pip_/);
  } finally { await x.close(); }
  const again = STATE(); again.refuseRead = true;
  const reloaded = await openHome({ dismissed: attr, state: again });
  try {
    await reloaded.page.waitForSelector("#home-hub .hc-cards-btn");
    await reloaded.page.waitForTimeout(200);
    assert.equal(await reloaded.head(), "Pips", "after a reload the old count stays away");
    assert.deepEqual(reloaded.errors, []);
  } finally { await reloaded.close(); }
});

test("the host keeps only well-formed entries for Pips, 500 at most, and drops what the page drops", () => {
  const context = { globalState: { value: {}, get(key) { return this.value[key]; }, update(key, v) { this.value[key] = v; return Promise.resolve(); } } };
  const entry = { w: P, m: 2, mid: M2, p: 0, pid: null };
  assert.equal(store.rememberPipHomeDismissed(context, { type: "pictureFold" }), false, "not its message");
  store.rememberPipHomeDismissed(context, { type: "pipHomeDismissed", set: { [MAIL]: entry, [AUDIT]: { ...entry, w: "elsewhere" }, nope: entry,
    ["pip_" + "e".repeat(32)]: { ...entry, mid: "<script>" } }, drop: [] });
  assert.deepEqual(context.globalState.value["dgc.pipHomeDismissed"], { [MAIL]: entry });
  const many = Object.fromEntries(Array.from({ length: 600 }, (_, n) => ["pip_" + n.toString(16).padStart(32, "0"), entry]));
  store.rememberPipHomeDismissed(context, { type: "pipHomeDismissed", set: many, drop: [] });
  assert.equal(Object.keys(context.globalState.value["dgc.pipHomeDismissed"]).length, 500, "bounded");
  store.rememberPipHomeDismissed(context, { type: "pipHomeDismissed", set: {}, drop: Object.keys(many) });
  assert.deepEqual(context.globalState.value["dgc.pipHomeDismissed"], {});
  assert.equal(store.pipHomeDismissedAttr(context), "", "nothing kept: no attribute");
});

test("opening a Pip's chat reads it as before, and clears a dismiss a refused read left: its next reply counts in full", async (t) => {
  if (skipOrFail(t)) return;
  const state = STATE(); state.refuseRead = true;
  const x = await openHome({ state });
  try {
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    await x.page.click("#home-hub .dgc-hub-clear");
    await x.page.waitForFunction(() => !document.querySelector('#home-hub [data-hub-act="read"]'));
    await x.page.waitForFunction(() => window.__posted.filter((m) => m.type === "pipsRequest" && m.request.type === "mark_pip_read").length === 2);
    await x.page.waitForTimeout(40);
    await x.page.evaluate(() => { window.__state.refuseRead = false; window.__posted.length = 0; });
    await openPipsPage(x, "personal");
    await x.page.click(`[data-job="${MAIL}"]`);
    await x.page.waitForFunction(() => window.__posted.some((m) => m.type === "pipsRequest" && m.request.type === "mark_pip_read"));
    assert.deepEqual((await x.requests("mark_pip_read")).map(({ request_id, ...r }) => r), [{ type: "mark_pip_read", pip_id: MAIL, message_id: M2 }],
      "the chat marks what it showed read, as before");
    // (A Pip's chat has no tab bar, asked 11 Nov: its back arrow leads to the list, and Home is a tab from there.)
    await x.page.click("#pips-host #simple-back");
    await x.page.click("#side-tab-home");
    await x.page.waitForFunction(() => window.__posted.some((m) => m.type === "pipHomeDismissed" && m.drop?.length));
    assert.deepEqual((await kept(x)).flatMap((m) => m.drop), [MAIL], "read: its dismiss goes; Billing audit's stays");
    await x.page.evaluate(([unread]) => { window.__state.unread["ws_" + "1".repeat(32)] = [unread]; }, [mailUnread(1, "One more mail.", M3, "2026-11-03T11:00:00Z")]);
    await x.refresh();
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    assert.equal(await x.head(), "Pips · 1 new", "all of it is new since the read; Billing audit stays dismissed");
    assert.deepEqual(await x.unreadRows(), [["Mail watch", "One more mail."]]);
    assert.deepEqual((await x.cards())[0][3], ["1 new"]);
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

test("a card's Mark read marks that Pip's whole chat read, by the pointer or the keyboard, without opening it", async (t) => {
  if (skipOrFail(t)) return;
  const x = await openHome();
  try {
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    assert.deepEqual(await x.unreadRows(), [["Mail watch", "Two new mails from OKX."], ["Billing audit", "2 findings in billing.py"]], "each Pip's newest words, on its card");
    const labels = await x.page.evaluate(() => [...document.querySelectorAll('#home-hub [data-hub-act="read"]')].map((b) => [b.tagName, b.type, b.textContent, document.getElementById(b.getAttribute("aria-describedby"))?.textContent || "", b.title, b.checkVisibility({ visibilityProperty: true, opacityProperty: true }), !!b.closest("button:not([data-hub-act])")]));
    // (12 Nov: a card's answers are icons that turn into the full button. Its name is still the words; the longer line is its description, not a tooltip: the pill says the word.)
    assert.deepEqual(labels, [["BUTTON", "button", "Mark read", "Mark as read, without opening its chat", "", true, false], ["BUTTON", "button", "Mark read", "Mark as read, without opening its chat", "", true, false]],
      "its own button, named in words and in sight: nothing to point at first");
    await x.page.focus('#home-hub .dgc-hub-card >> nth=0 >> [data-hub-act="open"]');
    await x.page.keyboard.press("Tab");
    assert.equal(await x.page.evaluate(() => `${document.activeElement.closest(".dgc-hub-card").dataset.key} ${document.activeElement.dataset.hubAct}`), `pip:${MAIL} read`, "Tab reaches it, after Open");
    await x.page.keyboard.press("Enter");
    await x.page.waitForFunction(() => document.querySelectorAll('#home-hub .dgc-hub-card:has([data-hub-act="read"])').length === 1);
    assert.equal(await x.head(), "Pips · 1 new");
    assert.equal(await x.page.evaluate(() => `${document.activeElement.closest(".dgc-hub-card")?.dataset.key} ${document.activeElement.dataset.hubAct}`), `pip:${AUDIT} read`, "the keyboard stays in the list, on the next card's Mark read");
    await x.page.keyboard.press("Space");
    await x.page.waitForFunction(() => !document.querySelector('#home-hub [data-hub-act="read"]'));
    assert.deepEqual((await x.requests("mark_pip_read")).map(({ request_id, ...r }) => r),
      [{ type: "mark_pip_read", pip_id: MAIL, message_id: M2 }, { type: "mark_pip_read", pip_id: AUDIT, post_id: RUN }], "up to the newest reply or run post");
    assert.equal(await x.active(), "Cards");
    assert.equal(await x.head(), "Pips");
    assert.equal(await x.page.evaluate(() => window.__posted.some((m) => m.type === "pipsRequest" && m.request.type === "list_pip_messages")), false, "no chat opened");
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

test("the Pips page's dot reads Read on hover and focus, Personal and Project, and marks the chat read without opening it", async (t) => {
  if (skipOrFail(t)) return;
  const x = await openHome({ width: 300 });
  try {
    await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
    await openPipsPage(x, "personal");
    const geometry = await x.page.evaluate((id) => {
      const root = document.getElementById("pips-host").shadowRoot, b = root.querySelector(`[data-pip-read="${id}"]`), row = root.querySelector(`[data-job="${id}"]`);
      const r = (e) => e.getBoundingClientRect(), copy = row.querySelector(".pip-row-copy");
      return { inside: r(b).left >= r(row).left && r(b).right <= r(row).right && r(b).top >= r(row).top && r(b).bottom <= r(row).bottom,
        clear: r(copy).right <= r(b).left, nested: !!b.closest("[data-job]"), bg: getComputedStyle(b).backgroundColor, h: Math.round(r(b).height) };
    }, MAIL);
    const { bg, ...where } = geometry;
    assert.deepEqual(where, { inside: true, clear: true, nested: false, h: 24 }, `at the row's end, clear of the name: ${JSON.stringify(geometry)}`);
    assert.equal(bg, "rgba(0, 0, 0, 0)", "a dot, not a filled pill: nothing waits on it");
    await x.page.hover(`[data-pip-read="${MAIL}"]`);
    assert.equal((await pill(x, MAIL)).text, "Read", "hover");
    const clearHover = await x.page.evaluate((id) => { const root = document.getElementById("pips-host").shadowRoot, b = root.querySelector(`[data-pip-read="${id}"]`);
      return root.querySelector(`[data-job="${id}"] .pip-row-copy`).getBoundingClientRect().right <= b.querySelector(".pip-read-word").getBoundingClientRect().left + 0.5; }, MAIL);
    assert.equal(clearHover, true, "Read never covers the name");
    await x.page.mouse.move(5, 5);
    assert.equal((await pill(x, MAIL)).text, "", "the dot again");
    await x.page.focus(`[data-job="${MAIL}"]`);
    await x.page.keyboard.press("Tab");
    assert.equal(await x.active(), "Mark Mail watch's 2 new messages as read");
    assert.equal((await pill(x, MAIL)).text, "Read", "keyboard focus");
    const before = (await x.requests("list_pip_unread")).length;
    await x.page.keyboard.press("Enter");
    await x.page.waitForFunction((id) => !document.getElementById("pips-host").shadowRoot.querySelector(`[data-pip-read="${id}"]`), MAIL);
    assert.deepEqual((await x.requests("mark_pip_read")).map(({ request_id, ...r }) => r), [{ type: "mark_pip_read", pip_id: MAIL, message_id: M2 }]);
    assert.equal(await x.page.evaluate(() => window.__posted.some((m) => m.type === "pipsRequest" && m.request.type === "list_pip_messages")), false, "its chat stays closed");
    await x.page.waitForFunction((n) => window.__posted.filter((m) => m.type === "pipsRequest" && m.request.type === "list_pip_unread").length > n, before);
    await x.page.waitForFunction(() => !document.getElementById("pips-host").shadowRoot.querySelector(".pips-tab[data-pips-tab=personal] :is(.pip-tab-new, .pip-tab-count)"));
    assert.equal(await x.page.evaluate(() => document.getElementById("pips-host").shadowRoot.activeElement?.dataset.job), MAIL, "the keyboard stays on its row");
    await x.page.click(".pips-tab[data-pips-tab=project]");
    await x.page.waitForSelector(`[data-pip-read="${AUDIT}"]`);
    await x.page.hover(`[data-pip-read="${AUDIT}"]`);
    assert.equal((await pill(x, AUDIT)).text, "Read");
    await x.page.click(`[data-pip-read="${AUDIT}"]`);
    await x.page.waitForFunction((id) => !document.getElementById("pips-host").shadowRoot.querySelector(`[data-pip-read="${id}"]`), AUDIT);
    const { request_id, ...last } = (await x.requests("mark_pip_read")).at(-1);
    assert.deepEqual(last, { type: "mark_pip_read", pip_id: AUDIT, post_id: RUN }, "a run post read up to its newest");
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

// A project Pip's report card in a Work chat (the single-chat page): acting on it reads its run.
async function openChat() {
  const { html, mainJs, markdownJs } = panelHtml();
  const context = await browser.newContext({ viewport: { width: 520, height: 800 } });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.setContent(html, { waitUntil: "load" });
  await page.addStyleTag({ content: `:root { --vscode-font-family: system-ui, sans-serif; ${THEMES["dark-modern"]} }` });
  await page.evaluate(([mjs, mdjs]) => {
    window.__posted = [];
    window.acquireVsCodeApi = () => ({ postMessage: (m) => window.__posted.push(JSON.parse(JSON.stringify(m))), getState: () => undefined, setState() {} });
    eval(mdjs + "\nglobalThis.DgcMarkdown = DgcMarkdown;");
    eval(mjs);
  }, [mainJs, markdownJs]);
  const send = (event) => page.evaluate((e) => window.dispatchEvent(new MessageEvent("message", { data: { type: "event", event: e } })), event);
  await send({ type: "ready", version: "0.51.0", protocol_version: 14, capabilities: { pip_reports: 1 }, model: "m", mode: "default", think: "off",
    base_url: "http://localhost:11434/v1", workspace_trusted: true, commands: [], custom_commands: [], goal: { text: "", status: "none" }, context_size: 65536, session_id: "s1" });
  return { page, errors, send, close: () => context.close() };
}
const report = (n) => ({ run_id: "run_" + String(n).repeat(32), pip_id: AUDIT, name: "Billing audit", pip_type: "rook", kind: "audit", outcome: "findings",
  finished_at: "2026-11-03T13:00:00.000Z", earlier: 0, total: 1, counts: { high: 1 }, findings: [{ title: "Totals skip GST", severity: "high", path: "billing.py", line: 12 }] });

test("a project Pip's card in a Work chat, dismissed, closed or fixed, reads its run for that Pip", async (t) => {
  if (skipOrFail(t)) return;
  const x = await openChat();
  try {
    // Three runs of one Pip, each acted on as it comes (one card per Pip: an untouched card gives way to the next).
    const reads = () => x.page.evaluate(() => window.__posted.filter((m) => m.type === "pipReportRead"));
    await x.send({ type: "pip_report", report: report(1) });
    await x.page.click(`.pip-report[data-run="run_${"1".repeat(32)}"] .pip-report-fix-slim`);
    await x.send({ type: "pip_report", report: report(2) });
    await x.page.click(`.pip-report[data-run="run_${"2".repeat(32)}"] .pip-report-dismiss-slim`);
    await x.send({ type: "pip_report", report: report(3) });
    await x.page.click(`.pip-report[data-run="run_${"3".repeat(32)}"] .pip-report-line1`);
    await x.page.click(`.pip-report[data-run="run_${"3".repeat(32)}"] .pip-report-dismiss-slim`);   // (opened, Dismiss is the same ✕: 13 Nov polish)
    assert.deepEqual(await reads(), [1, 2, 3].map((n) => ({ type: "pipReportRead", pip_id: AUDIT, run_id: "run_" + String(n).repeat(32) })));
    assert.equal(await x.page.evaluate(() => window.__posted.filter((m) => m.type === "pipReportDismiss").length), 2, "Dismiss is still saved with the chat");
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

// The host: a card's run is marked read only on Pips API 69, as a Pip control with that run's post; any read answered
// tells the panel, which has the home and every Pips page count again.
test("the host marks a card's run read only on Pips API 69, and every read answered refreshes the counts", () => {
  for (const api of [68, 69]) {
    const sent = [], posted = [], editor = new PipsEditor({ path: "ext" }, (m) => { sent.push(m); return true; }, () => {}, true);
    let refreshed = 0;
    editor.attach((m) => posted.push(m)); editor.useUnreadRead(() => { refreshed++; });
    editor.ready({ pips_supported: true, pips_enabled: true, pips_api_version: api }, {});
    editor.markRunRead(AUDIT, RUN);
    editor.markRunRead("pip_nope", RUN);
    if (api === 68) { assert.equal(sent.length, 0, "an older DGC keeps no unread"); continue; }
    assert.equal(sent.length, 1);
    const { request_id, ...request } = sent[0].request;
    assert.deepEqual({ type: sent[0].type, request }, { type: "pips_control", request: { type: "mark_pip_read", pip_id: AUDIT, post_id: RUN } });
    editor.event({ type: "pips_result", request_id, command: "mark_pip_read", ok: true, result: {} });
    assert.equal(refreshed, 1);
    const generation = posted.filter((m) => m.type === "pipsConnection").at(-1).generation;
    editor.receive({ type: "pipsRequest", id: "pill", generation, request: { type: "mark_pip_read", pip_id: MAIL, message_id: M4 } });
    editor.event({ type: "pips_result", request_id: sent[1].request.request_id, command: "mark_pip_read", ok: true, result: {} });
    assert.equal(refreshed, 2, "a read from a Pips page or the home counts too");
    editor.receive({ type: "pipsRequest", id: "list", generation, request: { type: "list_pip_unread", workspace_id: P } });
    editor.event({ type: "pips_result", request_id: sent[2].request.request_id, command: "list_pip_unread", ok: true, result: {} });
    assert.equal(refreshed, 2, "only a read");
    editor.unreadChanged();
    assert.equal(posted.at(-1).type, "pipsUnreadChanged");
  }
});

// Reported 2026-11-03 (a Pip's chat, "Gmail"): "the scroll bar on the right side of the window, actually cuts the chat";
// your purple bubbles ran under it and their times were cut ("12:03 A"). A scrollbar is at most 10px wide in VS Code.
const SCROLLBAR = 10;
const conversation = () => {
  const messages = [];
  for (let i = 0; i < 14; i++) {
    messages.push({ ...reply("message_" + String(i).padStart(32, "0"), "", i * 2), role: "user",
      text: i === 13 ? "can you check if any mails from OKX today ?" : `Question ${i} about my mail, long enough to wrap in a narrow side bar.` });
    messages.push(reply("message_" + String(i + 50).padStart(32, "0"), `Answer ${i}. Nothing new from OKX yet; I will keep an eye on it.`, i * 2 + 1));
  }
  return messages;
};
const LAST_USER = () => {
  const root = document.getElementById("pips-host").shadowRoot, log = root.querySelector(".conversation-log"), left = log.getBoundingClientRect().left;
  const last = [...log.querySelectorAll(".pip-message.user")].at(-1), time = last.querySelector(".msg-time");
  return { client: log.clientWidth, scrollbar: log.offsetWidth - log.clientWidth, scrolls: log.scrollHeight > log.clientHeight,
    bubble: last.querySelector(".bubble").getBoundingClientRect().right - left, time: time.getBoundingClientRect().right - left,
    timeWhole: time.scrollWidth <= time.clientWidth, text: last.querySelector(".bubble").textContent.trim() };
};

test("a Pip's chat leaves room for its scrollbar: your last bubble and its time stay clear of it, at 300, 460 and 900px, dark and light", async (t) => {
  if (skipOrFail(t)) return;
  if (!overlay) { if (process.env.DGC_REQUIRE_CHROMIUM === "1") assert.fail("DGC_REQUIRE_CHROMIUM=1: no overlay-scrollbar Chromium"); t.skip("no overlay-scrollbar Chromium"); return; }
  for (const [using, kind] of [[overlay, "overlay"], [browser, "classic"]]) {
    for (const [width, theme] of [[300, "dark-modern"], [460, "light-modern"], [900, "dark-modern"], [300, "light-modern"]]) {
      const state = STATE(); state.messages[MAIL] = conversation(); state.unread[P] = [];
      const x = await openHome({ state, width, height: 640, theme, using });
      try {
        await x.page.waitForSelector("#home-hub .hc-cards-btn");
        await openPipsPage(x, "personal");
        await x.page.click(`[data-job="${MAIL}"]`);
        await x.page.waitForFunction(() => document.getElementById("pips-host").shadowRoot.querySelectorAll(".conversation-log .pip-message.user").length === 14);
        await x.page.waitForTimeout(250);
        if (kind === "overlay") {
          // Newer Chromium keeps a styled scrollbar in the layout even with the overlay feature on. Give the log a
          // scrollbar that takes no room, as an overlay one is drawn, so the chat itself must leave the room.
          await x.page.evaluate(() => {
            const style = document.createElement("style");
            // scrollbar-width (pips.css sets thin) overrides ::-webkit-scrollbar in Chromium 121 and later.
            style.textContent = ".conversation-log { scrollbar-width: none !important; }";
            const root = document.getElementById("pips-host").shadowRoot, log = root.querySelector(".conversation-log");
            root.append(style);
            // A scrollbar's style is read when the box gets its scrollbar: give it a fresh one.
            const overflow = log.style.overflowY;
            log.style.overflowY = "hidden"; void log.offsetWidth; log.style.overflowY = overflow;
          });
          await x.page.waitForTimeout(100);
        }
        const m = await x.page.evaluate(LAST_USER);
        const where = `${kind} scrollbar, ${width}px ${theme}: ${JSON.stringify(m)}`;
        assert.equal(m.text, "can you check if any mails from OKX today ?");
        assert.equal(m.scrolls, true, `enough messages to scroll: ${where}`);
        assert.equal(m.scrollbar, kind === "overlay" ? 0 : m.scrollbar, where);
        // clientWidth leaves a classic scrollbar out; an overlay one is drawn inside it, over its last 10px.
        const room = kind === "overlay" ? SCROLLBAR : 0;
        assert.ok(m.bubble <= m.client - room, `the bubble stays clear of the scrollbar: ${where}`);
        assert.ok(m.time <= m.client - room, `its time too: ${where}`);
        assert.equal(m.timeWhole, true, `the time is whole: ${where}`);
        assert.deepEqual(x.errors, []);
      } finally { await x.close(); }
    }
  }
});

test("Work's transcript already leaves its scrollbar room: your bubble stays clear of an overlay scrollbar", async (t) => {
  if (skipOrFail(t)) return;
  if (!overlay) { if (process.env.DGC_REQUIRE_CHROMIUM === "1") assert.fail("DGC_REQUIRE_CHROMIUM=1: no overlay-scrollbar Chromium"); t.skip("no overlay-scrollbar Chromium"); return; }
  for (const width of [300, 900]) {
    const { html, mainJs, markdownJs } = panelHtml();
    const context = await overlay.newContext({ viewport: { width, height: 600 } });
    const page = await context.newPage();
    try {
      await page.setContent(html, { waitUntil: "load" });
      await page.addStyleTag({ content: `:root { --vscode-font-family: system-ui, sans-serif; ${THEMES["dark-modern"]} }` });
      await page.evaluate(([mjs, mdjs]) => {
        window.acquireVsCodeApi = () => ({ postMessage() {}, getState: () => undefined, setState() {} });
        eval(mdjs + "\nglobalThis.DgcMarkdown = DgcMarkdown;"); eval(mjs);
      }, [mainJs, markdownJs]);
      await page.evaluate(() => window.dispatchEvent(new MessageEvent("message", { data: { type: "event", event: { type: "ready", version: "0.51.0", protocol_version: 14,
        capabilities: {}, model: "m", mode: "default", think: "off", base_url: "http://localhost:11434/v1", workspace_trusted: true, commands: [], custom_commands: [],
        goal: { text: "", status: "none" }, context_size: 65536, session_id: "s1" } } })));
      // Build completed turns. Later prompts now stay in the queue above the composer, so
      // sending eight without replies no longer fills the transcript being measured here.
      await page.evaluate(() => {
        for (let i = 0; i < 12; i++) {
          const emit = (event) => window.dispatchEvent(new MessageEvent("message", { data: { type: "event", event } }));
          emit({ type: "turn_start", turn_id: `scroll-${i}`, prompt: `can you check if any mails from OKX today ? ${i}`, kind: "prompt" });
          emit({ type: "text_delta", text: "I checked the inbox and found no matching messages in this sample turn." });
          emit({ type: "stream_end", message_id: `scroll-${i}:1`, phase: "answer" });
          emit({ type: "turn_end", turn_id: `scroll-${i}`, reason: "completed", final_message_id: `scroll-${i}:1` });
        }
      });
      const m = await page.evaluate(() => { const log = document.getElementById("log"), left = log.getBoundingClientRect().left;
        const last = [...log.querySelectorAll(".msg.user .bubble")].at(-1);
        return { client: log.clientWidth, scrolls: log.scrollHeight > log.clientHeight, bubble: last.getBoundingClientRect().right - left }; });
      assert.equal(m.scrolls, true, JSON.stringify(m));
      assert.ok(m.bubble <= m.client - SCROLLBAR, `Work at ${width}px: ${JSON.stringify(m)}`);
    } finally { await context.close(); }
  }
});

// ChatDGC's page, as test/chatdgc-send-waits.test.mjs builds it.
function chatdgcHtml() {
  const root = fileURLToPath(new URL("..", import.meta.url)), source = readFileSync(join(root, "src/chatdgc.ts"), "utf8");
  const page = source.match(/return `(<!doctype html>[\s\S]*?<\/html>)`;/)[1];
  const doc = chatdgcFixtureHtml(page);
  const css = readStylesheet(join(root, "media/main.css")).replace(/@import[^;]*;/, "") + readFileSync(join(root, "media/chatdgc.css"), "utf8");
  const js = [...page.matchAll(/asset\("media\/((?:shared\/)?[\w-]+\.js)"\)/g)].map((m) => readFileSync(join(root, "media", m[1]), "utf8")).join("\n");
  const markdownJs = buildSync({ entryPoints: [join(root, "src/markdown.ts")], bundle: true, format: "iife", globalName: "DgcMarkdown", write: false, platform: "browser" }).outputFiles[0].text;
  return { html: doc.replace("</head>", `<style>${css}</style></head>`), js, markdownJs };
}

test("ChatDGC already leaves its scrollbar room: your bubble and its time stay clear of an overlay scrollbar", async (t) => {
  if (skipOrFail(t)) return;
  if (!overlay) { if (process.env.DGC_REQUIRE_CHROMIUM === "1") assert.fail("DGC_REQUIRE_CHROMIUM=1: no overlay-scrollbar Chromium"); t.skip("no overlay-scrollbar Chromium"); return; }
  const { html, js, markdownJs } = chatdgcHtml();
  const id = (n) => "msg_" + String(n).padStart(32, "0");
  const messages = Array.from({ length: 24 }, (_, n) => ({ id: id(n), role: n % 2 ? "assistant" : "user", created_at: new Date(Date.UTC(2026, 10, 3, 0, n)).toISOString(),
    text: n % 2 ? "Nothing new from OKX yet; I will keep an eye on it and tell you when something comes in." : "can you check if any mails from OKX today ?" }));
  for (const width of [300, 900]) {
    const page = await overlay.newPage({ viewport: { width, height: 600 } });
    try {
      await page.setContent(html, { waitUntil: "load" });
      await page.addStyleTag({ content: `:root { --vscode-font-family: system-ui, sans-serif; ${THEMES["dark-modern"]} }` });
      await page.evaluate(([code, md]) => { window.acquireVsCodeApi = () => ({ postMessage() {}, getState: () => undefined, setState() {} });
        eval(md + "\nglobalThis.DgcMarkdown = DgcMarkdown;"); eval(code); }, [js, markdownJs]);
      await page.evaluate((m) => window.dispatchEvent(new MessageEvent("message", { data: { type: "opened", messages: m, earlier: 0, busy: false,
        conversation: { id: "chat_" + "a".repeat(32), title: "Mail", model: null, thinking: null, pinned: false, archived: false, temporary: false } } })), messages);
      await page.waitForFunction(() => document.querySelectorAll(".cd-user .cd-bubble").length === 12);
      const m = await page.evaluate(() => { const scroll = document.querySelector(".cd-scroll"), left = scroll.getBoundingClientRect().left;
        const last = [...document.querySelectorAll(".cd-user")].at(-1), time = last.querySelector(".cd-time");
        return { client: scroll.clientWidth, scrolls: scroll.scrollHeight > scroll.clientHeight, bubble: last.querySelector(".cd-bubble").getBoundingClientRect().right - left,
          time: time ? time.getBoundingClientRect().right - left : null }; });
      assert.equal(m.scrolls, true, JSON.stringify(m));
      assert.ok(m.bubble <= m.client - SCROLLBAR && (m.time === null || m.time <= m.client - SCROLLBAR), `ChatDGC at ${width}px: ${JSON.stringify(m)}`);
    } finally { await page.close(); }
  }
});

// A number means something needs you, and it is Needs attention's; a dot means there's something new to read (approved
// 2026-11-07: "Personal 5" sat beside "Needs you 2"). One data set: a Personal Pip with a handoff waiting and two new
// messages, one with only a new message, a setup card with no Pip, and a project Pip with a review waiting and a new run post.
const NOTES = "pip_" + "e".repeat(32), HANDOFF = "handoff_" + "f".repeat(32), SETUP = "setup_" + "9".repeat(32);
const notes = { ...base, id: NOTES, workspace_id: P, pip_type: "quill", name: "Garden notes", goal: "Keep my garden notes.", source_policy: { mode: "personal" } };
const notesUnread = { pip_id: NOTES, workspace_id: P, name: "Garden notes", pip_type: "quill", count: 1, messages: 1, posts: 0,
  latest: "Water the tomatoes at dawn.", latest_at: "2026-11-03T08:00:00Z", latest_message_id: M4, latest_post_id: null };
const waits = (state) => {
  state.list[P] = [mail, notes];
  state.unread[P] = [mailUnread(2, "Two new mails from OKX.", M2), notesUnread];
  state.attention = { as_of: "2026-11-03T12:00:00.000Z", total: 2, truncated: false, counts: { setup: 1, handoff: 1 }, by_pip: { [MAIL]: 1 }, in_projects: 1,
    items: [{ id: `setup:${SETUP}`, kind: "setup", card: SETUP, pip_id: null, pip_name: "", pip_type: "", workspace_id: P, title: "Create the Pip “Bills”?",
      detail: "Watch my bills.", created_at: "2026-11-03T07:00:00.000Z", expires_at: null }],
    reviews: [{ id: `handoff:${HANDOFF}`, kind: "handoff", card: HANDOFF, pip_id: MAIL, pip_name: "Mail watch", pip_type: "scout", workspace_id: P,
      title: "Hand this to Mail watch?", detail: "Sort the bills.", created_at: "2026-11-03T06:00:00.000Z", expires_at: null }],
    projects: { [Q]: { total: 1, by_pip: { [AUDIT]: 1 } } } };
  return state;
};
const tabs = (x) => x.page.evaluate(() => { const root = document.getElementById("pips-host").shadowRoot;
  return ["personal", "project"].map((key) => { const t = root.querySelector(`.pips-tab[data-pips-tab=${key}]`);
    return { count: t.querySelector(".pip-tab-count")?.textContent ?? null, dot: !!t.querySelector(".pip-tab-new"), label: t.getAttribute("aria-label"), title: t.title }; }); });
const attentionCount = (x) => x.page.evaluate(() => document.getElementById("pips-host").shadowRoot.querySelector(".attention-count")?.textContent ?? null);
test("a tab's number is Needs attention's on one data set, and a Pip's number is what waits on it; new is a dot", async (t) => {
  if (skipOrFail(t)) return;
  const x = await openHome({ state: waits(STATE()) });
  try {
    await x.page.waitForSelector('#home-hub .dgc-hub-card[data-group="needs"]', { state: "attached" });
    assert.equal(await x.head(), "Pips · 3 need you · 4 new", "Needs attention's 2 and the project's 1; 2, 1 and 1 new messages");
    assert.deepEqual(await x.cards(), [["Mail watch", "needs", "Hand this to Mail watch?", ["Handoff", "Sort the bills.", "2 new"]], ["Billing audit", "needs", "1 thing is waiting for you", ["1 new"]],
      ["New Pip", "needs", "Create the Pip “Bills”?", ["Watch my bills."]], ["Garden notes", "new", "Water the tomatoes at dawn.", ["1 new"]]],
      "a card in Needs you where something waits, in its own words when it is one thing DGC names (the new Pip has its own card: the three are the group's 3), and what is new said on each card");
    assert.equal(await x.page.textContent("#side-tab-home-count"), "3", "the Home tab's number is the three cards that need you");
    assert.equal(await x.page.getAttribute("#side-tab-home", "aria-label"), "Home: 3 need you, 1 new", "and its words name the one that is only new");
    await openPipsPage(x, "personal");
    await x.page.waitForFunction(() => document.getElementById("pips-host").shadowRoot.querySelector(".pip-tab-count"));
    const [personal, project] = await tabs(x);
    assert.equal(personal.count, await attentionCount(x), "the tab says Needs attention's number");
    assert.deepEqual(personal, { count: "2", dot: false, label: "Personal, 2 need you · 3 new", title: "2 need you · 3 new\nYour Pips: the same in every folder" });
    assert.deepEqual(project, { count: "1", dot: false, label: "Project, 1 needs you · 1 new", title: "1 needs you · 1 new\nshop: this project’s Pips" });
    const rows = await x.page.evaluate(() => { const root = document.getElementById("pips-host").shadowRoot;
      return [...root.querySelectorAll("[data-job]")].map((row) => { const item = row.closest(".pip-row-item") || row;
        return [row.querySelector("strong").textContent, item.querySelector(".pip-row-marks-live .pip-row-count, .pip-row-marks:not(.pip-row-room) .pip-row-count")?.textContent ?? null,
          !!item.querySelector("[data-pip-read] .pip-new-dot")]; }); });
    assert.deepEqual(rows, [["Mail watch", "1", true], ["Garden notes", null, true]]);
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

test("with something new and nothing waiting a tab has only a dot, with its count in words; an older DGC never gets a number", async (t) => {
  if (skipOrFail(t)) return;
  const fresh = STATE(); fresh.list[P] = [mail, notes]; fresh.unread[P] = [mailUnread(2, "Two new mails from OKX.", M2), notesUnread];
  for (const [state, why] of [[fresh, "nothing waits"], [{ ...fresh, noAttention: true }, "a DGC with no Needs attention"]]) {
    const x = await openHome({ state });
    try {
      await x.page.waitForSelector('#home-hub [data-hub-act="read"]');
      assert.equal(await x.head(), "Pips · 4 new", why);
      assert.equal(await x.page.locator('#home-hub .dgc-hub-card[data-group="needs"]').count(), 0, why);
      await openPipsPage(x, "personal");
      await x.page.waitForFunction(() => document.getElementById("pips-host").shadowRoot.querySelector(".pip-tab-new"));
      const [personal, project] = await tabs(x);
      assert.deepEqual(personal, { count: null, dot: true, label: "Personal, 3 new", title: "3 new\nYour Pips: the same in every folder" }, why);
      assert.deepEqual(project, { count: null, dot: true, label: "Project, 1 new", title: "1 new\nshop: this project’s Pips" }, why);
      assert.equal(await attentionCount(x), null, `${why}: no Needs attention number either`);
      assert.deepEqual(x.errors, []);
    } finally { await x.close(); }
  }
});

test("on the Pips page a dot sits where a number's centre sits, in dark and light at 300px; Home's Clear leaves what needs you", async (t) => {
  if (skipOrFail(t)) return;
  for (const theme of ["dark-modern", "light-modern"]) {
    const x = await openHome({ state: waits(STATE()), width: 300, theme });
    try {
      await x.page.waitForSelector('#home-hub .dgc-hub-card[data-group="needs"]', { state: "attached" });
      // The Pips page: one column for both, though its dot is a button over the row's end and its number the row's own.
      await openPipsPage(x, "personal");
      await x.page.waitForSelector("#pips-host >> [data-pip-read]");
      const page_ = await x.page.evaluate(() => { const root = document.getElementById("pips-host").shadowRoot, b = (e) => e.getBoundingClientRect();
        const item = (name) => [...root.querySelectorAll("[data-job]")].find((r) => r.querySelector("strong").textContent === name).closest(".pip-row-item");
        const n = item("Mail watch").querySelector(".pip-row-marks-live .pip-row-count"), d = item("Garden notes").querySelector(".pip-new-dot"), md = item("Mail watch").querySelector(".pip-new-dot");
        return { numberMid: (b(n).left + b(n).right) / 2, dotMid: (b(d).left + b(d).right) / 2, bothDotRight: b(md).right, numberLeft: b(n).left, target: b(d.parentElement).width }; });
      assert.ok(Math.abs(page_.dotMid - page_.numberMid) < 0.5, `on the Pips page too (${theme}): ${JSON.stringify(page_)}`);
      assert.equal(page_.target, 24, "a dot's target is 24px wide");
      assert.ok(Math.abs(page_.numberLeft - page_.bothDotRight - 6) < 0.5, `beside a number, the dot keeps 6px clear of it on the Pips page too (${theme}): ${JSON.stringify(page_)}`);
      await x.page.click("#side-tab-home"); await x.page.waitForSelector("#home-hub .dgc-hub-clear", { state: "visible" });
      await x.page.click("#home-hub .dgc-hub-clear");
      await x.page.waitForFunction(() => !document.querySelector('#home-hub [data-hub-act="read"]'));
      assert.equal(await x.head(), "Pips · 3 need you", `what waits stays; what's new clears (${theme})`);
      assert.deepEqual((await x.cards()).map(([name, group, , chips]) => [name, group, chips]), [["Mail watch", "needs", ["Handoff", "Sort the bills."]], ["Billing audit", "needs", []], ["New Pip", "needs", ["Watch my bills."]]]);
      assert.deepEqual(x.errors, []);
    } finally { await x.close(); }
  }
});

// "New" means not seen (13 Nov, after midnight): a Pip's chat on screen reads what it shows only while the window has
// the focus. The host says so with the view's visibility (pipsVisibility { visible, focused }).
test("a Pip's chat in front of a window that is not focused reads nothing; when the focus is back, it reads what it shows", async (t) => {
  if (skipOrFail(t)) return;
  const x = await openHome({});
  try {
    const say = (data) => x.page.evaluate((d) => window.dispatchEvent(new MessageEvent("message", { data: d })), data);
    await say({ type: "pipsVisibility", visible: true, focused: false });
    await openPipsPage(x, "personal");
    await x.page.evaluate(() => { window.__posted.length = 0; });
    await x.page.click(`[data-job="${MAIL}"]`);
    await x.page.waitForSelector("#pips-host .conversation-log, .conversation-log", { state: "attached" }).catch(() => {});
    await x.page.waitForTimeout(700);
    assert.deepEqual(await x.requests("mark_pip_read"), [], "nobody is looking at this window: what the chat shows is not read");
    await say({ type: "pipsVisibility", visible: true, focused: true });
    await x.page.waitForFunction(() => window.__posted.some((m) => m.type === "pipsRequest" && m.request.type === "mark_pip_read"), null, { timeout: 5000 });
    assert.deepEqual((await x.requests("mark_pip_read")).map(({ request_id, ...r }) => r), [{ type: "mark_pip_read", pip_id: MAIL, message_id: M2 }], "the user is back: read up to what the chat shows");
    assert.deepEqual(x.errors, []);
  } finally { await x.close(); }
});

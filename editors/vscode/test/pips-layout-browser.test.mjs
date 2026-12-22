// Pips settings and a reply's details, laid out in real Chromium at side-bar widths. A user's screenshot
// (2026-10-17): in Pips settings -> Apps, "How many Pips you can have" broke one letter per line, because the
// page-wide input rule gave the number box width:100% and it claimed the whole row. The visual pass then found a
// reply's "Response details" opening inside the row of small buttons, a few pixels wide. jsdom has no layout, so
// pips-many.test.mjs passed over both; these render the real client and its CSS.
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { build } from "esbuild";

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
before(async () => {
  if (!chromium) return;
  try { browser = await chromium.launch({ args: ["--headless=new", "--no-sandbox"] }); } catch { browser = null; }
});
after(async () => { await browser?.close(); });

const bundled = await build({ entryPoints: [new URL("../src/pipsClient.js", import.meta.url).pathname], bundle: true, write: false,
  format: "iife", outdir: "out", platform: "browser", loader: { ".png": "dataurl", ".svg": "dataurl", ".webp": "dataurl" } });
const js = bundled.outputFiles.find((f) => f.path.endsWith(".js")).text;
const css = bundled.outputFiles.filter((f) => f.path.endsWith(".css")).map((f) => f.text).join("\n");
const PIP = "pip_" + "g".repeat(32);
const hostFor = (opts = {}) => `(${function (PIP, opts) {
  const PW = "ws_" + "p".repeat(32);
  const types = ["core", "scout", "lens", "patch", "rook", "pulse", "lock", "quill"].map((id, character_index) => ({ id, character_index, name: id, role: id,
    description: "Reads", available: true, unavailable_reason: null, default_name: id, default_goal: "Help",
    engine: id === "patch" ? "patch" : id === "pulse" ? "test" : id === "quill" ? "documentation_draft" : "source_audit" }));
  const pip = { id: PIP, workspace_id: PW, pip_type: "core", name: "Core", goal: "Help with what I ask in this chat.", source_policy: { mode: "personal" },
    source_ref: "HEAD", status: opts.archived ? "archived" : "active", current_version: 1, lifecycle_revision: opts.archived ? 1 : 0, policy: "read_only", trigger: "manual", schedule: null,
    proposals: [], pending_review_count: 0, created_at: "2026-10-17T09:00:00Z", updated_at: "2026-10-17T09:00:00Z" };
  const controls = { version: 1, mode: "read_only", options: { context_size: 8192, thinking: "off" }, options_source: "last_message",
    inherited_context_size: 1048576, effective_context_size: 8192, context_min: 2048, context_max: 32768,
    thinking_levels: ["off", "low", "medium", "high", "xhigh"], reasoning_control: "provider_dependent", reasoning_note: "n", context_note: "n" };
  const reply = { id: "a1", pip_id: PIP, workspace_id: PW, role: "assistant",
    text: opts.long ? Array.from({ length: 30 }, (_, i) => `Point ${i + 1}: something worth knowing about your week.`).join("\n\n") : "Here is what I found about your week.",
    run_id: "run_" + "5".repeat(32), status: "succeeded", model: "deepseek-v4.1-flash:cloud", created_at: "2026-10-17T09:00:00.000Z" };
  const answers = {
    list_workspaces: () => ({ workspaces: [{ id: PW, name: "Personal", kind: "personal" }], current_workspace_id: PW }),
    list_pip_types: () => ({ types }), list_pip_setups: () => ({ setups: [] }), list_pip_starters: () => ({ starters: [] }),
    list_pips: () => ({ pips: [pip], total: 1, next_offset: null }),
    get_pip_runner: () => ({ runner: { runner_id: "r", status: "running", online: true, paused: false, counts: { queued: 0, running: 0, cancelling: 0 } } }),
    get_workspace_context: () => ({ context: { workspace_id: PW, revision: 0, entries: [] } }),
    list_pip_models: () => ({ default_model: "m", models: [], connection: "configured" }),
    list_pip_messages: () => ({ pip_id: PIP, workspace_id: PW, messages: opts.prompt ? [{ id: "u1", pip_id: PIP, workspace_id: PW, role: "user",
      text: "How was my week?", run_id: reply.run_id, status: "succeeded", model: reply.model, created_at: "2026-10-17T08:59:30.000Z" }, reply] : [reply],
      next_before_id: null, active_run: null,
      history_context_omitted_count: 0, chat_controls: controls }),
    list_pip_apps: () => ({ apps: [] }),
    get_pips_limit: () => ({ max_pips: 100, default: 100, maximum: 100000 }),
    get_pip: () => ({ pip }), list_pip_runs: () => ({ runs: [] }),
  };
  window.acquireVsCodeApi = () => ({ getState: () => undefined, setState() {}, postMessage(m) {
    const make = m?.type === "pipsRequest" && answers[m.request.type];
    if (make) setTimeout(() => window.postMessage({ type: "pipsReply", id: m.id, ok: true, result: make() }, "*"), 1);
  } });
  setTimeout(() => window.postMessage({ type: "pipsConnection", apiVersion: opts.archived ? 68 : 44, generation: 1, connected: true, supported: true, enabled: true }, "*"), 5);
}})(${JSON.stringify(PIP)}, ${JSON.stringify(opts)});`;
const vscodeTheme = ':root{--vscode-editor-background:#181818;--vscode-foreground:#e2e2e2;--vscode-descriptionForeground:#a3a3a3;--vscode-input-background:#242424;--vscode-input-foreground:#e2e2e2;--vscode-panel-border:#363636;--vscode-focusBorder:#7c5cff;--vscode-button-secondaryBackground:#303030;--vscode-button-secondaryForeground:#e2e2e2}';
const pageFor = (opts) => `<!DOCTYPE html><html><head><meta charset="utf-8"><style>${vscodeTheme}${css}</style></head><body><main id="app"></main><div id="review-root"></div>`
  + `<script>${hostFor(opts)}</script><script>${js.replace(/<\/script/g, "<\\/script")}</script></body></html>`;

async function open(width, opts = {}) {
  const html = pageFor(opts);
  const context = await browser.newContext({ viewport: { width, height: opts.height || 800 }, reducedMotion: "reduce" });
  const p = await context.newPage();
  await p.route("https://pips.test/**", (r) => r.fulfill({ body: html, contentType: "text/html" }));
  await p.goto("https://pips.test/view");
  if (opts.archived) { await p.waitForSelector('#show-archived'); await p.click('#show-archived'); }
  await p.waitForSelector(`[data-job="${PIP}"]`);
  return { p, close: () => context.close() };
}
// An archived Pip's page and its Settings (his screenshot, 30 Nov): the purpose, a native disclosure triangle, Restore…
// and the delete line sat flush on the card's left edge while "Archived. Restore it to use it." was indented, and the
// purpose ran into the right edge. Now one group of rows: every line starts on one left edge inside the card's padding,
// nothing reaches its right edge, no native triangle.
for (const width of [280, 320, 600]) {
  test(`an archived Pip's page and Settings keep one left edge inside the card at ${width}px`, async t => {
    if (skipOrFail(t)) return;
    const { p, close } = await open(width, { archived: true });
    try {
      await p.click(`[data-job="${PIP}"]`);
      // Its Settings tab: the Pip page (a Pip with a page, API 43) or the older Settings sections, both archivedMarkup.
      await p.click('details[data-details="pip-menu"] > summary');
      await p.click('[data-tab="job"]');
      for (const view of [await p.evaluate(() => document.querySelector(".pip-page-body, .pip-page") ? "page" : "settings")]) {
        await p.waitForSelector(".pip-archived:visible");
        const m = await p.evaluate(() => {
          const page = [...document.querySelectorAll(".pip-archived")].find((n) => n.offsetParent);
          const card = page.querySelector(".pip-page-group").getBoundingClientRect();
          const lines = [...page.querySelectorAll(".row-words > strong, .row-words > small")].map((n) => {
            const range = document.createRange(); range.selectNodeContents(n);
            const r = range.getClientRects()[0]; return { text: n.textContent.slice(0, 24), left: r.left, right: Math.max(...[...range.getClientRects()].map((x) => x.right)) };
          });
          const buttons = [...page.querySelectorAll("button:not(.info-tip):not([aria-describedby])")].filter((b) => b.id).map((b) => {
            const r = b.getBoundingClientRect();
            return { id: b.id, left: r.left, right: r.right, color: getComputedStyle(b).color, cut: b.scrollWidth > b.clientWidth + 0.5 };
          });
          const plain = getComputedStyle(page.querySelector("#restore-pip")).color;
          return { card: { left: card.left, right: card.right }, lines, buttons, plain, details: page.querySelectorAll("details").length,
                   scroll: document.documentElement.scrollWidth - innerWidth };
        });
        const lefts = m.lines.map((l) => l.left);
        assert.ok(Math.max(...lefts) - Math.min(...lefts) <= 1, `${view} ${width}px: every line on one left edge (${JSON.stringify(m.lines)})`);
        assert.ok(Math.min(...lefts) - m.card.left >= 10, `${view} ${width}px: inside the card's padding, not on its edge`);
        for (const line of m.lines) assert.ok(line.right <= m.card.right - 10, `${view} ${width}px: "${line.text}" stays off the right edge`);
        for (const b of m.buttons) {
          assert.ok(b.left >= m.card.left + 10 && b.right <= m.card.right - 10, `${view} ${width}px: ${b.id} inside the card`);
          assert.equal(b.cut, false, `${view} ${width}px: ${b.id}'s words fit its button (the first try read "Delete perm…")`);
        }
        assert.equal(m.details, 0, "no native disclosure triangle");
        assert.ok(m.scroll <= 0, "no sideways scroll");
        const del = m.buttons.find((b) => b.id === "delete-archived-pip");
        assert.ok(del && del.color !== m.plain, "Delete permanently reads as the danger action, in the error colour");
        if (process.env.DGC_SHOTS) await p.screenshot({ path: `${process.env.DGC_SHOTS}/pip-archived-${view}-${width}.png` });
      }
    } finally { await close(); }
  });
}

for (const width of [320, 600]) {
  test(`archived Pip permanent deletion review fits at ${width}px`, async t => {
    if (skipOrFail(t)) return;
    const { p, close } = await open(width, { archived: true });
    try {
      await p.click(`[data-job="${PIP}"]`);
      await p.click('details[data-details="pip-menu"] > summary');
      await p.click('[data-tab="job"]');
      await p.locator('#delete-archived-pip:visible').click();
      await p.waitForSelector('#deletePipName');
      const review = await p.evaluate(() => {
        const box = document.querySelector('.dialog').getBoundingClientRect();
        const field = document.querySelector('#deletePipName').getBoundingClientRect();
        return { dialog: [box.left, box.right], field: [field.left, field.right], vw: innerWidth };
      });
      assert.ok(review.dialog[0] >= -1 && review.dialog[1] <= width + 1);
      assert.ok(review.field[0] >= review.dialog[0] && review.field[1] <= review.dialog[1]);
      if (process.env.DGC_SHOTS) await p.screenshot({ path: `${process.env.DGC_SHOTS}/pip-delete-${width}.png` });
    } finally { await close(); }
  });
}
// Lines a text node takes, and their average width: crushed text is many narrow lines.
const lines = (p, selector) => p.evaluate((sel) => {
  const el = document.querySelector(sel); const node = [...el.childNodes].find((n) => n.nodeType === 3 && n.textContent.trim());
  const range = document.createRange(); range.selectNodeContents(node);
  const rects = [...range.getClientRects()].filter((r) => r.width > 0.5);
  return { count: rects.length, width: Math.round(rects.reduce((a, r) => a + r.width, 0) / rects.length) };
}, selector);

for (const width of [260, 320, 480]) {
  test(`Pips settings -> Apps keeps every row's words readable at ${width}px`, async (t) => {
    if (skipOrFail(t)) return;
    const { p, close } = await open(width);
    try {
      await p.click("#pips-settings-open");
      await p.click('[data-pips-settings="apps"]');
      await p.waitForSelector("#pips-limit-form #pipsMax");
      const title = await lines(p, "#pips-limit-form .row-words strong");
      assert.ok(title.count <= 2, `"How many Pips you can have" takes ${title.count} lines (${title.width}px each)`);
      const rows = await p.$$eval(".pip-page-row.static", (els) => els.filter((e) => e.offsetWidth).map((e) => {
        const words = e.querySelector(".row-words");
        return { row: Math.round(e.getBoundingClientRect().width), words: words ? Math.round(words.getBoundingClientRect().width) : null, text: e.textContent.trim().slice(0, 30) };
      }));
      assert.ok(rows.length >= 2, "the Accounts, Skills and limit rows render");
      for (const r of rows) if (r.words !== null) assert.ok(r.words >= Math.min(170, r.row - 40), `"${r.text}": words get ${r.words}px of a ${r.row}px row`);
      const box = await p.$eval("#pipsMax", (el) => el.getBoundingClientRect().width);
      assert.ok(box <= 120, `the number box is ${box}px wide`);
    } finally { await close(); }
  });
}

test("a reply's details open to a whole row, not a few pixels beside its buttons", async (t) => {
  if (skipOrFail(t)) return;
  const { p, close } = await open(300);
  try {
    await p.click(`[data-job="${PIP}"]`);
    await p.waitForSelector("details.message-details > summary", { state: "attached" });
    await p.evaluate(() => { document.querySelector("details.message-details").open = true; });
    const widths = await p.evaluate(() => {
      const w = (sel) => Math.round(document.querySelector(sel).getBoundingClientRect().width);
      return { message: w("article.pip-message.assistant"), panel: w(".message-provenance"), list: w(".message-provenance dl") };
    });
    assert.ok(widths.panel >= 160, `the details panel is ${widths.panel}px wide in a ${widths.message}px message`);
    assert.ok(widths.list >= 140, `its Saved/Model/Status list is ${widths.list}px wide`);
  } finally { await close(); }
});

test("in the chat, each message's time shows without the pointer while the buttons beside it wait for it", async (t) => {
  if (skipOrFail(t)) return;
  const { p, close } = await open(320, { prompt: true });
  try {
    await p.click(`[data-job="${PIP}"]`);
    await p.waitForSelector("article.pip-message.user time.msg-time");
    await p.mouse.move(0, 0);
    const look = (who) => p.evaluate((who) => {
      const n = document.querySelector(`article.pip-message.${who} .response-actions > time.msg-time`);
      const opacity = (el) => { let o = 1; for (let e = el; e; e = e.parentElement) o *= Number(getComputedStyle(e).opacity); return o; };
      return { when: n.getAttribute("datetime"), opacity: opacity(n), buttons: Math.max(0, ...[...n.parentElement.querySelectorAll("button, summary")].map(opacity)),
               simple: !!n.closest(".simple-pips"), right: Math.round(n.getBoundingClientRect().right), edge: Math.round(n.closest("article").getBoundingClientRect().right) };
    }, who);
    const mine = await look("user"), reply = await look("assistant");
    assert.ok(mine.simple, "the chat a personal Pip opens in");
    assert.equal(mine.when, "2026-10-17T08:59:30.000Z");
    assert.equal(reply.when, "2026-10-17T09:00:00.000Z");
    assert.equal(mine.opacity, 1, "your message's time");
    assert.equal(reply.opacity, 1, "the reply's time");
    assert.equal(mine.buttons, 0, "the buttons wait for the pointer");
    assert.ok(mine.edge - mine.right <= 6, `your time sits at the message's right edge (${mine.right} of ${mine.edge})`);
    await p.hover("article.pip-message.user .bubble");
    await p.waitForTimeout(300);                             // their .12s fade
    assert.equal((await look("user")).buttons, 1, "pointed at, they come back");
  } finally { await close(); }
});

test("a reply's details opened at the bottom of the conversation come into view", async (t) => {
  if (skipOrFail(t)) return;
  const { p, close } = await open(320, { prompt: true, long: true });   // a long reply: its buttons end the conversation
  try {
    await p.click(`[data-job="${PIP}"]`);
    await p.waitForSelector("article.pip-message.assistant details.message-details > summary");
    await p.evaluate(() => { const log = document.querySelector(".conversation-log"); log.scrollTop = 0; });
    await p.click("article.pip-message.assistant details.message-details > summary");
    await p.waitForTimeout(150);
    const fit = await p.evaluate(() => {
      const log = document.querySelector(".conversation-log").getBoundingClientRect();
      const panel = document.querySelector("article.pip-message.assistant .message-provenance").getBoundingClientRect();
      return { logBottom: Math.round(log.bottom), panelBottom: Math.round(panel.bottom), logHeight: Math.round(log.height) };
    });
    assert.ok(fit.logHeight > 0);
    assert.ok(fit.panelBottom <= fit.logBottom + 1, `the panel ends at ${fit.panelBottom}, the conversation at ${fit.logBottom}`);
  } finally { await close(); }
});

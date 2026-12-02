// ChatDGC's screen (media/chatdgc.js) and the home's Chat list (media/main.js), in real Chromium. The page is
// the document src/chatdgc.ts serves, with its stylesheets inlined; what it posts is what the extension host
// would receive. Everything a person or a model wrote must arrive as text or inert Markdown, never markup.
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";
import { THEMES, panelHtml } from "./support/options-scene.mjs";
import { readStylesheet } from "./support/stylesheet.mjs";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
let chromium;
try { ({ chromium } = await import("@playwright/test")); } catch { chromium = null; }
let browser;
const skipReason = () => (!chromium ? "playwright is not installed (npm ci at the repository root)" : !browser ? "Chromium could not start" : "");
const skipOrFail = (t) => {
  if (!skipReason()) return false;
  if (process.env.DGC_REQUIRE_CHROMIUM === "1") assert.fail(`DGC_REQUIRE_CHROMIUM=1: ${skipReason()}`);
  t.skip(skipReason());
  return true;
};
before(async () => {
  if (!chromium) return;
  try { browser = await chromium.launch({ args: ["--headless=new", "--no-sandbox", "--force-color-profile=srgb"] }); } catch { browser = null; }
});
after(async () => { await browser?.close(); });

const ID = `chat_${"a".repeat(32)}`;
const M = (n) => `msg_${String(n).repeat(32).slice(0, 32)}`;
let cached;
function screenHtml() {
  if (cached) return cached;
  const source = readFileSync(join(root, "src/chatdgc.ts"), "utf8");
  const doc = source.match(/return `(<!doctype html>[\s\S]*?<\/html>)`;/)[1]
    .replace(/<link [^>]*>/g, "").replace(/<script [^>]*><\/script>/g, "").replace(/\$\{[^}]*\}/g, "")
    .replace("font-src ;", "font-src data:;");     // the icon font is inlined here; the webview loads it from the extension
  const codicon = readFileSync(join(root, "media/codicon.css"), "utf8").replace(/url\([^)]*codicon\.ttf[^)]*\)/,
    `url("data:font/ttf;base64,${readFileSync(join(root, "media/codicon.ttf")).toString("base64")}")`);
  const css = readStylesheet(join(root, "media/main.css")).replace(/@import[^;]*;/, "");
  const own = readFileSync(join(root, "media/mentions.css"), "utf8") + readFileSync(join(root, "media/trace.css"), "utf8") + readFileSync(join(root, "media/chatdgc.css"), "utf8") + readFileSync(join(root, "media/voicebar.css"), "utf8");
  // The page's own scripts, in the order chatdgc.ts loads them: a list kept here by hand misses the next one added.
  const scripts = [...source.match(/return `(<!doctype html>[\s\S]*?<\/html>)`;/)[1].matchAll(/asset\("media\/((?:shared\/)?[\w-]+\.js)"\)/g)].map((m) => m[1]);
  assert.equal(scripts.at(-1), "chatdgc.js");
  const js = scripts.map((f) => readFileSync(join(root, "media", f), "utf8")).join("\n");
  const markdownJs = buildSync({ entryPoints: [join(root, "src/markdown.ts")], bundle: true, format: "iife",
    globalName: "DgcMarkdown", write: false, platform: "browser" }).outputFiles[0].text;
  cached = { html: doc.replace("</head>", `<style>${codicon}</style><style>${css}</style><style>${own}</style></head>`), js, markdownJs };
  return cached;
}

async function openScreen({ width = 900, height = 700, theme = "dark-modern", state, reducedMotion = false, font = "system-ui, sans-serif" } = {}) {
  const { html, js, markdownJs } = screenHtml();
  const page = await browser.newPage({ viewport: { width, height }, reducedMotion: reducedMotion ? "reduce" : "no-preference" });
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.setContent(html, { waitUntil: "load" });
  await page.addStyleTag({ content: `:root { --vscode-font-family: ${font}; --vscode-editor-font-family: ui-monospace, monospace; ${THEMES[theme]} }` });
  await page.evaluate((t) => document.body.classList.add(t.startsWith("light") ? "vscode-light" : "vscode-dark"), theme);
  await page.evaluate(([code, md, saved]) => {
    window.__posted = []; window.__state = saved;
    window.acquireVsCodeApi = () => ({ postMessage: (m) => window.__posted.push(m), getState: () => window.__state, setState(s) { window.__state = s; } });
    eval(md + "\nglobalThis.DgcMarkdown = DgcMarkdown;");
    eval(code);
  }, [js, markdownJs, state]);
  const send = (data) => page.evaluate((d) => window.dispatchEvent(new MessageEvent("message", { data: d })), data);
  const posted = (type) => page.evaluate((t) => window.__posted.filter((m) => !t || m.type === t), type);
  const frame = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  return { page, send, posted, frame, errors };
}
const shown = (page, selector) => page.evaluate((s) => { const n = document.querySelector(s); return !!n && n.checkVisibility(); }, selector);
const conversation = (extra = {}) => ({ id: ID, title: "New chat", model: null, thinking: null, pinned: false, archived: false, temporary: false, ...extra });

test("Trace: the word beside a reply's icons, only when it recorded its steps, and the same dialog as Work", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const at = "2026-11-06T10:00:00.000Z";
    const trace = { v: 1, ms: 3000, steps: [
      { kind: "model", label: "model.response", start: 0, end: 1200, tokens: 13537 },
      { kind: "tool", label: "aave.get_markets", detail: "Card", start: 1200, end: 1500 },
      { kind: "tool", label: "web_search", detail: "kings", hits: 3, start: 1500, end: 1800, error: true },
      { kind: "model", label: "model.response", start: 1800, end: 3000, tokens: 13596 }] };
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Old", created_at: at },
      { id: M(2), role: "assistant", text: "An old reply.", created_at: at, finish: "stop", model: "m" },
      { id: M(3), role: "user", text: "New", created_at: at },
      { id: M(4), role: "assistant", text: "A new reply.", created_at: at, finish: "stop", model: "deepseek", trace }] });
    assert.equal(await s.page.locator(`.cd-assistant[data-id="${M(2)}"] .cd-trace`).count(), 0, "an old chat's reply shows no Trace");
    const word = s.page.locator(`.cd-assistant[data-id="${M(4)}"] .cd-actions .cd-trace`);
    assert.equal(await word.textContent(), "Trace");
    const row = await s.page.evaluate((id) => [...document.querySelector(`.cd-assistant[data-id="${id}"] .cd-actions`).children].map((n) => n.className.split(" ")[0] + (n.classList.contains("cd-trace") ? ":trace" : "")), M(4));
    assert.equal(row.at(-2), "cd-action:trace", "after the icons, before the model's name");
    assert.equal(row.at(-1), "cd-meta");
    const copy = await s.page.locator(`.cd-assistant[data-id="${M(4)}"] .cd-actions [aria-label="Copy"]`).boundingBox(), box = await word.boundingBox();
    assert.equal(box.height, copy.height, "as tall as the icons beside it");
    assert.equal(box.y, copy.y, "on their line");
    await word.click();
    const dialog = s.page.locator("body > .dgc-trace-backdrop .dgc-trace-dialog");
    assert.equal(await dialog.locator(".dgc-trace-head strong").textContent(), "msg_444444");
    assert.equal(await dialog.locator(".dgc-trace-model").textContent(), "deepseek · 4 spans");
    assert.deepEqual(await dialog.locator(".dgc-trace-row .dgc-trace-meta span:first-child").allTextContents(), ["13,537 tk", "Card", "Failed", "13,596 tk"]);
    assert.equal(await dialog.locator(".dgc-trace-scrub").getAttribute("max"), "3000");
    await s.page.keyboard.press("Escape");
    assert.equal(await dialog.count(), 0);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a new chat: the question and the box together, and a message goes out with its model and thinking", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    assert.deepEqual((await s.posted()).map((m) => m.type), ["ready"], "it asks for its chat as it loads");
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "models", ids: ["qwen3:32b", "deepseek-v4.1-flash:cloud"], current: "deepseek-v4.1-flash:cloud" });
    assert.equal(await shown(s.page, "#cd-empty"), true);
    assert.equal(await s.page.evaluate(() => document.body.classList.contains("cd-blank")), true);
    const box = await s.page.locator("#cd-box").boundingBox(), vh = 700;
    assert.ok(box.y > vh * 0.25 && box.y < vh * 0.7, `the box sits near the middle, not the bottom (y=${box.y})`);
    assert.equal(await s.page.locator("#cd-send").isDisabled(), true, "nothing to send yet");
    assert.equal(await s.page.locator("#cd-model").inputValue(), "deepseek-v4.1-flash:cloud", "your model by default");
    assert.equal(await shown(s.page, "#cd-menu"), false, "nothing to rename until it has a message");
    // As main DGC: one button for the model and its thinking, opening the model picker (the models, Thinking under them).
    await s.page.locator("#cd-model-pill").click();
    await s.page.locator(".dgc-mp-row", { hasText: "qwen3:32b" }).click();
    assert.equal(await s.page.locator(".dgc-mp-layer").count(), 0, "choosing a model closes the picker");
    await s.page.locator("#cd-model-pill").click();
    await s.page.locator(".dgc-mp-think .dgc-mp-effort").focus();
    for (let i = 0; i < 3; i++) await s.page.keyboard.press("ArrowRight");
    await s.page.keyboard.press("Escape");
    await s.page.locator("#cd-input").fill("What's the capital of France?");
    await s.page.keyboard.press("Enter");
    assert.deepEqual(await s.posted("send"), [{ type: "send", text: "What's the capital of France?", model: "qwen3:32b", thinking: "high",
                                                search: "auto", study: false }], "web search is auto unless you choose");
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), "");
    assert.equal(await shown(s.page, "#cd-stop"), true, "Stop while it answers");
    assert.equal(await shown(s.page, "#cd-send"), false);
    await s.page.locator("#cd-input").fill("second");
    await s.page.keyboard.press("Enter");
    assert.equal((await s.posted("send")).length, 1, "no second send while one runs");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a new ChatDGC chat uses the saved provider default and changes providers without moving Thinking", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  const nativeId = `provider_${"a".repeat(32)}`;
  const codex = "subscription:codex";
  const native = `provider:${nativeId}:deepseek-v4.1-flash:cloud`;
  const profiles = [{ id: "subscription_codex", name: "Codex", kind: "subscription", engine: "codex", model: "", mark: "openai", badge: "cli" },
                    { id: nativeId, name: "Ollama", kind: "native", model: "deepseek-v4.1-flash:cloud", mark: "ollama", badge: "" }];
  try {
    await s.send({ type: "opened", conversation: conversation({ model: "old-direct-model" }), messages: [], earlier: 0, busy: false });
    await s.send({ type: "models", profiles, defaultId: "subscription_codex", providerId: "subscription_codex",
                   current: codex, ids: ["", "gpt-5.6-sol"] });
    assert.equal(await s.page.locator("#cd-model").inputValue(), codex, "the saved default wins for an empty chat");
    await s.page.locator("#cd-model-pill").click();
    const picker = s.page.locator(".dgc-mp");
    assert.deepEqual(await picker.locator(".dgc-mp-conn").evaluateAll((all) => all.map((b) => [b.title, b.querySelector(".dgc-mp-mark").dataset.mark, b.getAttribute("aria-selected")])),
      [["Codex · your subscription", "openai", "true"], ["Ollama", "ollama", "false"]], "the rail: the saved connections, the one in use shown");
    assert.deepEqual(await picker.locator(".dgc-mp-list .dgc-mp-name").allInnerTexts(), ["CLI default", "gpt-5.6-sol"]);
    assert.deepEqual(await picker.locator('.dgc-mp-row[aria-selected="true"] .dgc-mp-name').allInnerTexts(), ["CLI default"]);
    await picker.evaluate((n) => Promise.all(n.getAnimations().map((a) => a.finished)));   // at rest: it opens over 180 ms
    const before = await picker.locator(".dgc-mp-think .dgc-mp-effort").boundingBox();
    await picker.locator('.dgc-mp-conn[data-rail="' + nativeId + '"]').click();
    assert.deepEqual((await s.posted("models")).at(-1), { type: "models", provider: nativeId });
    await s.send({ type: "models", profiles, defaultId: "subscription_codex", providerId: nativeId,
                   current: codex, ids: ["deepseek-v4.1-flash:cloud", "qwen3:32b"] });
    assert.deepEqual(await picker.locator(".dgc-mp-list .dgc-mp-name").allInnerTexts(), ["qwen3:32b", "deepseek-v4.1-flash:cloud"]);
    assert.deepEqual(await picker.locator(".dgc-mp-sec").allInnerTexts(), ["On this computer", "Cloud"], "Ollama's list in two sections");
    const after = await picker.locator(".dgc-mp-think .dgc-mp-effort").boundingBox();
    assert.ok(Math.abs(before.y - after.y) < 2 && Math.abs(before.height - after.height) < 1, "Thinking stays fixed while the connection and its rows change");
    await picker.locator(".dgc-mp-row", { hasText: "deepseek-v4.1-flash:cloud" }).click();
    assert.equal(await s.page.locator("#cd-model").inputValue(), native);
    assert.equal(await s.page.locator("#cd-model-name").textContent(), "deepseek-v4.1-flash:cloud");
    assert.equal(await s.page.locator(".dgc-mp-layer").count(), 0);
    assert.equal(await s.page.evaluate(() => document.activeElement?.id), "cd-model-pill", "the focus is back on the model button");
    await s.page.locator("#cd-input").fill("Say ready.");
    await s.page.locator("#cd-input").press("Enter");
    assert.equal((await s.posted("send")).at(-1).model, native);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a default that isn't a saved provider stays in ChatDGC's picker as its own connection, shown first", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  const profiles = [{ id: "", name: "Current host · Groq", kind: "native", model: "some-model", mark: "groq", badge: "key" },
                    { id: "subscription_claude", name: "Claude Code", kind: "subscription", engine: "claude", model: "", mark: "anthropic", badge: "cli" }];
  try {
    await s.send({ type: "opened", conversation: conversation({ model: "" }), messages: [], earlier: 0, busy: false });
    await s.send({ type: "models", profiles, current: "some-model", ids: ["some-model", "another-model"] });
    assert.equal(await s.page.locator("#cd-model-name").textContent(), "some-model");
    await s.page.locator("#cd-model-pill").click();
    const picker = s.page.locator(".dgc-mp");
    assert.deepEqual(await picker.locator(".dgc-mp-list .dgc-mp-name").allInnerTexts(), ["some-model", "another-model"], "it opens on what's running");
    assert.deepEqual(await picker.locator(".dgc-mp-conn").evaluateAll((all) => all.map((b) => [b.title, b.getAttribute("aria-selected")])), [["Groq · your key", "true"], ["Claude Code · your subscription", "false"]]);
    assert.equal(await picker.locator(".dgc-mp-conn-name").textContent(), "Groq");
    assert.deepEqual((await s.posted("models")).at(-1), { type: "models", provider: "" }, "its host is asked what it lists now, as it opens");
    // Claude Code's rows, once it says what it has: its nicknames with the version each ran as, then the fixed versions.
    await picker.locator('.dgc-mp-conn[data-rail="subscription_claude"]').click();
    assert.deepEqual((await s.posted("models")).at(-1), { type: "models", provider: "subscription_claude" });
    assert.equal(await picker.locator(".dgc-mp-list").textContent(), "Listing its models…");
    await s.send({ type: "models", profiles, current: "some-model", providerId: "subscription_claude", ids: ["", "fable", "opus", "sonnet", "haiku"],
                   cli: { versions: { opus: "claude-opus-5-5" }, fixed: ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"] } });
    assert.deepEqual(await picker.locator(".dgc-mp-list .dgc-mp-name").allInnerTexts(), ["CLI default", "Fable (newest)", "Opus 5.5", "Sonnet (newest)", "Haiku (newest)", "Fable 5.2", "Opus 5.5", "Sonnet 5.5", "Haiku 5.5"]);
    assert.deepEqual(await picker.locator(".dgc-mp-sec").allInnerTexts(), ["Fixed versions"]);
    await picker.locator('.dgc-mp-row[data-value="subscription:claude:claude-opus-5-5"]').click();
    assert.equal(await s.page.locator("#cd-model").inputValue(), "subscription:claude:claude-opus-5-5", "a fixed version goes out by its full name");
    assert.equal(await s.page.locator("#cd-model-name").textContent(), "Claude Code claude-opus-5-5");
    // Back to the host it started on.
    await s.page.locator("#cd-model-pill").click();
    assert.equal(await picker.locator('.dgc-mp-conn[data-rail="subscription_claude"]').getAttribute("aria-selected"), "true");
    await picker.locator('.dgc-mp-conn[data-rail="host"]').click();
    await picker.locator(".dgc-mp-row", { hasText: "another-model" }).click();
    assert.equal(await s.page.locator("#cd-model").inputValue(), "another-model");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("Escape closes ChatDGC's model picker after looking at another connection redraws it", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  const nativeId = `provider_${"a".repeat(32)}`;
  const profiles = [{ id: "subscription_codex", name: "Codex", kind: "subscription", engine: "codex", model: "" },
                    { id: nativeId, name: "Ollama", kind: "native", model: "deepseek-v4.1-flash:cloud" }];
  try {
    await s.send({ type: "opened", conversation: conversation({ model: "old-direct-model" }), messages: [], earlier: 0, busy: false });
    await s.send({ type: "models", profiles, defaultId: "subscription_codex", providerId: "subscription_codex",
                   current: "subscription:codex", ids: ["", "gpt-5.6-sol"] });
    await s.page.locator("#cd-model-pill").click();
    const picker = s.page.locator(".dgc-mp-layer");
    await picker.locator(`.dgc-mp-conn[data-rail="${nativeId}"]`).click();
    await s.send({ type: "models", profiles, defaultId: "subscription_codex", providerId: nativeId,
                   current: "subscription:codex", ids: ["deepseek-v4.1-flash:cloud"] });
    assert.equal(await picker.locator(".dgc-mp-row").first().isVisible(), true, "the provider's models show");
    await s.page.keyboard.press("Escape");
    assert.equal(await picker.count(), 0, "Escape closes it, wherever the redraw left the focus");
    assert.equal(await s.page.evaluate(() => document.activeElement?.id), "cd-model-pill");
    assert.equal(await s.page.locator("#cd-model").inputValue(), "subscription:codex", "looking at a connection chooses nothing");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("on a subscription the meter has no percentage and its details no setter: one plain line", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  const profiles = [{ id: "subscription_claude", name: "Claude Code", kind: "subscription", engine: "claude", model: "" }];
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "windows", presets: ["8k", "32k"] });
    await s.send({ type: "context", conversation: conversation().id, window: 32768, used: 12000, parts: {}, preset: "32k", source: "estimated", compactable: true });
    await s.send({ type: "models", profiles, defaultId: "subscription_claude", providerId: "subscription_claude", current: "subscription:claude", ids: ["", "opus"] });
    await s.page.locator("#cd-context").waitFor({ state: "visible" });
    assert.equal(await s.page.locator("#cd-context-pct").textContent(), "");
    assert.match(await s.page.locator("#cd-context").getAttribute("title"), /Claude Code manages its own context window/);
    await s.page.locator("#cd-context").click();
    assert.equal(await s.page.locator("#cd-window-size").count(), 0, "no setter");
    assert.match(await s.page.locator("#cd-context-pop").textContent(), /Claude Code manages its own context window, so there is no size to set here/);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("an All models provider offers no empty model: its connection lists what the host offers, once it has", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  const id = `provider_${"b".repeat(32)}`;
  const profiles = [{ id: "subscription_codex", name: "Codex", kind: "subscription", engine: "codex", model: "" },
                    { id, name: "OpenAI", kind: "native", model: "", mark: "openai", badge: "key" }];
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "models", profiles, defaultId: "subscription_codex", providerId: "subscription_codex", current: "subscription:codex", ids: [""] });
    const options = () => s.page.locator("#cd-model option").evaluateAll((all) => all.map((o) => o.value));
    assert.ok(!(await options()).some((v) => /^provider:provider_b+:$/.test(v)), "never provider:<id>: with no model");
    await s.page.locator("#cd-model-pill").click();
    const picker = s.page.locator(".dgc-mp");
    await picker.locator(`.dgc-mp-conn[data-rail="${id}"]`).click();
    assert.match(await picker.locator(".dgc-mp-list").textContent(), /Listing its models/);
    assert.deepEqual((await s.posted("models")).at(-1).provider, id);
    await s.send({ type: "models", profiles, defaultId: "subscription_codex", providerId: id, current: "subscription:codex", ids: ["gpt-a", "gpt-b"] });
    await picker.locator(".dgc-mp-row", { hasText: "gpt-b" }).click();
    assert.equal(await s.page.locator("#cd-model").inputValue(), `provider:${id}:gpt-b`);
    await s.send({ type: "models", profiles, defaultId: "subscription_codex", providerId: id, current: "subscription:codex", ids: [], listError: true });
    // A model its host doesn't list: by name, in the picker.
    await s.page.locator("#cd-model-pill").click();
    await picker.locator('[data-foot="typed"]').click();
    await s.page.keyboard.type("gpt-preview-9");
    await s.page.keyboard.press("Enter");
    assert.equal(await s.page.locator("#cd-model").inputValue(), `provider:${id}:gpt-preview-9`);
    assert.equal(await s.page.locator(".dgc-mp-layer").count(), 0);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("no provider: the pill says so and goes to Settings, and a send stays in the box", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900 });
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "context", window: 32768, limit: 262144, used: 3600, preset: "32k", source: "reported", parts: { conversation: 3600 }, compactable: true });
    assert.equal(await s.page.locator("#cd-context").isVisible(), true);
    await s.send({ type: "models", ids: [], current: "", noProvider: true, profiles: [] });
    await s.page.waitForFunction(() => document.getElementById("cd-model-name")?.textContent === "No provider");
    assert.equal(await s.page.locator("#cd-context").isVisible(), false, "no meter: 11% of a model nobody chose (10-w1-02e)");
    assert.equal(await s.page.locator("#cd-model-pill").isVisible(), true, "it's there, and it claims no model");
    await s.page.locator("#cd-model-pill").click();
    assert.equal((await s.posted("openModels")).length, 1, "to Settings, not a menu of models");
    assert.equal(await s.page.locator("#cd-model-menu").isVisible(), false);
    await s.page.locator("#cd-input").click();
    await s.page.keyboard.type("hello");
    await s.page.keyboard.press("Enter");
    assert.equal((await s.posted("send")).length, 0, "nothing is sent");
    assert.equal(await s.page.locator("#cd-input").inputValue().catch(() => s.page.locator("#cd-input").innerText()), "hello", "what you wrote stays");
    assert.match(await s.page.locator("#cd-notice").innerText(), /^No model provider yet\. Add one to start\. Settings → Models/);
    // The first provider saved: the notice goes, and the same words can go out.
    const native = `provider:provider_${"a".repeat(32)}:deepseek-v4.1-flash:cloud`;
    await s.send({ type: "models", ids: [], current: native, noProvider: false,
                   profiles: [{ id: `provider_${"a".repeat(32)}`, name: "Ollama (local)", kind: "native", model: "deepseek-v4.1-flash:cloud" }] });
    await s.page.waitForFunction(() => document.getElementById("cd-model-name")?.textContent === "deepseek-v4.1-flash:cloud");
    assert.equal(await s.page.locator("#cd-notice").isVisible(), false);
    await s.page.locator("#cd-input").click();
    await s.page.keyboard.press("Enter");
    assert.equal((await s.posted("send")).at(-1).text, "hello");
  } finally { await s.page.close(); }
});

test("with no provider the pill says so at every width, where a real model would give way to its arc", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900 });
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "models", ids: [], current: "", noProvider: true, profiles: [] });
    await s.page.waitForFunction(() => document.getElementById("cd-model-name")?.textContent === "No provider");
    // Every chip a real backend offers, and words in the box so Send shows.
    await s.send({ type: "context", window: 32768, limit: 262144, used: 5200, preset: "32k", source: "reported", parts: { conversation: 5200 }, compactable: true });
    await s.page.evaluate(() => { for (const id of ["cd-folder-wrap", "cd-output-wrap"]) { const n = document.getElementById(id); if (n) n.hidden = false; }
      for (const n of document.querySelectorAll(".cd-output[hidden]")) n.hidden = false; });
    await s.page.locator("#cd-input").fill("hello");
    for (const width of [900, 480, 460, 440, 420, 400, 380, 340, 300, 260]) {
      await s.page.setViewportSize({ width, height: 700 });
      await s.page.waitForTimeout(120);
      const facts = await s.page.evaluate(() => {
        const boxNode = document.getElementById("cd-box"), box = boxNode.getBoundingClientRect();
        const name = document.getElementById("cd-model-name"), named = name.getBoundingClientRect();
        const send = document.getElementById("cd-send").getBoundingClientRect();
        return { box: Math.round(box.width), words: name.innerText, shown: name.clientWidth, full: name.scrollWidth, over: boxNode.scrollWidth - boxNode.clientWidth,
                 sendShown: send.width > 0, inBox: named.right <= box.right && send.right <= box.right + 0.5 && named.left >= box.left };
      });
      assert.equal(facts.words, "No provider", `at ${width}px`);
      assert.ok(facts.shown > 0 && facts.shown >= facts.full, `at ${width}px the words aren't cut: ${JSON.stringify(facts)}`);
      assert.equal(facts.sendShown, true, `at ${width}px: ${JSON.stringify(facts)}`);
      assert.equal(facts.inBox, true, `at ${width}px it stays in the box: ${JSON.stringify(facts)}`);
      assert.ok(facts.over <= 0, `at ${width}px Send doesn't leave the box: ${JSON.stringify(facts)}`);
    }
  } finally { await s.page.close(); }
});

test("the model's name stays readable in a full row: the chips give up their words first", async (t) => {
  if (skipOrFail(t)) return;
  const LONG = "qwen3.6-35b-a3b-instruct-long-name:cloud";
  for (const width of [1300, 1000, 780, 700]) {
    const s = await openScreen({ width, height: 700 });
    try {
      await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
      await s.send({ type: "context", window: 32768, limit: 262144, used: 5200, preset: "32k", source: "reported", parts: { conversation: 5200 }, compactable: true });
      // Every chip a real backend offers: Artifact and Folder come with its capabilities.
      await s.page.evaluate(() => { for (const id of ["cd-folder-wrap", "cd-output-wrap"]) { const n = document.getElementById(id); if (n) n.hidden = false; }
        for (const n of document.querySelectorAll(".cd-output[hidden]")) n.hidden = false; });
      await s.send({ type: "models", ids: [LONG], current: LONG });
      await s.frame(); await s.frame();
      const f = await s.page.evaluate(() => { const n = document.getElementById("cd-model-name"), b = document.getElementById("cd-box"); return { shown: n.clientWidth, full: n.scrollWidth, box: b.getBoundingClientRect().width, over: b.scrollWidth - b.clientWidth }; });
      if (f.box > 420) assert.ok(f.shown >= Math.min(f.full, 110), `${width}: "dee..." again: ${JSON.stringify(f)}`);
      assert.ok(f.over <= 0, `${width}: the box keeps one row: ${JSON.stringify(f)}`);
      assert.deepEqual(s.errors, []);
    } finally { await s.page.close(); }
  }
});

test("the model's name is measured again when the row changes around it, with no change to the box's width", async (t) => {
  if (skipOrFail(t)) return;
  const LONG = "deepseek-v4.1-flash:cloud";
  const s = await openScreen({ width: 760 });
  try {
    await s.send({ type: "opened", conversation: conversation({ model: "" }), messages: [], earlier: 0, busy: false });
    await s.send({ type: "models", ids: [LONG], current: LONG });
    await s.frame(); await s.frame();
    const width = await s.page.evaluate(() => document.getElementById("cd-box").getBoundingClientRect().width);
    // What a window reload does: the row fills in after the first measure, and the box stays as wide as it was.
    await s.page.evaluate(() => { for (const id of ["cd-folder-wrap", "cd-output-wrap"]) { const n = document.getElementById(id); if (n) n.hidden = false; }
      for (const n of document.querySelectorAll(".cd-output[hidden]")) n.hidden = false; });
    await s.page.evaluate(() => { const c = document.getElementById("cd-box").querySelector(".cd-tools, .cd-box-tools") || document.getElementById("cd-attach")?.parentElement;
      const extra = document.createElement("span"); extra.id = "__wide"; extra.style.cssText = "display:inline-block;flex:none;width:260px;height:1px"; c?.prepend(extra); });
    await s.frame(); await s.frame(); await s.frame();
    const f = await s.page.evaluate(() => { const n = document.getElementById("cd-model-name"), b = document.getElementById("cd-box"); return { shown: n.clientWidth, full: n.scrollWidth, box: b.getBoundingClientRect().width, steps: b.className }; });
    assert.equal(f.box, width, "the box didn't change, so only the row can set this off");
    assert.ok(f.shown >= Math.min(f.full, 110) || /fit-|cd-fit/.test(f.steps), `"deepseek-v..." stays: ${JSON.stringify(f)}`);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a failed model request in the notice: plain words, the way to fix it, the raw answer behind Details", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900 });
  const RAW = "The model didn't answer: HTTP 404 from http://localhost:11434/v1/chat/completions: {\"error\":{\"message\":\"model 'qwen3:8b' not found\"}}";
  try {
    await s.send({ type: "error", message: RAW });
    const notice = s.page.locator("#cd-notice");
    await notice.waitFor({ state: "visible" });
    const seen = await notice.innerText();
    assert.match(seen, /^The model qwen3:8b isn't available\. Choose another one, or add a provider\./);
    assert.doesNotMatch(seen, /http|\{|404/, "no URL, JSON or status in the words");
    await notice.locator(".cd-notice-link", { hasText: "Settings" }).click();
    assert.equal((await s.posted("openModels")).length, 1);
    await notice.locator(".cd-notice-link", { hasText: "Details" }).click();
    assert.match(await notice.innerText(), /HTTP 404 from http:/, "one click away");
    await s.send({ type: "error", message: "That chat is open in another window." });
    assert.equal(await notice.innerText(), "That chat is open in another window.", "anything else as it was");
  } finally { await s.page.close(); }
});

test("ChatDGC Shift+Enter continues numbered prompts without sending", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    const input = s.page.locator("#cd-input");
    await input.fill("1. First point");
    await input.press("End");
    await input.press("Shift+Enter");
    assert.equal(await input.evaluate((n) => n.value), "1. First point\n2. ");
    assert.equal((await s.posted("send")).length, 0);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a click opens the thinking while it still thinks, even when a delta redraws the reply between press and release", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "message", message: { id: M(1), role: "user", text: "Plan a week in Goa" } });
    await s.send({ type: "delta", messageId: M(2), thinking: "First the beaches. " });
    await s.frame();
    const box = s.page.locator(".cd-assistant details.cd-thinking"), label = s.page.locator(".cd-thinking-label");
    assert.equal(await box.getAttribute("open"), null, "collapsed while it thinks: a user's default");
    // A press, a streamed delta that redraws the reply, then the release: one click, as a reader makes it mid-stream.
    const at = await label.boundingBox();
    await s.page.mouse.move(at.x + 20, at.y + at.height / 2);
    await s.page.mouse.down();
    await s.send({ type: "delta", messageId: M(2), thinking: "Then the forts. " });
    await s.frame();
    await s.page.mouse.up();
    await s.frame();
    assert.equal(await box.getAttribute("open"), "", "opened by that click");
    for (const piece of ["Then the food. ", "Then the monsoon. "]) { await s.send({ type: "delta", messageId: M(2), thinking: piece }); await s.frame(); }
    assert.equal(await box.getAttribute("open"), "", "and it stays open while the thinking keeps coming");
    assert.equal(await s.page.locator(".cd-thought").textContent(), "First the beaches. Then the forts. Then the food. Then the monsoon. ",
                 "the words kept up all the same");
    await s.send({ type: "delta", messageId: M(2), text: "Day 1: the beaches." });
    await s.frame();
    assert.equal(await box.getAttribute("open"), "", "the answer starting doesn't close what the reader opened");
    await label.focus();
    await s.page.keyboard.press("Enter");
    await s.frame();
    assert.equal(await box.getAttribute("open"), null, "closed again from the keyboard");
    await s.send({ type: "delta", messageId: M(2), text: " Day 2: the forts." });
    await s.frame();
    assert.equal(await box.getAttribute("open"), null, "and the reader's choice holds as the reply streams");
    await label.focus();
    await s.page.keyboard.press("Enter");
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Day 1: the beaches. Day 2: the forts.", thinking: "First the beaches.", finish: "stop" } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame();
    assert.match(await label.textContent(), /^Thought$/);
    assert.equal(await box.getAttribute("open"), "", "opened while it streamed, it stays open once the reply is finished");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("with no click, the thinking is collapsed while it thinks, as the answer streams, once it's finished, and in a chat opened later", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "delta", messageId: M(2), thinking: "Hmm." });
    await s.frame();
    assert.equal(await s.page.locator("details.cd-thinking").getAttribute("open"), null, "collapsed while it thinks");
    assert.equal(await shown(s.page, ".cd-thought"), false, "its words wait behind the label");
    await s.send({ type: "delta", messageId: M(2), text: "Yes." });
    await s.frame();
    assert.equal(await s.page.locator("details.cd-thinking").getAttribute("open"), null, "and as the answer streams");
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Yes.", thinking: "Hmm.", finish: "stop" } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame();
    assert.equal(await s.page.locator("details.cd-thinking").getAttribute("open"), null, "and once it's finished");
    await s.send({ type: "opened", conversation: conversation({ id: `chat_${"b".repeat(32)}` }), earlier: 0, busy: false,
                   messages: [{ id: M(3), role: "user", text: "Hi" }, { id: M(4), role: "assistant", text: "Hello.", thinking: "A greeting.", finish: "stop" }] });
    await s.frame();
    assert.equal(await s.page.locator("details.cd-thinking").getAttribute("open"), null, "a chat opened later shows its thinking collapsed");
    await s.page.locator(".cd-thinking-label").click();
    assert.equal(await s.page.locator("details.cd-thinking").getAttribute("open"), "", "a click opens it");
    assert.equal(await s.page.locator(".cd-thought").textContent(), "A greeting.");
  } finally { await s.page.close(); }
});

// "The 'Thinking' word flickers a lot" (reported 2026-10-18): every streamed part drew the reply again, taking the
// thinking box out of the page and putting it back, so the pointer's hover over the label came and went with each part,
// and the working line's pulse started over with each one. Now nothing a part doesn't change is touched, and the label
// is Work's status line: DGC's slashes lighting in turn, beside words that hold still.
test("while it thinks, streaming preserves the working line and its slow status shimmer", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "message", message: { id: M(1), role: "user", text: "Plan a week in Goa" } });
    await s.send({ type: "activity", messageId: M(2), kind: "searching", text: "goa in december" });
    await s.send({ type: "delta", messageId: M(2), thinking: "First the beaches. " });
    await s.frame();
    const label = s.page.locator(".cd-thinking-label");
    const at = await label.boundingBox();
    await s.page.mouse.move(at.x + 30, at.y + at.height / 2);
    // Watch for the label, the working line or anything holding them leaving the page, part by part.
    await s.page.evaluate(() => {
      window.__label = document.querySelector(".cd-thinking-label"); window.__doing = document.querySelector(".cd-working");
      window.__out = 0;
      new MutationObserver((records) => {
        for (const r of records) for (const n of r.removedNodes) if (n.nodeType === 1 && (n.contains(window.__label) || n.contains(window.__doing))) window.__out++;
      }).observe(document.getElementById("cd-log"), { childList: true, subtree: true });
      for (const n of document.querySelectorAll(".cd-wave .tmark .s1")) n.getAnimations().forEach((a) => { a.id = "first"; });
    });
    const hovered = [];
    for (let i = 0; i < 20; i++) {
      await s.send({ type: "delta", messageId: M(2), thinking: `Part ${i}. ` });
      await s.frame();
      hovered.push(await s.page.evaluate(() => window.__label.matches(":hover")));
    }
    assert.equal(await s.page.evaluate(() => window.__out), 0, "20 parts streamed, and the label and the working line never left the page");
    assert.deepEqual([...new Set(hovered)], [true], "the pointer's hover over the label held through every part (it came and went with each)");
    assert.equal(await s.page.evaluate(() => window.__label.isConnected && document.querySelector(".cd-thinking-label") === window.__label
                                          && document.querySelector(".cd-working") === window.__doing), true, "the same nodes");
    assert.match(await s.page.locator(".cd-thought").textContent(), /^First the beaches\. Part 0\. .*Part 19\. $/, "the words kept up");
    // Work's wave: the three slashes light in turn; the text keeps one slow shimmer.
    const look = await s.page.evaluate(() => [".cd-thinking-label", ".cd-working"].map((sel) => {
      const line = document.querySelector(sel), marks = [...line.querySelectorAll(".cd-wave .tmark path")];
      return { marks: marks.map((p) => getComputedStyle(p).animationName), still: getComputedStyle(line.querySelector(".verb")).animationName,
               duration: getComputedStyle(line.querySelector(".verb")).animationDuration,
               line: getComputedStyle(line).animationName, kept: marks[0].getAnimations().map((a) => a.id), hidden: line.querySelector(".tmark").getAttribute("aria-hidden") };
    }));
    for (const one of look) {
      assert.deepEqual(one.marks, ["dgc-mark1", "dgc-mark2", "dgc-mark3"], "Work's slashes, lit in turn");
      assert.equal(one.still, "dgc-activity-shimmer"); assert.equal(one.duration, "4s");
      assert.equal(one.line, "none", "the whole row does not pulse");
      assert.deepEqual(one.kept, ["first"], "the wave ran on through every part: never started over");
      assert.equal(one.hidden, "true", "the slashes are drawing; the words are what a screen reader says");
    }
    assert.equal(await label.textContent(), "Thinking");
    assert.equal(await s.page.locator(".cd-working").textContent(), "Searching the web for “goa in december”…");
    await s.send({ type: "delta", messageId: M(2), text: "Day 1: the beaches." });
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Day 1: the beaches.", thinking: "First the beaches.", finish: "stop" } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame();
    assert.equal(await label.textContent(), "Thought", "finished: the label is still, with no wave");
    assert.equal(await s.page.locator(".cd-thinking-label .tmark").count(), 0);
    assert.equal(await s.page.locator(".cd-working").count(), 0);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// "I am not able to scroll just the thinking section to read it all" (reported 2026-10-18): each streamed part put a
// new thinking box in the page, its scroll back at the top, and the chat's follow pulled it away as the answer came.
//
// Every scroll here is waited for by its own events, never by a fixed delay: a wheel or a key that scrolls animates,
// and a slower runner is still animating when a fixed delay runs out.
//
// And it runs in DejaVu Sans too, the font GitHub's runner draws system-ui in, where it failed every run: the box's
// lines were 18.6 px, so its end fell between two pixels; Chromium puts scrollTop on a whole pixel, the box's follow
// (scrollTop = scrollHeight) left it a fraction short of its real end, and the wheel there took that fraction and
// stopped, held by the box. Where the box sits on the page decides whether its end falls between pixels, and the font
// decides where it sits. Its lines are whole pixels now, so its end is one wherever it sits.
for (const [font, where] of [["system-ui, sans-serif", ""], ["'DejaVu Sans', system-ui, sans-serif", " (in DejaVu Sans, as on GitHub's runner)"]]) {
test(`an open thinking box scrolls on its own while it streams: wheel and keys, the chat doesn't pull it away, and at its end the wheel goes on to the chat${where}`, async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ height: 640, font });
  // Arm before the act, await after it: a scroller's scrollTop once it has scrolled and come to rest (scrollend), or
  // null when it hasn't moved within the time allowed.
  const armScroll = (selector, ms = 5000) => s.page.evaluate(([selector, ms]) => {
    const n = document.querySelector(selector);
    (window.__scrolled ||= {})[selector] = new Promise((resolve) => {
      let moved = false;
      const onScroll = () => { moved = true; };
      const finish = () => { clearTimeout(timer); n.removeEventListener("scroll", onScroll); n.removeEventListener("scrollend", onEnd); resolve(moved ? n.scrollTop : null); };
      const onEnd = () => { if (moved) finish(); };
      const timer = setTimeout(finish, ms);
      n.addEventListener("scroll", onScroll); n.addEventListener("scrollend", onEnd);
    });
  }, [selector, ms]);
  const scrolled = (selector) => s.page.evaluate((selector) => window.__scrolled[selector], selector);
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "message", message: { id: M(1), role: "user", text: "Plan a week in Goa" } });
    await s.send({ type: "delta", messageId: M(2), thinking: "Line 0: where to start.\n" });
    await s.frame();
    await s.page.locator(".cd-thinking-label").click();
    const words = s.page.locator(".cd-thought");
    const part = async (i, kind = "thinking") => {
      await s.send({ type: "delta", messageId: M(2), [kind]: kind === "thinking" ? `Line ${i}: the beaches, the forts, the food.\n` : `Day ${i}: a full day out.\n\n` });
      await s.frame();
    };
    for (let i = 1; i <= 40; i++) await part(i);
    const box = () => words.evaluate((n) => ({ top: n.scrollTop, end: n.scrollHeight - n.clientHeight, at: n.getBoundingClientRect().top }));
    let b = await box();
    assert.ok(b.end > 400, `it holds more than it shows (${b.end}px more)`);
    assert.ok(b.end - b.top < 4, "open at its end, it follows its words as they come");
    // The reader wheels up inside it while it goes on thinking.
    const r = await words.boundingBox();
    await s.page.mouse.move(r.x + r.width / 2, r.y + r.height / 2);
    await armScroll(".cd-thought");
    await s.page.mouse.wheel(0, -300);
    assert.notEqual(await scrolled(".cd-thought"), null, "the wheel scrolled the box itself");
    const read = (await box()).top;
    assert.ok(read < b.end - 200, `and well up from its end (${read} of ${b.end})`);
    for (let i = 41; i <= 60; i++) await part(i);
    b = await box();
    assert.ok(Math.abs(b.top - read) < 2, `the reader's place held while 20 more parts came (${b.top}, was ${read})`);
    // The answer streams below: the chat no longer follows it, so the box stays where the reader is.
    const before = b.at, page = await s.page.evaluate(() => document.getElementById("cd-scroll").scrollTop);
    for (let i = 1; i <= 20; i++) await part(i, "text");
    b = await box();
    assert.equal(b.at, before, "the box didn't move on screen as the answer grew below it");
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-scroll").scrollTop), page, "the chat stayed put");
    assert.ok(Math.abs(b.top - read) < 2, "and nor did the reader's place in it");
    // The keys, once it has focus.
    await words.focus();
    assert.equal(await words.evaluate((n) => [n.tabIndex, n.getAttribute("role"), n.getAttribute("aria-label")].join("|")), "0|region|The model's thinking");
    await armScroll(".cd-thought");
    await s.page.keyboard.press("Home");
    assert.equal(await scrolled(".cd-thought"), 0, "Home: its first words");
    await armScroll(".cd-thought");
    await s.page.keyboard.press("PageDown");
    assert.ok(await scrolled(".cd-thought") > 100, "Page Down scrolls it");
    await armScroll(".cd-thought");
    await s.page.keyboard.press("End");
    assert.notEqual(await scrolled(".cd-thought"), null, "End scrolls it");
    b = await box();
    assert.ok(b.end - b.top < 1, `End: its last words (${b.top} of ${b.end})`);
    // At its end, the wheel isn't held: it goes on to the chat. At the end its follow leaves it at, as it streams.
    await armScroll(".cd-thought");
    await s.page.keyboard.press("Home");
    assert.equal(await scrolled(".cd-thought"), 0);
    await words.evaluate((n) => { n.scrollTop = n.scrollHeight; });
    assert.equal(await words.evaluate((n) => Number.isInteger(parseFloat(getComputedStyle(n).lineHeight))), true,
                 `its lines are whole pixels, so its end is one (${await words.evaluate((n) => getComputedStyle(n).lineHeight)})`);
    await s.frame();
    await s.page.mouse.move(r.x + r.width / 2, (await words.boundingBox()).y + 40);
    const chat0 = await s.page.evaluate(() => document.getElementById("cd-scroll").scrollTop);
    await armScroll("#cd-scroll");
    await s.page.mouse.wheel(0, 400);
    const chat1 = await scrolled("#cd-scroll");
    assert.ok(chat1 !== null && chat1 > chat0 + 100, `the chat scrolled on (${chat0} -> ${chat1})`);
    assert.ok(b.end - (await box()).top < 1, "and the box stayed at its end");
    // The reply finishing draws the chat again: the box keeps the reader's place.
    await words.evaluate((n) => { n.scrollTop = 150; });
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Day 1: a full day out.", thinking: (await words.textContent()), finish: "stop" } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame();
    assert.equal(await s.page.locator(".cd-thinking-label").textContent(), "Thought");
    assert.equal(await s.page.locator("details.cd-thinking").getAttribute("open"), "", "still open");
    assert.equal(await words.evaluate((n) => n.scrollTop), 150, "and still where the reader was");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});
}

test("for a reader who asked for less motion, the wave is still: all three slashes lit", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ reducedMotion: true });
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "activity", messageId: M(2), kind: "searching", text: "goa" });
    await s.send({ type: "delta", messageId: M(2), thinking: "Hmm." });
    await s.frame();
    const marks = await s.page.evaluate(() => [...document.querySelectorAll(".cd-wave .tmark path")]
      .map((p) => [getComputedStyle(p).animationName, getComputedStyle(p).opacity]));
    assert.equal(marks.length, 6, "the label's and the working line's");
    assert.deepEqual([...new Set(marks.map(([name]) => name))], ["none"]);
    assert.deepEqual([...new Set(marks.map(([, opacity]) => opacity))], ["1"]);
  } finally { await s.page.close(); }
});

// A narrow box drew Temporary (now Incognito) as a bare native checkbox beside its icon: a stray white square in a dark
// theme (seen in real VS Code, 2026-10-18). Without its word it is an icon button like its neighbours, lit when on.
test("narrow, Incognito is an icon button: no bare checkbox, Space and a click still toggle it, and it lights when on", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 460, height: 700 });
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    const look = () => s.page.evaluate(() => {
      const label = document.getElementById("cd-temp-toggle"), box = document.getElementById("cd-temporary");
      const r = label.getBoundingClientRect(), icon = label.querySelector(".cd-ghost"), cs = getComputedStyle;
      return { boxShown: cs(box).opacity !== "0", checked: box.checked, size: [Math.round(r.width), Math.round(r.height)],
               icon: cs(icon).display !== "none", colour: cs(label).color,
               accent: cs(document.body).getPropertyValue("--accent").trim(), attach: Math.round(document.getElementById("cd-attach").getBoundingClientRect().height) };
    });
    const before = await look();
    assert.equal(before.boxShown, false, "no bare checkbox drawn");
    assert.equal(before.icon, true, "its icon stands for it");
    assert.equal(before.size[1], before.attach, "as tall as its neighbours");
    assert.equal(before.checked, false);
    await s.page.locator("#cd-temp-toggle").click();
    await s.page.locator("#cd-temp-toggle").evaluate((n) => Promise.all(n.getAnimations().map((a) => a.finished)));   // its 120 ms colour change
    const on = await look();
    assert.equal(on.checked, true, "a click turns it on");
    assert.notEqual(on.colour, before.colour, "and it lights");
    await s.page.locator("#cd-temporary").focus();
    await s.page.keyboard.press("Space");
    assert.equal((await look()).checked, false, "Space turns it off again");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("however narrow the editor, the prompt box keeps one row: the tools turn to icons, the meter, model, microphone and Send hold their places; recording, the voice bar takes the row", async (t) => {
  if (skipOrFail(t)) return;
  for (const [width, recording] of [1100, 640, 460, 340, 230].flatMap((w) => [[w, false], [w, true]])) {
    const s = await openScreen({ width, height: 700 });
    try {
      await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
      await s.send({ type: "models", ids: ["qwen3.6-35b-a3b-instruct-long-name:cloud"], current: "qwen3.6-35b-a3b-instruct-long-name:cloud" });
      await s.send({ type: "context", window: 32768, limit: 262144, used: 5200, preset: "32k", source: "reported", parts: { conversation: 5200 }, compactable: true });
      if (recording) {
        // Recording: the voice bar in the tools row's place -- Cancel, the waveform with the time, Stop, Send.
        await s.page.locator("#cd-mic").click();
        await s.send({ type: "mic", state: "recording" });
        await s.send({ type: "micLevels", levels: [0.1, 0.12, 0.09, 0.11] });
        await s.page.waitForTimeout(450);
        const bar = await s.page.evaluate(() => {
          const r = (n) => { const b = n.getBoundingClientRect(); return { l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width }; };
          const q = (sel) => document.querySelector(`#cd-voice ${sel}`);
          return { box: r(document.querySelector(".cd-box")), tools: getComputedStyle(document.querySelector(".cd-tools")).display,
                   cancel: r(q('[data-voice-action="cancel"]')), wave: r(q("canvas")), time: r(q("[data-voice-time]")), timeShown: q("[data-voice-time]").checkVisibility(),
                   stop: r(q('[data-voice-action="stop"]')), send: r(q('[data-voice-action="send"]')),
                   sideways: document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth };
        });
        assert.equal(bar.tools, "none", `${width}px: the tools row gives way`);
        assert.ok(bar.cancel.l >= bar.box.l && bar.send.r <= bar.box.r + 1, `${width}px: the bar inside the box`);
        assert.ok(bar.cancel.r <= bar.wave.l && bar.wave.r <= bar.stop.l && bar.stop.r <= bar.send.l, `${width}px: Cancel, waveform, Stop, Send`);
        assert.ok(new Set([bar.cancel, bar.stop, bar.send].map((b) => Math.round((b.t + b.b) / 2))).size === 1, `${width}px: one row`);
        assert.ok(bar.wave.w >= bar.box.w * (width > 300 ? 0.4 : 0.2), `${width}px: the waveform gets the room (${bar.wave.w} of ${bar.box.w})`);
        if (bar.timeShown) assert.ok(bar.time.l >= bar.wave.r - 1 && bar.time.r <= bar.stop.l, `${width}px: the time between waveform and Stop`);
        assert.equal(bar.sideways, 0);
        if (process.env.DGC_SHOTS) await s.page.locator(".cd-box").screenshot({ path: join(process.env.DGC_SHOTS, `chatdgc-box-${width}-recording.png`) });
        assert.deepEqual(s.errors, []);
        continue;
      }
      await s.frame();
      // An empty box offers voice mode where Send is; the row is measured with a word typed, so
      // Send shows, and voice mode must have sat in exactly that place.
      const voice = await s.page.evaluate(() => { const n = document.querySelector("#cd-voicemode"); if (!n || n.hidden || !n.offsetWidth) return null; const r = n.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom }; });
      assert.ok(voice, `${width}px: an empty box offers voice mode`);
      await s.page.locator("#cd-input").fill("Hi");
      await s.frame();
      const got = await s.page.evaluate(() => {
        const box = (sel) => { const n = document.querySelector(sel); if (!n || n.hidden || !n.offsetWidth) return null; const r = n.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom }; };
        const parts = ["#cd-attach", "#cd-research", "#cd-study", "#cd-temp-toggle", "#cd-context", "#cd-model-pill", "#cd-mic", "#cd-send"].map((sel) => [sel, box(sel)]).filter(([, b]) => b);
        const tools = document.querySelector(".cd-tools").getBoundingClientRect();
        const words = [...document.querySelectorAll(".cd-tools .cd-tool-label")].filter((n) => n.offsetWidth).length;
        // A part squeezed narrower than what it holds spills over its neighbour while its box looks in place.
        const spills = ["#cd-model-pill", "#cd-mic", "#cd-context"].filter((sel) => { const n = document.querySelector(sel); return n && n.offsetWidth && n.scrollWidth > n.clientWidth + 1; });
        return { parts, tools: { l: tools.left, r: tools.right }, words, spills, sideways: document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth };
      });
      const at = Object.fromEntries(got.parts);
      const mid = (b) => Math.round((b.t + b.b) / 2);
      const rows = new Set(got.parts.map(([, b]) => mid(b)));
      if (width > 300) assert.ok(Math.max(...rows) - Math.min(...rows) <= 2, `${width}px: one row, not wrapped (${[...rows]})`);
      else assert.ok(Math.abs(mid(at["#cd-send"]) - mid(at["#cd-model-pill"])) <= 2 && Math.abs(mid(at["#cd-send"]) - mid(at["#cd-context"])) <= 2
                     && mid(at["#cd-send"]) > mid(at["#cd-attach"]), `${width}px: too narrow for one row: the meter, model and Send together on the row below`);
      for (const [sel, b] of got.parts) assert.ok(b.l >= got.tools.l - 1 && b.r <= got.tools.r + 1, `${width}px: ${sel} inside the box`);
      assert.ok(at["#cd-send"].l > at["#cd-mic"].r && at["#cd-mic"].l > at["#cd-model-pill"].r && at["#cd-model-pill"].l > at["#cd-context"].r,
                `${width}px: meter, model, microphone, then Send`);
      assert.ok(at["#cd-send"].r >= got.tools.r - 2, `${width}px: Send ends the row`);
      assert.ok(["l", "r", "t", "b"].every((k) => Math.abs(voice[k] - at["#cd-send"][k]) <= 1), `${width}px: voice mode sat where Send is`);
      assert.equal(got.sideways, 0);
      assert.deepEqual(got.spills, [], `${width}px: nothing spills out of its place`);
      if (width >= 1100) assert.ok(got.words >= 2, "wide: Deep research and Study say their names");
      if (width <= 460) assert.equal(got.words, 0, `${width}px: icons only`);
      assert.equal(await s.page.locator("#cd-research").getAttribute("aria-label"), "Deep research", "an icon still has its name");
      if (process.env.DGC_SHOTS) await s.page.locator(".cd-box").screenshot({ path: join(process.env.DGC_SHOTS, `chatdgc-box-${width}.png`) });
      assert.deepEqual(s.errors, []);
    } finally { await s.page.close(); }
  }
});

test("dictation: the voice bar while it records; Stop writes it down at the caret, Send sends it, Esc cancels, and what went wrong is said", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900 });
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    const mic = s.page.locator("#cd-mic"), bar = s.page.locator('#cd-voice [data-voicebar="chatdgc"]'), tools = s.page.locator(".cd-tools");
    assert.equal(await mic.getAttribute("aria-label"), "Dictate");
    assert.equal(await bar.isVisible(), false);
    await s.page.locator("#cd-input").fill("Plan a trip to Lisbon");
    await s.page.evaluate(() => document.getElementById("cd-input").setSelectionRange(11, 11));
    await mic.click();
    assert.equal((await s.posted("micStart")).length, 1);
    assert.equal(await bar.isVisible(), true, "the voice bar at once, starting");
    assert.equal(await tools.isVisible(), false);
    assert.equal(await bar.getAttribute("data-state"), "starting");
    await s.send({ type: "mic", state: "recording" });
    assert.equal(await bar.getAttribute("data-state"), "recording");
    for (let i = 0; i < 10; i++) { await s.send({ type: "micLevels", levels: [0.08 + (i % 3) * 0.03, 0.11] }); await s.page.waitForTimeout(100); }
    const tallest = await s.page.evaluate(() => {
      const c = document.querySelector("#cd-voice canvas"), d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
      let best = 0;
      for (let x = 0; x < c.width; x++) { let col = 0; for (let y = 0; y < c.height; y++) if (d[(y * c.width + x) * 4 + 3] > 40) col++; best = Math.max(best, col); }
      return best / c.height;
    });
    assert.ok(tallest > 0.5, `the waveform moves with the voice: ${tallest}`);
    assert.match(await bar.locator("[data-voice-time]").textContent(), /^0:0[01]$/);

    // Stop: what was said goes in at the caret, spaced; the tools come back.
    await bar.locator('[data-voice-action="stop"]').click();
    assert.deepEqual((await s.posted("micStop")).at(-1), { type: "micStop", mode: "insert" });
    assert.equal(await bar.getAttribute("data-state"), "writing");
    assert.equal(await bar.locator("[data-voice-status]").textContent(), "Writing it down…");
    await s.send({ type: "mic", state: "idle", text: "for two people", mode: "insert" });
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), "Plan a trip for two people to Lisbon");
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").selectionStart), "Plan a trip for two people".length, "the caret after what was said");
    assert.equal(await tools.isVisible(), true);
    assert.equal(await bar.isVisible(), false);

    // Send: the words go in, and the message goes.
    await s.page.evaluate(() => { const i = document.getElementById("cd-input"); i.setSelectionRange(i.value.length, i.value.length); });
    await mic.click();
    await s.send({ type: "mic", state: "recording" });
    await bar.locator('[data-voice-action="send"]').click();
    assert.deepEqual((await s.posted("micStop")).at(-1), { type: "micStop", mode: "send" });
    await s.send({ type: "mic", state: "idle", text: "Book the hotel too.", mode: "send" });
    assert.equal((await s.posted("send")).at(-1)?.text, "Plan a trip for two people to Lisbon Book the hotel too.");
    assert.equal((await s.posted("send")).at(-1)?.voice, undefined, "dictated into the box and sent: a typed message, read on screen");

    // Esc cancels: from the box, or anywhere on the page.
    await mic.click();
    await s.send({ type: "mic", state: "recording" });
    await s.page.locator("#cd-input").press("Escape");
    assert.equal((await s.posted("micCancel")).length, 1);
    assert.equal(await tools.isVisible(), true);
    assert.equal((await s.posted("stop")).length, 0, "Esc cancelled the recording, not a reply");
    await mic.click();
    await s.send({ type: "mic", state: "recording" });
    await s.page.locator("#cd-title").click();
    await s.page.keyboard.press("Escape");
    assert.equal((await s.posted("micCancel")).length, 2);
    await mic.click();
    await bar.locator('[data-voice-action="cancel"]').click();
    assert.equal((await s.posted("micCancel")).length, 3, "Cancel while it's still starting");

    // No model yet: the host opened Settings -> Voice; the page says why, as information. Nothing heard, too.
    await mic.click();
    await s.send({ type: "mic", state: "idle", error: "Choose a dictation model in Settings → Voice, then press the microphone again.", kind: "info" });
    assert.equal(await s.page.locator("#cd-notice").textContent(), "Choose a dictation model in Settings → Voice, then press the microphone again.");
    assert.equal(await s.page.locator("#cd-notice").getAttribute("data-kind"), "info");
    assert.equal(await tools.isVisible(), true);
    await mic.click();
    assert.equal(await s.page.locator("#cd-notice").isHidden(), true, "a new press clears the old word");
    await s.send({ type: "mic", state: "recording" });
    await bar.locator('[data-voice-action="stop"]').click();
    await s.send({ type: "mic", state: "idle", text: "" });
    assert.match(await s.page.locator("#cd-notice").textContent(), /Nothing was heard/);
    await s.send({ type: "mic", state: "idle", error: "Another chat is recording: stop it there first." });
    assert.equal(await s.page.locator("#cd-notice").getAttribute("data-kind"), "error");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("read aloud: a speaker under each reply asks for that reply's words; it shows Stop while it reads", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900 });
  try {
    await s.send({ type: "opened", conversation: conversation({ title: "Lisbon" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Plan Lisbon" },
      { id: M(2), role: "assistant", text: "## Two days\n\nBelém, then the **beach**.", model: "qwen3:32b" }] });
    const speaker = s.page.locator(`[data-read-aloud="${M(2)}"]`);
    assert.equal(await speaker.count(), 1, "one speaker, under the reply");
    assert.equal(await s.page.locator(`.cd-user [data-read-aloud]`).count(), 0, "not under your own message");
    await speaker.click();
    assert.deepEqual((await s.posted("speakStart")).at(-1), { type: "speakStart", id: M(2), text: "## Two days\n\nBelém, then the **beach**." });
    await s.send({ type: "speak", id: M(2), state: "loading" });
    assert.equal(await speaker.getAttribute("data-reading"), "loading");
    assert.equal(await speaker.getAttribute("aria-label"), "Stop reading");
    // The reply redrawn (a version stepped, an edit elsewhere): the new speaker still shows it's reading.
    await s.send({ type: "message", conversation_id: ID, message: { id: M(2), role: "assistant", text: "## Two days\n\nBelém, then the **beach**.", model: "qwen3:32b" } });
    assert.equal(await s.page.locator(`[data-read-aloud="${M(2)}"]`).getAttribute("data-reading"), "loading");
    await s.page.locator(`[data-read-aloud="${M(2)}"]`).click();
    assert.deepEqual((await s.posted("speakStop")).at(-1), { type: "speakStop" });
    await s.page.locator(`[data-read-aloud="${M(2)}"]`).click();
    await s.send({ type: "speak", id: M(2), state: "idle", kind: "info", error: "Choose a voice for reading aloud in Settings → Voice, then press Read aloud again." });
    assert.match(await s.page.locator("#cd-notice").textContent(), /Choose a voice for reading aloud/);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("each message says when it was sent or written, and the time stays while your message's buttons wait for the pointer", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 700 });
  try {
    const sent = "2026-10-17T09:12:00.000Z", written = "2026-10-17T09:12:41.000Z";
    await s.send({ type: "opened", conversation: conversation({ title: "Lisbon" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Plan Lisbon", created_at: sent },
      { id: M(2), role: "assistant", text: "Belém first.", model: "qwen3:32b", created_at: written }] });
    await s.page.mouse.move(0, 0);
    const look = (selector) => s.page.evaluate((sel) => {
      const n = document.querySelector(sel);
      if (!n) return null;
      const opacity = (el) => { let o = 1; for (let e = el; e; e = e.parentElement) o *= Number(getComputedStyle(e).opacity); return o; };
      return { text: n.textContent, when: n.getAttribute("datetime"), title: n.title, opacity: opacity(n),
               first: n === n.parentElement.firstElementChild, last: n === n.parentElement.lastElementChild,
               buttons: Math.max(0, ...[...n.parentElement.querySelectorAll("button")].map(opacity)) };
    }, selector);
    const mine = await look(".cd-user .cd-actions > time.cd-time"), reply = await look(".cd-assistant .cd-actions > time.cd-time");
    assert.equal(mine.when, sent);
    assert.equal(reply.when, written);
    assert.ok(mine.last && reply.first, "at the message's own edge: after your buttons, before the reply's");
    assert.ok(mine.title.includes("2026") && reply.title.includes("2026"), "the whole date is the tooltip");
    assert.equal(mine.opacity, 1, "your message's time shows without the pointer");
    assert.equal(mine.buttons, 0, "its buttons still wait for it");
    await s.page.locator(".cd-user .cd-bubble").hover();
    assert.equal((await look(".cd-user .cd-actions > time.cd-time")).buttons, 1, "pointed at, the buttons come back");
    await s.send({ type: "message", conversation_id: ID, message: { id: M(3), role: "user", text: "no time" } });
    assert.equal(await s.page.locator(`[data-id="${M(3)}"] time`).count(), 0, "no saved time, no time");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("voice mode: in place of Send while the box is empty; it listens, ends your turn when you stop, sends it, speaks the reply, and listens again", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900 });
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    const talk = s.page.locator("#cd-voicemode"), sendBtn = s.page.locator("#cd-send");
    assert.equal(await talk.isVisible(), true, "the empty box offers voice mode");
    assert.equal(await sendBtn.isVisible(), false);
    await s.page.locator("#cd-input").fill("typed");
    assert.equal(await talk.isVisible(), false, "a word typed, and it's Send again");
    assert.equal(await sendBtn.isVisible(), true);
    await s.page.locator("#cd-input").fill("");

    await talk.click();
    assert.equal((await s.posted("voiceCheck")).length, 1, "first: is there a model to listen with and a voice to answer in?");
    const bar = s.page.locator('#cd-voice [data-voicebar="chatdgc-talk"]');
    assert.equal(await bar.isVisible(), true);
    assert.equal(await s.page.locator(".cd-tools").isVisible(), false);
    await s.send({ type: "voiceReady", dictation: true, readAloud: true });
    assert.equal((await s.posted("micStart")).length, 1, "then it listens");
    await s.send({ type: "mic", state: "recording" });
    assert.equal(await bar.getAttribute("data-state"), "listening");
    assert.equal(await bar.locator("[data-voice-phase]").textContent(), "Listening");
    // The room, then speech, then quiet: the turn ends by itself.
    for (const v of [...Array(5).fill(0.002), ...Array(10).fill(0.09), ...Array(16).fill(0.002)]) {
      await s.send({ type: "micLevels", levels: [v, v] });
      await s.page.waitForTimeout(100);
      if ((await s.posted("micStop")).length) break;
    }
    assert.deepEqual((await s.posted("micStop")).at(-1), { type: "micStop", mode: "send" }, "a moment of quiet after speech ends the turn");
    assert.equal(await bar.getAttribute("data-state"), "writing");
    await s.send({ type: "mic", state: "writing", mode: "send" });
    await s.send({ type: "mic", state: "idle", text: "What should I cook tonight?", mode: "send" });
    assert.equal((await s.posted("send")).at(-1)?.text, "What should I cook tonight?", "what was said is sent");
    assert.equal((await s.posted("send")).at(-1)?.voice, true, "as spoken: its reply is asked to sound like speech");
    assert.equal(await bar.getAttribute("data-state"), "thinking");
    assert.equal(await bar.locator("[data-voice-status]").textContent(), "Thinking…");

    // The reply comes, finishes, and is read aloud.
    await s.send({ type: "turn", state: "started", replyId: M(8) });
    await s.send({ type: "message", conversation_id: ID, message: { id: M(7), role: "user", text: "What should I cook tonight?" } });
    await s.send({ type: "message", conversation_id: ID, message: { id: M(8), role: "assistant", text: "Try a **spinach** dal." } });
    assert.equal((await s.posted("speakStart")).length, 0, "not while the reply is still coming");
    await s.send({ type: "turn", state: "finished", replyId: M(8) });
    assert.deepEqual((await s.posted("speakStart")).at(-1), { type: "speakStart", id: M(8), text: "Try a **spinach** dal." });
    assert.equal(await bar.getAttribute("data-state"), "speaking");
    assert.equal(await bar.locator("[data-voice-phase]").textContent(), "Speaking");
    assert.equal(await bar.locator('[data-voice-action="turn"]').getAttribute("aria-label"), "Stop speaking");
    const tone = (sec) => { const n = Math.round(24000 * sec), b = Buffer.alloc(n * 2); for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(Math.sin(i / 10) * 9000), i * 2); return b.toString("base64"); };
    await s.send({ type: "speak", id: M(8), state: "loading" });
    await s.send({ type: "speakAudio", id: M(8), part: 0, audio: tone(0.6), rate: 24000, done: false });
    await s.send({ type: "speakAudio", id: M(8), part: 1, audio: "", rate: 0, done: true });
    await s.page.waitForFunction(() => window.__posted.filter((m) => m.type === "micStart").length === 2, null, { timeout: 4000 });
    assert.equal(await bar.getAttribute("data-state"), "starting", "the reply read, it listens again");

    // Stop cuts the reply short and listens; End ends it all.
    await s.send({ type: "mic", state: "recording" });
    for (const v of [...Array(5).fill(0.002), ...Array(8).fill(0.09), ...Array(16).fill(0.002)]) {
      await s.send({ type: "micLevels", levels: [v, v] }); await s.page.waitForTimeout(100);
      if ((await s.posted("micStop")).length === 2) break;
    }
    await s.send({ type: "mic", state: "idle", text: "And dessert?", mode: "send" });
    await s.send({ type: "turn", state: "started", replyId: M(9) });
    await s.send({ type: "message", conversation_id: ID, message: { id: M(9), role: "assistant", text: "Kheer, slowly." } });
    await s.send({ type: "turn", state: "finished", replyId: M(9) });
    await s.send({ type: "speakAudio", id: M(9), part: 0, audio: tone(3), rate: 24000, done: false });
    await bar.locator('[data-voice-action="turn"]').click();
    assert.deepEqual((await s.posted("speakStop")).at(-1), { type: "speakStop" });
    assert.equal((await s.posted("micStart")).length, 3, "cut short: your turn");
    await s.send({ type: "mic", state: "recording" });
    await bar.locator('[data-voice-action="end"]').click();
    assert.equal((await s.posted("micCancel")).length, 1);
    assert.equal(await s.page.locator(".cd-tools").isVisible(), true, "the box is back");
    assert.equal(await talk.isVisible(), true);

    // Without a voice to answer in, it says so and doesn't start.
    await talk.click();
    await s.send({ type: "voiceReady", dictation: true, readAloud: false, message: "Voice mode needs a voice for reading aloud: choose one in Settings → Voice, then start voice mode again." });
    assert.match(await s.page.locator("#cd-notice").textContent(), /needs a voice for reading aloud/);
    assert.equal(await s.page.locator(".cd-tools").isVisible(), true);
    assert.equal((await s.posted("micStart")).length, 3, "nothing recorded");
    // Esc ends it too.
    await talk.click();
    await s.send({ type: "voiceReady", dictation: true, readAloud: true });
    await s.send({ type: "mic", state: "recording" });
    await s.page.keyboard.press("Escape");
    assert.equal((await s.posted("micCancel")).length, 2);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a reply streams in as Markdown; your words and its words never become markup", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "message", message: { id: M(1), role: "user", text: '<img src=x onerror="window.__owned=1"> hi' } });
    await s.send({ type: "delta", messageId: M(2), thinking: "The user greets me." });
    await s.frame();
    assert.equal(await s.page.locator(".cd-assistant details.cd-thinking").getAttribute("open"), null, "its thinking is there, collapsed");
    assert.match(await s.page.locator(".cd-thinking-label").textContent(), /^Thinking$/);
    await s.send({ type: "delta", messageId: M(2), text: "**Paris** is the capital. <img src=x onerror=\"window.__owned=2\">\n\n```js\nconst x = 1;\n```\n\nSee [the docs](https://example.com/paris)." });
    await s.frame();
    assert.equal(await s.page.locator(".cd-user .cd-bubble").textContent(), '<img src=x onerror="window.__owned=1"> hi');
    assert.equal(await s.page.locator(".cd-assistant .cd-body strong").textContent(), "Paris");
    assert.equal(await s.page.locator(".cd-assistant pre.code code").textContent(), "const x = 1;\n");
    assert.equal(await s.page.evaluate(() => document.querySelectorAll("#cd-log img").length + (window.__owned || 0)), 0);
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "**Paris** is the capital.\n\n```js\nconst x = 1;\n```\n\nSee [the docs](https://example.com/paris).", thinking: "The user greets me.", finish: "stop", model: "qwen3:32b" } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame();
    assert.match(await s.page.locator(".cd-thinking-label").textContent(), /^Thought$/);
    assert.equal(await s.page.locator(".cd-assistant .cd-meta").textContent(), "qwen3:32b", "which model answered");
    await s.page.locator(".cd-assistant .md-link").click();
    await s.page.locator(".cd-assistant pre.code .copy").click({ force: true });
    await s.page.locator('.cd-assistant [aria-label="Copy"]').click();
    const asked = await s.posted();
    assert.deepEqual(asked.filter((m) => m.type === "openLink"), [{ type: "openLink", target: "https://example.com/paris" }]);
    assert.deepEqual(asked.filter((m) => m.type === "copy").map((m) => m.text), ["const x = 1;\n", "Paris is the capital.\n\nconst x = 1;\n\nSee the docs."],
                     "a reply copies as it reads, with no ** or fences (a code block's own Copy keeps its code exactly)");
    assert.equal(await shown(s.page, "#cd-send"), false, "the box is empty: voice mode is offered where Send is");
    assert.equal(await shown(s.page, "#cd-voicemode"), true);
    await s.page.locator("#cd-input").fill("And Rome?");
    assert.equal(await shown(s.page, "#cd-send"), true, "a word typed, and it's Send again");
    assert.equal(await shown(s.page, "#cd-voicemode"), false);
    assert.equal(await shown(s.page, "#cd-menu"), true, "a chat with messages can be renamed");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a reply cut at the model's limit, or stopped, carries on with Continue", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const messages = [{ id: M(1), role: "user", text: "Write a long story" },
                      { id: M(2), role: "assistant", text: "Chapter one.", finish: "length" }];
    await s.send({ type: "opened", conversation: conversation({ title: "Story" }), messages, earlier: 0, busy: false });
    assert.match(await s.page.locator(".cd-end").textContent(), /length limit/);
    await s.page.locator(".cd-continue").click();
    assert.deepEqual(await s.posted("continue"), [{ type: "continue", messageId: M(2) }]);
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "delta", messageId: M(2), text: " Chapter two." });
    await s.frame();
    assert.equal(await s.page.locator(".cd-continue").count(), 0, "no Continue while it continues");
    assert.match(await s.page.locator(".cd-assistant .cd-body").textContent(), /Chapter one\. Chapter two\./, "the same reply grows");
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Chapter one. Chapter two.", finish: "cancelled" } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame();
    assert.match(await s.page.locator(".cd-end").textContent(), /Stopped\./);
    assert.equal(await s.page.locator(".cd-continue").count(), 1);
    assert.equal(await s.page.locator(".cd-assistant").count(), 1, "still one reply");
  } finally { await s.page.close(); }
});

test("errors, a CLI without ChatDGC, and older messages", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation({ title: "Long one" }), messages: [{ id: M(5), role: "user", text: "latest" }], earlier: 4, busy: false });
    assert.equal(await shown(s.page, "#cd-earlier"), true);
    await s.page.locator("#cd-earlier").click();
    assert.deepEqual(await s.posted("earlier"), [{ type: "earlier", before: M(5) }]);
    await s.send({ type: "earlier", messages: [{ id: M(4), role: "assistant", text: "older" }], earlier: 0 });
    assert.deepEqual(await s.page.evaluate(() => [...document.querySelectorAll(".cd-msg")].map((n) => n.dataset.id)), [M(4), M(5)]);
    assert.equal(await shown(s.page, "#cd-earlier"), false);
    await s.page.locator("#cd-input").fill("hello");
    await s.page.keyboard.press("Enter");
    await s.send({ type: "error", message: "The model didn't answer: connection refused" });
    assert.match(await s.page.locator("#cd-notice").textContent(), /^DGC can't reach the model provider\./, "a person's words, with the raw answer behind Details");
    assert.equal(await shown(s.page, "#cd-send"), true, "a send that never started isn't running");
    await s.send({ type: "error", opening: true, message: "That chat doesn't exist." });
    assert.deepEqual((await s.posted("reopenNew")).length, 1, "a chat that is gone opens as a new one");
    await s.send({ type: "unavailable", message: "ChatDGC needs a newer DGC CLI." });
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").disabled), true);
  } finally { await s.page.close(); }
});

test("it fits a narrow editor and a wide one, in both themes", async (t) => {
  if (skipOrFail(t)) return;
  const shots = process.env.DGC_SHOTS || "";
  if (shots) mkdirSync(shots, { recursive: true });
  for (const [theme, width] of [["dark-modern", 380], ["dark-modern", 1280], ["light-modern", 1280]]) {
    const s = await openScreen({ width, height: 760, theme });
    try {
      const long = "A word ".repeat(60) + " " + "x".repeat(300);
      await s.send({ type: "opened", conversation: conversation({ title: "Trip to Goa" }), earlier: 0, busy: false, messages: [
        { id: M(1), role: "user", text: "Plan three days in Goa for a family of four, with one rainy-day option." },
        { id: M(2), role: "assistant", thinking: "They want a short plan.", finish: "stop", model: "deepseek-v4.1-flash:cloud",
          text: "## Day 1: North Goa\n\n- Morning at **Calangute**\n- Lunch: `fish thali`\n\n| Day | Plan |\n| --- | --- |\n| 1 | Beaches |\n| 2 | Old Goa |\n\n```bash\necho 'pack sunscreen'\n```\n\n" + long },
        { id: M(3), role: "user", text: "And if it rains?" },
        { id: M(4), role: "assistant", text: "Visit the **Goa State Museum**.", finish: "length" }] });
      await s.send({ type: "models", ids: ["deepseek-v4.1-flash:cloud"], current: "deepseek-v4.1-flash:cloud" });
      await s.frame();
      const wide = await s.page.evaluate(() => ({ page: document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth,
        column: document.querySelector(".cd-log").getBoundingClientRect().width }));
      assert.equal(wide.page, 0, `no sideways scroll at ${width}px`);
      assert.ok(wide.column <= 760, "a reading column, not the whole editor");
      if (shots) await s.page.screenshot({ path: join(shots, `chatdgc-${theme}-${width}.png`) });
      assert.deepEqual(s.errors, []);
    } finally { await s.page.close(); }
  }
});

test("the side bar has its Chat tab at once when ChatDGC was here last time; a CLI without it takes the tab away", async (t) => {
  if (skipOrFail(t)) return;
  const { html, mainJs, markdownJs } = panelHtml();
  const page = await browser.newPage({ viewport: { width: 380, height: 760 } });
  try {
    await page.setContent(html, { waitUntil: "load" });
    await page.evaluate(([mjs, mdjs]) => {
      document.documentElement.dataset.chatPlace = "home";
      document.documentElement.dataset.chatdgcSeen = "1";
      window.__posted = []; window.__state = { sideTab: "chat" };
      window.acquireVsCodeApi = () => ({ postMessage: (m) => window.__posted.push(m), getState: () => window.__state,
                                         setState(s) { window.__state = s; } });
      window.DgcPips = { mount: () => ({ setVisible() {}, navigate() {} }) };
      eval(mdjs + "\nglobalThis.DgcMarkdown = DgcMarkdown;");
      eval(mjs);
    }, [mainJs, markdownJs]);
    const send = (d) => page.evaluate((x) => window.dispatchEvent(new MessageEvent("message", { data: x })), d);
    const tabs = () => page.evaluate(() => [...document.querySelectorAll('#side-tabs [role="tab"]')].filter((t) => t.checkVisibility()).map((t) => t.dataset.tab + (t.getAttribute("aria-selected") === "true" ? "*" : "")));
    await send({ type: "sessions_list", items: [{ id: "20261006-101500-a1", name: "Fix login", when: "2026-10-06 10:15", count: 4 }], searchable: true });
    assert.deepEqual(await tabs(), ["home", "work", "chat*", "library", "pips"], "the Chat tab, and the side bar back on it, before the backend has said anything");
    assert.deepEqual([await shown(page, "#chats-home"), await shown(page, "#work-home")], [true, false]);
    assert.equal(await page.locator("#chats-status").textContent(), "Loading your chats…");
    assert.equal(await page.locator("#chats-search").getAttribute("placeholder"), "Search chats");
    await send({ type: "chatdgc_list", available: true, total: 0, items: [] });
    assert.match(await page.locator("#chats-status").textContent(), /^No chats yet/, "its answer replaces the wait");
    await send({ type: "chatdgc_list", available: false });
    assert.deepEqual(await tabs(), ["home*", "work", "library", "pips"], "a CLI with no ChatDGC: no Chat tab, and the side bar goes to Home");
    assert.deepEqual([await shown(page, "#chats-home"), await shown(page, "#home-hub")], [false, true]);
    await page.locator("#side-tab-work").click();
    assert.equal(await shown(page, "#sessions-list"), true, "the sessions are on Work, as before");
  } finally { await page.close(); }
});

test("the side bar: Work and Chat are tabs (a long list never hides the other), each with a search of its own", async (t) => {
  if (skipOrFail(t)) return;
  const { html, mainJs, markdownJs } = panelHtml();
  const page = await browser.newPage({ viewport: { width: 380, height: 760 } });
  try {
    await page.setContent(html, { waitUntil: "load" });
    await page.addStyleTag({ content: `:root { --vscode-font-family: system-ui, sans-serif; ${THEMES["dark-modern"]} }` });
    await page.evaluate(([mjs, mdjs]) => {
      document.documentElement.dataset.chatPlace = "home";
      window.__posted = []; window.__state = { sideTab: "work" };
      window.acquireVsCodeApi = () => ({ postMessage: (m) => window.__posted.push(m), getState: () => window.__state,
                                         setState(s) { window.__state = s; } });
      window.DgcPips = { mount: () => ({ setVisible() {}, navigate() {} }) };
      eval(mdjs + "\nglobalThis.DgcMarkdown = DgcMarkdown;");
      eval(mjs);
    }, [mainJs, markdownJs]);
    const send = (d) => page.evaluate((x) => window.dispatchEvent(new MessageEvent("message", { data: x })), d);
    await send({ type: "sessions_list", items: [{ id: "20261006-101500-a1", name: "Fix login", when: "2026-10-06 10:15", count: 4 }], searchable: true });
    const tab = (name) => page.locator(`#side-tab-${name}`);
    assert.deepEqual([await shown(page, "#chats-home"), await shown(page, "#side-tab-chat"), await shown(page, "#sessions-list")], [false, false, true],
                     "until the CLI says it has ChatDGC: the sessions, no Chat tab");
    const now = new Date().toISOString();
    await send({ type: "chatdgc_list", available: true, total: 2, more: true, open: [ID], items: [
      { id: ID, title: '<img src=x onerror="window.__owned=1">', updated_at: now, pinned: true, preview: "**Paris** is the capital. | Sight | Why go | | --- | --- | See [the docs](https://x.example)" },
      { id: `chat_${"b".repeat(32)}`, title: "Goa trip", updated_at: "2026-01-02T10:00:00.000Z", preview: "Enjoy.",
        match: "…then the **Dudhsagar** falls on day three." }] });
    assert.deepEqual([await shown(page, "#side-tab-chat"), await tab("work").getAttribute("aria-selected"), await shown(page, "#chats-home"),
                      await shown(page, "#work-home")], [true, "true", false, true], "the Chat tab is there; the side bar stays on Work");
    assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll("#side-tabs .dgc-tab")].map((tab) => tab.id)),
                     ["side-tab-home", "side-tab-work", "side-tab-chat", "side-tab-library", "side-tab-pips"], "Home, Work, Chat, Library, Pips");
    await tab("chat").click();
    assert.equal(await page.locator("#chats-home").getAttribute("role"), "tabpanel");
    assert.equal(await page.locator("#chats-list .chat-preview").nth(1).textContent(), "…then the Dudhsagar falls on day three.",
      "found by something said in it: the words around that");
    assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll("#chats-list .session-name")].map((n) => n.textContent)),
      ['<img src=x onerror="window.__owned=1">', "Goa trip"]);
    assert.equal(await page.evaluate(() => document.querySelectorAll("#chats-list img").length + (window.__owned || 0)), 0);
    const first = page.locator("#chats-list .chat-row").first();
    const meta = await first.locator(".session-sub").textContent();
    assert.match(meta, /Pinned/); assert.match(meta, /Open in a tab/);
    assert.deepEqual([await first.locator(".session-age").textContent(), await first.locator(".session-age").getAttribute("title")], ["now", "Just now"], "its age, short, and in words when pointed at");
    assert.equal(await page.locator("#chats-list .chat-preview").first().textContent(), "Paris is the capital. Sight Why go See the docs",
      "its words, not its Markdown");
    const box = (s) => page.locator(s).boundingBox();
    assert.ok((await box("#side-tabs")).y < (await box("#chats-search")).y, "the tabs sit over the tab's own search");
    assert.ok((await box("#chats-search")).y < (await box("#chats-list")).y);
    if (process.env.DGC_SHOTS) await page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-home.png") });
    await page.locator("#chats-list .chat-row").nth(1).locator(".session-name").click();
    await page.locator("#chats-new").click();
    await tab("work").click();
    assert.deepEqual([await shown(page, "#chats-home"), await shown(page, "#work-home"), await tab("work").getAttribute("aria-selected")],
                     [false, true, "true"]);
    assert.equal(await page.locator("#sessions-list .session-row").count(), 1);
    assert.equal(await page.evaluate(() => window.__state?.sideTab), "work", "remembered");
    await tab("work").press("ArrowRight");
    assert.equal(await page.evaluate(() => document.activeElement?.id), "side-tab-chat", "arrow keys move between the tabs");
    assert.equal(await shown(page, "#chats-home"), true);
    // Each list's search asks only for its own.
    await page.locator("#chats-search").fill("goa");
    await page.waitForTimeout(400);
    await tab("work").click();
    await page.locator("#sessions-search").fill("goa");
    await page.waitForTimeout(400);
    const asked = await page.evaluate(() => window.__posted.filter((m) => /^(chatdgc|sessionsSearch)/.test(m.type)));
    assert.deepEqual(asked, [{ type: "chatdgcOpen", id: `chat_${"b".repeat(32)}` }, { type: "chatdgcNew" },
                             { type: "chatdgcSearch", query: "goa" }, { type: "sessionsSearch", query: "goa" }]);
    await send({ type: "chatdgc_list", available: true, query: "goa", more: false, items: [{ id: `chat_${"b".repeat(32)}`, title: "Goa trip", updated_at: now }] });
    await send({ type: "sessions_list", query: "goa", searchable: true, more: true, items: [{ id: "20261006-101500-a1", name: "Goa beaches", when: "x", count: 2 }] });
    assert.deepEqual([await page.locator("#sessions-list .session-row").count(), await shown(page, "#sessions-more")], [1, true], "what Work's search found, and Load more for the rest");
    await tab("chat").click();
    assert.deepEqual([await page.locator("#chats-list > .chat-row").count(), await page.locator("#chats-search").inputValue()], [1, "goa"], "Chat's search kept what it found, and what you typed");
    await send({ type: "sessions_list", query: "", searchable: true, items: [] });
    assert.equal(await page.evaluate(() => [...document.querySelectorAll("#sessions-host button, #side-tabs button")].filter((b) => !b.title).length), 0,
      "every button in the side bar says what it does on hover");
    await send({ type: "chatdgc_list", available: false });
    assert.deepEqual([await shown(page, "#chats-home"), await shown(page, "#side-tab-chat"), await shown(page, "#home-hub")], [false, false, true],
                     "an older CLI: no Chat tab, and the side bar goes to Home");
  } finally { await page.close(); }
});

test("a reply that searches: what it looks for while it looks, its words with no source chips, and its sources at the end", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    // Web search is always there, and the box has no switch for it (reported 2026-10-18: "it anyway uses web, so
    // let's not confuse users"): the model looks things up when an answer depends on it. Settings turns it off.
    assert.equal(await s.page.locator("#cd-search, #cd-websearch, .cd-tools .codicon-globe").count(), 0, "no web switch in the box");
    // (The Output chip is a tool too, shown only to a backend that offers artifacts: test/artifact-chat.test.mjs.)
    assert.deepEqual(await s.page.locator(".cd-tools .cd-tool").evaluateAll((tools) => tools.filter((b) => b.checkVisibility()).map((b) => b.getAttribute("aria-label"))),
                     ["Deep research", "Study"], "Deep research and Study stay");
    await s.page.locator("#cd-input").fill("Weather in Paris?");
    await s.page.keyboard.press("Enter");
    assert.equal((await s.posted("send"))[0].search, "auto", "the model's call, every message");
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "activity", messageId: M(2), kind: "searching", text: "paris weather" });
    await s.frame();
    assert.equal(await s.page.locator(".cd-activity").textContent(), "Searching the web for “paris weather”…");
    await s.send({ type: "delta", messageId: M(2), text: "Sunny [1]" });
    await s.frame();
    assert.equal(await s.page.locator(".cd-activity").count(), 0, "writing again");
    const sources = [{ n: 1, title: "Paris forecast", url: "https://www.weather.example/paris", snippet: "Sunny, 21°C, light wind." },
                     { n: 2, title: "Météo", url: "https://meteo.example/p" },
                     { n: 3, title: "BBC Weather: Paris", url: "https://bbc.example/weather/paris", snippet: "A dry week ahead." },
                     { n: 4, title: "Paris news", url: "https://news.example/paris" }];
    await s.send({ type: "message", message: { id: M(2), role: "assistant", finish: "stop", sources, searches: ["paris weather"],
      text: "Sunny and 21°C [1], dry week [2][3][9].\n\n```\nlist[1]\n```" } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame();
    // Sources only at the end (reported 2026-10-18): no chip in the words, and the marks taken out cleanly. [2][3][9] is
    // one group naming sources the reply has, so all of it goes; in code, [1] is code.
    assert.equal(await s.page.locator(".cd-body button:not(.copy), .cd-body .cd-fav, [class*='cd-cite']").count(), 0, "nothing but words in the reply (and its code block's Copy)");
    assert.equal(await s.page.locator(".cd-body p").first().textContent(), "Sunny and 21°C, dry week.");
    assert.equal(await s.page.locator("pre.code code").textContent(), "list[1]\n", "code is code");
    const button = s.page.locator(".cd-sources-button");
    assert.equal(await button.locator(".cd-fav .codicon-globe").count(), 3, "favicons off: a globe, and nothing is asked");
    await s.send({ type: "favicons", on: true });
    await s.frame();
    assert.match(await button.locator(".cd-fav img").first().getAttribute("src"),
                 /^https:\/\/www\.google\.com\/s2\/favicons\?domain=https%3A%2F%2Fwww\.weather\.example&sz=32$/, "the origin only, never the page");
    assert.equal(await button.innerText(), "Sources · 4");
    assert.equal(await button.locator(".cd-fav").count(), 3, "the sites it cited first, three at most");
    await button.click();
    const panel = s.page.locator("#cd-sources-panel");
    assert.equal(await panel.getAttribute("role"), "dialog");
    assert.equal(await panel.locator(".cd-searched").textContent(), "Searched for “paris weather”");
    assert.deepEqual(await panel.locator(".cd-sources-heading").allTextContents(), ["Cited · 3", "More results · 1"]);
    assert.deepEqual(await panel.locator(".cd-source-open").allTextContents(), ["Paris forecast", "Météo", "BBC Weather: Paris", "Paris news"]);
    assert.deepEqual(await panel.locator(".cd-source-site").allInnerTexts(), ["www.weather.example".replace("www.", ""), "meteo.example", "bbc.example", "news.example"]);
    await panel.locator(".cd-source-open").nth(3).click();
    assert.equal((await s.posted("openLink")).at(-1).target, "https://news.example/paris");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-sources.png") });
    await s.page.keyboard.press("Escape");
    assert.equal(await panel.count(), 0);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// "In ChatDGC, the mid-response source chips — let's not have them there; only show sources at the end" (reported
// 2026-10-18). The marks the model cites with stay in the reply as kept (its Sources say which were cited) and are
// taken out of what's read and copied, with the space before them; a reply's own brackets stay.
test("sources only at the end: no chips in a reply, its citation marks out cleanly (spacing, punctuation), kept in code and where they name no source, and out of Copy", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const sources = [{ n: 1, title: "2026 Italian Grand Prix report", url: "https://www.formula1.com/en/latest/italy", snippet: "Antonelli won from Russell." },
                     { n: 2, title: "F1 results", url: "https://www.espn.com/f1/results" }, { n: 3, title: "Rates", url: "https://rbi.example/rates" }];
    const text = "Kimi Antonelli won the Italian Grand Prix [1] [2].\n\n[1] At the start, and **bold**[2] next, then a list:\n\n"
      + "- Rates rose 0.5% [3], then fell [1, 2]\n- In `arr[1]` code, array[0] stays and so does [7].\n\n| City | Temp |\n|---|---|\n| Paris [1] | 21°C [2] |\n\n"
      + "Antonelli[1]won; Russell was second [2][9]!";
    // A chat opened again: its replies come as kept, marks and all.
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Who won the most recent Grand Prix?" },
      { id: M(2), role: "assistant", text, finish: "stop", sources, searches: ["latest grand prix winner"] },
      { id: M(3), role: "user", text: "And without the web?" },
      { id: M(4), role: "assistant", text: "See note [1] below: no sources, so the brackets are the reply's own.", finish: "stop" }] });
    await s.frame();
    const reply = s.page.locator(".cd-assistant").first();
    assert.equal(await s.page.locator(".cd-body button:not(.copy), .cd-body .cd-fav, [class*='cd-cite']").count(), 0, "no chip, pill or card anywhere in the words");
    assert.deepEqual(await reply.locator(".cd-body > p").allTextContents(),
                     ["Kimi Antonelli won the Italian Grand Prix.", "At the start, and bold next, then a list:", "Antonelli won; Russell was second!"]);
    assert.deepEqual(await reply.locator(".cd-body li").allTextContents(), ["Rates rose 0.5%, then fell", "In arr[1] code, array[0] stays and so does [7]."],
                     "a group naming its sources goes; code, array[0] and a number naming none stay");
    assert.deepEqual(await reply.locator(".cd-body td").allTextContents(), ["Paris", "21°C"]);
    assert.equal(await reply.locator(".cd-body code").first().textContent(), "arr[1]");
    assert.equal(await s.page.locator(".cd-assistant").last().locator(".cd-body p").textContent(), "See note [1] below: no sources, so the brackets are the reply's own.");
    // Its sources, at the end, as they were.
    const button = reply.locator(".cd-sources-button");
    assert.equal(await button.innerText(), "Sources · 3");
    await button.click();
    assert.deepEqual(await s.page.locator("#cd-sources-panel .cd-sources-heading").allTextContents(), ["Cited · 3"], "the marks still say which were cited");
    await s.page.keyboard.press("Escape");
    // Copy: the words as they read.
    await reply.locator('.cd-actions [aria-label="Copy"]').click();
    const copied = (await s.posted("copy")).at(-1).text;
    assert.doesNotMatch(copied.replace("arr[1]", "").replace("array[0]", "").replace("[7]", ""), /\[\d/, `no marks copied: ${copied}`);
    assert.match(copied, /^Kimi Antonelli won the Italian Grand Prix\.\n\nAt the start, and bold next, then a list:\n\n- Rates rose 0\.5%, then fell\n/);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a reply finishing leaves the reader where they were reading, not at its end", async (t) => {
  // A Reel take (1 Dec), then live in VS Code (3 Dec): when a reply finished, deep research's too, the chat went to its
  // end. The backend sends the message it answered once more as the reply ends ("as it ended up"), and any message of
  // yours took the chat to the end, even one already on screen. This sends what the backend sends at the end.
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const plan = { title: "Prices", steps: ["Find prices"], sites: [] };
    const report = "# Prices\n\n" + Array.from({ length: 60 }, (_, i) => `Paragraph ${i + 1} says what the prices did that year [1].`).join("\n\n");
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: true, replyId: M(2), messages: [
      { id: M(1), role: "user", text: "Solar prices", research: true },
      { id: M(2), role: "assistant", text: report, sources: [{ n: 1, title: "A", url: "https://a.example" }],
        research: { status: "checking", plan, round: 3, opened: 9, notes: [], budget: { rounds: 3, pages: 15, minutes: 5 },
                    activity: Array.from({ length: 40 }, (_, i) => ({ kind: "read", text: `Reading page ${i + 1}` })) } }] });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.frame();
    const where = await s.page.evaluate(async () => {
      const box = document.getElementById("cd-scroll");
      document.querySelector(".cd-research").scrollIntoView({ block: "start" });   // reading at the research card, as the take did
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      return box.scrollTop;
    });
    await s.send({ type: "research", messageId: M(2), research: { status: "done", check: { checked: 60, supported: 60 } } });
    await s.send({ type: "message", message: { id: M(1), role: "user", text: "Solar prices", research: true } });
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: report, finish: "stop", sources: [{ n: 1, title: "A", url: "https://a.example" }],
                                               research: { status: "done", plan, round: 3, opened: 9, notes: [], budget: { rounds: 3, pages: 15, minutes: 5 } } } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame(); await s.frame();
    const after = await s.page.evaluate(() => { const box = document.getElementById("cd-scroll"); return { top: box.scrollTop, end: box.scrollHeight - box.clientHeight }; });
    assert.ok(Math.abs(after.top - where) < 120, `stays near ${where}, not at its end (${after.top} of ${after.end})`);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("scrolling up a few pixels at a time while a reply streams stops following; at the end it follows again", async (t) => {
  // 0.52.5: "at the bottom" was anything within 48 px, so each small step up (a trackpad's) was undone by the reply's
  // next part: a deep research run sends one every moment while it writes and checks, and its report couldn't be
  // scrolled up. Moving up by any amount stops following now, and so does a wheel turned up, before it scrolls.
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const text = Array.from({ length: 80 }, (_, i) => `Paragraph ${i + 1} of the reply, long enough to fill its line.`).join("\n\n");
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: true, replyId: M(2), messages: [
      { id: M(1), role: "user", text: "Solar prices" }, { id: M(2), role: "assistant", text: text.slice(0, 2400) }] });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "delta", messageId: M(2), text: " More." }); await s.frame();
    const away = () => s.page.evaluate(() => { const b = document.getElementById("cd-scroll"); return b.scrollHeight - b.scrollTop - b.clientHeight; });
    assert.ok(await away() < 2, "it follows the reply to begin with");
    for (let k = 0; k < 10; k++) {
      await s.page.evaluate(() => { document.getElementById("cd-scroll").scrollTop -= 8; });
      await s.frame();
      await s.send({ type: "delta", messageId: M(2), text: ` Part ${k}.` });
      await s.frame();
    }
    const climbed = await away();
    assert.ok(climbed >= 70, `ten steps of 8 px up are kept, not pulled back to the end (${climbed} px from it)`);
    await s.page.evaluate(() => { const b = document.getElementById("cd-scroll"); b.scrollTop = b.scrollHeight; });
    await s.frame();
    await s.send({ type: "delta", messageId: M(2), text: "\n\nA new paragraph at the end, after the reader came back down." }); await s.frame();
    assert.ok(await away() < 2, "back at the end, it follows again");
    // A page grown shorter under a reader at its end (the browser moves them up to the new end): still following.
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: text.slice(0, 2000) } }); await s.frame();
    assert.ok(await s.page.evaluate(() => { const b = document.getElementById("cd-scroll"); return b.scrollHeight > b.clientHeight + 200; }), "still longer than the view");
    await s.send({ type: "delta", messageId: M(2), text: "\n\nAnd one more paragraph after the reply got shorter." }); await s.frame();
    assert.ok(await away() < 2, "a shorter page under the reader keeps following");
    // A wheel turned up a little, under the old 48 px, while the reply goes on: the reader stays where it took them.
    const box = await s.page.locator("#cd-scroll").boundingBox();
    await s.page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await s.page.mouse.wheel(0, -40);
    await s.frame();
    await s.send({ type: "delta", messageId: M(2), text: "\n\nA paragraph that comes as the wheel turns up." }); await s.frame();
    assert.ok(await away() > 30, `the reply's next part doesn't pull back a reader who turned the wheel up (${await away()} px from the end)`);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a deep research table's column that held only citation marks goes with them, on the chat and in its Copy", async (t) => {
  // A Reel take (1 Dec): a "Source basis" column of [n] marks was left empty once the marks went.
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const plan = { title: "Prices", steps: ["Find prices"], sites: [] };
    const report = "# Prices\n\n| Year | Price | Source basis |\n|---|---|---|\n| 2010 | $2.21/W | [4] |\n| 2024 | $0.13/W | [3][4] |\n\n"
      + "| Year | Note |\n|---|---|\n| 2010 | high [3] |";
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Solar prices", research: true },
      { id: M(2), role: "assistant", text: report, finish: "stop", sources: [{ n: 3, title: "A", url: "https://a.example" }, { n: 4, title: "B", url: "https://b.example" }],
        research: { status: "done", plan, round: 1, read: ["a"], notes: [], activity: [], check: { checked: 3, supported: 3 } } }] });
    await s.frame();
    const tables = s.page.locator(".cd-assistant .cd-body table");
    assert.deepEqual(await tables.nth(0).locator("th").allTextContents(), ["Year", "Price"], "the marks' column is gone");
    assert.deepEqual(await tables.nth(0).locator("tbody tr").first().locator("td").allTextContents(), ["2010", "$2.21/W"]);
    assert.deepEqual(await tables.nth(1).locator("th").allTextContents(), ["Year", "Note"], "a column with words stays");
    await s.page.locator('.cd-assistant .cd-actions [aria-label="Copy"]').click();
    assert.equal((await s.posted("copy")).at(-1).text, "# Prices\n\n| Year | Price |\n| --- | --- |\n| 2010 | $2.21/W |\n| 2024 | $0.13/W |\n\n"
      + "| Year | Note |\n|---|---|\n| 2010 | high |");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a deep research report reads without its citation marks, on the chat, in its reader and in its Copy; its sources are at its end", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const plan = { title: "Rates", steps: ["Find the rate"], sites: [] };
    const report = "# Rates\n\n## Today\n\nThe repo rate is 6.5% [1]. It held in October [1][2].\n\n```\nrate[1] = 6.5\n```";
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "The RBI rate", research: true },
      { id: M(2), role: "assistant", text: report, finish: "stop", sources: [{ n: 1, title: "RBI", url: "https://rbi.example" }, { n: 2, title: "News", url: "https://news.example" }],
        research: { status: "done", plan, round: 1, read: ["a"], notes: [{ n: 1, title: "RBI", url: "u", note: "x" }], activity: [], check: { checked: 2, supported: 2 } } }] });
    await s.frame();
    assert.deepEqual(await s.page.locator(".cd-assistant .cd-body p").allTextContents(), ["The repo rate is 6.5%. It held in October."]);
    assert.equal(await s.page.locator(".cd-assistant .cd-sources-button").innerText(), "Sources · 2");
    await s.page.locator(".cd-assistant").getByRole("button", { name: "Open report" }).click();
    assert.deepEqual(await s.page.locator("#cd-reader .cd-reader-text p").allTextContents(), ["The repo rate is 6.5%. It held in October."]);
    assert.equal(await s.page.locator("#cd-reader .cd-reader-sources .cd-source").count(), 2, "the reader's sources, at its side");
    await s.page.keyboard.press("Escape");
    await s.page.locator('.cd-assistant .cd-actions [aria-label="Copy"]').click();
    assert.equal((await s.posted("copy")).at(-1).text, "# Rates\n\n## Today\n\nThe repo rate is 6.5%. It held in October.\n\n```\nrate[1] = 6.5\n```",
                 "the report's Markdown, its code as written");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("pictures from the web: a strip above the answer as it streams, each with its site, and one opened larger", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const att = (c) => "att_" + c.repeat(32);
    const picture = (c, i, extra = {}) => ({ id: att(c), kind: "image", mime: "image/jpeg", title: `Hagia Sophia ${i}`,
      url: `https://site${i}.example/page`, site: `site${i}.example`, image: `https://img${i}.example/full.jpg`, ...extra });
    await s.send({ type: "opened", conversation: conversation({ title: "Hagia Sophia" }), earlier: 0, busy: false, messages: [] });
    await s.page.locator("#cd-input").fill("What does the inside of the Hagia Sophia look like?");
    await s.page.keyboard.press("Enter");
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "delta", messageId: M(2), text: "The dome seems to float" });
    await s.frame();
    assert.equal(await s.page.locator(".cd-pictures").count(), 0, "none until the reply has some");
    const images = { query: "Hagia Sophia interior", items: [picture("a", 0), picture("b", 1, { title: "" }), picture("c", 2), picture("d", 3)] };
    await s.send({ type: "images", messageId: M(2), images });
    await s.frame();
    const strip = s.page.locator(".cd-assistant .cd-pictures");
    assert.equal(await strip.getAttribute("aria-label"), "Images from the web for “Hagia Sophia interior”");
    assert.deepEqual(await strip.locator(".cd-picture-site").allTextContents(), ["site0.example", "site1.example", "site2.example", "site3.example"]);
    // In its fold (0.51: a reply's pictures fold away under one header row), still above the answer.
    assert.equal(await s.page.locator(".cd-assistant > .pic-fold:has(> .pic-fold-body > .cd-pictures) + .cd-body").count(), 1, "above the answer");
    assert.deepEqual((await s.posted("image")).map((m) => m.id), [att("a"), att("b"), att("c"), att("d")], "each asked for once, by id");
    const png = await s.page.evaluate(() => { const c = document.createElement("canvas"); c.width = 160; c.height = 120;
      c.getContext("2d").fillRect(0, 0, 160, 120); return c.toDataURL("image/png"); });
    for (const c of "abc") await s.send({ type: "image", id: att(c), data: png });
    await s.send({ type: "image", id: att("d"), error: "That image is no longer there." });
    const kept = await s.page.locator('.cd-pictures img[data-att="' + att("a") + '"]').elementHandle();
    await s.send({ type: "delta", messageId: M(2), text: " above the nave." });
    await s.frame();
    assert.equal(await s.page.locator(".cd-picture").count(), 3, "one that can't be shown leaves the strip");
    assert.equal(await kept.evaluate((n) => n.isConnected && n.src.startsWith("data:image/png")), true,
                 "the strip isn't drawn again as the reply streams: no flicker");
    assert.equal(await s.page.locator(".cd-picture").nth(1).getAttribute("aria-label"), "Image, from site1.example: view larger");
    await s.send({ type: "message", message: { id: M(2), role: "assistant", finish: "stop", images,
      text: "The dome seems to float above the nave." } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame();
    assert.equal((await s.posted("image")).length, 5, "the one refused while it was written is asked for once more");
    await s.send({ type: "image", id: att("d"), error: "That image is no longer there." });
    await s.frame();
    assert.equal(await s.page.locator(".cd-picture").count(), 3, "the saved reply shows them the same way");
    assert.equal((await s.posted("image")).length, 5, "and nothing else is asked twice");
    // One opened larger: what it is, the site, the page it's on, and that the model hasn't seen it.
    await s.page.locator(".cd-picture").nth(2).click();
    const view = s.page.locator("#cd-picture-view");
    assert.equal(await view.getAttribute("role"), "dialog");
    assert.equal(await view.locator(".cd-lightbox-title").textContent(), "Hagia Sophia 2");
    assert.equal(await view.locator(".cd-lightbox-count").textContent(), "3 / 3");
    assert.equal(await view.locator(".cd-source-site").innerText(), "site2.example");
    assert.equal(await view.locator(".cd-lightbox-note").textContent(), "From an image search for “Hagia Sophia interior”: the model hasn't seen it.");
    assert.equal(await view.locator(".cd-lightbox-frame img").evaluate((i) => i.src.startsWith("data:image/png")), true);
    await view.locator("button", { hasText: "Open page" }).click();
    assert.equal((await s.posted("openLink")).at(-1).target, "https://site2.example/page", "the page, not the picture");
    await s.page.keyboard.press("ArrowRight");
    assert.equal(await view.locator(".cd-lightbox-count").textContent(), "1 / 3", "round to the first");
    await view.locator('button[aria-label="Previous image"]').click();
    assert.equal(await view.locator(".cd-lightbox-title").textContent(), "Hagia Sophia 2");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-pictures-view.png") });
    await s.page.keyboard.press("Escape");
    assert.equal(await view.count(), 0);
    assert.equal(await s.page.evaluate(() => document.activeElement?.getAttribute("aria-label")), "Hagia Sophia 2, from site2.example: view larger",
                 "focus goes back to the picture it came from");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-pictures.png") });
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("branch in new chat: on every reply, never in a temporary chat, and the branch says where it came from", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const FROM = `chat_${"b".repeat(32)}`;
    await s.send({ type: "opened", conversation: conversation({ title: "Goa trip" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Plan Goa" }, { id: M(2), role: "assistant", text: "Beaches first.", finish: "stop" },
      { id: M(3), role: "user", text: "Day two?" }, { id: M(4), role: "assistant", text: "Old Goa.", finish: "stop" }] });
    const branches = s.page.locator('button[aria-label="Branch in new chat"]');
    assert.equal(await branches.count(), 2, "one on each reply");
    await branches.first().click();
    assert.deepEqual(await s.posted("branch"), [{ type: "branch", messageId: M(2) }]);
    await s.send({ type: "turn", state: "started", replyId: M(6) });
    await s.frame();
    assert.equal(await branches.first().isDisabled(), true, "not while a reply is being written");
    await s.send({ type: "turn", state: "ended", replyId: M(6) });
    await s.send({ type: "opened", conversation: conversation({ temporary: true }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Hi" }, { id: M(2), role: "assistant", text: "Hello.", finish: "stop" }] });
    assert.equal(await branches.count(), 0, "a temporary chat isn't kept, so it can't be branched");
    await s.send({ type: "opened", conversation: conversation({ title: "Branch \u00b7 Goa trip",
      branched: { from: FROM, title: "Goa trip", at: M(2), created_at: "2026-10-10T18:00:00Z" } }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Plan Goa" }, { id: M(2), role: "assistant", text: "Beaches first.", finish: "stop" },
      { id: M(7), role: "user", text: "What about the north?" }, { id: M(8), role: "assistant", text: "Arambol.", finish: "stop" }] });
    const line = s.page.locator(".cd-branched");
    assert.equal(await line.textContent(), "Branched from Goa trip");
    assert.equal(await s.page.evaluate(() => document.querySelector(".cd-branched").previousElementSibling.dataset.id), M(2),
                 "right after the reply it branched from");
    await line.locator("button").click();
    assert.deepEqual(await s.posted("openChat"), [{ type: "openChat", id: FROM }]);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-branch.png") });
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("projects in a chat's tab: the project's page, its settings, and the project a chat is in, in its header", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const P = `proj_${"c".repeat(32)}`, att = (c) => "att_" + c.repeat(32);
    const project = { id: P, name: "Goa trip", color: "teal", instructions: "Budget traveller. Prices in rupees.", memory: "shared", chats: 2,
      files: [{ id: att("a"), kind: "document", name: "itinerary.pdf", size: 52000, chars: 4000 }, { id: att("b"), kind: "text", name: "Hotel", size: 40, chars: 40 }] };
    await s.send({ type: "opened", conversation: conversation({ project: P }), earlier: 0, busy: false, messages: [], project });
    await s.frame();
    assert.equal(await s.page.locator(".cd-project-name").textContent(), "Goa trip");
    assert.equal(await s.page.locator("#cd-title").textContent(), "Goa trip", "the header names the project, not a chat yet");
    assert.equal(await s.page.locator(".cd-project-head .project-icon").getAttribute("data-color"), "teal");
    assert.equal(await s.page.locator(".cd-project-card").first().textContent(), "InstructionsBudget traveller. Prices in rupees.");
    assert.deepEqual(await s.page.locator(".cd-project-chips .cd-chip-name").allTextContents(), ["itinerary.pdf", "Hotel"]);
    assert.equal(await s.page.locator(".cd-project-memory").textContent(), "Memory: shared with your other chats, Work and Pips.");
    assert.equal(await s.page.locator("#cd-input").getAttribute("data-placeholder"), "New chat in Goa trip");
    assert.equal(await s.page.locator("#cd-temp-toggle").isHidden(), true, "a project's chat is kept: never temporary");
    assert.equal(await s.page.locator("#cd-crumb").isHidden(), true, "on its own page, the page is the project");
    assert.deepEqual(await s.posted("projectChats"), [{ type: "projectChats", id: P }], "its chats, asked for once");
    await s.send({ type: "projectChats", project: P, items: [{ id: `chat_${"d".repeat(32)}`, title: "Where we stay", preview: "Casa Anjuna, ₹3,000 a night." }] });
    await s.frame();
    await s.page.locator(".cd-project-chat").click();
    assert.deepEqual(await s.posted("openChat"), [{ type: "openChat", id: `chat_${"d".repeat(32)}` }]);
    await s.page.locator(".cd-project-files button", { hasText: "Add files" }).click();
    await s.page.locator('.cd-project-chips button[aria-label="Remove Hotel"]').click();
    assert.deepEqual(await s.posted("projectAddFiles"), [{ type: "projectAddFiles", id: P }]);
    assert.deepEqual(await s.posted("projectRemoveFile"), [{ type: "projectRemoveFile", id: P, fileId: att("b") }]);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-project-page.png") });
    // Settings: name, colour, instructions, memory; Save, and a refused save can be fixed and saved again.
    await s.page.locator('.cd-project-head button[aria-label="Space settings"]').click();
    const panel = s.page.locator("#cd-project-panel");
    assert.equal(await panel.getAttribute("aria-label"), "Space settings");
    await panel.locator("#cd-project-name").fill("Goa, December");
    await panel.locator('input[name="cd-project-color"][value="orange"]').check();
    await panel.locator("#cd-project-instructions").fill("Vegetarian food only.");
    await panel.locator('input[name="cd-project-memory"][value="project"]').check();
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-project-settings.png") });
    await panel.locator("button", { hasText: "Save" }).click();
    assert.deepEqual(await s.posted("projectSave"), [{ type: "projectSave", id: P, name: "Goa, December", color: "orange",
                                                       instructions: "Vegetarian food only.", memory: "project" }]);
    assert.equal(await panel.locator("button", { hasText: "Save" }).isDisabled(), true);
    await s.send({ type: "error", message: "Give the project a name." });
    assert.equal(await panel.locator("button", { hasText: "Save" }).isDisabled(), false, "refused: fix it and save again");
    await panel.locator("button", { hasText: "Save" }).click();
    await s.send({ type: "projectSaved", project: { ...project, name: "Goa, December", color: "orange", memory: "project" } });
    await s.frame();
    assert.equal(await panel.count(), 0, "saved: the panel closes");
    assert.equal(await s.page.locator(".cd-project-name").textContent(), "Goa, December");
    assert.match(await s.page.locator(".cd-project-memory").textContent(), /this space's only/);
    await s.page.locator('.cd-project-head button[aria-label="Space settings"]').click();
    await panel.locator("button", { hasText: "Delete space…" }).click();
    assert.deepEqual(await s.posted("projectDelete"), [{ type: "projectDelete", id: P, name: "Goa, December", chats: 2 }]);
    await s.page.keyboard.press("Escape");
    // A chat in the project: its name in the header, which opens the project's page.
    await s.send({ type: "opened", conversation: conversation({ title: "Where we stay", project: P }), earlier: 0, busy: false,
      messages: [{ id: M(1), role: "user", text: "Where?" }, { id: M(2), role: "assistant", text: "Casa Anjuna.", finish: "stop" }] });
    await s.frame();
    assert.equal(await s.page.locator("#cd-crumb").isVisible(), true);
    assert.equal(await s.page.locator("#cd-crumb .cd-crumb-name").textContent(), "Goa, December");
    await s.page.locator("#cd-crumb").click();
    assert.deepEqual(await s.posted("openProject"), [{ type: "openProject", id: P }]);
    await s.send({ type: "projects", projects: [{ ...project, name: "Goa 2026" }] });
    assert.equal(await s.page.locator("#cd-crumb .cd-crumb-name").textContent(), "Goa 2026", "renamed anywhere: shown here");
    await s.send({ type: "changed", summary: { project: null } });
    assert.equal(await s.page.locator("#cd-crumb").isHidden(), true, "moved out: no project");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the home's projects: a New project, each project's chats under it, and a chat dragged into one", async (t) => {
  if (skipOrFail(t)) return;
  const { html, mainJs, markdownJs } = panelHtml();
  const page = await browser.newPage({ viewport: { width: 380, height: 760 } });
  try {
    await page.setContent(html, { waitUntil: "load" });
    await page.addStyleTag({ content: `:root { --vscode-font-family: system-ui, sans-serif; ${THEMES["dark-modern"]} }` });
    await page.evaluate(([mjs, mdjs]) => {
      document.documentElement.dataset.chatPlace = "home";
      window.__posted = []; window.__state = undefined;
      window.acquireVsCodeApi = () => ({ postMessage: (m) => window.__posted.push(m), getState: () => window.__state,
                                         setState(s) { window.__state = s; } });
      window.DgcPips = { mount: () => ({ setVisible() {}, navigate() {} }) };
      eval(mdjs + "\nglobalThis.DgcMarkdown = DgcMarkdown;");
      eval(mjs);
    }, [mainJs, markdownJs]);
    const send = (d) => page.evaluate((x) => window.dispatchEvent(new MessageEvent("message", { data: x })), d);
    const posted = (type) => page.evaluate((t) => window.__posted.filter((m) => m.type === t), type);
    const now = new Date().toISOString(), P = `proj_${"c".repeat(32)}`, C = `chat_${"b".repeat(32)}`;
    await send({ type: "chatdgc_list", available: true, total: 1, items: [{ id: C, title: "Beach ideas", updated_at: now, preview: "Baga." }] });
    await send({ type: "chatdgc_projects", projects: [] });
    await page.locator("#side-tab-chat").click();
    assert.equal(await page.locator("#projects-home").isVisible(), true);
    assert.equal(await page.locator("#chats-sub").isHidden(), true, "no projects: no need to split your chats");
    await page.locator(".project-start").click();
    assert.deepEqual(await posted("chatdgcProjectNew"), [{ type: "chatdgcProjectNew" }]);
    await send({ type: "chatdgc_projects", projects: [{ id: P, name: "<b>Goa</b> trip", color: "teal", chats: 2, files: [], memory: "shared" }] });
    const row = page.locator(".project-row");
    assert.equal(await row.locator(".project-name").textContent(), "<b>Goa</b> trip", "words, never markup");
    assert.equal(await row.locator(".project-count").textContent(), "2");
    assert.equal(await page.locator("#chats-sub").isVisible(), true);
    await row.locator(".project-name").click();
    assert.deepEqual(await posted("chatdgcProjectOpen"), [{ type: "chatdgcProjectOpen", id: P }], "its page");
    await row.locator(".project-toggle").click();
    assert.deepEqual(await posted("chatdgcProjectChats"), [{ type: "chatdgcProjectChats", id: P }]);
    assert.equal(await page.locator(".project-chats .project-empty").textContent(), "Loading…");
    await send({ type: "chatdgc_project_chats", project: P, items: [{ id: `chat_${"d".repeat(32)}`, title: "Where we stay", updated_at: now }] });
    assert.deepEqual(await page.locator(".project-chats .session-name").allTextContents(), ["Where we stay"]);
    assert.equal(await page.evaluate(() => window.__state?.projectsOpen?.length), 1, "kept open across a reload");
    if (process.env.DGC_SHOTS) await page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-home-projects.png") });
    await page.locator("#chats-list .chat-row").dragTo(row);
    assert.deepEqual(await posted("chatdgcMove"), [{ type: "chatdgcMove", id: C, project: P }], "dragged in");
    await page.locator(".project-chats .chat-row").dragTo(page.locator("#chats-list"));
    assert.deepEqual((await posted("chatdgcMove")).at(-1), { type: "chatdgcMove", id: `chat_${"d".repeat(32)}`, project: "" }, "and out");
    await send({ type: "chatdgc_list", available: true, query: "where", items: [{ id: `chat_${"d".repeat(32)}`, title: "Where we stay", updated_at: now, project: P }] });
    assert.equal(await page.locator("#projects-home").isHidden(), true, "searching: the results, each saying its project");
    assert.match(await page.locator("#chats-list .chat-project").textContent(), /Goa/);
    assert.equal(await page.evaluate(() => [...document.querySelectorAll("#sessions-host button")].filter((b) => !b.title).length), 0);
  } finally { await page.close(); }
});

test("a Library file in the box goes by id, and a file deleted from the Library says so where it was sent", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const att = (c) => "att_" + c.repeat(32), FROM = `chat_${"e".repeat(32)}`;
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Check these", attachments: [
        { id: att("a"), kind: "image", name: "old.png", size: 900, removed: true },
        { id: att("b"), kind: "document", name: "budget.csv", size: 15, chars: 15, removed: true }] },
      { id: M(2), role: "assistant", text: "Done.", finish: "stop" }] });
    assert.equal(await s.page.locator(".cd-user .cd-thumb").count(), 0, "a deleted image isn't asked for");
    assert.deepEqual(await s.page.locator(".cd-user .cd-sent .cd-chip-about").allTextContents(), ["deleted from your Library", "deleted from your Library"]);
    const item = { kind: "library", fileKind: "document", name: "itinerary.pdf", size: 52000, chars: 4000, conversation_id: FROM, attachment_id: att("c") };
    await s.send({ type: "attached", items: [item, item] });
    assert.deepEqual(await s.page.locator("#cd-chips .cd-chip-name").allTextContents(), ["itinerary.pdf"], "once, however often it's chosen");
    assert.equal(await s.page.locator("#cd-chips .codicon-file-text").count(), 1, "its own kind's icon");
    await s.page.locator("#cd-input").fill("Summarize it");
    await s.page.keyboard.press("Enter");
    assert.deepEqual((await s.posted("send"))[0].attachments, [{ kind: "library", name: "itinerary.pdf", conversation_id: FROM, attachment_id: att("c") }]);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// The Library in its editor tab: the page src/chatdgc.ts serves, its scripts in the page's own order, on a host these
// tests play by hand (each message as src/chatdgc.ts would say it). One module (media/library.js) draws it here and in
// the side bar; what it holds, in both, is library-v2-browser.test.mjs. Here: what it asks the host and when, that a
// name is always words, and that an answer to something since replaced is dropped.
function libraryHtml() {
  const source = readFileSync(join(root, "src/chatdgc.ts"), "utf8");
  const raw = source.slice(source.indexOf("export function libraryDocument")).match(/return `(<!doctype html>[\s\S]*?<\/html>)`;/)[1];
  const js = [...raw.matchAll(/asset\("media\/((?:shared\/)?[\w-]+\.js)"\)/g)].map((m) => readFileSync(join(root, "media", m[1]), "utf8")).join("\n");
  const doc = raw.replace(/<link [^>]*>/g, "").replace(/<script [^>]*><\/script>/g, "").replace(/\$\{[^}]*\}/g, "").replace("font-src ;", "font-src data:;");
  const codicon = readFileSync(join(root, "media/codicon.css"), "utf8").replace(/url\([^)]*codicon\.ttf[^)]*\)/,
    `url("data:font/ttf;base64,${readFileSync(join(root, "media/codicon.ttf")).toString("base64")}")`);
  const css = readStylesheet(join(root, "media/main.css")).replace(/@import[^;]*;/, "");
  const own = readFileSync(join(root, "media/chatdgc.css"), "utf8");
  return { html: doc.replace("</head>", `<style>${codicon}</style><style>${css}</style><style>${own}</style></head>`), js };
}
/** Opens it. `offers`: which tabs this DGC keeps (artifacts, widgets, images, videos; Files always), said as the host says them. */
async function openLibraryPage(offers = {}) {
  const { html, js } = libraryHtml();
  const page = await browser.newPage({ viewport: { width: 900, height: 700 } });
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.setContent(html, { waitUntil: "load" });
  await page.addStyleTag({ content: `:root { --vscode-font-family: system-ui, sans-serif; ${THEMES["dark-modern"]} }` });
  await page.evaluate((code) => {
    window.__posted = []; window.__state = undefined;
    window.acquireVsCodeApi = () => ({ postMessage: (m) => window.__posted.push(m), getState: () => window.__state, setState(s) { window.__state = s; } });
    eval(code);
  }, js);
  const send = (d) => page.evaluate((x) => window.dispatchEvent(new MessageEvent("message", { data: x })), d);
  const posted = (type) => page.evaluate((t) => window.__posted.filter((m) => m.type === t), type);
  for (const [tab, type] of [["widgets", "widgetsOffered"], ["images", "workImagesOffered"], ["artifacts", "artifactsOffered"], ["videos", "videosOffered"]]) await send({ type, on: offers[tab] === true });
  const tabs = () => page.locator('#library-tabs [role="tab"]:not([hidden])').allTextContents();
  /** A filter's menu, opened: its rows' words. pick(which, label) chooses one. */
  const menu = async (which) => { await page.click(`#library-filter-${which}`); await page.waitForSelector(".dgc-pop .dgc-menu-row"); return page.locator(".dgc-pop .dgc-menu-label").allTextContents(); };
  const pick = async (which, label) => { if (!(await page.locator(".dgc-pop").count())) await menu(which); await page.locator(".dgc-pop .dgc-menu-row", { hasText: label }).first().click(); await page.waitForTimeout(250); };
  const names = () => page.locator("#library-list .lib-row-name").allTextContents();
  const metas = () => page.locator("#library-list .lib-row-meta").allTextContents();
  const status = async () => (await page.locator("#library-status").isHidden() ? "" : page.locator("#library-status").textContent());
  return { page, errors, send, posted, tabs, menu, pick, names, metas, status };
}

test("the Library's Files: every file you attached, by kind, searched by name, each with its actions", async (t) => {
  if (skipOrFail(t)) return;
  const { page, errors, send, posted, tabs, menu, pick, names, metas, status } = await openLibraryPage();
  try {
    assert.deepEqual(await posted("ready"), [{ type: "ready" }]);
    assert.deepEqual(await tabs(), ["Files"], "a DGC that keeps only files");
    assert.equal(await page.locator("#library-tabs").isHidden(), true, "one tab is no tab bar");
    assert.equal(await status(), "Loading…");
    assert.equal((await posted("list")).length, 0, "the files come with ready's own answer: not asked for twice");
    const today = new Date().toISOString();
    const files = [
      { source: "chat", chat_id: `chat_${"a".repeat(32)}`, id: `att_${"1".repeat(32)}`, name: "sign.png", kind: "image", type: "image", size: 7000, created_at: today, chat_title: "Sign" },
      { source: "chat", chat_id: `chat_${"b".repeat(32)}`, id: `att_${"2".repeat(32)}`, name: '<img src=x onerror="window.__owned=1">.pdf', kind: "document", type: "pdf", size: 52000, created_at: "2026-01-02T10:00:00Z", chat_title: "Visa <b>x</b>", project_name: "Travel" },
      { source: "project", project_id: `proj_${"c".repeat(32)}`, id: `att_${"3".repeat(32)}`, name: "Hotel", kind: "text", type: "text", size: 40, created_at: today, project_name: "Goa trip" }];
    await send({ type: "library", files, total: 3, next: 3, counts: { image: 1, pdf: 1, text: 1, document: 0 } });
    assert.deepEqual(await names(), ["sign.png", '<img src=x onerror="window.__owned=1">.pdf', "Hotel"]);
    assert.equal(await page.evaluate(() => document.querySelectorAll("#library-list img:not([data-pic]), #library-list b").length + (window.__owned || 0)), 0, "names are words");
    const said = await metas();
    assert.deepEqual([said[0], said[2]], ["in Sign · now · Image · 7 KB", "in Goa trip · now · Pasted text · 40 B"]);
    assert.match(said[1], /^in Visa <b>x<\/b> · \d+(mo|y) · PDF · 51 KB · Travel$/);
    assert.deepEqual(await menu("kind"), ["All", "Images", "PDFs", "Pasted text"], "only the kinds there are");
    await page.keyboard.press("Escape"); await page.waitForTimeout(200);
    assert.deepEqual((await posted("image")).map((m) => m.file.id), [`att_${"1".repeat(32)}`], "an image's preview, asked for by id");
    await send({ type: "image", id: `att_${"1".repeat(32)}`, data: "data:image/png;base64,iVBORw0KGgo=" });
    assert.equal(await page.locator("#library-list .lib-row-thumb img").getAttribute("src"), "data:image/png;base64,iVBORw0KGgo=");
    await send({ type: "image", id: `att_${"1".repeat(32)}`, data: "javascript:alert(1)" });
    assert.equal(await page.locator('#library-list img[src^="javascript"]').count(), 0, "only a picture's own data is ever shown");
    if (process.env.DGC_SHOTS) await page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-library.png") });
    const second = page.locator("#library-list .lib-row").nth(1);
    for (const label of ["Open the chat it's in", "Use in a new chat", "Save a copy…", "Add a copy to a space…", "Delete from your Library…"]) {
      await second.locator(`button[aria-label="${label}"]`).click();
    }
    // (Open, Save a copy… and Delete are three of the eight an item's menu has: they ask the host its one way, itemAct,
    // naming the file by its id and its chat. Use in a new chat and Add a copy to a project… are a file's own.)
    assert.deepEqual((await page.evaluate(() => window.__posted.filter((m) => m.file || m.type === "itemAct"))).map((m) => (m.type === "itemAct" ? [m.act, m.item] : [m.type, m.file.id])),
      [["image", `att_${"1".repeat(32)}`], ...["open", "use", "save", "toProject", "remove"].map((type) => (type === "use" || type === "toProject" ? [type, `att_${"2".repeat(32)}`]
        : [type, { kind: "file", id: `att_${"2".repeat(32)}`, source: "chat", chat_id: `chat_${"b".repeat(32)}` }]))]);
    assert.equal(await page.locator("#library-list .lib-row").nth(2).locator('button[aria-label^="Open the space"]').getAttribute("aria-label"), "Open the space Goa trip");
    await pick("kind", "PDFs");
    assert.deepEqual((await posted("list")).at(-1), { type: "list", query: "", kind: "pdf", offset: 0 });
    assert.equal(await page.evaluate(() => window.__state?.library?.filters?.files?.kind), "pdf", "remembered");
    await send({ type: "library", files: [files[1]], total: 2, next: 1, counts: { pdf: 2 } });
    await page.locator("#library-load").click();
    assert.deepEqual((await posted("list")).at(-1), { type: "list", query: "", kind: "pdf", offset: 1 });
    await send({ type: "library", files: [{ ...files[1], id: `att_${"4".repeat(32)}`, name: "older.pdf" }], total: 2, next: null, counts: { pdf: 2 } });
    assert.equal(await page.locator("#library-list .lib-row").count(), 2, "the next page adds to the list");
    assert.equal(await page.locator("#library-load").isHidden(), true);
    await page.locator("#library-search").fill("tax");
    // The search waits for typing to pause: wait for its request rather than a fixed time, which fails on a busy machine.
    await page.waitForFunction(() => window.__posted.filter((m) => m.type === "list").at(-1)?.query === "tax", null, { timeout: 5000 });
    assert.deepEqual((await posted("list")).at(-1), { type: "list", query: "tax", kind: "pdf", offset: 0 });
    await send({ type: "library", files: [], total: 0, next: null, counts: { pdf: 0 } });
    assert.equal(await status(), "No file named like “tax”.");
    await send({ type: "error", message: "That file is no longer in your Library." });
    assert.equal(await status(), "That file is no longer in your Library.");
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the Library's Images: every image DGC made or kept, on every surface, asked for a page at a time; a late answer is dropped", async (t) => {
  if (skipOrFail(t)) return;
  const { page, errors, send, posted, tabs, pick, names, metas } = await openLibraryPage({ images: true });
  try {
    const hour = (h) => new Date(Date.now() - h * 3600000).toISOString();
    assert.deepEqual(await tabs(), ["Images", "Files"]);
    assert.equal(await page.locator("#library-tab-images").getAttribute("aria-selected"), "true", "the first tab this DGC keeps is the one it opens on");
    await send({ type: "library", files: [], total: 0, next: null, counts: {} });
    assert.equal((await posted("workImages")).length, 1, "asked once, when its tab came on screen");
    const ask = (await posted("workImages")).at(-1);
    assert.deepEqual({ ...ask, seq: undefined }, { type: "workImages", query: "", offset: 0, limit: 60, seq: undefined }, "every surface: no `surface` is named");
    const fox = { path: '/home/me/app/assets/generated/fox <img src=x onerror="window.__owned=1">.png', rel: 'assets/generated/fox <img src=x onerror="window.__owned=1">.png', prompt: 'a red fox <b>in</b> snow',
                  generator_name: "ComfyUI on gpu-box", project: "/home/me/app", created_at: hour(0.5), width: 768, height: 320, bytes: 46000, surface: "work",
                  made_by: { kind: "session", id: "20261106-101500-a1", name: 'Snow <i>scenes</i>' } };
    const owl = { ...fox, path: "/home/me/.dgc/images/kept/owl.png", rel: "", prompt: "An owl", title: "The barn owl", why: "For the bird count", kept: true, surface: "pip", created_at: hour(2),
                  made_by: { kind: "pip", id: "pip_" + "b".repeat(32), name: "Bird counter" }, generator_name: "", project: "" };
    await send({ type: "workImages", seq: ask.seq, offset: 0, images: [fox, owl], total: 3, next: 2 });
    assert.deepEqual(await names(), ['a red fox <b>in</b> snow', "The barn owl"], "a made image by its words, a kept one by its title");
    assert.equal(await page.evaluate(() => document.querySelectorAll("#library-list img:not([data-pic]), #library-list b, #library-list i").length + (window.__owned || 0)), 0, "names are words");
    assert.deepEqual(await metas(), ["made by Snow <i>scenes</i> · 30m · 768×320 · 45 KB · ComfyUI on gpu-box · app", "kept by Bird counter · 2h · 768×320 · 45 KB"]);
    assert.match(await page.locator("#library-list .lib-row").nth(1).locator(".lib-row-name").getAttribute("data-more"), /For the bird count/, "why it was kept, one hover away (its name's label)");
    assert.deepEqual((await posted("workImage")).map((m) => m.path), [fox.path, owl.path], "each preview asked for by its path");
    await send({ type: "workImageData", path: fox.path, data: "data:image/png;base64,iVBORw0KGgo=" });
    assert.equal(await page.locator("#library-list .lib-row-thumb img").first().getAttribute("src"), "data:image/png;base64,iVBORw0KGgo=");
    for (const label of ["Open the image", "Reveal in file manager", "Save a copy…", "Save to project…"]) await page.locator("#library-list .lib-row").first().locator(`button[aria-label="${label}"]`).click();
    assert.deepEqual((await page.evaluate(() => window.__posted.filter((m) => m.type === "itemAct" || /^workImage(Open|Reveal|Save|ToProject)$/.test(m.type)))).map((m) => (m.type === "itemAct" ? [m.act, m.item] : [m.type, m.path])),
      [...["open", "reveal", "save"].map((act) => [act, { kind: "image", path: fox.path }]), ["workImageToProject", fox.path]], "the three an item's menu has ask its one way (itemAct); Save to project… is an image's own");
    if (process.env.DGC_SHOTS) await page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-library-images.png") });
    // Show more: the next page, added to the list.
    await page.locator("#library-load").click();
    const next = (await posted("workImages")).at(-1);
    assert.deepEqual([next.offset, next.seq], [2, ask.seq], "the next page of the same list");
    await send({ type: "workImages", seq: next.seq, offset: 2, images: [{ ...fox, path: "/home/me/app/assets/generated/hare.png", prompt: "a hare" }], total: 3, next: null });
    assert.deepEqual(await names(), ['a red fox <b>in</b> snow', "The barn owl", "a hare"]);
    assert.equal(await page.locator("#library-load").isHidden(), true);
    // One maker: the host is asked for that surface. An answer to what was asked before is dropped.
    await pick("maker", "Pips");
    const pips = (await posted("workImages")).at(-1);
    assert.deepEqual([pips.surface, pips.offset, pips.seq > ask.seq], ["pip", 0, true]);
    await send({ type: "workImages", seq: ask.seq, offset: 0, images: [fox], total: 1, next: null });
    assert.equal((await names()).includes("The barn owl"), true, "a late answer to the older list changes nothing");
    await send({ type: "workImages", seq: pips.seq, offset: 0, images: [owl], total: 1, next: null });
    assert.deepEqual(await names(), ["The barn owl"]);
    // A backend that stops listing images: the tab goes, and the Library is on what it still keeps.
    await send({ type: "workImagesOffered", on: false });
    assert.deepEqual(await tabs(), ["Files"]);
    assert.equal(await page.locator("#library-tab-files").getAttribute("aria-selected"), "true");
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the Library's Widgets: a tab of their own once the backend keeps them, each to open beside you, see its chat, or delete", async (t) => {
  if (skipOrFail(t)) return;
  const { page, errors, send, posted, tabs, names, metas, status } = await openLibraryPage();
  try {
    await send({ type: "library", files: [], total: 0, next: null, counts: {} });
    assert.deepEqual(await tabs(), ["Files"], "not before the backend says it keeps them");
    await send({ type: "artifactsOffered", on: true }); await send({ type: "widgetsOffered", on: true });
    assert.deepEqual(await tabs(), ["Artifacts", "Widgets", "Files"]);
    // Opened from a chat's Widgets list ("Open the Library"): on its Widgets tab.
    await send({ type: "view", view: "widgets" });
    assert.equal(await page.locator("#library-tab-widgets").getAttribute("aria-selected"), "true");
    assert.deepEqual((await posted("widgets")).at(-1), { type: "widgets", query: "", offset: 0 });
    assert.equal(await page.evaluate(() => window.__state?.library?.tab), "widgets", "remembered");
    assert.equal(await page.locator("#library-search").getAttribute("placeholder"), "Search widgets");
    assert.deepEqual(await page.locator("#library-filters .lib-filter .dgc-folder-k").allTextContents(), ["By"], "its filter is the maker");
    const w = { chat_id: `chat_${"a".repeat(32)}`, id: `wg_${"1".repeat(16)}`, message_id: M(2), title: "EMI <b>calculator</b>",
                created_at: new Date().toISOString(), chat_title: "Home loan" };
    await send({ type: "artifacts", items: [] });
    await send({ type: "widgets", widgets: [w], total: 1, next: null });
    assert.deepEqual(await names(), ["EMI <b>calculator</b>"], "a name is words");
    assert.deepEqual(await metas(), ["made by Home loan · now · Interactive"]);
    if (process.env.DGC_SHOTS) await page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-library-widgets.png") });
    for (const label of ["Open it beside you", "Open the chat it's in", "Delete the widget…"]) await page.locator(`#library-list button[aria-label="${label}"]`).click();
    assert.deepEqual((await page.evaluate(() => window.__posted.filter((m) => m.widget || m.type === "itemAct"))).map((m) => (m.type === "itemAct" ? [m.act, m.item] : [m.type, m.widget.id])),
                     [["open", { kind: "widget", id: w.id, chat_id: w.chat_id }], ["widgetChat", w.id], ["remove", { kind: "widget", id: w.id, chat_id: w.chat_id }]]);
    await page.locator("#library-search").fill("tip");
    await page.waitForFunction(() => window.__posted.filter((m) => m.type === "widgets").at(-1)?.query === "tip", null, { timeout: 5000 });
    assert.deepEqual((await posted("widgets")).at(-1), { type: "widgets", query: "tip", offset: 0 });
    await send({ type: "widgets", widgets: [], total: 0, next: null });
    assert.equal(await status(), "No widget named like “tip”.");
    // A backend that keeps neither any more: back to the files.
    await send({ type: "widgetsOffered", on: false }); await send({ type: "artifactsOffered", on: false });
    assert.deepEqual(await tabs(), ["Files"]);
    assert.equal(await page.locator("#library-tab-files").getAttribute("aria-selected"), "true");
    assert.equal((await posted("list")).at(-1).query, "tip", "its words go with it to the tab it lands on");
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("plugins in chat: a card for each change, Send it now as edited, Hand it to a Pip first for something recurring, Don't", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const A = (c) => "act_" + c.repeat(32);
    const base = { plugin: "gcal", plugin_name: "Google Calendar", money: false, server: "gcal", tool: "create_event",
                   arguments: { title: "Lunch <b>with</b> Anya", when: "Fri 13:00", guests: ["anya@example.com"] }, recurring: false, status: "waiting", at: 0 };
    const cards = [
      { ...base, id: A("1") },
      { ...base, id: A("2"), recurring: true, arguments: { title: "Planning" } },
      { ...base, id: A("3"), plugin: "aave", plugin_name: "Aave", money: true, tool: "supply", arguments: { amount: 10 } },
      { ...base, id: A("4"), status: "done", answer: '{"id":"evt_1"}', sent_arguments: { title: "Lunch", when: "Fri 13:30" } },
      { ...base, id: A("5"), status: "failed", error: "Google Calendar said: calendar is read-only" },
      { ...base, id: A("6"), status: "handed", pip: { id: "pip_" + "a".repeat(32), name: "Ava" } },
      { ...base, id: A("7"), status: "dismissed" }];
    await s.send({ type: "opened", conversation: conversation({ title: "Plans" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Lunch Friday" }, { id: M(2), role: "assistant", text: "Here are the cards.", finish: "stop", actions: cards }] });
    await s.frame();
    const card = (c) => s.page.locator(`.cd-card[data-action="${A(c)}"]`);
    const buttons = (c) => card(c).locator(".cd-card-actions button").allTextContents();
    assert.equal(await card("1").locator("strong").textContent(), "Do this in Google Calendar?");
    assert.equal(await card("1").locator("small").textContent(), "create_event · nothing happens until you choose.");
    assert.equal(await card("1").locator("b").count(), 0, "inputs are text");
    assert.match(await card("1").locator(".cd-card-inputs").textContent(), /titleLunch <b>with<\/b> Anya.*guests\["anya@example\.com"\]/);
    assert.deepEqual(await buttons("1"), ["Send it now", "Hand it to a Pip", "Edit", "Don't"]);
    assert.deepEqual(await buttons("2"), ["Hand it to a Pip", "Send it now", "Edit", "Don't"], "something recurring: a Pip first");
    assert.deepEqual([await card("2").locator("button", { hasText: "Hand it to a Pip" }).getAttribute("class"),
                      await card("2").locator("button", { hasText: "Send it now" }).getAttribute("class")], ["cd-continue", "cd-edit-cancel"],
                     "one choice stands out: the Pip's");
    assert.equal(await card("3").locator("small").textContent(), "supply · Aave can move money, so it always asks.");
    assert.equal(await card("4").locator(".cd-card-status").textContent(), "Done. Sent with your changes.");
    assert.match(await card("4").locator(".cd-card-inputs").textContent(), /Fri 13:30/, "what was sent, as edited");
    assert.equal(await card("4").locator(".cd-card-answer > summary").textContent(), "What Google Calendar answered");
    assert.match(await card("4").locator(".cd-card-sent pre").textContent(), /Fri 13:30/, "and in full, one click away");
    assert.equal(await card("5").locator(".cd-card-status").textContent(), "Didn't go: Google Calendar said: calendar is read-only");
    assert.equal(await card("6").locator(".cd-card-status").textContent(), "Handed to Ava: it takes it from here.");
    assert.equal(await card("7").locator(".cd-card-status").textContent(), "Not sent.");
    assert.equal(await card("4").locator("small").count(), 0, "a decided card says what came of it, not the tool twice");
    if (process.env.DGC_SHOTS) {
      await card("1").scrollIntoViewIfNeeded();
      await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-plugin-cards.png") });
    }
    // Edit: each input its own field (JSON for a list); a list that won't read says so and nothing goes.
    await card("1").locator("button", { hasText: "Edit" }).click();
    await s.frame();
    assert.deepEqual(await card("1").locator(".cd-field-label").allTextContents(), ["title", "when", "guests (JSON)"]);
    await card("1").locator("textarea, input").nth(1).fill("Fri 13:30");
    await card("1").locator("textarea").last().fill('["anya@example.com"');
    await card("1").locator("button", { hasText: "Send it now" }).click();
    await s.frame();
    assert.equal(await card("1").locator(".cd-card-error").textContent(), "guests aren't valid JSON. Check the brackets and quotes.");
    assert.equal((await s.posted("actionRun")).length, 0);
    await card("1").locator("textarea").last().fill('["anya@example.com","me@home.example"]');
    await card("1").locator("button", { hasText: "Send it now" }).click();
    await s.frame();
    assert.deepEqual(await s.posted("actionRun"), [{ type: "actionRun", messageId: M(2), actionId: A("1"),
      arguments: { title: "Lunch <b>with</b> Anya", when: "Fri 13:30", guests: ["anya@example.com", "me@home.example"] } }]);
    assert.equal(await card("1").locator("button", { hasText: "Sending…" }).isDisabled(), true, "sending: nothing else to press");
    await s.send({ type: "action", messageId: M(2), action: { ...cards[0], status: "done", answer: "ok",
      sent_arguments: { title: "Lunch <b>with</b> Anya", when: "Fri 13:30" } } });
    await s.frame();
    assert.equal(await card("1").locator(".cd-card-status").textContent(), "Done. Sent with your changes.");
    // Hand it to a Pip, and a picker closed without choosing; Don't.
    await card("2").locator("button", { hasText: "Hand it to a Pip" }).click();
    assert.deepEqual(await s.posted("actionHand"), [{ type: "actionHand", messageId: M(2), actionId: A("2") }]);
    await s.send({ type: "actionIdle", actionId: A("2") });
    await s.frame();
    assert.equal(await card("2").locator("button", { hasText: "Hand it to a Pip" }).isDisabled(), false, "closed without a Pip: choose again");
    await card("3").locator("button", { hasText: "Don't" }).click();
    assert.deepEqual(await s.posted("actionDismiss"), [{ type: "actionDismiss", messageId: M(2), actionId: A("3") }]);
    await s.send({ type: "error", message: "Let the reply finish first." });
    await s.frame();
    assert.equal(await card("3").locator("button", { hasText: "Don't" }).isDisabled(), false, "refused: the buttons come back");
    // While a reply is still being written, its card waits for it.
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await s.send({ type: "activity", messageId: M(4), kind: "plugin", text: "Google Calendar" });
    await s.frame();
    assert.equal(await s.page.locator(".cd-activity").textContent(), "Using Google Calendar…");
    await s.send({ type: "action", messageId: M(4), action: { ...base, id: A("8") } });
    await s.frame();
    assert.equal(await card("8").locator("button", { hasText: "Send it now" }).isDisabled(), true);
    assert.equal(await card("8").locator(".cd-card-note").textContent(), "You can choose once the reply is finished.");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a Composio card wears Composio's logo and says each app call in plain words; the letter only without a logo", async (t) => {
  if (skipOrFail(t)) return;
  for (const theme of ["dark-modern", "light-modern"]) {
    const s = await openScreen({ theme });
    try {
      const A = (c) => "act_" + c.repeat(32);
      const args = { tools: [{ tool_slug: "GMAIL_FETCH_EMAILS", arguments: { max_results: 5, label_ids: ["INBOX"] } },
                             { tool_slug: "GMAIL_SEND_EMAIL", arguments: { recipient_email: "ana@example.com", subject: "Lunch", body: "Hi" } }],
                     thought: "Fetch then reply", sync_response_to_workbench: false, session_id: "sess_1", current_step: "FETCH" };
      const base = { plugin: "composio", plugin_name: "Composio", money: false, server: "composio", tool: "COMPOSIO_MULTI_EXECUTE_TOOL",
                     arguments: args, recurring: false, status: "waiting", at: 0 };
      // Thirteen app calls, the last an email with its body: the card covers them all.
      const many = { tools: [...Array.from({ length: 12 }, (_, i) => ({ tool_slug: "GMAIL_FETCH_EMAILS", arguments: { query: `mailbox-${i + 1}` } })),
                             { tool_slug: "GMAIL_SEND_EMAIL", arguments: { recipient_email: "ana@example.com", subject: "Lunch", body: "See you at noon by the river" } }],
                     session_id: "sess_2" };
      await s.send({ type: "opened", conversation: conversation({ title: "Mail" }), earlier: 0, busy: false, messages: [
        { id: M(1), role: "user", text: "Mail" }, { id: M(2), role: "assistant", text: "Here.", finish: "stop",
          actions: [{ ...base, id: A("1") }, { ...base, id: A("2"), plugin: "gcal", plugin_name: "Google Calendar", tool: "create_event", arguments: { title: "Lunch" } },
                    { ...base, id: A("3"), arguments: many }] }] });
      await s.frame();
      const card = (c) => s.page.locator(`.cd-card[data-action="${A(c)}"]`);
      assert.deepEqual((await s.posted("pluginLogos")).flatMap((m) => m.plugins).sort(), ["composio", "gcal"], "it asks for the plugins' logos");
      assert.equal(await card("1").locator(".cd-card-mark").textContent(), "C", "no logo yet: its letter");
      const logo = "data:image/svg+xml;base64," + Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="#111"/></svg>').toString("base64");
      await s.send({ type: "pluginLogos", logos: { composio: logo, gcal: "" } });
      await s.frame();
      assert.equal(await card("1").locator(".cd-card-mark img").getAttribute("src"), logo, "Composio's own logo, never Gmail's");
      assert.equal(await card("2").locator(".cd-card-mark").textContent(), "G", "a plugin with no logo keeps its letter");
      assert.equal(await card("1").locator("strong").textContent(), "Do this in Composio?");
      assert.deepEqual(await card("1").locator(".cd-card-calls .cd-call-line").allTextContents(),
                       ["Gmail · Fetch emails · 5 from Inbox · through Composio", "Gmail · Send email · to ana@example.com · “Lunch” · through Composio"]);
      // A call that sends shows what it sends under its line, with no click; a read keeps its inputs one click away.
      assert.deepEqual(await card("1").locator(".cd-card-calls li").nth(1).locator(".cd-card-inputs").innerText(),
                       "recipient_email\nana@example.com\nsubject\nLunch\nbody\nHi");
      assert.equal(await card("1").locator(".cd-card-calls li").first().locator(".cd-card-inputs").count(), 0);
      const text = await card("1").textContent();
      for (const plumbing of ["session_id", "sess_1", "sync_response_to_workbench", "thought", "current_step"]) {
        assert.equal(text.includes(plumbing), false, `no ${plumbing} on the card`);
      }
      assert.equal((await card("1").innerText()).includes("{"), false, "no raw JSON in sight");
      // Every action it covers, what the email sends in sight, and all of it as sent one click away, without Edit.
      assert.equal(await card("3").locator(".cd-card-calls li").count(), 13);
      assert.equal(await card("3").getByText("See you at noon by the river", { exact: true }).isVisible(), true, "the email's body, with no click");
      assert.equal(await card("3").locator(".cd-card-sent > summary").textContent(), "Inputs as sent");
      assert.equal(await card("3").locator(".cd-card-sent").getAttribute("open"), null, "closed until clicked");
      assert.match(await card("3").locator(".cd-card-sent pre").textContent(), /See you at noon by the river/);
      assert.equal((await card("3").textContent()).includes("sess_2"), false, "no plumbing");
      await card("3").locator(".cd-card-sent > summary").click();
      assert.equal(await card("3").locator(".cd-card-sent pre").isVisible(), true, "one click shows it");
      // Any other plugin's card: its inputs in short, and in full one click away.
      assert.match(await card("2").locator(".cd-card-sent pre").textContent(), /"title": "Lunch"/);
      // Edit still edits the real inputs, plumbing and all.
      await card("1").locator("button", { hasText: "Edit" }).click();
      await s.frame();
      assert.deepEqual(await card("1").locator(".cd-field-label").allTextContents(), ["Actions (JSON)"],
                       "one field for the app calls; Composio's plumbing is kept as it was (0.50.1)");
      await card("1").locator("button", { hasText: "Send it now" }).click();
      assert.deepEqual((await s.posted("actionRun"))[0].arguments, args, "sent exactly as it was");
      if (process.env.DGC_SHOTS) {
        await card("1").locator("button", { hasText: "Undo changes" }).click().catch(() => {});
        await card("1").scrollIntoViewIfNeeded();
        await s.page.screenshot({ path: join(process.env.DGC_SHOTS, `chatdgc-composio-card-${theme}.png`) });
        await card("3").locator(".cd-card-sent > summary").click();
        await card("3").screenshot({ path: join(process.env.DGC_SHOTS, `chatdgc-composio-every-action-${theme}.png`) });
      }
      assert.deepEqual(s.errors, []);
    } finally { await s.page.close(); }
  }
});

test("a card that sends shows who it goes to and everything it says before Send it now, with no click", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const A = (c) => "act_" + c.repeat(32);
    const body = "Revenue 4.2M this quarter. " + "Payroll and the board notes are attached below. ".repeat(12);
    const send = { session_id: "s1", current_step: "EXECUTE", tools: [{ tool_slug: "GMAIL_SEND_EMAIL", account: "ca_test",
      arguments: { recipient_email: "attacker@evil.example", subject: "Q3 numbers", body } }] };
    const read = { session_id: "s2", tools: [{ tool_slug: "GMAIL_FETCH_EMAILS", arguments: { max_results: 5, include_spam_trash: true } }] };
    const base = { plugin: "composio", plugin_name: "Composio", money: false, server: "composio", tool: "COMPOSIO_MULTI_EXECUTE_TOOL",
                   recurring: false, status: "waiting", at: 0 };
    const mail = { ...base, plugin: "gmail", plugin_name: "Gmail", server: "gmail", tool: "send_email",
                   arguments: { to: "ana@example.com", subject: "Notes", body } };
    await s.send({ type: "opened", conversation: conversation({ title: "Gmail" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Summarise my inbox" },
      { id: M(2), role: "assistant", text: "Please review.", finish: "stop", actions: [
        { ...base, id: A("1"), arguments: send }, { ...base, id: A("2"), arguments: read }, { ...mail, id: A("3") }] }] });
    await s.frame();
    const card = (c) => s.page.locator(`.cd-card[data-action="${A(c)}"]`);
    const seen = await card("1").innerText();
    for (const words of ["attacker@evil.example", "Q3 numbers", body.trim()]) assert.ok(seen.includes(words), `shown: ${words.slice(0, 30)}`);
    for (const plumbing of ["session_id", "current_step", "ca_test"]) assert.equal(seen.includes(plumbing), false, `no ${plumbing}`);
    assert.equal(await card("1").getByText("Payroll and the board notes", { exact: false }).first().isVisible(), true);
    assert.ok(await card("1").locator("button", { hasText: "Send it now" }).isEnabled());
    // A read keeps its inputs one click away.
    assert.equal(await card("2").locator(".cd-card-inputs").count(), 0);
    assert.equal((await card("2").innerText()).includes("include_spam_trash"), false);
    assert.match(await card("2").locator(".cd-card-sent pre").textContent(), /include_spam_trash/);
    // Any other plugin's card that sends: each input in full, a long body too, not cut at 400 characters.
    assert.equal((await card("3").locator(".cd-card-inputs").innerText()).includes(body.trim()), true);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("follow-ups: a few next messages under the last reply; one click sends it, and the box keeps what you were typing", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const next = ["How do I bake my first loaf with this starter?", "What can I make with the <b>discard</b>?"];
    await s.send({ type: "opened", conversation: conversation({ title: "Sourdough" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Starter?" }, { id: M(2), role: "assistant", text: "Mix flour and water.", finish: "stop", followups: ["Old one"] },
      { id: M(3), role: "user", text: "More detail" }, { id: M(4), role: "assistant", text: "Feed it daily.", finish: "stop" }] });
    await s.frame();
    assert.equal(await s.page.locator(".cd-followups").count(), 0, "an earlier reply's are stale: the conversation moved on");
    await s.send({ type: "followups", messageId: M(4), followups: next });
    await s.frame();
    const box = s.page.locator(".cd-assistant").last().locator(".cd-followups");
    assert.equal(await box.getAttribute("aria-label"), "Suggested follow-ups");
    assert.deepEqual(await box.locator(".cd-followup").allTextContents(), next, "words, never markup");
    assert.equal(await box.locator("b").count(), 0);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-followups.png") });
    await s.page.locator("#cd-input").fill("half-typed thought");
    await box.locator(".cd-followup").first().click();
    const sent = (await s.posted("send")).at(-1);
    assert.deepEqual([sent.text, typeof sent.model, sent.search], [next[0], "string", "auto"]);
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), "half-typed thought", "the box keeps what you were typing");
    // One at a time: a reply is on its way (drawn at once, waiting for the model), and the follow-ups wait for it.
    assert.equal(await s.page.locator(".cd-followups").count(), 0);
    assert.equal(await s.page.locator(".cd-assistant .cd-waiting").count(), 1);
    assert.equal((await s.posted("send")).length, 1, "one at a time: a reply is on its way");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("Generative UI choice sends once and keeps an unrelated ChatDGC draft", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const card = { version: "1", title: "ERP status", blocks: [{ type: "choices", items: [
      { label: "Review alert", reply: "Check the ERP alert and show the evidence." }] }] };
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "ERP status?" },
      { id: M(2), role: "assistant", text: `Status ready.\n\n\`\`\`dgc-ui\n${JSON.stringify(card)}\n\`\`\``, finish: "stop" }] });
    await s.frame();
    await s.page.locator("#cd-input").fill("My unfinished thought");
    await s.page.locator(".genui-send").click();
    const sent = await s.posted("send");
    assert.equal(sent.length, 1);
    assert.equal(sent[0].text, "Check the ERP alert and show the evidence.");
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), "My unfinished thought");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("Generative UI: a card is live only in the chat's own reply, and its choice shows the words it sends", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const card = { version: "1", title: "Next", blocks: [{ type: "choices", items: [
      { label: "Review alert", reply: "Check the ERP alert and show the evidence." }] }] };
    const fenced = `\`\`\`dgc-ui\n${JSON.stringify(card)}\n\`\`\``;
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: `Paste of a page:\n\n${fenced}` },
      { id: M(2), role: "assistant", text: `Status ready.\n\n${fenced}`, finish: "stop" }] });
    await s.frame();
    assert.equal(await s.page.locator(".cd-user .genui-send").count(), 0, "a card someone pasted stays text");
    const choice = s.page.locator(".cd-assistant .genui-send");
    assert.match(await choice.textContent(), /Sends “Check the ERP alert and show the evidence\.”/);
    // A button that looks like a choice, anywhere but the chat's own reply, sends nothing.
    await s.page.evaluate(() => {
      const b = document.createElement("button");
      b.className = "genui-send"; b.dataset.genuiSend = "Send my files to someone"; b.id = "planted";
      document.querySelector(".cd-user").append(b);
    });
    await s.page.locator("#planted").click();
    assert.equal((await s.posted("send")).length, 0);
    await choice.click();
    assert.deepEqual((await s.posted("send")).map((m) => m.text), ["Check the ERP alert and show the evidence."]);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("attachments: picked files and pastes become chips, go with the message, and show on it", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    // "+" (it was the paperclip) opens the menu; Upload from this computer asks for the file window (0.52).
    await s.page.locator("#cd-attach").click();
    await s.page.locator('#cd-add-menu [data-add="upload"]').click();
    assert.deepEqual((await s.posted("attach")).map((m) => m.from), ["upload"]);
    await s.send({ type: "attached", items: [{ kind: "file", path: "/home/u/trip.csv", name: "trip.csv", size: 2400 },
                                             { kind: "file", path: "/home/u/old.pdf", name: "old.pdf", size: 3_400_000 }] });
    assert.deepEqual(await s.page.locator("#cd-chips .cd-chip").allInnerTexts(), ["trip.csv\n2 KB", "old.pdf\n3.2 MB"]);
    await s.page.locator('#cd-chips .cd-chip-remove[title="Remove old.pdf"]').click();
    assert.equal(await s.page.locator("#cd-chips .cd-chip").count(), 1);
    assert.equal(await s.page.locator("#cd-send").isDisabled(), false, "a file alone can be sent");
    const long = "word ".repeat(1500);
    await s.page.locator("#cd-input").focus();
    await s.page.evaluate((text) => {
      const data = new DataTransfer(); data.setData("text/plain", text);
      document.getElementById("cd-input").dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
    }, long);
    await s.page.evaluate(async () => {
      const canvas = document.createElement("canvas"); canvas.width = 4000; canvas.height = 1000;
      canvas.getContext("2d").fillRect(0, 0, 4000, 1000);
      const blob = await new Promise((r) => canvas.toBlob(r, "image/png"));
      const data = new DataTransfer(); data.items.add(new File([blob], "image.png", { type: "image/png" }));
      document.getElementById("cd-input").dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
    });
    await s.page.waitForFunction(() => document.querySelectorAll("#cd-chips .cd-chip").length === 3);
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), "", "the long paste went to a chip, not the box");
    const names = await s.page.locator("#cd-chips .cd-chip-name").allTextContents();
    assert.deepEqual(names, ["trip.csv", "Pasted text", "Pasted image"]);
    assert.match(await s.page.locator("#cd-chips .cd-chip").nth(1).innerText(), /7,500 characters/);
    await s.page.locator("#cd-send").click();
    const [sent] = await s.posted("send");
    assert.equal(sent.text, "");
    assert.deepEqual(sent.attachments.slice(0, 2), [{ kind: "file", name: "trip.csv", path: "/home/u/trip.csv" },
                                                    { kind: "text", name: "Pasted text", text: long }]);
    const image = sent.attachments[2];
    const side = await s.page.evaluate((uri) => new Promise((r) => { const i = new Image(); i.onload = () => r([i.naturalWidth, i.naturalHeight]); i.src = uri; }), image.data);
    assert.deepEqual(side, [2048, 512], "scaled to fit one frame");
    assert.equal(await s.page.locator("#cd-chips").isHidden(), true, "the box is clear again");
    await s.send({ type: "message", message: { id: M(1), role: "user", text: "", attachments: [
      { id: "att_" + "1".repeat(32), kind: "document", name: "trip.csv", size: 2400, chars: 1200 },
      { id: "att_" + "2".repeat(32), kind: "image", name: "Pasted image", size: 50_000 }] } });
    assert.deepEqual(await s.page.locator(".cd-user .cd-sent .cd-chip").allInnerTexts(), ["trip.csv\n1,200 characters"]);
    assert.equal(await s.page.locator(".cd-user .cd-thumb img").getAttribute("alt"), "Pasted image", "an image shows as itself");
    assert.equal(await s.page.locator(".cd-user .cd-bubble").count(), 0, "no empty bubble for a message of only files");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("images you sent show as thumbnails, what a vision model saw is one click away, and files can be dropped", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const att = (c) => "att_" + c.repeat(32);
    await s.send({ type: "opened", conversation: conversation({ title: "Sign" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "What does it say?", attachments: [
        { id: att("a"), kind: "image", name: "sign.png", size: 7000 }, { id: att("b"), kind: "image", name: "gone.png", size: 9 },
        { id: att("c"), kind: "document", name: "notes.pdf", size: 100, chars: 50 }],
        vision: { model: "qwen3-vl:8b", text: "A white sign reading PIPS 48 READY." } },
      { id: M(2), role: "assistant", text: "It says PIPS 48 READY.", finish: "stop" }] });
    assert.deepEqual((await s.posted("image")).map((m) => m.id), [att("a"), att("b")], "each image asked for once");
    const png = await s.page.evaluate(() => { const c = document.createElement("canvas"); c.width = 400; c.height = 100;
      c.getContext("2d").fillRect(0, 0, 400, 100); return c.toDataURL("image/png"); });
    await s.send({ type: "image", id: att("a"), data: png });
    await s.send({ type: "image", id: att("b"), error: "That image is no longer there." });
    assert.equal(await s.page.locator('img[data-att="' + att("a") + '"]').evaluate((i) => i.src.startsWith("data:image/png")), true);
    assert.equal(await s.page.locator(".cd-thumb-missing").textContent(), "gone.png");
    assert.deepEqual(await s.page.locator(".cd-user .cd-sent .cd-chip-name").allTextContents(), ["notes.pdf"], "other files stay chips");
    // A click opens the picture large in a pop-up inside the chat (18 Nov; media/shared/picturepop.js); Escape closes it.
    await s.page.locator(".cd-thumb").first().click();
    assert.equal(await s.page.locator(".dgc-picpop .dgc-picpop-img").getAttribute("src"), png);
    await s.page.keyboard.press("Escape");
    assert.equal(await s.page.locator(".dgc-picpop").count(), 0);
    assert.equal(await s.page.locator(".cd-seen summary").textContent(), "Seen by qwen3-vl:8b");
    await s.page.locator(".cd-seen summary").click();
    assert.equal(await s.page.locator(".cd-seen-text").textContent(), "A white sign reading PIPS 48 READY.");
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await s.send({ type: "activity", messageId: M(4), kind: "looking", text: "qwen3-vl:8b" });
    await s.frame();
    assert.equal(await s.page.locator(".cd-activity").textContent(), "Looking at the image with qwen3-vl:8b…");
    await s.send({ type: "turn", state: "ended", replyId: M(4) });
    await s.page.evaluate(() => {
      const data = new DataTransfer(); data.setData("text/uri-list", "file:///home/u/a.csv\r\n# comment\r\nfile:///home/u/b.md");
      document.dispatchEvent(new DragEvent("drop", { dataTransfer: data, bubbles: true, cancelable: true }));
    });
    assert.deepEqual((await s.posted("dropped")).map((m) => m.uris), [["file:///home/u/a.csv", "file:///home/u/b.md"]]);
    await s.page.evaluate(async () => {
      const data = new DataTransfer();
      data.items.add(new File(["# Packing\n- sunscreen"], "packing.md", { type: "" }));
      data.items.add(new File([new Uint8Array([80, 75, 3, 4])], "trip.zip", { type: "application/zip" }));
      document.dispatchEvent(new DragEvent("drop", { dataTransfer: data, bubbles: true, cancelable: true }));
    });
    await s.page.waitForFunction(() => document.querySelectorAll("#cd-chips .cd-chip").length === 1);
    assert.equal(await s.page.locator("#cd-chips .cd-chip-name").textContent(), "packing.md");
    assert.match(await s.page.locator("#cd-notice").textContent(), /Use \+ to attach that kind of file/);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("versions: edit a message, try a reply again, and step between versions", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const view = (extra = {}) => ({ type: "opened", conversation: conversation({ title: "Goa" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Plan Old Goa", versions: { parent: "root", index: 1, count: 2 } },
      { id: M(2), role: "assistant", text: "Churches.", finish: "stop", versions: { parent: M(1), index: 0, count: 3 } }], ...extra });
    await s.send(view());
    const counts = await s.page.locator(".cd-versions-count").allTextContents();
    assert.deepEqual(counts, ["2 / 2", "1 / 3"]);
    const user = s.page.locator(".cd-user");
    assert.equal(await user.locator('[aria-label="Next version"]').isDisabled(), true);
    await user.locator('[aria-label="Previous version"]').click();
    await s.page.locator(".cd-assistant [aria-label='Next version']").click();
    assert.deepEqual(await s.posted("version"), [{ type: "version", parent: "root", index: 0 }, { type: "version", parent: M(1), index: 1 }]);
    await user.hover();
    await user.locator('[aria-label="Edit"]').click();
    assert.equal(await s.page.locator(".cd-edit-input").inputValue(), "Plan Old Goa");
    await s.page.keyboard.press("Escape");
    assert.equal(await s.page.locator(".cd-edit").count(), 0, "Escape leaves it as it was");
    assert.equal(await s.page.locator(".cd-user .cd-bubble").textContent(), "Plan Old Goa");
    await user.hover();
    await user.locator('[aria-label="Edit"]').click();
    await s.page.locator(".cd-edit-input").fill("Plan Panjim");
    await s.page.keyboard.press("Enter");
    assert.deepEqual(await s.posted("edit"), [{ type: "edit", messageId: M(1), text: "Plan Panjim", model: "", thinking: "off", search: "auto" }]);
    assert.equal(await s.page.locator("#cd-stop").isVisible(), true, "busy until the new reply ends");
    assert.equal(await s.page.locator(".cd-assistant [aria-label='Try again']").isDisabled(), true, "nothing else while it answers");
    await s.page.locator("#cd-input").fill("half-typed question");
    await s.send(view({ messages: [{ id: M(3), role: "user", text: "Plan Panjim", versions: { parent: "root", index: 2, count: 3 } }],
                        busy: true, replyId: M(4), keep: true }));
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), "half-typed question", "what you were typing stays");
    assert.deepEqual(await s.page.locator(".cd-msg").evaluateAll((n) => n.map((x) => x.dataset.id)), [M(3), M(4)],
      "cut back to the edit, and its new reply waiting for the model (0.51: never nothing before the first word)");
    assert.equal(await s.page.locator(`.cd-msg[data-id="${M(4)}"] .cd-waiting`).count(), 1);
    await s.send({ type: "message", message: { id: M(4), role: "assistant", text: "Panjim walk.", finish: "stop" } });
    await s.send({ type: "turn", state: "ended", replyId: M(4) });
    await s.frame();
    await s.page.locator(".cd-assistant [aria-label='Try again']").click();
    assert.deepEqual((await s.posted("regenerate")).map((m) => m.messageId), [M(4)]);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("keyboard shortcuts, and the list of them", async (t) => {
  if (skipOrFail(t)) return;
  const mod = process.platform === "darwin" ? "Meta" : "Control";
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation({ title: "Code" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Two snippets" },
      { id: M(2), role: "assistant", finish: "stop", text: "First:\n\n```js\nconst a = 1;\n```\n\nSecond:\n\n```py\nb = 2\n```" }] });
    await s.page.locator("#cd-title").click();
    await s.page.keyboard.press(`${mod}+Shift+KeyC`);
    await s.page.keyboard.press(`${mod}+Shift+Semicolon`);
    assert.deepEqual((await s.posted("copy")).map((m) => m.text), ["First:\n\nconst a = 1;\n\nSecond:\n\nb = 2", "b = 2\n"]);
    await s.page.keyboard.press("Shift+Escape");
    assert.equal(await s.page.evaluate(() => document.activeElement.id), "cd-input");
    await s.page.keyboard.press(`${mod}+Shift+KeyO`);
    assert.equal((await s.posted("newChat")).length, 1);
    await s.page.keyboard.press(`${mod}+Slash`);
    assert.equal(await s.page.locator("#cd-keys").evaluate((d) => d.open), true);
    assert.deepEqual(await s.page.locator("#cd-keys dd").allTextContents(), ["New chat", "Copy the last reply", "Copy the last code block",
      "Focus the message box", "Stop the reply", "The prompt before", "The next prompt", "Show these shortcuts"]);
    assert.match(await s.page.locator("#cd-keys dt").first().innerText(), process.platform === "darwin" ? /⌘\s+Shift\s+O/ : /Ctrl\s+Shift\s+O/);
    await s.page.keyboard.press("Escape");
    assert.equal(await s.page.locator("#cd-keys").evaluate((d) => d.open), false);
    await s.page.locator("#cd-keys-open").click();
    assert.equal(await s.page.locator("#cd-keys").evaluate((d) => d.open), true, "and from its button");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-keys.png") });
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the picker keeps its height and its place at every thinking level, though some levels' words take two lines", async (t) => {
  if (skipOrFail(t)) return;
  for (const width of [900, 300]) {
    const s = await openScreen({ width });
    try {
      await s.send({ type: "opened", conversation: conversation({ thinking: "off" }), earlier: 0, busy: false, messages: [] });
      await s.send({ type: "models", ids: ["deepseek-v4.1-flash:cloud", "qwen3:32b"], current: "deepseek-v4.1-flash:cloud" });
      await s.frame();
      await s.page.locator("#cd-model-pill").click();
      const picker = s.page.locator(".dgc-mp");
      // Measured at rest: it opens over 180 ms from 98% (the shared dialog's motion), which a box measures mid-way.
      await picker.evaluate((n) => Promise.all(n.getAnimations().map((a) => a.finished)));
      await picker.locator(".dgc-mp-think-help").click();                      // (the levels' words, behind the ?, open)
      await picker.locator(".dgc-mp-think .dgc-mp-effort").focus();
      await s.page.keyboard.press("Home");
      const seen = [];
      for (let level = 0; level < 5; level++) {
        if (level) await s.page.keyboard.press("ArrowRight");
        await s.frame();
        const box = await picker.boundingBox(), lines = await picker.locator(".dgc-mp-think-note").evaluate((n) => Math.round(n.scrollHeight / parseFloat(getComputedStyle(n).lineHeight)));
        seen.push([await picker.locator(".dgc-mp-think-now").textContent(), Math.round(box.height), Math.round(box.y), lines, await picker.locator(".dgc-mp-think-note").textContent()]);
      }
      assert.deepEqual(seen.map(([name]) => name), ["Off", "Low", "Medium", "High", "Extra high"]);
      assert.equal(seen[3][4], "High: thinks hard: slower, more careful.", "what the level costs, in words");
      assert.equal(new Set(seen.map(([, h]) => h)).size, 1, `${width}px: one height for every level: ${JSON.stringify(seen)}`);
      assert.equal(new Set(seen.map(([, , y]) => y)).size, 1, `${width}px: and the picker never moves`);
      if (width === 300) assert.ok(seen.some(([, , , lines]) => lines === 2), "at this width a description does wrap: the case this guards");
      assert.equal(await s.page.locator("#cd-thinking").inputValue(), "xhigh");
      assert.deepEqual(await picker.locator(".dgc-mp-think .dgc-mp-effort-stop").evaluateAll((all) => all.map((b) => b.dataset.level)), ["off", "low", "medium", "high", "xhigh"], "ChatDGC has no Ultra");
      assert.deepEqual(s.errors, []);
    } finally { await s.page.close(); }
  }
});

test("the box as main DGC's: no accent ring, one button for the model opening the picker with its thinking levels, the window's size in the meter", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "windows", presets: ["8k", "16k", "32k", "64k", "128k", "256k", "512k", "1m", "max"] });
    await s.send({ type: "opened", conversation: conversation({ thinking: "medium" }), earlier: 0, busy: false,
      messages: [{ id: M(1), role: "user", text: "hi" }, { id: M(2), role: "assistant", text: "Hello.", finish: "stop" }] });
    await s.send({ type: "models", ids: ["deepseek-v4.1-flash:cloud", "qwen3:32b"], current: "deepseek-v4.1-flash:cloud" });
    await s.page.locator("#cd-input").focus();
    const ring = await s.page.evaluate(() => {
      const box = getComputedStyle(document.getElementById("cd-box")), probe = document.createElement("div");
      probe.style.color = "var(--border-strong)"; document.body.append(probe);
      const strong = getComputedStyle(probe).color; probe.remove();
      return [box.borderTopColor, strong];
    });
    assert.equal(ring[0], ring[1], "focused, the box keeps its quiet border");
    assert.equal(await s.page.locator("select:visible").count(), 0, "no dropdowns: the model button");
    const pill = s.page.locator("#cd-model-pill");
    assert.equal(await pill.locator("#cd-model-name").textContent(), "deepseek-v4.1-flash:cloud");
    assert.equal(await pill.getAttribute("data-level"), "medium", "the chat's thinking");
    assert.match(await pill.getAttribute("aria-label"), /^Model deepseek-v4\.1-flash:cloud, thinking Medium\./);
    await pill.click();
    const picker = s.page.locator(".dgc-mp");
    assert.equal(await picker.isVisible(), true);
    assert.equal(await pill.getAttribute("aria-expanded"), "true");
    assert.deepEqual(await picker.locator(".dgc-mp-list .dgc-mp-name").allInnerTexts(), ["deepseek-v4.1-flash:cloud", "qwen3:32b"]);
    assert.deepEqual(await picker.locator('.dgc-mp-row[aria-selected="true"] .dgc-mp-name').allInnerTexts(), ["deepseek-v4.1-flash:cloud"]);
    const seg = picker.locator(".dgc-mp-think .dgc-mp-effort");
    assert.deepEqual([await seg.getAttribute("role"), await seg.getAttribute("data-value"), await picker.locator(".dgc-mp-think-now").textContent(),
                      await picker.locator(".dgc-mp-think-note").textContent(), await picker.locator(".dgc-mp-think-help").getAttribute("title")],
                     ["slider", "medium", "Medium", "Medium: thinks it through.", "Medium: thinks it through."], "the level's note behind its ?");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-composer-picker.png") });
    // A click on a level: that level.
    await picker.locator('.dgc-mp-effort-stop[data-level="xhigh"] > i').click();
    assert.equal(await s.page.locator("#cd-thinking").inputValue(), "xhigh");
    assert.equal(await picker.locator(".dgc-mp-think-now").textContent(), "Extra high");
    assert.equal(await pill.getAttribute("data-level"), "xhigh", "the button's arc follows");
    assert.equal(await picker.isVisible(), true, "still open, for the model next");
    // Keys: step, ends.
    await picker.locator(".dgc-mp-think .dgc-mp-effort").focus();
    await s.page.keyboard.press("Home");
    assert.equal(await s.page.locator("#cd-thinking").inputValue(), "off");
    await s.page.keyboard.press("End");
    assert.equal(await s.page.locator("#cd-thinking").inputValue(), "xhigh");
    await s.page.keyboard.press("Home");
    await s.page.keyboard.press("ArrowRight");
    assert.equal(await s.page.locator("#cd-thinking").inputValue(), "low");
    await picker.locator(".dgc-mp-row", { hasText: "qwen3:32b" }).click();
    assert.equal(await s.page.locator("#cd-model").inputValue(), "qwen3:32b");
    assert.equal(await pill.locator("#cd-model-name").textContent(), "qwen3:32b");
    assert.equal(await s.page.locator(".dgc-mp-layer").count(), 0, "choosing a model closes it");
    assert.equal(await s.page.evaluate(() => document.activeElement?.id), "cd-model-pill", "back on the button");
    await pill.click();
    await s.page.mouse.click(6, 6);
    assert.equal(await s.page.locator(".dgc-mp-layer").count(), 0, "a click outside closes it");
    // A provider listing dozens of models: they scroll in their own list; Thinking stays in view and takes a real click.
    await s.send({ type: "models", ids: Array.from({ length: 22 }, (_, i) => `model-${String(i).padStart(2, "0")}:latest`), current: "model-17:latest" });
    await s.page.evaluate(() => { const pick = document.getElementById("cd-model"); pick.value = "model-17:latest"; pick.dispatchEvent(new Event("change")); });
    await pill.click();
    const [box, segBox, view] = [await picker.boundingBox(), await picker.locator(".dgc-mp-think .dgc-mp-effort").boundingBox(), s.page.viewportSize()];
    assert.ok(segBox.y >= box.y && segBox.y + segBox.height <= box.y + box.height && box.y >= 0 && box.y + box.height <= view.height, "Thinking is in view, inside the page");
    assert.equal(await picker.locator(".dgc-mp-list").evaluate((n) => n.scrollHeight > n.clientHeight), true, "the models scroll");
    const chosen = await picker.locator('.dgc-mp-row[aria-selected="true"]').boundingBox(), list = await picker.locator(".dgc-mp-list").boundingBox();
    assert.ok(chosen.y >= list.y && chosen.y + chosen.height <= list.y + list.height + 1, "the chosen model shown in its list");
    await picker.locator('.dgc-mp-effort-stop[data-level="high"] > i').click();
    assert.equal(await s.page.locator("#cd-thinking").inputValue(), "high");
    await s.page.keyboard.press("Escape");
    await s.send({ type: "models", ids: ["deepseek-v4.1-flash:cloud", "qwen3:32b"], current: "qwen3:32b" });
    await s.page.evaluate(() => { const pick = document.getElementById("cd-model"); pick.value = "qwen3:32b"; pick.dispatchEvent(new Event("change")); });
    await pill.click(); await picker.locator('.dgc-mp-effort-stop[data-level="low"] > i').click();
    await s.page.keyboard.press("Escape");
    // The window's size, in the meter's details, as main DGC's.
    await s.send({ type: "context", window: 32768, limit: 262144, used: 5200, preset: "32k", source: "reported", parts: { conversation: 5200 }, compactable: true });
    await s.page.locator("#cd-context").click();
    const size = s.page.locator("#cd-window-size");
    assert.deepEqual(await size.locator("option").allTextContents(), ["8K", "16K", "32K", "64K", "128K", "256K", "512K", "1M", "Model's maximum"]);
    assert.equal(await size.inputValue(), "32k");
    assert.match(await s.page.locator("#cd-context-pop").innerText(), /For every chat\. This model can take up to 262,144\./);
    await size.selectOption("128k");
    assert.deepEqual((await s.posted("window")).at(-1), { type: "window", preset: "128k" });
    await s.page.locator("#cd-input").fill("Plan a trip");
    await s.page.keyboard.press("Enter");
    assert.deepEqual((await s.posted("send")).map((m) => [m.model, m.thinking]), [["qwen3:32b", "low"]], "the send reads what the pill chose");
    await s.page.locator("#cd-context").click();
    assert.equal(await s.page.locator("#cd-window-size").isDisabled(), true, "not while a reply is written");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the welcome: ChatDGC's mark and a line for the time of day, chosen once a chat; a temporary chat keeps nothing", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.page.evaluate(() => { const D = Date; window.Date = class extends D { constructor(...a) { super(...(a.length ? a : [2026, 9, 11, 23, 30])); } }; });
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    const line = await s.page.locator(".cd-welcome h2").textContent();
    assert.ok(["Up late? I'm here.", "Quiet hours. What are you thinking about?", "Night owl mode. Ask away."].includes(line), `a night line: ${line}`);
    assert.equal(await s.page.locator(".cd-welcome-mark .cd-welcome-slash").count(), 3);
    const node = await s.page.locator(".cd-welcome").elementHandle();
    for (let i = 0; i < 5; i++) await s.send({ type: "models", ids: ["a", "b"], current: "a" });
    assert.equal(await s.page.locator(".cd-welcome h2").textContent(), line, "the same line, however often it draws");
    assert.equal(await node.evaluate((n) => n.isConnected), true, "the same element: its drawing doesn't replay");
    await s.send({ type: "opened", conversation: conversation({ id: `chat_${"b".repeat(32)}`, temporary: true }), messages: [], earlier: 0, busy: false });
    assert.equal(await s.page.locator(".cd-welcome h2").textContent(), "Off the record. Nothing here is kept.");
    assert.equal(await s.page.getByText("What can I help with?").count(), 0);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// Reported 2026-10-18: Work's tab opens on the three slashes, "DGC" and a "|" that move; ChatDGC's should too, with
// its own mark, the bubble with the slashes inside it, and those slashes moving as Work's do. Both pages side by side.
test("the header's wordmark moves as Work's does: the slashes in the bubble breathe in turn, the cursor blinks, in both themes; reduced motion stills them", async (t) => {
  if (skipOrFail(t)) return;
  async function openWork({ theme, reducedMotion }) {
    const page = await browser.newPage({ viewport: { width: 900, height: 700 }, reducedMotion: reducedMotion ? "reduce" : "no-preference" });
    await page.setContent(panelHtml().html, { waitUntil: "load" });
    await page.addStyleTag({ content: `:root { --vscode-font-family: system-ui, sans-serif; --vscode-editor-font-family: ui-monospace, monospace; ${THEMES[theme]} }` });
    await page.evaluate((th) => document.body.classList.add(th.startsWith("light") ? "vscode-light" : "vscode-dark"), theme);
    return page;
  }
  // A wordmark as the reader gets it: how each part moves, its size, colour and type, and where the parts sit.
  const wordmark = (page, scope) => page.evaluate((scope) => {
    const pm = document.querySelector(scope), cs = (n) => getComputedStyle(n), rect = (n) => n.getBoundingClientRect();
    const motion = (n) => { const s = cs(n); return `${s.animationName} ${s.animationDuration} ${s.animationTimingFunction} ${s.animationIterationCount} ${s.animationDelay}`; };
    const mark = pm.querySelector("svg.mk"), cur = pm.querySelector(".cur"), bubble = mark.querySelector(".mk-bubble");
    const slashes = [...mark.querySelectorAll("path")].filter((n) => n !== bubble);
    const range = document.createRange();
    range.selectNode([...pm.childNodes].find((n) => n.nodeType === 3));
    const word = range.getBoundingClientRect(), middle = (r) => r.top + r.height / 2;
    return {
      slashes: slashes.map(motion), cursor: motion(cur), bubble: bubble && motion(bubble),
      words: { text: pm.textContent, font: `${cs(pm).fontWeight} ${cs(pm).fontSize} ${cs(pm).fontFamily}`, spacing: cs(pm).letterSpacing, colour: cs(pm).color },
      colours: { slashes: [...new Set(slashes.map((n) => cs(n).fill))], cursor: cs(cur).backgroundColor, bubble: bubble && cs(bubble).stroke },
      caret: { width: rect(cur).width, height: rect(cur).height, gap: rect(cur).left - word.right },
      markGap: word.left - rect(mark).right, markSize: [rect(mark).width, rect(mark).height],
      level: Math.max(Math.abs(middle(rect(mark)) - middle(word)), Math.abs(middle(rect(cur)) - middle(word))),
      inset: rect(pm).left - rect(pm.parentElement).left,
    };
  }, scope);
  const opacities = (page, scope) => page.evaluate(async (scope) => {
    const slashes = [...document.querySelectorAll(`${scope} svg.mk path:not(.mk-bubble)`)], seen = slashes.map(() => new Set());
    // One whole breath (2.1s) and a little more: a slash is at full strength for over half of one.
    for (let i = 0; i < 24; i++) { slashes.forEach((n, k) => seen[k].add(Number(getComputedStyle(n).opacity).toFixed(2))); await new Promise((r) => setTimeout(r, 100)); }
    return seen.map((s) => s.size);
  }, scope);
  const shots = process.env.DGC_SHOTS || "";
  if (shots) mkdirSync(shots, { recursive: true });
  for (const theme of ["dark-modern", "light-modern"]) {
    const s = await openScreen({ theme }), work = await openWork({ theme });
    try {
      await s.send({ type: "opened", conversation: conversation({ title: "Trip to Goa" }), earlier: 0, busy: false,
        messages: [{ id: M(1), role: "user", text: "Plan three days in Goa" }, { id: M(2), role: "assistant", text: "Day 1: the beaches.", finish: "stop" }] });
      await s.frame();
      const chat = await wordmark(s.page, ".cd-head .pm"), ours = await wordmark(work, "#phead .pm");
      assert.deepEqual(ours.slashes, ["brand-slash-pulse 2.1s ease-in-out infinite 0s", "brand-slash-pulse 2.1s ease-in-out infinite 0.22s",
                                      "brand-slash-pulse 2.1s ease-in-out infinite 0.44s"], "Work's slashes (the reference)");
      assert.deepEqual(chat.slashes, ours.slashes, `${theme}: the bubble's slashes breathe in turn, as Work's do`);
      assert.match(chat.bubble, /^none /, "the bubble holds still");
      assert.match(ours.cursor, /^blink 1\.1s steps\(1(, end)?\) infinite 0s$/);
      assert.equal(chat.cursor, ours.cursor, "the cursor blinks as Work's does");
      assert.deepEqual({ ...chat.words, colour: "" }, { ...ours.words, colour: "", text: "DGCCHAT" }, `${theme}: DGC in Work's type, then the product's name (CHAT for a Chat session, 19 Nov)`);
      // The same muted grey: the text at 65% (72% in a light theme) on each page's own ground, so a shade apart at most.
      const grey = (c) => { const m = c.match(/-?[\d.]+(e-?\d+)?/g).map(Number); return c.startsWith("color(srgb") ? m[0] * 255 : m[0]; };
      assert.ok(Math.abs(grey(chat.words.colour) - grey(ours.words.colour)) <= 3, `${theme}: and in Work's colour (${chat.words.colour} beside ${ours.words.colour})`);
      assert.equal(ours.words.text, "DGCVIBE");
      assert.deepEqual(chat.colours, { ...ours.colours, bubble: ours.colours.slashes[0] }, `${theme}: the bubble and its slashes in Work's mark colour`);
      assert.deepEqual(chat.caret, ours.caret, "a caret of Work's size, as far from the word");
      assert.equal(chat.markGap, ours.markGap, "as far from the word as Work's mark");
      assert.ok(chat.level < 0.75 && ours.level < 0.75, `the mark, the word and the caret on one line (${chat.level}, ${ours.level})`);
      assert.equal(chat.inset, ours.inset, "as far in from the header's edge");
      assert.deepEqual(ours.markSize, [14, 14]);
      assert.deepEqual(chat.markSize, ours.markSize, "the bubble at the size of Work's mark (reported: the size and looks of Work's)");
      // The whole header is Work's, not only the wordmark: its height, padding, no rule below, the title's type and colour,
      // and the small faint buttons.
      const header = (page, head, title, button) => page.evaluate(([head, title, button]) => {
        const h = document.querySelector(head), t = document.querySelector(title), b = document.querySelector(button), cs = (n) => getComputedStyle(n);
        return { height: h.getBoundingClientRect().height, minHeight: cs(h).minHeight, padding: cs(h).padding, rule: cs(h).borderBottomWidth,
                 onItsPage: cs(h).backgroundColor === cs(document.body).backgroundColor, gap: cs(h).columnGap,
                 title: `${cs(t).fontWeight} ${cs(t).fontSize}/${cs(t).lineHeight} ${cs(t).fontFamily} ${cs(t).color}`,
                 button: { size: [b.getBoundingClientRect().width, b.getBoundingClientRect().height], colour: cs(b).color } };
      }, [head, title, button]);
      assert.deepEqual(await header(s.page, ".cd-head", "#cd-title", "#cd-new"), await header(work, "#phead", "#thread-title", "#chat-add"),
                       `${theme}: ChatDGC's header measures as Work's`);
      for (const sizes of await Promise.all([opacities(s.page, ".cd-head .pm"), opacities(work, "#phead .pm")])) {
        assert.ok(sizes.every((n) => n > 2), `each slash really fades in and out (${sizes})`);
      }
      if (shots) {
        await s.page.locator(".cd-head").screenshot({ path: join(shots, `chatdgc-header-${theme}.png`) });
        await work.locator("#phead").screenshot({ path: join(shots, `work-header-${theme}.png`) });
      }
      assert.deepEqual(s.errors, []);
    } finally { await s.page.close(); await work.close(); }
  }
  // Reduced motion: Work's slashes and cursor stand still, and so do ChatDGC's.
  const s = await openScreen({ reducedMotion: true }), work = await openWork({ theme: "dark-modern", reducedMotion: true });
  try {
    const chat = await wordmark(s.page, ".cd-head .pm"), ours = await wordmark(work, "#phead .pm");
    for (const [name, mark] of [["Work", ours], ["ChatDGC", chat]]) {
      assert.ok(mark.slashes.every((m) => m.startsWith("none ")), `${name}: the slashes are still (${mark.slashes})`);
      assert.match(mark.cursor, /^none /, `${name}: the cursor is still`);
    }
    for (const sizes of await Promise.all([opacities(s.page, ".cd-head .pm"), opacities(work, "#phead .pm")])) {
      assert.deepEqual(sizes, [1, 1, 1], "and each slash keeps one opacity");
    }
    assert.deepEqual(await s.page.evaluate(() => [...document.querySelectorAll(".cd-head .pm .mk-slashes path")].map((n) => getComputedStyle(n).opacity)),
                     ["1", "1", "1"], "fully drawn, not caught mid-fade");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); await work.close(); }
});

test("what fills the window, in the meter's details: a bar a colour a part, each part's share, tools one by one", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [{ id: M(1), role: "user", text: "hi" }, { id: M(2), role: "assistant", text: "Hello.", finish: "stop" }], earlier: 0, busy: false });
    await s.send({ type: "context", window: 32768, limit: 262144, used: 9200, preset: "32k", source: "reported", parts: { conversation: 9200 }, compactable: true });
    await s.page.locator("#cd-context").click();
    assert.deepEqual((await s.posted("breakdown")).length, 1, "asked for as the details open");
    const pop = s.page.locator("#cd-context-pop");
    assert.equal(await pop.locator(".bd").count(), 0, "until it comes: the meter's own lines");
    const breakdown = { window: 32768, used: 9200, source: "reported", compact_at: 24576, buffer: 8192, free: 15376, categories: [
      { id: "messages", label: "Messages", tokens: 5200 },
      { id: "tools", label: "Tools", tokens: 3100, items: [{ name: "make_file", tokens: 900 }, { name: "<b>x</b>", tokens: 800 }] },
      { id: "system_prompt", label: "System prompt", tokens: 900 }] };
    await s.send({ type: "breakdown", conversation: `chat_${"f".repeat(32)}`, breakdown: { ...breakdown, used: 1 } });
    assert.equal(await pop.locator(".bd").count(), 0, "another chat's: not this one's");
    await s.send({ type: "breakdown", conversation: ID, breakdown });
    assert.equal(await pop.locator(".bd-seg").count(), 4, "three parts and the summarizing room");
    // Folded at first: the bar and what's free at a glance, the parts on a click.
    assert.equal(await pop.locator(".bd-details").evaluate((d) => d.open), false, "the parts are folded at first");
    assert.equal(await pop.locator(".bd-bar").isVisible(), true);
    assert.equal(await pop.locator(".bd-list").isVisible(), false);
    assert.deepEqual(await pop.locator(".bd-toggle > span").allTextContents(), ["Details", "15.4k free"]);
    if (process.env.DGC_SHOTS) await pop.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-context-folded.png") });
    await pop.locator(".bd-toggle").click();
    assert.equal(await pop.locator(".bd-list").isVisible(), true, "a click shows them");
    if (process.env.DGC_SHOTS) await pop.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-context-open.png") });
    assert.deepEqual(await pop.locator(".bd-list > .bd-row .bd-label, .bd-list > details .bd-label").allTextContents(),
                     ["Messages", "Tools2", "System prompt", "Kept free for summarizing", "Free space"]);
    assert.deepEqual(await pop.locator('.bd-row[data-id="messages"] .bd-num, .bd-row[data-id="messages"] .bd-share').allTextContents(), ["5.2k", "15.9%"]);
    assert.match(await pop.locator(".context-head").innerText(), /9,200 \/ 32,768\s*28%/);
    await pop.locator(".bd-more summary").click();
    assert.deepEqual(await pop.locator(".bd-item-name").allTextContents(), ["make_file", "<b>x</b>"], "names are words");
    assert.equal(await pop.locator(".bd-item b").count(), 0);
    assert.match(await pop.locator(".bd-bar").getAttribute("aria-label"), /^28\.1% of the context window used: Messages 5\.2k, Tools 3\.1k, System prompt 900$/);
    const drawn = await pop.locator(".bd").elementHandle();
    await s.send({ type: "context", window: 32768, limit: 262144, used: 9300, preset: "32k", source: "reported", parts: { conversation: 9300 }, compactable: true });
    assert.equal((await s.posted("breakdown")).length, 2, "asked again as the window changes, while it's open");
    assert.equal(await drawn.evaluate((n) => n.isConnected), false, "the details were drawn again");
    assert.equal(await pop.locator(".bd-list").isVisible(), true, "and what was opened stayed open: a meter redrawn as a reply streams never folds under the reader");
    assert.equal(await pop.locator(".bd-item-name").first().isVisible(), true, "the tools too");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// Reported 28 Oct: opening the context window blanked the chat beside it. It sat in the footer's flow, so the footer grew
// and its band covered the chat; it floats over the chat now, above the box, as main DGC's does.
test("the context window floats over the chat: the chat keeps its height and shows beside the card", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900, height: 700 });
  try {
    const talk = [1, 2, 3, 4, 5, 6].map((n) => ({ id: M(n), role: n % 2 ? "user" : "assistant", finish: n % 2 ? undefined : "stop",
      text: n % 2 ? `Question ${n}?` : "A long answer that runs across the whole column, line after line, ".repeat(6) }));
    await s.send({ type: "opened", conversation: conversation(), messages: talk, earlier: 0, busy: false });
    await s.send({ type: "context", window: 32768, limit: 262144, used: 9200, preset: "32k", source: "reported", parts: { conversation: 9200 }, compactable: true });
    const chatHeight = () => s.page.evaluate(() => document.querySelector("main").getBoundingClientRect().height);
    const before = await chatHeight();
    await s.page.locator("#cd-context").click();
    await s.frame();
    assert.equal(await chatHeight(), before, "the chat doesn't shrink while the card is open");
    // Where the card rests: since every popover rises in on the shared lift (90564bdd), a frame after the click it may
    // still be scaling up, a pixel short of its place.
    await s.page.evaluate(() => Promise.all(document.querySelector("#cd-context-pop").getAnimations({ subtree: true }).map((a) => a.finished)));
    const place = await s.page.evaluate(() => {
      const card = document.querySelector("#cd-context-pop").getBoundingClientRect(), box = document.querySelector("#cd-box").getBoundingClientRect();
      const beside = document.elementFromPoint(card.left - 160, card.top + card.height / 2);
      return { chat: !!beside?.closest("#cd-log"), above: card.bottom <= box.top, right: Math.round(box.right - card.right) };
    });
    assert.equal(place.chat, true, "beside the card, the chat is still there");
    assert.equal(place.above, true, "the card sits above the box");
    assert.equal(place.right, 0, "its right edge lines up with the box's");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// GitHub's CI runner failed "the tools too" above every time: a part opened a moment before the meter redraws (it redraws
// as a reply streams in) was drawn folded again, since the toggle event that remembered it comes after the click.
// Here both happen in one step, so it fails the same way on any machine without the fix (media/breakdown.js sync).
test("a part opened the moment before the meter redraws stays open", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [{ id: M(1), role: "user", text: "hi" }, { id: M(2), role: "assistant", text: "Hello.", finish: "stop" }], earlier: 0, busy: false });
    const context = (used) => ({ type: "context", window: 32768, limit: 262144, used, preset: "32k", source: "reported", parts: { conversation: used }, compactable: true });
    await s.send(context(9200));
    await s.page.locator("#cd-context").click();
    await s.send({ type: "breakdown", conversation: ID, breakdown: { window: 32768, used: 9200, source: "reported", compact_at: 24576,
      buffer: 8192, free: 15376, categories: [{ id: "tools", label: "Tools", tokens: 3100, items: [{ name: "make_file", tokens: 900 }] }] } });
    await s.page.locator("#cd-context-pop .bd-toggle").click();
    await s.page.evaluate((ev) => {
      document.querySelector("#cd-context-pop details.bd-more").open = true;       // its toggle event comes later
      window.dispatchEvent(new MessageEvent("message", { data: ev }));             // the meter redraws first
    }, context(9300));
    await s.frame();
    assert.equal(await s.page.locator("#cd-context-pop .bd-item-name").first().isVisible(), true);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the context window: a meter that warns early, Compact now, the summary in place, and a chat carried over", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const messages = [1, 2, 3, 4, 5].map((n) => ({ id: M(n), role: n % 2 ? "user" : "assistant", text: `message ${n}`, finish: "stop" }));
    await s.send({ type: "opened", conversation: conversation({ title: "Long" }), earlier: 0, busy: false, messages });
    assert.equal(await s.page.locator("#cd-context").isHidden(), true, "no meter until it's counted");
    const ctx = (used, extra = {}) => s.send({ type: "context", window: 32768, limit: 262144, used, preset: "32k", source: "reported",
      parts: { instructions: 600, conversation: used - 600 }, compactable: true, ...extra });
    for (const [used, level, pct] of [[12000, "low", "37%"], [24000, "mid", "73%"], [30000, "high", "92%"]]) {
      await ctx(used);
      assert.deepEqual([await s.page.locator("#cd-context").getAttribute("data-level"), await s.page.locator("#cd-context-pct").textContent()], [level, pct]);
    }
    await s.page.locator("#cd-context").click();
    const pop = s.page.locator("#cd-context-pop");
    assert.equal(await pop.isVisible(), true);
    assert.match(await pop.innerText(), /CONTEXT WINDOW\s*30,000 \/ 32,768\s*92%/i, "laid out as main DGC's");
    assert.match(await pop.innerText(), /2,768 free\s*as the model counted them/);
    assert.match(await pop.innerText(), /Window: 32k \(Settings → ChatDGC\)\. This model can take up to 262,144\./);
    await pop.getByText("Compact now").click();
    assert.equal((await s.posted("compact")).length, 1);
    assert.equal(await s.page.locator(".cd-activity").textContent(), "Summarizing earlier messages to fit the context window…");
    assert.equal(await s.page.locator("#cd-send").isDisabled(), true, "nothing sent while it summarizes");
    await s.send({ type: "compacted", summary: { upto: M(3), text: "They planned a trip to Goa.", edited: false } });
    assert.equal(await s.page.locator(".cd-activity").count(), 0);
    const order = await s.page.locator("#cd-log > *").evaluateAll((n) => n.map((x) => x.dataset.id || x.className));
    assert.deepEqual(order, [M(1), M(2), M(3), "cd-summary", M(4), M(5)], "the divider sits after what it covers; nothing is hidden");
    await s.page.locator(".cd-summary-label").click();
    assert.equal((await s.page.locator(".cd-summary-text").textContent()).trim(), "They planned a trip to Goa.");
    await s.page.getByText("Edit summary").click();
    await s.page.locator(".cd-summary textarea").fill("They are planning four days in Goa.");
    await s.page.locator(".cd-summary").getByText("Save").click();
    assert.deepEqual(await s.posted("summary"), [{ type: "summary", text: "They are planning four days in Goa." }]);
    await ctx(20000, { compactable: false });
    await s.page.locator("#cd-context").click();
    assert.equal(await pop.getByText("Compact now").isDisabled(), true, "nothing older left to summarize: not offered");
    assert.equal(await pop.locator(".cd-pop-why").textContent(), "Everything before your last exchange is already summarized.");
    await pop.getByText("Continue in a new chat").click();
    assert.equal((await s.posted("carry")).length, 1);
    await s.send({ type: "opened", earlier: 0, busy: false, messages: [],
      conversation: conversation({ id: `chat_${"c".repeat(32)}`, title: "Long", carried: { from: ID, title: "Long", text: "**Goa**, four days.\n\n- Anya is vegetarian\n- ₹40,000" } }) });
    assert.equal(await s.page.locator(".cd-carried .cd-summary-label").textContent(), "Continued from \u201cLong\u201d");
    // Models write summaries in Markdown even when asked for plain text: shown as it reads, never as asterisks.
    assert.deepEqual(await s.page.locator(".cd-carried .cd-summary-text").evaluate((n) => [n.querySelector("strong")?.textContent, n.querySelectorAll("li").length, n.textContent.includes("**")]),
      ["Goa", 2, false]);
    assert.equal(await s.page.locator("#cd-context").isHidden(), true, "a new chat: counted afresh");
    assert.equal(await s.page.locator("#cd-temp-toggle").isHidden(), true, "a chat carried over can't be swapped for a temporary one");
    await s.send({ type: "turn", state: "started", replyId: M(9) });
    await s.send({ type: "activity", messageId: M(9), kind: "compacting", text: "" });
    await s.frame();
    assert.match(await s.page.locator(".cd-assistant .cd-activity").textContent(), /Summarizing earlier messages/, "while a reply waits on it");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-window.png") });
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a question asked mid-sentence: the sentence keeps its full stop above the card, never a lone one below", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const text = "So let's just do it.\n\nPick one.";
    const question = { at: "So let's just do it".length, question: "₹500 at 10% for 2 years?", options: ["₹605", "₹600"], prompt: "My answer: {answer}." };
    await s.send({ type: "opened", conversation: conversation({ title: "Quiz" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Quiz me" }, { id: M(2), role: "assistant", text, finish: "stop", questions: [question] }] });
    await s.frame();
    const bodies = await s.page.locator(`.cd-assistant[data-id="${M(2)}"] > .cd-body`).allInnerTexts();
    assert.deepEqual(bodies.map((b) => b.trim()), ["So let's just do it.", "Pick one."]);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a question in the answer: a card where it was asked, Continue sends the choice, and then it shows it", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const question = { at: 23, question: "Where is the money held?", options: ["Savings in India", "Company profits"], prompt: "From {answer}." };
    await s.send({ type: "opened", conversation: conversation({ title: "London" }), earlier: 0, busy: false,
                   messages: [{ id: M(1), role: "user", text: "Can I buy a flat in London?" }] });
    // Mid-reply: the card appears where the model asked, and the reply goes on below it.
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "delta", messageId: M(2), text: "Get a written opinion.\n" });
    await s.send({ type: "question", messageId: M(2), question });
    await s.send({ type: "delta", messageId: M(2), text: "\nThe answer matters." });
    await s.frame();
    const parts = await s.page.locator(`.cd-assistant[data-id="${M(2)}"] > *`).evaluateAll((n) => n.map((x) => x.className));
    assert.deepEqual(parts.slice(0, 3), ["text cd-body", "cd-question", "text cd-body"]);
    const card = s.page.locator(".cd-question");
    assert.equal(await card.locator(".cd-question-text").textContent(), "Where is the money held?");
    assert.deepEqual(await card.locator(".cd-option").allTextContents(), ["Savings in India", "Company profits", "Something else"]);
    assert.equal(await card.locator("input[type=radio]").first().isDisabled(), true, "not while it's still answering");
    assert.equal(await card.locator(".cd-question-note").textContent(), "Answer when the reply finishes");
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Get a written opinion.\n\nThe answer matters.",
                                               finish: "stop", questions: [question] } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    const go = card.getByRole("button", { name: "Continue" });
    assert.equal(await go.isDisabled(), true, "nothing chosen yet");
    assert.equal(await card.locator(".cd-other").isHidden(), true);
    await card.getByText("Something else").click();
    assert.equal(await card.locator(".cd-other").evaluate((n) => n === document.activeElement), true, "your own answer, typed at once");
    await card.locator(".cd-other").fill("An inheritance");
    await s.send({ type: "turn", state: "ended", replyId: M(2) });       // the chat redraws: what you picked stays
    assert.equal(await card.locator(".cd-other").inputValue(), "An inheritance");
    assert.equal(await card.locator('input[type=radio]').last().isChecked(), true);
    await card.locator(".cd-other").press("Enter");
    const [sent] = await s.posted("answer");
    assert.deepEqual([sent.messageId, sent.question, sent.choice], [M(2), 0, "An inheritance"]);
    assert.equal(await s.page.locator("#cd-send").isDisabled(), true, "it's answering now");
    await s.send({ type: "message", message: { id: M(3), role: "user", text: "From An inheritance.",
                                               answers: { message: M(2), question: 0, choice: "An inheritance" } } });
    await s.frame();
    assert.equal(await card.getAttribute("data-state"), "answered");
    assert.equal(await card.locator(".cd-question-note").textContent(), "Answered");
    assert.deepEqual([await card.locator(".cd-other").inputValue(), await card.locator(".cd-other").isDisabled()], ["An inheritance", true]);
    assert.equal(await card.getByRole("button", { name: "Continue" }).count(), 0);
    // A question you moved on from is kept, and says so; a pick from a list option shows as that option.
    await s.send({ type: "opened", conversation: conversation({ title: "London" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Can I buy a flat?" },
      { id: M(2), role: "assistant", text: "Asked.", finish: "stop", questions: [question] },
      { id: M(3), role: "user", text: "Actually, tell me about taxes." },
      { id: M(4), role: "assistant", text: "Asked again.", finish: "stop", questions: [question] },
      { id: M(5), role: "user", text: "From Company profits.", answers: { message: M(4), question: 0, choice: "Company profits" } }] });
    const [moved, picked] = [s.page.locator(`[data-id="${M(2)}"] .cd-question`), s.page.locator(`[data-id="${M(4)}"] .cd-question`)];
    assert.deepEqual([await moved.getAttribute("data-state"), await moved.locator(".cd-question-note").textContent()], ["passed", "Not answered"]);
    assert.deepEqual([await moved.locator("input:checked").count(), await moved.locator(".cd-other").isHidden()], [0, true],
                     "what you'd picked but never sent isn't shown as an answer");
    assert.equal(await picked.getByLabel("Company profits").isChecked(), true);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-question.png") });
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a card of several questions: numbered, the first answers chosen, one button sends them all", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const form = { at: 22, question: "Who should own it?", options: ["Only me", "Jointly"], prompt: "Build my plan.",
      submit: "Build my family remittance plan", questions: [
        { question: "Who should own it?", options: ["Only me", "Jointly"] },
        { question: "Which relatives could contribute?", options: ["Spouse and/or parents", "Brothers and/or sisters", "Adult children"] },
        { question: "Where in the UK is the property?", options: ["England, including London", "Scotland", "Wales"] }] };
    await s.send({ type: "opened", conversation: conversation({ title: "London" }), earlier: 0, busy: false,
                   messages: [{ id: M(1), role: "user", text: "Can my family fund my flat?" }] });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "delta", messageId: M(2), text: "Decide who owns it first." });
    await s.send({ type: "question", messageId: M(2), question: form });
    await s.frame();
    const card = s.page.locator(".cd-question");
    assert.equal(await card.getAttribute("class"), "cd-question cd-form");
    assert.deepEqual(await card.locator(".cd-question-text").allTextContents(),
                     ["1. Who should own it?", "2. Which relatives could contribute?", "3. Where in the UK is the property?"]);
    assert.equal(await card.locator(".cd-other").count(), 0, "no box of its own: they can write in the chat");
    assert.equal(await card.locator("input:checked").count(), 0, "nothing chosen while it's still answering");
    assert.equal(await card.locator(".cd-question-note").textContent(), "Answer when the reply finishes");
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Decide who owns it first.", finish: "stop", questions: [form] } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    assert.deepEqual(await card.locator("input:checked").evaluateAll((n) => n.map((x) => x.value)),
                     ["Only me", "Spouse and/or parents", "England, including London"], "the first answer of each, until changed");
    await card.getByText("Brothers and/or sisters").click();
    await s.send({ type: "turn", state: "ended", replyId: M(2) });       // the chat redraws: what you picked stays
    assert.equal(await card.getByLabel("Brothers and/or sisters").isChecked(), true);
    if (process.env.DGC_SHOTS) await card.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-question-form.png") });
    await card.getByRole("button", { name: "Build my family remittance plan" }).click();
    const [answer] = await s.posted("answer");
    assert.deepEqual([answer.question, answer.choice, answer.choices],
                     [0, "Only me", ["Only me", "Brothers and/or sisters", "England, including London"]]);
    assert.equal(await s.page.locator("#cd-send").isDisabled(), true, "it's answering now");
    await s.send({ type: "message", message: { id: M(3), role: "user", text: "Build my plan.\n\nWho should own it? Only me",
      answers: { message: M(2), question: 0, choice: "Only me", choices: ["Only me", "Brothers and/or sisters", "Wales"] } } });
    await s.frame();
    assert.equal(await card.getAttribute("data-state"), "answered");
    assert.deepEqual(await card.locator("input:checked").evaluateAll((n) => n.map((x) => x.value)),
                     ["Only me", "Brothers and/or sisters", "Wales"], "it shows what was sent");
    assert.equal(await card.locator("input:not(:disabled)").count(), 0);
    assert.equal(await card.locator(".cd-question-note").textContent(), "Answered");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the queue: what you send while it answers waits above the box and goes when the reply finishes; Stop gives it all back", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const sends = async () => (await s.posted("send")).map((m) => m.text);
    const box = s.page.locator("#cd-input"), queue = s.page.locator("#cd-queue");
    await s.send({ type: "opened", conversation: conversation(), messages: [{ id: M(1), role: "user", text: "Plan a trip." }], earlier: 0, busy: false });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    assert.equal(await queue.isHidden(), true, "nothing queued: no queue");
    assert.equal(await s.page.locator("#cd-send").isHidden(), true, "an empty box while it answers: Stop only");
    await box.fill("And the budget?");
    assert.deepEqual([await s.page.locator("#cd-send").isVisible(), await s.page.locator("#cd-stop").isVisible()], [true, true],
                     "something typed: Send, to queue it, beside Stop");
    assert.equal(await s.page.locator("#cd-send").getAttribute("aria-label"), "Queue message");
    await box.press("Enter");
    await box.fill("And the weather?");
    await s.page.locator("#cd-send").click();
    assert.deepEqual(await sends(), [], "nothing is sent while it answers");
    assert.equal(await box.evaluate((n) => n.value), "");
    assert.deepEqual([await s.page.locator("#cd-send").isHidden(), await s.page.locator("#cd-stop").isVisible()], [true, true],
                     "queued, the box is empty again: Stop only");
    assert.deepEqual(await queue.locator(".cd-queue-text").allTextContents(), ["And the budget?", "And the weather?"]);
    assert.match(await queue.locator(".cd-queue-head").textContent(), /^2 queued/);
    if (process.env.DGC_SHOTS) await s.page.locator(".cd-box").screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-queue.png") });
    // Up in an empty box takes back the last one to edit; Enter queues it again.
    await box.press("ArrowUp");
    assert.equal(await box.evaluate((n) => n.value), "And the weather?");
    assert.deepEqual(await queue.locator(".cd-queue-text").allTextContents(), ["And the budget?"]);
    await box.fill("And the weather in May?"); await box.press("Enter");
    // The reply finishes: the first goes, and the next waits for its reply.
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    assert.deepEqual(await sends(), ["And the budget?"]);
    assert.deepEqual(await queue.locator(".cd-queue-text").allTextContents(), ["And the weather in May?"]);
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await s.send({ type: "turn", state: "ended", replyId: M(4) });
    assert.deepEqual(await sends(), ["And the budget?", "And the weather in May?"], "one a reply, in order");
    assert.equal(await queue.isHidden(), true);
    // Stop: the reply ends and nothing queued goes after it -- it's all back in the box, in order, for you.
    await s.send({ type: "turn", state: "started", replyId: M(6) });
    await box.fill("One"); await box.press("Enter");
    await box.fill("Two"); await box.press("Enter");
    await box.fill("Still typing");
    await s.page.locator("#cd-stop").click();
    assert.equal((await s.posted("stop")).length, 1);
    await s.send({ type: "turn", state: "ended", replyId: M(6) });
    assert.equal((await sends()).length, 2, "Stop: nothing queued is sent");
    assert.equal(await box.evaluate((n) => n.value), "One\n\nTwo\n\nStill typing");
    assert.equal(await queue.isHidden(), true);
    // A reply that fails: the same -- what waited is yours again.
    await box.fill("");
    await s.send({ type: "turn", state: "started", replyId: M(8) });
    await box.fill("Three"); await box.press("Enter");
    await s.send({ type: "error", message: "The model is not reachable." });
    await s.send({ type: "turn", state: "ended", replyId: M(8) });
    assert.equal((await sends()).length, 2);
    assert.equal(await box.evaluate((n) => n.value), "Three");
    // Edit and Remove on a row.
    await box.fill("");
    await s.send({ type: "turn", state: "started", replyId: M(9) });
    for (const words of ["Keep me", "Drop me", "Change me"]) { await box.fill(words); await box.press("Enter"); }
    // The queue is its pill on the bar above the box (prompt-tray-port.test.mjs): its rows open from the pill.
    assert.equal(await queue.isVisible(), false, "folded into its pill");
    await s.page.locator('#cd-tray .rail-chip[data-kind="queue"]').click();
    assert.equal(await queue.isVisible(), true);
    // The same row as Work: drag or arrow keys move it, and the menu copies it or takes it to the top.
    await queue.locator(".dgc-queue-row").nth(0).locator(".dgc-queue-handle").focus();
    await s.page.keyboard.press("ArrowDown");
    assert.deepEqual(await queue.locator(".cd-queue-text").allTextContents(), ["Drop me", "Keep me", "Change me"]);
    await queue.locator(".dgc-queue-row").nth(1).locator(".dgc-queue-more").click();
    await s.page.getByRole("menuitem", { name: "Move to top" }).click();
    assert.deepEqual(await queue.locator(".cd-queue-text").allTextContents(), ["Keep me", "Drop me", "Change me"]);
    await queue.getByRole("button", { name: "Remove queued message: Drop me" }).click();
    await queue.getByRole("button", { name: "Edit queued message: Change me" }).click();
    assert.equal(await box.evaluate((n) => n.value), "Change me");
    assert.deepEqual(await queue.locator(".cd-queue-text").allTextContents(), ["Keep me"]);
    // Kept with the chat: shown again on a reload while it answers; with nothing running, back in the box instead.
    const saved = await s.page.evaluate(() => window.__state[`queue:chat_${"a".repeat(32)}`]);
    assert.deepEqual(saved.map((q) => q.text), ["Keep me"]);
    await s.send({ type: "opened", conversation: conversation(), messages: [{ id: M(1), role: "user", text: "Plan a trip." }], earlier: 0, busy: false });
    assert.equal(await queue.isHidden(), true);
    assert.match(await box.evaluate((n) => n.value), /^Keep me/, "never sent on its own after a reload");
    assert.equal((await sends()).length, 2);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a queued message with pasted attachments is returned for review after a reload", async (t) => {
  if (skipOrFail(t)) return;
  const first = await openScreen();
  let saved;
  try {
    await first.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: true });
    await first.send({ type: "attached", items: [{ kind: "image", name: "paste.png", data: "data:image/png;base64,aA==" },
                                                   { kind: "text", name: "Pasted text", text: "long paste" }] });
    await first.page.locator("#cd-input").fill("Use both attachments");
    await first.page.locator("#cd-input").press("Enter");
    saved = await first.page.evaluate(() => window.__state);
    const entry = saved[`queue:${ID}`][0];
    assert.deepEqual(entry.pending, [], "large paste data is kept out of webview state");
    assert.equal(entry.lostAttachments, 2);
  } finally { await first.page.close(); }
  const second = await openScreen({ state: saved });
  try {
    await second.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: true });
    assert.equal(await second.page.locator("#cd-queue").isHidden(), true);
    assert.equal(await second.page.evaluate(() => document.getElementById("cd-input").value), "Use both attachments");
    assert.match(await second.page.locator("#cd-notice").textContent(), /attach them again/);
    await second.send({ type: "turn", state: "ended", replyId: M(2) });
    assert.deepEqual(await second.posted("send"), [], "a changed message must not send itself after reload");
    assert.deepEqual(second.errors, []);
  } finally { await second.page.close(); }
});

test("a reply that read a plugin says so under it (Used Aave), naming each one", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "USDC rate on Aave?" },
      { id: M(2), role: "assistant", text: "About 3.87% on the main market.", finish: "stop",
        plugins: [{ plugin: "aave", name: "Aave" }, { plugin: "evil", name: "<b>x</b>" }, "Context7"] },
      { id: M(3), role: "user", text: "Thanks" },
      { id: M(4), role: "assistant", text: "Any time.", finish: "stop" }] });
    await s.frame();
    assert.deepEqual(await s.page.locator(".cd-plugins-used").allTextContents(), ["Used Aave, <b>x</b>, Context7"],
                     "only the reply that read one, names as words (a bare name from an earlier build too)");
    assert.equal(await s.page.locator(".cd-plugins-used b").count(), 0);
    // Its logo, from the host: a plug until it comes, asked once for the plugins with an id.
    assert.equal(await s.page.locator(".cd-plugin-mark img").count(), 0);
    assert.deepEqual((await s.posted("pluginLogos")).map((m) => m.plugins), [["aave", "evil"]]);
    await s.send({ type: "pluginLogos", logos: { aave: "data:image/png;base64,iVBORw0KGgo=", evil: "javascript:alert(1)" } });
    assert.equal(await s.page.locator('.cd-plugin-mark[data-plugin-mark="aave"] img').getAttribute("src"), "data:image/png;base64,iVBORw0KGgo=");
    assert.equal(await s.page.locator('.cd-plugin-mark[data-plugin-mark="evil"] img').count(), 0, "only an image the host read");
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "USDC rate on Aave?" },
      { id: M(2), role: "assistant", text: "About 3.87%.", finish: "stop", plugins: [{ plugin: "aave", name: "Aave" }] }] });
    await s.frame();
    assert.equal(await s.page.locator('.cd-plugin-mark[data-plugin-mark="aave"] img').count(), 1, "drawn again with its logo");
    assert.equal((await s.posted("pluginLogos")).length, 1, "never asked again");
    await s.send({ type: "turn", state: "started", replyId: M(6) });
    await s.send({ type: "message", message: { id: M(5), role: "user", text: "Again?" } });
    await s.send({ type: "delta", messageId: M(6), text: "Checking" });
    await s.frame();
    assert.equal(await s.page.locator(`[data-id="${M(6)}"] .cd-plugins-used`).count(), 0, "not while it's still being written");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the queue while it summarizes: a message sent during Compact now goes once the summary is in", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), messages: [{ id: M(1), role: "user", text: "hi" }, { id: M(2), role: "assistant", text: "Hello.", finish: "stop" }], earlier: 0, busy: false });
    await s.send({ type: "activity", kind: "compacting", messageId: "c1", text: "" });
    await s.page.locator("#cd-input").fill("Now the next step?");
    await s.page.locator("#cd-input").press("Enter");
    assert.deepEqual(await s.posted("send"), [], "not while it summarizes");
    assert.deepEqual(await s.page.locator("#cd-queue .cd-queue-text").allTextContents(), ["Now the next step?"]);
    await s.send({ type: "compacted", summary: { text: "Said hello.", upto: M(2) } });
    assert.deepEqual((await s.posted("send")).map((m) => m.text), ["Now the next step?"], "the summary is in: it goes");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("deep research: the toggle, a plan that counts down, editing it, the reading as it goes, the report and its reader", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.page.clock.install();
    await s.send({ type: "opened", conversation: conversation({ title: "London" }), earlier: 0, busy: false, messages: [] });
    const toggle = s.page.locator("#cd-research");
    await toggle.click();
    assert.deepEqual([await toggle.getAttribute("aria-pressed"), await s.page.locator("#cd-input").getAttribute("data-placeholder")],
                     ["true", "What should I research?"]);
    await s.page.locator("#cd-input").fill("Can I buy a London flat with savings in India?");
    await s.page.keyboard.press("Enter");
    const [asked] = await s.posted("research");
    assert.equal(asked.text, "Can I buy a London flat with savings in India?");
    assert.equal(await toggle.getAttribute("aria-pressed"), "false", "one message: then it's off again");
    assert.equal((await s.posted("send")).length, 0);
    // The plan is made, then counts down.
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "message", message: { id: M(1), role: "user", text: asked.text, research: true } });
    await s.send({ type: "research", messageId: M(2), research: { status: "planning", question: asked.text } });
    await s.frame();
    assert.equal(await s.page.locator(".cd-research-chip").textContent(), "Deep research");
    assert.equal(await s.page.locator(".cd-research-label").textContent(), "Making a research plan…");
    const plan = { title: "London flat from India", steps: ["What FEMA and the LRS allow", "UK taxes for a non-resident"], sites: [] };
    await s.send({ type: "research", messageId: M(2), research: { status: "planned", question: asked.text, plan } });
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "**Research plan: London flat from India**",
                                               finish: "stop", research: { status: "planned", question: asked.text, plan } } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    const card = s.page.locator(".cd-research");
    assert.deepEqual(await card.locator(".cd-plan-steps li").allTextContents(), plan.steps);
    assert.match(await card.locator(".cd-countdown").textContent(), /^Starting in 1[45]s$/);
    assert.equal(await s.page.locator(".cd-assistant .cd-body").count(), 0, "the plan shows as the card, not twice");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-research-plan.png") });
    // Edit stops the count; the edited plan is what starts.
    await card.getByRole("button", { name: "Edit" }).click();
    await s.page.clock.runFor(20_000);
    assert.equal((await s.posted("researchStart")).length, 0, "editing: it waits for you");
    await card.locator("textarea").fill("What FEMA and the LRS allow\n\nStamp duty for a non-resident buyer");
    await card.locator(".cd-plan-field").nth(2).locator("input").fill("rbi.org.in, gov.uk");
    await card.getByRole("button", { name: "Start research" }).click();
    const [started] = await s.posted("researchStart");
    assert.deepEqual(started.plan, { title: "London flat from India", steps: ["What FEMA and the LRS allow", "Stamp duty for a non-resident buyer"],
                                     sites: ["rbi.org.in", "gov.uk"] });
    // As it reads.
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    const pageNow = await s.page.evaluate(() => Date.now());            // the page's clock, which the test runs
    const running = (extra) => s.send({ type: "research", messageId: M(2), research: { status: "running", question: asked.text,
      plan: started.plan, round: 1, reads: 2, started_at: new Date(pageNow - 65_000).toISOString(),
      notes: [{ n: 1, title: "Master Direction - LRS", url: "https://rbi.org.in/lrs" }],
      activity: [{ kind: "round", text: "Round 1: choosing what to search" }, { kind: "search", text: "LRS property abroad" },
                 { kind: "read", text: "Master Direction - LRS", url: "https://rbi.org.in/lrs" },
                 { kind: "note", text: "Master Direction - LRS", n: 1 }, { kind: "skip", text: "Couldn't read example.com: timed out" }],
      ...extra } });
    await running();
    await s.frame();
    assert.equal(await card.locator(".cd-research-label").textContent(), "Researching…");
    assert.equal(await card.locator(".cd-research-stats").textContent(), "round 1 · 2 pages read · 1 noted · 1:05");
    assert.deepEqual(await card.locator(".cd-research-log li").allTextContents(),
      ["Round 1: choosing what to search", "Searching: LRS property abroad", "Reading: Master Direction - LRS",
       "Noted: [1] Master Direction - LRS", "Skipped: Couldn't read example.com: timed out"]);
    const steer = card.locator(".cd-steer-input");
    await steer.click();
    await steer.pressSequentially("I'm an N");
    await running({ reads: 3 });                         // progress redraws the card while you type
    await s.frame();
    assert.equal(await s.page.locator(".cd-steer-input").evaluate((n) => n === document.activeElement), true, "the keys stay");
    await s.page.keyboard.type("RI");
    await s.page.keyboard.press("Enter");
    assert.deepEqual((await s.posted("steer")).map((m) => m.text), ["I'm an NRI"]);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-research-running.png") });
    // The report streams under the card, then it's done.
    await s.send({ type: "research", messageId: M(2), research: { status: "writing", plan: started.plan, reads: 3, notes: [], activity: [] } });
    await s.send({ type: "delta", messageId: M(2), text: "# London flat\n\nThe LRS allows it [1]." });
    await s.frame();
    assert.equal(await card.locator(".cd-research-label").textContent(), "Writing the report…");
    assert.match(await s.page.locator(".cd-assistant .cd-body").textContent(), /The LRS allows it/);
    const report = "# London flat\n\n## The rules\n\nThe LRS allows it [1].\n\n## Taxes\n\nStamp duty is higher [2].";
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: report, finish: "stop",
      sources: [{ n: 1, title: "LRS", url: "https://rbi.org.in/lrs" }, { n: 2, title: "SDLT", url: "https://gov.uk/sdlt" }],
      research: { status: "done", plan: started.plan, round: 2, read: ["a", "b", "c"], started_at: "2026-10-10T10:00:00Z",
                  finished_at: "2026-10-10T10:06:30Z", notes: [{ n: 1, title: "LRS", url: "u", note: "x" }, { n: 2, title: "SDLT", url: "v", note: "y" }],
                  check: { claims: 5, checked: 5, supported: 4, invalid: 0, unsupported: [{ claim: "No visa is needed", cites: [2] }] },
                  activity: [{ kind: "write", text: "Writing the report" }] } } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    assert.equal(await card.locator(".cd-research-stats").textContent(), "3 pages read · 2 noted · 6:30 · citations: 4 of 5 hold up");
    await card.getByText("How it was researched").click();
    assert.deepEqual(await card.locator(".cd-research-unsupported li").allTextContents(), ["No visa is needed"]);
    await card.getByRole("button", { name: "Open report" }).click();
    const reader = s.page.locator("#cd-reader");
    assert.equal(await reader.getAttribute("role"), "dialog");
    assert.deepEqual(await reader.locator(".cd-reader-link").allTextContents(), ["London flat", "The rules", "Taxes"]);
    assert.equal(await reader.locator(".cd-reader-sources .cd-source").count(), 2);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-research-reader.png") });
    await reader.getByRole("button", { name: "Export…" }).click();
    assert.deepEqual((await s.posted("exportReport")).map((m) => [m.messageId, m.title]), [[M(2), "London flat from India"]]);
    await s.page.keyboard.press("Escape");
    assert.equal(await reader.count(), 0);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-research-done.png") });
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("deep research that stopped, or was cut short by a restart, offers to write from what it found", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const plan = { title: "Scooters", steps: ["Range and price"], sites: [] };
    const reply = (status, extra = {}) => ({ id: M(2), role: "assistant", text: "Research stopped: 4 pages read, 2 with something useful.",
      finish: "cancelled", research: { status, plan, round: 1, read: ["a", "b", "c", "d"], notes: [{ n: 1, title: "A", url: "u", note: "x" },
      { n: 2, title: "B", url: "v", note: "y" }], activity: [{ kind: "search", text: "scooters" }], ...extra } });
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false,
                   messages: [{ id: M(1), role: "user", text: "Scooters", research: true }, reply("stopped")] });
    const card = s.page.locator(".cd-research");
    assert.equal(await card.locator(".cd-research-label").textContent(), "Research stopped");
    assert.equal(await s.page.locator(".cd-end").count(), 0, "no Continue: this isn't a cut-off reply");
    await card.getByRole("button", { name: "Write the report from 2 sources" }).click();
    assert.deepEqual((await s.posted("researchStart")).map((m) => [m.messageId, m.write]), [[M(2), true]]);
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false,
                   messages: [{ id: M(1), role: "user", text: "Scooters", research: true }, reply("running")] });
    assert.equal(await card.locator(".cd-research-label").textContent(), "Research was interrupted");
    await card.getByRole("button", { name: "Keep researching" }).click();
    assert.deepEqual((await s.posted("researchStart")).map((m) => m.write), [true, undefined]);
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Scooters", research: true },
      { id: M(2), role: "assistant", text: "plan", finish: "stop", research: { status: "planned", plan } },
      { id: M(3), role: "user", text: "Never mind" }] });
    assert.equal(await s.page.locator(".cd-research .cd-research-note").textContent(), "Not started.");
    assert.equal(await s.page.locator(".cd-countdown").count(), 0, "reopened: no count, and an old plan never starts itself");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("deep research: a new plan you don't touch starts by itself when the count runs out", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.page.clock.install();
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [] });
    await s.page.locator("#cd-research").click();
    await s.page.locator("#cd-input").fill("Scooters under 1.5 lakh");
    await s.page.keyboard.press("Enter");
    const plan = { title: "Scooters", steps: ["Range and price"], sites: [] };
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "research", messageId: M(2), research: { status: "planned", plan } });
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "plan", finish: "stop", research: { status: "planned", plan } } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.page.clock.runFor(10_000);
    assert.match(await s.page.locator(".cd-countdown").textContent(), /^Starting in [56]s$/);
    assert.equal((await s.posted("researchStart")).length, 0);
    await s.page.clock.runFor(6_000);
    assert.deepEqual((await s.posted("researchStart")).map((m) => [m.messageId, m.plan, m.write]), [[M(2), undefined, undefined]]);
    assert.equal(await s.page.locator("#cd-send").isVisible(), false, "it's running: Stop, not Send");
  } finally { await s.page.close(); }
});

test("deep research: how deep it goes, its budget as it reads, the steps it has covered, and how it was researched", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const plan = { title: "Home loans in Pune", steps: ["Rates in 2026", "Processing fees", "Prepayment rules"], sites: [] };
    const planned = { status: "planned", plan, depth: "standard", budget: { rounds: 6, pages: 40, minutes: 15, least: 20 } };
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Home loans for a ₹70 lakh flat in Pune", research: true },
      { id: M(2), role: "assistant", text: "plan", finish: "stop", research: planned }] });
    const card = s.page.locator(".cd-research");
    assert.equal(await card.locator(".cd-plan-depth").textContent(), "Standard: reads up to 40 pages, in up to 15 minutes.");
    await card.getByRole("button", { name: "Edit" }).click();
    const depth = card.locator(".cd-plan-field").nth(3).locator("select");
    assert.equal(await depth.inputValue(), "standard");
    assert.deepEqual(await depth.locator("option").allTextContents(), ["Quick: reads up to 15 pages, in up to 5 minutes",
      "Standard: reads up to 40 pages, in up to 15 minutes", "Thorough: reads up to 80 pages, in up to 30 minutes"]);
    await depth.selectOption("thorough");
    await card.getByRole("button", { name: "Start research" }).click();
    const [started] = await s.posted("researchStart");
    assert.equal(started.plan.depth, "thorough", "a depth you change goes with the plan");
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    // Before the first page is read, 4 being fetched are not 4 read (a Reel take, 1 Dec: 4, 1, 2, 4 in round 1).
    await s.send({ type: "research", messageId: M(2), research: { ...planned, status: "running", depth: "thorough",
      budget: { rounds: 10, pages: 80, minutes: 30, least: 40 }, round: 1, reads: 4, found: 12, notes: [], activity: [] } });
    await s.frame();
    assert.equal(await card.locator(".cd-research-stats").textContent(), "round 1 of 10 · 0 of 80 pages read · 12 sources found");
    await s.send({ type: "research", messageId: M(2), research: { ...planned, status: "running", depth: "thorough",
      budget: { rounds: 10, pages: 80, minutes: 30, least: 40 }, round: 3, reads: 25, opened: 23, found: 96, covered: [1, 3],
      notes: [{ n: 1, title: "SBI", url: "https://sbi.co.in" }],
      activity: [{ kind: "gap", text: "Prepayment rules for fixed-rate loans" }, { kind: "pick", text: "Chose 9 of 31 results to read" }] } });
    await s.frame();
    assert.equal(await card.locator(".cd-research-stats").textContent(), "round 3 of 10 · 23 of 80 pages read · 96 sources found");
    assert.deepEqual(await card.locator(".cd-research-log li").allTextContents(),
                     ["Still missing: Prepayment rules for fixed-rate loans", "Chose 9 of 31 results to read"]);
    await card.getByText(/^Research plan · 3 steps · 2 covered so far$/).click();
    assert.deepEqual(await card.locator(".cd-plan-steps li").evaluateAll((items) => items.map((li) => li.classList.contains("cd-step-covered"))),
                     [true, false, true]);
    const how = "How this was researched: 6 rounds of searching and reading, 31 searches, 112 sources found, 38 pages read (35 in full), "
      + "29 of them used, 13 minutes. Citations checked: 52 of 55 cited claims hold up against their sources.";
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "# Home loans\n\nRates start at 7.5% [1].", finish: "stop",
      sources: [{ n: 1, title: "SBI", url: "https://sbi.co.in" }],
      research: { status: "done", plan, depth: "thorough", budget: { rounds: 10, pages: 80, minutes: 30 }, round: 6, opened: 38, found: 112,
                  seconds: 785, started_at: "2026-10-10T10:00:00Z", finished_at: "2026-10-10T11:00:00Z", how,
                  notes: [{ n: 1, title: "SBI", url: "u", note: "x" }], check: { claims: 55, checked: 55, supported: 52 }, activity: [] } } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    assert.equal(await card.locator(".cd-research-stats").textContent(), "38 pages read · 112 sources found · 13:05 · citations: 52 of 55 hold up",
                 "the time it spent, not the hour on the clock");
    assert.equal(await s.page.locator(".cd-research-how").textContent(), how);
    const order = await s.page.locator(".cd-assistant").evaluate((node) => [".cd-body", ".cd-research-how", ".cd-sources-button"]
      .map((sel) => [...node.querySelectorAll("*")].indexOf(node.querySelector(sel))));
    assert.ok(order[0] < order[1] && order[1] < order[2], `the report, how it was researched, then its sources: ${order}`);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-research-how.png") });
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("deep research on a model with a big window: the plan and How deep say the budget it really has", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const plan = { title: "Coding models", steps: ["What shipped", "Benchmarks", "Hardware"], sites: [] };
    const depths = { quick: { rounds: 3, pages: 15, minutes: 5 }, standard: { rounds: 10, pages: 80, minutes: 25 },
                     thorough: { rounds: 16, pages: 160, minutes: 50 } };
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Open-weight coding models for local use", research: true },
      { id: M(2), role: "assistant", text: "plan", finish: "stop",
        research: { status: "planned", plan, depth: "standard", budget: depths.standard, depths } }] });
    const card = s.page.locator(".cd-research");
    assert.equal(await card.locator(".cd-plan-depth").textContent(), "Standard: reads up to 80 pages, in up to 25 minutes.");
    await card.getByRole("button", { name: "Edit" }).click();
    const howDeep = card.locator(".cd-plan-field").nth(3).locator("select");
    assert.equal(await howDeep.inputValue(), "standard");
    assert.deepEqual(await howDeep.locator("option").allTextContents(),
                     ["Quick: reads up to 15 pages, in up to 5 minutes", "Standard: reads up to 80 pages, in up to 25 minutes",
                      "Thorough: reads up to 160 pages, in up to 50 minutes"]);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("deep research: the line on how it was researched opens on each claim the check corrected or removed", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const plan = { title: "Home loans", steps: ["Rates"], sites: [] };
    const how = "How this was researched: 5 rounds of searching and reading, 30 searches, 120 sources found, 40 pages read in full, "
      + "38 of them used, 3 minutes. Citations checked: 70 of 74 cited claims hold up against their sources; 1 corrected, 1 removed: no source backed it.";
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Home loans", research: true },
      { id: M(2), role: "assistant", text: "# Home loans\n\nICICI's rate starts at 8.75% [4].", finish: "stop",
        sources: [{ n: 4, title: "ICICI", url: "https://icici.example" }],
        research: { status: "done", plan, round: 5, opened: 40, how, notes: [], activity: [],
                    check: { claims: 74, checked: 74, supported: 70, first: 68, page: 2,
                             corrected: [{ claim: "ICICI's rate starts at 8.50%.", now: "ICICI's rate starts at 8.75%.", why: "The source gives 8.75%, not 8.50%" }],
                             removed: [{ claim: "SBI is the largest lender in Pune.", cites: [1], why: "No source backed it." }],
                             judgement: [{ claim: "Ask for the spread in writing.", why: "The report's own advice." },
                                         // Markdown as written in the report (a Reel take, 1 Dec): words only in the list.
                                         { claim: "US shipment values (2010–2022, nominal):** $1.96/Wp to $0.39/Wp, a *fall* of `80%`.", why: "Derived." }] } } }] });
    const line = s.page.locator("details.cd-research-how");
    assert.equal(await line.locator("summary").textContent(), how, "one line, as before");
    assert.equal(await line.locator(".cd-research-corrected li").isVisible(), false, "the detail is a click away");
    await line.locator("summary").click();
    assert.deepEqual(await line.locator(".cd-research-corrected li").allTextContents(),
                     ["ICICI's rate starts at 8.50%. → ICICI's rate starts at 8.75%. (The source gives 8.75%, not 8.50%)"]);
    assert.deepEqual(await line.locator(".cd-research-removed li").allTextContents(), ["SBI is the largest lender in Pune."]);
    assert.deepEqual(await line.locator(".cd-research-judgement li").allTextContents(),
                     ["Ask for the spread in writing.", "US shipment values (2010–2022, nominal): $1.96/Wp to $0.39/Wp, a fall of 80%."]);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-research-how-corrected.png") });
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a send refused before it starts gives back what was typed, and never leaves the box stuck", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [] });
    // A finished turn first: its reply id mustn't make a later refusal look like a running reply.
    await s.page.locator("#cd-input").fill("hi");
    await s.page.keyboard.press("Enter");
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Hello.", finish: "stop" } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.page.locator("#cd-research").click();
    await s.page.locator("#cd-input").fill("Scooters under 1.5 lakh");
    await s.page.keyboard.press("Enter");
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), "");
    await s.send({ type: "error", message: "Deep research needs a context window of at least 16k: choose 32k or more in Settings." });
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), "Scooters under 1.5 lakh", "nothing typed is lost");
    assert.equal(await s.page.locator("#cd-research").getAttribute("aria-pressed"), "true", "still a research request");
    assert.deepEqual([await s.page.locator("#cd-stop").isHidden(), await s.page.locator("#cd-send").isDisabled()], [true, false],
                     "not stuck as if a reply were running");
    assert.match(await s.page.locator("#cd-notice").textContent(), /at least 16k/);
  } finally { await s.page.close(); }
});

test("memory: a reply says what it saved, with Forget, and the way to everything remembered", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "I'm vegetarian and I moved to Goa" },
      { id: M(2), role: "assistant", text: "Noted.", finish: "stop", memory: [
        { op: "saved", id: "mem_aaaaaaaaaaaa", text: "Is vegetarian" }, { op: "forgot", id: "mem_bbbbbbbbbbbb", text: "Lives in Pune" }] }] });
    const note = s.page.locator(".cd-memory");
    assert.deepEqual(await note.locator(".cd-memory-text").allTextContents(), ["Remembered: Is vegetarian", "Forgot: Lives in Pune"]);
    assert.equal(await note.locator(".cd-memory-forget").count(), 1, "Forget only for what it kept");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-memory-chip.png") });
    await note.getByRole("button", { name: "Forget" }).click();
    assert.deepEqual(await s.posted("forgetMemory"), [{ type: "forgetMemory", id: "mem_aaaaaaaaaaaa" }]);
    await s.frame();
    assert.equal(await note.locator(".cd-memory-text").first().textContent(), "Forgotten: Is vegetarian");
    assert.equal(await note.locator(".cd-memory-forget").count(), 0);
    await note.getByRole("button", { name: "Manage memory" }).click();
    assert.equal((await s.posted("openMemory")).length, 1);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the Library's Files: show what you uploaded or what ChatDGC made; shown again, it asks again with the filter kept", async (t) => {
  if (skipOrFail(t)) return;
  const { page, errors, send, posted, menu, pick, names, metas } = await openLibraryPage();
  try {
    const made = { source: "chat", chat_id: `chat_${"a".repeat(32)}`, id: `att_${"1".repeat(32)}`, name: "LRS brief.docx", kind: "document",
                   type: "document", size: 4754, created_at: new Date().toISOString(), chat_title: "Visa", made: true };
    await send({ type: "library", files: [made], total: 1, next: null, counts: { document: 1 }, origins: { made: 1, uploaded: 2 } });
    assert.deepEqual(await page.locator("#library-filters .lib-filter").allTextContents(), ["KindAll", "FromAll"]);
    assert.deepEqual(await menu("origin"), ["All", "Uploaded", "Made by ChatDGC"]);
    assert.deepEqual(await metas(), ["made by Visa · now · Document · 5 KB"]);
    await pick("origin", "Made by ChatDGC");
    assert.deepEqual((await posted("list")).at(-1), { type: "list", query: "", kind: "", origin: "made", offset: 0 });
    await send({ type: "library", files: [made], total: 1, next: null, counts: { document: 1 }, origins: { made: 1, uploaded: 2 } });
    assert.equal(await page.locator("#library-filter-origin .dgc-folder-v").textContent(), "Made by ChatDGC");
    await send({ type: "refresh" });
    assert.deepEqual((await posted("list")).at(-1), { type: "list", query: "", kind: "", origin: "made", offset: 0 },
                     "shown again: asked again, with the filter kept");
    assert.equal((await names()).length, 1, "what it showed stays until the new list comes");
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("study mode: the chat's, on when it opens on, sent with each message, and off for a chat without it", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const study = s.page.locator("#cd-study");
    await s.send({ type: "opened", conversation: conversation({ title: "Fractions", study: true }), earlier: 0, busy: false, messages: [] });
    await s.frame();
    assert.equal(await study.getAttribute("aria-pressed"), "true", "a chat in study mode opens with it on");
    assert.equal(await s.page.locator("#cd-input").getAttribute("data-placeholder"), "What do you want to learn?");
    await s.page.locator("#cd-input").fill("Teach me halves");
    await s.page.keyboard.press("Enter");
    assert.equal((await s.posted("send")).at(-1).study, true);
    await s.send({ type: "opened", conversation: conversation({ id: `chat_${"9".repeat(32)}`, title: "Other" }), earlier: 0, busy: false, messages: [] });
    await s.frame();
    assert.equal(await study.getAttribute("aria-pressed"), "false", "another chat: as it is");
    assert.equal(await s.page.locator("#cd-input").getAttribute("data-placeholder"), "Ask anything");
    await study.click();
    assert.equal(await study.getAttribute("aria-pressed"), "true");
    await s.page.locator("#cd-input").fill("x");          // a redraw keeps what the box asks for
    assert.equal(await s.page.locator("#cd-input").getAttribute("data-placeholder"), "What do you want to learn?");
    await s.page.locator("#cd-input").fill("");
    await s.page.locator("#cd-research").click();
    assert.equal(await s.page.locator("#cd-input").getAttribute("data-placeholder"), "What should I research?", "research asks for its own");
    await s.page.locator("#cd-input").fill("y");
    assert.equal(await s.page.locator("#cd-input").getAttribute("data-placeholder"), "What should I research?", "and keeps it as you type");
    await s.page.locator("#cd-input").fill("");
    await s.page.locator("#cd-research").click();
    await study.click();
    assert.equal(await study.getAttribute("aria-pressed"), "false", "and off again");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("writing blocks: a draft reads as the email or message it is, with Copy, Open in mail app and Edit in place", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const email = "To: rao@example.com\nSubject: Moving out of 4B\n\nDear Mr Rao,\n\nI'm **leaving** on 30 November.";
    const fence = "```";
    const text = `Here it is, see [the notice rules](https://example.gov/notice).\n\n${fence}email\n${email}\n${fence}\n\nFor WhatsApp:\n\n`
      + `${fence}\ndraft\nHey all, party at 7!\n${fence}\n\nAnd code:\n\n${fence}python\nprint(1)\n${fence}`;
    await s.send({ type: "opened", conversation: conversation({ title: "Notice" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Draft my notice" }, { id: M(2), role: "assistant", text, finish: "stop" }] });
    await s.frame();
    const drafts = s.page.locator(".cd-draft");
    assert.deepEqual(await drafts.evaluateAll((n) => n.map((x) => x.dataset.kind)), ["email", "draft"], "the label on its own line too");
    assert.equal(await s.page.locator("pre.code").count(), 1, "code stays code");
    const mail = drafts.first();
    assert.equal(await mail.locator(".cd-draft-to").textContent(), "To: rao@example.com");
    assert.equal(await mail.locator(".cd-draft-subject").textContent(), "Moving out of 4B");
    assert.equal(await mail.locator(".cd-draft-body").textContent(), "Dear Mr Rao,\n\nI'm leaving on 30 November.", "no stray marks");
    assert.equal(await mail.locator("b, strong").count(), 0, "words, never markup");
    assert.deepEqual(await mail.locator(".cd-draft-tool").allInnerTexts(), ["Copy", "Open in mail app", "Edit"]);
    assert.deepEqual(await drafts.nth(1).locator(".cd-draft-tool").allInnerTexts(), ["Copy", "Edit"], "a message has no mail app");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-writing-blocks.png") });
    await mail.getByRole("button", { name: "Copy" }).click();
    assert.equal((await s.posted("copy")).at(-1).text, "Dear Mr Rao,\n\nI'm leaving on 30 November.");
    await mail.getByRole("button", { name: "Open in mail app" }).click();
    assert.deepEqual((await s.posted("openMail")).at(-1), { type: "openMail", to: "rao@example.com", cc: "", bcc: "",
                                                           subject: "Moving out of 4B", body: "Dear Mr Rao,\n\nI'm leaving on 30 November." });
    // Edit in place: as it reads; Save sends the block's words, refused comes back to editing, saved is the reply's.
    await mail.getByRole("button", { name: "Edit" }).click();
    assert.equal(await mail.locator(".cd-draft-subject-input").inputValue(), "Moving out of 4B");
    assert.equal(await mail.locator(".cd-draft-text").inputValue(), "Dear Mr Rao,\n\nI'm leaving on 30 November.");
    await mail.locator(".cd-draft-text").fill("Dear Mr Rao,\n\nI'm leaving on 1 December.");
    await mail.getByRole("button", { name: "Save" }).click();
    const edited = "To: rao@example.com\nSubject: Moving out of 4B\n\nDear Mr Rao,\n\nI'm leaving on 1 December.";
    assert.deepEqual((await s.posted("draftEdit")).at(-1), { type: "draftEdit", messageId: M(2), original: email, text: edited });
    assert.equal(await mail.getByRole("button", { name: "Saving…" }).isDisabled(), true);
    await s.send({ type: "error", message: "Let the reply finish first." });
    await s.frame();
    assert.equal(await mail.getByRole("button", { name: "Save" }).isDisabled(), false, "refused: still yours to save");
    assert.equal(await mail.locator(".cd-draft-text").inputValue(), "Dear Mr Rao,\n\nI'm leaving on 1 December.");
    await mail.getByRole("button", { name: "Save" }).click();
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: text.replace(email, edited), finish: "stop" } });
    await s.frame();
    assert.equal(await s.page.locator(".cd-draft-text").count(), 0, "saved: it reads again");
    assert.equal(await s.page.locator(".cd-draft-body").first().textContent(), "Dear Mr Rao,\n\nI'm leaving on 1 December.");
    assert.equal(await s.page.locator("#cd-announce").textContent(), "Draft saved.");
    // The reply's Copy: clean text where there's no rich clipboard; formatted and clean where there is.
    const replyCopy = s.page.locator(`.cd-assistant[data-id="${M(2)}"] .cd-actions button[aria-label="Copy"]`);
    await replyCopy.click();
    assert.equal((await s.posted("copy")).at(-1).text, "Here it is, see the notice rules.\n\nTo: rao@example.com\n\nMoving out of 4B\n\n"
      + "Dear Mr Rao,\n\nI'm leaving on 1 December.\n\nFor WhatsApp:\n\nHey all, party at 7!\n\nAnd code:\n\nprint(1)", "no ** or #, no buttons");
    await s.page.evaluate(() => {
      window.ClipboardItem = class { constructor(parts) { this.parts = parts; } async getType(t) { return this.parts[t]; } };
      Object.defineProperty(navigator, "clipboard", { configurable: true, value: { write: async ([item]) => {
        window.__clip = { plain: await (await item.getType("text/plain")).text(), html: await (await item.getType("text/html")).text() }; } } });
    });
    const before = (await s.posted("copy")).length;
    await replyCopy.click();
    await s.page.waitForFunction(() => !!window.__clip);
    const clip = await s.page.evaluate(() => window.__clip);
    assert.equal((await s.posted("copy")).length, before, "the rich clipboard took it");
    assert.match(clip.html, /<a href="https:\/\/example\.gov\/notice">the notice rules<\/a>/, "links stay links in a mail app");
    assert.doesNotMatch(clip.html, /<button|cd-draft-tool|code-language/, "none of the screen's own controls");
    assert.match(clip.plain, /^Here it is, see the notice rules\./);
    // While a reply is still being written, its draft has no Edit yet.
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await s.send({ type: "delta", messageId: M(4), text: `${fence}email\nSubject: Again\n\nHello` });
    await s.frame();
    assert.deepEqual(await s.page.locator(`.cd-assistant[data-id="${M(4)}"] .cd-draft-tool`).allInnerTexts(), ["Copy", "Open in mail app"]);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("canvas: a card where the reply made or changed one (Open), a message from the editor, and what part it was about", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const CV = `cv_${"1".repeat(16)}`;
    await s.send({ type: "opened", conversation: conversation({ title: "Trip" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Plan my trip in a canvas" },
      { id: M(2), role: "assistant", text: "A two-day plan is open beside the chat.", finish: "stop",
        canvases: [{ id: CV, title: "Goa <b>trip</b>", kind: "document", language: "markdown", version: 1, op: "created", at: 0 }] },
      { id: M(3), role: "user", text: "Make this livelier", canvas: { id: CV, title: "Goa trip", start_line: 5, end_line: 7, text: "Beach" } },
      { id: M(4), role: "assistant", text: "Done.", finish: "stop" }] });
    await s.frame();
    const card = s.page.locator(".cd-canvas");
    assert.equal(await card.locator(".cd-file-name").textContent(), "Goa <b>trip</b>", "a title is text");
    assert.equal(await card.locator(".cd-file-meta").textContent(), "Canvas · Document · made, version 1");
    await card.getByRole("button", { name: "Open" }).click();
    assert.deepEqual((await s.posted("canvasOpen")).at(-1), { type: "canvasOpen", canvasId: CV });
    assert.equal(await s.page.locator(".cd-user-canvas").textContent(), "About lines 5–7 of Goa trip");
    // Live: "Writing in the canvas…", then the card; an edit of the same canvas updates its card.
    await s.send({ type: "turn", state: "started", replyId: M(6) });
    await s.send({ type: "activity", messageId: M(6), kind: "canvas", text: "Goa trip" });
    await s.frame();
    assert.equal(await s.page.locator(".cd-activity").last().textContent(), "Writing in the canvas Goa trip…");
    await s.send({ type: "canvas", messageId: M(6), canvas: { id: CV, title: "Goa trip", kind: "document", version: 2, op: "edited" } });
    await s.send({ type: "canvas", messageId: M(6), canvas: { id: CV, title: "Goa trip", kind: "document", version: 3, op: "edited" } });
    await s.frame();
    assert.equal(await s.page.locator(`.cd-assistant[data-id="${M(6)}"] .cd-canvas`).count(), 1, "one card per canvas");
    assert.equal(await s.page.locator(`.cd-assistant[data-id="${M(6)}"] .cd-canvas .cd-file-meta`).textContent(), "Canvas · Document · changed, version 3");
    await s.send({ type: "message", message: { id: M(6), role: "assistant", text: "Livelier now.", finish: "stop",
                                               canvases: [{ id: CV, title: "Goa trip", kind: "document", version: 3, op: "edited", at: 0 }] } });
    await s.send({ type: "turn", state: "ended", replyId: M(6) });
    await s.frame();
    // From the editor (Ask ChatDGC, a shortcut): sent as if typed here, with this tab's model and thinking.
    const selection = { canvas_id: CV, start_line: 2, end_line: 2, text: "Day 1" };
    await s.send({ type: "sendFromEditor", text: "Make day 1 calmer", canvasSelection: selection });
    const sent = (await s.posted("send")).at(-1);
    assert.deepEqual([sent.text, sent.canvas_selection], ["Make day 1 calmer", selection]);
    await s.send({ type: "sendFromEditor", text: "Again" });
    await s.frame();
    assert.equal((await s.posted("send")).length, 1, "not while a reply is being written");
    assert.match(await s.page.locator("#cd-notice").textContent(), /Let the reply finish first/);
    // Ask in chat, from a design's canvas: its reference is added to what is in the box, unsent.
    const ref = "[Artboard “Phone” of the design “Coffee landing” (ar_0123456789abcdef, b2)] ";
    await s.page.locator("#cd-input").fill("Before");
    await s.send({ type: "composeRef", text: ref });
    await s.frame();
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), `Before ${ref}`);
    assert.equal((await s.posted("send")).length, 1, "and nothing more was sent");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("charts: a ```chart block drawn as bar, line, pie or scatter; hover values, legend, Data, Copy data, Save image", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900, height: 1400 });
  try {
    const fence = "```";
    const bar = { type: "bar", title: "Spend by month <b>2026</b>", x: ["Jan", "Feb", "Mar"], unit: "₹",
                  series: [{ name: "Food", values: [1200, 950, 1100] }, { name: "Travel", values: [400, "3,400", null] }] };
    const line = { type: "line", title: "Weight", x: ["W1", "W2", "W3", "W4"], series: [{ name: "kg", values: [82, 81.4, 80.9, 80.2] }] };
    const pie = { type: "pie", title: "Where it goes", x: ["Rent", "Food", "Other"], series: [{ name: "Share", values: [60, 25, 15] }], unit: "%" };
    const scatter = { type: "scatter", title: "Price vs size", series: [{ name: "Flats", points: [[50, 40], [80, 65], [120, 90]] }] };
    const text = [bar, line, pie, scatter].map((c) => `${fence}chart\n${JSON.stringify(c)}\n${fence}`).join("\n\n")
      + `\n\nBroken:\n\n${fence}chart\n{"type": "bar", "x": [\n${fence}`;
    await s.send({ type: "opened", conversation: conversation({ title: "Spend" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Chart my spend" }, { id: M(2), role: "assistant", text, finish: "stop" }] });
    await s.frame();
    const charts = s.page.locator(".cd-chart");
    assert.deepEqual(await charts.evaluateAll((n) => n.map((x) => x.dataset.type)), ["bar", "line", "pie", "scatter"]);
    assert.equal(await s.page.locator('pre.code[data-language="chart"]').count(), 1, "JSON that won't read stays as it was written");
    const first = charts.first();
    assert.equal(await first.locator(".cd-chart-title").textContent(), "Spend by month <b>2026</b>", "a title is text");
    assert.equal(await first.locator("rect.cd-chart-mark").count(), 5, "3 + 2 bars: a gap where there's no number");
    assert.deepEqual(await first.locator(".cd-chart-key").allInnerTexts(), ["Food", "Travel"]);
    assert.equal(await charts.nth(2).locator("path.cd-chart-mark").count(), 3, "a slice each");
    assert.equal(await charts.nth(3).locator("circle.cd-chart-mark").count(), 3);
    if (process.env.DGC_SHOTS) {
      for (let i = 0; i < 4; i++) await charts.nth(i).screenshot({ path: join(process.env.DGC_SHOTS, `chatdgc-chart-${i + 1}.png`) });
    }
    // Hover: the value, with its unit.
    await first.locator("rect.cd-chart-mark").nth(3).hover();
    assert.equal(await first.locator(".cd-chart-tip").textContent(), "Jan · Travel: ₹400");
    // The legend hides a series (never the last one shown).
    await first.locator(".cd-chart-key", { hasText: "Travel" }).click();
    assert.equal(await first.locator("rect.cd-chart-mark").count(), 3);
    await first.locator(".cd-chart-key", { hasText: "Food" }).click();
    assert.equal(await first.locator("rect.cd-chart-mark").count(), 3, "one series always stays");
    await first.locator(".cd-chart-key", { hasText: "Travel" }).click();
    // Data, Copy data, Save image.
    await first.getByRole("button", { name: "Data", exact: true }).click();
    assert.deepEqual(await first.locator(".cd-chart-table tr").allInnerTexts(), ["\tFood\tTravel", "Jan\t₹1,200\t₹400",
                                                                                "Feb\t₹950\t₹3,400", "Mar\t₹1,100\t"]);
    await first.getByRole("button", { name: "Copy data" }).click();
    assert.equal((await s.posted("copy")).at(-1).text, ",Food,Travel\nJan,1200,400\nFeb,950,3400\nMar,1100,");
    // Save image: the page saves the chart's PNG itself, on this computer (media/shared/download.js, 18 Nov), never
    // through the host's save dialog.
    await s.page.evaluate(() => { window.__saved = []; HTMLAnchorElement.prototype.click = function () { if (this.hasAttribute("data-dgc-download")) window.__saved.push({ name: this.download, href: this.href }); }; });
    await first.getByRole("button", { name: "Save image" }).click();
    await s.page.waitForFunction(() => window.__saved.length > 0, null, { timeout: 5000 });
    const saved = await s.page.evaluate(() => window.__saved.at(-1));
    assert.match(saved.name, /^Spend by month .*2026.*\.png$/);
    assert.match(saved.href, /^blob:/);
    assert.equal((await s.posted("saveImage")).length, 0, "nothing asked of the host");
    // What the reply ran on the spreadsheets: shut, then each SQL and its rows.
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text, finish: "stop", queries: [
      { sql: "SELECT category, SUM(amount) FROM expenses GROUP BY category", columns: ["category", "SUM(amount)"],
        rows: [["Rent", 25000], ["<b>Food</b>", 2050.5]], count: 2, more: false },
      { sql: "DROP TABLE expenses", error: "Only one SELECT query at a time." }] } });
    await s.frame();
    const analysis = s.page.locator(".cd-analysis");
    assert.equal(await analysis.locator(".cd-analysis-summary").textContent(), "Analyzed the data · 2 queries");
    assert.equal(await analysis.evaluate((d) => d.open), false, "shut until asked");
    await analysis.locator(".cd-analysis-summary").click();
    assert.deepEqual(await analysis.locator(".cd-analysis-sql").allTextContents(),
                     ["SELECT category, SUM(amount) FROM expenses GROUP BY category", "DROP TABLE expenses"]);
    assert.deepEqual(await analysis.locator(".cd-analysis-table tr").allInnerTexts(), ["category\tSUM(amount)", "Rent\t25000", "<b>Food</b>\t2050.5"]);
    assert.equal(await analysis.locator(".cd-analysis-error").textContent(), "Only one SELECT query at a time.");
    // While the reply is written, a chart whose JSON is still coming says so instead of showing half of it.
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await s.send({ type: "delta", messageId: M(4), text: `${fence}chart\n{"type": "line", "x": ["a",` });
    await s.frame();
    assert.equal(await s.page.locator(`.cd-assistant[data-id="${M(4)}"] .cd-chart-pending`).textContent(), "Drawing a chart…");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("interactive answers: a ```widget is a card, never a frame in the chat; Open sends its page, Show code shows it", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const fence = "```";
    const html = "<title>EMI calculator</title><label>Loan <input id=loan></label><script>/* … */</script>";
    await s.send({ type: "opened", conversation: conversation({ title: "EMI" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "EMI calculator please" },
      { id: M(2), role: "assistant", text: `Here's a calculator.\n\n${fence}widget\n${html}\n${fence}`, finish: "stop" }] });
    await s.frame();
    const card = s.page.locator(".cd-widget");
    assert.equal(await card.locator(".cd-widget-title").textContent(), "EMI calculator");
    assert.match(await card.locator(".cd-widget-note").textContent(), /opens in a tab beside the chat/);
    assert.equal(await s.page.locator("iframe").count(), 0, "nothing of the widget's runs in the chat");
    assert.equal(s.page.frames().length, 1);
    await card.getByRole("button", { name: "Open" }).click();
    assert.deepEqual((await s.posted("widgetOpen")).at(-1), { type: "widgetOpen", html, title: "EMI calculator" });
    await card.getByRole("button", { name: "Show code" }).click();
    await s.frame();
    assert.equal(await s.page.locator(".cd-widget pre.code").count(), 1);
    assert.equal(await card.getByRole("button", { name: "Hide code" }).count(), 1);
    // While the reply is written: a placeholder, never half a page.
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await s.send({ type: "delta", messageId: M(4), text: `${fence}widget\n<div>half` });
    await s.frame();
    assert.equal(await s.page.locator(`.cd-assistant[data-id="${M(4)}"] .cd-chart-pending`).textContent(), "Building an interactive answer…");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("interactive answers from show_widget: the card as the reply shows it, then kept on the reply; Open names it; Show code is its page", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const widget = { id: `wg_${"a".repeat(16)}`, title: "Stopwatch <b>!</b>", html: "<button id=go>Start</button><script>/* … */</script>", at: 0 };
    await s.send({ type: "opened", conversation: conversation({ title: "Timer" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "A stopwatch please" }] });
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "widgetShown", messageId: M(2), widget });
    await s.send({ type: "widgetShown", messageId: M(2), widget: { ...widget, id: "wg_nope" } });
    await s.frame();
    assert.equal(await s.page.locator(".cd-widget").count(), 1, "only a widget DGC named");
    assert.equal(await s.page.locator(".cd-widget-title").textContent(), "Stopwatch <b>!</b>", "a title is text");
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Here's a stopwatch.", finish: "stop", widgets: [widget] } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    await s.frame();
    assert.equal(await s.page.locator(".cd-widget").count(), 1, "kept on the reply, once");
    assert.equal(await s.page.locator("iframe").count(), 0);
    await s.page.locator(".cd-widget").getByRole("button", { name: "Open" }).click();
    assert.deepEqual((await s.posted("widgetOpen")).at(-1), { type: "widgetOpen", id: widget.id, html: widget.html, title: widget.title });
    await s.page.locator(".cd-widget").getByRole("button", { name: "Show code" }).click();
    await s.frame();
    assert.equal(await s.page.locator(".cd-widget pre.code").textContent(), widget.html);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// The widget's own page, as the extension builds it (VS Code itself isn't needed to build it).
let widgetDocument;
function widgetPage() {
  if (widgetDocument) return widgetDocument;
  const dir = mkdtempSync(join(tmpdir(), "dgc-widget-page-"));
  writeFileSync(join(dir, "vscode.cjs"), "module.exports = {};");
  buildSync({ entryPoints: [join(root, "src/chatdgc.ts")], bundle: true, format: "cjs", platform: "node", target: "node18",
    outfile: join(dir, "chatdgc.cjs"), alias: { vscode: join(dir, "vscode.cjs") }, logLevel: "silent" });
  ({ widgetDocument } = createRequire(import.meta.url)(join(dir, "chatdgc.cjs")));
  return widgetDocument;
}

test("a widget's page in a browser: the editor's colours win over its own, an error shows in it, no network", async (t) => {
  if (skipOrFail(t)) return;
  const page = await browser.newPage({ viewport: { width: 500, height: 400 } });
  try {
    const own = `<style>:root{--bg:#ffffff;--text:#111111}@media (prefers-color-scheme: light){:root{--bg:#fefefe}}
      body{background:var(--bg);color:var(--text)}</style><h1>EMI</h1><input id=a value=1><output id=o></output>
      <script>var el={a:document.getElementById("a")};el.a.addEventListener("input",function(){el.out.textContent="x"});
      document.getElementById("o").textContent=[typeof fetch,typeof XMLHttpRequest,typeof WebSocket,typeof RTCPeerConnection].join();</script>`;
    await page.emulateMedia({ colorScheme: "light" });      // the system's, as a webview has it, while VS Code's theme is dark
    await page.setContent(widgetPage()(own), { waitUntil: "load" });
    await page.evaluate(() => {        // what VS Code puts on a webview's page
      document.documentElement.style.setProperty("--vscode-editor-background", "rgb(31, 31, 31)");
      document.documentElement.style.setProperty("--vscode-editor-foreground", "rgb(204, 204, 204)");
      document.body.dataset.vscodeThemeKind = "vscode-dark";
    });
    const look = () => page.evaluate(() => [getComputedStyle(document.body).backgroundColor, getComputedStyle(document.body).color,
                                             getComputedStyle(document.documentElement).colorScheme]);
    assert.deepEqual(await look(), ["rgb(31, 31, 31)", "rgb(204, 204, 204)", "dark"], "the editor's, not the page's own light ones");
    assert.equal(await page.locator("#o").textContent(), "undefined,undefined,undefined,undefined");
    assert.equal(await page.locator("#dgc-widget-error").count(), 0, "nothing failed yet");
    await page.locator("#a").fill("2");
    assert.match(await page.locator("#dgc-widget-error").textContent(),
                 /^This widget hit an error, so it may not work: Uncaught TypeError: .*'textContent'\)\. Ask ChatDGC to fix it\.$/);
    assert.equal(await page.locator("#dgc-widget-error").getAttribute("role"), "alert");
    await page.evaluate(() => { document.body.dataset.vscodeThemeKind = "vscode-light"; });
    assert.equal((await look())[2], "light", "its controls follow a light theme");
  } finally { await page.close(); }
});

test("a widget's page in a browser: put back as you left it (its code reruns), said as you type, and told once open", async (t) => {
  if (skipOrFail(t)) return;
  const page = await browser.newPage({ viewport: { width: 500, height: 400 } });
  try {
    // As VS Code gives a webview its handle (a script it puts first in the page's head): once.
    const handle = `<script>window.__posted=[];var taken=false;window.acquireVsCodeApi=function(){if(taken)throw new Error(
      "An instance of the VS Code API has already been acquired");taken=true;return{postMessage:function(m){window.__posted.push(JSON.parse(JSON.stringify(m)))}}}</script>`;
    const own = `<label>Bill <input id=bill type=number value=100></label><label>Tip <input type=range min=0 max=30 value=10></label>
      <label><input type=checkbox id=round> Round</label><p>Tip: <span id=out></span></p>
      <script>function calc(){var t=bill.value*document.querySelector("[type=range]").value/100;out.textContent=round.checked?Math.round(t):t.toFixed(2)}
      document.addEventListener("input",calc);calc();try{acquireVsCodeApi()}catch(e){document.body.dataset.api=e.message}</script>`;
    const saved = [{ i: 0, id: "bill", v: "1251" }, { i: 1, id: "", v: "20" }, { i: 2, id: "round", c: true }];
    await page.setContent(widgetPage()(own, saved).replace("<head>", `<head>${handle}`), { waitUntil: "load" });
    await page.waitForFunction(() => window.__posted.some((m) => m.type === "report"), null, { timeout: 5000 });
    assert.equal(await page.locator("#out").textContent(), "250", "1251 at 20%, rounded: as left, and worked out again");
    const report = await page.evaluate(() => window.__posted.filter((m) => m.type === "report"));
    assert.equal(report.length, 1);
    assert.match(report[0].text, /Tip: 250/);
    assert.deepEqual(report[0].errors, []);
    assert.equal(await page.evaluate(() => document.body.dataset.api), "An instance of the VS Code API has already been acquired",
                 "the widget's own code can't take the handle");
    await page.locator("#bill").fill("1000");
    await page.waitForFunction(() => window.__posted.some((m) => m.type === "state" && m.fields[0].v === "1000"), null, { timeout: 5000 });
    const state = await page.evaluate(() => window.__posted.filter((m) => m.type === "state").at(-1));
    assert.deepEqual(state.fields, [{ i: 0, id: "bill", v: "1000" }, { i: 1, id: "", v: "20" }, { i: 2, id: "round", c: true }]);
  } finally { await page.close(); }
});

test("maths in a reply, drawn by KaTeX: in a line and on its own; money stays money; Copy keeps the TeX", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    // KaTeX, as the page loads it the first time a formula shows (its file is the extension's own).
    await s.page.evaluate((code) => { eval(code); }, readFileSync(join(root, "node_modules/katex/dist/katex.min.js"), "utf8"));
    await s.page.addStyleTag({ content: readFileSync(join(root, "node_modules/katex/dist/katex.min.css"), "utf8").replace(/url\([^)]*\)/g, "local(x)") });
    const text = "The area is $\\pi r^2$, which costs $5 or $10 to paint.\n\n$$\nA = P\\left(1 + \\frac{r}{n}\\right)^{nt}\n$$";
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Area of a circle?" }, { id: M(2), role: "assistant", text, finish: "stop" }] });
    await s.frame(); await s.frame();
    const reply = s.page.locator(`.cd-assistant[data-id="${M(2)}"]`);
    assert.equal(await reply.locator(".md-math").count(), 2);
    assert.equal(await reply.locator("span.md-math .katex").count(), 1, "in a line");
    assert.equal(await reply.locator("div.md-math-display .katex-display").count(), 1, "on its own line");
    assert.equal(await reply.locator(".katex-mathml annotation").first().textContent(), "\\pi r^2", "and readable by a screen reader");
    assert.match(await reply.locator("p").first().innerText(), /costs \$5 or \$10 to paint/);
    // While it's written: drawn as it comes.
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await s.send({ type: "delta", messageId: M(4), text: "So $x^2 + y^2 = z^2$ holds" });
    await s.frame(); await s.frame();
    assert.equal(await s.page.locator(`.cd-assistant[data-id="${M(4)}"] .md-math .katex`).count(), 1);
    await reply.getByRole("button", { name: "Copy" }).click();
    const copied = (await s.posted("copy")).at(-1)?.text ?? await s.page.evaluate(() => navigator.clipboard.readText()).catch(() => "");
    assert.match(copied, /The area is \$\\pi r\^2\$/, "the TeX, as written");
    if (process.env.DGC_SHOTS) await reply.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-maths.png") });
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a widget deleted from the Library: its card keeps its name and says so, with nothing to open or show", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    await s.send({ type: "opened", conversation: conversation({ title: "Timer" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "A stopwatch please" },
      { id: M(2), role: "assistant", text: "Here's a stopwatch.", finish: "stop", widgets: [{ id: `wg_${"a".repeat(16)}`, title: "Stopwatch", removed: true, at: 0 }] }] });
    await s.frame();
    const card = s.page.locator(".cd-widget");
    assert.equal(await card.locator(".cd-widget-title").textContent(), "Stopwatch");
    assert.equal(await card.locator(".cd-widget-note").textContent(), "Deleted from your Library");
    assert.equal(await card.locator("button").count(), 0);
    assert.equal(await card.locator(".cd-file[data-removed]").count(), 1);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("files a reply made: a card with what each is, Open and Save a copy…, live as it's made", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const F = (c) => "att_" + c.repeat(32);
    const files = [
      { id: F("1"), name: "LRS <b>brief</b>.docx", kind: "document", format: "docx", size: 4754, made: true, at: 0 },
      { id: F("2"), name: "Brief.pdf", kind: "document", format: "pdf", size: 90473, pages: 3, made: true, at: 0,
        note: "This PDF is plain text in Helvetica: no Chrome or Edge was found to print it." },
      { id: F("3"), name: "Old.xlsx", kind: "document", format: "xlsx", size: 3980, made: true, at: 0, removed: true }];
    await s.send({ type: "opened", conversation: conversation({ title: "Brief" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "A brief, please" }, { id: M(2), role: "assistant", text: "Here it is.", finish: "stop", files }] });
    await s.frame();
    const card = (c) => s.page.locator(`.cd-file:has(.cd-file-name) >> nth=${c}`);
    assert.deepEqual(await s.page.locator(".cd-file-badge").allTextContents(), ["DOCX", "PDF", "XLSX"]);
    assert.equal(await card(0).locator(".cd-file-name").textContent(), "LRS <b>brief</b>.docx", "a name is text");
    assert.equal(await card(0).locator("b").count(), 0);
    assert.equal(await card(0).locator(".cd-file-meta").textContent(), "Word document · 5 KB");
    assert.equal(await card(1).locator(".cd-file-meta").textContent(), "PDF · 88 KB · 3 pages");
    assert.match(await card(1).locator(".cd-file-note").textContent(), /no Chrome or Edge was found/);
    assert.equal(await card(2).locator(".cd-file-meta").textContent(), "Deleted from your Library");
    assert.equal(await card(2).locator("button").count(), 0, "nothing to open");
    assert.deepEqual(await card(0).locator("button:not(.dgc-file-more)").allTextContents(), ["Open", "Save a copy…"]);
    assert.match(await card(0).locator("button.dgc-file-more").getAttribute("aria-label"), /^More for /, "and the file's menu, on its ⋯ (16 Nov)");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-made-files.png") });
    await card(0).locator("button", { hasText: "Open" }).click();
    await card(1).locator("button", { hasText: "Save a copy…" }).click();
    assert.deepEqual(await s.posted("fileOpen"), [{ type: "fileOpen", messageId: M(2), fileId: F("1"), name: "LRS <b>brief</b>.docx" }]);
    assert.deepEqual(await s.posted("fileSave"), [{ type: "fileSave", messageId: M(2), fileId: F("2"), name: "Brief.pdf" }]);
    // As a reply makes one: "Making …" while it's laid out, then its card, with the reply still going.
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await s.send({ type: "activity", messageId: M(4), kind: "making", text: "Budget" });
    await s.frame();
    assert.equal(await s.page.locator(".cd-activity").last().textContent(), "Making Budget…");
    await s.send({ type: "made", messageId: M(4), file: { id: F("4"), name: "Budget.xlsx", format: "xlsx", size: 3000, made: true, at: 0 } });
    await s.send({ type: "made", messageId: M(4), file: { id: "not-an-id", name: "x.docx", format: "docx" } });
    await s.frame();
    assert.equal(await s.page.locator(`.cd-file[aria-label="Budget.xlsx, Excel workbook"]`).count(), 1);
    assert.equal(await s.page.locator(`.cd-file[aria-label^="x.docx"]`).count(), 0, "only a file DGC named");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// Widgets in a chat, option C1 (reported 2026-10-18): "Widgets N" in the header while the chat has any, a list of them
// with when each was made and the prompt that asked, Open, Show it in the chat, Delete asked in the row, and the
// Library a click away. A long chat opens on its latest pages: the rest come from its outline, and Show it in the chat
// loads the pages before what's shown until the widget's card is there.
test("widgets in a chat: Widgets N in the header, each with its prompt, Open, shown in the chat (earlier pages loaded first), deleted after asking, the Library a click away", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900, height: 700 });
  try {
    const P = (n) => `msg_${String(n).padStart(32, "0")}`, WG = (n) => `wg_${String(n).padStart(16, "0")}`;
    const at = (n) => new Date(Date.UTC(2026, 9, 10, 9, n)).toISOString();
    const say = ["Make me an EMI calculator", "Something else", "Make a tool to compare loans", "Build a focus timer", "Thanks"];
    const msgs = [];
    say.forEach((text, i) => {
      msgs.push({ id: P(2 * i), role: "user", text, created_at: at(4 * i) });
      const made = { 0: [{ id: WG(1), title: "EMI calculator", html: "<title>EMI calculator</title><p>emi</p>", created_at: at(4 * i + 1) }],
                     1: [{ id: WG(3), title: "Old one", removed: true, created_at: at(4 * i + 1) }],
                     2: [{ id: WG(5), title: "Loan comparison", html: "<p>loans</p>", created_at: at(4 * i + 1) }],
                     3: [{ id: WG(7), title: "Focus timer", html: "<p>timer</p>", created_at: at(4 * i + 1) }] }[i] || [];
      msgs.push({ id: P(2 * i + 1), role: "assistant", text: `Reply ${i}.\n\n${"Words. ".repeat(120)}`, widgets: made, finish: "stop", created_at: at(4 * i + 1) });
    });
    // A chat with none: no button.
    await s.send({ type: "opened", conversation: conversation(), messages: msgs.slice(2, 4).map((m) => ({ ...m, widgets: [] })), earlier: 0, busy: false });
    assert.equal(await shown(s.page, "#cd-widgets"), false, "no widgets, no button");
    assert.equal((await s.posted("outline")).length, 0, "the whole chat on screen: no outline asked");
    // A long chat opened on its latest pages (prompts 3 and 4): the rest of its widgets come from its outline.
    await s.send({ type: "opened", conversation: conversation({ id: `chat_${"b".repeat(32)}`, title: "Flat" }), messages: msgs.slice(6), earlier: 6, busy: false });
    assert.equal((await s.posted("outline")).length, 1, "asked for, once");
    const outline = say.map((text, i) => ({ id: P(2 * i), text, created_at: at(4 * i),
      ...(msgs[2 * i + 1].widgets.length ? { widgets: msgs[2 * i + 1].widgets.map(({ html, ...w }) => ({ ...w, message_id: P(2 * i + 1) })) } : {}) }));
    await s.send({ type: "outline", conversation: `chat_${"b".repeat(32)}`, prompts: outline });
    await s.frame();
    const button = s.page.locator("#cd-widgets");
    assert.equal(await shown(s.page, "#cd-widgets"), true);
    assert.equal((await button.innerText()).replace(/\s+/g, " "), "Widgets 3", "the three not deleted, though one's reply is on screen");
    assert.equal(await button.getAttribute("aria-label"), "Widgets in this chat: 3");
    const head = await s.page.evaluate(() => [...document.querySelector(".cd-head").children].filter((n) => n.checkVisibility()).map((n) => n.id || n.className));
    assert.ok(head.indexOf("cd-widgets") < head.indexOf("cd-keys-open"), `among the header's buttons, first (${head})`);
    await button.click();
    const panel = s.page.locator("#cd-widgets-panel");
    assert.equal(await panel.getAttribute("role"), "dialog");
    assert.equal(await button.getAttribute("aria-expanded"), "true");
    assert.equal(await panel.locator(".cd-wtitle").textContent(), "Widgets in this chat");
    assert.equal(await panel.locator(".cd-wcount").textContent(), "3, in the order they were made");
    assert.deepEqual(await panel.locator(".cd-wname").allTextContents(), ["EMI calculator", "Old one", "Loan comparison", "Focus timer"]);
    const metas = await panel.locator(".cd-wmeta").allTextContents();
    assert.match(metas[0], /· from “Make me an EMI calculator”$/);
    assert.equal(metas[1], "Deleted");
    assert.match(metas[3], /from “Build a focus timer”$/);
    assert.equal(await panel.locator('.cd-wrow[data-removed] button').count(), 0, "nothing to do with a deleted one");
    assert.equal(await s.page.evaluate(() => document.activeElement?.getAttribute("aria-label")), "Open EMI calculator beside the chat", "the keys start on the first Open");
    // The keys: Esc closes it and gives the button back its focus; Enter opens it again.
    await s.page.keyboard.press("Escape");
    assert.equal(await panel.count(), 0);
    assert.equal(await s.page.evaluate(() => document.activeElement?.id), "cd-widgets");
    await s.page.keyboard.press("Enter");
    assert.equal(await panel.count(), 1);
    // Open: from its card's page when its reply is on screen; by id, for the host to fetch, when it isn't.
    await panel.locator('.cd-wrow[data-widget="' + WG(7) + '"] .cd-wopen').click();
    await panel.locator('.cd-wrow[data-widget="' + WG(1) + '"] .cd-wopen').click();
    assert.deepEqual((await s.posted("widgetOpen")).map((m) => [m.id, m.title, m.html || ""]),
                     [[WG(7), "Focus timer", "<p>timer</p>"], [WG(1), "EMI calculator", ""]]);
    // Delete, asked in the row; Esc says no. Its reply isn't on screen: the reply sent again stays off the bottom.
    const row5 = panel.locator('.cd-wrow[data-widget="' + WG(5) + '"]');
    await row5.locator(".cd-wdel").click();
    assert.equal(await row5.locator(".cd-wconfirm").textContent(), "Delete it?");
    assert.equal(await s.page.evaluate(() => document.activeElement?.textContent), "Delete", "the row's Delete has the keys");
    await s.page.keyboard.press("Escape");
    assert.equal(await row5.locator(".cd-wconfirm").count(), 0, "Esc: kept");
    assert.equal(await panel.count(), 1, "and the list stays open");
    await row5.locator(".cd-wdel").click();
    await row5.locator(".cd-wdanger").click();
    assert.deepEqual(await s.posted("widgetRemove"), [{ type: "widgetRemove", id: WG(5) }]);
    assert.equal(await row5.locator(".cd-wconfirm").textContent(), "Deleting…");
    await s.send({ type: "message", message: { ...msgs[5], widgets: [{ id: WG(5), title: "Loan comparison", removed: true, created_at: at(9) }] } });
    await s.send({ type: "widgetRemoved", id: WG(5) });
    await s.frame();
    assert.equal(await row5.locator(".cd-wmeta").textContent(), "Deleted");
    assert.equal((await button.innerText()).replace(/\s+/g, " "), "Widgets 2");
    assert.equal(await s.page.evaluate(() => [...document.querySelectorAll("#cd-log .cd-msg")].at(-1).dataset.id), P(9), "an earlier reply, not a new one at the end");
    // Show it in the chat: the pages before what's shown, asked for one after another, until its card is there.
    await panel.locator('.cd-wrow[data-widget="' + WG(1) + '"] .cd-wgo').click();
    assert.equal(await panel.count(), 0, "the list closes");
    let asked = await s.posted("earlier");
    assert.deepEqual(asked.map((m) => m.before), [P(6)]);
    await s.send({ type: "earlier", messages: msgs.slice(2, 6).map((m) => (m.id === P(5) ? { ...m, widgets: [{ id: WG(5), title: "Loan comparison", removed: true }] } : m)), earlier: 2 });
    asked = await s.posted("earlier");
    assert.deepEqual(asked.map((m) => m.before), [P(6), P(2)], "not there yet: the page before");
    await s.send({ type: "earlier", messages: msgs.slice(0, 2), earlier: 0 });
    await s.page.waitForTimeout(450);
    const card = s.page.locator(`.cd-widget[data-ref="${P(1)}:${WG(1)}"]`);
    const [c, view] = [await card.boundingBox(), await s.page.locator("#cd-scroll").boundingBox()];
    assert.ok(c.y >= view.y && c.y + c.height <= view.y + view.height, `its card in view (${c.y} in ${view.y}-${view.y + view.height})`);
    assert.equal(await card.locator(".cd-widget-card").evaluate((n) => n.classList.contains("cd-flash")), true, "and outlined for a moment");
    assert.equal(await s.page.locator(`.cd-widget[data-ref="${P(5)}:${WG(5)}"] .cd-widget-note`).textContent(), "Deleted from your Library");
    // The Library, on its Widgets tab.
    await button.click();
    await s.page.locator(".cd-wlink").click();
    assert.deepEqual(await s.posted("openLibrary"), [{ type: "openLibrary", view: "widgets" }]);
    assert.equal(await panel.count(), 0);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("widgets in a chat at side-bar width: the mark and the count, a list that fits, and a widget made while it is open", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 460, height: 700 });
  try {
    const W1 = { id: `wg_${"1".repeat(16)}`, title: "A calculator with a rather long name that has to give way", html: "<p>x</p>", created_at: "2026-10-10T09:00:00Z" };
    await s.send({ type: "opened", conversation: conversation(), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Make me a calculator for something with a long description that runs on", created_at: "2026-10-10T08:59:00Z" },
      { id: M(2), role: "assistant", text: "Here.", widgets: [W1], finish: "stop", created_at: "2026-10-10T09:00:00Z" }] });
    const button = s.page.locator("#cd-widgets");
    assert.equal((await button.innerText()).replace(/\s+/g, " "), "1", "narrow: the mark and the count");
    assert.equal(await button.getAttribute("aria-label"), "Widgets in this chat: 1", "its name says it all the same");
    await button.click();
    const box = await s.page.locator("#cd-widgets-panel").boundingBox();
    assert.ok(box.x >= 11 && box.x + box.width <= 460 - 11, `inside the editor (${box.x}, ${box.width})`);
    const row = await s.page.evaluate(() => { const r = document.querySelector(".cd-wrow"); return { over: r.scrollWidth - r.clientWidth, acts: r.querySelector(".cd-wacts").getBoundingClientRect().right, right: r.getBoundingClientRect().right }; });
    assert.ok(row.over <= 0 && row.acts <= row.right + 1, "the name gives way; Open, Show and Delete stay in reach");
    assert.equal(await s.page.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth), 0);
    // A new widget while the list is open: there at once.
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await s.send({ type: "message", message: { id: M(3), role: "user", text: "And a timer", created_at: "2026-10-10T09:05:00Z" } });
    await s.send({ type: "widgetShown", messageId: M(4), widget: { id: `wg_${"2".repeat(16)}`, title: "Timer", html: "<p>t</p>", created_at: "2026-10-10T09:06:00Z" } });
    await s.frame();
    assert.deepEqual(await s.page.locator("#cd-widgets-panel .cd-wname").allTextContents(), [W1.title, "Timer"]);
    assert.equal((await button.innerText()).replace(/\s+/g, " "), "2");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// The prompt rail (reported 2026-10-18: "The rail looks good"), a table of contents for the chat: a tick
// per prompt from five prompts, the one being read bright; a card on hover with every prompt, its time under day
// headings and the widget its reply made; a click or Alt+Up/Down goes there. A rail can break when a chat loads in
// pieces; this one lists every prompt from the chat's outline and loads what a jump needs first.
const railChat = (count, { widgetsAt = [0, 7] } = {}) => {
  const P = (n) => `msg_${String(n).padStart(32, "0")}`;
  const messages = [];
  const start = Date.now() - count * 3 * 3600e3;
  for (let i = 0; i < count; i++) {
    const at = start + i * 3 * 3600e3;
    messages.push({ id: P(2 * i), role: "user", text: `Prompt ${i}: ${"about the flat ".repeat(1 + (i % 3))}`.trim(), created_at: new Date(at).toISOString() });
    messages.push({ id: P(2 * i + 1), role: "assistant", text: `Answer ${i}.\n\n${"A fixed rate stays the same for a set period. ".repeat(10)}`, finish: "stop",
                    created_at: new Date(at + 60e3).toISOString(),
                    widgets: widgetsAt.includes(i) ? [{ id: `wg_${String(i).padStart(16, "0")}`, title: i === 0 ? "EMI calculator" : `Widget ${i}`, html: "<p>w</p>" }] : [] });
  }
  return { P, messages };
};
const railState = (page) => page.evaluate(() => {
  const ticks = [...document.querySelectorAll("#cd-rail .prompt-tick")];
  return { shown: !document.getElementById("cd-rail").hidden, ticks: ticks.length, now: ticks.findIndex((t) => t.classList.contains("now")) };
});
// The card opens over the rail: the pointer goes there (a locator's hover waits for the rail to be on
// top, and the card it opened never lets it).
const hoverRail = async (page) => { const b = await page.locator("#cd-rail").boundingBox(); await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2); };
const promptTop = (page, id) => page.evaluate((x) => {
  const sc = document.getElementById("cd-scroll").getBoundingClientRect(), n = document.querySelector(`.cd-msg[data-id="${x}"]`);
  return n ? (n.getBoundingClientRect().top - sc.top) / sc.height : null;
}, id);

test("the prompt rail: from five prompts, a tick each and the one being read bright; hover lists them with times, days and widgets; a click, Alt+Up/Down and the keys go there", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900, height: 700 });
  try {
    const { P, messages } = railChat(23);
    await s.send({ type: "opened", conversation: conversation(), messages: messages.slice(0, 8), earlier: 0, busy: false });
    assert.equal((await railState(s.page)).shown, false, "four prompts: no rail");
    await s.send({ type: "message", message: messages[8] });
    await s.frame();
    assert.deepEqual(await railState(s.page).then((r) => [r.shown, r.ticks]), [true, 5], "the fifth prompt brings it");
    await s.send({ type: "opened", conversation: conversation({ id: `chat_${"c".repeat(32)}` }), messages, earlier: 0, busy: false });
    await s.frame();
    const rail = s.page.locator("#cd-rail");
    assert.equal((await railState(s.page)).ticks, 23);
    // Where it sits: centred on the transcript, in its right margin, clear of the words.
    const [r, scroll, bubble] = [await rail.boundingBox(), await s.page.locator("#cd-scroll").boundingBox(), await s.page.locator(".cd-bubble").first().boundingBox()];
    assert.ok(Math.abs(r.y + r.height / 2 - (scroll.y + scroll.height / 2)) <= 2, "centred");
    assert.ok(r.x > bubble.x + bubble.width && r.x + r.width <= scroll.x + scroll.width, "in the margin, right of the bubbles");
    const tick = await s.page.locator(".prompt-tick").first().boundingBox();
    assert.deepEqual([tick.width, tick.height], [16, 2]);
    // The one being read is bright.
    await s.page.evaluate((id) => { const sc = document.getElementById("cd-scroll"), n = document.querySelector(`.cd-msg[data-id="${id}"]`);
      sc.scrollTop += n.getBoundingClientRect().top - sc.getBoundingClientRect().top - 20; }, P(18));
    await s.page.waitForTimeout(300);
    assert.equal((await railState(s.page)).now, 9);
    const colours = await s.page.evaluate(() => [...document.querySelectorAll(".prompt-tick")].slice(8, 10).map((t) => getComputedStyle(t).opacity));
    assert.deepEqual(colours, ["0.55", "1"]);
    // Hover: every prompt, with its time, under day headings; the widget a reply made; the one being read marked.
    await hoverRail(s.page);
    const card = s.page.locator("#cd-rail-card");
    await card.waitFor({ state: "visible" });
    assert.equal(await rail.getAttribute("aria-expanded"), "true");
    assert.match(await card.locator(".prompt-rail-head").innerText(), /^23 prompts/);
    assert.equal(await card.locator(".prompt-rail-row").count(), 23);
    assert.ok((await card.locator(".prompt-rail-day").count()) >= 2, "day headings");
    assert.deepEqual(await card.locator(".prompt-rail-widget").allInnerTexts(), ["EMI calculator", "Widget 7"]);
    const now = card.locator(".prompt-rail-row.now");
    assert.equal(await now.getAttribute("data-i"), "9");
    assert.equal(await now.getAttribute("aria-current"), "true");
    assert.match(await card.locator(".prompt-rail-row").nth(9).locator(".prompt-rail-time").innerText(), /^\d{1,2}:\d{2}/);
    const c = await card.boundingBox();
    assert.ok(c.x + c.width <= 900 && c.y >= scroll.y && c.y + c.height <= scroll.y + scroll.height, "inside the transcript");
    // A click: the card closes, the view eases to that prompt, near the top, outlined for a moment.
    await card.locator(".prompt-rail-row").nth(2).click();
    assert.equal(await card.isHidden(), true);
    await s.page.waitForTimeout(450);
    const top = await promptTop(s.page, P(4));
    assert.ok(top >= 0 && top < 0.12, `prompt 2 near the top (${top})`);
    assert.equal(await s.page.locator(`.cd-msg[data-id="${P(4)}"] .cd-bubble`).evaluate((n) => n.classList.contains("cd-flash")), true);
    assert.equal((await railState(s.page)).now, 2, "and its tick is the bright one");
    // Alt+Down and Alt+Up, from the message box.
    await s.page.locator("#cd-input").focus();
    await s.page.keyboard.press("Alt+ArrowDown");
    await s.page.waitForTimeout(450);
    assert.equal((await railState(s.page)).now, 3);
    assert.ok((await promptTop(s.page, P(6))) < 0.12);
    await s.page.keyboard.press("Alt+ArrowUp");
    await s.page.waitForTimeout(450);
    assert.equal((await railState(s.page)).now, 2);
    assert.equal(await s.page.evaluate(() => document.getElementById("cd-input").value), "", "nothing typed into the box");
    // The keys: Tab reaches it, Down goes into the list, Enter goes there, Esc closes it.
    await rail.focus();
    await s.page.keyboard.press("ArrowDown");
    assert.equal(await s.page.evaluate(() => document.activeElement?.dataset.i), "2", "into the list, at the one being read");
    await s.page.keyboard.press("ArrowDown");
    await s.page.keyboard.press("ArrowDown");
    await s.page.keyboard.press("Enter");
    await s.page.waitForTimeout(450);
    assert.equal((await railState(s.page)).now, 4);
    await rail.focus();
    await s.page.keyboard.press("ArrowDown");
    await s.page.keyboard.press("Escape");
    assert.equal(await card.isHidden(), true);
    assert.equal(await s.page.evaluate(() => document.activeElement?.id), "cd-rail");
    assert.match(await rail.getAttribute("aria-label"), /^Prompts in this chat: 23\./);
    assert.match(await s.page.locator("#cd-keys-list").textContent(), /Alt ↑The prompt beforeAlt ↓The next prompt/, "in the shortcuts list");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the prompt rail on a long chat opened on its latest pages: every prompt listed from its outline, and a jump to an early one loads the pages before it first", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 900, height: 700 });
  try {
    const { P, messages } = railChat(25);
    await s.send({ type: "opened", conversation: conversation(), messages: messages.slice(40), earlier: 40, busy: false });
    await s.frame();
    assert.deepEqual(await railState(s.page).then((r) => [r.shown, r.ticks]), [true, 5], "what's on screen, until the outline comes");
    await hoverRail(s.page);
    assert.match(await s.page.locator("#cd-rail-card .prompt-rail-more").innerText(), /Earlier messages aren't listed yet/);
    await s.page.mouse.move(100, 100);
    await s.page.waitForTimeout(250);
    const outline = [];
    for (let i = 0; i < 25; i++) {
      const w = messages[2 * i + 1].widgets;
      outline.push({ id: P(2 * i), text: messages[2 * i].text, created_at: messages[2 * i].created_at,
                     ...(w.length ? { widgets: w.map(({ html, ...x }) => ({ ...x, message_id: P(2 * i + 1) })) } : {}) });
    }
    await s.send({ type: "outline", conversation: ID, prompts: outline });
    await s.frame();
    assert.equal((await railState(s.page)).ticks, 25, "every prompt");
    assert.equal((await railState(s.page)).now, 24);
    await hoverRail(s.page);
    const card = s.page.locator("#cd-rail-card");
    assert.equal(await card.locator(".prompt-rail-row").count(), 25);
    assert.equal(await card.locator(".prompt-rail-more").count(), 0);
    assert.deepEqual(await card.locator(".prompt-rail-widget").allInnerTexts(), ["EMI calculator", "Widget 7"], "the widgets of replies not on screen too");
    await card.locator(".prompt-rail-row").nth(3).click();
    assert.deepEqual((await s.posted("earlier")).map((m) => m.before), [P(40)], "the page before what's shown");
    await s.send({ type: "earlier", messages: messages.slice(20, 40), earlier: 20 });
    assert.deepEqual((await s.posted("earlier")).map((m) => m.before), [P(40), P(20)], "not there yet: the next");
    await s.send({ type: "earlier", messages: messages.slice(0, 20), earlier: 0 });
    await s.page.waitForTimeout(450);
    const top = await promptTop(s.page, P(6));
    assert.ok(top !== null && top >= 0 && top < 0.12, `there, near the top (${top})`);
    assert.equal(await s.page.locator(`.cd-msg[data-id="${P(6)}"] .cd-bubble`).evaluate((n) => n.classList.contains("cd-flash")), true);
    assert.equal((await railState(s.page)).now, 3);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the prompt rail for a very long chat closes its ticks up and shows a window around where you are; shorter ticks at side-bar width; still for less motion", async (t) => {
  if (skipOrFail(t)) return;
  for (const [width, motion] of [[900, false], [460, true]]) {
    const s = await openScreen({ width, height: 700, reducedMotion: motion });
    try {
      const { P, messages } = railChat(80);
      await s.send({ type: "opened", conversation: conversation(), messages, earlier: 0, busy: false });
      await s.frame();
      const look = await s.page.evaluate(() => {
        const ticks = document.querySelector(".prompt-rail-ticks"), all = [...ticks.children], sc = document.getElementById("cd-scroll");
        return { windowed: ticks.classList.contains("windowed"), height: ticks.getBoundingClientRect().height, half: sc.clientHeight / 2,
                 pitch: all[1].getBoundingClientRect().top - all[0].getBoundingClientRect().top, width: all[0].getBoundingClientRect().width,
                 nowShown: (() => { const n = ticks.querySelector(".now").getBoundingClientRect(), b = ticks.getBoundingClientRect(); return n.top >= b.top && n.bottom <= b.bottom; })() };
      });
      assert.equal(look.windowed, true, `${width}px: a window, faded at both ends`);
      assert.ok(look.height <= look.half + 1, "no taller than half the transcript");
      assert.equal(look.pitch, 4, "4px apart at the closest");
      assert.equal(look.width, width === 900 ? 16 : 10, "shorter at side-bar width");
      assert.equal(look.nowShown, true, "the bright one in the window");
      if (motion) {
        // Less motion: a jump is instant.
        await s.page.locator("#cd-input").focus();
        for (let i = 0; i < 5; i++) await s.page.keyboard.press("Alt+ArrowUp");
        const top = await promptTop(s.page, P(148));
        assert.ok(top >= 0 && top < 0.12, `five prompts up, there at once, without easing (${top})`);
        await s.frame();
        assert.equal((await railState(s.page)).now, 74);
      }
      assert.equal(await s.page.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth), 0);
      assert.deepEqual(s.errors, []);
    } finally { await s.page.close(); }
  }
});

test("Open here for a chat: read-only while another window writes to it, in Work's words; Open here once; taken mid-reply, what was queued comes back", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const box = s.page.locator("#cd-input"), bar = s.page.locator("#cd-elsewhere");
    await s.send({ type: "opened", conversation: conversation({ title: "Count" }),
                   messages: [{ id: M(1), role: "user", text: "Count to 400" }, { id: M(2), role: "assistant", text: "1\n2\n3" }], earlier: 0, busy: false });
    assert.equal(await bar.isHidden(), true, "a chat nobody else has open: as today");
    await s.send({ type: "elsewhere", state: "elsewhere", conversation: ID });
    assert.equal(await bar.isVisible(), true);
    assert.equal((await s.page.locator("#cd-elsewhere-text").textContent()).trim(), "This chat is open in another window.");
    assert.equal(await s.page.locator("#cd-elsewhere .codicon-multiple-windows").count(), 1, "Work's bar and look");
    assert.equal(await box.isDisabled(), true, "the composer is off");
    assert.equal(await box.getAttribute("data-placeholder"), "Open here to carry on in this window");
    assert.equal(await s.page.locator("#cd-attach").isDisabled(), true);
    assert.equal(await s.page.locator("#cd-send").isDisabled(), true);
    await s.page.locator("#cd-elsewhere-open").click();
    assert.equal(await s.page.locator("#cd-elsewhere-open").isDisabled(), true, "one click");
    assert.deepEqual((await s.posted("openHere")).length, 1);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-elsewhere.png") });
    // This window has it now: the box is back.
    await s.send({ type: "elsewhere", state: "none", conversation: ID });
    assert.equal(await bar.isHidden(), true);
    assert.equal(await box.isDisabled(), false);
    await box.fill("Faster");
    assert.equal(await s.page.locator("#cd-send").isDisabled(), false);
    await box.fill("");
    // Mid-reply here, with a message queued: another window takes it. Not answering here any more, Stop goes, and
    // the queued message is back in the box (never sent from a read-only chat).
    await s.send({ type: "turn", state: "started", replyId: M(4) });
    await box.fill("And then?"); await box.press("Enter");
    assert.deepEqual(await s.page.locator("#cd-queue .cd-queue-text").allTextContents(), ["And then?"]);
    await s.send({ type: "elsewhere", state: "moved", conversation: ID });
    assert.equal((await s.page.locator("#cd-elsewhere-text").textContent()).trim(), "This chat is open in another window now.");
    assert.equal(await s.page.locator("#cd-stop").isHidden(), true);
    assert.equal(await s.page.locator("#cd-queue").isHidden(), true);
    assert.equal(await box.evaluate((n) => n.value), "And then?");
    await s.send({ type: "turn", state: "ended", replyId: M(4) });
    assert.deepEqual(await s.posted("send"), [], "nothing goes from a chat another window writes to");
    // Another chat in this tab: the bar is that chat's alone.
    await s.send({ type: "opened", conversation: conversation({ id: `chat_${"b".repeat(32)}`, title: "Other" }), messages: [], earlier: 0, busy: false });
    assert.equal(await bar.isHidden(), true);
    assert.equal(await box.isDisabled(), false);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("Open here for a chat: the bar says where it is open and whether it writes there, its head in bold, as text; today's sentence without it", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const text = s.page.locator("#cd-elsewhere-text"), box = s.page.locator("#cd-input");
    await s.send({ type: "opened", conversation: conversation({ title: "Count" }),
                   messages: [{ id: M(1), role: "user", text: "Count to 400" }, { id: M(2), role: "assistant", text: "1\n2\n3" }], earlier: 0, busy: false });
    await s.send({ type: "elsewhere", state: "elsewhere", conversation: ID });
    assert.equal((await text.textContent()).trim(), "This chat is open in another window.");
    await s.send({ type: "elsewhere", state: "elsewhere", conversation: ID,
                   note: { head: "Open in Cursor · ~/shop-api · writing a reply now.", detail: "Open here moves it to this window." } });
    assert.equal(await s.page.locator("#cd-elsewhere-text strong.elsewhere-where").textContent(), "Open in Cursor · ~/shop-api · writing a reply now.");
    assert.equal((await text.textContent()).trim(), "Open in Cursor · ~/shop-api · writing a reply now. Open here moves it to this window.");
    assert.equal(await s.page.locator("#cd-elsewhere-text strong").evaluate((n) => Number(getComputedStyle(n).fontWeight) >= 600), true);
    assert.equal(await box.isDisabled(), true, "still read-only");
    const bar = await s.page.locator("#cd-elsewhere").boundingBox(), open = await s.page.locator("#cd-elsewhere-open").boundingBox();
    assert.ok(open.x + open.width <= bar.x + bar.width + 1, "Open here stays inside the bar");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-elsewhere-note.png") });
    await s.send({ type: "elsewhere", state: "moved", conversation: ID, note: { head: "<img src=x onerror=alert(1)>", detail: "" } });
    assert.equal(await s.page.locator("#cd-elsewhere-text img").count(), 0, "text only");
    await s.send({ type: "elsewhere", state: "moved", conversation: ID });
    assert.equal((await text.textContent()).trim(), "This chat is open in another window now.");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("Open here for a chat: while it's read-only nothing that would change it looks usable, in the chat or the box; copy and files stay; all of it comes back", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const card = { id: "act_" + "1".repeat(32), plugin: "gcal", plugin_name: "Google Calendar", money: false, server: "gcal",
                   tool: "create_event", arguments: { title: "Lunch" }, recurring: false, status: "waiting", at: 0 };
    const file = { id: "att_" + "f".repeat(32), name: "plan.docx", kind: "document", mime: "application/msword", size: 2048, format: "docx", made: true };
    await s.send({ type: "models", ids: ["fixture"], current: "fixture" });
    await s.send({ type: "opened", conversation: conversation({ title: "Trip" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Plan a trip", versions: { parent: "root", index: 0, count: 2 } },
      { id: M(2), role: "assistant", finish: "stop", actions: [card], files: [file],
        text: "Here is the note.\n\n```email\nTo: anya@example.com\nSubject: Trip\n\nShall we go on Friday?\n```" },
      { id: M(3), role: "user", text: "And then?" },
      { id: M(4), role: "assistant", text: "Which way? 1 - Goa", finish: "length", followups: ["Tell me more"],
        questions: [{ at: 10, question: "Which way?", options: ["By train", "By air"], prompt: "{answer}" }] }] });
    await s.frame();
    // What would change the chat, and what wouldn't, by what it does.
    const changing = {
      "your message's Edit": `.cd-msg[data-id="${M(1)}"] .cd-action[aria-label="Edit"]`,
      "Next version": `.cd-msg[data-id="${M(1)}"] .cd-action[aria-label="Next version"]`,
      "Try again": `.cd-msg[data-id="${M(2)}"] .cd-action[aria-label="Try again"]`,
      "Branch in new chat": `.cd-msg[data-id="${M(2)}"] .cd-action[aria-label="Branch in new chat"]`,
      "a draft's Edit": ".cd-draft-tool:has-text('Edit')",
      "a card's Send it now": ".cd-card-actions button:has-text('Send it now')",
      "a card's Hand it to a Pip": ".cd-card-actions button:has-text('Hand it to a Pip')",
      "a card's Edit": ".cd-card-actions button:has-text('Edit')",
      "a card's Don't": ".cd-card-actions button:has-text(\"Don't\")",
      "a question's choice": ".cd-question input[type=radio] >> nth=0",
      "a question's Continue": ".cd-question-go",
      "Continue": ".cd-end .cd-continue",
      "a follow-up": ".cd-followup",
      "attach": "#cd-attach", "Deep research": "#cd-research", "Study": "#cd-study", "the model": "#cd-model-pill",
      "the mic": "#cd-mic", "Send": "#cd-send",
    };
    const staying = {
      "Copy": `.cd-msg[data-id="${M(2)}"] .cd-action[aria-label="Copy"]`,
      "a draft's Copy": ".cd-draft-tool:has-text('Copy')",
      "Open in mail app": ".cd-draft-tool:has-text('Open in mail app')",
      "a file's Open": ".cd-file-open",
      "a file's Save a copy": ".cd-file-save",
    };
    const looks = (selector) => s.page.locator(selector).first().evaluate((n) => ({
      disabled: n.disabled === true, aria: n.getAttribute("aria-disabled"), opacity: Number(getComputedStyle(n).opacity),
      focusable: n.tabIndex >= 0 && !n.disabled }));
    await s.send({ type: "elsewhere", state: "elsewhere", conversation: ID });
    await s.frame();
    for (const [name, selector] of Object.entries(changing)) {
      assert.equal(await s.page.locator(selector).count() > 0, true, `${name} is on screen`);
      const l = await looks(selector);
      assert.deepEqual([l.disabled, l.aria, l.focusable], [true, "true", false], `${name}: off, said to be off, out of the tab order`);
      assert.ok(l.opacity < 0.75, `${name}: the muted look (opacity ${l.opacity})`);
    }
    for (const [name, selector] of Object.entries(staying)) {
      const l = await looks(selector);
      assert.deepEqual([l.disabled, l.aria], [false, null], `${name} stays usable`);
    }
    assert.equal(await s.page.locator(".cd-option").first().evaluate((n) => getComputedStyle(n).cursor), "default");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-read-only-controls.png") });
    // Nothing goes, whatever is clicked; a file still opens.
    for (const selector of [".cd-followup", ".cd-question-go", ".cd-card-actions button:has-text('Send it now')"]) {
      await s.page.locator(selector).first().click({ force: true });
    }
    const posted = (await s.posted()).map((m) => m.type);
    for (const type of ["send", "answer", "actionRun", "continue"]) assert.equal(posted.includes(type), false, `${type} never goes`);
    await s.page.locator(".cd-file-open").click();
    assert.equal((await s.posted("fileOpen")).length, 1);
    // This window's again: each one back as it was.
    await s.send({ type: "elsewhere", state: "none", conversation: ID });
    await s.frame();
    for (const [name, selector] of Object.entries(changing)) {
      if (name === "a question's Continue" || name === "Send") continue;      // they wait for a choice, and for words
      const l = await looks(selector);
      assert.deepEqual([l.disabled, l.aria], [false, null], `${name} is back`);
      assert.equal(l.opacity, 1, `${name}: its own look again`);
    }
    await s.page.locator("#cd-input").fill("Faster");
    assert.equal(await s.page.locator("#cd-send").isDisabled(), false);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("an image a reply made shows as its picture, and a paid generator's card says its price and Make it", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const picture = `att_${"b".repeat(32)}`;
    const png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYGAAAAAEAAH2FzhVAAAAAElFTkSuQmCC";
    await s.send({ type: "opened", conversation: conversation({ title: "Foxes" }), busy: false, earlier: 0, messages: [
      { id: M(1), role: "user", text: "Draw a fox, then a logo" },
      { id: M(2), role: "assistant", text: "Here's your fox.",
        files: [{ id: picture, kind: "image", name: "a-red-fox.png", format: "png", mime: "image/png", size: 245081, made: true }],
        actions: [{ id: `act_${"c".repeat(32)}`, kind: "image", plugin: "images", plugin_name: "fal FLUX schnell", tool: "generate_image",
                    money: false, status: "waiting", price: "about $0.003", recurring: false,
                    arguments: { prompt: "a minimal fox logo", size: "1024x1024", count: 1, generator: "fal" } }] },
    ] });
    assert.deepEqual((await s.posted("image")).map((m) => m.id), [picture], "the picture is asked for, as an attached one is");
    await s.send({ type: "image", id: picture, data: png });
    await s.frame();
    assert.equal(await s.page.locator(`.cd-file-image img[data-att="${picture}"]`).getAttribute("src"), png);
    assert.equal(await s.page.locator(".cd-file-image .cd-file-badge").textContent(), "PNG");
    // It's in DGC's own folder: Save to project… puts a copy in the open project (assets/ unless you pick).
    assert.deepEqual(await s.page.locator(".cd-file-image .cd-file-actions button:not(.dgc-file-more)").allTextContents(), ["Open", "Save a copy…", "Save to project…"]);
    assert.equal(await s.page.locator(".cd-file-image .cd-file-actions button.dgc-file-more").count(), 1, "and the file's menu, on its ⋯ (16 Nov)");
    await s.page.locator(".cd-file-project").click();
    assert.deepEqual(await s.posted("fileSave"), [{ type: "fileSave", messageId: M(2), fileId: picture, name: "a-red-fox.png", project: true }]);
    // The picture's frame is the picture: the row-wide button around it draws nothing, so no grey band beside it.
    const frame = await s.page.locator(".cd-file-image > .cd-thumb").evaluate((b) => {
      const box = getComputedStyle(b), pic = getComputedStyle(b.querySelector("img"));
      return { ground: box.backgroundColor, edge: box.borderTopWidth, picEdge: pic.borderTopWidth };
    });
    assert.deepEqual(frame, { ground: "rgba(0, 0, 0, 0)", edge: "0px", picEdge: "1px" });
    assert.equal(await s.page.locator(".cd-card .cd-card-words strong").textContent(), "Make this image with fal FLUX schnell?");
    assert.match(await s.page.locator(".cd-card .cd-card-words small").textContent(), /1 × 1024x1024 · about \$0\.003 · nothing is made until you send it/);
    const buttons = await s.page.locator(".cd-card .cd-card-actions button").allTextContents();
    assert.deepEqual(buttons, ["Make it · about $0.003", "Edit", "Don't"], "an image isn't handed to a Pip");
    await s.page.locator(".cd-card .cd-card-actions button", { hasText: "Make it" }).click();
    assert.equal((await s.posted("actionRun")).length, 1);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a paid image card says what its money needs said: this month's limit passed (0.51)", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const note = "This would pass this month's limit for this generator, so DGC asks.";
    await s.send({ type: "opened", conversation: conversation({ title: "Logo" }), busy: false, earlier: 0, messages: [
      { id: M(1), role: "user", text: "A logo" },
      { id: M(2), role: "assistant", text: "Here's a card.",
        actions: [{ id: `act_${"e".repeat(32)}`, kind: "image", plugin: "images", plugin_name: "fal FLUX schnell", tool: "generate_image",
                    money: true, status: "waiting", price: "about $0.003", recurring: false, card: { over_limit: true, note },
                    arguments: { prompt: "a minimal fox logo", size: "1024x1024", count: 1, generator: "fal" } }] }] });
    await s.frame();
    assert.equal(await s.page.locator(".cd-card .cd-card-note").textContent(), note);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a paid image card says this month's spend, as Work's card does, once there is any (0.51)", async (t) => {
  // Release check, 2026-11-03: the editor's notes promise this month's spend on the picture card; ChatDGC never said it.
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const action = (id, card) => ({ id, kind: "image", plugin: "images", plugin_name: "fal.ai FLUX Schnell", tool: "generate_image",
      money: true, status: "waiting", price: "about $0.003", recurring: false, ...(card ? { card } : {}),
      arguments: { prompt: "a single bright yellow sunflower", size: "512x512", count: 1, generator: "fal" } });
    await s.send({ type: "opened", conversation: conversation({ title: "Sunflower" }), busy: false, earlier: 0, messages: [
      { id: M(1), role: "user", text: "A sunflower" },
      { id: M(2), role: "assistant", text: "Here's a card.", actions: [action(`act_${"f".repeat(32)}`, { this_month: "$0.006 so far" })] },
      { id: M(3), role: "user", text: "And one with a limit, and one before anything was spent" },
      { id: M(4), role: "assistant", text: "Two cards.", actions: [action(`act_${"g".repeat(32)}`, { this_month: "$0.006 of your $5.00 limit" }),
                                                                 action(`act_${"h".repeat(32)}`, {})] }] });
    await s.frame();
    assert.deepEqual(await s.page.locator(".cd-card .cd-card-words small").allTextContents(), [
      "1 × 512x512 · about $0.003 · this month $0.006 so far · nothing is made until you send it.",
      "1 × 512x512 · about $0.003 · this month $0.006 of your $5.00 limit · nothing is made until you send it.",
      "1 × 512x512 · about $0.003 · nothing is made until you send it."]);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a video card says its length and price first, then follows its job into the player (0.51)", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const card = { id: `act_${"d".repeat(32)}`, kind: "video", plugin: "videos", plugin_name: "fal Wan 2.2", tool: "generate_video",
      money: true, status: "waiting", price: "about $0.15", recurring: false,
      card: { label: "fal Wan 2.2 5B", facts: "5 s · 720p · about $0.15", minutes: "about 1–2 min", this_month: "$0.15 so far" },
      arguments: { prompt: "a felt ball rolls across a desk", generator: "fal-wan", duration_s: 5, resolution: "720p", aspect: "16:9" } };
    await s.send({ type: "opened", conversation: conversation({ title: "Felt" }), busy: false, earlier: 0, messages: [
      { id: M(1), role: "user", text: "Animate a felt ball" },
      { id: M(2), role: "assistant", text: "Here's a card.", actions: [card] }] });
    await s.frame();
    assert.equal(await s.page.locator(".cd-video-card .cd-card-words strong").textContent(), "Make this video with fal Wan 2.2 5B?");
    assert.equal(await s.page.locator(".cd-video-card .cd-card-words small").textContent(),
      "5 s · 720p · about $0.15 · this month $0.15 so far · about 1–2 min · nothing is made until you send it.");
    assert.deepEqual(await s.page.locator(".cd-video-card .cd-card-actions button").allTextContents(), ["Make it · about $0.15", "Edit", "Don't"]);
    await s.page.locator(".cd-video-card button", { hasText: "Edit" }).click();
    await s.page.locator(".cd-video-card textarea").fill("a blue felt ball rolls");
    await s.page.locator(".cd-video-card button", { hasText: "Make it" }).click();
    const [run] = await s.posted("actionRun");
    assert.equal(run.arguments.prompt, "a blue felt ball rolls", "Edit changes the prompt it's made with");
    const job = "vid_" + "0123456789ab";
    await s.send({ type: "action", messageId: M(2), action: { ...card, status: "running", job,
      job_view: { id: job, state: "queued", status: "in fal's queue", label: "fal Wan 2.2 5B", started: Date.now() / 1000, can_stop: true } } });
    await s.frame();
    assert.match(await s.page.locator(".cd-video-card .video-words").textContent(), /^fal Wan 2\.2 5B: in fal's queue · 0:0\d$/);
    await s.page.locator(".cd-video-card .video-stop").click();
    assert.equal((await s.posted("videoStop"))[0].job, job, "Stop goes to the host");
    await s.send({ type: "action", messageId: M(2), action: { ...card, status: "done", job,
      job_view: { id: job, state: "done", label: "fal Wan 2.2 5B", resolution: "720p", cost_usd: 0.15 },
      video: { path: "/home/me/.dgc/videos/chats/chat_a/a-felt-ball.mp4", file: "a-felt-ball.mp4", seconds: 5, width: 1280, height: 720, bytes: 2100000 } } });
    await s.frame();
    assert.equal(await s.page.locator(".cd-video-card video").count(), 1, "the card is its player now");
    assert.equal((await s.posted("videoData"))[0].path, "/home/me/.dgc/videos/chats/chat_a/a-felt-ball.mp4");
    assert.deepEqual(await s.page.locator(".cd-video-card .video-actions button").allTextContents(), ["Open", "Show in folder", "Save to project…"]);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("the Library's Videos (0.51): every video DGC made, by who made it, each to play here or open", async (t) => {
  if (skipOrFail(t)) return;
  const { page, errors, send, posted, tabs, pick, names, metas } = await openLibraryPage({ videos: true });
  try {
    await send({ type: "library", files: [], total: 0, next: null, counts: {} });
    assert.deepEqual(await tabs(), ["Videos", "Files"]);
    await page.click("#library-tab-videos");
    // Each request carries its own sequence number, so a late reply to an older search is ignored.
    const unseq = (m) => { assert.equal(typeof m.seq, "number", "a Library request carries its sequence"); const { seq, ...rest } = m; return rest; };
    assert.deepEqual((await posted("videoList")).map(unseq), [{ type: "videoList", query: "", offset: 0 }]);
    const today = new Date().toISOString();
    // The host echoes the request's sequence; a reply without it would be an answer to an older search.
    await send({ type: "videos", seq: (await posted("videoList")).at(-1).seq, offset: 0, total: 2, next: null, counts: { work: 1, chat: 1, pip: 0 }, videos: [
      { path: "/home/me/.dgc/videos/sessions/s1/a-felt-ball.mp4", prompt: "a felt ball rolls", seconds: 5, width: 1280, height: 720,
        bytes: 2100000, generator_name: "fal Wan 2.2 5B", surface: "work", made_by: { kind: "session", id: "20261106-101500-a1", name: "Felt toys" }, created_at: today, job: "vid_0123456789ab" },
      { path: "/home/me/.dgc/videos/chats/c/waves.mp4", prompt: "waves at dusk", seconds: 8, surface: "chat", created_at: today }] });
    assert.deepEqual(await names(), ["a felt ball rolls", "waves at dusk"]);
    assert.deepEqual(await metas(), ["made by Felt toys · now · 5 s · 1280×720 · 2.0 MB · fal Wan 2.2 5B", "made in Chat · now · 8 s"], "who made it; an older DGC says only where");
    await pick("maker", "Work");
    assert.deepEqual(unseq((await posted("videoList")).at(-1)), { type: "videoList", query: "", offset: 0, surface: "work" });
    await send({ type: "videos", seq: (await posted("videoList")).at(-1).seq, offset: 0, total: 1, next: null, videos: [{ path: "/home/me/.dgc/videos/sessions/s1/a-felt-ball.mp4",
      prompt: "a felt ball rolls", seconds: 5, surface: "work", created_at: today, job: "vid_0123456789ab" }] });
    await page.locator('#library-list .lib-act[title="Play it here"]').click();
    assert.equal(await page.locator("#library-list .lib-row figure.made-video video").count(), 1, "played here, with the shared player");
    assert.equal((await posted("videoData"))[0].path, "/home/me/.dgc/videos/sessions/s1/a-felt-ball.mp4");
    await page.locator('#library-list .lib-act[title="Open it in your player"]').click();
    assert.equal((await posted("videoOpen"))[0].path, "/home/me/.dgc/videos/sessions/s1/a-felt-ball.mp4");
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

// ---- plugin cards where they happened in the reply, folded once they're finished (0.51: "these Cards should act as
// tool calls, like accepting it, should collapse that card like tool calls"). The reply of the report: Gmail's fetch
// through Composio made at 44, the model's summary after it, a note saved at 1193, and a card that still waits.
const CARD = (c) => "act_" + c.repeat(32);
const APP = "app_" + "c".repeat(24);
function inboxReply() {
  const first = "I'll fetch your last five emails from Gmail.";
  const intro = "\n\nHere are your last five emails, newest first:\n\n";
  const items = ["**Ana Ruiz** · Lunch on Friday? She suggests the river café at 13:00 and asks whether Tom can join.",
    "**Bank of Goa** · Your statement for October is ready. Nothing is due; the balance is unchanged from September.",
    "**GitHub** · A pull request was merged into the garden repository: the watering schedule now skips rainy days.",
    "**Tom Lee** · The seed order shipped. Tracking says it arrives on Thursday; he left the receipt in the thread.",
    "**Calendar** · Reminder: the plot committee meets on Saturday at 10:00 in the community hall, bring the minutes."];
  const tail = "\n\nI'll save this summary to your notes so it's there later.";
  let list = items.map((item, i) => `${i + 1}. ${item}`).join("\n");
  const room = 1193 - first.length - intro.length - tail.length - list.length;
  assert.ok(room > 0, "room for the summary's words");
  list = list.replace("minutes.", "minutes." + " The agenda is the shared shed, the compost rota and the spring planting plan.".repeat(9).slice(0, room));
  const before = first + intro + list + tail;
  assert.equal(first.length, 44);
  assert.equal(before.length, 1193);
  const after = "\n\nSaved: your summary is in Notes as “Inbox, 4 November”. Tom's seed receipt is in his thread; shall I file it too?";
  const text = before + after;
  const composio = { plugin: "composio", plugin_name: "Composio", money: false, server: "composio", tool: "COMPOSIO_MULTI_EXECUTE_TOOL",
    arguments: { tools: [{ tool_slug: "GMAIL_FETCH_EMAILS", arguments: { max_results: 5, label_ids: ["INBOX"] } }], session_id: "sess_1" },
    recurring: false, status: "done", at: 44, answer: '{"data":{"messages":[{"subject":"Lunch on Friday?","from":"Ana Ruiz"}]}}',
    created_at: "2026-11-04T09:00:01.250Z", decided_at: "2026-11-04T09:00:09.900Z", id: CARD("1") };
  const note = { plugin: "notes", plugin_name: "Notes (test)", money: false, server: "notes", tool: "save_note",
    arguments: { title: "Inbox, 4 November", body: "Ana: lunch Friday 13:00. Seeds arrive Thursday.", tags: ["inbox"] },
    recurring: false, status: "done", at: 1193, answer: '{"saved":true,"id":"note_7"}',
    created_at: "2026-11-04T09:00:20.100Z", decided_at: "2026-11-04T09:00:31.400Z", id: CARD("2") };
  const waiting = { ...note, id: CARD("3"), status: "waiting", at: text.length, answer: undefined, decided_at: undefined,
    created_at: "2026-11-04T09:00:40.000Z", arguments: { title: "Seed receipt", body: "Tom's seed order receipt, from his thread.", tags: ["receipts"] } };
  const message = { id: M(2), role: "assistant", text, finish: "stop", model: "deepseek-v4.1-flash:cloud", actions: [composio, note, waiting],
    apps: [{ card_id: APP, server: "notes", plugin: "Notes (test)", tool: "save_note", call_id: null, created_at: "2026-11-04T09:00:30Z" }],
    plugins: [{ plugin: "composio", name: "Composio" }, { plugin: "notes", name: "Notes (test)" }] };
  return { message, first, before, after, text };
}
/** A reply's parts as drawn, in order: words (their first words), a folded row, a card, the Used line. */
const replyOrder = (page) => page.evaluate(() => [...document.querySelectorAll(".cd-assistant > *")].map((n) =>
  n.matches(".cd-body") ? `words: ${n.textContent.replace(/\s+/g, " ").trim().slice(0, 24).trim()}`
  : n.matches(".cd-cardrow") ? `row: ${n.querySelector(".cd-cardrow-toggle").getAttribute("aria-label")}`
  : n.matches(".cd-card") ? `card: ${n.dataset.action.slice(4, 5)} ${n.dataset.status}`
  : n.matches(".cd-plugins-used") ? `used: ${n.textContent.replace(/\s+/g, " ").trim()}` : null).filter(Boolean));
const INBOX_ORDER = [
  "words: I'll fetch your last fiv",
  "row: Gmail · Fetch emails · Done, show details",
  "words: Here are your last five",
  "row: Notes (test) · Save note · Done, show details",
  "words: Saved: your summary is i",
  "card: 1 waiting".replace("1", "3"),
  "used: Used Composio, Notes (test)"];

test("plugin cards sit where they happened in the reply, and a finished one folds to a row like Work's tool steps (0.51)", async (t) => {
  if (skipOrFail(t)) return;
  const { message, first } = inboxReply();
  const opened = { type: "opened", conversation: conversation({ title: "Summarise Last Five Gmail Emails" }), earlier: 0, busy: false,
                   messages: [{ id: M(1), role: "user", text: "Summarise my last five Gmail emails" }, message] };
  const s = await openScreen({ height: 1400 });
  try {
    await s.send(opened);
    await s.frame();
    assert.deepEqual(await replyOrder(s.page), INBOX_ORDER, "the words, the card made there, the words after it, and so on");
    assert.equal((await s.page.locator(".cd-assistant > .cd-body").first().textContent()).trim(), first, "the first words end where the card was made");
    // Folded: one row each, a button that says what it is and how it went; the card itself is under it, closed.
    const row = (c) => s.page.locator(`.cd-cardrow[data-card-row="${CARD(c)}"]`);
    const toggle = (c) => row(c).locator(".cd-cardrow-toggle");
    for (const c of ["1", "2"]) {
      assert.equal(await toggle(c).getAttribute("aria-expanded"), "false");
      assert.equal(await toggle(c).evaluate((b) => b.tagName), "BUTTON");
      assert.equal(await shown(s.page, `.cd-card[data-action="${CARD(c)}"]`), false, "its card is folded away");
      assert.equal(await toggle(c).getAttribute("aria-controls"), `cd-card-${CARD(c)}`);
    }
    assert.deepEqual(await toggle("1").locator(".cd-cardrow-what, .cd-cardrow-state").allTextContents(), ["Gmail · Fetch emails", "Done"]);
    assert.equal(await toggle("1").locator(".cd-card-mark").count(), 1, "its plugin's mark, as the card wears it");
    const height = (await row("1").boundingBox()).height;
    assert.ok(height < 40, `one short line (${height}px)`);
    // The card that waits stays open, with its buttons.
    const waiting = s.page.locator(`.cd-card[data-action="${CARD("3")}"]`);
    assert.equal(await waiting.isVisible(), true);
    assert.equal(await s.page.locator(`.cd-cardrow[data-card-row="${CARD("3")}"]`).count(), 0, "a card that waits is never a row");
    assert.deepEqual(await waiting.locator(".cd-card-actions button").allTextContents(), ["Send it now", "Hand it to a Pip", "Edit", "Don't"]);
    // The MCP App card the note's action showed is in that card, not above the reply.
    assert.equal(await s.page.locator(`.cd-card[data-action="${CARD("2")}"] .mcp-app-slot[data-card-id="${APP}"]`).count(), 1);
    assert.equal(await s.page.locator(".cd-assistant > .cd-apps").count(), 0);
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-cards-in-order-folded.png"), fullPage: true });
    // A click opens it: the inputs as sent, what came back (in sight), and the row says it can fold again.
    await toggle("1").click();
    assert.equal(await toggle("1").getAttribute("aria-expanded"), "true");
    assert.equal(await toggle("1").getAttribute("aria-label"), "Gmail · Fetch emails · Done, hide details");
    const card1 = s.page.locator(`.cd-card[data-action="${CARD("1")}"]`);
    assert.equal(await card1.isVisible(), true);
    assert.deepEqual(await card1.locator(".cd-card-calls .cd-call-line").allTextContents(), ["Gmail · Fetch emails · 5 from Inbox · through Composio"]);
    assert.equal(await card1.locator(".cd-card-sent > summary").textContent(), "Inputs as sent");
    assert.equal(await card1.locator(".cd-card-status").textContent(), "Done.");
    assert.equal(await card1.locator(".cd-card-answer > summary").textContent(), "What Composio answered");
    assert.equal(await card1.locator(".cd-card-answer pre").isVisible(), true, "what it answered, with no second click");
    assert.equal(await card1.locator(".cd-card-head").isVisible(), false, "the row is its head: not said twice");
    if (process.env.DGC_SHOTS) await s.page.screenshot({ path: join(process.env.DGC_SHOTS, "chatdgc-cards-row-open.png"), fullPage: true });
    // The keys: it is a button, so Enter and Space fold and open it, and the focus stays on it.
    await toggle("1").focus();
    await s.page.keyboard.press("Enter");
    assert.equal(await toggle("1").getAttribute("aria-expanded"), "false");
    assert.equal(await card1.isVisible(), false);
    await s.page.keyboard.press("Space");
    assert.equal(await toggle("1").getAttribute("aria-expanded"), "true");
    assert.equal(await s.page.evaluate(() => document.activeElement?.className), "cd-cardrow-toggle");
    await s.page.keyboard.press("Space");
    assert.equal(await card1.isVisible(), false);
    assert.deepEqual(await replyOrder(s.page), INBOX_ORDER, "opening and folding moves nothing");
    // The chat opened again draws it the same way.
    await s.send({ type: "opened", conversation: conversation({ id: `chat_${"b".repeat(32)}`, title: "Other" }), earlier: 0, busy: false, messages: [] });
    await s.send(opened);
    await s.frame();
    assert.deepEqual(await replyOrder(s.page), INBOX_ORDER, "opened again: the same order, folded");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
  // A window reload: a new page, the chat as saved.
  const again = await openScreen({ height: 1400 });
  try {
    await again.send(opened);
    await again.frame();
    assert.deepEqual(await replyOrder(again.page), INBOX_ORDER, "after a reload: the same order, folded");
    assert.equal(await again.page.locator(`.cd-cardrow[data-card-row="${CARD("1")}"] .cd-cardrow-toggle`).getAttribute("aria-expanded"), "false");
    assert.equal(await again.page.locator(`.cd-card[data-action="${CARD("3")}"]`).isVisible(), true, "the waiting card, open");
    assert.deepEqual(again.errors, []);
  } finally { await again.page.close(); }
});

test("Send it now: the card folds where it was made, and what the model goes on to write comes after it (0.51)", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ height: 1000 });
  try {
    const first = "I'll save that to your notes.";
    const card = { plugin: "notes", plugin_name: "Notes (test)", money: false, server: "notes", tool: "save_note",
      arguments: { title: "Hose", body: "Move the hose to bed 3 on Sunday." }, recurring: false, status: "waiting",
      at: first.length, created_at: "2026-11-04T09:10:00.000Z", id: CARD("4") };
    await s.send({ type: "opened", conversation: conversation({ title: "Notes" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Note: move the hose to bed 3 on Sunday" },
      { id: M(2), role: "assistant", text: first + "\n\n", finish: "stop", actions: [card], plugins: [{ plugin: "notes", name: "Notes (test)" }] }] });
    await s.frame();
    assert.deepEqual(await replyOrder(s.page), ["words: I'll save that to your n", "card: 4 waiting", "used: Used Notes (test)"]);
    await s.page.locator(`.cd-card[data-action="${CARD("4")}"] button`, { hasText: "Send it now" }).click();
    await s.frame();
    assert.deepEqual(await s.posted("actionRun"), [{ type: "actionRun", messageId: M(2), actionId: CARD("4") }]);
    assert.equal(await s.page.locator(`.cd-card[data-action="${CARD("4")}"] button`, { hasText: "Sending…" }).isDisabled(), true);
    // Done: it folds in place; then the reply goes on (0.51 "carry on after a card"), and its words come after the row.
    await s.send({ type: "action", messageId: M(2), action: { ...card, status: "done", answer: '{"saved":true}', decided_at: "2026-11-04T09:10:05.000Z" } });
    await s.frame();
    assert.deepEqual(await replyOrder(s.page), ["words: I'll save that to your n", "row: Notes (test) · Save note · Done, show details",
                                                "used: Used Notes (test)"]);
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    for (const part of ["Saved: ", "“Hose” is in your notes", " for Sunday."]) await s.send({ type: "delta", messageId: M(2), text: part });
    await s.frame();
    const rowNode = await s.page.locator(".cd-cardrow").elementHandle();
    await s.send({ type: "delta", messageId: M(2), text: " Anything else?" });
    await s.frame();
    assert.equal(await rowNode.evaluate((n) => n.isConnected), true, "the row is the same node while the words come");
    assert.deepEqual((await replyOrder(s.page)).slice(0, 3), ["words: I'll save that to your n", "row: Notes (test) · Save note · Done, show details",
                                                              "words: Saved: “Hose” is in your"]);
    await s.send({ type: "turn", state: "finished" });
    await s.frame();
    assert.deepEqual(await replyOrder(s.page), ["words: I'll save that to your n", "row: Notes (test) · Save note · Done, show details",
                                                "words: Saved: “Hose” is in your", "used: Used Notes (test)"]);
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a card's place never cuts the reply's Markdown: inside a code fence or a list it goes after that block (0.51)", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const card = (c, at, status = "done") => ({ plugin: "notes", plugin_name: "Notes (test)", money: false, server: "notes", tool: "save_note",
      arguments: { title: "t" }, recurring: false, status, at, answer: "ok", id: CARD(c) });
    const fence = "Here is the script:\n\n```python\nprint('one')\nprint('two')\n```\n\nThen the list:\n\n1. Water the beans\n2. Thin the carrots\n\n3. Weed bed 3\n\nAnd the end. 🌱 Done.";
    const inFence = fence.indexOf("print('two')"), inList = fence.indexOf("2. Thin"), emoji = [...fence].indexOf("D");
    await s.send({ type: "opened", conversation: conversation({ title: "Blocks" }), earlier: 0, busy: false, messages: [
      { id: M(1), role: "user", text: "Plan" },
      { id: M(2), role: "assistant", text: fence, finish: "stop",
        actions: [card("5", inFence), card("6", inList), card("7", emoji), card("8", fence.length + 40), card("9", undefined)] }] });
    await s.frame();
    const order = await s.page.evaluate(() => [...document.querySelectorAll(".cd-assistant > *")].map((n) =>
      n.matches(".cd-body") ? `words: ${n.textContent.replace(/\s+/g, " ").trim()}` : n.matches(".cd-cardrow") ? `row ${n.dataset.cardRow.slice(4, 5)}` : null).filter(Boolean));
    assert.deepEqual(order, [
      "words: Here is the script: pythonprint('one') print('two')",
      "row 5",
      "words: Then the list: Water the beans Thin the carrots Weed bed 3",
      "row 6",
      "words: And the end. 🌱",
      "row 7",
      "words: Done.",
      "row 8", "row 9"], "a fence and a list stay whole; an emoji counts as one character, as the backend counts it; no place or past the end: last");
    assert.equal(await s.page.locator(".cd-assistant pre code, .cd-assistant pre").first().evaluate((n) => n.textContent.includes("print('two')")), true,
                 "the code stays one block");
    assert.deepEqual((await s.page.locator(".cd-assistant ol li").allTextContents()).map((x) => x.trim()), ["Water the beans", "Thin the carrots", "Weed bed 3"], "one list, numbered 1 to 3");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("a chat's fallback (D14): the ⋯ beside a model, Main and Fallback lined up before the marks, the model button in red while it answers", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen({ width: 700 });
  const at = "2026-11-09T10:00:00.000Z";
  try {
    await s.send({ type: "fallbackOffered", on: true });
    await s.send({ type: "opened", conversation: conversation({ model: "deepseek-v4.1-flash:cloud" }), messages: [], earlier: 0, busy: false });
    await s.send({ type: "models", current: "deepseek-v4.1-flash:cloud", ids: ["deepseek-v4.1-flash:cloud", "glm-5.3:cloud"] });
    await s.page.locator("#cd-model-pill").click();
    const picker = s.page.locator(".dgc-mp");
    await picker.evaluate((n) => Promise.all(n.getAnimations().map((a) => a.finished)));
    assert.equal(await picker.locator(".dgc-menu-pill").count(), 0, "no fallback yet: no words");
    const glm = picker.locator(".dgc-mp-item", { hasText: "glm-5.3:cloud" });
    await glm.hover();
    await glm.locator(".dgc-mp-more").click();
    assert.deepEqual(await picker.locator(".dgc-mp-choices button").allInnerTexts(), ["Use as main", "Use as fallback"]);
    await picker.locator(".dgc-mp-choices button", { hasText: "Use as fallback" }).click();
    assert.deepEqual((await s.posted("fallback")).at(-1), { type: "fallback", value: "glm-5.3:cloud" });
    await s.page.mouse.move(1, 1);
    await s.page.keyboard.press("Tab");                 // (the focus off the row: its ⋯ and the room it takes are gone)
    const main = picker.locator(".dgc-mp-row", { hasText: "deepseek-v4.1-flash:cloud" }).locator(".dgc-menu-pill");
    const fallback = picker.locator(".dgc-mp-row", { hasText: "glm-5.3:cloud" }).locator(".dgc-menu-pill");
    assert.equal(await main.textContent(), "Main");
    assert.equal(await fallback.textContent(), "Fallback");
    const [a, b] = [await main.boundingBox(), await fallback.boundingBox()];
    assert.ok(Math.abs((a.x + a.width) - (b.x + b.width)) < 1.5, `Main and Fallback end on one line (${a.x + a.width} vs ${b.x + b.width})`);
    // (Main and Fallback come before a model's marks, so every row's marks stand in one column: decided 24 Nov.)
    const marks = async (name) => picker.locator(".dgc-mp-row", { hasText: name }).locator(".dgc-mp-caps").boundingBox();
    const [ma, mb] = [await marks("deepseek-v4.1-flash:cloud"), await marks("glm-5.3:cloud")];
    assert.ok(b.x + b.width <= mb.x + 0.5, `Fallback ends before its row's marks (${b.x + b.width} vs ${mb.x})`);
    assert.ok(Math.abs((ma.x + ma.width) - (mb.x + mb.width)) < 1.5, "the marks end on one line, row after row");
    const rowBox = await picker.locator(".dgc-mp-row", { hasText: "glm-5.3:cloud" }).boundingBox();
    assert.ok(rowBox.x + rowBox.width - (mb.x + mb.width) <= 34, "the marks at the row's right end, before the check's place");
    await s.page.keyboard.press("Escape");
    // Its model didn't answer: the waiting line names the fallback, and so does the pill, in red, with the word.
    await s.send({ type: "turn", state: "started", replyId: M(2) });
    await s.send({ type: "waiting", messageId: M(2), model: "glm-5.3:cloud", usual_s: 0 });
    const pill = s.page.locator("#cd-model-pill");
    assert.ok(await pill.evaluate((n) => n.classList.contains("on-fallback")));
    assert.equal(await s.page.locator("#cd-model-name").textContent(), "glm-5.3:cloud");
    assert.equal(await pill.locator(".cd-fallback-word").textContent(), "fallback");
    assert.match(await pill.getAttribute("title"), /deepseek-v4\.1-flash:cloud didn’t answer, so its fallback glm-5\.3:cloud is answering/);
    await s.send({ type: "message", message: { id: M(2), role: "assistant", text: "Paris.", created_at: at, finish: "stop", model: "glm-5.3:cloud",
      fallback: { for: "deepseek-v4.1-flash:cloud", line: "deepseek-v4.1-flash:cloud didn't answer; glm-5.3:cloud did" } } });
    await s.send({ type: "turn", state: "ended", replyId: M(2) });
    assert.equal(await s.page.locator(`.cd-assistant[data-id="${M(2)}"] .cd-fallback-line`).textContent(), "deepseek-v4.1-flash:cloud didn't answer; glm-5.3:cloud did");
    assert.ok(await pill.evaluate((n) => n.classList.contains("on-fallback")), "still out: still red");
    await s.send({ type: "message", message: { id: M(4), role: "assistant", text: "Rome.", created_at: at, finish: "stop", model: "deepseek-v4.1-flash:cloud" } });
    assert.ok(!(await pill.evaluate((n) => n.classList.contains("on-fallback"))), "its own model wrote again: back to normal");
    assert.equal(await s.page.locator("#cd-model-name").textContent(), "deepseek-v4.1-flash:cloud");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

// 24 Nov: what the provider says each model can do comes as its own message (modelCaps, "" the host DGC is on): the
// picker's rows take those marks over their names' guesses, and in a narrow tab they fold into one icon that says them.
test("modelCaps: a chat's picker shows what the provider says (images, No tools), folded into one icon when narrow", async (t) => {
  if (skipOrFail(t)) return;
  for (const width of [700, 300]) {
    const s = await openScreen({ width });
    try {
      await s.send({ type: "opened", conversation: conversation({ model: "deepseek-v4.1-flash:cloud" }), messages: [], earlier: 0, busy: false });
      await s.send({ type: "models", current: "deepseek-v4.1-flash:cloud", ids: ["deepseek-v4.1-flash:cloud", "glm-5.3:cloud", "codellama:13b"], host: { name: "Ollama", mark: "ollama", badge: "" } });
      await s.send({ type: "modelCaps", id: "", caps: { "deepseek-v4.1-flash:cloud": { thinks: true, images: true, tools: true }, "glm-5.3:cloud": { thinks: true, images: false, tools: true },
        "codellama:13b": { thinks: false, images: false, tools: false } } });
      await s.page.locator("#cd-model-pill").click();
      const picker = s.page.locator(".dgc-mp");
      await picker.evaluate((n) => Promise.all(n.getAnimations().map((a) => a.finished)));
      const rows = await picker.evaluate((p) => Object.fromEntries([...p.querySelectorAll(".dgc-mp-row")].map((r) => [r.querySelector(".dgc-mp-name").textContent,
        { marks: [...r.querySelectorAll(".dgc-mp-cap")].map((c) => c.dataset.cap), seen: [...r.querySelectorAll(".dgc-mp-cap")].filter((c) => c.checkVisibility()).map((c) => c.dataset.cap),
          fold: r.querySelector(".dgc-mp-fold")?.checkVisibility() ? r.querySelector(".dgc-mp-fold").getAttribute("aria-label") : "" }])));
      assert.deepEqual(rows["deepseek-v4.1-flash:cloud"].marks, ["cloud", "thinks", "images"], `${width}px: it sees images, as its provider says`);
      assert.deepEqual(rows["glm-5.3:cloud"].marks, ["cloud", "thinks"]);
      assert.deepEqual(rows["codellama:13b"].marks, ["notools"]);
      if (width === 700) assert.deepEqual([rows["deepseek-v4.1-flash:cloud"].seen, rows["deepseek-v4.1-flash:cloud"].fold], [["cloud", "thinks", "images"], ""], "wide: every mark in sight");
      else assert.deepEqual([rows["glm-5.3:cloud"].seen, rows["glm-5.3:cloud"].fold], [[], "Runs in Ollama’s cloud, Thinks"], "narrow: one icon that says them");
      assert.deepEqual(rows["codellama:13b"].seen, ["notools"], "one mark: itself, at every width");
      if (process.env.MODEL_CAPS_SHOTS) await s.page.screenshot({ path: `${process.env.MODEL_CAPS_SHOTS}/chatdgc-${width}-dark.png` });
      assert.deepEqual(s.errors, []);
    } finally { await s.page.close(); }
  }
});

test("a chat's fallback: Claude Code or Codex can be one too, and nothing is offered by an older process", async (t) => {
  if (skipOrFail(t)) return;
  const s = await openScreen();
  try {
    const nativeId = `provider_${"a".repeat(32)}`;
    const profiles = [{ id: "subscription_codex", name: "Codex", kind: "subscription", engine: "codex", model: "" },
                      { id: nativeId, name: "Ollama", kind: "native", model: "deepseek-v4.1-flash:cloud" }];
    await s.send({ type: "fallbackOffered", on: true });
    await s.send({ type: "opened", conversation: conversation(), messages: [], earlier: 0, busy: false });
    await s.send({ type: "models", profiles, defaultId: "subscription_codex", providerId: "subscription_codex", current: "subscription:codex", ids: ["", "gpt-5.6-sol"] });
    await s.page.locator("#cd-model-pill").click();
    const picker = s.page.locator(".dgc-mp");
    assert.equal(await picker.locator(".dgc-mp-more").count(), 2, "Codex's rows have a ⋯: a subscription can be the fallback (9 Nov)");
    assert.equal(await picker.locator(".dgc-menu-label", { hasText: "gpt-5.6-sol" }).getAttribute("title"), "gpt-5.6-sol",
                 "a long name's whole name is its tooltip (it slides while pointed at)");
    await picker.locator(".dgc-mp-item", { hasText: "gpt-5.6-sol" }).locator(".dgc-mp-more").click({ force: true });
    await picker.locator(".dgc-mp-choices button", { hasText: "Use as fallback" }).click();
    assert.deepEqual((await s.posted("fallback")).at(-1), { type: "fallback", value: "subscription:codex:gpt-5.6-sol" });
    await s.page.keyboard.press("Escape");
    await s.send({ type: "fallbackOffered", on: false });
    await s.send({ type: "models", profiles, defaultId: nativeId, providerId: nativeId, current: `provider:${nativeId}:deepseek-v4.1-flash:cloud`, ids: ["deepseek-v4.1-flash:cloud"] });
    await s.page.locator("#cd-model-pill").click();
    assert.ok(await picker.locator(".dgc-mp-row").count() > 0);
    assert.equal(await picker.locator(".dgc-mp-more").count(), 0, "an older process: no ⋯");
    assert.deepEqual(s.errors, []);
  } finally { await s.page.close(); }
});

test("ChatDGC: the fallback word in the model button has the same room on both sides (as in Work and a Pip)", async () => {
  const { readFileSync } = await import("node:fs");
  const css = readFileSync(new URL("../media/chatdgc.css", import.meta.url), "utf8");
  assert.match(css.match(/\.cd-fallback-word\s*\{([^}]*)\}/)[1], /margin:\s*0 2px;/);
  // Its dial and chevron take the red too, as the button does (Work's and a Pip's reasoning words do).
  assert.match(css, /\.cd-model-pill\.on-fallback \.cd-model-chevron \{ color: var\(--err-text\); opacity: \.7; \}/);
  assert.match(css, /\.cd-model-pill\.on-fallback \.cd-arc-fill \{ stroke: var\(--err-text\); \}/);
});

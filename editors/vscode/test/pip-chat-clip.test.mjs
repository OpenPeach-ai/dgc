// A Pip's chat never moves as a whole (0.52.3). Its #app box was overflow:hidden around ~13,600 px of content, and a
// hidden box still scrolls from code: a scrollIntoView (or a scrollTop) on it moved the whole chat up, its header gone,
// with no way for the user to scroll it back (seen 29 Nov in a live drive). overflow:clip draws the same and never
// scrolls. In real Chromium on a Pip's real chat page.
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { chromiumOrNull } from "./support/look-probe.mjs";
import { launchArgs, openPip } from "./support/uir2a-scene.mjs";

const chromium = await chromiumOrNull();
let browser;
before(async () => { if (chromium) browser = await chromium.launch({ args: launchArgs }).catch(() => null); });
after(async () => { await browser?.close(); });

for (const width of [300, 700]) {
  test(`the chat's box doesn't scroll from code: only its messages do (${width}px)`, async (t) => {
    if (!browser) { if (process.env.DGC_REQUIRE_CHROMIUM === "1") assert.fail("Chromium could not start"); t.skip("no Chromium"); return; }
    const x = await openPip(browser, { width, height: 700 });
    try {
      const m = await x.page.evaluate(() => {
        const root = window.__pipsRoot || document, app = root.querySelector("#app"), log = root.querySelector(".conversation-log");
        const head = () => Math.round((root.querySelector(".pip-topbar, header") || app).getBoundingClientRect().top);
        const before = head(), overflow = getComputedStyle(app).overflowY;
        app.scrollTop = 99999;
        const afterTop = app.scrollTop;
        [...root.querySelectorAll(".pip-message")].pop()?.scrollIntoView({ block: "start" });
        const moved = []; for (let e = root.querySelector(".pip-message")?.parentElement; e; e = e.parentElement || e.getRootNode?.().host) { if (e.scrollTop) moved.push((e.id || e.className || e.tagName).toString().slice(0, 40) + ":" + e.scrollTop + ":" + getComputedStyle(e).overflowY); if (e === document.documentElement) break; }
        return { before, after: head(), overflow, afterTop, appTop: app.scrollTop, logScrolls: log.scrollHeight > log.clientHeight, moved, chatOpen: root.querySelector(".pip-app-root, .simple-pips, body")?.className?.slice?.(0, 80) };
      });
      assert.equal(m.overflow, "clip", "the box clips");
      assert.equal(m.afterTop, 0, "a scrollTop on it does nothing");
      assert.equal(m.appTop, 0, "nor does a scrollIntoView inside it");
      assert.ok(!m.moved.some((e) => /^app:/.test(e)), `the chat's own box never moved (${m.moved})`);
      assert.ok(m.logScrolls, "the messages still scroll in their own list");
      assert.deepEqual(x.errors || [], []);
    } finally { await x.page.close().catch(() => {}); }
  });
}

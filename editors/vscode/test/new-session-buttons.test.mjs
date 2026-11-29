// New session's two buttons in a narrow side bar (0.52.3). At 285 px Cancel sat over Start session: the dialog's row
// (225 px) was narrower than the family's two widths and the gap (104 + 8 + 152). Now they stay side by side, each
// starting at its own words and growing to its family width, and go one under the other only where their words alone
// don't fit. Measured in real Chromium on the real Work page: one row (same top and height), both inside the dialog,
// at the row's right end, every word whole (nothing scrolled or cut), the family widths where there is room for them.
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { openHome } from "./support/home-scene.mjs";
import { listOf } from "./support/folder-row-scene.mjs";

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
  try { browser = await chromium.launch({ args: ["--headless=new", "--no-sandbox", "--force-color-profile=srgb"] }); } catch { browser = null; }
});
after(async () => { await browser?.close(); });
const settle = (page) => page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));

async function measure(width, theme) {
  const x = await openHome(browser, { theme, width, tab: "work", motion: "reduce" });
  try {
    await x.send(listOf(""));
    await x.page.click("#sessions-new");
    await x.page.waitForSelector("dialog.new-session-dialog[open]");
    await settle(x.page);
    const m = await x.page.evaluate(() => {
      const dialog = document.querySelector("dialog.new-session-dialog").getBoundingClientRect();
      const row = document.querySelector(".new-session-buttons"), rs = getComputedStyle(row), rr = row.getBoundingClientRect();
      const box = (b) => { const r = b.getBoundingClientRect(); return { text: b.textContent.trim(), left: r.left, right: r.right, top: r.top, width: r.width, height: r.height, cut: b.scrollWidth > b.clientWidth + 0.5 }; };
      const [cancel, start] = [".new-session-cancel", ".new-session-start"].map((s) => box(document.querySelector(s)));
      const root = getComputedStyle(document.documentElement);
      return { dialog: { left: dialog.left, right: dialog.right }, rowRight: rr.right - parseFloat(rs.paddingRight), cancel, start,
               btnW: parseFloat(root.getPropertyValue("--btn-w")), wideW: parseFloat(root.getPropertyValue("--btn-w-wide")),
               overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth };
    });
    assert.deepEqual(x.errors, []);
    return m;
  } finally { await x.close(); }
}

for (const theme of ["dark-modern", "light-modern"]) {
  for (const width of [285, 240, 320]) {
    test(`New session at ${width} px: Cancel and Start session side by side, words whole (${theme})`, async (t) => {
      if (skipOrFail(t)) return;
      const m = await measure(width, theme);
      assert.ok(Math.abs(m.cancel.top - m.start.top) <= 0.5 && Math.abs(m.cancel.height - m.start.height) <= 0.5,
        `one row: Cancel at ${m.cancel.top}, Start session at ${m.start.top}`);
      assert.ok(m.cancel.right <= m.start.left, "Cancel first, then Start session");
      assert.ok(!m.cancel.cut && !m.start.cut, `every word shows: ${JSON.stringify([m.cancel, m.start])}`);
      assert.ok(m.cancel.left >= m.dialog.left && m.start.right <= m.dialog.right + 0.5, "both inside the dialog");
      assert.ok(Math.abs(m.start.right - m.rowRight) <= 0.5, "at the row's right end");
      assert.ok(m.cancel.width <= m.btnW + 0.5 && m.start.width <= m.wideW + 0.5, "never wider than the family's widths");
      assert.equal(m.overflow, 0, "nothing runs off sideways");
    });
  }
  test(`New session with room: the family's two widths, as before (${theme})`, async (t) => {
    if (skipOrFail(t)) return;
    for (const width of [400, 700]) {
      const m = await measure(width, theme);
      assert.equal(Math.round(m.cancel.width), m.btnW, `Cancel ${m.btnW} px at ${width}`);
      assert.equal(Math.round(m.start.width), m.wideW, `Start session ${m.wideW} px at ${width}`);
      assert.ok(Math.abs(m.cancel.top - m.start.top) <= 0.5, "one row");
    }
  });
}

test("New session at 200 px: one under the other only where the words alone can't sit side by side, still whole", async (t) => {
  if (skipOrFail(t)) return;
  const m = await measure(200, "dark-modern");
  assert.ok(!m.cancel.cut && !m.start.cut, "every word shows");
  assert.ok(m.start.right <= m.dialog.right + 0.5 && m.cancel.left >= m.dialog.left, "inside the dialog");
  assert.equal(m.overflow, 0, "nothing runs off sideways");
});

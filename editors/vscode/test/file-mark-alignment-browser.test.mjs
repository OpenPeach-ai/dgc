// A file's mark sits on the line its name reads on (real Chromium, 0.52.4).
//
// The mark beside a file named in a reply (a Seti glyph, main.css [data-file-kind]::before) spanned the text's baseline
// to its ascenders, so its middle was the middle of capital letters. A file name is lowercase ("calc.py"), and its middle
// is the middle of its x-height: beside it the mark sat about a pixel high, and the user saw it (30 Nov). This measures
// the drawn ink, not the CSS: the mark alone, then the name's lowercase letters alone, at 3x, in the editor's sizes.
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { inflateSync } from "node:zlib";
import { chromiumOrNull } from "./support/look-probe.mjs";
import { readFileSync } from "node:fs";
import { mainCss } from "./support/webview-dom.mjs";

const tokensCss = readFileSync(new URL("../media/shared/tokens.css", import.meta.url), "utf8");

const chromium = await chromiumOrNull();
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

// 8-bit RGB or RGBA, not interlaced: what Chromium's screenshots are.
function inkRows(file) {
  let at = 8, width = 0, height = 0, type = 0; const data = [];
  while (at < file.length) {
    const n = file.readUInt32BE(at), kind = file.toString("ascii", at + 4, at + 8), body = file.subarray(at + 8, at + 8 + n);
    if (kind === "IHDR") { width = body.readUInt32BE(0); height = body.readUInt32BE(4); type = body[9]; assert.equal(body[8], 8); assert.equal(body[12], 0); }
    if (kind === "IDAT") data.push(body);
    at += 12 + n;
  }
  const bpp = type === 6 ? 4 : 3, stride = width * bpp, raw = inflateSync(Buffer.concat(data)), px = Buffer.alloc(width * height * bpp);
  for (let y = 0; y < height; y++) {
    const f = raw[y * (stride + 1)];
    for (let x = 0; x < stride; x++) {
      const a = x >= bpp ? px[y * stride + x - bpp] : 0, b = y ? px[(y - 1) * stride + x] : 0, c = x >= bpp && y ? px[(y - 1) * stride + x - bpp] : 0;
      const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c), v = raw[y * (stride + 1) + 1 + x];
      px[y * stride + x] = (v + (f === 1 ? a : f === 2 ? b : f === 3 ? (a + b) >> 1 : f === 4 ? (pa <= pb && pa <= pc ? a : pb <= pc ? b : c) : 0)) & 255;
    }
  }
  let top = -1, bottom = -1;
  for (let y = 0; y < height; y++) {
    let lit = false;
    for (let x = 0; x < width && !lit; x++) { const i = y * stride + x * bpp; lit = px[i] + px[i + 1] + px[i + 2] > 270; }
    if (lit) { if (top < 0) top = y; bottom = y + 1; }
  }
  return { top, bottom, centre: (top + bottom) / 2 };
}

const page = (size, show) => `<!doctype html><html><head><style>${mainCss}</style><style>
  body { margin: 0; padding: 30px; background: #000; font: ${size}px/1.5 "DejaVu Sans", "Liberation Sans", Helvetica, Arial, sans-serif; }
  .md-link, .md-link::before, #x { color: transparent !important; }
  ${show}
</style></head><body><p><a class="md-link" data-file-kind="python">calc.py</a><span id="x"> acemnorsuvwxz</span></p></body></html>`;

test("a file's mark has its middle on the middle of its name's lowercase letters, at the editor's sizes", async (t) => {
  if (skipOrFail(t)) return;
  const tab = await browser.newPage({ viewport: { width: 520, height: 120 }, deviceScaleFactor: 3 });
  try {
    for (const size of [12, 13, 15]) {
      const ink = {};
      for (const [part, show] of [["mark", ".md-link::before { color: #fff !important; }"], ["letters", "#x { color: #fff !important; }"]]) {
        await tab.setContent(page(size, show));
        await tab.evaluate(() => document.fonts.ready);
        ink[part] = inkRows(await tab.screenshot({ clip: { x: 0, y: 0, width: 520, height: 120 } }));
        assert.ok(ink[part].top >= 0, `${size}px: the ${part} drew something`);
      }
      const off = (ink.mark.centre - ink.letters.centre) / 3;
      assert.ok(Math.abs(off) <= 0.6,
        `${size}px: the mark's middle is ${off.toFixed(2)} px from the lowercase letters' middle (more than 0.6 px reads as off the line)`);
    }
  } finally { await tab.close(); }
});

// A produced file's chip wears the same mark (main.css .chip.made-file[data-file-kind]::before). The chip is a flex row:
// until 0.52.5 the mark's box was centred in it, which lands differently in each font's line box (on the letters in DejaVu,
// 0.8px low in Liberation Sans and Ubuntu, 0.5px high in Cantarell). It sits on the label's baseline now, as a link's mark
// does, and is held to the same 0.6px in every font here (a font not installed falls back, and must hold too).
const FONTS = ["DejaVu Sans", "Liberation Sans", "Arial", "Noto Sans", "Ubuntu", "Cantarell"];
const chipPage = (font, show, glyphs = true) => `<!doctype html><html><head><style>${tokensCss}${mainCss}</style><style>
  :root { --sans: "${font}", "DejaVu Sans", sans-serif; }
  body { margin: 0; padding: 30px; background: #000; }
  .chip.made-file { background: #000 !important; border-color: #000 !important; }
  .chip.made-file, .chip.made-file::before, .chip-label { color: transparent !important; }
  ${show}
</style></head><body class="${glyphs ? "" : "no-file-glyphs"}"><button class="chip made-file" data-link-kind="file" data-file-kind="python"><span class="chip-label">ca</span></button></body></html>`;

test("a produced file's chip has its mark's middle on its label's lowercase letters, in each font", async (t) => {
  if (skipOrFail(t)) return;
  const tab = await browser.newPage({ viewport: { width: 300, height: 100 }, deviceScaleFactor: 3 });
  try {
    for (const font of FONTS) {
      const ink = {};
      for (const [part, show] of [["mark", ".chip.made-file::before { color: #fff !important; }"], ["letters", ".chip-label { color: #fff !important; }"]]) {
        await tab.setContent(chipPage(font, show));
        await tab.evaluate(() => document.fonts.ready);
        ink[part] = inkRows(await tab.screenshot({ clip: { x: 0, y: 0, width: 300, height: 100 } }));
        assert.ok(ink[part].top >= 0, `${font}: the chip's ${part} drew something`);
      }
      const off = (ink.mark.centre - ink.letters.centre) / 3;
      assert.ok(Math.abs(off) <= 0.6, `${font}: the chip's mark is ${off.toFixed(2)} px from its label's lowercase middle (over 0.6 px)`);
    }
  } finally { await tab.close(); }
});

test("a produced file's chip is as tall with its mark as without it, the mark taking no room of its own", async (t) => {
  if (skipOrFail(t)) return;
  const tab = await browser.newPage({ viewport: { width: 300, height: 100 } });
  try {
    const height = async (glyphs) => {
      await tab.setContent(chipPage("DejaVu Sans", "", glyphs));
      await tab.evaluate(() => document.fonts.ready);
      return tab.evaluate(() => document.querySelector(".chip").getBoundingClientRect().height);
    };
    const withMark = await height(true), without = await height(false);
    assert.ok(Math.abs(withMark - without) < 0.1, `with its mark ${withMark}px, without ${without}px`);
    assert.ok(Math.abs(withMark - 24.52) < 0.1, `as tall as when the mark's 1.32em box set its height (24.52px at 11px): ${withMark}px`);
  } finally { await tab.close(); }
});

// Whether this run draws its words in the pinned font (support/pin-fonts.mjs: Noto Sans, on Linux, as CI's run is). On
// a Mac, on Windows and with DGC_TEST_FONTS=wide (DejaVu Sans) the words are wider: a test holds an exact width, or a
// count of what fits, only in the pinned font, and what is true in every font (whole, never cut) everywhere.
export const PINNED_FONT = process.platform === "linux" && process.env.DGC_TEST_FONTS !== "wide";

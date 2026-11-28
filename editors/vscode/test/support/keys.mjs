// Keys as each platform has them. A Mac selects all with ⌘A (Ctrl+A goes to the paragraph's start), undoes with ⌘Z, and
// reaches a line's end with ⌘→ and the document's with ⌘↓ (End and Home only scroll). The panel follows the platform
// (media/texthistory.js: ⌘ on a Mac, Ctrl elsewhere), so a test presses what a person there would. "ControlOrMeta" is
// Control on Linux and Windows, so nothing changes off a Mac.
export const MAC = process.platform === "darwin";
export const KEYS = Object.freeze({
  lineEnd: MAC ? "Meta+ArrowRight" : "End",
  lineStart: MAC ? "Meta+ArrowLeft" : "Home",
  docEnd: MAC ? "Meta+ArrowDown" : "Control+End",
  docStart: MAC ? "Meta+ArrowUp" : "Control+Home",
});

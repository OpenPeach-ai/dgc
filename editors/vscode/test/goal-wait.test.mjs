// A goal's set, pause and clear wait for DGC's goal_changed long enough for a long session (0.52.3). They waited 10 s,
// the same 10 s the backend may spend letting a wake turn yield before it saves, so a Clear that worked was reported
// as "DGC timed out waiting for goal_changed" (reported 29 Nov, a 118 MB session). Read from the panel's source.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const panel = readFileSync(new URL("../src/panel.ts", import.meta.url), "utf8");

test("every goal state change waits GOAL_STATE_WAIT_MS (2 minutes), none of them 10 s", () => {
  assert.match(panel, /const GOAL_STATE_WAIT_MS = 120000;/);
  assert.doesNotMatch(panel, /"goal_changed",\s*10000/, "no goal change gives up at 10 s");
  assert.equal((panel.match(/"goal_changed",\s*GOAL_STATE_WAIT_MS/g) || []).length, 4, "start, edit, pause and clear");
});

test("Clear and Pause say they are on their way, and done when DGC answers", () => {
  for (const [name, action] of [["clearGoal", "clear"], ["pauseGoal", "pause"]]) {
    const body = panel.slice(panel.indexOf(`private async ${name}(): Promise<void> {`)).split("\n  }\n")[0];
    assert.match(body, new RegExp(`goal_control_state", state: "pending", action: "${action}"`), `${name} posts pending`);
    assert.match(body, /goal_control_state", state: "done"/, `${name} posts done`);
    assert.match(body, /goal_control_state", state: "error"/, `${name} still says a real failure`);
  }
});

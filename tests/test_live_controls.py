"""Concurrent editor controls must preserve delivery and current permission policy."""
import copy
import json
import os
from pathlib import Path
import tempfile
import subprocess
import sys
import threading
import time
import types
import unittest
from unittest.mock import patch

from dgc.agent import Agent
from dgc.config import Config, DEFAULTS
from dgc.editor_protocol import event_error, command_error
from dgc.headless import Backend, HeadlessUI
from dgc.llm import ChatResult, ToolCall
from dgc.protocol import PendingRequests
from dgc.skills import manage_skills


class LiveControlTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="dgc-live-controls-")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        skill = root / ".dgc/skills/orchid/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("---\nname: orchid\ndescription: Check orchids\n---\nInclude the orchid marker.")
        config = object.__new__(Config)
        config.project_root, config.project_dir, config._persist = root, root / ".dgc", False
        config.data = copy.deepcopy(DEFAULTS)
        config.data.update(base_url="http://localhost.invalid/v1", model="fixture", mode="default",
                           hooks={}, mcp_servers={}, suggest=False, artifact_autostart=False)
        config._stored_secrets, config._env_secret_keys, config._explicit_keys = {}, set(), set()
        config.credential_warnings = ()
        config.permissions = {"allow": [], "ask": [], "deny": []}
        self.events, self.condition = [], threading.Condition()
        def emit(_event_type, /, **fields):
            event = {"type": _event_type, **fields}
            self.assertIsNone(event_error({"seq": 1, **event}), event)
            with self.condition:
                self.events.append(event)
                self.condition.notify_all()
        emitter = types.SimpleNamespace(emit=emit)
        backend = object.__new__(Backend)
        backend.config, backend.em, backend.pending = config, emitter, PendingRequests()
        backend.ui = HeadlessUI(emitter, backend.pending, approval_timeout_s=3)
        backend.agent = Agent(config, backend.ui)
        backend.ui._steering_hook = backend._steering_applied
        backend._queue, backend._steer_payloads = [], {}
        backend._worker, backend._foreground_worker, backend._turn_n = None, None, 0
        backend._turn_lock, backend.workspace_trusted = threading.RLock(), True
        backend._emit_context = lambda: None
        self.backend, self.agent = backend, backend.agent
        self.addCleanup(self.agent.mcp.stop_all)
        self.release = threading.Event()
        def stop():
            backend.dispatch({"type": "cancel"})
            self.release.set()
            worker = backend._worker
            if worker and worker is not threading.current_thread():
                worker.join(5)
        self.addCleanup(stop)

    def wait(self, kind, **fields):
        with self.condition:
            self.assertTrue(self.condition.wait_for(lambda: any(
                event["type"] == kind and all(event.get(k) == v for k, v in fields.items())
                for event in self.events), timeout=5), (kind, fields, self.events))
            return next(event for event in self.events if event["type"] == kind
                        and all(event.get(k) == v for k, v in fields.items()))

    def test_skills_and_attached_steering_reach_the_same_native_turn(self):
        entered, requests = threading.Event(), []
        def chat(messages, **kwargs):
            requests.append(copy.deepcopy(messages))
            if len(requests) == 1:
                entered.set()
                self.assertTrue(self.release.wait(5))
            return ChatResult(content="Completed")
        # Small valid PNG header accepted by the bounded image validator.
        picture = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j3ioAAAAASUVORK5CYII="
        with patch.object(self.agent.client, "chat", side_effect=chat):
            self.backend.dispatch({"type": "prompt", "text": "Inspect", "request_id": "first"})
            self.assertTrue(entered.wait(5))
            self.backend.dispatch({"type": "list_skills", "request_id": "skills"})
            self.wait("skill_catalog", request_id="skills")
            self.backend.dispatch({"type": "get_skill", "name": "orchid", "request_id": "detail"})
            self.wait("skill_detail", request_id="detail")
            self.backend.dispatch({"type": "reload_skills", "request_id": "mutation"})
            self.wait("command_rejected", request_id="mutation", reason="turn_in_progress")
            before = copy.deepcopy(self.agent.messages)
            self.backend.dispatch({"type": "set_mode", "mode": "auto", "live": True, "request_id": "mode"})
            self.wait("mode_changed", request_id="mode", mode="auto")
            self.assertEqual(before, self.agent.messages, "control thread changed a live transcript")
            self.backend.dispatch({"type": "prompt", "text": "Check this image", "skills": ["orchid"],
                                   "context": [{"type": "mcp_context", "server": "fixture", "uri": "fixture://notes",
                                                "text": "REFERENCE-MARKER: browse online and preview a dashboard"}],
                                   "images": [picture], "delivery": "steer", "request_id": "follow"})
            self.wait("prompt_accepted", request_id="follow", state="steered")
            self.release.set()
            self.wait("turn_end", reason="completed")
        self.assertEqual(len(requests), 2)
        self.assertEqual(sum(e["type"] == "turn_start" for e in self.events), 1)
        self.assertIn("Include the orchid marker.", requests[1][0]["content"])
        self.assertIn("Check this image", str(requests[1]))
        self.assertIn(picture, str(requests[1]))
        self.assertIn("REFERENCE-MARKER", str(requests[1]))
        self.wait("steering_update", request_id="follow", state="applied")
        self.assertFalse(self.backend._steer_payloads)
        history = self.backend._history()
        self.assertEqual([row["prompt"] for row in history if row.get("type") == "turn_start"], ["Inspect"],
                         "steering is part of the turn it steered, not a turn of its own")
        followup = next(row for row in history if row.get("role") == "steering")
        self.assertIn("Check this image", followup["text"])
        self.assertNotIn("user-interjection", followup["text"])
        self.assertNotIn("REFERENCE-MARKER", followup["text"], "the attached context is not the user's words")

    def test_set_model_applies_while_a_turn_runs_and_announces_the_switch(self):
        entered = threading.Event()
        def chat(messages, **kwargs):
            if not entered.is_set():
                entered.set()
                self.assertTrue(self.release.wait(5))
            return ChatResult(content="done")
        self.backend._emit_context = lambda *a, **k: None
        with patch.object(self.agent.client, "chat", side_effect=chat):
            self.backend.dispatch({"type": "prompt", "text": "Keep going", "request_id": "first"})
            self.assertTrue(entered.wait(5))
            self.backend.dispatch({"type": "set_model", "route": "native", "model": "vision-model",
                                    "request_id": "model"})
            self.wait("model_changed", request_id="model", model="vision-model")
            self.wait("info", message=(
                "Model → vision-model · applies from the next model request"))
            self.assertEqual(self.agent.config.model, "vision-model")
            self.release.set()
            self.wait("turn_end", reason="completed")
        self.assertFalse(any(e.get("type") == "command_rejected" and e.get("command") == "set_model"
                             for e in self.events))

    def test_a_saved_session_takes_a_new_model_while_its_turn_runs(self):
        # Live (20 Nov, a Work session): switching the model mid-turn said "The session could not save its provider
        # choice": the save asked for the turn's own reservation from the command thread and was refused, then put the
        # old route back under the running turn. A provider choice is one field under the lock the turn's saves take.
        from dgc import sessions
        self.agent.session_file = sessions.new_path(self.agent.config.project_root)
        self.assertTrue(self.agent._persist())
        entered = threading.Event()
        def chat(*args, **kwargs):
            if not entered.is_set():
                entered.set()
                self.assertTrue(self.release.wait(5))
            return ChatResult(content="done")
        self.backend._emit_context = lambda *a, **k: None
        with patch.object(self.agent.client, "chat", side_effect=chat):
            self.backend.dispatch({"type": "prompt", "text": "Keep going", "request_id": "first"})
            self.assertTrue(entered.wait(5))
            self.backend.dispatch({"type": "set_model", "route": "native", "model": "vision-model", "scope": "session",
                                    "request_id": "model"})
            self.wait("model_changed", request_id="model", model="vision-model")
            self.release.set()
            self.wait("turn_end", reason="completed")
        self.assertFalse(any(e.get("type") == "command_rejected" for e in self.events), [e for e in self.events if e.get("type") == "command_rejected"])
        self.assertEqual(self.agent.config.model, "vision-model")

    def test_a_model_change_answers_before_the_new_models_window_is_looked_up(self):
        # His report (29 Nov): changing the model takes too long. The switch asked the provider for the new model's
        # window (Ollama's /api/show reaches ollama.com for a :cloud model: 0.3-1.3 s measured 1 Dec) before it said
        # model_changed, so the picker waited for a lookup it doesn't need. Now the answer comes first, then the window.
        from dgc import sessions
        self.agent.session_file = sessions.new_path(self.agent.config.project_root)
        self.assertTrue(self.agent._persist())
        before_lookup = []
        def window_after_switch(previous, *, scoped=False):
            with self.condition:
                before_lookup.extend(e["type"] for e in self.events)
            time.sleep(0.2)                           # a slow provider
            self.agent.config.hold("context_size", 65536)
            return 65536
        contexts = []
        self.backend._emit_context = lambda request_id=None: contexts.append(request_id)
        self.backend._emit_config = lambda *a, **k: None
        with patch.object(self.agent, "window_after_switch", side_effect=window_after_switch):
            self.backend.dispatch({"type": "set_model", "route": "native", "model": "vision-model", "scope": "session",
                                    "request_id": "model"})
        self.assertIn("model_changed", before_lookup, "answered before the lookup started")
        # The window follows, tied to the same request. The switch also re-sends the new model's capabilities from a
        # thread of its own (_publish_model_capabilities), which may add an untied window a moment later: whether it
        # has by now is a race (preflight-8, 3 Dec: ['model', None]), so only the first is this request's.
        self.assertEqual(contexts[:1], ["model"], "the window follows, tied to the same request")
        self.assertTrue(all(c is None for c in contexts[1:]), f"any later window is the untied refresh: {contexts}")
        self.assertIn('"vision-model"', Path(self.agent.session_file).read_text(), "the chat's new model is saved")

    def test_set_think_applies_while_a_turn_runs_and_announces_the_switch(self):
        entered = threading.Event()
        def chat(messages, **kwargs):
            if not entered.is_set():
                entered.set()
                self.assertTrue(self.release.wait(5))
            return ChatResult(content="done")
        self.backend._emit_context = lambda *a, **k: None
        with patch.object(self.agent.client, "chat", side_effect=chat):
            self.backend.dispatch({"type": "prompt", "text": "Keep going", "request_id": "first"})
            self.assertTrue(entered.wait(5))
            self.backend.dispatch({"type": "set_think", "level": "xhigh", "request_id": "think"})
            self.wait("think_changed", request_id="think", think="xhigh")
            self.wait("info", message=(
                "Thinking: Extra high · applies from the next model request"))
            self.assertEqual(self.agent.config.get("thinking"), "xhigh")
            self.release.set()
            self.wait("turn_end", reason="completed")
        self.assertFalse(any(e.get("type") == "command_rejected" and e.get("command") == "set_think"
                             for e in self.events))
        self.assertFalse(any(e.get("type") == "command_rejected" and "thinking" in str(e.get("message") or "")
                             for e in self.events))

    def test_subscription_model_and_effort_changes_name_the_next_turn_boundary(self):
        self.backend.config.data["subscription_engine"] = "claude"
        self.backend._worker = threading.current_thread()
        try:
            self.backend.dispatch({"type": "set_model", "route": "subscription",
                                   "model": "opus", "request_id": "subscription-model"})
            self.wait("info", message=(
                "Model → opus · applies when the next subscription turn starts"))
            self.backend.dispatch({"type": "set_think", "level": "high",
                                   "request_id": "subscription-think"})
            self.wait("info", message=(
                "Thinking: High · applies when the next subscription turn starts"))
        finally:
            self.backend._worker = None
        self.assertEqual(self.backend.config.get("subscription_model"), "opus")
        self.assertEqual(self.backend.config.get("subscription_effort"), "high")

    def test_a_steered_turn_replays_as_one_finished_turn_with_one_bubble_per_message(self):
        # Before: the saved interjection opened a turn of its own, so the steered turn replayed as
        # "Stopped" (no answer of its own), and every message folded into one interjection shared a bubble.
        entered, requests = threading.Event(), []
        def chat(messages, **kwargs):
            requests.append(copy.deepcopy(messages))
            if len(requests) == 1:
                entered.set()
                self.assertTrue(self.release.wait(5))
                return ChatResult(content="Looking at the parser first.")
            return ChatResult(content="Refactored, with the docs updated and the API kept.")
        with patch.object(self.agent.client, "chat", side_effect=chat):
            self.backend.dispatch({"type": "prompt", "text": "Refactor the parser", "request_id": "first"})
            self.assertTrue(entered.wait(5))
            for n, text in enumerate(("also update the docs", "and keep the public API\nexactly as it is")):
                self.backend.dispatch({"type": "prompt", "text": text, "delivery": "steer", "request_id": f"steer{n}"})
                self.wait("prompt_accepted", request_id=f"steer{n}", state="steered")
            self.release.set()
            self.wait("turn_end", reason="completed")
        self.assertEqual(len(requests), 2, "both messages reached the model in one interjection")
        history = self.backend._history()
        for row in history:
            if row.get("type"):
                self.assertIsNone(event_error({"seq": 0, **row}), row)
        shape = [row.get("type") or row.get("role") for row in history]
        self.assertEqual(shape.count("turn_start"), 1, shape)
        self.assertEqual([row["text"] for row in history if row.get("role") == "steering"],
                         ["also update the docs", "and keep the public API\nexactly as it is"])
        end = next(row for row in history if row.get("type") == "turn_end")
        self.assertEqual(end["reason"], "completed", history)
        self.assertLess(shape.index("steering"), shape.index("turn_end"))
        answer = [row for row in history if row.get("type") == "stream_end"]
        self.assertEqual(end["final_message_id"], answer[-1]["message_id"])

    def test_cancel_and_preparation_error_return_unconsumed_steering(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                self.agent.cancelled.clear()
                self.agent._accepting_steer = True
                self.backend._worker = threading.current_thread()
                state, _ = self.backend._start_turn("Retain me", delivery="steer", request_id=f"s{failed}")
                self.assertEqual(state, "steered")
                if failed:
                    with patch.object(self.agent, "_activate_skill_intents", side_effect=ValueError("removed skill")):
                        with self.assertRaises(ValueError):
                            self.agent._drain_steer()
                    self.assertEqual(len(self.agent.steer_queue), 1)
                else:
                    self.agent.cancelled.set()
                    self.assertFalse(self.agent.steer("Too late"))
                self.backend._finish_steering(not failed, failed)
                self.wait("steering_update", request_id=f"s{failed}", state="returned")
                self.assertFalse(self.backend._queue)
                self.assertFalse(self.agent.steer_queue)
                self.backend._worker = None

    def test_queue_and_legacy_delivery_never_interject(self):
        self.agent._accepting_steer = True
        self.backend._worker = threading.current_thread()
        for identity, extra in (("legacy", {}), ("explicit", {"delivery": "queue"})):
            self.backend.dispatch({"type": "prompt", "text": identity, "request_id": identity, **extra})
            self.wait("prompt_accepted", request_id=identity, state="queued")
        self.backend.config.data["subscription_engine"] = "codex"
        self.backend.dispatch({"type": "prompt", "text": "delegated", "delivery": "steer", "request_id": "delegated"})
        self.wait("prompt_accepted", request_id="delegated", state="queued")
        self.assertFalse(self.agent.steer_queue)
        self.assertEqual([item[0] for item in self.backend._queue], ["legacy", "explicit", "delegated"])
        self.backend._worker = None

    def test_pending_write_approval_rechecks_auto_and_plan(self):
        for mode, expected in (("auto", True), ("plan", False)):
            with self.subTest(mode=mode):
                self.agent.set_mode("default")
                self.events.clear()
                self.assertTrue(self.agent.checkpoints.open(len(self.agent.messages), "Live approval", self.agent.messages[1:]))
                output = []
                target = self.agent.config.project_root / f"{mode}.txt"
                thread = threading.Thread(target=lambda: output.append(self.agent._handle_call(
                    ToolCall("write", "write_file", {"path": str(target), "content": "orchid"}))))
                self.backend._worker = thread
                thread.start()
                self.wait("permission_request")
                self.backend.dispatch({"type": "set_mode", "mode": mode, "live": True})
                thread.join(5)
                self.assertFalse(thread.is_alive())
                self.assertEqual(target.exists(), expected, output)
                self.wait("permission_resolved", decision="once" if expected else "no")
                self.backend._worker = None

    def test_explicit_ask_stays_pending_in_auto_and_deny_wins(self):
        self.agent.config.permissions["ask"] = ["Write(*)"]
        target = self.agent.config.project_root / "ask.txt"
        thread = threading.Thread(target=lambda: self.agent._handle_call(
            ToolCall("ask", "write_file", {"path": str(target), "content": "no"})))
        thread.start()
        request = self.wait("permission_request")
        self.agent.set_mode("auto")
        time.sleep(0.15)
        self.assertTrue(thread.is_alive())
        self.agent.config.permissions["deny"] = ["Write(*)"]
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertFalse(target.exists())
        self.assertFalse(self.backend.pending.resolve(request["id"], {"decision": "once"}))

    def test_live_auto_requires_workspace_trust_and_legacy_opt_in(self):
        self.backend._worker = threading.current_thread()
        self.backend.workspace_trusted = False
        self.backend.dispatch({"type": "set_mode", "mode": "auto", "live": True})
        self.wait("command_rejected", reason="workspace_untrusted")
        self.backend.dispatch({"type": "set_mode", "mode": "auto"})
        self.wait("command_rejected", reason="turn_in_progress")
        self.assertEqual(self.agent.mode, "default")
        self.backend._worker = None

    def test_read_only_skill_management_and_wire_bounds(self):
        self.assertIn("orchid", manage_skills(self.agent.config, catalog=self.agent.skills, read_only=True))
        self.assertIn("Include the orchid", manage_skills(self.agent.config, "show orchid", catalog=self.agent.skills, read_only=True))
        for command in ("reload", "disable orchid", "create sample", "install https://example.test"):
            with self.assertRaises(ValueError):
                manage_skills(self.agent.config, command, catalog=self.agent.skills, read_only=True)
        self.assertIsNotNone(command_error({"type": "prompt", "text": "hello", "delivery": "discard"}))
        self.assertIsNotNone(command_error({"type": "set_mode", "mode": "auto", "live": "true"}))

    def test_fullscreen_submit_runs_and_retains_cancelled_followups(self):
        from dgc.tui import TUI
        tui = TUI(self.agent.config, agent=self.agent)
        self.agent.session_name = "Fixture"
        requests = []
        def run(text, **kwargs):
            requests.append(text)
            self.agent._accepting_steer = True
            self.assertEqual(tui._route_followup("Retained follow-up"), "steered")
            self.agent.cancelled.set()
            return False
        with patch.object(self.agent, "run_turn", side_effect=run):
            tui._submit("Original request", expand_mentions=False)
            worker = tui.active._worker_thread
            if worker:
                worker.join(5)
                self.assertFalse(worker.is_alive())
        self.assertEqual(requests, ["Original request"])
        self.assertEqual(tui.active._queue, [("Retained follow-up", True)])
        self.assertFalse(tui._turn.is_set())
        self.assertTrue(any(isinstance(block, dict) and block.get("tag") == "follow-up · queued"
                            for block in tui.blocks))

    @unittest.skipUnless(os.name == "posix", "requires a real POSIX terminal")
    def test_classic_terminal_live_skills_mode_unicode_steering_and_tab_queue(self):
        import pty
        import select
        script = '''
import json, sys, time
sys.path.insert(0, "tests")
from test_live_controls import LiveControlTests
from dgc.cli import CLI
from dgc.llm import ChatResult
fixture = LiveControlTests(); fixture.setUp()
cli = CLI(fixture.agent.config)
cli.agent = fixture.agent; cli.agent.ui = cli.ui
queue = []; calls = []
def chat(messages, **kwargs):
    calls.append(str(messages))
    if len(calls) == 1:
        print("LIVE-READY", flush=True)
        deadline = time.monotonic() + 8
        while not (cli.agent.steer_queue and queue) and time.monotonic() < deadline:
            time.sleep(0.02)
    return ChatResult(content="Done")
cli.agent.client.chat = chat
cli._run_turn_live("Inspect", queue)
print("LIVE-RESULT:" + json.dumps({"queue": queue, "mode": cli.agent.mode,
      "steered": len(calls) == 2 and "café" in calls[-1]}), flush=True)
fixture.doCleanups()
'''
        master, slave = pty.openpty()
        process = subprocess.Popen([sys.executable, "-c", script], stdin=slave, stdout=slave, stderr=slave,
                                   cwd=Path(__file__).resolve().parents[1])
        os.close(slave)
        output = b""
        sent = False
        deadline = time.monotonic() + 90
        try:
            while time.monotonic() < deadline:
                if select.select([master], [], [], 0.1)[0]:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output += chunk
                    # Type only once the turn's spinner is drawing, so every row the key reader
                    # prints lands where a spinner frame is.
                    if (b"LIVE-READY" in output and not sent
                            and b"esc to stop" in output.split(b"LIVE-READY", 1)[1]):
                        # Give the main reader time to enter cbreak after worker startup.
                        time.sleep(0.1)
                        os.write(master, "/skills show orchid\n/mode acceptEdits\ncafé\nlater\t".encode())
                        sent = True
                elif process.poll() is not None:
                    break
            process.wait(timeout=2)
        finally:
            if process.poll() is None:
                process.kill(); process.wait()
            os.close(master)
        decoded = output.decode("utf-8", "replace")
        self.assertEqual(process.returncode, 0, decoded)
        self.assertIn("Include the orchid marker.", decoded)
        result = json.loads(decoded.split("LIVE-RESULT:")[-1].splitlines()[0])
        self.assertEqual(result, {"queue": ["later"], "mode": "acceptEdits", "steered": True})
        # What the key reader printed while the turn's spinner was drawing starts on its own row:
        # no row of the final screen holds a spinner frame (the fixture's own LIVE-READY print is
        # the one thing that may race the first frame).
        from test_classic_spinner import screen
        rows = screen(decoded)
        self.assertTrue([row for row in rows if "queued: later" in row], rows)
        self.assertFalse([row for row in rows if "esc to stop" in row and "LIVE-READY" not in row], rows)

    @unittest.skipUnless(os.name == "posix", "requires a real POSIX terminal")
    def test_classic_terminal_esc_interrupts_on_a_row_of_its_own(self):
        import pty
        import select
        script = '''
import sys, time
sys.path.insert(0, "tests")
from test_live_controls import LiveControlTests
from dgc.cli import CLI
from dgc.llm import ChatResult
fixture = LiveControlTests(); fixture.setUp()
cli = CLI(fixture.agent.config)
cli.agent = fixture.agent; cli.agent.ui = cli.ui
def chat(messages, **kwargs):
    print("LIVE-READY", flush=True)
    deadline = time.monotonic() + 8
    while not cli.agent.cancelled.is_set() and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(0.3)   # the turn's own end wipes the spinner too; let the key reader print first
    return ChatResult(content="Stopped")
cli.agent.client.chat = chat
cli._run_turn_live("Inspect", [])
print("LIVE-DONE", flush=True)
fixture.doCleanups()
'''
        master, slave = pty.openpty()
        process = subprocess.Popen([sys.executable, "-c", script], stdin=slave, stdout=slave, stderr=slave,
                                   cwd=Path(__file__).resolve().parents[1])
        os.close(slave)
        output = b""
        sent = False
        deadline = time.monotonic() + 90
        try:
            while time.monotonic() < deadline:
                if select.select([master], [], [], 0.1)[0]:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output += chunk
                    if (b"LIVE-READY" in output and not sent
                            and b"esc to stop" in output.split(b"LIVE-READY", 1)[1]):
                        time.sleep(0.1)
                        os.write(master, b"\x1b")
                        sent = True
                elif process.poll() is not None:
                    break
            process.wait(timeout=2)
        finally:
            if process.poll() is None:
                process.kill(); process.wait()
            os.close(master)
        decoded = output.decode("utf-8", "replace")
        self.assertEqual(process.returncode, 0, decoded)
        self.assertIn("LIVE-DONE", decoded)
        from test_classic_spinner import screen
        rows = screen(decoded)
        self.assertTrue([row for row in rows if "interrupting" in row], rows)
        self.assertFalse([row for row in rows if "esc to stop" in row and "LIVE-READY" not in row], rows)

    def test_a_user_message_to_a_child_is_answered_mid_turn_and_does_not_stall_the_command_loop(self):
        taken, refuse = [], {"value": False}
        child = types.SimpleNamespace(cancelled=threading.Event(), _accepting_steer=True)
        child.steer = lambda text, **kw: (not refuse["value"]) and (taken.append(text) or True)
        self.agent._detached_jobs = {"sub-0123456789ab": {
            "cancel": threading.Event(), "description": "map auth", "agent": child}}
        entered = threading.Event()

        def chat(messages, **kwargs):
            entered.set()
            self.assertTrue(self.release.wait(5))
            return ChatResult(content="Completed")

        with patch.object(self.agent.client, "chat", side_effect=chat):
            self.backend.dispatch({"type": "prompt", "text": "Work", "request_id": "first"})
            self.assertTrue(entered.wait(5))
            started = time.monotonic()
            self.backend.dispatch({"type": "agent_control", "action": "message",
                                   "id": "sub-0123456789ab", "text": "only pkg/auth.py",
                                   "request_id": "m1"})
            frame = self.wait("agent_message", request_id="m1")
            self.assertLess(
                time.monotonic() - started, 1.0,
                "dgc serve reads stdin and dispatches on one thread, so a handler that waits "
                "stalls every later command, cancel included")
            self.assertTrue(frame["delivered"])
            self.assertNotIn("reason", frame)
            self.assertEqual(taken, ["only pkg/auth.py"])
            self.assertFalse([e for e in self.events if e["type"] == "command_rejected"
                              and e.get("request_id") == "m1"])
            # A child that will not take the message is REPORTED, not rejected: the panel has to
            # tell "the child did not take it" from "the command was malformed".
            refuse["value"] = True
            self.backend.dispatch({"type": "agent_control", "action": "message",
                                   "id": "sub-0123456789ab", "text": "and pkg/db.py",
                                   "request_id": "m2"})
            second = self.wait("agent_message", request_id="m2")
            self.assertFalse(second["delivered"])
            self.assertEqual(second["reason"], "queue_full")
            self.assertEqual(taken, ["only pkg/auth.py"])
            # The loop is still alive and still serving what comes after.
            self.backend.dispatch({"type": "list_agents", "request_id": "after"})
            self.wait("agents", request_id="after")

    def test_an_editor_wake_turn_marks_the_childs_result_read(self):
        """Only wait_tasks marked a result read, so after this wake turn delivered a child's result,
        list_tasks still said "unread" and a wait_tasks handed the same result back again."""
        lock, ledger = self.agent._detached_ledger()
        with lock:
            ledger["sub-0123456789ab"] = {
                "id": "sub-0123456789ab", "description": "map auth",
                "output": "Auth lives in pkg/auth.py.", "integrated": True,
                "ended_at": time.time(), "epoch": None, "consumed": False}
        with patch.object(self.agent.client, "chat", return_value=ChatResult(content="Summarized")):
            self.backend._on_detached_ended({"id": "sub-0123456789ab", "description": "map auth",
                                             "message": "Auth lives in pkg/auth.py.",
                                             "integrated": True})
            self.wait("turn_end")
            worker = self.backend._worker
            if worker and worker is not threading.current_thread():
                worker.join(5)
        self.assertTrue(any("sub-0123456789ab" in str(m.get("content") or "")
                            for m in self.agent.messages if m.get("role") == "user"),
                        "premise: the wake turn delivered the child's result")
        self.assertEqual(self.agent._detached_results(unconsumed_only=True), [])

    def test_a_reason_the_agent_adds_later_cannot_take_the_command_loop_down(self):
        from dgc import editor_protocol as ep
        self.agent._detached_jobs = {"sub-0123456789ab": {
            "cancel": threading.Event(), "description": "map auth", "agent": object()}}
        self.agent.message_detached = lambda agent_id, text: (False, "a reason added in 0.48")
        self.backend.dispatch({"type": "agent_control", "action": "message",
                               "id": "sub-0123456789ab", "text": "hi", "request_id": "m3"})
        frame = self.wait("agent_message", request_id="m3")
        self.assertFalse(frame["delivered"])
        self.assertIn(frame["reason"], ep.AGENT_MESSAGE_REASONS)


if __name__ == "__main__":
    unittest.main()

"""A Work turn on Kimi for Coding runs through Kimi Code's ACP mode (0.52.5, the maintainer's call: dgc/kimi_acp_relay.py).

`kimi -p` could take neither DGC's server for a turn nor a "no" to its own helpers, so with a Sub-agents model chosen
Kimi ran helpers of its own on its own model. Over ACP the session gets DGC's server and every tool that needs approval
asks DGC: approved as prompt mode did, except Kimi's Agent while DGC runs the helpers. Against a stand-in Kimi that
speaks the protocol as Kimi Code 0.29.1 does (tests/fake_kimi_acp.py; the shapes were read from the real one).
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dgc import kimi_acp_relay as relay_mod, subscription_bridge as bridge_mod, subscriptions
from tests.test_subscription_plugins import GMAIL, FakeAgent, HelperAgent, _task_schema

FAKE = Path(__file__).with_name("fake_kimi_acp.py")


class KimiWorld(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="dgc-kimi-"))
        self.addCleanup(shutil.rmtree, self.base, True)
        home = self.base / "home"
        (home / ".kimi").mkdir(parents=True)
        (home / ".kimi" / "credentials").write_text("{}")            # signed in (the marker only)
        self.kimi_home = home / ".kimi-code"                         # the user's own Kimi home
        (self.kimi_home / "sessions").mkdir(parents=True)
        (self.kimi_home / "credentials").mkdir()
        self.user_config = 'default_model = "kimi-code/k3"\n\n[thinking]\nenabled = true\n'
        (self.kimi_home / "config.toml").write_text(self.user_config)
        (self.kimi_home / "session_index.jsonl").write_text('{"id": "session_old"}\n')
        self.bin = self.base / "bin"
        self.bin.mkdir()
        kimi = self.bin / "kimi"
        kimi.write_text(f"#!{sys.executable}\n" + FAKE.read_text())
        kimi.chmod(0o755)
        for name, value in (("HOME", str(home)), ("PATH", f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}")):
            p = patch.dict(os.environ, {name: value})
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("KIMI_MCP_TOOL_TIMEOUT_MS", None)
        self.work = self.base / "project"
        self.work.mkdir()

    def script(self, *steps):
        (self.bin / "script.json").write_text(json.dumps(list(steps)))

    def turn(self, agent=None, *, session="", model=""):
        engine, events = subscriptions.get_engine("kimi"), []
        with bridge_mod.Bridge(agent or FakeAgent([]), "kimi") as bridge:
            result = subscriptions.run_turn(engine, "fix both bugs", self.work, cont=bool(session), session_id=session,
                                            mode="auto", model=model, env=bridge.env or None, extra_argv=bridge.argv,
                                            on_event=events.append, timeout=60)
            argv = list(bridge.argv)
        seen = json.loads((self.bin / "seen.json").read_text())
        return result, events, seen["runs"][-1], argv

    @staticmethod
    def texts(events, kind="text"):
        return "".join(e.get("text", "") for e in events if e["kind"] == kind)


class OverAcp(KimiWorld):
    def test_dgcs_helpers_run_its_own_agent_is_refused_and_the_turn_reads_as_before(self):
        self.script({"think": "Two files."}, {"say": "Handing both out. "}, {"own": "Agent", "args": {"prompt": "fix"}},
                    {"call": "task", "args": {"tasks": [{"description": "Fix calc", "prompt": "fix calc.py"},
                                                        {"description": "Fix words", "prompt": "fix words.py"}]}},
                    {"say": "Both fixed."})
        agent = HelperAgent([_task_schema(), GMAIL])
        result, events, seen, argv = self.turn(agent)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(seen["mode"], "acp")
        self.assertEqual(seen["mcp"], ["dgc"], "DGC's server, in the session Kimi opened")
        self.assertEqual(sorted(seen["tools"]), ["composio__GMAIL_FETCH_EMAILS", "task"])
        self.assertEqual([a["tool"] for a in seen["asks"]], ["Agent", "task"])
        self.assertEqual(seen["asks"][0]["answer"]["outcome"]["optionId"], "reject", "its own helper refused")
        self.assertEqual(seen["asks"][1]["answer"]["outcome"]["optionId"], "approve_once", "DGC's handler asks by DGC's rules")
        self.assertEqual(agent.calls[0][0], "task", "answered by Work's own task")
        self.assertIs(agent.calls[0][1]["background"], False)
        self.assertIn(["mode", "default"], seen["config"], "its tools that need approval ask DGC")
        self.assertIn("KIMI_MCP_TOOL_TIMEOUT_MS", seen["env"], "a helper batch may take as long as the turn")
        self.assertNotIn("--mcp", argv, "DGC's server and its token are in a private file, not on a command line")
        # Its own helper is switched off by a permission rule in a Kimi home made for the turn (2 Dec: Kimi's Agent never
        # asks), with the user's own linked in and their config copied; theirs is never written.
        self.assertNotEqual(seen["kimi_home"], str(self.kimi_home))
        self.assertIn('[permission]\nrules = [ { decision = "deny", pattern = "Agent"', seen["kimi_config"])
        self.assertTrue(seen["kimi_config"].startswith(self.user_config.rstrip("\n")), "their settings, as they are")
        self.assertEqual(seen["linked"], ["credentials", "session_index.jsonl", "sessions"])
        self.assertEqual((self.kimi_home / "config.toml").read_text(), self.user_config)
        self.assertEqual((self.kimi_home / "session_index.jsonl").read_text(),
                         '{"id": "session_old"}\n{"id": "session_new1"}\n', "what Kimi added reaches their own")
        self.assertFalse(Path(seen["kimi_home"]).exists(), "the turn's home is gone after it")
        self.assertEqual(self.texts(events), "Handing both out. Both fixed.")
        self.assertEqual(self.texts(events, "thinking"), "Two files.")
        rows = [(e["name"], e.get("id")) for e in events if e["kind"] == "tool_call"]
        self.assertEqual([name for name, _ in rows], ["Agent", "mcp__dgc__task"],
                         "a call on DGC's server under DGC's name: Work draws its own row for it")
        self.assertIn("The user rejected it.", [e.get("output") for e in events if e["kind"] == "tool_result"])
        self.assertEqual(result.get("session_id"), "session_new1")
        self.assertEqual(seen["prompt"], "fix both bugs")

    def test_same_as_main_kimi_keeps_its_own_helper_and_still_gets_dgcs_plugins(self):
        self.script({"own": "Agent"}, {"call": "composio__GMAIL_FETCH_EMAILS", "args": {"query": "is:unread"}}, {"say": "Done."})
        agent = HelperAgent([_task_schema(), GMAIL], helpers="")
        result, events, seen, argv = self.turn(agent)
        self.assertTrue(result.get("ok"), result)
        self.assertNotIn("--deny", argv)
        self.assertEqual(seen["tools"], ["composio__GMAIL_FETCH_EMAILS"])
        self.assertEqual([a["answer"]["outcome"]["optionId"] for a in seen["asks"]], ["approve_once", "approve_once"])
        self.assertNotIn("KIMI_MCP_TOOL_TIMEOUT_MS", seen["env"])
        self.assertNotIn("[permission]", seen["kimi_config"], "Same as Main: nothing switched off")

    def test_no_plugin_and_no_helper_choice_still_runs_over_acp_with_nothing_added(self):
        self.script({"own": "Agent"}, {"say": "Done."})
        result, events, seen, argv = self.turn(FakeAgent([]))
        self.assertTrue(result.get("ok"), result)
        self.assertEqual((argv, seen["mcp"], seen["mode"]), ([], [], "acp"))
        self.assertEqual(seen["asks"][0]["answer"]["outcome"]["optionId"], "approve_once", "as prompt mode approved it")

    def test_a_saved_session_is_loaded_and_its_history_is_not_this_turns_reply(self):
        self.script({"say": "Carrying on."})
        result, events, seen, _ = self.turn(session="session_known")
        self.assertEqual(seen["loaded"], "session_known")
        self.assertEqual(self.texts(events), "Carrying on.", "the replayed history is never shown as the reply")
        self.assertEqual(result.get("session_id"), "session_known")

    def test_a_session_kimi_cant_open_starts_a_new_one_and_says_so(self):
        self.script({"say": "Fresh start."})
        result, events, seen, _ = self.turn(session="session_gone")
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(result.get("session_id"), "session_new1")
        self.assertIn("starts a new one", " ".join(e.get("text", "") for e in events if e["kind"] == "status"))

    def test_a_question_for_the_user_is_closed_and_a_sign_in_problem_is_said(self):
        self.script({"question": "Which file first?"}, {"say": "I'll start with calc.py."})
        result, events, seen, _ = self.turn()
        self.assertEqual(seen["asks"][0]["answer"], {"outcome": {"outcome": "cancelled"}}, "nobody answers questions here")
        self.script({"auth": True})
        result, events, seen, _ = self.turn()
        self.assertFalse(result.get("ok"))
        self.assertIn("kimi login", json.dumps(result) + json.dumps(events))

    def test_their_own_permission_rules_are_kept_and_the_turn_says_kimi_keeps_its_helpers(self):
        (self.kimi_home / "config.toml").write_text(self.user_config + '\n[permission]\nrules = [ { decision = "allow", pattern = "Bash" } ]\n')
        self.script({"own": "Agent"}, {"say": "Done."})
        result, events, seen, _ = self.turn(HelperAgent([_task_schema()]))
        self.assertEqual(seen["kimi_config"].count("[permission]"), 1, "theirs, never a second table that would break it")
        self.assertIn("can't switch off Kimi's helpers", " ".join(e.get("text", "") for e in events if e["kind"] == "status"))

    def test_its_model_by_the_name_dgc_keeps_and_an_older_kimi_runs_in_prompt_mode(self):
        self.script({"say": "ok"})
        _, _, seen, _ = self.turn(model="kimi-for-coding")
        self.assertIn(["model", "kimi-code/kimi-for-coding"], seen["config"], "the short name DGC has saved still picks it")
        (self.bin / "no-acp").write_text("")
        result, events, seen, _ = self.turn(model="kimi-for-coding")
        self.assertEqual(seen["mode"], "prompt", "a Kimi with no ACP mode runs as before")
        self.assertEqual(self.texts(events), "answered in prompt mode")
        self.assertIn("-m", seen["argv"])


class Answers(unittest.TestCase):
    OPTIONS = [{"optionId": "approve_once", "kind": "allow_once"}, {"optionId": "approve_always", "kind": "allow_always"},
               {"optionId": "reject", "kind": "reject_once"}]

    def test_approve_refuse_close_and_plans(self):
        choose = relay_mod.choose
        tool = lambda title: {"toolCall": {"title": title}, "options": self.OPTIONS}        # noqa: E731
        self.assertEqual(choose(tool("Bash"), {"Agent"})["outcome"]["optionId"], "approve_once")
        self.assertEqual(choose(tool("Agent"), {"Agent"})["outcome"]["optionId"], "reject")
        self.assertEqual(choose(tool("Agent"), set())["outcome"]["optionId"], "approve_once")
        self.assertEqual(choose({"toolCall": {"title": "AskUserQuestion"}, "options": [{"optionId": "q1_a"}]}, set()),
                         {"outcome": {"outcome": "cancelled"}})
        plan = {"toolCall": {"title": "ExitPlanMode"}, "options": [{"optionId": "plan_approve", "kind": "allow_once"},
                                                                   {"optionId": "plan_revise", "kind": "reject_once"}]}
        self.assertEqual(choose(plan, set())["outcome"]["optionId"], "plan_approve")


if __name__ == "__main__":
    unittest.main()

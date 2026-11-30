"""DGC's plugins in Work on a subscription (pips-23): "Work on a subscription gets DGC's plugins through the same tool
bridge ChatDGC and Pips use, so @Composio works there. It's the CLI's normal, documented way of adding tools, so it
needs no warning."

A Work turn on Claude Code or Codex gets one more MCP server, dgc, beside the user's own: the plugin tools Work's own
model would be offered, served by pip_brain's ToolServer and relay; each call is answered by Work's own handler (DGC's
rules, approvals and rows), and the CLI's own row for it is left out so it shows once. The stand-in CLI
(tests/fake_subscription_cli.py) starts the relay it was given and talks MCP to it, as the real ones do.
"""
import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from dgc import subscription_bridge as bridge_mod, subscriptions
from tests.test_pip_brain import install_clis

GMAIL = {"type": "function", "function": {"name": "mcp__composio__GMAIL_FETCH_EMAILS", "description": "Fetch emails",
                                          "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}}
OWN = {"type": "function", "function": {"name": "read_file", "description": "Read a file",
                                        "parameters": {"type": "object", "properties": {}}}}


class FakeAgent:
    def __init__(self, schemas):
        self.schemas, self.calls = schemas, []

    def _tool_schemas(self):
        return self.schemas

    def _handle_call(self, call):
        self.calls.append((call.name, call.arguments))
        return "3 new emails: an invoice from Acme, a note from Asha, a receipt."

    def _safe_text(self, text):
        return text


class World(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="dgc-plugins-"))
        home = self.base / "home"
        home.mkdir()
        patcher = patch.dict(os.environ, {"HOME": str(home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.bin = install_clis(self)
        (self.bin / "script.json").write_text(json.dumps([
            {"call": "composio__GMAIL_FETCH_EMAILS", "args": {"query": "is:unread"}},
            {"say": "You have 3 new emails."}]))
        self.work = self.base / "project"
        self.work.mkdir()

    def turn(self, engine_key, agent):
        engine = subscriptions.get_engine(engine_key)
        with bridge_mod.Bridge(agent, engine_key) as bridge:
            result = subscriptions.run_turn(engine, "check my mail", self.work, env=bridge.env or None,
                                            extra_argv=bridge.argv, timeout=60)
            argv = list(bridge.argv)
        return result, argv, json.loads((self.bin / "seen.json").read_text())


class TheBridge(World):
    def test_claude_code_gets_dgcs_plugins_and_each_call_is_works_own(self):
        agent = FakeAgent([GMAIL, OWN])
        result, argv, seen = self.turn("claude", agent)
        self.assertTrue(result.get("ok"), result)
        self.assertIn("--mcp-config", argv)
        self.assertNotIn("--strict-mcp-config", seen["argv"], "added to the user's own servers, never instead of them")
        self.assertEqual(seen["servers"], ["dgc"])
        self.assertEqual(seen["tools"], ["composio__GMAIL_FETCH_EMAILS"], "plugin tools only; its own tools are its own")
        self.assertEqual(agent.calls, [("mcp__composio__GMAIL_FETCH_EMAILS", {"query": "is:unread"})])
        self.assertIn("3 new emails", seen["answers"][0]["text"])
        self.assertLess(seen["argv"].index("--mcp-config"), seen["argv"].index("--"), "its flags come before the prompt")
        self.assertEqual(seen["prompt"], "check my mail")

    def test_codex_gets_them_too(self):
        agent = FakeAgent([GMAIL])
        result, argv, seen = self.turn("codex", agent)
        self.assertTrue(result.get("ok"), result)
        self.assertIn("mcp_servers.dgc.command", seen["config"])
        self.assertEqual(seen["config"].get("mcp_servers.dgc.default_tools_approval_mode"), '"approve"',
                         "Codex itself never refuses DGC's tools (DGC asks by its own rules); default mode refused them")
        self.assertEqual(seen["tools"], ["composio__GMAIL_FETCH_EMAILS"])
        self.assertEqual(agent.calls, [("mcp__composio__GMAIL_FETCH_EMAILS", {"query": "is:unread"})])

    def test_nothing_is_added_without_a_plugin_or_for_another_cli(self):
        with bridge_mod.Bridge(FakeAgent([OWN]), "claude") as bridge:
            self.assertEqual((bridge.argv, bridge.env), ([], {}))
        with bridge_mod.Bridge(FakeAgent([GMAIL]), "qwen") as bridge:
            self.assertEqual((bridge.argv, bridge.env), ([], {}))

    def test_the_socket_is_gone_after_the_turn(self):
        with bridge_mod.Bridge(FakeAgent([GMAIL]), "claude") as bridge:
            socket_path = Path(bridge.env["DGC_PIP_MCP_SOCKET"])
            self.assertTrue(socket_path.exists())
        self.assertFalse(socket_path.exists())


def _task_schema():
    from dgc.tools import TOOL_SCHEMAS
    return next(t for t in TOOL_SCHEMAS if t["function"]["name"] == "task")


class HelperAgent(FakeAgent):
    """A Work session whose Sub-agents model is its own (or "Same as Main" when ``helpers`` is "")."""

    def __init__(self, schemas, helpers="deepseek-v4.1-flash:cloud", exposed=True):
        super().__init__(schemas)
        self.settings = {"subagent_model": helpers, "turn_budget_s": 1200}
        self.config = types.SimpleNamespace(get=lambda key, default=None: self.settings.get(key, default))
        self.exposed = exposed

    def _task_exposed(self):
        return self.exposed

    def _handle_call(self, call):
        self.calls.append((call.name, call.arguments))
        return "2 helpers finished: the routes map and the token audit."


class Helpers(World):
    """0.52.4 (the user's report, 30 Nov): Claude Code as Main, deepseek chosen for Sub-agents, and Claude Code ran seven
    helpers of its own on Opus. With a Sub-agents model of its own, the session's helpers are DGC's, on that model."""

    def script(self, *steps):
        (self.bin / "script.json").write_text(json.dumps(list(steps)))

    def test_claude_code_gets_dgcs_task_and_its_own_helpers_are_off(self):
        self.script({"call": "task", "args": {"tasks": [{"description": "Map routes", "prompt": "map them"},
                                                        {"description": "Audit tokens", "prompt": "audit"}],
                                              "background": True, "expect_minutes": 5}},
                    {"say": "Both helpers are back."})
        agent = HelperAgent([_task_schema(), GMAIL, OWN])
        result, argv, seen = self.turn("claude", agent)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(seen["tools"], ["task", "composio__GMAIL_FETCH_EMAILS"], "DGC's task, under its own name")
        flag = seen["argv"].index("--disallowedTools")
        self.assertEqual(seen["argv"][flag + 1:flag + 4], ["Agent", "Task", "Workflow"],
                         "every way Claude Code starts helpers of its own is off (Workflow too: 30 Nov live run)")
        self.assertIn("CLAUDE_CODE_DISABLE_WORKFLOWS", seen["env"])
        self.assertLess(flag, seen["argv"].index("--"), "before the prompt, so the list can't take it")
        self.assertIn("MCP_TOOL_TIMEOUT", seen["env"], "a helper batch may take as long as the turn")
        name, args = agent.calls[0]
        self.assertEqual(name, "task", "answered by Work's own task: DGC's rules, private checkouts, the Agent map")
        self.assertIs(args["background"], False, "the CLI waits for the answer, so never a background helper")
        self.assertNotIn("expect_minutes", args)
        self.assertIn("2 helpers finished", seen["answers"][0]["text"])

    def test_the_served_task_names_the_model_and_has_no_background(self):
        agent = HelperAgent([_task_schema()])
        served = bridge_mod.helper_schemas(agent, "claude")
        self.assertEqual(len(served), 1)
        function = served[0]["function"]
        self.assertNotIn("background", function["parameters"]["properties"])
        self.assertNotIn("expect_minutes", function["parameters"]["properties"])
        self.assertIn("deepseek-v4.1-flash:cloud", function["description"])
        self.assertIn("background", _task_schema()["function"]["parameters"]["properties"], "the shared one is untouched")

    def test_codex_gets_it_and_its_own_multi_agent_is_off(self):
        self.script({"call": "task", "args": {"description": "Map routes", "prompt": "map them"}}, {"say": "Done."})
        agent = HelperAgent([_task_schema()])
        result, argv, seen = self.turn("codex", agent)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(seen["tools"], ["task"])
        self.assertIn("features.multi_agent=false", argv)
        self.assertIn("mcp_servers.dgc.tool_timeout_sec=1200", argv)
        self.assertEqual(agent.calls[0][0], "task")

    def test_same_as_main_keeps_the_clis_own_helpers(self):
        agent = HelperAgent([_task_schema(), GMAIL], helpers="")
        with bridge_mod.Bridge(agent, "claude") as bridge:
            self.assertNotIn("--disallowedTools", bridge.argv)
            self.assertNotIn("MCP_TOOL_TIMEOUT", bridge.env)
            self.assertNotIn("CLAUDE_CODE_DISABLE_WORKFLOWS", bridge.env, "Same as Main: its own helpers stay")
            self.assertEqual(bridge.env.get("MCP_CONNECTION_NONBLOCKING"), "0", "it waits for DGC's server")
            self.assertFalse(bridge.helpers)
            self.assertEqual(agent._offered_tool_names, {"mcp__composio__GMAIL_FETCH_EMAILS"})
        with bridge_mod.Bridge(HelperAgent([_task_schema()], helpers=""), "claude") as bridge:
            self.assertEqual((bridge.argv, bridge.env), ([], {}), "no plugin and no helpers: nothing added")

    def test_dgc_router_counts_as_a_choice(self):
        agent = HelperAgent([_task_schema()], helpers="")
        agent.config.router_block = lambda: {"enabled": True, "systems": []}
        served = bridge_mod.helper_schemas(agent, "claude")
        self.assertEqual(len(served), 1, "the Router on: DGC's helpers, routed to the user's workers")
        self.assertIn("DGC Router", served[0]["function"]["description"])
        agent.config.router_block = lambda: {"enabled": False, "systems": []}
        self.assertEqual(bridge_mod.helper_schemas(agent, "claude"), [], "Router off and no model: the CLI's own")

    def test_no_helpers_where_a_native_main_gets_none(self):
        agent = HelperAgent([_task_schema()], exposed=False)        # plan mode, or past the depth cap
        with bridge_mod.Bridge(agent, "claude") as bridge:
            self.assertEqual((bridge.argv, bridge.env), ([], {}))
        self.assertEqual(bridge_mod.helper_schemas(HelperAgent([_task_schema()]), "qwen"), [])

    def test_the_turn_offers_exactly_what_it_serves_and_puts_the_old_set_back(self):
        agent = HelperAgent([_task_schema(), GMAIL])
        agent._offered_tool_names = {"read_file"}                   # left by an earlier native turn
        with bridge_mod.Bridge(agent, "claude"):
            self.assertEqual(agent._offered_tool_names, {"task", "mcp__composio__GMAIL_FETCH_EMAILS"})
        self.assertEqual(agent._offered_tool_names, {"read_file"})
        fresh = HelperAgent([_task_schema()])
        with bridge_mod.Bridge(fresh, "claude"):
            self.assertEqual(fresh._offered_tool_names, {"task"})
        self.assertNotIn("_offered_tool_names", fresh.__dict__)

    def test_a_helpers_work_lands_without_a_recovery_point_the_turn_never_opened(self):
        agent = HelperAgent([_task_schema()])
        agent._edit_checkpoints_required = True
        with bridge_mod.Bridge(agent, "claude"):
            self.assertIs(agent._edit_checkpoints_required, False, "integrated as a helper's own helper is")
        self.assertIs(agent._edit_checkpoints_required, True, "put back after the turn")
        plain = HelperAgent([_task_schema(), GMAIL], helpers="")
        plain._edit_checkpoints_required = True
        with bridge_mod.Bridge(plain, "claude"):
            self.assertIs(plain._edit_checkpoints_required, True, "untouched when the CLI keeps its own helpers")


class OneRowEach(unittest.TestCase):
    def test_the_clis_own_row_for_a_plugin_call_is_left_out(self):
        drawn = []
        ui = types.SimpleNamespace(tool_call=lambda name, args, cid: drawn.append(("call", name)),
                                   tool_result=lambda name, out, cid: drawn.append(("result", name)),
                                   on_text=lambda t: None, info=lambda t: None)
        relay = subscriptions._Relay(types.SimpleNamespace(), ui, subscriptions.get_engine("claude"), "m")
        relay.on_event({"kind": "tool_call", "name": "mcp__dgc__composio__GMAIL_FETCH_EMAILS", "id": "u1", "args": {}})
        relay.on_event({"kind": "tool_result", "id": "u1", "output": "3 new emails"})
        relay.on_event({"kind": "tool_call", "name": "Bash", "id": "u2", "args": {"command": "ls"}})
        self.assertEqual(drawn, [("call", "Bash")], "Work's own handler draws the plugin call's row")
        self.assertEqual(len(relay.steps), 2, "both stay in the steps DGC keeps with its answer")


if __name__ == "__main__":
    unittest.main()

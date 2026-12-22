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
        with bridge_mod.Bridge(FakeAgent([GMAIL]), "copilot") as bridge:  # no bridge for Copilot (Qwen, Kimi: 0.52.5)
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

    # 0.52.5: a skill marked to fork still ran as Claude's own helper with Agent, Task and Workflow off (measured 30 Nov,
    # Claude Code 2.1.322: "forked execution"); denied by name it is refused and the model does the work itself.
    def _skill(self, folder, name, fork=True, quoted=False):
        folder.mkdir(parents=True)
        context = ('context: "fork"\n' if quoted else "context: fork\n") if fork else ""
        (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n{context}---\nDo it.\n")

    def _skills_home(self):
        home = Path(tempfile.mkdtemp(prefix="dgc-skills-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(home, ignore_errors=True))
        skills = home / ".claude" / "skills"
        self._skill(skills / "fanout", "fanout")
        self._skill(skills / "plain", "plain", fork=False)
        self._skill(skills / "synced" / "abc" / "research", "research")
        project = home / "work" / "app"
        self._skill(project / ".claude" / "skills" / "count-lines", "count-lines", quoted=True)
        self._skill(home / "work" / ".claude" / "skills" / "review", "review")
        plugin = home / ".claude" / "plugins" / "cache" / "market" / "tools" / "1.0"
        (plugin / ".claude-plugin").mkdir(parents=True)
        (plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "tools"}))
        self._skill(plugin / "skills" / "split", "split")
        self._skill(plugin / "skills" / "tidy", "tidy", fork=False)
        (home / ".claude" / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {"tools@market": [{"scope": "user", "installPath": str(plugin)}]}}))
        return home, project

    def test_forking_skills_are_found_where_claude_code_reads_them(self):
        home, project = self._skills_home()
        self.assertEqual(bridge_mod.forking_skills(project, home),
                         ["anthropic-skills:research", "count-lines", "fanout", "review", "tools:split"],
                         "the user's, the synced ones, the project's and the folder above it, a plugin's; never a plain one")
        self.assertEqual(bridge_mod.forking_skills(None, home / "nobody"), [], "no skills folder: nothing")

    def test_claude_code_denies_each_forking_skill_by_name(self):
        home, project = self._skills_home()
        agent = HelperAgent([_task_schema()])
        agent.config.project_root = str(project)
        said = []
        agent.ui = types.SimpleNamespace(info=said.append)
        with patch.dict(os.environ, {"HOME": str(home)}):
            with bridge_mod.Bridge(agent, "claude") as bridge:
                flag = bridge.argv.index("--disallowedTools")
                self.assertEqual(bridge.argv[flag + 1:flag + 4], ["Agent", "Task", "Workflow"])
                for name in ("fanout", "count-lines", "review", "anthropic-skills:research", "tools:split"):
                    self.assertIn(f"Skill({name})", bridge.argv[flag + 1:])
                self.assertNotIn("Skill(plain)", bridge.argv)
            self.assertEqual(said, ["Off this turn: anthropic-skills:research, count-lines, fanout, review, tools:split. They "
                                    "start a helper of Claude Code's own, and helpers run on deepseek-v4.1-flash:cloud."])
            with bridge_mod.Bridge(agent, "claude") as bridge:
                self.assertIn("Skill(fanout)", bridge.argv, "still off on the next turn")
            self.assertEqual(len(said), 1, "said once a session, not every turn")
            same = HelperAgent([_task_schema(), GMAIL], helpers="")
            same.config.project_root = str(project)
            with bridge_mod.Bridge(same, "claude") as bridge:
                self.assertFalse([part for part in bridge.argv if part.startswith("Skill(")],
                                 "Same as Main: Claude Code keeps its own helpers, its skills too")

    # 0.52.5: Qwen Code as Main ignored the Sub-agents choice too (its own `agent` tool). It takes no MCP server on its
    # command line: a system settings file of DGC's, named for the turn, carries DGC's server and switches its helper off.
    def _qwen_settings(self, bridge):
        path = Path(bridge.env["QWEN_CODE_SYSTEM_SETTINGS_PATH"])
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600", "private: it names the relay's token")
        return path, json.loads(path.read_text())

    def test_qwen_code_gets_dgcs_task_and_its_own_helper_is_off(self):
        agent = HelperAgent([_task_schema(), GMAIL])
        admin = Path(tempfile.mkdtemp(prefix="dgc-qwen-admin-")) / "settings.json"
        admin.write_text(json.dumps({"mcpServers": {"company": {"command": "company-mcp"}},
                                     "tools": {"disabled": ["web_fetch"]}, "general": {"vimMode": True}}))
        self.addCleanup(lambda: __import__("shutil").rmtree(admin.parent, ignore_errors=True))
        with patch.dict(os.environ, {"QWEN_CODE_SYSTEM_SETTINGS_PATH": str(admin)}):
            with bridge_mod.Bridge(agent, "qwen") as bridge:
                self.assertTrue(bridge.helpers)
                self.assertEqual(bridge.argv, [], "nothing on its command line")
                path, settings = self._qwen_settings(bridge)
                self.assertNotEqual(path, admin, "the machine's own file is never written")
                server = settings["mcpServers"]["dgc"]
                self.assertIs(server["trust"], True, "no prompt from Qwen: DGC's handler asks, by DGC's rules")
                self.assertEqual(server["timeout"], 1200 * 1000, "a helper batch may take as long as the turn")
                self.assertTrue(set(bridge.server.env()) <= set(server["env"]), "the relay finds this turn's server")
                self.assertNotIn("QWEN_CODE_SYSTEM_SETTINGS_PATH", server["env"])
                self.assertEqual(settings["mcpServers"]["company"], {"command": "company-mcp"}, "the machine's kept")
                self.assertEqual(settings["tools"]["disabled"], ["agent", "web_fetch"], "its helper off, theirs kept")
                self.assertIs(settings["general"]["vimMode"], True)
                self.assertEqual(agent._offered_tool_names, {"task", "mcp__composio__GMAIL_FETCH_EMAILS"})
                self.assertIs(agent._edit_checkpoints_required, False)
            self.assertFalse(path.exists(), "gone after the turn")
            self.assertEqual(json.loads(admin.read_text())["tools"]["disabled"], ["web_fetch"])

    def test_qwen_same_as_main_keeps_its_own_helper_and_still_gets_dgcs_plugins(self):
        agent = HelperAgent([_task_schema(), GMAIL], helpers="")
        with patch.dict(os.environ, {"QWEN_CODE_SYSTEM_SETTINGS_PATH": str(Path(tempfile.gettempdir()) / "dgc-none.json")}):
            with bridge_mod.Bridge(agent, "qwen") as bridge:
                self.assertFalse(bridge.helpers)
                _path, settings = self._qwen_settings(bridge)
                self.assertEqual(list(settings["mcpServers"]), ["dgc"])
                self.assertNotIn("tools", settings, "Same as Main: its own helper stays")
                self.assertEqual(agent._offered_tool_names, {"mcp__composio__GMAIL_FETCH_EMAILS"})

    # 0.52.5: a brief given as fields reached Work's handler unread through the bridge, so every brief was refused
    # ("tasks[1] needs prompt"); Claude Code's (30 Nov) and Qwen Code's (1 Dec) live runs each lost a call to it.
    def test_a_brief_given_as_fields_becomes_the_helpers_prompt_as_in_a_native_turn(self):
        brief = lambda what: {"description": f"Fix {what}", "goal": f"Fix {what} so its test passes",
                              "files": [f"{what}.py"], "done_when": "its quick test passes", "returns": "the diff"}
        agent = HelperAgent([_task_schema()])
        with bridge_mod.Bridge(agent, "claude") as bridge:
            bridge.call("task", {"tasks": [brief("calc"), brief("words")]})
            bridge.call("task", {"tasks": json.dumps([brief("calc"), brief("words")])})
        for name, args in agent.calls:
            self.assertEqual(name, "task")
            self.assertIsInstance(args["tasks"], list, "a list sent as a JSON string is repaired")
            for item, what in zip(args["tasks"], ("calc", "words")):
                self.assertIn(f"Goal: Fix {what} so its test passes", item["prompt"])
                self.assertIn("Done when: its quick test passes", item["prompt"])
                self.assertNotIn("goal", item, "the record holds one brief: the prompt")
        self.assertEqual(len(agent.calls), 2)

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
        self.assertEqual(bridge_mod.helper_schemas(HelperAgent([_task_schema()]), "copilot"), [])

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

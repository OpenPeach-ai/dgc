"""DGC's plugins and helpers in Work on a subscription (pips-23; helpers 0.52.4): the tool bridge ChatDGC and Pips use.

Asked: "Work on a subscription gets DGC's plugins through the same tool bridge ChatDGC and Pips use, so @Composio works
there. It's the CLI's normal, documented way of adding tools, so it needs no warning."

A Work turn delegated to the user's own Claude Code or Codex (subscriptions.delegate_turn) gets one more MCP server,
``dgc``, beside whatever the user set up for that CLI (Claude Code's ``--mcp-config`` without ``--strict-mcp-config``;
Codex's ``-c mcp_servers.dgc.*``). It serves the plugin tools Work's own model would be offered (the ``mcp__<server>__<tool>``
tools of DGC's plugins: Composio and the rest), through pip_brain's ToolServer and relay: a private socket opened only
with a token minted for this turn. Each call is answered by Work's own ``_handle_call``, so DGC's permission rules,
approval cards, redaction and rows apply exactly as in a native turn; the CLI's own rows for these calls are left out
(subscriptions._Relay) so each call shows once. The user's own MCP servers are untouched.

Helpers (0.52.4, the user's report 30 Nov): with Claude Code as Main and deepseek chosen for Sub-agents, Claude Code ran
seven helpers of its OWN (its Agent tool) on Opus, on the user's plan; DGC's Sub-agents model was never used and its
Agent map showed none of them. So when the session has a Sub-agents model of its own (``subagent_model`` set, not "Same as
Main"), the bridge also serves DGC's ``task``, and the CLI's own helper tool is switched off for the turn (Claude Code's
``Agent``/``Task``/``Workflow`` by ``--disallowedTools``; Codex's ``spawn_agent`` by ``features.multi_agent=false``). Every helper then
runs on the chosen model, behind DGC's approval rules, in a private checkout, and shows in the Agent map, exactly as with
a native Main. The CLI waits for the call's answer, so a served ``task`` always runs in the foreground. With "Same as
Main" nothing changes: the CLI keeps its own helpers, on its own plan.
"""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
from pathlib import Path

SERVER = "dgc"
PREFIX = "mcp__"
MAX_TOOLS = 400
ENGINES = ("claude", "codex")
HELPER = "task"                                  # DGC's own helper tool, served under its own name
CLAUDE_OWN_HELPERS = ("Agent", "Task", "Workflow")  # Claude Code's helpers: Agent (Task before 2.1) and Workflow
# (2.1.3: with Agent off, a live turn fanned out through Workflow instead, on Claude: 30 Nov)
CODEX_OWN_HELPERS = "features.multi_agent=false"  # Codex's spawn_agent & co. (stable, on by default)
_MISSING = object()


def plugin_schemas(agent, schemas: list | None = None) -> list:
    """The plugin tools Work's own model would be offered, named without DGC's mcp__ prefix (the CLI adds its own)."""
    if schemas is None:
        schemas = _schemas(agent)
    out = []
    for schema in schemas or []:
        function = (schema or {}).get("function") or {}
        name = str(function.get("name") or "")
        if name.startswith(PREFIX) and len(name) > len(PREFIX):
            out.append({**schema, "function": {**function, "name": name[len(PREFIX):]}})
    return out[:MAX_TOOLS]


def helpers_model(agent) -> str:
    """Where this session's helpers run, when it chose: its Sub-agents model (own or Settings'), or "DGC Router" with the
    Router on. "" is Same as Main: the CLI keeps its own helpers."""
    try:
        model = str(agent.config.get("subagent_model", "") or "").strip()
    except Exception:                          # noqa: BLE001 - no config, no helpers
        return ""
    if model:
        return model
    try:
        from . import router
        return "DGC Router" if router.enabled(agent.config) else ""
    except Exception:                          # noqa: BLE001 - a stub config: the Router is off
        return ""


def helper_schemas(agent, engine_key: str, schemas: list | None = None) -> list:
    """DGC's ``task`` as the CLI sees it, when this session's helpers run on a model of their own; else nothing.

    Offered only where a native Main would be offered it (``_task_exposed``: not in plan mode, under the depth cap), and
    always in the foreground: the CLI waits for the call to answer, so a helper left running in the background would
    report to nobody (an Ultra batch's background default included)."""
    if engine_key not in ENGINES:
        return []
    model = helpers_model(agent)
    if not model:
        return []
    try:
        if not agent._task_exposed():
            return []
    except Exception:                          # noqa: BLE001 - can't tell, so not offered
        return []
    if schemas is None:
        schemas = _schemas(agent)
    for schema in schemas or []:
        function = (schema or {}).get("function") or {}
        if function.get("name") != HELPER:
            continue
        schema = copy.deepcopy(schema)
        function = schema["function"]
        params = function.get("parameters") if isinstance(function.get("parameters"), dict) else {}
        props = params.get("properties") if isinstance(params.get("properties"), dict) else {}
        for key in ("background", "expect_minutes"):
            props.pop(key, None)
        where = ("where DGC Router sends it (a free worker the user set up)" if model == "DGC Router"
                 else f"on {model}, the model the user chose for helpers")
        function["description"] = (str(function.get("description") or "").rstrip()
                                   + f" Every helper runs {where}, and the call returns when they have all finished.")
        return [schema]
    return []


def _schemas(agent) -> list:
    try:
        return list(agent._tool_schemas() or [])
    except Exception:                          # noqa: BLE001 - no tools, no bridge
        return []


def is_bridge_tool(name: str) -> bool:
    """A row the CLI's stream would draw for a call on DGC's server: Work's own handler draws it already."""
    name = str(name or "")
    return name.startswith(f"mcp__{SERVER}__") or name.startswith(f"{SERVER}.")


def _turn_budget_s(agent) -> int:
    try:
        return int(agent.config.get("turn_budget_s") or 0) or 1800
    except Exception:                          # noqa: BLE001
        return 1800


class Bridge:
    """``with Bridge(agent, engine_key) as bridge``: ``bridge.argv`` (flags for the CLI, before its prompt) and
    ``bridge.env`` (names the relay and the CLI read), both empty when there is nothing to serve.
    ``bridge.helpers`` says whether DGC's helpers replace the CLI's own for this turn."""

    def __init__(self, agent, engine_key: str):
        self.agent, self.engine_key = agent, engine_key
        self.server = None
        self.folder = None
        self.argv: list[str] = []
        self.env: dict[str, str] = {}
        self.calls = 0
        self.native: set[str] = set()          # served under their own names (DGC's task), not as mcp__ plugins
        self.helpers = False
        self._offered = _MISSING
        self._checkpoints_required = _MISSING

    def __enter__(self):
        if self.engine_key not in ENGINES:
            return self
        catalog = _schemas(self.agent)
        plugins = plugin_schemas(self.agent, catalog)
        helpers = helper_schemas(self.agent, self.engine_key, catalog)
        if not plugins and not helpers:
            return self
        self.native = {str(s["function"]["name"]) for s in helpers}
        self.helpers = bool(helpers)
        from .pip_brain import ToolServer, _private_write, relay_command
        self.server = ToolServer(helpers + plugins, self.call)
        relay = relay_command()
        self.env = dict(self.server.env())
        if self.engine_key == "claude":
            # Claude Code waits for DGC's server before it starts, even when the environment says not to (a DGC started
            # from a Claude Code terminal inherits MCP_CONNECTION_NONBLOCKING=true; the turn then began without these
            # tools and the model said it had no helper tool: 30 Nov).
            self.env["MCP_CONNECTION_NONBLOCKING"] = "0"
        budget = _turn_budget_s(self.agent)
        if self.engine_key == "claude":
            self.folder = Path(tempfile.mkdtemp(prefix="dgc-plugins-"))
            config = self.folder / "mcp.json"
            _private_write(config, json.dumps({"mcpServers": {SERVER: {
                "type": "stdio", "command": relay[0], "args": relay[1:], "env": self.env}}}))
            # Added to the user's own servers (no --strict-mcp-config); its tools need no prompt from Claude Code,
            # because DGC's handler asks the user itself, by DGC's rules.
            self.argv = ["--mcp-config", str(config), "--allowedTools", f"mcp__{SERVER}"]
            if self.helpers:
                # Its own helpers off, so every helper is DGC's, on the chosen model; and a helper batch may take as
                # long as the turn itself before its call answers.
                self.argv += ["--disallowedTools", *CLAUDE_OWN_HELPERS]
                self.env["CLAUDE_CODE_DISABLE_WORKFLOWS"] = "1"
                self.env["MCP_TOOL_TIMEOUT"] = str(budget * 1000)
        else:
            toml = json.dumps                     # a JSON string or array is TOML too (pip_brain.codex_argv)
            # Its calls on DGC's server need no approval from Codex, as Claude Code's --allowedTools says for it: DGC's
            # handler asks the user itself, by DGC's rules. Without it, Codex in default mode (approvals "never")
            # refused every DGC tool: "rejected because it requires approval" (live check, 30 Nov), as a Pip's run says.
            self.argv = ["-c", f"mcp_servers.{SERVER}.command=" + toml(relay[0]),
                         "-c", f"mcp_servers.{SERVER}.args=" + toml(relay[1:]),
                         "-c", f"mcp_servers.{SERVER}.env_vars=" + toml(sorted(self.env)),
                         "-c", f'mcp_servers.{SERVER}.default_tools_approval_mode="approve"']
            if self.helpers:
                self.argv += ["-c", f"mcp_servers.{SERVER}.tool_timeout_sec={budget}", "-c", CODEX_OWN_HELPERS]
        # What this turn offers, so Work's handler refuses anything else (the twin of a native request's
        # _offered_tool_names; a stale set from an earlier native turn would refuse these tools).
        offered = set(self.native) | {PREFIX + str(s["function"]["name"]) for s in plugins}
        self._offered = self.agent.__dict__.get("_offered_tool_names", _MISSING)
        self.agent._offered_tool_names = offered
        if self.helpers:
            # A turn handed to the CLI keeps no recovery point of DGC's (the CLI's own edits have none either), so a
            # helper's work lands as the CLI's own does, listed in the session's changes: integrated without one, as a
            # helper's own helper is (agent._finalize_subagent). Recording it needed a point this turn never opened: both
            # helpers of the 30 Nov live run finished and neither landed ("could not capture rewind checkpoint").
            self._checkpoints_required = self.agent.__dict__.get("_edit_checkpoints_required", _MISSING)
            self.agent._edit_checkpoints_required = False
        return self

    def call(self, tool: str, arguments: dict) -> dict:
        """A call the CLI made on DGC's server: Work's own handler answers it, by its own rules."""
        from .llm import ToolCall
        self.calls += 1
        agent = self.agent
        arguments = dict(arguments or {})
        if tool in self.native:
            name = str(tool)
            if name == HELPER:
                # The CLI is waiting for this answer: never a background helper (an Ultra batch defaults to one).
                arguments.pop("expect_minutes", None)
                arguments["background"] = False
        else:
            name = PREFIX + str(tool)
        try:
            out = agent._handle_call(ToolCall(id=f"{'helper' if name == HELPER else 'plugin'}_{self.calls}",
                                              name=name, arguments=arguments))
        except Exception as error:             # noqa: BLE001 - a failing tool is an answer, as natively
            out = f"error: {type(error).__name__}: {error}"
        text = agent._safe_text(str(out)) if hasattr(agent, "_safe_text") else str(out)
        return {"text": text, "images": [], "error": text.startswith("error")}

    def __exit__(self, *exc):
        if self.server is not None:              # only then did __enter__ set the turn's offered tools: put them back
            for name, saved in (("_offered_tool_names", self._offered),
                                ("_edit_checkpoints_required", self._checkpoints_required)):
                if saved is _MISSING:
                    if name == "_offered_tool_names" or self.helpers:
                        self.agent.__dict__.pop(name, None)
                else:
                    setattr(self.agent, name, saved)
            self.server.close()
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
        return False

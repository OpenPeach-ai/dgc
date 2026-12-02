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

0.52.5: Qwen Code too (its own helper tool `agent` left unregistered; DGC's server named through a system settings file
of DGC's for the turn), skills marked to fork denied by name for Claude Code, and a task call through the bridge read as
a native turn reads it (a brief as fields made the helper's prompt). Kimi Code too, over its ACP mode
(kimi_acp_relay: DGC's server in the session, its own Agent denied by a rule in a Kimi home made for the turn). Copilot
keeps its own.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

SERVER = "dgc"
PREFIX = "mcp__"
MAX_TOOLS = 400
ENGINES = ("claude", "codex", "qwen", "kimi")
HELPER = "task"                                  # DGC's own helper tool, served under its own name
CLAUDE_OWN_HELPERS = ("Agent", "Task", "Workflow")  # Claude Code's helpers: Agent (Task before 2.1) and Workflow
# (2.1.3: with Agent off, a live turn fanned out through Workflow instead, on Claude: 30 Nov)
CODEX_OWN_HELPERS = "features.multi_agent=false"  # Codex's spawn_agent & co. (stable, on by default)
QWEN_OWN_HELPERS = ("agent",)                    # Qwen Code's helper tool (core tool-names AGENT), 0.52.5
KIMI_OWN_HELPERS = "Agent"                       # Kimi Code's helper tool, denied by a permission rule (kimi_acp_relay)
# Qwen Code reads its system settings from here unless QWEN_CODE_SYSTEM_SETTINGS_PATH names another file (its docs).
QWEN_SYSTEM_SETTINGS = {"darwin": "/Library/Application Support/QwenCode/settings.json",
                        "win32": r"C:\ProgramData\qwen-code\settings.json"}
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


def _front_matter(path: Path) -> dict:
    """A SKILL.md's simple `key: value` front matter (only what deciding a fork needs)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read(8192)
    except OSError:
        return {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out = {}
    for line in lines[1:80]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and key and not key.startswith((" ", "\t")):
            out[key.strip()] = value.strip().strip("\"'")
    return out


def _skills_in(folder: Path, prefix: str = "") -> list[str]:
    names = []
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return names
    for entry in entries:
        meta = _front_matter(entry / "SKILL.md")
        if meta.get("context", "").lower() == "fork":
            name = meta.get("name") or entry.name
            names.append(f"{prefix}:{name}" if prefix else name)
    return names


def forking_skills(project_root=None, home=None) -> list[str]:
    """The skills Claude Code would run as helpers of its own, by the name its Skill tool takes them by: a SKILL.md with
    `context: fork`, in the user's skills (~/.claude/skills, and the ones synced from claude.ai as anthropic-skills:),
    the project's (.claude/skills in the folder and each one above it) and installed plugins' (plugin:skill).

    Measured 30 Nov (Claude Code 2.1.322): with its Agent, Task and Workflow tools off, such a skill still ran as a helper
    on Claude ("forked execution"); denied by name (Skill(<name>)) it is refused, and the model does the work itself."""
    if home:
        home = Path(home)
        claude = home / ".claude"
    else:
        home = Path.home()
        claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")   # where Claude Code keeps its own
    names = _skills_in(claude / "skills")
    synced = claude / "skills" / "synced"
    try:
        for bundle in sorted(synced.iterdir()):
            names += _skills_in(bundle, "anthropic-skills")
    except OSError:
        pass
    if project_root:
        folder = Path(project_root).resolve()
        for at in (folder, *folder.parents):
            if at == home or at == home.parent:
                break
            names += _skills_in(at / ".claude" / "skills")
    try:
        installed = json.loads((claude / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
        plugins = installed.get("plugins", {}) if isinstance(installed, dict) else {}
    except (OSError, ValueError):
        plugins = {}
    for key, copies in sorted(plugins.items()):
        for copy_ in copies if isinstance(copies, list) else []:
            where = str((copy_ or {}).get("installPath") or "") if isinstance(copy_, dict) else ""
            root = Path(where)
            if not where or not root.is_dir():
                continue
            try:
                name = json.loads((root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")).get("name")
            except (OSError, ValueError, AttributeError):
                name = None
            names += _skills_in(root / "skills", str(name or key.split("@")[0]))
    return sorted(set(names))


def _qwen_system_settings() -> dict:
    """The machine's own Qwen Code system settings (the file its environment names, else its usual place), so DGC's
    file for a turn keeps them; {} when there are none or they can't be read."""
    path = os.environ.get("QWEN_CODE_SYSTEM_SETTINGS_PATH") or QWEN_SYSTEM_SETTINGS.get(sys.platform,
                                                                                   "/etc/qwen-code/settings.json")
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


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
                # A skill marked to fork runs as a helper of Claude's own through its Skill tool, past the three above
                # (measured 30 Nov): each one found is denied by name, so the model does that work itself or hands it
                # to DGC's helpers.
                project = getattr(getattr(self.agent, "config", None), "project_root", None)
                skills = forking_skills(project)
                forks = [f"Skill({name})" for name in skills]
                self.argv += ["--disallowedTools", *CLAUDE_OWN_HELPERS, *forks]
                if skills and self.agent.__dict__.get("_forking_skills_said") != skills:
                    # Said in the chat once a session (again if the list changes), so a refused skill reads as a
                    # choice and not a fault (the live run's reply asked the user to "allow its permission rule").
                    self.agent.__dict__["_forking_skills_said"] = skills
                    info = getattr(getattr(self.agent, "ui", None), "info", None)
                    if callable(info):
                        model = helpers_model(self.agent)
                        where = "where DGC Router sends them" if model == "DGC Router" else f"on {model}"
                        info(f"Off this turn: {', '.join(skills)}. "
                             f"{'They start' if len(skills) > 1 else 'It starts'} a helper of Claude Code's own, "
                             f"and helpers run {where}.")
                self.env["CLAUDE_CODE_DISABLE_WORKFLOWS"] = "1"
                self.env["MCP_TOOL_TIMEOUT"] = str(budget * 1000)
        elif self.engine_key == "qwen":
            # Qwen Code takes no MCP server on its command line. Its system settings file is read over the user's and
            # the project's settings, and a file of DGC's own is named for this turn (QWEN_CODE_SYSTEM_SETTINGS_PATH):
            # the machine's own system settings, plus DGC's server (trusted: DGC's handler asks the user itself) and,
            # with DGC's helpers, Qwen's own helper tool left unregistered (tools.disabled). Qwen adds a file's MCP
            # servers to the user's own (shallow merge) and its disabled tools to theirs (union), so the user's setup
            # is kept, and nothing of theirs is written.
            self.folder = Path(tempfile.mkdtemp(prefix="dgc-plugins-"))
            settings = _qwen_system_settings()
            servers = dict(settings.get("mcpServers") or {}) if isinstance(settings.get("mcpServers"), dict) else {}
            servers[SERVER] = {"command": relay[0], "args": relay[1:], "env": dict(self.env), "trust": True,
                               "timeout": budget * 1000}
            settings["mcpServers"] = servers
            if self.helpers:
                tools = dict(settings.get("tools") or {}) if isinstance(settings.get("tools"), dict) else {}
                had = tools.get("disabled") if isinstance(tools.get("disabled"), list) else []
                tools["disabled"] = sorted({str(name) for name in had} | set(QWEN_OWN_HELPERS))
                settings["tools"] = tools
            config = self.folder / "settings.json"
            _private_write(config, json.dumps(settings))
            self.env["QWEN_CODE_SYSTEM_SETTINGS_PATH"] = str(config)
        elif self.engine_key == "kimi":
            # Kimi Code over ACP (kimi_acp_relay, 0.52.5): DGC's server goes in the session the relay opens (session/new
            # mcpServers, from a private file), its calls on it are named as DGC's (--served), and with DGC's helpers its
            # own Agent is refused when it asks to run; a helper batch may take as long as the turn (its MCP timeout).
            self.folder = Path(tempfile.mkdtemp(prefix="dgc-plugins-"))
            config = self.folder / "mcp.json"
            _private_write(config, json.dumps([{"name": SERVER, "command": relay[0], "args": relay[1:],
                                                "env": [{"name": k, "value": v} for k, v in sorted(self.env.items())]}]))
            served = sorted(self.native | {str(s["function"]["name"]) for s in plugins})
            self.argv = ["--mcp-file", str(config), "--served", ",".join(served)]
            if self.helpers:
                self.argv += ["--deny", KIMI_OWN_HELPERS]
                self.env["KIMI_MCP_TOOL_TIMEOUT_MS"] = str(budget * 1000)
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
        call = ToolCall(id=f"{'helper' if name == HELPER else 'plugin'}_{self.calls}", name=name, arguments=arguments)
        if name == HELPER:
            # What a native turn does to a task call as it arrives (agent's loop), so a CLI's call reads the same: a
            # tasks list sent as a JSON string repaired, a brief given as fields (goal, done_when, returns) made the
            # helper's prompt, and where each helper runs noted (its own model or connection, by the model's words).
            # Without it every brief was refused ("tasks[1] needs prompt"): Claude Code's and Qwen Code's live runs
            # each lost a call to it (30 Nov, 1 Dec).
            from .agent import _compose_task_briefs, _repair_task_batches
            _repair_task_batches([call])
            _compose_task_briefs([call])
            note = getattr(agent, "_note_router_hints", None)
            if callable(note):
                note([call])
        try:
            out = agent._handle_call(call)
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

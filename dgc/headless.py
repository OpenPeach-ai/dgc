"""Headless JSON backend — `dgc serve`.

A second AgentUI (see ui.py): it serializes the agent's callbacks to NDJSON on stdout and
drives the agent from JSON commands on stdin. stdout carries protocol lines ONLY; anything
human goes to stderr. This is the layer the VS Code / Cursor extension talks to, and the
substrate the ACP adapter will reframe (Phase 4).
"""
from __future__ import annotations

import copy
import io
import itertools
import json
import math
import re
import sys
import signal
import sqlite3
import threading
import os
import queue
import time
import traceback
import urllib.parse
from contextlib import nullcontext
from pathlib import Path

from . import __version__
from . import sessions as sessions_mod
from .chatdgc.window import WINDOWS as CHATDGC_WINDOWS
from .agent import Agent, interaction_cancel, interaction_offers_always
from .attachments import (MAX_EDITOR_IMAGE_TOTAL_BYTES, editor_image_mentions,
                          read_spooled_images, spool_root, validate_image_data_uris)
from .editor_context import _editor_context_json, _format_editor_context, _strip_editor_context
from .commands import (
    custom_command_names, discover_commands, editor_command_metadata, render_command,
)
from .dev_mode import delegated
from .config import (MAX_PARALLEL_TASKS, SEARCH_KEY_PROVIDERS, SEARCH_KEYS, SEARCH_PROVIDERS, Config, mcp_url_has_credentials,
                     search_key_name, search_settings)
from .editor_protocol import (MAX_COMMAND_BYTES, MAX_EVENT_BYTES, MAX_SAFE_INTEGER, PROTOCOL_VERSION,
                              command_error, event_error)
from .permissions import NO_ALWAYS_TOOLS, Rule, rule_for
from .mcp_config import validate_mcp_spec as _mcp_spec, public_mcp_spec
from .protocol import Emitter, PendingRequests, strict_json_loads
from .history_stream import HistoryEmitter
from . import shown_files
from . import prompt_images
from . import reasoning as reasoning_mod
from .redaction import redact_value, secret_values
from .model_discovery import embedding_only
from .hooks import hook_catalog
from .skills import discover_skills, normalize_skill_name, skill_catalog
from .tools import TOOL_SCHEMAS
from .subagents import task_batch_child_id, task_batch_items, task_batch_outputs
from .ui import (activity_verb, arg_summary, edit_preview, shown_output, split_diff,
                 tool_output_is_error)

_PLAN_MODES = ("auto", "acceptEdits", "default")
_MAX_QUEUED_TURNS = 32
_MAX_QUEUED_TURN_BYTES = 16 * 1024 * 1024
_MAX_PROMPT_CHARS = 1_000_000
# A message the user sends to one background sub-agent. Agent.steer is the authority and refuses
# past _MAX_STEER_CHARS (agent.py:164) anyway; this is the same number, checked here so a 4 MiB
# frame never reaches a redaction pass on the thread that reads stdin. The two must stay equal or
# the wire accepts a message the child silently drops -- tests/test_protocol_v14.py asserts it.
_MAX_AGENT_MESSAGE_CHARS = 64_000
# The wire enum is closed (editor_protocol.AGENT_MESSAGE_REASONS); Agent.message_detached's reason
# vocabulary is not. This map is total by way of .get(..., "unknown") at the call site, because
# Emitter.emit RAISES on an undeclared enum value (dgc/protocol.py:41) from inside the command
# loop -- so a reason added later would not spoil one event, it would throw where cancel lives.
# "unavailable" (a handle with no steerable child) is reported as "unknown": from the user's side
# it is indistinguishable from there being no such sub-agent.
_AGENT_MESSAGE_WIRE_REASON = {
    "unknown": "unknown", "unavailable": "unknown", "starting": "starting",
    "finished": "finished", "stopping": "stopping", "queue_full": "queue_full"}
_MAX_MCP_ARGUMENT_BYTES = 1024 * 1024
_MAX_PIPS_REQUEST_BYTES = 32768
# Pip controls waiting for the one worker that runs them. The editor keeps up to 64 in flight itself (pipsView.ts; its
# page 48), and opening a Pip's chat sends about 15 at once while the 4-second refresh adds six more: at 16 those
# came back "busy" in normal use (release check, 2026-11-03). Each runs in milliseconds; a client that floods past
# this is still told to wait.
_MAX_PIPS_PENDING = 64


# Fields that carry bytes as base64 -- the voice's speech, a Pip computer's screen, an image a tool viewed (a data URI,
# in a step or fetched later): redacting them as text corrupts them -- a run like "akIa" followed by 12 letters, which
# a megabyte of base64 holds about once, matches the AWS key pattern (it is case-insensitive) and becomes [REDACTED]
# -- and can't hide anything, since they are bytes, not words. Only a value that is base64 (or an image's base64 data
# URI) and nothing else, or a list of nothing but those, is passed as it is; anything else in the field is redacted
# like every other field.
_BINARY_EVENT_FIELDS = {"voice_audio": ("audio",), "pip_desktop_data": ("data",), "tool_images": ("images",),
                        "image": ("image",), "dgc_browser_screen_data": ("data",)}
_BASE64 = re.compile(r"(?:data:image/[A-Za-z0-9.+-]+;base64,)?[A-Za-z0-9+/]*={0,2}\Z")


def _only_bytes(value) -> bool:
    if isinstance(value, str):
        return bool(_BASE64.match(value))
    return isinstance(value, list) and all(isinstance(item, str) and _BASE64.match(item) for item in value)


def _catalog_names(event: dict) -> list[str]:
    """The model names a host listed, in an event that carries its list: Work's models and models_at, and the Pips list
    (pips_result for list_pip_models). Each list was already checked against the key sent to its host."""
    kind = event.get("type")
    if kind in ("models", "models_at") and isinstance(event.get("ids"), list):
        return [name for name in event["ids"] if isinstance(name, str)]
    result = event.get("result")
    if kind == "pips_result" and event.get("command") == "list_pip_models" and isinstance(result, dict) \
            and isinstance(result.get("models"), list):
        return [row.get("id") for row in result["models"] if isinstance(row, dict) and isinstance(row.get("id"), str)]
    return []


def sanitize_event(event: dict, secrets) -> dict:
    """An event as it may go on the wire: every string redacted, but for its own base64 bytes, and never a model name
    its host listed (catalog_secrets: live test 14 Nov, a saved key holding a model's name hid it as "[REDACTED]")."""
    names = _catalog_names(event)
    if names:
        from .redaction import catalog_secrets
        secrets = catalog_secrets(secrets, names)
    binary = {key: event[key] for key in _BINARY_EVENT_FIELDS.get(event.get("type"), ())
              if _only_bytes(event.get(key))}
    # A streamed tab's picture (use_dgc_browser_view, Pips API 107: a Pip's tab, or your own where there is no screen)
    # is bytes too, inside the result: up to thirty a second, each would otherwise be a broken picture now and then.
    picture = None
    result = event.get("result")
    if event.get("type") == "pips_result" and event.get("command") == "use_dgc_browser_view" and isinstance(result, dict) \
            and _only_bytes(result.get("image")) and str(result.get("image")).startswith("data:image/jpeg;base64,"):
        picture = result["image"]
        event = {**event, "result": {key: value for key, value in result.items() if key != "image"}}
    out = redact_value({key: value for key, value in event.items() if key not in binary}, secrets)
    out.update(binary)
    if picture is not None and isinstance(out.get("result"), dict):
        out["result"]["image"] = picture
    return out


def _delegated_engine(config) -> str:
    """The engine a Work turn is handed to whole (dev_mode.delegated), for a config with or without ``get``."""
    if config is None:
        return ""
    if not callable(getattr(config, "get", None)):
        data = dict(getattr(config, "data", {}) or {})
        config = type("_Settings", (), {"get": staticmethod(data.get)})()
    return delegated(config)


def dev_subscription_capability(config) -> dict:
    """ready.capabilities.dev_subscription_tools: set_config takes "Work on a subscription uses DGC's tools"
    (`dev_subscription_tools`, Settings > Dev Mode); the switch as this chat opened (`set`), whether it is in force
    (`on`: with Dev Mode); and the CLIs it applies to. It rides here, never as a new field of a released event."""
    from .dev_mode import SUBSCRIPTION_TOOLS_ENGINES, on
    get = getattr(config, "get", None)
    switch = bool(callable(get) and get("dev_subscription_tools", False) is True)
    return {"version": 1, "set": switch, "on": bool(switch and on(config)), "engines": list(SUBSCRIPTION_TOOLS_ENGINES)}


def dev_mode_limits() -> list[dict]:
    """Dev Mode's table as Settings shows it: each capacity limit's name, label, default, ceiling and cost line."""
    from .dev_mode import LIMITS
    return [{"name": l.name, "label": l.label, "default": l.default, "ceiling": l.ceiling, "cost": l.cost} for l in LIMITS]


def _bounded_pips_command(cmd):
    """Bound and detach editor data before handing it to an asynchronous worker."""
    from .workspace_registry import RegistryError
    request = cmd["request"] if cmd["type"] == "pips_control" else cmd
    bulk = {}
    if cmd["type"] == "pips_control" and isinstance(request, dict):
        # A message's images and files, or a file added to a Pip's computer, ride outside the
        # 32 KiB budget, bounded on their own (2 MB of data); every other field keeps the budget.
        from .pip_computer_files import bound_bulk
        request, bulk = bound_bulk(request.get("type"), request)
    pending, count, chars = [(request, 0)], 0, 0
    # A message to a Pip can be up to 256 KB (Limits for everyone, Pips API 79): as large as the Pips handler's own
    # request limit (pips.CHAT_REQUEST_BYTES). Every other request keeps the 32 KiB budget.
    limit = _MAX_PIPS_REQUEST_BYTES
    if cmd["type"] == "pips_control" and isinstance(request, dict) and request.get("type") in ("send_pip_message",
                                                                                            "answer_pip_questions"):
        from .pips import CHAT_REQUEST_BYTES
        limit = CHAT_REQUEST_BYTES
    too_big = None
    # A team's file (pips-12) or what a Grok bot wrote (pips-18) arrives as one string; its quotes and line ends are
    # escaped on the way, up to twice its size. The file's own checks (pip_share.parse_team, parse_grok) keep its limit.
    if cmd["type"] == "pips_control" and isinstance(request, dict) and request.get("type") == "import_pip_team":
        from .pip_share import MAX_TEAM_BYTES
        limit, too_big = 2 * MAX_TEAM_BYTES + 4096, f"A team file must fit within {MAX_TEAM_BYTES // 1024} KiB."
    if cmd["type"] == "pips_control" and isinstance(request, dict) and request.get("type") == "import_pip_source":
        from .pip_import_sources import MAX_ANSWER
        limit, too_big = 2 * MAX_ANSWER + 4096, f"What a Grok bot wrote must fit within {MAX_ANSWER // 1024} KiB."
    too_big = too_big or ("Pips requests must fit within 32 KiB." if limit == _MAX_PIPS_REQUEST_BYTES else
                          f"A message to a Pip must fit within {limit // (1024 * 1024)} MiB with what it carries.")
    # An app's tools (register_app, update_app: Pips API 61) are schemas: the SDKs' own bounds, 2,048 values and 12 levels.
    tools = cmd["type"] == "pips_control" and isinstance(request, dict) and request.get("type") in (
        "register_app", "update_app", "ensure_pip_template", "prune_pip_templates")   # a Pip template (API 64) too
    most, deepest = (2048, 12) if tools else (256, 8)
    while pending:
        value, depth = pending.pop()
        count += 1
        if count > most or depth > deepest:
            raise RegistryError("invalid_request", "Pips requests must be small, shallow JSON objects.")
        if isinstance(value, str):
            chars += len(value)
            if chars > limit:
                raise RegistryError("invalid_request", too_big)
        elif isinstance(value, dict):
            if len(value) > (128 if tools else 64) or any(not isinstance(key, str) for key in value):
                raise RegistryError("invalid_request", "Pips request objects contain unsupported fields.")
            pending.extend((item, depth + 1) for pair in value.items() for item in pair)
        elif isinstance(value, list):
            if len(value) > (256 if tools else 64):
                raise RegistryError("invalid_request", "Pips request lists are too large.")
            pending.extend((item, depth + 1) for item in value)
        elif type(value) in (int, float):
            if not -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER or (type(value) is float and not math.isfinite(value)):
                raise RegistryError("invalid_request", "Pips request numbers must be finite safe numbers.")
        elif value is not None and type(value) is not bool:
            raise RegistryError("invalid_request", "Pips requests must contain only JSON data.")
    try:
        chunks, length = [], 0
        for chunk in json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), allow_nan=False).iterencode(request):
            length += len(chunk.encode("utf-8"))
            if length > limit:
                raise RegistryError("invalid_request", too_big)
            chunks.append(chunk)
        detached = json.loads("".join(chunks))
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, RegistryError):
            raise
        raise RegistryError("invalid_request", "Pips requests must contain valid bounded JSON.") from exc
    if cmd["type"] == "pips_control":
        if not isinstance(detached.get("type"), str):
            raise RegistryError("invalid_request", "The Pip control type must be text.")
        request_id = detached.get("request_id")
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
            raise RegistryError("invalid_request", "Pip request_id must contain 1-128 characters.")
        detached.update(bulk)
        return {"type": "pips_control", "request": detached}
    return detached


def _wake_reached_the_model(agent, prompt: str) -> bool:
    """Did a wake turn's prompt reach the conversation? A turn refused before it starts (another
    process holds the session) never appends it, and its child's result is then still unread."""
    for message in reversed(list(getattr(agent, "messages", None) or [])[-50:]):
        if (isinstance(message, dict) and message.get("role") == "user"
                and prompt in str(message.get("content") or "")):
            return True
    return False


def _note_agent_wake_delivered(agent, notice: dict, prompt: str) -> None:
    """The editor's wake turn handed the model a child's result: it is read now, once the prompt
    really reached the conversation (Agent._note_subtasks_delivered says why it matters)."""
    mark = getattr(agent, "_consume_detached_results", None)
    identity = str((notice or {}).get("id") or "")
    if identity and callable(mark) and _wake_reached_the_model(agent, prompt):
        mark([identity])


def _agent_wake_prompt(notice: dict) -> str:
    """The user-role payload of a wake turn: the child's handoff as data, not instructions. Written
    (and read back for a reopened chat's lines) by dgc/agent_reports.py."""
    from .agent_reports import wake_prompt
    return wake_prompt(notice)


_MAX_MCP_LIST_BYTES = 1024 * 1024
_MAX_MCP_LIST_LIMIT = 100
_MAX_MCP_SERVERS = 64
# Settings that only shape the next request, so changing them mid-turn cannot disturb the one in
# flight. Anything that moves the execution route -- provider, model, sandbox, delegation -- is
# deliberately absent and still waits for the turn to end. The sub-agent route is the exception
# that proves it: it is read only when a sub-agent starts, and a running one keeps the client it
# started with, so a new sub-agent model (as a new main model) applies from the next one on.
_LIVE_SAFE_CONFIG_KEYS = frozenset({
    "artifact_bind", "artifact_hostname",   # read at the next page DGC serves
    "context_size", "subagent_context_size", "subagent_thinking", "show_reasoning", "preserve_thinking", "suggest",
    "plan_artifact",
    "subagent_model", "subagent_base_url", "subagent_api_mode", "subagent_api_key",
    "subagent_fallback_model", "subagent_fallback_base_url", "subagent_fallback_api_mode", "subagent_fallback_api_key",
    "artifact_autostart", "artifact_in_plan", "notes", "notes_max_rows", "compact_threshold",
    "capability_cache_ttl_s", "search_provider", "search_url", "search_api_key",
    "search_api_key_brave", "search_api_key_tavily", "search_api_key_ollama",
    "chatdgc_about", "chatdgc_style", "chatdgc_personality", "chatdgc_window", "memory", "chatdgc_web",
    "chatdgc_followups", "pips_model", "monitor_wake", "monitor_wake_delay_s", "monitor_wake_cooldown_s",
    "monitor_max_consecutive_wakes", "turn_token_budget",
    "thinking_inline", "thinking_inline_max_chars",
    # Both shape only the next request (an Anthropic cache marker's ttl; Ollama's keep_alive).
    "prompt_cache_ttl", "ollama_keep_alive",
    # How long the next request waits for its first word and between words (a request in flight keeps its own).
    "model_first_token_timeout_s", "model_idle_timeout_s",
    # Same dial as the composer: the in-flight generation keeps its budget; the next model
    # round in this turn (or the next prompt) uses the new level.
    "thinking", "subscription_effort",
})
# Commands that only read state. Every other command is the user doing something, so a monitor
# wake-up waits one wake delay after it -- and never starts while the command is being handled.
_WAKE_NEUTRAL_COMMANDS = frozenset({
    "get_chat_changes", "get_chat_change", "get_workspace_changes", "get_workspace_change",
    "list_models", "list_models_at", "model_window_at", "list_mcp_tools", "list_skills", "get_skill", "list_docs", "get_doc",
    "list_mcp_servers", "list_permissions", "get_memory", "list_hooks", "get_goal", "get_plan",
    "get_recall", "list_sessions", "list_checkpoints", "rewind_preview", "list_retained_tasks", "list_artifacts",
    "artifact_list", "artifact_get", "mods_list", "list_session_attachments", "get_session_attachment",
    # DGC Router: reading it, testing a system or looking on the network is not the person acting on the chat.
    "router_status", "router_probe", "router_find", "router_suggest",
    # Image generators: reading them, or the Library of images DGC made.
    "images_list", "images_library",
    # Video jobs: reading them, or the Library's videos (a Stop is the person acting, so it isn't here).
    "videos_jobs", "videos_library",
    # The Library's favorites, read (a star set or taken off is the person acting, so favorites_set isn't here).
    "favorites_list",
    # A client saying it shows the card for the mods DGC writes: nothing changes but what it is sent.
    "watch_mod_offers",
    # The person saved a file in the editor: a fact for the command watch, not the person acting on the chat.
    "user_saved",
    "get_config", "status", "get_history", "get_outline", "list_monitors", "stop_monitor", "list_mcp_context",
    "list_agents", "get_image", "list_troupes", "stop_troupe", "get_agents_model",
    # Save to Library on a picture: keeps into DGC's own Library, never the chat.
    "library_picture",
    # The window a vLLM, SGLang or llama.cpp server was started with: asked once, then sent as it changes.
    "server_window",
    # Pip reports: a client asking for them, or dismissing a card, is not a user acting on the chat.
    "watch_pip_reports", "pip_report_dismiss",
    # Which of this chat's Pips are running: asked once, then sent as it changes.
    "watch_pip_runs",
    # A client saying it draws finished agents' reports: nothing changes but what it is sent.
    "watch_agent_reports",
    # ...or a helper's runs (Continued, the box that continues it): the same.
    "watch_agent_runs",
    # The Edited card's files: asked once, then sent before each turn_end.
    "watch_turn_files",
    # A client saying it draws plugins' cards (MCP Apps): nothing changes but what it is sent.
    "watch_mcp_apps",
    # A client saying it shows a session another process has open read-only: nothing changes but what it is sent.
    "watch_session_owner",
    # Ask DGC to fix: reading a chat's fixes or one file a fix changed.
    "list_pip_fixes", "get_pip_fix_change",
    # The Agent map's task list reads like the monitors list beside it, and its Stop is stop_monitor's.
    "list_background_shells", "stop_background_shell", "get_background_output",
    # A liveness ping is the editor breathing, not the user acting. Left out of this set, every
    # ping ran the suppression pair around itself: _suppress_wakes(True) cancels any pending wake
    # timer, and the matching False tells the monitor policy a user command just landed. With a
    # ping a minute that restarts the delay a minute, so any monitor_wake_delay_s at or above the
    # ping interval -- the setting allows up to 300 -- can never elapse, and background monitors
    # stop waking entirely for that user. It also costs a pointless cancel/rearm every minute at
    # the default of 2. `editor_state` is the same thing at 20s, where the threshold is lower still.
    "ping", "editor_state",
})
_WAKE_YIELD_TIMEOUT = 10.0
# A troupe's snapshot as the editor protocol declares it (troupe_started/progress/finished, troupes).
_TROUPE_WIRE_FIELDS = ("run_id", "title", "state", "reason", "stages", "agents_planned", "reused", "journal")
_NEW_SESSION_CANCEL_TIMEOUT = 20.0      # a cancelled turn unwinds in well under this
# A new_session whose request id starts with this retires the chat for good: the editor sends it when
# the tab of a shared process's first chat closes (editors/vscode/src/backend.ts close()).
RETIRE_REQUEST_PREFIX = "retire-"
_MCP_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
# The Pips control contract this backend speaks: the ready handshake and every pips_status say it.
# API 49 (additive, nothing new to gate on): list_pip_runs rows carry a failed run's error; get_pip_execution has
# `local_http_checks` and, when DGC knows the one-time fix, `fix`; a Pulse setup card's runner_notice says when it
# can't run on this computer.
# API 50: the safe_source_v2 source rules (source_policy.exclude), check_pip_source and get_pip_run_source.
# API 51: a finished run posts its result in its Pip's own chat; list_pip_run_posts reads them, and get_pip says
# the chat Ask DGC to fix goes to (report_session; since API 96 always null: a Pip's reports stay in its own chat).
# API 52: send_pip_message takes `spooled_images` and `spooled_files` (files the editor put in the image spool,
# as the Work chat's prompt does): 8 MiB a photo and 32 MiB of photos a message, documents up to 16 MiB, an iPhone
# photo (HEIC) kept as a JPEG; get_pip_message_image takes `as_file` and answers with the kept file's path.
# API 53: a Pip's eyes and cursor (pip_eyes): get_pip_eyes and set_pip_eyes (how a Pip whose model reads text only
# sees: ask, relay or off); list_pip_computer_frames takes `pointers` (each step that acted by position says where);
# use_pip_computer_view takes op "pointer" (where the Pip last acted, no frame) and its frames carry `pointer`.
# API 54: Pips use the whole desktop (pip_desktop_eyes, pip_apps). A run whose model sees gets the desktop's steps
# (desktop_look and the mouse and keys anywhere, windows, focus_window, launch_app) and its apps (an image editor, a
# document editor, a PDF viewer), each in a box of its own; get_pip_computer_apps and set_pip_computer_apps
# (choice "download" | "not_now") read and answer the one offer to download the apps this computer lacks. The apps are
# online like the Terminal, through the computer's egress proxy. Desktop steps reach the timeline and the live view as
# API 53's pointers, in the screen's pixels.
# API 55: a Personal Pip can run on the user's own Claude Code or Codex (pip_brain), with DGC's Pip tools only, as an
# MCP server DGC runs for that run. model_choice takes {"mode": "subscription", "engine": "claude" | "codex"}, and
# "Same as DGC" follows DGC's subscription default; list_pip_models adds `subscriptions` [{engine, name}] and, when
# DGC's default is a subscription, `default_engine` {engine, name, available, reason?}. Project Pips refuse it.
# API 56: saved logins (pip_logins, pip_login_fill). list_pip_logins {pip_id?} (sites, hosts, usernames, has_code,
# which Pips; never a password or key), save_pip_login {pip_id, site | action_id + expected_digest, username, password,
# totp?, pips "only" | "all"}, remove_pip_login {login_id} and grant_pip_login {login_id, pips "all" | [pip ids]}. A
# Personal Pip's computer has a sign_in step: DGC types the saved login (and its one-time code) into the page and lets
# that one submit through; with none saved, its chat shows a computer action of kind "login" (Save login…, or Not now
# with decide_pip_computer_action approve false).
# API 57: memory that learns, for Pips. A Personal Pip keeps its own working notes (pip_working_notes) with a
# working_notes tool (add, replace, strike a line; 60 lines or 6 KB; never a secret or what it read in your apps), loaded
# into every run; get_pip_working_notes {pip_id} reads them ({lines, text, revision, max_lines, max_bytes, bytes,
# updated_at}) and set_pip_working_notes {pip_id, text, expected_revision} is your edit. list_pip_daily_log {pip_id,
# before?, limit?} reads what it did each day ({days: [{day, lines, more}], next_before}), written by DGC from its runs
# and never given to a run. Its chat is looked back over for your one memory (pip_memory_review), as ChatDGC's is.
# API 58: how much a Personal Pip asks (pip_levels). get_pip_level {pip_id} reads it ({pip_id, level, default, levels:
# [{level, name, says}], on_its_own: [{at, what, level, unattended, kind}]}) and set_pip_level {pip_id, level} sets it
# (local only): "ask" (the default, as before), "approve" (Approve for me: DGC approves routine steps itself and asks for
# consequential ones) or "full" (Do it all: no asking for sites, submits or app sends, except payments). What a level
# approved is a computer action already "sent" by "pip-level:<level>" (its summary has `what`, `level`, `unattended`)
# or an app action resolved by it. A payment, the card rule, saved-login scoping and careful mode's check of what it read
# from your apps hold at every level; so does the safety floor: a Terminal command that could wipe its Files is a
# computer action of kind "floor" (Allow lets exactly that command run once). Sites in documents you attach count as
# named by you.
# API 59: a Personal Pip may borrow your own signed-in Chrome, with your consent each time (pip_borrow). Its chat reply
# asks with a card (borrow_chrome: the sites, as origins, and why); list_pip_borrows {pip_id} reads them ({pip_id, minutes,
# borrows: [{id, pip_id, workspace_id, status, sites, origins, why, reachable, unreachable, unattended, minutes, chrome,
# ended, sent, created_at, expires_at, allowed_at, started_at, ended_at}]}, status requested | allowed | declined |
# replaced | in_use | returned | expired). allow_pip_borrow {pip_id, borrow_id} is Allow once (it checks the Chrome on
# this computer allows remote debugging, then starts the one turn that may use it), decline_pip_borrow is Not now, and
# stop_pip_borrow takes it back now; all three are local only. There is no Always allow. While lent, DGC works in one tab
# of its own in that Chrome (Chrome asks the user too), on the card's sites only, and closes it when the Pip says done,
# when its reply ends, on Stop, or after `minutes`; `ended` says which (done, run_end, stop, timeout, chrome_no,
# no_answer, unreachable, lost, error).
# API 60: a live-data Pip (pip_live_data): a project Pulse whose job has a `live_plan` {schema_version: 1, commands:
# [1-6 exact read-only command lines]}, set with propose_pip_update's `changes.live_plan` (or a setup card's, work_kind
# "live_data") and refused there when a line writes (error write_command). Its runs (run_kind "live", on its schedule or
# with run_pip and no Pulse pins) run exactly those lines in a read-only box in the project folder, and the result's
# `live` is {schema_version, commands: [{index, command, status, exit_code, output, output_truncated, seconds, note?}],
# summary, summary_by "model" | "dgc", attention, notes, verification}. Its run posts have kind "live" and outcome
# "live_clear" or "live_attention" with summary, summary_by, commands {ok, failed, total} and failed_commands; so do
# its pip_report cards. get_pip and list_pips carry `live_plan` (null for other Pips).
# API 61: your own app's tools for Personal Pips (pip_sdk_apps). register_app {name, url, tools} saves an app (its tools
# each {name, description, input_schema, kind read | change, moves_money?}) and answers {app, secret, notice}: the
# signing secret, shown this once; update_app {name, url?, tools} replaces its tools (removing applies at once; anything
# that widens waits as `pending` until accept_app_update {name, expected_digest}); list_apps, remove_app {name} and
# rotate_app_secret {name} (a new secret, once). All local only. The app is the connection app:<name> in
# list_pip_connections, inspect_pip_connection (every tool, with its kind and schema_digest) and
# inspect_pip_connector_actions (its change tools); an app_plan of version 1 on app:<name> names exact reads, and
# propose_pip_connector_action and connector drafts name its changes, accepted once with accept_pip_app_action (Always
# allow too, except for a tool that moves money). DGC POSTs each call, signed (X-DGC-Timestamp, X-DGC-Nonce,
# X-DGC-Signature v1=HMAC-SHA256 of "<timestamp>.<nonce>." + body), to the app's url.
# API 62: approvals in your app (pip_sdk_app_approvals). A Pip's change on app:<name> that waits for a person is a review
# the app hears about at its url, signed as its tool calls are: {type: approval_requested, app, action_id, action_digest,
# tool, arguments, pip_id, pip_name, run_id, summary, expires_at, moves_money}, and when it closes {type:
# approval_resolved, app, action_id, tool, decision accepted | rejected | expired, by dgc | app | always_allow | level,
# at}. list_app_approvals {app?} lists what waits (with digests); decide_app_approval {action_id, decision accept |
# reject, expected_digest} is the app's own accept or reject, exactly once (what is decided already is answered, not
# run again). get_pip_app_action of an app action carries app_deliveries. Local only.
# API 63: events from your app (pip_sdk_app_events). A Personal Pip's routine may run when your app sends an event:
# its trigger {kind: "app", app, event} (event: 1-64 of a-z 0-9 . _ -; the app registered). trigger_app_event {app, event,
# payload (JSON, at most 32 KB), idempotency_key} needs no approval (it runs only routines a person added): it is kept once
# per (app, idempotency_key) for 30 days, a repeat answering repeat true and queuing nothing, and queues a run of every
# routine on (app, event), answering {event_id, app, event, idempotency_key, received_at, payload_bytes, queued,
# no_routine, pips: [{pip_id, pip_name, routine_id, routine, outcome queued | busy | paused, words, dropped?}], more,
# repeat, runner_online, notice}. At most 60 a minute per app (rate_limited) and 20 waiting per Pip (the oldest dropped,
# said in its chat). list_app_events {app, limit?} reads what an app sent lately and the event names it used.
# list_pip_routines lists routines on an app's event only with app_events: true. Local only.
# API 64: Pip templates in code (pip_templates). ensure_pip_template {template: {key, name, instructions, model?, level?,
# tools?, routines?, always_allow?}, accept_widening?, overwrite_user_changes?} makes a Personal Pip from a template, or
# brings the one with that key to it: narrowing and neutral changes apply, widening (a new change tool, a computer, a
# higher level, a new Always allow, a routine newly on an app event) waits as one change for a person, unless
# accept_widening; a person's own changes in DGC are kept and reported (conflicts) unless overwrite_user_changes. A Pip
# made from a template uses only the app tools its template lists; every other Pip keeps every registered app.
# prune_pip_templates {keep} pauses (never deletes) template Pips whose key isn't listed. list_pip_templates {pip_id?} and
# decide_pip_template_change {change_id, decision accept | reject, expected_digest}. Local only.
# API 65: a Pip's own chat says what Ask DGC to fix did for each run. list_pip_run_fixes {pip_id} reads it from the
# Work chat's fix records (pip_fix): {pip_id, workspace_id, fixes: [the latest fix of each run, newest first: {fix_id,
# run_id, state, created_at, started_at?, ended_at?, files?, held?, tests?, summary?, message?, undo?, session_id?}]},
# the same fields the Work chat's pip_fix carries plus the chat it ran in. A Personal Pip has none. Local only.
# API 66: list_pip_models carries each model's `context_window` when DGC knows one (the window the user chose for it,
# else DGC's recommendation for its family; never a provider maximum) and `pips_model`, the Pips default as set (""
# when Pips follow DGC). The main chat reads the same list (pips_context models), changes a Pip's model and context
# window (pips_propose model_choice, context_window; a Personal Pip with scope personal, which may run on Claude Code or
# Codex), the Pips default (pips_settings) and gives a new Pip both (pips_setup), each asking the user like any tool.
# No command is added; a client reads the new fields only from a runtime advertising 66.
# API 67: get_pip_artifacts and set_pip_artifacts (artifact_pips): a Pip's report_as ("chat", "doc", "sheet": each
# finished review also kept as the newest version of its own document or sheet) and the dashboards it refreshes after
# each run it finishes (a Pulse keeps one current on its schedule).
# API 74: model_choice also takes {"mode": "provider", "provider": "provider_<32 hex>", "model": id}, a provider saved in
# Settings -> Models. The editor adds `providers` to its list_pip_models answer and saves the chosen provider first
# (save_model_provider); a removed one refuses in plain words, at queue time and when a queued run starts.
# API 70: DGC Router. model_choice also takes {"mode": "router"} (any of the user's systems with the Pips job) and
# {"mode": "router", "system": id, "model": name} (that one; a pinned Pip waits for its own system). The worker is
# leased when the run leaves the queue, and while every one that could take it is busy the run waits there.
# While the Router is on, list_pip_models carries `router`: {enabled, systems: [{id, name, online, models: [{name,
# context_window}]}]} (absent while it is off, so the list is exactly API 69's).
# API 71: video generation in a Personal Pip's chat (dgc/pip_videos.py). A reply that started a video carries `videos`:
# [job], each as dgc/videos.py's view of it now ({id, state, status, label, duration_s, resolution, price, result?:
# {path, poster?, bytes, seconds?, width?, height?}, error?, charged?}); a client reads it only from a runtime
# advertising 71. API 72 adds local, reviewed Pip workflow controls; routing a result
# never changes either Pip's authority to use apps, send, or operate its computer.
# API 73 lets a new text message join one running Pip conversation. It keeps the
# same run and session history instead of starting a competing reply.
# API 74: a provider saved in the editor's Settings -> Models. API 75 (0.52), local only: paying by itself, a rule per
# Pip: set_pip_paying {pip_id, rule} (ask, the default, or allow, only at Do it all; get_pip_level says `paying`), and
# get_pips_payments / set_pips_payments {limit} -> {payments: {limit, default, most, paid}}: how many payments your Pips
# may make by themselves in a day, 1 to 20 (3 unless you change it). API 76 (0.52): a backup model for Pips (pip_backup):
# get_pips_backup / set_pips_backup {model} -> {backup: {model}} (registry metadata), get_pip_backup {pip_id} / set_pip_backup {pip_id, model}
# -> {backup: {pip_id, model, follows, backup}} (model null follows Pips settings, "" none), all local only; and a
# reply the backup answered, the first of an outage, carries `backup`, its one line.
# API 77 (0.52, D6): in a turn the user started, a Personal Pip's own name, instructions, schedule and model change at
# once and a routine it adds is on; a reply carries `changes` (each {id, kind, fields, after, status}), and
# undo_pip_change {pip_id, change_id} -> {change, pip} puts one back, local only.
# API 78 (0.52): a run's post may carry `artifact` {id, type ("doc" or "sheet"), title, version}: the review it kept as
# the Pip's document or sheet, or the Quill draft that became its document, at the version that run made, so the Pip's
# chat shows the document's card. No command is added; a client reads the field only from a runtime advertising 78.
# API 79 (0.52, D11): several conversations per Pip (pip_conversations). list_pip_conversations {pip_id, archived?} ->
# {conversations: [{id, title, first, created_at, updated_at, archived, unread}]}, create_pip_conversation {pip_id,
# title?}, rename_pip_conversation {pip_id, conversation_id, title}, archive_pip_conversation {pip_id,
# conversation_id, archived?} (archived false restores; the first stays), all -> {conversation}, all local only.
# send_pip_message, list_pip_messages, mark_pip_read and get_pip_chat_context take an optional conversation_id; a
# request without one is about the Pip's first conversation, as before. A Pip answers in its conversations in
# parallel, and its replies take turns on its computer.
# API 80 (0.52, pips-11): a Project Pip has a level too. get_pip_level and set_pip_level take a Project Pip's id; the
# answer carries `kind` ("personal" or "project"; a project one has no `paying`), its lines are about the handoffs it is
# sent, and `on_its_own` may list kind "handoff". At Approve for me a read-only handoff, and a check whose exact
# commands you approved once, run by themselves; at Do it all a fix too, in its own copy. A proposal its level took
# answers with the accepted handoff and its `run`.
# API 81 (0.52, pips-10): a Personal Pip's plugin that needs a key it doesn't have raises one card in its chat:
# list_pip_plugins answers `key_requests` [{id, plugin, name, reason, status "requested", needs_key [{name, label, server}],
# ...}], and allow_pip_plugin takes `keys` {variable name: text}, kept where DGC keeps a plugin's key (the keychain, bound
# to its server), never answered; the Pip carries on. Every key it lacks must be given, or nothing is saved.
# API 82 (0.52, pips-10): a Personal Pip's own API keys (pip_keys). It asks with ask_for_key; list_pip_keys {pip_id} ->
# {pip_id, keys: [{id, kind "site" or "generator" (+ generator: its id), name, why, host, header, status
# requested|saved|declined, saved, refused, ...}]} (never a value); a "generator" card is a picture or video generator's
# own key, saved where Settings keeps it (for all of DGC) and left there when the card is removed;
# save_pip_key {pip_id, key_id, value} keeps it in the keychain bound to that Pip and its one site, never answered, and
# the Pip carries on; decline_pip_key {pip_id, key_id} (Not now: no new card for that site for a day); remove_pip_key
# {pip_id, key_id} -> {removed}. All local only. DGC adds the key to the Pip's GETs on that site alone.
# API 83 (0.52, pips-17c): messaging feel in a Pip's chat. send_pip_message takes `reply_to` (the id of one of that Pip's
# own messages in that conversation): the user's message quotes it. Its row then carries `reply_to` {id, text} (the
# quote, read from the store, up to 600 characters), in send's answer and in list_pip_messages; the model is given the
# quote once, marked as a quote of its own earlier message. A reply's row in list_pip_messages carries `answers`, the
# id of the user's message it answers (none for a turn DGC wrote). Both are optional fields on a message row.
# API 84 (0.52, pips-08): chat details and attachments. No command gained a field. send_pip_message's photos and files
# (images, files, spooled_images, spooled_files: the same limits and checks) are taken while a reply is running too (it
# was refused, `steer_attachments`): the message joins that reply, which reads them with it when its model sees for
# itself and they fit a message read half-way (the photos of one prompt, 64,000 characters); otherwise it waits and is
# the Pip's next turn with all it brought, as words a reply didn't read are. And a Project Pip's turn is handed them
# too (its run failed on one before), as reference beside the code it reads: never instructions, never run. Its row
# then carries `images` and `files` as any message's does, in send's answer, in list_pip_messages (a mid-reply
# message, and each row of `waiting`), and get_pip_message_image reads a mid-reply message's photo. All optional fields
# inside answers; no protocol event changed. A client gates on 84 before sending either.
# API 85 (0.52, pips-10 slice 2c): save_pip_key takes an optional `terminal` (true or false): also let the Pip's computer
# Terminal use that site's key, as a variable (list_pip_keys rows say `terminal` and `terminal_name`). Refused below Do
# it all; at each command the level is read again (below Do it all the Terminal has none). The key reaches the box
# through a pipe into a file only it sees, never a command line; what the Terminal prints is masked of it.
# API 86 (0.52, pips-17d): each of a Pip's computers has a name. get_pip_computer's `computer` carries `names`
# ([{number, name, named, state, doing?}]: a friendly name of its own until the user renames it; state is closed, open
# (its screen is open in a tab), working (a reply has it; doing says what, in the user's words) or needs_you (that reply
# waits for the user: an approval, or a check on its screen only a person can pass)) and add_pip_computer's answer the new
# one's `name` and `names`. rename_pip_computer {pip_id, number, name} sets the user's name ("" gives back the first);
# open_pip_computer and use_pip_computer_view take an optional `number` (1 for the first): the live view of that computer,
# each computer its own. Without `number` they act as before (the one at work, else the first). Local only, as before.
# And its screen's size (pc-fills-tab): get_pip_computer's `screen` ("1280x800") and `screens` (the sizes it may have:
# 1280x800, 1440x900, 1920x1080); set_pip_computer_screen {pip_id, size} chooses one, taken as its screen next starts.
# API 87 (0.52, pc-background-commands): big files between this computer and a Pip computer's Files, streamed, never
# through the editor's 2 MB transport. copy_pip_computer_file_in {pip_id, path (its folder in Files), source (a file the
# user picked here, an absolute path)} and copy_pip_computer_file_out {pip_id, path (a file in Files), target (where the
# user chose to save it)}, up to the Files folder's limit (1 GB); over it, words that say the limit. Local only.
# API 88 (0.52, pips-09): "Apps it can use". get_pip_apps {pip_id} lists the Pip's apps (every plugin turned on in Settings
# and every app it is linked to, with its accounts), each {id, name, kind: plugin|app, on}; set_pip_app {pip_id, app, on}
# switches one for that Pip alone (every app on until switched off). Local only. A switched-off app is refused on every
# path: its plugin isn't listed or callable, its reads, Composio calls and sends are refused, and it can't be asked for.
# add_pip_app_account {pip_id, app} raises a Connect card for one more address of an app the Pip has (several allowed).
# pips-12: export_pip_team {pip_ids, name} gives one file for a whole team (format dgc-team: each Pip's shared file);
# import_pip_team {document} makes one pending setup card per Pip in it (256 KiB at most). Local only.
# get_pip_skills {pip_id} and set_pip_skill {pip_id, skill, on}: a switch per skill on each Pip (every skill on until
# switched off; a skill switched off is never offered to its model). Local only.
# use_pip_computer_view {pip_id, op: "close", number?}: its tab closed, so the computer reads closed at once and the
# supervisor lets its live view go (before, it read open until the view's ten idle minutes ran out).
# pips-18: get_pip_import_prompt gives the prompt to paste into a Grok bot; import_pip_source {source: "grok", text}
# or {source: "github", url} turns what the bot wrote, or a team or Pip file on GitHub, into setup cards.
# API 89 (12 Nov, never released): a Project Pip's owner session. Removed in API 96 with no shim: no session owns a Pip.
# API 90 (0.52, pips-22, decided 12 Nov): webhooks in, fully local. A Personal Pip's routine may wait for a call to its
# own secret address ({kind: "webhook"}, added by the user, listed only with list_pip_routines webhooks: true).
# get_pip_webhook / replace_pip_webhook_address / set_pip_webhook_signing {secret|null} / send_pip_webhook_test
# {pip_id, routine_id}; get_webhook_reach {} and set_webhook_reach {local_network, tunnel: tailscale|own|null,
# own_base}: how calls reach this computer. Local only.
# API 91 (0.52, pips-21): @ a project in a Personal Pip's chat. A {kind: "project", identity: <workspace id>} mention in
# send_pip_message makes a private copy on the Pip's computer (refused: needs_computer, project_too_big).
# list_pip_project_choices {pip_id}, list_pip_project_changes {pip_id}, get_pip_project_change {pip_id, change_id, path?}
# (a file's diff, or the whole patch), apply_pip_project_change {pip_id, change_id, expected_digest},
# discard_pip_project_change and undo_pip_project_change {pip_id, change_id}. Local only.
# API 92 (0.52, pips-15): a goal for a Personal Pip's conversation, "keep going until done": set_pip_goal {pip_id,
# objective, conversation_id} (its first turn starts; a new goal replaces the one there), get_pip_goal {pip_id,
# conversation_id} (the latest, with status active|done|needs_you|blocked|stopped, turns, max_turns, reason) and
# stop_pip_goal {pip_id, goal_id}. Local only.
# API 93 (0.52, the Project Folder dropdown): list_project_folders {} (the folders with a Work session or a Project Pip:
# {folder, name, here, exists, sessions, pips, workspace_id, updated_at}), add_project_folder {folder} (a folder the user
# picked, as a project: its workspace), list_pips {scope: "projects"} (every project's Pips), list_pip_attention
# {projects: "all" | <workspace id>} (Project Pips' cards too). Local only.
# API 95 (0.52, every Pip has its own box): no new command; a folder Pip on a machine that runs boxes has its own
# computer in its chat (get_pip_computer granted; its Files, Terminal and live view open as a Personal Pip's) with a copy
# of its folder in its Files (list_pip_project_changes shows what it changed; apply/discard/undo as for an @-copy); its
# level (set_pip_level) governs its computer when chosen with the box (get_pip_level's lines say so), and at Do it all
# what it changed is applied when its turn ends (a change's result says "by": "pip-level:full"); set_pip_careful for it.
# API 96 (0.52, the Pips flow, pips-flow-design 14 Nov): a Pip's chat is its home. list_pip_fixes {pip_id},
# decide_pip_fix {pip_id, fix_id, expected_digest, allow}, answer_pip_waiting {pip_id, waiting_id, answer},
# commit_pip_project_change {pip_id, change_id}, start_pip_work_helper {pip_id, fix_id} (dgc/pip_fixes.py); a check's
# finding becomes a fix by the Pip's level; list_pip_attention kinds fix_ask, fix_ready, fix_held, waiting; a run post's
# said, found and findings[].state; a change's tests and git. A Work chat gets a Pip's card only for a run it started;
# get_pip's report_chats is 0 and report_session null. get_pip_owner, set_pip_owner and list_session_pips are gone.
# API 99 (0.52): a reply's `steers` [{id, at}], where each message sent while the Pip worked was read.
# API 100 (0.52, @ outputs in a Pip's chat as in Work): send_pip_message takes `output` (document | slides | spreadsheet
# | page | dashboard; "auto" or none asks for nothing), the reply is given Work's line for it (artifact_tools), a message
# sent while the Pip works keeps its own; a reply that didn't make or change one carries `output_missing` (the line).
# API 101 (0.52, a Pip sends files in its chat): its computer's send_to_chat {path} shows the user one of its files with
# its reply (a reply's `images` and, new, `files` [{index, name, bytes, mime}]; a user message's files gain `mime`);
# get_pip_message_file {pip_id, message_id, index} answers with where a message's file is kept (local only), checked
# against its digest.
# API 102 (0.52): a Pip's reply carries `artifacts` [{id, type, title, op}]: the pages, docs, sheets, decks and dashboards
# it made or changed (op made | changed), counted by DGC, for the chat to show each as a card to open.
# API 103 (0.52, one kind of Pip, the backend half): no new command or field. A Pip with a folder has what a Personal Pip
# has: its chat hears the Personal chat's instructions and has its tools (plus its project reads), drafts an email, an
# event or an app action (list_pip_message_drafts, list_pip_calendar_drafts, list_pip_connector_drafts,
# list_pip_app_actions and its Always allow grants take its id), sees as chosen (get_pip_eyes, set_pip_eyes), has its
# own keys (list/save/decline/remove_pip_key), borrows the user's Chrome (list/allow/decline/stop_pip_borrow), connects
# apps (list/start/check/decline/disconnect_pip_app_link) and plugins (list/allow/decline_pip_plugin); web_plan, app_plan
# and computer_plan are any Pip's (create_pip's `computer`, propose_pip_update, a setup card, its own chat's
# draft_pip_change); Remove computer (computer_plan null) takes a folder Pip's box away and Give a computer gives it back;
# an @ project's copy needs a box, not a computer plan.
# API 104 (0.52, a Pip's own sub-agents model): set_pip_agents {pip_id, slots?, model_choice?, thinking?, context_size?,
# fallback?} (at least one; a field not given keeps its value) also sets what the Pip's sub-agents run on: model_choice
# ({mode: "default"} "This Pip's model", a model on DGC's own connection, or a saved provider's; a subscription CLI and
# DGC Router are refused), thinking ("" the Pip's, off..xhigh), context_size (0 the Pip's, or 2,048 to 16,777,216) and
# fallback ({provider, model}, model "" none); it answers {slots, model_choice, thinking, context_size, fallback}, and
# list_pip_agents carries the same four beside agents and slots. A sub-agent job's run runs on them and carries on with
# that fallback in place of the Pip's; every run of the Pip gives DGC's own helpers inside it the same settings.
# API 105 (0.52, DGC Browser, the model and the API): get_dgc_browser {} (R: kind host_profile, weaker true, available,
# reason, chrome installed | dgc_copy | "", sites [{site, shown, mode all | chosen, money, pips [{pip_id, name}],
# sso_hosts, added_by, added_at, used_at}], signing_out, yours {open, tabs}, lanes); set_dgc_browser_site {site, mode,
# pips} and sign_out_dgc_browser_site {site} (M: sign_out "waiting" until DGC Browser clears it); open_dgc_browser
# {url, pip_id} and use_dgc_browser_view {op, x, y, text, key, dy, url, pip_id} (M) answer not_ready until its window
# exists. All local only. list_pip_sent's sites gain `dgc_browser` (how many of its lines came from the Pip's lane
# there) and `not_allowed` (pages or writes there refused: not one of the Pip's sites).
# API 106 (0.52, a question card in a Pip's chat, as Work has it): send_pip_message takes `questions` (true: this client
# draws the card), and a conversation whose client wrote so last is offered Work's propose_options (Work's schema and
# validator, dgc/questions.py) beside offer_choices; a reply that asked carries `questions` {questions, state (open |
# answered | dismissed | closed), answers}. answer_pip_questions {pip_id, message_id, idempotency_key, answers |
# dismissed, chat_options?} (M) sends the answers as the user's own next message there (R: questions, run, message), or
# closes the card with nothing sent (R: questions); only while its reply is the conversation's last message.
# API 107 (0.52, DGC Browser's window; 106 is the question card in a Pip's chat, another 0.52 feature): open_dgc_browser {url, pip_id, editor_bounds} (M) opens its window (or brings
# it forward) through the Pips runner, to the right of the editor (editor_bounds {x, y, width, height, screen?} as the
# editor measured them), at what was typed (an address, else a Google search) or at a Pip's own tab; it answers {ok, kind,
# weaker, url, open}, `unavailable` with the reason where it can't run here, `runner_required` without the runner.
# use_dgc_browser_view {op, pip_id, ...} streams one Pip's lane: op `frame` (new) answers {ok, pip_id, url, title,
# width, height, image, lanes}; the person's own tabs are never streamed (pip_id is required). get_dgc_browser_recent {}
# (R): {links [{url, title, host, at}] (the newest three of the person's own tabs, never a lane), open, available,
# reason, lanes [{pip_id, name, title, url}]}. get_dgc_browser's `yours` gains `error`, and `yours.tabs` / `lanes` [{pip_id, name, title, url}] are filled
# while it runs. All local only. Also in 107 (decided 18 Nov): where Google Chrome is needed, get_dgc_browser(_recent)
# carry `install` {how password|terminal, state, error, line} and install_google_chrome {} (M) installs it through the
# system's own password prompt (pkexec), one root step; `view` "window"|"tab" says how it opens here; with no screen
# (Remote-SSH) Chrome runs headless and use_dgc_browser_view {own: true, op frame|input|go|back|forward|reload|new_tab|
# tab|close_tab|size|close, seq, events, tab, width, height} streams the person's own tab to the editor, for the editor's
# own actor only.
# API 108 (0.52, Save to Library on a picture in a Pip's chat): library_pip_message_image {pip_id, message_id, index,
# keep?} (M, local only) answers {in_library, kept, title}: whether the picture is in the Library already (a generated one
# is; one kept before is, found by its bytes) and, with keep, keeps it there kept by you (image_keep), never twice. A
# Pip's keep_image also takes a picture in its Files or one it sent in its chat.
# API 109 (0.52, a Pip's sub-agent with Work tools, pip_work_agents): for a fix
# its copy can't do (a file Git ignores, a service to run), a sub-agent that is a real Work run on the REAL folder, on the
# Pip's Sub-agents model, auto mode with its safety check on, its session in the job's own folder (never in Work's
# list). start_pip_work_helper {pip_id, fix_id} starts one (the user's press is the yes at every level; R: fix);
# list_pip_agents rows of kind "work" carry changed [{path, status, additions, deletions, counted, command}],
# changed_more, can_undo and, once undone, undo {restored, merged, left [{path, why}], at}; undo_pip_agent_job {pip_id,
# job_id} (M) puts back what it changed (Work's rule: a file the user changed since is merged or named and left; R:
# agent, undo). A fix it came from reads applied (then undone). At Do it all a folder Pip's own chat turn has the tool
# start_work_subagent; a reply that used it carries `work_subagents`. Local only.
# API 110 (0.52, give a Pip a folder later, pip_folder): give_pip_folder {pip_id, folder, dry_run?} (M) makes a Pip for
# anything a folder Pip for that folder (any folder DGC opens as a project, never a temporary one; never Core), and
# remove_pip_folder {pip_id, dry_run?} (M) makes a folder Pip a Pip for anything again. The Pip moves into the folder's
# workspace (or back to the personal one) with its next version, keeping its chat, notes, routines, computer and Files,
# level, model and sub-agents; refused while it or a sub-agent works (busy). Both answer {pip, folder {name, folder,
# workspace_id}, keeps [line], changes [line], done}; dry_run says them and changes nothing. Events pip_folder_given and
# pip_folder_removed in both workspaces. Local only. (19 Nov: a Pip works in any folder. A folder that isn't a Git project
# with a commit is read as it is, without .env, keys or dependency and build folders, and DGC keeps its own Git of it,
# pip_folder_git; list_project_folders rows carry `git`.)
# API 111 (0.52, @ a Pip hands it a job, pip_jobs): a Work session, a ChatDGC
# chat or a Pip's chat hands a Pip a job with the model's ask_pip (offered whenever Pips are on). The job is DGC's turn in
# the Pip's first chat (a user message with `intro` and `job` {id, pip, words, about, asked_from {kind work | chatdgc |
# pip, id, title}, state, state_words, folder, answer?, error?, run_id?, change_id?}), run at its level on a copy of the
# asking folder; Ask me first waits for the person's Start. get_pip_job {job_id} (R: job, with `change` {id, status,
# name, digest, files [{path, change, plus, minus}], more, plus, minus, result} read afresh: the same change id the Pip's
# chat shows, so apply/discard/undo_pip_project_change in either place are one), list_pip_jobs {pip_id} (R: jobs),
# start_pip_job and decline_pip_job {pip_id, job_id} (M: R job). list_pip_messages carries `asking_jobs` and a reply's
# `pip_jobs` (the jobs it handed other Pips). The older handoff_to_pip is no longer offered. Local only.
# API 112 (0.52, Clear browsing data in DGC Browser): clear_dgc_browser {history, sign_ins, passwords}
# (M, local only, at least one true) clears what was ticked from DGC's own profile for DGC Browser, never the person's
# own Chrome: history (pages visited, the downloads list, Home's last links), sign_ins (cookies and site data) and
# passwords (Chrome's saved passwords there). Chrome's files are cleared only with Chrome stopped: with the runner on, the
# supervisor closes it, clears and opens it again if it was open. Answers {ok, cleared, reopened, chrome_account}.
# get_dgc_browser and get_dgc_browser_recent gain `chrome_account` (Chrome is signed in to a Google account there: with
# sync on, the account keeps its own copy). Also in 0.52 (capability dgc_browser_screen): where there is no screen,
# DGC Browser's own tab streams Chrome's real window on a VNC screen of its own over dgc_browser_screen /
# dgc_browser_screen_data, as a Pip computer's screen streams; Pip lanes there open in a window off that screen.
# Pips API 113: the sites Pips may use in DGC Browser, in one panel. seen_dgc_browser_sites {} (M, local only): the person
# opened it, so the sites noticed from their own sign-ins until now are no longer new. get_dgc_browser's sites carry
# `new`, and it lists `pips` (every Pip the person may choose, never an archived one); get_dgc_browser_recent carries
# `new_sites` (how many are new). A site the person signs in to in DGC Browser joins the list by itself.
# get_dgc_browser_lanes {} (R, local only): the Pips working there now and whether any run is live (the dock's look).
# Also in 113 (27 Nov): a Pip starts its own sub-agents, with no words of the user's asking: its own chat and routine
# turns, at every level, have the tool start_subagent {title, brief} (never a sub-agent's turn, a check or a fix); a
# reply that used it carries `subagents`, kept as queued jobs (at most two a reply). list_pip_agents rows of kind "task"
# are these: in a copy of the Pip's folder for a folder Pip (merged into its copy on PASS, as a fix's), with its own
# tools for a Pip with none (nothing to merge). Local only.
PIPS_API_VERSION = 113


_THINK_WORDS = {"off": "Off", "low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra high", "max": "Max"}


def _think_words(level) -> str:
    """A thinking level as the slider says it ("Extra high", never "xhigh")."""
    return _THINK_WORDS.get(str(level or "off"), str(level or "off"))


def attachment_limits() -> dict:
    """What one prompt may carry, for the editor (ready.capabilities.attachment_limits): images by the spool, each up to
    20 MB and 200 MB together; up to 50 files, a document up to 100 MB, 200 MB of them together."""
    from . import attachments
    return {"images_bytes": attachments.MAX_SPOOLED_IMAGE_TOTAL_BYTES, "image_bytes": attachments.MAX_SPOOLED_IMAGE_FILE_BYTES,
            "files": attachments.MAX_ATTACHMENT_MENTIONS, "document_bytes": attachments.MAX_DOCUMENT_FILE_BYTES,
            "files_bytes": attachments.MAX_DOCUMENT_TOTAL_BYTES}


def _pips_platform_supported() -> bool:
    """Linux and macOS: the editor shows Windows a plain explanation instead (pip_access)."""
    from .pip_access import PLATFORM_SUPPORTED
    return PLATFORM_SUPPORTED
_BUSY_MUTATIONS = {
    # `new_session` is deliberately absent: asking for a new chat while a turn runs is a decision
    # to abandon that turn, so its handler cancels and waits rather than refusing the request.
    # `set_config` is not here: a setting that only shapes the NEXT request is safe to change while
    # a turn runs, and refusing all of them meant a user could not raise the context window without
    # abandoning the work that made them want to. The handler gates the unsafe keys itself.
    # `clear_todos` is not here either: Clear empties the list at once, even mid-turn, and the
    # worker that owns the session saves it as it retires.
    # set_model and set_think are allowed mid-turn: a generation already answering keeps its
    # request; the next model round in this turn (or the next prompt) uses the new one. A request
    # that has produced nothing yet is re-sent on the new model at once (Agent.refresh_client).
    "clear_session", "resume_session",
    "delete_session", "archive_session", "rewind", "undo_to", "compact", "set_workspace_roots",
    # set_goal validates live edits in its handler; other live state changes are refused.
    # set_skill_enabled is absent: a skill switch only changes what the next prompt may load.
    # name_session is absent: a rename joins the running turn's own session reservation and is
    # saved under the same lock as that turn's saves (Agent.name_session).
    "resolve_retained_task", "reload_skills", "create_skill", "install_skill", "generate_handoff",
    "upsert_mcp_server", "remove_mcp_server", "reload_mcp_servers", "set_mcp_enabled", "reconnect_mcp_server", "mcp_command",
    # add_permission_rule and remove_permission_rule are absent (0.52.4): a rule only shapes the NEXT permission decision,
    # as an Allow card's own Always rule does (saved mid-turn by the turn that asked). Refused, "Always allow edits in
    # this project" saved the asking tool's rule and drew "That can't be done while a reply is running" three times for
    # the other edit tools' rules over the same folder, which were never saved (30 Nov live check; since 16 Nov).
    "add_memory",
    # Continuing an interrupted turn is offered on an idle chat; while a turn runs there is
    # nothing interrupted to continue.
    "resume_turn",
    # Plugin and marketplace changes are absent: they change what a turn CAN do (its next model
    # request sees the new tools), not what it is ALLOWED to do, so they run on the package slot
    # beside the turn -- Codex draws the same line.
}
from .artifact_commands import CAPABILITY as _ARTIFACT_CAPABILITY     # noqa: E402

_OPTIONALLY_CORRELATED_COMMANDS = frozenset({
    "pips_enable", "seeing", "pips_runtime", "list_prompt_pips", "watch_pip_reports", "pip_report_dismiss", "watch_pip_runs",
    "watch_agent_reports", "watch_turn_files", "watch_session_owner", "watch_agent_runs", "watch_mcp_apps",
    "start_pip_fix", "undo_pip_fix", "list_pip_fixes", "undo_setting_change",
    "prompt", "start_goal", "resume_turn",
    "get_workspace_changes", "get_workspace_change", "get_chat_changes", "get_chat_change",
    "set_workspace_roots", "set_mode", "set_model", "set_model_defaults", "save_model_provider", "set_subscription_default", "set_think", "set_goal", "get_goal",
    "get_plan", "new_session", "clear_session", "resume_session", "list_sessions", "get_recall",
    "delete_session", "archive_session", "create_session", "fork_session", "list_checkpoints", "rewind", "undo_to", "list_retained_tasks",
    "resolve_retained_task", "compact", "context_breakdown", "server_window", "list_artifacts", "stop_artifact",
    "set_config", "get_agents_model", "reset_agents_model", "clear_todos", "get_config", "status", "name_session", "reload_skills", "set_skill_enabled", "create_skill", "install_skill", "get_skill", "list_docs", "get_doc",
    "list_mcp_servers", "upsert_mcp_server", "remove_mcp_server", "reload_mcp_servers",
    "list_mcp_context", "get_mcp_context", "set_mcp_enabled", "reconnect_mcp_server", "mcp_command", "get_history", "get_outline",
    "list_permissions", "add_permission_rule", "remove_permission_rule",
    "get_memory", "add_memory", "list_monitors", "stop_monitor", "restart_monitor", "cancel_wakeup", "goal_runs", "rerun_task", "list_agents", "list_troupes", "stop_troupe",
    "list_background_shells", "stop_background_shell", "get_background_output",
    "composio_connection", "list_plugins", "install_plugin", "inspect_plugin", "uninstall_plugin", "list_plugin_marketplaces",
    "add_plugin_marketplace", "remove_plugin_marketplace", "refresh_plugin_marketplace", "create_plugin",
    "set_plugin_key", "remove_plugin_key", "set_plugin_sign_in_scopes", "set_plugin_permission",
})
_EDITOR_CONTEXT_LIMIT = 64_000
# Config fields added to protocol v14 after it first shipped. An editor validates every event it
# receives and rejects a field it doesn't know, so these go only to a client whose get_config
# listed them in `fields`.
# search_url and search_api_key_set: the one web search Work, ChatDGC and Pips share, for Settings.
# chatdgc_*: ChatDGC's custom instructions and personality, for Settings.
# memory: whether DGC keeps one memory about you (dgc/shared_memory.py), for Settings -> Memory.
# turn_token_budget: the cap on what one turn spends, sub-agents included, for Settings -> General.
# fallback_engine: a Work session's fallback when it is Claude Code or Codex (D14), for its model menu.
_CONFIG_OPT_IN_FIELDS = frozenset({"subagent_context_size", "search_url", "search_api_key_set",
                                   "chatdgc_about", "chatdgc_style", "chatdgc_personality", "chatdgc_window",
                                   "memory", "chatdgc_web", "chatdgc_followups", "turn_token_budget",
                                   "artifact_bind", "artifact_hostname",
                                   "fallback_engine", "dev_mode", "dev_limits", "dev_mode_tools",
                                   # 0.52: the sub-agents' fallback, for Settings > Sub-agents
                                   "subagent_fallback_model", "subagent_fallback_base_url",
                                   "subagent_fallback_api_mode", "subagent_fallback_api_key_set"})
_CONFIG_BOOLEAN_KEYS = frozenset({
    "prompt_cache", "sandbox", "sandbox_network", "show_reasoning", "preserve_thinking",
    "code_action", "suggest", "plan_artifact", "artifact_autostart", "artifact_in_plan",
    "ultra_mode", "monitor_wake", "dev_mode",
    "dev_mode_tools",                 # "Let DGC change Dev Mode settings": the user's own switch (Settings › Dev Mode)
    "dev_subscription_tools",         # "Work on a subscription uses DGC's tools" (Settings › Dev Mode; dgc/work_cli.py)
    "thinking_inline", "memory", "chatdgc_web", "chatdgc_followups",
})
_CONFIG_STRING_LIMITS = {
    "artifact_hostname": 253,              # the address links to a page use (a Tailscale name, a host:port)
    "subagent_model": 512,
    "subagent_base_url": 4096,
    "subagent_api_key": 16_384,
    "prompt_cache_key": 64,
    "fallback_model": 512,
    "fallback_base_url": 4096,
    "fallback_api_key": 16_384,
    "subagent_fallback_model": 512,
    "subagent_fallback_base_url": 4096,
    "subagent_fallback_api_key": 16_384,
    "autonomous_gate": 512,
    "subscription_model": 256,
    # The shared web search: a SearXNG address, and each keyed provider's own key (kept in secrets.json, as
    # `dgc setup` keeps it, because the CLI and the Pips runner read it there too; "" removes it).
    # `search_api_key` (an older editor) is the key of the provider this save selects.
    "search_url": 4096,
    "search_api_key": 16_384,
    "search_api_key_brave": 16_384,
    "search_api_key_tavily": 16_384,
    "search_api_key_ollama": 16_384,
    # ChatDGC's custom instructions: what it should know about you, and how it should answer.
    "chatdgc_about": 1500,
    "chatdgc_style": 1500,
    # The model every Pip on Default uses (a model id on DGC's own connection; "" follows DGC).
    "pips_model": 256,
}
_CONFIG_ENUMS = {
    "api_mode": frozenset({"auto", "ollama", "anthropic", "chat_completions", "responses"}),
    "subagent_api_mode": frozenset({"", "auto", "ollama", "anthropic",
                                     "chat_completions", "responses"}),
    "fallback_api_mode": frozenset({"", "auto", "ollama", "anthropic",
                                     "chat_completions", "responses"}),
    "subagent_fallback_api_mode": frozenset({"", "auto", "ollama", "anthropic", "chat_completions", "responses"}),
    "fallback_engine": frozenset({"", "claude", "codex"}),
    "provider_state": frozenset({"stateless", "server"}),
    "search_provider": frozenset(SEARCH_PROVIDERS),
    "tool_profile": frozenset({"standard", "adaptive", "full"}),
    "chatdgc_personality": frozenset({"default", "concise", "warm", "candid", "nerdy"}),
    # ChatDGC's context window: a preset, clamped to the model's real limit (dgc/chatdgc/window.py).
    "chatdgc_window": frozenset(CHATDGC_WINDOWS),
    "thinking": frozenset({"off", "low", "medium", "high", "xhigh"}),
    # How hard helpers think (Settings -> Models -> Sub-agents -> Thinking): "" is the main chat's level.
    "subagent_thinking": frozenset({"", "off", "low", "medium", "high", "xhigh"}),
    "subscription_effort": frozenset({"", "low", "medium", "high", "xhigh", "max"}),
    # How long an Anthropic prompt-cache entry lives (dgc/llm.py PROMPT_CACHE_TTLS).
    "prompt_cache_ttl": frozenset({"5m", "1h"}),
    # Where pages (artifacts) open from: this computer only, or your network and Tailscale too (Settings -> Security).
    "artifact_bind": frozenset({"localhost", "lan"}),
}
_CONFIG_INTEGER_RANGES = {
    "capability_cache_ttl_s": (1, MAX_SAFE_INTEGER),
    "context_size": (2_048, MAX_SAFE_INTEGER),
    "subagent_context_size": (0, MAX_SAFE_INTEGER),     # 0: the main window
    "max_parallel_tasks": (1, MAX_PARALLEL_TASKS),
    "autonomous_max_turns": (1, 1_000),
    "monitor_wake_delay_s": (1, 300),
    "monitor_wake_cooldown_s": (1, 3600),
    "monitor_max_consecutive_wakes": (1, 100),
    "thinking_inline_max_chars": (0, 1000),
    # SDK / unattended run budgets. 0 keeps the existing "unlimited / off" meaning from DEFAULTS.
    "max_turns": (0, 10_000),
    "turn_budget_s": (0, 86_400),
    "max_tokens": (0, 1_000_000),
    "turn_token_budget": (0, 1_000_000_000),            # 0: no cap
    "model_idle_timeout_s": (0, 86_400),                # Settings -> Wait between words; 0: no limit
}
# Settings -> Wait for the first word: "auto", or whole seconds up to a day (0: no limit).
_FIRST_TOKEN_MAX_S = 86_400


# Ollama's keep_alive: a Go duration ("30m", "1h30m", "90s"), a number of seconds, a negative value
# (keep the model loaded until Ollama stops), 0 (unload at once), or "" (send none: Ollama's default).
_KEEP_ALIVE_RE = re.compile(r"(?:-?\d{1,9}|-1|(?:\d{1,6}(?:\.\d{1,3})?(?:ms|s|m|h)){1,4})")


def _models_at_reason(exc, sent_key: bool) -> str:
    """Why a host's model list couldn't be read, in a few words: never its URL, a key or what it answered."""
    import requests
    from .llm import LLMError, ModelListRedirect
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None) if isinstance(exc, requests.exceptions.HTTPError) else None
    if status is None and isinstance(exc, LLMError) and not isinstance(exc, ModelListRedirect):
        found = re.match(r"HTTP (\d{3})\b", str(exc))
        status = int(found.group(1)) if found else None
    if isinstance(exc, ModelListRedirect):
        return "it answered with a redirect to somewhere else"
    if status in (401, 403):
        return f"it refused the API key (HTTP {status})" if sent_key else f"it needs an API key (HTTP {status})"
    if status == 404:
        return "it has no model list there (HTTP 404)"
    if status is not None:
        return f"it answered HTTP {status}"
    if isinstance(exc, requests.exceptions.SSLError):
        return "its certificate wasn't accepted"
    if isinstance(exc, requests.exceptions.Timeout):
        return "it didn't answer in time"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "nothing answered at that address"
    return "it didn't answer with a model list"


def _keep_alive_ok(value) -> bool:
    return isinstance(value, str) and (value == "" or (len(value) <= 32 and bool(_KEEP_ALIVE_RE.fullmatch(value))))


def _validated_config_values(raw_values, subscription_keys) -> tuple[dict | None, str | None]:
    """Validate the generic set_config object completely before any state is changed."""
    if not isinstance(raw_values, dict):
        return None, "settings values must be an object"
    allowed = {*_CONFIG_BOOLEAN_KEYS, *_CONFIG_STRING_LIMITS, *_CONFIG_ENUMS,
               *_CONFIG_INTEGER_RANGES, "provider_capabilities", "subscription_engine",
               "ollama_keep_alive", "model_first_token_timeout_s", "dev_limits"}
    unknown = [key for key in raw_values if key not in allowed]
    if unknown:
        return None, f"unsupported settings key: {str(unknown[0])[:80]}"
    values = dict(raw_values)
    for key in _CONFIG_BOOLEAN_KEYS:
        if key in values and not isinstance(values[key], bool):
            return None, f"{key} must be true or false"
    for key, limit in _CONFIG_STRING_LIMITS.items():
        if key not in values:
            continue
        value = values[key]
        if (not isinstance(value, str) or len(value) > limit
                or any(ord(char) < 32 and not (key == "autonomous_gate" and char == "\t")
                       for char in value)):
            return None, f"{key} must be a bounded plain string"
    for key in ("subagent_base_url", "fallback_base_url", "subagent_fallback_base_url", "search_url"):
        value = values.get(key)
        if value and (any(char.isspace() for char in value) or mcp_url_has_credentials(value)):
            return None, f"{key} cannot contain whitespace or URL credentials"
    search_url = values.get("search_url")
    if search_url and not re.match(r"https?://[^/?#]+", search_url, re.IGNORECASE):
        return None, "search_url must be an http:// or https:// address"
    # Tabs are useful in a shell gate and were accepted by the prior contract; other controls are
    # neither executable text nor safe durable configuration.
    gate = values.get("autonomous_gate")
    if isinstance(gate, str) and any(ord(char) < 32 and char != "\t" for char in gate):
        return None, "autonomous_gate must be a single-line command string (\u2264512 chars)"
    for key, choices in _CONFIG_ENUMS.items():
        if key in values and (not isinstance(values[key], str) or values[key] not in choices):
            return None, f"{key} has an unsupported value"
    if "subscription_engine" in values:
        engine = values["subscription_engine"]
        if (not isinstance(engine, str) or (engine and engine not in subscription_keys)):
            return None, ("subscription_engine must be empty or one of: "
                          + ", ".join(subscription_keys))
    for key, (minimum, maximum) in _CONFIG_INTEGER_RANGES.items():
        if key not in values:
            continue
        value = values[key]
        if (isinstance(value, bool) or not isinstance(value, int)
                or not minimum <= value <= maximum):
            return None, f"{key} must be an integer from {minimum} to {maximum}"
    if values.get("pips_model"):
        from .pip_models import _MODEL_ID
        if not _MODEL_ID.fullmatch(values["pips_model"]) or "://" in values["pips_model"]:
            return None, "pips_model must be empty or a model's name, like qwen3:8b"
    if "model_first_token_timeout_s" in values:
        first = values["model_first_token_timeout_s"]
        if not (first == "auto" or (isinstance(first, int) and not isinstance(first, bool)
                                    and 0 <= first <= _FIRST_TOKEN_MAX_S)):
            return None, (f"model_first_token_timeout_s must be \"auto\" or whole seconds from 0 (no limit) "
                          f"to {_FIRST_TOKEN_MAX_S}")
    if "ollama_keep_alive" in values and not _keep_alive_ok(values["ollama_keep_alive"]):
        return None, ("ollama_keep_alive must be a duration Ollama takes (5m, 30m, 1h, 24h), "
                      "-1 to keep the model loaded until Ollama stops, or empty for Ollama's default")
    if "dev_limits" in values:
        # Dev Mode's limits (dgc/dev_mode.py): only capacity limits, each a whole number of 1 or more.
        if not isinstance(values["dev_limits"], dict):
            return None, "dev_limits must be an object"
        from .dev_mode import clean_limits
        kept, refused = clean_limits(values["dev_limits"])
        if refused:
            return None, refused[0]
        values["dev_limits"] = kept
    if "provider_capabilities" in values:
        capabilities = values["provider_capabilities"]
        from .llm import ProviderCapabilities
        known = frozenset(ProviderCapabilities.__dataclass_fields__)
        if (not isinstance(capabilities, dict) or len(capabilities) > len(known)
                or set(capabilities) - known
                or any(not isinstance(value, bool) for value in capabilities.values())):
            return None, "provider_capabilities must contain only known boolean feature overrides"
    return values, None


def _turn_payload_bytes(text, images, context, kind="prompt", pip_references=None) -> int:
    """Approximate the retained decoded queue payload with exact UTF-8 JSON bytes."""
    try:
        payload = [text, images, context]
        if pip_references:
            payload.append(pip_references)
        return len(json.dumps(payload, ensure_ascii=False,
                              separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError, UnicodeError):
        return _MAX_QUEUED_TURN_BYTES + 1


def _json_payload_bytes(value) -> int:
    try:
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                              allow_nan=False).encode("utf-8"))
    except (RecursionError, TypeError, ValueError, UnicodeError):
        return _MAX_MCP_ARGUMENT_BYTES + 1


def _mcp_url_has_credentials(value: str) -> bool:
    return mcp_url_has_credentials(value)


def _hear_user_saved(cmd: dict) -> None:
    """The person saved these files in the editor: noted here, and passed on to every other DGC working in
    a folder that holds them (a terminal `dgc` too), through each one's inbox (dgc/save_inbox.py)."""
    from . import command_watch, save_inbox
    paths = [str(path) for path in (cmd.get("paths") or []) if isinstance(path, str)]
    at = cmd.get("at")
    if not isinstance(at, (int, float)) or isinstance(at, bool):
        at = time.time()
    command_watch.note_saves(paths, at)
    save_inbox.forward(paths, at)


def _undo_question(agent, index) -> dict:
    """What Undo to point `index` would do with each file (CheckpointManager.undo_question), named as the
    Edited card names them; {} when the point can't say."""
    from . import command_watch
    command_watch.hear_saves()
    question = getattr(getattr(agent, "checkpoints", None), "undo_question", None)
    if not callable(question) or not isinstance(index, int):
        return {}
    try:
        plan = question(index, getattr(agent, "_turn_files_path", None))
    except Exception:                          # noqa: BLE001 -- the count still answers
        return {}
    return {"merged": plan["merged"][:500], "held": plan["held"][:500], "commands": plan["commands"][:500]}


def _saved_route(config) -> dict:
    """What Settings has saved as the default, whatever this chat moved to, for an editor to keep on an upgrade (its first
    saved provider must not take over a working model). Addresses and names only, never a key."""
    from .config import Config, DEFAULTS
    try:
        root = getattr(config, "project_root", None)
        saved = Config(project_root=root) if root is not None else config
        route = {key: str(saved.get(key, "") or "") for key in ("base_url", "model", "api_mode", "subscription_engine")}
    except Exception:                         # noqa: BLE001 -- a capability never costs a session its handshake
        return {}
    # An older first save wrote every default down: DGC's built-in model there is no choice anyone made.
    route["builtin"] = route["model"] == DEFAULTS["model"] and route["base_url"] == DEFAULTS["base_url"]
    return route


def _model_chosen(config) -> bool:
    """Config.model_chosen, true for a config that can't say (a fixture, a hand-made stand-in)."""
    chosen = getattr(config, "model_chosen", None)
    if not callable(chosen):
        return True
    try:
        return chosen() is not False
    except Exception:                         # noqa: BLE001 -- a capability never costs a session its handshake
        return True


def _request_fields(request_id: str | None) -> dict[str, str]:
    """Attach a correlation ID only when the optional command field was present and valid."""
    return {"request_id": request_id} if request_id else {}


# get_background_output: the tail it sends by default, and the most it ever sends.
_BACKGROUND_OUTPUT_DEFAULT_BYTES = 65_536
_BACKGROUND_OUTPUT_MAX_BYTES = 1 << 20
_MAX_BACKGROUND_SHELLS_LISTED = 256


def _output_tail(text: str, max_bytes: int) -> tuple[str, bool]:
    """The end of ``text``: at most ``max_bytes`` UTF-8 bytes that also fit one frame. (tail, cut)

    It starts on a whole character and never inside a ``[REDACTED]`` marker. The frame check is
    real: JSON writes a control character as six bytes, so a megabyte of terminal colour codes is
    about six on the wire -- past the 4 MB ceiling, where the emitter would send a placeholder
    instead of any output at all.
    """
    from .redaction import REDACTED
    data = text.encode("utf-8", "replace")
    limit = min(len(data), max(0, int(max_bytes)))
    budget = int(MAX_EVENT_BYTES * 0.9) - 4096     # room for the envelope and the other fields
    while True:
        tail = data[len(data) - limit:].decode("utf-8", "ignore")
        size = len(json.dumps(tail, ensure_ascii=False).encode("utf-8"))
        if size <= budget or limit == 0:
            break
        limit = max(0, min(limit - 1, limit * budget // size))
    if len(tail) < len(text) and text.endswith(tail):
        start = len(text) - len(tail)
        marker = text.find(REDACTED, max(0, start - len(REDACTED) + 1))
        if 0 <= marker < start:
            tail = text[marker + len(REDACTED):]
    return tail, len(tail) < len(text)


def _prompt_thread_title(text: str) -> str:
    """Create an immediate, stable editor thread label without another model request."""
    clean = re.sub(r"\s+", " ", _strip_editor_context(str(text or ""))).strip()
    clean = re.sub(r"^[#>*`\-\s]+", "", clean).strip()
    if not clean:
        return ""
    if len(clean) <= 60:
        return clean
    return clean[:57].rstrip(" ,.;:-") + "…"


# The instruction behind the editor's Continue card, sent after DGC's backend stopped in the middle
# of an ordinary turn. The user clicked a button, they did not type this, so it travels as
# turn_start kind "continue" and history replays it as a marker, found by this first sentence.
TURN_CONTINUE_MARKER = "DGC's backend stopped during the previous turn, before it finished."
TURN_CONTINUE_PROMPT = (
    f"{TURN_CONTINUE_MARKER} Continue that turn from the current session state. Look at the most "
    "recent tool results (and the task list, if one is open) before acting; do not redo a step "
    "that already completed, and re-check anything the stop may have left half-done -- a partial "
    "install, an edit in progress, or a server or background command that is no longer running.")


class _Shutdown(Exception):
    pass


class _ReadEnded(BaseException):
    """We ended our own command read: a handover was granted, or the window was given up on.

    A blocked ``readline`` cannot be ended by closing the stream from another thread -- CPython's
    ``BufferedReader.close()`` takes the same lock the blocked reader holds, so the CLOSER blocks
    too and the reader comes out only when the next byte happens to arrive. A signal we send
    ourselves does interrupt it, and this is what its handler raises. BaseException for the same
    reason ``_Terminated`` is one.
    """


class _Terminated(BaseException):
    """SIGTERM/SIGHUP reached the serve loop. BaseException on purpose: the per-command
    `except Exception` must not swallow the one signal that means "stop now"."""

    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = int(signum)


def _claim_command_pipe(stream=None):
    """Take the editor's command pipe off fd 0 so no child process can touch it.

    `dgc serve` reads its commands from the pipe on fd 0, and every child it starts -- the bash
    tool's commands above all -- used to inherit that same pipe. A Node child (npm, npx, vite,
    next) switches an inherited stdin to O_NONBLOCK the moment it looks at `process.stdin`, and
    the flag lives on the pipe itself, so it changed OUR read too: `readline()` on a non-blocking
    pipe with nothing in it returns b'', which read as end of input, and the backend exited 0 with
    the editor still alive. A child that reads stdin (`head -n 1`) could also swallow the user's
    Stop or an approval.

    So: keep a private, non-inheritable duplicate of the pipe for ourselves, point fd 0 at
    /dev/null for everyone else, and make sure our copy blocks (a flip that happened before we
    started is undone here). Returns ``(reader, note)``; the reader is the original stream when
    the pipe could not be claimed (no file descriptor, a platform that refuses), and the note says
    which happened, for the crash log.
    """
    stream = sys.stdin if stream is None else stream
    try:
        fd = stream.fileno()
    except (AttributeError, OSError, ValueError):
        return stream, "command pipe not claimed: stdin has no file descriptor"
    try:
        private = os.dup(fd)                   # PEP 446: not inherited by any child
    except OSError as exc:
        return stream, f"command pipe not claimed: {exc}"
    try:
        reader = os.fdopen(private, "rb")
    except OSError as exc:
        try:
            os.close(private)
        except OSError:
            pass
        return stream, f"command pipe not claimed: {exc}"
    try:
        os.set_blocking(private, True)
    except (OSError, AttributeError):
        pass                                   # Windows pipes before 3.12; the guard still reads
    try:
        null = os.open(os.devnull, os.O_RDONLY)
        try:
            os.dup2(null, fd)
        finally:
            os.close(null)
    except OSError as exc:
        # We still read our own duplicate, so a flip is caught by the guard in _command_lines;
        # children simply keep sharing the pipe, as they did before.
        return reader, f"command pipe read privately, but fd 0 is still shared: {exc}"
    return reader, "command pipe claimed (fd 0 → /dev/null)"


def _restore_blocking(binary) -> bool:
    """True when the reader's descriptor was non-blocking and has just been made blocking again."""
    try:
        fd = binary.fileno()
        if os.get_blocking(fd):
            return False
        os.set_blocking(fd, True)
        return True
    except (AttributeError, OSError, ValueError):
        return False                           # no descriptor (BytesIO) or a platform without it


class _PipeWatch:
    """What the command pipe did while we read it, for the line that says why the loop ended."""

    LIMIT_PER_SECOND = 50                      # restores in one second before we stop reading
    NOTED = 10                                 # restores written to the log one by one

    def __init__(self, note=None):
        self.restores = 0
        self.gave_up = False
        self._note = note
        self._recent: list[float] = []

    def restored(self) -> bool:
        """Count one restore; False once something is flipping the flag faster than we can read."""
        now = time.monotonic()
        self.restores += 1
        self._recent = [at for at in self._recent if now - at < 1.0]
        self._recent.append(now)
        if self._note is not None and self.restores <= self.NOTED:
            try:
                self._note("command pipe was non-blocking (a process changed it); restored"
                           + (f" (×{self.restores})" if self.restores > 1 else ""))
            except Exception:
                pass
        if len(self._recent) > self.LIMIT_PER_SECOND:
            self.gave_up = True
            return False
        return True

    def describe(self) -> str:
        if self.gave_up:
            return f"non-blocking, gave up after {self.restores} restores"
        return f"non-blocking-restored×{self.restores}" if self.restores else "blocking"


def _command_lines(stream, watch: _PipeWatch | None = None):
    """Yield bounded UTF-8 command lines and recover after an oversized/malformed frame.

    An empty read ends the stream only when the pipe is blocking. On a non-blocking pipe b'' means
    "nothing yet" and a line without its newline means "the rest has not arrived", so the reader
    restores blocking mode and keeps reading instead of treating either as end of input.
    """
    binary = getattr(stream, "buffer", None)
    if binary is None and isinstance(stream, io.BufferedIOBase):
        binary = stream                        # the private reader _claim_command_pipe returns
    if binary is None:  # StringIO and other test/embedded text streams
        for line in stream:
            if len(line.encode("utf-8")) > MAX_COMMAND_BYTES:
                yield None, f"command frame exceeded {MAX_COMMAND_BYTES} bytes"
            else:
                yield line, None
        return
    watch = watch if watch is not None else _PipeWatch()

    def read_line(limit: int) -> bytes | None:
        raw = binary.readline(limit)
        while len(raw) < limit and not raw.endswith(b"\n") and _restore_blocking(binary):
            if not watch.restored():
                return None
            raw += binary.readline(limit - len(raw))
        return raw

    while True:
        raw = read_line(MAX_COMMAND_BYTES + 1)
        if not raw:
            return
        if len(raw) > MAX_COMMAND_BYTES:
            while raw and not raw.endswith(b"\n"):
                raw = read_line(MAX_COMMAND_BYTES + 1)
            yield None, f"command frame exceeded {MAX_COMMAND_BYTES} bytes"
            if watch.gave_up:
                return
            continue
        try:
            yield raw.decode("utf-8"), None
        except UnicodeDecodeError:
            yield None, "command frame was not valid UTF-8"


# A restored turn must be built by the same code that builds a live one, so history is not a
# second projection with its own rules -- it is the live event vocabulary, replayed. Anything in
# this set is a turn fragment: it is meaningless without the ``turn_start`` above it.
def _history_steering_texts(message: dict) -> list[str] | None:
    """The messages a saved ``<user-interjection>`` folded together, as the user wrote them, or None
    when ``message`` is not one. Each keeps its own bubble on replay (``_dgc_steering`` records where
    one ends; an older save without it is one message)."""
    from .workflows import display_prompt, steering_body
    content = message.get("content")
    parts = content if isinstance(content, list) else [{"type": "text", "text": content}]
    text = "".join(str(part.get("text") or "") for part in parts
                   if isinstance(part, dict) and part.get("type") == "text")
    body = steering_body(text)           # any version of the wrapper's wording
    if body is None:
        return None
    recorded = message.get("_dgc_steering")
    pieces = ([str(piece) for piece in recorded[:32] if isinstance(piece, str)]
              if isinstance(recorded, list) and recorded else [body])
    texts = [display_prompt(_strip_editor_context(piece)).strip()[:50_000] for piece in pieces]
    texts = [piece for piece in texts if piece] or [""]
    if isinstance(content, list) and any(isinstance(part, dict) and part.get("type") == "image_url" for part in content):
        texts[-1] = (texts[-1] + " 📷").strip()
    return texts


def _history_written_at(message) -> float | None:
    """When a saved prompt was sent or reply written (``_dgc_at``, agent._written_at), if it is a time at all.
    A session saved before DGC kept these has none, and the chat then shows no time for that message."""
    at = message.get("_dgc_at") if isinstance(message, dict) else None
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at):
        return None
    return float(at) if 946_684_800 <= at <= time.time() + 172_800 else None   # 2000 .. two days ahead


def _history_turn_trace(value) -> dict | None:
    """A saved turn's Trace, checked before it reaches the wire: a hand-edited session must not become a bad event."""
    from .reply_trace import validated
    trace = validated({key: item for key, item in value.items() if key not in ("id", "model")}) if isinstance(value, dict) else None
    if trace is None:
        return None
    return {**trace, "id": str(value.get("id") or "")[:40], "model": str(value.get("model") or "")[:80]}


_TURN_FILE_STATUSES = ("new", "modified", "deleted")


def _history_turn_files(value) -> dict | None:
    """A saved turn's Edited card (``_dgc_turn_files``, Agent._settle_turn_files), checked field by
    field before it reaches the wire: the session file is private, but a hand-edited or damaged one
    must not become an event the protocol refuses. None when it is not one."""
    if not isinstance(value, dict) or not isinstance(value.get("files"), list):
        return None

    def count(raw) -> int | None:
        return raw if isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw <= 10**9 else None

    files = []
    for row in value["files"][:500]:
        if not isinstance(row, dict):
            return None
        path, status = row.get("path"), row.get("status")
        additions, deletions = count(row.get("additions")), count(row.get("deletions"))
        if (not isinstance(path, str) or not 0 < len(path) <= 4096 or "\0" in path
                or status not in _TURN_FILE_STATUSES or additions is None or deletions is None
                or not isinstance(row.get("counted"), bool)):
            return None
        if (row.get("outside", False) not in (True, False) or row.get("undoable", True) not in (True, False)
                or row.get("command", False) not in (True, False)
                or row.get("by_command", False) not in (True, False)
                or row.get("limit", "") not in ("", "size", "count", "budget")):
            return None
        files.append({"path": path, "additions": additions, "deletions": deletions,
                      "counted": row["counted"], "status": status,
                      **({"outside": True} if row.get("outside") is True else {}),
                      **({"command": True} if row.get("command") is True else {}),
                      **({"by_command": True} if row.get("by_command") is True else {}),
                      **({"limit": row["limit"]} if row.get("limit") in ("size", "count", "budget") else {})})
    total = count(value.get("total"))
    out = {"files": files, "total": max(total if total is not None else 0, len(files))}
    index, preview = count(value.get("checkpoint_index")), value.get("checkpoint_preview")
    if index is not None and isinstance(preview, str) and len(preview) <= 200:
        out["checkpoint_index"], out["checkpoint_preview"] = index, preview
    if value.get("git_moved") is True:
        out["git_moved"] = True
    return out


# The prompt outline (`get_outline`): every prompt of a session, for the editor's prompt rail.
OUTLINE_PROMPTS = 4000          # the latest prompts an outline lists: well inside one frame
OUTLINE_CHARS = 160             # of each prompt's words


def _outline_words(text) -> str:
    """A prompt's first words, spaces tidied and its image mark left out; one that is only an image says so."""
    raw = str(text or "")
    words = " ".join(raw.replace("📷", " ").split())
    if not words and "📷" in raw:
        words = "Image"
    return words[:OUTLINE_CHARS]


def outline_prompts(items, archived=()) -> list[dict]:
    """Every prompt of a session, oldest first, as {id, text, at?, archived?}: the ones compaction archived
    (``sessions.load_recall`` rows), then each one a history replay (``Backend._history``) opens a turn with.

    A replayed prompt's id is the id of the turn it opens in that replay ("h3", or a running turn's own id),
    so an editor can tell which of them it has on screen; an archived one's is "a<n>", the n-th prompt of the
    archive. ``at`` is when it was sent (seconds since 1970), when the session saved it."""
    prompts: list[dict] = []
    for row in archived or ():
        if isinstance(row, dict) and row.get("who") == "user":
            words = _outline_words(row.get("body"))
            if words:
                prompts.append({"id": f"a{len(prompts)}", "text": words, "archived": True})
    last = None
    for item in items or ():
        if not isinstance(item, dict):
            continue
        if item.get("type") == "turn_start":
            last = None
            words = _outline_words(item.get("prompt")) if item.get("kind", "prompt") == "prompt" else ""
            if words and isinstance(item.get("turn_id"), str) and item["turn_id"]:
                last = {"id": item["turn_id"], "text": words}
                prompts.append(last)
        elif last is not None and item.get("role") == "time" and item.get("of") == "prompt":
            at = item.get("at")
            if isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at):
                last["at"] = at
            last = None
    return prompts[-OUTLINE_PROMPTS:]


def _history_vision_items(seen) -> list:
    """The view_image card DGC drew when a vision model looked at a prompt's attachments for a
    model that cannot see (``_dgc_vision`` on the prompt's message), as live tool events."""
    if not isinstance(seen, dict) or not str(seen.get("text") or "").strip():
        return []
    call_id = str(seen.get("call_id") or "")[:64] or None
    count = seen.get("images") if isinstance(seen.get("images"), int) and seen.get("images") > 0 else 1
    model, origin = str(seen.get("model") or "")[:512], str(seen.get("origin") or "")[:128]
    args = {"path": "attached image" if count == 1 else f"{count} attached images",
            "via": f"{model} ({origin})" if origin else model,
            "question": str(seen.get("question") or "")[:500]}
    output = str(seen.get("output") or "") or f"{args['via']} looked at the attachments:\n\n{seen['text']}"
    output = output[:4000] + ("\n[Earlier tool output truncated]" if len(output) > 4000 else "")
    is_diff, diff = split_diff(output)          # the same pure reading the live tool_result made
    return [{"type": "tool_call", "call_id": call_id, "name": "view_image", "args": args,
             "summary": arg_summary("view_image", args)},
            {"type": "tool_result", "call_id": call_id, "name": "view_image", "output": output,
             "is_error": tool_output_is_error(output), "is_diff": is_diff, "diff": diff}]


def _history_seeing_items(asked) -> list:
    """DGC's own question card for a picture the session's model couldn't see (dgc/seeing.py, ``_dgc_seeing_asked`` on
    the prompt's message), as it was drawn live: the step, its answer, and what it said."""
    if not isinstance(asked, dict):
        return []
    call_id = str(asked.get("call_id") or "")[:64] or None
    resolved = _options_resolved_item(asked, call_id)
    if resolved is None:
        return []
    from .questions import format_result
    output = format_result(resolved["questions"], {"outcome": resolved["outcome"], "answers": resolved.get("answers") or {}})
    args = {"questions": resolved["questions"]}
    return [{"type": "tool_call", "call_id": call_id, "name": "propose_options", "args": args,
             "summary": arg_summary("propose_options", args)},
            resolved,
            {"type": "tool_result", "call_id": call_id, "name": "propose_options", "output": output[:4000],
             "is_error": False, "is_diff": False, "diff": None}]


_MID_TURN_ITEMS = ("permission_decision", "text_delta", "thinking_delta", "thinking_end", "stream_end",
                   "tool_call", "tool_result", "tool_denied", "tool_images", "files_ready", "mcp_app_card", "options_resolved",
                   "model_retry", "monitor_event", "agent_report", "turn_activity", "turn_eta", "turn_files", "turn_end")


# How long a backend keeps running with no word from its editor before it decides the window is
# gone. Only ever applied to an editor that pings in the first place, and never while there is
# work in flight.
#
# This exists because a backend cannot tell "my window closed" from "my user is thinking". Its
# stdin stays open as long as the *process* that spawned it lives, and an editor can leave that
# process behind: a Cursor reload on a test machine left an extension host alive for 25 hours with
# its `dgc serve` child still holding the session lease, so every new window was refused with
# "this session has an active turn in another DGC process" and no way out. The parent was alive,
# so every liveness check we had said everything was fine.
ABANDONED_AFTER_S = 15 * 60.0
ABANDON_CHECK_EVERY_S = 30.0
# How long an editor must be silent before this backend will hand its session to a window that is
# ASKING for it. Deliberately far shorter than ABANDONED_AFTER_S, which governs ending ourselves
# with nobody waiting and is right to be conservative.
#
# 0.44.0 used the 15-minute figure for both, and that made the takeover useless for the case it
# exists for: a window reloads (network drop, Reload Window), the old backend keeps the session,
# and the new window is told "its editor window is still connected" because the old editor had
# only been quiet for seconds. A user hit exactly this and still had to wait.
#
# The editor pings every 60s (backend.ts LIVENESS_PING_MS), so a live one is never silent for two
# whole intervals. Missing two is strong evidence it is gone, and someone is waiting.
TAKEOVER_SILENCE_S = 125.0
# How often the CHAT PANEL says it is on screen (editors/vscode/media/main.js
# EDITOR_ALIVE_EVERY_MS). Six of these fit inside TAKEOVER_SILENCE_S, which is the tolerance that
# matters: a backgrounded window's timers can be throttled to once a minute, and losing a live
# session to a throttled renderer would be the same bug in the opposite direction.
EDITOR_HEARTBEAT_S = 20.0
# Extra patience for the one state where a live window legitimately has no renderer: the user
# unchecked the DGC view, so VS Code disposed it and the extension host said so. Bounded, and
# deliberately so. The host cannot prove its window is still there -- no API tells an orphaned
# extension host that it was orphaned -- so this is a claim, not evidence. If a window reload ever
# delivers the same view disposal on its way out, an orphan gets one extra minute, not forever.
CLOSED_VIEW_GRACE_S = 60.0


class _EditorLiveness:
    """Ends the backend when the editor that owns it has plainly gone away.

    Armed only by an editor that pings: an older build never sends one, so it keeps the previous
    behaviour of living until its stdin closes. While armed, a window that has said nothing for
    ``ABANDONED_AFTER_S`` is treated as closed -- but only if nothing is in flight. Anything the
    user would be sad to lose keeps the backend alive indefinitely: a running turn, an armed
    monitor, a detached sub-agent, an open goal.

    Ending is deliberately done by closing the command stream rather than by signalling ourselves.
    The read loop already treats that as end of input, so the usual shutdown runs, the transcript
    is persisted and the session lease is released -- exactly as if the editor had gone.
    """

    def __init__(self, backend, stream, *, after: float = ABANDONED_AFTER_S,
                 every: float = ABANDON_CHECK_EVERY_S, wake=None) -> None:
        self.backend = backend
        self.stream = stream
        self.after = after
        self.every = every
        self.armed = False
        self.abandoned = False
        self.idle_for = 0.0
        self._last = time.monotonic()
        # A SECOND clock, and the only one a takeover is decided on once it exists. `_last` is any
        # traffic, which an extension host left behind by a window reload keeps producing on a
        # timer of its own -- that is the 25-hour stranded session, and no statement that host can
        # make distinguishes it from a live one, because nothing tells it that it was orphaned. A
        # statement from the chat panel's own webview does distinguish them: the renderer of a
        # reloaded window is gone and cannot send one. None until one arrives.
        self._last_renderer: float | None = None
        self._view_closed_at: float | None = None    # the host says the view was disposed
        self.stood_down = False                      # we handed over, rather than gave up
        self.wake = wake                             # how to get the read loop out of a blocked read
        self._closer: threading.Thread | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def pinged(self) -> None:
        with self._lock:
            self.armed = True
            self._last = time.monotonic()

    def saw_command(self) -> None:
        """Any command at all counts as the editor being alive, not only a ping."""
        with self._lock:
            self._last = time.monotonic()

    def editor_state(self, *, source: str, view: str) -> None:
        """Record what the editor says is on screen, and WHO saw it.

        ``source == "renderer"`` is the only evidence that a window exists, so it is the only thing
        that moves the takeover clock. A host saying its view was disposed is a claim about a
        window it cannot see; it counts as traffic, and it buys ``CLOSED_VIEW_GRACE_S`` and no more.
        """
        with self._lock:
            self.armed = True
            self._last = time.monotonic()
            if source == "renderer":
                self._last_renderer = self._last
                self._view_closed_at = None
            elif view == "closed":
                self._view_closed_at = self._last

    def attached(self) -> None:
        """A window attached through the socket (dgc/serve_detach.py). It counts as just heard
        from, and as on screen until its own heartbeats take over: an automatic attach from yet
        another window must not take the session straight back from one that just took it."""
        with self._lock:
            now = time.monotonic()
            self._last = now
            self._last_renderer = now
            self._view_closed_at = None

    def working(self) -> str:
        """Name the work that should keep this backend alive, or '' when there is none."""
        across_chats = getattr(self.backend, "keepalive_reason", None)   # a Host: any of its chats
        if callable(across_chats):
            return across_chats()
        return _work_keeping_alive(self.backend)

    def _expired(self) -> bool:
        with self._lock:
            if not self.armed:
                return False
            self.idle_for = time.monotonic() - self._last
            return self.idle_for > self.after

    def window_silence(self) -> tuple[float, str]:
        """How long the window behind this connection has given no sign of being there, and which
        sign stopped. Any traffic counts, until a chat panel has spoken: from then on the panel's own
        word is what counts, unless the host said the view was closed (a panel the user hid), which
        an extension host left behind by a reload never does. 0.0 for an editor that never pinged."""
        with self._lock:
            if not self.armed:
                return 0.0, ""
            now = time.monotonic()
            quiet = now - self._last
            renderer, closed = self._last_renderer, self._view_closed_at
        if renderer is not None and (closed is None or closed < renderer) and now - renderer > quiet:
            return now - renderer, "its window's chat panel stopped answering"
        return quiet, "its editor stopped answering"

    def _owned_by_switchboard(self) -> bool:
        """An editor that opted in to running without a window: dgc/serve_detach.py decides how long
        this process lives (it makes a silent window's connection windowless, and the windowless rules
        take it from there), so this watchdog never ends it on its own."""
        board = getattr(self.backend, "switchboard", None)
        return bool(getattr(board, "opted_in", False))

    def check(self) -> bool:
        """One evaluation. Returns True when it ended the backend, for the tests to drive."""
        if self.abandoned or not self._expired():
            return False
        if self._owned_by_switchboard():
            return False
        if self.working():
            return False
        self.abandoned = True
        self._end_stream()
        return True

    def run(self) -> None:
        while not self._stop.wait(self.every):
            try:
                if self.check():
                    return
            except Exception:
                return                   # a watchdog must never be the thing that kills a session

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self.run, name="editor-liveness", daemon=True)
        thread.start()
        return thread

    def editor_gone(self) -> bool:
        """Has the editor that owns this backend plainly stopped talking to us?

        The exact test the watchdog ends a backend on: it is about to end ITSELF with nobody
        waiting, so it is right to be slow and sure.
        """
        return self._expired()

    def silent_for(self) -> float:
        """Seconds since the editor last said anything; 0.0 while it has never pinged."""
        with self._lock:
            if not self.armed:
                return 0.0
            self.idle_for = time.monotonic() - self._last
            return self.idle_for

    def editor_gone_for_takeover(self) -> tuple[bool, float]:
        """Whether to hand this session over NOW, and how many seconds are left if not.

        A different, faster question than `editor_gone`: someone is waiting at a keyboard, so the
        15-minute figure is the wrong one. See TAKEOVER_SILENCE_S.
        """
        with self._lock:
            if not self.armed:
                return False, 0.0       # never pinged: an older editor, judged as before
            renderer_last = self._last_renderer
            closed_at = self._view_closed_at
        if renderer_last is None:
            # No renderer has ever spoken to us: an older extension, which pings from its host and
            # knows nothing about `editor_state`. Judge it exactly as it shipped.
            quiet = self.silent_for()
            return quiet > TAKEOVER_SILENCE_S, max(0.0, TAKEOVER_SILENCE_S - quiet)
        self.silent_for()               # keep `idle_for` current for describe() and the end line
        quiet = time.monotonic() - renderer_last
        budget = TAKEOVER_SILENCE_S
        if closed_at is not None and closed_at >= renderer_last:
            budget += CLOSED_VIEW_GRACE_S
        return quiet > budget, max(0.0, budget - quiet)

    def renderer_on_screen(self) -> bool:
        """A chat panel said it was on screen recently enough to still believe it.

        The refusal a peer gets depends on this. Without it every refusal counted down and promised
        "send this again and it will be handed over" -- said, for two minutes at a stretch, about a
        window the person is looking at. Two heartbeats of tolerance, so one dropped tick does not
        turn a live window into a countdown. A view the host reported disposed does not count: there
        is no panel on screen then, only a window that may or may not still be there.
        """
        with self._lock:
            last = self._last_renderer
            closed_at = self._view_closed_at
        if last is None or (closed_at is not None and closed_at >= last):
            return False
        return (time.monotonic() - last) < 2 * EDITOR_HEARTBEAT_S

    def _close_stream(self) -> None:
        try:
            self.stream.close()          # the read loop treats this as end of input
        except Exception:
            pass

    def _end_stream(self) -> None:
        """Get the read loop out of its blocking read, by the fastest route available.

        Closing the stream is NOT that route. CPython's ``BufferedReader.close()`` takes the same
        lock a blocked ``readline`` holds, so the closer blocks too and the reader wakes only when
        the next byte happens to arrive: with a 60s editor ping that is ~30s on average and 60s at
        worst, against the 25s the asking backend waits (``agent._RECLAIM_WAIT_S``) -- so a granted
        takeover usually missed its own window. A signal we send ourselves does interrupt the read.
        The close stays as the fallback for a platform with no signal to send, and it runs on its
        own thread so that whoever stood us down is never the thread that blocks.
        """
        if self.wake is not None:
            try:
                self.wake()
                return
            except Exception:
                pass                     # fall through to the close
        self._closer = threading.Thread(target=self._close_stream, name="dgc-stream-close",
                                        daemon=True)
        self._closer.start()

    def stand_down(self) -> bool:
        """End the backend because another window asked for this session.

        The same ending as abandonment, without the in-flight veto that ``check`` applies. It is
        only ever reached once the editor has already gone, so the work that veto protects has no
        audience left -- and the alternative is that the window someone IS watching waits forever.

        Someone is at a keyboard waiting on this, so it must not block: see ``_end_stream``.
        """
        self.abandoned = True
        self.stood_down = True
        self._end_stream()
        return True

    def stop(self) -> None:
        self._stop.set()

    def describe(self) -> str:
        return (f"no editor traffic for {self.idle_for:.0f}s "
                f"(gives up after {self.after:.0f}s)")


def _work_keeping_alive(backend) -> str:
    """Name the work that should keep this backend alive, or '' when there is none."""
    if _safe_busy(backend):
        return "a turn is running"
    agent = getattr(backend, "agent", None)
    try:
        monitors = getattr(agent, "monitors", None)
        if monitors is not None and (monitors.running() or monitors.pending_count()):
            return "background monitors are live"
    except Exception:
        return "monitor state is unreadable"      # fail safe: stay alive rather than guess
    try:
        if getattr(agent, "_detached_jobs", None):
            return "a detached sub-agent is still working"
        if any(run.state == "running" for run in (getattr(agent, "_troupes", None) or {}).values()):
            return "a troupe is still working"
    except Exception:
        return "sub-agent state is unreadable"
    try:
        if getattr(agent, "goal", ""):
            return "a goal is still open"
    except Exception:
        return "goal state is unreadable"
    return ""


def _let_go_owner(chat) -> None:
    """A chat closed: its session is free for another window or a terminal (the process may go on)."""
    try:
        chat.agent.release_session_owner()
    except Exception:
        pass


def _busy_for_note(backend) -> bool:
    """Is a turn in flight, for a process's note and the heartbeat that writes it: answered without waiting. A turn
    lock held for more than a moment (a turn starting or ending, or one that is stuck) counts as working; waiting on
    it froze the heartbeat of a process whose turn was deadlocked, and its note was then deleted (13 Nov)."""
    try:
        lock_of = getattr(backend, "_turn_state_lock", None)
        if not callable(lock_of):
            return bool(backend._busy())            # a chat with no turn lock of its own (a stand-in)
        lock = lock_of()
        if not lock.acquire(timeout=0.25):
            return True
        try:
            return bool(backend._busy())
        finally:
            lock.release()
    except Exception:
        return False


def _safe_busy(backend) -> bool:
    """Is a turn in flight? Never let a status read break the log line that reports it."""
    try:
        return bool(backend._busy())
    except Exception:
        return False


def _goal_turn_label(number) -> str:
    """A goal's own turn, as the editor draws it: "Goal · turn 3"."""
    return f"Goal · turn {int(number)}"


def _goal_scaffold(content: str, message: dict | None = None) -> str:
    """The label for a goal-continuation prompt DGC wrote as the user, or "" if a person typed it.

    Matched by CONTENT, not equality: goal attachments and staged editor context are prepended to
    these prompts, so an exact comparison missed every one of them and the whole objective came
    back in the transcript as something the user had apparently just sent.
    """
    from .goals import AUTO_RESUME_MARKER, CYCLE_MARKER, RESUME_PROMPT
    text = str(content or "")
    if AUTO_RESUME_MARKER in text:
        return "Retried the standing goal after the last attempt stopped"
    if CYCLE_MARKER in text:
        number = (message or {}).get("_dgc_goal_turn")
        if isinstance(number, int) and not isinstance(number, bool) and 1 < number <= 1_000_000:
            return _goal_turn_label(number)
        return "Continued the standing goal"
    if RESUME_PROMPT[:60] in text:
        return "Resumed the standing goal"
    return ""


def _history_saved_args(raw) -> dict:
    """The saved tool arguments decoded to the object live dispatch handed the UI (every argument in
    its own JSON type: an array stays an array, a JSON-encoded string stays that string), or {}."""
    value = raw
    if not isinstance(value, dict):
        try:
            value = json.loads(str(raw or "") or "{}")
        except (TypeError, ValueError, RecursionError):
            return {}
    return value if isinstance(value, dict) else {}


# (string characters, list items, object keys, depth) for one replayed argument, loosest first.
_HISTORY_ARG_TIERS = ((1000, 64, 32, 6), (200, 16, 16, 4), (40, 8, 8, 3), (12, 4, 4, 2))
# A collection argument is re-bounded more tightly until its JSON fits this many bytes. A replayed
# card needs no more (it shows the summary, read from the whole arguments), and the snapshot's 1 MB
# budget is shared by every turn: a multi_edit's edits at full size would restore a few dozen calls.
_HISTORY_COLLECTION_BYTES = 2000


def _history_bounded(item, depth: int = 0, tier=_HISTORY_ARG_TIERS[0]):
    text_cap, list_cap, key_cap, depth_cap = tier
    if isinstance(item, str):
        return item[:text_cap] + ("…" if len(item) > text_cap else "")
    if isinstance(item, bool) or item is None or isinstance(item, (int, float)):
        return item
    if depth >= depth_cap:
        text = json.dumps(item, ensure_ascii=False, default=str)
        return text[:text_cap] + ("…" if len(text) > text_cap else "")
    if isinstance(item, list):
        return [_history_bounded(value, depth + 1, tier) for value in item[:list_cap]]
    if isinstance(item, dict):
        return {str(key)[:64]: _history_bounded(value, depth + 1, tier)
                for key, value in list(item.items())[:key_cap]}
    return str(item)[:text_cap]


def _history_bounded_argument(item):
    if not isinstance(item, (list, dict)):
        return _history_bounded(item)
    for tier in _HISTORY_ARG_TIERS:
        bounded = _history_bounded(item, 0, tier)
        if len(json.dumps(bounded, ensure_ascii=False, default=str).encode("utf-8")) <= _HISTORY_COLLECTION_BYTES:
            break
    return bounded


def _history_args(raw) -> dict:
    """The saved tool arguments as a bounded object, so a replayed card shows what a live one did.

    Live dispatch hands the UI the arguments as decoded JSON (``redact_value`` of the call's object),
    so an array argument is an array there. Replay keeps each argument's JSON type the same way,
    bounding only size (16 keys, 1000-character top-level strings, and each array or object argument
    tightened until its JSON is about 2 KB), instead of turning a list into its JSON text."""
    return {str(key)[:64]: _history_bounded_argument(item)
            for key, item in list(_history_saved_args(raw).items())[:16]}


def _options_resolved_item(record, call_id, *, allow_empty: bool = False) -> dict | None:
    """One replayed ``options_resolved`` from a saved ``_dgc_decision`` record (None if unusable)."""
    from .questions import OUTCOMES
    if not isinstance(record, dict):
        return None
    outcome = record.get("outcome")
    questions = record.get("questions")
    if outcome not in OUTCOMES or not isinstance(questions, list) or (not questions and not allow_empty):
        return None
    item = {"type": "options_resolved", "id": None, "call_id": call_id,
            "outcome": outcome, "questions": questions[:4]}
    answers = record.get("answers")
    if outcome == "answered" and isinstance(answers, dict):
        item["answers"] = answers
    return item


def _plugin_names() -> dict:
    from .plugins import server_display_names
    return server_display_names()


def permission_choices(name: str) -> list[str]:
    """The answers a ``permission_request`` takes, its card's buttons (ready.capabilities.permission_choices): a DGC
    Router change and a look on the network ask every time, and so does a call the user's own ask rule asks about
    (interaction_offers_always), so theirs has no "always" (one sent anyway counts as once)."""
    return (["once", "deny"] if name in NO_ALWAYS_TOOLS or not interaction_offers_always()
            else ["once", "always", "deny"])


def helper_connections(raw) -> list:
    """set_helper_connections' list as DGC keeps it: [{id, name, host, kind}], at most 30, names and hosts only."""
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        ident, name = str(item.get("id") or "").strip()[:120], " ".join(str(item.get("name") or "").split())[:80]
        if not ident or not name:
            continue
        out.append({"id": ident, "name": name, "host": str(item.get("host") or "")[:200],
                    "kind": "cli" if item.get("kind") == "cli" else "api"})
        if len(out) >= 30:
            break
    return out


def with_plugin_levels(rows: list, config) -> list:
    """Each plugin row with what it may do without asking (plugins.permission), for its page in Settings: only a plugin
    with a hosted server turned on (pip_plugins.installed), the only kind a level acts on. `moves_money`: it can't be
    Never ask. Work honours Always ask (every call asks, in every mode); Pips honour every level."""
    try:
        from .pip_plugins import installed, level
        infos = installed(config)
    except Exception:  # noqa: BLE001 -- the rows as they were
        return rows
    for row in rows:
        info = infos.get(row.get("name")) if isinstance(row, dict) and row.get("installed") else None
        if info is not None:
            row["permission"] = level(row["name"], info)
            row["moves_money"] = bool(info.get("money"))
    return rows


def permission_request_fields(name: str, args: dict, call_id, preview_root) -> dict:
    """A ``permission_request`` event's fields (bar its id): what the editor, or a phone watching
    a terminal session, shows on the card."""
    # A DGC Router change carries its own diff (it is the user's settings, not a project file): shown with no root.
    preview = edit_preview(name, args, preview_root) if (preview_root or name == "router_update") else ""
    return dict(call_id=call_id, name=name, args=args,
                command=(args.get("command") if name in ("bash", "monitor") else None),
                summary=arg_summary(name, args, preview_root), diff=preview or None,
                suggested_rule=str(rule_for(name, args)), choices=permission_choices(name))


class HeadlessUI:
    """The AgentUI seam, realized as NDJSON events + blocking request round-trips."""

    # The editor renders bounded dgc-ui cards; a terminal CLI has no renderer for them.
    generative_ui_supported = True

    # The editor routes a typed `/todo clear` to `clear_todos` (and has Clear on its Tasks row), so
    # text that tells the user how to drop a checklist may name the command here too.
    todo_clear_hint = "/todo clear"

    def __init__(self, emitter: Emitter, pending: PendingRequests,
                 approval_timeout_s: float = 300.0):
        self.em = emitter
        self.pending = pending
        self.approval_timeout_s = max(0.01, float(approval_timeout_s))
        self.cancelled = None
        self._rule_hook = None          # set by Backend to persist an allow rule
        self._rule_override: dict = {}   # tool -> explicit rule string the IDE dictated
        self.plan_feedback = ""         # one-shot feedback consumed by Agent after rejection
        self.deny_reason = ""           # the editor's note on a denial, consumed by Agent
        self.preview_root = None        # project root for edit previews on approval cards
        # Per-turn prose identity. The panel must not have to guess which block was the answer,
        # so every prose block that actually streamed gets an id and the turn carries the id it
        # designates. Backend sets ``turn_id`` and calls ``reset_turn_messages()`` at turn_start.
        self.turn_id = ""
        self._message_n = 0
        self._stream_open = False       # text arrived since the last end_stream
        self._answer_message_id = None  # last stream_end whose phase was "answer"
        self._unphased_message_id = None  # last stream_end that stated no phase (compat path)
        self._activity_key = None       # (state, label, detail) of the last emitted turn_activity
        self._model_wait_saved = None   # the activity a "no response from the model" notice replaced
        self._model_wait_key = None     # the notice on screen, while it is still the latest word
        self._model_waits = {}          # origin (None = the main agent, else a sub-agent) -> notice key
        self._reasoning_ids: dict = {}  # tracker block key -> this turn's wire id "{turn}:think{n}"
        self._reasoning_n = 0
        self._reasoning_open: dict = {}  # wire id -> identity of a block with deltas and no end
        self._reasoning_fallback = None  # the unknown block a one-argument on_thinking caller opened
        self.reasoning_fallback_fired = 0     # observable: in-tree callers never use either path
        self.reasoning_safety_net_fired = 0

    def reset_turn_messages(self) -> None:
        """Start a new turn's prose numbering and forget the previous turn's designation."""
        self._message_n = 0
        self._stream_open = False
        self._answer_message_id = None
        self._unphased_message_id = None
        self._activity_key = None
        self._model_wait_saved = None
        self._model_wait_key = None
        self._model_waits = {}
        self._reasoning_ids = {}
        self._reasoning_n = 0
        self._reasoning_open = {}
        self._reasoning_fallback = None

    @property
    def final_message_id(self):
        """Which prose block this turn designates as its answer.

        The last block the loop called an answer wins. Failing that, and only because ``turn_end``
        is by construction terminal, the last block that stated no phase at all wins, so a seam
        that never passes a phase keeps working. Failing both, the turn had no answer to point at.
        """
        return self._answer_message_id or self._unphased_message_id

    # streaming ----------------------------------------------------------------
    def on_text(self, chunk: str) -> None:
        self._close_reasoning_fallback()
        self.turn_activity("responding", "Responding")
        self._stream_open = True
        self.em.emit("text_delta", text=chunk)

    # reasoning (v14 thinking provenance) ----------------------------------------------------------
    def _reasoning_wire_fields(self, block) -> dict:
        ids = self.__dict__.setdefault("_reasoning_ids", {})
        key = str(getattr(block, "key", "") or "")
        wire_id = ids.get(key)
        if wire_id is None:
            self._reasoning_n = int(self.__dict__.get("_reasoning_n", 0) or 0) + 1
            wire_id = ids[key] = f"{self.turn_id or 'x'}:think{self._reasoning_n}"
        source, provider = reasoning_mod.wire_identity(getattr(block, "source", ""),
                                                       getattr(block, "provider", ""))
        fields = {"block": wire_id, "source": source}
        if provider:
            fields["provider"] = provider
        agent = getattr(block, "agent", "")
        if isinstance(agent, str) and agent:
            fields["agent"] = agent[:128]
        return fields

    def on_thinking(self, chunk: str, block=None) -> None:
        self.turn_activity("thinking", "Thinking")
        if block is None:
            block = self.__dict__.get("_reasoning_fallback")
            if block is None:
                # An out-of-tree caller that predates provenance: one unknown block, closed
                # (collapsed) by the next prose, tool call, stream end or turn end.
                self.reasoning_fallback_fired = int(self.__dict__.get("reasoning_fallback_fired", 0)) + 1
                self._reasoning_n_fallback = int(self.__dict__.get("_reasoning_n_fallback", 0)) + 1
                block = reasoning_mod.ReasoningBlock(key=f"legacy{self._reasoning_n_fallback}")
                self._reasoning_fallback = block
                reasoning_mod._log_once(("headless", "block=None"),
                                        "thinking without a reasoning block: labelled unknown")
        fields = self._reasoning_wire_fields(block)
        self.__dict__.setdefault("_reasoning_open", {})[fields["block"]] = fields
        self.em.emit("thinking_delta", text=chunk, **fields)

    def on_thinking_end(self, block) -> None:
        fields = self._reasoning_wire_fields(block)
        self.__dict__.setdefault("_reasoning_open", {}).pop(fields["block"], None)
        placement = getattr(block, "placement", "collapsed")
        if (placement != "inline" or fields["source"] not in reasoning_mod.INLINE_SOURCES
                or "agent" in fields):
            placement = "collapsed"
        extra = {}
        seconds = reasoning_mod.finite_seconds(getattr(block, "seconds", None))
        if seconds is not None:
            extra["seconds"] = seconds
        self.em.emit("thinking_end", **fields, placement=placement, **extra)

    def _close_reasoning_fallback(self) -> None:
        block = self.__dict__.get("_reasoning_fallback")
        if block is not None:
            self._reasoning_fallback = None
            self.on_thinking_end(block)

    def close_open_reasoning(self) -> int:
        """The safety net before ``turn_end`` and every ``stream_end``: a block that streamed but was
        never closed gets its one ``thinking_end`` (collapsed). Returns how many it closed; in-tree
        trackers always close their own blocks, and tests assert this stays zero."""
        closed = 0
        if self.__dict__.get("_reasoning_fallback") is not None:
            self._close_reasoning_fallback()
            closed += 1
        still_open = self.__dict__.setdefault("_reasoning_open", {})
        for wire_id, fields in list(still_open.items()):
            still_open.pop(wire_id, None)
            self.reasoning_safety_net_fired = int(self.__dict__.get("reasoning_safety_net_fired", 0)) + 1
            reasoning_mod._log_once(("headless", "safety-net"),
                                    "a reasoning block ended without thinking_end; closed collapsed")
            self.em.emit("thinking_end", **fields, placement="collapsed")
            closed += 1
        return closed

    def end_stream(self, phase: str = "") -> None:
        """Close a prose block, naming it and saying what the loop already knows about it.

        An id is minted only when prose actually streamed, so ``final_message_id`` can never
        designate a block the panel has no node for. A round that produced only tool calls closes
        an empty stream and is simply not a message.
        """
        self.close_open_reasoning()
        fields: dict = {}
        if self._stream_open and self.turn_id:
            self._message_n += 1
            message_id = f"{self.turn_id}:{self._message_n}"
            fields["message_id"] = message_id
            if phase == "answer":
                self._answer_message_id = message_id
            elif not phase:
                self._unphased_message_id = message_id
        if phase in ("commentary", "answer"):
            fields["phase"] = phase
        self._stream_open = False
        recording = self.__dict__.get("_turn_trace")
        if recording is not None:
            recording.model_end()
        self.em.emit("stream_end", **fields)

    def trace_usage(self, tokens: int) -> None:
        """Report one completed model request's measured tokens to the live editor trace."""
        if type(tokens) is int and 0 < tokens < 100_000_000:
            self.em.emit("trace_usage", tokens=tokens)
            recording = self.__dict__.get("_turn_trace")
            if recording is not None:
                recording.model_tokens(tokens)

    # What the turn did, as it happens, for its Trace (media/trace.js): one record, saved with the turn and sent as it
    # ends. Only the chat's own steps: a helper's are on its own page.
    def begin_turn_trace(self) -> None:
        from .reply_trace import ReplyTrace
        self._turn_trace = ReplyTrace()
        self._turn_trace.model_start()

    def trace_model_start(self) -> None:
        recording = self.__dict__.get("_turn_trace")
        if recording is not None:
            recording.model_start()

    def trace_handed_over(self, why: str, to: str, last_round: bool = False) -> None:
        """Its model failed and its fallback took over (D14): the turn's Trace keeps the try that failed and why (a CLI's:
        the round that just closed, ``last_round``)."""
        recording = self.__dict__.get("_turn_trace")
        if recording is not None:
            recording.handed_over(why, to=to, last_round=last_round)

    def model_fallback(self, model: str, active: bool) -> None:
        """The chat's fallback answers now (or no longer, model ""): the prompt box shows it (capabilities.model_fallback)."""
        self.em.emit("model_fallback", model=str(model or "")[:256], active=bool(active))

    def take_turn_trace(self, model: str) -> dict | None:
        """The finished turn's record, once. None when it isn't whole: a Trace never fills in what wasn't measured."""
        recording = self.__dict__.get("_turn_trace")
        saved = recording.saved() if recording is not None else None
        if saved is not None:
            saved = {**saved, "id": str(getattr(self, "turn_id", "") or "")[:40], "model": str(model or "")[:80]}
        self._finished_turn_trace = saved
        return saved

    @staticmethod
    def _traced_call(call_id) -> bool:
        return not str(call_id or "").startswith("sub-")

    def turn_activity(self, state: str, label: str, detail: str = "") -> None:
        """State what the turn is doing, once per change.

        The guard is load-bearing: ``on_text`` runs per streamed chunk, so without it a long
        answer would spend thousands of frames saying the same word. A changed tool target is a
        new step and does emit; churn inside an unchanged step does not.
        """
        if not self.turn_id:
            # Activity is a fact ABOUT a turn. Outside one -- a `-p --output-format json` run, a
            # compaction on resume -- there is no turn to describe, and a frame saying so would be
            # noise on a surface that never shows a verb.
            return
        key = (str(state), str(label)[:80], str(detail or "")[:120])
        if key == self._activity_key:
            return
        self._activity_key = key
        fields = {"turn_id": self.turn_id, "state": key[0], "label": key[1]}
        if key[2]:
            fields["detail"] = key[2]
        self.em.emit("turn_activity", **fields)

    def model_wait(self, label, detail: str = "", *, since=None, restore: bool = True,
                   origin=None) -> None:
        """A model request is silent (or being retried). Rides the v12 ``turn_activity`` event.

        ``label=None`` means that request is producing again (or ended). Each ``origin`` -- the
        main agent (None) or one sub-agent -- holds its own notice, so parallel children that stall
        together do not clear each other: when one resumes, the newest notice still outstanding is
        shown again. When none is left, the activity the first notice replaced comes back, but only
        with ``restore`` and only if nothing newer (text, a tool) has already said what the turn
        is doing. ``restore=False`` is a call that ended in an error, a cancel or a stall.
        """
        waits = self.__dict__.setdefault("_model_waits", {})
        if label:
            key = ("waiting", str(label)[:80], str(detail or "")[:120])
            if not waits:
                self._model_wait_saved = self._activity_key
            waits.pop(origin, None)
            waits[origin] = key
            self.turn_activity(*key)
            self._model_wait_key = key
            return
        if origin not in waits:
            return
        waits.pop(origin, None)
        showing = self._model_wait_key is not None and self._activity_key == self._model_wait_key
        remaining = list(waits.values())
        if remaining:
            if showing:
                self.turn_activity(*remaining[-1])
                self._model_wait_key = remaining[-1]
            return
        saved, self._model_wait_saved, self._model_wait_key = self._model_wait_saved, None, None
        if restore and showing and saved:
            self.turn_activity(*saved)

    # ---- reconnecting: model_retry ----------------------------------------------------------------
    # A random id per backend process: a retry run outside any turn (`dgc -p --output-format json`)
    # is "<epoch>:retry<n>", so a restarted backend's first run can never update an old line.
    backend_epoch = __import__("secrets").token_hex(4)
    _RETRY_STATES = ("retrying", "recovered", "gave_up", "cancelled")

    @staticmethod
    def _bounded_text(value, maximum: int) -> str:
        from .model_errors import scrub_urls
        from .redaction import bounded_redacted_view
        text = scrub_urls(str(value or ""))
        if maximum >= 128:
            return bounded_redacted_view(text, maximum)
        return text[:maximum]

    @staticmethod
    def _bounded_int(value, low: int, high: int):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
            return None
        return int(min(max(int(value), low), high))

    def _retry_id(self, run_n, agent: str = "") -> str:
        scope = str(self.turn_id or "") or self.backend_epoch
        number = self._bounded_int(run_n, 0, 10**9) or 0
        middle = f":{str(agent)[:64]}" if agent else ""
        return f"{scope[:48]}{middle}:retry{number}"[:128]

    def model_retry(self, state: str, *, run_n, kind, layer, attempt, summary, endpoint="",
                    max_attempts=None, model="", api_mode="", detail="", hint="", http_status=0,
                    delay_ms=None, origin="agent", agent="", engine="") -> None:
        """One retry run's frame. Every bound is clamped here; only declared fields are sent.

        No ``turn_activity`` de-duplication: each attempt is a new fact. ``run_n`` is the agent's run
        number, never the envelope ``seq`` (a payload ``seq`` would overwrite it and kill the panel).
        """
        from .editor_protocol import MODEL_FAILURE_KINDS
        from .model_watch import safe_endpoint
        if state not in self._RETRY_STATES:
            return
        fields: dict = {
            "retry_id": self._retry_id(run_n, agent),
            "state": state,
            "kind": kind if kind in MODEL_FAILURE_KINDS else "other",
            "layer": layer if layer in ("request", "continuation") else "request",
            "attempt": self._bounded_int(attempt, 1, 100) or 1,
            "summary": self._bounded_text(summary, 200) or "the model request failed",
        }
        maximum = self._bounded_int(max_attempts, 0, 100)
        if maximum:                     # absent (or nonsense) means no fixed count; never "4/3"
            fields["max_attempts"] = max(maximum, fields["attempt"])
        where = str(endpoint or "")
        if "://" in where:
            where = safe_endpoint(where)
        for key, value, bound in (("endpoint", where, 300), ("model", model, 200),
                                  ("api_mode", api_mode, 40), ("detail", detail, 4000),
                                  ("hint", hint, 300)):
            text = self._bounded_text(value, bound)
            if text:
                fields[key] = text
        if self.turn_id:
            fields["turn_id"] = str(self.turn_id)
        status = self._bounded_int(http_status, 0, 10**6)
        if status is not None and 100 <= status <= 599:
            fields["http_status"] = status
        delay = self._bounded_int(delay_ms, 0, 600_000)
        if delay is not None:
            fields["delay_ms"] = delay
        fields["origin"] = origin if origin in ("agent", "subagent", "engine") else "agent"
        if agent:
            fields["agent"] = str(agent)[:64]
        if engine:
            fields["engine"] = str(engine)[:40]
        self.em.emit("model_retry", **fields)

    def _error_cause(self, cause) -> dict | None:
        """``error.cause`` with every bound clamped (the nested object is not schema-checked)."""
        out = self._clamped_cause(cause)
        if out is None:
            return None
        if cause.get("run_n") is not None and self._bounded_int(cause.get("run_n"), 1, 10**9):
            out["retry_id"] = self._retry_id(cause["run_n"], str(cause.get("agent") or ""))
        elif isinstance(cause.get("retry_id"), str) and cause["retry_id"]:
            out["retry_id"] = cause["retry_id"][:128]
        return out

    @classmethod
    def _clamped_cause(cls, cause) -> dict | None:
        """A cause's fields with every bound clamped: what a saved failure replays, which belongs to no live retry."""
        from .editor_protocol import MAX_SAFE_INTEGER, MODEL_FAILURE_KINDS
        from .model_watch import safe_endpoint
        if not isinstance(cause, dict):
            return None
        out: dict = {"kind": cause.get("kind") if cause.get("kind") in MODEL_FAILURE_KINDS else "other",
                     "summary": cls._bounded_text(cause.get("summary"), 200) or "the model request failed"}
        where = str(cause.get("endpoint") or "")
        if "://" in where:
            where = safe_endpoint(where)
        for key, value, bound in (("endpoint", where, 300), ("model", cause.get("model"), 200),
                                  ("api_mode", cause.get("api_mode"), 40),
                                  ("detail", cause.get("detail"), 4000), ("hint", cause.get("hint"), 300),
                                  ("full", cause.get("full"), 2400)):
            text = cls._bounded_text(value, bound)
            if text:
                out[key] = text
        status = cls._bounded_int(cause.get("http_status"), 0, 10**6)
        if status is not None and 100 <= status <= 599:
            out["http_status"] = status
        attempts = cls._bounded_int(cause.get("attempts"), 0, MAX_SAFE_INTEGER)
        if attempts:
            out["attempts"] = attempts
        from .model_errors import ACTIONS
        if cause.get("action") in ACTIONS:
            out["action"] = cause["action"]           # (a plan's used-up limit: Manage usage is its way out)
        resets = cls._bounded_int(cause.get("resets_at"), 1, MAX_SAFE_INTEGER)
        if resets:
            out["resets_at"] = resets
        return out
    # ---- end reconnecting: model_retry ------------------------------------------------------------

    def steering_applied(self, request_id: str) -> None:
        hook = getattr(self, "_steering_hook", None)
        if hook:
            hook(request_id)

    def goal_replacement_result(self, request_id, text, ok, error):
        if ok:
            remember = getattr(self.em, "remember_steering", None)
            if callable(remember):
                remember(text)
        self.em.emit("steering_update", request_id=request_id,
                     state="applied" if ok else "returned",
                     **({"message": error} if error else {}))

    def goal_edit_result(self, request_id, text, ok, error):
        if ok:
            remember = getattr(self.em, "remember_goal_edit", None)
            if callable(remember):
                remember()
            self.em.emit("info", message="Goal updated. Continuing with the revised objective.")
            hook = getattr(self, "_goal_hook", None)
            if callable(hook):
                hook(request_id)
        else:
            self.em.emit("command_rejected", command="set_goal", request_id=request_id,
                         reason="goal_edit_not_applied", message=error)

    # tools --------------------------------------------------------------------
    def tool_call(self, name: str, args: dict, call_id: str | None = None) -> None:
        self._close_reasoning_fallback()
        summary = arg_summary(name, args, getattr(self, "preview_root", None))
        self.turn_activity("tool", activity_verb(name), summary)
        self._note_shown_call(call_id)
        recording = self.__dict__.get("_turn_trace")
        if recording is not None and self._traced_call(call_id):
            # A search is a grep, whichever tool ran it: its row counts hits (media/trace.js).
            searched = name == "grep" or re.search(r"(?:^|\s)(?:rg|grep)(?:\s|$)", str(summary or "")) is not None
            recording.tool_start(call_id, "grep" if searched else name, summary)
        self.em.emit("tool_call", call_id=call_id, name=name, args=args,
                     summary=summary)

    # A history snapshot taken while a turn runs replays only the steps that turn has already put on
    # screen (see Backend._history): a call the model issued that is still waiting on its permission
    # card has no row live, so it must not get one on reload. Ids only, for the current turn.
    def _note_shown_call(self, call_id) -> None:
        if not isinstance(call_id, str) or not call_id:
            return
        turn_id = str(getattr(self, "turn_id", "") or "")
        with self._requests_lock():
            shown = self.__dict__.get("_shown_calls")
            if shown is None or shown[0] != turn_id:
                shown = self.__dict__["_shown_calls"] = (turn_id, set())
            shown[1].add(call_id)

    def shown_calls(self, turn_id: str) -> frozenset:
        """The call ids the turn ``turn_id`` has shown a row for (tool_call or tool_denied)."""
        with self._requests_lock():
            shown = self.__dict__.get("_shown_calls")
            return frozenset(shown[1]) if shown is not None and shown[0] == turn_id else frozenset()

    def tool_progress(self, name: str, message: str, *, progress=None, total=None,
                      level: str = "", call_id: str | None = None) -> None:
        fields = {"call_id": call_id, "name": name, "message": str(message)[:500]}
        if isinstance(progress, (int, float)) and not isinstance(progress, bool):
            fields["progress"] = progress
        if isinstance(total, (int, float)) and not isinstance(total, bool):
            fields["total"] = total
        if level:
            fields["level"] = level
        self.em.emit("tool_progress", **fields)

    def tool_result(self, name: str, out: str, call_id: str | None = None) -> None:
        self.turn_activity("waiting", "Waiting for the model")
        failed = tool_output_is_error(out)
        out = shown_output(name, out)              # the person's row: no sentence written for the model alone
        is_diff, diff = split_diff(out)
        recording = self.__dict__.get("_turn_trace")
        row = recording.open_row(call_id) if recording is not None and self._traced_call(call_id) else None
        if row is not None:
            from .reply_trace import hits_in
            lines = len([line for line in str(out or "").strip().split("\n") if line])
            # What its row says, as the live Trace always said it: a search's hits, a change, else what it was given.
            recording.tool_end(call_id, error=failed, hits=hits_in("grep", out) if row["label"] == "grep" else None,
                               detail="Changed files" if is_diff else None if row.get("detail")
                               else f"{lines} lines" if lines else "Done")
        self.em.emit("tool_result", call_id=call_id, name=name, output=out,
                     is_error=failed, is_diff=is_diff, diff=diff)
        hook = getattr(self, "_pips_settings_hook", None)
        if name == "pips_settings" and not failed and callable(hook):
            hook()          # the chat changed the Pips default: an open Settings page shows it at once

    def images_made(self, call_id, result) -> None:
        """The model's generate_image made pictures: to a client that has asked about images (images_*)."""
        if not getattr(self, "_images_watch", False):
            return
        rows = [{"path": str(item.path), "rel": item.rel, "sidecar": str(item.sidecar), "width": item.width,
                 "height": item.height, "bytes": item.bytes, "seed": item.seed, "mime": item.mime}
                for item in result.saved]
        self.em.emit("images_made", call_id=call_id if isinstance(call_id, str) else None, images=rows,
                     generator=result.generator["id"], model=result.model or "",
                     **({"cost_usd": result.cost} if result.cost is not None else {}))

    def tool_images(self, call_id: str | None, images: list, caption: str = "", *, items=None,
                    omitted: int = 0, meta=None) -> None:
        """Images a tool produced, for the panel to render inside the step that produced them.

        Sent in groups that fit one protocol frame, counting the metadata ``items`` too. A
        screenshot is capped at 4MB of PNG, which is about 5.6MB once base64 and JSON-escaped, and a
        step can return several -- so one event could exceed the frame ceiling. An image that alone
        does not fit becomes an empty slot: with its item (a stored image the panel can fetch by
        ref) it is ``""`` beside that item; without one it is its own ``images: []`` frame, which the
        panel shows as "Too large" instead of the event vanishing. ``meta`` is for Python front ends
        and never reaches the wire.
        """
        budget = int(MAX_EVENT_BYTES * 0.9)          # leave room for the envelope and escaping
        images = [str(image) for image in (images or [])]
        items = ([item if isinstance(item, dict) else {} for item in items]
                 if isinstance(items, list) and len(items) == len(images) else None)
        omitted = max(0, int(omitted or 0)) if isinstance(omitted, int) and not isinstance(omitted, bool) else 0
        overhead = len(json.dumps({"call_id": call_id, "caption": caption, "omitted": omitted,
                                   "items": [], "images": []}, ensure_ascii=False).encode("utf-8")) + 64
        frames: list = []
        batch: list = []
        batch_items: list = []
        used = overhead

        def flush() -> None:
            nonlocal batch, batch_items, used
            if batch:
                frames.append((batch, batch_items))
            batch, batch_items, used = [], [], overhead

        for index, image in enumerate(images):
            item = items[index] if items is not None else None
            item_cost = (len(json.dumps(item, ensure_ascii=False).encode("utf-8")) + 2
                         if item is not None else 0)
            cost = len(image.encode("utf-8")) + 8 + item_cost  # the quotes, comma and escaping slack
            if overhead + cost > budget:
                if item is None:
                    flush()
                    frames.append(([], []))                     # "Too large", never a vanished event
                    continue
                image, cost = "", item_cost + 8                 # fetched later through get_image
            if batch and used + cost > budget:
                flush()
            batch.append(image)
            batch_items.append(item)
            used += cost
        flush()
        if not frames and omitted:
            frames.append(([], []))
        for position, (frame_images, frame_items) in enumerate(frames):
            fields = {"call_id": call_id, "images": frame_images, "caption": caption}
            if items is not None:
                fields["items"] = frame_items
            if omitted and position == len(frames) - 1:
                fields["omitted"] = omitted
            self.em.emit("tool_images", **fields)

    def tool_denied(self, name: str, args: dict, reason: str,
                    call_id: str | None = None) -> None:
        self.turn_activity("waiting", "Waiting for the model")
        self._note_shown_call(call_id)
        recording = self.__dict__.get("_turn_trace")
        if recording is not None and self._traced_call(call_id):
            recording.tool_start(call_id, name, "")         # (a call refused before it started has no row of its own)
            recording.tool_end(call_id, denied=True)
        self.em.emit("tool_denied", call_id=call_id, name=name, args=args, reason=reason)

    def on_todo(self, todos: list) -> None:
        self.em.emit("todos", todos=todos)

    def hook_activity(self, event: str, status: str, *, configured: int = 0,
                      duration_ms: int = 0, message: str = "") -> None:
        if status == "started":
            self.turn_activity("hook", f"Running {event} hooks")
        self.em.emit("hook_activity", event=event, status=status,
                     configured=max(0, int(configured)),
                     duration_ms=max(0, int(duration_ms)), message=message or None)

    def artifact_ready(self, art) -> None:
        self.em.emit("artifact_ready", id=art.id, name=art.name, url=art.url, rel=art.rel)

    def artifact_changed(self, view: dict, op: str) -> None:
        """The model made or changed an artifact in this Work turn: its card in the chat, and the Library."""
        self.em.emit("artifact_changed", artifact=view, op=op, surface="work")

    def troupe_event(self, kind: str, fields: dict) -> None:
        """A troupe started, moved on, or ended (dgc/troupe.py): its card in the chat."""
        if kind in ("started", "progress", "finished") and isinstance(fields, dict):
            self.em.emit(f"troupe_{kind}", **{key: fields[key] for key in _TROUPE_WIRE_FIELDS})

    def agent_step(self, agent_id, step, seq_in_agent=0) -> None:
        """One live step from a parallel child, for that child's own page."""
        if not agent_id or not isinstance(step, dict):
            return
        trimmed = {"type": str(step.get("type") or "")}
        for key in ("name", "call_id"):
            if step.get(key) is not None:
                trimmed[key] = str(step[key])[:200]
        if isinstance(step.get("args"), dict):
            trimmed["args"] = step["args"]
        if step.get("output") is not None:
            # A page shows a step, not a transcript: a 2 MB tool result must not ride the wire.
            trimmed["output"] = str(step["output"])[:4000]
        if "is_error" in step:
            trimmed["is_error"] = bool(step["is_error"])
        self.em.emit("agent_step", agent_id=str(agent_id), step=trimmed,
                     seq_in_agent=int(seq_in_agent or 0))

    def files_ready(self, call_id, items) -> None:
        """Chips for the files this call asked to show. Paths, never bytes."""
        rows = [{"name": str(item.get("name") or ""), "rel": str(item.get("rel") or ""),
                 "bytes": int(item.get("bytes") or 0),
                 "caption": str(item.get("caption") or "")}
                for item in items if str(item.get("rel") or "")]
        if rows:
            self.em.emit("files_ready", call_id=call_id or None, items=rows[:8],
                         caption=rows[0].get("caption") or "")

    # MCP Apps (dgc/mcp_apps.py): a plugin's card under its tool's row, once the client says it draws them
    # (watch_mcp_apps). Until then no card is made and the model is told nothing about one.
    def mcp_apps_shown(self) -> bool:
        return getattr(self, "_mcp_apps_on", False) is True

    def mcp_app_card(self, record: dict) -> None:
        from .mcp_apps import event_fields
        if not self.mcp_apps_shown():
            return
        shown = self.__dict__.setdefault("_mcp_app_cards", set())
        shown.add(record["card_id"])
        self.em.emit("mcp_app_card", **event_fields(record))

    def goal_changed(self, goal: str, status: str) -> None:
        hook = getattr(self, "_goal_hook", None)
        if callable(hook):
            hook()
        else:
            self.em.emit("goal_changed", goal=goal, status=status)

    # notices ------------------------------------------------------------------
    def info(self, message: str) -> None:
        self.em.emit("info", message=message)

    def context_compacted(self, result: dict) -> None:
        """Carry the exact post-save compaction outcome instead of parsing a status sentence."""
        self.em.emit("compacted", **result)

    def prompt_cache(self, record, *, resumed: bool = False) -> None:
        """The chat's prompt-cache record changed (dgc/cache_clock.py): the Backend says what it means."""
        hook = getattr(self, "_cache_hook", None)
        if callable(hook):
            hook(record, resumed=resumed)

    def error(self, message: str, cause=None) -> None:
        payload = self._error_cause(cause)
        if payload is None:
            self.em.emit("error", message=message)
        else:
            self.em.emit("error", message=message, cause=payload)

    # blocking decisions -------------------------------------------------------
    # A human decision has no timeout, so the request a webview showed outlives that webview: a panel
    # reloaded while DGC waits on a question must be able to show it again. Each open decision keeps
    # the frame it was announced with until it settles; ``reannounce_open_requests`` sends them again
    # (same ids) after a history snapshot. One lock orders announcement against re-announcement, so
    # a request is either in the snapshot or emitted after it, never lost between the two.
    def _requests_lock(self) -> threading.Lock:
        lock = self.__dict__.get("_open_requests_lock")
        if lock is None:
            lock = self.__dict__.setdefault("_open_requests_lock", threading.Lock())
        return lock

    def _announce_request(self, rid: str, event: str, fields: dict) -> None:
        with self._requests_lock():
            self.__dict__.setdefault("_open_requests", {})[rid] = (event, fields)
            self.em.emit(event, id=rid, **fields)

    def _announce_deadline(self, rid: str, seconds: float) -> None:
        """A request answered within `seconds` or closed: said to an editor that declared request_deadline
        (set_workspace_roots), again with the time left when the open requests are announced again."""
        with self._requests_lock():
            self.__dict__.setdefault("_request_deadlines", {})[rid] = time.monotonic() + seconds
            if getattr(self, "_request_deadline_enabled", False):
                self.em.emit("request_deadline", id=rid, seconds=max(1, math.ceil(seconds)))

    def _settle_request(self, rid: str) -> None:
        with self._requests_lock():
            self.__dict__.setdefault("_open_requests", {}).pop(rid, None)
            self.__dict__.setdefault("_request_deadlines", {}).pop(rid, None)

    def reannounce_open_requests(self) -> int:
        """Emit every still-open permission, plan and question request again, oldest first, followed
        by the live turn's current activity. Returns how many requests were sent."""
        sent = 0
        with self._requests_lock():
            for rid, (event, fields) in list(self.__dict__.get("_open_requests", {}).items()):
                if self.pending.is_open(rid):
                    self.em.emit(event, id=rid, **fields)
                    sent += 1
                    deadline = self.__dict__.get("_request_deadlines", {}).get(rid)
                    if deadline is not None and getattr(self, "_request_deadline_enabled", False):
                        self.em.emit("request_deadline", id=rid,
                                     seconds=max(1, math.ceil(deadline - time.monotonic())))
            turn_id = getattr(self, "turn_id", "")
            key = getattr(self, "_activity_key", None) if turn_id else None
            if key:
                activity = {"turn_id": turn_id, "state": key[0], "label": key[1]}
                if key[2]:
                    activity["detail"] = key[2]
                self.em.emit("turn_activity", **activity)
        return sent

    def _await(self, rid: str, ev: threading.Event, cancel=None, recheck=None, *, human=False, seconds=None):
        # Reviewing a plan or deciding between options is not an abandoned network request.
        # Only an explicit reply, Stop, or disconnection ends a native human decision.
        deadline = (None if human else time.monotonic() + (float(seconds) if seconds is not None
                                                           else self.approval_timeout_s))
        cancel = cancel if cancel is not None else self.cancelled
        # A sub-agent's card also ends when the user stops that one sub-agent (agent_control close):
        # its own stop, which this turn-wide `cancelled` does not see.
        child = interaction_cancel()
        stops = tuple(event for event in (cancel, child) if event is not None)
        while not ev.wait(0.1 if deadline is None else min(0.1, max(0.0, deadline - time.monotonic()))):
            if any(event.is_set() for event in stops):
                self.pending.value(rid)
                self.em.emit("request_expired", id=rid)
                return None
            if recheck is not None:
                decision = recheck()
                if decision in ("once", "no") and self.pending.resolve(rid, {"decision": decision}):
                    self.em.emit("permission_resolved", id=rid, decision=decision,
                                 message="Approved by the current permission mode" if decision == "once"
                                 else "Blocked by the current permission mode")
                    continue
            if deadline is not None and time.monotonic() >= deadline:
                self.pending.value(rid)  # discard it so a late response cannot affect another request
                self.em.emit("request_expired", id=rid)
                return None
        return self.pending.value(rid)

    def approve(self, name: str, args: dict, call_id: str | None = None) -> str:
        return self.approve_live(name, args, call_id)

    helper_connections: list = []          # the user's saved connections, by name (set_helper_connections)

    def connection_route(self, connection_id: str) -> dict:
        """One saved connection's route for a helper, from the editor (connection_route_request): {base_url, api_mode,
        api_key, model} or {error}. No card: the user's own words chose it. Never logged; used for one helper only."""
        rid, ev = self.pending.register()
        try:
            self._announce_request(rid, "connection_route_request", {"connection": str(connection_id)[:120]})
            payload = self._await(rid, ev, seconds=15) or {}
        finally:
            self._settle_request(rid)
        if not isinstance(payload, dict) or not payload:
            return {"error": "the editor didn't answer"}
        return payload

    def approve_live(self, name: str, args: dict, call_id: str | None = None, *, recheck=None,
                     seconds: float | None = None) -> str:
        """The Allow card for one step. `seconds`: answered within that time or denied (the safety check's card for a
        step DGC never runs on its own); an editor that draws the countdown gets request_deadline beside the card."""
        rid, ev = self.pending.register()
        try:
            self._announce_request(rid, "permission_request",
                                   permission_request_fields(name, args, call_id, getattr(self, "preview_root", None)))
            if seconds is not None:
                self._announce_deadline(rid, float(seconds))
            payload = self._await(rid, ev, recheck=recheck, human=seconds is None, seconds=seconds) or {}
        finally:
            self._settle_request(rid)
        if payload.get("rule"):
            self._rule_override[name] = payload["rule"]
        decision = {"once": "once", "always": "always",
                    "deny": "no", "no": "no"}.get(payload.get("decision"), "no")
        # A denial can carry the user's note; the agent hands it to the model as the reason.
        self.deny_reason = str(payload.get("reason") or "")[:2000] if decision == "no" else ""
        return decision

    def add_permission_rule(self, name: str, args: dict) -> str | None:
        rule = self._rule_override.pop(name, None) or str(rule_for(name, args))
        if self._rule_hook:
            self._rule_hook(rule)
            self.em.emit("rule_added", rule=rule)
            return rule

    def present_plan(self, plan: str):
        rid, ev = self.pending.register()
        try:
            self._announce_request(rid, "plan_proposal", dict(
                plan=plan, choices=["auto", "acceptEdits", "default", "reject"]))
            payload = self._await(rid, ev, human=True) or {}
        finally:
            self._settle_request(rid)
        self.plan_feedback = str(payload.get("feedback") or "").strip()
        decision = payload.get("decision")
        if decision in _PLAN_MODES:
            self.plan_feedback = ""
        return decision if decision in _PLAN_MODES else None

    def current_mode(self, mode: str) -> None:
        """The mode an approved plan runs in. The editor's chip and status bar follow mode_changed, which a
        plan's approval never sent, so they said "plan" while the chat ran in auto."""
        if mode in _PLAN_MODES or mode == "plan":
            self.em.emit("mode_changed", mode=mode)

    def ask_open_question(self, ask_id: str, question: str, context: str,
                          suggestions: list, call_id=None, options=None) -> bool:
        """Show a question the turn did not stop for. Returns False when nobody could show it.

        Unlike ask_questions this registers no pending request and does not block: the answer
        comes back later as an ordinary steering prompt tagged with the ask_id.

        ``options`` is sent only to a client that declared it can draw them. A client with
        open_asks but not ask_options still gets the question -- as a text box, which is what it
        could already show. Sending the field regardless would make it drop the whole event and
        show nothing at all, which is the failure mode the capability gate exists to prevent.
        """
        if not getattr(self, "_open_asks_enabled", False):
            return False
        send_options = options and getattr(self, "_ask_options_enabled", False)
        self.em.emit("ask_request", ask_id=ask_id, question=question,
                     **({"context": context} if context else {}),
                     **({"suggestions": list(suggestions)} if suggestions else {}),
                     **({"options": list(options)} if send_options else {}),
                     **({"call_id": call_id} if isinstance(call_id, str) else {}))
        return True

    def ask_resolved(self, ask_id: str, outcome: str, question: str, answer: str = "",
                     call_id=None) -> None:
        """Tell every client how an open question ended, so no card is left waiting."""
        if not getattr(self, "_open_asks_enabled", False):
            return
        self.em.emit("ask_resolved", ask_id=ask_id, outcome=outcome, question=question,
                     **({"answer": answer} if answer else {}),
                     **({"call_id": call_id} if isinstance(call_id, str) else {}))

    def ask_questions(self, questions: list[dict], call_id=None) -> dict:
        """One v14 ``options_request`` for the whole batch; blocks until an answer, a dismissal,
        Stop or disconnection. An invalid response leaves the request open (the dispatcher answers
        it with ``command_rejected``), so a client can correct it."""
        from .questions import validate_response
        open_questions = self.__dict__.setdefault("_open_questions", {})
        rid, ev = self.pending.register(
            validator=lambda payload: validate_response(questions, payload) is not None)
        open_questions[rid] = questions
        self.__dict__.setdefault("_question_rids", {})[call_id if isinstance(call_id, str) else None] = rid
        try:
            self._announce_request(rid, "options_request", dict(
                call_id=call_id if isinstance(call_id, str) else None, questions=questions))
            self.turn_activity("waiting", "Waiting for your answer")
            payload = self._await(rid, ev, human=True)
        finally:
            open_questions.pop(rid, None)
            self._settle_request(rid)
        decision = validate_response(questions, payload)
        return decision if decision is not None else {"outcome": "cancelled", "answers": {}}

    def options_resolved(self, call_id, outcome, questions, answers) -> None:
        """How the question batch of ``call_id`` ended, before its ``tool_result``."""
        rid = self.__dict__.setdefault("_question_rids", {}).pop(
            call_id if isinstance(call_id, str) else None, None)
        self.em.emit("options_resolved", id=rid,
                     call_id=call_id if isinstance(call_id, str) and call_id else None,
                     outcome=outcome, questions=list(questions or []),
                     **({"answers": answers} if outcome == "answered" and isinstance(answers, dict) else {}))

    def mcp_capabilities(self) -> dict:
        return {"sampling": {}, "elicitation": {"form": {}, "url": {}}}

    def mcp_input(self, server: str, kind: str, payload: dict, *, cancel=None) -> dict:
        rid, ev = self.pending.register()
        # Which server each request was for: a Cancel that arrives once the request is answered (a
        # sign-in already opened in the browser) still has to find what it was about.
        asked = self.__dict__.setdefault("mcp_input_servers", {})
        asked[rid] = str(server)
        while len(asked) > 64:
            asked.pop(next(iter(asked)))
        self.em.emit("mcp_input_request", id=rid, server=str(server)[:120], kind=kind,
                     payload=payload)
        response = self._await(rid, ev, cancel=cancel)
        if not isinstance(response, dict):
            return {"action": "cancel"}
        return {"action": response.get("action", "cancel"),
                **({"content": response.get("content")}
                   if isinstance(response.get("content"), dict) else {})}


class Chat:
    """One conversation's own state: its agent, its turn, its queue.

    DGC runs ONE `Backend` per process holding ONE conversation, so switching to an existing chat
    rewrites that conversation in place -- which is why `resume_session` is refused while a turn
    runs. `Chat` is the object that ends that: a backend will hold several, one per conversation,
    and a turn will belong to its chat rather than to the process. Everything here is state a
    second conversation would need its own copy of.

    NOT here, and each for a reason that bites if it moves:

    * `em` -- ONE Emitter per stdout is a protocol requirement, not a preference. `seq` comes from
      a single counter inside the write lock, and all three clients drop the connection on a
      non-increasing seq, so a second emitter would look like a corrupt stream.
    * `pending` -- `PendingRequests` mints ids from a per-instance `itertools.count(1)` and
      `cancel_all` has no owner filter, while `permission_response` resolves by bare id. Two
      registries would both mint `r1` and the answer would land on whichever asked first.
    * `config`, MCP, skills, plugins, permission rules, the checkout lease -- one machine, one
      checkout, one set of connections. Chats share them by design; that sharing IS the reason to
      collapse several `dgc serve` processes into one.
    * `_wake_suppressed`, `_monitors_timer`, `_agents_timer` -- these sit between the per-chat
      fields in `__init__` and look identical in shape, but they are counted per COMMAND and
      coalesce one stdout. They belong to the process.

    `_live_turn` is here and is NOT in `Backend.__init__`; it exists only where a turn sets it. It
    is read as a pair with `_running_turn_kind`, and a reader that gets one without the other
    reports a running turn as finished, so the two are declared together and move together.
    """

    __slots__ = ("agent", "ui", "_worker", "_foreground_worker", "_package_reader", "_turn_lock",
                 "_turn_n", "_queue", "_goal_auto_resumes", "_steer_payloads",
                 "_running_turn_kind", "_live_turn", "_wake_yield", "_wake_timer", "_agent_wakes",
                 "_wakeup_timer")

    # NO __init__, and that is the whole design of this step rather than an omission.
    #
    # Every slot starts UNSET, so reading one raises AttributeError exactly as reading an attribute
    # that was never assigned does. Once these names become properties over `_chat()`, that is the
    # behaviour they have to reproduce: `hasattr(backend, "_worker")` must be False on a Backend
    # nothing has touched, because 20 sites read the agent as `getattr(self, "agent", None)` WITH a
    # default and `_maybe_wake` guards itself with `if not hasattr(self, "_queue")`. Give this class
    # defaults and every one of those reads starts succeeding with None -- eleven functions quietly
    # become no-ops and the suite stays green. Absent and None are different answers here.
    #
    # Nothing is lost by leaving them unset: `Backend.__init__` assigns 14 of these 15 itself, so
    # every default already has exactly one source and cannot drift from a second copy. The
    # fifteenth is `_live_turn`, which `Backend.__init__` does NOT assign -- it is set only where a
    # turn begins and is read as `getattr(self, "_live_turn", None)` -- so absent is its correct
    # post-init state too.


# Guards the ONE moment a Backend's chat is created. Module-level because the chat cannot be guarded
# by a lock that lives on the chat, and Backend's own per-chat lock moves onto the chat.
#
# REENTRANT, and that is load-bearing rather than defensive. Python can run arbitrary code on the
# creating thread while this is held: every CALL is an eval-breaker where CPython runs GC finalizers
# and signal handlers. If that code first-touches a DIFFERENT fresh Backend, it re-enters `_chat()`
# on the same thread. With a plain Lock that is a self-deadlock -- and because the lock is
# module-global and is never released, every later chat creation in the PROCESS hangs too: not one
# stuck chat, a frozen DGC. An adversarial review reproduced exactly that (faulthandler showed
# `_chat -> __del__ -> get -> _chat`); the lock-free code it replaced could not hang at all. Nothing
# in the tree triggers it today, but it fires the moment chats are created mid-session while a
# finalizer or handler touches a Backend -- which is what per-chat backends P3 does.
_CHAT_CREATE_LOCK = threading.RLock()


def _chat_field(name: str) -> property:
    """A Backend attribute that lives on the Backend's chat, indistinguishable from a plain one.

    The three behaviours a plain attribute has, reproduced exactly, because callers depend on all of
    them and nothing about a property would preserve them by accident:

      * READ an unassigned one and get AttributeError -- not None. The 20 sites that read
        `getattr(self, "agent", None)` WITH a default are written against that, and so is
        `if not hasattr(self, "_queue")` in `_maybe_wake`. The unset `Chat` slot raises it for us;
        all this does is let it through.
      * ASSIGN one and read it back as the same object.
      * DELETE one and have it read as unassigned again.

    The getter deliberately does not catch AttributeError to supply a default. That would be the
    one-line "fix" that makes every reader see None, turns eleven functions into silent no-ops, and
    leaves the suite green -- see tests/test_backend_chat_state_contract.py, which fails 25 ways if
    anyone writes it.
    """
    def get(self):
        return getattr(self._chat(), name)

    def set_(self, value):
        setattr(self._chat(), name, value)

    def delete(self):
        delattr(self._chat(), name)

    return property(get, set_, delete, doc=f"Per-chat `{name}`, stored on this backend's Chat.")


# A backend started from a model's shell (`dgc serve`, or a script using the SDK) carries
# sandbox.AGENT_SHELL, like `dgc pips` there: it may read Pips and stop them, never decide for the user.
AGENT_SHELL_PIPS_REFUSAL = ("This DGC was started from a chat's own shell, and changing Pips is your decision, so it was "
                            "refused. Reading Pips and stopping them still work; make the change in your own editor or terminal.")


def _agent_shell_pips_read(cmd) -> bool:
    if cmd.get("type") == "pips_enable":
        return cmd.get("enabled") is False
    if cmd.get("type") != "pips_control":
        return False                         # pips_runtime starts the runner or clears a stop
    request = cmd.get("request") if isinstance(cmd.get("request"), dict) else {}
    kind = request.get("type") if isinstance(request.get("type"), str) else ""
    return kind.startswith(("get_", "list_", "inspect_")) or kind in ("stop_pips", "export_pip")


def _plan_capability() -> dict:
    """{version, state}: ChatGPT · your plan's sign-in, "connected", "signed_out" or "none". Its keychain or file is read
    only when it was ever signed in here (its folder exists)."""
    try:
        from . import chatgpt_plan
        from .plugin_credentials import folder
        if not folder(chatgpt_plan.TOKENS).exists():
            return {"version": 1, "state": "none"}
        return {"version": 1, "state": str(chatgpt_plan.status().get("state") or "none")}
    except Exception:                              # noqa: BLE001 -- the picker then offers Connect
        return {"version": 1, "state": "none"}


class Backend:
    # Step 3: the first two per-chat names. Everything else stays a plain attribute until its own
    # step, so each move is verified alone.
    agent = _chat_field("agent")
    ui = _chat_field("ui")
    # Step 4: the turn unit, moved as ONE step because its members are read together. `_busy()`
    # reads `_worker` and `_foreground_worker` in one expression under `_turn_lock`; `_start_turn`
    # budgets `_queue` and `_steer_payloads` as one pool; `_live_turn` is read as a pair with
    # `_running_turn_kind`. Split any of these across two objects and a reader sees half a turn --
    # including a snapshot that reports a running turn as finished.
    _turn_lock = _chat_field("_turn_lock")
    _worker = _chat_field("_worker")
    _foreground_worker = _chat_field("_foreground_worker")
    _package_reader = _chat_field("_package_reader")
    _turn_n = _chat_field("_turn_n")
    _queue = _chat_field("_queue")
    _steer_payloads = _chat_field("_steer_payloads")
    _running_turn_kind = _chat_field("_running_turn_kind")
    _live_turn = _chat_field("_live_turn")
    _wake_yield = _chat_field("_wake_yield")
    # Step 5: the last three. `_goal_auto_resumes` is this chat's retry budget; `_agent_wakes` and
    # `_wake_timer` arm a wake whose only effect is appending to THIS chat's queue. All three are read
    # with a default and initialised lazily through the setter, which the property preserves.
    _goal_auto_resumes = _chat_field("_goal_auto_resumes")
    _agent_wakes = _chat_field("_agent_wakes")
    _wake_timer = _chat_field("_wake_timer")
    # The timer for this chat's next wake-up (dgc/wakeups.py): it only ever asks THIS chat to wake.
    _wakeup_timer = _chat_field("_wakeup_timer")

    def _chat(self) -> "Chat":
        """This backend's one chat, created on first use, exactly once.

        LAZY, because `Backend` is routinely built with `object.__new__(Backend)` -- 29 test files do
        it -- and those fixtures assign only the fields they need, so the accessor has to be able to
        make a chat from nothing.

        THROUGH `__dict__`, because the per-chat names are properties that call this; reading
        `self._chat_obj` as an attribute would recurse.

        CREATED UNDER A LOCK, double-checked so the common path takes no lock at all. Without it, two
        threads first-touching a fresh Backend could each build a Chat, and whatever the losing thread
        had written -- a queued turn, a worker reference -- would silently vanish with it. Production
        is safe today only because `Backend.__init__` assigns `self.ui` before any thread exists, so
        the chat is always made single-threaded. That is an ordering nobody wrote down, and P3 creates
        chats mid-session, where it stops being true. The lock is module-level because the per-chat
        turn lock now lives ON the chat and cannot guard its own creation.
        """
        chat = self.__dict__.get("_chat_obj")
        if chat is None:
            # Built OUTSIDE the lock, so the allocation -- the CALL most likely to trigger a GC pass
            # and run a finalizer -- never happens while it is held. The lock then guards only the
            # publish, and the re-read means a racing or re-entrant creator's chat wins and this one
            # is simply discarded: nothing has been written to it yet, so nothing is lost.
            fresh = Chat()
            with _CHAT_CREATE_LOCK:
                chat = self.__dict__.get("_chat_obj")
                if chat is None:
                    self.__dict__["_chat_obj"] = chat = fresh
        return chat

    def __init__(self, config: Config, *, host: "Host | None" = None, chat_id: str = ""):
        from .trust import is_trusted
        self.workspace_trusted = is_trusted(config, config.project_root)
        if not self.workspace_trusted:
            config.hold_untrusted_mode()
        self.config = config
        self.chat_id = chat_id
        self._host = host
        if host is None:
            # Standalone: this backend is the whole process and owns its wire.
            self.em = HistoryEmitter(
                sys.stdout, validator=event_error,
                sanitizer=lambda event: sanitize_event(event, secret_values(self.config)))
            registry = PendingRequests()
        else:
            # One chat of a Host: its view of the process's one wire and one id space.
            self.em = HistoryEmitter(core=host.core, chat_id=chat_id)
            registry = host.pending
        # What this chat cancels or answers is only its own; ids stay unique across chats.
        self.pending = registry.view(chat_id)
        self._peer_thread = None
        self._peer_stop = None
        self.ui = HeadlessUI(self.em, self.pending,
                             float(config.get("approval_timeout_s", 300) or 300))
        self.ui.preview_root = config.project_root   # edit previews on approval cards
        # The editor starts a wake-up's turn by itself (dgc/wakeups.py): the chat is offered wake_later.
        self.ui.wakeups_supported = True
        # This frontend runs a Work turn on Claude Code or Codex as its own turn when Dev Mode makes the CLI its model
        # only (dgc/work_cli.py); the Agent asks before using the CLI as a turn's model.
        self.ui.cli_model_enabled = True
        self.agent = Agent(config, self.ui)
        if host is not None:
            # Chats on one `dgc serve` share a pid, and the peer registry skips its own process's
            # note: two chats in one checkout never knew about each other. The host answers.
            self.agent._sibling_peers = lambda: host.siblings_of(self)
            self.agent._sibling_holding = lambda path: host.session_open_elsewhere(self, path)
        # A plugin install's connect is cancelled by closing its chat, not by the turn's Stop.
        self._package_cancel = threading.Event()
        self.ui.cancelled = self.agent.cancelled
        self.ui._goal_hook = self._emit_goal
        self.ui._cache_hook = self._publish_cache_clock
        self.ui._rule_hook = self._add_rule
        self.ui._steering_hook = self._steering_applied
        self.ui._pips_settings_hook = self._emit_config     # pips_settings (when asked for), then config
        self.ui._seeing_switch_hook = self._seeing_switch    # "Switch to <model>" on the card for a picture (seeing.py)
        self.agent.session_file = sessions_mod.new_path(config.project_root)
        self._worker: threading.Thread | None = None
        self._foreground_worker: threading.Thread | None = None
        # Reading a package is NOT a foreground operation. It runs while a turn runs, and it must
        # not occupy the slot prompts are refused against -- see _start_package_reader.
        self._package_reader: threading.Thread | None = None
        self._turn_lock = threading.RLock()
        self._turn_n = 0
        # ordered (prompt, images, typed context[, kind[, request_id[, resolved Pip references]]]).
        # The request id is kept so a
        # prompt that never ran can be handed back to the editor that sent it (see close()).
        self._queue: list[tuple] = []
        self._goal_auto_resumes = 0   # consecutive automatic goal restarts after a failed turn
        self._steer_payloads: dict[str, tuple] = {}
        self._model_list_lock = threading.Lock()
        self._pips_command_lock = threading.Lock()
        self._pips_commands: list[dict] = []
        self._pips_control_thread = None
        # Background monitors. The flag is what exposes the `monitor` tool: only this backend (and
        # the TUI) can deliver events and start a turn on one. `dgc -p --output-format json` shares
        # HeadlessUI but never runs this constructor, so it never offers the tool.
        self._running_turn_kind = ""
        self._wake_yield = False
        self._wake_suppressed = 0
        self._wake_timer: threading.Timer | None = None
        self._monitors_timer: threading.Timer | None = None
        self._monitors_timer_lock = threading.Lock()
        self.agent.monitors.listener = self._on_monitor
        self._wakeup_timer = None
        self.agent.wakeups.on_change = self._on_wakeups
        self._agents_timer: threading.Timer | None = None
        self._agents_timer_lock = threading.Lock()
        self.agent.subagents.listener = self._on_subagent
        self.agent.on_detached_ended = self._on_detached_ended
        # A helper's runs changed: one ended and its conversation is kept, or it was continued (agent_runs).
        self.agent.on_helper_runs = self._on_helper_runs
        # An earlier turn's Edited card changed after that turn ended (turn_files).
        self.agent.on_turn_files = self._on_turn_files
        self._agent_wakes: list[dict] = []
        self.ui.monitor_wake_enabled = True
        # The person may move a helper or command the turn waits on to the background
        # (background_now, dgc/background_now.py).
        self.ui.background_now_enabled = True
        # Background shells (bash with background:true), for the editor's task list. Pushed only
        # once this chat's client has sent one of the commands that answer with them, so a client
        # that has never heard of `background_shells` is never sent one (see _on_background_shell).
        self._background_shells_on = False
        self._background_since = 0.0            # ended shells before this (the last reset) are gone
        self._background_timer: threading.Timer | None = None
        self._background_timer_lock = threading.Lock()
        self.agent.ctx.on_background = self._on_background_shell

    def _add_rule(self, rule_text: str) -> None:
        try:
            Rule.parse(rule_text, "allow")  # validate before persisting
            self.config.permissions.setdefault("allow", []).append(rule_text)
            self.config.save()
        except Exception:
            pass

    def _session_policy_capability(self) -> dict:
        """What this process made of DGC_SESSION_POLICY, so its launcher can confirm it applied.

        ``digest`` is the SHA-256 of the policy text it read ("" when none was set), ``error``
        says why a policy was rejected (every tool is then denied), and ``sandbox`` names the
        backend confining shell commands, or "" when they run unconfined.
        """
        from . import sandbox
        from .permissions import session_policy
        policy = session_policy()
        backend = sandbox.available() if sandbox.requested(self.config) else None
        return {"version": 1, "digest": policy.digest if policy is not None else "",
                "error": policy.error if policy is not None else "", "sandbox": backend or ""}

    def _ready_payload(self) -> dict:
        """The validated backend handshake: everything `ready` says."""
        return dict(version=__version__, protocol_version=PROTOCOL_VERSION,
            capabilities={**_ARTIFACT_CAPABILITY, "mods": {"version": 1, "offers": 1, "consent_reviews": 1},
                          "typed_editor_context": True, "multi_root": True, "usage": True,
                          "goal_state": True, "goal_runner": True, "saved_plan": True, "command_registry": True,
                          "provider_model_discovery": True, "headless_mcp_catalog": True,
                          "headless_mcp_call": True, "headless_skill_catalog": True,
                          "headless_feature_management": True,
                          "headless_handoff": True, "headless_hook_catalog": True,
                          "hook_activity": True, "correlated_state_requests": True,
                          "ultra_profile": True, "composer_selections": True, "skill_management": True,
                          # list_sessions takes limit, offset and query; an item found by what was said
                          # carries match (dgc/session_index).
                          "session_paging": True,
                          "session_attachments": 1,     # list/get_session_attachment: Work's attachments in the Library
                          "usage_limits": 1,            # get_usage_limits / usage_limits: the usage meter (0.52)
                          # ChatGPT · your plan (dgc/chatgpt_plan.py, `dgc chatgpt-plan`): its sign-in's state as this
                          # process started, for the model picker's rail entry (no token, no network).
                          "chatgpt_plan": _plan_capability(),
                          "library_picture": 1,         # library_picture: Save to Library on a picture in the chat (18 Nov)
                          # list_sessions {scope: "all"}: every project's sessions, each with its folder (12 Nov).
                          "session_scopes": True,
                          # Archive and Restore for Work sessions, and a new named one (13 Nov): archive_session,
                          # list_sessions {archived}, delete_session {archived}, create_session.
                          "session_archive": True,
                          # A goal runs one turn per cycle here (the editor's backend, 12 Nov).
                          "goal_turns": self._goal_turns_wanted(),
                          "plugin_management": True, "plugin_keys": True,
                          # Each installed plugin's name by its servers ({"example": "MCP Apps example"}): an Allow
                          # card for a plugin's tool names the plugin as its card does, before the plugin list loads.
                          "plugin_names": _plugin_names(),
                          # set_plugin_sign_in_scopes: what a plugin's sign-in may do (GitHub's checklist), and
                          # Sign in again with it; the plugin list's keys carry sign_in_scopes and signed_in.
                          "plugin_sign_in_scopes": True, "app_connectors": True, "composio_connections": False, "mcp_context": True, "mcp_management": True, "history_snapshot": True,
                          # get_outline: every prompt of the session (`outline`), for the editor's prompt rail.
                          "outline": 1,
                          "goal_inputs": True, "goal_replace_guard": True, "live_goal_replace": not delegated(self.config), "live_goal_edit": not delegated(self.config), "live_goal_start": not delegated(self.config), "workflows": True, "workspace_inspection": True, "chat_inspection": True,
                          "live_steering": True, "steer_queued": True, "queue_edit": True, "live_modes": True, "question_forms": True,
                          "open_asks": True,
                          # resume_session takes saved_mode: true, sent when the person reopens a chat themselves
                          # (the editor's list, a tab after a reload): it comes back in the mode it had, re-checked
                          # against trust. Without it a reopen only lowers the mode, as an SDK app's always does.
                          "resume_saved_mode": True,
                          # set_model and set_config with scope=session keep the provider,
                          # model and effort in this Work chat only, even after reload.
                          "session_model_route": True,
                          # model_fallback: set_config with scope=session takes fallback_model, fallback_base_url,
                          # fallback_api_mode and fallback_api_key (this chat's fallback, kept with it, never its key),
                          # or fallback_engine (Claude Code or Codex as its fallback; get_config's opt-in field of the
                          # same name says which), and model_fallback says while the fallback answers (D14).
                          "model_fallback": 1,
                          # agents_model (0.52): set_config scope=session takes subagent_model, subagent_base_url,
                          # subagent_api_mode and subagent_api_key (this session's own agents model, kept with it,
                          # never its key; it wins over DGC Router); reset_agents_model goes back to Settings';
                          # get_agents_model answers agents_model.
                          "agents_model": 1,
                          # subagent_fallback (0.52): the sub-agents' own fallback, subagent_fallback_model, _base_url,
                          # _api_mode and _api_key: in Settings (set_config), or this session's own (scope=session),
                          # kept and followed as the agents model is; agents_model says which (fallback_*);
                          # reset_agents_model takes part "model" or "fallback"; get_config sends the four
                          # subagent_fallback_* fields when asked; list_models_at takes role "subagent_fallback".
                          "subagent_fallback": 1,
                          "model_defaults": True,
                          "subscription_defaults": True,
                          # False: nothing chose a model (no saved route, no DGC_MODEL, no subscription), so the model
                          # named here is only DGC's built-in default and may not exist. An editor says "No provider".
                          "model_chosen": _model_chosen(self.config),
                          "saved_route": _saved_route(self.config),
                          # The client answers with set_workspace_roots.ask_options when it can
                          # draw the options too; ready.capabilities is a free-form object, so
                          # advertising one costs an older client nothing.
                          "ask_options": True,
                          # The client answers with set_workspace_roots.agent_faces when it draws
                          # the registry's face slots; only then do agent frames carry face_slot.
                          "agent_faces": True,
                          # The client answers with set_workspace_roots.request_deadline when it draws a card's
                          # countdown; only then is request_deadline sent beside an Allow card with a time limit.
                          "request_deadline": True,
                          # set_plugin_permission: a plugin's page in Settings sets what it may do without asking;
                          # plugin_catalog rows carry `permission` and `moves_money`.
                          "plugin_levels": True,
                          "resume_turn": True, "monitors": True, "wakeups": True, "goal_runs": True, "usage_ledger": True, "pip_usage_report": True,
                          # get_usage / get_pip_usage_report take `system`, and each by_model row names the
                          # system it ran on (system, system_id, system_kind): Token usage by system.
                          "usage_by_system": True,
                          # set_config takes subagent_thinking, and get_config `fields` "subagent_settings" sends it
                          # back as a subagent_settings event (Settings -> Models -> Sub-agents -> Thinking).
                          "subagent_thinking": 1,
                          # A reopened chat starts again the monitors DGC's stopping ended and says
                          # so with `monitor_restart`; `restart_monitor {key}` is that note's Restart.
                          "monitor_restart": True,
                          # ...and says which background commands, sub-agents and troupes the restart
                          # stopped (`task_interrupted`); `rerun_task {key, how}` is Run again / Resume.
                          "task_interrupted": True,
                          "agents": True, "image_views": True, "model_retry": True,
                          # This CLI accepts `agent_control`: the user may steer or stop ONE
                          # background sub-agent instead of ending the whole turn. Gated because
                          # an older CLI answers the command with command_rejected/invalid_command
                          # (command_error runs before every arm) and a client has no other way to
                          # find out. ready.capabilities is a free-form object, so advertising one
                          # costs an older client nothing. NO set_workspace_roots echo-back is
                          # needed: `agent_message` is only ever a reply to this command, so a
                          # client that cannot send it can never receive the event.
                          "agent_control": True,
                          # agent_control close also stops ONE foreground sub-agent, and the turn
                          # goes on: its parent is told the user stopped it. Without this a client
                          # can only end the whole turn to stop a foreground child.
                          "agent_control_foreground": True,
                          # background_now: Run in background on a foreground sub-agent or `bash`
                          # command the turn is waiting on (dgc/background_now.py). An older CLI
                          # rejects the command as invalid_command, so a client shows the button
                          # only when this is here.
                          "background_now": {"version": 1},
                          # The Agent map's task list: background_shells, and list_background_shells,
                          # stop_background_shell and get_background_output (shell or monitor ids).
                          "background_tasks": {"version": 1},
                          "editor_liveness": True, "produced_files": True, "agent_steps": True,
                          # A window that goes can leave this backend running (set_detach, detach,
                          # dgc/serve_detach.py); `elsewhere` says a window already shows the session
                          # this one asked to reattach to.
                          **self._detach_capability(),
                          # editor_app and session_holder: where a session another window holds is open, and
                          # what runs there, for the line beside Open here (dgc/holder_note.py). Only a Host.
                          **({"session_holder": 1} if getattr(self, "_host", None) is not None else {}),
                          # One process writes to a session at a time, for as long as it has it open
                          # (dgc/session_owner.py): watch_session_owner, session_held, and resume_session of a
                          # held session refused (reason session_held) for a client that doesn't watch.
                          "session_owner": 1,
                          # The chat panel can say what is on screen, so a takeover stops being
                          # decided by whether a process is alive. Gated: an older CLI would answer
                          # a heartbeat with command_rejected every 20s.
                          "editor_state": True,
                          "pips_supported": _pips_platform_supported(), "pips_api_version": PIPS_API_VERSION,
                          "pips_setup_notifications": 1,
                          "pip_references": 1,
                          # 3: a mark whose name is the words of the text (`wired`), a Pip's or a file's.
                          "display_mentions": 3,
                          # send_pip_message takes display_mentions: a Pip's chat draws its marks in the bubble.
                          "pip_display_mentions": 1,
                          # A finished Pip run reaches the chats it reports to as a card in the
                          # transcript (pip_report events, {role: "pip_report"} history markers),
                          # once the client sends watch_pip_reports; pip_report_dismiss removes one.
                          # Never a turn (dgc/pip_report_delivery.py).
                          "pip_reports": 1,
                          # Ask DGC to fix on a report card starts a background fix in this chat
                          # (start_pip_fix, pip_fix, list_pip_fixes, undo_pip_fix, get_pip_fix_change;
                          # dgc/pip_fix.py): no turn, its card is its status, Review and Undo after.
                          "pip_fix": 1,
                          # Which of this chat's Pips are running now (the chip above the box): once the client
                          # sends watch_pip_runs, a pip_runs_running event, then another whenever that changes.
                          "pip_runs_running": 1,
                          # A finished background agent's report in the chat (dgc/agent_reports.py): once the
                          # client sends watch_agent_reports, each wake turn's turn_start is followed by an
                          # agent_report per agent it delivers, and get_history replays them.
                          "agent_reports": 1,
                          # A finished helper can be asked to do more, with its memory (dgc/helper_memory.py):
                          # continue_agent {id, text}; once the client sends watch_agent_runs, agent_runs says
                          # which helpers can be continued and each one's runs.
                          "continue_agent": 1,
                          # The Edited card lists what the turn's recovery point restores, counted here:
                          # once the client sends watch_turn_files, a turn_files before each turn_end.
                          "turn_files": 1,
                          # rewind_preview {index}: how many files a rewind to that point restores now, for
                          # the Undo question on an older turn's card (it takes back every turn after it too).
                          "rewind_preview": 1,
                          # undo_to {index, overwrite?}: a rewind answered by undo_result, which says why
                          # it stopped (whose changes, or what failed), what commands changed that it left,
                          # and which background helpers it stopped; `overwrite` is Undo anyway.
                          "undo_to": 1,
                          # user_saved {paths, at}: the person's saves in the editor, so a file saved
                          # while a command ran is never taken for the command's change.
                          "user_saved": 1,
                          # Undo merges the person's edits: rewind_preview names the files it merges
                          # (`merged`), the ones it holds back (`held` [{path, reason}]) and the ones a command
                          # changed (`commands`); undo_to takes `keep` (left as they are); undo_result says
                          # which it merged and kept.
                          "undo_merge": 1,
                          # A Pip computer's full screen streams over pip_desktop / pip_desktop_data.
                          "pips_desktop": 1,
                          # pip_desktop open takes `number`: which of the Pip's computers (Pips API 86).
                          "pips_desktop_numbers": 1,
                          # DGC Browser's own tab (no screen here) streams Chrome's real window over
                          # dgc_browser_screen / dgc_browser_screen_data, as a Pip computer's screen does.
                          "dgc_browser_screen": 1,
                          # Troupes (dgc/troupe.py): troupe_started/progress/finished, list_troupes, stop_troupe.
                          "troupe": 1,
                          # /learn (dgc/skill_learn.py): learn_skill drafts a skill (skill_draft), save_skill writes
                          # the shown one (skill_saved). Nothing is written before Save.
                          "learn": {"version": 1},
                          "pips_enabled": self.config.get("pips_enabled", False) is True,
                          # Additive capability data keeps strict older SDK ready-event
                          # validators working. IDs are private registry references,
                          # never paths or ownership claims from a transcript.
                          "workspace_identity": self._workspace_identity_meta(),
                          # Both the flag and where to write, inside capabilities: a new TOP-LEVEL
                          # field on `ready` is fatal to a client that has not opted in -- the SDK
                          # refuses the whole event with "ready has an undeclared field".
                          "image_spool": True, "image_spool_dir": str(self._image_spool()),
                          # What one prompt may carry (Limits for everyone, 10 Nov), so the editor allows what this
                          # backend takes and an older one keeps its own.
                          "attachment_limits": attachment_limits(),
                          # Dev Mode's capacity limits (dgc/dev_mode.py), for Settings → Dev Mode's Limits group.
                          "dev_limits": dev_mode_limits(),
                          "dev_mode_tools": 1,          # set_config takes dev_mode_tools (the editor shows its switch)
                          # set_config takes dev_subscription_tools; whether it is on; the CLIs it applies to.
                          "dev_subscription_tools": dev_subscription_capability(self.config),
                          "settings_undo": 1,           # undo_setting_change: Undo on a settings change's line
                          # A spooled `image/heic` or `image/heif` (an iPhone photo) is taken and sent on as
                          # a JPEG (photos.heic_to_jpeg), or refused with one sentence saying what to install.
                          "heic_images": True,
                          # context_breakdown is understood: what fills the window, part by part.
                          "context_breakdown": 1,
                          # MCP Apps (dgc/mcp_apps.py): plugins' cards, once the client sends watch_mcp_apps; what a
                          # card asks is mcp_app_call / mcp_app_answer / mcp_app_message / mcp_app_context, and
                          # mcp_app_get gives one card's page. `protocol` is the MCP Apps revision the bridge speaks.
                          "mcp_apps": {"version": 1, "protocol": "2026-01-26"},
                          # server_window is understood: the window a vLLM, SGLang or llama.cpp server was
                          # started with, asked once and then sent as it changes.
                          "server_window": 1,
                          # list_models_at is understood: the models at a host as Settings has it typed, with a
                          # saved key only for the host it is bound to (models_at answers).
                          "list_models_at": 1,
                          # model_window_at is understood (0.52): the most tokens a model at a host takes, by the
                          # same address and key rules (model_window answers; 0 when nothing says).
                          "model_window_at": 1,
                          # set_helper_connections and connection_route_request (0.52): a helper on one of the
                          # user's saved connections, named in their own words; its key asked for when it starts.
                          "helper_connections": 1,
                          # Settings -> Models -> "A model that can see" (seeing: list, set; dgc/seeing.py).
                          "seeing": 1,
                          # save_model_provider is understood: a provider saved in Settings, kept in secrets.json for
                          # the Pips set to it, answered by model_provider_saved.
                          "saved_model_providers": 1,
                          # DGC Router (dgc/router.py): router_status / router_update / router_probe / router_find,
                          # each answered by router_status; router_changed follows once a client has asked.
                          "router": self._router_capability(),
                          # permission_request.choices is exactly the answers its card offers: one without
                          # "always" (a DGC Router change, a look on the network) is asked every time.
                          "permission_choices": 1,
                          # Image generation (dgc/images.py): images_list / images_update / images_generate /
                          # images_library; images_made follows once a client has sent one of them.
                          "images": self._images_capability(),
                          # Video generation (dgc/videos.py): videos_jobs / videos_stop / videos_generate /
                          # videos_library; video_job follows once a client has sent one of them.
                          "videos": self._videos_capability(),
                          # Favorites in the Library (dgc/favorites.py): favorites_list / favorites_set, each
                          # answered by one `favorites` event with the whole list.
                          "favorites": self._favorites_capability(),
                          # The web search providers set_config's search_provider takes (Settings -> Web search
                          # offers only these): an older CLI refuses the whole save on one it doesn't know.
                          "search_providers": list(SEARCH_PROVIDERS),
                          # Each of these providers keeps its own key (set_config search_api_key_<provider>,
                          # "" removes it), and which have one saved now; never a key itself.
                          "search_keys": self._search_keys_capability(),
                          # A turn the CLI runs whole can't take a message half-way; one where it is only the model
                          # (Dev Mode, dgc/work_cli.py) is the Agent's own turn, which can.
                          "steering_native": not delegated(self.config),
                          "session_policy": self._session_policy_capability(),
                          **self._chats_capability(), **self._chatdgc_capability()},
            **self._chat_fields())

    # ---- DGC Router (0.51, dgc/router.py) ------------------------------------------------------------------------
    _ROUTER_COMMANDS = ("router_status", "router_update", "router_probe", "router_find", "router_hardware",
                        "router_suggest", "router_thinking")

    def _router_capability(self) -> dict:
        from . import router as router_mod
        try:
            enabled = router_mod.enabled(self.config)
        except Exception:                      # noqa: BLE001 -- a stub config in a test harness
            enabled = False
        # pips_default: Settings may set the Pips default to the Router (pips_model "router" or
        # "router:<system>/<model>", dgc/pip_models.py pips_router_default). status: each system's row also carries
        # `available` (every model its server serves) and the server's own room (server_slot_context, server_kv_tokens).
        # thinking: each model row of a system carries `thinking` (its choice; absent: the helper's own level) and
        # `thinks` (whether its server says it can), each lease the level its helper uses, and router_thinking sets it.
        # providers: router_update add_system takes `provider` (a saved provider's id) and a system row carries it.
        # prices: set_model takes price_in / price_out and model rows carry them (with price_from).
        return {"version": 1, "commands": list(self._ROUTER_COMMANDS), "enabled": bool(enabled), "pips_default": 1,
                "status": 2, "thinking": 1, "providers": 1, "prices": 1}

    def _router_command(self, cmd: dict) -> None:
        """One router_* command, on a thread of its own (a probe or a look on the network takes seconds), answered by
        router_status naming its request, or command_rejected. From then on this client hears router_changed."""
        t = str(cmd.get("type") or "")
        request_id = str(cmd.get("request_id") or "")
        if not 1 <= len(request_id) <= 128:
            self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                         message="request_id must contain 1-128 characters")
            return
        self._router_watch()

        def reject(reason: str, message: str) -> None:
            self.em.emit("command_rejected", command=t, reason=reason,
                         message=redact_value(message, secret_values(self.config)), request_id=request_id)

        if t == "router_update" and cmd.get("action") == "prefer":
            # The next turn's helpers run here (an SDK run with system=). Answered at once, in order, so the prompt
            # that follows sees it; the turn's end clears it. Nothing is saved.
            from . import router as router_mod
            system, model = str(cmd.get("system") or ""), str(cmd.get("model") or "")
            if system or model:
                try:
                    router_mod.ROUTER.candidates(self.config, "subagents", system=system, model=model)
                except router_mod.RouteRefused as exc:
                    return reject("unknown_system", str(exc))
            self.agent._router_prefer = {"system": system, "model": model} if (system or model) else None
            change = (f"The next turn's helpers run on {system or 'any system'}" + (f" ({model})" if model else "")
                      if (system or model) else "DGC picks a system for each helper")
            self.em.emit("router_status", request_id=request_id, status=router_mod.status(self.config), change=change)
            return

        def work() -> None:
            from . import router as router_mod
            from . import router_tools
            config = self.config
            extra: dict = {}
            try:
                if t == "router_update":
                    change = {key: value for key, value in cmd.items() if key not in ("type", "request_id", "chat_id")}
                    if change.get("action") == "set_key":
                        system = router_mod.find_system(router_mod.settings(config), str(change.get("system") or ""))
                        if system is None:
                            return reject("unknown_system", f"There is no system {change.get('system')!r}.")
                        config.set_router_key(system["id"], str(change.get("key") or ""))
                        extra["change"] = (f"Saved the key for {system['name']}" if change.get("key")
                                           else f"Removed the key for {system['name']}")
                        router_mod.ROUTER._changed("settings")
                    else:
                        if "key" in change:
                            return reject("key_not_here", "A key goes only with action set_key.")
                        # Settings' Add picks the models itself when the server has none loaded (pick_later).
                        plan = router_tools.plan_update(config, change, pick_later=True)
                        router_tools.apply_plan(config, plan)
                        extra["change"] = plan.said()
                elif t == "router_thinking":
                    # How hard a helper on one model of one system thinks ("" = the helper's own level).
                    plan = router_tools.plan_update(config, {"action": "set_model", "system": str(cmd.get("system") or ""),
                                                             "model": str(cmd.get("model") or ""),
                                                             "thinking": str(cmd.get("thinking") or "")})
                    router_tools.apply_plan(config, plan)
                    level, where = str(cmd.get("thinking") or ""), router_mod.find_system(plan.after, plan.system_id)
                    named = f"{cmd.get('model')} on {where['name'] if where else plan.system_id}"
                    extra["change"] = (f"{named}: thinking {router_tools.thinking_words(level)}" if level
                                       else f"{named}: thinking as the helper does")
                elif t == "router_probe":
                    checks = cmd.get("checks") if isinstance(cmd.get("checks"), list) else None
                    extra["probe"] = router_tools.probe(config, str(cmd.get("system") or ""),
                                                        model=str(cmd.get("model") or ""), checks=checks)
                elif t == "router_find":
                    from .router_probe import ProbeError, find
                    try:
                        extra["found"] = find()
                    except ProbeError as exc:
                        return reject("find_failed", str(exc))
                elif t == "router_hardware":
                    from . import router_hardware
                    system = router_mod.find_system(router_mod.settings(config), str(cmd.get("system") or ""))
                    if system is None:
                        return reject("unknown_system", f"There is no system {cmd.get('system')!r}.")
                    said = []
                    if "url" in cmd:
                        plan = router_tools.plan_update(config, {"action": "set_hardware", "system": system["id"],
                                                                 "hardware_url": str(cmd.get("url") or "")})
                        router_tools.apply_plan(config, plan)
                        said.append(plan.summary + ".")
                        said += [note for note in plan.notes if not ("token" in cmd and "pairing token" in note)]
                        system = router_mod.find_system(router_mod.settings(config), system["id"])
                    if "token" in cmd:
                        config.set_router_hardware_token(system["id"], str(cmd.get("token") or ""))
                        said.append(("Saved the pairing token for " if cmd.get("token") else
                                     "Removed the pairing token for ") + system["name"] + ".")
                    if (system.get("hardware") or {}).get("source", "none") != "none":
                        router_hardware.read_system(config, system, max_age=0)
                        row = router_hardware.status_row(config, system) or {}
                        said.append(f"{system['name']}: " + router_tools.hardware_text(row))
                    extra["change"] = " ".join(said) or f"{system['name']} has no hardware readout."
                    router_mod.ROUTER._changed("settings")
                elif t == "router_suggest":
                    from .router_suggest import SuggestError, suggest
                    try:
                        suggestion = suggest(config, str(cmd.get("system") or ""), context=cmd.get("context"))
                    except SuggestError as exc:
                        return reject("unknown_system" if "no system" in str(exc) else "invalid_change", str(exc))
                    self.em.emit("router_suggestion", request_id=request_id, suggestion=suggestion)
                    return
                status = router_mod.status(config, refresh=bool(cmd.get("refresh")) and t == "router_status")
            except router_tools.UpdateError as exc:
                return reject("invalid_change", str(exc))
            except ValueError as exc:
                return reject("invalid_change", str(exc))
            except Exception as exc:               # noqa: BLE001 -- said, never a dead backend
                return reject("router_failed", f"{type(exc).__name__}: {exc}")
            self.em.emit("router_status", request_id=request_id, status=status, **extra)
        threading.Thread(target=work, name=f"dgc-{t}", daemon=True).start()

    # ---- Favorites in the Library (0.52, dgc/favorites.py) ---------------------------------------------------------
    _FAVORITES_COMMANDS = ("favorites_list", "favorites_set")

    def _favorites_capability(self) -> int:
        return 1

    def _favorites_command(self, cmd: dict) -> None:
        """favorites_list or favorites_set: answered by one `favorites` event naming its request and carrying the
        whole list, or command_rejected with why in words. A small file read and written: done on the spot, and
        allowed while a reply runs (a star is the Library's, never the chat's)."""
        from . import favorites
        t = str(cmd.get("type") or "")
        request_id = str(cmd.get("request_id") or "")
        if not 1 <= len(request_id) <= 128:
            self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                         message="request_id must contain 1-128 characters")
            return
        try:
            items = (favorites.mark(cmd.get("kind"), cmd.get("id"), cmd.get("on") is True)
                     if t == "favorites_set" else favorites.listing())
        except favorites.FavoriteError as exc:
            self.em.emit("command_rejected", command=t, reason=exc.reason, message=str(exc), request_id=request_id)
            return
        except Exception as exc:               # noqa: BLE001 -- said, never a dead backend
            self.em.emit("command_rejected", command=t, reason="favorites_failed",
                         message=f"The Library's favorites couldn't be saved ({type(exc).__name__}).",
                         request_id=request_id)
            return
        self.em.emit("favorites", request_id=request_id, items=items)

    # ---- Image generation (0.51, dgc/images.py) ------------------------------------------------------------------
    _IMAGES_COMMANDS = ("images_list", "images_update", "images_generate", "images_library")

    def _images_capability(self) -> dict:
        from . import images as images_mod
        try:
            count = len(images_mod.settings(self.config).get("generators") or [])
        except Exception:                      # noqa: BLE001 -- a stub config in a test harness
            count = 0
        return {"version": 1, "commands": list(self._IMAGES_COMMANDS), "generators": count}

    def _images_status(self, refresh: bool = False) -> dict:
        from . import images as images_mod
        return images_mod.listing(self.config, project_root=getattr(self.config, "project_root", None),
                                  refresh=refresh)

    def _images_command(self, cmd: dict) -> None:
        """One images_* command, on a thread of its own (a test or a generation takes seconds), answered by one event
        naming its request, or command_rejected. From then on this client hears images_made."""
        t = str(cmd.get("type") or "")
        request_id = str(cmd.get("request_id") or "")
        if not 1 <= len(request_id) <= 128:
            self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                         message="request_id must contain 1-128 characters")
            return
        ui = getattr(self, "ui", None)
        if ui is not None:
            ui._images_watch = True

        def reject(reason: str, message: str) -> None:
            self.em.emit("command_rejected", command=t, reason=reason, message=message, request_id=request_id)

        def work() -> None:
            from . import images as images_mod
            from . import images_admin
            config = self.config
            try:
                if t == "images_list":
                    self.em.emit("images_status", request_id=request_id,
                                 status=self._images_status(bool(cmd.get("refresh"))))
                elif t == "images_library":
                    found = images_mod.library(query=str(cmd.get("query") or ""), surface=str(cmd.get("surface") or ""),
                                               limit=int(cmd.get("limit") or 60), offset=max(0, int(cmd.get("offset") or 0)))
                    self.em.emit("images_library", request_id=request_id, images=found["images"], total=found["total"],
                                 **({"next_offset": found["next_offset"]} if found["next_offset"] is not None else {}))
                elif t == "images_update":
                    fields = {key: value for key, value in cmd.items() if key not in ("type", "request_id", "action",
                                                                                      "chat_id")}
                    out = images_admin.apply(config, str(cmd.get("action") or ""), fields,
                                             project_root=getattr(config, "project_root", None))
                    extra = {}
                    if out.get("pending"):
                        extra["pending"] = {key: out[key] for key in ("generator", "mapping", "mapping_lines", "notes")
                                            if key in out}
                    if out.get("notes"):
                        extra["notes"] = list(out["notes"])
                    if out.get("tested") or out.get("check"):
                        extra["tested"] = out.get("tested") or {out["generator"]["id"]: out["check"]}
                    self.em.emit("images_status", request_id=request_id, status=self._images_status(),
                                 change=out.get("summary", ""), **extra)
                else:
                    self.em.emit("images_result", request_id=request_id, **self._images_generate(cmd))
            except images_admin.ChangeError as exc:
                return reject("invalid_change", str(exc))
            except (ValueError, OSError) as exc:
                return reject("images_failed", str(exc))
            except Exception as exc:               # noqa: BLE001 -- said, never a dead backend
                return reject("images_failed", f"{type(exc).__name__}: {exc}")
        threading.Thread(target=work, name=f"dgc-{t}", daemon=True).start()

    def _images_generate(self, cmd: dict) -> dict:
        """images_generate: one generation outside a turn. A generator that asks runs only with approve: true."""
        from pathlib import Path
        from . import image_tools
        config = self.config
        root = Path(getattr(config, "project_root", ".") or ".")
        approve = cmd.get("approve") is True
        from .images import session_folder
        surface = image_tools.Surface(name="sdk", root=root, project_root=root, interactive=False,
                                      approve=lambda card: "once" if approve else "no",
                                      where={"project": str(root)}, owner="images_generate",
                                      home=session_folder("sdk"))
        args = {key: cmd[key] for key in ("prompt", "size", "aspect", "count", "images", "mask", "generator", "model",
                                          "seed", "negative_prompt", "save_to") if cmd.get(key) not in (None, "")}
        try:
            plan = image_tools.prepare(config, args, surface)
        except image_tools.Refused as exc:
            return {"ok": False, "text": f"error: {exc}", "images": [], "error": {"kind": "bad_request",
                                                                               "message": str(exc)}}
        if plan.asks and not approve:
            return {"ok": False, "text": f"{plan.generator['name']} asks before each image: send approve: true to "
                    "make it", "images": [], "generator": plan.generator["id"], "card": plan.card(),
                    "error": {"kind": "needs_approval", "message": plan.summary()}}
        outcome = image_tools.execute(config, plan, surface)
        result = outcome.result
        rows = [{"path": str(item.path), "rel": item.rel, "sidecar": str(item.sidecar), "mime": item.mime,
                 "width": item.width, "height": item.height, "bytes": item.bytes, "seed": item.seed}
                for item in (result.saved if result else [])]
        return {"ok": result is not None, "text": outcome.text, "images": rows,
                **({"generator": result.generator["id"], "model": result.model} if result else {}),
                **({"cost_usd": result.cost} if result is not None and result.cost is not None else {}),
                **({"error": outcome.error.as_dict()} if outcome.error is not None and result is None else {})}

    # ---- Video generation (0.51, dgc/videos.py) ------------------------------------------------------------------
    _VIDEOS_COMMANDS = ("videos_jobs", "videos_stop", "videos_generate", "videos_library")

    def _videos_capability(self) -> dict:
        from . import images as images_mod, videos as videos_mod
        try:
            count = len(videos_mod.generators(images_mod.settings(self.config)))
        except Exception:                      # noqa: BLE001 -- a stub config in a test harness
            count = 0
        return {"version": 1, "commands": list(self._VIDEOS_COMMANDS), "generators": count}

    def _videos_watch(self) -> None:
        """This client asked about videos: from now on it hears video_job for this chat's jobs, the ones it started
        outside a turn, and the ones it asked about."""
        if getattr(self, "_video_listener", None) is not None:
            return
        from . import videos as videos_mod
        import weakref
        ref = weakref.ref(self)
        self.__dict__.setdefault("_videos_asked", set())

        def heard(job: dict, change: str) -> None:
            backend = ref()
            if backend is None:
                videos_mod.JOBS.remove_listener(heard)
                return
            backend._video_heard(job, change)
        self._video_listener = heard
        videos_mod.JOBS.add_listener(heard)

    def _video_heard(self, job: dict, change: str) -> None:
        from . import videos as videos_mod
        target = job.get("target") or {}
        session = getattr(getattr(getattr(self, "agent", None), "session_file", None), "stem", "") or ""
        if not ((session and target.get("session") == session) or job["id"] in self.__dict__.get("_videos_asked", ())):
            return
        try:
            self.em.emit("video_job", job=redact_value(videos_mod.view(job), secret_values(self.config)))
        except Exception:                      # noqa: BLE001 -- a closed wire
            pass

    def _videos_command(self, cmd: dict) -> None:
        """One videos_* command, answered by one event naming its request (video_jobs or videos_library), or
        command_rejected. Read and Stop work while a turn runs."""
        t = str(cmd.get("type") or "")
        request_id = str(cmd.get("request_id") or "")
        if not 1 <= len(request_id) <= 128:
            self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                         message="request_id must contain 1-128 characters")
            return
        self._videos_watch()

        def reject(reason: str, message: str) -> None:
            self.em.emit("command_rejected", command=t, reason=reason, message=message, request_id=request_id)

        def work() -> None:
            from . import videos as videos_mod
            config = self.config
            secrets = secret_values(config)
            try:
                if t == "videos_library":
                    found = videos_mod.library(query=str(cmd.get("query") or ""), surface=str(cmd.get("surface") or ""),
                                               limit=int(cmd.get("limit") or 60), offset=max(0, int(cmd.get("offset") or 0)))
                    self.em.emit("videos_library", request_id=request_id,
                                 videos=redact_value(found["videos"], secrets), total=found["total"],
                                 **({"next_offset": found["next_offset"]} if found["next_offset"] is not None else {}))
                    return
                if t == "videos_jobs":
                    wanted = str(cmd.get("job") or "")
                    session = getattr(getattr(self.agent, "session_file", None), "stem", "") or ""
                    try:
                        # A job a reload left behind is polled again here (or watched, while another DGC polls it):
                        # the one asked about, or this chat's own and those no chat owns (the SDK's, the terminal's).
                        if wanted:
                            videos_mod.JOBS.follow(config, wanted)
                        else:
                            videos_mod.JOBS.resume(config, keep=lambda job: not any((job.get("target") or {}).get(k)
                                                                                    for k in ("session", "chat", "pip"))
                                                   or (session and (job.get("target") or {}).get("session") == session))
                    except Exception:                    # noqa: BLE001
                        pass
                    if wanted:
                        job = videos_mod.load(wanted)
                        if job is None:
                            return reject("unknown_job", f"there is no video job {wanted}")
                        rows = [job]
                    else:
                        rows = [job for job in videos_mod.all_jobs(limit=50)
                                if not session or (job.get("target") or {}).get("session") == session
                                or job.get("state") not in videos_mod.TERMINAL]
                    self.__dict__.setdefault("_videos_asked", set()).update(job["id"] for job in rows)
                    self.em.emit("video_jobs", request_id=request_id,
                                 jobs=[redact_value(videos_mod.view(job), secrets) for job in rows])
                    return
                if t == "videos_stop":
                    job = videos_mod.JOBS.stop(config, str(cmd.get("job") or ""))
                    self.em.emit("video_jobs", request_id=request_id,
                                 jobs=[redact_value(videos_mod.view(job), secrets)],
                                 change=redact_value(videos_mod.line(job), secrets))
                    return
                self.em.emit("video_jobs", request_id=request_id,
                             **redact_value(self._videos_generate(cmd), secrets))
            except ValueError as exc:
                return reject("invalid_change", str(exc))
            except Exception as exc:               # noqa: BLE001 -- said, never a dead backend
                return reject("videos_failed", f"{type(exc).__name__}: {exc}")
        threading.Thread(target=work, name=f"dgc-{t}", daemon=True).start()

    def _videos_generate(self, cmd: dict) -> dict:
        """videos_generate: one video outside a turn (the SDK's session.videos.generate). It runs only with
        approve: true; without, the answer is error.kind "needs_approval" with the card."""
        from pathlib import Path
        from . import image_tools, video_tools
        from . import videos as videos_mod
        config = self.config
        root = Path(getattr(config, "project_root", ".") or ".")
        surface = image_tools.Surface(name="sdk", root=root, project_root=root, interactive=False,
                                      where={"project": str(root)}, owner="videos_generate",
                                      video_home=videos_mod.session_folder("sdk"))
        args = {key: cmd[key] for key in ("prompt", "duration_s", "aspect", "resolution", "image", "audio", "generator",
                                          "model", "seed", "negative_prompt", "save_to", "replace")
                if cmd.get(key) not in (None, "")}
        try:
            plan = video_tools.prepare(config, args, surface)
        except video_tools.Refused as exc:
            return {"jobs": [], "change": f"error: {exc}", "error": {"kind": "bad_request", "message": str(exc)}}
        if plan.over_limit or (plan.asks and cmd.get("approve") is not True):
            return {"jobs": [], "card": plan.card(), "change": f"{plan.summary()}: send approve: true to make it",
                    "error": {"kind": "over_limit" if plan.over_limit else "needs_approval",
                              "message": plan.card().get("note") or plan.summary()}}
        started = video_tools.start(config, plan, surface, target={"sdk": True})
        if started.job is None:
            error = started.error.as_dict() if started.error is not None else {"kind": "failed",
                                                                                "message": started.text}
            return {"jobs": [], "change": started.text, "error": error}
        self.__dict__.setdefault("_videos_asked", set()).add(started.job["id"])
        return {"jobs": [videos_mod.view(started.job)], "change": started.text}

    def _router_watch(self) -> None:
        """This client asked about DGC Router: it hears router_changed from now on (debounced to one a second)."""
        if getattr(self, "_router_listener", None) is not None:
            return
        from . import router as router_mod
        state = {"timer": None, "why": ""}
        lock = threading.Lock()

        def send():
            with lock:
                state["timer"], why = None, state["why"]
            try:
                self.em.emit("router_changed", status=router_mod.status(self.config), why=why or "settings")
            except Exception:                      # noqa: BLE001 -- a closed wire or a stub config
                pass

        def changed(why: str) -> None:
            with lock:
                state["why"] = why
                if state["timer"] is None:
                    state["timer"] = threading.Timer(1.0, send)
                    state["timer"].daemon = True
                    state["timer"].start()
        self._router_listener = changed
        router_mod.ROUTER.listen(changed)
        # A change made outside this backend (`dgc router hardware ID ADDRESS --token` in a terminal, another window)
        # reaches the open Settings too, and so does each minute's new hardware reading (release check, 2026-11-03:
        # the readout showed only after a window reload).
        stop = threading.Event()
        self._router_watch_stop = stop

        def watch():
            seen = None
            while True:
                try:
                    now = router_mod.change_marks(self.config)
                except Exception:                  # noqa: BLE001 -- a file being written: look again next time
                    now = seen
                if seen is not None and now is not None and now != seen:
                    changed("settings" if now[0] != seen[0] else "state")
                seen = now
                if stop.wait(router_mod.WATCH_EVERY_S):
                    return
        threading.Thread(target=watch, name="dgc-router-watch", daemon=True).start()

    def _search_keys_capability(self) -> dict:
        """ready.capabilities.search_keys: the web search providers that keep a key of their own, and which of them
        have one saved. The editor's Settings shows each one's state and offers Remove only when this is here; an
        older CLI keeps one key for all of them."""
        saved = []
        for provider in SEARCH_KEY_PROVIDERS:
            try:
                value = self.config.get(SEARCH_KEYS[provider], "")
            except Exception:                   # noqa: BLE001 -- a stub config in a test harness
                value = ""
            if isinstance(value, str) and value:
                saved.append(provider)
        return {"version": 1, "providers": list(SEARCH_KEY_PROVIDERS), "saved": saved}

    def _detach_capability(self) -> dict:
        """ready.capabilities.detach: only a Host offers it, never an SDK session (isolated, or pinned
        to one project), and only where the socket's peer can be checked (Linux, macOS)."""
        from . import serve_detach, serve_relay
        host = getattr(self, "_host", None)
        board = getattr(host, "switchboard", None) if host is not None else None
        if board is None or not serve_detach.offered():
            return {}
        offer = board.capability()
        refused = serve_relay.refused()
        if refused:
            offer["elsewhere"] = refused
        return {"detach": offer}

    def _chatdgc_capability(self) -> dict:
        """ready.capabilities.chatdgc: the Host answers chatdgc_* itself (dgc/chatdgc), so only a Host
        offers it. Chats belong to no project, so a pinned process offers it too."""
        if getattr(self, "_host", None) is None:
            return {}
        # memory_*: one memory about the user (dgc/shared_memory.py), kept by the same process.
        # widget_report: chatdgc_open takes widget_reports, and chatdgc_widget_report is understood. widget_library:
        # chatdgc_widgets is. windows: the window presets chatdgc_window takes, and chatdgc_context is understood.
        # context_breakdown: chatdgc_context_breakdown is, answered by context_breakdown.
        # voice: the voice_* commands (dgc/voice), offered with ChatDGC: a Host's, the same in every folder.
        # voice_replies: chatdgc_send takes `voice` (spoken in voice mode: the reply is asked to sound like speech).
        # question_forms: a reply's card may hold several questions, and chatdgc_answer takes `choices` for it.
        # outline: chatdgc_outline is understood (every prompt of a chat, and the widgets its replies made).
        # holder: chatdgc_holder is understood (where a chat another window holds is open, and whether it is writing).
        # folder: chatdgc_folder, chatdgc_set_folder and chatdgc_work_brief (a folder the chat reads; Continue in Work).
        # mentions: chatdgc_mentions is understood, and chatdgc_send takes display_mentions.
        # fallback: a chat's turn commands take `fallback` (and `fallback_provider`): its fallback model (D14).
        # attachments: how many things one message may carry (Limits for everyone, 10 Nov: 50; it was 10).
        # wakeups: a chat's wake_later (chatdgc_wakeups, chatdgc_wakeup_due, chatdgc_wake, chatdgc_cancel_wakeup).
        from .chatdgc.attachments import MAX_ATTACHMENTS as chat_attachments
        return {"chatdgc": {"version": 1, "widget_report": 1, "widget_library": 1, "chart_library": 1,
                            "windows": list(CHATDGC_WINDOWS),
                            "context_breakdown": 1, "voice_replies": 1, "question_forms": 1, "outline": 1,
                            "holder": 1, "folder": 1, "mentions": 1, "fallback": 1, "attachments": chat_attachments,
                            "wakeups": 1,
                            # library_picture: chatdgc_library_picture, Save to Library on a chat's picture (18 Nov).
                            "library_picture": 1},
                # history: memory_history and memory_undo; learned: memory_watch, then memory_learned when a
                # Work session's look back keeps something (dgc/memory_review.py).
                "memory": {"version": 1, "history": 1, "learned": 1}, "voice": {"version": 1}}

    def _chats_capability(self) -> dict:
        """ready.capabilities.chats: offered only by a Host, and never when DGC_PROJECT_ROOT pins the
        process to one project (an SDK session), which open_chat would otherwise walk out of."""
        if getattr(self, "_host", None) is None or (os.environ.get("DGC_PROJECT_ROOT") or "").strip():
            return {}
        return {"chats": {"version": 1, "max": _MAX_CHATS, "default": self.chat_id}}

    def open(self, request_id: str) -> None:
        """Introduce a chat opened after `ready`: ready's per-chat half, then the same state."""
        self.em.emit("chat_opened", request_id=request_id, **self._chat_fields())
        self._after_open()
        self._emit_config()
        self._publish_model_capabilities()
        self._start_pip_report_watch()

    def _after_open(self) -> None:
        for warning in getattr(self.config, "credential_warnings", ()):
            self.em.emit("info", message=str(warning)[:1000])
        self._emit_context()

    def _chat_fields(self) -> dict:
        """What `ready` says about this chat -- and all `chat_opened` says about a later one."""
        return dict(
            model=self.config.model, mode=self.agent.mode,
            think=self.config.get("thinking", "off"), base_url=self.config.base_url,
            ultra_mode=bool(self.config.get("ultra_mode", False)),
            subagent_base_url=self.config.get("subagent_base_url", ""),
            fallback_base_url=self.config.get("fallback_base_url", ""),
            project_root=str(self.config.project_root),
            workspace_trusted=self.workspace_trusted,
            session_id=self.agent.session_file.stem if self.agent.session_file else None,
            tools_supported=self.agent.client.tools_supported,
            provider=self.agent.client.family,
            provider_capabilities=self.agent.client.capability_snapshot(),
            tools=[t["function"]["name"] for t in TOOL_SCHEMAS],
            skills=[s.name for s in self.agent.skills.values()],
            commands=editor_command_metadata(),
            custom_commands=custom_command_names(self.config.project_root),
            goal=self._goal_snapshot(),
            session_name=str(self.agent.session_name or ""),
            context_size=self._context_window_size())

    def _usage_route(self) -> str:
        """Which usage limits this chat's own model draws on (the usage meter): a subscription CLI's, the ChatGPT plan's
        (its route's key is the plan's marker, dgc.chatgpt_plan.PLAN_KEY), or none."""
        config = getattr(self, "config", None)
        if config is None:
            return ""
        engine = str(config.get("subscription_engine", "") or "")
        if engine in ("codex", "claude"):
            return engine
        from .chatgpt_plan import PLAN_KEY
        return "chatgpt_plan" if not engine and str(config.get("api_key", "") or "") == PLAN_KEY else ""

    def start(self) -> None:
        self.em.emit("ready", **self._ready_payload())
        self._after_open()
        from .pip_fix import sweep_soon
        sweep_soon()                     # fix copies unused for 14 days go, off this thread
        # The backend is genuinely serving now, so this is the moment to tell the other DGCs in
        # this checkout that it exists.
        self._announce_peer("idle")
        self._start_peer_heartbeat()
        # Publish the complete route state immediately after the ready handshake. ``config``
        # carries both native and delegated settings so editors render the route that will run.
        self._emit_config()
        self._publish_model_capabilities()
        self._start_pip_report_watch()
        # A mod explicitly named by an SDK session is part of that session's requested
        # capabilities. Start it before the command reader begins, so an immediate mods_list
        # cannot observe the published host while its process is still stopped. Ordinary
        # installed mods remain asynchronous to keep the editor's ready path responsive.
        if os.environ.get("DGC_MODS_EXTRA", "").strip():
            self._start_mods()
        else:
            threading.Thread(target=self._start_mods, daemon=True, name="dgc-mods").start()

    # ---- the user's mods (dgc/mods): mods, mod_ui, mod_toast, mod_result; mods_list, mod_set, mod_command ------
    def _start_mods(self):
        from .mods import bridge as mod_bridge
        try:
            return mod_bridge.start(self.agent, on_ui=self._mod_ui, surface="work")
        except Exception:                                    # noqa: BLE001 -- a mod's trouble never stops the chat
            return None

    def _mod_ui(self, kind: str, payload: dict) -> None:
        host = getattr(self.agent, "mods", None)
        if kind == "set":
            self.em.emit("mod_ui", name=payload["name"], mod=payload["mod"], slot=payload["slot"],
                         tree=payload["tree"], surface="work")
        elif kind == "toast":
            self.em.emit("mod_toast", name=payload["name"], mod=payload["mod"], text=payload["text"],
                         **({"tone": payload["tone"]} if payload.get("tone") else {}))
        elif kind == "mods" and host is not None:
            self.em.emit("mods", mods=payload["mods"], on=bool(host.on))
        elif kind == "offer" and getattr(self, "_mod_offers_on", False):
            self._emit_mod_offer(payload)

    def _emit_mod_offer(self, offer: dict) -> None:
        """The card for a mod DGC wrote: only to a client that said it shows one (watch_mod_offers). An older editor,
        the SDK or ACP is never sent it; /mods lists the mod as written this session, with an Allow."""
        self.em.emit("mod_offer", id=offer["id"], name=offer["name"], mod=offer["title"], version=offer["version"],
                     folder=offer["folder"], asks=list(offer["asks"]), more=bool(offer["more"]), surface="work")

    def _mods_command(self, cmd: dict, request_id=None) -> None:
        from .mods.runtime import ModError
        t = cmd["type"]
        request_id = cmd.get("request_id") if isinstance(cmd.get("request_id"), str) else request_id
        host = getattr(self.agent, "mods", None) or self._start_mods()
        if host is None:
            self.em.emit("command_rejected", command=t, reason="unavailable", message="Mods couldn't start here.",
                         **_request_fields(request_id))
            return
        if t == "mod_action":
            host.action(str(cmd.get("name") or ""), str(cmd.get("id") or ""), cmd.get("value"))
            return
        if t == "watch_mod_offers":
            self._mod_offers_on = True
            if host.offer is not None:                          # asked before this client could show it
                self._emit_mod_offer(dict(host.offer))
            return
        if t == "mods_list":
            self.em.emit("mods", mods=host.mods(), on=bool(host.on), **_request_fields(request_id))
            for name, slots in list(host.ui_state.items()):     # a webview that reloaded draws them again
                run = host.running.get(name)
                for slot, tree in list(slots.items()):
                    self.em.emit("mod_ui", name=name, mod=run.manifest.title if run else name, slot=slot, tree=tree,
                                 surface="work")
            return

        def work():
            try:
                if t == "mod_set":
                    name, op = str(cmd.get("name") or ""), cmd.get("op")
                    {"allow": lambda: host.allow(name, review=str(cmd.get("review") or "")), "on": lambda: host.turn_on(name),
                     "off": lambda: host.turn_off(name), "reload": lambda: host.reload(name or None)}[op]()
                    self.em.emit("mods", mods=host.mods(), on=bool(host.on), **_request_fields(request_id))
                elif t == "mod_offer_answer":
                    host.answer_offer(str(cmd.get("id") or ""), cmd.get("allow") is True)
                    self.em.emit("mods", mods=host.mods(), on=bool(host.on), **_request_fields(request_id))
                elif t == "mod_command":
                    got = host.run_command(str(cmd.get("name") or ""), str(cmd.get("args") or ""))
                    if got is None:
                        self.em.emit("command_rejected", command=t, reason="unknown_command",
                                     message=f"no running mod has /{str(cmd.get('name'))[:40]}",
                                     **_request_fields(request_id))
                        return
                    self.em.emit("mod_result", request_id=request_id, name=str(cmd.get("name")), mod=got["mod"],
                                 **{k: got[k] for k in ("text", "tree", "error") if k in got})
            except ModError as error:
                self.em.emit("command_rejected", command=t, reason="refused", message=str(error)[:300],
                             **_request_fields(request_id))
        threading.Thread(target=work, daemon=True, name=f"dgc-{t}").start()

    def _publish_model_capabilities(self, *, always: bool = False) -> None:
        """Learn what the selected model honours, off the command thread, and tell the editor.

        ``ready`` and ``model_changed`` describe a model before its metadata is known, so the
        editor's reasoning note showed the provider's optimistic default: a model with no thinking
        control was described as having one, and after a model switch the note kept describing
        the previous model until something else re-sent ``config``. The model's own metadata
        (bounded, cached per endpoint+model) is read here, and ``config`` is sent again whenever
        that changes what the editor was told.
        """
        agent = getattr(self, "agent", None)
        client = getattr(agent, "client", None)
        prepare = getattr(client, "prepare_model", None)
        snapshot = getattr(client, "capability_snapshot", None)
        if not callable(prepare) or not callable(snapshot):
            return
        limit = getattr(client, "window_limit", None)

        def state():
            # What the editor was told: the capabilities, and the window a server set (vLLM, llama.cpp).
            return snapshot(), (limit() if callable(limit) else 0)
        try:
            before = state()
        except Exception:
            return

        # A vLLM, SGLang or llama.cpp server is asked for its window only once an editor wants it
        # (server_window): an SDK or a Pip's controller makes no request before its first turn.
        wanted = bool(getattr(self, "_server_window_wanted", False))

        def run() -> None:
            try:
                try:
                    prepare(server_window=wanted)
                except TypeError:            # a client without the keyword (an older stand-in)
                    prepare()
                after = state()
            except Exception:
                return
            # Another switch landed meanwhile: that one publishes its own model.
            if (always or after != before) and getattr(self.agent, "client", None) is client:
                try:
                    self._emit_config()
                    self._emit_context()     # the model's own maximum may have changed the window
                except Exception:
                    pass
        threading.Thread(target=run, name="dgc-model-capabilities", daemon=True).start()

    def _context_window_size(self) -> int:
        effective = getattr(self.agent, "context_size", None)
        if callable(effective):
            return int(effective())
        config_get = getattr(self.config, "get", None)
        if callable(config_get):
            return int(config_get("context_size", 32768))
        return int(getattr(self.config, "data", {}).get("context_size", 32768))

    def _await_idle(self, timeout: float) -> bool:
        """Wait for the turn worker to clear itself. Polling is correct here: the worker drops its
        own reference under the state lock, which is the only signal that it is safely done."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self._busy():
                return True
            time.sleep(0.05)
        return not self._busy()

    def _config_unchanged(self, key: str, value) -> bool:
        """True when a submitted setting already holds this value, so applying it is a no-op."""
        get = getattr(self.config, "get", None)
        current = (get(key, None) if callable(get)
                   else getattr(self.config, "data", {}).get(key))
        if isinstance(current, bool) or isinstance(value, bool):
            return bool(current) is bool(value)
        if isinstance(current, (int, float)) and isinstance(value, (int, float)):
            return float(current) == float(value)
        if current is None:
            return value in ("", None)
        return str(current) == str(value)

    # ---- memory that learns (dgc/memory_review.py) ---------------------------------------------------
    # A Work session is looked back over once it's quiet, or as a prompt's turn ends after enough new words from
    # the user. Only for a screen that shows what it keeps (memory_watch): a write nobody would see isn't made, so
    # an SDK session or a closed panel never learns anything.

    def _memory_reviews(self):
        reviews = self.__dict__.get("_memory_review_state")
        if reviews is None:
            from . import memory_review
            reviews = memory_review.Reviews(lambda _key: self._unreviewed_chars(), lambda _key: self._review_memory(),
                                            idle=memory_review.idle_seconds(self.config))
            reviews = self.__dict__.setdefault("_memory_review_state", reviews)
            self.__dict__.setdefault("_memory_review_cancel", threading.Event())
        return reviews

    def _memory_watcher(self):
        host = getattr(self, "_host", None)
        service = getattr(host, "_chatdgc", None) if host is not None else None
        return service if service is not None and getattr(service, "watching", False) else None

    def _memory_turns(self) -> list:
        return self.__dict__.setdefault("_memory_review_turns", [])

    def _memory_turn_started(self) -> None:
        reviews = self.__dict__.get("_memory_review_state")
        if reviews is not None:
            reviews.started("work")

    def _memory_turn_ended(self, text: str) -> None:
        """A prompt's turn ended: what the user typed in it, and what the model answered, wait for the look back."""
        try:
            from .agent import _typed_words
            turns = self._memory_turns()
            if self.config.get("memory", True) is False or self._memory_watcher() is None:
                for turn in turns:
                    turn["reviewed"] = True          # memory off: what's said now is never looked back over
                return
            typed = _typed_words(text)
            if not typed:
                return
            reply = ""
            for message in reversed(list(getattr(self.agent, "messages", None) or [])[-40:]):
                if message.get("role") == "assistant" and isinstance(message.get("content"), str) \
                        and message["content"].strip() and not message.get("tool_calls"):
                    reply = message["content"]
                    break
            turns.append({"user": typed, "assistant": reply, "reviewed": False})
            del turns[:-20]
            self._memory_reviews().ended("work")
        except Exception:                          # noqa: BLE001 -- a look back is never worth the turn
            pass

    def _memory_steered(self, text: str) -> None:
        """What they sent while a turn ran: looked back over with that turn's exchange."""
        try:
            from .agent import _typed_words
            typed = _typed_words(text)
            if typed and self.config.get("memory", True) is not False and self._memory_watcher() is not None:
                turns = self._memory_turns()
                turns.append({"user": typed, "assistant": "", "reviewed": False})
                del turns[:-20]
        except Exception:                          # noqa: BLE001
            pass

    def _unreviewed_chars(self) -> int:
        from . import memory_review
        said = memory_review.said_in([t for t in self._memory_turns() if not t.get("reviewed")])
        return len(said) if memory_review.worth(said) else 0

    def _review_memory(self) -> list:
        """One look back over this session's exchanges since the last one; what it keeps shows as a quiet line."""
        from . import memory_review, shared_memory
        # A turn may start meanwhile: it adds its own exchange after these, looked back over next time.
        turns = [t for t in self._memory_turns() if not t.get("reviewed")]
        said = memory_review.said_in(turns)
        if not turns or not memory_review.worth(said):
            return []
        if self.config.get("memory", True) is False or self._memory_watcher() is None:
            for turn in turns:
                turn["reviewed"] = True
            return []
        memory = shared_memory.SharedMemory()
        try:
            known = memory.facts()
            client = memory_review.client_for(self.config)
            candidates = memory_review.ask(client, turns, known, cancel=self.__dict__.get("_memory_review_cancel"))
        except Exception:                          # noqa: BLE001 -- nothing kept; tried again after the next turn
            return []
        if self.config.get("memory", True) is False:
            return []                               # turned off while it looked
        saved = memory_review.keep(memory, candidates, said=said, surface="work",
                                   where=Path(str(self.config.project_root)).name)
        for turn in turns:
            turn["reviewed"] = True
        watcher = self._memory_watcher()
        if saved and watcher is not None:
            try:
                self.em.emit("memory_learned", facts=memory_review.shown(saved), surface="work")
                watcher.learned()
            except Exception:                      # noqa: BLE001 -- kept; Settings -> Memory shows it
                pass
        return saved

    def _stop_memory_reviews(self) -> None:
        cancel = self.__dict__.get("_memory_review_cancel")
        if cancel is not None:
            cancel.set()
        reviews = self.__dict__.get("_memory_review_state")
        if reviews is not None:
            reviews.close(1.0)

    # ---- /learn (dgc/skill_learn.py): a skill from what was just done, shown before anything is written --------

    def _learn_command(self, cmd: dict) -> None:
        from . import skill_learn
        t, request_id = cmd["type"], cmd["request_id"]
        pip_id = cmd.get("pip_id") if isinstance(cmd.get("pip_id"), str) and cmd.get("pip_id") else ""
        reply = "skill_draft" if t == "learn_skill" else "skill_saved"

        def refuse(message: str) -> None:
            self.em.emit(reply, request_id=request_id, ok=False, message=message[:1000])

        if pip_id:
            from .pip_access import MESSAGE, restricted
            if restricted(self.config) or self.config.get("pips_enabled", False) is not True:
                return refuse(MESSAGE if restricted(self.config) else "Pips are off.")
        if t == "save_skill":
            scope = cmd["scope"]
            if scope == "project" and (pip_id or not self.workspace_trusted):
                return refuse("This folder isn't trusted, so the skill can't go in its .dgc/skills. Save it to your "
                              "own skills instead.")
            try:
                saved = skill_learn.save(cmd["markdown"], scope=scope, project_root=self.config.project_root,
                                         secrets=secret_values(self.config), surface="pip" if pip_id else "work",
                                         where=self._pip_name(pip_id) if pip_id else Path(str(self.config.project_root)).name)
            except (skill_learn.SkillError, OSError) as exc:
                return refuse(str(exc) if isinstance(exc, skill_learn.SkillError) else "The skill couldn't be written.")
            try:
                if not self._busy():
                    self.agent.reload_skills()
            except Exception:                      # noqa: BLE001 -- the next turn reads it anyway
                pass
            self.em.emit("skill_saved", request_id=request_id, ok=True, name=saved["name"], path=saved["path"],
                         scope=scope, message=f"Saved the skill {saved['name']}. Undo is on the Memory page.")
            service = getattr(getattr(self, "_host", None), "_chatdgc", None)
            if service is not None:
                service.learned()
            return
        if not pip_id and self._busy():
            return refuse("Wait for this turn to finish, then /learn.")
        scope = "user" if pip_id or not self.workspace_trusted else "project"
        request = str(cmd.get("request") or "")
        snapshot = [dict(m) for m in list(getattr(self.agent, "messages", None) or [])[-200:] if isinstance(m, dict)]

        def draft() -> None:
            try:
                folder = skill_learn.folder_for(scope, self.config.project_root)
                secrets = secret_values(self.config)
                if pip_id:
                    source, client = self._pip_learn_source(pip_id, secrets)
                else:
                    source = skill_learn.session_source(snapshot, secrets=secrets)
                    from . import memory_review
                    client = memory_review.client_for(self.config, source="learn")
                    client.read_timeout = 300
                drafted = skill_learn.draft(client, source, request, secrets=secrets, folder=folder)
                self.em.emit("skill_draft", request_id=request_id, ok=True, scope=scope, folder=str(folder),
                             **skill_learn.as_wire(drafted))
            except skill_learn.SkillError as exc:
                refuse(str(exc))
            except Exception as exc:               # noqa: BLE001 -- said in one line, never past the chat
                refuse("DGC couldn't draft the skill: " + redact_value(" ".join(str(exc).split()),
                                                                       secret_values(self.config))[:300])

        threading.Thread(target=draft, name="dgc-learn", daemon=True).start()

    @staticmethod
    def _pip_name(pip_id: str) -> str:
        """A Pip's name, for the Memory page's history ("in a Pip (Ava)"); "" when it can't be read."""
        try:
            import json as _json
            from .workspace_registry import WorkspaceRegistry
            with WorkspaceRegistry() as registry:
                row = registry.db.execute("SELECT v.definition FROM pips p JOIN pip_versions v ON v.pip_id=p.id AND "
                                          "v.version=p.current_version WHERE p.id=?", (pip_id,)).fetchone()
            return str((_json.loads(row["definition"]) if row else {}).get("name") or "")[:120]
        except Exception:                          # noqa: BLE001
            return ""

    def _pip_learn_source(self, pip_id: str, secrets):
        """A Personal Pip's chat, as /learn reads it, and a client on its own model (DGC's when it runs on a
        subscription CLI)."""
        from . import memory_review, skill_learn
        from .pip_chat import list_messages
        from .pips import PipStore
        from .workspace_registry import RegistryError, WorkspaceRegistry
        with WorkspaceRegistry() as registry:
            row = registry.db.execute("SELECT p.id FROM pips p JOIN workspaces w ON w.id=p.workspace_id "
                                      "WHERE p.id=? AND w.kind='personal'", (pip_id,)).fetchone()
            if row is None:
                raise skill_learn.SkillError("/learn works in a Personal Pip's chat.")
            store = PipStore(registry)
            try:
                page = list_messages(store, pip_id, limit=40)
            except RegistryError as exc:
                raise skill_learn.SkillError(str(exc)) from exc
            choice = (store.get(pip_id) or {}).get("model_choice") or {}
        messages = page.get("messages") if isinstance(page, dict) else []
        model = choice.get("model") if isinstance(choice, dict) and choice.get("mode") == "model" else None
        client = memory_review.client_for(self.config, model=model, source="learn")
        client.read_timeout = 300
        return skill_learn.pip_source(messages, secrets=secrets), client

    def _busy(self) -> bool:
        lock = self._turn_state_lock()
        with lock:
            # The queue worker clears this reference atomically only after it has observed an
            # empty FIFO.  Do not use Thread.is_alive(): a prompt can otherwise arrive after the
            # worker's final queue check but before the thread has technically exited and become
            # stranded forever.
            return (getattr(self, "_worker", None) is not None
                    or getattr(self, "_foreground_worker", None) is not None)

    def _turn_state_lock(self) -> threading.RLock:
        """Return the queue lock (lazy only for small object.__new__ protocol fixtures)."""
        lock = getattr(self, "_turn_lock", None)
        if lock is None:
            lock = self._turn_lock = threading.RLock()
        return lock

    def _start_turn(self, text: str, images=None, context=None, *, delivery="queue",
                    request_id="", kind: str = "prompt", pip_references=None,
                    display_mentions=None) -> tuple[str, int]:
        """Start or queue one turn atomically; return (started|queued|full, pending count)."""
        if kind in ("prompt", "continue"):
            self._goal_auto_resumes = 0    # a person took the wheel; the retry budget starts over
        if kind in ("prompt", "continue", "resume"):
            hub = getattr(getattr(self, "agent", None), "monitors", None)
            if hub is not None:
                hub.policy.note_user_prompt()   # a person is here: wake-ups start counting again
        lock = self._turn_state_lock()
        payload = (text, images, context, kind, request_id or "")
        if pip_references:
            payload += (pip_references,)
        if display_mentions:
            if not pip_references:
                payload += (None,)
            payload += (display_mentions,)
        with lock:
            if getattr(self, "_foreground_worker", None) is not None:
                return "busy", 0
            if getattr(self, "_worker", None) is not None:
                steers = getattr(self, "_steer_payloads", {})
                pending_bytes = sum(_turn_payload_bytes(*item[:3], pip_references=item[5] if len(item)>5 else None)
                                    for item in self._queue)
                pending_bytes += sum(_turn_payload_bytes(*item[:3], pip_references=item[3] if len(item)>3 else None)
                                     for item in steers.values())
                if (len(self._queue) + len(steers) >= _MAX_QUEUED_TURNS
                        or pending_bytes + _turn_payload_bytes(text, images, context, pip_references=pip_references)
                        > _MAX_QUEUED_TURN_BYTES):
                    return "full", self._queued_prompt_count()
            if (kind != "pip_setup" and getattr(self, "_worker", None) is not None
                    and getattr(self, "_running_turn_kind", "") == "monitor"):
                # A turn DGC started on a monitor event yields to the person: their message is
                # queued first, and the wake turn stops at its next boundary so it runs promptly.
                self._queue.append(payload)
                self._wake_yield = True
                self.agent.cancelled.set()
                return "queued", self._queued_prompt_count()
            if getattr(self, "_worker", None) is not None:
                config = getattr(self, "config", getattr(self.agent, "config", None))
                config_get = getattr(config, "get", None)
                engine = delegated(config) if config is not None else ""
                if delivery == "steer" and not engine and not self.agent.cancelled.is_set():
                    import uuid
                    identity = request_id or str(uuid.uuid4())
                    if identity in steers:
                        return "duplicate", self._queued_prompt_count()
                    from .pip_references import format_references
                    model_text = (_format_editor_context(redact_value(context, secret_values(config)))
                                  + format_references(redact_value(pip_references, secret_values(config))) + text)
                    steers[identity] = (text, images, context)
                    if pip_references:
                        steers[identity] += (pip_references,)
                    self._steer_payloads = steers
                    steering_options = {}
                    if kind == "pip_setup":
                        from .pip_setup_notification import decode
                        notice = decode(text)
                        steers[identity] = (text, images, context, None, notice)
                        steering_options = {"origin": "pip_setup", "pip_setup_notice": notice}
                    if self.agent.steer(model_text, images=images, request_id=identity, **steering_options):
                        # Publish acceptance before the worker can acknowledge consumption.
                        if kind != "pip_setup":
                            self.em.emit("prompt_accepted", request_id=identity, state="steered")
                        if kind == "prompt":
                            self._memory_steered(text)      # their words mid-turn are theirs too
                        return "steered", self._queued_prompt_count()
                    steers.pop(identity, None)
                if kind == "pip_setup":
                    self._queue.append(payload)
                else:
                    position = next((i for i, queued in enumerate(self._queue)
                                     if len(queued) > 3 and queued[3] == "pip_setup"), len(self._queue))
                    self._queue.insert(position, payload)
                return "queued", self._queued_prompt_count()
            self._queue.append(payload)
            worker = threading.Thread(target=self._run_turn_queue, daemon=True,
                                      name="dgc-headless-turns")
            self._worker = worker
            worker.start()
            return "started", 0

    def _queued_prompt_count(self):
        return sum(1 for item in self._queue if len(item) < 4 or item[3] not in ("pip_setup", "goal"))

    def _steer_queued(self, request_ids) -> tuple[list[str], str]:
        """Move queued prompts into the running turn as steering, in queue order ("Steer now", "Steer all").

        Reported 2026-10-19: a queued message sat as "you · queued" with nothing to do but wait for the
        turn to end. Only the user's own prompts move (never a continue, resume or Pip-setup turn), and only
        while a model turn is running that can take steering; each one that moves is announced exactly as an
        Enter-while-working message is (prompt_accepted "steered", then steering_update "applied"). Returns
        (the ids that moved, why none could when that is the case)."""
        wanted = [i for i in request_ids if isinstance(i, str) and i]
        moved: list[str] = []
        lock = self._turn_state_lock()
        with lock:
            config = getattr(self, "config", getattr(self.agent, "config", None))
            config_get = getattr(config, "get", None)
            engine = delegated(config) if config is not None else ""
            if getattr(self, "_worker", None) is None or getattr(self, "_foreground_worker", None) is not None:
                return moved, "No turn is running, so a queued message starts as the next one."
            if engine or self.agent.cancelled.is_set() or getattr(self, "_running_turn_kind", "") == "monitor":
                return moved, "This turn can't take a message now; it stays queued for the next turn."
            steers = getattr(self, "_steer_payloads", {})
            from .pip_references import format_references
            for item in [q for q in self._queue if len(q) > 4 and q[4] in wanted and q[3] == "prompt"]:
                text, images, context, _kind, identity = item[:5]
                references = item[5] if len(item) > 5 else None
                if identity in steers:
                    continue
                model_text = (_format_editor_context(redact_value(context, secret_values(config)))
                              + format_references(redact_value(references, secret_values(config))) + text)
                steers[identity] = (text, images, context) + ((references,) if references else ())
                self._steer_payloads = steers
                if not self.agent.steer(model_text, images=images, request_id=identity):
                    steers.pop(identity, None)
                    break                     # this turn stopped taking steering: the rest stay queued
                self._queue.remove(item)
                moved.append(identity)
                self.em.emit("prompt_accepted", request_id=identity, state="steered")
            count = self._queued_prompt_count()
        if moved:
            self.em.emit("queued", count=count, text="")
        return moved, "" if moved else "That message is no longer waiting in the queue."

    def _queued_prompt_ids(self) -> list[str]:
        """The user's own waiting messages, in the order they will run."""
        return [item[4] for item in self._queue if len(item) > 4 and item[4] and item[3] == "prompt"]

    def _queue_remove(self, queued_id: str) -> bool:
        """Take one waiting message out of the queue. False if it is no longer waiting: it may have
        started, and then it is that turn's to finish or stop."""
        with self._turn_state_lock():
            found = next((item for item in self._queue if len(item) > 4 and item[4] == queued_id
                          and item[3] == "prompt"), None)
            if found is None:
                return False
            self._queue.remove(found)
            order, count = self._queued_prompt_ids(), self._queued_prompt_count()
        self.em.emit("queue_changed", order=order, removed=queued_id, count=count)
        return True

    def _queue_reorder(self, order: list[str]) -> None:
        """Put the waiting messages in the order asked. Only the user's own prompts move, among the
        places they already hold; a continuation or a Pip setup keeps its place. A message that has
        started since the person dragged is ignored, and one they did not name stays behind the named."""
        with self._turn_state_lock():
            places = [i for i, item in enumerate(self._queue)
                      if len(item) > 4 and item[4] and item[3] == "prompt"]
            current = [self._queue[i] for i in places]
            rank = {identity: position for position, identity in enumerate(order)}
            arranged = sorted(current, key=lambda item: rank.get(item[4], len(rank)))
            for place, item in zip(places, arranged):
                self._queue[place] = item
            now, count = self._queued_prompt_ids(), self._queued_prompt_count()
        self.em.emit("queue_changed", order=now, count=count)

    def _announce_peer(self, status: str = "idle") -> None:
        """Leave (or refresh) this backend's note in the peer registry.

        Best effort by design: a peer note is a courtesy to the other agents in this checkout, and
        nothing about a turn should fail because one could not be written. One chat of a Host
        writes the process's note, which lists every chat the process holds.
        """
        host = getattr(self, "_host", None)
        if host is not None:
            # Since 25 Oct this also runs at each turn's start and end (the Open here line's "working now"),
            # so it must never be what stops a turn.
            try:
                host.announce_peers()
            except Exception:                    # noqa: BLE001 -- a courtesy note, never a turn's failure
                pass
            return
        try:
            from . import peers as _peers
            agent = getattr(self, "agent", None)
            config = getattr(self, "config", None)
            root = str(getattr(config, "project_root", "") or "")
            _peers.announce(
                kind="serve",
                session=str(getattr(agent, "session_file", "") or ""),
                cwd=root, project_root=root,
                git_common_dir=(agent._git_common_dir() if agent is not None
                                and hasattr(agent, "_git_common_dir") else ""),
                status=status, takeover=True, directory=_peers.note_dir(self))
        except Exception:
            pass

    def _keep_cards(self) -> None:
        """The dgc-ui cards this turn's last reply drew, kept in the Library as this session's (artifact_cards)."""
        try:
            agent = getattr(self, "agent", None)
            messages = getattr(agent, "messages", None) or []
            last = next((m for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "assistant"), None)
            text = last.get("content") if isinstance(last, dict) else None
            if isinstance(text, str) and "```dgc-ui" in text:
                from . import artifact_cards
                artifact_cards.keep(text, origin=agent._artifact_origin(), author="DGC")
        except Exception:                        # noqa: BLE001 -- never a turn's failure
            pass

    def _start_peer_heartbeat(self) -> None:
        """Refresh the note periodically, so a peer that dies stops looking live within minutes."""
        if getattr(self, "_peer_thread", None) is not None:
            return
        stop = threading.Event()
        self._peer_stop = stop

        from .peers import TICK_S, ANNOUNCE_EVERY

        def beat() -> None:
            ticks = 0
            while not stop.wait(TICK_S):
                ticks += 1
                if ticks % ANNOUNCE_EVERY == 0:
                    self._announce_peer("working" if getattr(self, "_worker", None) is not None
                                        else "idle")
                try:
                    if self._consider_release():
                        return           # we are standing down; the read loop takes it from here
                except Exception:
                    pass                 # a courtesy channel must never end a session by failing
        thread = threading.Thread(target=beat, name="dgc-peer-heartbeat", daemon=True)
        self._peer_thread = thread
        thread.start()

    def _consider_release(self) -> bool:
        """Answer a window asking for this session. True when we agreed and are standing down.

        Yes only when this backend's own editor has gone: that is the case the asker cannot judge
        from outside and the only one where ending costs nobody anything. Every refusal says why,
        so the asker can tell the person something better than "wait".
        """
        from . import peers as _peers
        host = getattr(self, "_host", None)
        chats = list(host.chats.values()) if host is not None else [self]
        # An ask may name any chat this process holds; the window answering is the same for all.
        asked = [str(getattr(getattr(chat, "agent", None), "session_file", "") or "")
                 for chat in chats]
        if not any(session and _peers.pending_release(session) is not None for session in asked):
            return False
        # Open here elsewhere (a terminal, or a window that can't take this process): the chat lets its session go
        # when nothing runs in it, its window on screen or not, and shows it read-only (dgc/session_owner.py).
        for chat, session in zip(chats, asked):
            ask = _peers.pending_release(session) if session else None
            if ask is not None and ask.get("open_here"):
                granted, reason = chat._let_go_for_open_here(str(ask.get("by") or ""))
                _peers.answer_release(granted=granted, reason=reason)
                return False
        watch = getattr(self, "_editor_liveness", None)
        board = getattr(host, "switchboard", None) if host is not None else None
        if board is not None and board.opted_in:
            # An editor that keeps work running without a window: standing down mid-work is exactly
            # what lost the turn before, so while work runs this never stands down. A window of the
            # same DGC reattaches instead (dgc/serve_relay.py); anything else is told how to stop it.
            work = board.work()
            ask_on_screen = getattr(watch, "renderer_on_screen", None)
            on_screen = (not board.windowless and callable(ask_on_screen) and bool(ask_on_screen()))
            if work.kind() != "none" and not on_screen:     # on screen: refused below, in its own words
                where = "without a window" if board.windowless else "in an editor window"
                _peers.answer_release(granted=False, reason=(
                    f"it is running {where} (pid {os.getpid()}: {work.reason()}); open it in "
                    f"the editor, or run `dgc stop {os.getpid()}`"))
                return False
        if board is not None and board.windowless:
            # No window to judge, and nothing running: hand it over.
            _peers.answer_release(granted=True)
            self._announce_peer("standing down")
            return watch.stand_down() if watch is not None else True
        if watch is None:
            _peers.answer_release(granted=False, reason="this backend cannot tell whether its "
                                                        "editor is still there")
            return False
        gone, remaining = (watch.editor_gone_for_takeover()
                           if hasattr(watch, "editor_gone_for_takeover")
                           else (watch.editor_gone(), 0.0))
        if not gone:
            # Say how long, so the asker can tell the person something better than "no" -- but only
            # promise a handover when one is actually coming. A panel that spoke within the last two
            # heartbeats is a window ON SCREEN: it will never hand over, and the countdown told the
            # person for two minutes at a time that it was about to.
            ask_on_screen = getattr(watch, "renderer_on_screen", None)
            on_screen = bool(ask_on_screen()) if callable(ask_on_screen) else False
            if on_screen:
                reason = _peers.REFUSED_ON_SCREEN
            elif remaining <= 0:
                reason = _peers.REFUSED_STILL_CONNECTED
            else:
                reason = (f"its editor has been quiet for a moment but not long enough to be sure; "
                          f"ask again in about {int(remaining) + 1}s")
            _peers.answer_release(granted=False, reason=reason)
            return False
        _peers.answer_release(granted=True)
        self._announce_peer("standing down")
        return watch.stand_down()

    def _let_go_for_open_here(self, by: str) -> tuple[bool, str]:
        """Open here elsewhere asked for this chat's session. Let it go when nothing runs in it, and say so to a
        client that shows it read-only (session_held); otherwise say what runs, and keep it."""
        from . import holder_note, session_owner
        agent = self.agent
        if not agent.owns_session():
            return True, ""                             # not held here: the asker can take it
        with self._turn_state_lock():
            reason = holder_note.busy_reason(holder_note.chat_counts(self))
            if reason:
                return False, reason
            agent.let_go_session(by or session_owner.BY_TERMINAL)
        host = getattr(self, "_host", None)
        if host is not None:
            host.announce_peers()
        if getattr(self, "_session_owner_on", False) and agent.session_file:
            self.em.emit("session_held", session_id=Path(str(agent.session_file)).stem)
        return True, ""

    def _announce_interrupted(self) -> None:
        """After a resume's replay: a turn of this session that a backend with no window stopped.
        Only to an editor that opted in to running without a window (the only kind that leaves one);
        an SDK client never hears the event."""
        host = getattr(self, "_host", None)
        board = getattr(host, "switchboard", None) if host is not None else None
        if board is None or not board.opted_in:
            return
        from .serve_detach import interrupted
        found = interrupted(getattr(self.agent, "session_file", None))
        if found:
            self.em.emit("turn_interrupted", session_id=Path(self.agent.session_file).stem,
                         cause=found["cause"], at=found["at"])

    def _image_spool(self) -> Path:
        """The directory this backend reads spooled images from, created on first use."""
        cached = getattr(self, "_image_spool_dir", None)
        if cached is None:
            cached = spool_root(getattr(getattr(self, "config", None), "project_root", ""))
            self._image_spool_dir = cached
        return cached

    def _steering_applied(self, request_id: str) -> None:
        with self._turn_state_lock():
            payload = getattr(self, "_steer_payloads", {}).pop(request_id, None)
            if payload is not None:
                if len(payload) > 4 and isinstance(payload[4], dict):
                    return  # controller receipt, never a user steering bubble
                remember = getattr(self.em, "remember_steering", None)
                if callable(remember):
                    remember(payload[0])
                self.em.emit("steering_update", request_id=request_id, state="applied")

    def _finish_steering(self, cancelled: bool, failed: bool) -> None:
        goal_take = getattr(self.agent, "take_goal_replacement", None)
        pending_goal = goal_take() if callable(goal_take) else None
        if isinstance(pending_goal, dict):
            if pending_goal.get("replace", True):
                self.em.emit("steering_update", request_id=pending_goal["request_id"], state="returned",
                             message="The goal replacement was not applied. Your draft has been preserved.")
            else:
                self.ui.goal_edit_result(pending_goal["request_id"], pending_goal["text"], False,
                    "The turn ended before the goal edit was applied. Your draft is retained.")
        take = getattr(self.agent, "take_deferred_inputs", None)
        if callable(take):
            take()
        retained = []
        with self._turn_state_lock():
            # The consumption acknowledgement removes applied inputs synchronously. Everything
            # left here is owned but unconsumed, including a failed context/skill preparation.
            pending = getattr(self, "_steer_payloads", {})
            for identity, payload in list(pending.items()):
                pending.pop(identity, None)
                if len(payload) > 4 and isinstance(payload[4], dict):
                    if not cancelled and not failed:
                        retained.append((*payload[:3], "pip_setup", ""))
                    continue
                if cancelled or failed:
                    self.em.emit("steering_update", request_id=identity, state="returned",
                                 message="This follow-up was not applied. Your message has been preserved.")
                else:
                    retained.append((*payload[:3], "prompt", identity,
                                     *([payload[3]] if len(payload)>3 else [])))
                    self.em.emit("steering_update", request_id=identity, state="queued")
            self._queue[:0] = retained
            self._queue.sort(key=lambda item: len(item) > 3 and item[3] == "pip_setup")
            if retained:
                self.em.emit("queued", count=self._queued_prompt_count(), text="")

    def _say_not_offered(self, config, engine_key: str) -> None:
        """Dev Mode's "Work on a subscription uses DGC's tools" is on, but this session's CLI can't be held to DGC's
        tools (Kimi Code, Qwen Code, Copilot CLI): said once, in plain words, and the turn runs as before."""
        from .work_cli import not_offered_now
        reason = not_offered_now(config, engine_key)
        said = self.__dict__.setdefault("_not_offered_said", set())
        if reason and engine_key not in said:
            said.add(engine_key)
            self.ui.info(reason)

    def _run_subscription_turn(self, engine_key: str, prompt: str) -> bool:
        """Delegate one editor turn while preserving the native headless event contract."""
        from . import subscriptions as subs
        engine = subs.get_engine(engine_key)
        if engine is None:
            self.ui.error(f"unknown subscription engine '{engine_key}'")
            return False
        # With its session's fallback (D14): a CLI that fails before it wrote or did anything hands the turn over.
        return subs.run_cli_turn(self.config, self.agent, self.ui, engine, prompt)

    def _run_turn_queue(self) -> None:
        """Drain the prompt FIFO in one worker so completion and enqueue cannot race."""
        current = threading.current_thread()
        try:
            while True:
                lock = self._turn_state_lock()
                with lock:
                    # A backend on its way down starts nothing new: whatever is still queued stays
                    # queued, so close() can hand it back to the editor instead of this worker
                    # consuming it as an instant "stopped" turn nobody saw run.
                    if not self._queue or getattr(self.agent, "stopping", False) is True:
                        self._worker = None
                        retired = True
                    else:
                        retired = False
                if retired:
                    self._maybe_wake()
                    return
                with lock:
                    if not self._queue or getattr(self.agent, "stopping", False) is True:
                        continue
                    item = self._queue.pop(0)
                    text, images, context = item[0], item[1], item[2]
                    turn_kind = item[3] if len(item) > 3 else "prompt"
                    turn_request = item[4] if len(item) > 4 and isinstance(item[4], str) else ""
                    pip_references = item[5] if len(item) > 5 else None
                    display_mentions = item[6] if len(item) > 6 else None
                    notification = None
                    agent_notice = None
                    wakeup = None
                    job_notice = None
                    if turn_kind == "pip_job":
                        job_notice = None if self._wake_blocked_locked() else self._take_pip_job_wake_locked()
                        if job_notice is None:
                            continue
                    if turn_kind == "monitor":
                        hub = self.agent.monitors
                        notification = (None if self._wake_blocked_locked()
                                        else hub.take_pending())
                        if notification is None:
                            hub.policy.abandon_wake()   # a wake that never ran does not count
                            continue            # nothing left to deliver, or waking is not allowed
                    elif turn_kind == "wake":
                        agent_notice = self._take_agent_wake_locked()
                        if agent_notice is None:
                            continue
                    elif turn_kind == "wakeup":
                        book = getattr(self.agent, "wakeups", None)
                        wakeup = None if self._wake_blocked_locked() or book is None else book.take_due()
                        if wakeup is None:
                            continue
                    elif turn_kind == "goal":
                        # Paused, cleared, finished or replaced since it was queued: nothing to continue.
                        if not (getattr(self.agent, "goal", "") and getattr(self.agent, "goal_status", "") == "active"):
                            continue
                    self._running_turn_kind = turn_kind
                    self._running_pip_setup_text = text if turn_kind == "pip_setup" else None
                    self._memory_turn_started()
                    self._wake_yield = False
                    self._turn_n += 1
                    tid = f"t{self._turn_n}"
                    # What a history snapshot taken during this turn needs to leave it open: its id,
                    # and the last message before it (everything after that belongs to this turn).
                    before = list(getattr(self.agent, "messages", None) or [])
                    self._live_turn = {"id": tid, "anchor": before[-1] if before else None}
                    # Clear only stale cancellation while dequeue is serialized. A concurrent
                    # cancel that wins this lock either removes this item first, or sets the Event
                    # after this clear; Agent must not clear it again at entry.
                    self.agent.cancelled.clear()

                # A thinking level saved in the background (set_think, session scope) holds the session for a moment:
                # this turn waits for that save rather than finding the session busy (the save was ~2 s on a long one).
                saving = self.__dict__.get("_think_save_thread")
                if saving is not None and saving is not threading.current_thread() and saving.is_alive():
                    saving.join(15)
                self.agent._pending_images = images
                self.agent._prompt_display_mentions = display_mentions or []
                # The Output chip's choice for this prompt (empty for Auto, and for every turn DGC starts itself).
                turn_output = (self.__dict__.get("_turn_outputs", {}).pop(turn_request, "")
                               if turn_kind == "prompt" else "")
                self.agent._turn_output, self.agent._turn_artifact_types = turn_output, []
                if getattr(self.agent, "session_file", None) is not None:
                    from .serve_detach import forget_interrupted
                    forget_interrupted(self.agent.session_file)   # a new turn: nothing to continue
                active_config = getattr(
                    self, "config", getattr(getattr(self, "agent", None), "config", None))
                safe_context = redact_value(context, secret_values(active_config))
                from .pip_references import format_references
                model_text = (_format_editor_context(safe_context)
                              + format_references(redact_value(pip_references, secret_values(active_config))) + text)
                from .workflows import display_prompt
                shown_prompt = display_prompt(text)
                name_session = getattr(self.agent, "name_session", None)
                if (turn_kind not in ("continue", "monitor", "wake", "wakeup", "pip_setup", "goal", "pip_job")
                        and not getattr(self.agent, "session_name", None)
                        and callable(name_session)):
                    title = _prompt_thread_title(shown_prompt)
                    if title and name_session(title):
                        self.em.emit("session_named", name=title)
                # The prose identity of a turn belongs to the turn, so hand the UI the id it is
                # numbering against before the first event of that turn can be emitted.
                self.ui.turn_id = tid
                reset_messages = getattr(self.ui, "reset_turn_messages", None)
                if callable(reset_messages):
                    reset_messages()
                # The request id names WHICH queued message this is, so the panel drops that entry
                # from its restorable queue rather than guessing by position (a queued custom slash
                # command has no id and must not consume a user's queued prompt).
                wake_label = ""
                setup_notice = None
                if turn_kind == "pip_setup":
                    from .pip_setup_notification import decode
                    setup_notice = decode(text)
                    shown_prompt = json.dumps(setup_notice, ensure_ascii=False)
                if agent_notice is not None:
                    wake_label = str(agent_notice.get("description") or agent_notice.get("id") or "agent")
                    shown_prompt = wake_label
                if wakeup is not None:
                    # Drawn as "Woke up as planned · <why>"; on the wire a wake turn the editor already knows.
                    wake_label = shown_prompt = f"wake-up: {wakeup['why']}"
                job_text = ""
                if job_notice is not None:
                    # A Pip answered a job this chat handed it (pip_jobs): drawn as "<Pip> answered", with its face; on
                    # the wire a monitor turn every editor and SDK already knows.
                    from .pip_jobs import notice as job_notice_text, notice_label, parse_notice
                    job_text = job_notice_text(job_notice["view"])
                    wake_label = shown_prompt = notice_label(parse_notice(job_text))
                turn_prompt = (notification.label if notification is not None
                               else (wake_label if agent_notice is not None or wakeup is not None or job_notice is not None
                                     else shown_prompt))
                wire_kind = "monitor" if turn_kind in ("wakeup", "pip_job") else turn_kind
                if turn_kind == "goal":
                    # A goal's own next turn: drawn as one ("Goal · turn 3"), never as something the user sent. On the
                    # wire it is a resume turn, which every editor and SDK already knows.
                    try:
                        number = int(getattr(self.agent, "_goal_details", {}).get("cycles", 0)) + 1
                    except (TypeError, ValueError, AttributeError):
                        number = 2
                    turn_prompt, wire_kind = _goal_turn_label(max(2, number)), "resume"
                live_turn = self._live_turn
                if isinstance(live_turn, dict) and live_turn.get("id") == tid:
                    # What a window that attaches mid-turn is told this turn is (session_live).
                    live_turn.update(prompt=str(turn_prompt or "")[:4000], kind=wire_kind,
                                     started_at=time.time())
                begin_trace = getattr(self.ui, "begin_turn_trace", None)
                if callable(begin_trace):
                    begin_trace()
                self.em.emit("turn_start", turn_id=tid,
                             prompt=turn_prompt,
                             kind=wire_kind,
                             **({"display_mentions": display_mentions}
                                if display_mentions and turn_kind == "prompt" and turn_prompt == text else {}),
                             **({"request_id": turn_request} if turn_request else {}))
                # The note says "working" now, not at its next minute: another window's Open here line reads it.
                self._announce_peer("working")
                if notification is not None:
                    self._emit_monitor_events(notification, "wake", tid)
                if agent_notice is not None and self._agent_reports_on():
                    # The agent's report itself, for the line the client draws in place of the bare
                    # "Woke on agent" note: right after turn_start, before anything the turn says.
                    from .agent_reports import event_fields
                    self.em.emit("agent_report", turn_id=tid,
                                 **event_fields(agent_notice, secret_values(active_config)))
                eta_stop = self._start_eta_ticker(tid)
                failed = False
                # Set again by the Agent's own turn; a turn that never reaches it (a subscription
                # engine's) keeps None, and the panel counts edit-tool diffs as it always has.
                if getattr(self, "agent", None) is not None:
                    self.agent.last_turn_files = None
                    # One turn per goal cycle where the editor asked for it; this turn is the goal's own next one.
                    self.agent.goal_turns = self._goal_turns_wanted()
                    self.agent._goal_continuing = turn_kind == "goal"
                try:
                    # A turn the CLI runs whole (today's delegation), or none: Dev Mode can make Claude Code or Codex
                    # the model of the Agent's own turn instead (dgc/work_cli.py).
                    engine_key = _delegated_engine(active_config)
                    if engine_key and turn_kind in ("prompt", "continue", "resume", "goal"):
                        self._say_not_offered(active_config, engine_key)
                    if notification is not None:
                        outcome = self.agent.run_monitor_turn(notification, reset_cancel=False)
                    elif wakeup is not None:
                        from .goals import woken
                        from .session_turn_events import foreground_turn
                        from .wakeups import turn_text
                        with foreground_turn("monitor"), woken(self.agent, "wakeup"):
                            outcome = self.agent.run_turn(turn_text(wakeup, now=self.agent.wakeups.clock()),
                                                          reset_cancel=False)
                    elif job_notice is not None:
                        from .goals import woken
                        from .session_turn_events import foreground_turn
                        with foreground_turn("agent_wake"), woken(self.agent, "pip_job"):
                            outcome = self.agent.run_turn(job_text, reset_cancel=False)
                        if _wake_reached_the_model(self.agent, job_text):
                            try:
                                from .pip_jobs import mark_delivered
                                from .workspace_registry import WorkspaceRegistry
                                with WorkspaceRegistry() as registry:
                                    mark_delivered(registry, job_notice["id"])
                            except Exception:          # noqa: BLE001 -- told in this process: never twice here
                                pass
                        else:
                            # Its turn never reached the model (another window holds the session): it may be told again.
                            self.__dict__.setdefault("_pip_job_told", set()).discard(job_notice["id"])
                    elif agent_notice is not None:
                        wake_prompt = _agent_wake_prompt(agent_notice)
                        from .goals import woken
                        from .session_turn_events import foreground_turn
                        with foreground_turn("agent_wake"), woken(self.agent, "agent"):
                            outcome = self.agent.run_turn(wake_prompt, reset_cancel=False)
                        _note_agent_wake_delivered(self.agent, agent_notice, wake_prompt)
                    elif setup_notice is not None:
                        outcome = self.agent.run_turn(model_text, reset_cancel=False, pip_setup_notice=setup_notice)
                    elif engine_key and images:
                        self.agent._pending_images = None
                        self.ui.error(
                            "subscription CLI delegation does not yet support DGC image attachments")
                        outcome = False
                    else:
                        if engine_key:
                            from .session_turn_events import foreground_turn
                            with foreground_turn("vendor"):
                                outcome = self._run_subscription_turn(engine_key, model_text)
                        else:
                            from .session_turn_events import foreground_turn
                            # Automatic goal resumes are not new user turns.
                            origin = {"prompt": "foreground_prompt", "continue": "foreground_continue"}.get(turn_kind, "goal_resume")
                            with foreground_turn(origin):
                                outcome = self.agent.run_turn(model_text, reset_cancel=False)
                    failed = outcome is False
                    if turn_output and not failed:
                        from .artifact_tools import missing_note
                        note = missing_note(turn_output, getattr(self.agent, "_turn_artifact_types", []))
                        if note:
                            self.ui.info(note)      # under the reply: what was asked for wasn't made
                except Exception as e:             # a model/endpoint failure must NOT kill the turn silently
                    failed = True                  # (unreachable base_url, model not pulled, HTTP error, …)
                    import traceback
                    detail = str(e).strip() or e.__class__.__name__
                    self.em.emit("error", message=f"Turn failed — {detail}")
                    active_config = getattr(
                        self, "config", getattr(getattr(self, "agent", None), "config", None))
                    sys.stderr.write(redact_value(
                        {"traceback": traceback.format_exc()},
                        secret_values(active_config))["traceback"])
                cancelled = self.agent.cancelled.is_set()
                eta_stop.set()
                hub = getattr(self.agent, "monitors", None)
                if hub is not None:
                    if turn_kind == "monitor":
                        with lock:
                            yielded, self._wake_yield = self._wake_yield, False
                        hub.policy.finish_wake(self.config, ok=not failed,
                                               cancelled=cancelled and not yielded, yielded=yielded)
                    else:
                        hub.policy.note_turn_end()
                self._finish_steering(cancelled, failed)
                # Pip reports that arrived while this turn ran go into the transcript now, after it.
                self._flush_pip_reports()
                try:
                    est = self.agent.estimate_tokens()
                except Exception:
                    est = 0
                # Decided BEFORE the worker can retire: enqueueing here means the idle check below
                # keeps this worker alive, and turn_end is still published before the resume's
                # turn_start. Doing it after would strand the follow-up with no worker to run it.
                if turn_kind not in ("monitor", "wake", "wakeup"):
                    # A wake turn is not goal work: its success must not reset the retry budget and
                    # its failure must not queue a goal resume.
                    self._maybe_auto_resume_goal(failed, cancelled)
                    self._maybe_continue_goal(failed, cancelled)
                # Only what the user typed is looked back over: never a wake-up, a monitor's turn, a Pip
                # setup notice, a goal's own resume, or a turn on a subscription CLI (no model of DGC's).
                if turn_kind == "prompt" and not engine_key and not failed:
                    self._memory_turn_ended(text)
                with self._turn_state_lock():
                    self._running_turn_kind = ""
                    self._running_pip_setup_text = None
                    self._live_turn = None
                    idle = not self._queue
                    if idle and self._worker is current:
                        self._worker = None
                    # A Clear pressed while this turn ran emptied the list but could not save it
                    # (this worker held the session). Save it before turn_end says the turn is over.
                    self._flush_unsaved_todo_clear()
                    # Release an idle worker before publishing its terminal event. Goal pause,
                    # delete, model changes and workspace updates may arrive immediately on that
                    # acknowledgement. Serialize publication with enqueue so a newer turn_start
                    # cannot overtake this turn_end or be consumed by the retiring worker.
                    # Which block was the answer is a fact the UI accumulated while the loop
                    # ran; the panel should never have to re-derive it from node position.
                    final_message_id = getattr(self.ui, "final_message_id", None)
                    if not isinstance(final_message_id, str):
                        final_message_id = None
                    close_reasoning = getattr(self.ui, "close_open_reasoning", None)
                    if callable(close_reasoning):
                        close_reasoning()       # no reasoning block outlives its turn
                    # A turn the backend's own shutdown cancelled was interrupted, not stopped: close()
                    # cancels whatever outlasts its grace period, and "cancelled" is what a person
                    # pressing Stop gets. Ending it "error" (as the agent's own landing does) is what
                    # lets the editor offer to continue it once the backend is back.
                    shutting_down = getattr(self.agent, "stopping", False) is True
                    reason = ("error" if shutting_down else "cancelled") if cancelled else (
                        "error" if failed else "paused" if getattr(self.agent, "_last_turn_pause", "") else "completed")
                    # An open question deliberately SURVIVES the turn that asked it. It used to be
                    # expired right here, which closed the card the moment the model stopped
                    # talking -- and a user still reading three options watched them collapse into
                    # a one-line "Not answered" they could not reopen. It is expired at the start
                    # of the next turn instead (Agent.run_turn), which is the point where the user
                    # has actually moved on.
                    #
                    # The comment that used to justify this line said Codex expires one after
                    # thirty seconds with no record at all. That is wrong on both counts: Codex's
                    # thirty-second timer is display-only, armed only while its picker is
                    # collapsed and cancelled by any keypress, and its one real expiry knob is
                    # deprecated with every caller passing None.
                    # What this turn's Edited card lists, counted by the CLI: before turn_end, which
                    # is when the panel draws the card.
                    self._emit_turn_files(tid)
                    finished_trace = self.ui.__dict__.pop("_finished_turn_trace", None) if hasattr(self.ui, "__dict__") else None
                    if finished_trace and reason == "completed":
                        self.em.emit("reply_trace", turn_id=tid, trace=finished_trace)
                    self.em.emit("turn_end", turn_id=tid, reason=reason,
                                 token_estimate=est, final_message_id=final_message_id)
                    if reason == "completed":
                        self._keep_cards()          # every widget the reply drew, in the Library (decided 15 Nov)
                    self.ui.turn_id = ""        # nothing after this belongs to the finished turn
                    self._flush_held_workspace_roots()
                    self._emit_context()
                self._announce_peer("idle" if idle else "working")    # and "idle" once it is
                if idle:
                    self._maybe_wake()
                    return
        finally:
            # A broken output stream or unexpected fixture/runtime exception must not leave the
            # backend permanently busy.  Retain any unstarted FIFO entries for the next submission.
            with self._turn_state_lock():
                # Only this worker's own turn: a worker that already retired (its last turn ended and it let
                # `_worker` go) can reach here after the next prompt started a worker of its own -- its
                # turn-end note refresh takes a moment -- and clearing then wiped THAT turn's live state, so
                # a reload's snapshot replayed the running turn closed, its open question lost.
                if self._worker is current or self._worker is None:
                    self._running_turn_kind = ""
                    self._running_pip_setup_text = None
                    self._live_turn = None
                if self._worker is current:
                    self._worker = None
                    self._flush_unsaved_todo_clear()
                    self._flush_held_workspace_roots()

    # ---- background monitors ---------------------------------------------------------------------
    # Lock order: the turn-state lock may be held while calling into the hub (take_pending,
    # pending_count); the hub never calls this listener while holding its own locks.
    def _on_monitor(self, kind: str, payload: dict) -> None:
        """Monitor callbacks, from reader threads and the turn worker."""
        try:
            turn_id = getattr(self.ui, "turn_id", "")
            if kind == "started":
                held = getattr(self, "_monitor_started_held", None)
                if held is not None and held[0] == threading.get_ident():
                    held[1].append(payload)     # a restart: sent after its monitor_restart note
                    return
                self.em.emit("monitor_started", id=payload["id"], description=payload["description"],
                             command=payload["command"], persistent=bool(payload["persistent"]),
                             timeout_ms=int(payload["timeout_ms"]),
                             sandboxed=bool(payload.get("sandboxed")),
                             **({"turn_id": turn_id} if turn_id else {}))
                self._schedule_monitors_snapshot()
            elif kind == "ended":
                exit_code = payload.get("exit_code")
                hub = self.agent.monitors
                # A monitor of a conversation that new chat, clear, resume or rewind has replaced
                # ends after that command's acknowledgement; the new chat must not hear about it.
                # Checking and publishing inside current_epoch keeps the two atomic.
                with hub.current_epoch(payload.get("epoch", hub.epoch)) as current:
                    if current:
                        self.em.emit("monitor_ended", id=payload["id"],
                                     description=payload["description"], reason=payload["reason"],
                                     exit_code=exit_code if isinstance(exit_code, int) else None,
                                     events=int(payload.get("events") or 0),
                                     message=str(payload.get("message") or ""))
                self._schedule_monitors_snapshot()
            elif kind == "delivered":
                self._emit_monitor_events(payload["notification"], payload.get("delivery", "inline"),
                                          turn_id)
                self._schedule_monitors_snapshot()
            elif kind == "pending":
                self._schedule_monitors_snapshot()
                self._maybe_wake()
        except Exception:
            pass                               # a monitor callback must never break a reader thread

    def _bring_back_monitors(self, restart, request_id: str | None = None) -> list:
        """Run a monitor restart (the reopen's, or the user's Restart) and say what happened.

        Each monitor's note goes first, then its monitor_started, so the panel draws one line for a
        restarted monitor rather than a note and a "started" line under it."""
        held = (threading.get_ident(), [])
        self._monitor_started_held = held
        try:
            outcomes = restart()
        finally:
            self._monitor_started_held = None
        outcomes = [outcome for outcome in (outcomes if isinstance(outcomes, list) else [outcomes])
                    if outcome is not None]
        for outcome in outcomes:
            if outcome.kind != "monitor":
                self.em.emit("task_interrupted", **outcome.event(), **_request_fields(request_id))
                continue
            self.em.emit("monitor_restart", **outcome.event(), **_request_fields(request_id))
            for payload in held[1]:
                if payload.get("id") == outcome.id and outcome.state == "restarted":
                    self._on_monitor("started", payload)
        if outcomes:
            self._schedule_monitors_snapshot()
        if any(outcome.kind == "shell" for outcome in outcomes):
            self._on_background_shell()          # the agent map lists a stopped command, or its new run
        if any(outcome.kind == "agent" for outcome in outcomes):
            self._emit_agents()
        return outcomes

    def _await_previous_owner(self) -> None:
        """A reopen found work whose previous DGC was still exiting (the window reloaded a moment
        before): bring it back once that process has gone and this chat is idle. Never while a turn
        writes the transcript; gives up when the process keeps running (it still has the session)."""
        if not self.agent.monitor_restart_awaiting():
            return
        agent = self.agent

        def watch():
            give_up = time.monotonic() + 600     # a turn that runs this long: the next reopen does it
            while time.monotonic() < give_up and self.agent is agent and not getattr(agent, "stopping", False):
                state = agent.monitor_restart_awaiting()
                if not state:
                    return
                if state == "ready":
                    with self._turn_state_lock():
                        if not self._busy():
                            self._bring_back_monitors(agent.restart_awaited_monitors)
                            continue
                time.sleep(0.5)
        threading.Thread(target=watch, daemon=True, name="dgc-restart-await").start()

    def _emit_monitor_events(self, notification, delivery: str, turn_id: str = "") -> None:
        from .monitors import wire_kind              # a check-in travels as an ordinary event (released enum)
        for batch in notification.batches:
            if batch.kind == "video_ended":
                continue                         # the screen has the video's own event (video_job): no monitor card
            self.em.emit("monitor_event", id=batch.monitor_id, description=batch.description,
                         event_index=int(batch.event_index), lines=list(batch.lines),
                         omitted_lines=int(batch.omitted_lines), kind=wire_kind(batch.kind),
                         delivery=delivery, **({"turn_id": turn_id} if turn_id else {}))

    def _emit_monitors(self, request_id: str | None = None) -> None:
        hub = getattr(getattr(self, "agent", None), "monitors", None)
        if hub is None:
            return
        self.em.emit("monitors", items=hub.snapshot(), wake_paused=bool(hub.policy.paused),
                     pending_events=hub.pending_events(), **_request_fields(request_id))

    def _schedule_monitors_snapshot(self) -> None:
        """Coalesce bursts of monitor changes into one `monitors` event."""
        lock = getattr(self, "_monitors_timer_lock", None)
        if lock is None:
            return
        with lock:
            if self._monitors_timer is not None:
                return

            def fire():
                with lock:
                    self._monitors_timer = None
                try:
                    self._emit_monitors()
                except Exception:
                    pass
            timer = threading.Timer(0.25, fire)
            timer.daemon = True
            self._monitors_timer = timer
            timer.start()

    # ---- background shells and task output (the Agent map's task list) ---------------------------
    def _chat_tool_owners(self) -> dict:
        """This chat's tool owners -- the main agent's and every sub-agent's, at any depth -- each
        with the sub-agent id it belongs to (None for the main agent). Shells are process-wide, and
        one `dgc serve` can hold several chats: only these are this chat's to list, stop and read."""
        agent = self.agent
        owners = {}
        resources = agent.__dict__.get("_chat_tool_resources")
        if resources is not None:
            owners.update(resources.owners())
        owners[str(agent.ctx.tool_owner)] = None
        return owners

    def _chat_monitor_hubs(self) -> list:
        """The main agent's monitors first, then each sub-agent's."""
        agent = self.agent
        resources = agent.__dict__.get("_chat_tool_resources")
        hubs = [getattr(agent, "monitors", None)] + (resources.hubs() if resources is not None else [])
        return [hub for hub in hubs if hub is not None]

    def _background_items(self) -> list:
        """`background_shells.items`: this chat's shells, oldest first, minus those that had ended
        before the chat was last reset. Labels were redacted when the shell started; again here,
        for a secret the user added since."""
        from . import stopped_work, tools
        since = getattr(self, "_background_since", 0.0)
        items = [item for item in tools.background_shells(self._chat_tool_owners())
                 if item["ended_at"] is None or item["ended_at"] >= since]
        # Commands a restart stopped (dgc/stopped_work.py), as "stopped", with the key Run again takes.
        # Their own ids belonged to the process that ended: "was-bg3" can never be a live shell's.
        try:
            for record in stopped_work.stopped_shells(self.agent):
                items.insert(0, {"id": f"was-{record['id']}"[:64], "command": str(record.get("label") or ""),
                                 "state": "stopped", "started_at": round(float(record["started_at"]), 3),
                                 "ended_at": round(float(record.get("ended_at") or record["started_at"]), 3),
                                 "exit_code": None, "agent_id": None, "rerun": record["key"]})
        except Exception:
            pass
        # Bounded like every list on the wire. The oldest ended shells go first: never drop a running
        # one to make room for one that has ended.
        drop = len(items) - _MAX_BACKGROUND_SHELLS_LISTED
        if drop > 0:
            kept = []
            for item in items:
                if drop > 0 and item["state"] != "running":
                    drop -= 1
                    continue
                kept.append(item)
            items = kept[-_MAX_BACKGROUND_SHELLS_LISTED:]
        secrets = secret_values(self.config)
        for item in items:
            item["command"] = redact_value(item["command"], secrets)
        return items

    def _emit_background_shells(self, request_id: str | None = None) -> None:
        self.em.emit("background_shells", items=self._background_items(),
                     **_request_fields(request_id))

    def _on_background_shell(self) -> None:
        """A shell of this chat started, was killed or ended (tool and reader threads)."""
        if getattr(self, "_background_shells_on", False):
            self._schedule_background_shells()

    def _schedule_background_shells(self) -> None:
        """Coalesce a kill and the reap that follows it, or a burst of starts, into one list."""
        lock = getattr(self, "_background_timer_lock", None)
        if lock is None:
            return
        with lock:
            if self._background_timer is not None:
                return

            def fire():
                with lock:
                    self._background_timer = None
                try:
                    if getattr(self, "_background_shells_on", False):
                        self._emit_background_shells()
                except Exception:
                    pass
            timer = threading.Timer(0.25, fire)
            timer.daemon = True
            self._background_timer = timer
            timer.start()

    def _forget_ended_shells(self) -> None:
        """A new, cleared or resumed chat: shells that have ended leave its list (running ones stay,
        as they keep running), and a client that is listening gets the list that is left."""
        self._background_since = time.time()
        if getattr(self, "_background_shells_on", False):
            self._emit_background_shells()

    def _emit_background_output(self, cmd: dict, request_id: str) -> None:
        """get_background_output: the tail of one shell's or monitor's retained output, redacted."""
        from . import tools
        target = str(cmd.get("id") or "")
        max_bytes = cmd.get("max_bytes", _BACKGROUND_OUTPUT_DEFAULT_BYTES)
        if max_bytes < 1:                        # command_error has already made it an integer
            self.em.emit("command_rejected", command="get_background_output",
                         reason="invalid_max_bytes", request_id=request_id,
                         message="max_bytes must be at least 1")
            return
        owners = self._chat_tool_owners()
        found = tools.background_shell_output(target, owners)
        if found is None:
            for hub in self._chat_monitor_hubs():
                found = hub.output(target)
                if found is not None:
                    break
        if found is None:
            listed = any(item["id"] == target for item in tools.background_shells(owners))
            self.em.emit(
                "command_rejected", command="get_background_output", reason="unknown_task",
                request_id=request_id,
                message=(f"the output of '{target[:64]}' is no longer kept: DGC keeps a background "
                         "shell's output for 30 minutes after it ends" if listed else
                         f"this chat has no background shell or monitor '{target[:64]}'"))
            return
        text = redact_value(found["text"], secret_values(self.config))
        output, cut = _output_tail(text, min(int(max_bytes), _BACKGROUND_OUTPUT_MAX_BYTES))
        self.em.emit("background_output", request_id=request_id, id=target, output=output,
                     total_bytes=max(0, min(MAX_SAFE_INTEGER, int(found["total_bytes"]))),
                     truncated=bool(cut or found["dropped"]))

    # ---- a chat's wake-ups (dgc/wakeups.py): its row, its timer, its turn ----------------------------
    def _on_wakeups(self, items) -> None:
        """The chat's wake-ups changed: its row (`wakeups`, a new event type) and the timer for the next one."""
        try:
            self.em.emit("wakeups", items=list(items or []))
        except Exception:                                  # noqa: BLE001 - a row is never worth the book
            pass
        self._arm_wakeup_timer()

    def _emit_wakeups(self, *, always: bool = True) -> None:
        """The row of waiting wake-ups as it is now, and the timer for the next. always=False: said only when one waits
        (after a resume's replay: a client that drains the replay until something new must not see an empty row)."""
        book = getattr(getattr(self, "agent", None), "wakeups", None)
        if book is not None:
            items = book.snapshot()
            if items or always:
                self.em.emit("wakeups", items=items)
            self._arm_wakeup_timer()

    def _wakeup_due_now(self) -> bool:
        book = getattr(getattr(self, "agent", None), "wakeups", None)
        at = book.next_at() if book is not None else None
        return at is not None and at <= book.clock()

    def _cancel_wakeup_timer(self) -> None:
        timer, self._wakeup_timer = getattr(self, "_wakeup_timer", None), None
        if timer is not None:
            timer.cancel()

    def _arm_wakeup_timer(self) -> None:
        """A timer for the next wake-up, re-armed at least hourly so a changed clock or a sleeping machine is caught."""
        book = getattr(getattr(self, "agent", None), "wakeups", None)
        self._cancel_wakeup_timer()
        at = book.next_at() if book is not None else None
        if at is None:
            return
        timer = threading.Timer(min(max(0.0, at - book.clock()) + 0.05, 3600.0), self._wakeup_due)
        timer.daemon = True
        self._wakeup_timer = timer
        timer.start()

    def _wakeup_due(self) -> None:
        """The timer fired: start the wake-up's turn if the chat is idle, else it starts when the turn ends."""
        if self._wakeup_due_now():
            self._maybe_wake()
        self._arm_wakeup_timer()

    def _handle_cancel_wakeup(self, cmd: dict) -> None:
        """cancel_wakeup {id}: the row's Cancel. The row follows from the book (`wakeups`)."""
        book = getattr(self.agent, "wakeups", None)
        wid = str(cmd.get("id") or "")
        if book is None or not book.cancel(wid):
            self.em.emit("command_rejected", command="cancel_wakeup", reason="unknown_wakeup",
                         request_id=cmd.get("request_id"), message="That wake-up is no longer waiting.")

    def _cancel_wake_timer_locked(self) -> None:
        timer, self._wake_timer = getattr(self, "_wake_timer", None), None
        if timer is not None:
            timer.cancel()

    def _wake_blocked_locked(self) -> bool:
        """A state in which no wake may start at all. Caller holds the turn-state lock."""
        agent = getattr(self, "agent", None)
        if (getattr(agent, "monitors", None) is None or getattr(self, "_wake_suppressed", 0)
                or getattr(agent, "stopping", False)):
            return True
        if getattr(self, "_goal_resume_token", None) is not None:
            # A goal waits on its resume after a failed turn (an outage): a wake now would only fail again; the resumed
            # turn reads what arrived, and _resume_goal_now lets the wakes go if it doesn't run (the goal soak, 16 Nov).
            return True
        config = getattr(self, "config", getattr(agent, "config", None))
        get = getattr(config, "get", None)
        engine = delegated(config) if config is not None else ""
        # Plan mode is read-only and a delegated CLI owns its own turns: events wait for a prompt.
        return bool(str(engine or "").strip() or getattr(agent, "mode", "default") == "plan")

    def _wake_allowed_locked(self) -> float | None:
        """Seconds until a wake may start (0 = now), or None. Caller holds the turn-state lock."""
        if self._wake_blocked_locked() or self._busy() or getattr(self, "_queue", None):
            return None
        hub = getattr(self.agent, "monitors", None)
        has_monitor = bool(hub is not None and hub.pending_count())
        has_agent = bool(getattr(self, "_agent_wakes", None)) or bool(self.__dict__.get("_pip_job_wakes"))
        if not has_monitor and not has_agent and not self._wakeup_due_now():
            return None
        if has_monitor:
            return hub.policy.ready_in(getattr(self, "config", getattr(self.agent, "config", None)))
        return 0.0

    def _maybe_wake(self) -> None:
        """Start a monitor or agent-wake turn on an idle backend, or arm a timer."""
        agent = getattr(self, "agent", None)
        hub = getattr(agent, "monitors", None)
        if not hasattr(self, "_queue"):
            return
        if ((hub is None or not hub.pending_count()) and not getattr(self, "_agent_wakes", None)
                and not self.__dict__.get("_pip_job_wakes") and not self._wakeup_due_now()):
            return
        lock = self._turn_state_lock()
        paused_now = False
        with lock:
            self._cancel_wake_timer_locked()
            delay = self._wake_allowed_locked()
            if delay is None:
                paused_now = bool(hub is not None and hub.policy.paused and hub.pending_count())
            elif delay > 0:
                timer = threading.Timer(delay + 0.02, self._maybe_wake)
                timer.daemon = True
                self._wake_timer = timer
                timer.start()
            else:
                kind = ("monitor" if hub is not None and hub.pending_count()
                        else "wake" if getattr(self, "_agent_wakes", None)
                        else "pip_job" if self.__dict__.get("_pip_job_wakes") else "wakeup")
                if kind == "monitor":
                    hub.policy.begin_wake()
                self._queue.append(("", None, None, kind, ""))
                worker = threading.Thread(target=self._run_turn_queue, daemon=True,
                                          name="dgc-headless-turns")
                self._worker = worker
                worker.start()
        if paused_now:
            self._schedule_monitors_snapshot()

    # ---- what a turn's Edited card lists (ready.capabilities.turn_files) -------------------------
    def _emit_turn_files(self, tid: str) -> None:
        """The turn that is ending: its files, as the Agent counted them at the end of its work.

        Read from the record rather than the snapshot taken then: a background helper that
        integrated between that moment and this one has already been added to it. Called with the
        turn-state lock held, like the turn_end after it."""
        agent = getattr(self, "agent", None)
        view = getattr(agent, "last_turn_files", None)
        if not isinstance(view, dict):
            return
        record = getattr(agent, "turn_files_record", None)
        if "checkpoint_index" in view and isinstance(record, dict):
            record["turn_id"] = tid                 # an update after this names this turn
            view = Agent._turn_files_view(record)
        if getattr(self, "_turn_files_on", False):
            self.em.emit("turn_files", turn_id=tid, **view)

    def _history_turn_files_undoable(self, card: dict) -> dict:
        """A saved card as Undo can act on it now. A file outside the project keeps its before-state
        only in the process that changed it (it is never saved: a later process must not gain
        authority outside the project from a transcript), so after a restart Undo leaves it as it is:
        its row says `undoable: false` and the Undo question's count leaves it out."""
        rows = card.get("files") or []
        if not any(row.get("outside") for row in rows):
            return card
        held = set()
        agent = getattr(self, "agent", None)
        manager = getattr(agent, "checkpoints", None)
        points = list(getattr(manager, "points", None) or [])
        index, preview = card.get("checkpoint_index"), card.get("checkpoint_preview")
        name = getattr(agent, "_turn_files_path", None)
        if (callable(name) and isinstance(index, int) and 0 <= index < len(points)
                and points[index].get("preview") == preview):
            for point in points[index:]:
                for path in list(point.get("files") or {}):
                    if manager._lexical_project_path(path) is None:
                        held.add(name(path))
        return {**card, "files": [{**row, "undoable": False}
                                  if row.get("outside") and row["path"] not in held else row
                                  for row in rows]}

    def _on_turn_files(self, record: dict) -> None:
        """An earlier turn's recovery point grew after it ended: its card is redrawn (Agent
        _refresh_turn_files). A record whose turn_end has not been published yet needs nothing:
        _emit_turn_files reads it as it is now."""
        try:
            with self._turn_state_lock():
                tid = record.get("turn_id") if isinstance(record, dict) else None
                if tid and getattr(self, "_turn_files_on", False):
                    self.em.emit("turn_files", turn_id=str(tid), **Agent._turn_files_view(record))
        except Exception:
            pass                                    # a card is never worth the helper's thread

    def _on_detached_ended(self, notice: dict) -> None:
        """A background task finished: wake the idle parent, or wait until it is idle."""
        if not isinstance(notice, dict) or not notice.get("id"):
            return
        with self._turn_state_lock():
            wakes = getattr(self, "_agent_wakes", None)
            if wakes is None:
                self._agent_wakes = wakes = []
            wakes.append({
                "id": str(notice.get("id") or ""),
                "description": str(notice.get("description") or ""),
                "message": str(notice.get("message") or ""),
                "integrated": bool(notice.get("integrated")),
            })
        self._maybe_wake()

    def _take_agent_wake_locked(self) -> dict | None:
        """The next completion that still needs a wake turn, discarding ones already delivered.

        `wait_tasks` hands a child's result to the model INSIDE the turn that waited, and a running
        turn holds the backend busy -- so the notice this method would deliver is still sitting
        here when that turn ends. Waking a fresh turn to re-announce a result the model has already
        summarised costs a billed turn per child and tells the user the same thing twice.
        Consumed notices are POPPED, not skipped: leaving one in the list makes `_maybe_wake` queue
        a wake item, find nothing deliverable, retire the worker and re-arm itself forever.
        """
        wakes = getattr(self, "_agent_wakes", None)
        if not wakes:
            return None
        consumed = getattr(getattr(self, "agent", None), "_detached_consumed_ids", None)
        consumed = consumed() if callable(consumed) else frozenset()
        while wakes:
            notice = wakes.pop(0)
            if str(notice.get("id") or "") not in consumed:
                return notice
        return None

    def _suppress_wakes(self, on: bool) -> None:
        agent = getattr(self, "agent", None)
        hub = getattr(agent, "monitors", None)
        if hub is None:
            return
        with self._turn_state_lock():
            if on:
                self._wake_suppressed = getattr(self, "_wake_suppressed", 0) + 1
                self._cancel_wake_timer_locked()
                return
            self._wake_suppressed = max(0, getattr(self, "_wake_suppressed", 0) - 1)
        hub.policy.note_command(getattr(self, "config", getattr(agent, "config", None)))
        self._maybe_wake()

    def _yield_wake_turn(self) -> bool:
        """If only monitor wake work holds the backend, stop it and wait for it to finish.

        That is a wake turn that is running, or a wake the timer queued that the worker has not
        started yet (or both). The queued wake items are dropped -- they carry no events; the
        events stay pending in the hub and wake the session again later -- and a running wake turn
        is cancelled. Anything else in the queue or running (a prompt, a goal step, a foreground
        operation) is real work and is not preempted.
        """
        with self._turn_state_lock():
            if getattr(self, "_foreground_worker", None) is not None:
                return False
            running = getattr(self, "_running_turn_kind", "")
            queue = getattr(self, "_queue", [])
            queued_wakes = [item for item in queue if len(item) > 3 and item[3] == "monitor"]
            if len(queued_wakes) != len(queue) or running not in ("", "monitor"):
                return False
            # running == "" with nothing queued is a worker that is retiring: waiting is enough.
            if queued_wakes:
                queue[:] = [item for item in queue if not (len(item) > 3 and item[3] == "monitor")]
                hub = getattr(getattr(self, "agent", None), "monitors", None)
                if hub is not None:
                    for _ in queued_wakes:
                        hub.policy.abandon_wake()
            if running == "monitor":
                self._wake_yield = True
                self.agent.cancelled.set()
        return self._await_idle(_WAKE_YIELD_TIMEOUT)

    def _maybe_auto_resume_goal(self, failed: bool, cancelled: bool) -> bool:
        """Keep a standing goal running after a turn stops on its own.

        A goal is the instruction to work unattended, so a recoverable stop -- the loop guard
        above all -- must not silently end it and wait for someone to press Resume. The resume
        carries the failure text so the next attempt changes approach instead of repeating the
        call that failed, and consecutive resumes are capped: if changing approach twice does not
        help, a person needs to look rather than DGC burning the window retrying.
        """
        from .goals import AUTO_RESUME_MAX, auto_resume_prompt
        if cancelled:                      # the user stopped this turn; that decision stands
            self._goal_auto_resumes = 0
            return False
        if not failed:
            self._goal_auto_resumes = 0    # progress resets the budget
            return False
        status = getattr(self.agent, "goal_status", "none")
        # A turn that failed (the model didn't answer) paused its goal itself (goals: _goal_failed_pause); a goal the
        # user paused is theirs and never resumed here.
        own_failure = status == "paused" and getattr(self.agent, "_goal_failed_pause", False) is True
        if not (getattr(self.agent, "goal", "") and (status == "active" or own_failure)):
            return False
        used = getattr(self, "_goal_auto_resumes", 0)
        reason = str(getattr(self.agent, "_last_turn_error", "") or "")
        if used >= AUTO_RESUME_MAX:
            self.ui.error(
                f"the standing goal stopped {used + 1} times in a row and DGC has stopped "
                "retrying. Look at the last error, then resume the goal when it is addressed.")
            if own_failure:
                return False               # it stays paused, with its reason: resume it when the model answers
            # Leaving it "active" was a lie the clock told: the goal card kept counting while
            # nothing was running and nothing was going to run. Blocked is what this actually is,
            # it stops the clock, and it carries the reason a person needs in the goal review.
            update = getattr(self.agent, "update_goal", None)
            if callable(update):
                try:
                    update("blocked", reason=reason or "DGC stopped retrying after repeated failures")
                except Exception:
                    pass
                else:
                    self._emit_goal()
            return False
        if own_failure:
            return self._resume_goal_later(used, reason)
        with self._turn_state_lock():
            if self._queue:                # real work is already waiting; it supersedes a retry
                return False
            self._goal_auto_resumes = used + 1
            self._queue.append((auto_resume_prompt(reason, checklist_cleared=self._checklist_cleared()),
                                None, None, "resume"))
        self.ui.info(
            f"the goal stopped — continuing it automatically "
            f"({used + 1} of {AUTO_RESUME_MAX})")
        return True

    def _save_think_later(self, command: str, request_id, revert, previous: str) -> None:
        """A session's thinking level, saved in the background (decided 16 Nov: a long session took ~2 s a step while
        the slider waited). It applies and is answered at once; a save that fails puts the level back and says so.
        One save at a time: a newer change while one runs is saved by the next."""
        def run():
            with self._think_save_lock():
                ok = self.agent._persist(shared=True)
            if ok:
                return
            revert()
            self.em.emit("command_rejected", command=command, reason="session_save_failed",
                         message="The session could not save its thinking level, so it is back to "
                                 f"{_think_words(previous)}.", **_request_fields(request_id))
            self.em.emit("think_changed", think=previous or "off")
        thread = threading.Thread(target=run, daemon=True, name="dgc-think-save")
        self._think_save_thread = thread                 # a turn that starts now waits for it (_run_turn_queue)
        thread.start()

    def _settle_think_save(self) -> None:
        """Before this chat becomes another (a new chat, a clear, a branch, a reopen): a thinking level still saving in
        the background finishes first, into the chat it was set in. Run later, it saved the chat being left with the
        next chat's default model and level, or saved the level into the next chat instead."""
        saving = self.__dict__.get("_think_save_thread")
        if saving is not None and saving is not threading.current_thread() and saving.is_alive():
            saving.join(15)

    def _think_save_lock(self):
        lock = self.__dict__.get("_think_lock")
        if lock is None:
            lock = self.__dict__.setdefault("_think_lock", threading.Lock())
        return lock

    def _resume_goal_later(self, used: int, reason: str) -> bool:
        """A goal its own failed turn paused: resumed after a wait (goals.AUTO_RESUME_WAITS), so an outage can pass.
        What the user does in the meantime wins (_resume_goal_now checks again)."""
        from .goals import AUTO_RESUME_MAX, AUTO_RESUME_WAITS
        wait = AUTO_RESUME_WAITS[min(used, len(AUTO_RESUME_WAITS) - 1)]
        self._goal_auto_resumes = used + 1
        token = object()
        self._goal_resume_token = token
        at = time.strftime("%H:%M", time.localtime(time.time() + wait))
        why = " ".join(reason.split())[:160]
        self.ui.info(f"the goal stopped{f' ({why})' if why else ''}. DGC tries it again at {at} "
                     f"({used + 1} of {AUTO_RESUME_MAX}); Resume goal to try sooner.")
        timer = threading.Timer(wait, lambda: self._resume_goal_now(token, reason, used + 1))
        timer.daemon = True
        self._goal_resume_timer = timer
        timer.start()
        return True

    def _resume_goal_now(self, token, reason: str, number: int) -> None:
        from .goals import AUTO_RESUME_MAX, auto_resume_prompt
        agent = self.agent
        with self._turn_state_lock():
            if getattr(self, "_goal_resume_token", None) is not token:
                return
            self._goal_resume_token = None
            # Anything that happened meanwhile wins: the user resumed, paused or replaced it, a message is waiting or
            # running, or DGC is going down.
            if (getattr(agent, "stopping", False) is True or getattr(agent, "goal_status", "") != "paused"
                    or getattr(agent, "_goal_failed_pause", False) is not True or self._queue
                    or getattr(self, "_worker", None) is not None):
                resumed = False
            else:
                resumed = bool(agent.update_goal("active"))
            if resumed:
                self._queue.append((auto_resume_prompt(reason, checklist_cleared=self._checklist_cleared()),
                                    None, None, "resume"))
                worker = threading.Thread(target=self._run_turn_queue, daemon=True, name="dgc-headless-turns")
                self._worker = worker
                worker.start()
        if not resumed:
            self._maybe_wake()               # the wakes that waited for it go now
            return
        self._emit_goal()
        self.ui.info(f"continuing the goal ({number} of {AUTO_RESUME_MAX})")

    def _maybe_continue_goal(self, failed: bool, cancelled: bool) -> bool:
        """A goal as turns (decided 12 Nov): each cycle is a turn of its own, and when one ends with the goal
        still running, DGC queues the next, after anything already queued (a message you queued runs first, as its
        own turn). Not after a turn that failed or was stopped (the goal is paused or being retried), not while a
        question to you is open (your answer comes first), and not while the backend is going down."""
        agent = getattr(self, "agent", None)
        take = getattr(agent, "take_goal_next_turn", None)
        prompt = take() if callable(take) else ""
        if not prompt or failed or cancelled or getattr(agent, "stopping", False) is True:
            return False
        open_asks = getattr(agent, "_open_asks", None)
        try:
            if callable(open_asks) and open_asks():
                return False
        except Exception:
            pass
        with self._turn_state_lock():
            if any(len(item) > 3 and item[3] == "goal" for item in self._queue):
                return False                  # one next turn at a time
            self._queue.append((prompt, None, None, "goal"))
        return True

    def _goal_turns_wanted(self) -> bool:
        """Whether this backend runs a goal one turn per cycle: the editor's backend does (it starts `dgc serve` with
        DGC_EDITOR_SESSION=1; an older editor draws such a turn as "Resumed the standing goal"). An SDK client, which
        waits for a goal's one turn, keeps the goal inside it. DGC_GOAL_TURNS=0 or 1 says so explicitly."""
        explicit = os.environ.get("DGC_GOAL_TURNS", "")
        if explicit in ("0", "1"):
            return explicit == "1"
        return os.environ.get("DGC_EDITOR_SESSION", "") == "1"

    def _checklist_cleared(self) -> bool:
        """Did the user clear the checklist recently enough that a resume must not cite it?"""
        in_force = getattr(getattr(self, "agent", None), "todo_clear_in_force", None)
        return bool(callable(in_force) and in_force() is True)

    def _hold_workspace_roots(self, cmd: dict, request_id: str | None) -> bool:
        """Keep a folder grant for the end of the running turn (the newest wins); False when nothing runs now."""
        with self._turn_state_lock():
            if not self._busy():
                return False                  # it ended while this was on its way: it applies at once
            self._held_workspace_roots = (cmd, request_id)
            return True

    def _flush_held_workspace_roots(self) -> None:
        """The folder grant a turn held back applies now. With the turn-state lock held, as the turn ends,
        so nothing queued can start on the old grant."""
        held = getattr(self, "_held_workspace_roots", None)
        if held is None:
            return
        self._held_workspace_roots = None
        self._set_workspace_roots(*held)

    def _set_workspace_roots(self, cmd: dict, request_id: str | None) -> None:
        from .workspace import is_within
        # A client that can draw a question the turn did not stop for says so here. Without it
        # the backend emits no ask_* events and the model is not offered the tool at all, so an
        # older editor never sees a question nobody could answer.
        # On the UI, not on self: the readers are HeadlessUI.ask_open_question and
        # .ask_resolved, and Backend does not subclass HeadlessUI. Setting it here left the
        # flag somewhere nobody looks, so every question was refused with "nobody can answer
        # questions here" while `ready` advertised the capability as present.
        self.ui._open_asks_enabled = bool(cmd.get("open_asks"))
        self.ui._ask_options_enabled = bool(cmd.get("ask_options"))
        # On the chat's UI, beside the two above: each chat on a shared `dgc serve` opts in for
        # itself. Read by _on_subagent and _emit_agents.
        self.ui._agent_faces_enabled = bool(cmd.get("agent_faces"))
        # An Allow card with a time limit (request_deadline): only to a chat that draws the countdown.
        self.ui._request_deadline_enabled = bool(cmd.get("request_deadline"))
        # v14: ``question_forms`` is still declared and ignored; every v14 client takes one
        # structured request per question batch.
        roots, visible = [], []
        for raw in cmd.get("roots", []) if isinstance(cmd.get("roots"), list) else []:
            try:
                path = Path(str(raw)).resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if path.is_dir():
                if path not in visible:
                    visible.append(path)
                if not is_within(path, self.config.project_root) and path not in roots:
                    roots.append(path)
        own = Path(self.config.project_root).resolve()
        # The editor's folders are this chat's workspace only when its project is among them.
        # A chat opened in another folder that was sent the window's folders got each one as
        # an ExternalDirectory allow: writes into the window's project with no approval card,
        # while its own files still asked.
        if not any(is_within(own, path) or is_within(path, own) for path in visible):
            roots, visible = [], []
        self.config.session_permissions = {
            "allow": [f"ExternalDirectory({path})" for path in roots[:32]], "ask": [], "deny": []}
        # Its own folder is always one it inspects: that is where its changes are recorded.
        # Replaced by the editor's folders, a chat whose project was not one of them listed
        # none of its own changes and refused to open one.
        self._editor_inspection_roots = [own, *(path for path in visible if path != own)][:16]
        # What Workspace changes lists is still the editor's own folders, as before; only a
        # chat with none of them (one in another folder) lists its own.
        self._editor_scan_roots = visible[:16] or [own]
        if getattr(self, "_editor_inspection", None) is not None:
            self._editor_inspection.set_roots(self._editor_inspection_roots, scan=self._editor_scan_roots)
        self.em.emit("workspace_roots", roots=[str(self.config.project_root), *map(str, roots[:32])],
                     **_request_fields(request_id))

    def _flush_unsaved_todo_clear(self) -> None:
        """Save a checklist clear that landed while a worker owned the session.

        Called with the turn-state lock held, as the worker retires: a clear that arrives after the
        turn's own final save is still written, and no new turn can start between the two. Lock
        order is the turn-state lock, then the agent's persist locks, the same order start_goal
        uses (lock, then set_goal, which saves).
        """
        agent = getattr(self, "agent", None)
        if getattr(agent, "todo_clear_unsaved", False) is not True:
            return
        persist = getattr(agent, "_persist", None)
        if not callable(persist):
            return
        try:
            saved = persist()
        except Exception as exc:                  # never let a save take the worker down with it
            saved, detail = False, f"{exc.__class__.__name__}: {exc}"
        else:
            detail = getattr(agent, "_last_persist_error", "") or ""
        if not saved:
            self.em.emit("error", message=detail
                         or "todo list cleared, but the session could not be saved")

    def _start_package_reader(self, operation, *, label: str = "package-read") -> bool:
        """Reserve the package slot. Deliberately does NOT wait for the chat turn.

        Every plugin and marketplace operation runs here now -- installs and uninstalls too, since
        Agent.reload_skills swaps the catalog instead of emptying it under a running turn. What
        follows explains why reading was first.

        Reading a package to show someone what it contains is not a change to anything. It writes
        one capped dict on this Backend and content-addressed files under the plugin cache; nothing
        a running turn reads, no config, no MCP server, no skills, no workspace lease, no checkpoint.
        `inspect_plugin` is also the one command in that branch the author never put in
        `_BUSY_MUTATIONS` -- it was already judged not to be a mutation.

        It still needs a thread. `prepare_plugin` can make two sequential 25-second downloads and
        extract a 64 MiB archive, and `_dispatch` runs synchronously on the loop that reads stdin,
        so doing this inline would stall every later command including `cancel`.

        Three things `_start_foreground_worker` does that would be wrong here:
          * it refuses while `self._worker` is set, which is the bug -- a review someone opened to
            decide whether to connect an app has nothing to do with the model's turn;
          * it clears `self.agent.cancelled`, which would swallow a Stop the user had just pressed;
          * it occupies `_foreground_worker`, which prompts are refused against (headless.py:3750),
            so a 50-second download would make the composer reject what you typed.

        What it DOES keep is mutual exclusion against every other package operation, so a review
        and an install cannot race for the same `_prepared_plugins` entry.
        """
        with self._turn_state_lock():
            if getattr(self, "_package_reader", None) is not None:
                return False

            def run():
                current = threading.current_thread()
                terminal = None
                try:
                    terminal = operation()
                finally:
                    with self._turn_state_lock():
                        if self._package_reader is current:
                            self._package_reader = None
                if callable(terminal):
                    terminal()

            worker = threading.Thread(target=run, daemon=True,
                                      name=f"dgc-headless-{label[:32]}")
            self._package_reader = worker
            worker.start()
            return True

    def _start_foreground_worker(self, operation, *, label: str = "operation") -> bool:
        """Reserve a non-prompt foreground slot while stdin decisions/cancellation stay live."""
        lock = self._turn_state_lock()
        with lock:
            if (getattr(self, "_worker", None) is not None
                    or getattr(self, "_foreground_worker", None) is not None):
                return False
            self.agent.cancelled.clear()

            def run():
                current = threading.current_thread()
                terminal = None
                try:
                    terminal = operation()
                finally:
                    with self._turn_state_lock():
                        if self._foreground_worker is current:
                            self._foreground_worker = None
                        self._flush_unsaved_todo_clear()
                        self._flush_held_workspace_roots()
                # A terminal event means the next foreground command is admissible. Emit it only
                # after releasing the slot, otherwise a fast controller can receive completion and
                # have its immediately following prompt rejected against a worker that is unwinding.
                if callable(terminal):
                    terminal()

            worker = threading.Thread(target=run, daemon=True,
                                      name=f"dgc-headless-{label[:32]}")
            self._foreground_worker = worker
            worker.start()
            return True

    def _list_mcp_tools(self, request_id: str, offset: int, limit: int):
        try:
            schemas = self.agent.mcp.tool_schemas()
            rows = []
            used = 2
            for schema in schemas[offset:offset + limit]:
                fn = schema.get("function") if isinstance(schema, dict) else {}
                fn = fn if isinstance(fn, dict) else {}
                parameters = Agent._mcp_parameter_summary(fn.get("parameters"))
                row = {"name": str(fn.get("name") or "")[:512],
                       "description": str(fn.get("description") or "")[:1000],
                       "parameters": parameters}
                encoded = json.dumps(row, ensure_ascii=False, separators=(",", ":"),
                                     allow_nan=False).encode("utf-8")
                if len(encoded) > 16 * 1024:
                    row["parameters"] = {
                        "type": parameters.get("type", "object"),
                        "required": parameters.get("required", []),
                        "property_names": list(parameters.get("properties", {})),
                    }
                    encoded = json.dumps(row, ensure_ascii=False, separators=(",", ":"),
                                         allow_nan=False).encode("utf-8")
                if rows and used + len(encoded) + 1 > _MAX_MCP_LIST_BYTES:
                    break
                rows.append(row)
                used += len(encoded) + 1
            statuses = getattr(self.agent.mcp, "status", lambda: [])()
            next_offset = offset + len(rows)
            payload = dict(request_id=request_id, servers=list(statuses)[:100], tools=rows,
                           total=len(schemas), offset=offset,
                           next_offset=(next_offset if next_offset < len(schemas) else None))
        except Exception as exc:
            payload = dict(request_id=request_id, servers=[], tools=[], total=0,
                           offset=offset, next_offset=None,
                           error=f"MCP catalog listing failed ({type(exc).__name__})")
        return lambda: self.em.emit("mcp_tools", **payload)

    def _call_mcp_tool(self, request_id: str, call_id: str,
                       name: str, arguments: dict):
        status = "completed"
        try:
            output = self.agent.execute_mcp_tool(name, arguments, call_id)
            low = str(output or "").lstrip().lower()
            if self.agent.cancelled.is_set():
                status = "cancelled"
            elif low.startswith(("permission denied", "the user denied", "blocked by")):
                status = "denied"
            elif tool_output_is_error(output):
                status = "error"
        except Exception as exc:
            output = f"error: MCP tool call failed ({type(exc).__name__})"
            status = "error"
        return lambda: self.em.emit(
            "mcp_call_complete", request_id=request_id, call_id=call_id,
            name=name, status=status, output=str(output))

    def _mcp_context_operation(self, command: dict):
        from .mcp_context import list_catalog
        server_name, kind = command["server"], command["kind"]
        fields = {"request_id": command["request_id"], "server": server_name, "kind": kind}
        listing = command["type"] == "list_mcp_context"
        event = "mcp_context_catalog" if listing else "mcp_context"
        fields.update({"items": []} if listing else {"identifier": command["identifier"], "text": "", "omitted": []})
        try:
            server = self.agent.mcp.servers.get(server_name)
            if server is None:
                raise ValueError("This MCP server is disconnected. Reconnect it before selecting context.")
            if listing:
                fields["items"] = list_catalog(server, kind, cancel=self.agent.cancelled)
            else:
                fields.update(self.agent.execute_mcp_context(server_name, kind, command["identifier"],
                    command.get("arguments", {}), "context-" + command["request_id"]))
        except (OSError, ValueError) as exc:
            fields["error"] = str(exc)
        except Exception as exc:
            fields["error"] = f"MCP context operation failed ({type(exc).__name__})"
        return lambda: self.em.emit(event, **fields)

    def _emit_skill_catalog(self, request_id: str) -> None:
        rows = skill_catalog(dict(self.agent.skills), self.config.project_root)
        self.em.emit("skill_catalog", request_id=request_id, items=rows, total=len(rows))

    def _emit_skill_detail(self, request_id: str, name: str) -> None:
        normalized = normalize_skill_name(name)
        skills = dict(self.agent.skills)
        skill = skills.get(normalized)
        metadata = {row["name"]: row
                    for row in skill_catalog(skills, self.config.project_root)}
        row = metadata.get(normalized, {})
        self.em.emit(
            "skill_detail", request_id=request_id, found=skill is not None,
            name=normalized, description=str(row.get("description") or ""),
            source=str(row.get("source") or "unknown"),
            markdown=(skill.render("") if skill is not None else ""))

    def _emit_docs(self, request_id: str) -> None:
        from .docs import catalog
        items = catalog()
        self.em.emit("docs_catalog", request_id=request_id, items=items, total=len(items))

    def _usage_systems(self) -> list | None:
        """The DGC Router systems to name usage rows by: this backend's own settings (None: the user's config)."""
        try:
            from .usage_systems import router_systems
            return router_systems(self.config)
        except Exception:                   # noqa: BLE001 -- names are presentation
            return None

    def _emit_usage(self, request_id: str, range_name: str, system: str = "") -> None:
        """Answer get_usage from the local ledger on a short-lived thread.

        An all-time aggregate over a busy year is a few hundred milliseconds of sqlite; the command
        reader must stay free for a Stop meanwhile. The report never contains prompt or reply text.
        ``system`` keeps one system's usage (Token usage by system).
        """
        systems = self._usage_systems()

        def run() -> None:
            from . import usage_ledger
            try:
                report = usage_ledger.report(range_name, system=system or None, systems=systems)
            except Exception as exc:        # a report is informational; say why and carry on
                report = usage_ledger.empty_report(range_name, error=f"{type(exc).__name__}: {exc}")
            self.em.emit("usage_report", request_id=request_id, **report)
        threading.Thread(target=run, name="dgc-usage-report", daemon=True).start()

    def _emit_pip_usage(self, request_id: str, range_name: str, system: str = "") -> None:
        """Answer get_pip_usage_report: the Pips tab of Token Usage, on a short-lived thread like
        get_usage. Reads the registry even with Pips off, so their past usage still shows."""
        systems = self._usage_systems()

        def run() -> None:
            from . import pip_usage_report, usage_ledger
            try:
                report = pip_usage_report.report(range_name, system=system or None, systems=systems)
            except Exception as exc:        # informational; say why and carry on
                empty = usage_ledger.empty_report(range_name)
                report = {"range": empty["range"], "generated_at": empty["generated_at"], "timezone": empty["timezone"],
                          "all_tokens": 0, "totals": {"input_tokens": 0, "output_tokens": 0, "runs": 0},
                          "by_pip": [], "by_model": [], "omitted": 0, "error": f"{type(exc).__name__}: {exc}"[:300]}
            self.em.emit("pip_usage_report", request_id=request_id, **report)
        threading.Thread(target=run, name="dgc-pip-usage-report", daemon=True).start()

    def _emit_doc(self, request_id: str, identifier: str) -> None:
        from .docs import find_id, slug
        entry = find_id(identifier)
        self.em.emit(
            "doc", request_id=request_id, found=entry is not None,
            id=slug(entry[0]) if entry else str(identifier)[:80],
            title=entry[0] if entry else "", description=entry[1] if entry else "",
            markdown=entry[2][:120_000] if entry else "")

    @staticmethod
    def _public_mcp_spec(spec) -> dict:
        return public_mcp_spec(spec)

    def _emit_mcp_servers(self, request_id: str, error: str | None = None) -> None:
        configured = self.config.get("mcp_servers", {}) or {}
        configured = configured if isinstance(configured, dict) else {}
        statuses = {str(row.get("name")): row for row in self.agent.mcp.status()
                    if isinstance(row, dict)}
        items = []
        disabled = self.config.get("disabled_mcp_servers", [])
        disabled = disabled if isinstance(disabled, list) else []
        for index, (raw_name, raw_spec) in enumerate(configured.items()):
            if index >= _MAX_MCP_SERVERS:
                break
            name = str(raw_name)[:128]
            status = statuses.pop(name, {})
            items.append({"name": name, **self._public_mcp_spec(raw_spec),
                          "enabled": name not in disabled,
                          "state": "disabled" if name in disabled else str(status.get("state") or "configured")[:32],
                          "tool_count": int(status.get("tool_count") or 0),
                          "protocol_version": str(status.get("protocol_version") or "")[:64],
                          "protocol_era": str(status.get("protocol_era") or "")[:32],
                          "error": str(status.get("error") or "")[:500]})
        for name, status in list(statuses.items())[:_MAX_MCP_SERVERS - len(items)]:
            items.append({"name": name[:128], **self._public_mcp_spec({}),
                          "state": str(status.get("state") or "failed")[:32],
                          "tool_count": int(status.get("tool_count") or 0),
                          "protocol_version": str(status.get("protocol_version") or "")[:64],
                          "protocol_era": str(status.get("protocol_era") or "")[:32],
                          "error": str(status.get("error") or "")[:500]})
        fields = {"error": str(error)[:500]} if error else {}
        self.em.emit("mcp_servers", request_id=request_id, items=items,
                     total=len(items), **fields)

    def _mcp_connections_changed(self, names) -> None:
        """A successful sign-in happens after config fan-out; retry peers that missed it."""
        connected = set(names) & set(self.agent.mcp.servers)
        if not connected:
            return
        self.agent._mode_prompt_dirty = True
        host = getattr(self, "_host", None)
        if host is not None:
            host.mcp_connected(self, connected)

    def _mcp_control(self, command: dict):
        from .mcp_management import set_server_enabled
        error = None
        try:
            name = command["name"]
            if not _MCP_NAME_RE.fullmatch(name) or name not in self.config.get("mcp_servers", {}):
                raise ValueError("Choose an existing MCP server")
            if command["type"] == "set_mcp_enabled":
                set_server_enabled(self.config, self.agent.mcp, name, command["enabled"], cancel=self.agent.cancelled,
                                   input_handler=self.agent._handle_mcp_input)
            else:
                runtime = self.config.mcp_runtime_servers()
                self.agent.mcp.reconnect(name, runtime[name], cancel=self.agent.cancelled,
                                         input_handler=self.agent._handle_mcp_input)
            self._mcp_connections_changed({name})
        except (OSError, ValueError) as exc:
            error = str(exc)
        except Exception as exc:
            error = f"MCP connection operation failed ({type(exc).__name__})"
        return lambda: self._emit_mcp_servers(command["request_id"], error)

    def _mcp_command(self, command: dict):
        import shlex
        from .mcp_management import manage_mcp
        fields = {"request_id": command["request_id"], "output": ""}
        try:
            arguments = command["arguments"]
            if len(arguments) > 32_000:
                raise ValueError("MCP command exceeds 32,000 characters")
            parts = shlex.split(arguments)
            result = manage_mcp(self.config, self.agent.mcp, arguments, agent=self.agent)
            if isinstance(result, dict):
                fields["context"] = result
            elif parts and parts[0] in ("resources", "templates", "prompts"):
                fields["catalog"] = {"server": parts[1], "kind": parts[0], "items": json.loads(result)}
            else:
                fields["output"] = result
        except (OSError, ValueError) as exc:
            fields["error"] = str(exc)
        except Exception as exc:
            fields["error"] = f"MCP command failed ({type(exc).__name__})"
        def terminal():
            self._emit_mcp_servers(command["request_id"])
            self.em.emit("mcp_command_result", **fields)
        return terminal

    def _upsert_mcp_server(self, request_id: str, name: str,
                           runtime_value, persisted_value, *, interactive: bool = False, connector: str = "", accept_license: str = ""):
        from . import connectors, plugins
        def finish(error=None):
            def terminal():
                self._emit_mcp_servers(request_id, error)
                if connector:
                    self.em.emit("plugin_catalog", request_id=request_id, items=self._editor_plugins())
            return terminal if interactive else terminal()

        if not _MCP_NAME_RE.fullmatch(name):
            return finish("server name must use 1-64 letters, digits, ., _, or -")
        runtime, runtime_error = _mcp_spec(runtime_value, persisted=False)
        persisted, persisted_error = _mcp_spec(persisted_value, persisted=True)
        problem = runtime_error or persisted_error
        if not problem and runtime and persisted:
            if (any(runtime.get(key) != persisted.get(key)
                    for key in ("transport", "command", "env_names", "auth_env", "url", "log_level"))
                    or bool(runtime.get("defer_until_setup"))
                    != bool(persisted.get("defer_until_setup"))):
                problem = "runtime and persisted server identity do not match"
            runtime_args, persisted_args = runtime.get("args", []), persisted.get("args", [])
            extra = runtime_args[len(persisted_args):] if runtime_args[:len(persisted_args)] == persisted_args else None
            if extra not in ([], None):
                header_env = (re.fullmatch(
                    r"Authorization:\s*Bearer\s+\$\{([A-Za-z_][A-Za-z0-9_]{0,127})\}",
                    extra[1], re.IGNORECASE) if len(extra) == 2 else None)
                if (persisted.get("transport") != "remote" or len(extra) != 2
                        or extra[0] != "--header" or header_env is None
                        or header_env.group(1) not in runtime.get("env", {})
                        or header_env.group(1) not in persisted.get("env_names", [])
                        or header_env.group(1) != persisted.get("auth_env")):
                    problem = "runtime arguments may only add one bounded remote Authorization header"
            elif extra is None:
                problem = "runtime arguments must preserve the persisted argument prefix"
        if problem or runtime is None or persisted is None:
            return finish(problem or "invalid MCP server specification")
        servers = dict(self.config.get("mcp_servers", {}) or {})
        if name not in servers and len(servers) >= _MAX_MCP_SERVERS:
            return finish(f"at most {_MAX_MCP_SERVERS} MCP servers are supported")
        if connector:
            try:
                if name != connector: raise plugins.PluginError("Connector identity cannot be renamed")
                connectors.save(self.config, connector, persisted, accept_license)
            except (plugins.PluginError, OSError, ValueError) as exc:
                return finish(str(exc))
        else:
            servers[name] = persisted
            self.config.set("mcp_servers", servers)
        if hasattr(self.config, "drop_mcp_secrets"):
            self.config.drop_mcp_secrets(name)
        secret_candidates = list(runtime.get("env", {}).values())
        existing = list(getattr(self.config, "_session_secret_values", ()))
        self.config._session_secret_values = tuple((existing + secret_candidates)[-256:])
        try:
            self.agent.mcp.connect_all({name: runtime},
                                      cancel=self.agent.cancelled if interactive else None,
                                      input_handler=self.agent._handle_mcp_input if interactive else None)
        except Exception as exc:
            return finish(f"MCP connection failed ({type(exc).__name__})")
        note = getattr(self.agent.mcp, "note_persisted", None)
        if callable(note):
            note(name, persisted)
        self._mcp_connections_changed({name})
        return finish()

    def _emit_permissions(self, request_id: str) -> None:
        # A rule that does not parse is dropped by the engine but kept in the file, so a listing
        # that shows it unmarked lets someone read their own `deny` back and believe it applies.
        # Both terminal listings say so; this is the editor's, and it was showing them plain.
        from .permissions import invalid_rules
        refresh = getattr(self.config, "refresh_permissions", None)
        if callable(refresh):
            refresh()                       # the rules as saved now: another window may have changed them
        broken = {(action, text) for action, text, _why in invalid_rules(self.config.permissions)}
        # A user rule equal to a trusted project's is live twice; it is one rule to the reader.
        live = [(action, str(rule)) for action in ("deny", "ask", "allow")
                for rule in list(self.config.permissions.get(action, []))[:256]]
        items = [{"action": action, "rule": rule[:1000],
                  **({"invalid": True} if (action, rule) in broken else {})}
                 for action, rule in dict.fromkeys(live)]
        self.em.emit("permissions", request_id=request_id, items=items, total=len(items))

    def _emit_memory(self, request_id: str, message: str | None = None) -> None:
        from .memory import load_memories
        project, user = load_memories(
            self.config.project_root,
            sanitizer=lambda value: redact_value(value, secret_values(self.config)))
        fields = {"message": str(message)[:500]} if message else {}
        self.em.emit("memory", request_id=request_id, project=project, user=user, **fields)

    def _emit_agents_model(self, request_id: str = "") -> None:
        """agents_model (0.52): whether this Work session chose its own agents model, which, and Settings' one."""
        from .config import USER_CONFIG, _read_config_payload
        cfg = self.config
        settings = _read_config_payload(USER_CONFIG) or {}
        self.em.emit("agents_model", own=bool(cfg.agents_route_own()),
                     model=str(cfg.get("subagent_model", "") or ""), base_url=str(cfg.get("subagent_base_url", "") or ""),
                     api_mode=str(cfg.get("subagent_api_mode", "") or ""),
                     api_key_set=bool(cfg.get("subagent_api_key", "")),
                     settings_model=str(settings.get("subagent_model", "") or ""),
                     settings_base_url=str(settings.get("subagent_base_url", "") or ""),
                     # and the sub-agents' fallback, the same way (capabilities.subagent_fallback)
                     fallback_own=bool(cfg.agents_fallback_own()),
                     fallback_model=str(cfg.get("subagent_fallback_model", "") or ""),
                     fallback_base_url=str(cfg.get("subagent_fallback_base_url", "") or ""),
                     fallback_api_mode=str(cfg.get("subagent_fallback_api_mode", "") or ""),
                     fallback_api_key_set=bool(cfg.get("subagent_fallback_api_key", "")),
                     settings_fallback_model=str(settings.get("subagent_fallback_model", "") or ""),
                     settings_fallback_base_url=str(settings.get("subagent_fallback_base_url", "") or ""),
                     **_request_fields(request_id))

    def _seeing_command(self, cmd: dict, request_id: str) -> None:
        """Settings -> Models -> "A model that can see": the choice every chat starts from, and the models that can see
        on the user's connections (a search, off the wire's thread: a saved provider's route is the editor's to give)."""
        from . import seeing, vision
        if cmd.get("op") == "set":
            record = seeing.clean_choice({"choice": cmd.get("choice"), "model": cmd.get("model"),
                                          "connection": cmd.get("connection"), "at": time.time()})
            if record is None:
                self.em.emit("command_rejected", command="seeing", reason="invalid_config_value",
                             message="Choose Ask when needed, a model that can see, or Work without seeing.",
                             **_request_fields(request_id))
                return
            try:
                from .config import Config
                Config(project_root=self.config.project_root).set(seeing.KEY, record)
            except Exception:                   # noqa: BLE001 -- its text could hold what was being saved
                self.em.emit("command_rejected", command="seeing", reason="defaults_save_failed",
                             message="DGC could not save how chats see.", **_request_fields(request_id))
                return
            self.config.data[seeing.KEY] = record
            self.em.emit("seeing", choice=record, models=[], **_request_fields(request_id))
            return

        def search():
            try:
                model = str(getattr(self.agent.client, "model", "") or self.config.model or "")
                found = seeing.every(vision.connections(self.agent), "main", model)
                models = [{"model": f.model, "connection": f.connection.record(), "tools": f.tools is not False}
                          for f in found]
                self.em.emit("seeing", choice=seeing.settings_choice(self.config) or {"choice": "ask"}, models=models,
                             **_request_fields(request_id))
            except Exception as exc:            # noqa: BLE001 -- said to the page, never raised past it
                self.em.emit("seeing", choice=seeing.settings_choice(self.config) or {"choice": "ask"}, models=[],
                             error=f"DGC couldn't search your connections ({type(exc).__name__})",
                             **_request_fields(request_id))
        threading.Thread(target=search, daemon=True, name="dgc-seeing-list").start()

    def _seeing_switch(self, found) -> bool:
        """The card's "Switch to <model>" for a picture this session's model can't see: the session moves to the model
        that can, on its own connection, exactly as the editor's model menu moves it (set_model for this session)."""
        conn = found.connection
        cmd = {"type": "set_model", "scope": "session", "model": found.model}
        if conn.key != "main":
            if not conn.ready():
                return False
            mode = conn.api_mode if conn.api_mode in ("auto", "ollama", "anthropic", "chat_completions", "responses") \
                else "auto"
            cmd.update(base_url=conn.base_url, api_key=conn.api_key, api_mode=mode)
        self.dispatch(cmd)
        return str(self.config.model or "") == found.model

    def _save_model_provider(self, cmd: dict, request_id: str) -> None:
        """Keep one provider saved in Settings for the Pips set to it, or forget it (``remove``). A fresh Config owns it,
        as with set_model_defaults: the running chat's route stays untouched. The answer never carries the key."""
        from .config import Config
        from .sessions import _clean_native_route
        provider_id = cmd.get("id")
        remove = cmd.get("remove") is True
        record = None
        if not remove:
            model = cmd.get("model")
            if model == "" and isinstance(provider_id, str):
                # Connect again (a new key for the same provider, 17 Nov): the model the Pips' copy was saved with stays.
                # With no copy saved there is nothing to keep: a blank model is refused below, as before.
                try:
                    kept = Config(project_root=self.config.project_root).saved_provider(provider_id)
                except Exception:                   # noqa: BLE001 -- an unreadable store keeps nothing
                    kept = None
                model = kept["model"] if kept else model
            cleaned = _clean_native_route({"base_url": cmd.get("base_url"), "model": model,
                                           "api_mode": cmd.get("api_mode"), "thinking": "off"})
            name, key = cmd.get("name"), cmd.get("api_key", "")
            if (cleaned is None or not cleaned.get("model") or not isinstance(name, str) or not 1 <= len(name) <= 64
                    or not isinstance(key, str) or len(key) > 16384 or any(ord(char) < 32 for char in key)):
                self.em.emit("command_rejected", command="save_model_provider", reason="invalid_config_value",
                             message="Choose a valid provider name, URL, model and single-line key.",
                             **_request_fields(request_id))
                return
            record = {"name": name, "base_url": cleaned["base_url"], "api_mode": cleaned["api_mode"],
                      "model": cleaned["model"], "api_key": key}
        try:
            Config(project_root=self.config.project_root).set_saved_provider(provider_id, record)
        except ValueError:
            self.em.emit("command_rejected", command="save_model_provider", reason="invalid_config_value",
                         message="Choose a provider saved in Settings.", **_request_fields(request_id))
            return
        except Exception:                       # noqa: BLE001 -- its text could hold what was being saved
            self.em.emit("command_rejected", command="save_model_provider", reason="defaults_save_failed",
                         message="DGC could not save this provider for your Pips.", **_request_fields(request_id))
            return
        self.em.emit("model_provider_saved", id=provider_id, removed=remove, **_request_fields(request_id))

    def _emit_hook_catalog(self, request_id: str) -> None:
        catalog = hook_catalog(self.config)
        self.em.emit("hook_catalog", request_id=request_id, **catalog)

    def _generate_handoff(self, request_id: str, save: bool):
        self.em.emit("handoff_started", request_id=request_id)
        try:
            markdown = self.agent.generate_handoff(save=save)
            error = str(getattr(self.agent, "_last_handoff_error", "") or "")[:500]
        except Exception as exc:
            error = f"handoff generation failed ({type(exc).__name__})"
            markdown = f"# Handoff\n\n({error})"
        path = None
        if error:
            status = "cancelled" if self.agent.cancelled.is_set() else "error"
        else:
            status = "completed"
            if save:
                saved = getattr(self.agent, "_last_handoff_path", None)
                if saved is None:
                    status = "error"
                    error = str(getattr(self.agent, "_last_handoff_error", "")
                                or "could not save the handoff")[:500]
                else:
                    try:
                        path = str(saved.relative_to(self.config.project_root))
                    except ValueError:
                        status = "error"
                        error = "the saved handoff escaped the project boundary"
                        path = None
        def terminal():
            self.em.emit("handoff", request_id=request_id, status=status,
                         markdown=str(markdown)[:64_000], path=path, error=error or None)
            self._emit_context()
        return terminal

    def _dispatch_guard(self):
        """One command at a time: Pips controls run on their own worker thread and take this lock
        for the moments they change shared state. Created on first use, like the turn-state lock,
        so a partially built Backend still works."""
        return self.__dict__.setdefault("_dispatch_lock", threading.RLock())

    def _workspace_identity_meta(self) -> dict:
        """This chat's private workspace identity for the handshake, once Pips are on."""
        from .workspace_registry import in_use
        if self.config.get("pips_enabled", False) is not True or not in_use():
            return {}
        session_file = getattr(self.agent, "session_file", None)
        stem = session_file.stem if session_file else ""
        if not stem:
            return {}
        root = getattr(self.agent, "session_root", None)
        if not isinstance(root, (str, Path)):
            root = self.config.project_root
        try:
            from .workspace_registry import WorkspaceRegistry
            with WorkspaceRegistry() as registry:
                fields = registry.associate_session(stem, root)
            # Revalidate against the private binding after directory repairs.
            # A recreated old path must not inherit a cached workspace identity.
            return dict(fields)
        except (OSError, ValueError, sqlite3.Error):
            # A registry problem must not break the chat. Pips controls report their own
            # structured failure; never invent a workspace ID or substitute a filesystem path.
            return {}

    def close(self, grace_s: float = 0.0, *, process: bool = True) -> str:
        try:
            from .mods import bridge as mod_bridge
            mod_bridge.stop(self.agent)             # this chat's mods end with it
        except Exception:
            pass
        listener = self.__dict__.get("_router_listener")
        if listener is not None:                    # this chat no longer hears router_changed
            try:
                from . import router as router_mod
                router_mod.ROUTER.unlisten(listener)
            except Exception:
                pass
        watching = self.__dict__.get("_router_watch_stop")
        if watching is not None:
            watching.set()
        try:
            stop = getattr(self, "_peer_stop", None)
            if stop is not None:
                stop.set()
            clock_stop = self.__dict__.get("_cache_clock_stop")
            if clock_stop is not None:
                clock_stop.set()                # the prompt cache's Ollama watcher
            if process:     # one chat of a Host leaves the process's note to the Host
                from . import peers as _peers
                _peers.withdraw(_peers.note_dir(self))   # a clean exit leaves no note; a crash leaves one to expire
        except Exception:
            pass
        """Stop foreground work and release pending controller decisions on backend exit.

        A turn in flight is given `grace_s` to reach its next safe boundary before it is cancelled
        outright: the tool that is running finishes, its result is appended, the session is
        persisted, and the turn ends itself. Losing a pipe then costs seconds of work instead of
        the whole turn — which is what it cost when the only shutdown we had was an immediate
        cancel. The wait is bounded because the next backend is already starting and must not find
        this session held. Returns a short word for the log: idle, landed, or cancelled.
        """
        self._stop_pip_report_watch()
        self._stop_memory_reviews()
        # A tab can close while the host and its other chats keep running. Pending
        # local controls belong to this tab; never apply them after it has gone.
        with self.__dict__.setdefault("_pips_command_lock", threading.Lock()):
            self._pips_closing = True
            abandoned = self.__dict__.get("_pips_commands", [])
            self._pips_commands = []
        for command in abandoned:
            self._pips_failure(command, "chat_closed", "This chat closed before its Pip control could run.")
        # Its background shells are killed below, and their ends are news to nobody now: a closed
        # chat publishes no more task lists.
        self._background_shells_on = False
        for name in ("_desktop_streams", "_dgc_browser_screens"):
            streams = self.__dict__.get(name)
            if streams is not None:
                streams.close_all()
        inspection = getattr(self, "_editor_inspection", None)
        if inspection is not None:
            inspection.close()
        self.agent.stopping = True              # the process is going down, nobody pressed stop
        stop_detached = getattr(self.agent, "stop_detached", None)
        if callable(stop_detached):
            stop_detached()
        # Read busy BEFORE the grace decision: with grace_s == 0 (the editor asked us to stop) a
        # turn in flight was still being cancelled, and the log called it "idle" one line under its
        # own "turn running: yes".
        # A decision nobody can answer is not work in flight: with the pipe closed no approval can
        # arrive, so release them first rather than spending the whole grace window waiting.
        self.pending.cancel_all({"decision": "no", "choice": None, "action": "cancel"})
        busy = self._busy()
        outcome = "cancelled" if busy else "idle"
        if grace_s > 0 and busy:
            deadline = time.monotonic() + grace_s
            while time.monotonic() < deadline:
                if not self._busy():
                    outcome = "landed"
                    break
                time.sleep(0.1)
        with self._turn_state_lock():
            self.agent.cancelled.set()
            # A queued prompt was acknowledged as "queued", so the editor stopped holding it as a
            # draft. Dropping it silently lost the user's words; hand each one back by its id so
            # the editor can put it in the composer again. Best effort: the pipe may be gone.
            for item in self._queue:
                request_id = item[4] if len(item) > 4 else ""
                if not request_id:
                    continue
                try:
                    self.em.emit("steering_update", request_id=request_id, state="returned",
                                 message="DGC's backend stopped before this queued message ran; "
                                         "it is back in the composer.")
                except Exception:
                    break
            self._queue.clear()
            workers = [getattr(self, "_worker", None),
                       getattr(self, "_foreground_worker", None),
                       getattr(self, "_pips_control_thread", None)]
        self.pending.cancel_all({"decision": "no", "choice": None, "action": "cancel"})
        for worker in workers:
            if isinstance(worker, threading.Thread) and worker is not threading.current_thread():
                worker.join(timeout=2)
        # A detached child's worktree integration runs on its own thread, after its record ended and
        # after the turn returned, and it writes the user's files one atomic file at a time. Exiting
        # mid-apply leaves a half-applied delta. Bounded like the joins around it, and it never
        # cancels: `stop_detached()` above already signalled, so a child that has not yet taken the
        # integrate lease retains itself; this waits only for one that is past that point.
        waiter = getattr(self.agent, "wait_finalizers", None)
        self._finalizer_wait = waiter(2.0) if callable(waiter) else ""
        hub = getattr(self.agent, "monitors", None)
        if hub is not None:
            with self._turn_state_lock():
                self._wake_suppressed = getattr(self, "_wake_suppressed", 0) + 1
                self._cancel_wake_timer_locked()
            hub.shutdown("shutdown", wait=2.0)
        package_cancel = getattr(self, "_package_cancel", None)
        if package_cancel is not None:
            package_cancel.set()
        reader = getattr(self, "_package_reader", None)
        if isinstance(reader, threading.Thread) and reader is not threading.current_thread():
            reader.join(timeout=2)
        manager = getattr(self.agent, "mcp", None)
        if manager is not None:
            stop = getattr(manager, "close", None) if not process else None
            (stop if callable(stop) else manager.stop_all)()
        if not process:
            # One chat of a shared process: its background shells, Python kernel and browser were
            # killed only at process exit, so closing its tab left a dev server holding its port
            # until every chat in the window had closed.
            self.agent.close_tool_resources()
            close_notes = getattr(self.agent, "close_notes", None)
            if callable(close_notes):
                close_notes()
        return outcome

    def _editor_image_mentions(self, context, images):
        """The pixels of image files mentioned in an editor prompt's context, with a notice saying
        what was attached or skipped; None when there is nothing to do (no file mention, or a
        subscription CLI turn, which reads the path itself)."""
        if not isinstance(context, list) or not any(
                isinstance(item, dict) and item.get("type") == "file_mention" for item in context):
            return None
        config = getattr(self, "config", getattr(self.agent, "config", None))
        config_get = getattr(config, "get", None)
        if config is None or (callable(config_get) and delegated(config)):
            return None
        mentioned = editor_image_mentions(context, config.project_root, images or ())
        if mentioned.notices:
            self.em.emit("info", message="; ".join(mentioned.notices))
        return mentioned

    def _start_eta_ticker(self, turn_id: str) -> threading.Event:
        """Publish `turn_eta` while the estimate changes; a stopped event ends it before turn_end."""
        stop = threading.Event()
        state = {"label": "", "at": 0.0}

        def tick() -> None:
            while not stop.wait(1.5):
                if not self._publish_eta(turn_id, state):
                    return
        threading.Thread(target=tick, name="dgc-eta", daemon=True).start()
        return stop

    def _publish_eta(self, turn_id: str, state: dict) -> bool:
        """One tick of the ETA ticker; False once the event stream is gone.

        While a model request is silent or being retried (a stall notice is up), the estimate is
        withdrawn: its priors know nothing about a model that is not answering, and "~5–30 s left"
        beside "no reply for 45s+" was a promise nothing supported. An empty label clears it; the
        next real estimate after the model answers is published again.
        """
        try:
            snapshot = self.agent.eta_snapshot()
        except Exception:
            snapshot = None
        stalled = bool(getattr(getattr(self, "ui", None), "_model_waits", None))
        if stalled:
            if not state["label"]:
                return True
            label = ""
        elif snapshot is None or not snapshot.visible:
            return True
        else:
            label = snapshot.label
        now = time.monotonic()
        if label and label == state["label"] and now - state["at"] < 15.0:
            return True
        state["label"], state["at"] = label, now
        number = lambda name, digits: round(float(getattr(snapshot, name, 0) or 0), digits)
        try:
            self.em.emit("turn_eta", turn_id=turn_id,
                         elapsed_seconds=number("elapsed", 1),
                         remaining_low_seconds=number("low", 1),
                         remaining_high_seconds=number("high", 1),
                         confidence=number("confidence", 3),
                         label=label, tasks_done=int(getattr(snapshot, "tasks_done", 0) or 0),
                         tasks_total=int(getattr(snapshot, "tasks_total", 0) or 0))
        except Exception:
            return False
        return True

    def _emit_known_context(self) -> None:
        """The meter for a page that knows nothing yet, or nothing at all: counted while a running turn changes a
        message, a false 0% would be worse than saying nothing."""
        try:
            self.agent.estimate_tokens()
        except Exception:
            return
        self._emit_context()

    def _emit_context(self, request_id: str | None = None) -> None:
        try:
            used = self.agent.estimate_tokens()
        except Exception:
            used = 0
        totals = getattr(self.agent, "usage_totals", {})
        size = self._context_window_size()
        try:
            threshold = float(self.config.get("compact_threshold", 0.85))
        except (AttributeError, TypeError, ValueError):
            threshold = 0.85
        if not math.isfinite(threshold) or threshold <= 0:
            threshold = 0.85
        self.em.emit("context", used=used, size=size,
                     compact_threshold=threshold, compact_at=max(0, int(size * threshold)),
                     input_tokens=int(totals.get("input_tokens", 0)),
                     output_tokens=int(totals.get("output_tokens", 0)),
                     cached_input_tokens=int(totals.get("cached_input_tokens", 0)),
                     reasoning_tokens=int(totals.get("reasoning_tokens", 0)),
                     requests=int(totals.get("requests", 0)), **_request_fields(request_id))
        if getattr(self, "_server_window_wanted", False):
            self._emit_server_window()           # another model, or the server's own word just arrived

    def _server_window_state(self) -> dict:
        """The window the server was started with, for the editor (cached: never a network wait)."""
        config_get = getattr(self.config, "get", None)
        engine = str(config_get("subscription_engine", "") or "").strip() if callable(config_get) else ""
        client = getattr(getattr(self, "agent", None), "client", None)
        reader = getattr(client, "server_window", None)
        try:
            served = reader() if callable(reader) and not engine else {}
        except Exception:                    # noqa: BLE001 -- the meter keeps DGC's own window
            served = {}
        state = {"model": str(getattr(self.config, "model", "") or ""),
                 "window": int(served.get("window") or 0) if isinstance(served, dict) else 0}
        if state["window"]:
            if served.get("server"):
                state["server"] = str(served["server"])[:32]
            if served.get("trained"):
                state["trained"] = int(served["trained"])
        return state

    def _emit_server_window(self, request_id: str | None = None, *, force: bool = False) -> None:
        """Tell an editor that asked (server_window) the window the server set, when it changed."""
        state = self._server_window_state()
        if not force and state == getattr(self, "_server_window_sent", None):
            return
        self._server_window_sent = state
        try:
            self.em.emit("server_window", **state, **_request_fields(request_id))
        except Exception:                    # noqa: BLE001 -- a hint never costs a chat
            pass

    def _emit_artifacts(self, request_id: str | None = None) -> None:
        from . import artifacts
        self.em.emit("artifacts", items=[{"id": a.id, "name": a.name, "url": a.url,
                                          "rel": a.rel, "uptime": a.uptime}
                                         for a in artifacts.registry()],
                     **_request_fields(request_id))

    def _emit_retained_tasks(self, request_id: str | None = None) -> None:
        tasks, errors = self.agent.retained_tasks()
        self.em.emit("retained_tasks", items=[task.as_dict() for task in tasks[:100]],
                     errors=errors, total=len(tasks), **_request_fields(request_id))

    _config_fields: frozenset = frozenset()     # opt-in config fields this client asked for

    # ---- Settings: the models at a host as it is typed (list_models_at) -----------------------------
    # Each role's saved key and the config keys of its route. A sub-agent or the fallback with no key of its own
    # sends the main key only to the main host (Agent._route_api_key); every other host gets none.
    _MODELS_AT_ROUTES = {"main": ("api_key", "base_url", "api_mode"),
                         "subagent": ("subagent_api_key", "subagent_base_url", "subagent_api_mode"),
                         "fallback": ("fallback_api_key", "fallback_base_url", "fallback_api_mode"),
                         "subagent_fallback": ("subagent_fallback_api_key", "subagent_fallback_base_url",
                                               "subagent_fallback_api_mode")}

    def _host_at(self, cmd: dict, role: str, *, blank_is_main: bool = False):
        """The address, key and API a Settings box or the model picker names (list_models_at, model_window_at), or
        a few words on what is wrong with it: ((url, key, mode), "") or (None, error). A key typed beside the address
        goes to it; otherwise only a saved key bound to it (a sub-agent's or fallback's with no host of its own goes to
        the main host only). `blank_is_main`: an empty address is the main host for the main role too (the picker's
        own session model), where Settings' main box must name one."""
        typed_url = str(cmd.get("base_url") or "").strip()
        typed_key = str(cmd.get("api_key") or "").strip()
        if len(typed_url) > 4096 or len(typed_key) > 16_384:
            return None, "the host URL or key is too long"
        secret, endpoint, mode_key = self._MODELS_AT_ROUTES[role]
        config = self.config
        main_url = str(config.get("base_url", "") or "").strip()
        url = typed_url or ("" if role == "main" and not blank_is_main else main_url)
        try:
            parts = urllib.parse.urlsplit(url)
            valid = parts.scheme in ("http", "https") and bool(parts.hostname)
            _ = parts.port
        except ValueError:
            valid = False
        if not valid:
            return None, "enter a host URL that starts with http:// or https://"
        if parts.username or parts.password:
            return None, "take the user name and password out of the host URL"
        from .config import bound_provider_key
        # A key typed beside the host goes to that host, as the user asked. Otherwise only a saved key bound to it.
        asked = typed_url or (main_url if role == "main" and blank_is_main else "")
        key = typed_key or bound_provider_key(config, secret, asked)
        if not key and role != "main":
            key = bound_provider_key(config, "api_key", url)
        mode = str(cmd.get("api_mode") or "").strip().lower()
        if not mode:
            same_host = url.rstrip("/").lower() == main_url.rstrip("/").lower()
            mode = str(config.get("api_mode", "auto") or "auto") if role == "main" or same_host else "auto"
        return (url, key, mode), ""

    def _model_window_at(self, cmd: dict) -> None:
        """The model picker's Sub-agents page: the most tokens a model at a connection takes (model_window), so it
        offers only the sizes that model takes; 0 when nothing says. Asked off the command thread (a host can take
        seconds); the reply never holds the URL, a key or what the host said."""
        request_id = str(cmd.get("request_id") or "")
        role = str(cmd.get("role") or "")
        model = str(cmd.get("model") or "").strip()
        if not 1 <= len(request_id) <= 128:
            self.em.emit("command_rejected", command="model_window_at", reason="invalid_request_id",
                         message="request_id must contain 1-128 characters")
            return

        def answer(window=0, error=""):
            self.em.emit("model_window", request_id=request_id, role=role, model=model[:512], window=int(window or 0),
                         **({"error": error} if error else {}))

        if not model or len(model) > 512:
            answer(error="name a model")
            return
        found, error = self._host_at(cmd, role, blank_is_main=True)
        if error:
            answer(error=error)
            return
        url, key, mode = found

        def ask() -> None:
            from .llm import LLMClient
            try:
                client = LLMClient(url, key, model, read_timeout=10, api_mode=mode)
                client.prepare_model(server_window=True)
                window = int(client.window_limit() or 0)
            except Exception as exc:            # noqa: BLE001 -- a few words, never the host's own
                answer(error=_models_at_reason(exc, bool(key)))
                return
            answer(window=max(0, window))
        threading.Thread(target=ask, daemon=True, name="dgc-model-window").start()

    def _list_models_at(self, cmd: dict) -> None:
        """One Model box's list: the models at its card's host, before anything is saved. One request per role runs
        at a time; a newer one for the same role replaces one still waiting (answered as replaced), so typing a host
        never piles up requests. The reply never holds the URL, a key or what the host said."""
        request_id = str(cmd.get("request_id") or "")
        role = str(cmd.get("role") or "")
        if not 1 <= len(request_id) <= 128:
            self.em.emit("command_rejected", command="list_models_at", reason="invalid_request_id",
                         message="request_id must contain 1-128 characters")
            return

        def answer(ids=(), api_mode="", error=""):
            self.em.emit("models_at", request_id=request_id, role=role, ids=list(ids),
                         **({"api_mode": api_mode} if api_mode else {}), **({"error": error} if error else {}))

        found, error = self._host_at(cmd, role)
        if error:
            answer(error=error)
            return
        url, key, mode = found
        job = (request_id, role, url, key, mode, answer)
        lock = self.__dict__.setdefault("_models_at_lock", threading.Lock())
        with lock:
            slot = self.__dict__.setdefault("_models_at_slots", {}).setdefault(role, {"busy": False, "next": None})
            if slot["busy"]:
                replaced, slot["next"] = slot["next"], job
                if replaced is not None:
                    replaced[-1](error="a newer request replaced this one")
                return
            slot["busy"] = True
        threading.Thread(target=self._models_at_worker, args=(role, job), daemon=True,
                         name="dgc-models-at").start()

    def _models_at_worker(self, role: str, job) -> None:
        while job is not None:
            try:
                self._models_at_answer(*job)
            finally:
                with self._models_at_lock:
                    slot = self._models_at_slots[role]
                    job, slot["next"] = slot["next"], None
                    if job is None:
                        slot["busy"] = False

    def _models_at_answer(self, request_id, role, url, key, mode, answer) -> None:
        from .llm import LLMClient
        secrets = [*secret_values(self.config), *([key] if key else [])]
        from . import model_watch
        if model_watch.is_hosted_ollama(url) and not key:
            # ollama.com lists to anyone, but answers nothing without a key: said before anything is sent.
            answer(error="it needs an API key (HTTP 401)")
            return
        try:
            client = LLMClient(url, key, "", read_timeout=10, api_mode=mode)
            if model_watch.is_hosted_ollama(url):
                client.check_hosted_ollama_key()    # its list answers anyone: the key is checked on its own
            listed = client.list_models(redirects=False)
        except Exception as exc:                # noqa: BLE001 -- said in a few words, never the host's own
            answer(error=_models_at_reason(exc, bool(key)))
            return
        ids = []
        families = getattr(client, "_listed_ollama_families", {}) if client.api_mode == "ollama" else {}
        from .redaction import catalog_secrets
        secrets = catalog_secrets(secrets, listed[:4096] if isinstance(listed, list) else [], keep=(key,))   # (its own names)
        for item in listed[:4096] if isinstance(listed, list) else []:
            if isinstance(item, str) and item and item != "?":
                family = families.get(item, "") if isinstance(families, dict) else ""
                if embedding_only(item, family):
                    continue
                shown = redact_value(item, secrets)[:512]
                if shown == item and shown not in ids:
                    ids.append(shown)
        answer(ids=ids, api_mode=str(getattr(client, "api_mode", "") or ""))

    def _emit_cache_settings(self, request_id: str | None = None) -> None:
        """Settings -> Models: the prompt-cache lifetime and Ollama's keep-loaded time (cache_settings)."""
        from .llm import normalize_prompt_cache_ttl
        c = self.config
        self.em.emit("cache_settings", prompt_cache=c.get("prompt_cache", True) is not False,
                     prompt_cache_ttl=normalize_prompt_cache_ttl(c.get("prompt_cache_ttl", "5m")),
                     ollama_keep_alive=str(c.get("ollama_keep_alive", "30m") or "")[:32],
                     **_request_fields(request_id))

    def _emit_model_wait_settings(self, request_id: str | None = None) -> None:
        """Settings -> Models -> Advanced: Wait for the first word, Wait between words (model_wait_settings)."""
        from .model_watch import bounded_seconds, is_auto
        c = self.config
        first = c.get("model_first_token_timeout_s", "auto")
        shown = "auto" if is_auto(first) else str(int(round(bounded_seconds(first, 300.0))))
        self.em.emit("model_wait_settings", first_token=shown,
                     between_words_s=int(round(bounded_seconds(c.get("model_idle_timeout_s", 300), 300.0))),
                     **_request_fields(request_id))

    def _config_opt_in_dev(self) -> dict:
        """Dev Mode's switch and limits for a client that asked (Settings → Dev Mode), as DGC holds them."""
        out = {}
        c = getattr(self, "config", None)
        get = getattr(c, "get", None)
        if not callable(get):
            return out
        if "dev_mode" in self._config_fields:
            out["dev_mode"] = get("dev_mode", False) is True
        if "dev_limits" in self._config_fields:
            from .dev_mode import clean_limits
            out["dev_limits"] = clean_limits(get("dev_limits", {}) or {})[0]
        if "dev_mode_tools" in self._config_fields:
            out["dev_mode_tools"] = get("dev_mode_tools", False) is True
        return out

    def _emit_config(self, request_id: str | None = None) -> None:
        c = self.config
        if getattr(self, "_cache_settings_wanted", False):
            self._emit_cache_settings(request_id)
        if getattr(self, "_model_wait_settings_wanted", False):
            self._emit_model_wait_settings(request_id)
        if getattr(self, "_pips_settings_wanted", False):
            self.em.emit("pips_settings", model=str(c.get("pips_model", "") or "")[:256], **_request_fields(request_id))
        if getattr(self, "_subagent_settings_wanted", False):
            # Settings -> Models -> Sub-agents -> Thinking, in an event of its own (never a new field on `config`).
            level = str(c.get("subagent_thinking", "") or "")
            self.em.emit("subagent_settings", thinking=level if level in ("off", "low", "medium", "high", "xhigh") else "",
                         **_request_fields(request_id))
        extra = {}
        for key, fallback in (("chatdgc_about", ""), ("chatdgc_style", ""), ("chatdgc_personality", "default")):
            if key in self._config_fields:
                extra[key] = str(c.get(key, fallback) or fallback)
        if "chatdgc_window" in self._config_fields:
            from .chatdgc.window import preset_for
            extra["chatdgc_window"] = preset_for(c)        # unchosen: Work's window, as the editor's meter shows it
        if "memory" in self._config_fields:
            extra["memory"] = c.get("memory", True) is not False
        if "artifact_bind" in self._config_fields:
            extra["artifact_bind"] = "lan" if str(c.get("artifact_bind", "localhost")).lower() == "lan" else "localhost"
        if "artifact_hostname" in self._config_fields:
            extra["artifact_hostname"] = str(c.get("artifact_hostname", "") or "")[:253]
        if "chatdgc_web" in self._config_fields:
            extra["chatdgc_web"] = c.get("chatdgc_web", True) is not False
        if "chatdgc_followups" in self._config_fields:
            extra["chatdgc_followups"] = c.get("chatdgc_followups", True) is not False
        if "search_url" in self._config_fields:
            extra["search_url"] = str(c.get("search_url", "") or "")
        if "search_api_key_set" in self._config_fields:
            # Whether the SELECTED provider has its own key (ready.capabilities.search_keys says it of each).
            extra["search_api_key_set"] = bool(search_settings(c)[1])
        if "subagent_context_size" in self._config_fields:
            try:
                extra["subagent_context_size"] = max(0, int(c.get("subagent_context_size", 0) or 0))
            except (TypeError, ValueError):
                extra["subagent_context_size"] = 0
        if "turn_token_budget" in self._config_fields:
            try:
                extra["turn_token_budget"] = max(0, int(c.get("turn_token_budget", 0) or 0))
            except (TypeError, ValueError):
                extra["turn_token_budget"] = 0
        extra.update(self._config_opt_in_dev())
        if "fallback_engine" in self._config_fields:
            engine = str(c.get("fallback_engine", "") or "")
            extra["fallback_engine"] = engine if engine in ("claude", "codex") else ""
        for field in ("subagent_fallback_model", "subagent_fallback_base_url", "subagent_fallback_api_mode"):
            if field in self._config_fields:
                extra[field] = str(c.get(field, "") or "")
        if "subagent_fallback_api_key_set" in self._config_fields:
            extra["subagent_fallback_api_key_set"] = bool(c.get("subagent_fallback_api_key", ""))
        from . import subscriptions as _subs
        self.em.emit("config", model=c.model, mode=self.agent.mode,
                     subscription_engine=str(c.get("subscription_engine", "")),
                     subscription_model=str(c.get("subscription_model", "")),
                     subscription_effort=str(c.get("subscription_effort", "")),
                     subscription_engines=_subs.status(),
                     think=c.get("thinking", "off"), base_url=c.base_url,
                     api_mode=c.get("api_mode", "auto"),
                     provider_state=c.get("provider_state", "stateless"),
                     prompt_cache=bool(c.get("prompt_cache", True)),
                     capability_cache_ttl_s=int(c.get("capability_cache_ttl_s", 300)),
                     provider_capabilities=(self.agent.client.capability_snapshot()
                                            if hasattr(getattr(self.agent, "client", None),
                                                       "capability_snapshot") else {}),
                     project_root=str(c.project_root), search=c.get("search_provider"),
                     subagent_model=c.get("subagent_model", ""),
                     subagent_base_url=c.get("subagent_base_url", ""),
                     subagent_api_mode=c.get("subagent_api_mode", ""),
                     subagent_api_key_set=bool(c.get("subagent_api_key", "")),
                     fallback_model=c.get("fallback_model", ""),
                     fallback_base_url=c.get("fallback_base_url", ""),
                     fallback_api_key_set=bool(c.get("fallback_api_key", "")),
                     fallback_api_mode=c.get("fallback_api_mode", ""),
                     context_size=c.get("context_size", 32768), **extra,
                     sandbox=bool(c.get("sandbox", False)),
                     sandbox_network=bool(c.get("sandbox_network", False)),
                     show_reasoning=bool(c.get("show_reasoning", True)),
                     thinking_inline=c.get("thinking_inline", True) is not False,
                     thinking_inline_max_chars=reasoning_mod.clamp_max_chars(
                         c.get("thinking_inline_max_chars", reasoning_mod.INLINE_MAX_CHARS_DEFAULT)),
                     preserve_thinking=bool(c.get("preserve_thinking", False)),
                     ultra_mode=bool(c.get("ultra_mode", False)),
                     code_action=bool(c.get("code_action", False)),
                     suggest=bool(c.get("suggest", True)),
                     plan_artifact=bool(c.get("plan_artifact", True)),
                     artifact_autostart=bool(c.get("artifact_autostart", True)),
                     artifact_in_plan=bool(c.get("artifact_in_plan", False)),
                     tool_profile=str(c.get("tool_profile", "standard")),
                     max_parallel_tasks=int(c.get("max_parallel_tasks", 4)),
                     monitor_wake=bool(c.get("monitor_wake", True)),
                     goal=self._goal_snapshot(),
                     **_request_fields(request_id))

    def _goal_elapsed_seconds(self) -> int:
        clock = getattr(self.agent, "goal_elapsed_seconds", None)
        if not callable(clock):
            return 0
        try:
            return max(0, int(clock()))
        except (TypeError, ValueError, OverflowError):
            return 0

    def _emit_mode_if_changed(self, before: str) -> None:
        """A reopened chat comes back in its own mode, and a new chat after it goes back to the
        mode the reopened one replaced. Say so, or the picker shows the old one."""
        if getattr(self.agent, "mode", "") != before:
            self.em.emit("mode_changed", mode=self.agent.mode,
                         workspace_trusted=self.workspace_trusted)

    def _emit_goal(self, request_id: str | None = None) -> None:
        self.em.emit("goal_changed", goal=getattr(self.agent, "goal", ""),
                     status=getattr(self.agent, "goal_status", "none"),
                     elapsed_seconds=self._goal_elapsed_seconds(),
                     details=self._goal_snapshot(),
                     **_request_fields(request_id))

    def _goal_snapshot(self) -> dict:
        snapshot = getattr(self.agent, "goal_snapshot", None)
        return snapshot() if callable(snapshot) else {
            "text": getattr(self.agent, "goal", ""), "status": getattr(self.agent, "goal_status", "none"),
            "elapsed_seconds": self._goal_elapsed_seconds()}

    # ---- the prompt cache's clock (dgc/cache_clock.py) -------------------------------------------
    def _publish_cache_clock(self, record=None, *, resumed: bool = False, current: bool = False) -> None:
        """Tell the editor how long this chat's prompt cache lasts, as far as the provider says.

        Anthropic's state is computed here from the reply's own report; a local Ollama is asked
        (/api/ps, off this thread) when it will unload the model, and asked again while that clock
        runs, so a model unloaded early, or kept longer by another request, is seen. ``current``
        publishes the record the agent holds now (a repaint, a resume).
        """
        from . import cache_clock
        agent = getattr(self, "agent", None)
        if current:
            getter = getattr(agent, "prompt_cache_record", None)
            record = getter() if callable(getter) else None
        record = cache_clock.clean(record)
        # A record about another model than the one this chat now sends to says nothing about it, and
        # a subscription CLI's cache is that CLI's own.
        config_get = getattr(self.config, "get", None)
        engine = str(config_get("subscription_engine", "") or "").strip() if callable(config_get) else ""
        if record and (engine or str(record.get("model") or "") != str(getattr(self.config, "model", "") or "")):
            record = None
        # With the cache markers off, Anthropic caches nothing new: the clock it ran on has nothing to time.
        if (record and record.get("source") == "anthropic" and callable(config_get)
                and config_get("prompt_cache", True) is False):
            record = None
        with self._cache_clock_lock():
            self._cache_clock_generation = getattr(self, "_cache_clock_generation", 0) + 1
            generation = self._cache_clock_generation
            self._cache_clock_current = record
        if not record or record.get("source") != "ollama" or record.get("compacted_ms"):
            self._emit_cache_clock(cache_clock.wire_state(record), resumed=resumed)
            return

        def watch() -> None:
            # One watcher per record: a newer record (a later reply) ends this one.
            last = None
            first = True
            while True:
                listed = cache_clock.ollama_listed(record["endpoint"], record["model"])
                state = cache_clock.wire_state(record, listed=listed)
                with self._cache_clock_lock():
                    if generation != self._cache_clock_generation:
                        return
                if state != last:
                    self._emit_cache_clock(state, resumed=resumed and first)
                    last = state
                first = False
                if state.get("state") != "warm":
                    return
                # Look again a little after it should unload, and at least once a minute, so an early
                # unload (another model loaded, `ollama stop`) or a later one (another request) shows.
                expires = state.get("expires_ms")
                wait = 60.0 if not expires else max(2.0, min(60.0, (expires - time.time() * 1000) / 1000 + 2))
                stop = getattr(self, "_cache_clock_stop", None)
                if stop is None:
                    stop = self._cache_clock_stop = threading.Event()
                if stop.wait(wait):
                    return
        threading.Thread(target=watch, name="dgc-cache-clock", daemon=True).start()

    def _cache_clock_lock(self):
        lock = self.__dict__.get("_cache_clock_mutex")
        if lock is None:
            lock = self.__dict__.setdefault("_cache_clock_mutex", threading.Lock())
        return lock

    def _emit_cache_clock(self, state: dict, *, resumed: bool = False) -> None:
        fields = {key: value for key, value in state.items()
                  if key in ("state", "source", "anchor_ms", "expires_ms", "ttl_s", "reason", "tokens")}
        session = getattr(getattr(self, "agent", None), "session_file", None)
        if session is not None:
            fields["session_id"] = Path(session).stem
        if resumed:
            fields["resumed"] = True
        try:
            self.em.emit("cache_clock", **fields)
        except Exception:                    # noqa: BLE001 -- a clock never costs a chat
            pass

    def _emit_history(self, request_id: str | None = None) -> None:
        """Replay the transcript together with the checklist that belongs to it.

        Every path that repopulates a panel -- resume, reload, rewind -- comes through here, so
        the list the editor shows is the one the completion gate enforces. A snapshot without it
        left the panel blank while the backend still reminded the model about the items.
        """
        todos = getattr(self.agent, "todos", None) or []
        # A snapshot taken while a turn runs (a reloaded panel) leaves that turn open, and the
        # decisions it is waiting on are announced again right after it. Held under the turn-state
        # lock, which the worker takes to publish turn_end: the turn either ends before this snapshot
        # (and the snapshot closes it) or after the re-announced requests, never in between.
        with self._turn_state_lock(), getattr(self.em, "history_lock", nullcontext()):
            live = getattr(self, "_live_turn", None) if getattr(self, "_running_turn_kind", "") else None
            shown_calls = getattr(getattr(self, "ui", None), "shown_calls", None)
            if isinstance(live, dict) and callable(shown_calls):
                live = {**live, "shown": shown_calls(str(live.get("id") or ""))}
            items = self._history(live_turn=live)
            include_live = getattr(self.em, "include_live", None)
            complete = False
            if callable(include_live):
                items, complete = include_live(items, live)
            self.em.emit("history", items=items, complete=complete,
                         todos=redact_value(list(todos), secret_values(self.config)),
                         **_request_fields(request_id))
            reannounce = getattr(getattr(self, "ui", None), "reannounce_open_requests", None)
            if callable(reannounce):
                reannounce()
        # A chat that was just opened (or reloaded) hears about the Pip reports it missed.
        self._kick_pip_reports()

    def _emit_outline(self, request_id: str) -> None:
        """Every prompt of this session (`outline`), however little of it the panel has drawn: the ones
        compaction archived, then each one the transcript opens a turn with, under the turn ids the
        history snapshot gives them. The editor's prompt rail reads it (ready.capabilities.outline)."""
        with self._turn_state_lock():
            live = getattr(self, "_live_turn", None) if getattr(self, "_running_turn_kind", "") else None
            items = self._history(live_turn=live if isinstance(live, dict) else None, bounded=False)
        session = getattr(self.agent, "session_file", None)
        root = getattr(self.config, "project_root", None)
        archived = sessions_mod.load_recall(session, root) if session and root else []
        self.em.emit("outline", request_id=request_id, session_id=Path(session).stem if session else "",
                     prompts=outline_prompts(items, archived))

    def _history(self, live_turn: dict | None = None, *, bounded: bool = True) -> list:
        """A replayable event log of the current conversation (for resuming in a UI).

        Restored history used to be a flat message projection with its own idea of what an answer
        was (``commentary = bool(tool_calls)``), which disagreed with the live path and rendered
        tool work as prose. This emits the SAME events a live turn emits, so the panel drives the
        same builders and a restored turn is a turn: one block, real tool cards, real diffs, and
        one designated answer. Turns are derived, not persisted -- a turn opens at every message
        the user actually sent and at every resume marker, which is exactly what the scaffolding
        filter below already identifies, so no session file has to change.

        ``live_turn`` (``{"id", "anchor"}``, set only while a turn runs) names the running turn and
        the last message saved before it. The replayed turn that opened after that message is still
        running: it gets no ``turn_end`` (the live one arrives later) and carries the live turn id.

        ``bounded`` False leaves out the cut to what one payload carries: the whole conversation,
        for a reader that keeps only a little of each item (the prompt outline, `get_outline`).
        """
        # 0.40 lanes keep their per-call replay state behind these hooks (see the marked sections at
        # the end of this class); each one is a no-op until its lane lands.
        self._history_begin_images()
        self._history_begin_reasoning()
        prompt_image_refs: dict[str, tuple[str, str, int, int]] = {}
        items: list = []
        calls: dict = {}                # saved tool_call id -> the name its result belongs to
        asked: dict = {}                # saved propose_options call id -> its saved arguments
        open_ask_questions: set[str] = set()  # saved ask_user text can identify a quoted answer on replay
        turn_n = 0
        turn: dict | None = None
        # Compaction rewrites the transcript as a user message carrying the summary followed by an
        # assistant message accepting it. That is how the model is given its own history back, but
        # it is not something the user said or the agent answered, and showing it as two chat
        # bubbles made a resumed goal look like it had restarted the conversation. Collapse the
        # pair into one marker the panel can show quietly, with the summary behind it.
        from .agent import _COMPACT_ACK, _COMPACT_PREFIX
        from .goals import RESUME_PROMPT
        from .workflows import display_prompt
        from .pip_report_delivery import history_items as pip_report_items
        # Home dismissals and chat card dismissals share per-run news. Keep saved
        # transcript records for audit, but omit cards already dismissed elsewhere.
        pip_news_until: dict[str, str] = {}
        pip_news_run_seen: set[str] = set()
        if getattr(self, "_pip_reports_on", False):
            try:
                from .workspace_registry import RegistryError, WorkspaceRegistry
                with WorkspaceRegistry() as registry:
                    pip_news_until = {r[0]: r[1] for r in registry.db.execute(
                        "SELECT pip_id,seen_until FROM pip_news_seen")}
                    pip_news_run_seen = {r[0] for r in registry.db.execute(
                        "SELECT run_id FROM pip_news_run_seen")}
            except (OSError, sqlite3.Error, RegistryError):
                pass
        # A client that draws finished agents' reports (watch_agent_reports) is replayed the wake turn
        # a background agent started as that turn, with its report: before that, as it always was.
        reports_on = self._agent_reports_on()
        report_secrets: tuple | None = None

        def agent_report(notice: dict, turn_id: str) -> dict:
            nonlocal report_secrets
            from .agent_reports import event_fields
            if report_secrets is None:
                report_secrets = tuple(secret_values(getattr(
                    self, "config", getattr(getattr(self, "agent", None), "config", None))))
            return {"type": "agent_report", "turn_id": turn_id, **event_fields(notice, report_secrets)}

        def close_turn() -> None:
            nonlocal turn
            if turn is None:
                return
            items.extend(self._history_turn_closing_items(turn))
            if calls:                       # tool calls still waiting for a result when the turn ended
                turn["interrupted"] = True
                # A question the backend stopped under before anyone answered (the step is saved
                # before it waits): replayed as never answered, like one a resume already repaired.
                items.extend(self._history_unanswered_questions(calls, asked))
            # The turn reason is not persisted, but two things the file does support are whether
            # the turn produced an answer and whether its work finished: a call with no result, or
            # a result that says the session was interrupted, is a turn that did not complete —
            # however confident the prose above it sounded. Reporting "Worked" over either is the
            # same class of lie as calling a shutdown the user's own stop.
            finished = bool(turn["final"]) and not turn["interrupted"]
            finished = self._history_turn_finished(turn, finished)
            # Unless the turn said how it ended (Agent._note_turn_failure): an answer written after that note means it
            # went on. A marker, so an older client ignores it; `error` isn't replayed, its side effects aren't for a reload.
            failure = turn.pop("failure", None)
            if failure and failure[1] != turn["final"]:
                failure = None
            if failure:
                finished = False
                items.append(self._history_failure_item(failure[0]))
            pause = turn.get("goal_pause")
            if pause:
                finished = False
                items.append({"type": "info", "message": pause})
            files = turn.pop("files", None)
            if files is not None:
                # What its Edited card listed, as the CLI counted it when the turn ended (saved on
                # its last message): a reopened chat shows the same files and the same counts.
                items.append({"type": "turn_files", "turn_id": turn["id"],
                              **self._history_turn_files_undoable(files)})
            if turn["written_at"] is not None:
                # When its last reply was written: the panel shows it on the answer, and with the prompt's
                # time, how long the turn worked. A marker, not an event, as a turn_start field would be.
                items.append({"role": "time", "of": "reply", "at": turn["written_at"]})
            saved_trace = turn.pop("saved_trace", None)
            if saved_trace is not None and finished:
                items.append({"role": "time", "of": "reply_trace", "at": turn["written_at"] or 0, "trace": saved_trace})
            items.append({"type": "turn_end", "turn_id": turn["id"],
                          "reason": "paused" if pause else "completed" if finished else "error" if failure else "cancelled",
                          "token_estimate": 0,
                          "final_message_id": turn["final"] if finished else None})
            items.extend(turn.pop("pip_reports", ()))
            turn = None

        def trace_mark(at, tokens=None) -> None:
            # When the next event of a saved turn happened, for its Trace replay (media/trace.js).
            # A marker beside the event, like the prompt and reply times: a field on the event would
            # be one a client of this protocol version does not know.
            if at is None:
                return
            items.append({"role": "time", "of": "trace", "at": at,
                          **({"tokens": tokens} if tokens is not None else {})})

        def open_turn(prompt: str, kind: str, attachments: list | None = None,
                      answer_question: str = "", display_mentions=None) -> None:
            nonlocal turn, turn_n
            close_turn()
            turn_n += 1
            turn = {"id": f"h{turn_n}", "n": 0, "r": 0, "final": None, "interrupted": False,
                    "at": position, "item": len(items), "written_at": None}
            started = {"type": "turn_start", "turn_id": turn["id"],
                       "prompt": prompt, "kind": kind}
            if attachments:
                started["attachments"] = attachments
            if answer_question:
                started["answer_question"] = answer_question
            if display_mentions:
                started["display_mentions"] = display_mentions
            items.append(started)

        def answered_question(text: str) -> tuple[str, str]:
            """Split only a quote of a question this session actually asked with ask_user."""
            if not text.startswith("> "):
                return "", text
            quoted, gap, answer = text.partition("\n\n")
            question = quoted[2:]
            if not gap or not answer.strip() or question not in open_ask_questions:
                return "", text
            open_ask_questions.discard(question)
            return question, answer

        def ensure_turn() -> dict:
            if turn is None:
                open_turn("", "prompt")     # saved work with no prompt above it still belongs to a turn
            return turn

        from .workflows import notice_kind
        skip_next_ack = False
        position = -1
        # Where the running turn's own messages start: after its anchor, found by identity. With no
        # anchor (an empty chat) or one compaction has since rewritten away, the open turn at the end
        # is the running one.
        live_after = -1
        if isinstance(live_turn, dict) and live_turn.get("anchor") is not None:
            anchor = live_turn["anchor"]
            live_after = next((i for i, m in enumerate(self.agent.messages) if m is anchor), -1)
        # Pip reports that arrived after a message are drawn after the turn that message belongs to
        # (once it has been read: a prompt opens its turn), never inside it -- live, a card that
        # comes while a turn runs goes under that turn's block.
        arrived: list = []
        fixes: dict | None = None
        # A turn's Edited card is saved on its last message. Given to the turn that message ended up
        # in, which is known only once the message has been read (one may open a turn).
        turn_files_mark = None

        def mark_turn_files() -> None:
            nonlocal turn_files_mark
            if turn_files_mark is not None and turn is not None:
                turn["files"] = turn_files_mark
            turn_files_mark = None

        def fixed(reports: list) -> list:
            nonlocal fixes
            if not reports:
                return reports
            def visible(item):
                report = item.get("report", {})
                if report.get("run_id") in pip_news_run_seen:
                    return False
                until = pip_news_until.get(str(report.get("pip_id") or ""))
                return not (until and str(report.get("finished_at") or "") <= until)
            reports = [item for item in reports if visible(item)]
            if not reports:
                return reports
            if fixes is None:
                fixes = self._pip_fix_latest()
            return self._with_pip_fixes(reports, fixes)

        def place_reports() -> None:
            if not arrived:
                return
            if turn is not None:
                turn.setdefault("pip_reports", []).extend(arrived)
            else:
                items.extend(arrived)
            arrived.clear()

        failed_note = None
        def note_failure() -> None:
            # The note is on the turn's last message, so that message has been read when this runs: its turn is the open one.
            nonlocal failed_note
            if failed_note is not None and turn is not None:
                turn["failure"] = (failed_note, turn["final"])
            failed_note = None

        for index, m in enumerate(self.agent.messages):
            position = index
            note_failure()
            if isinstance(m.get("_dgc_turn_failed"), dict):
                failed_note = m["_dgc_turn_failed"]
            mark_turn_files()
            # Only to a client that draws the CLI's card (watch_turn_files): the SDK, ACP and an older editor
            # get the history they always did, like agent_report's lines.
            turn_files_mark = (_history_turn_files(m.get("_dgc_turn_files"))
                               if getattr(self, "_turn_files_on", False) else None)
            # The turn's Trace as it was when it ended (Agent._settle_turn_trace): read the same after a reload.
            saved_trace = _history_turn_trace(m.get("_dgc_turn_trace"))
            if saved_trace is not None and turn is not None:
                turn["saved_trace"] = saved_trace
            place_reports()
            arrived.extend(fixed(pip_report_items(m)))
            # Before any `continue`: images anchored at or before this message join the open turn.
            items.extend(self._history_before_message(index, turn))
            role = m.get("role")
            content = m.get("content")
            image_items, image_refs = prompt_images.from_message(m) if role == "user" else ([], {})
            prompt_image_refs.update(image_refs)
            if role == "system":
                continue
            # What happened to the chat's monitors when it was opened again: markers between turns,
            # drawn as the live monitor_restart lines were (without their Restart).
            if notice_kind(m) == "monitor_restart":
                from .monitor_restart import history_items
                close_turn()
                items.extend(history_items(m))
                continue
            # First, before any content test: a notice's text is command output and may contain
            # anything, including the markers below. It is a monitor turn or an event in a turn.
            if notice_kind(m) == "monitor":
                notice = m.get("_dgc_notice") or {}
                rows = [row for row in list(notice.get("items") or [])[:32] if isinstance(row, dict)]
                # The terminal delivers a finished background agent's report through the monitor hub.
                # A turn only such reports woke is an agent wake, and each report its agent's line.
                agents_only = reports_on and bool(rows) and all(
                    row.get("kind") == "subtask_ended" for row in rows)
                if notice.get("delivery") == "wake":
                    open_turn(str(notice.get("label") or "monitor events")[:200],
                              "wake" if agents_only else "monitor")
                current = ensure_turn()
                for row in rows:
                    if row.get("kind") == "video_ended":
                        continue                 # the player under the reply that asked for it says it
                    if reports_on and row.get("kind") == "subtask_ended":
                        from .agent_reports import notice_from_item
                        items.append(agent_report(notice_from_item(row), current["id"]))
                        continue
                    kind = row.get("kind") if row.get("kind") in ("output", "ended",
                                                                   "background_exit") else "output"
                    items.append({
                        "type": "monitor_event", "id": str(row.get("id") or "")[:64],
                        "description": str(row.get("description") or "")[:200],
                        "event_index": int(row.get("event_index") or 0)
                        if isinstance(row.get("event_index"), int) else 0,
                        "lines": [str(line)[:2000] for line in list(row.get("lines") or [])[:40]],
                        "omitted_lines": max(0, int(row.get("omitted_lines") or 0))
                        if isinstance(row.get("omitted_lines"), int) else 0,
                        "kind": kind,
                        "delivery": "wake" if notice.get("delivery") == "wake" else "inline",
                        "turn_id": current["id"]})
                continue
            # A model-stream recovery notice continues the turn it interrupted: it opens no turn.
            notice_items = self._history_notice_items(m, turn)
            if notice_items is not None:
                ensure_turn()
                items.extend(notice_items)
                continue
            # The resume instruction is written to the transcript as a user turn so the model
            # receives it, but the user did not type it. Live turns already render it as a marker
            # via turn_start kind=resume; replaying history has to say the same thing, or
            # reopening a resumed session shows a prompt nobody sent. It is also a turn boundary:
            # without it an unattended goal's whole run collapses into one enormous turn.
            if role == "user" and isinstance(content, str) and 'I approved Pip setup setup_' in content:
                from .pip_setup_notification import legacy_notice
                notice = legacy_notice(content, getattr(getattr(self.agent, 'session_file', None), 'stem', ''), self.config.project_root)
                if notice is not None:
                    open_turn(json.dumps(notice, ensure_ascii=False), "pip_setup")
                    continue
            if role == "user" and isinstance(m.get("_dgc_pip_setup"), dict):
                from .pip_setup_notification import valid_notice
                notice = valid_notice(m["_dgc_pip_setup"])
                if notice is not None:
                    if m.get("_dgc_pip_setup_inline") is True:
                        continue  # saved proposal row already shows the decision in this turn
                    open_turn(json.dumps(notice, ensure_ascii=False), "pip_setup")
                    continue
            if role == "user" and isinstance(content, str) and TURN_CONTINUE_MARKER in content:
                open_turn("Continued the interrupted turn", "continue")
                continue
            if role == "user" and isinstance(content, str) and _goal_scaffold(content):
                open_turn(_goal_scaffold(content, m), "resume")
                continue
            if role == "user" and isinstance(content, str):
                # A wake-up the chat set itself (wake_later, dgc/wakeups.py): its turn text is DGC's, never the
                # person's. Drawn as it was live: "Woke up as planned · <why>".
                from .wakeups import turn_why
                why = turn_why(content)
                if why is not None:
                    open_turn(f"wake-up: {why}", "monitor")
                    continue
            if role == "user" and isinstance(content, str):
                # A Pip's answer to a job this chat handed it (pip_jobs.notice): DGC's turn, drawn as it was live.
                from .pip_jobs import notice_label, parse_notice
                told = parse_notice(content)
                if told is not None:
                    open_turn(notice_label(told), "monitor")
                    continue
            if role == "user" and reports_on:
                # The notice the editor's wake turn handed the model: DGC wrote it, nobody typed it.
                from .agent_reports import parse_wake_prompt
                woke = parse_wake_prompt(content)
                if woke is not None:
                    report = agent_report(woke, "")
                    open_turn(report["description"], "wake")
                    report["turn_id"] = turn["id"]
                    sent_at = _history_written_at(m)
                    if sent_at is not None:
                        items.append({"role": "time", "of": "prompt", "at": sent_at})
                    items.append(report)
                    continue
            steering = _history_steering_texts(m) if role == "user" else None
            if steering is not None:
                # Messages the user sent WHILE a turn ran were folded into that turn: they are not a
                # turn of their own. Opening one here closed the steered turn with no answer, so it
                # replayed as "Stopped", and every folded message shared a single bubble.
                ensure_turn()
                if m.get("_dgc_goal_edit") is True:
                    items.append({"role": "goal_edit", "text": "Goal updated. Continuing with the revised objective."})
                else:
                    sent = m.get("_dgc_steering_at")
                    sent = sent if isinstance(sent, list) and len(sent) == len(steering) else [None] * len(steering)
                    counts = m.get("_dgc_steering_image_counts")
                    if (not isinstance(counts, list) or len(counts) != len(steering)
                            or any(type(n) is not int or n < 0 for n in counts)
                            or sum(counts) != len(image_items)):
                        counts = [0] * (len(steering) - 1) + [len(image_items)]
                    image_at = 0
                    for text, at, count in zip(steering, sent, counts):
                        at = _history_written_at({"_dgc_at": at})
                        if at is not None:
                            items.append({"role": "time", "of": "steering", "at": at})
                        question, answer = answered_question(text)
                        entry = {"role": "steering", "text": answer}
                        if question:
                            entry["answer_question"] = question
                        if count:
                            entry["attachments"] = image_items[image_at:image_at + count]
                        image_at += count
                        items.append(entry)
                continue
            if role == "user" and isinstance(content, str) and content.startswith(_COMPACT_PREFIX):
                items.append({"role": "compaction",
                              "text": content[len(_COMPACT_PREFIX):].strip()[:20_000]})
                skip_next_ack = True
                continue
            if skip_next_ack:
                skip_next_ack = False
                if role == "assistant" and content == _COMPACT_ACK and not m.get("tool_calls"):
                    continue
            if role == "user":
                if isinstance(content, list):
                    text = display_prompt(_strip_editor_context(" ".join(p.get("text", "") for p in content
                                    if isinstance(p, dict) and p.get("type") == "text"))) + " 📷"
                else:
                    text = display_prompt(_strip_editor_context(str(content)))
                # Scaffolding the AGENT wrote into the transcript so the model would read it --
                # the standing-goal reminder (which embeds the whole objective), the open-todo
                # nudge, the reasoning-budget note. The user typed none of it, and replaying a
                # restored session as chat bubbles pasted their entire goal spec back at them as
                # though they had just sent it. It is also not a turn boundary: every one of these
                # is a gate continuing the SAME turn.
                # The text tool protocol's results message carries the question outcomes of that
                # round. Only a message that recorded one can open a turn for them.
                if text.startswith("<tool_results>") and isinstance(m.get("_dgc_approvals"), list):
                    ensure_turn()
                    for record in m["_dgc_approvals"][:16]:
                        items.extend(self._history_approval(record, None))
                if text.startswith("<tool_results>") and m.get("_dgc_decision"):
                    items.extend(self._history_decisions_for_text_results(m, ensure_turn()))
                if text.startswith("<tool_results>") and m.get("_dgc_files"):
                    ensure_turn()
                    items.extend(shown_files.events(m))
                if text.startswith("<tool_results>") and isinstance(m.get("_dgc_mcp_apps"), list):
                    ensure_turn()
                    items.extend(self._history_mcp_apps(m["_dgc_mcp_apps"][:16]))
                if text.startswith("<tool_results>") or text.startswith("<system-reminder>"):
                    continue
                if isinstance(content, str) and content.lstrip().startswith("<system-reminder>"):
                    continue
                question, answer = answered_question(text)
                from .prompt_display import checked_mentions
                open_turn(answer, "prompt", image_items, question,
                          checked_mentions(m.get("_dgc_display_mentions"), answer))
                sent_at = _history_written_at(m)
                if sent_at is not None:
                    items.append({"role": "time", "of": "prompt", "at": sent_at})
                # A vision model looked at this prompt's attachments for a model that cannot see
                # (dgc/vision.py): its view_image card comes back, as it was drawn live.
                items.extend(_history_seeing_items(m.get("_dgc_seeing_asked")))
                items.extend(_history_vision_items(m.get("_dgc_vision")))
            elif role == "assistant":
                current = ensure_turn()
                written_at = _history_written_at(m)
                trace_tokens = m.get("_dgc_trace_tokens")
                trace_tokens = trace_tokens if type(trace_tokens) is int and 0 < trace_tokens < 100_000_000 else None
                if written_at is not None:
                    current["written_at"] = written_at
                text = str(content or "")
                text = self._history_display_text(m, text)
                tool_calls = list(m.get("tool_calls") or [])[:16]
                items.extend(self._history_reasoning_items(m, current, after_text=False))
                items.extend(self._history_stitched_recoveries(m, current))
                if text.strip():
                    # One delta per saved message: the panel's text path is the same, and a saved
                    # message has no chunk boundaries left to reproduce.
                    current["n"] += 1
                    message_id = f'{current["id"]}:{current["n"]}'
                    phase = "commentary" if tool_calls else "answer"
                    items.append({"type": "text_delta", "text": text})
                    trace_mark(written_at, trace_tokens)
                    items.append({"type": "stream_end", "message_id": message_id, "phase": phase})
                    if phase == "answer":
                        current["final"] = message_id
                items.extend(self._history_reasoning_items(m, current, after_text=True))
                for tc_index, tc in enumerate(tool_calls):
                    function = tc.get("function") or {}
                    name = str(function.get("name") or "tool")[:128]
                    saved = _history_saved_args(function.get("arguments"))
                    args = _history_args(saved)
                    if name == "ask_user" and isinstance(saved, dict):
                        question = saved.get("question")
                        if isinstance(question, str) and question.strip():
                            if len(open_ask_questions) >= 128:
                                open_ask_questions.pop()
                            open_ask_questions.add(question)
                    call_id = str(tc.get("id") or "") or None
                    # The summary is read from the whole arguments, as live: a bound must not change it.
                    # A message to a sub-agent names that agent, as its live row did.
                    named = getattr(self.agent, "_with_task_agent", None)
                    shown = named(name, saved) if callable(named) else saved
                    trace_mark(written_at, trace_tokens if tc_index == 0 and not text.strip() else None)
                    items.append({"type": "tool_call", "call_id": call_id, "name": name,
                                  "args": args, "summary": arg_summary(name, shown, self._display_root())})
                    if call_id:
                        calls[call_id] = name
                        if name == "propose_options":
                            asked[call_id] = saved
                    if name == "task" and call_id:
                        # One call that started several helpers: each one's spawn card, under the id
                        # it ran under, as live (Agent._run_task_batch); results with the call's own.
                        for place, helper in enumerate(task_batch_items(saved) or (), 1):
                            items.append({"type": "tool_call", "name": "task",
                                          "call_id": task_batch_child_id(call_id, place),
                                          "args": _history_args(helper),
                                          "summary": arg_summary("task", helper, self._display_root())})
            elif role == "tool":
                call_id = str(m.get("tool_call_id") or "")
                name = calls.pop(call_id, None)
                if name is None:        # a result whose call is no longer in the transcript
                    continue
                ensure_turn()
                saved = str(content or "")
                output = shown_output(name, saved)    # the row as it read live: no sentence for the model alone
                # A Pip setup card reads only the proposal ID, then fetches its authoritative
                # record from the registry. Truncating a large JSON result in the middle made
                # otherwise successful Pips disappear from a restored chat (one five-Pip setup
                # had a 4,105-character fifth result). Preserve that identity across replay.
                if name == "pips_setup":
                    try:
                        setup_id = json.loads(output).get("setup", {}).get("id")
                    except (TypeError, ValueError, AttributeError):
                        setup_id = None
                    if isinstance(setup_id, str) and re.fullmatch(r"setup_[a-f0-9]{32}", setup_id):
                        output = json.dumps({"setup": {"id": setup_id}}, separators=(",", ":"))
                output = output[:4000] + ("\n[Earlier tool output truncated]" if len(output) > 4000 else "")
                # Both of these are pure functions of the saved output string, so a reviewed patch
                # comes back as a diff card and a failed command comes back red, with no migration.
                is_diff, diff = split_diff(output)
                repaired = "tool result unavailable after session interruption" in saved
                if repaired:
                    turn["interrupted"] = True
                items.extend(self._history_before_tool_result(m, call_id, turn))
                approval = m.get("_dgc_approval")
                denied_result = (saved.startswith(("The user DENIED this action", "PERMISSION DENIED:"))
                                 or (isinstance(approval, dict) and
                                     (approval.get("decision") == "no" or approval.get("denied_reason"))))
                # A step the session stopped under remains stopped, exactly as the reconnect drew
                # it before Continue repaired the transcript. Repair text is for the model; replay
                # must not turn an interrupted tool into a failed command with an expanded error.
                if name == "task" and call_id:
                    # A batch call's helpers, each with its own result, before the call's own.
                    for place, helper_out in enumerate(task_batch_outputs(m) or (), 1):
                        helper_out = helper_out[:4000]
                        helper_is_diff, helper_diff = split_diff(helper_out)
                        items.append({"type": "tool_result", "name": "task",
                                      "call_id": task_batch_child_id(call_id, place),
                                      "output": helper_out, "is_error": tool_output_is_error(helper_out),
                                      "is_diff": helper_is_diff, "diff": helper_diff})
                if not repaired and not denied_result:
                    trace_mark(_history_written_at(m))
                    items.append({"type": "tool_result", "call_id": call_id or None, "name": name,
                                  "output": output, "is_error": tool_output_is_error(saved),
                                  "is_diff": is_diff, "diff": diff})
                items.extend(self._history_after_tool_result(m, call_id, turn))
                if not repaired and not denied_result:
                    items.extend(shown_files.events(m))
                items.extend(self._history_approval(m.get("_dgc_approval"), call_id))
                if not repaired and not denied_result:
                    # Under its step and the step's Allowed line, as it was drawn live.
                    items.extend(self._history_mcp_apps([m.get("_dgc_mcp_app")]))
                if denied_result and not (isinstance(approval, dict) and
                        (approval.get("decision") == "no" or approval.get("denied_reason"))):
                    # Older sessions did not save the decision card, but this canonical result
                    # still establishes that the operation never ran. Do not invent an approval.
                    trace_mark(_history_written_at(m))
                    items.append({"type": "tool_denied", "call_id": call_id or None,
                                  "name": name, "args": {}, "reason": output})
            pause = m.get("_dgc_goal_pause")
            if (turn is not None and isinstance(pause, str) and 0 < len(pause) <= 256
                    and role in ("assistant", "tool")):
                turn["goal_pause"] = pause
        mark_turn_files()
        place_reports()
        live_start = None
        live_reports: list = []
        note_failure()
        if isinstance(live_turn, dict) and turn is not None and turn["at"] > live_after:
            live_start, live_id = items[turn["item"]], str(live_turn.get("id") or "") or turn["id"]
            live_reports = turn.pop("pip_reports", [])
            turn = None                 # still running: its turn_end is the live one
        close_turn()
        items.extend(live_reports)
        self._history_finish_reasoning(items)   # (may drop items: find the live turn again after)
        self._history_finish_images(items)
        items = self._history_restored_agent_cards(items)
        if live_start is not None:
            first = next(i for i, item in enumerate(items) if item is live_start)
            hid = live_start.get("turn_id")
            for item in items[first:]:
                if isinstance(item, dict) and item.get("turn_id") == hid:
                    item["turn_id"] = live_id
            # The model's message names every call of its batch before any of them runs, but live
            # a step appears only once it starts: a call still waiting on its permission (or plan)
            # card, or not reached yet, has no row. Replaying one would show "Running" for a step
            # that is not running, and its live tool_call would then draw it a second time. Keep
            # the calls the running turn has already shown, and every call with a saved result.
            shown = live_turn.get("shown")
            if isinstance(shown, (set, frozenset)):
                resulted = {item.get("call_id") for item in items[first:]
                            if isinstance(item, dict) and item.get("type") == "tool_result"}
                items[first:] = [item for item in items[first:]
                                 if not (isinstance(item, dict) and item.get("type") == "tool_call"
                                         and item.get("call_id") and item["call_id"] not in resulted
                                         and item["call_id"] not in shown)]
        # Publish a fresh lookup in one assignment. A get_image worker may be reading the prior
        # lookup while a history snapshot is rebuilt, and may serve it only for the same session.
        self._prompt_image_uris = prompt_image_refs
        self._prompt_image_session = getattr(self.agent, "session_file", None)
        if not bounded:
            return items
        # A display projection must not break the editor's bounded NDJSON transport. Session/model
        # history remains intact; this limit applies only to the restored webview payload.
        retained, size = [], 0
        for item in reversed(items):
            for key in ("text", "prompt"):
                value = item.get(key)
                if isinstance(value, str) and len(value) > 50000:
                    item[key] = value[:50000] + "\n[Long saved message truncated for display]"
            cost = len(json.dumps(item, ensure_ascii=True))
            if retained and size + cost > 1_000_000:
                break
            retained.append(item)
            size += cost
        retained.reverse()
        # Never hand the panel a turn that begins in the middle. A cut inside a turn keeps that turn's own start
        # above what is left of it, so it reads as the turn it is: its prompt, its work folded under one row, its
        # answer. Without it the leftover steps had no turn above them (the cut stopped at a time marker, 24 Nov):
        # a goal's 316-step turn replayed as page after page of open steps, each ending "Worked" with no answer.
        head = self._history_cut_turn_start(items, len(items) - len(retained))
        if head is not None and retained:
            cost = len(json.dumps(head, ensure_ascii=True))
            while retained and size + cost > 1_000_000:
                size -= len(json.dumps(retained.pop(0), ensure_ascii=True))
            retained.insert(0, head)
        # Otherwise trimming from the front is the honest cut: the dropped fragments are the oldest, and the notice
        # below says so.
        while retained and (retained[0].get("type") in _MID_TURN_ITEMS or retained[0].get("role") == "steering"):
            retained.pop(0)
        if len(retained) < len(items):
            retained.insert(0, {"role": "notice", "text": "Showing the most recent saved context. Earlier messages remain in the session file."})
        return retained

    def dispatch(self, cmd: dict) -> None:
        """Handle one command. A command that is not a pure read holds monitor wake-ups off while
        it is handled and for one wake delay after, so a wake never starts under a user action
        (new chat, resume, rewind, compact, settings) or right on top of it."""
        kind = cmd.get("type") if isinstance(cmd, dict) else None
        # A shutdown ends the loop by raising; nothing after it may arm a wake.
        quiet = kind not in _WAKE_NEUTRAL_COMMANDS and kind != "shutdown"
        if quiet:
            self._suppress_wakes(True)
        try:
            with self._dispatch_guard():
                self._dispatch(cmd)
        finally:
            if quiet:
                self._suppress_wakes(False)

    # ---- Pip reports in this chat (dgc/pip_report_delivery.py) ----------------------------------
    # A finished Pip run reaches the chats it reports to as a card in the transcript. A thread looks
    # every few seconds (a stat of the registry decides whether there is anything to read) and when
    # the chat opens; it never starts a turn or tells the model anything.
    _PIP_REPORT_POLL_S = 5.0
    _PIP_REPORT_FULL_LOOK_S = 60.0

    def _pip_report_state(self):
        state = self.__dict__.get("_pip_reports")
        if state is None:
            from .pip_report_delivery import ChatReports
            state = self.__dict__.setdefault("_pip_reports", ChatReports())
        return state

    def _start_pip_report_watch(self) -> None:
        if self.__dict__.get("_pip_report_thread") is not None:
            return
        wake, stop = threading.Event(), threading.Event()
        self._pip_report_wake, self._pip_report_stop = wake, stop

        def watch():
            force, last_full = True, 0.0
            while not stop.is_set():
                now = time.monotonic()
                force = force or now - last_full >= self._PIP_REPORT_FULL_LOOK_S
                if force:
                    last_full = now
                try:
                    self._look_for_pip_reports(force=force)
                except Exception:           # a report is never worth the chat
                    pass
                try:
                    self._look_for_pip_runs(force=force)
                except Exception:           # nor is the chip that says a Pip is at work
                    pass
                try:
                    self._look_for_pip_jobs(force=force)
                except Exception:           # nor a Pip's answer to a job this chat handed it (it waits for the next look)
                    pass
                force = wake.wait(self._PIP_REPORT_POLL_S)
                wake.clear()

        thread = threading.Thread(target=watch, name="dgc-pip-reports", daemon=True)
        self._pip_report_thread = thread
        thread.start()

    def _kick_pip_reports(self) -> None:
        wake = self.__dict__.get("_pip_report_wake")
        if wake is not None:
            wake.set()

    def _look_for_pip_reports(self, *, force: bool = False) -> int:
        """Show this chat the reports it has not seen; write them in now if no turn is running."""
        if (getattr(self, "_pips_closing", False) or getattr(self.agent, "stopping", False) is True
                or not getattr(self, "_pip_reports_on", False)):
            return 0                        # nobody here draws them: they wait for a client that does
        state = self._pip_report_state()
        session = getattr(self.agent, "session_file", None)
        shown = state.look(self.agent, self.config, force=force)
        if shown:
            # Read outside the command lock; shown inside it, and only to the chat it was read for.
            with self._dispatch_guard():
                if getattr(self.agent, "session_file", None) != session:
                    return 0                # another chat now: these wait for this one to reopen
                for report in shown:
                    self.em.emit("pip_report", report=report)
        with self._turn_state_lock():
            idle = not self._busy()
        if idle and state.pending_write():
            self._flush_pip_reports()
        return len(shown)

    def _look_for_pip_runs(self, *, force: bool = False, request_id: str | None = None) -> bool:
        """Tell a client that asked (watch_pip_runs) which of this chat's Pips are running, when that changed."""
        if (getattr(self, "_pips_closing", False) or getattr(self.agent, "stopping", False) is True
                or not getattr(self, "_pip_runs_on", False)):
            return False
        state = self.__dict__.get("_pip_runs_watch")
        if state is None:
            from .pip_report_delivery import RunningWatch
            state = self.__dict__.setdefault("_pip_runs_watch", RunningWatch())
        session = getattr(self.agent, "session_file", None)
        items = state.look(self.agent, self.config, force=force, answer=request_id is not None)
        if items is None:
            return False
        with self._dispatch_guard():
            if getattr(self.agent, "session_file", None) != session:
                state.reset()               # another chat now: it is told its own on the next look
                return False
            self.em.emit("pip_runs_running", items=items, **_request_fields(request_id))
        return True

    def _look_for_pip_jobs(self, *, force: bool = False) -> int:
        """A job this chat handed a Pip with @ (pip_jobs) that has ended: its card reads it already, and the model is told
        once, in DGC's own words, with a turn of its own when the chat is free (as a background helper's result is).
        Looked at while this chat has one open, and at each full look."""
        agent = getattr(self, "agent", None)
        if getattr(self, "_pips_closing", False) or getattr(agent, "stopping", False) is True:
            return 0
        session = getattr(agent, "session_file", None)
        config = getattr(self, "config", getattr(agent, "config", None))
        get = getattr(config, "get", None)
        if session is None or not callable(get) or get("pips_enabled", False) is not True:
            return 0
        handed = getattr(agent, "_pip_jobs_handed", False) is True
        if not (force or handed or self.__dict__.get("_pip_jobs_open")):
            return 0
        from .workspace_registry import WorkspaceRegistry, in_use
        if not in_use():
            return 0
        from . import pip_jobs
        sid = Path(session).stem
        if handed:
            try:
                agent._pip_jobs_handed = False
            except Exception:                   # noqa: BLE001 -- a stand-in agent: the next full look finds it
                pass
        with WorkspaceRegistry() as registry:
            self.__dict__["_pip_jobs_open"] = pip_jobs.open_jobs(registry, "work", sid)
            if not self.__dict__["_pip_jobs_open"]:
                return 0
            due = pip_jobs.deliverable(registry, "work", sid)
        if not due:
            return 0
        with self._turn_state_lock():
            if getattr(self.agent, "session_file", None) != session:
                return 0                        # another chat now: told when this one opens again
            wakes = self.__dict__.setdefault("_pip_job_wakes", [])
            tries = self.__dict__.setdefault("_pip_job_tries", {})
            # (A job whose turn is running now, or that this chat was told of, is never queued again: its turn marks it
            # told only once the model has it, and the next look comes sooner than that.)
            known = {item["id"] for item in wakes} | self.__dict__.setdefault("_pip_job_told", set())
            # A turn that couldn't start (another window holds the session) is tried three times, then waits for the
            # chat to open again: never a loop of failed turns.
            fresh = [{"id": view["id"], "session": sid, "view": view} for view in due
                     if view["id"] not in known and tries.get(view["id"], 0) < 3]
            for item in fresh:
                tries[item["id"]] = tries.get(item["id"], 0) + 1
            wakes.extend(fresh)
            pending = bool(wakes)
        if pending:
            self._maybe_wake()
        return len(fresh)

    def _take_pip_job_wake_locked(self) -> dict | None:
        """The next ended job to tell this chat's model about (its own chat only). Caller holds the turn-state lock."""
        wakes = self.__dict__.get("_pip_job_wakes") or []
        session = getattr(getattr(self, "agent", None), "session_file", None)
        sid = Path(session).stem if session is not None else ""
        while wakes:
            item = wakes.pop(0)
            if item.get("session") == sid:
                self.__dict__.setdefault("_pip_job_told", set()).add(item["id"])
                return item
        return None

    def _flush_pip_reports(self) -> None:
        """Write shown reports into the transcript and save it. Only where the transcript may change:
        the turn worker between turns, or any thread while no turn runs (under the turn lock, so no
        turn starts meanwhile, and the history lock, so no replay is being read from it)."""
        state = self.__dict__.get("_pip_reports")
        if state is None or not state.pending_write():
            return
        current = threading.current_thread()
        history = getattr(self.em, "history_lock", None)
        with self._turn_state_lock():
            held = history is not None and history.acquire()
            try:
                worker = getattr(self, "_worker", None)
                if self._busy() and worker is not current:
                    return                      # the turn's worker writes them when the turn ends

                def let_go():
                    # The cards are in the transcript: save it without the history lock (13 Nov, a deadlock). The save
                    # reads the helpers' records, whose lock a helper inside this chat (a Pip fix) holds while it waits
                    # for the history lock to record a step; holding both, neither ever moved.
                    nonlocal held
                    if held:
                        history.release()
                        held = False
                try:
                    state.flush(self.agent, before_save=let_go)
                except Exception:
                    pass
            finally:
                if held:
                    history.release()

    def _stop_pip_report_watch(self) -> None:
        stop = self.__dict__.get("_pip_report_stop")
        if stop is not None:
            stop.set()
            self._kick_pip_reports()

    # ---- Ask DGC to fix (dgc/pip_fix.py) ------------------------------------------------------------
    # A report card's Ask DGC to fix starts a background sub-agent in this chat's session: no turn, so
    # the chat stays free. Its record goes out as `pip_fix` at every change; a replayed card carries
    # its latest fix as `report.fix`. The handlers that touch the registry, the copy or the project's
    # files run on threads of their own: dispatch is the loop that reads stdin.
    def _pip_fix_session(self) -> str:
        session = getattr(self.agent, "session_file", None)
        return session.stem if session is not None else ""

    def _emit_pip_fix(self, record: dict, request_id: str | None = None) -> None:
        from .pip_fix import wire
        self.em.emit("pip_fix", fix=wire(record), **_request_fields(request_id))

    def _start_pip_fix(self, cmd: dict, request_id: str | None) -> None:
        from . import pip_fix

        def reject(reason: str, message: str) -> None:
            self.em.emit("command_rejected", command="start_pip_fix", reason=reason, message=message,
                         **_request_fields(request_id))

        run_id = str(cmd.get("run_id") or "")
        if not pip_fix.RUN_ID.match(run_id):
            reject("invalid_run", "That is not a Pip run.")
            return
        agent, session_id = self.agent, self._pip_fix_session()

        def go() -> None:
            secrets = secret_values(self.config)
            brief = pip_fix.run_brief(run_id, session_id=session_id, project_root=agent.config.project_root,
                                      secrets=secrets)
            if brief is None:
                reject("unknown_run", "DGC can't find that Pip run in this project any more.")
                return
            report = brief["report"]
            if report.get("outcome") in ("clear", "checks_passed", "live_clear"):
                reject("nothing_to_fix", "That run found nothing to fix.")
                return
            with self._dispatch_guard():
                if self.agent is not agent or self._pip_fix_session() != session_id:
                    reject("chat_changed", "This chat changed before the fix could start. Ask again.")
                    return
                self._show_asked_report(report)

                def emit(record: dict) -> None:
                    # Only to the chat that asked: another session opened in this tab never hears of it.
                    if self.agent is agent and self._pip_fix_session() == session_id:
                        self._emit_pip_fix(record)
                try:
                    record = pip_fix.start(agent, brief, session_id=session_id, emit=emit)
                except pip_fix.FixRefused as refused:
                    reject(refused.reason, str(refused))
                    return
                except Exception as exc:                    # noqa: BLE001 -- said, never thrown at stdin
                    reject("failed", f"DGC couldn't start the fix: {type(exc).__name__}: {exc}")
                    return
                self._emit_pip_fix(record, request_id)

        self._pip_fix_job(go)

    def _pip_fix_job(self, job) -> None:
        """Run a fix command off the stdin loop, in the order the commands came: two quick clicks start their
        fixes in the order they were clicked, so the second waits behind the first."""
        jobs = self.__dict__.get("_pip_fix_jobs")
        if jobs is None:
            jobs = self.__dict__.setdefault("_pip_fix_jobs", queue.SimpleQueue())

            def work() -> None:
                while True:
                    item = jobs.get()
                    try:
                        item()
                    except Exception:                       # noqa: BLE001 -- each job says its own refusal
                        pass
            threading.Thread(target=work, name="dgc-pip-fix-commands", daemon=True).start()
        jobs.put(job)

    def _show_asked_report(self, report: dict) -> None:
        """A fix asked for a run this chat was never shown (from the Pip's own chat): show its card here,
        as a report the chat asked for, so the fix has a card to report on."""
        from .pip_report_delivery import transcript_runs
        state = self._pip_report_state()
        run_id = report.get("run_id")
        messages = list(getattr(self.agent, "messages", None) or [])
        with state._lock:
            if run_id in transcript_runs(messages) or run_id in state.waiting:
                return
            entry = {"run_id": run_id, "pip_id": report.get("pip_id"), "finished_at": report.get("finished_at") or "",
                     "outcome": report.get("outcome"), "signature": "asked", "report": report, "shown": True}
            state.waiting[run_id] = {"session": self._pip_fix_session(),
                                     "anchor": messages[-1] if messages else None, "entry": entry}
        self.em.emit("pip_report", report=report)
        with self._turn_state_lock():
            idle = not self._busy()
        if idle:
            self._flush_pip_reports()

    def _undo_pip_fix(self, cmd: dict, request_id: str | None) -> None:
        from . import pip_fix
        fix_id = str(cmd.get("fix_id") or "")
        agent, session_id = self.agent, self._pip_fix_session()

        def reject(reason: str, message: str) -> None:
            self.em.emit("command_rejected", command="undo_pip_fix", reason=reason, message=message,
                         **_request_fields(request_id))

        def go() -> None:
            project = pip_fix.FixProject(agent.config.project_root)
            record = project.get(fix_id) if pip_fix.FIX_ID.match(fix_id) else None
            if record is None or record.get("session_id") != session_id:
                reject("unknown_fix", "DGC can't find that fix in this chat.")
                return
            if record.get("state") in pip_fix.ACTIVE:
                reject("still_running", "The fix is still working. Stop it first, or wait for it to finish.")
                return
            if (record.get("undo") or {}).get("state") == "done":
                self._emit_pip_fix(record, request_id)
                return
            try:
                record = project.put(pip_fix.undo(project, record))
            except pip_fix.FixRefused as refused:
                reject(refused.reason, str(refused))
                return
            except Exception as exc:                        # noqa: BLE001
                reject("failed", f"DGC couldn't undo the fix: {type(exc).__name__}: {exc}")
                return
            if self.agent is agent and self._pip_fix_session() == session_id:
                self._emit_pip_fix(record, request_id)

        self._pip_fix_job(go)

    def _emit_pip_fixes(self, request_id: str | None = None) -> None:
        from . import pip_fix
        session_id = self._pip_fix_session()
        try:
            rows = pip_fix.for_session(self.agent.config.project_root, session_id) if session_id else []
        except OSError:
            rows = []
        self.em.emit("pip_fixes", items=[pip_fix.wire(row) for row in rows[:pip_fix.MAX_RECORDS]],
                     **_request_fields(request_id))

    def _pip_fix_change(self, cmd: dict) -> None:
        from . import pip_fix
        request_id = str(cmd.get("request_id") or "")[:128] or "pip-fix-change"
        fix_id, path = str(cmd.get("fix_id") or ""), str(cmd.get("path") or "")

        def reject(reason: str, message: str) -> None:
            self.em.emit("command_rejected", command="get_pip_fix_change", reason=reason, message=message,
                         request_id=request_id)

        project = pip_fix.FixProject(self.agent.config.project_root)
        record = project.get(fix_id) if pip_fix.FIX_ID.match(fix_id) else None
        if record is None or record.get("session_id") != self._pip_fix_session():
            reject("unknown_fix", "DGC can't find that fix in this chat.")
            return
        try:
            before, after, kind = pip_fix.change_texts(project, record, path)
        except pip_fix.FixRefused as refused:
            reject(refused.reason, str(refused))
            return
        except OSError as exc:
            reject("unreadable", f"DGC couldn't read that change: {exc}")
            return
        from .redaction import redact_text
        secrets = secret_values(self.config)
        self.em.emit("pip_fix_change", request_id=request_id, fix_id=fix_id, path=path,
                     before=redact_text(before, secrets), after=redact_text(after, secrets), kind=kind)

    def _pip_fix_latest(self) -> dict:
        """run_id -> this chat's latest fix of it, read once for one replay."""
        from . import pip_fix
        session_id = self._pip_fix_session()
        try:
            rows = pip_fix.for_session(self.agent.config.project_root, session_id) if session_id else []
        except OSError:
            rows = []
        latest: dict = {}
        for row in rows:                                     # newest first: the first one per run wins
            latest.setdefault(row.get("run_id"), row)
        return latest

    def _with_pip_fixes(self, items: list, latest: dict) -> list:
        """Replayed report cards, each with its latest fix in this chat (`report.fix`)."""
        if not items or not latest:
            return items
        from . import pip_fix
        out = []
        for item in items:
            report = item.get("report") if isinstance(item, dict) else None
            row = latest.get(report.get("run_id")) if isinstance(report, dict) else None
            out.append({**item, "report": {**report, "fix": pip_fix.wire(row)}} if row else item)
        return out

    def _pip_starter(self, config, request):
        """Starter Pips: list them, or save one as a pending setup card owned by this chat.

        Handled here rather than in pips.handle_control because a setup card belongs to a chat
        session, which only the chat backend knows; the editor never supplies one.
        """
        import uuid
        from .pip_starters import build, catalog
        from .workspace_registry import RegistryError, WorkspaceRegistry
        allowed = {"type", "request_id", "starter", "params"} if request["type"] == "propose_starter_pip" else {"type", "request_id"}
        if set(request) - allowed or not isinstance(request.get("params", {}), dict):
            raise RegistryError("invalid_request", "Choose a starter and its options.")
        if request["type"] == "list_pip_starters":
            return {"starters": catalog()}
        from . import pip_setup
        from .redaction import contains_secret, secret_values
        origin = self.agent._pip_proposal_origin()
        setup_request = build(request.get("starter"), request.get("params") or {},
                              project_root=config.project_root, request_key="starter-" + uuid.uuid4().hex[:24])
        if contains_secret(setup_request, secret_values(config)):
            raise RegistryError("secret_detected", "A starter choice looks like a configured secret. Nothing was saved.")
        with WorkspaceRegistry() as registry:
            return {"setup": pip_setup.propose(registry, setup_request, config.project_root, origin["session_id"])}

    def _pip_import(self, config, request):
        """An imported Pip file becomes a pending setup card owned by this chat, like a starter."""
        import uuid
        from . import pip_setup, pip_share
        from .redaction import contains_secret, secret_values
        from .workspace_registry import RegistryError, WorkspaceRegistry
        if set(request) - {"type", "request_id", "document"}:
            raise RegistryError("invalid_request", "Send the shared Pip file's contents.")
        document = request.get("document")
        if isinstance(document, str):
            document = pip_share.parse(document)
        setup_request = pip_share.setup_request(document, project_root=config.project_root,
                                                request_key="import-" + uuid.uuid4().hex[:24])
        if contains_secret(setup_request, secret_values(config)):
            raise RegistryError("secret_detected", "The shared Pip file contains a configured secret. Nothing was saved.")
        origin = self.agent._pip_proposal_origin()
        with WorkspaceRegistry() as registry:
            setup = pip_setup.propose(registry, setup_request, config.project_root, origin["session_id"])
        return {"setup": setup, "left_out": [str(item)[:300] for item in pip_share.check(document).get("left_out", [])][:8]}

    def _pip_team_import(self, config, request):
        """A team file (pips-12) becomes one pending setup card per Pip, owned by this chat; nothing saved when any Pip in
        it carries a configured secret."""
        import uuid
        from . import pip_setup, pip_share
        from .redaction import contains_secret, secret_values
        from .workspace_registry import RegistryError, WorkspaceRegistry
        if set(request) - {"type", "request_id", "document"}:
            raise RegistryError("invalid_request", "Send the team file's contents.")
        document = request.get("document")
        document = pip_share.parse_team(document) if isinstance(document, str) else pip_share.check_team(document)
        requests = [pip_share.setup_request(item, project_root=config.project_root, request_key="import-" + uuid.uuid4().hex[:24])
                    for item in document["pips"]]
        if any(contains_secret(item, secret_values(config)) for item in requests):
            raise RegistryError("secret_detected", "The team file contains a configured secret. Nothing was saved.")
        origin = self.agent._pip_proposal_origin()
        with WorkspaceRegistry() as registry:
            setups = [pip_setup.propose(registry, item, config.project_root, origin["session_id"]) for item in requests]
        left = []
        for item in document["pips"]:
            left += [str(note)[:300] for note in item.get("left_out", []) if str(note)[:300] not in left]
        return {"setups": setups, "name": document["name"], "left_out": left[:8]}

    def _pip_source_import(self, config, request):
        """pips-18: a GitHub link (a team file or one Pip's file) or what a Grok bot wrote for DGC's prompt becomes
        setup cards; get_pip_import_prompt gives that prompt."""
        import uuid
        from . import pip_import_sources as sources, pip_setup, pip_share
        from .redaction import contains_secret, secret_values
        from .workspace_registry import RegistryError, WorkspaceRegistry
        if request.get("type") == "get_pip_import_prompt":
            return {"prompt": sources.GROK_PROMPT}
        source = request.get("source")
        if set(request) - {"type", "request_id", "source", "url", "text"} or source not in ("github", "grok"):
            raise RegistryError("invalid_request", "Import from a GitHub link or from a Grok bot.")
        notes = []
        if source == "grok":
            document, notes = sources.parse_grok(request.get("text"))
            documents, name = [document], document["pip"]["name"]
        else:
            text = sources.fetch(request.get("url"))
            try:
                team = pip_share.parse_team(text)
                documents, name = team["pips"], team["name"]
            except RegistryError:
                single = pip_share.parse(text)
                documents, name = [single], single["pip"]["name"]
            for item in documents:
                notes += [str(n)[:300] for n in item.get("left_out", []) if str(n)[:300] not in notes]
        # A Grok bot's skills and routines are on its card, for the user to add on its page (its notes, the last of which
        # says it arrives with no keys and no app access).
        reason = (" ".join(["Imported from a Grok bot."] + [n for n in notes if not n.startswith("Imported from a Grok bot")])
                  if source == "grok" else "Imported from a shared Pip file.")
        requests = [pip_share.setup_request(item, project_root=config.project_root, request_key="import-" + uuid.uuid4().hex[:24],
                                            reason=reason) for item in documents]
        if any(contains_secret(item, secret_values(config)) for item in requests):
            raise RegistryError("secret_detected", "What you imported contains a configured secret. Nothing was saved.")
        origin = self.agent._pip_proposal_origin()
        with WorkspaceRegistry() as registry:
            setups = [pip_setup.propose(registry, item, config.project_root, origin["session_id"]) for item in requests]
        return {"setups": setups, "name": name, "left_out": notes[:8]}

    def _pips_failure(self, cmd, code, message):
        from .redaction import redact_text
        message = redact_text(str(message), secret_values(self.config))[:1500]
        if cmd.get("type") == "pips_enable":
            self.em.emit("command_rejected", command="pips_enable", reason=code, message=message,
                         **_request_fields(cmd.get("request_id")))
            return
        request = cmd.get("request", {}) if cmd.get("type") == "pips_control" else cmd
        request_id = request.get("request_id", "") if isinstance(request, dict) else ""
        command = request.get("type", "") if isinstance(request, dict) else ""
        self.em.emit("pips_result", request_id=request_id[:128] if isinstance(request_id, str) else "",
                     command=command[:128] if isinstance(command, str) else "", ok=False,
                     error={"code": code, "message": message})

    def _queue_pips_command(self, cmd):
        from .workspace_registry import RegistryError
        if self._pips_policy_refusal(cmd):
            return
        try:
            detached = _bounded_pips_command(cmd)
        except RegistryError as exc:
            self._pips_failure(cmd, exc.code, str(exc))
            return
        if detached.get("type") == "pips_control" and detached["request"].get("type") in ("use_dgc_browser_view",
                                                                                         "clear_dgc_browser"):
            # (Clear browsing data waits for Chrome to close and open again: never in front of the other Pip controls.)
            self._dgc_browser_view(detached)
            return
        # Separate from chat's foreground worker: jobs never mutate its Agent.
        lock = self.__dict__.setdefault("_pips_command_lock", threading.Lock())
        with lock:
            if getattr(self, "_pips_closing", False):
                self._pips_failure(detached, "chat_closed", "This chat closed before its Pip control could run.")
                return
            pending = self.__dict__.setdefault("_pips_commands", [])
            if len(pending) >= _MAX_PIPS_PENDING:
                self._pips_failure(detached, "busy", "Too many pending Pip controls; wait and retry.")
                return
            pending.append(detached)
            if getattr(self, "_pips_control_thread", None) is not None:
                return
            thread = threading.Thread(target=self._drain_pips_commands, daemon=True, name="dgc-editor-pips")
            self._pips_control_thread = thread
            try:
                thread.start()
            except Exception:
                self._pips_control_thread = None
                pending.pop()
                self._pips_failure(detached, "runner_error", "The local Pip control worker could not start.")

    def _dgc_browser_view(self, cmd):
        """use_dgc_browser_view on threads of its own (Pips API 107): a streamed tab asks for up to thirty pictures a
        second and sends the person's own clicks and keys, so it never waits behind the other Pip controls, and none of
        them waits behind it. At most four at once (a picture waited for, an input, and room)."""
        gate = self.__dict__.setdefault("_dgc_browser_gate", threading.BoundedSemaphore(4))
        if not gate.acquire(blocking=False):
            self._pips_failure(cmd, "busy", "Still waiting for the last picture.")
            return

        def run():
            try:
                self._perform_pips_command(cmd)
            except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
                self._pips_failure(cmd, getattr(exc, "code", "runner_error"), str(exc))
            except Exception:
                self._pips_failure(cmd, "runner_error", "DGC Browser's tab didn't answer; try again.")
            finally:
                gate.release()

        try:
            threading.Thread(target=run, daemon=True, name="dgc-dgc-browser-view").start()
        except Exception:
            gate.release()
            self._pips_failure(cmd, "runner_error", "DGC Browser's tab couldn't start; try again.")

    def _drain_pips_commands(self):
        finished = False
        try:
            while True:
                with self._pips_command_lock:
                    if not self._pips_commands:
                        self._pips_control_thread = None
                        finished = True
                        return
                    cmd = self._pips_commands.pop(0)
                try:
                    self._perform_pips_command(cmd)
                except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
                    self._pips_failure(cmd, getattr(exc, "code", "runner_error"), str(exc))
                except Exception:
                    self._pips_failure(cmd, "runner_error", "The local Pip control failed; inspect the backend output and retry.")
        finally:
            # A worker that ends any other way (SystemExit from deep inside a control) must not stay registered: the
            # controls queued after it would wait for it forever, and every later one would be "busy". It is still the
            # registered worker here (no other starts while one is), so the next control starts a new one.
            if not finished:
                with self._pips_command_lock:
                    self._pips_control_thread = None

    def _pip_desktop(self, cmd):
        """A Pip computer's screen in the editor: refused exactly where Pips controls are."""
        pip_id = cmd.get("pip_id") if isinstance(cmd.get("pip_id"), str) else ""
        from .sandbox import AGENT_SHELL
        from .pip_access import restricted, MESSAGE
        refusal = ("This chat closed." if getattr(self, "_pips_closing", False)
                   else AGENT_SHELL_PIPS_REFUSAL if os.environ.get(AGENT_SHELL) == "1"
                   else MESSAGE if restricted(self.config)
                   else "Pips are off." if self.config.get("pips_enabled", False) is not True else "")
        if refusal:
            if cmd.get("op") == "open":
                self.em.emit("pip_desktop_closed", pip_id=pip_id[:80], reason=refusal[:300])
            return
        from .pip_screen_stream import DesktopStreams
        lock = self.__dict__.setdefault("_pips_command_lock", threading.Lock())
        with lock:
            streams = self.__dict__.get("_desktop_streams")
            if streams is None:
                streams = self._desktop_streams = DesktopStreams(self.em.emit, self.config)
        streams.handle(cmd)

    def _dgc_browser_screen(self, cmd):
        """DGC Browser's own tab, streamed where this computer has no screen: refused exactly where Pips controls are,
        and where it has a screen (its window beside the editor is the way). One stream, the person's own window."""
        from .sandbox import AGENT_SHELL
        from .pip_access import restricted, MESSAGE
        from . import dgc_browser
        refusal = ("This chat closed." if getattr(self, "_pips_closing", False)
                   else AGENT_SHELL_PIPS_REFUSAL if os.environ.get(AGENT_SHELL) == "1"
                   else MESSAGE if restricted(self.config)
                   else "Pips are off." if self.config.get("pips_enabled", False) is not True
                   else "On this computer DGC Browser is its own window beside the editor." if dgc_browser.has_screen()
                   else "")
        if refusal:
            if cmd.get("op") == "open":
                self.em.emit("dgc_browser_screen_closed", reason=refusal[:300], pictures=False)
            return
        from .pip_screen_stream import DgcBrowserScreen
        lock = self.__dict__.setdefault("_pips_command_lock", threading.Lock())
        with lock:
            streams = self.__dict__.get("_dgc_browser_screens")
            if streams is None:
                streams = self._dgc_browser_screens = DgcBrowserScreen(self.em.emit, self.config)
        streams.handle(cmd)

    def _pips_policy_refusal(self, cmd):
        if getattr(self, "_pips_closing", False):
            self._pips_failure(cmd, "chat_closed", "This chat closed before its Pip control could run.")
            return True
        from .sandbox import AGENT_SHELL
        if os.environ.get(AGENT_SHELL) == "1" and not _agent_shell_pips_read(cmd):
            self._pips_failure(cmd, "agent_shell", AGENT_SHELL_PIPS_REFUSAL)
            return True
        from .pip_access import restricted, MESSAGE
        if restricted(self.config):
            self._pips_failure(cmd, "session_policy", MESSAGE)
            return True
        return False

    def _perform_pips_command(self, cmd):
        # Check again at execution: settings/policy can change while queued.
        if self._pips_policy_refusal(cmd):
            return
        from .workspace_registry import WorkspaceRegistry
        if cmd["type"] == "pips_enable":
            from .pip_daemon import is_runtime_paused, stop_all
            enabled = cmd["enabled"]
            if enabled:
                with WorkspaceRegistry() as registry:
                    paused = is_runtime_paused(registry)
            else:
                # Persistent stop comes first, so other processes with stale
                # enabled Config objects cannot keep claiming jobs.
                stop_all(self.config, "editor-user")
                paused = True
            with self._dispatch_guard():
                previous = self.config.get("pips_enabled", False) is True
                try:
                    self.config.set("pips_enabled", enabled)
                except Exception:
                    self.config.set("pips_enabled", previous, persist=False)
                    raise
            message = ("Pips enabled. Resume the local runner to clear the stop; jobs stay paused." if paused
                       else "Pips enabled. Jobs run only when you request a run.") if enabled else (
                       "Pips disabled. All jobs are paused and active runs are stopping.")
            self.em.emit("pips_status", enabled=enabled, api_version=PIPS_API_VERSION, restart_required=paused,
                         message=message, **_request_fields(cmd.get("request_id")))
            return
        # Snapshot settings under the existing editor mutation lock; slow SQLite
        # or supervisor startup work runs after releasing it.
        with self._dispatch_guard():
            config = self.config.clone_for_root(self.config.project_root)
        from .pip_models import follow_saved_route
        follow_saved_route(config)
        if cmd["type"] == "pips_runtime":
            from .pip_runtime import start_runtime
            runner = start_runtime(config, resume=cmd["action"] == "resume")
            self.em.emit("pips_result", request_id=cmd["request_id"], command="pips_runtime",
                         ok=True, result={"runner": runner})
        else:
            if cmd["request"].get("type") == "notify_pip_setup":
                from .pip_setup_notification import notify
                value = notify(self, config, cmd["request"])
                self.em.emit("pips_result", request_id=cmd["request"].get("request_id", ""),
                             command="notify_pip_setup", ok=True, result=value)
                return
            if cmd["request"].get("type") == "get_pip_digest":
                from .workspace_registry import in_use
                if not in_use():
                    # The chat's digest bar asks on every connection; a profile that has never
                    # used Pips gets an empty answer, not a new registry.
                    self.em.emit("pips_result", request_id=cmd["request"].get("request_id", ""),
                                 command="get_pip_digest", ok=True, result={"digest": None})
                    return
            if cmd["request"].get("type") in ("list_pip_starters", "propose_starter_pip", "import_pip_document", "import_pip_team",
                                              "import_pip_source", "get_pip_import_prompt"):
                kind = cmd["request"]["type"]
                value = (self._pip_import(config, cmd["request"]) if kind == "import_pip_document"
                         else self._pip_team_import(config, cmd["request"]) if kind == "import_pip_team"
                         else self._pip_source_import(config, cmd["request"]) if kind in ("import_pip_source", "get_pip_import_prompt")
                         else self._pip_starter(config, cmd["request"]))
                self.em.emit("pips_result", request_id=cmd["request"].get("request_id", ""),
                             command=kind, ok=True, result=value)
                return
            from .pips import handle_control
            if not getattr(self, "_pips_runner_looked", False):
                # Once per backend: another install's runner (an update left it running) moves to this install now,
                # not at the next run, so a Pip's computer opened first isn't drawn by the old code (18 Nov). Off this
                # thread: moving waits for the old runner to stop.
                self._pips_runner_looked = True
                try:
                    from .pip_runtime import older_runner_waiting
                    waiting = older_runner_waiting(config)        # a quick read; a thread only for a runner to move
                except Exception:                                # noqa: BLE001 -- the next run asked for moves it
                    waiting = False
                if waiting:
                    def adopt(view=config):
                        try:
                            from .pip_runtime import adopt_older_runner
                            adopt_older_runner(view)
                        except Exception:        # noqa: BLE001 -- the next run asked for moves it, as before
                            pass
                    threading.Thread(target=adopt, daemon=True, name="dgc-pips-adopt").start()
            if (cmd["request"].get("type") in ("run_pip", "send_pip_message", "accept_pip_handoff")
                    or (cmd["request"].get("type") == "answer_pip_questions" and cmd["request"].get("dismissed") is not True)):
                from .pip_runtime import require_supervisor
                require_supervisor(config)
            response = handle_control(config, cmd["request"], "editor-user", start_worker=False)
            self.em.emit("pips_result", **{key: value for key, value in response.items() if key != "type"})

    def _display_root(self):
        """The directory tool paths are shown relative to: this chat's project."""
        config = getattr(self, "config", None)
        return getattr(config, "project_root", None)

    def _editor_plugins(self, opening: str = "", connected: set | None = None) -> list:
        from .plugins import catalog_for_editor, ensure_first_party
        ensure_first_party()
        raw = self.config.get("disabled_skills", [])
        disabled = {item for item in raw if isinstance(item, str)} if isinstance(raw, list) else set()
        current = set(self.agent.mcp.servers) if connected is None else connected
        rows = with_plugin_levels(catalog_for_editor(opening=opening, connected=current, disabled=disabled,
                                                     config=self.config), self.config)
        for row in rows:
            failure = next((self.agent.mcp.failures.get(n) for n in row.get("server_names", [row["name"]]) if self.agent.mcp.failures.get(n)), None)
            if failure:
                row["connection_error"] = str(failure)[:500]
        return rows

    def _stop_turn(self) -> None:
        """Stop: the turn, its queue, its monitors' wakes and its open requests."""
        with self._turn_state_lock():
            self.agent.cancelled.set()
            # Stop stops the queue too, but the messages in it are the person's words. Dropping
            # them silently left their bubbles looking sent in the editor with nothing to restore;
            # hand each one back by its id, the way close() does when the backend goes down.
            returned = [item[4] for item in self._queue if len(item) > 4 and item[4]]
            self._queue.clear()
            for index, request_id in enumerate(returned):
                fields = {}
                if index == 0:
                    many = len(returned) > 1
                    fields["message"] = (f"Stopped before {len(returned)} queued messages ran; they were not sent."
                                         if many else "Stopped before the queued message ran; it was not sent.")
                self.em.emit("steering_update", request_id=request_id, state="returned", **fields)
        hub = getattr(self.agent, "monitors", None)
        if hub is not None and hub.pending_count():
            # Stop means stop: events keep arriving but no turn starts on them until the next
            # prompt (or /monitors wake on).
            hub.policy.pause("stopped")
            self._schedule_monitors_snapshot()
        expired = self.pending.cancel_all(
            {"decision": "no", "choice": None, "action": "cancel"})
        for rid in expired:
            self.em.emit("request_expired", id=rid)

    def _cancel_opened_sign_in(self, rid: str) -> None:
        """Cancel on a sign-in the browser already opened. Its request was answered when the browser
        opened, so stop what waits on the sign-in instead. For a plugin install that is the install's
        own cancel: an install runs beside a turn now and the turn's Stop does not reach it -- the
        editor's Cancel used to send that Stop, ending a running turn while the plugin went on
        connecting. For a sign-in some other connection asked for, it is the turn, as before."""
        server = getattr(self.ui, "mcp_input_servers", {}).get(rid)
        if server is None:
            return                                       # not a request this chat made
        install = getattr(self, "_install_cancel", None)
        if install is not None and server in getattr(self, "_installing_servers", ()):
            install.set()
            return
        self._stop_turn()

    def _install_plugin(self, cmd: dict) -> None:
        from .plugins import PluginError, _installed, connect, install, record_servers
        request_id = str(cmd.get("request_id") or "")
        name = str(cmd.get("name") or "").strip()
        try:
            accept = str(cmd.get("accept_license") or "")
            reviewed = getattr(self, "_prepared_plugins", {}).pop(name, None)
            existing = next((row for row in _installed() if row["name"] == name), None)
            if reviewed is not None:
                # The kind of account a plugin with several signs in with (Microsoft's personal or work account).
                account = cmd.get("sign_in_account") if isinstance(cmd.get("sign_in_account"), str) else ""
                record = install(reviewed, accept_license=accept, selected_servers=cmd.get("selected_servers"),
                                 sign_in_account=account)
                name = record["name"]
                self._plugin_mods_changed(record.get("mods") or [])
            elif existing is not None:
                # Connect uses exactly the installed selection, never a newly fetched package.
                record = existing
            else:
                raise PluginError("Open the plugin install review again before installing. The previous review is no longer available.")
            self.agent.reload_skills()
            failure_message = ""
            if record_servers(record) and not record.get("setup_required"):
                self.em.emit("plugin_catalog", items=self._editor_plugins(opening=name), **_request_fields(request_id))
            if record_servers(record):
                # Its own cancel, not the turn's: an install now runs beside a turn, and the turn's
                # Stop -- or a Stop pressed before the install began, still set -- is not about it.
                # Closing the chat ends it, and so does Cancel on its sign-in (_cancel_opened_sign_in).
                from .mcp import _AnyCancel
                own = threading.Event()
                self._install_cancel, self._installing_servers = own, set(record_servers(record))
                try:
                    connect(self.config, self.agent.mcp, record, input_handler=self.agent._handle_mcp_input,
                            cancel=_AnyCancel(getattr(self, "_package_cancel", None), own))
                finally:
                    self._install_cancel, self._installing_servers = None, set()
                from .plugins import missing_key_message, missing_keys
                # A plugin that waits for its key (GitHub's token) hasn't failed: its page asks for the key, beside
                # the field, so installing it is not an error to report.
                owned = record_servers(record)
                waiting = {n for n, spec in (owned.items() if isinstance(owned, dict) else ()) if missing_keys(n, spec)
                           and self.agent.mcp.failures.get(n) == missing_key_message(n, missing_keys(n, spec))}
                failure = next((self.agent.mcp.failures.get(n) for n in record_servers(record)
                                if self.agent.mcp.failures.get(n) and n not in waiting), None)
                if failure:
                    detail = str(failure)
                    # A timeout/process exit is not evidence of a vendor approval rejection.
                    # Keep the observed error; the install UI explains known prerequisites.
                    if "exited" in detail or "timed out" in detail:
                        detail = (f"{name} could not finish connecting. " + detail)
                    self.agent.mcp.failures[name] = detail
                    failure_message = detail
            connected = set(self.agent.mcp.servers)
            self._mcp_connections_changed(set(record_servers(record)) & connected)
            items = self._editor_plugins(connected=connected)
            def terminal():
                if failure_message:
                    self.em.emit("command_rejected", command="install_plugin", reason="plugin", request_id=request_id, message=failure_message)
                self.em.emit("plugin_catalog", items=items, **_request_fields(request_id))
            return terminal
        except (PluginError, OSError, StopIteration, ValueError) as exc:
            message = str(exc)
            return lambda: self.em.emit("command_rejected", command="install_plugin", reason="plugin", request_id=request_id, message=message)

    def _plugin_mods_changed(self, names) -> None:
        """A plugin's mods were installed (allowed by the install) or removed with it: this chat's mods start or stop
        them now, rather than at the next session."""
        host = getattr(self.agent, "mods", None)
        if host is None or not names:
            return
        try:
            for name in names:
                host.reload(name)                       # stops it; starts it again only if it is there and allowed
        except Exception:                                # noqa: BLE001 -- the plugin is installed either way
            pass

    def _plugin_key(self, cmd: dict):
        """Save or remove a plugin's key; answered with plugin_operation (never the key) and the plugin list."""
        from . import plugins
        request, action = str(cmd.get("request_id") or ""), cmd["type"]
        name, server, env = str(cmd.get("name") or ""), str(cmd.get("server") or ""), str(cmd.get("env") or "")
        try:
            if action == "set_plugin_key":
                result = plugins.save_key(self.config, self.agent.mcp, name, str(cmd.get("key") or ""), server=server,
                                          env=env, input_handler=self.agent._handle_mcp_input)
            else:
                result = plugins.remove_key(self.config, self.agent.mcp, name, server=server, env=env,
                                            input_handler=self.agent._handle_mcp_input)
            items = self._editor_plugins()
        except (plugins.PluginError, OSError, ValueError) as exc:
            message = str(exc)
            return lambda: self.em.emit("command_rejected", command=action, reason="plugin", request_id=request,
                                        message=message)

        def terminal():
            self.em.emit("plugin_operation", request_id=request, action=action, name=name,
                         message=result["message"])
            self.em.emit("plugin_catalog", request_id=request, items=items)
        return terminal

    def _plugin_sign_in_scopes(self, cmd: dict):
        """Save what a plugin's sign-in may do; with sign_in_again, sign in with it now (answered like Connect)."""
        from . import plugins
        request, name = str(cmd.get("request_id") or ""), str(cmd.get("name") or "")
        reject = lambda message: (lambda: self.em.emit(  # noqa: E731
            "command_rejected", command="set_plugin_sign_in_scopes", reason="plugin", request_id=request,
            message=message))
        try:
            result = plugins.set_sign_in_scopes(name, list(cmd.get("scopes") or []))
            if not cmd.get("sign_in_again"):
                items = self._editor_plugins()

                def saved():
                    self.em.emit("plugin_operation", request_id=request, action="set_plugin_sign_in_scopes",
                                 name=name, message=result["message"])
                    self.em.emit("plugin_catalog", request_id=request, items=items)
                return saved
            self.em.emit("plugin_catalog", items=self._editor_plugins(opening=name), request_id=request)
            from .mcp import _AnyCancel
            own = threading.Event()
            record, server, _sign_in, _choices = plugins._sign_in_entry(name)
            self._install_cancel, self._installing_servers = own, {server}
            try:
                outcome = plugins.sign_in_again(self.config, self.agent.mcp, name,
                                                input_handler=self.agent._handle_mcp_input,
                                                cancel=_AnyCancel(getattr(self, "_package_cancel", None), own))
            finally:
                self._install_cancel, self._installing_servers = None, set()
            if outcome["kept"]:
                failure = ((outcome["failure"].rstrip(".") or "The new sign-in didn't finish")
                           + ". Your sign-in from before is still there and keeps what it had.")
            else:
                failure = "" if server in self.agent.mcp.servers else str(self.agent.mcp.failures.get(server) or "")
            items = self._editor_plugins(connected=set(self.agent.mcp.servers))

            def signed_in():
                if failure:
                    reject(failure)()
                self.em.emit("plugin_catalog", request_id=request, items=items)
            return signed_in
        except (plugins.PluginError, OSError, ValueError) as exc:
            return reject(str(exc))

    def _plugin_operation(self, cmd: dict) -> None:
        from . import plugins, plugin_registry
        request = str(cmd.get("request_id", ""))
        action = cmd["type"]
        name = str(cmd.get("name", ""))
        try:
            if action == "inspect_plugin":
                item = plugins.prepare_plugin(name)
                if not hasattr(self, "_prepared_plugins"): self._prepared_plugins = {}
                if len(self._prepared_plugins) >= 16: self._prepared_plugins.pop(next(iter(self._prepared_plugins)))
                self._prepared_plugins[name] = item
                return lambda: self.em.emit("plugin_preview", request_id=request, item=item)
            if action == "list_plugin_marketplaces":
                self.em.emit("plugin_marketplaces", request_id=request,
                             items=plugin_registry.list_marketplaces(plugins.PLUGIN_HOME))
                return
            message, path = "", ""
            removed_servers = []
            if action == "uninstall_plugin":
                result = plugins.uninstall(name, config=self.config, manager=self.agent.mcp)
                removed_servers = result["removed_servers"]
                self._plugin_mods_changed(result.get("removed_mods") or [])
                self.agent.reload_skills()
                self._emit_skill_catalog(request)
                self._emit_mcp_servers(request)
                message = "Plugin uninstalled."
                if result.get("signed_out"):
                    message += " " + " ".join(result["signed_out"])
                if result["retained_servers"]:
                    message += " Kept shared or edited MCP servers: " + ", ".join(result["retained_servers"])
            elif action in ("add_plugin_marketplace", "refresh_plugin_marketplace"):
                source = str(cmd.get("source", ""))
                if action == "refresh_plugin_marketplace":
                    row = next((r for r in plugin_registry.list_marketplaces(plugins.PLUGIN_HOME) if r["name"]==name), None)
                    if row is None: raise plugins.PluginError("Marketplace not found")
                    source = row["source"]
                row = plugin_registry.add_marketplace(plugins.PLUGIN_HOME, source, refresh=action.startswith("refresh"))
                message = "Marketplace ready. Installed packages keep their reviewed versions."
            elif action == "remove_plugin_marketplace":
                plugin_registry.remove_marketplace(plugins.PLUGIN_HOME, name)
                message = "Marketplace removed. Installed plugins are unchanged."
            elif action == "create_plugin":
                path = str(plugin_registry.create_plugin(plugins.PLUGIN_HOME, name,
                           cmd.get("display_name", ""), cmd.get("description", "")))
                message = "Plugin created. Edit its skill, then install it from Personal in the directory."
            # Everything above has already committed to disk. Reading the catalog back is a
            # separate act that fails on its own -- one unreadable marketplace cache is enough --
            # and letting it fall into the handler below reported a completed uninstall as
            # command_rejected. The editor gates clearUninstalledPluginServers on plugin_operation,
            # so it kept the connector's ownership row and its bearer in SecretStorage and put the
            # server back on the next backend generation, while the retry answered "Plugin is not
            # installed". Report what actually happened, and name the catalog as the part that
            # could not be re-read.
            catalog_error, items, markets = "", None, None
            try:
                items = self._editor_plugins()
                markets = plugin_registry.list_marketplaces(plugins.PLUGIN_HOME)
            except (plugins.PluginError, OSError, ValueError) as exc:
                catalog_error = str(exc)
            def terminal():
                self.em.emit("plugin_operation", request_id=request, action=action, name=name, path=path,
                             message=(f"{message} The plugin list could not be re-read: {catalog_error}"
                                      ).strip() if catalog_error else message,
                             removed_servers=removed_servers)
                if items is not None:
                    self.em.emit("plugin_catalog", request_id=request, items=items)
                if markets is not None:
                    self.em.emit("plugin_marketplaces", request_id=request, items=markets)
            return terminal
        except (plugins.PluginError, OSError, ValueError) as exc:
            message = str(exc)
            return lambda: self.em.emit("command_rejected", request_id=request, command=action, reason="plugin", message=message)

    def _dispatch(self, cmd: dict) -> None:
        problem = command_error(cmd)
        if problem:
            safe_command = redact_value(
                str(cmd.get("type") or ""), secret_values(getattr(self, "config", None)))
            self.em.emit("command_rejected", command=safe_command[:128],
                         reason="invalid_command", message=f"invalid command: {problem}",
                         **(_request_fields(cmd.get("request_id")) if
                            (cmd.get("type") == "list_prompt_pips" or
                             (cmd.get("type") == "prompt" and "pip_references" in cmd)) and
                            isinstance(cmd.get("request_id"), str) and 0 < len(cmd["request_id"]) <= 128 else {}))
            return
        t = cmd.get("type")
        request_id = None
        if t in _OPTIONALLY_CORRELATED_COMMANDS and "request_id" in cmd:
            request_id = str(cmd.get("request_id") or "")
            if not request_id or len(request_id) > 128:
                self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                             message="request_id must contain 1-128 characters")
                return

        if self._busy() and t in _BUSY_MUTATIONS and not self._yield_wake_turn():
            # A running turn keeps the folders it started with, and the next one gets these: the grant
            # waits for the end of this turn, before anything queued behind it starts. Refused instead,
            # an editor that sent it as one turn ended (its queue's next turn already running) drew the
            # refusal in the chat, naming the command, and a queue kept running on the old grant.
            if t == "set_workspace_roots":
                if self._hold_workspace_roots(cmd, request_id):
                    return
            else:
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="That can't be done while a reply is running. Stop it or wait for it to finish.",
                             **_request_fields(request_id))
                return

        if t in ("pips_control", "pips_enable", "pips_runtime"):
            self._queue_pips_command(cmd)
            return

        if t == "pip_desktop":
            self._pip_desktop(cmd)
            return

        if t == "dgc_browser_screen":
            self._dgc_browser_screen(cmd)
            return

        if t in ("images_list", "images_update", "images_generate", "images_library"):
            self._images_command(cmd)
            return

        if t in self._VIDEOS_COMMANDS:
            self._videos_command(cmd)
            return

        if t in self._FAVORITES_COMMANDS:
            self._favorites_command(cmd)
            return

        if t in self._ROUTER_COMMANDS:
            self._router_command(cmd)
            return

        if t == "list_prompt_pips":
            from .pip_references import discover
            from .workspace_registry import RegistryError
            try:
                session = getattr(self.agent, "session_file", None)
                result = discover(self.config, session.stem if session else "",
                                  **{key: cmd[key] for key in ("query", "after", "limit") if key in cmd})
                self.em.emit("prompt_pips", request_id=request_id, **result)
            except (RegistryError, OSError) as exc:
                self.em.emit("command_rejected", command=t, reason=getattr(exc, "code", "pip_reference_unavailable"),
                             message=(str(exc) if isinstance(exc, RegistryError) else
                                      "The local Pip reference snapshot is unavailable."),
                             **_request_fields(request_id))
            return

        if t == "composio_connection":
            # Compatibility reply for an old webview. No fixed provider schema or
            # setup RPC is supported; app authorization belongs in Composio.
            self.em.emit("composio_connection", request_id=request_id, toolkit=cmd["toolkit"],
                         status="error", message="Manage app connections in Composio For You → Connect Apps.")
            return
        if t == "start_goal":
            # A monitor wake turn yields to a goal like any other mutation; only real work keeps
            # the turn and takes the live path below. Outside the lock: the yield waits for idle.
            if self._busy():
                self._yield_wake_turn()
            # Validate and persist the whole prepared request while no other foreground work can
            # take the turn slot. A rejected selection must not replace the standing goal.
            with self._turn_state_lock():
                text = cmd["text"].strip()
                inputs = {key: cmd[key] for key in ("skills", "templates", "images", "context") if key in cmd}
                pasted = inputs.get("images") if isinstance(inputs.get("images"), list) else []
                mentioned = self._editor_image_mentions(inputs.get("context"), pasted)
                if mentioned is not None and mentioned.images:
                    inputs["images"] = [*pasted, *mentioned.images]
                if self._busy():
                    queued = self.agent.queue_goal_replacement(cmd["text"],
                        expected_goal_id=cmd.get("expected_goal_id", ""), request_id=request_id or "",
                        token_budget=cmd.get("token_budget"),
                        inputs=inputs,
                        on_queued=lambda: self.em.emit("prompt_accepted", request_id=request_id, state="steered"))
                    if not queued:
                        self.em.emit("command_rejected", command=t, reason="goal_not_queued",
                                     message=self.agent._last_persist_error,
                                     **_request_fields(request_id))
                    return
                if "expected_goal_id" in cmd:
                    current_id = self.agent.goal_snapshot().get("id", "") if self.agent.goal else ""
                    if cmd["expected_goal_id"] != current_id:
                        self.em.emit("command_rejected", command=t, reason="goal_changed",
                                     message="The standing goal changed. Review it before replacing it.",
                                     **_request_fields(request_id))
                        return
                if not text or not self.agent.set_goal(text, replace=True, token_budget=cmd.get("token_budget"), inputs=inputs):
                    self.em.emit("command_rejected", command=t, reason="invalid_goal",
                                 message=self.agent._last_persist_error or "Enter a goal objective.",
                                 **_request_fields(request_id))
                    return
                # Match the optimistic goal row even when --tokens was stripped by the host.
                # Worker turn_start can arrive before prompt_accepted.
                first = getattr(self.agent, "goal_first_prompt", None)
                state, _ = self._start_turn(first(text) if callable(first) else text, request_id=request_id)
                if state != "started":
                    self.agent.update_goal("paused", reason="The first turn could not start")
                    self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                                 message="The goal was saved as paused because its first turn could not start.",
                                 **_request_fields(request_id))
                    return
                self.em.emit("prompt_accepted", request_id=request_id, state=state)

        elif t in ("get_workspace_changes", "get_workspace_change", "get_chat_changes", "get_chat_change"):
            from .editor_changes import EditorChanges
            if getattr(self, "_editor_inspection", None) is None:
                self._editor_inspection = EditorChanges(self.config.project_root, self.em.emit)
                if hasattr(self, "_editor_inspection_roots"):
                    self._editor_inspection.set_roots(self._editor_inspection_roots,
                                                      scan=getattr(self, "_editor_scan_roots", None))
            if t in ("get_chat_changes", "get_chat_change"):
                self._editor_inspection.request(dict(cmd), journal=self.agent.chat_changes,
                    session_id=self.agent.session_file.stem if self.agent.session_file else "")
            else:
                self._editor_inspection.request(dict(cmd))

        elif t == "prompt":
            text = str(cmd.get("text", ""))
            display_text = text
            from .prompt_display import checked_mentions
            display_mentions = checked_mentions(cmd.get("display_mentions"), text)
            pip_references = None
            if "pip_references" in cmd:
                from .pip_references import resolve
                from .workspace_registry import RegistryError
                try:
                    if cmd.get("answers") or not text.strip():
                        raise RegistryError("invalid_pip_references", "Write a chat message for the selected Pips. Question replies cannot carry Pip references.")
                    session = getattr(self.agent, "session_file", None)
                    pip_references = resolve(self.config, session.stem if session else "", cmd["pip_references"])
                except (RegistryError, OSError) as exc:
                    self.em.emit("command_rejected", command=t, reason=getattr(exc, "code", "pip_reference_unavailable"),
                                 message=(str(exc) if isinstance(exc, RegistryError) else
                                          "The local Pip reference snapshot is unavailable."),
                                 **_request_fields(request_id))
                    return
            # A prompt that says which questions it answers is an answer, not a new instruction.
            # The tag is required: a follow-up typed while a question happens to be open is an
            # ordinary message, and recording it as an answer would corrupt the transcript in a
            # way nothing later can tell apart.
            tagged = cmd.get("answers")
            if isinstance(tagged, list) and tagged:
                resolved = 0
                deferred = ""
                for entry in tagged[:4]:
                    ask_id = str((entry or {}).get("ask_id") or "") if isinstance(entry, dict) else ""
                    if not ask_id:
                        continue
                    if self.agent.resolve_open_ask(ask_id, "answered", text):
                        resolved += 1
                    elif not deferred:
                        # Still open, but its turn has ended, so there is no running turn to steer
                        # the answer into. That is the ORDINARY case now that a card outlives its
                        # turn, and it used to end here with the answer discarded.
                        deferred = self.agent.defer_open_ask(ask_id, text)
                if resolved:
                    # No prompt_accepted here: ask_resolved (emitted by resolve_open_ask) already
                    # tells every client the question closed and with what. Widening that event's
                    # state enum would change an existing event, which is the one change an
                    # un-opted-in client cannot survive.
                    return
                if not deferred:
                    self.em.emit("command_rejected", command=t, reason="unknown_ask",
                                 message="no open question with that id; it was already answered "
                                         "or skipped",
                                 **_request_fields(request_id))
                    return
                # Falls through as an ordinary prompt, quoting the question it answers.
                text = deferred
            if cmd.get("output") and cmd.get("output") != "auto":
                # The Output chip: what this prompt's reply should make. Kept by its request id so a queued
                # prompt keeps its own choice, and applied when its turn runs (_run_turn_queue).
                self.__dict__.setdefault("_turn_outputs", {})[str(request_id or "")] = str(cmd["output"])
            if len(text) > _MAX_PROMPT_CHARS:
                self.em.emit("command_rejected", command=t, reason="prompt_too_large",
                             message=f"prompt exceeds the {_MAX_PROMPT_CHARS}-character limit",
                             **_request_fields(request_id))
                return
            workflow = None
            if "workflow" in cmd:
                from .workflows import prepare_workflow
                try:
                    workflow = prepare_workflow(cmd["workflow"], text, self.agent)
                    if not workflow.prompt:
                        raise ValueError("Enter a task to plan, or use /plan to enter plan mode without sending a prompt.")
                    text = workflow.prompt
                    if len(text) > _MAX_PROMPT_CHARS:
                        raise ValueError("The prepared workflow exceeds the prompt size limit; shorten the request.")
                except ValueError as exc:
                    self.em.emit("command_rejected", command=t, reason="invalid_workflow",
                                 message=str(exc), **_request_fields(request_id))
                    return
            if "skills" in cmd or "templates" in cmd:
                from .composer import compose_prompt
                from .skills import discover_skills, explicit_skill_instructions, format_skill_instructions
                try:
                    # Discovery is a separate snapshot: do not mutate the active turn's catalog
                    # while preflighting a queued prompt. A deleted/disabled selection must be
                    # rejected before acknowledging the draft or changing workflow permissions.
                    catalog = discover_skills(self.config.project_root,
                                              disabled_names=self.config.get("disabled_skills", []))
                    text = compose_prompt(text, skills=cmd.get("skills"),
                                          templates=cmd.get("templates"), catalog=catalog,
                                          project_root=self.config.project_root)
                    context_size = getattr(self.agent, "context_size", None)
                    allowance = min(96_000, max(4_000, context_size() * 2)) if callable(context_size) else 96_000
                    format_skill_instructions(explicit_skill_instructions(catalog, text), allowance)
                except ValueError as exc:
                    self.em.emit("command_rejected", command=t, reason="invalid_selection",
                                 message=str(exc), **_request_fields(request_id))
                    return
            try:
                # Inline images keep the small ceiling the 4 MiB frame forces on them; spooled
                # ones are files and are bounded by what a model can actually be sent.
                images = validate_image_data_uris(
                    cmd.get("images"), maximum_file_bytes=MAX_EDITOR_IMAGE_TOTAL_BYTES,
                    maximum_total_bytes=MAX_EDITOR_IMAGE_TOTAL_BYTES)
                spooled = cmd.get("spooled_images")
                if spooled:
                    # Only touch the spool when a prompt actually uses it: building it on every
                    # prompt meant a mkdir per message and, for a Backend assembled without a
                    # config (the unit harness does exactly that), an AttributeError.
                    images = tuple(images) + read_spooled_images(spooled, self._image_spool())
            except ValueError as exc:
                from .photos import PhotoError
                # A photo DGC could not prepare says what to do in its own sentence.
                self.em.emit("command_rejected", command=t, reason="invalid_images",
                             message=str(exc) if isinstance(exc, PhotoError) else f"prompt images rejected: {exc}",
                             **_request_fields(request_id))
                return
            if images and delegated(self.config):
                self.em.emit("command_rejected", command=t, reason="unsupported_images",
                             message="Subscription CLI delegation does not support DGC image attachments. Use a native vision model.",
                             **_request_fields(request_id))
                return
            context = cmd.get("context")            # typed editor resources; bounded in _start_turn
            # An image attached by @-mention, drag or Add File to Chat arrives as a path, which a
            # model cannot look at: attach its pixels, as the terminal's @file.png does. (A delegated
            # CLI keeps the path, and reads the file itself.)
            mentioned = self._editor_image_mentions(context, images)
            if mentioned is not None:
                images = (*images, *mentioned.images)
            if isinstance(context, list) and any(isinstance(item, dict) and item.get("type") == "mcp_context" for item in context):
                safe = redact_value(context, secret_values(self.config))
                formatted = _format_editor_context(safe)
                retained = json.loads(formatted.split("\n", 2)[1]) if formatted else []
                if any(not any(row.get("type") == "mcp_context" and row.get("server") == item.get("server")
                               and row.get("uri") == item.get("uri") and row.get("text") == item.get("text")
                               for row in retained) for item in safe
                       if isinstance(item, dict) and item.get("type") == "mcp_context"):
                    self.em.emit("command_rejected", command=t, reason="invalid_selection",
                                 message="The selected MCP context exceeds the attachment limit. Remove an attachment or choose a smaller resource.",
                                 **_request_fields(request_id))
                    return
            if text.startswith("/"):               # render a custom slash-command template
                parts = text[1:].split(None, 1)
                custom = discover_commands(self.config.project_root)
                if parts and parts[0] in custom:
                    text = render_command(custom[parts[0]], parts[1] if len(parts) > 1 else "",
                                          self.config.project_root) or text
            if workflow:
                from .workflows import activate_workflow
                with self._turn_state_lock():
                    if getattr(self, "_worker", None) or getattr(self, "_foreground_worker", None):
                        self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                                     message="Wait for the current turn to finish before starting a plan, review, or project guide.",
                                     **_request_fields(request_id))
                        return
                    activate_workflow(workflow, self.agent)
                    self.em.emit("mode_changed", mode=self.agent.mode,
                                 workspace_trusted=self.workspace_trusted)
                    state, count = self._start_turn(text, images, context,
                        **({"pip_references": pip_references} if pip_references else {}),
                        **({"display_mentions": display_mentions}
                           if display_mentions and text == display_text else {}))
            else:
                # The request id travels with a queued prompt so close() can hand it back if the
                # backend stops before it runs; the delivery mode only when the editor chose one.
                state, count = self._start_turn(text, images, context,
                    **({"pip_references": pip_references} if pip_references else {}),
                    **({"display_mentions": display_mentions}
                       if display_mentions and text == display_text else {}),
                    **({"request_id": request_id} if request_id else {}),
                    **({"delivery": cmd["delivery"]} if "delivery" in cmd else {}))
            if request_id and state in ("started", "queued"):
                # A turn DGC started itself (a check-in, a monitor's event) stops for the person: their message runs
                # next. Said as that, not as a refusal ("this operation cannot accept live steering").
                yielded = state == "queued" and getattr(self, "_wake_yield", False) is True
                said = ("DGC's own check-in turn stops at its next step, and your message runs right after."
                        if yielded else "Queued for the next turn; this operation cannot accept live steering.")
                self.em.emit("prompt_accepted", request_id=request_id, state=state,
                             **({"message": said} if state == "queued" and cmd.get("delivery") == "steer" else {}))
            if state == "queued":
                self.em.emit("queued", count=count, text=text)
            elif state == "full":
                self.em.emit("command_rejected", command=t, reason="queue_full", count=count,
                             message=("follow-up queue reached its count or aggregate byte limit "
                                      f"({count} queued); cancel it or wait for a turn to finish"),
                             **_request_fields(request_id))
            elif state == "busy":
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="a foreground operation is running; cancel or wait for it to finish",
                             **_request_fields(request_id))
            elif state == "duplicate":
                self.em.emit("command_rejected", command=t, reason="duplicate_request",
                             message="This follow-up is already awaiting delivery.", **_request_fields(request_id))

        elif t == "steer_queued":
            ids = cmd.get("request_ids")
            if (not isinstance(ids, list) or not 1 <= len(ids) <= _MAX_QUEUED_TURNS
                    or not all(isinstance(i, str) and 0 < len(i) <= 200 for i in ids)):
                self.em.emit("command_rejected", command=t, reason="invalid_request",
                             message="Name the queued messages to steer with.", **_request_fields(request_id))
                return
            moved, why = self._steer_queued(ids)
            if not moved:
                self.em.emit("command_rejected", command=t, reason="not_steerable", message=why,
                             **_request_fields(request_id))
        elif t == "queue_remove":
            queued_id = cmd.get("queued_id")
            if not isinstance(queued_id, str) or not 0 < len(queued_id) <= 200:
                self.em.emit("command_rejected", command=t, reason="invalid_request",
                             message="Name the queued message to remove.", **_request_fields(request_id))
                return
            if not self._queue_remove(queued_id):
                self.em.emit("command_rejected", command=t, reason="not_queued",
                             message="That message is no longer waiting in the queue.",
                             **_request_fields(request_id))
        elif t == "queue_reorder":
            order = cmd.get("order")
            if (not isinstance(order, list) or not 1 <= len(order) <= _MAX_QUEUED_TURNS
                    or not all(isinstance(i, str) and 0 < len(i) <= 200 for i in order)):
                self.em.emit("command_rejected", command=t, reason="invalid_request",
                             message="Name the queued messages in their new order.", **_request_fields(request_id))
                return
            self._queue_reorder(order)
        elif t == "slash_command":
            text = str(cmd.get("text") or "").strip()
            parts = text[1:].split(None, 1) if text.startswith("/") else []
            custom = discover_commands(self.config.project_root)
            if not parts or parts[0] not in custom:
                self.em.emit("error", message=f"unknown command: {text or '/'}")
                return
            rendered = render_command(custom[parts[0]], parts[1] if len(parts) > 1 else "",
                                      self.config.project_root)
            if not rendered:
                self.em.emit("error", message=f"custom command /{parts[0]} is empty")
            else:
                state, count = self._start_turn(rendered)
                if state == "queued":
                    self.em.emit("queued", count=count, text=text)
                elif state == "full":
                    self.em.emit("command_rejected", command=t, reason="queue_full", count=count,
                                 message=(f"follow-up queue is full ({_MAX_QUEUED_TURNS}); "
                                          "cancel it or wait for a turn to finish"))
                elif state == "busy":
                    self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                                 message="a foreground operation is running; cancel or wait for it to finish")

        elif t == "list_mcp_tools":
            request_id = str(cmd.get("request_id") or "")
            offset = cmd.get("offset", 0)
            limit = cmd.get("limit", 50)
            if not request_id or len(request_id) > 128:
                self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                             message="request_id must contain 1-128 characters")
                return
            if offset < 0 or offset > 1_000_000 or limit < 1 or limit > _MAX_MCP_LIST_LIMIT:
                self.em.emit("command_rejected", command=t, reason="invalid_page",
                             message=(f"offset must be 0-1000000 and limit 1-"
                                      f"{_MAX_MCP_LIST_LIMIT}"))
                return
            if not self._start_foreground_worker(
                    lambda: self._list_mcp_tools(request_id, offset, limit), label="mcp-list"):
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="a prompt or MCP operation is already running; cancel or wait")

        elif t == "call_mcp_tool":
            request_id = str(cmd.get("request_id") or "")
            name = str(cmd.get("name") or "")
            call_id = str(cmd.get("call_id") or f"mcp:{request_id}")
            arguments = cmd.get("arguments")
            if not request_id or len(request_id) > 128:
                self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                             message="request_id must contain 1-128 characters")
                return
            if not call_id or len(call_id) > 128:
                self.em.emit("command_rejected", command=t, reason="invalid_call_id",
                             message="call_id must contain 1-128 characters")
                return
            if not name.startswith("mcp__") or len(name) > 512:
                self.em.emit("command_rejected", command=t, reason="invalid_mcp_route",
                             message="name must be an exact bounded mcp__server__tool route")
                return
            route_check = getattr(self.agent.mcp, "has_route", None)
            if not callable(route_check) or not route_check(name):
                self.em.emit("mcp_call_complete", request_id=request_id, call_id=call_id,
                             name=name, status="error",
                             output="error: route is not in the connected MCP tool catalog")
                return
            if _json_payload_bytes(arguments) > _MAX_MCP_ARGUMENT_BYTES:
                self.em.emit("command_rejected", command=t, reason="arguments_too_large",
                             message=("MCP arguments must be valid JSON within the "
                                      f"{_MAX_MCP_ARGUMENT_BYTES}-byte limit"))
                return
            if not self._start_foreground_worker(
                    lambda: self._call_mcp_tool(request_id, call_id, name, arguments),
                    label="mcp-call"):
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="a prompt or MCP operation is already running; cancel or wait")

        elif t in ("list_mcp_context", "get_mcp_context"):
            if (len(cmd["server"]) > 128 or len(cmd["kind"]) > 32
                    or len(str(cmd.get("identifier", ""))) > 4096
                    or len(json.dumps(cmd.get("arguments", {}))) > 32_000):
                self.em.emit("command_rejected", command=t, reason="invalid_mcp_context",
                             message="MCP context selection exceeds its input limit", request_id=cmd["request_id"])
                return
            if not self._start_foreground_worker(lambda: self._mcp_context_operation(cmd), label="mcp-context"):
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="A turn or MCP operation is already running; cancel or wait", request_id=cmd["request_id"])

        elif t == "list_skills":
            request_id = str(cmd.get("request_id") or "")
            if not request_id or len(request_id) > 128:
                self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                             message="request_id must contain 1-128 characters")
                return
            self._emit_skill_catalog(request_id)

        elif t == "get_skill":
            request_id = str(cmd.get("request_id") or "")
            self._emit_skill_detail(request_id, str(cmd.get("name") or ""))

        elif t == "reload_skills":
            request_id = str(cmd.get("request_id") or "")
            self.agent.skills = discover_skills(self.config.project_root,
                                                disabled_names=self.config.get("disabled_skills", []))
            if hasattr(getattr(self.agent, "ctx", None), "skills"):
                self.agent.ctx.skills = self.agent.skills
            self._emit_skill_catalog(request_id)

        elif t in ("create_skill", "install_skill"):
            from .skill_packages import create_skill, install_skill
            request_id = str(cmd.get("request_id") or "")
            try:
                scope = cmd.get("scope", "project")
                if t == "create_skill":
                    result = create_skill(self.config, cmd["name"], cmd.get("description", ""), scope)
                else:
                    result = install_skill(self.config, cmd["source"], scope,
                                           allow_external=cmd.get("allow_external", False))
                self.agent.reload_skills()
                self._emit_skill_catalog(request_id)
                self.em.emit("skill_package", request_id=request_id, name=result["name"],
                             path=result["path"], operation=t, files=result["files"])
            except (OSError, ValueError) as exc:
                self.em.emit("command_rejected", command=t, reason="invalid_skill", request_id=request_id,
                             message=str(exc))

        elif t == "set_skill_enabled":
            from .skills import set_skill_enabled
            request_id = str(cmd.get("request_id") or "")
            try:
                updated = set_skill_enabled(self.config, str(cmd.get("name") or ""), cmd.get("enabled"))
                # Rebind; never clear() then update(). _dispatch runs on the stdin reader thread
                # while a turn reads this same dict on the worker: _skill_catalog() builds every
                # model request from it and _drain_steer re-matches skills mid-turn, both as
                # Python-level comprehensions preemptible at every entry. Emptying the dict under
                # one of them surfaced as "Turn failed - dictionary changed size during iteration",
                # and the quiet half dropped the skill tool and the whole Skills section from that
                # request. A reader already iterating finishes on the old dict; the next one takes
                # the new dict whole.
                #
                # The command stays out of _BUSY_MUTATIONS deliberately -- a switch only changes
                # what the NEXT prompt may load, and the settings tab has no busy guard to stop the
                # click -- so this has to be SAFE rather than refused. reload_skills can use
                # clear()+update() precisely because it is refused while a turn runs.
                # ctx.skills is the same object the skill tool reads, so it moves with it.
                self.agent.skills = updated
                if getattr(self.agent, "ctx", None) is not None:
                    self.agent.ctx.skills = self.agent.skills
                self._emit_skill_catalog(request_id)
                # No plugin_catalog here. set_skill_enabled is the one command older than that
                # event, so this was the only place a 0.45.0 answer could reach a 0.44.1 panel --
                # which keeps the connection and prints "skipped a backend event it does not handle
                # yet", a red alert read aloud over TTS, beside a switch that actually worked. Every
                # other plugin_catalog answers a command only a plugin-aware client sends.
                #
                # Reading the catalog back also fails on its own: PluginError is a ValueError, so
                # one unreadable marketplace root or a truncated installed.json landed in the
                # handler below and reported a toggle that had already committed to disk and to the
                # live agent as reason="invalid_skill", naming a file the skill has nothing to do
                # with -- while the settings switch, which renders from plugin_catalog alone,
                # reverted to its stale value. The settings tab asks for its own refresh after the
                # toggle (panel.ts, skillToggle); commands share one ordered pipe, so it arrives
                # after this one has been applied.
            except ValueError as exc:
                self.em.emit("command_rejected", command=t, reason="invalid_skill", request_id=request_id,
                             message=str(exc))

        elif t == "list_docs":
            self._emit_docs(str(cmd.get("request_id") or ""))

        elif t == "get_doc":
            self._emit_doc(str(cmd.get("request_id") or ""), str(cmd.get("id") or ""))

        elif t == "get_image":
            image_request = cmd.get("request_id")
            if not isinstance(image_request, str) or not 1 <= len(image_request) <= 128:
                self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                             message="request_id must contain 1-128 characters")
            else:
                self._request_image(image_request, cmd.get("ref"))

        elif t == "library_picture":
            # Save to Library on a picture in the chat (capability library_picture): answered by one library_picture
            # event, off the command reader (a picture is read and hashed).
            picture_request = cmd.get("request_id")
            if not isinstance(picture_request, str) or not 1 <= len(picture_request) <= 128:
                self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                             message="request_id must contain 1-128 characters")
            else:
                threading.Thread(target=self._serve_library_picture, args=(picture_request, dict(cmd)),
                                 name="dgc-library-picture", daemon=True).start()

        elif t == "get_usage_limits":
            # The usage meter's numbers (dgc/usage_limits.py): every source's latest, read from DGC's home.
            from . import usage_limits
            self.em.emit("usage_limits", request_id=str(cmd["request_id"])[:128], limits=usage_limits.snapshot(),
                         route=self._usage_route())

        elif t in ("get_usage", "get_pip_usage_report"):
            usage_request = str(cmd.get("request_id") or "")
            usage_system = str(cmd.get("system") or "").strip()
            if not usage_request or len(usage_request) > 128:
                self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                             message="request_id must contain 1-128 characters")
            elif len(usage_system) > 300 or any(ord(c) < 32 or ord(c) == 127 for c in usage_system):
                self.em.emit("command_rejected", command=t, reason="invalid_system", request_id=usage_request,
                             message="system must be a system's id or name (at most 300 characters)")
            elif t == "get_usage":
                self._emit_usage(usage_request, str(cmd["range"]), usage_system)
            else:
                self._emit_pip_usage(usage_request, str(cmd["range"]), usage_system)

        elif t == "list_mcp_servers":
            self._emit_mcp_servers(str(cmd.get("request_id") or ""))

        elif t == "mcp_command":
            if not self._start_foreground_worker(lambda: self._mcp_command(cmd), label="mcp-command"):
                self.em.emit("command_rejected", command=t, reason="turn_in_progress", request_id=cmd["request_id"],
                             message="A turn or MCP operation is already running; cancel or wait")

        elif t in ("set_mcp_enabled", "reconnect_mcp_server"):
            if not self._start_foreground_worker(lambda: self._mcp_control(cmd), label="mcp-connection"):
                self.em.emit("command_rejected", command=t, reason="turn_in_progress", request_id=cmd["request_id"],
                             message="A turn or MCP operation is already running; cancel or wait")

        elif t == "upsert_mcp_server":
            if cmd.get("interactive"):
                if not self._start_foreground_worker(lambda: self._upsert_mcp_server(
                        cmd["request_id"], cmd["name"], cmd["runtime"], cmd["persisted"],
                        interactive=True, connector=cmd.get("connector", ""), accept_license=cmd.get("accept_license", "")), label="mcp-connection"):
                    self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                                 request_id=cmd["request_id"], message="A turn or MCP operation is already running")
            else:
                self._upsert_mcp_server(
                    str(cmd.get("request_id") or ""), str(cmd.get("name") or ""),
                    cmd.get("runtime"), cmd.get("persisted"), connector=cmd.get("connector", ""), accept_license=cmd.get("accept_license", ""))

        elif t == "remove_mcp_server":
            request_id = str(cmd.get("request_id") or "")
            name = str(cmd.get("name") or "")
            if not _MCP_NAME_RE.fullmatch(name):
                self._emit_mcp_servers(
                    request_id, "server name must use 1-64 letters, digits, ., _, or -")
                return
            from . import connectors, plugins
            try:
                # Also undo connector ownership when the editor compensates a failed secret save.
                connectors.forget(self.config, name)
            except (plugins.PluginError, OSError, ValueError) as exc:
                self._emit_mcp_servers(request_id, str(exc))
                return
            servers = dict(self.config.get("mcp_servers", {}) or {})
            servers.pop(name, None)
            self.config.set("mcp_servers", servers)
            if hasattr(self.config, "drop_mcp_secrets"):
                self.config.drop_mcp_secrets(name)
            live = self.agent.mcp.servers.pop(name, None)
            self.agent.mcp.failures.pop(name, None)
            if live is not None:
                live.stop()
            self.agent.mcp._rebuild_routes()
            getattr(self.agent.mcp, "_runtime_specs", {}).pop(name, None)
            disabled = self.config.get("disabled_mcp_servers", [])
            if isinstance(disabled, list) and name in disabled:
                self.config.set("disabled_mcp_servers", [value for value in disabled if value != name])
            getattr(self.agent.mcp, "disabled_names", set()).discard(name)
            from . import plugin_signin
            signed_out = plugin_signin.forget(name)
            if signed_out["message"]:
                self.em.emit("info", message=f"{name}: {signed_out['message']}")
            self._emit_mcp_servers(request_id)

        elif t == "reload_mcp_servers":
            request_id = str(cmd.get("request_id") or "")
            self.agent.mcp.stop_all()
            servers = (self.config.mcp_runtime_servers()
                       if hasattr(self.config, "mcp_runtime_servers")
                       else self.config.get("mcp_servers", {}))
            self.agent.mcp.connect_all(servers, startup=True)
            self._emit_mcp_servers(request_id)

        elif t == "list_permissions":
            self._emit_permissions(str(cmd.get("request_id") or ""))

        elif t in ("add_permission_rule", "remove_permission_rule"):
            request_id = str(cmd.get("request_id") or "")
            action, rule = str(cmd.get("action") or ""), str(cmd.get("rule") or "").strip()
            try:
                rendered = Rule.parse(rule, action).render()
            except ValueError as exc:
                self.em.emit("command_rejected", command=t, reason="invalid_rule",
                             message=str(exc)[:500], request_id=request_id)
                return
            # Against the rules as saved now (Config.add/remove_permission_rule re-read them first): Remove takes off a
            # rule another window added, and an add is deduped against the user's OWN rules, not the live set (a trusted
            # project's identical rule is live too, and the user's copy must still be saved).
            change = getattr(self.config, t, None)
            if callable(change):
                change(action, rendered)
            else:                           # a config without them (an SDK stand-in): this process's own rules
                rules = self.config.permissions.setdefault(action, [])
                own = getattr(self.config, "user_permissions", None)
                if t == "add_permission_rule" and rendered not in (own()[action] if callable(own) else rules):
                    rules.append(rendered)
                elif t == "remove_permission_rule":
                    self.config.permissions[action] = [item for item in rules if item != rendered]
                self.config.save()
            self._emit_permissions(request_id)

        elif t == "get_memory":
            self._emit_memory(str(cmd.get("request_id") or ""))

        elif t == "add_memory":
            from .memory import add_memory
            request_id = str(cmd.get("request_id") or "")
            try:
                add_memory(str(cmd.get("text") or ""), self.config.project_root,
                           str(cmd.get("scope") or "project"), cancelled=self.agent.cancelled)
            except Exception as exc:
                self.em.emit("command_rejected", command=t, reason="memory_save_failed",
                             message=f"memory save failed ({type(exc).__name__}): {str(exc)[:300]}",
                             request_id=request_id)
                return
            self._emit_memory(request_id, f"Saved {cmd.get('scope')} memory")

        elif t == "list_hooks":
            request_id = str(cmd.get("request_id") or "")
            if not request_id or len(request_id) > 128:
                self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                             message="request_id must contain 1-128 characters")
                return
            self._emit_hook_catalog(request_id)

        elif t in ("learn_skill", "save_skill"):
            self._learn_command(cmd)

        elif t == "generate_handoff":
            request_id = str(cmd.get("request_id") or "")
            if not request_id or len(request_id) > 128:
                self.em.emit("command_rejected", command=t, reason="invalid_request_id",
                             message="request_id must contain 1-128 characters")
                return
            if not self._start_foreground_worker(
                    lambda: self._generate_handoff(request_id, bool(cmd.get("save", False))),
                    label="handoff"):
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="a prompt or foreground operation is already running; cancel or wait")

        elif t == "set_workspace_roots":
            self._set_workspace_roots(cmd, request_id)

        elif t == "permission_response":
            self.pending.resolve(cmd.get("id"), {"decision": cmd.get("decision"), "rule": cmd.get("rule"),
                                                 "reason": cmd.get("reason")})
        elif t == "plan_response":
            self.pending.resolve(cmd.get("id"), {"decision": cmd.get("decision"), "feedback": cmd.get("feedback")})
        elif t == "options_response":
            self._resolve_options_response(cmd)
        elif t == "mcp_input_response":
            if not self.pending.resolve(cmd.get("id"), {"action": cmd.get("action"),
                                                         "content": cmd.get("content")}) \
                    and cmd.get("action") == "cancel":
                self._cancel_opened_sign_in(str(cmd.get("id") or ""))

        elif t == "ping":
            # No reply: the editor is telling us it is still there, not asking anything. Seeing one
            # ping is also what arms the abandonment watchdog -- an editor that never pings is an
            # older build, and must keep the old behaviour of living until its stdin closes.
            watch = getattr(self, "_editor_liveness", None)
            if watch is not None:
                watch.pinged()

        elif t == "editor_state":
            # What is actually ON SCREEN, and who saw it. No reply, same as `ping`. Only a renderer
            # statement is evidence a window exists; the watchdog decides what each one is worth.
            watch = getattr(self, "_editor_liveness", None)
            if watch is not None:
                watch.editor_state(source=str(cmd.get("source") or ""),
                                   view=str(cmd.get("view") or ""))

        elif t == "ask_skip":
            ask_id = str(cmd.get("ask_id") or "")
            if not self.agent.resolve_open_ask(ask_id, "skipped"):
                self.em.emit("command_rejected", command=t, reason="unknown_ask",
                             message="no open question with that id",
                             **_request_fields(request_id))

        elif t in ("cancel", "interrupt"):
            self._stop_turn()
            # Decided 20 Nov: a manual Stop stops the turn's background helpers and commands too, said in one line;
            # the next prompt tells the model what stopped.
            stop_background = getattr(self.agent, "stop_background_by_user", None)
            stopped = stop_background() if callable(stop_background) else []
            if stopped:
                self.em.emit("info", message="Stopped too: " + "; ".join(stopped) + ".")

        elif t == "set_mode":
            if self._busy() and cmd.get("live") is not True:
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="Update the extension to change modes during a turn.",
                             **_request_fields(request_id))
                return
            mode = cmd.get("mode", "default")
            config_get = getattr(self.config, "get", None)
            active_engine = str(
                config_get("subscription_engine", "") if callable(config_get)
                else getattr(self.config, "data", {}).get("subscription_engine", "")
            ).strip().lower()
            from . import subscriptions as _subscriptions
            try:
                _subscriptions.validate_engine_mode(active_engine, mode)
            except _subscriptions.EngineModeUnsupported as exc:
                self.em.emit("command_rejected", command=t, reason="unsupported_subscription_mode",
                             message=str(exc),
                             **_request_fields(request_id))
                return
            if mode in ("acceptEdits", "auto") and not self.workspace_trusted:
                if cmd.get("acknowledge_workspace_trust") is not True:
                    self.em.emit("command_rejected", command=t, reason="workspace_untrusted",
                                 message="review this workspace and explicitly acknowledge trust before enabling mutations",
                                 **_request_fields(request_id))
                    return
                from .trust import mark_trusted
                mark_trusted(self.config, self.config.project_root)
                self.workspace_trusted = True
            # The editor's confirmation is scoped to this Work chat. A new chat
            # loads its mode from the user's saved default, not this decision.
            self.agent.set_mode(mode, persist=False)
            self.em.emit("mode_changed", mode=self.agent.mode,
                         workspace_trusted=self.workspace_trusted,
                         **({"message": "The new mode applies when the next subscription turn starts; the running external CLI keeps its launch permissions."}
                            if active_engine and self._busy() else {}),
                         **_request_fields(request_id))
        elif t == "set_subscription_default":
            from .config import Config
            from .pip_brain import available as subscription_available
            engine = str(cmd.get("engine") or "")
            model = str(cmd.get("model") or "").strip()
            effort = str(cmd.get("effort") or "").strip().lower()
            if (engine not in ("claude", "codex") or len(model) > 256
                    or any(ord(char) < 32 for char in model)
                    or effort not in ("", "low", "medium", "high", "xhigh", "max")):
                self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                             message="Choose a supported subscription, model and effort.",
                             **_request_fields(request_id))
                return
            reason = subscription_available(engine)
            if reason:
                self.em.emit("command_rejected", command=t, reason="route_unavailable",
                             message=reason, **_request_fields(request_id))
                return
            try:
                defaults = Config(project_root=self.config.project_root)
                defaults._persist = False
                defaults.set("subscription_engine", engine, persist=False)
                defaults.set("subscription_model", model, persist=False)
                defaults.set("subscription_effort", effort, persist=False)
                defaults._persist = True
                defaults.save()
            except Exception:
                self.em.emit("command_rejected", command=t, reason="defaults_save_failed",
                             message="DGC could not save the default subscription.",
                             **_request_fields(request_id))
                return
            self.em.emit("subscription_default_changed", engine=engine, model=model, effort=effort,
                         **_request_fields(request_id))
        elif t == "set_model_defaults":
            from .sessions import _clean_native_route
            from .config import Config
            route = {key: cmd.get(key) for key in ("base_url", "model", "api_mode")}
            route["thinking"] = "off"
            cleaned = _clean_native_route(route)
            key = cmd.get("api_key", "")
            if (cleaned is None or not cleaned.get("model")
                    or not isinstance(key, str) or len(key) > 16384
                    or any(ord(char) < 32 for char in key)):
                self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                             message="Choose a valid provider URL, model and single-line key.",
                             **_request_fields(request_id))
                return
            try:
                # A fresh Config owns the global default. The running chat's Config, model
                # client and session snapshot stay untouched. Config saves the key only in its
                # owner-private secret store, bound to this exact endpoint.
                defaults = Config(project_root=self.config.project_root)
                defaults._persist = False
                for name in ("base_url", "api_mode", "model"):
                    defaults.set(name, cleaned[name], persist=False)
                defaults.set("api_key", key, persist=False)
                # The window goes with the model: the one chosen for it before; else a stored default is no choice
                # (an older first save wrote every default), and the model's recommended window applies.
                from .config import DEFAULTS, remembered_context_size
                chosen_window = remembered_context_size(defaults, cleaned["model"])
                if chosen_window:
                    defaults.set_model_window(chosen_window, persist=False)
                elif defaults.data.get("context_size") == DEFAULTS["context_size"]:
                    defaults.data.pop("context_size", None)
                for name in ("subscription_engine", "subscription_model", "subscription_effort"):
                    defaults.set(name, "", persist=False)
                defaults._persist = True
                defaults.save()
            except Exception:
                self.em.emit("command_rejected", command=t, reason="defaults_save_failed",
                             message="DGC could not save the default model.",
                             **_request_fields(request_id))
                return
            self.em.emit("model_defaults_changed", base_url=cleaned["base_url"],
                         model=cleaned["model"], **_request_fields(request_id))
        elif t == "save_model_provider":
            self._save_model_provider(cmd, request_id)
        elif t == "set_model":
            config_get = getattr(self.config, "get", None)
            session_route = cmd.get("scope") == "session"
            active_engine = str(
                config_get("subscription_engine", "") if callable(config_get)
                else getattr(self.config, "data", {}).get("subscription_engine", "")
            ).strip().lower()
            route = str(cmd.get("route") or "").strip().lower()
            if route not in ("", "native", "subscription"):
                self.em.emit("command_rejected", command=t, reason="invalid_route",
                             message="model route must be native or subscription",
                             **_request_fields(request_id))
                return
            # A model-only command means "the active chat route".  Meaningful connection fields
            # are an unambiguous native-provider operation (settings hydration and /connect).
            # Ignore old protocol clients' serialized no-op defaults (`base_url: ""` and
            # `clear_stored_api_key: false`) so they cannot silently retarget a delegated model.
            # Merely supplying api_key remains deliberate, including the empty string used to
            # clear a process-local editor credential.
            native_connection = (route == "native" or bool(cmd.get("base_url"))
                                 or "api_key" in cmd or cmd.get("clear_stored_api_key") is True)
            if route == "subscription" and not active_engine:
                self.em.emit("command_rejected", command=t, reason="route_unavailable",
                             message="no subscription engine is active",
                             **_request_fields(request_id))
                return
            if route == "subscription" and native_connection:
                self.em.emit("command_rejected", command=t, reason="route_conflict",
                             message="subscription model changes cannot include native connection fields",
                             **_request_fields(request_id))
                return
            if active_engine and "model" in cmd and not native_connection:
                model = str(cmd.get("model") or "").strip()
                if len(model) > 256 or any(ord(char) < 32 for char in model):
                    self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                                 message="subscription model must be a bounded plain string",
                                 **_request_fields(request_id))
                    return
                previous = str(config_get("subscription_model", "") if callable(config_get) else "").strip()
                if session_route:
                    self.config.hold("subscription_model", model)
                    if not self.agent._persist(shared=True):
                        self.config.hold("subscription_model", previous)
                        self.em.emit("command_rejected", command=t, reason="session_save_failed",
                                     message="The session could not save its model choice.",
                                     **_request_fields(request_id))
                        return
                else:
                    self.config.set("subscription_model", model)
                self.em.emit("model_changed", model=model, base_url=self.config.base_url,
                             **_request_fields(request_id))
                if model and model != previous:
                    self.em.emit("info", message=(
                        f"Model → {model} · applies when the next subscription turn starts"
                        if self._busy() else f"Switched to {model}"))
                return
            route_before = None
            if session_route:
                if cmd.get("base_url"):
                    from .sessions import _clean_native_route
                    proposed = {key: str(self.config.get(key, "") or "")
                                for key in ("base_url", "model", "api_mode", "thinking")}
                    proposed["base_url"] = cmd["base_url"]
                    if _clean_native_route(proposed) is None:
                        self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                                     message="the provider endpoint must be a plain HTTP or HTTPS URL",
                                     **_request_fields(request_id))
                        return
                route_before = {
                    'data': copy.deepcopy(self.config.data),
                    'ephemeral': set(getattr(self.config, '_ephemeral_keys', set())),
                    'held': set(getattr(self.config, '_held_keys', set())),
                    'bindings': dict(getattr(self.config, '_provider_secret_identity', {})),
                    'env_keys': set(getattr(self.config, '_env_secret_keys', set())),
                    'window_switch': getattr(self.config, '_window_from_switch', ''),
                }
            if cmd.get("clear_stored_api_key"):
                # The editor owns its active credential in SecretStorage. When it explicitly
                # switches provider, erase any older CLI secret so a later CLI launch cannot
                # attach that credential to the newly persisted endpoint.
                self.config.data["api_key"] = ""
                if not session_route and hasattr(self.config, "_stored_secrets"):
                    self.config._stored_secrets["api_key"] = ""
                if not session_route and hasattr(self.config, "_stored_provider_identity"):
                    self.config._stored_provider_identity.pop("api_key", None)
                runtime_secret = getattr(self.config, "set_runtime_secret", None)
                if callable(runtime_secret):
                    runtime_secret("api_key", "")
                else:
                    self.config._env_secret_keys.add("api_key")
            if cmd.get("base_url"):
                if session_route:
                    self.config.hold("base_url", cmd["base_url"])
                    if "api_key" not in cmd:
                        self.config.set_runtime_secret("api_key", "")
                else:
                    self.config.set("base_url", cmd["base_url"])
            if "api_mode" in cmd:
                if session_route:
                    self.config.hold("api_mode", cmd["api_mode"])
                else:
                    self.config.set("api_mode", cmd["api_mode"])
            if "api_key" in cmd:
                # Editor credentials are owned by VS Code SecretStorage. Keep this process-local;
                # a later non-secret config save preserves any existing CLI secret instead of
                # duplicating the editor key into ~/.dgc/secrets.json.
                runtime_secret = getattr(self.config, "set_runtime_secret", None)
                if callable(runtime_secret):
                    runtime_secret("api_key", str(cmd.get("api_key") or ""))
                else:
                    self.config.data["api_key"] = str(cmd.get("api_key") or "")
                    self.config._env_secret_keys.add("api_key")
            previous = str(self.config.model or "")
            if cmd.get("model"):
                if session_route:
                    self.config.hold("model", cmd["model"])
                else:
                    self.config.set("model", cmd["model"])
            self.agent.refresh_client()
            if session_route and not self.agent._persist(shared=True):
                self.config.data = route_before['data']
                self.config._ephemeral_keys = route_before['ephemeral']
                self.config._held_keys = route_before['held']
                self.config._provider_secret_identity = route_before['bindings']
                self.config._env_secret_keys = route_before['env_keys']
                self.config._window_from_switch = route_before['window_switch']
                self.agent.refresh_client()
                self.em.emit("command_rejected", command=t, reason="session_save_failed",
                             message="The session could not save its provider choice.",
                             **_request_fields(request_id))
                return
            # While delegation is active, keep the public model control aligned with the route a
            # prompt will use even when a settings operation updates the native fallback.
            shown_model = (str(config_get("subscription_model", "")).strip()
                           if active_engine and callable(config_get) else self.config.model)
            self.em.emit("model_changed", model=shown_model, base_url=self.config.base_url,
                         **_request_fields(request_id))
            if shown_model and shown_model != previous:
                self.em.emit("info", message=(
                    f"Model → {shown_model} · applies from the next model request"
                    if self._busy() else f"Switched to {shown_model}"))
            # The previous model keeps the window chosen for it; the new one gets its own (remembered,
            # reported, or recommended for a local model), never just a name-table guess. Worked out after the
            # answer: it may ask the provider (an Ollama :cloud model's /api/show reaches ollama.com), and the model
            # picker waited for it: 0.3-1.3 s on a first switch, measured 1 Dec (his report: switching is slow).
            switch_window = getattr(self.agent, "window_after_switch", None)
            context_changed = bool(cmd.get("model") and callable(switch_window)
                                   and switch_window(previous, scoped=session_route))
            if context_changed and session_route:
                self.agent._persist(shared=True)     # the window this chat now has (its model is saved above)
            # A model refresh can change the provider-advertised effective limit even when the
            # configured recommendation happens to be identical. Never leave the editor meter on
            # the prior model's window.
            self._emit_context(request_id if context_changed else None)
            if context_changed:
                self._emit_config()          # the window the editor shows as the one you chose
            # The clock is about one model's cache: another model hides it until its first reply
            # (and switching back while that cache lasts shows it again).
            if shown_model != previous:
                self._publish_cache_clock(current=True)
            # The editor still holds the previous model's capabilities: always re-send them.
            self._publish_model_capabilities(always=True)
        elif t == "list_models":
            request_id = redact_value(
                str(cmd.get("request_id") or ""), secret_values(self.config))[:128]
            lock = self._model_list_lock
            if not lock.acquire(blocking=False):
                self.em.emit("models", request_id=request_id, ids=[],
                             base_url=self.config.base_url,
                             error="model discovery is already in progress")
                return

            def discover_models():
                try:
                    # Use a separate adapter instance so discovery cannot mutate an active turn's
                    # transport state. It still shares bounded endpoint+model capability evidence.
                    client = self.agent._new_client(
                        self.config.base_url, self.config.api_key, self.config.model)
                    listed = client.list_models()
                    families = getattr(client, "_listed_ollama_families", {}) if client.api_mode == "ollama" else {}
                    from .redaction import catalog_secrets
                    shown = catalog_secrets(secret_values(self.config), listed[:4096] if isinstance(listed, list) else [],
                                            keep=(self.config.api_key,))
                    ids = [redact_value(item, shown)[:512]
                           for item in listed[:4096]
                           if isinstance(item, str) and not embedding_only(
                               item, families.get(item, "") if isinstance(families, dict) else "")]
                    self.em.emit("models", request_id=request_id, ids=ids,
                                 base_url=self.config.base_url, api_mode=client.api_mode)
                except Exception as exc:
                    self.em.emit("models", request_id=request_id, ids=[],
                                 base_url=self.config.base_url,
                                 error=f"model discovery failed ({type(exc).__name__[:80]})")
                finally:
                    lock.release()
            threading.Thread(target=discover_models, daemon=True).start()
        elif t == "list_models_at":
            self._list_models_at(cmd)
        elif t == "model_window_at":
            self._model_window_at(cmd)
        elif t == "set_helper_connections":
            self.ui.helper_connections = helper_connections(cmd.get("connections"))
        elif t == "seeing":
            self._seeing_command(cmd, request_id)
        elif t == "connection_route_response":
            self.pending.resolve(cmd.get("id"), {k: cmd.get(k) for k in ("base_url", "api_mode", "api_key", "model", "error")})
        elif t == "set_think":
            level = str(cmd.get("level", "off"))
            session_route = cmd.get("scope") == "session"
            config_get = getattr(self.config, "get", None)
            active_engine = str(
                config_get("subscription_engine", "") if callable(config_get)
                else getattr(self.config, "data", {}).get("subscription_engine", "")
            ).strip().lower()
            if active_engine:
                from . import subscriptions as _subs
                engine = _subs.get_engine(active_engine)
                effort = "" if level == "off" else level
                if engine is None:
                    self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                                 message=f"unknown subscription engine '{active_engine}'",
                                 **_request_fields(request_id))
                    return
                if effort and not engine.supports_effort():
                    self.em.emit(
                        "command_rejected", command=t, reason="invalid_config_value",
                        message=f"{engine.short_label} does not expose a reasoning-effort flag; "
                                "choose its reasoning model with /model instead",
                        **_request_fields(request_id))
                    return
                previous = str(config_get("subscription_effort", "") if callable(config_get) else "") or "off"
                if session_route:
                    self.config.hold("subscription_effort", effort)
                    self._save_think_later(t, request_id, lambda: self.config.hold(
                        "subscription_effort", previous if previous != "off" else ""), previous)
                else:
                    self.config.set("subscription_effort", effort)
                shown = effort or "off"
                self.em.emit("think_changed", think=shown, **_request_fields(request_id))
                if shown != previous:
                    self.em.emit("info", message=(
                        f"Thinking: {_think_words(shown)} · applies when the next subscription turn starts"
                        if self._busy() else f"Thinking: {_think_words(shown)}"))
            else:
                if level == "max":
                    self.em.emit(
                        "command_rejected", command=t, reason="invalid_config_value",
                        message="max reasoning effort is available only on a supported subscription route",
                        **_request_fields(request_id))
                    return
                previous = str(self.config.get("thinking", "off") or "off")
                if session_route:
                    self.config.hold("thinking", level)
                    self._save_think_later(t, request_id, lambda: self.config.hold("thinking", previous), previous)
                else:
                    self.config.set("thinking", level)
                shown = str(self.config.get("thinking", "off") or "off")
                self.em.emit("think_changed", think=shown, **_request_fields(request_id))
                if shown != previous:
                    self.em.emit("info", message=(
                        f"Thinking: {_think_words(shown)} · applies from the next model request"
                        if self._busy() else f"Thinking: {_think_words(shown)}"))
        elif t == "set_goal":
            if self._busy():
                yielding = time.monotonic()
                self._yield_wake_turn()     # as start_goal: a wake turn yields, real work stays live
                waited = time.monotonic() - yielding
                note = getattr(self, "serve_note", None)
                if waited >= 1.0 and callable(note):
                    note(f"set_goal waited {waited:.1f}s for the turn worker to finish (a wake turn yielding)")
            with self._turn_state_lock():
                status = str(cmd.get("status") or "active")
                text = str(cmd.get("text") or "")
                if "expected_goal_id" in cmd and cmd["expected_goal_id"] != self._goal_snapshot().get("id", ""):
                    self.em.emit("command_rejected", command=t, reason="goal_changed",
                                 message="The standing goal changed. Review it before editing.", **_request_fields(request_id))
                    return
                if self._busy():
                    queue = getattr(self.agent, "queue_goal_replacement", None)
                    ok = (status == "active" and bool(text.strip()) and not cmd.get("replace")
                          and callable(queue) and queue(text, expected_goal_id=cmd.get("expected_goal_id", ""),
                              request_id=request_id or "", token_budget=cmd.get("token_budget"), replace=False))
                    if not ok:
                        self.em.emit("command_rejected", command=t, reason="goal_edit_not_queued",
                                     message="This turn cannot accept that goal edit. Your draft is retained.",
                                     **_request_fields(request_id))
                    return
                if status == "none":
                    ok = self.agent.set_goal("")
                elif text:
                    ok = self.agent.set_goal(
                        text, status, token_budget=cmd.get("token_budget"), replace=bool(cmd.get("replace")))
                else:
                    ok = self.agent.update_goal(status)
                if not ok:
                    message = getattr(self.agent, "_last_persist_error", "")
                    self.em.emit("error", message=message or "no standing goal to update",
                                 **_request_fields(request_id))
                    return
                self._emit_goal(request_id)
        elif t == "get_goal":
            self._emit_goal(request_id)
        elif t == "get_plan":
            plan = (sessions_mod.load_plan(self.agent.session_file, self.config.project_root)
                    if self.agent.session_file else None)
            self.em.emit("saved_plan", plan=plan or "", exists=bool(plan),
                         **_request_fields(request_id))

        elif t == "resume_turn":
            # The editor's Continue card after a backend exit interrupted an ordinary turn.
            if not any(isinstance(m, dict) and m.get("role") == "user"
                       for m in (getattr(self.agent, "messages", None) or [])):
                self.em.emit("command_rejected", command=t, reason="nothing_to_continue",
                             message="this chat has no interrupted turn to continue",
                             **_request_fields(request_id))
                return
            state, count = self._start_turn(TURN_CONTINUE_PROMPT, delivery="queue",
                                            request_id=request_id or "", kind="continue")
            if request_id and state in ("started", "queued"):
                self.em.emit("prompt_accepted", request_id=request_id, state=state)
            if state == "queued":
                self.em.emit("queued", count=count, text="")
            elif state == "full":
                self.em.emit("command_rejected", command=t, reason="queue_full",
                             message="the turn queue is full", **_request_fields(request_id))
            elif state == "busy":
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="a foreground operation is running; wait for it to finish",
                             **_request_fields(request_id))
        elif t == "resume_goal":
            if not self.agent.goal:
                self.em.emit("command_rejected", command=t, reason="no_goal",
                             message="no standing goal to resume", **_request_fields(request_id))
                return
            if not self.agent.update_goal("active"):
                self.em.emit("command_rejected", command=t, reason="rejected",
                             message=getattr(self.agent, "_last_persist_error", "")
                                     or "the standing goal could not be resumed",
                             **_request_fields(request_id))
                return
            self._emit_goal(request_id)
            from .goals import resume_prompt
            state, count = self._start_turn(resume_prompt(checklist_cleared=self._checklist_cleared()),
                                            delivery="queue", request_id=request_id, kind="resume")
            if state == "full":
                self.em.emit("command_rejected", command=t, reason="queue_full",
                             message="the turn queue is full", **_request_fields(request_id))
            elif state == "queued":
                self.em.emit("queued", count=count, text="")
        elif t == "new_session":
            if self._busy():
                # Stop the run and wait for the worker to observe it. Resetting under a live
                # worker would let the old turn write into the new session.
                with self._turn_state_lock():
                    self.agent.cancelled.set()
                    self._queue.clear()
                for rid in self.pending.cancel_all(
                        {"decision": "no", "choice": None, "action": "cancel"}):
                    self.em.emit("request_expired", id=rid)
                if not self._await_idle(_NEW_SESSION_CANCEL_TIMEOUT):
                    self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                                 message="the running turn did not stop in time; try again",
                                 **_request_fields(request_id))
                    return
            mode_before = getattr(self.agent, "mode", "")
            self._settle_think_save()
            self.agent.reset()
            if str(request_id or "").startswith(RETIRE_REQUEST_PREFIX):
                # The editor closed this chat's tab while other chats stay on the process. The
                # process's first chat cannot be closed -- commands without a chat id land on it --
                # so the editor retires it with a new session instead (backend.ts close()). Its
                # background shells go with it, as when closing that tab ended its own process; a
                # plain new chat keeps them, as it always has.
                self.agent.close_tool_resources()
                # The default backend stays available for the next tab. Old children retain the
                # closed group so their late cleanup cannot touch the next chat's resources.
                self.agent.__dict__.pop("_chat_tool_resources", None)
            self.agent.session_file = sessions_mod.new_path(self.config.project_root)
            self.em.emit("session", kind="new", message_count=0,
                         session_id=self.agent.session_file.stem, name="",
                         **_request_fields(request_id))
            self._emit_mode_if_changed(mode_before)
            self._emit_context(request_id)
            self._emit_config()
            self._emit_goal()
            self._emit_monitors()
            self._emit_agents()
            self._emit_wakeups()
            self._forget_ended_shells()
            self._publish_cache_clock(current=True)      # a new chat: nothing cached yet
        elif t == "fork_session":
            # "Branch from here" keeps the conversation and hands it a new identity, so the
            # chat it came from stops where the branch began instead of being overwritten.
            self._settle_think_save()
            if not self.agent.fork_session(str(cmd.get("name") or "")):
                self.em.emit("command_rejected", command=t, reason="session_fork_failed",
                             message=getattr(self.agent, "_last_persist_error", "")
                             or "the branch could not be saved",
                             **_request_fields(request_id))
                return
            self.em.emit("session", kind="forked",
                         message_count=max(0, len(self.agent.messages) - 1),
                         session_id=self.agent.session_file.stem,
                         name=str(self.agent.session_name or ""),
                         **_request_fields(request_id))
            self._emit_context(request_id)
            self._emit_goal()
        elif t == "name_session":
            name = str(cmd.get("name") or "").strip()[:200]
            if not name or not self.agent.name_session(name):
                self.em.emit("command_rejected", command=t, reason="session_name_failed",
                             message=getattr(self.agent, "_last_persist_error", "")
                             or "session name must not be empty",
                             **_request_fields(request_id))
                return
            self.em.emit("session_named", name=str(self.agent.session_name or ""),
                         **_request_fields(request_id))
        elif t == "clear_session":
            # Archive the prior persisted transcript and start an actually empty model context.
            # The old webview implementation only removed DOM nodes while the model retained every
            # prior turn, which made `/clear` misleading and potentially leaked stale context.
            mode_before = getattr(self.agent, "mode", "")
            self._settle_think_save()
            self.agent.reset()
            self.agent.session_file = sessions_mod.new_path(self.config.project_root)
            self.em.emit("session", kind="cleared", message_count=0,
                         session_id=self.agent.session_file.stem, name="",
                         **_request_fields(request_id))
            self._emit_mode_if_changed(mode_before)
            self.em.emit("history", items=[])
            self._emit_context()
            self._emit_config()
            self._emit_goal()
            self._emit_monitors()
            self._emit_agents()
            self._emit_wakeups()
            self._forget_ended_shells()
            self._publish_cache_clock(current=True)      # an empty chat: nothing cached
        elif t == "resume_session":
            path = cmd.get("path")
            if not path and cmd.get("latest"):
                p = sessions_mod.latest(self.config.project_root)
                path = str(p) if p else None
            if path:
                mode_before = getattr(self.agent, "mode", "")
                self._settle_think_save()
                # One process writes to a session at a time (dgc/session_owner.py). Another live process has it open:
                # a client that shows such a session read-only (watch_session_owner) gets it to read, and is told;
                # any other is refused, and nothing here is changed.
                try:
                    target = sessions_mod.resolve_path(self.agent.session_root, path, must_exist=True)
                except (OSError, ValueError):
                    target = None                       # load_session says why, as before
                held = target is not None and not self.agent.own_session_soon(path=target)
                if held and not getattr(self, "_session_owner_on", False):
                    from . import holder_note
                    self.em.emit("command_rejected", command=t, reason="session_held",
                                 message=holder_note.held_elsewhere(holder_note.session_facts(target.stem)),
                                 **_request_fields(request_id))
                    return
                try:
                    # saved_mode (ready.capabilities.resume_saved_mode): the person reopened this chat in the editor, so it
                    # comes back in the mode it had, even one that asks less than this one. Without it (the SDK, an
                    # older editor) a reopen only lowers the mode (Agent._restore_session_mode).
                    n = self.agent.load_session(path, saved_mode=cmd.get("saved_mode") is True)
                except (OSError, ValueError) as exc:
                    self.em.emit("command_rejected", command=t, reason="session_unavailable",
                                 message=redact_value(str(exc), secret_values(self.config)),
                                 **_request_fields(request_id))
                    return
                self.em.emit("session", kind="resumed", message_count=n, path=str(path),
                             session_id=Path(path).stem,
                             name=str(self.agent.session_name or ""),
                             **_request_fields(request_id))
                self._emit_history()
                self._emit_agents()
                self._emit_context()
                self._emit_goal()
                note = getattr(self.agent, "take_stale_monitor_note", lambda: "")()
                if note:
                    self.em.emit("info", message=note)
                # Saved in Auto or Accept edits in a folder that is not trusted now: it reopened in Default, said once.
                note = getattr(self.agent, "take_mode_restore_note", lambda: "")()
                if note:
                    self.em.emit("info", message=note)
                self._emit_monitors()
                self._emit_wakeups(always=False)
                # After the replay, not before it: published SDK 0.6.9 drains a resume's replay
                # until the first event it does not know as one, and mode_changed is new to a
                # resume -- sent first, the whole history landed in the app's first stream().
                self._emit_mode_if_changed(mode_before)
                self._emit_config()
                self._forget_ended_shells()
                if held:
                    # Shown to be read: what runs there runs there; nothing is started or offered here.
                    self.agent.view_session()
                    self._announce_peer("idle")
                    self.em.emit("session_held", session_id=target.stem)
                    self._publish_cache_clock(current=True, resumed=True)
                    return
                self._announce_peer("idle")              # the note says this process holds it now
                # Last: the chat is on screen, in the mode it reopened in. Monitors DGC's stopping
                # ended start again (once) and each says so.
                self._bring_back_monitors(self.agent.restart_monitors)
                # Its videos: the ones that finished while it was closed are told to the model now (a wake), and the
                # unfinished ones are polled again (a reload left them on disk).
                try:
                    self.agent.tell_finished_videos()
                except Exception:                      # noqa: BLE001 -- a video never costs the resume
                    pass
                self._await_previous_owner()
                self._announce_interrupted()
                # The prompt cache's clock, with whether it went cold while the chat was closed. Last:
                # it is a new event, and an older SDK's resume drain stops at the first it does not know.
                self._publish_cache_clock(current=True, resumed=True)
            else:
                self.em.emit("error", message="no session to resume",
                             **_request_fields(request_id))
        elif t == "get_history":
            # The clock and the meter first: the correlated snapshot stays the last word of this reply. A page asking
            # for a snapshot knows nothing yet, and a reload mid-reply hears no other `context` until that turn ends:
            # its meter read 0% through the rest of the reply (the first one after a reattach comes from here).
            self._publish_cache_clock(current=True)
            self._emit_known_context()
            self._emit_history(cmd["request_id"])
            # After the history (a resume's replay ends with it), and only when one waits: a reloaded page draws the row.
            self._emit_wakeups(always=False)
        elif t == "get_outline":
            self._emit_outline(cmd["request_id"])
        elif t == "watch_pip_reports":
            # This client draws Pip reports: from now on this chat hears about them (see
            # _look_for_pip_reports). Until a client says so none is sent, and none is taken.
            self._pip_reports_on = True
            self._kick_pip_reports()
        elif t == "watch_agent_reports":
            # This client draws a finished background agent's report as a line in the chat: from now on
            # each wake turn is followed by its agent_report, and get_history replays them. Until a
            # client says so none is sent (an older editor keeps its "Woke on agent" note; the SDK, ACP).
            # On the chat's UI, beside agent_faces: each chat on a shared `dgc serve` opts in for itself.
            self.ui._agent_reports_enabled = True
        elif t == "watch_session_owner":
            # This client shows a session another process has open read-only, with Open here: from now on a resume of
            # such a session loads it to be read and says so (session_held), and so does this chat letting its own
            # session go to Open here elsewhere. Until a client says so, such a resume is refused (session_held).
            self._session_owner_on = True
        elif t == "watch_agent_runs":
            # This client draws a helper's runs (Continued, its dividers) and the box that continues a finished one:
            # answered now, then after every agents snapshot and whenever a helper's runs change. Until a client asks
            # none is sent. On the chat's UI, beside agent_reports: each chat on a shared `dgc serve` opts in itself.
            self.ui._agent_runs_enabled = True
            self._emit_agent_runs(request_id=request_id)
        elif t == "continue_agent":
            self._continue_agent(cmd, request_id)
        elif t == "watch_mcp_apps":
            # This client draws a plugin's card under its tool's row (MCP Apps, dgc/mcp_apps.py): from now on a tool
            # with a card shows it (mcp_app_card) and get_history replays it. Until a client asks, none is made (an older
            # editor, the SDK, ACP): the tool's text answer is all there is, as before. On the chat's UI.
            self.ui._mcp_apps_on = True
        elif t == "watch_turn_files":
            # This client draws the Edited card from what the CLI counted: from now on each turn's
            # turn_files is sent before its turn_end. Until a client asks none is (an older editor,
            # the SDK, ACP), and the editor counts edit-tool diffs as before.
            self._turn_files_on = True
        elif t == "watch_pip_runs":
            # This client draws the chip that says one of this chat's Pips is running: answered now, then sent
            # again whenever that changes. Until a client asks, none is sent (an older editor, the SDK, ACP).
            self._pip_runs_on = True
            self._look_for_pip_runs(force=True, request_id=request_id or "")
        elif t == "pip_report_dismiss":
            # The card goes at once in the panel; here it is marked in the transcript, and saved now
            # or, while a turn runs, when that turn ends.
            run_id = cmd.get("run_id")
            if self._pip_report_state().dismiss(self.agent, run_id):
                from .pip_digest import mark_run_seen
                from .workspace_registry import RegistryError, WorkspaceRegistry
                try:
                    with WorkspaceRegistry() as registry:
                        mark_run_seen(registry, run_id, "editor-user")
                except (RegistryError, OSError, sqlite3.Error):
                    pass   # the run is gone (its Pip was erased) or the registry is busy: the chat's dismissal is what counts
            with self._turn_state_lock():
                idle = not self._busy()
            if idle:
                self._flush_pip_reports()
        elif t == "start_pip_fix":
            self._start_pip_fix(cmd, request_id)
        elif t == "undo_pip_fix":
            self._undo_pip_fix(cmd, request_id)
        elif t == "undo_setting_change":
            # The editor's Undo on the line a dgc_settings change left in the chat (0.52): the user's own click.
            from . import settings_tool
            change_id = str(cmd.get("change_id") or "")[:64]
            try:
                said, ok = settings_tool.undo(self.config, change_id), True
            except settings_tool.SettingsError as exc:
                said, ok = str(exc), False
            self.em.emit("setting_undone", request_id=request_id, change_id=change_id, ok=ok, said=said[:400])
        elif t == "list_pip_fixes":
            self._emit_pip_fixes(request_id)
        elif t == "get_pip_fix_change":
            self._pip_fix_change(cmd)
        elif t == "clear_todos":
            # A list the model left behind, or a resumed session brought back, used to have no
            # exit short of a new chat: every later turn was reminded about it. Clear it through
            # the agent's own callback so the ETA estimator and every frontend see the same
            # empty list; the `todos` event is the acknowledgement. The clear is saved with the
            # session; when that save fails the list is still empty here, so say so rather than
            # reject a command that did take effect.
            with self._turn_state_lock():
                if self._busy():
                    # A running turn or foreground operation owns the session lease, so the save
                    # cannot happen here. Empty the list now (every frontend hears `todos []`) and
                    # let that worker save it as it retires (_flush_unsaved_todo_clear).
                    self.agent.clear_todos(persist=False)
                    return
                saved = self.agent.clear_todos()
            if not saved:
                self.em.emit("error", message=getattr(self.agent, "_last_persist_error", "")
                             or "todo list cleared, but the session could not be saved",
                             **_request_fields(request_id))

        elif t == "get_recall":
            # Compaction folds older turns into a summary and drops them from the live message
            # list, but DGC runs locally and keeps them beside the session. Page backwards through
            # that archive so the transcript can be scrolled past the summary marker.
            rows = sessions_mod.load_recall(self.agent.session_file, self.config.project_root) \
                if self.agent.session_file else []
            total = len(rows)
            try:
                limit = int(cmd.get("limit") or 50)
            except (TypeError, ValueError):
                limit = 50
            limit = max(1, min(limit, 200))
            try:
                before = int(cmd.get("before")) if cmd.get("before") is not None else total
            except (TypeError, ValueError):
                before = total
            before = max(0, min(before, total))
            start = max(0, before - limit)
            # The row clamp alone does not bound the FRAME: 200 rows x 20,000 characters is about
            # 4MB before JSON escaping, which is the protocol ceiling, and an over-ceiling frame is
            # shrunk to an empty page -- the user scrolls back and sees nothing. Fill the page
            # backwards from `before` until the next row would not fit, and report where it
            # actually stopped so the following page resumes exactly there.
            budget = int(MAX_EVENT_BYTES * 0.9)
            selected: list = []
            used = 0
            cursor = before
            while cursor > start:
                cursor -= 1
                row = rows[cursor]
                who = str(row.get("who") or "")
                body = str(row.get("body") or "")
                if not body.strip():
                    continue
                if who == "agent_report":
                    # The editor's notice that a background agent finished: DGC's, so it is drawn as DGC's
                    # (an archived page has no hand-back line to open), never under "you".
                    from .agent_reports import markdown, row_notice
                    body = markdown(row_notice(row))
                item = {
                    "role": "user" if who == "user" else "assistant",
                    "text": body[:20_000],
                    "tools": [t for t in str(row.get("tools") or "").split(",") if t][:16],
                    "archived": True,
                }
                cost = len(json.dumps(item, default=str, ensure_ascii=False).encode("utf-8")) + 2
                if selected and used + cost > budget:
                    cursor += 1          # this row belongs to the next page, not this one
                    break
                selected.append(item)
                used += cost
            items = list(reversed(selected))
            self.em.emit("recall", items=items, before=cursor, more=cursor > 0, total=total,
                         **_request_fields(request_id))

        elif t in ("list_session_attachments", "get_session_attachment"):
            from . import session_attachments
            try:
                if t == "list_session_attachments":
                    found = session_attachments.listing(query=str(cmd.get("query") or ""), limit=cmd.get("limit", 60),
                                                        offset=cmd.get("offset", 0))
                    self.em.emit("session_attachments", request_id=request_id, **found)
                else:
                    self.em.emit("session_attachment", request_id=request_id,
                                 **session_attachments.get(cmd.get("path"), str(cmd.get("id") or "")))
            except (session_attachments.AttachmentError, ValueError) as exc:
                self.em.emit("command_rejected", command=t, reason="attachment_unavailable",
                             message=str(exc)[:300], **_request_fields(request_id))

        elif t == "list_sessions":
            # Optional (capability session_paging): `limit`, `offset` and `query` (a session's name,
            # first message or anything said). A found session's item carries `match`, the words
            # around it. Without them, every session, as before.
            limit, offset, query = cmd.get("limit"), cmd.get("offset", 0), cmd.get("query", "")
            scope, folder, archived = cmd.get("scope", "project"), cmd.get("folder"), cmd.get("archived", False)
            if (limit is not None and (type(limit) is not int or not 1 <= limit <= 5000)) \
                    or type(offset) is not int or offset < 0 or not isinstance(query, str) or len(query) > 200 \
                    or scope not in ("project", "all") or (folder is not None and (not isinstance(folder, str)
                                                                                    or not 0 < len(folder) <= 4096)) \
                    or type(archived) is not bool:
                self.em.emit("error", message="list_sessions takes a limit of 1–5000, an offset, a query of up to 200 characters, "
                             "a scope of project or all, and archived true or false.", **_request_fields(request_id))
                return
            # archived: the archived sessions instead (capability session_archive, 13 Nov), each item saying so.
            gone = {"archived": True} if archived else {}
            if scope == "all":
                # Every project's sessions (capability session_scopes, 12 Nov): each with its folder, so the editor
                # shows where it belongs and opens it running there. Items are free-form, so no protocol field moves.
                rows = sessions_mod.listing_everywhere(self.config.project_root, limit=limit, offset=offset, query=query,
                                                       folder=folder, archived=archived)
                self.em.emit("sessions", items=[{
                    "path": str(r["path"]), "when": sessions_mod.when(r["updated"]), "preview": r["preview"], "count": r["count"],
                    "name": r["name"], **({"match": r["match"]} if r["match"] else {}), "project": r["project"],
                    "project_name": r["project_name"], "here": r["here"], "folder_exists": r["folder_exists"], **gone}
                    for r in rows], **_request_fields(request_id))
                return
            listed = sessions_mod.listing_archived if archived else sessions_mod.listing_page
            items = [{"path": str(p), "when": sessions_mod.when(ts), "preview": pv, "count": c, "name": nm,
                      **({"match": match} if match else {}), **gone}
                     for (p, ts, pv, c, nm, match) in listed(
                         self.config.project_root, limit=limit, offset=offset, query=query)]
            self.em.emit("sessions", items=items, **_request_fields(request_id))
        elif t == "archive_session":
            # Archive, or (archived: false) restore, one of this project's sessions (13 Nov):
            # sessions.archive moves it and what is its own out of the way; the answer is session_archived, a refusal
            # command_rejected with why (a turn running, open somewhere).
            # pips: the Project Pips the editor archived with it, kept beside it; restoring answers with them, so the
            # editor brings them back too.
            path, archived, pips = cmd.get("path"), cmd.get("archived", True), cmd.get("pips", [])
            if not isinstance(path, str) or not 0 < len(path) <= 300 or type(archived) is not bool \
                    or not isinstance(pips, list) or (pips and not archived):
                self.em.emit("command_rejected", command=t, reason="invalid_request",
                             message="archive_session takes a session's file name, archived true or false, and (archiving) "
                                     "the Pips archived with it.", **_request_fields(request_id))
                return
            root = self.config.project_root
            if archived:
                ok, why = sessions_mod.archive(path, root, pips=pips)
                with_it = []
            else:
                with_it = sessions_mod.archived_with(path, root)
                ok, why = sessions_mod.restore(path, root)
            if not ok:
                self.em.emit("command_rejected", command=t, reason="session_archive_failed", message=why,
                             **_request_fields(request_id))
                return
            self.em.emit("session_archived", path=Path(path).name, archived=archived,
                         **({"pips": with_it} if with_it else {}), **_request_fields(request_id))
        elif t == "create_session":
            # A named session with nothing in it yet, in this project (13 Nov): what a Project Pip is given as its new
            # owner when the session that was its owner is archived or deleted. It joins the project's workspace when
            # Pips are on, so the Pip can be given it. The chat this backend has open is untouched.
            raw = cmd.get("name")
            name = " ".join(raw.split()) if isinstance(raw, str) else ""
            if not name or len(name) > 200:
                self.em.emit("command_rejected", command=t, reason="invalid_request",
                             message="A new session needs a name of up to 200 characters.", **_request_fields(request_id))
                return
            created = sessions_mod.create(self.config.project_root, name, redact_secrets=secret_values(self.config))
            if created is not None and self.config.get("pips_enabled", False) is True:
                from .workspace_sessions import associate_current_session
                try:
                    associate_current_session(self.config, created)
                except Exception as exc:                # noqa: BLE001 - said, and the empty session is taken back
                    sessions_mod.delete(created, self.config.project_root)
                    self.em.emit("command_rejected", command=t, reason="session_create_failed",
                                 message=f"DGC couldn't add the new session to this project's Pips: {exc}",
                                 **_request_fields(request_id))
                    return
            if created is None:
                self.em.emit("command_rejected", command=t, reason="session_create_failed",
                             message="DGC couldn't make the new session.", **_request_fields(request_id))
                return
            saved = sessions_mod.name_of(created, self.config.project_root) or name
            self.em.emit("session_created", path=created.name, name=saved, **_request_fields(request_id))
        elif t == "delete_session":
            path = cmd.get("path")
            if cmd.get("archived") is True:      # one of the archived ones (13 Nov), for good
                ok = sessions_mod.delete_archived(path, self.config.project_root)
            else:
                ok = bool(path) and sessions_mod.delete(path, self.config.project_root)
            items = [{"path": str(p), "when": sessions_mod.when(ts), "preview": pv, "count": c,
                      "name": nm}
                     for (p, ts, pv, c, nm) in sessions_mod.listing(self.config.project_root)]
            self.em.emit("sessions", items=items, deleted=ok, **_request_fields(request_id))

        elif t == "list_checkpoints":
            items = [{"index": i, "preview": p, "files": nf}
                     for (i, p, nf) in self.agent.checkpoints.listing()]
            self.em.emit("checkpoints", items=items, **_request_fields(request_id))
        elif t == "rewind_preview":
            # What Undo on a card would restore: every file a rewind to this point changes now, across
            # this turn and every later one -- the number the rewind reports once it has run.
            index = cmd.get("index")
            try:
                _rows, files = self.agent.checkpoints.changes(index, limit=0)
            except Exception:                    # noqa: BLE001 -- an unreadable point answers 0, never a crash
                files = 0
            plan = _undo_question(self.agent, index)
            self.em.emit("rewind_preview", index=index, files=files, request_id=str(cmd["request_id"]),
                         **{key: value for key, value in plan.items() if value})
        elif t == "user_saved":
            _hear_user_saved(cmd)
        elif t in ("rewind", "undo_to"):
            agents_before = self._agents_total()
            index = int(cmd.get("index", -1))
            chosen: dict = {}
            if t == "undo_to":
                for key in ("overwrite", "keep"):
                    paths = [str(path) for path in (cmd.get(key) or [])
                             if isinstance(path, str) and 0 < len(path) <= 4096][:4096]
                    if paths:
                        chosen[key] = paths
            msgs, nfiles = self.agent.rewind(index, **chosen)
            ok = msgs >= 0
            if t == "undo_to":
                outcome = getattr(self.agent, "last_rewind", None) or {}
                merged = [str(path) for path in (outcome.get("merged") or [])[:500]] if ok else []
                kept = [str(path) for path in (outcome.get("kept") or [])[:500]] if ok else []
                conflicts = [{"path": str(row.get("path", "")), "reason": str(row.get("reason", "changed"))}
                             for row in (outcome.get("conflicts") or [])[:500] if isinstance(row, dict)]
                error = str(outcome.get("error") or "")[:500]
                self.em.emit("undo_result", request_id=str(cmd["request_id"]), index=index, ok=ok,
                             files_restored=nfiles if ok else 0, conflicts=conflicts,
                             left=[str(path) for path in (outcome.get("left") or [])[:500]],
                             stopped=int(outcome.get("stopped") or 0),
                             **({"git": True} if ok and outcome.get("git") else {}),
                             **({"merged": merged} if merged else {}), **({"kept": kept} if kept else {}),
                             **({"error": error} if error and not ok else {}))
                # The `rewound` every client knows, for what it redraws on one (not the answer).
                self.em.emit("rewound", ok=ok, files_restored=nfiles)
            else:
                self.em.emit("rewound", ok=ok, files_restored=nfiles,
                             **_request_fields(request_id))
            if ok:
                self._emit_history()
                if agents_before or self._agents_total():   # an empty list has nothing to drop
                    self._emit_agents()
                self._emit_context()
        elif t == "list_retained_tasks":
            self._emit_retained_tasks(request_id)
        elif t == "resolve_retained_task":
            task_id = str(cmd.get("id", ""))
            action = str(cmd.get("action", ""))
            if action == "drop" and cmd.get("confirm") is not True:
                self.em.emit("error", message="dropping retained work requires explicit confirmation",
                             **_request_fields(request_id))
                self._emit_retained_tasks(request_id)
                return
            result = self.agent.resolve_retained_task(task_id, action)
            if result.status == "applied":
                warning = f" Cleanup warning: {result.cleanup_error}." if result.cleanup_error else ""
                self.em.emit("info", message=f"Applied retained task {task_id}: "
                             f"{len(result.paths)} path(s). Use rewind to undo.{warning}")
            elif result.status == "partial":
                # Same reason as the terminal path: a partial success is not an error, and the
                # files that DID land must be named.
                held = (f" Still held: {', '.join(result.conflicts[:12])}."
                        if result.conflicts else "")
                self.em.emit("info", message=f"Partly applied retained task {task_id}: "
                             f"{len(result.paths)} path(s).{held} Use rewind to undo what landed; "
                             f"the rest stays retained.")
            elif result.status == "clean":
                warning = f" Cleanup warning: {result.cleanup_error}." if result.cleanup_error else ""
                self.em.emit("info", message=f"Retained task {task_id} had no remaining changes.{warning}")
            elif result.status == "dropped":
                self.em.emit("info", message=f"Dropped retained task {task_id}.")
            else:
                conflicts = (f" Conflicts: {', '.join(result.conflicts[:12])}."
                             if result.conflicts else "")
                self.em.emit("error", message=f"Could not {action} retained task {task_id}: "
                             f"{result.error or result.status}.{conflicts}")
            self._emit_retained_tasks(request_id)
        elif t == "server_window":
            # From now on this client hears when it changes too (another model, a server restarted).
            # The answer is what is known now; the server is asked in the background, and a window
            # it reports arrives as the next server_window.
            self._server_window_wanted = True
            self._emit_server_window(request_id, force=True)
            self._publish_model_capabilities()
        elif t == "context_breakdown":
            # What fills the window, part by part, scaled to what the meter shows (its estimate).
            try:
                threshold = float(self.config.get("compact_threshold", 0.85))
            except (AttributeError, TypeError, ValueError):
                threshold = 0.85
            if not math.isfinite(threshold) or threshold <= 0:
                threshold = 0.85
            self.em.emit("context_breakdown", **self.agent.context_breakdown(self._context_window_size(), threshold),
                         **_request_fields(request_id))
        elif t == "compact":
            if not self.agent.maybe_compact(force=True, trigger="manual", notify=False):
                self.em.emit("command_rejected", command=t, reason="compaction_failed",
                             message=self.agent._last_persist_error
                             or "context compaction failed", **_request_fields(request_id))
                return
            self.em.emit("compacted", **self.agent.compaction_status(),
                         **_request_fields(request_id))
            self._emit_context(request_id)
        elif t == "list_monitors":
            self._emit_monitors(request_id)
        elif t == "list_agents":
            self._emit_agents(request_id)
        elif t == "list_troupes":
            self._emit_troupes(request_id)
        elif t == "stop_troupe":
            from . import troupe_agent
            target = str(cmd.get("run_id") or "")
            if not troupe_agent.stop(self.agent, target):
                self.em.emit("info", message=f"no running troupe '{target[:64]}'")
            self._emit_troupes(request_id)
        elif t == "agent_control":
            self._agent_control(cmd)
        elif t == "background_now":
            self._background_now(cmd)
        elif t == "restart_monitor":
            # The Restart on a monitor that did not come back on its own when the chat reopened.
            # Idle only: its note joins the transcript, which a running turn is writing.
            if self._busy():
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="DGC is working; press Restart again when the turn ends",
                             **_request_fields(request_id))
                return
            key = str(cmd.get("key") or "")[:32]
            if not self._bring_back_monitors(lambda: self.agent.restart_monitor(key), request_id):
                self.em.emit("command_rejected", command=t, reason="unknown_monitor",
                             message="that monitor is no longer waiting to be restarted",
                             **_request_fields(request_id))
        elif t == "rerun_task":
            # Run again / Resume on a command, sub-agent or troupe a restart stopped. Idle only, as
            # restart_monitor: its note joins the transcript, which a running turn is writing.
            if self._busy():
                self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                             message="DGC is working; press it again when the turn ends",
                             **_request_fields(request_id))
                return
            key = str(cmd.get("key") or "")[:32]
            how = "resume" if cmd.get("how") == "resume" else "again"
            if not self._bring_back_monitors(lambda: self.agent.rerun_task(key, how), request_id):
                self.em.emit("command_rejected", command=t, reason="unknown_task",
                             message="that work is no longer waiting to be run again",
                             **_request_fields(request_id))
        elif t == "cancel_wakeup":
            self._handle_cancel_wakeup(cmd)
        elif t == "goal_runs":
            # A session's goal history (asked 12 Nov): every goal it ran, the current one last.
            self.em.emit("goal_runs", runs=self.agent.goal_runs(), **_request_fields(request_id))
        elif t == "stop_monitor":
            # Never blocks the command loop: the group is signalled here and reaped by its reader,
            # which reports monitor_ended when it is gone.
            hub = self.agent.monitors
            target = str(cmd.get("id") or "")
            if target == "all":
                hub.stop_all("stopped")
            elif not hub.stop(target, "stopped"):
                self.em.emit("info", message=f"no running monitor '{target[:64]}'")
            self._emit_monitors(request_id)
        elif t == "list_background_shells":
            self._background_shells_on = True
            self._emit_background_shells(request_id)
        elif t == "stop_background_shell":
            # Like stop_monitor, never blocks the command loop: the group is signalled here and
            # reaped on its own thread, and the shell's end is pushed as it lands.
            from . import tools
            self._background_shells_on = True
            target = str(cmd.get("id") or "")
            if tools.stop_background_shell(target, self._chat_tool_owners()) == "unknown":
                self.em.emit("command_rejected", command=t, reason="unknown_task",
                             message=f"this chat has no background shell '{target[:64]}'",
                             **_request_fields(request_id))
                return
            # "ended" is answered like "stopping": a Stop that lands as the shell exits is not an
            # error, and the list it gets back shows how it ended.
            self._emit_background_shells(request_id)
        elif t == "get_background_output":
            self._background_shells_on = True
            self._emit_background_output(cmd, request_id)
        elif isinstance(t, str) and t.startswith("artifact_"):
            host = getattr(self, "_host", None)
            if host is not None:
                host.artifacts().dispatch(cmd)
            else:
                if getattr(self, "_artifact_commands", None) is None:
                    from .artifact_commands import ArtifactCommands
                    self._artifact_commands = ArtifactCommands(self.em.emit, self.config)
                self._artifact_commands.dispatch(cmd)
        elif t in ("mods_list", "mod_set", "mod_command", "mod_action", "watch_mod_offers", "mod_offer_answer"):
            self._mods_command(cmd, request_id)
        elif t == "list_artifacts":
            self._emit_artifacts(request_id)
        elif t == "stop_artifact":
            from . import artifacts
            artifacts.stop(str(cmd.get("id", "")))
            self._emit_artifacts(request_id)
        elif t == "set_config":
            from .subscriptions import ENGINE_KEYS as _sub_keys
            session_route = cmd.get("scope") == "session"
            if self._busy():
                # An editor saves the whole settings form, so ~25 keys ride along with the one the
                # user actually moved. Rejecting on key NAMES made every mid-turn save fail on an
                # untouched neighbour -- which is what made `context_size` unchangeable even after
                # it was declared live-safe. Only a value that would really move the route waits.
                unsafe = sorted(
                    key for key, value in dict(cmd.get("values") or {}).items()
                    if key not in _LIVE_SAFE_CONFIG_KEYS and not self._config_unchanged(key, value))
                if unsafe:
                    self.em.emit("command_rejected", command=t, reason="turn_in_progress",
                                 message=f"{unsafe[0]} cannot change while a turn is running; "
                                         "cancel or wait", **_request_fields(request_id))
                    return
            values, problem = _validated_config_values(cmd.get("values"), _sub_keys)
            if problem or values is None:
                self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                             message=problem or "invalid settings values",
                             **_request_fields(request_id))
                return
            # 0.52: a session's own agents model and its own sub-agents fallback (Settings > Sub-agents for every other
            # chat), each a group of model, address, API and key.
            agents_groups = {prefix: {f"{prefix}{key}" for key in ("model", "base_url", "api_mode", "api_key")}
                             for prefix in ("subagent_", "subagent_fallback_")}
            if session_route and not set(values).issubset({
                    "subscription_engine", "subscription_model", "subscription_effort",
                    "fallback_model", "fallback_base_url", "fallback_api_mode", "fallback_api_key",
                    "fallback_engine", *agents_groups["subagent_"], *agents_groups["subagent_fallback_"]}):
                self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                             message="session route may only change its subscription engine, model and effort, its fallback, "
                                     "its agents model and their fallback",
                             **_request_fields(request_id))
                return
            for prefix, words in (("subagent_", "the agents model"), ("subagent_fallback_", "the sub-agents' fallback")):
                if session_route and set(values) & (agents_groups[prefix] - {f"{prefix}api_key"}):
                    from .sessions import _clean_agents_route
                    proposed = {key: str(values.get(f"{prefix}{key}", self.config.get(f"{prefix}{key}", "")) or "")
                                for key in ("model", "base_url", "api_mode")}
                    if _clean_agents_route(proposed) is None:
                        self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                                     message=f"{words}'s address must be a plain HTTP or HTTPS URL",
                                     **_request_fields(request_id))
                        return
            settings_agents = {}
            # Settings' sub-agents keys (the editor's, never saved by DGC): every other open chat that follows Settings
            # on that address gets it too, or its sub-agents would run keyless after following a new address (0.52).
            settings_keys = ({prefix: values[f"{prefix}api_key"] for prefix in agents_groups
                              if f"{prefix}api_key" in values} if not session_route else {})
            own_groups = [prefix for prefix in agents_groups
                          if not session_route and set(values) & agents_groups[prefix]
                          and getattr(self.config, "_agents_own", lambda _prefix: False)(prefix)]
            if own_groups:
                # Settings > Sub-agents changed from a session that chose its own agents model (or fallback): Settings
                # is saved for every other chat, and this session keeps its own (0.52). A fresh Config owns the save,
                # as save_model_provider's does; Settings' key stays with the editor, as it does for every chat.
                for prefix in own_groups:
                    settings_agents.update({key: values.pop(key) for key in (f"{prefix}model", f"{prefix}base_url",
                                                                             f"{prefix}api_mode") if key in values})
                    values.pop(f"{prefix}api_key", None)
                try:
                    from .config import Config as _Fresh
                    fresh = _Fresh(project_root=self.config.project_root)
                    for key, value in settings_agents.items():
                        fresh.set(key, value)
                    host = getattr(self, "_host", None)
                    if host is not None:            # the others follow what is on disk now
                        host._user_state_saved(self.config, set(settings_agents), False)
                except Exception:                   # noqa: BLE001
                    self.em.emit("command_rejected", command=t, reason="config_apply_failed",
                                 message="Settings' agents model could not be saved.", **_request_fields(request_id))
                    return
            config_get = getattr(self.config, "get", None)
            if "search_api_key" in values:
                # An older editor's one key field: the key of the provider this save selects (else the one
                # selected now), kept as that provider's own. A provider that takes no key keeps none.
                shared = values.pop("search_api_key")
                chosen = values.get("search_provider",
                                    config_get("search_provider", "duckduckgo") if callable(config_get) else "")
                slot = search_key_name(chosen)
                if slot:
                    values.setdefault(slot, shared)
            current_engine = (config_get("subscription_engine", "") if callable(config_get) else
                              getattr(self.config, "data", {}).get("subscription_engine", ""))
            selected_engine = str(values.get("subscription_engine", current_engine))
            from . import subscriptions as _subscriptions
            try:
                _subscriptions.validate_engine_mode(
                    selected_engine,
                    str(getattr(self.agent, "mode", None)
                        or (config_get("mode", "default") if callable(config_get) else "default")),
                )
            except _subscriptions.EngineModeUnsupported as exc:
                self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                             message=str(exc),
                             **_request_fields(request_id))
                return
            if selected_engine in ("qwen", "kimi") and values.get("subscription_effort"):
                self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                             message=f"{selected_engine} does not expose a subscription effort flag",
                             **_request_fields(request_id))
                return
            previous_engine = str(current_engine)
            if "subscription_engine" in values and selected_engine != previous_engine:
                values.setdefault("subscription_model", "")
                values.setdefault("subscription_effort", "")
            if "subscription_engine" in values and not selected_engine:
                values["subscription_model"] = ""
                values["subscription_effort"] = ""
            if values.get("sandbox") is True:
                from . import sandbox
                if not sandbox.available():
                    self.em.emit(
                        "command_rejected", command=t, reason="sandbox_unavailable",
                        message="sandbox remains off because no supported confinement backend was found",
                        **_request_fields(request_id))
                    return
            secret_keys = ("subagent_api_key", "fallback_api_key", "subagent_fallback_api_key")
            refresh = bool(set(values) & {
                "api_mode", "provider_state", "prompt_cache", "prompt_cache_key",
                "provider_capabilities", "capability_cache_ttl_s", "context_size",
                "prompt_cache_ttl", "ollama_keep_alive",
                "model_first_token_timeout_s", "model_idle_timeout_s",
            })
            # Config.set normally persists each key. Suspend that behavior while staging so another
            # process cannot observe half of a route change, then commit the complete validated
            # snapshot once. Endpoint invalidation still runs before process-local replacement keys.
            data_before = copy.deepcopy(self.config.data)
            attr_before = {
                attr: copy.deepcopy(getattr(self.config, attr))
                for attr in ("_stored_secrets", "_stored_provider_identity",
                             "_provider_secret_identity", "_env_secret_keys", "_explicit_keys",
                             "_ephemeral_keys", "_held_keys")
                if hasattr(self.config, attr)
            }
            missing = object()
            client_before = getattr(self.agent, "client", missing)
            gate_before = getattr(self.agent, "autonomous_gate", missing)
            gate_max_before = getattr(self.agent, "autonomous_max_turns", missing)
            has_persist_flag = hasattr(self.config, "_persist")
            persist_before = getattr(self.config, "_persist", None)
            try:
                if has_persist_flag:
                    self.config._persist = False
                for key, value in values.items():
                    if key not in secret_keys:
                        self.config.set(key, value)
                if session_route:
                    self.config.mark_ephemeral(*values.keys())
                if has_persist_flag:
                    self.config._persist = persist_before
                for key in secret_keys:
                    if key in values:
                        runtime_secret = getattr(self.config, "set_runtime_secret", None)
                        if callable(runtime_secret):
                            runtime_secret(key, values[key])
                        else:
                            self.config.data[key] = values[key]
                            self.config._env_secret_keys.add(key)
                save = getattr(self.config, "save", None)
                if callable(save):
                    save()
                if refresh:
                    self.agent.refresh_client()
                elif "ultra_mode" in values:
                    # Ultra changes the trusted system policy/tool exposure immediately without
                    # rebuilding the provider transport.
                    self.agent._refresh_system()
                # These settings are cached on the agent at construction; publish them only after
                # both the durable commit and any client rebuild have succeeded.
                if "autonomous_gate" in values:
                    self.agent.autonomous_gate = values["autonomous_gate"]
                if "autonomous_max_turns" in values:
                    self.agent.autonomous_max_turns = values["autonomous_max_turns"]
                if session_route and values and not self.agent._persist(shared=True):
                    raise RuntimeError(getattr(self.agent, "_last_persist_error", "")
                                       or "the Work session could not save its model route")
            except Exception as exc:
                if has_persist_flag:
                    self.config._persist = persist_before
                self.config.data = data_before
                for attr, snapshot in attr_before.items():
                    setattr(self.config, attr, snapshot)
                if client_before is not missing:
                    self.agent.client = client_before
                if gate_before is not missing:
                    self.agent.autonomous_gate = gate_before
                if gate_max_before is not missing:
                    self.agent.autonomous_max_turns = gate_max_before
                try:
                    save = getattr(self.config, "save", None)
                    if callable(save):
                        save()
                except Exception:
                    pass
                self.em.emit(
                    "command_rejected", command=t, reason="config_apply_failed",
                    message=f"settings were not applied ({type(exc).__name__})",
                    **_request_fields(request_id))
                return
            finally:
                if has_persist_flag:
                    self.config._persist = persist_before
            self._emit_config(request_id)
            if settings_agents or (session_route and set(values) & (agents_groups["subagent_"]
                                                                    | agents_groups["subagent_fallback_"])):
                self._emit_agents_model(request_id)
            if settings_keys and getattr(self, "_host", None) is not None:
                from .config import USER_CONFIG, _read_config_payload
                on_disk = _read_config_payload(USER_CONFIG) or {}
                for prefix, settings_key in settings_keys.items():
                    if isinstance(settings_key, str):
                        address = str(on_disk.get(f"{prefix}base_url", "") or "")
                        self._host.share_agents_key(self.config, address, settings_key, prefix=prefix)
            if "subscription_engine" in values or "prompt_cache" in values:
                self._publish_cache_clock(current=True)  # whose cache the next turn uses changed
            if "subscription_engine" in values and getattr(self, "_server_window_wanted", False):
                self._emit_server_window()               # a subscription CLI's window is not the server's
            if "thinking" in values or "subscription_effort" in values:
                active_engine = str(self.config.get("subscription_engine", "") or "").strip()
                shown = ((str(self.config.get("subscription_effort", "") or "").strip() or "off")
                         if active_engine else str(self.config.get("thinking", "off") or "off"))
                self.em.emit("think_changed", think=shown, **_request_fields(request_id))
            if "context_size" in values:
                self._emit_context(request_id)
        elif t == "get_agents_model":
            self._emit_agents_model(request_id)
        elif t == "reset_agents_model":
            # "Same as settings": this session drops its own agents model and follows Settings again (0.52); `part`
            # "model" or "fallback" (capabilities.subagent_fallback) drops only that one, and none drops both.
            part = cmd.get("part")
            if part not in (None, "model", "fallback"):
                self.em.emit("command_rejected", command=t, reason="invalid_config_value",
                             message='part must be "model" or "fallback"', **_request_fields(request_id))
                return
            before = (copy.deepcopy(self.config.data), set(getattr(self.config, "_ephemeral_keys", set())),
                      set(getattr(self.config, "_held_keys", set())), set(getattr(self.config, "_env_secret_keys", set())),
                      dict(getattr(self.config, "_provider_secret_identity", {})))
            if part in (None, "model"):
                self.config.restore_agents_route(None)
            if part in (None, "fallback"):
                self.config.restore_agents_fallback(None)
            if not self.agent._persist(shared=True):
                (self.config.data, self.config._ephemeral_keys, self.config._held_keys, self.config._env_secret_keys,
                 self.config._provider_secret_identity) = before
                self.em.emit("command_rejected", command=t, reason="session_save_failed",
                             message="The session could not save its agents model.", **_request_fields(request_id))
                return
            self._emit_config(request_id)
            self._emit_agents_model(request_id)
        elif t == "get_config":
            fields = cmd.get("fields")
            if isinstance(fields, list):
                self._config_fields = frozenset(f for f in fields if f in _CONFIG_OPT_IN_FIELDS)
                # 0.48: the prompt-cache settings travel in an event of their own (cache_settings),
                # never as new fields on `config`, which a published SDK would refuse.
                if "cache_settings" in fields:
                    self._cache_settings_wanted = True
                # The Pips-wide default model, for Settings -> Agents, in an event of its own too.
                if "pips_settings" in fields:
                    self._pips_settings_wanted = True
                # How long DGC waits on a model (Settings -> Models -> Advanced), in an event of its own too.
                if "model_wait_settings" in fields:
                    self._model_wait_settings_wanted = True
                # How hard helpers think (Settings -> Models -> Sub-agents), in an event of its own too.
                if "subagent_settings" in fields:
                    self._subagent_settings_wanted = True
            self._emit_config(request_id)
        elif t == "status":
            active_engine = str(self.config.get("subscription_engine", "") or "").strip()
            active_model = (str(self.config.get("subscription_model", "") or "").strip()
                            or f"{active_engine} default") if active_engine else self.config.model
            active_think = (str(self.config.get("subscription_effort", "") or "").strip()
                            or "off") if active_engine else self.config.get("thinking", "off")
            self.em.emit("status", model=active_model, mode=self.agent.mode,
                         think=active_think, base_url=self.config.base_url,
                         subscription_engine=active_engine,
                         ultra_mode=bool(self.config.get("ultra_mode", False)),
                         goal=self._goal_snapshot(),
                         context_used=self.agent.estimate_tokens(),
                         context_size=self._context_window_size(),
                         busy=self._busy() or bool(getattr(self, "_queue", None)),
                         **_request_fields(request_id))
        elif t == "inspect_plugin":
            # Reading a package runs DURING a turn. Someone opening the review for an app connector
            # to decide whether to connect it was told "Wait for the current turn or plugin
            # operation before changing packages" -- they had changed nothing and asked to change
            # nothing. Codex draws the same line: its analog is its least-serialized RPC, and the
            # only thing it blocks on a running turn is a change to what that turn is ALLOWED to do.
            if not self._start_package_reader(lambda: self._plugin_operation(cmd), label="plugin-read"):
                self.em.emit("command_rejected", command=t, reason="busy", request_id=cmd.get("request_id"),
                             message="Another package is being read. Try again in a moment.")
        elif t in {"uninstall_plugin", "add_plugin_marketplace", "remove_plugin_marketplace", "refresh_plugin_marketplace", "create_plugin"}:
            # These change what DGC can run -- not what a turn is allowed to do -- so they run beside
            # a turn, on the package slot. They wait only for another package operation.
            if not self._start_package_reader(lambda: self._plugin_operation(cmd), label="plugin-operation"):
                self.em.emit("command_rejected", command=t, reason="busy", request_id=cmd.get("request_id"),
                             message="Another plugin operation is running. Try again in a moment.")
        elif t == "list_plugin_marketplaces":
            terminal = self._plugin_operation(cmd)
            if callable(terminal): terminal()
        elif t == "list_plugins":
            self.em.emit("plugin_catalog", items=self._editor_plugins(), **_request_fields(request_id))
        elif t == "set_plugin_permission":
            # What one plugin may do without asking, from its page in Settings: the same setting Pips settings →
            # Plugins sets. Work honours Always ask; the next call reads it, mid-turn too.
            from .plugins import PluginError, set_permission
            from .pip_plugins import installed as plugin_infos
            name, level = str(cmd.get("plugin") or "")[:64], str(cmd.get("level") or "")
            try:
                infos = plugin_infos(self.config)
                if name not in infos:
                    raise PluginError(f"{name or 'That plugin'} isn't added in Settings → Plugins, or it's turned off "
                                      "there.")
                set_permission(name, level, money=bool(infos[name].get("money")))
            except PluginError as exc:
                self.em.emit("command_rejected", command=t, reason="invalid", message=str(exc)[:500],
                             **_request_fields(request_id))
            else:
                self.em.emit("plugin_catalog", items=self._editor_plugins(), **_request_fields(request_id))
        elif t in ("set_plugin_key", "remove_plugin_key", "set_plugin_sign_in_scopes"):
            # On the package slot like Connect: saving a key changes what DGC can reach, not what a turn may do.
            run = self._plugin_sign_in_scopes if t == "set_plugin_sign_in_scopes" else self._plugin_key
            if not self._start_package_reader(lambda: run(cmd), label="plugin-key"):
                self.em.emit("command_rejected", command=t, reason="busy", request_id=cmd.get("request_id"),
                             message="Another plugin operation is running. Try again in a moment.")
        elif t == "install_plugin":
            # Beside the turn, on the package slot: "Wait for the current turn" was what the user got
            # for clicking Connect mid-turn. The new tools reach that turn's next model request.
            if not self._start_package_reader(lambda: self._install_plugin(cmd), label="plugin-install"):
                self.em.emit("command_rejected", command=t, reason="busy",
                             request_id=cmd.get("request_id"),
                             message="Another plugin operation is running. Try again in a moment.")
        elif t == "shutdown":
            raise _Shutdown()
        else:
            self.em.emit("error", message=f"unknown command: {t!r}")

    # ================================================================================================
    # 0.40.0 lane sections. Each lane owns exactly one section below and fills in its own methods;
    # the foundation only placed the hooks `_history` calls, as no-ops that mutate nothing. Keep at
    # least one untouched line between sections so parallel lanes merge cleanly.
    # ================================================================================================

    # ---- 0.40 agents ------------------------------------------------------------------------------
    # Lock order: the registry's publish lock is held while this listener emits (so frames go out in
    # the order the states changed), then the emitter's lock. Nothing here calls back into the
    # registry from the listener; a snapshot is emitted from a timer or the command loop instead.
    _AGENT_FRAMES = {"started": "agent_started", "updated": "agent_updated", "ended": "agent_ended"}

    def _on_subagent(self, kind: str, payload: dict) -> None:
        """Sub-agent registry callbacks, from task workers, the stall watcher and its flush timer."""
        try:
            name = self._AGENT_FRAMES.get(kind)
            if name is None:
                if kind == "resync":
                    self._schedule_agents_snapshot()
                elif kind == "continued":
                    # A finished helper went back to work (dgc/helper_memory.py): its own row, running again, said
                    # by a snapshot now, before any frame of its new run (an older client ignores agent_updated for
                    # a row it has as ended), then agent_runs to a client that watches runs. Safe here: the registry
                    # notifies outside its record lock, and its publish lock is re-entrant.
                    self._emit_agents()
                return
            fields = dict(payload)
            if not self._agent_faces_on():
                fields.pop("face_slot", None)    # undeclared, it would fail an older client
            if name == "agent_started" and not fields.get("turn_id"):
                turn_id = getattr(self.ui, "turn_id", "")
                if isinstance(turn_id, str) and turn_id:
                    fields["turn_id"] = turn_id
            self.em.emit(name, **fields)
        except Exception:
            # A frame that failed validation is lost; a snapshot shortly after heals the client.
            self._schedule_agents_snapshot()

    def _history_restored_agent_cards(self, items: list) -> list:
        """After compaction, put spawn cards back in the human log (not the model window).

        Compaction folds `task` calls out of the live messages, so resume used to dump identity
        chips under the last answer. The model still sees only the summary. The panel gets the
        original spawn cards after the compaction marker, so chips sit where that work ran.
        """
        registry = getattr(getattr(self, "agent", None), "subagents", None)
        if registry is None or not items:
            return items
        compacted = any(isinstance(it, dict) and it.get("role") == "compaction" for it in items)
        if not compacted:
            return items
        present = {it.get("call_id") for it in items
                   if isinstance(it, dict) and it.get("type") == "tool_call"
                   and it.get("name") == "task" and it.get("call_id")}
        cards = []
        for rec in registry.snapshot().get("items") or []:
            if not isinstance(rec, dict):
                continue
            call_id = rec.get("call_id")
            if not call_id or call_id in present:
                continue
            if rec.get("state") not in ("finished", "failed", "stopped"):
                continue
            description = str(rec.get("description") or "Agent")
            args = {"description": description}
            cards.append({"type": "tool_call", "call_id": call_id, "name": "task",
                          "args": args, "summary": description[:120]})
            message = str(rec.get("message") or "")
            output = message or f"Sub-task '{description}' {rec.get('state')}."
            cards.append({"type": "tool_result", "call_id": call_id, "name": "task",
                          "output": output[:4000],
                          "is_error": rec.get("state") == "failed", "is_diff": False})
        if not cards:
            return items
        idx = 0
        for i, it in enumerate(items):
            if isinstance(it, dict) and it.get("role") == "compaction":
                idx = i + 1
        return items[:idx] + cards + items[idx:]

    def _agent_control(self, cmd: dict) -> None:
        """Steer or stop ONE background sub-agent, for the user -- or stop one foreground one.

        `close` on a FOREGROUND child (capabilities.agent_control_foreground) stops that child alone:
        its parent's `task` call returns saying the user stopped it, and the turn goes on to its next
        model round. Its siblings, its parent and the turn are untouched (Agent.close_foreground).

        DELIBERATELY NOT IN `_BUSY_MUTATIONS`, and this is the reason, because the next reader will
        want to put it there beside resolve_retained_task. A background child mostly exists WHILE a
        turn runs -- that is what `background: true` is for -- so stopping one that is going the
        wrong way is the case this command is FOR, and refusing it for the turn's duration would
        refuse the feature in the only case it has. It is safe mid-turn because it takes no
        workspace mutation lease and opens no checkpoint point, which are the two things that make
        resolve_retained_task unsafe: `close` sets one threading.Event, and `message` appends under
        the CHILD's own `_steer_lock`. Bounded, but bounded by one `_drain_steer` pass, which holds
        that lock across a system-prompt rebuild that READS THE PROJECT'S MEMORY FILES FROM DISK
        (`load_memories`, under `_mode_lock` via `_refresh_system`) -- local reads of small files,
        no network and no lease, but not the "no I/O" this once claimed. That bound matters because `dispatch` is called
        synchronously from the loop that reads stdin, so a handler that waits stalls every later
        command, `cancel` included.

        DELIBERATELY NOT IN `_WAKE_NEUTRAL_COMMANDS` either: it is the user acting on the work, not
        reading it, so a monitor wake waits a delay after it like every other action.

        `action` is an enum in COMMAND_FIELDS, so command_error rejects anything else before this
        runs and the two branches below are exhaustive.
        """
        request_id = cmd.get("request_id")
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
            self.em.emit("command_rejected", command="agent_control", reason="invalid_request_id",
                         message="request_id must contain 1-128 characters")
            return
        agent_id = str(cmd.get("id") or "").strip()
        if not agent_id or len(agent_id) > 128:
            self.em.emit("command_rejected", command="agent_control", reason="unknown_agent",
                         request_id=request_id,
                         message="id must name one sub-agent")
            return
        if str(cmd.get("action") or "") == "close":
            signalled, why = self.agent.close_detached(agent_id)
            if not signalled and why == "unknown":
                # Not a background child: a foreground one, at any depth, or nothing at all.
                signalled, why = self.agent.close_foreground(agent_id)
            if not signalled:
                self.em.emit(
                    "command_rejected", command="agent_control",
                    reason="already_ended" if why == "finished" else "unknown_agent",
                    request_id=request_id,
                    message=(f"sub-agent {agent_id} has already finished" if why == "finished"
                             else f"no sub-agent {agent_id} is running"))
                return
            # The correlated `request_id` IS the acknowledgement, and the refreshed `agents`
            # snapshot carries it. Be precise about what that snapshot says: NOTHING has changed at
            # this instant -- a close sets a cancel Event, and the record still reads "running"
            # until the child's own thread notices. The state change arrives later as `agent_ended`.
            # A close therefore needs no event of its own: a second event for one transition gives
            # every client two chances to disagree about when it happened.
            self._emit_agents(request_id)
            return
        text = cmd.get("text")
        if not isinstance(text, str) or not text.strip():
            self.em.emit("command_rejected", command="agent_control", reason="invalid_message",
                         request_id=request_id,
                         message="text must contain the message to send")
            return
        if len(text) > _MAX_AGENT_MESSAGE_CHARS:
            self.em.emit(
                "command_rejected", command="agent_control", reason="too_large", request_id=request_id,
                message=f"a sub-agent message exceeds the {_MAX_AGENT_MESSAGE_CHARS}-character limit")
            return
        delivered, why = self.agent.message_detached(agent_id, text)
        # A child that would not take the message is REPORTED, never turned into a rejected
        # command: the panel has to be able to tell "the child did not take it" from "the command
        # was malformed", and the user's words must stay on the wire either way.
        self.em.emit(
            "agent_message", request_id=request_id, agent_id=agent_id,
            text=redact_value(text, secret_values(getattr(self, "config", None))),
            delivered=bool(delivered),
            **({"reason": _AGENT_MESSAGE_WIRE_REASON.get(why, "unknown")} if why else {}))

    def _background_now(self, cmd: dict) -> None:
        """Run in background: the person moves what the turn waits on (dgc/background_now.py).

        Like agent_control, deliberately not in _BUSY_MUTATIONS -- a running turn is the only time
        there is anything to move -- and safe on the loop that reads stdin: a move flips one state
        under one lock, and the waiting turn's own thread does the rest.
        """
        request_id = cmd.get("request_id")
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
            self.em.emit("command_rejected", command="background_now", reason="invalid_request_id",
                         message="request_id must contain 1-128 characters")
            return
        agent_id = str(cmd.get("agent_id") or "").strip()
        call_id = str(cmd.get("call_id") or "").strip()
        if bool(agent_id) == bool(call_id) or len(agent_id) > 128 or len(call_id) > 256 or "all" in (agent_id, call_id):
            self.em.emit("command_rejected", command="background_now", reason="invalid_command",
                         request_id=request_id, message="name one agent_id or one call_id")
            return
        moved, _ = self.agent.background_now(agent_id or call_id, "agent" if agent_id else "")
        if not moved:
            self.em.emit("command_rejected", command="background_now", reason="not_waiting",
                         request_id=request_id,
                         message="the turn is no longer waiting on that: it has already finished")
            return
        for item in moved:
            self.em.emit("moved_to_background", request_id=request_id, kind=item["kind"],
                         **({"agent_id": item["id"]} if item["kind"] == "agent" else {}),
                         **({"call_id": item["call_id"]} if item["call_id"] else {}))
        if any(item["kind"] == "agent" for item in moved):
            self._emit_agents()                  # it is listed as a background agent from now on

    def _emit_troupes(self, request_id: str | None = None) -> None:
        """Every troupe this chat started, newest first: the card a reconnecting editor repaints."""
        runs = list((getattr(getattr(self, "agent", None), "_troupes", None) or {}).values())
        runs.sort(key=lambda run: run.started_at, reverse=True)
        # The wire fields only: a snapshot also carries in-process extras (its estimate in words).
        self.em.emit("troupes", runs=[{key: snap[key] for key in _TROUPE_WIRE_FIELDS}
                                      for snap in (run.snapshot() for run in runs[:20])],
                     **_request_fields(request_id))

    def _emit_agents(self, request_id: str | None = None) -> None:
        """The `agents` snapshot: every active record, then the most recent ended, exact counts."""
        registry = getattr(getattr(self, "agent", None), "subagents", None)
        if registry is None:
            return
        faces = self._agent_faces_on()
        # A row's DGC Router system (`system`, a name) travels inside its item, as by_model rows carry theirs: live, an
        # editor also hears it from router_status's leases, but a reopened chat has no lease left, only its records.
        # A key inside an item never fails a client (an SDK reads the keys it knows); face_slot keeps its handshake.
        dropped = set() if faces else {"face_slot"}
        registry.snapshot(emit=lambda snap: self.em.emit(
            "agents",
            items=[{key: value for key, value in item.items() if key not in dropped} for item in snap["items"]],
            total=snap["total"], active=snap["active"], **_request_fields(request_id)))
        self._emit_agent_runs()                 # its helpers' runs, after the rows they belong to

    # ---- a finished helper continued with its memory (0.48, dgc/helper_memory.py) -----------------
    def _agent_runs_on(self) -> bool:
        """This chat's client draws a helper's runs (it sent watch_agent_runs)."""
        return getattr(getattr(self, "ui", None), "_agent_runs_enabled", False) is True

    def _emit_agent_runs(self, only=None, request_id: str | None = None) -> None:
        """`agent_runs`: the helpers that can be continued, or have been, with each one's runs. Only to a client that
        asked; with `only`, just those (a reply to continue_agent, or one helper's runs changing)."""
        if not self._agent_runs_on():
            return
        from . import helper_memory
        try:
            items = helper_memory.runs_items(self.agent, only)
        except Exception:                               # noqa: BLE001 -- a view, never the chat's work
            items = []
        if only is not None and not items and request_id is None:
            return
        secrets = secret_values(getattr(self, "config", None))
        self.em.emit("agent_runs", items=redact_value(items, secrets), **_request_fields(request_id))

    def _on_helper_runs(self, ids) -> None:
        """A helper's runs changed on some thread: a run ended and was kept, or a continuation started or failed."""
        try:
            self._emit_agent_runs([str(item) for item in ids or ()])
        except Exception:
            pass

    def _continue_agent(self, cmd: dict, request_id: str | None) -> None:
        """The person's "Ask it to do more": the finished helper `id` continues, with its memory, in the background.

        No turn starts and the chat stays free; its report comes back like a background helper's (a wake turn and its
        agent_report). Answered by `agent_runs` carrying the request_id, or command_rejected with a reason and a
        sentence to show. Making its copy reads the project and waits for the write lease, so it runs off the stdin
        loop, in the order the requests came (the Pip fixes' queue)."""
        from . import helper_memory

        def reject(reason: str, message: str) -> None:
            self.em.emit("command_rejected", command="continue_agent", reason=reason, message=message[:1000],
                         **_request_fields(request_id))

        agent_id = str(cmd.get("id") or "").strip()
        text = cmd.get("text")
        if not helper_memory.ID_RE.match(agent_id):
            reject("unknown_agent", "That is not one of this chat's helpers.")
            return
        if not isinstance(text, str) or not text.strip():
            reject("invalid_text", "Say what the helper should do now.")
            return
        agent = self.agent

        def go() -> None:
            with self._dispatch_guard():
                changed = self.agent is not agent
            if changed:
                reject("chat_changed", "This chat changed before the helper could start. Ask again.")
                return
            try:
                helper_memory.continue_helper(agent, agent_id, text, by="you", background=True)
            except helper_memory.Refused as refused:
                reject(refused.reason, str(refused))
                return
            except Exception as exc:                    # noqa: BLE001 -- said, never thrown at stdin
                reject("failed", f"DGC couldn't continue the helper: {type(exc).__name__}: {exc}")
                return
            self._emit_agent_runs([agent_id], request_id=request_id or "")

        self._pip_fix_job(go)

    def _agent_reports_on(self) -> bool:
        """This chat's client draws finished agents' reports (it sent watch_agent_reports)."""
        return getattr(getattr(self, "ui", None), "_agent_reports_enabled", False) is True

    def _agent_faces_on(self) -> bool:
        """This chat's client asked for face slots (set_workspace_roots.agent_faces)."""
        return getattr(getattr(self, "ui", None), "_agent_faces_enabled", False) is True

    def _agents_total(self) -> int:
        registry = getattr(getattr(self, "agent", None), "subagents", None)
        return int(registry.counts().get("total", 0)) if registry is not None else 0

    def _schedule_agents_snapshot(self) -> None:
        """Coalesce resync requests into one `agents` snapshot 0.25 s later."""
        lock = getattr(self, "_agents_timer_lock", None)
        if lock is None:
            return
        with lock:
            if self._agents_timer is not None:
                return

            def fire():
                with lock:
                    self._agents_timer = None
                try:
                    self._emit_agents()
                except Exception:
                    pass
            timer = threading.Timer(0.25, fire)
            timer.daemon = True
            self._agents_timer = timer
            timer.start()
    # ---- end 0.40 agents --------------------------------------------------------------------------


    # ---- 0.40 images ------------------------------------------------------------------------------
    _IMAGE_WORKERS = 2          # get_image answers read, hash and base64 up to 8 MB off the reader
    _IMAGE_QUEUE = 16           # requests in flight or waiting; beyond this the answer is `busy`

    def _request_image(self, request_id: str, ref) -> None:
        """Answer one get_image with exactly one `image` event, served by a small pool so the command
        reader stays free for a Stop while bytes are read."""
        from .image_views import REF_RE
        if not isinstance(ref, str) or not REF_RE.match(ref):
            self.em.emit("image", request_id=request_id, ref=str(ref or "")[:64], image="",
                         reason="invalid_ref")
            return
        lock = self.__dict__.setdefault("_image_lock", threading.Lock())
        with lock:
            if self.__dict__.get("_image_requests", 0) >= self._IMAGE_QUEUE:
                busy = True
            else:
                busy = False
                self._image_requests = self.__dict__.get("_image_requests", 0) + 1
                pool = self.__dict__.get("_image_pool")
                if pool is None:
                    from concurrent.futures import ThreadPoolExecutor
                    pool = self._image_pool = ThreadPoolExecutor(
                        max_workers=self._IMAGE_WORKERS, thread_name_prefix="dgc-image")
        if busy:
            self.em.emit("image", request_id=request_id, ref=ref, image="", reason="busy")
            return
        try:
            pool.submit(self._serve_image, request_id, ref)
        except RuntimeError:                  # the pool is shutting down with the backend
            with lock:
                self._image_requests -= 1
            self.em.emit("image", request_id=request_id, ref=ref, image="", reason="busy")

    def _current_image_record(self, ref: str):
        return next((record for record in reversed(list(getattr(self.agent, "image_views", []) or []))
                     if getattr(record, "ref", None) == ref), None)

    def _serve_image(self, request_id: str, ref: str) -> None:
        from .image_views import resolve
        try:
            session_file = getattr(self.agent, "session_file", None)
            prompt = getattr(self, "_prompt_image_uris", {}).get(ref)
            if prompt is not None and session_file == getattr(self, "_prompt_image_session", None):
                uri, mime, width, height = prompt
                if getattr(self.agent, "session_file", None) != session_file:
                    self.em.emit("image", request_id=request_id, ref=ref, image="", reason="not_found")
                    return
                shape = {"mime": mime, "width": width, "height": height}
                if len(uri) + 512 > int(MAX_EVENT_BYTES * 0.9):
                    self.em.emit("image", request_id=request_id, ref=ref, image="", reason="too_large", **shape)
                else:
                    self.em.emit("image", request_id=request_id, ref=ref, image=uri, **shape)
                return
            record = self._current_image_record(ref)
            if record is None or not session_file:
                self.em.emit("image", request_id=request_id, ref=ref, image="", reason="not_found")
                return
            data, reason, path = resolve(session_file, record)
            # The session may have changed while the file was read: never answer with bytes the
            # conversation now on screen did not view.
            if self._current_image_record(ref) is None or getattr(self.agent, "session_file", None) != session_file:
                self.em.emit("image", request_id=request_id, ref=ref, image="", reason="not_found")
                return
            shape = {"mime": record.mime, "width": record.width, "height": record.height}
            if data is None:
                extra = {**shape, "path": path} if reason == "too_large" and path else {}
                self.em.emit("image", request_id=request_id, ref=ref, image="", reason=reason, **extra)
                return
            import base64
            uri = f"data:{record.mime};base64,{base64.b64encode(data).decode('ascii')}"
            if len(uri) + 512 > int(MAX_EVENT_BYTES * 0.9):
                self.em.emit("image", request_id=request_id, ref=ref, image="", reason="too_large",
                             path=path, **shape)
                return
            self.em.emit("image", request_id=request_id, ref=ref, image=uri, path=path, **shape)
        except Exception:
            # Never exception text: it can carry a path or a provider's words. One reason, no detail.
            try:
                self.em.emit("image", request_id=request_id, ref=ref, image="", reason="unreadable")
            except Exception:
                pass
        finally:
            with self.__dict__.setdefault("_image_lock", threading.Lock()):
                self._image_requests = max(0, self.__dict__.get("_image_requests", 1) - 1)

    def _library_picture_bytes(self, ref, path) -> tuple[bytes | None, str, str]:
        """A picture of this chat for Save to Library: ``(bytes, name, reason)``. By ``ref``, one the session holds (a
        picture you attached, or one a step showed or made), as get_image finds it; by ``path``, a picture in the project
        (never a dot folder or a private file, as a deck's pictures)."""
        import base64
        from .image_views import REF_RE, resolve
        if isinstance(ref, str) and ref:
            if not REF_RE.match(ref):
                return None, "", "invalid_ref"
            session_file = getattr(self.agent, "session_file", None)
            prompt = getattr(self, "_prompt_image_uris", {}).get(ref)
            if prompt is not None and session_file == getattr(self, "_prompt_image_session", None):
                return base64.b64decode(str(prompt[0]).split(",", 1)[1]), "", ""
            record = self._current_image_record(ref)
            if record is None or not session_file:
                return None, "", "not_found"
            data, reason, _path = resolve(session_file, record)
            if data is None:
                return None, "", {"too_large": "too_large", "not_found": "not_found", "changed": "not_found"}.get(reason, "unreadable")
            return data, str(getattr(record, "name", "") or ""), ""
        if isinstance(path, str) and path and len(path) <= 4096:
            from types import SimpleNamespace
            from .tools import _artifact_picture
            try:
                found = _artifact_picture(SimpleNamespace(project_root=Path(self.config.project_root)))(path)
            except Exception:                     # noqa: BLE001 -- outside the project, private, not there
                return None, "", "outside"
            try:
                if not found.is_file():
                    return None, "", "not_found"
                from .image_keep import MAX_BYTES
                if found.stat().st_size > MAX_BYTES:
                    return None, "", "too_large"
                return found.read_bytes(), found.name, ""
            except OSError:
                return None, "", "unreadable"
        return None, "", "invalid_ref"

    def _serve_library_picture(self, request_id: str, cmd: dict) -> None:
        """Answer one library_picture with exactly one event: whether the picture is in the Library and, with keep,
        keep it there kept by you with this session (dgc/image_keep.py), never twice. No exception text is said."""
        from . import image_keep

        def answer(**fields) -> None:
            self.em.emit("library_picture", request_id=request_id, **{"in_library": False, "kept": False, **fields})
        try:
            data, name, reason = self._library_picture_bytes(cmd.get("ref"), cmd.get("path"))
            if data is None:
                answer(reason=reason)
                return
            if len(data) > image_keep.MAX_BYTES:
                answer(reason="too_large")
                return
            try:
                image_keep._mime(data)
            except image_keep.KeepError:
                answer(reason="not_image")
                return
            there = image_keep.held(data)
            if there is not None or cmd.get("keep") is not True:
                title = str((there or {}).get("title") or (there or {}).get("prompt") or "")[:200]
                answer(in_library=there is not None, **({"title": title} if title else {}))
                return
            root = Path(self.config.project_root)
            session = getattr(getattr(self.agent, "session_file", None), "stem", "") or ""
            title = " ".join(str(cmd.get("title") or "").split())[:200] or Path(name).stem or "Picture"
            kept = image_keep.keep(data, title=title, why="", source=str(cmd.get("path") or "work"), surface="work",
                                   where={"project": str(root), **({"session": session} if session else {})}, by="you")
            answer(in_library=True, kept=not kept.get("already"), title=kept["title"])
        except Exception:
            try:
                answer(reason="unreadable")
            except Exception:
                pass

    def _history_mcp_apps(self, kept: list) -> list:
        """The plugin cards a saved tool result showed (MCP Apps), as ``mcp_app_card`` items without their page (the
        client loads it from ``url``, or asks with mcp_app_get): only for a client that draws them."""
        ui = getattr(self, "ui", None)
        if not (callable(getattr(ui, "mcp_apps_shown", None)) and ui.mcp_apps_shown()):
            return []
        from .mcp_apps import event_fields, load_card
        items = []
        for entry in kept:
            record = load_card(entry.get("card_id")) if isinstance(entry, dict) else None
            if record is None or record.get("surface") != "work":
                continue
            ui.__dict__.setdefault("_mcp_app_cards", set()).add(record["card_id"])
            items.append({"type": "mcp_app_card", **event_fields(record, with_html=False)})
        return items

    @staticmethod
    def _history_image_item(call_id, records: list) -> dict:
        return {"type": "tool_images", "call_id": call_id, "images": [""] * len(records),
                "caption": "", "items": [record.to_item() for record in records]}

    def _history_begin_images(self) -> None:
        """Reset per-call image replay state at the start of one `_history` projection. Everything a
        message loop needs is indexed once here, so replay stays linear in messages plus records."""
        from .agent import _COMPACT_PREFIX
        records = [record for record in list(getattr(getattr(self, "agent", None), "image_views", None) or [])
                   if hasattr(record, "to_item")]
        messages = list(getattr(getattr(self, "agent", None), "messages", None) or [])
        last_result: dict = {}          # call id -> the index of its last saved result
        summary = None
        for position, message in enumerate(messages):
            if not isinstance(message, dict):
                continue
            if message.get("role") == "tool":
                last_result[str(message.get("tool_call_id") or "")] = position
            elif (summary is None and message.get("role") == "user"
                  and isinstance(message.get("content"), str)
                  and message["content"].startswith(_COMPACT_PREFIX)):
                summary = position
        folded, orphans, by_call = [], [], {}
        for position, record in enumerate(records):
            if getattr(record, "compacted", False):
                folded.append(position)
            elif last_result.get(str(record.call_id or ""), -1) >= record.anchor:
                # (Only a result at or after where it was viewed is its step's. A model that reuses short step ids
                # can name an EARLIER step: that image is placed where it was viewed, as one with no step is; matched
                # to the earlier call it was never placed, and all such went after the chat's last reply.)
                by_call.setdefault(str(record.call_id or ""), []).append(position)
            else:
                orphans.append(position)
        anchor = lambda position: records[position].anchor
        orphans.sort(key=anchor)                       # stable: equal anchors keep record order
        for positions in by_call.values():
            positions.sort(key=anchor)
        self._history_images = {
            "records": records, "done": set(), "index": -1, "summary": summary,
            "folded": folded, "orphans": orphans, "orphan_next": 0,
            "by_call": by_call, "call_next": {},
        }

    def _history_image_state(self) -> dict:
        state = getattr(self, "_history_images", None)
        if not isinstance(state, dict):
            self._history_begin_images()
            state = self._history_images
        return state

    def _history_before_message(self, index: int, turn: dict | None) -> list:
        """Image records anchored at or before message ``index`` whose call has no native tool
        message, as ``tool_images`` items with ``call_id: null``. ``turn`` is None when no turn is
        open; the records then wait for a later call or `_history_finish_images`. Images whose
        steps a compaction folded into its summary come back as one row just after the summary."""
        state = self._history_image_state()
        state["index"] = index
        items: list = []
        if state["folded"] and (state["summary"] is None or index > state["summary"]):
            folded, state["folded"] = state["folded"], []
            rows = self._history_orphans(state, folded)
            if turn is None:
                # The summary opens no turn: the row gets a quiet one of its own ("h0" never
                # collides, history turns count from h1).
                items.append({"type": "turn_start", "turn_id": "h0", "prompt": "", "kind": "prompt"})
                items.extend(rows)
                items.append({"type": "turn_end", "turn_id": "h0", "reason": "completed",
                              "token_estimate": 0, "final_message_id": None})
            else:
                items.extend(rows)
        if turn is None:
            return items
        orphans, start = state["orphans"], state["orphan_next"]
        end = start
        while end < len(orphans) and state["records"][orphans[end]].anchor <= index:
            end += 1
        state["orphan_next"] = end
        items.extend(self._history_orphans(state, orphans[start:end]))
        return items

    def _history_orphans(self, state: dict, positions: list) -> list:
        items = []
        positions = [position for position in positions if position not in state["done"]]
        for start in range(0, len(positions), 64):
            chunk = positions[start:start + 64]
            state["done"].update(chunk)
            items.append(self._history_image_item(None, [state["records"][p] for p in chunk]))
        return items

    def _history_after_tool_result(self, message: dict, call_id: str, turn: dict) -> list:
        """``tool_images`` items for the call whose ``tool_result`` was just replayed. A call id can
        repeat across turns: an image belongs to the first result at or after where it was recorded
        (compaction keeps anchors on the live numbering, so no leftover is guessed onto a result)."""
        state = self._history_image_state()
        call = str(call_id or "")
        positions = state["by_call"].get(call) if call else None
        if not positions:
            return []
        index = state["index"]
        start = state["call_next"].get(call, 0)
        end = start
        while end < len(positions) and state["records"][positions[end]].anchor <= index:
            end += 1
        state["call_next"][call] = end
        items = []
        due = [position for position in positions[start:end] if position not in state["done"]]
        for offset in range(0, len(due), 64):
            chunk = due[offset:offset + 64]
            state["done"].update(chunk)
            items.append(self._history_image_item(call, [state["records"][p] for p in chunk]))
        return items

    def _history_finish_images(self, items: list) -> None:
        """Place anchored image records still pending after the last turn closed."""
        state = self._history_image_state()
        left = [position for position in range(len(state["records"])) if position not in state["done"]]
        if not left:
            return
        orphans = self._history_orphans(state, left)
        last_end = next((i for i in range(len(items) - 1, -1, -1)
                         if isinstance(items[i], dict) and items[i].get("type") == "turn_end"), None)
        last_start = next((i for i in range(len(items) - 1, -1, -1)
                           if isinstance(items[i], dict) and items[i].get("type") == "turn_start"), None)
        if last_start is not None and (last_end is None or last_start > last_end):
            items.extend(orphans)       # the last turn is still running: they belong to it
            return
        if last_end is not None:
            items[last_end:last_end] = orphans
            return
        turn_id = f"h{sum(1 for item in items if isinstance(item, dict) and item.get('type') == 'turn_start') + 1}"
        items.append({"type": "turn_start", "turn_id": turn_id, "prompt": "", "kind": "prompt"})
        items.extend(orphans)
        items.append({"type": "turn_end", "turn_id": turn_id, "reason": "completed",
                      "token_estimate": 0, "final_message_id": None})
    # ---- end 0.40 images --------------------------------------------------------------------------


    # ---- 0.40 reconnecting ------------------------------------------------------------------------
    def _history_notice_items(self, message: dict, turn: dict | None):
        """None when ``message`` is not a model-stream recovery notice; otherwise the
        ``model_retry`` items it replays as (possibly empty). A notice never opens a turn: the
        caller opens one only when none is open, then appends these items and moves on.

        One pass, no look-ahead. ``_history`` calls this for every message it reaches, so the state
        of each notice is settled by what follows it in the same turn: each notice is its own run
        (one line per seam) and starts ``retrying``; the next assistant message of that turn with
        content or tool calls flips it to ``recovered``. A turn that closes first leaves it
        ``retrying``, which the panel settles as "Reconnect did not finish". The only "Gave up" a
        replay draws is the one the agent recorded on the partial answer it gave up after.
        """
        from .editor_protocol import MODEL_FAILURE_KINDS
        from .workflows import stream_recovery_notice
        # A notice read while no turn was open is adopted by the turn the caller opens for it, which
        # is the turn of the very next call; after that call nothing may adopt it.
        orphans, self._history_orphan_recoveries = getattr(self, "_history_orphan_recoveries", None), None
        if isinstance(turn, dict) and orphans and orphans[0].get("turn_id") == turn.get("id"):
            turn.setdefault("pending_recoveries", []).extend(orphans)
        notice = stream_recovery_notice(message)
        if notice is None:
            if isinstance(turn, dict) and message.get("role") == "assistant":
                if str(message.get("content") or "").strip() or message.get("tool_calls"):
                    for item in turn.pop("pending_recoveries", None) or ():
                        item["state"] = "recovered"
                gave_up = message.get("_dgc_stream_gave_up")
                if isinstance(gave_up, dict):
                    # Drawn after this message's text and tool cards, when the turn closes.
                    turn["stream_gave_up"] = gave_up
                    turn["interrupted"] = True
            return None
        # A turn is open for any notice DGC wrote after a prompt; only a transcript that starts with
        # one has none, and the caller then opens the first turn, "h1".
        turn_id = str(turn["id"]) if isinstance(turn, dict) else "h1"
        if isinstance(turn, dict):
            turn["retry_n"] = int(turn.get("retry_n") or 0) + 1
            number = turn["retry_n"]
        else:
            number = 1
        kind = notice.get("cause") if notice.get("cause") in MODEL_FAILURE_KINDS else "other"
        item = self._history_retry_item(turn_id, number, "retrying", kind, notice.get("attempt"),
                                        notice.get("max"), notice.get("summary"), notice.get("endpoint"))
        if isinstance(turn, dict):
            turn.setdefault("pending_recoveries", []).append(item)
        else:
            self._history_orphan_recoveries = [item]
        return [item]

    def _history_stitched_recoveries(self, message: dict, turn: dict | None) -> list:
        """The reconnect lines of an answer DGC joined from a cut-off partial and its continuation.

        The join drops the recovery prompt from the transcript and keeps its notice, in order, on
        the answer (``_dgc_stream_recoveries``). Each replays as a recovered line drawn above the
        answer's text, which is where the live panel settles it once the continuation arrives.
        """
        from .editor_protocol import MODEL_FAILURE_KINDS
        notices = message.get("_dgc_stream_recoveries") if isinstance(message, dict) else None
        if not isinstance(turn, dict) or not isinstance(notices, list):
            return []
        items = []
        for notice in notices[:16]:
            if not isinstance(notice, dict) or notice.get("kind") != "stream_recovery":
                continue
            turn["retry_n"] = int(turn.get("retry_n") or 0) + 1
            kind = notice.get("cause") if notice.get("cause") in MODEL_FAILURE_KINDS else "other"
            items.append(self._history_retry_item(str(turn["id"]), turn["retry_n"], "recovered", kind,
                                                  notice.get("attempt"), notice.get("max"),
                                                  notice.get("summary"), notice.get("endpoint")))
        return items

    def _history_failure_item(self, note: dict) -> dict:
        """A saved failure as a {role: "turn_failure"} marker: its words and its cause, clamped as a live error's are."""
        item = {"role": "turn_failure", "message": HeadlessUI._bounded_text(note.get("message"), 4000) or "The turn failed."}
        cause = HeadlessUI._clamped_cause(note.get("cause"))
        if cause:
            item["cause"] = cause
        return item

    def _history_turn_closing_items(self, turn: dict) -> list:
        """Items a replayed turn draws last, before its ``turn_end``: the reconnect it gave up on."""
        from .editor_protocol import MODEL_FAILURE_KINDS
        turn.pop("pending_recoveries", None)
        gave_up = turn.pop("stream_gave_up", None)
        if not isinstance(gave_up, dict):
            return []
        turn["retry_n"] = int(turn.get("retry_n") or 0) + 1
        kind = gave_up.get("cause") if gave_up.get("cause") in MODEL_FAILURE_KINDS else "stream_cut"
        attempt = gave_up.get("attempt")
        return [self._history_retry_item(str(turn["id"]), turn["retry_n"], "gave_up", kind, attempt,
                                          attempt, gave_up.get("summary"), gave_up.get("endpoint"))]

    @staticmethod
    def _history_retry_item(turn_id: str, number: int, state: str, kind: str, attempt, maximum,
                            summary, endpoint) -> dict:
        def bounded(value, low, high):
            return (int(value) if isinstance(value, int) and not isinstance(value, bool)
                    and low <= value <= high else None)

        item = {"type": "model_retry", "retry_id": f"{turn_id}:retry{number}", "state": state,
                "kind": kind, "layer": "continuation",
                "attempt": bounded(attempt, 1, 100) or min(number, 100),
                "summary": str(summary or "the stream ended before its terminal event")[:200],
                "turn_id": turn_id}
        maximum = bounded(maximum, 1, 100)
        if maximum is not None:
            item["max_attempts"] = max(maximum, item["attempt"])
        endpoint = str(endpoint or "")[:300]
        if endpoint:
            item["endpoint"] = endpoint
        return item
    # ---- end 0.40 reconnecting --------------------------------------------------------------------


    # ---- 0.40 options -----------------------------------------------------------------------------
    def _resolve_options_response(self, cmd: dict) -> None:
        """Hand an ``options_response`` to the waiting question. A response the request cannot take
        (a bad index, both or neither of answers/dismissed, text over 4096) leaves it open and says
        so, instead of dropping it while the panel shows "Sending…"."""
        rid = cmd.get("id")
        payload = {"answers": cmd.get("answers"), "dismissed": cmd.get("dismissed")}
        if self.pending.resolve(rid, payload):
            return
        ui = getattr(self, "ui", None)
        open_questions = getattr(ui, "_open_questions", None) or {}
        if not isinstance(rid, str) or rid not in open_questions:
            return                      # late, duplicate or unknown: the request is already settled
        if self.pending.is_open(rid):
            self.em.emit("command_rejected", command="options_response", reason="invalid_response",
                         request_id=rid,
                         message="DGC could not use that answer. Pick an option, write an answer, "
                                 "skip, or dismiss the question.")

    def _history_decisions_for_text_results(self, message: dict, turn: dict) -> list:
        """``options_resolved`` items (``call_id: null``) for a text-protocol ``<tool_results>``
        message that recorded question outcomes in ``_dgc_decision``."""
        records = message.get("_dgc_decision")
        if isinstance(records, dict):
            records = [records]
        items = []
        for record in list(records or [])[:16] if isinstance(records, list) else []:
            item = _options_resolved_item(record, None)
            if item is not None:
                items.append(item)
                turn["options_dismissed"] = item["outcome"] == "dismissed"
        return items

    def _history_approval(self, record, call_id) -> list:
        """Replay a settled decision as a disabled card; it can never become a new approval."""
        if not isinstance(record, dict) or record.get("decision") not in ("once", "always", "no"):
            return []
        name = str(record.get("name") or "tool")[:128]
        args = _history_args(record.get("args") or {})
        decision = record["decision"]
        note = str(record.get("reason") or "")[:2000]
        rule = str(record.get("rule") or "")[:1000]
        label = ("Allowed once" if decision == "once" else
                 (f"Always allowed · {rule}" if rule else "Always allowed") if decision == "always" else
                 (f"Denied · note for the model: {note}" if note else "Denied"))
        result = [{"type": "permission_decision", "call_id": call_id,
                   "name": name, "args": args, "decision": decision, "message": label}]
        if decision == "no" or record.get("denied_reason"):
            result.append({"type": "tool_denied", "call_id": call_id, "name": name,
                           "args": args, "reason": str(record.get("denied_reason") or note or "Denied by the user")[:2000]})
        return result

    def _history_before_tool_result(self, message: dict, call_id: str, turn: dict) -> list:
        """The ``options_resolved`` item replayed just before a native tool result (may mark the
        turn, e.g. ``turn["options_dismissed"]``)."""
        record = message.get("_dgc_decision")
        if isinstance(record, dict):
            item = _options_resolved_item(record, call_id or None)
        elif "tool result unavailable after session interruption" in str(message.get("content") or ""):
            # A question the session stopped under: say it was never answered, rather than leaving
            # the replayed step looking like an ordinary tool with a cryptic result.
            # Call ids repeat across turns (call_0 style), so the call is the nearest one BEFORE this
            # result, never the latest in the whole transcript.
            messages = self.agent.messages
            index = next((i for i, prior in enumerate(messages) if prior is message), len(messages))
            name = None
            for prior in reversed(messages[:index]):
                for tc in prior.get("tool_calls") or [] if prior.get("role") == "assistant" else []:
                    if str(tc.get("id") or "") == call_id:
                        name = (tc.get("function") or {}).get("name")
                        args = _history_saved_args((tc.get("function") or {}).get("arguments"))
                        break
                if name is not None:
                    break
            if name != "propose_options":
                return []
            from .questions import normalize_questions
            try:
                questions = normalize_questions(args)
            except ValueError:
                questions = []
            item = _options_resolved_item({"outcome": "cancelled", "questions": questions}, call_id or None,
                                          allow_empty=True)
        else:
            return []
        if item is None:
            return []
        turn["options_dismissed"] = item["outcome"] == "dismissed"
        return [item]

    @staticmethod
    def _history_unanswered_questions(calls: dict, asked: dict) -> list:
        """``options_resolved`` (cancelled) items for the questions of a closed turn that never got a
        result: the backend stopped while they were open."""
        from .questions import normalize_questions
        items = []
        for call_id, name in calls.items():
            if name != "propose_options" or call_id not in asked:
                continue
            try:
                questions = normalize_questions(asked.pop(call_id))
            except ValueError:
                questions = []
            item = _options_resolved_item({"outcome": "cancelled", "questions": questions}, call_id or None,
                                          allow_empty=True)
            if item is not None:
                items.append(item)
        return items

    @staticmethod
    def _history_cut_turn_start(items: list, first: int) -> dict | None:
        """A copy of the turn_start of the turn that the payload's cut falls inside (``first``: the index of the first
        item kept), its prompt shortened as a kept item's is; None when the cut falls between turns or keeps all."""
        if first <= 0 or first >= len(items):
            return None
        for item in reversed(items[:first]):
            if not isinstance(item, dict):
                continue
            if item.get("type") == "turn_end":
                return None
            if item.get("type") == "turn_start":
                head = dict(item)
                prompt = head.get("prompt")
                if isinstance(prompt, str) and len(prompt) > 50000:
                    head["prompt"] = prompt[:50000] + "\n[Long saved message truncated for display]"
                return head
        return None

    def _history_turn_finished(self, turn: dict, finished: bool) -> bool:
        """Whether a replayed turn counts as finished; a dismissed question may end a turn."""
        if turn.get("options_dismissed") and not turn.get("interrupted"):
            return True
        return finished
    # ---- end 0.40 options -------------------------------------------------------------------------


    # ---- 0.40 thinking ----------------------------------------------------------------------------
    def _history_begin_reasoning(self) -> None:
        """Reset per-call reasoning replay state (budget, block counters)."""
        self._history_reasoning_cache = (None, [])
        config = getattr(self, "config", None) or getattr(getattr(self, "agent", None), "config", None)
        get = getattr(config, "get", None)
        # Placement is recomputed from the settings in force now, so turning inline off also
        # applies to chats saved earlier.
        self._history_reasoning_settings = (
            (get("thinking_inline", True) is not False) if callable(get) else True,
            reasoning_mod.clamp_max_chars(
                get("thinking_inline_max_chars", reasoning_mod.INLINE_MAX_CHARS_DEFAULT)
                if callable(get) else reasoning_mod.INLINE_MAX_CHARS_DEFAULT))

    def _history_display_text(self, message: dict, text: str) -> str:
        """The assistant text as displayed (a thinking splice marker stripped)."""
        return reasoning_mod.display_text(message, text)

    def _history_reasoning_items(self, message: dict, turn: dict, *, after_text: bool) -> list:
        """``thinking_delta``/``thinking_end`` items for the reasoning blocks saved on an assistant
        message, before (``after_text`` False) or after its text. Block ids use ``turn["r"]``."""
        cached_id, entries = getattr(self, "_history_reasoning_cache", (None, []))
        if cached_id is not message:
            try:
                entries = reasoning_mod.saved_reasoning(message)
            except Exception:
                entries = []             # an untrusted session file never breaks history
            self._history_reasoning_cache = (message, entries)
        if not entries or not isinstance(turn, dict):
            return []
        inline_enabled, max_chars = getattr(self, "_history_reasoning_settings",
                                            (True, reasoning_mod.INLINE_MAX_CHARS_DEFAULT))
        items: list = []
        for entry in entries:
            if bool(entry.get("after_text")) != bool(after_text):
                continue
            turn["r"] = int(turn.get("r", 0) or 0) + 1
            block_id = f'{turn["id"]}:think{turn["r"]}'
            source, provider = reasoning_mod.wire_identity(entry.get("source"), entry.get("provider"))
            identity = {"block": block_id, "source": source}
            if provider:
                identity["provider"] = provider
            full = str(entry.get("text") or "")
            text = full[:reasoning_mod.REPLAY_BLOCK_CHARS]
            truncated = bool(entry.get("truncated")) or len(full) > len(text)
            if source != "withheld" and text:
                items.append({"type": "thinking_delta", "text": text, **identity})
            end = {"type": "thinking_end", **identity,
                   "placement": reasoning_mod.placement(
                       source, full, round_called_tools=entry.get("tools") is True,
                       inline_enabled=inline_enabled, max_chars=max_chars, from_subagent=False)}
            seconds = reasoning_mod.finite_seconds(entry.get("seconds"))
            if seconds is not None:
                end["seconds"] = seconds
            if truncated or (source != "withheld" and not text):
                end["truncated"] = True
            items.append(end)
        return items

    def _history_finish_reasoning(self, items: list) -> None:
        """Apply the history reasoning budget across the whole payload, newest first."""
        budget = reasoning_mod.REPLAY_PAYLOAD_CHARS
        ends: dict = {}
        drop: set = set()
        for index in range(len(items) - 1, -1, -1):
            item = items[index]
            kind = item.get("type") if isinstance(item, dict) else None
            if kind == "thinking_end":
                ends[item.get("block")] = item
                continue
            if kind != "thinking_delta":
                continue
            text = str(item.get("text") or "")
            if len(text) <= budget:
                budget -= len(text)
                continue
            # Over budget: the header and label survive; the text keeps a first slice while any
            # budget is left, and nothing once it is spent.
            stub = text[:min(reasoning_mod.REPLAY_STUB_CHARS, budget)]
            budget -= len(stub)
            end = ends.get(item.get("block"))
            if end is not None:
                end["truncated"] = True
                if end.get("placement") == "inline":
                    end["placement"] = "collapsed"
            if stub:
                item["text"] = stub
            else:
                drop.add(index)
        if drop:
            items[:] = [item for index, item in enumerate(items) if index not in drop]
    # ---- end 0.40 thinking ------------------------------------------------------------------------


def _open_crash_log(config: Config):
    """A crash log the BACKEND owns, so a death is diagnosable without the editor's cooperation.

    An editor gets `dgc serve`'s stderr on a pipe and may do nothing with it -- DGC's own extension
    dropped every byte for months -- and an ACP or a third-party front-end owes us nothing at all.
    A backend that dies unattended has to leave its own evidence. faulthandler matters most here:
    a segfault or an abort inside a C extension produces NO Python traceback, which is exactly the
    shape of death that leaves nothing to go on.
    """
    import faulthandler
    try:
        root = Path(getattr(config, "user_root", "") or Path.home() / ".dgc") / "logs"
        root.mkdir(parents=True, exist_ok=True)
        path = root / "serve.log"
        try:                                   # bounded: never fill the user's disk
            if path.stat().st_size > 4 * 1024 * 1024:
                path.rename(root / "serve.log.1")
        except OSError:
            pass
        handle = path.open("a", encoding="utf-8", errors="replace")
        handle.write(f"\n=== dgc serve {__version__} pid {os.getpid()} started "
                     f"{time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
        handle.flush()
        faulthandler.enable(file=handle, all_threads=True)
        _register_signal_dumps(handle)
        return handle
    except Exception:
        return None                            # logging must never stop the backend from serving


def _register_signal_dumps(handle) -> None:
    """Dump every thread's stack on SIGTERM/SIGHUP, then chain into whatever handler is installed.

    SIGTERM is how a parent asks us to stop, and it is also how a confused one kills us mid turn.
    Dumping every thread's stack at that moment says WHERE the backend was, which is the difference
    between "it exited" and a diagnosis. `chain=True` captures the handler installed RIGHT NOW as
    the one to run after the dump, and only on a signal faulthandler does not already own — so
    anything that claims the signal afterwards must call `_unregister_signal_dumps()` first and
    this again after, or the dump and the new handler silently replace each other.
    """
    import faulthandler
    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue                           # Windows has neither
        try:
            faulthandler.register(sig, file=handle, all_threads=True, chain=True)
        except Exception:
            pass                               # not every platform or thread context allows it


def _unregister_signal_dumps() -> None:
    """Release SIGTERM/SIGHUP so a new handler can be installed under a fresh dump registration."""
    import faulthandler
    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            faulthandler.unregister(sig)
        except Exception:
            pass


def _signal_name(signum: int) -> str:
    try:
        return signal.Signals(signum).name
    except ValueError:
        return f"signal {signum}"


def _parent_status(parent_pid: int) -> tuple[str, int]:
    """Say whether our original parent is really gone — confirmed, never inferred.

    Our stdin can hit EOF a beat before the kernel reparents us, so a getppid() read the instant
    the loop ends still returns the original pid for a parent that is already dead. Re-check for a
    quarter of a second and ask the OS directly with signal 0. Windows has neither a stable ppid to
    compare nor signal 0 to send, so there it answers "unknown" rather than guessing.
    """
    if os.name == "nt":
        return "unknown", parent_pid
    now_parent = parent_pid
    for _ in range(5):
        now_parent = os.getppid()
        if now_parent != parent_pid:
            return "gone", now_parent
        try:
            os.kill(parent_pid, 0)
        except ProcessLookupError:
            return "gone", now_parent
        except OSError:
            break                              # it exists; it is simply not ours to signal
        time.sleep(0.05)
    return "alive", now_parent


SLOW_COMMAND_S = 2.0


def _note_slow_command(handle, kind: str, arrived: float, ran: float) -> None:
    """A command that took SLOW_COMMAND_S or longer, said in serve.log: its type only, how long it waited for the command
    ahead of it, and how long it ran. A goal's Clear that took over 10 s on a long session left no trace of why
    (reported 29 Nov); this is the trace."""
    done = time.monotonic()
    if done - arrived >= SLOW_COMMAND_S:
        _log_crash(handle, f"slow command {kind!r}: {done - arrived:.1f}s "
                           f"({ran - arrived:.1f}s waiting for the command before it, {done - ran:.1f}s running)")


def _log_crash(handle, label: str, exc: BaseException | None = None) -> None:
    if handle is None:
        return
    try:
        import traceback
        handle.write(f"[{time.strftime('%H:%M:%S')}] {label}\n")
        if exc is not None:
            traceback.print_exception(type(exc), exc, exc.__traceback__, file=handle)
        handle.flush()
    except Exception:
        pass


# How long a turn gets to reach its next safe boundary when the editor's pipe closes under it.
# Long enough for a normal tool call to finish and the session to be written; short enough that
# the replacement backend, which the editor starts within a second or two, never waits on us.
SHUTDOWN_GRACE_S = 20.0
# The same idea, but for a handover, where somebody IS waiting on us and their budget is fixed:
# `agent._RECLAIM_WAIT_S` is 25s from the moment we answer "granted". Out of that, close() can
# spend 2s joining the turn worker and 2s shutting monitors down, and the session write is under a
# second -- so the in-flight turn gets 8s to reach a boundary and the whole handover lands with
# room to spare. 20s did not: grace alone plus the joins overran the asker, which then reported a
# refusal for a holder that had agreed.
STAND_DOWN_GRACE_S = 8.0


def _liveness_end_cause(liveness) -> str:
    """Why the watchdog ended the read loop, for the log.

    A handover and a give-up are different events and used to print the same line -- with the
    15-minute figure in it, though a takeover is decided on 125s. ``stood_down`` is checked first
    because standing down sets ``abandoned`` as well.
    """
    if liveness is None:
        return "our own read ended with no watchdog to explain it"
    if getattr(liveness, "stood_down", False):
        return "handed this session to another DGC window that asked for it"
    if liveness.abandoned:
        return f"the editor stopped talking to us: {liveness.describe()}"
    return "our own read was interrupted"



def _end_line(crash_log, line: str) -> None:
    """The loop's last word goes to serve.log AND stderr.

    The editor copies our stderr into its own backend.log, so the backend's account of why it
    stopped lands on the line next to the extension's "[dgc serve exited …]" instead of in a file
    nobody on that side reads.
    """
    _log_crash(crash_log, line)
    from . import serve_detach
    if serve_detach.STDERR_IS_LOG:
        return                                 # the window went: stderr is serve.log itself now
    try:
        sys.stderr.write(f"[dgc serve] {line}\n")
        sys.stderr.flush()
    except Exception:
        pass


# Handled the moment they arrive, never queued behind their chat's other commands: an answer to a
# request the chat is already blocked on (a slow command ahead of it -- a compact, a rewind waiting
# on the checkout -- would hold the very approval the turn is waiting for), the editor's liveness,
# and shutdown, which only the stdin thread can act on.
_UNQUEUED_COMMANDS = frozenset({"permission_response", "plan_response", "options_response",
                                "mcp_input_response", "ask_skip", "ping", "editor_state",
                                "shutdown", "connection_route_response", "set_helper_connections"})

_MAX_CHAT_ID_CHARS = 64


def _needs_editor_credentials(spec: dict) -> bool:
    """A server whose credentials only an editor holds: environment names it declares that neither
    its restored secrets nor this process's environment supply."""
    names = [name for name in (spec.get("env_names") or []) if isinstance(name, str)]
    auth = spec.get("auth_env")
    if isinstance(auth, str) and auth:
        names.append(auth)
    env = spec.get("env") if isinstance(spec.get("env"), dict) else {}
    return any(name not in env and name not in os.environ for name in names)


# How many chats one backend holds. Each owns an Agent with its own MCP connections, so this bounds
# processes and memory too, not just bookkeeping.
_MAX_CHATS = 16

# Worst last: what Host.close() reports when its chats ended differently.
_CLOSE_OUTCOMES = ("idle", "landed", "cancelled")


class Host:
    """The process half of `dgc serve`: one wire, one request registry, one stdin, its chats.

    Each chat is a Backend with its own config and agent -- its own directory, trust, MCP servers,
    skills, permission rules and mode. What only the process can own lives here:

    * the Emitter. One `seq` counter per stdout: all three clients drop the connection on a
      non-increasing seq. Its sanitizer redacts EVERY live chat's secrets, not one config's: the
      wire is shared, and an event from one chat can carry another's key (a tool printing the
      environment, an error quoting a request).
    * PendingRequests. One id space, because the editor answers a card by its bare id; each chat
      cancels and answers only its own through its view.
    * the command router, the "is anything still working" answer the liveness watchdog needs, and
      shutdown, which closes every chat at once and reports the worst outcome among them.

    With one chat -- every client today -- the process behaves exactly as a lone Backend did.
    """

    def __init__(self, config: Config):
        self.core = Emitter(sys.stdout, validator=event_error, sanitizer=self._sanitize)
        self.pending = PendingRequests()
        self.em = HistoryEmitter(core=self.core)          # the process's own events: no chat
        self.chats: dict[str, Backend] = {}
        self._chat_ids = itertools.count()
        self._chats_lock = threading.Lock()
        # Peer notes are snapshots assembled on several threads (the wire, turn completion,
        # and the heartbeat). Keep snapshot and replace in one order: an older snapshot must
        # never land after a newer handoff and claim that this process still holds a chat.
        self._peer_announce_lock = threading.RLock()
        self._mcp_app_lock = threading.RLock()
        self._opening: set[str] = set()      # minted, still being built off the stdin thread
        self._closing: set[str] = set()      # still emitting their last events
        self._retired_secrets: set[str] = set()
        self._shutting_down = False
        self._queues: dict[str, queue.SimpleQueue] = {}
        self._drains: dict[str, threading.Thread] = {}
        self.command_failed = None           # serve() logs a command that raised: (cmd, exc)
        self._editor_liveness = None
        self._finalizer_wait = ""
        self._chatdgc = None                 # ChatDGC's service, made on its first command
        self._voice = None                   # voice (dgc/voice), made on its first command
        self._artifacts = None               # artifacts (dgc/artifact_commands), made on its first command
        # Which connection holds the wire, and how long the process lives without one
        # (dgc/serve_detach.py). serve() sets it; a Host built by a test has none.
        self.switchboard = None
        # The chat a command with no chat_id is for. The first chat, until a window attaches to
        # another chat of this process and that one becomes its own.
        self.wire_default = None
        self.touched: dict[str, float] = {}  # chat id -> when a command for it last arrived
        # Which editor the window on the wire is (`editor_app`): its note says it, so another window can say where
        # a chat this process holds is open (dgc/holder_note.py). Forgotten when the wire changes hands.
        self.editor_app = ""
        self.default = self.add_chat(config)

    def add_chat(self, config: Config, chat_id: str = "") -> "Backend":
        chat_id = chat_id or f"c{next(self._chat_ids)}"
        config.on_saved = self._user_state_saved
        chat = Backend(config, host=self, chat_id=chat_id)
        if self._editor_liveness is not None:
            chat._editor_liveness = self._editor_liveness
        with self._chats_lock:
            self.chats[chat_id] = chat
        return chat

    def _secret_values(self) -> tuple[str, ...]:
        # A closed chat's secrets stay redacted: a late event from its last threads, or a later
        # chat's tool echoing a key it once used, still crosses the same wire.
        values: set[str] = set(self._retired_secrets)
        for chat in list(self.chats.values()):
            values.update(secret_values(getattr(chat, "config", None)))
        return tuple(sorted(values, key=lambda item: (-len(item), item)))

    # What a chat's config saves is mostly the USER's, not the chat's: a permission rule, a trusted
    # folder, an MCP server, a skill switch. Each chat holds its own Config, so every other open
    # chat must take such a change at once -- a deny added in one chat bound the others only when
    # they next happened to save something themselves. A chat's own route and mode are
    # _SESSION_KEYS, which a refresh never adopts.
    def _user_state_saved(self, config: Config, keys: set, rules_moved: bool) -> None:
        with self._chats_lock:
            others = [chat for chat_id, chat in self.chats.items()
                      if chat.config is not config and chat_id not in self._closing]
        catalogs = keys & {"mcp_servers", "disabled_mcp_servers", "disabled_skills"}
        for chat in others:
            try:
                chat.config.save()       # nothing of its own to write: it adopts what is on disk
            except Exception:
                continue
            if "trusted_dirs" in keys:
                from .trust import is_trusted
                chat.workspace_trusted = is_trusted(chat.config, chat.config.project_root)
            if catalogs:
                threading.Thread(target=self._refresh_catalogs, args=(chat, catalogs), daemon=True,
                                 name=f"dgc-refresh-{chat.chat_id}").start()

    def share_agents_key(self, source: Config, address: str, key: str, *, prefix: str = "subagent_") -> None:
        """Settings' sub-agents key (``prefix`` subagent_fallback_: its fallback's) reaches every other open chat that
        follows Settings on that address (0.52): never one that chose its own, and never one on another address."""
        with self._chats_lock:
            others = [chat for chat_id, chat in self.chats.items()
                      if chat.config is not source and chat_id not in self._closing]
        for chat in others:
            config = chat.config
            try:
                if config._agents_own(prefix) or str(config.get(f"{prefix}base_url", "") or "") != address:
                    continue
                config.set_runtime_secret(f"{prefix}api_key", key)
            except Exception:                           # noqa: BLE001 -- one chat's config never stops the rest
                continue

    def mcp_connected(self, source: "Backend", names: set[str]) -> None:
        """Refresh the same configured servers in open peers after credentials are saved.

        A config save can start their first connection before OAuth finishes. That failure
        must not survive a successful sign-in, nor require closing the user's chats.
        """
        with self._chats_lock:
            others = [chat for chat_id, chat in self.chats.items()
                      if chat is not source and chat_id not in self._closing]
        for chat in others:
            threading.Thread(target=self._refresh_catalogs,
                             args=(chat, {"mcp_servers"}, frozenset(names)), daemon=True,
                             name=f"dgc-connected-{chat.chat_id}").start()

    def siblings_of(self, chat: "Backend") -> list[dict]:
        """The other open chats of this process in the same checkout, as peer notes. The registry
        skips its own pid, so chats sharing one `dgc serve` never saw each other: two models edited
        one checkout, each told it was alone, where two windows had been told about each other."""
        from . import peers as _peers
        try:
            root, common = str(chat.config.project_root), chat.agent._git_common_dir()
        except Exception:
            return []
        with self._chats_lock:
            others = [other for chat_id, other in self.chats.items()
                      if other is not chat and chat_id not in self._closing]
        found = []
        for other in others:
            try:
                record = {"pid": os.getpid(), "chat": other.chat_id, "liveness": "live",
                          "project_root": str(other.config.project_root),
                          "git_common_dir": other.agent._git_common_dir()}
            except Exception:
                continue
            if _peers._same_place(record, root, common):
                found.append(record)
        return found

    def session_open_elsewhere(self, chat: "Backend", path: str) -> bool:
        """Whether another chat of this process has this session open."""
        if not path:
            return False
        with self._chats_lock:
            others = [other for other in self.chats.values() if other is not chat]
        for other in others:
            try:
                if str(other.agent.session_file or "") == path:
                    return True
            except Exception:
                continue
        return False

    def _adopt_user_state(self, chat: "Backend") -> None:
        """A chat built while another chat saved a user-wide change missed it: it read the config
        before, and the fan-out reached only the chats already open. A deny added meanwhile did not
        bind it. Take what is on disk now, as the fan-out would have."""
        try:
            chat.config.save()              # nothing of its own to write: it adopts what is on disk
        except Exception:
            return
        from .trust import is_trusted
        chat.workspace_trusted = is_trusted(chat.config, chat.config.project_root)
        threading.Thread(target=self._refresh_catalogs,
                         args=(chat, {"mcp_servers", "disabled_mcp_servers", "disabled_skills"}),
                         daemon=True, name=f"dgc-refresh-{chat.chat_id}").start()

    @staticmethod
    def _refresh_catalogs(chat: "Backend", keys: set, names: frozenset[str] | None = None) -> None:
        """Bring one chat's MCP servers and skills in line with its refreshed config. Off the stdin
        thread (a connect takes seconds), and server by server: one that did not change is never
        restarted under a turn that may be using it."""
        # Serialize a save-triggered attempt with the retry after sign-in. An earlier
        # unauthenticated connection must finish before the successful retry starts.
        with chat.__dict__.setdefault("_catalog_refresh_lock", threading.Lock()):
            agent, config = chat.agent, chat.config
            try:
                if keys & {"mcp_servers", "disabled_mcp_servers"}:
                    manager = agent.mcp
                    raw = config.get("disabled_mcp_servers", []) or []
                    manager.disabled_names = {name for name in raw if isinstance(name, str)}
                    servers = (config.mcp_runtime_servers() if hasattr(config, "mcp_runtime_servers")
                               else dict(config.get("mcp_servers", {}) or {}))
                    saved = dict(config.get("mcp_servers", {}) or {})
                    for name in list(manager.servers):
                        if names is not None and name not in names:
                            continue
                        if name not in servers or name in manager.disabled_names:
                            manager.disconnect(name)
                    unchanged = getattr(manager, "unchanged", None)
                    moved = {}
                    for name, spec in servers.items():
                        if names is not None and name not in names:
                            continue
                        if name in manager.disabled_names or not isinstance(spec, dict):
                            continue
                        if (unchanged(name, saved.get(name), spec) if callable(unchanged)
                                else name in manager.servers and manager._runtime_specs.get(name) == spec):
                            continue
                        # Set up only by an editor, with credentials only it holds: launched from here
                        # it ran unauthenticated, or a setup-only preset ran that must never auto-start.
                        # That chat's own editor connects it.
                        if spec.get("defer_until_setup") is True or _needs_editor_credentials(spec):
                            continue
                        moved[name] = spec
                    if moved:
                        manager.connect_all(moved)
                    agent._mode_prompt_dirty = True
                if "disabled_skills" in keys:
                    fresh = discover_skills(config.project_root,
                                            disabled_names=config.get("disabled_skills", []))
                    # Rebound, never cleared in place: a turn may be iterating the old dict right now.
                    agent.skills = fresh
                    if getattr(agent, "ctx", None) is not None:
                        agent.ctx.skills = fresh
            except Exception:
                pass                     # the chat keeps what it had; its own reload still works

    def _reject(self, cmd: dict, reason: str, message: str, chat_id: str = "") -> None:
        request_id = cmd.get("request_id")
        if cmd.get("type") == "pips_control" and isinstance(cmd.get("request"), dict):
            # Pip controls carry their correlation id inside the closed request
            # envelope. Even a stale/closed chat must answer that same request.
            request_id = cmd["request"].get("request_id")
        fields = {"request_id": request_id[:128]} if isinstance(request_id, str) else {}
        HistoryEmitter(core=self.core, chat_id=chat_id).emit(
            "command_rejected", command=str(cmd.get("type") or "")[:128], reason=reason,
            message=message, **fields)

    def _open_chat(self, cmd: dict) -> None:
        """Start a chat in another directory. Returns at once: the chat is built on its own thread,
        because building one connects its MCP servers (seconds each), and the stdin thread is where
        every chat's Stop and approvals arrive."""
        request_id = str(cmd.get("request_id") or "")
        if (os.environ.get("DGC_PROJECT_ROOT") or "").strip():
            return self._reject(cmd, "pinned", "this backend is pinned to one project "
                                                 "(DGC_PROJECT_ROOT) and cannot open another")
        path = Path(str(cmd.get("cwd") or "")).expanduser()
        if not path.is_absolute() or not path.is_dir():
            return self._reject(cmd, "invalid_cwd", "cwd must be an existing absolute directory")
        with self._chats_lock:
            if len(self.chats) + len(self._opening) >= _MAX_CHATS:
                full = True
            else:
                full, chat_id = False, f"c{next(self._chat_ids)}"
                self._opening.add(chat_id)
        if full:
            return self._reject(cmd, "too_many_chats",
                                f"one backend holds at most {_MAX_CHATS} chats; close one first")
        # From here on every chat's events say which chat they belong to: this client asked for more
        # than one. Under the wire's own lock, so no frame is half on either side of the switch.
        with self.core._lock:
            self.core.tag_chats = True
        threading.Thread(target=self._build_chat, args=(chat_id, path, request_id), daemon=True,
                         name=f"dgc-open-{chat_id}").start()

    def _build_chat(self, chat_id: str, path: Path, request_id: str) -> None:
        from .config import find_project_root
        try:
            config = Config(project_root=find_project_root(path))
            config.adopt_runtime_secrets(self.default.config)
            config.on_saved = self._user_state_saved
            chat = Backend(config, host=self, chat_id=chat_id)    # connects its MCP servers
            chat._editor_liveness = self._editor_liveness
            with self._chats_lock:
                late = self._shutting_down     # close() took its list: this one is not on it
                if not late:
                    self.chats[chat_id] = chat
            if late:
                chat.close(grace_s=0.0, process=False)
                return
            self._adopt_user_state(chat)
        except Exception as exc:
            detail = str(exc).strip() or type(exc).__name__
            self._reject({"type": "open_chat", "request_id": request_id}, "open_failed",
                         f"couldn't open a chat in {path}: {detail}"[:1000])
            return
        finally:
            with self._chats_lock:
                self._opening.discard(chat_id)
        chat.open(request_id)
        self.announce_peers()

    def chat_for_session(self, session_id: str) -> "Backend | None":
        """The open chat on this saved session (its id, the file's stem), or None."""
        if not session_id:
            return None
        with self._chats_lock:
            chats = [chat for chat_id, chat in self.chats.items() if chat_id not in self._closing]
        for chat in chats:
            try:
                path = getattr(chat.agent, "session_file", None)
                if path is not None and Path(path).stem == session_id:
                    return chat
            except Exception:
                continue
        return None

    def close_unclaimed(self, chat_id: str) -> None:
        """Close a chat no window took back after an attach (dgc/serve_detach.py). Not the first
        chat, nor the one the attached window holds."""
        with self._chats_lock:
            chat = self.chats.get(chat_id) if chat_id not in self._closing else None
            if chat is None or chat is self.default or chat is self.wire_default:
                return
            self._closing.add(chat_id)
        self._stop_queue(chat_id)
        try:
            chat.close(grace_s=0.0, process=False)
        finally:
            _let_go_owner(chat)
            chat.em.emit("chat_closed", reason="closed")
            with self._chats_lock:
                self._retired_secrets.update(secret_values(getattr(chat, "config", None)))
                self.chats.pop(chat_id, None)
                self._closing.discard(chat_id)
            self.announce_peers()

    def _live_sessions(self, cmd: dict) -> None:
        """list_live_sessions / stop_live_session: every DGC on this computer, for Settings ->
        Running sessions. A stop runs on its own thread (it waits for the process to save)."""
        from . import serve_detach
        problem = command_error(cmd)
        if problem:
            return self._reject(cmd, "invalid_command", f"invalid command: {problem}")
        request_id = str(cmd.get("request_id") or "")[:128]

        def answer(note: str = "") -> None:
            items = serve_detach.live_processes(here=os.getpid())
            self.em.emit("live_sessions", items=items, request_id=request_id,
                         **({"message": note[:400]} if note else {}))

        if cmd.get("type") == "list_live_sessions":
            return answer()
        pid, instance = cmd.get("pid"), str(cmd.get("instance") or "")
        if pid == os.getpid():
            return self._reject(cmd, "own_process", "this is this window's own backend; use Restart Backend")

        def stop() -> None:
            from . import peers
            record = next((r for r in peers.others(here=False)
                           if r.get("pid") == pid and str(r.get("instance") or "") == instance), None)
            if record is None:
                return answer("That session had already stopped.")
            stopped, what = serve_detach.stop_process(record, reason="Settings › Running sessions")
            answer(("Stopped: " if stopped else "Not stopped: ") + what)
        threading.Thread(target=stop, name="dgc-stop-live-session", daemon=True).start()

    def _holder_command(self, cmd: dict) -> None:
        """editor_app: which editor this window is, said in the process's note. session_holder: where another DGC
        process holds a session, and what runs there, read from its note (dgc/holder_note.py)."""
        from . import holder_note
        problem = command_error(cmd)
        if problem:
            return self._reject(cmd, "invalid_command", f"invalid command: {problem}")
        if cmd.get("type") == "editor_app":
            name = holder_note.clean_editor(cmd.get("name"))
            from . import auto_holds            # auto mode asks in the chat for DGC's own editor (17 Nov)
            auto_holds.set_editor(bool(name))
            if name != self.editor_app:
                self.editor_app = name
                self.announce_peers()
            return
        session_id = str(cmd.get("session_id") or "")[:128]
        facts = holder_note.session_facts(session_id)
        facts.pop("pid", None)
        self.em.emit("session_holder", request_id=str(cmd.get("request_id") or "")[:128], session_id=session_id,
                     **facts)

    def forget_editor(self) -> None:
        """The wire changed hands, or no window has it: the editor that named itself is not the one there now."""
        from . import auto_holds
        auto_holds.set_editor(False)
        if self.editor_app:
            self.editor_app = ""

    def _close_chat(self, cmd: dict) -> None:
        chat_id = cmd.get("chat_id")
        with self._chats_lock:
            chat = self.chats.get(chat_id) if chat_id not in self._closing else None
            closable = chat is not None and chat is not self.default
            if closable:
                self._closing.add(chat_id)
        if chat is None:
            return self._reject(cmd, "unknown_chat", "no open chat has that id", str(chat_id or ""))
        if not closable:
            return self._reject(cmd, "default_chat", "the first chat stays open for the life of "
                                                       "the backend", chat_id)
        request_id = str(cmd.get("request_id") or "")

        def close() -> None:
            self._stop_queue(chat_id)
            try:
                chat.close(grace_s=0.0, process=False)     # closing a chat abandons its turn
            finally:
                _let_go_owner(chat)
                chat.em.emit("chat_closed", reason="closed", request_id=request_id)
                with self._chats_lock:
                    self._retired_secrets.update(secret_values(getattr(chat, "config", None)))
                    self.chats.pop(chat_id, None)
                    self._closing.discard(chat_id)
                self.announce_peers()
        threading.Thread(target=close, daemon=True, name=f"dgc-close-{chat_id}").start()

    def _sanitize(self, event):
        return sanitize_event(event, self._secret_values())

    def artifacts(self):
        """Artifacts: everything DGC made that the user keeps, in every window (dgc/artifact_commands)."""
        with self._chats_lock:
            if getattr(self, "_artifacts", None) is None:
                from .artifact_commands import ArtifactCommands
                self._artifacts = ArtifactCommands(self.core.emit, self.default.config)
            return self._artifacts

    def voice(self):
        """Voice: the models in Settings -> Voice models, dictation and reading aloud (dgc/voice)."""
        with self._chats_lock:
            if self._voice is None:
                from .voice.service import VoiceService
                self._voice = VoiceService(self.core.emit, self.default.config)
            return self._voice

    def chatdgc(self):
        """ChatDGC's service: its own engine and store (~/.dgc/chat), on the user's model settings.
        Its events go straight to the wire, so none carries a session's chat_id."""
        with self._chats_lock:
            if self._chatdgc is None:
                from .chatdgc.service import ChatService
                self._chatdgc = ChatService(self.core.emit, self.default.config, generative_ui_supported=True,
                                            wakeups=True)
                # Plugins' cards in a reply (MCP Apps), once ChatDGC's screens say they draw them.
                self._chatdgc.engine.mcp_apps_watched = lambda: self.mcp_apps_watched("chat")
                # A model that can see (dgc/seeing.py): the user's saved connections, as the editor named them to this
                # process, and one's route asked of the editor when a search reaches it.
                self._chatdgc.engine.connections = lambda: self._saved_connections()[0]
                self._chatdgc.engine.connection_route = lambda ident: (self._saved_connections()[1] or (
                    lambda _ident: {"error": "the editor isn't here"}))(ident)
                # A reply starting or ending is news for the process's note: dgc ps and Settings -> Running
                # sessions name the chats it is answering, and a backend with no window is kept for them.
                self._chatdgc.on_turns_changed = self.announce_peers
                # Open here: a chat another window took mid-reply has its events sent down a link, redacted as this
                # wire's are, and that window's commands for it run one at a time with this window's.
                self._chatdgc.sanitize = self._sanitize
                board = self.switchboard
                self._chatdgc.dispatch_lock = getattr(board, "dispatch_lock", None) if board is not None else None
                # A chat's lock that can't be made (Open here falls back to the notes) is said once, in serve.log.
                self._chatdgc.log = getattr(board, "log", None) if board is not None else None
            return self._chatdgc

    def _saved_connections(self):
        """(the user's saved connections by name, a way to ask the editor for one's route): from the chat the editor
        named them to (set_helper_connections), else none."""
        chats = [getattr(self, "wire_default", None), self.default, *list(self.chats.values())]
        for chat in chats:
            ui = getattr(chat, "ui", None) if chat is not None else None
            named = ui.__dict__.get("helper_connections") if ui is not None and hasattr(ui, "__dict__") else None
            if isinstance(named, list) and named:
                return list(named), getattr(ui, "connection_route", None)
        return [], None

    def start(self) -> None:
        self.default.start()
        # A usage report this process keeps (a model request, a delegated turn) is said at once, for the usage meter.
        from . import usage_limits
        if getattr(self, "_usage_stop", None) is None:
            self._usage_stop = usage_limits.listen(self._usage_heard)

    def _usage_heard(self, rows: list[dict]) -> None:
        try:
            self.em.emit("usage_limits", limits=rows, route=self.default._usage_route())
        except Exception:                        # noqa: BLE001 -- a meter never costs a request
            pass

    def attach_liveness(self, liveness) -> None:
        self._editor_liveness = liveness
        for chat in list(self.chats.values()):
            chat._editor_liveness = liveness

    def dispatch(self, cmd: dict) -> None:
        """Route one command: to the chat its envelope names, or the default chat."""
        kind = cmd.get("type")
        if kind in ("open_chat", "close_chat"):
            problem = command_error(cmd)
            if problem:
                return self._reject(cmd, "invalid_command", f"invalid command: {problem}")
            return self._open_chat(cmd) if kind == "open_chat" else self._close_chat(cmd)
        if isinstance(kind, str) and kind.startswith(("chatdgc_", "memory_")):
            # The process's, never a session's: a chat is the same whatever folder is open.
            return self.chatdgc().dispatch({key: value for key, value in cmd.items() if key != "chat_id"})
        if kind in ("list_live_sessions", "stop_live_session"):
            return self._live_sessions(cmd)
        if kind in ("editor_app", "session_holder"):
            return self._holder_command(cmd)
        if kind == "user_saved":
            # The process's: a save is a fact about a file, whichever chat's command was running.
            problem = command_error(cmd)
            if problem:
                return self._reject(cmd, "invalid_command", f"invalid command: {problem}")
            _hear_user_saved(cmd)
            paths = [p for p in (cmd.get("paths") or []) if isinstance(p, str)]
            from .config import dgc_home
            home = str(dgc_home().resolve()) + os.sep
            if any(os.path.realpath(p).startswith(home) for p in paths):
                # A document's working file (a canvas's or an artifact's, both in DGC's own folder): its save is
                # the user's version now (dgc/artifact_commands).
                threading.Thread(target=self.artifacts().user_saved, args=(paths,), daemon=True,
                                 name="dgc-artifact-saves").start()
            return
        if isinstance(kind, str) and kind.startswith("artifact_"):
            # The process's: an artifact belongs to the account, not to a folder (dgc/artifact_commands).
            return self.artifacts().dispatch({key: value for key, value in cmd.items() if key != "chat_id"})
        if (isinstance(kind, str) and kind.startswith("mcp_app_")) or (
                kind == "watch_mcp_apps" and cmd.get("surface") in ("chat", "pip")):
            # A plugin's card (MCP Apps): named by its own id, whichever chat, tab or Pip shows it.
            return self._mcp_apps_command(cmd)
        if kind in ("mods_list", "mod_set", "mod_command", "mod_action", "watch_mod_offers",
                    "mod_offer_answer") and cmd.get("surface") == "chat":
            # ChatDGC's own mods: the process's, one set for every chat (dgc/chatdgc/service).
            problem = command_error(cmd)
            if problem:
                return self._reject(cmd, "invalid_command", f"invalid command: {problem}")
            return self.chatdgc().mods_command({key: value for key, value in cmd.items() if key != "chat_id"})
        if isinstance(kind, str) and kind.startswith("voice_"):
            # The process's too: the same voice models in every folder (dgc/voice).
            problem = command_error(cmd)
            if problem:
                return self._reject(cmd, "invalid_command", f"invalid command: {problem}")
            return self.voice().dispatch({key: value for key, value in cmd.items() if key != "chat_id"})
        if "chat_id" not in cmd:
            target = self.wire_default if self.wire_default in self.chats.values() else self.default
            return self._deliver(target, cmd)
        chat_id = cmd.get("chat_id")
        if not isinstance(chat_id, str) or not 0 < len(chat_id) <= _MAX_CHAT_ID_CHARS:
            # Unhashable, it raised past the router and the client's request timed out; too long,
            # the refusal that echoed it failed the wire's own validation.
            return self._reject(cmd, "invalid_command", "chat_id must be a short non-empty string")
        with self._chats_lock:
            chat = self.chats.get(chat_id) if chat_id not in self._closing else None
        if chat is None:
            return self._reject(cmd, "unknown_chat", "no open chat has that id",
                                chat_id if isinstance(chat_id, str) else "")
        self._deliver(chat, {key: value for key, value in cmd.items() if key != "chat_id"})

    # ---- MCP Apps: what a card asks (dgc/mcp_apps.py) ----------------------------------------------------------
    def mcp_apps_watched(self, surface: str) -> bool:
        """ChatDGC's and Pips' screens say they draw plugins' cards with watch_mcp_apps {surface}."""
        return surface in self.__dict__.get("_mcp_apps_watch", set())

    def _mcp_app_owner(self, record: dict):
        """(link, emit, chat) for a card: a Work chat's own connection and rules, or the user's plugins as ChatDGC and
        Pips use them. A Work card belongs to the open chat that showed it (or has its session)."""
        from . import mcp_apps
        surface = record.get("surface")
        if surface == "work":
            with self._chats_lock:
                chats = list(self.chats.values())
            chat = next((c for c in chats if record["card_id"] in getattr(c.ui, "__dict__", {}).get("_mcp_app_cards", ())),
                        None)
            if chat is None:
                chat = next((c for c in chats if getattr(getattr(c, "agent", None), "session_file", None) is not None
                             and c.agent.session_file.stem == record.get("session_id")), None)
            if chat is None:
                return None, None, None
            return (mcp_apps.WorkLink(chat.agent, add_rule=lambda route, ui=chat.ui: ui.add_permission_rule(route, {})),
                    chat.em.emit, chat)
        with self._chats_lock:
            if self._shutting_down:
                return None, None, None
            links = self.__dict__.setdefault("_mcp_app_links", {})
            if surface not in links:
                links[surface] = mcp_apps.PluginLink(self.default.config, surface)
            return links[surface], self.em.emit, None

    def _run_mcp_app_operation(self, operation) -> None:
        # Shutdown waits for a call/answer already using a link. Queued workers cannot reconnect it afterward.
        with self._mcp_app_lock:
            if not self._shutting_down:
                operation()

    def _mcp_apps_command(self, cmd: dict) -> None:
        from . import mcp_apps
        problem = command_error(cmd)
        if problem:
            return self._reject(cmd, "invalid_command", f"invalid command: {problem}")
        kind = cmd["type"]
        if kind == "watch_mcp_apps":
            self.__dict__.setdefault("_mcp_apps_watch", set()).add(cmd["surface"])
            return
        request_id = cmd.get("request_id") if isinstance(cmd.get("request_id"), str) else ""
        if kind == "mcp_app_answer":
            asked = self.__dict__.setdefault("_mcp_app_asked", {}).pop(cmd["ask_id"], None)
            if asked is None:
                if request_id:
                    return self.em.emit("mcp_app_reply", card_id="", request_id=request_id,
                                        error={"code": -32000, "message": "That card's question was already answered."})
                return self._reject(cmd, "unknown_ask", "that card's question was already answered")
            card_id, request_id, emit = asked

            def answer():
                _ask, out = mcp_apps.CALLS.answer(cmd["ask_id"], cmd["choice"])
                emit("mcp_app_reply", card_id=card_id, request_id=request_id, **out)
            threading.Thread(target=lambda: self._run_mcp_app_operation(answer), daemon=True, name="dgc-mcp-app-answer").start()
            return
        record = mcp_apps.load_card(cmd.get("card_id"))
        link, emit, chat = self._mcp_app_owner(record) if record is not None else (None, None, None)
        if record is None or link is None:
            if kind == "mcp_app_call":
                (emit or self.em.emit)("mcp_app_reply", card_id=str(cmd.get("card_id") or "")[:64], request_id=request_id,
                                       error={"code": -32000, "message": "This card isn't open in DGC now."})
            elif kind == "mcp_app_get":
                self._reject(cmd, "unknown_card", "This card isn't open in DGC now.")
            return
        if kind == "mcp_app_get":
            return emit("mcp_app_resource", request_id=request_id, **mcp_apps.resource_fields(record))
        if kind == "mcp_app_context":
            text = mcp_apps.context_text(record, cmd.get("content"), cmd.get("structured_content"))
            self._mcp_app_context(record, text, chat)
            return
        # mcp_app_call: off the wire's thread (a plugin can take a while), answered by mcp_app_reply, or by an Allow
        # card (mcp_app_ask) that mcp_app_answer decides.

        def call():
            try:
                out = mcp_apps.CALLS.begin(record, link, cmd["method"], cmd.get("params"))
            except Exception as exc:            # noqa: BLE001 -- said to the card, never raised past it
                out = {"error": {"code": -32603, "message": f"DGC couldn't send it ({type(exc).__name__})"}}
            if "ask" in out:
                asked = self.__dict__.setdefault("_mcp_app_asked", {})
                if len(asked) > 256:
                    asked.pop(next(iter(asked)))
                asked[out["ask"]["ask_id"]] = (record["card_id"], request_id, emit)
            emit("mcp_app_reply", card_id=record["card_id"], request_id=request_id, **out)
        threading.Thread(target=lambda: self._run_mcp_app_operation(call), daemon=True, name="dgc-mcp-app-call").start()

    def _mcp_app_context(self, record: dict, text: str, chat) -> None:
        """A card's ui/update-model-context: kept on the card (its latest only), and given to the model once in the next
        turn of the chat that shows it, as untrusted plugin content."""
        from . import mcp_apps
        mcp_apps.update_card(record["card_id"], context=text, context_at=time.time(), context_used=False)
        if chat is not None and text:
            agent = getattr(chat, "agent", None)
            if agent is not None:
                mcp_apps.stage_context(agent, record, text)

    def _deliver(self, chat: "Backend", cmd: dict) -> None:
        """Run a chat's command: inline while the client holds one chat -- exactly as a lone
        Backend did -- and, once it holds several, in order on that chat's own command thread.

        Inline on the stdin thread, one chat's slow command froze every other chat: a compact is
        a model request, a rewind waits on the checkout with no deadline, a new chat waits up to
        20s for the turn it replaces, an MCP reload connects every server. A chat's commands keep
        their order; only answers and liveness (_UNQUEUED_COMMANDS) skip the line.
        """
        self.touched[chat.chat_id] = time.monotonic()
        if not self.core.tag_chats or cmd.get("type") in _UNQUEUED_COMMANDS:
            return chat.dispatch(cmd)
        with self._chats_lock:
            commands = self._queues.get(chat.chat_id)
            if commands is None:
                commands = self._queues[chat.chat_id] = queue.SimpleQueue()
                drain = threading.Thread(target=self._drain, args=(chat, commands), daemon=True,
                                         name=f"dgc-commands-{chat.chat_id}")
                self._drains[chat.chat_id] = drain
                drain.start()
        commands.put(cmd)

    def _drain(self, chat: "Backend", commands: "queue.SimpleQueue") -> None:
        while True:
            cmd = commands.get()
            if cmd is None:
                return
            try:
                chat.dispatch(cmd)
            except Exception as exc:         # one bad command must NOT kill the chat's queue
                detail = str(exc).strip() or exc.__class__.__name__
                try:
                    chat.em.emit("error", message=f"Command '{cmd.get('type', '?')}' failed — {detail}")
                except Exception:
                    pass
                sys.stderr.write(traceback.format_exc())
                if callable(self.command_failed):
                    self.command_failed(cmd, exc)

    def _stop_queue(self, chat_id: str) -> None:
        with self._chats_lock:
            commands = self._queues.pop(chat_id, None)
        if commands is not None:
            commands.put(None)

    def _busy(self) -> bool:
        return any(_safe_busy(chat) for chat in list(self.chats.values()))

    def keepalive_reason(self) -> str:
        for chat in list(self.chats.values()):
            reason = _work_keeping_alive(chat)
            if reason:
                return reason
        return ""

    def announce_peers(self) -> None:
        """The process's note: the first chat's fields, and every chat in `sessions`."""
        try:
            with self._peer_announce_lock:
                from . import peers as _peers
                places = []
                for chat in list(self.chats.values()):
                    agent = getattr(chat, "agent", None)
                    root = str(getattr(getattr(chat, "config", None), "project_root", "") or "")
                    places.append({
                        "session": str(getattr(agent, "session_file", "") or ""),
                        "name": str(getattr(agent, "session_name", "") or "")[:200],
                        "cwd": root, "project_root": root,
                        "git_common_dir": (agent._git_common_dir() if agent is not None
                                           and hasattr(agent, "_git_common_dir") else ""),
                        "status": "working" if _busy_for_note(chat) else "idle"})
                first = places[0] if places else {}
                board = self.switchboard
                extra = board.note_fields() if board is not None else {}
                extra["name"] = first.get("name", "")
                # Where this process's chats are open and what runs in each (dgc/holder_note.py): another window's
                # DGC says it beside Open here, and the terminal on resuming one of them.
                from . import holder_note
                extra[holder_note.NOTE_KEY] = holder_note.note_block(self, self.editor_app)
                _peers.announce(kind="serve", takeover=True, session=first.get("session", ""),
                                cwd=first.get("cwd", ""), project_root=first.get("project_root", ""),
                                git_common_dir=first.get("git_common_dir", ""),
                                status="working" if any(p["status"] == "working" for p in places)
                                else "idle",
                                sessions=places if len(places) > 1 else None, extra=extra,
                                directory=_peers.note_dir(self))
        except Exception:
            pass

    def stopping(self) -> None:
        """The process is going down: every chat's turn lands at its next boundary."""
        for chat in list(self.chats.values()):
            try:
                chat.agent.stopping = True
            except Exception:
                pass

    def close(self, grace_s: float = 0.0) -> str:
        """Close every chat AT ONCE -- each gets the whole grace window, not a turn of it -- then
        the process's own state. Returns the worst outcome: idle, landed, or cancelled."""
        stop_usage = self.__dict__.pop("_usage_stop", None)
        if stop_usage is not None:
            stop_usage()                      # (the usage meter's listener: this process says no more)
        with self._chats_lock:
            self._shutting_down = True        # a chat still being built closes itself
            chats = list(self.chats.values())
            chatdgc = self._chatdgc
            queues, self._queues = list(self._queues.values()), {}
            drains, self._drains = list(self._drains.values()), {}
        with self._mcp_app_lock:
            links, self._mcp_app_links = list(self.__dict__.get("_mcp_app_links", {}).values()), {}
            self._mcp_app_asked = {}
            for link in links:
                try:
                    link.close()
                except Exception:
                    pass                       # one broken connection cannot prevent the others closing
        chat_closer = None
        voice = getattr(self, "_voice", None)
        if voice is not None:
            voice.close()                     # stops reading aloud and the voice worker; installs are threads of theirs
        if chatdgc is not None:
            # A ChatDGC reply stops and saves what it wrote, alongside the sessions' own closes.
            chat_closer = threading.Thread(target=chatdgc.close, daemon=True, name="dgc-chatdgc-close")
            chat_closer.start()
        for commands in queues:
            # What has not started never will: queued behind the None, it started during shutdown.
            while True:
                try:
                    commands.get_nowait()
                except queue.Empty:
                    break
            commands.put(None)
        # What has started finishes. A rewind or a retained task's apply writes the user's files
        # one at a time on its chat's command thread; ended at interpreter exit between two writes,
        # it left the workspace half restored.
        deadline = time.monotonic() + max(5.0, float(grace_s or 0))
        for drain in drains:
            if drain is not threading.current_thread():
                drain.join(timeout=max(0.0, deadline - time.monotonic()))
        outcomes: list[str] = []
        if len(chats) == 1:
            outcomes.append(chats[0].close(grace_s=grace_s, process=False))
        else:
            def close_one(chat) -> None:
                try:
                    outcomes.append(chat.close(grace_s=grace_s, process=False))
                except Exception:
                    outcomes.append("cancelled")
            workers = [threading.Thread(target=close_one, args=(chat,), daemon=True,
                                        name=f"dgc-close-{chat.chat_id}") for chat in chats]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
        if chat_closer is not None:
            chat_closer.join(timeout=6.0)
        try:
            from . import peers as _peers
            _peers.withdraw(_peers.note_dir(self))   # a clean exit leaves no note; a crash leaves one to expire
        except Exception:
            pass
        self._finalizer_wait = "; ".join(
            wait for wait in (getattr(chat, "_finalizer_wait", "") for chat in chats) if wait)
        return max(outcomes, key=_CLOSE_OUTCOMES.index, default="idle")


def _stdin_closed_cause(parent_pid: int, pipe_watch) -> str:
    """Why the editor's pipe ended, as the end line says it."""
    if pipe_watch.gave_up:
        return (f"the command pipe kept turning non-blocking ({pipe_watch.restores} restores); "
                "stopped reading")
    status, now_parent = _parent_status(parent_pid)
    if status == "gone":
        return (f"stdin closed: the parent ({parent_pid}) is gone — reparented to {now_parent}"
                if now_parent != parent_pid else f"stdin closed: the parent ({parent_pid}) is gone")
    if status == "alive":
        return f"stdin closed while the parent ({parent_pid}) is still alive"
    return f"stdin closed; this platform cannot confirm whether {parent_pid} is alive"


def serve(config: Config) -> None:
    """Run the headless backend: emit `ready`, then loop over stdin commands until EOF/shutdown."""
    # FIRST, before the crash log and before Backend(): MCP servers and code intelligence start
    # child processes during init, and none of them may inherit the command pipe.
    command_stream, pipe_note = _claim_command_pipe()
    crash_log = _open_crash_log(config)
    _log_crash(crash_log, pipe_note)
    pipe_watch = _PipeWatch(note=lambda text: _log_crash(crash_log, text))
    # A worker thread that dies takes its traceback with it unless someone is listening. The
    # turn worker is exactly such a thread, and a silent death there strands the turn.
    if crash_log is not None:
        def _thread_crash(args):
            _log_crash(crash_log, f"unhandled exception in thread {args.thread and args.thread.name}",
                       args.exc_value)
        threading.excepthook = _thread_crash
    host = Host(config)
    # Enough context to tell the three shutdowns apart in a log read days later: the editor asking
    # us to stop, the editor's host dying under us (our stdin closes and we are reparented), and a
    # live host closing the pipe anyway — which is a bug on that side, not ours.
    started_at = time.monotonic()
    parent_pid = os.getppid()
    _log_crash(crash_log, f"parent pid {parent_pid}")
    commands = 0
    last_command = ""
    shutdown_requested = False
    liveness = None                        # created once the backend is up; the finally checks it
    end_cause = "the serve loop raised"
    # A SIGTERM taken at its default disposition kills us between two bytecodes: the `finally`
    # below never runs, Backend.close() never runs, and a goal that was running is left claiming
    # it is still active. Handle the signal instead — tell the agent to stop, unwind the stdin
    # loop through the SAME finally as a closed pipe, and only then die of the signal we were
    # sent. (termbg owns the helper because restoring the terminal is the other half of this
    # problem; a headless backend has no terminal to restore, so it uses only the signal half.)
    from . import termbg
    stop_handlers: dict = {}
    stopped_by: dict = {}
    # in_read: the main thread is blocked reading the editor's pipe, which is the only place a wake
    # may interrupt; anywhere else it is noted and acted on once the command in hand returns.
    reading = {"stdin": True, "in_read": False, "wake": False}

    def _on_stop(signum) -> None:
        termbg.restore_stop_handlers(stop_handlers)   # a second signal kills us outright
        stopped_by["signum"] = signum
        try:
            host.stopping()                           # every turn lands at its next boundary
        except Exception:
            pass
        if reading["stdin"]:
            # Blocked on the editor's pipe: only an exception gets us out of that read and into
            # the finally. Once the loop has ended we are already on our way there — let it run.
            raise _Terminated(signum)

    # faulthandler claimed these signals when the log opened, with SIG_DFL as its chain target.
    # Hand them back, install ours, then put the dump on top again: the stack dump still happens
    # first and now chains INTO us instead of into the kernel.
    _unregister_signal_dumps()
    stop_handlers.update(termbg.install_stop_handler(_on_stop))
    if crash_log is not None:
        _register_signal_dumps(crash_log)
    # How the watchdog gets us out of a blocking read. Closing the command stream from another
    # thread cannot do it (see _EditorLiveness._end_stream); a signal we send ourselves can,
    # because the handler runs on THIS thread and the exception it raises leaves the read exactly
    # the way _on_stop's already does. SIGUSR1 is untouched elsewhere in DGC, and faulthandler
    # claims only SIGTERM/SIGHUP, so nothing has to be unregistered around it.
    wake_reader = None
    _wake_signal = getattr(signal, "SIGUSR1", None)
    if _wake_signal is not None and hasattr(signal, "pthread_kill"):
        def _on_wake(signum, frame) -> None:       # noqa: ARG001 -- the frame is the signal API's
            if not reading["stdin"]:
                return
            if reading["in_read"]:
                raise _ReadEnded()
            # In the middle of a command: ending it halfway (an approval half recorded, a rewind
            # half written) is worse than ending a moment later, when it has returned.
            reading["wake"] = True
        _reader_ident = threading.main_thread().ident
        try:
            signal.signal(_wake_signal, _on_wake)
            wake_reader = lambda: signal.pthread_kill(_reader_ident, _wake_signal)   # noqa: E731
        except (ValueError, OSError, RuntimeError):
            wake_reader = None                     # restricted context: the close is the fallback
    # Which connection the wire belongs to, and how long this process lives without one. Until an
    # editor sends set_detach it changes nothing: the pipe ending ends the process, as it always did.
    from . import serve_detach
    board = serve_detach.Switchboard(host, log=lambda text: _end_line(crash_log, text),
                                     wake=wake_reader, new_session=True)
    board.main_in_read = lambda: reading["in_read"]
    host.switchboard = board
    windowless_end = None

    def _reading(lines):
        while True:
            reading["in_read"] = True
            try:
                item = next(lines)
            except StopIteration:
                return
            finally:
                reading["in_read"] = False
            yield item

    try:
        # Inside the try on purpose: start() is where the first model metadata and context
        # estimates happen, and a parent that gives up during it must still reach the finally.
        host.start()
        liveness = _EditorLiveness(host, command_stream, wake=wake_reader)
        host.attach_liveness(liveness)
        host.command_failed = lambda cmd, exc: _log_crash(
            crash_log, f"command {cmd.get('type', '?')!r} failed", exc)
        host.serve_note = lambda line: _log_crash(crash_log, str(line)[:300])   # a slow step's own word (set_goal)
        liveness.start()
        for line, frame_problem in _reading(_command_lines(command_stream, pipe_watch)):
            if not board.is_current(board.stdio):
                continue                       # this window moved or went: its words no longer count
            if frame_problem:
                host.em.emit("error", message=frame_problem)
                continue
            line = line.strip()
            if not line:
                continue
            try:
                cmd = strict_json_loads(line)
            except (json.JSONDecodeError, ValueError):
                host.em.emit("error", message="invalid JSON command line")
                continue
            if not isinstance(cmd, dict):
                host.em.emit("error", message="command must be a JSON object")
                continue
            commands += 1
            liveness.saw_command()
            last_command = str(cmd.get("type", "?"))[:64]   # a log line, not a payload channel
            arrived = ran = time.monotonic()
            try:
                with board.dispatch_lock:
                    ran = time.monotonic()
                    if not board.command(board.stdio, cmd):
                        host.dispatch(cmd)
            except (_Shutdown, serve_detach._ShutdownRequested):
                shutdown_requested = True
                board.close()                  # a window opening now must not attach to this one
                break
            except serve_detach._Detached:
                break                          # the window said it is going; stop reading its pipe
            except Exception as e:             # one bad command must NOT kill the whole backend
                import traceback
                detail = str(e).strip() or e.__class__.__name__
                host.em.emit("error", message=f"Command '{cmd.get('type', '?')}' failed — {detail}")
                sys.stderr.write(traceback.format_exc())    # full trace → the extension's stderr channel
                _log_crash(crash_log, f"command {cmd.get('type', '?')!r} failed", e)
            _note_slow_command(crash_log, last_command, arrived, ran)
            if reading["wake"]:
                reading["wake"] = False
                raise _ReadEnded()
        if board.opted_in and not shutdown_requested:
            # The window that started us is done with its pipe, and it asked for its work to go on.
            # Until that work ends (or a rule in dgc/serve_detach.py says otherwise) the process runs
            # with no window, and a new window can reattach. SIGTERM still lands it, via _on_stop.
            if board.is_current(board.stdio):
                board.go_windowless(board.stdio, _stdin_closed_cause(parent_pid, pipe_watch))
            windowless_end = board.wait(liveness)
        reading["stdin"] = False               # past this point a signal has nothing to interrupt
    except _ReadEnded:
        # We ended our own read: the watchdog handed this session to a window that asked for it, or
        # gave up on a window that had stopped talking to us. From here on this is the same shutdown
        # a closed pipe gets -- the finally persists and releases -- so name the cause the same way.
        reading["stdin"] = False
        if board.exit.is_set() and board.ending is not None:
            windowless_end = board.ending          # a rule (or `dgc stop`) ended a moved window's process
            end_cause = board.ending.cause
        else:
            end_cause = _liveness_end_cause(liveness)
        _end_line(crash_log, f"serve loop ended: {end_cause}; up {time.monotonic() - started_at:.0f}s, "
                             f"{commands} commands, last {last_command or 'none'!r}, turn running: "
                             + ("yes" if _safe_busy(host) else "no") + f", pipe: {pipe_watch.describe()}")
    except (KeyboardInterrupt, BrokenPipeError) as interrupt:
        end_cause = type(interrupt).__name__
        _end_line(crash_log, f"serve loop ended: {end_cause}; pipe: {pipe_watch.describe()}")
    except _Terminated as terminated:
        # A signal carries no sender here, so do not name one. The editor stops a backend with a
        # `shutdown` command (reported separately above); a signal came from outside that path.
        end_cause = (f"{_signal_name(terminated.signum)} — a stop signal from another process, "
                     "not a shutdown command from the editor")
        _end_line(crash_log,
                  f"serve loop ended: {end_cause}; up {time.monotonic() - started_at:.0f}s, "
                  f"{commands} commands, last {last_command or 'none'!r}, turn running: "
                  + ("yes" if _safe_busy(host) else "no") + f", pipe: {pipe_watch.describe()}")
    except BaseException as fatal:             # never exit without saying why, in our own log
        _log_crash(crash_log, "serve loop raised", fatal)
        raise
    else:
        if windowless_end is not None:
            cause = windowless_end.cause
            shutdown_requested = shutdown_requested or windowless_end.shutdown
        elif shutdown_requested:
            cause = "the editor asked us to shut down"
        elif liveness is not None and liveness.abandoned:
            # Say what actually happened. "stdin closed" would be true and useless: we closed it.
            cause = _liveness_end_cause(liveness)
        elif pipe_watch.gave_up:
            cause = (f"the command pipe kept turning non-blocking ({pipe_watch.restores} restores); "
                     "stopped reading")
        else:
            status, now_parent = _parent_status(parent_pid)
            if status == "gone":
                cause = (f"stdin closed: the parent ({parent_pid}) is gone — reparented to "
                         f"{now_parent}" if now_parent != parent_pid else
                         f"stdin closed: the parent ({parent_pid}) is gone")
            elif status == "alive":
                cause = f"stdin closed while the parent ({parent_pid}) is still alive"
            else:
                cause = f"stdin closed; this platform cannot confirm whether {parent_pid} is alive"
        try:
            busy = "yes" if host._busy() else "no"
        except Exception:
            busy = "unknown"
        end_cause = cause
        _end_line(crash_log, f"serve loop ended: {cause}; up {time.monotonic() - started_at:.0f}s, "
                             f"{commands} commands, last {last_command or 'none'!r}, turn running: {busy}, "
                             f"pipe: {pipe_watch.describe()}")
    finally:
        # An editor asking us to stop is waiting on us; a pipe that closed under a running turn is
        # not, and neither is a signal. Only those get the grace period.
        if liveness is not None:
            liveness.stop()
        # A handover is on somebody else's clock: they stop retrying after `_RECLAIM_WAIT_S`, so a
        # 20s grace plus the joins inside close() overran the very window it was meant to fit.
        stood_down = bool(getattr(liveness, "stood_down", False))
        grace = 0.0 if shutdown_requested else STAND_DOWN_GRACE_S if stood_down else SHUTDOWN_GRACE_S
        if windowless_end is not None:
            grace = 0.0 if windowless_end.shutdown else windowless_end.grace
        board.close()                          # no new window can attach to a process on its way out
        if grace > 0 and _safe_busy(host):
            # If the editor is still there it should hear this from us, not infer it from silence.
            try:
                host.em.emit("info", message=(
                    f"DGC's backend is stopping ({end_cause}); it is finishing the current step "
                    f"(up to {grace:.0f}s) and saving the session."))
            except Exception:
                pass
        # A turn cut off with no window attached had its end seen by nobody: say so beside its session,
        # so the next window to open it offers Continue (dgc/serve_detach.py turn_interrupted).
        cut_off = ([chat for chat in list(host.chats.values()) if _safe_busy(chat)]
                   if board.windowless and board.opted_in else [])
        outcome = host.close(grace_s=grace)
        for chat in cut_off:
            serve_detach.record_interrupted(getattr(getattr(chat, "agent", None), "session_file", None),
                                            end_cause)
        # Only now: for the whole grace window the process must keep the handler that makes a
        # second SIGTERM land cleanly instead of killing the turn we are busy saving.
        termbg.restore_stop_handlers(stop_handlers)
        finalizers = getattr(host, "_finalizer_wait", "")
        _log_crash(crash_log, f"backend closed cleanly (work in flight: {outcome}"
                              + (f"; {finalizers}" if finalizers else "") + ")")
        if crash_log is not None:
            try: crash_log.close()
            except Exception: pass
    if stopped_by:
        # The work is saved and the log is written; now finish dying of the signal we were sent,
        # so a supervisor reads "terminated by SIGTERM" and not a voluntary exit 0.
        termbg.resend(stopped_by["signum"], stop_handlers)

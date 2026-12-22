"""Subscription engines — drive the user's own logged-in first-party coding CLI
(Claude Code, Codex, Qwen Code, Kimi for Coding) HEADLESS, from inside DGC.

Design contract — this is ORCHESTRATION, not a credential proxy:
  * DGC never reads, stores, refreshes, or replays the vendor's tokens, and never
    sends vendor-private fingerprint headers.
  * Each engine authenticates through the vendor's OWN login command (which opens
    the vendor's own browser / device flow) and keeps its token in its own store.
  * DGC only (a) checks whether that login already exists, and (b) when the user
    runs a turn, shells out to the official binary in the workspace and streams
    its output into DGC's UI.
The vendor's client owns auth, refresh, headers, rate limits, and ToS compliance.
Selecting one of these is equivalent to running that CLI directly — DGC just gives
it a shared interface (session, checkpoints, transcript).
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import re
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

KIMI_RELAY = Path(__file__).with_name("kimi_acp_relay.py")   # Kimi turns over ACP (0.52.5)


MODES = ("default", "acceptEdits", "plan", "auto")
_MAX_STREAM_LINE_BYTES = 4 * 1024 * 1024
_MAX_DIAGNOSTIC_CHARS = 2_000
_MAX_TURN_TEXT_CHARS = 4 * 1024 * 1024
_MAX_PENDING_TOOL_CHARS = 4 * 1024 * 1024


@dataclass(frozen=True)
class SubEngine:
    """One first-party subscription CLI DGC can delegate a turn to."""
    key: str
    label: str
    binary: str
    # Any one of these existing (under $HOME) marks an authenticated session.
    auth_markers: tuple[str, ...]
    # Command the user runs to authenticate — it opens the vendor's own flow.
    login_cmd: str
    # Docstring-style note shown in the picker so the ToS posture is never hidden.
    note: str
    # argv assembly (binary is prepended by build_argv):
    subcmd: tuple[str, ...]        # e.g. ("exec",) for codex; () otherwise
    resume: tuple[str, ...]        # tokens to continue the last session (replaces a fresh start)
    flags: tuple[str, ...]         # non-interactive + stream + auto-approve flags
    prompt_flag: str | None        # "-p" => prompt passed as [flag, prompt]; None => positional last
    stream: str                    # normalizer id: "claude" | "codex" | "qwen" | "kimi"
    # Optional pass-throughs — let DGC steer the vendor's own model + reasoning:
    model_flag: str = ""           # how to pass a model override: "--model" / "-m" ("" = unsupported)
    effort_style: str = ""         # "" none | "flag" (--effort LEVEL) | "codex" (-c model_reasoning_effort=)
    model_hints: tuple[str, ...] = ()   # quick-pick model aliases for the /model picker (else free-form)
    install_cmd: str = ""          # shell command to install the CLI (e.g. npm i -g …); "" = unknown
    login_run: str = ""            # runnable, non-interactive-safe login command; "" = must be done manually
    # Some CLIs keep OAuth in an OS keychain that DGC is deliberately forbidden to inspect.
    # For those engines, a missing plaintext marker means "verify on launch", not "signed out".
    auth_on_launch: bool = False

    @property
    def short_label(self) -> str:
        return self.label.split(" (")[0]

    def resolve(self) -> str | None:
        """Absolute path to the installed binary, or None."""
        return shutil.which(self.binary)

    def logged_in(self) -> bool:
        home = Path.home()
        # Existence is the full auth boundary: never open, parse, copy, or follow content from
        # these vendor-owned credential files. Directories do not count as credentials.
        return any((home / m).expanduser().is_file() for m in self.auth_markers)

    def supports_effort(self) -> bool:
        return bool(self.effort_style)

    def build_argv(self, binary: str, prompt: str, *, cont: bool,
                   session_id: str = "", mode: str = "default",
                   model: str = "", effort: str = "", sandboxed: bool = False,
                   network: bool = False, extra: tuple | list = ()) -> list[str]:
        """Build an argv-only invocation of the vendor CLI.

        Permission modes are mapped explicitly instead of silently turning every delegated turn
        into full-auto. ``session_id`` is preferred over each CLI's ambient "last session" switch
        so one DGC conversation cannot attach to an unrelated terminal conversation.
        """
        validate_engine_mode(self.key, mode)
        # Older DGC settings offered max for every subscription. Preserve that intent using
        # Codex's actual highest effort; never pass the unsupported legacy enum to its process.
        if self.key == "codex" and effort == "max":
            effort = "xhigh"
        for label, value in (("prompt", prompt), ("session id", session_id),
                             ("model", model), ("effort", effort)):
            if "\x00" in str(value):
                raise EngineError(f"{label} contains an invalid NUL character")
        if self.key == "kimi":
            # Every Kimi turn runs through its Agent Client Protocol mode (0.52.5, the maintainer's call: kimi_acp_relay):
            # DGC's server for the turn and, while DGC runs the helpers, Kimi's own helper refused. The relay writes
            # Kimi's stream-json lines, so the turn reads as before; a Kimi with no `acp` runs `kimi -p` in it as before.
            argv = [sys.executable, "-I", str(KIMI_RELAY), "--binary", binary]
            if cont and session_id:
                argv += ["--session", session_id]
            if model:
                argv += ["--model", model]
            return argv + [str(part) for part in extra or ()] + ["--prompt", prompt]
        argv = [binary, *self.subcmd]
        if cont:
            if self.key == "codex":
                argv += ["resume"]
                if not session_id:
                    argv += ["--last"]
            elif session_id:
                session_switch = {
                    "claude": ["--resume", session_id],
                    "qwen": ["--resume", session_id],
                    "kimi": ["--session", session_id],
                    "copilot": [f"--resume={session_id}"],
                }.get(self.key, list(self.resume))
                argv += session_switch
            else:
                argv += list(self.resume)
        argv += list(self.flags)
        if self.key == "claude":
            # Its words as they come (15 Nov). Every Claude Code since mid-2025 has the flag, so it isn't asked first:
            # asking ran the binary (`--help`) on the turn's path, and a broken one hung it.
            argv += [PARTIAL_FLAG]
        if self.key == "claude" and sandboxed:
            # DGC's sandbox applies to it through its own (9 Nov, the user's call): its shell in Claude Code's sandbox
            # with no way out of it, and in auto mode edits in the project without a prompt rather than every check
            # skipped.
            argv += ["--settings", json.dumps({"sandbox": {"enabled": True, "autoAllowBashIfSandboxed": True,
                                                           "allowUnsandboxedCommands": False}}, separators=(",", ":"))]
            if mode in ("auto", "acceptEdits"):
                argv += ["--permission-mode", "acceptEdits"]
            elif mode == "plan":
                argv += ["--permission-mode", "plan"]
        elif self.key == "claude":
            if mode == "auto":
                argv += ["--dangerously-skip-permissions"]
            elif mode == "plan":
                argv += ["--permission-mode", "plan"]
            elif mode == "acceptEdits":
                argv += ["--permission-mode", "acceptEdits"]
        elif self.key == "codex" and not cont and sandboxed:
            # DGC's sandbox on (9 Nov): Codex's own, never bypassed; it reaches the network only when DGC's does.
            writes = mode in ("auto", "acceptEdits")
            argv += ["--sandbox", "workspace-write" if writes else "read-only"]
            if writes and network:
                argv += ["-c", "sandbox_workspace_write.network_access=true"]
        elif self.key == "codex" and not cont:
            # ``codex exec resume`` retains the sandbox selected when its thread was created and
            # does not expose --sandbox. A mode mismatch therefore starts a new vendor thread.
            argv += (["--dangerously-bypass-approvals-and-sandbox"] if mode == "auto" else
                     ["--sandbox", "workspace-write"] if mode == "acceptEdits" else
                     ["--sandbox", "read-only"])
        elif self.key == "qwen":
            qwen_mode = {"default": "default", "acceptEdits": "auto-edit",
                         "plan": "plan", "auto": "yolo"}[mode]
            argv += ["--approval-mode", qwen_mode]
        elif self.key == "copilot":
            if mode == "auto":
                argv += ["--allow-all"]
            elif mode == "acceptEdits":
                # Copilot permissions are categories, not concrete editor tool names.  Prompt
                # mode cannot surface an interactive approval, so grant exactly DGC's read/edit
                # boundary and leave shell, URLs, MCP, and memory denied.
                argv += ["--allow-tool=read,write"]
            else:
                # Both default and plan remain useful for repository inspection while all
                # mutations fail closed. ``--plan`` also activates Copilot's plan workflow.
                argv += ["--allow-tool=read"]
                if mode == "plan":
                    argv += ["--plan"]
        if model and self.model_flag:                 # steer the vendor's own model
            argv += [self.model_flag, model]
        if effort and self.effort_style == "flag":    # claude: --effort LEVEL
            argv += ["--effort", effort]
        elif effort and self.effort_style == "codex":  # codex: -c model_reasoning_effort="LEVEL"
            argv += ["-c", f'model_reasoning_effort="{effort}"']
        argv += [str(part) for part in extra or ()]    # DGC's plugins, served to it (subscription_bridge)
        if self.prompt_flag:
            argv += [self.prompt_flag, prompt]
        else:
            # Stop a prompt beginning with '-' from being interpreted as another CLI option.
            argv += ["--"]
            if self.key == "codex" and cont and session_id:
                argv += [session_id]
            argv += [prompt]        # positional, must be last
        return argv


# --- the registry -----------------------------------------------------------
# Every invocation is the vendor's own documented headless mode; DGC adds no auth.
ENGINES: dict[str, SubEngine] = {
    "claude": SubEngine(
        key="claude", label="Claude Code (Pro / Max subscription)", binary="claude",
        auth_markers=(".claude/.credentials.json",), login_cmd="claude  (then authenticate in the browser)",
        note="Runs your Anthropic subscription through the official Claude Code CLI.",
        subcmd=(), resume=("--continue",),
        flags=("-p", "--output-format", "stream-json", "--verbose"),
        prompt_flag=None, stream="claude", model_flag="--model", effort_style="flag",
        model_hints=("fable", "opus", "sonnet", "haiku"),
        install_cmd="npm install -g @anthropic-ai/claude-code", login_run="claude auth login"),
    "codex": SubEngine(
        key="codex", label="Codex (ChatGPT Plus / Pro subscription)", binary="codex",
        auth_markers=(".codex/auth.json",), login_cmd="codex login",
        note="Runs your ChatGPT subscription through the official Codex CLI.",
        subcmd=("exec",), resume=("resume", "--last"),
        flags=("--json", "--skip-git-repo-check"),
        prompt_flag=None, stream="codex", model_flag="-m", effort_style="codex",
        install_cmd="npm install -g @openai/codex", login_run="codex login"),
    "qwen": SubEngine(
        key="qwen", label="Qwen Code (Qwen OAuth)", binary="qwen",
        auth_markers=(".qwen/oauth_creds.json",), login_cmd="qwen  (then approve the device code)",
        note="Runs your Qwen OAuth plan through the official Qwen Code CLI.",
        subcmd=(), resume=("-c",),
        flags=("--output-format", "stream-json"),
        prompt_flag="-p", stream="qwen", model_flag="-m",
        install_cmd="npm install -g @qwen-code/qwen-code", login_run="qwen"),
    "kimi": SubEngine(
        key="kimi", label="Kimi for Coding (Moonshot subscription)", binary="kimi",
        auth_markers=(".kimi/credentials", ".kimi/kimi.json"), login_cmd="kimi login",
        note="Runs your Kimi for Coding subscription through the official Kimi CLI.",
        subcmd=(), resume=("--continue",),
        flags=("--output-format", "stream-json"),
        prompt_flag="-p", stream="kimi", model_flag="-m",
        install_cmd="npm install -g @moonshot-ai/kimi-code", login_run="kimi login"),
    "copilot": SubEngine(
        key="copilot", label="GitHub Copilot CLI (Copilot subscription)", binary="copilot",
        auth_markers=(".config/github-copilot/apps.json", ".config/github-copilot/hosts.json",
                      ".copilot/config.json"),
        login_cmd="copilot login  (or set GH_TOKEN)",
        note="Runs your GitHub Copilot subscription through the official Copilot CLI.",
        subcmd=(), resume=("--continue",),
        flags=("--output-format", "json"),
        prompt_flag="--prompt", stream="copilot", model_flag="--model", effort_style="flag",
        install_cmd="npm install -g @github/copilot", login_run="copilot login",
        auth_on_launch=True),
}

ENGINE_KEYS = tuple(ENGINES)

# --- Claude Code's models (the model picker, 0.52) ----------------------------
# Its nicknames (model_hints) follow the newest model of each family; the CLI has no command that lists its models
# (--model takes a nickname or a full name). So DGC keeps two things: this short list of current full names a user can
# pin (REFRESH EACH RELEASE: the one place they are written), and what Claude Code itself reported when a session
# started (its stream's system/init event carries the model's full name), in one small file in DGC's own folder:
#   {"claude": {"versions": {"opus": "claude-opus-5-5", "": "<the CLI default's>"}, "seen": ["claude-opus-5-5", ...]}}
CLAUDE_FIXED_MODELS = ("claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
_MODELS_SEEN_FILE = "subscription-models.json"
_MODELS_SEEN_MOST = 16
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,127}")
_models_seen_lock = threading.Lock()


def _models_seen_path() -> Path:
    from .config import dgc_home
    return dgc_home() / _MODELS_SEEN_FILE


def _model_name(value) -> str:
    return value if isinstance(value, str) and _MODEL_NAME.fullmatch(value) else ""


def claude_models() -> dict:
    """What Claude Code has reported here: ``versions`` (nickname -> the full name it last ran as; "" is the CLI's own
    default) and ``seen`` (the full names, newest first). Empty when nothing is kept, or the file is not ours."""
    try:
        path = _models_seen_path()
        if path.stat().st_size > 64 * 1024:
            return {"versions": {}, "seen": []}
        kept = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {"versions": {}, "seen": []}
    row = kept.get("claude") if isinstance(kept, dict) else None
    row = row if isinstance(row, dict) else {}
    hints = ("",) + ENGINES["claude"].model_hints if "claude" in ENGINES else ("",)
    versions = row.get("versions") if isinstance(row.get("versions"), dict) else {}
    seen = row.get("seen") if isinstance(row.get("seen"), list) else []
    return {"versions": {k: v for k, v in versions.items() if k in hints and _model_name(v)},
            "seen": list(dict.fromkeys(m for m in seen if _model_name(m)))[:_MODELS_SEEN_MOST]}


def _record_claude_model(asked, reported) -> None:
    """Keep what a Claude Code session said it runs as. Never raises: a turn does not depend on this file."""
    reported = _model_name(reported)
    if not reported or not isinstance(asked, str):
        return
    try:
        with _models_seen_lock:
            kept = claude_models()
            before = json.dumps(kept, sort_keys=True)
            if asked == "" or asked in ENGINES["claude"].model_hints:
                kept["versions"][asked] = reported
            kept["seen"] = [reported, *(m for m in kept["seen"] if m != reported)][:_MODELS_SEEN_MOST]
            if json.dumps(kept, sort_keys=True) == before:
                return
            path = _models_seen_path()
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    json.dump({"claude": kept}, out)
                os.replace(temp, path)
            finally:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
    except (OSError, ValueError, KeyError):
        pass


def get_engine(key: str) -> SubEngine | None:
    return ENGINES.get((key or "").strip().lower())


_codex_catalog_cache: tuple[float, str, tuple[str, ...]] | None = None


def _codex_cli_default_model() -> str:
    """Read only the top-level model setting, never Codex's authentication file."""
    path = Path.home() / ".codex" / "config.toml"
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            return ""
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith("["):
                break
            match = re.fullmatch(r'\s*model\s*=\s*["\']([A-Za-z0-9._:-]{1,128})["\']\s*(?:#.*)?', line)
            if match:
                return match.group(1)
    except (OSError, UnicodeError):
        pass
    return ""


def _codex_cached_models() -> tuple[str, ...]:
    """The models in Codex's own cache file, which it writes as it lists them: what a menu shows when the CLI didn't
    answer in time. Only the names it marks for listing; never its authentication file."""
    path = Path.home() / ".codex" / "models_cache.json"
    try:
        if path.stat().st_size > 8 * 1024 * 1024:
            return ()
        rows = json.loads(path.read_text(encoding="utf-8")).get("models")
    except (OSError, UnicodeError, ValueError, AttributeError):
        return ()
    if not isinstance(rows, list):
        return ()
    names = [str(row.get("slug") or "") for row in rows if isinstance(row, dict) and row.get("visibility", "list") == "list"]
    return tuple(dict.fromkeys(name for name in names if re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", name)))[:128]


def _codex_models(binary: str) -> tuple[str, ...]:
    """Ask the installed Codex CLI for its account's model catalogue, with a short bound.

    The catalogue can be cached by Codex and is a picker hint, not proof that a turn can run.
    DGC never reads the CLI's authentication file or sends its credentials itself. A CLI that doesn't answer in time
    (it can fetch the list first) left every menu on "CLI default" alone for five minutes: Codex's own cache answers
    then, and an empty answer is kept only briefly.
    """
    global _codex_catalog_cache
    now = time.monotonic()
    if _codex_catalog_cache and _codex_catalog_cache[0] > now and _codex_catalog_cache[1] == binary:
        return _codex_catalog_cache[2]
    models: tuple[str, ...] = ()
    proc = None
    try:
        proc = subprocess.Popen([binary, "app-server", "--stdio"], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        assert proc.stdin is not None and proc.stdout is not None
        for message in (
            {"id": 1, "method": "initialize", "params": {"clientInfo": {
                "name": "dgc", "title": "DGC", "version": "0.51"}}},
            {"method": "initialized", "params": {}},
            {"id": 2, "method": "model/list", "params": {}},
        ):
            proc.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        proc.stdin.flush()
        replies: queue.Queue[dict] = queue.Queue(maxsize=1)

        def read_reply() -> None:
            assert proc is not None and proc.stdout is not None
            while True:
                try:
                    line = proc.stdout.readline(256 * 1024 + 1)
                except (OSError, ValueError):
                    return
                if not line or len(line) > 256 * 1024:
                    return
                try:
                    payload = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(payload, dict) and payload.get("id") == 2:
                    replies.put(payload)
                    return

        reader = threading.Thread(target=read_reply, daemon=True)
        reader.start()
        try:
            payload = replies.get(timeout=4)
        except queue.Empty:
            payload = {}
        rows = (payload.get("result") or {}).get("data", [])
        if isinstance(rows, list):
            ids = [str(row.get("id") or "") for row in rows if isinstance(row, dict)]
            models = tuple(dict.fromkeys(value for value in ids
                                         if re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", value)))[:128]
    except (OSError, ValueError, TypeError, AssertionError):
        pass
    finally:
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=1)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
    if not models:
        models = _codex_cached_models()
    _codex_catalog_cache = (time.monotonic() + (300 if models else 20), binary, models)
    return models


def status() -> list[dict]:
    """Installed / logged-in state for every engine — for the picker and `dgc doctor`."""
    out = []
    for e in ENGINES.values():
        installed = e.resolve() is not None
        marked = installed and e.logged_in()
        auth_state = ("not_installed" if not installed else "signed_in" if marked else
                      "check_on_launch" if e.auth_on_launch else "signed_out")
        cli_default = _codex_cli_default_model() if e.key == "codex" and installed else ""
        hints = (_codex_models(e.resolve() or e.binary) if e.key == "codex" and marked
                 else e.model_hints)
        out.append({"key": e.key, "label": e.label, "installed": installed,
                    "logged_in": marked, "auth_state": auth_state,
                    "login_cmd": e.login_cmd, "note": e.note,
                    "model_hints": list(hints), "cli_default_model": cli_default,
                    "cli_default_listed": cli_default in hints if hints and cli_default else None,
                    "supports_effort": e.supports_effort()})
        if e.key == "claude":
            # The picker's Claude Code rows: what each nickname last ran as, and the full names a user can pin.
            kept = claude_models()
            out[-1]["model_versions"] = kept["versions"]
            out[-1]["fixed_models"] = list(dict.fromkeys([*CLAUDE_FIXED_MODELS, *kept["seen"]]))
    return out


class EngineError(RuntimeError):
    """Base for delegation problems the caller should surface, not crash on."""


class EngineNotInstalled(EngineError):
    pass


class EngineNotAuthenticated(EngineError):
    pass


class EngineModeUnsupported(EngineError):
    pass


class EngineLaunchError(EngineError):
    pass


def validate_engine_mode(engine_key: str, mode: str) -> SubEngine | None:
    """Validate the one permission invariant shared by every subscription surface.

    Returning the resolved engine keeps callers from independently re-looking it up.  An empty
    or unknown engine has no subscription-specific restriction; command/schema validation owns
    whether that engine name is otherwise admissible.
    """
    if mode not in MODES:
        raise EngineModeUnsupported(f"unknown DGC permission mode: {mode}")
    engine = get_engine(engine_key)
    if engine is not None and engine.key == "kimi" and mode != "auto":
        raise EngineModeUnsupported(
            "Kimi prompt mode always grants automatic tool approval; select DGC auto mode "
            "to use Kimi, or choose another engine for plan/default/accept-edits mode.")
    return engine


# --- streaming normalizers --------------------------------------------------
# Each vendor emits its own JSONL schema. We normalize to a common, RICH set of
# DGC-neutral events so a delegated turn can render exactly like a native one:
#   {"kind":"text","text":..}  {"kind":"thinking","text":..}
#   {"kind":"tool_call","name":..,"args":dict,"id":..}
#   {"kind":"tool_result","output":..,"id":..}  {"kind":"result","text":..}
# One raw line may carry several events (a Claude assistant message = text +
# tool_use). Unrecognized lines yield [] — never a raw JSON dump on screen.
def _flatten(content) -> str:
    """A tool_result's content may be a string or a list of {type:text,text}."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content
                       if isinstance(p, dict) and p.get("type") == "text")
    return "" if content is None else str(content)


def _text_event(kind: str, value, **fields) -> list[dict]:
    text = value if isinstance(value, str) else "" if value is None else str(value)
    return [{"kind": kind, "text": text, **fields}] if text else []


def _session_event(value) -> list[dict]:
    value = str(value or "").strip()
    if not value or len(value) > 512 or any(ord(ch) < 32 for ch in value):
        return []
    return [{"kind": "session", "id": value}]


def _error_text(obj: dict) -> str:
    error = obj.get("error")
    if isinstance(error, dict):
        value = str(error.get("message") or error.get("error") or "")
    else:
        value = str(error or obj.get("message") or "")
    # Codex sometimes places an HTTP JSON error document inside the error message. Show the
    # actual reason, never a serialized object in the conversation.
    if value.startswith("{"):
        try:
            nested = json.loads(value)
            detail = nested.get("error") if isinstance(nested, dict) else None
            if isinstance(detail, dict) and isinstance(detail.get("message"), str):
                value = detail["message"]
        except (ValueError, TypeError):
            pass
    return value


# ---- reconnecting: a subscription CLI's own retries ----------------------------------------------
# Codex prints each retry as a top-level `error` whose message is "Reconnecting... n/m (details)" or
# "Reconnecting... waiting for network (details)"; the details are an error's to_string() and can
# span lines (an HTTP body), hence DOTALL. Such a line is a retry in progress, never a failure.
import re  # noqa: E402  (kept inside this section)

_CODEX_RECONNECT_RE = re.compile(
    r"^Reconnecting(?:\.\.\.|…)?\s+(?:(\d+)/(\d+)|waiting for network)\s*(?:\((.*)\))?\s*$", re.S)
_CODEX_STATUS_RE = re.compile(r"unexpected status (\d{3})")
# Claude Code's `system/api_retry.error` is a category, not a message.
_CLAUDE_RETRY_KINDS = {"overloaded": "overloaded", "rate_limit": "rate_limited",
                       "authentication_failed": "auth", "server_error": "http"}


def _codex_retry(message: str) -> list[dict] | None:
    match = _CODEX_RECONNECT_RE.match(str(message or "").strip())
    if not match:
        return None
    detail = (match.group(3) or "").strip()
    low = detail.lower()
    status = _CODEX_STATUS_RE.search(detail)
    if "stream disconnected" in low or "stream closed" in low:
        failure = "stream_cut"
    elif status is None and ("connection failed" in low or "error sending request" in low
                             or match.group(1) is None):
        failure = "connect"
    else:
        failure = "engine"          # Codex's own verb is "Reconnecting" for every retry it reports
    first = detail.splitlines()[0].strip() if detail else ""
    # The line itself says "Reconnecting · waiting for network" when Codex gives no count, so the
    # cause is only what Codex said went wrong.
    summary = (first[:200] or ("waiting for network" if match.group(1) is None else "reconnecting"))
    event = {"kind": "retry", "failure": failure,
             "attempt": int(match.group(1)) if match.group(1) else None,
             "max": int(match.group(2)) if match.group(2) else None,
             "summary": summary, "detail": detail[:4000]}
    if status is not None:
        event["http_status"] = int(status.group(1))
    return [event]


def _claude_retry(obj: dict) -> list[dict]:
    def number(key):
        value = obj.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    category = str(obj.get("error") or "unknown")
    status = number("error_status")
    if obj.get("no_response"):
        failure = "stall"
    elif category in _CLAUDE_RETRY_KINDS:
        failure = _CLAUDE_RETRY_KINDS[category]
    else:
        failure = "connect" if status is None else "engine"
    delay = number("retry_delay_ms")
    parts = [f"Claude Code reported {category.replace('_', ' ')}"]
    if status is not None:
        parts.append(f"HTTP {status}")
    if delay is not None:
        parts.append(f"retrying in {delay / 1000:.1f}s")
    summary = (f"HTTP {status}" + (f" ({category.replace('_', ' ')})" if category != "unknown" else "")
               if status is not None else
               "no response from the model" if failure == "stall" else "no connection to the model")
    if delay is not None:
        summary += f" · waiting {delay / 1000:.1f}s"
    event = {"kind": "retry", "failure": failure, "attempt": number("attempt"), "max": number("max_retries"),
             "summary": summary, "detail": ", ".join(parts), "category": category,
             "no_response": bool(obj.get("no_response"))}
    if delay is not None:
        event["delay_ms"] = delay
    if status is not None:
        event["http_status"] = status
    return [event]
# ---- end reconnecting ------------------------------------------------------------------------------


PARTIAL_FLAG = "--include-partial-messages"
_claude_flags_seen: dict[tuple, bytes] = {}


def claude_takes(binary: str, flag: str) -> bool:
    """Whether this Claude Code has `flag`, asked once per installed file (`--help`). An older one refuses a whole
    command for a flag it lacks. If it can't be asked, the flag stays and a CLI that refuses it says so."""
    try:
        info = os.stat(binary)
        key = (str(binary), info.st_mtime_ns, info.st_size)
    except OSError:
        return True
    if key not in _claude_flags_seen:
        try:
            done = subprocess.run([binary, "--help"], stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                                  cwd=str(Path(binary).parent), env={
                                      "PATH": os.environ.get("PATH", ""), "HOME": str(Path.home()),
                                      "DISABLE_AUTOUPDATER": "1"})
        except (OSError, subprocess.SubprocessError):
            return True
        if done.returncode != 0:
            return True
        _claude_flags_seen[key] = done.stdout
    return flag.encode() in _claude_flags_seen[key]


# Claude Code's words as they come (--include-partial-messages, 15 Nov): a stream_event per piece of text or thinking,
# then the whole message after them. A reader that passes `state` (one dict a turn) gets each piece once, the first of a
# message without "delta" (so it may set the message apart from the last) and the rest with it, and the whole message's
# text and thinking are then left out: they were already said. Its tool calls still come from the whole message.
def _claude_piece(obj: dict, state: dict | None) -> list[dict]:
    event = obj.get("event") if isinstance(obj.get("event"), dict) else {}
    if event.get("type") == "message_start" and state is not None:
        # Which message the pieces after this belong to. Claude Code 2.1.3 names it on every piece (api_message_id);
        # 2.1.220 names it only here, so its pieces were filed under no message, the whole message that follows looked
        # unsaid, and every reply printed twice (the user's report, 30 Nov: "almost the full response printed twice").
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        if message.get("id"):
            state["message_id"] = str(message["id"])
        return []
    if event.get("type") != "content_block_delta":
        return []
    delta = event.get("delta") if isinstance(event.get("delta"), dict) else {}
    kind = {"text_delta": "text", "thinking_delta": "thinking"}.get(str(delta.get("type") or ""))
    piece = delta.get(kind) if kind else None
    if not isinstance(piece, str) or not piece:
        return []
    out = {"kind": kind, "text": piece}
    if state is None:
        return [{**out, "delta": True}]
    seen = state.setdefault("pieces", set())
    key = (str(obj.get("api_message_id") or state.get("message_id") or ""), kind)
    if key in seen:
        out["delta"] = True
    seen.add(key)
    return [out]


def _events_claude(obj: dict, state: dict | None = None) -> list[dict]:
    t = obj.get("type")
    if obj.get("parent_tool_use_id") and t in ("stream_event", "assistant", "user"):
        # Inside one of Claude Code's own helpers (its Agent tool): their words, thinking and steps are the helper's, not
        # this reply's. Shown as the reply's, seven helpers made one answer 16 times its size (30 Nov). The helper's
        # launch row and its final report (the Agent call and its result) are on the main thread and still show.
        return []
    if t == "stream_event":
        return _claude_piece(obj, state)
    if t == "rate_limit_event":
        # How much of the subscription's usage limits is used, as Claude Code reports it: the usage meter's numbers
        # (dgc/usage_limits.py), kept by run_turn and never shown as a step.
        from .usage_limits import from_claude
        info = obj.get("rate_limit_info")
        windows = from_claude(info)
        if not windows:
            return []
        return [{"kind": "limits", "source": "claude", "windows": windows,
                 "limited": isinstance(info, dict) and info.get("status") == "rejected"}]
    if t == "system":
        if obj.get("subtype") == "api_retry":
            return _claude_retry(obj)
        # A session's start names the model it really runs (claude-opus-5-5 for "opus"). A reader that says which
        # model it asked for (state["asked_model"]) has it kept for the model picker; the events are the same.
        if obj.get("subtype") == "init" and state is not None and "asked_model" in state:
            _record_claude_model(state["asked_model"], obj.get("model"))
        return _session_event(obj.get("session_id"))
    if t == "assistant":
        out = []
        message = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        content = message.get("content", [])
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        said = (state or {}).get("pieces", set())
        mid = str(message.get("id") or "")
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            if bt == "text" and b.get("text"):
                if (mid, "text") not in said:              # its pieces already said it
                    out.append({"kind": "text", "text": b["text"]})
            elif bt == "thinking" and b.get("thinking"):
                if (mid, "thinking") not in said:
                    out.append({"kind": "thinking", "text": b["thinking"]})
            elif bt == "tool_use":
                out.append({"kind": "tool_call", "name": str(b.get("name") or "tool"),
                            "args": b.get("input") if isinstance(b.get("input"), dict) else {},
                            "id": str(b.get("id") or "")})
        return out
    if t == "user":
        message = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        content = message.get("content", [])
        return [{"kind": "tool_result", "output": _flatten(b.get("content")),
                 "id": str(b.get("tool_use_id") or ""), **({"error": True} if b.get("is_error") else {})}
                for b in content if isinstance(content, list)
                if isinstance(b, dict) and b.get("type") == "tool_result"]
    if t == "result":
        out = _session_event(obj.get("session_id"))
        if obj.get("is_error") or str(obj.get("subtype") or "").startswith("error"):
            message = _error_text(obj) or str(obj.get("result") or "delegated turn failed")
            out += _text_event("error", message)
        else:
            out += _text_event("result", obj.get("result"))
            if isinstance(obj.get("usage"), dict):
                out.append({"kind": "usage", "usage": obj["usage"]})
        return out
    if t in ("error", "fatal"):
        return _text_event("error", _error_text(obj) or "delegated turn failed")
    return []


# ---- the usage meter's numbers (dgc/usage_limits.py) ----------------------------------------------------------------
def _shown_kind(kind: str) -> bool:
    """Whether an engine's event is for the person (a step, words) rather than DGC's own keeping (usage limits)."""
    return kind != "limits"


def _keep_limits(ev: dict) -> None:
    """Keep the usage windows an engine reported (Claude Code's rate_limit_event)."""
    from . import usage_limits
    if ev.get("source") in usage_limits.SOURCES:
        usage_limits.record(ev["source"], ev.get("windows") or [], limited=ev.get("limited") is True)


def _keep_codex_limits(thread_id: str, env: dict | None) -> None:
    """After a Codex turn: the usage windows its own session record holds for that thread (only ever read)."""
    from . import usage_limits
    try:
        home = (env or {}).get("CODEX_HOME") or os.environ.get("CODEX_HOME")
        windows = usage_limits.codex_session_limits(thread_id, codex_home=Path(home) if home else None)
        if windows:
            usage_limits.record("codex", windows)
    except Exception:                            # noqa: BLE001 -- a meter never costs the turn
        pass


def _codex_tool_name(item: dict) -> str:
    kind = str(item.get("type") or "")
    if kind == "command_execution":
        return "shell"
    if kind == "file_change":
        return "edit"
    if kind == "mcp_tool_call":
        server, tool = str(item.get("server") or ""), str(item.get("tool") or "")
        return f"{server}.{tool}".strip(".") or "mcp"
    return kind or "tool"


def _events_codex(obj: dict) -> list[dict]:
    """Current ``codex exec --json`` schema plus a small legacy compatibility tail."""
    top_type = str(obj.get("type") or "")
    if top_type == "thread.started":
        return _session_event(obj.get("thread_id"))
    if top_type == "error":
        retry = _codex_retry(_error_text(obj))
        if retry is not None:
            return retry
    if top_type in ("turn.failed", "error"):
        message = _error_text(obj) or "Codex turn failed"
        if "model is not supported when using Codex with a ChatGPT account" in message:
            message += " Choose a model available to your signed-in Codex account in DGC's model menu."
        elif "service_tier" in message:
            # A tier the account or model doesn't take, from the person's own Codex settings: sign-in is fine.
            message += " This comes from service_tier in your Codex config.toml: remove that line or set it to auto."
        return _text_event("error", message)
    if top_type == "turn.completed" and isinstance(obj.get("usage"), dict):
        return [{"kind": "usage", "usage": obj["usage"]}]
    if top_type in ("item.started", "item.completed", "item.updated"):
        item = obj.get("item") if isinstance(obj.get("item"), dict) else {}
        item_type = str(item.get("type") or "")
        item_id = str(item.get("id") or "")
        completed = top_type == "item.completed"
        if item_type == "agent_message" and completed:
            return _text_event("text", item.get("text"))
        if item_type == "reasoning" and completed:
            return _text_event("thinking", item.get("text"))
        if item_type == "command_execution":
            if top_type == "item.started":
                return [{"kind": "tool_call", "name": "shell",
                         "args": {"command": str(item.get("command") or "")}, "id": item_id}]
            if completed:
                return [{"kind": "tool_result",
                         "output": str(item.get("aggregated_output") or ""), "id": item_id,
                         "error": item.get("exit_code") not in (None, 0)}]
        if item_type == "file_change" and completed:
            changes = item.get("changes") if isinstance(item.get("changes"), list) else []
            paths = [str(change.get("path") or "") for change in changes
                     if isinstance(change, dict) and change.get("path")]
            summary = "changed " + ", ".join(paths) if paths else "file changes applied"
            return [{"kind": "tool_call", "name": "edit",
                     "args": {"path": paths[0]} if len(paths) == 1 else {"paths": paths},
                     "id": item_id},
                    {"kind": "tool_result", "output": summary, "id": item_id}]
        if item_type == "mcp_tool_call":
            if top_type == "item.started":
                arguments = item.get("arguments")
                return [{"kind": "tool_call", "name": _codex_tool_name(item),
                         "args": arguments if isinstance(arguments, dict) else {}, "id": item_id}]
            if completed:
                output = item.get("result") or item.get("error") or ""
                return [{"kind": "tool_result", "output": _flatten(output), "id": item_id,
                         "error": bool(item.get("error"))}]
        if item_type == "web_search":
            if top_type == "item.started":
                return [{"kind": "tool_call", "name": "web_search",
                         "args": {"query": str(item.get("query") or "")}, "id": item_id}]
            if completed:
                return [{"kind": "tool_result", "output": str(item.get("query") or "Search completed"), "id": item_id}]

    # Legacy Codex event compatibility (pre item.* JSONL).
    m = obj.get("msg", obj)
    if not isinstance(m, dict):
        return []
    mt = str(m.get("type") or top_type)
    if mt in ("agent_message", "assistant_message"):
        return _text_event("text", m.get("message") or m.get("text"))
    if mt.startswith("agent_reasoning") or mt in ("reasoning",):
        return _text_event("thinking", m.get("text") or m.get("reasoning"))
    if mt in ("exec_command_begin", "command_started") or mt.endswith("_call"):
        cmd = m.get("command")
        cmd = " ".join(cmd) if isinstance(cmd, list) else (cmd or m.get("name") or mt)
        return [{"kind": "tool_call", "name": "shell", "args": {"command": str(cmd)},
                 "id": str(m.get("call_id") or m.get("id") or "")}]
    if mt in ("exec_command_end", "command_output", "tool_result"):
        return [{"kind": "tool_result",
                 "output": str(m.get("stdout") or m.get("aggregated_output") or m.get("output") or ""),
                 "id": str(m.get("call_id") or m.get("id") or "")}]
    if mt in ("task_complete", "turn_complete"):
        return [{"kind": "result", "text": str(m.get("last_agent_message") or "")}]
    return []


def _events_qwen(obj: dict) -> list[dict]:
    # Qwen's current stream-json contract deliberately mirrors Claude's assistant/user/result
    # envelopes. Keep a generic tail for older versions that emitted flat events.
    rich = _events_claude(obj)
    return rich if rich else _events_generic(obj)


def _events_kimi(obj: dict) -> list[dict]:
    role = str(obj.get("role") or "")
    if role == "assistant":
        out: list[dict] = []
        content = obj.get("content")
        if isinstance(content, str) and content:
            out.append({"kind": "text", "text": content})
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
                    out.append({"kind": "text", "text": str(block["text"])})
        calls = obj.get("tool_calls") if isinstance(obj.get("tool_calls"), list) else []
        for call in calls:
            if not isinstance(call, dict):
                continue
            fn = call.get("function") if isinstance(call.get("function"), dict) else {}
            raw_args = fn.get("arguments", {})
            if isinstance(raw_args, str):
                try:
                    parsed = json.loads(raw_args)
                    args = parsed if isinstance(parsed, dict) else {"args": raw_args}
                except (ValueError, RecursionError):
                    args = {"args": raw_args}
            else:
                args = raw_args if isinstance(raw_args, dict) else {}
            out.append({"kind": "tool_call", "name": str(fn.get("name") or "tool"),
                        "args": args, "id": str(call.get("id") or "")})
        return out
    if role == "tool":
        return [{"kind": "tool_result", "output": _flatten(obj.get("content")),
                 "id": str(obj.get("tool_call_id") or "")}]
    if role == "meta":
        meta_type = str(obj.get("type") or "")
        if meta_type == "session.resume_hint":
            return _session_event(obj.get("session_id"))
        if meta_type == "dgc.note" and obj.get("text"):         # a line of DGC's own ACP relay (kimi_acp_relay.py)
            return [{"kind": "status", "text": str(obj["text"])[:500]}]
        if meta_type == "turn.step.retrying":
            # Surface WHY it is retrying — the provider error and attempt count — instead of an
            # opaque ping, so a failing delegation says what is wrong while it is happening.
            nxt = obj.get("next_attempt") or obj.get("attempt")
            mx = obj.get("max_attempts")
            where = (f" (attempt {nxt}/{mx})" if nxt and mx
                     else f" (attempt {nxt})" if nxt else "")
            reason = str(obj.get("error_message") or obj.get("error_name") or "").strip()
            code = obj.get("status_code")
            detail = ""
            if code and str(code) not in reason:
                detail += f" [{code}]"
            if reason:
                detail += f": {reason}"
            return [{"kind": "status",
                     "text": f"Kimi is retrying the model request{where}{detail}"}]
        if "error" in meta_type:
            return _text_event("error", _error_text(obj) or meta_type)
    return _events_generic(obj)


def _events_copilot(obj: dict) -> list[dict]:
    t = str(obj.get("type") or obj.get("event") or "")
    data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
    if t in ("assistant.message", "assistant_message", "message"):
        return _text_event("text", data.get("content") or data.get("text"))
    if t in ("assistant.reasoning", "reasoning", "thinking"):
        return _text_event("thinking", data.get("content") or data.get("text"))
    if t in ("tool.execution_start", "tool.started", "tool_call"):
        raw_args = data.get("arguments") or data.get("args") or {}
        return [{"kind": "tool_call", "name": str(data.get("tool") or data.get("name") or "tool"),
                 "args": raw_args if isinstance(raw_args, dict) else {"args": str(raw_args)},
                 "id": str(data.get("tool_call_id") or data.get("id") or "")}]
    if t in ("tool.execution_complete", "tool.completed", "tool_result"):
        return [{"kind": "tool_result",
                 "output": _flatten(data.get("result") or data.get("output") or data.get("content")),
                 "id": str(data.get("tool_call_id") or data.get("id") or ""),
                 "error": bool(data.get("error"))}]
    if t in ("session.started", "session.created"):
        return _session_event(data.get("session_id") or data.get("id"))
    if t in ("error", "turn.failed"):
        return _text_event("error", _error_text(data) or "Copilot turn failed")
    return _events_generic(obj)


def _events_generic(obj: dict) -> list[dict]:
    t = str(obj.get("type") or obj.get("event") or "")
    if t in ("thinking", "reasoning", "thought"):
        return [{"kind": "thinking", "text": str(obj.get("content") or obj.get("text") or "")}]
    if t in ("content", "assistant", "message", "text", "assistant_message"):
        return [{"kind": "text", "text": str(obj.get("content") or obj.get("text") or obj.get("delta") or ""),
                 **({"delta": True} if "delta" in obj else {})}]
    if t in ("tool_call", "tool", "tool_use", "function_call"):
        args = obj.get("input") or obj.get("arguments") or {}
        return [{"kind": "tool_call", "name": str(obj.get("name") or obj.get("tool") or "tool"),
                 "args": args if isinstance(args, dict) else {"args": str(args)},
                 "id": str(obj.get("id") or "")}]
    if t in ("tool_result", "tool_output", "function_result"):
        return [{"kind": "tool_result", "output": str(obj.get("output") or obj.get("content") or obj.get("result") or ""),
                 "id": str(obj.get("id") or "")}]
    if t in ("result", "final", "done", "completed"):
        if obj.get("is_error") or str(obj.get("subtype") or "").startswith("error"):
            return _text_event("error", _error_text(obj) or obj.get("result") or "delegated turn failed")
        return _text_event("result", obj.get("content") or obj.get("result"))
    if t in ("error", "fatal"):
        return _text_event("error", _error_text(obj) or "delegated turn failed")
    return []


def parse_stream_events(stream: str, line: str, state: dict | None = None) -> list[dict]:
    """Normalize one raw JSONL line into a list of rich DGC-neutral events."""
    line = line.strip()
    if not line:
        return []
    try:
        obj = json.loads(line)
    except (ValueError, RecursionError):
        return []
    if not isinstance(obj, dict):
        return []
    if stream == "claude":
        return _events_claude(obj, state)
    if stream == "codex":
        return _events_codex(obj)
    if stream == "qwen":
        return _events_qwen(obj)
    if stream == "kimi":
        return _events_kimi(obj)
    if stream == "copilot":
        return _events_copilot(obj)
    return []


def edit_diff(name: str, args: dict) -> str | None:
    """Build a unified diff for an edit-shaped tool call so a delegated edit renders
    as a real diff (DGC's tool_result renders any `--- `/`+++ ` output as one)."""
    import difflib

    def diff_lines(value: object) -> list[str]:
        # ``difflib.unified_diff`` does not add a terminator to content lines.
        # Vendor Edit calls commonly send fragments without a trailing newline;
        # passing those through verbatim glues ``-old`` and ``+new`` together and
        # makes the TUI render one struck-through line.  Normalize only the
        # synthetic comparison input (never the actual vendor payload).
        return [line + "\n" for line in str(value).splitlines()]

    path = str(args.get("file_path") or args.get("path") or "file")
    if "old_string" in args and "new_string" in args:
        old = diff_lines(args["old_string"])
        new = diff_lines(args["new_string"])
    elif "content" in args and name.lower() in ("write", "writefile", "create_file", "create"):
        old, new = [], diff_lines(args["content"])
    else:
        return None
    text = "".join(difflib.unified_diff(old, new, fromfile=f"a/{path}", tofile=f"b/{path}"))
    return text or None


def preflight(engine: SubEngine) -> str:
    """Resolve the binary or raise a caller-friendly error. Returns the abs path."""
    binary = engine.resolve()
    if not binary:
        raise EngineNotInstalled(
            f"{engine.label} is not installed — install its CLI (`{engine.binary}`) first.")
    if not engine.logged_in() and not engine.auth_on_launch:
        raise EngineNotAuthenticated(
            f"{engine.label} is not signed in — run `{engine.login_cmd}` once, then retry.")
    return binary


def session_mode(mode: str, *, sandboxed: bool) -> str:
    """The mode a vendor session is kept under: with DGC's sandbox on it is another session, since Codex keeps the
    sandbox its thread was made with (turning the sandbox on must never resume a thread made without it)."""
    return f"{mode}+sandbox" if sandboxed else mode


def _sandbox_of(config) -> tuple[bool, bool]:
    """DGC's sandbox for a delegated CLI (9 Nov): on when Settings or the session's policy asks for it, whatever DGC's
    own backend; and whether it may reach the network."""
    from . import sandbox
    try:
        return bool(sandbox.requested(config)), bool(sandbox._network_allowed(config))
    except Exception:                         # noqa: BLE001 -- an unreadable policy: as configured
        return bool(config.get("sandbox", False)), bool(config.get("sandbox_network", False))


def run_cli_turn(config, agent, ui, engine: SubEngine, prompt: str) -> bool:
    """One Work turn on Claude Code or Codex, with its session's fallback (D14): when the CLI fails before it wrote or did
    anything (a usage limit, signed out, can't start), the turn runs on the fallback, DGC's own model, with the whole
    chat; a turn that already wrote or did something is never redone. Says what went wrong otherwise, as before."""
    from .reply_trace import failed_why
    try:
        result = delegate_turn(config, agent, ui, engine, prompt)
    except EngineError as exc:
        handed = _hand_over(config, agent, ui, engine, prompt, f"{engine.short_label} couldn't start: {failed_why(exc)}")
        if handed is not None:
            return handed
        ui.error(str(exc))
        return False
    if (not result.get("ok") and not result.get("timeout") and not result.get("cancelled") and not result.get("did")):
        said = str(result.get("error") or "") or f"exited with status {result.get('rc')}"
        handed = _hand_over(config, agent, ui, engine, prompt, f"{engine.short_label} didn't answer: {failed_why(said)}")
        if handed is not None:
            return handed
    if result.get("timeout"):
        ui.error("the delegated turn hit the time budget and was stopped")
    elif result.get("error") and result.get("persisted", True):
        ui.error(str(result["error"]))
    elif result.get("rc") not in (0, None):
        ui.error(f"{engine.short_label} exited with status {result['rc']}")
    if result.get("ok") and callable(getattr(agent, "cli_answered", None)):
        agent.cli_answered()
    return bool(result.get("ok"))


def _hand_over(config, agent, ui, engine: SubEngine, prompt: str, why: str):
    """The session's fallback takes this turn (D14): DGC's own model, or its other CLI (Claude Code for Codex, or the
    other way round; never the CLI that failed). None when it has none, or the turn was stopped."""
    cancelled = getattr(agent, "cancelled", None)
    if cancelled is not None and cancelled.is_set():
        return None
    other_key = str(config.get("fallback_engine") or "").strip()
    if other_key:
        other = get_engine(other_key)
        if other is None or other.key == engine.key:
            return None
        return _other_cli_answers(config, agent, ui, other, prompt, why)
    fallback = str(config.get("fallback_model") or "").strip()
    if not fallback:
        return None
    return agent.run_turn(prompt, reset_cancel=False, fallback_turn={"model": fallback, "why": why})


def _other_cli_answers(config, agent, ui, other: SubEngine, prompt: str, why: str) -> bool:
    """Its other CLI, this chat's fallback, takes the turn (D14): a session of its own, told the whole chat (the prompt
    once), on its own default model; its answer is kept as the fallback's, so the chat's CLI, back, is told."""
    from .reply_trace import failed_why
    label = other.short_label
    agent.cli_fallback_takes_over(label, why)
    try:
        result = delegate_turn(config, agent, ui, other, prompt, cont=False, model="", effort="",
                               preamble=agent.whole_chat(), as_fallback=label)
    except EngineError as exc:
        agent.end_fallback_outage()
        ui.error(f"{why}, and its fallback {label} couldn't start: {exc}")
        return False
    if result.get("ok"):
        return True
    if result.get("cancelled"):
        return False
    said = ("hit the time budget" if result.get("timeout") else
            str(result.get("error") or "") or f"exited with status {result.get('rc')}")
    agent.end_fallback_outage()
    ui.error(f"{why}, and its fallback {label} didn't either: {failed_why(said)}")
    return False


def answer_as_fallback(config, agent, ui, engine: SubEngine, prompt: str, *, cancel=None) -> dict:
    """Claude Code or Codex answering one turn as the fallback of a chat on DGC's own model (D14), inside the turn that
    model began (Agent._cli_fallback_answers): a session of its own, never this chat's, on its default model, its
    events shown as any CLI turn's. ``prompt`` holds the whole chat. Returns run_turn's result with ``did`` and
    ``steps``; raises EngineError when it isn't installed or signed in."""
    from .ultra import delegated_prompt
    mode = str(config.data.get("mode", "default"))
    budget = int(config.get("turn_budget_s") or 0) or 1800
    relay = _Relay(agent, ui, engine, "")
    try:
        sandboxed, network = _sandbox_of(config)
        result = run_turn(engine, delegated_prompt(config, prompt, mode), config.project_root, cont=False, session_id="",
                          mode=mode, timeout=budget, on_event=relay.on_event,
                          cancel=cancel if cancel is not None else agent.cancelled.is_set, model="", effort="",
                          redact_secrets=agent._secret_values(), sandboxed=sandboxed, network=network)
    finally:
        relay.finish()
    result["did"], result["steps"] = relay.did["any"], list(relay.steps)
    return result


class _Relay:
    """How a CLI's events reach the screen, as a native turn's do: tool cards with prebuilt edit diffs, reasoning,
    status, the terminal ``result`` shown once when no text streamed. Shared by a CLI turn (delegate_turn) and a CLI
    answering as another model's fallback (answer_as_fallback). D14: ``did`` says whether it wrote or did anything (a
    turn that did is never redone on a fallback), ``steps`` the steps it took with its own tools, which DGC keeps with
    its answer so DGC's own models read them too."""

    def __init__(self, agent, ui, engine: SubEngine, model: str):
        from .reasoning import ReasoningOrigin, ReasoningTracker, resolve_source
        self.agent, self.ui, self.engine = agent, ui, engine
        self.names: dict[str, str] = {}
        self.diffs: dict[str, str] = {}
        self.shown = {"text": False}
        self.did = {"any": False}
        self.steps: list[str] = []
        self.step_at: dict[str, int] = {}
        self.held_space: list[str] = []
        self.ended = False                 # its stream was ended where the turn's round closes

        def next_reasoning_seq() -> int:
            agent._reasoning_seq = int(getattr(agent, "_reasoning_seq", 0) or 0) + 1
            return agent._reasoning_seq

        # A subscription engine cannot report the endpoint it really talks to, so every block it
        # streams is ``unknown``. run_turn already redacts its thinking stream; the tracker only owns
        # block identity, timing and the one thinking_end per block (v14 requires both).
        self.reasoning = ReasoningTracker(ui, seq=next_reasoning_seq, inline_enabled=False)
        self.engine_origin = ReasoningOrigin(**{**resolve_source(
            api_mode="", channel="subscription", base_url="", model=str(model or ""))._asdict(),
            "part": f"subscription:{engine.key}"})

    def on_event(self, event: dict) -> None:
        kind = event.get("kind")
        if kind in ("tool_call", "tool_result") or (kind in ("text", "result") and str(event.get("text") or "").strip()):
            self.did["any"] = True
        if kind == "tool_call" and len(self.steps) < 60:
            from .reply_trace import summary_of
            args = event.get("args") if isinstance(event.get("args"), dict) else {}
            self.step_at[str(event.get("id") or "")] = len(self.steps)
            self.steps.append(f"{str(event.get('name') or 'tool')[:60]}: {summary_of(str(event.get('name') or ''), args)}".rstrip(": "))
        elif kind == "tool_result" and event.get("error") and str(event.get("id") or "") in self.step_at:
            self.steps[self.step_at[str(event.get("id"))]] += " (failed)"
        if kind in ("text", "thinking", "tool_call", "tool_result"):
            progressed = getattr(self.agent, "_engine_progress", None)   # reconnecting: a retry is over
            if callable(progressed):
                progressed()
        if kind in ("tool_call", "tool_result") or (
                kind in ("text", "result") and str(event.get("text") or "").strip()):
            self.reasoning.finish(round_called_tools=None)     # the open block ends at this boundary
        if kind == "text" and event.get("text"):
            value = str(event["text"])
            if not value.strip() and self.reasoning.open:
                # Whitespace inside an open block is not prose: sent now, a frontend would end the
                # block early. It joins the next text instead.
                self.held_space.append(value)
                return
            self.shown["text"] = True
            self.ui.on_text("".join(self.held_space) + value)
            self.held_space.clear()
        elif kind == "thinking" and event.get("text"):
            self.reasoning.thinking(str(event["text"]), self.engine_origin)
        elif kind == "tool_call":
            name = str(event.get("name") or "tool")
            call_id = str(event.get("id") or "") or None
            args = event.get("args") if isinstance(event.get("args"), dict) else {}
            from .subscription_bridge import is_bridge_tool
            if is_bridge_tool(name):
                # A call on DGC's plugins: Work's own handler draws its row (and asks, by DGC's rules).
                if call_id:
                    self.names[call_id] = name
                return
            if call_id:
                self.names[call_id] = name
                diff = edit_diff(name, args)
                if diff:
                    self.diffs[call_id] = diff
            self.ui.tool_call(name, args, call_id)
        elif kind == "tool_result":
            call_id = str(event.get("id") or "") or None
            from .subscription_bridge import is_bridge_tool
            if is_bridge_tool(self.names.get(call_id or "", "")):
                return
            output = self.diffs.get(call_id or "") or str(event.get("output") or "")
            if event.get("error"):
                output = "error: " + str(event.get("output") or "tool failed")
            self.ui.tool_result(self.names.get(call_id or "", ""), output, call_id)
        elif kind == "status" and event.get("text"):
            self.ui.info(str(event["text"]))
        elif kind == "retry":
            relay = getattr(self.agent, "_engine_retry", None)           # reconnecting
            if callable(relay):
                relay(event, self.engine)
        elif kind == "result" and not self.shown["text"] and str(event.get("text") or "").strip():
            self.shown["text"] = True
            self.ui.on_text("".join(self.held_space) + str(event["text"]))
            self.held_space.clear()

    def finish(self) -> None:
        self.reasoning.finish(round_called_tools=None)
        if self.held_space:
            self.ui.on_text("".join(self.held_space))
            self.held_space.clear()


def delegate_turn(config, agent, ui, engine: SubEngine, prompt: str, *, cancel=None,
                  model: str | None = None, effort: str | None = None,
                  cont: bool | None = None, preamble: str = "", as_fallback: str = "") -> dict:
    """One delegated turn through DGC's session boundary, rendered through ``ui`` like a native turn.

    Every front-end shares this — the full-screen app, the classic inline REPL, the editor bridge
    and ``dgc -p`` — so the event mapping (tool cards with prebuilt edit diffs, reasoning, status,
    the terminal ``result`` shown once when no text streamed), the exact-resume bookkeeping, goal
    requests and redaction cannot drift between them. ``model``/``effort`` default to the
    configured subscription route. ``cont=False`` starts the first step from a fresh vendor session
    (``dgc -p`` without --continue) and still resumes exactly for the steps that follow. The caller
    reports the outcome; this returns the normalized result and raises ``EngineError`` only when
    the engine is missing or signed out.

    ``as_fallback`` (D14): this CLI answers as the fallback of the chat's other CLI (its label is kept with the answer,
    so the other, back, is told what it missed). It runs in a session of its own, never remembered as this chat's, and
    reads ``preamble`` (the whole chat) before its prompt.
    """
    from .ultra import delegated_effort, delegated_prompt
    mode = str(config.data.get("mode", "default"))
    if model is None:
        model = str(config.get("subscription_model", "") or "").strip()
    if effort is None:
        effort = str(config.get("subscription_effort", "") or "").strip()
    effort = delegated_effort(config, engine.key, effort, engine.supports_effort())
    budget = int(config.get("turn_budget_s") or 0) or 1800
    if cancel is None:
        cancel = agent.cancelled.is_set
    relay = _Relay(agent, ui, engine, model)
    did, steps, shown, on_event = relay.did, relay.steps, relay.shown, relay.on_event
    fresh = {"first": cont is False}
    sandboxed, network = _sandbox_of(config)
    kept_mode = session_mode(mode, sandboxed=sandboxed)
    own = {"session": ""}                  # as_fallback: its own run's session, for a goal's later steps

    def delegate(safe_prompt: str) -> dict:
        if as_fallback:
            session_id = own["session"]
        else:
            session_id = "" if fresh["first"] else agent.subscription_session_id(
                engine.key, kept_mode, model, effort)
        fresh["first"] = False
        shown["text"] = False
        began = len(steps)
        start = getattr(ui, "trace_model_start", None)
        if callable(start):
            start()                        # this step's round (the first is open already; a fallback's is its own)
        relay.ended = False
        if as_fallback:
            missed = "" if session_id else preamble
        else:
            # D14: back after its fallback answered: first what it missed (on its own session), or the whole chat (when
            # its session is gone, it knows nothing of this chat).
            catch_up = getattr(agent, "cli_catch_up", None)
            missed = catch_up(resumed=bool(session_id)) if callable(catch_up) else ""
        # pips-23: DGC's plugins reach it through the tool bridge Pips use; each call is Work's own, by DGC's rules.
        from .subscription_bridge import Bridge
        with Bridge(agent, engine.key) as bridge:
            result = run_turn(engine, delegated_prompt(config, (missed + safe_prompt) if missed else safe_prompt, mode),
                              config.project_root, cont=bool(session_id), session_id=session_id, mode=mode, timeout=budget,
                              on_event=on_event, cancel=cancel, model=model, effort=effort,
                              goal_request=agent._active_goal_request, env=bridge.env or None,
                              redact_secrets=agent._secret_values(), sandboxed=sandboxed, network=network,
                              extra_argv=bridge.argv)
        if result.get("session_id") and not result.get("cancelled") and not result.get("timeout"):
            if as_fallback:
                own["session"] = result["session_id"]
            else:
                agent.remember_subscription_session(
                    engine.key, result["session_id"], kept_mode, model, effort)
        if missed and not as_fallback and result.get("ok") and callable(getattr(agent, "cli_caught_up", None)):
            agent.cli_caught_up()
        if steps[began:]:
            result["_dgc_cli_steps"] = "\n".join(steps[began:])
        if as_fallback:
            result["_dgc_fallback"] = as_fallback
        if isinstance(result.get("usage"), dict):
            trace_tokens(ui, result["usage"])
        relay.finish()
        ui.end_stream()                    # its round ends here, so the turn's Trace is whole when the turn is saved
        relay.ended = True
        return result

    try:
        outcome = agent.run_external_turn(prompt, delegate, reset_cancel=False)
        if isinstance(outcome, dict):
            outcome["did"] = did["any"]
            for kept in ("_dgc_cli_steps", "_dgc_fallback"):     # kept with its answer; not the caller's to show
                outcome.pop(kept, None)
        return outcome
    finally:
        try:
            relay.finish()
        finally:
            if not relay.ended:
                ui.end_stream()


def trace_tokens(ui, usage) -> None:
    """A CLI's measured tokens for its round in the turn's Trace."""
    from .llm import normalize_usage
    hook = getattr(ui, "trace_usage", None)
    if not callable(hook):
        return
    counted = normalize_usage(usage)
    tokens = int(counted.get("input_tokens", 0) or 0) + int(counted.get("output_tokens", 0) or 0)
    if tokens > 0:
        hook(tokens)


def run_turn(engine: SubEngine, prompt: str, workdir, *, cont: bool = False,
             timeout: int = 1800, on_event: Callable[[dict], None] | None = None,
             env: dict | None = None, cancel: Callable[[], bool] | None = None,
             session_id: str = "", mode: str = "default",
             model: str = "", effort: str = "", goal_request: dict | None = None,
             redact_secrets: tuple[str, ...] = (), sandboxed: bool = False, network: bool = False,
             extra_argv: tuple | list = ()) -> dict:
    """Delegate one turn to the engine's official CLI in ``workdir``, streaming
    normalized events to ``on_event``. Returns {rc, text, timeout, cancelled, events}.
    Raises only for a missing binary / not-authenticated engine (via preflight); a
    nonzero exit is reported in ``rc``, never raised. A poller kills the whole process
    group on timeout OR when ``cancel()`` becomes true (Esc/Ctrl-C), so no orphan
    survives a hung or interrupted CLI."""
    import os
    import signal
    import subprocess
    import threading
    import time
    from .goals import Progress, ReportFilter, delegated_instruction, extract_report
    from .llm import normalize_usage
    from .redaction import StreamingRedactor, redact_text, redact_value
    from .sandbox import AGENT_SHELL, with_own_dgc   # the engine's own shell is the model's, like DGC's

    binary = preflight(engine)
    if goal_request is not None:
        prompt = delegated_instruction(prompt, goal_request)
    argv = engine.build_argv(binary, prompt, cont=cont, session_id=session_id,
                             mode=mode, model=model, effort=effort, sandboxed=sandboxed, network=network,
                             extra=extra_argv)
    started = time.monotonic()
    if cancel is not None and cancel():
        return {"rc": None, "text": "", "timeout": False, "cancelled": True,
                "events": 0, "seconds": 0.0, "session_id": "", "error": "", "ok": False}
    try:
        # Prompts are already passed through the engine's argv. The vendor must never inherit
        # the editor's live NDJSON input pipe or the terminal REPL: some CLIs read it until EOF,
        # hanging before generation and potentially consuming DGC control/decision frames.
        proc = subprocess.Popen(
            argv, cwd=str(workdir), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=False, bufsize=0, env=with_own_dgc({**os.environ, **(env or {}), AGENT_SHELL: "1"}), start_new_session=True)
    except (OSError, ValueError) as exc:
        raise EngineLaunchError(
            f"could not start {engine.short_label}: {type(exc).__name__}: {exc}") from exc

    state = {"stopped": None}  # None | timeout | cancelled | callback
    stop = threading.Event()
    kill_lock = threading.Lock()
    process_group = proc.pid

    def _group_alive() -> bool:
        try:
            os.killpg(process_group, 0)
            return True
        except (ProcessLookupError, PermissionError):
            return False

    def _kill() -> None:
        """Terminate the complete vendor process tree, then escalate after a short grace."""
        if not kill_lock.acquire(blocking=False):
            return
        try:
            try:
                os.killpg(process_group, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                return
            grace = time.monotonic() + 0.75
            while time.monotonic() < grace and _group_alive():
                time.sleep(0.05)
            if _group_alive():
                try:
                    os.killpg(process_group, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        finally:
            kill_lock.release()

    def _poll() -> None:
        while not stop.wait(0.1):
            # A descendant can retain stdout after the group leader exits. Keep polling until the
            # reader closes so timeout/cancel can still reap the complete process group.
            if timeout and time.monotonic() - started > timeout:
                state["stopped"] = "timeout"
                _kill()
                return
            if cancel is not None and cancel():
                state["stopped"] = "cancelled"
                _kill()
                return

    poller = threading.Thread(target=_poll, daemon=True)
    poller.start()

    final, text_parts, n, vendor_session = "", [], 0, ""
    usage = None
    text_length, last_tool_boundary = 0, 0
    streamed_chars = 0
    progress = Progress()
    tool_calls: dict[str, tuple[str, dict, int]] = {}
    pending_tool_chars = 0
    report_filter = ReportFilter(goal_request) if goal_request is not None else None
    text_redactor, thinking_redactor = StreamingRedactor(redact_secrets), StreamingRedactor(redact_secrets)
    last_stream_kind = ""
    errors: list[str] = []
    diagnostics: list[str] = []
    callback_error: Exception | None = None

    def deliver(event: dict) -> None:
        nonlocal last_stream_kind
        if not on_event:
            return
        kind = event.get("kind")
        # Flush at channel boundaries so a held credential prefix never moves past a tool card.
        if last_stream_kind and last_stream_kind != kind:
            redactor = text_redactor if last_stream_kind == "text" else thinking_redactor
            pending = redactor.flush()
            if pending:
                if last_stream_kind == "text" and report_filter:
                    pending = report_filter.feed(pending)
                if pending:
                    on_event({"kind": last_stream_kind, "text": pending})
        last_stream_kind = kind if kind in ("text", "thinking") else ""
        if kind == "_flush":
            return
        clean = redact_value(event, redact_secrets)
        if kind in ("text", "thinking"):
            redactor = text_redactor if kind == "text" else thinking_redactor
            clean["text"] = redactor.feed(event.get("text", ""))
            if kind == "text" and report_filter:
                clean["text"] = report_filter.feed(clean["text"])
            if not clean["text"]:
                return
        elif kind == "result" and goal_request:
            clean["text"], _ = extract_report(str(clean.get("text") or ""), goal_request)
        on_event(clean)

    def _diagnostic(line: str) -> None:
        clean = "".join(ch for ch in line.strip() if ch == "\t" or ord(ch) >= 32)
        if clean and len(diagnostics) < 4:
            diagnostics.append(clean[:500])

    try:
        pieces: dict = {}                   # which messages came in pieces (parse_stream_events)
        if engine.stream == "claude":
            pieces["asked_model"] = model   # so its session start records what that name ran as
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.readline(_MAX_STREAM_LINE_BYTES + 1)
            if not raw:
                break
            if len(raw) > _MAX_STREAM_LINE_BYTES:
                while raw and not raw.endswith(b"\n"):
                    raw = proc.stdout.readline(_MAX_STREAM_LINE_BYTES + 1)
                _diagnostic("vendor emitted an oversized output line; it was discarded")
                continue
            line = raw.decode("utf-8", errors="replace")
            events = parse_stream_events(engine.stream, line, pieces)
            if not events:
                try:
                    is_json = isinstance(json.loads(line), (dict, list))
                except (ValueError, RecursionError):
                    is_json = False
                if not is_json:
                    _diagnostic(line)
            for ev in events:
                if not _shown_kind(ev["kind"]):
                    _keep_limits(ev)            # (the usage meter's numbers: kept, never shown)
                    continue
                n += 1
                if ev["kind"] in ("text", "thinking", "result"):
                    streamed_chars += len(str(ev.get("text") or ""))
                    if streamed_chars > _MAX_TURN_TEXT_CHARS:
                        errors.append("delegated output exceeded the per-turn text limit")
                        state["stopped"] = "output_limit"
                        _kill()
                        break
                if ev["kind"] == "result" and ev.get("text"):
                    final = ev["text"]
                    # Some engines stream commentary but expose the actual answer only in their
                    # terminal envelope. Deliver that answer once through the normal text path.
                    if text_parts and not "".join(text_parts).rstrip().endswith(final.rstrip()):
                        addition = "\n\n" + final
                        text_parts.append(addition)
                        text_length += len(addition)
                        try:
                            deliver({"kind": "text", "text": addition})
                        except Exception as exc:
                            callback_error = exc
                            state["stopped"] = "callback"
                            _kill()
                            break
                elif ev["kind"] == "text" and ev.get("text"):
                    if (not ev.get("delta") and text_parts and not str(text_parts[-1]).endswith(("\n", " "))
                            and not str(ev["text"]).startswith(("\n", " "))):
                        text_parts.append("\n\n")
                        text_length += 2
                        ev = {**ev, "text": "\n\n" + ev["text"]}
                        text_parts.append(ev["text"][2:])
                        text_length += len(ev["text"]) - 2
                    else:
                        text_parts.append(ev["text"])
                        text_length += len(ev["text"])
                elif ev["kind"] == "session" and ev.get("id"):
                    vendor_session = ev["id"]
                elif ev["kind"] == "error" and ev.get("text"):
                    errors[:] = [*errors[-3:], str(ev["text"])[:_MAX_DIAGNOSTIC_CHARS]]
                elif ev["kind"] == "usage" and isinstance(ev.get("usage"), dict):
                    raw_usage = ev["usage"]
                    if any(isinstance(raw_usage.get(key), int) and not isinstance(raw_usage[key], bool)
                           and raw_usage[key] >= 0 for key in ("input_tokens", "prompt_tokens", "output_tokens", "completion_tokens")):
                        usage = normalize_usage(raw_usage)
                elif ev["kind"] == "tool_call":
                    last_tool_boundary = text_length
                    key = str(ev.get("id") or ev.get("name"))
                    size = len(json.dumps(ev.get("args") or {}, ensure_ascii=False))
                    prior_size = tool_calls.get(key, ("", {}, 0))[2]
                    if len(tool_calls) >= 256 or pending_tool_chars - prior_size + size > _MAX_PENDING_TOOL_CHARS:
                        errors.append("delegated output exceeded the pending tool limit")
                        state["stopped"] = "output_limit"
                        _kill()
                        break
                    pending_tool_chars += size - prior_size
                    tool_calls[key] = (str(ev.get("name") or "tool"), ev.get("args") or {}, size)
                elif ev["kind"] == "tool_result":
                    name, args, size = tool_calls.pop(str(ev.get("id") or ev.get("name")), ("tool", {}, 0))
                    pending_tool_chars -= size
                    progress.add(name, args, str(ev.get("output") or ""))
                if on_event:
                    try:
                        deliver(ev)
                    except Exception as exc:  # UI failure must not orphan the vendor process
                        callback_error = exc
                        state["stopped"] = "callback"
                        _kill()
                        break
            if callback_error is not None or state["stopped"] == "output_limit":
                break
    finally:
        stop.set()
        try:
            proc.stdout.close()
        except OSError:
            pass
        try:
            rc = proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _kill()
            try:
                rc = proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                rc = -signal.SIGKILL
        poller.join(timeout=2)
    if callback_error is not None:
        raise EngineError(
            f"delegated output renderer failed: {type(callback_error).__name__}: {callback_error}")
    if getattr(engine, "key", "") == "codex" and vendor_session:
        _keep_codex_limits(vendor_session, env)

    try:
        deliver({"kind": "_flush"})
        if report_filter and on_event:
            tail = report_filter.finish()
            if tail:
                on_event({"kind": "text", "text": tail})
    except Exception as exc:
        raise EngineError(f"delegated output renderer failed: {type(exc).__name__}: {exc}") from exc
    answer = "".join(str(part) for part in text_parts) or final
    goal_report = None
    if goal_request is not None:
        from .goals import marker
        report_position = answer.rfind(marker(goal_request))
        answer, goal_report = extract_report(answer, goal_request)
        if report_position < last_tool_boundary or tool_calls:
            goal_report = None
    error = errors[-1] if errors else ""
    if not error and rc != 0 and diagnostics:
        error = "\n".join(diagnostics)[:_MAX_DIAGNOSTIC_CHARS]
    if not error and not state["stopped"] and rc == 0 and not answer.strip():
        error = (f"{engine.short_label} exited successfully but produced no recognized assistant "
                 "message; its output schema may have changed")
    stopped = state["stopped"]
    ok = stopped is None and rc == 0 and not error and bool(answer.strip())
    return redact_value({"rc": None if stopped in ("timeout", "cancelled") else rc, "text": answer,
            "timeout": stopped == "timeout", "cancelled": stopped == "cancelled",
            "events": n, "seconds": round(time.monotonic() - started, 1),
            "session_id": vendor_session, "error": error, "ok": ok,
            "usage": usage, "progress_signature": progress.signature(),
            "goal_report": goal_report if ok else None}, redact_secrets)

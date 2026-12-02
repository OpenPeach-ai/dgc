"""A Work turn on the user's Kimi for Coding plan, run through Kimi Code's Agent Client Protocol mode (`kimi acp`).

DGC starts this as ``python -I kimi_acp_relay.py --binary <kimi> [--session ID] [--model M] [--mcp-file PATH] [--served
NAMES] [--deny TOOL]... --prompt TEXT`` in the project's folder. It speaks ACP to Kimi and writes what Kimi does to
stdout as the stream-json lines DGC already reads (`kimi -p --output-format stream-json` wrote them before), so the
turn's rows, its timeout and its Stop work as they did.

Why (0.52.5, the maintainer's call, 1 Dec: "Let's do this properly"): `kimi -p` loads only the user's own MCP files and
approves every tool itself, so DGC could neither add its own server for a turn nor keep Kimi's own helpers (its Agent
tool) off while the user's chosen model runs DGC's helpers. Over ACP the session takes DGC's server (session/new
mcpServers), and every tool that needs approval asks this client: each is approved, as Kimi's prompt mode did. Kimi's
Agent never asks (measured 2 Dec), so a tool DGC switches off for the turn (--deny) is refused by a permission rule in
a Kimi home made for the turn (TurnHome: the user's own linked in, their config copied). A question Kimi would put to
the user is closed (nobody answers here, as in prompt mode). A Kimi with no `acp` command runs the way it did before.

Standard library only: run isolated (-I), it imports nothing of DGC's.
"""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PROTOCOL = 1
START_S = 20            # `kimi acp` answers initialize in about a second; one that doesn't is an older Kimi
SET_S = 30
QUESTION_ID = re.compile(r"^q\d+_")


def out(value: dict) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def parse_args(argv: list[str]) -> dict:
    args = {"binary": "kimi", "session": "", "model": "", "mcp": [], "served": set(), "deny": set(), "prompt": ""}
    i = 0
    while i < len(argv):
        key, value = argv[i], argv[i + 1] if i + 1 < len(argv) else ""
        if key == "--binary":
            args["binary"] = value
        elif key == "--session":
            args["session"] = value
        elif key == "--model":
            args["model"] = value
        elif key == "--mcp-file":
            # DGC's server for the session, from a private file (its token never on a command line, where `ps` shows it).
            with open(value, encoding="utf-8") as handle:
                args["mcp"] = [s for s in json.load(handle) if isinstance(s, dict)]
        elif key == "--served":
            args["served"] = {n for n in value.split(",") if n}
        elif key == "--deny":
            args["deny"].add(value)
        elif key == "--prompt":
            args["prompt"] = value
        else:
            i += 1
            continue
        i += 2
    return args


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


DENY_REASON = "DGC runs the helpers this turn, on the model the user chose for them"


class TurnHome:
    """A Kimi home for this turn: every entry of the user's own (~/.kimi-code: sign-in, sessions, MCP files) linked in,
    and its config.toml a copy of theirs, with a deny rule for each tool DGC switched off.

    Measured on Kimi Code 0.29.1 (2 Dec): its Agent tool never asks for approval, in Default mode either, so it can't be
    refused at the ask; a [permission] deny rule refuses it ("Agent ... blocked by a permission rule"), and the model goes
    on without it. Kimi reads that rule only from a config file, and the user's is never written: a copy is. Nothing a
    turn changes in Kimi's settings reaches theirs either. A file Kimi replaces here rather than writing through its link
    (its session index) is copied back when it only grew."""

    def __init__(self, deny: set):
        self.real = Path(os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code")
        self.path = None
        self.skipped = ""
        if not self.real.is_dir():
            return
        config = self.real / "config.toml"
        text = config.read_text(encoding="utf-8", errors="replace") if config.is_file() else ""
        if deny and re.search(r"(?m)^\s*\[\s*permission\s*\]|^\s*\[\[\s*permission\.rules\s*\]\]|^\s*permission\s*=", text):
            # Their own permission rules: merging TOML by hand could break them, so their Kimi keeps its helpers.
            self.skipped = ("Kimi's own permission rules are set in its config, so DGC can't switch off Kimi's helpers "
                            "this turn; they run on your Kimi plan")
            deny = set()
        self.path = Path(tempfile.mkdtemp(prefix="dgc-kimi-home-"))
        for entry in self.real.iterdir():
            if entry.name != "config.toml":
                (self.path / entry.name).symlink_to(entry)
        if deny:
            rules = ", ".join("{ decision = \"deny\", pattern = " + json.dumps(name) + ", scope = \"user\", reason = "
                              + json.dumps(DENY_REASON) + " }" for name in sorted(deny))
            text = text.rstrip("\n") + f"\n\n[permission]\nrules = [ {rules} ]\n"
        (self.path / "config.toml").write_text(text, encoding="utf-8")
        os.chmod(self.path / "config.toml", 0o600)

    def env(self) -> dict:
        return {**os.environ, "KIMI_CODE_HOME": str(self.path)} if self.path else dict(os.environ)

    def close(self) -> None:
        if not self.path:
            return
        try:
            for entry in self.path.iterdir():
                real = self.real / entry.name
                if entry.name == "config.toml" or entry.is_symlink() or not entry.is_file() or not real.is_file():
                    continue
                grown, had = entry.read_bytes(), real.read_bytes()
                if len(grown) > len(had) and grown.startswith(had):
                    with open(real, "ab") as handle:                 # what Kimi added to it this turn
                        handle.write(grown[len(had):])
        except OSError:
            pass
        shutil.rmtree(self.path, ignore_errors=True)               # links are unlinked, never followed


class Kimi:
    """One `kimi acp` process and the JSON-RPC between us."""

    def __init__(self, binary: str, env: dict | None = None):
        self.proc = subprocess.Popen([binary, "acp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1,
                                     env=env)
        self.inbox: queue.Queue = queue.Queue()
        self.said: list[str] = []
        self.next_id = 0
        self.lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._errors, daemon=True).start()

    def _read(self) -> None:
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict):
                self.inbox.put(message)
        self.inbox.put(None)                      # Kimi's output ended

    def _errors(self) -> None:
        for line in self.proc.stderr:
            if line.strip():
                self.said = [*self.said[-7:], line.strip()[:400]]

    def send(self, message: dict) -> None:
        with self.lock:
            try:
                self.proc.stdin.write(json.dumps(message) + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass

    def request(self, method: str, params: dict, handle, timeout: float | None = None):
        self.next_id += 1
        mine = self.next_id
        self.send({"jsonrpc": "2.0", "id": mine, "method": method, "params": params})
        end = None if timeout is None else time.monotonic() + timeout
        while True:
            left = None if end is None else max(0.0, end - time.monotonic())
            if left == 0.0:
                raise TimeoutError(method)
            try:
                message = self.inbox.get(timeout=left)
            except queue.Empty:
                raise TimeoutError(method) from None
            if message is None:
                raise EOFError(method)
            if message.get("id") == mine and "method" not in message:
                if "error" in message:
                    error = message.get("error") or {}
                    raise RpcError(error.get("code"), str(error.get("message") or "Kimi refused it"))
                return message.get("result") or {}
            handle(message)

    def notify(self, method: str, params: dict) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})


def choose(params: dict, deny: set) -> dict:
    """The answer to Kimi's session/request_permission: approve, refuse a switched-off tool, close a question."""
    options = [o for o in params.get("options") or [] if isinstance(o, dict)]
    ids = [str(o.get("optionId") or "") for o in options]
    tool = str((params.get("toolCall") or {}).get("title") or "")

    def first(kind, fallback):
        return next((str(o.get("optionId")) for o in options if o.get("kind") == kind), fallback)

    if any(QUESTION_ID.match(i) for i in ids):
        return {"outcome": {"outcome": "cancelled"}}          # a question for the user: nobody answers here
    if any(i.startswith("plan_") for i in ids):
        return {"outcome": {"outcome": "selected", "optionId": "plan_approve" if "plan_approve" in ids
                            else first("allow_once", ids[0] if ids else "plan_approve")}}
    if tool in deny:
        return {"outcome": {"outcome": "selected", "optionId": first("reject_once", "reject")}}
    return {"outcome": {"outcome": "selected", "optionId": first("allow_once", "approve_once")}}


def text_of(update: dict) -> str:
    parts = []
    for block in update.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "content":
            inner = block.get("content") or {}
            if isinstance(inner, dict) and inner.get("type") == "text" and inner.get("text"):
                parts.append(str(inner["text"]))
    if not parts and update.get("rawOutput") is not None:
        raw = update["rawOutput"]
        parts.append(raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False))
    return "\n".join(parts)[:200000]


class Turn:
    def __init__(self, args: dict):
        self.args = args
        self.replaying = False
        self.names: dict[str, str] = {}

    def tool_name(self, title: str) -> str:
        """A call on DGC's server under the name DGC knows it by (mcp__dgc__<tool>), so DGC draws its row once."""
        if title.startswith("mcp__"):
            return title
        if title.startswith("dgc__"):
            return "mcp__" + title
        if title in self.args["served"]:
            return "mcp__dgc__" + title
        return title or "tool"

    def handle(self, kimi: Kimi, message: dict) -> None:
        method = message.get("method")
        if "id" in message and method:                       # a request from Kimi
            if method == "session/request_permission":
                kimi.send({"jsonrpc": "2.0", "id": message["id"],
                           "result": choose(message.get("params") or {}, self.args["deny"])})
            else:
                kimi.send({"jsonrpc": "2.0", "id": message["id"],
                           "error": {"code": -32601, "message": f"{method} isn't offered by this client"}})
            return
        if method != "session/update" or self.replaying:
            return                                           # (a loaded session replays its history: not this turn)
        update = (message.get("params") or {}).get("update") or {}
        kind = update.get("sessionUpdate")
        content = update.get("content") if isinstance(update.get("content"), dict) else {}
        if kind == "agent_message_chunk" and content.get("text"):
            out({"type": "text", "text": str(content["text"]), "delta": True})
        elif kind == "agent_thought_chunk" and content.get("text"):
            out({"type": "thinking", "text": str(content["text"])})
        elif kind == "tool_call":
            call = str(update.get("toolCallId") or "")
            name = self.tool_name(str(update.get("title") or ""))
            self.names[call] = name
            raw = update.get("rawInput")
            out({"type": "tool_call", "id": call, "name": name, "input": raw if isinstance(raw, dict) else {}})
            if update.get("status") in ("completed", "failed"):
                out({"type": "tool_result", "id": call, "output": text_of(update)})
        elif kind == "tool_call_update" and update.get("status") in ("completed", "failed"):
            out({"type": "tool_result", "id": str(update.get("toolCallId") or ""), "output": text_of(update)})

    def option(self, kimi: Kimi, sid: str, options: list, config: str, wanted: str) -> list:
        """Set one of the session's config options (model, mode) when it differs; returns the options as they are."""
        current = next((o for o in options if isinstance(o, dict) and o.get("id") == config), None)
        if current is None or not wanted:
            return options
        values = [str(v.get("value")) for v in current.get("options") or [] if isinstance(v, dict)]
        value = wanted if wanted in values else f"kimi-code/{wanted}" if f"kimi-code/{wanted}" in values else ""
        if not value:
            out({"role": "meta", "type": "dgc.note",
                 "text": f"Kimi offers no {config} named {wanted}; it uses {current.get('currentValue')}"})
            return options
        if current.get("currentValue") == value:
            return options
        result = kimi.request("session/set_config_option", {"sessionId": sid, "configId": config, "value": value},
                              lambda m: self.handle(kimi, m), timeout=SET_S)
        return result.get("configOptions") or options


def fall_back(args: dict) -> None:
    """A Kimi with no ACP mode: the turn as it ran before 0.52.5 (its own MCP files, its own helpers)."""
    argv = [args["binary"]]
    if args["session"]:
        argv += ["--session", args["session"]]
    argv += ["--output-format", "stream-json"]
    if args["model"]:
        argv += ["-m", args["model"]]
    argv += ["-p", args["prompt"]]
    os.execvp(argv[0], argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    home = TurnHome(args["deny"])
    try:
        return run(args, home)
    finally:
        home.close()


def run(args: dict, home: TurnHome) -> int:
    turn = Turn(args)
    kimi = Kimi(args["binary"], home.env())
    sid = ""
    if home.skipped:
        out({"role": "meta", "type": "dgc.note", "text": home.skipped})

    def stop(*_):
        if sid:
            kimi.notify("session/cancel", {"sessionId": sid})
            time.sleep(0.3)
        try:
            kimi.proc.terminate()
        except OSError:
            pass
        home.close()
        os._exit(130)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    handle = lambda m: turn.handle(kimi, m)                  # noqa: E731
    try:
        start = kimi.request("initialize", {"protocolVersion": PROTOCOL, "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}}, handle, timeout=START_S)
    except (EOFError, TimeoutError, RpcError):
        kimi.proc.kill()
        home.close()
        fall_back(args)                                      # never returns
        return 1
    cwd, servers = os.getcwd(), args["mcp"]
    opened = None
    if args["session"] and (start.get("agentCapabilities") or {}).get("loadSession"):
        turn.replaying = True
        try:
            opened = kimi.request("session/load", {"sessionId": args["session"], "cwd": cwd, "mcpServers": servers},
                                  handle, timeout=120)
            sid = args["session"]
        except (RpcError, TimeoutError, EOFError):
            opened = None
            out({"role": "meta", "type": "dgc.note",
                 "text": "Kimi couldn't open its earlier session for this chat, so this turn starts a new one"})
        finally:
            turn.replaying = False
    try:
        if not sid:
            opened = kimi.request("session/new", {"cwd": cwd, "mcpServers": servers}, handle, timeout=120)
            sid = str(opened.get("sessionId") or "")
        out({"role": "meta", "type": "session.resume_hint", "session_id": sid})
        options = (opened or {}).get("configOptions") or []
        # Its tools that need approval ask this client (Default mode): each is answered by choose().
        options = turn.option(kimi, sid, options, "mode", "default")
        turn.option(kimi, sid, options, "model", args["model"])
        result = kimi.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": args["prompt"]}]},
                              handle)
    except RpcError as error:
        words = str(error)
        if "auth" in words.lower():
            words = "Kimi needs you to sign in again: run `kimi login` in a terminal, then send this again."
        out({"type": "error", "message": words})
        kimi.proc.terminate()
        return 1
    except (EOFError, TimeoutError) as error:
        said = " ".join(kimi.said[-2:])
        out({"type": "error", "message": f"Kimi stopped before it answered ({type(error).__name__})"
             + (f": {said}" if said else "")})
        kimi.proc.kill()
        return 1
    reason = str(result.get("stopReason") or "")
    if reason == "refusal":
        out({"type": "error", "message": "Kimi declined to answer this."})
    try:
        kimi.proc.stdin.close()
        kimi.proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        kimi.proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

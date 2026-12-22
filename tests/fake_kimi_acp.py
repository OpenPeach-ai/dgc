"""A stand-in for the user's Kimi Code in tests of Kimi turns over its ACP mode (dgc/kimi_acp_relay.py).

Installed as ``kimi`` in a temporary PATH. ``kimi acp`` speaks the Agent Client Protocol as Kimi Code 0.29 does (the
shapes checked against the real one on 1 Dec: initialize, session/new with configOptions model/thinking/mode,
session/load replaying its history first, session/set_config_option, session/prompt, session/update and
session/request_permission with the options approve_once / approve_always / reject). It starts the MCP servers the
session is given (DGC's relay) and talks MCP to them. ``kimi -p ...`` is its prompt mode (for the fallback), and with a
file ``no-acp`` beside it ``kimi acp`` is an unknown command, as on an older Kimi.

What it does comes from ``script.json`` beside it: {"say": t} | {"think": t} | {"call": tool, "args": {...}} (a tool on
DGC's server, asked for first, then called) | {"own": "Agent"} (its own helper: asked for; run only if approved) |
{"question": t} (put to the user through the permission ask) | {"fail": message} | {"auth": true}. It writes what it saw
to ``seen.json``.
"""
import json
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(sys.argv[0]).resolve().parent
argv = sys.argv[1:]
script = json.loads((HERE / "script.json").read_text()) if (HERE / "script.json").exists() else []
seen_path = HERE / "seen.json"
seen = json.loads(seen_path.read_text()) if seen_path.exists() else {"runs": []}
run = {"argv": argv, "asks": [], "answers": [], "config": [], "tools": [], "mcp": [], "prompt": ""}
seen["runs"].append(run)


def keep():
    seen_path.write_text(json.dumps(seen))


def out(value):
    sys.stdout.write(json.dumps(value) + "\n")
    sys.stdout.flush()


if argv[:1] != ["acp"]:                     # prompt mode, as before ACP
    run["mode"] = "prompt"
    run["prompt"] = argv[argv.index("-p") + 1] if "-p" in argv else ""
    keep()
    out({"role": "assistant", "content": "answered in prompt mode"})
    sys.exit(0)
if (HERE / "no-acp").exists():
    sys.stderr.write("error: unknown command 'acp'\n")
    sys.exit(1)
run["mode"] = "acp"
import os as _os
_home = _os.environ.get("KIMI_CODE_HOME", "")
run["kimi_home"] = _home
if _home:
    _h = Path(_home)
    run["kimi_config"] = (_h / "config.toml").read_text() if (_h / "config.toml").exists() else ""
    run["linked"] = sorted(e.name for e in _h.iterdir() if e.is_symlink())
KNOWN = {"session_known"}
CONFIG = [{"type": "select", "id": "model", "currentValue": "kimi-code/k3",
           "options": [{"value": "kimi-code/kimi-for-coding"}, {"value": "kimi-code/k3"}]},
          {"type": "select", "id": "mode", "currentValue": "yolo",
           "options": [{"value": "default"}, {"value": "plan"}, {"value": "auto"}, {"value": "yolo"}]}]
pending = {}
relay = None
ident = [0]
lock = threading.Lock()


def send(message):
    with lock:
        out(message)


def ask(params, number):
    """A request to the client; its answer comes back on stdin (read below)."""
    key = f"k{number}"
    pending[key] = None
    send({"jsonrpc": "2.0", "id": key, "method": "session/request_permission", "params": params})
    while pending[key] is None:
        line = sys.stdin.readline()
        if not line:
            sys.exit(0)
        message = json.loads(line)
        if message.get("id") in pending and "method" not in message:
            pending[message["id"]] = message.get("result") or {"error": message.get("error")}
    return pending[key]


def mcp(method, params=None):
    ident[0] += 1
    relay.stdin.write((json.dumps({"jsonrpc": "2.0", "id": ident[0], "method": method, "params": params or {}}) + "\n").encode())
    relay.stdin.flush()
    return json.loads(relay.stdout.readline()).get("result")


def start_servers(servers):
    global relay
    run["mcp"] = [s.get("name") for s in servers]
    dgc = next((s for s in servers if s.get("name") == "dgc"), None)
    if dgc:
        env = {e["name"]: e["value"] for e in dgc.get("env", [])}
        import os
        env["PATH"] = os.environ.get("PATH", "")
        relay = subprocess.Popen([dgc["command"], *dgc["args"]], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        mcp("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "kimi", "version": "0"}})
        relay.stdin.write((json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n").encode())
        relay.stdin.flush()
        run["tools"] = [t["name"] for t in mcp("tools/list")["tools"]]
        run["env"] = sorted(__import__("os").environ)


def update(sid, body):
    send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": sid, "update": body}})


def prompt(sid, request_id):
    for number, step in enumerate(script, 1):
        call = f"call_{number}"
        if "say" in step:
            update(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": step["say"]}})
        elif "think" in step:
            update(sid, {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": step["think"]}})
        elif "auth" in step:
            send({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32000, "message": "Authentication required"}})
            return
        elif "fail" in step:
            send({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32603, "message": step["fail"]}})
            return
        elif "question" in step:
            answer = ask({"sessionId": sid, "toolCall": {"toolCallId": call, "title": "AskUserQuestion"},
                          "options": [{"optionId": "q1_a", "name": "Yes", "kind": "allow_once"},
                                      {"optionId": "q1_b", "name": "No", "kind": "allow_once"}]}, number)
            run["asks"].append({"tool": "AskUserQuestion", "answer": answer})
        else:
            title = step.get("own") or step["call"]
            update(sid, {"sessionUpdate": "tool_call", "toolCallId": call, "title": title, "kind": "other",
                         "status": "in_progress", "rawInput": step.get("args", {})})
            answer = ask({"sessionId": sid, "toolCall": {"toolCallId": call, "title": title},
                          "options": [{"optionId": "approve_once", "name": "Approve once", "kind": "allow_once"},
                                      {"optionId": "approve_always", "name": "Approve for this session", "kind": "allow_always"},
                                      {"optionId": "reject", "name": "Reject", "kind": "reject_once"}]}, number)
            run["asks"].append({"tool": title, "answer": answer})
            approved = (answer.get("outcome") or {}).get("optionId", "").startswith("approve")
            if not approved:
                update(sid, {"sessionUpdate": "tool_call_update", "toolCallId": call, "status": "failed",
                             "content": [{"type": "content", "content": {"type": "text", "text": "The user rejected it."}}]})
                continue
            if "own" in step:
                text = "its own helper ran"
            else:
                result = mcp("tools/call", {"name": step["call"], "arguments": step.get("args", {})})
                text = " ".join(p.get("text", "") for p in result.get("content", []) if p.get("type") == "text")
                run["answers"].append({"tool": step["call"], "text": text, "error": result.get("isError")})
            update(sid, {"sessionUpdate": "tool_call_update", "toolCallId": call, "status": "completed",
                         "content": [{"type": "content", "content": {"type": "text", "text": text}}]})
        keep()
    keep()
    send({"jsonrpc": "2.0", "id": request_id, "result": {"stopReason": "end_turn"}})


for line in sys.stdin:
    message = json.loads(line)
    method, params, mid = message.get("method"), message.get("params") or {}, message.get("id")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}})
    elif method == "session/new":
        run["cwd"] = params.get("cwd")
        if _home and (Path(_home) / "session_index.jsonl").exists():
            # As a program may: the index rewritten whole (a new file over the link), one line longer.
            index = Path(_home) / "session_index.jsonl"
            tmp = Path(_home) / "session_index.jsonl.tmp"
            tmp.write_text(index.read_text() + '{"id": "session_new1"}\n')
            tmp.replace(index)
        start_servers(params.get("mcpServers") or [])
        keep()
        send({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": "session_new1", "configOptions": CONFIG}})
    elif method == "session/load":
        run["loaded"] = params.get("sessionId")
        if params.get("sessionId") not in KNOWN:
            keep()
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32002, "message": "Session not found"}})
            continue
        start_servers(params.get("mcpServers") or [])
        # Its history is replayed before the answer, as Kimi does: never this turn's words.
        update(params["sessionId"], {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "OLD REPLY"}})
        keep()
        send({"jsonrpc": "2.0", "id": mid, "result": {"configOptions": CONFIG}})
    elif method == "session/set_config_option":
        run["config"].append([params.get("configId"), params.get("value")])
        keep()
        send({"jsonrpc": "2.0", "id": mid, "result": {"configOptions": CONFIG}})
    elif method == "session/prompt":
        run["prompt"] = " ".join(p.get("text", "") for p in params.get("prompt", []))
        keep()
        prompt(params["sessionId"], mid)
    elif method == "session/cancel":
        run["cancelled"] = True
        keep()
        break
if relay is not None:
    relay.stdin.close()
    relay.wait(timeout=5)

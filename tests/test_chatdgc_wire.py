"""ChatDGC on the wire (chatdgc_* in one `dgc serve`): the process answers them, never a session, so a chat
is the same whatever folder is open and no frame carries the session router's chat_id. A turn always ends
on the wire; one turn per chat; Stop keeps what was written; every frame fits the wire."""
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def _real_account_home() -> Path:
    try:
        import pwd
        return Path(pwd.getpwuid(os.getuid()).pw_dir).resolve(strict=False)
    except (ImportError, KeyError, AttributeError):
        return Path(os.path.expanduser("~")).resolve(strict=False)


if "dgc.config" in sys.modules:
    _user_home = Path(sys.modules["dgc.config"].USER_HOME).resolve(strict=False)
    _account_home = _real_account_home()
    if _user_home == _account_home or _account_home in _user_home.parents:
        raise RuntimeError("tests/test_chatdgc_wire.py needs HOME redirected before dgc is imported — run it "
                           "through tests/run_tests.py or with HOME=<tmp>")
else:
    _ISOLATED_HOME = tempfile.TemporaryDirectory(prefix="dgc-chatdgc-home-")
    os.environ["HOME"] = os.path.realpath(_ISOLATED_HOME.name)
    os.environ["USERPROFILE"] = os.environ["HOME"]
    os.environ.pop("XDG_CONFIG_HOME", None)
    os.environ.pop("XDG_DATA_HOME", None)

from dgc import config as config_module  # noqa: E402
from dgc import headless, sessions  # noqa: E402
from dgc.chatdgc import service as service_module  # noqa: E402
from dgc.chatdgc.engine import FOLLOW_UP, NAME_PROMPT, ChatEngine  # noqa: E402
from dgc.chatdgc.service import ChatService, fit, page  # noqa: E402
from dgc.chatdgc.store import ChatStore  # noqa: E402
from dgc.shared_memory import SharedMemory  # noqa: E402
from dgc.config import Config  # noqa: E402
from dgc.editor_protocol import event_error  # noqa: E402
from dgc.llm import ToolCall  # noqa: E402


def looked_up(messages) -> bool:
    """The engine's check before an answer: does this message need the web first? (dgc/chatdgc/engine.py)"""
    from dgc.chatdgc.engine import LOOK_UP
    return str(messages[0].get("content", "")).startswith(LOOK_UP[:60])


def no_look_up():
    from types import SimpleNamespace as _NS
    from dgc.llm import ToolCall as _Call
    return _NS(content="", tool_calls=[_Call("lu", "search_first", {"needs_search": False, "query": ""})],
               finish_reason="stop", thinking="", usage={})


class Model:
    """A model the test drives: `gate` holds it mid-reply until released."""

    def __init__(self):
        self.script, self.gate, self.reached, self.named = [], threading.Event(), threading.Event(), threading.Event()
        self.gate.set()

    def factory(self, model):
        outer = self

        class Client:
            def __init__(self):
                self.model = model or "fixture"

            def chat(self, messages, tools=None, reasoning_effort=None, on_text=None, on_thinking=None, cancel=None):
                if looked_up(messages):                      # "does this need the web first?": no
                    return no_look_up()
                if messages[0]["content"] == NAME_PROMPT:          # naming a new chat, off the turn
                    outer.named.set()
                    return SimpleNamespace(content="Named by the model", finish_reason="stop", usage={}, thinking="")
                if str(messages[0]["content"]).startswith(FOLLOW_UP[:60]):   # suggesting next messages, off the turn
                    return SimpleNamespace(content="", tool_calls=[ToolCall("f", "suggest", {"followups": []})],
                                           finish_reason="stop", usage={}, thinking="")
                step = outer.script.pop(0)
                for part in step.get("thinking", []):
                    on_thinking(part)
                parts = step.get("parts", [])
                for index, part in enumerate(parts):
                    if index == step.get("hold_at"):
                        outer.reached.set()
                        outer.gate.wait(10)
                    if cancel is not None and cancel.is_set():
                        raise RuntimeError("cancelled")
                    on_text(part)
                if step.get("raise"):
                    raise RuntimeError(step["raise"])
                calls = [ToolCall(f"c{i}", name, args) for i, (name, args) in enumerate(step.get("calls", []))]
                return SimpleNamespace(content="".join(parts), finish_reason=step.get("finish", "stop"),
                                       usage={"input_tokens": 3, "output_tokens": 2}, thinking="", tool_calls=calls)
        return Client()


class Wire:
    """The emitter's contract, as the real Emitter checks it."""

    def __init__(self):
        self.frames, self.lock = [], threading.Lock()

    def emit(self, type, **fields):
        frame = {"type": type, "seq": len(self.frames), **fields}
        problem = event_error(frame)
        if problem:
            raise AssertionError(f"invalid event: {problem}")
        with self.lock:
            self.frames.append(frame)

    def of(self, kind):
        with self.lock:
            return [f for f in self.frames if f["type"] == kind]

    def wait(self, predicate, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.lock:
                found = [f for f in self.frames if predicate(f)]
            if found:
                return found[-1]
            time.sleep(0.01)
        raise AssertionError(f"no matching frame: {self.frames[-5:]}")


class ServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="chatdgc-wire-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "chat"
        self.model, self.wire = Model(), Wire()
        config = SimpleNamespace(base_url="", api_key="", model="fixture", get=lambda key, default=None: default)
        self.engine = ChatEngine(config, ChatStore(self.root), client_factory=self.model.factory,
                                 searcher=lambda query: [{"title": "Forecast", "url": "https://weather.example/paris", "snippet": "Sunny"}],
                                 fetcher=lambda url: (url, "Paris today: sunny, 24 degrees, light wind from the west. " * 6),
                                 memory=SharedMemory(Path(temp.name) / "memory"), projects=lambda hidden: [])
        self.service = ChatService(self.wire.emit, config, engine=self.engine)
        self.addCleanup(self.service.close, 2.0)

    def send(self, conversation_id, text, request_id="r1", **extra):
        self.service.dispatch({"type": "chatdgc_send", "request_id": request_id, "conversation_id": conversation_id,
                               "text": text, **extra})

    def new(self):
        self.service.dispatch({"type": "chatdgc_open", "request_id": "open"})
        return self.wire.of("chatdgc_opened")[-1]["conversation"]["id"]

    def ended(self, request_id="r1"):
        return self.wire.wait(lambda f: f["type"] == "chatdgc_turn" and f["state"] == "ended"
                              and f.get("request_id") == request_id)

    def test_saved_provider_route_reaches_chat_without_persisting_its_secret(self):
        chat = self.new()
        provider = "provider_" + "a" * 32
        model = f"provider:{provider}:deepseek-v4.1-flash:cloud"
        route = {"id": provider, "base_url": "http://127.0.0.1:11434/v1",
                 "api_key": "test-provider-secret", "api_mode": "ollama"}
        self.model.script = [{"parts": ["Ready."]}]
        self.send(chat, "Say ready.", model=model, provider=route, search="off")
        self.ended()
        saved = self.engine.open(chat)
        self.assertEqual(saved["model"], model)
        self.assertNotIn(route["api_key"], json.dumps(saved))
        self.assertEqual(saved["messages"][-1]["text"], "Ready.")

    def test_the_meter_asked_again_after_the_window_changed(self):
        chat = self.new()
        self.wire.wait(lambda f: f["type"] == "chatdgc_context")           # the one opening it sends
        after = len(self.wire.frames)
        self.service.dispatch({"type": "chatdgc_context", "request_id": "c1", "conversation_id": chat})
        got = self.wire.wait(lambda f: f["type"] == "chatdgc_context" and f["seq"] >= after)
        self.assertEqual((got["conversation_id"], got["preset"]), (chat, "32k"))

    def test_what_fills_the_window_on_the_wire(self):
        chat = self.new()
        self.service.dispatch({"type": "chatdgc_context_breakdown", "request_id": "b1", "conversation_id": chat})
        got = self.wire.wait(lambda f: f["type"] == "context_breakdown" and f.get("request_id") == "b1")
        self.assertEqual(got["conversation_id"], chat)
        self.assertEqual(sum(c["tokens"] for c in got["categories"]), got["used"])
        self.assertIn("system_prompt", [c["id"] for c in got["categories"]])
        self.service.dispatch({"type": "chatdgc_context_breakdown", "request_id": "b2", "conversation_id": "chat_" + "0" * 32})
        self.assertEqual(self.wire.wait(lambda f: f.get("request_id") == "b2")["type"], "chatdgc_error")

    def test_an_earlier_reply_says_which_plugin_calls_it_made_so_a_model_never_disowns_a_real_read(self):
        """A live run on Claude Code (2026-11-07): the next turn read only the reply's words, decided it had never called
        Composio, and told the user to disregard a real list of their mail."""
        chat = self.engine.open(self.new())
        trace = {"v": 1, "ms": 9000, "steps": [
            {"kind": "model", "label": "model.response", "start": 0, "end": 10},
            {"kind": "tool", "label": "plugin_tools", "detail": "Composio", "start": 10, "end": 20},
            {"kind": "tool", "label": "COMPOSIO_MULTI_EXECUTE_TOOL", "detail": "Composio", "start": 20, "end": 30},
            {"kind": "tool", "label": "COMPOSIO_MULTI_EXECUTE_TOOL", "detail": "Composio", "start": 30, "end": 40},
            {"kind": "tool", "label": "GMAIL_SEND_EMAIL", "detail": "Composio · Card", "start": 40, "end": 41},
            {"kind": "tool", "label": "web_search", "detail": "weather in Pune", "start": 41, "end": 42}]}
        chat["messages"] = [
            {"id": "u1", "role": "user", "text": "List my last ten emails."},
            {"id": "a1", "role": "assistant", "text": "1. Priya: Invoice", "plugins": [{"plugin": "composio", "name": "Composio"}], "trace": trace},
            {"id": "u2", "role": "user", "text": "How many are unread?"},
            {"id": "a2", "role": "assistant", "text": "Hello.", "trace": {"v": 1, "ms": 5, "steps": []}}]
        history = self.engine._history(chat)
        read = next(m["content"] for m in history if m["role"] == "assistant" and "Priya" in m["content"])
        self.assertIn("[You called Composio (COMPOSIO_MULTI_EXECUTE_TOOL) here", read)
        self.assertEqual(read.count("COMPOSIO_MULTI_EXECUTE_TOOL"), 1, "once, however many times")
        for not_a_call in ("plugin_tools", "GMAIL_SEND_EMAIL", "weather in Pune"):
            self.assertNotIn(not_a_call, read)
        plain = next(m["content"] for m in history if m["role"] == "assistant" and "Hello." in m["content"])
        self.assertNotIn("You called", plain)

    def test_a_draft_edited_in_place_is_the_replys_from_then_on_but_never_mid_turn(self):
        chat = self.new()
        email = "Subject: Moving out\n\nDear Mr Rao,\n\nI'm leaving flat 4B on 30 November."
        self.model.script.append({"parts": [f"Here it is.\n\n```email\n{email}\n```\n\nCheck the date."]})
        self.send(chat, "Draft my notice")
        self.ended()
        reply = self.wire.of("chatdgc_message")[-1]["message"]
        edited = email.replace("Dear Mr Rao", "Dear Mr and Mrs Rao")
        draft = {"type": "chatdgc_draft", "conversation_id": chat, "message_id": reply["id"], "original": email, "text": edited}
        self.service.dispatch({**draft, "request_id": "d1"})
        saved = self.wire.wait(lambda f: f["type"] == "chatdgc_message" and f.get("request_id") == "d1")["message"]
        self.assertEqual(saved["text"], f"Here it is.\n\n```email\n{edited}\n```\n\nCheck the date.")
        self.assertEqual(self.engine.open(chat)["messages"][-1]["text"], saved["text"], "kept: the model reads it next")
        self.assertTrue(saved["draft_edited"])
        history = self.engine._history(self.engine.open(chat))
        self.assertIn("Dear Mr and Mrs Rao", history[-1]["content"])
        self.assertIn("The user edited the draft in this reply themselves", history[-1]["content"], "so it works from theirs")
        self.service.dispatch({**draft, "request_id": "d2"})          # the old words again: that block is gone
        self.assertIn("changed since", self.wire.wait(lambda f: f["type"] == "chatdgc_error" and f.get("request_id") == "d2")["message"])
        self.service.dispatch({**draft, "original": edited, "text": "```\nno", "request_id": "d3"})
        self.assertIn("```", self.wire.wait(lambda f: f["type"] == "chatdgc_error" and f.get("request_id") == "d3")["message"])
        self.service._turns[chat] = {"cancel": None, "reply_id": None, "thread": None}     # a reply being written
        try:
            self.service.dispatch({**draft, "original": edited, "request_id": "d4"})
            self.assertEqual(self.wire.wait(lambda f: f["type"] == "chatdgc_error" and f.get("request_id") == "d4")["message"],
                             "Let the reply finish first.")
        finally:
            del self.service._turns[chat]

    def test_a_turn_on_the_wire_in_order(self):
        chat = self.new()
        self.model.script.append({"thinking": ["Let me think."], "parts": ["Paris ", "is ", "the capital."]})
        self.send(chat, "Capital of France?", thinking="high")
        self.ended()
        ours = [f for f in self.wire.frames if f.get("request_id") == "r1"]       # the turn's own frames
        kinds = [f["type"] for f in ours]
        self.assertEqual(kinds[0], "chatdgc_turn")
        self.assertEqual(kinds[1], "chatdgc_message", "your message first")
        self.assertEqual(kinds[-3:], ["chatdgc_message", "chatdgc_changed", "chatdgc_turn"])
        started = self.wire.of("chatdgc_turn")[0]
        echoes = [f["message"] for f in self.wire.of("chatdgc_message")]
        user, reply = echoes[0], echoes[-1]
        self.assertEqual([m["role"] for m in echoes], ["user", "user", "assistant"],
                         "your message as sent, again as it ended up, then the reply")
        self.assertEqual((user["role"], user["text"]), ("user", "Capital of France?"))
        self.assertEqual((reply["id"], reply["text"], reply["finish"]), (started["reply_id"], "Paris is the capital.", "stop"))
        deltas = self.wire.of("chatdgc_delta")
        self.assertEqual("".join(d.get("text", "") for d in deltas), "Paris is the capital.")
        self.assertEqual("".join(d.get("thinking", "") for d in deltas), "Let me think.")
        self.assertTrue(all(d["message_id"] == reply["id"] for d in deltas))
        self.assertEqual([f for f in ours if f["type"] == "chatdgc_changed"][0]["summary"]["title"], "Capital of France?",
                         "named by its first line at once; the model's name follows")
        self.service.dispatch({"type": "chatdgc_list", "request_id": "l"})
        listed = self.wire.of("chatdgc_chats")[-1]
        self.assertEqual(([c["id"] for c in listed["chats"]], listed["total"], listed["next_offset"]), ([chat], 1, None))

    def test_a_new_chat_gets_its_name_after_its_first_reply(self):
        chat = self.new()
        self.model.script.append({"parts": ["Paris."]})
        self.send(chat, "Capital of France?")
        self.ended()
        named = self.wire.wait(lambda f: f["type"] == "chatdgc_changed" and (f["summary"] or {}).get("title") == "Named by the model")
        self.assertNotIn("request_id", named, "nobody asked: it arrives on its own")

    def test_a_reply_that_searches_says_so_and_carries_its_sources(self):
        chat = self.new()
        self.model.script += [{"parts": ["Let me check. "], "calls": [("web_search", {"query": "paris weather"})]},
                              {"parts": ["Sunny [1]."]}]
        self.send(chat, "Weather in Paris?", search="auto")
        self.ended()
        kinds = [f["type"] for f in self.wire.frames if f["type"] in ("chatdgc_delta", "chatdgc_activity", "chatdgc_message")]
        first_search = kinds.index("chatdgc_activity")
        self.assertIn("chatdgc_delta", kinds[:first_search], "what it wrote before searching shows first")
        activity = self.wire.of("chatdgc_activity")[0]
        self.assertEqual((activity["kind"], activity["text"]), ("searching", "paris weather"))
        reply = self.wire.of("chatdgc_message")[-1]["message"]
        self.assertEqual(activity["message_id"], reply["id"])
        self.assertEqual((reply["text"], reply["sources"]), ("Let me check. \n\nSunny [1].",
                                                             [{"n": 1, "title": "Forecast", "url": "https://weather.example/paris", "snippet": "Sunny"}]))
        self.send(chat, "again", request_id="r2", search="always")
        self.assertIn("invalid command", self.wire.of("chatdgc_error")[-1]["message"])

    def test_memory_on_the_wire(self):
        ask = lambda kind, **f: (self.service.dispatch({"type": kind, "request_id": f"{kind}-{len(self.wire.frames)}", **f}),
                                 self.wire.of("memory_state")[-1])[1]
        state = ask("memory_add", text="Is vegetarian")
        self.assertEqual((state["enabled"], [f["text"] for f in state["facts"]], state["facts"][0]["source"]),
                         (True, ["Is vegetarian"], {"surface": "settings", "where": "", "by": "you"}),
                         "and who kept it (the history and the page say so)")
        fact = state["facts"][0]["id"]
        state = ask("memory_edit", id=fact, text="Is vegetarian, eats eggs")
        self.assertEqual((state["facts"][0]["text"], state["facts"][0]["edited"]), ("Is vegetarian, eats eggs", True))
        state = ask("memory_add", text="My PIN is 4521")
        self.assertIn("password, a key or an account number", state["error"])
        self.assertEqual(len(state["facts"]), 1, "nothing kept")
        state = ask("memory_project", folder="/w/openpeach", remember=False)
        self.assertEqual(self.engine.memory.hidden_projects(), {"/w/openpeach"})
        self.assertEqual(ask("memory_forget", id=fact)["facts"], [])
        with self.subTest("a reply that remembers says so, unasked"):
            chat = self.new()
            self.model.script += [{"parts": ["Noted. "], "calls": [("remember", {"fact": "Lives in Pune"})]}, {"parts": ["ok"]}]
            before = len(self.wire.of("memory_state"))
            self.send(chat, "I live in Pune now", request_id="m-turn")
            self.wire.wait(lambda f: f["type"] == "chatdgc_turn" and f["state"] == "ended" and f.get("request_id") == "m-turn")
            reply = self.wire.of("chatdgc_message")[-1]["message"]
            self.assertEqual([op["text"] for op in reply["memory"]], ["Lives in Pune"])
            unasked = self.wire.of("memory_state")[before:]
            self.assertEqual(len(unasked), 1)
            self.assertNotIn("request_id", unasked[0])
            self.assertEqual([f["text"] for f in unasked[0]["facts"]], ["Lives in Pune"])
        self.assertEqual(ask("memory_clear")["facts"], [])
        self.engine.config = SimpleNamespace(**{**vars(self.engine.config),
                                                "get": lambda key, default=None: False if key == "memory" else default})
        self.assertFalse(ask("memory_list")["enabled"])

    def test_deep_research_on_the_wire(self):
        chat = self.new()
        self.model.script.append({"calls": [("research_plan", {"title": "Paris weather", "steps": ["Today's forecast"]})]})
        self.service.dispatch({"type": "chatdgc_research", "request_id": "p1", "conversation_id": chat,
                               "text": "Weather in Paris?"})
        self.wire.wait(lambda f: f["type"] == "chatdgc_turn" and f["state"] == "ended" and f.get("request_id") == "p1")
        planned = self.wire.of("chatdgc_message")[-1]["message"]
        self.assertEqual((planned["research"]["status"], planned["research"]["plan"]["steps"]), ("planned", ["Today's forecast"]))
        self.assertEqual([f["research"]["status"] for f in self.wire.of("chatdgc_research")], ["planning", "planned"])
        self.assertTrue([f["message"] for f in self.wire.of("chatdgc_message") if f["message"]["role"] == "user"][-1]["research"])
        self.model.script += [{"calls": [("next_searches", {"enough": False, "searches": ["paris weather"]})]},
                              {"calls": [("page_note", {"relevant": True, "note": "- Sunny, 24 degrees"})]},
                              {"calls": [("next_searches", {"enough": True, "searches": []})]},
                              {"parts": ["# Paris\n\n", "Sunny today [1]."]},
                              {"calls": [("citation_check", {"verdicts": [{"id": 1, "supported": True}]})]}]
        self.service.dispatch({"type": "chatdgc_research_start", "request_id": "r1", "conversation_id": chat,
                               "message_id": planned["id"], "plan": {"title": "Paris", "steps": ["Today's forecast"]}})
        self.wire.wait(lambda f: f["type"] == "chatdgc_turn" and f["state"] == "ended" and f.get("request_id") == "r1")
        started = [f for f in self.wire.of("chatdgc_turn") if f.get("request_id") == "r1"][0]
        self.assertEqual(started["reply_id"], planned["id"], "the plan's reply becomes the report")
        done = self.wire.of("chatdgc_message")[-1]["message"]
        self.assertEqual((done["id"], done["text"], done["research"]["status"]), (planned["id"], "# Paris\n\nSunny today [1].", "done"))
        self.assertEqual(done["sources"], [{"n": 1, "title": "Forecast", "url": "https://weather.example/paris",
                                           "snippet": "Sunny, 24 degrees"}], "a report's source card: its note's first point")
        statuses = [f["research"]["status"] for f in self.wire.of("chatdgc_research")]
        for status in ("running", "writing", "checking", "done"):
            self.assertIn(status, statuses)
        streamed = "".join(f.get("text", "") for f in self.wire.of("chatdgc_delta") if f["message_id"] == planned["id"])
        self.assertEqual(streamed, "# Paris\n\nSunny today [1].")
        self.service.dispatch({"type": "chatdgc_research_steer", "request_id": "s1", "conversation_id": chat,
                               "message_id": planned["id"], "text": "more"})
        self.assertIn("isn't running", self.wire.of("chatdgc_error")[-1]["message"])
        target = Path(self.root).parent / "report.md"
        self.service.dispatch({"type": "chatdgc_export", "request_id": "e1", "conversation_id": chat, "path": str(target),
                               "format": "report", "message_id": planned["id"]})
        self.assertTrue(target.read_text().startswith("# Paris\n\nSunny today.\n"), "its words as the chat shows them: no citation marks")
        self.assertIn("## Sources", target.read_text())

    def test_a_question_in_the_answer_on_the_wire(self):
        chat = self.new()
        asked = {"question": "Which city?", "options": ["Pune", "Goa"], "prompt": "I mean {answer}. What should I see?"}
        self.model.script += [{"parts": ["Depends on the city. "], "calls": [("ask_user", asked)]},
                              {"parts": ["Either way, go in winter."]}]
        self.send(chat, "Plan a weekend")
        self.wire.wait(lambda f: f["type"] == "chatdgc_turn" and f["state"] == "ended")
        kinds = [f["type"] for f in self.wire.frames if f["type"] in ("chatdgc_delta", "chatdgc_question")]
        self.assertEqual(kinds[0], "chatdgc_delta", "what it wrote before asking shows first")
        shown = self.wire.of("chatdgc_question")[0]
        reply = self.wire.of("chatdgc_message")[-1]["message"]
        self.assertEqual((shown["message_id"], shown["question"]), (reply["id"], reply["questions"][0]))
        self.assertGreater(kinds.index("chatdgc_question"), 0)
        self.assertIn("chatdgc_delta", kinds[kinds.index("chatdgc_question"):], "the answer goes on after it")
        self.model.script.append({"parts": ["Shaniwar Wada."]})
        self.service.dispatch({"type": "chatdgc_answer", "request_id": "a1", "conversation_id": chat,
                               "message_id": reply["id"], "question": 0, "choice": "Pune"})
        self.wire.wait(lambda f: f["type"] == "chatdgc_turn" and f["state"] == "ended" and f.get("request_id") == "a1")
        mine = [f["message"] for f in self.wire.of("chatdgc_message") if f["message"]["role"] == "user"][-1]
        self.assertEqual((mine["text"], mine["answers"]),
                         ("I mean Pune. What should I see?", {"message": reply["id"], "question": 0, "choice": "Pune"}))
        self.service.dispatch({"type": "chatdgc_answer", "request_id": "a2", "conversation_id": chat,
                               "message_id": reply["id"], "question": 0, "choice": "Goa"})
        refused = self.wire.wait(lambda f: f["type"] == "chatdgc_error" and f.get("request_id") == "a2")
        self.assertIn("moved on", refused["message"])

    def test_what_a_vision_model_saw_reaches_the_screen(self):
        import base64
        uri = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode()
        chat = self.new()
        self.model.script.append({"parts": ["It says PIPS."]})
        route = {"model": "qwen3-vl:8b", "base_url": "", "api_key": "", "api_mode": "auto", "origin": "installed model"}
        with patch("dgc.vision.has_vision", return_value=False), \
                patch.object(self.engine.eyes, "route", return_value=route), \
                patch.object(self.engine.eyes, "look", return_value="A sign reading PIPS."):
            self.send(chat, "What does it say?", attachments=[{"kind": "image", "data": uri}])
            self.ended()
        looking = self.wire.of("chatdgc_activity")[-1]
        self.assertEqual((looking["kind"], looking["text"]), ("looking", "qwen3-vl:8b"))
        last_user = [f["message"] for f in self.wire.of("chatdgc_message") if f["message"]["role"] == "user"][-1]
        self.assertEqual(last_user.get("vision"), {"model": "qwen3-vl:8b", "text": "A sign reading PIPS."},
                         "the screen hears what it saw (seen live: Seen by never appeared)")

    def test_dgcs_card_for_a_picture_names_nothing_and_what_was_seen_reaches_the_screen(self):
        # A chat whose model can't see gets DGC's own card (dgc/seeing.py); the chat isn't named after the card, and
        # once the user picks "Use ... to see", the message with the picture is said again with what the model saw.
        import base64
        from dgc import seeing
        uri = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode()
        chat = self.new()
        found = seeing.Found(model="qwen3-vl:8b", connection=seeing.Connection(key="main", kind="main", name="this computer",
                                                                           base_url="http://127.0.0.1:1"), tools=True)
        self.model.script.append({"parts": ["It says PIPS."]})
        with patch("dgc.vision.has_vision", return_value=False), \
                patch.object(self.engine.eyes, "route", return_value=None), \
                patch.object(self.engine, "_seeing_for", return_value=(None, found, False)):
            self.send(chat, "What does it say?", attachments=[{"kind": "image", "data": uri}])
            self.ended()
        card = [f["message"] for f in self.wire.of("chatdgc_message") if f["message"]["role"] == "assistant"][-1]
        self.assertEqual(card["text"], "**fixture can't see images.**")
        self.assertEqual(card["questions"][0]["options"][0], "Use qwen3-vl:8b to see, keep fixture for the rest")
        time.sleep(0.3)
        self.assertFalse(self.model.named.is_set(), "a card for a picture names nothing")
        with patch("dgc.vision.has_vision", return_value=False), \
                patch.object(self.engine.eyes, "connections", return_value=[found.connection]), \
                patch.object(self.engine.eyes, "look", return_value="A sign reading PIPS."):
            self.service.dispatch({"type": "chatdgc_answer", "request_id": "a1", "conversation_id": chat,
                                   "message_id": card["id"], "question": 0, "choice": card["questions"][0]["options"][0]})
            self.ended("a1")
        pictured = [f["message"] for f in self.wire.of("chatdgc_message")
                    if f["message"]["role"] == "user" and f.get("request_id") == "a1" and f["message"].get("vision")]
        self.assertEqual(pictured[-1]["vision"], {"model": "qwen3-vl:8b", "text": "A sign reading PIPS."})
        self.assertEqual(pictured[-1]["text"], "What does it say?")
        # Named once there is a real reply: from the message and that reply, never from the card.
        self.assertTrue(self.model.named.wait(5), "named after the real reply")
        self.wire.wait(lambda f: f["type"] == "chatdgc_changed" and isinstance(f.get("summary"), dict)
                       and f["summary"].get("title") == "Named by the model")

    def test_an_image_the_chat_keeps_can_be_shown(self):
        import base64
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        uri = "data:image/png;base64," + base64.b64encode(png).decode()
        chat = self.new()
        self.model.script.append({"parts": ["ok"]})
        with patch("dgc.vision.has_vision", return_value=True):
            self.send(chat, "Look", attachments=[{"kind": "image", "data": uri, "name": "shot.png"},
                                                 {"kind": "text", "text": "notes", "name": "Pasted text"}])
            self.ended()
        image, text = self.wire.of("chatdgc_message")[0]["message"]["attachments"]
        ask = lambda att, rid: self.service.dispatch({"type": "chatdgc_file", "request_id": rid, "conversation_id": chat,
                                                       "attachment_id": att})
        ask(image["id"], "f1")
        shown = self.wire.of("chatdgc_file")[-1]
        self.assertEqual((shown["attachment_id"], shown["data"]), (image["id"], uri))
        ask(text["id"], "f2")
        self.assertEqual(self.wire.of("chatdgc_file")[-1]["error"], "That image isn't in this chat.")
        ask("att_" + "0" * 32, "f3")
        self.assertIn("error", self.wire.of("chatdgc_file")[-1])
        with patch.object(service_module, "PREVIEW_BYTES", 10):
            ask(image["id"], "f4")
        self.assertEqual(self.wire.of("chatdgc_file")[-1]["error"], "That image is too large to preview here.")

    def test_versions_on_the_wire(self):
        chat = self.new()
        self.model.script += [{"parts": ["Beaches."]}, {"parts": ["Churches."]}, {"parts": ["Forts."]}]
        self.send(chat, "Plan Goa")
        self.ended()
        first = [f["message"] for f in self.wire.of("chatdgc_message")]
        self.service.dispatch({"type": "chatdgc_edit", "request_id": "e1", "conversation_id": chat,
                               "message_id": first[0]["id"], "text": "Plan Old Goa"})
        self.ended("e1")
        refreshed = self.wire.wait(lambda f: f["type"] == "chatdgc_opened" and f["request_id"] == "e1")
        self.assertTrue(refreshed["busy"])
        self.assertEqual([m["text"] for m in refreshed["messages"] if "waiting" not in m], ["Plan Old Goa"],
                         "cut back to the edit")
        # And its new reply, waiting for the model from the start (0.51: never a gap before the first word).
        self.assertEqual([m["id"] for m in refreshed["messages"] if "waiting" in m], [refreshed["reply_id"]])
        self.assertEqual(refreshed["messages"][0]["versions"], {"parent": "root", "index": 1, "count": 2})
        order = [f["type"] for f in self.wire.frames if f.get("request_id") == "e1"]
        self.assertLess(order.index("chatdgc_opened"), order.index("chatdgc_message"))
        echoes = [f["message"] for f in self.wire.frames if f.get("request_id") == "e1" and f["type"] == "chatdgc_message"
                  and f["message"]["role"] == "user"]
        self.assertTrue(echoes and all(m.get("versions", {}).get("count") == 2 for m in echoes),
                        "every echo of the edited message keeps its ‹ 2 / 2 › (seen live: a bare echo wiped it)")
        self.assertEqual(self.wire.of("chatdgc_message")[-1]["message"]["text"], "Churches.")
        self.service.dispatch({"type": "chatdgc_version", "request_id": "v0", "conversation_id": chat,
                               "parent_id": "root", "index": 0})
        back = self.wire.of("chatdgc_opened")[-1]
        self.assertEqual(([m["text"] for m in back["messages"]], back["messages"][0]["versions"]["index"]),
                         (["Plan Goa", "Beaches."], 0))
        self.service.dispatch({"type": "chatdgc_regenerate", "request_id": "g1", "conversation_id": chat,
                               "message_id": back["messages"][1]["id"], "thinking": "low"})
        self.ended("g1")
        retried = self.wire.of("chatdgc_message")[-1]["message"]
        self.assertEqual((retried["text"], retried["versions"]["count"]), ("Forts.", 2))
        self.service.dispatch({"type": "chatdgc_version", "request_id": "bad", "conversation_id": chat,
                               "parent_id": "root", "index": 7})
        self.assertIn("isn't in this chat", self.wire.of("chatdgc_error")[-1]["message"])

    def test_export_as_markdown_or_json(self):
        chat = self.new()
        self.model.script += [{"parts": ["Let me check. "], "calls": [("web_search", {"query": "paris weather"})]},
                              {"parts": ["Sunny [1]."]}, {"parts": ["Rainy."]}]
        self.send(chat, "Weather in Paris?", search="auto",
                  attachments=[{"kind": "text", "text": "notes", "name": "Pasted text"}])
        self.ended()
        reply = self.wire.of("chatdgc_message")[-1]["message"]
        self.service.dispatch({"type": "chatdgc_regenerate", "request_id": "g", "conversation_id": chat, "message_id": reply["id"]})
        self.ended("g")
        folder = Path(tempfile.mkdtemp())
        self.service.dispatch({"type": "chatdgc_export", "request_id": "x1", "conversation_id": chat,
                               "path": str(folder / "paris.md"), "format": "markdown"})
        done = self.wire.of("chatdgc_exported")[-1]
        text = (folder / "paris.md").read_text()
        self.assertEqual((done["path"], done["bytes"]), (str(folder / "paris.md"), len(text.encode())))
        self.assertRegex(text.splitlines()[0], r"^# (Weather in Paris\?|Named by the model)$", "its name, as the list shows it")
        self.assertIn("## You\n\nWeather in Paris?\n\n*Attached: Pasted text*", text)
        self.assertIn("Rainy.", text, "the version you see")
        self.assertNotIn("Sunny", text)
        self.service.dispatch({"type": "chatdgc_version", "request_id": "v", "conversation_id": chat,
                               "parent_id": self.wire.of("chatdgc_message")[0]["message"]["id"], "index": 0})
        self.service.dispatch({"type": "chatdgc_export", "request_id": "x2", "conversation_id": chat,
                               "path": str(folder / "paris.md"), "format": "markdown"})
        self.assertIn("**Sources**\n\n1. [Forecast](https://weather.example/paris)", (folder / "paris.md").read_text())
        self.assertIn("Sunny.", (folder / "paris.md").read_text(), "the words as the chat shows them: no citation marks")
        self.assertNotIn("Sunny [1]", (folder / "paris.md").read_text())
        self.service.dispatch({"type": "chatdgc_export", "request_id": "x3", "conversation_id": chat,
                               "path": str(folder / "paris.json"), "format": "json"})
        whole = json.loads((folder / "paris.json").read_text())
        self.assertEqual(whole["format"], "chatdgc-chat")
        self.assertIn("Sunny [1].", json.dumps(whole), "the whole chat as kept, marks and all")
        self.assertEqual(len(whole["chat"]["forks"]), 1, "every version")
        for bad in ("relative.md", str(folder), str(folder / "missing" / "x.md")):
            with self.subTest(bad=bad):
                self.service.dispatch({"type": "chatdgc_export", "request_id": "bad", "conversation_id": chat,
                                       "path": bad, "format": "markdown"})
                self.assertEqual(self.wire.of("chatdgc_error")[-1]["message"], "Choose where to save the export.")

    def test_the_window_on_the_wire(self):
        chat = self.new()
        meter = self.wire.wait(lambda f: f["type"] == "chatdgc_context" and f["conversation_id"] == chat)
        self.assertEqual((meter["window"], meter["preset"], meter["source"], meter["compactable"]),
                         (32768, "32k", "estimated", False), "as it opens")
        self.model.script += [{"parts": ["A1"]}, {"parts": ["A2"]}]
        self.send(chat, "one", request_id="t1"); self.ended("t1")
        self.send(chat, "two", request_id="t2"); self.ended("t2")
        self.assertEqual(self.wire.of("chatdgc_context")[-1]["source"], "reported", "after a turn: what the model counted")
        self.model.gate.clear()
        self.model.script.append({"parts": ["S"], "hold_at": 0})
        with patch.object(self.engine, "_summarize", side_effect=lambda *a, **k: (self.model.reached.set(),
                                                                                    self.model.gate.wait(5), "Goa trip so far.")[-1]):
            self.service.dispatch({"type": "chatdgc_compact", "request_id": "c1", "conversation_id": chat})
            self.assertTrue(self.model.reached.wait(5))
            self.send(chat, "three", request_id="busy")
            self.assertIn("still answering", self.wire.of("chatdgc_error")[-1]["message"], "nothing else while it summarizes")
            self.model.gate.set()
            done = self.wire.wait(lambda f: f["type"] == "chatdgc_compacted" and f.get("request_id") == "c1")
        self.assertEqual(done["summary"]["text"], "Goa trip so far.")
        self.assertEqual(self.wire.of("chatdgc_activity")[-1]["kind"], "compacting")
        self.service.dispatch({"type": "chatdgc_summary", "request_id": "e1", "conversation_id": chat, "text": "Edited."})
        self.assertEqual(self.wire.of("chatdgc_compacted")[-1]["summary"]["text"], "Edited.")
        self.service.dispatch({"type": "chatdgc_open", "request_id": "o2", "conversation_id": chat})
        self.assertEqual(self.wire.of("chatdgc_opened")[-1]["conversation"]["summary"]["text"], "Edited.", "a chat opens with it")
        with patch.object(self.engine, "_summarize", return_value="Carried over."):
            self.service.dispatch({"type": "chatdgc_carry", "request_id": "k1", "conversation_id": chat})
            fresh = self.wire.wait(lambda f: f["type"] == "chatdgc_opened" and f["request_id"] == "k1")["conversation"]
        self.assertNotEqual(fresh["id"], chat)
        self.assertEqual((fresh["carried"]["from"], fresh["carried"]["text"]), (chat, "Carried over."))

    def test_one_turn_per_chat_and_two_chats_side_by_side(self):
        first, second = self.new(), self.new()
        self.model.gate.clear()
        self.model.script += [{"parts": ["slow ", "reply"], "hold_at": 1}, {"parts": ["fast"]}]
        self.send(first, "one", request_id="a")
        self.assertTrue(self.model.reached.wait(5))
        self.send(first, "again", request_id="b")
        error = self.wire.wait(lambda f: f["type"] == "chatdgc_error" and f.get("request_id") == "b")
        self.assertIn("still answering", error["message"])
        self.service.dispatch({"type": "chatdgc_open", "request_id": "peek", "conversation_id": first})
        peek = self.wire.wait(lambda f: f["type"] == "chatdgc_opened" and f["request_id"] == "peek")
        self.assertTrue(peek["busy"])
        self.assertEqual(peek["reply_id"], self.wire.of("chatdgc_turn")[0]["reply_id"], "a second view can follow it")
        self.send(second, "other", request_id="c")
        self.assertEqual(self.ended("c")["conversation_id"], second, "another chat isn't held up")
        self.model.gate.set()
        self.ended("a")

    def test_stop_keeps_what_was_written_then_continue(self):
        chat = self.new()
        self.model.gate.clear()
        self.model.script.append({"parts": ["Once ", "upon"], "hold_at": 1})
        self.send(chat, "A story")
        self.assertTrue(self.model.reached.wait(5))
        self.service.dispatch({"type": "chatdgc_cancel", "conversation_id": chat})
        self.model.gate.set()
        self.ended()
        stopped = self.wire.of("chatdgc_message")[-1]["message"]
        self.assertEqual((stopped["text"], stopped["finish"]), ("Once ", "cancelled"))
        self.model.script.append({"parts": ["upon a time."]})
        self.service.dispatch({"type": "chatdgc_continue", "request_id": "r2", "conversation_id": chat,
                               "message_id": stopped["id"]})
        self.ended("r2")
        done = self.wire.of("chatdgc_message")[-1]["message"]
        self.assertEqual((done["id"], done["text"], done["finish"]), (stopped["id"], "Once upon a time.", "stop"))
        self.assertEqual(self.wire.of("chatdgc_turn")[-1]["reply_id"], stopped["id"])

    def test_a_model_that_never_answers_still_ends_the_turn(self):
        chat = self.new()
        self.model.script.append({"raise": "connection refused"})
        self.send(chat, "Hello?")
        self.ended()
        self.assertIn("connection refused", self.wire.of("chatdgc_error")[-1]["message"])
        self.assertEqual(self.wire.of("chatdgc_error")[-1]["conversation_id"], chat)

    def test_delete_mid_reply_stops_it_and_stays_deleted(self):
        chat = self.new()
        self.model.script.append({"parts": ["first"]})
        self.send(chat, "Hi", request_id="r0")
        self.ended("r0")
        self.model.gate.clear()
        self.model.script.append({"parts": ["a ", "b"], "hold_at": 1})
        self.send(chat, "More")
        self.assertTrue(self.model.reached.wait(5))
        self.service.dispatch({"type": "chatdgc_update", "request_id": "d", "conversation_id": chat, "delete": True})
        self.model.gate.set()
        self.ended()
        self.assertIsNone(self.wire.wait(lambda f: f["type"] == "chatdgc_changed" and f.get("request_id") == "d")["summary"])
        self.assertFalse((self.root / "chats" / f"{chat}.json").exists())
        self.assertEqual([f for f in self.wire.of("chatdgc_error") if f.get("request_id") == "r1"], [], "as asked: no error")

    def test_rename_pin_archive(self):
        chat = self.new()
        self.service.dispatch({"type": "chatdgc_update", "request_id": "u0", "conversation_id": chat, "pinned": True})
        self.assertIn("Send a message first", self.wire.of("chatdgc_error")[-1]["message"])
        self.model.script.append({"parts": ["ok"]})
        self.send(chat, "Plan a trip")
        self.ended()
        self.service.dispatch({"type": "chatdgc_update", "request_id": "u1", "conversation_id": chat,
                               "title": "Goa", "pinned": True})
        summary = self.wire.of("chatdgc_changed")[-1]["summary"]
        self.assertEqual((summary["title"], summary["pinned"], summary["preview"]), ("Goa", True, "ok"))
        self.service.dispatch({"type": "chatdgc_update", "request_id": "u2", "conversation_id": chat, "archived": True})
        self.service.dispatch({"type": "chatdgc_list", "request_id": "l", "archived": True})
        self.assertEqual([c["id"] for c in self.wire.of("chatdgc_chats")[-1]["chats"]], [chat])

    def test_a_temporary_chat(self):
        self.service.dispatch({"type": "chatdgc_open", "request_id": "t", "temporary": True})
        opened = self.wire.of("chatdgc_opened")[-1]["conversation"]
        self.assertTrue(opened["temporary"])
        self.model.script.append({"parts": ["Sure."]})
        self.send(opened["id"], "Between us")
        self.ended()
        self.assertEqual(self.wire.of("chatdgc_changed"), [], "never in the list")
        self.service.dispatch({"type": "chatdgc_update", "request_id": "u", "conversation_id": opened["id"], "title": "x"})
        self.assertIn("isn't saved", self.wire.of("chatdgc_error")[-1]["message"])

    def test_wrong_commands_are_answered(self):
        self.service.dispatch({"type": "chatdgc_send", "request_id": "x", "conversation_id": "chat_" + "0" * 32,
                               "text": "hi"})
        self.assertIn("doesn't exist", self.wire.of("chatdgc_error")[-1]["message"])
        self.service.dispatch({"type": "chatdgc_send", "request_id": "y", "conversation_id": "c", "text": 3})
        self.assertIn("invalid command", self.wire.of("chatdgc_error")[-1]["message"])
        self.service.dispatch({"type": "chatdgc_send", "request_id": "z", "conversation_id": self.new(), "text": "hi",
                               "thinking": "ultra"})
        self.assertIn("invalid command", self.wire.of("chatdgc_error")[-1]["message"], "no ultra in chat")
        self.assertEqual(self.wire.of("chatdgc_turn"), [])

    def test_a_long_chat_opens_on_its_latest_and_pages_back(self):
        chat = self.engine.store.create()
        big = "x" * (900 * 1024)
        chat["messages"] = [{"id": f"msg_{i:032x}", "role": "user" if i % 2 == 0 else "assistant", "text": f"{i} {big}",
                             "created_at": "2026-10-10T00:00:00.000Z"} for i in range(8)]
        self.engine.store.save(chat)
        self.service.dispatch({"type": "chatdgc_open", "request_id": "o", "conversation_id": chat["id"]})
        opened = self.wire.of("chatdgc_opened")[-1]
        self.assertGreater(opened["earlier"], 0)
        self.assertEqual(opened["earlier"] + len(opened["messages"]), 8)
        self.assertEqual(opened["messages"][-1]["id"], f"msg_{7:032x}", "the latest")
        seen = list(opened["messages"])
        while seen[0]["id"] != f"msg_{0:032x}":
            self.service.dispatch({"type": "chatdgc_earlier", "request_id": "e", "conversation_id": chat["id"],
                                   "before": seen[0]["id"]})
            seen = self.wire.of("chatdgc_earlier")[-1]["messages"] + seen
        self.assertEqual([m["id"] for m in seen], [f"msg_{i:032x}" for i in range(8)])
        for frame in self.wire.frames:
            self.assertLess(len(json.dumps(frame).encode()), 4 * 1024 * 1024, frame["type"])

    def test_the_outline_lists_every_prompt_and_the_widgets_its_replies_made_whatever_is_paged_in(self):
        chat = self.engine.store.create()
        big = "x" * (900 * 1024)
        wid = lambda n: f"wg_{n:016x}"
        messages = []
        for i in range(8):
            if i % 2 == 0:
                messages.append({"id": f"msg_{i:032x}", "role": "user", "text": f"Prompt {i}:\n  make   me something " + big,
                                 "created_at": f"2026-10-1{i // 2}T09:00:00.000Z"})
            else:
                widgets = [{"id": wid(i), "title": f"Widget {i}", "html": "<p>hi</p>", "created_at": f"2026-10-1{i // 2}T09:01:00.000Z"}]
                if i == 3:
                    widgets.append({"id": wid(33), "title": "Deleted one", "removed": True, "created_at": "2026-10-11T09:02:00.000Z"})
                messages.append({"id": f"msg_{i:032x}", "role": "assistant", "text": f"Reply {i}", "widgets": widgets if i < 7 else [],
                                 "created_at": f"2026-10-1{i // 2}T09:01:00.000Z"})
        messages.append({"id": "msg_" + "9" * 32, "role": "user", "text": "", "attachments": [{"name": "plan.pdf"}, {"name": "a.png"}],
                         "created_at": "2026-10-14T09:00:00.000Z"})
        chat["messages"] = messages
        self.engine.store.save(chat)
        self.service.dispatch({"type": "chatdgc_open", "request_id": "o", "conversation_id": chat["id"]})
        self.assertGreater(self.wire.of("chatdgc_opened")[-1]["earlier"], 0, "only its latest pages are on screen")
        self.service.dispatch({"type": "chatdgc_outline", "request_id": "ol", "conversation_id": chat["id"]})
        got = self.wire.of("chatdgc_outline")[-1]
        self.assertEqual((got["request_id"], got["conversation_id"]), ("ol", chat["id"]))
        prompts = got["prompts"]
        self.assertEqual([p["id"] for p in prompts], [f"msg_{i:032x}" for i in (0, 2, 4, 6)] + ["msg_" + "9" * 32], "every prompt, oldest first")
        self.assertEqual(prompts[0]["text"], ("Prompt 0: make me something " + big)[:service_module.OUTLINE_CHARS], "its first words, spaces tidied")
        self.assertEqual(prompts[0]["created_at"], "2026-10-10T09:00:00.000Z")
        self.assertEqual(prompts[-1]["text"], "plan.pdf, a.png", "a prompt of attachments alone says what it attached")
        self.assertEqual(prompts[1]["widgets"], [
            {"id": wid(3), "message_id": f"msg_{3:032x}", "title": "Widget 3", "created_at": "2026-10-11T09:01:00.000Z"},
            {"id": wid(33), "message_id": f"msg_{3:032x}", "title": "Deleted one", "created_at": "2026-10-11T09:02:00.000Z", "removed": True}])
        self.assertNotIn("widgets", prompts[3], "a reply that made none")
        self.assertNotIn("html", json.dumps(got), "no widget's page: an outline is small")
        self.assertLess(len(json.dumps(got).encode()), 64 * 1024)
        self.service.dispatch({"type": "chatdgc_outline", "request_id": "no", "conversation_id": "chat_" + "f" * 32})
        self.assertEqual(self.wire.of("chatdgc_error")[-1]["request_id"], "no")

    def test_an_outline_stays_inside_one_frame(self):
        many = []
        for i in range(service_module.OUTLINE_PROMPTS + 50):
            many.append({"id": f"msg_{2 * i:032x}", "role": "user", "text": "w" * 5000, "created_at": "2026-10-10T00:00:00.000Z"})
            many.append({"id": f"msg_{2 * i + 1:032x}", "role": "assistant", "text": "ok",
                         "widgets": [{"id": f"wg_{i:016x}", "title": "t" * 500}]})
        listed = service_module.outline(many)
        self.assertEqual(len(listed), service_module.OUTLINE_PROMPTS, "the latest prompts")
        self.assertEqual(listed[-1]["id"], many[-2]["id"])
        self.assertLess(len(json.dumps({"type": "chatdgc_outline", "prompts": listed}).encode()), 4 * 1024 * 1024)

    def test_an_outline_with_many_widgets_stays_inside_one_frame(self):
        prompt = {"id": "msg_" + "1" * 32, "role": "user", "text": "Show my widgets"}
        reply = {"id": "msg_" + "2" * 32, "role": "assistant", "text": "Done",
                 "widgets": [{"id": f"wg_{i:016x}", "title": "Widget"} for i in range(20_000)]}
        listed = service_module.outline([prompt, reply])
        self.assertEqual(listed[0]["id"], prompt["id"])
        self.assertLessEqual(len(listed[0]["widgets"]), service_module.OUTLINE_WIDGETS)
        self.assertLess(len(json.dumps({"type": "chatdgc_outline", "prompts": listed}).encode()), 4 * 1024 * 1024)

    def test_a_message_too_large_for_one_frame_is_cut_for_showing(self):
        huge = {"id": "msg_" + "a" * 32, "role": "assistant", "text": "😀" * 1_000_000, "thinking": "t" * 1000}
        shown = fit(huge)
        self.assertTrue(shown["partial"])
        self.assertLessEqual(len(json.dumps(shown, ensure_ascii=False).encode()), service_module.PAGE_BYTES)
        self.assertTrue(huge["text"].startswith(shown["text"]))
        self.assertEqual(page([huge])[0][0]["partial"], True)

    def test_large_non_text_message_still_fits_one_frame(self):
        huge = {"id": "msg_" + "b" * 32, "role": "user", "text": "See attached",
                "attachments": [{"name": "photo.png", "data": "a" * (service_module.PAGE_BYTES + 100)}]}
        shown = fit(huge)
        self.assertTrue(shown["partial"])
        self.assertEqual(shown["text"], "See attached")
        self.assertLessEqual(len(json.dumps(shown, ensure_ascii=False).encode()), service_module.PAGE_BYTES)

    def test_export_uses_a_new_private_temp_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target, victim = root / "export.txt", root / "victim.txt"
            victim.write_text("keep")
            (root / f".{target.name}.{os.getpid()}.tmp").symlink_to(victim)
            service_module._save_export(target, b"exported", "Failed")
            self.assertEqual(target.read_bytes(), b"exported")
            self.assertEqual(victim.read_text(), "keep")

    def test_deltas_are_batched(self):
        chat = self.new()
        self.model.script.append({"parts": ["a"] * 500})
        self.send(chat, "Count")
        self.ended()
        deltas = self.wire.of("chatdgc_delta")
        self.assertEqual("".join(d.get("text", "") for d in deltas), "a" * 500)
        self.assertLess(len(deltas), 50, "not one frame per token")

    # -- a chat opened mid-reply: a window that reloaded while the reply went on with no window (dgc/serve_detach.py),
    #    or a tab opened on it again. What it opens with, then every part after it: each once.

    def open_again(self, chat, request_id):
        self.service.dispatch({"type": "chatdgc_open", "request_id": request_id, "conversation_id": chat})
        return self.wire.wait(lambda f: f["type"] == "chatdgc_opened" and f["request_id"] == request_id)

    def until_streamed(self, ending, timeout=10.0):
        """Every part the model wrote before its hold has reached the wire (the service sends text in timed batches),
        so a window opened now has it. A fixed 0.2 s sleep stood for this, and a macOS runner opened one part early:
        'Once upon ' != 'Once upon a ' (the v0.52.3 Release run, 30 Nov)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if "".join(f.get("text", "") for f in self.wire.of("chatdgc_delta")).endswith(ending):
                return
            time.sleep(0.01)
        self.fail(f"the wire never had {ending!r}")

    def streamed(self, reply_id, after=None, key="text"):
        return "".join(f.get(key, "") for f in self.wire.of("chatdgc_delta")
                       if f["message_id"] == reply_id and (after is None or f["seq"] > after["seq"]))

    def test_a_chat_opened_mid_reply_has_the_reply_so_far_and_then_the_rest_once(self):
        chat = self.new()
        self.model.gate.clear()
        asked = {"question": "Which city?", "options": ["Pune", "Goa"], "prompt": "I mean {answer}."}
        self.model.script += [{"thinking": ["Counting."], "parts": ["Depends. "], "calls": [("ask_user", asked)]},
                              {"parts": [f"line {n}\n" for n in range(40)], "hold_at": 20}]
        self.send(chat, "Count for me")
        self.assertTrue(self.model.reached.wait(5))
        self.until_streamed("line 19\n")                 # the batch written before the hold reaches the wire
        opened = self.open_again(chat, "again")
        reply_id = self.wire.of("chatdgc_turn")[0]["reply_id"]
        self.assertEqual((opened["busy"], opened["reply_id"]), (True, reply_id))
        shown = opened["messages"][-1]
        self.assertEqual((shown["id"], shown["role"]), (reply_id, "assistant"), "the reply so far is in the chat")
        self.assertEqual(opened["messages"][-2]["text"], "Count for me")
        self.assertTrue(shown["text"].startswith("Depends. "))
        self.assertIn("line 19\n", shown["text"])
        self.assertEqual(shown["thinking"], "Counting.")
        self.assertEqual(shown["questions"], [self.wire.of("chatdgc_question")[0]["question"]],
                         "the question it asked comes back on its card")
        self.model.gate.set()
        self.ended()
        self.assertEqual(shown["text"] + self.streamed(reply_id, opened), self.streamed(reply_id),
                         "what it opened with, then the rest: as a screen that watched the whole reply has it")
        self.assertEqual(shown["thinking"] + self.streamed(reply_id, opened, "thinking"),
                         self.streamed(reply_id, key="thinking"))
        final = self.wire.of("chatdgc_message")[-1]["message"]
        self.assertIn("line 39\n", final["text"])
        self.open_again(chat, "after")
        self.assertFalse(self.wire.of("chatdgc_opened")[-1]["busy"])

    def test_a_new_reply_says_at_once_that_it_waits_for_its_model(self):
        """Seen in testing: a send showed nothing until the model started, so on a slow or cold model it looked lost.
        Right after the turn starts (and your message), the reply says it waits for its model and how long that model
        usually takes to start; a chat opened mid-wait shows it waiting, not empty; the model's first part ends it."""
        from dgc import model_pace
        chat = self.new()
        self.model.gate.clear()
        self.model.script.append({"parts": ["Hello", " there."], "hold_at": 0})
        with patch.object(model_pace, "usual_for", return_value=12.4) as usual:
            self.send(chat, "Hi")
            self.assertTrue(self.model.reached.wait(5))
        usual.assert_called_with("fixture", "")
        reply_id = self.wire.of("chatdgc_turn")[0]["reply_id"]
        [waiting] = self.wire.of("chatdgc_waiting")
        self.assertEqual((waiting["message_id"], waiting["model"], waiting["usual_s"]), (reply_id, "fixture", 12.4))
        kinds = [f["type"] for f in self.wire.frames if f["type"].startswith("chatdgc_") and f["type"] != "chatdgc_opened"]
        self.assertEqual(kinds[kinds.index("chatdgc_turn"):][:3], ["chatdgc_turn", "chatdgc_message", "chatdgc_waiting"],
                         "started, your message, then the wait: before anything of the model's")
        opened = self.open_again(chat, "mid-wait")
        shown = opened["messages"][-1]
        self.assertEqual((shown["id"], shown["role"], shown["text"]), (reply_id, "assistant", ""))
        self.assertEqual((shown["waiting"]["model"], shown["waiting"]["usual_s"]), ("fixture", 12.4))
        self.assertGreaterEqual(shown["waiting"]["elapsed_s"], 0)
        self.model.gate.set()
        self.ended()
        final = self.wire.of("chatdgc_message")[-1]["message"]
        self.assertEqual(final["text"], "Hello there.")
        self.assertNotIn("waiting", final, "the saved reply carries no wait")
        self.assertNotIn("waiting", self.open_again(chat, "after")["messages"][-1])

    def test_a_model_that_has_started_is_no_longer_waited_for(self):
        chat = self.new()
        self.model.gate.clear()
        self.model.script.append({"thinking": ["Hmm."], "parts": ["One", " two."], "hold_at": 1})
        self.send(chat, "Count")
        self.assertTrue(self.model.reached.wait(5))
        self.until_streamed("One")
        shown = self.open_again(chat, "started")["messages"][-1]
        self.assertNotIn("waiting", shown, "thinking and words have come: it isn't waiting any more")
        self.assertEqual(shown["thinking"], "Hmm.")
        self.model.gate.set()
        self.ended()

    def test_the_usual_wait_is_found_whatever_api_the_model_was_asked_through(self):
        from dgc import model_pace
        for wait in (4.0, 5.0, 6.0, 7.0, 9.5):
            model_pace.record("glm-5.3:cloud", "http://127.0.0.1:11434/api/chat", wait)
        self.assertEqual(model_pace.usual_for("glm-5.3:cloud", "http://127.0.0.1:11434/v1"), 9.5)
        self.assertEqual(model_pace.usual_for("glm-5.3:cloud", "http://gpu-box.local:11434/v1"), 0.0, "another server")
        self.assertEqual(model_pace.usual_for("qwen3:8b", "http://127.0.0.1:11434/v1"), 0.0, "another model")

    def test_a_chat_opened_mid_continue_has_what_the_reply_had_and_what_it_wrote_since(self):
        chat = self.new()
        self.model.gate.clear()
        self.model.script.append({"parts": ["Once ", "upon"], "hold_at": 1})
        self.send(chat, "A story")
        self.assertTrue(self.model.reached.wait(5))
        self.service.dispatch({"type": "chatdgc_cancel", "conversation_id": chat})
        self.model.gate.set()
        self.ended()
        stopped = self.wire.of("chatdgc_message")[-1]["message"]
        self.model.reached.clear()
        self.model.gate.clear()
        self.model.script.append({"parts": ["upon ", "a ", "time."], "hold_at": 2})
        self.service.dispatch({"type": "chatdgc_continue", "request_id": "r2", "conversation_id": chat,
                               "message_id": stopped["id"]})
        self.assertTrue(self.model.reached.wait(5))
        self.until_streamed("upon a ")
        opened = self.open_again(chat, "again")
        shown = [m for m in opened["messages"] if m["id"] == stopped["id"]]
        self.assertEqual(len(shown), 1, "one reply, continued: not a second one")
        self.assertEqual(shown[0]["text"], "Once upon a ")
        self.assertNotEqual(shown[0].get("finish"), "cancelled", "it is being continued, as a screen shows it")
        self.model.gate.set()
        self.ended("r2")
        self.assertEqual(shown[0]["text"] + self.streamed(stopped["id"], opened), "Once upon a time.")

    def test_research_opened_mid_report_has_its_progress_and_the_report_so_far(self):
        chat = self.new()
        self.model.script.append({"calls": [("research_plan", {"title": "Paris weather", "steps": ["Today's forecast"]})]})
        self.service.dispatch({"type": "chatdgc_research", "request_id": "p1", "conversation_id": chat,
                               "text": "Weather in Paris?"})
        self.ended("p1")
        planned = self.wire.of("chatdgc_message")[-1]["message"]
        self.model.gate.clear()
        self.model.script += [{"calls": [("next_searches", {"enough": False, "searches": ["paris weather"]})]},
                              {"calls": [("page_note", {"relevant": True, "note": "- Sunny, 24 degrees"})]},
                              {"calls": [("next_searches", {"enough": True, "searches": []})]},
                              {"parts": ["# Paris\n\n", "Sunny today [1]."], "hold_at": 1},
                              {"calls": [("citation_check", {"verdicts": [{"id": 1, "supported": True}]})]}]
        self.service.dispatch({"type": "chatdgc_research_start", "request_id": "r1", "conversation_id": chat,
                               "message_id": planned["id"], "plan": {"title": "Paris", "steps": ["Today's forecast"]}})
        self.assertTrue(self.model.reached.wait(10))
        self.until_streamed("# Paris\n\n")
        opened = self.open_again(chat, "again")
        shown = opened["messages"][-1]
        self.assertEqual(shown["id"], planned["id"])
        self.assertEqual(shown["research"]["status"], "writing")
        self.assertEqual(len(shown["research"]["notes"]), 1, "what it found so far")
        self.assertEqual(shown["text"], "# Paris\n\n", "the plan's words gave way to the report as it is written")
        self.model.gate.set()
        self.ended("r1")
        self.assertEqual(shown["text"] + self.streamed(planned["id"], opened), "# Paris\n\nSunny today [1].")

    def test_once_the_reply_is_saved_an_open_shows_the_saved_chat(self):
        chat = self.new()
        self.model.script.append({"parts": ["Saved."]})
        self.send(chat, "Hi")
        self.ended()
        saved = self.wire.of("chatdgc_message")[-1]["message"]
        live = service_module._Live(lambda *_a, **_k: None)       # the reply as its turn held it, at the end
        live.start(saved["id"], None)
        live.said("chatdgc_delta", conversation_id=chat, message_id=saved["id"], text="Sav")
        live.finish()
        self.service._turns[chat] = {"cancel": threading.Event(), "reply_id": saved["id"], "thread": None, "live": live}
        try:
            opened = self.open_again(chat, "late")
        finally:
            del self.service._turns[chat]
        self.assertTrue(opened["busy"], "its turn has not said it ended yet")
        self.assertEqual([m["text"] for m in opened["messages"] if m["id"] == saved["id"]], ["Saved."],
                         "the saved reply, not the half the turn held")


class HostTests(unittest.TestCase):
    """The router: chatdgc_* goes to the process, whatever session the editor has open."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix="dgc-chatdgc-host-")).resolve()
        user_dgc = tmp / "user-dgc"
        user_dgc.mkdir()
        for name, value in (("USER_HOME", user_dgc), ("USER_CONFIG", user_dgc / "config.json"),
                            ("USER_SECRETS", user_dgc / "secrets.json")):
            patcher = patch.object(config_module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        (user_dgc / "config.json").write_text(json.dumps({
            "model": "fixture", "base_url": "http://localhost.invalid/v1", "suggest": False,
            "artifact_autostart": False, "mcp_servers": {}}))
        scoped = patch.object(sessions, "SESSIONS_DIR", tmp / "sessions")
        scoped.start()
        self.addCleanup(scoped.stop)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("DGC_PROJECT_ROOT", None)
        for name in ("a", "b"):
            (tmp / name / ".git").mkdir(parents=True)
        self.tmp, self.wire = tmp, io.StringIO()
        self.host = headless.Host(Config(project_root=tmp / "a"))
        self.host.core.fp = self.wire
        self.addCleanup(lambda: [chat.agent.mcp.stop_all() for chat in list(self.host.chats.values())])
        self.model = Model()
        # The host makes its own service (Host.chatdgc); only the model is the test's.
        real = service_module.ChatEngine
        made = patch.object(service_module, "ChatEngine",
                            lambda config: real(config, ChatStore(user_dgc / "chat"), client_factory=self.model.factory))
        made.start()
        self.addCleanup(made.stop)

    def frames(self):
        return [json.loads(line) for line in self.wire.getvalue().splitlines()]

    def wait_for(self, predicate, timeout=20.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            found = [frame for frame in self.frames() if predicate(frame)]
            if found:
                return found[-1]
            time.sleep(0.02)
        self.fail(f"no matching frame: {self.frames()[-5:]}")

    def test_ready_offers_it(self):
        self.assertEqual(self.host.default._ready_payload()["capabilities"]["chatdgc"], {"version": 1, "widget_report": 1, "widget_library": 1,
                          "chart_library": 1,                              # chart_library: 16 Nov, replies' charts listed
                          "windows": ["8k", "16k", "32k", "64k", "128k", "256k", "512k", "1m", "max"], "context_breakdown": 1,
                          "voice_replies": 1, "question_forms": 1, "outline": 1, "holder": 1,   # holder: 25 Oct, Open here
                          "folder": 1,                                     # folder: 28 Oct, a folder the chat reads
                          "mentions": 1,                                   # mentions: 7 Nov, @ marks in the box
                          "fallback": 1,                                   # fallback: 9 Nov, a chat's fallback model (D14)
                          "attachments": 50,                               # attachments: 11 Nov, how many a message carries
                          "wakeups": 1,                                    # wakeups: 11 Nov, a chat's wake_later
                          "library_picture": 1})                           # library_picture: 18 Nov, Save to Library

    def test_no_frame_carries_a_sessions_chat_id_even_with_several_sessions(self):
        self.host.dispatch({"type": "open_chat", "request_id": "oc", "cwd": str(self.tmp / "b")})
        opened = self.wait_for(lambda f: f["type"] == "chat_opened")
        self.assertTrue(self.host.core.tag_chats)
        self.host.dispatch({"type": "chatdgc_open", "request_id": "o", "chat_id": opened["chat_id"]})
        conversation = self.wait_for(lambda f: f["type"] == "chatdgc_opened")["conversation"]["id"]
        self.model.script.append({"parts": ["Hello ", "there."]})
        self.host.dispatch({"type": "chatdgc_send", "request_id": "s", "conversation_id": conversation, "text": "Hi"})
        self.wait_for(lambda f: f["type"] == "chatdgc_turn" and f["state"] == "ended")
        ours = [f for f in self.frames() if f["type"].startswith("chatdgc_")]
        self.assertGreaterEqual(len(ours), 6)
        self.assertEqual([f for f in ours if "chat_id" in f], [])
        self.host.dispatch({"type": "chatdgc_list", "request_id": "l2", "chat_id": opened["chat_id"]})
        self.assertEqual(self.wait_for(lambda f: f["type"] == "chatdgc_chats")["total"], 1,
                         "the same list from any session")

    def test_the_processs_note_follows_the_replies(self):
        said = []
        self.host.announce_peers = lambda: said.append(len(self.host.chatdgc()._turns))
        self.host.dispatch({"type": "chatdgc_open", "request_id": "o"})
        conversation = self.wait_for(lambda f: f["type"] == "chatdgc_opened")["conversation"]["id"]
        self.model.script.append({"parts": ["Hello."]})
        self.host.dispatch({"type": "chatdgc_send", "request_id": "s", "conversation_id": conversation, "text": "Hi"})
        self.wait_for(lambda f: f["type"] == "chatdgc_turn" and f["state"] == "ended")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and said[-1:] != [0]:
            time.sleep(0.02)
        self.assertEqual((said[0], said[-1]), (1, 0), "said as the reply starts, and again once it has ended")
        self.assertEqual(self.host.chatdgc().answering(), [])

    def test_close_stops_a_reply_and_keeps_what_was_written(self):
        self.host.dispatch({"type": "chatdgc_open", "request_id": "o"})
        conversation = self.wait_for(lambda f: f["type"] == "chatdgc_opened")["conversation"]["id"]
        self.model.gate.clear()
        self.model.script.append({"parts": ["Half ", "way"], "hold_at": 1})
        self.host.dispatch({"type": "chatdgc_send", "request_id": "s", "conversation_id": conversation, "text": "Go"})
        self.assertTrue(self.model.reached.wait(5))
        outcome = []
        closer = threading.Thread(target=lambda: outcome.append(self.host.close()))
        closer.start()
        time.sleep(0.2)
        self.model.gate.set()
        closer.join(30)
        self.assertEqual(len(outcome), 1, "close returned (it didn't raise)")
        saved = self.host.chatdgc().engine.store.get(conversation)
        self.assertEqual((saved["messages"][-1]["text"], saved["messages"][-1]["finish"]), ("Half ", "cancelled"))


if __name__ == "__main__":
    unittest.main()

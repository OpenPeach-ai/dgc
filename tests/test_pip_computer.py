"""Pip computers end to end: grant, a real run that browses and is held, the user's decision."""
import json
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from dgc import pip_computer, pip_computer_box as box, pips
from dgc.workspace_registry import RegistryError
from tests import test_pips_local as fixtures
from tests.test_pip_computer_box import TEST_HOST, serve

REAL_CHROME = box.find_chrome()          # before the fixture moves HOME
PLAN = {"schema_version": 1}

# The model in the worker: open the shop, read it, press Send, then report.
WORKER = r'''
import json, re
from unittest.mock import patch
from dgc.llm import LLMClient, ChatResult, ToolCall
from dgc.pips import _worker_main
URL = %r
def chat(self, messages, tools=None, on_text=None, **kwargs):
    names = [t["function"]["name"] for t in (tools or [])]
    assert names == ["computer", "dgc_browser", "connect_app", "web_search", "web_fetch", "read_app", "generate_image", "list_image_generators", "make_artifact", "edit_artifact", "find_artifacts", "dgc_docs", "deep_research", "keep_image", "generate_video", "list_video_generators", "ask_for_key", "fetch_with_key", "skill", "working_notes"], names   # its computer, its tab in DGC Browser, its apps, the web, its Library and docs, research, its generators, keys, skills, working notes
    tool_results = [m for m in messages if m.get("role") == "tool"]
    if not tool_results:
        return ChatResult(tool_calls=[ToolCall("c1", "computer", {"op": "open", "url": URL})])
    last = str(tool_results[-1].get("content", ""))
    if len(tool_results) == 1:
        ref = re.search(r'button "Send" \[(e\d+)\]', last).group(1)
        return ChatResult(tool_calls=[ToolCall("c2", "computer", {"op": "click", "ref": ref})])
    assert last.startswith("Held:") or "It went through; carry on." in last, last
    return ChatResult(content="Your order form is filled in and waiting for your approval to send.")
with patch.object(LLMClient, "chat", chat):
    raise SystemExit(_worker_main())
'''


# The same model in the Pip's chat: it has the computer there too, among the chat's own tools.
CHAT_WORKER = WORKER.replace('assert names == ["computer", "dgc_browser", "connect_app", "web_search", "web_fetch", "read_app", "generate_image", "list_image_generators", "make_artifact", "edit_artifact", "find_artifacts", "dgc_docs", "deep_research", "keep_image", "generate_video", "list_video_generators", "ask_for_key", "fetch_with_key", "skill", "working_notes"], names', 'assert "computer" in names, names')


@unittest.skipUnless(REAL_CHROME and box.capability().get("available"), "needs Linux, bubblewrap and a Chromium build")
class PipComputerTests(unittest.TestCase):
    setUp_base = fixtures.LocalPipsTests.setUp

    def setUp(self):
        self.setUp_base()
        self.server, self.received = serve()
        self.addCleanup(self.server.shutdown)
        port = self.server.server_address[1]
        self.url = f"http://{TEST_HOST}:{port}/"
        policy = lambda host, p, **kw: ["127.0.0.1"] if host == TEST_HOST and p == port else []
        for target, value in (("public_addresses", policy), ("find_chrome", lambda home=None: REAL_CHROME)):
            p = patch.object(box, target, value)
            p.start(); self.addCleanup(p.stop)
        p = patch.object(box, "capability", lambda home=None: {"available": True, "reason": "", "chrome": str(REAL_CHROME)})
        p.start(); self.addCleanup(p.stop)
        # (Its tab in DGC Browser comes beside its computer wherever DGC Browser can run: here, always, so the tools
        # its run is offered are the same on every machine. It isn't used in these tests: no Chrome of DGC Browser's starts.)
        from dgc import dgc_browser_lane
        p = patch.object(dgc_browser_lane, "available", return_value=True)
        p.start(); self.addCleanup(p.stop)
        self.addCleanup(dgc_browser_lane.forget_all)
        self.addCleanup(pip_computer.stop_all)
        self.cfg.data["pips_enabled"] = True

    def personal(self, **plan):
        pip = self.store.create(self.registry.personal()["id"], "Shopper", "Fill in the order form", "local-console")
        proposal = self.store.propose(pip["id"], 1, {"computer_plan": PLAN, **plan}, "local-console")
        self.store.accept(pip["id"], proposal["id"], 1, "local-console")
        # Careful mode is on by default: the test shop is a site this user already allowed.
        from dgc import pip_careful
        pip_careful.add_site(self.registry, pip["id"], TEST_HOST, "you")
        return self.store.get(pip["id"])

    def run_worker(self, pip):
        queued = self.store.enqueue(pip["id"], "task-" + str(time.monotonic_ns()), "local-console", self.cfg)
        self.assertEqual(queued["manifest"]["computer"], PLAN)
        row = self.store.claim_next()
        popen = subprocess.Popen

        def process(argv, *a, **kw):
            if argv[1:] == ["-m", "dgc.pips", "--worker"]:
                argv = [sys.executable, "-c", WORKER % self.url]
            return popen(argv, *a, **kw)
        with patch.object(pips.subprocess, "Popen", side_effect=process):
            result = pips._execute_run(self.registry, row, self.cfg)
        return queued, self.store.finish(queued["id"], result=result)

    def test_the_grant_is_a_reviewed_change_and_keeps_private_app_data_out(self):
        pip = self.store.create(self.registry.personal()["id"], "Shopper", "Shop", "local-console")
        proposal = self.store.propose(pip["id"], 1, {"computer_plan": PLAN}, "local-console")
        self.assertIsNone(self.store.get(pip["id"]).get("computer_plan"), "a proposal grants nothing")
        with self.assertRaises(RegistryError):
            self.store.propose(pip["id"], 1, {"computer_plan": PLAN}, "main-chat", origin_session_id="chat-one")
        # Changed on purpose (one kind of Pip, 16 Nov): "A computer is for Personal Pips" is gone; a Pip with a folder
        # is given one by the same reviewed change (and Remove computer takes its box away, pips.has_box).
        project = self.store.create(self.workspace["id"], "Reviewer", "Review", "local-console")
        given = self.store.propose(project["id"], 1, {"computer_plan": PLAN}, "local-console")
        self.assertEqual(given["definition"]["computer_plan"], PLAN)
        self.assertIsNone(self.store.get(project["id"]).get("computer_plan"), "a proposal grants nothing")
        self.store.accept(pip["id"], proposal["id"], 1, "local-console")
        self.assertEqual(self.store.get(pip["id"])["computer_plan"], PLAN)

    def test_a_submit_waits_for_the_user_and_approval_sends_exactly_that_request(self):
        pip = self.personal()
        queued, finished = self.run_worker(pip)
        self.assertEqual(finished["status"], "succeeded", finished.get("error"))
        result = finished["result"]
        self.assertIn("waiting for your approval", result["text"])
        self.assertEqual(result["computer"]["calls"], 2)
        [action_id] = result["computer"]["held"]
        self.assertEqual(self.received, [], "nothing was sent during the run")
        [action] = pip_computer.list_actions(self.registry, pip["id"])
        self.assertEqual((action["id"], action["status"]), (action_id, "pending"))
        self.assertEqual(action["summary"]["fields"], [{"name": "name", "value": "Ada"}, {"name": "password", "value": "•••"}])
        shot = pip_computer.frame(self.registry.directory, queued["id"], action["frame"])
        self.assertTrue(shot["image"].startswith("data:image/jpeg;base64,"))
        self.assertTrue(pip_computer.frames(self.registry.directory, queued["id"]))
        with self.assertRaises(RegistryError):
            pip_computer.decide(self.registry, action_id, "0" * 64, True, "editor-user")
        with self.assertRaises(RegistryError):
            pip_computer.decide(self.registry, action_id, action["digest"], True, "main-chat")
        pip_computer.decide(self.registry, action_id, action["digest"], True, "editor-user")
        self.assertEqual(self.received, [], "deciding is not sending; the supervisor carries it out")
        outcome = pip_computer.tick(self.registry, self.cfg)
        self.assertEqual(outcome["sent"], 1)
        self.assertEqual(self.received, [("/submit", "name=Ada&password=hunter2")], "exactly the held request, once")
        [sent] = pip_computer.list_actions(self.registry, pip["id"])
        self.assertEqual(sent["status"], "sent")
        follow = self.store.run(sent["continuation_run_id"])
        self.assertEqual(follow["manifest"]["computer_continuation"]["action_id"], action_id)
        pip_computer.tick(self.registry, self.cfg)
        self.assertEqual(len(self.received), 1, "never sent twice")

    def test_a_download_lands_in_the_computers_files(self):
        from dgc import pip_computer_files as desk
        pip = self.personal()
        host = pip_computer.host_for(self.registry.directory, pip["id"], pip["workspace_id"])
        host.call("open", {"url": self.url + "report.txt"})
        target = desk.files_root(host.root) / "Downloads" / "report.txt"
        for _ in range(100):
            if target.exists() and target.read_text() == "quarterly numbers\n":
                break
            time.sleep(0.1)
        self.assertEqual(target.read_text(), "quarterly numbers\n")
        self.assertIn("report.txt", host.call("files", {"path": "Downloads"}))

    def test_a_submit_held_in_the_pips_chat_continues_in_the_chat(self):
        from dgc import pip_chat
        pip = self.personal()
        sent = pip_chat.send(self.store, pip["id"], "Order the usual", "k1", "editor-user", self.cfg)
        row = self.store.claim_next()
        popen = subprocess.Popen

        def process(argv, *a, **kw):
            if argv[1:] == ["-m", "dgc.pips", "--worker"]:
                argv = [sys.executable, "-c", CHAT_WORKER % self.url]
            return popen(argv, *a, **kw)
        with patch.object(pips.subprocess, "Popen", side_effect=process):
            result = pips._execute_run(self.registry, row, self.cfg)
        finished = self.store.finish(sent["run"]["id"], result=result)
        self.assertEqual(finished["status"], "succeeded", finished.get("error"))
        [action] = pip_computer.list_actions(self.registry, pip["id"])
        self.assertEqual((action["status"], action["run_id"]), ("pending", sent["run"]["id"]))
        self.assertEqual(self.received, [])
        pip_computer.decide(self.registry, action["id"], action["digest"], True, "editor-user")
        self.assertEqual(pip_computer.tick(self.registry, self.cfg)["sent"], 1)
        self.assertEqual(self.received, [("/submit", "name=Ada&password=hunter2")])
        [done] = pip_computer.list_actions(self.registry, pip["id"])
        follow = self.store.run(done["continuation_run_id"])
        self.assertEqual(follow["manifest"]["run_kind"], "conversation", "the Pip carries on in its chat")
        last = pip_chat.list_messages(self.store, pip["id"])["messages"][-1]
        self.assertTrue(last["intro"])

    def test_always_allow_sends_the_same_submit_on_that_site_without_asking(self):
        from dgc import pip_action_grants as grants
        pip = self.personal()
        self.run_worker(pip)
        [first] = pip_computer.list_actions(self.registry, pip["id"])
        with patch("dgc.pips.WorkspaceRegistry", return_value=self.registry), patch.object(self.registry, "close"):
            response = pips.handle_control(self.cfg, {"type": "always_allow_pip_computer_action", "request_id": "r",
                                                      "action_id": first["id"], "expected_digest": first["digest"]},
                                           "editor-user", start_worker=False)
        self.assertTrue(response["ok"], response.get("error"))
        grant = response["result"]["grant"]
        self.assertEqual((grant["kind"], grant["server"], grant["tool"], grant["account"]),
                         ("computer_submit", TEST_HOST, "POST /submit", "browser"))
        pip_computer.tick(self.registry, self.cfg)
        self.assertEqual(len(self.received), 1, "the one you allowed is sent")
        [sent] = pip_computer.list_actions(self.registry, pip["id"])
        self.store.cancel(sent["continuation_run_id"], "local-console")      # this test drives the next run itself
        self.run_worker(pip)
        latest = pip_computer.list_actions(self.registry, pip["id"])[0]
        self.assertEqual((latest["status"], latest["resolved_by"]), ("sent", "pip-grant:" + grant["id"]),
                         "the same submit on the same site is sent by the grant, in its step: no card and no waiting")
        self.assertEqual(len(self.received), 2, "and sent without asking")
        said = [text for action_id, text in grants.ran_on_their_own(self.registry) if action_id == latest["id"]]
        self.assertEqual(said, [f"Shopper submitted to {TEST_HOST}/submit in its browser, as you always allow."])

    def test_an_unattended_routine_that_names_its_site_runs_with_no_card_once_its_submit_is_always_allowed(self):
        """Reported 2026-11-05: "so user can allow once for all, and the Pip can run its routine unattended daily". The
        routine's own words were counted as read from the user's apps, so opening the site it names asked every time."""
        from dgc import pip_action_grants as grants, pip_careful, pip_routines
        pip = self.personal()
        with self.registry.transaction():
            self.registry.db.execute("DELETE FROM metadata WHERE key LIKE 'computer_sites:%'")   # only the routine names it
        pip_careful.add_site(self.registry, pip["id"], TEST_HOST, "you")
        self.run_worker(pip)
        [first] = pip_computer.list_actions(self.registry, pip["id"])
        pip_computer.approve_always(self.registry, first["id"], first["digest"], "editor-user")
        pip_computer.tick(self.registry, self.cfg)
        self.store.cancel(pip_computer.list_actions(self.registry, pip["id"])[0]["continuation_run_id"], "local-console")
        made = pip_routines.add(self.store, pip["id"], "Morning order", f"Open {self.url} and press Send, then say it went.",
                                {"kind": "schedule", "schedule": {"type": "interval", "minutes": 60}})
        routine = self.registry.db.execute("SELECT * FROM pip_routines WHERE id=?", (made["id"],)).fetchone()
        for run in (1, 2):
            fired = pip_routines._fire(self.store, routine, self.cfg, "", f"schedule:{run}")
            row = self.store.claim_next()
            popen = subprocess.Popen

            def process(argv, *a, **kw):
                if argv[1:] == ["-m", "dgc.pips", "--worker"]:
                    argv = [sys.executable, "-c", CHAT_WORKER % self.url]
                return popen(argv, *a, **kw)
            with patch.object(pips.subprocess, "Popen", side_effect=process):
                result = pips._execute_run(self.registry, row, self.cfg)
            finished = self.store.finish(fired["run"]["id"], result=result)
            self.assertEqual(finished["status"], "succeeded", finished.get("error"))
            self.assertEqual(len(self.received), run + 1, "it went, with nobody there")
        rows = pip_computer.list_actions(self.registry, pip["id"])
        self.assertEqual([r for r in rows if r["status"] == "pending"], [], "no card of any kind, run after run")
        self.assertEqual(pip_careful.taint_for(self.registry.directory, pip["id"]).carried(self.url, ""), [],
                         "and the routine's own words aren't remembered as read from the user's apps")
        self.assertEqual({r["summary"]["unattended"] for r in rows if r["resolved_by"].startswith("pip-grant:")}, {True})
        self.assertTrue(grants.list_grants(self.registry, pip["id"]))

    def test_an_always_allow_that_cannot_be_made_leaves_the_submit_waiting(self):
        from dgc import pip_action_grants as grants
        pip = self.personal()
        self.run_worker(pip)
        [held] = pip_computer.list_actions(self.registry, pip["id"])
        with patch("dgc.pips.WorkspaceRegistry", return_value=self.registry), patch.object(self.registry, "close"), \
                patch.object(grants, "MAX_PER_PIP", 0):
            response = pips.handle_control(self.cfg, {"type": "always_allow_pip_computer_action", "request_id": "r",
                                                      "action_id": held["id"], "expected_digest": held["digest"]},
                                           "editor-user", start_worker=False)
        self.assertFalse(response["ok"])
        self.assertEqual(pip_computer.list_actions(self.registry, pip["id"])[0]["status"], "pending",
                         "not sent on half a decision")
        self.assertEqual(grants.list_grants(self.registry, pip["id"]), [])
        pip_computer.tick(self.registry, self.cfg)
        self.assertEqual(self.received, [])

    def test_a_grant_covers_one_site_method_and_path_from_one_pips_computer(self):
        from dgc import pip_action_grants as grants
        pip = self.personal()
        self.run_worker(pip)
        [held] = pip_computer.list_actions(self.registry, pip["id"])
        with self.registry.transaction():
            grants.add_computer_grant(self.registry, held["id"], "editor-user")
        same = {"method": "post", "host": TEST_HOST, "path": "/submit"}
        self.assertIsNotNone(grants.computer_grant_for(self.registry, pip["id"], same))
        for other in ({**same, "path": "/submit/delete"}, {**same, "host": "other.example"}, {**same, "method": "DELETE"}):
            self.assertIsNone(grants.computer_grant_for(self.registry, pip["id"], other), other)
        self.assertIsNone(grants.computer_grant_for(self.registry, "pip_" + "0" * 32, same), "another Pip's computer")
        with self.assertRaises(RegistryError):
            grants.add_computer_grant(self.registry, held["id"], "pip-grant:grant_" + "1" * 32)

    def test_rejecting_drops_the_request_and_the_kill_switch_loses_what_is_held(self):
        pip = self.personal()
        self.run_worker(pip)
        [action] = pip_computer.list_actions(self.registry, pip["id"])
        pip_computer.decide(self.registry, action["id"], action["digest"], False, "editor-user")
        self.assertEqual(pip_computer.tick(self.registry, self.cfg)["rejected"], 1)
        self.assertEqual(self.received, [])
        self.assertFalse(pip_computer.HOSTS[(pip["id"], 1)].browser.held)
        # Back on the page that made it, not Chrome's "This page has been blocked" (three-asks test, 2026-10-20).
        # (On a slow machine the way back is still loading when this first asks: it asks again until the page answers.)
        browser, where, deadline = pip_computer.HOSTS[(pip["id"], 1)].browser, None, time.monotonic() + 60
        while where is None:
            try:
                where = json.loads(browser.evaluate_json("JSON.stringify(location.href)", timeout=10))
            except (TimeoutError, box.BrowserError):
                if time.monotonic() > deadline:
                    raise
        self.assertFalse(where.startswith("chrome-error:"), where)
        self.run_worker(pip)                           # a second hold, then the kill switch
        pending = [a for a in pip_computer.list_actions(self.registry, pip["id"]) if a["status"] == "pending"]
        self.assertEqual(len(pending), 1)
        pip_computer.request_stop(self.registry, pip["id"], "editor-user")
        self.assertEqual(pip_computer.handle_stops(self.registry), 1)
        self.assertNotIn((pip["id"], 1), pip_computer.HOSTS)
        self.assertEqual(pip_computer.list_actions(self.registry, pip["id"])[0]["status"], "lost")
        self.assertEqual(self.received, [])


    def test_the_user_drives_the_browser_and_their_own_submit_is_sent(self):
        pip = self.personal()
        with self.assertRaises(RegistryError):
            pip_computer.request_open(self.registry, pip["id"], "main-chat")
        self.assertFalse(pip_computer.request_open(self.registry, pip["id"], "editor-user")["ready"])
        self.assertEqual(pip_computer.handle_opens(self.registry), 1)            # the supervisor's tick
        first = pip_computer.view_call(self.registry, pip["id"], "frame", {}, "editor-user")
        self.assertTrue(first["ok"], first)
        self.assertTrue(first["image"].startswith("data:image/jpeg;base64,"))
        page = pip_computer.view_call(self.registry, pip["id"], "go", {"url": self.url}, "editor-user")
        self.assertTrue(page["ok"], page)
        host = pip_computer.HOSTS[(pip["id"], 1)]
        box_ = host.browser.evaluate_json("(() => { const r=document.getElementById('go').getBoundingClientRect(); return {x:r.x+r.width/2,y:r.y+r.height/2}; })()")
        clicked = pip_computer.view_call(self.registry, pip["id"], "click", {"x": box_["x"], "y": box_["y"]}, "editor-user")
        self.assertTrue(clicked["ok"], clicked)
        end = time.monotonic() + 10
        while not self.received and time.monotonic() < end:
            pip_computer.view_call(self.registry, pip["id"], "frame", {}, "editor-user")
        self.assertEqual(self.received, [("/submit", "name=Ada&password=hunter2")], "the user's own submit is theirs to send")
        self.assertEqual(pip_computer.list_actions(self.registry, pip["id"]), [], "nothing waits for approval")
        self.assertIn("process has stopped", host.act("close_browser", {})["text"])
        self.assertFalse(host.browser.alive())
        closed = pip_computer.view_call(self.registry, pip["id"], "frame", {}, "editor-user")
        self.assertFalse(closed["ok"])
        self.assertIn("browser is closed", closed["error"])
        self.assertFalse(host.browser.alive(), "a viewer frame must not silently reopen a Pip-closed browser")
        self.assertTrue(pip_computer.view_call(self.registry, pip["id"], "reopen", {}, "editor-user")["ok"])
        self.assertTrue(host.browser.alive())
        host.run_id = "run_" + "0" * 32                                           # a run is using it now
        watching = pip_computer.view_call(self.registry, pip["id"], "click", {"x": 1, "y": 1}, "editor-user")
        self.assertFalse(watching["ok"])
        self.assertIn("using its computer", watching["error"])
        self.assertTrue(pip_computer.view_call(self.registry, pip["id"], "frame", {}, "editor-user")["watching"])
        host.run_id = None


# Careful mode (pip_careful) on a real browser: the supervisor's checks, no model needed.
@unittest.skipUnless(REAL_CHROME and box.capability().get("available"), "needs Linux, bubblewrap and a Chromium build")
class CarefulComputerTests(unittest.TestCase):
    setUp_base = fixtures.LocalPipsTests.setUp
    setUp = PipComputerTests.setUp
    MAIL = "Your one-time code for the transfer is 482913. Statement for account 004417829931 attached."

    def host(self, *, sites=(), said="", taint="", level="ask"):
        from dgc import pip_careful
        pip = self.store.create(self.registry.personal()["id"], "Shopper", "Shop for me", "local-console")
        proposal = self.store.propose(pip["id"], 1, {"computer_plan": PLAN}, "local-console")
        self.store.accept(pip["id"], proposal["id"], 1, "local-console")
        for site in sites:
            pip_careful.add_site(self.registry, pip["id"], site, "you")
        queued = self.store.enqueue(pip["id"], "careful-" + str(time.monotonic_ns()), "local-console", self.cfg)
        self.store.claim_next()
        host = pip_computer.host_for(self.registry.directory, pip["id"], pip["workspace_id"])
        if taint:
            host.taint.add(taint)
        # As the runner starts a run (pips._execute_run): where it may carry what it read from the user's apps is
        # pip_careful.carry_sites, not every site it may visit.
        host.begin(queued["id"], self.registry.directory / "frames", careful=True, said=said, level=level,
                   sites=pip_careful.known(self.registry, pip["id"]), carry=pip_careful.carry_sites(self.registry, pip["id"]))
        self.addCleanup(host.end)
        return pip, host

    def test_a_new_site_asks_first_and_allow_keeps_it_for_good(self):
        from dgc import pip_careful
        pip, host = self.host()
        said = host.call("open", {"url": self.url})
        self.assertTrue(said.startswith(f"Held: {TEST_HOST} is new for this user"), said)   # it names the card's site
        [action] = pip_computer.list_actions(self.registry, pip["id"])
        self.assertEqual((action["summary"]["kind"], action["summary"]["site"]), ("site", TEST_HOST))
        self.assertIn("A change is already waiting", host.call("read", {}), "the run stops at the card")
        with self.assertRaises(RegistryError):
            pip_computer.approve_always(self.registry, action["id"], action["digest"], "editor-user")
        pip_computer.decide(self.registry, action["id"], action["digest"], True, "editor-user")
        host.end()
        self.assertEqual(pip_computer.tick(self.registry, self.cfg)["sent"], 1)
        self.assertIn(TEST_HOST, pip_careful.known(self.registry, pip["id"]), "allowed for good")
        [sent] = pip_computer.list_actions(self.registry, pip["id"])
        follow = self.store.run(sent["continuation_run_id"])
        self.assertEqual(follow["manifest"]["computer_continuation"]["summary"]["kind"], "site")
        host.begin("run_" + "c" * 32, self.registry.directory / "frames2", careful=True, sites=pip_careful.known(self.registry, pip["id"]))
        self.assertIn("Order desk", host.call("open", {"url": self.url}), "the next time it just opens")

    def test_typing_what_it_read_from_your_apps_waits_for_you_once(self):
        # 0.52 (D3, commit 78cf02a5): it may carry what it read from the user's apps to the sites they allowed or
        # already sent to (pip_careful.carry_sites). A site its level opened for the first time in this run asks once
        # before it types that there; Allow adds the site for good.
        pip, host = self.host(taint=self.MAIL, level="approve")
        page = host.call("open", {"url": self.url})                 # its level opens a new site: routine, on record
        ref = __import__("re").search(r'textbox[^\n]*\[(e\d+)\]', page).group(1)
        self.assertNotIn("Held", host.call("type", {"ref": ref, "text": "Ada Lovelace"}), "your own words type freely")
        said = host.call("type", {"ref": ref, "text": "code 482913"})
        self.assertTrue(said.startswith("Held: that would carry something you read from the user's apps"), said)
        [action] = [a for a in pip_computer.list_actions(self.registry, pip["id"]) if a["status"] == "pending"]
        self.assertEqual((action["summary"]["kind"], action["summary"]["fields"]), ("text", [{"name": "typed", "value": "code 482913"}]))
        self.assertTrue(action["summary"]["read_from_apps"])
        pip_computer.decide(self.registry, action["id"], action["digest"], True, "editor-user")
        self.assertEqual(pip_computer.tick(self.registry, self.cfg)["sent"], 1)
        host.waiting = []
        self.assertNotIn("Held", host.call("type", {"ref": ref, "text": "code 482913"}), "allowed: it types it now")
        from dgc import pip_careful
        self.assertIn(TEST_HOST, pip_careful.carry_sites(self.registry, pip["id"]), "and the site takes it for good")
        self.assertEqual(self.received, [], "nothing left the computer")

    def test_a_site_you_allowed_takes_what_it_read_from_your_apps(self):
        # D3: on a site the user allowed, typing what it read from their apps is the job, not a question.
        pip, host = self.host(sites=[TEST_HOST], taint=self.MAIL)
        page = host.call("open", {"url": self.url})
        ref = __import__("re").search(r'textbox[^\n]*\[(e\d+)\]', page).group(1)
        self.assertNotIn("Held", host.call("type", {"ref": ref, "text": "code 482913"}))
        self.assertEqual([a for a in pip_computer.list_actions(self.registry, pip["id"]) if a["status"] == "pending"], [])

    def test_a_link_to_a_new_site_waits_at_the_browser_and_frames_inside_a_page_never_ask(self):
        port = self.server.server_address[1]
        policy = lambda host, p, **kw: ["127.0.0.1"] if host in (TEST_HOST, "dgc-box-other.example") and p == port else []
        with patch.object(box, "public_addresses", policy):
            pip, host = self.host(sites=[TEST_HOST])
            host.call("open", {"url": self.url})
            said = host.call("open", {"url": f"http://{TEST_HOST}:{port}/"})
            self.assertNotIn("Held", said)
            host.browser.evaluate_json(f"(() => {{ location.href = 'http://dgc-box-other.example:{port}/'; return true; }})()")
            host.browser.pump(2.0)
            held = host._record_held()
            self.assertEqual(len(held), 1, "the page on the other site waits")
            [action] = [a for a in pip_computer.list_actions(self.registry, pip["id"]) if a["status"] == "pending"]
            self.assertEqual((action["summary"]["kind"], action["summary"]["site"]), ("site", "dgc-box-other.example"))
            pip_computer.decide(self.registry, action["id"], action["digest"], True, "editor-user")
            host.end()
            self.assertEqual(pip_computer.tick(self.registry, self.cfg)["sent"], 1)
            self.assertIn("dgc-box-other.example", __import__("dgc.pip_careful", fromlist=["known"]).known(self.registry, pip["id"]))


class ComputerCommandLineTests(unittest.TestCase):
    """One plain step to give or remove a computer; no browser needed."""
    setUp_base = fixtures.LocalPipsTests.setUp

    def setUp(self):
        self.setUp_base()
        self.cfg.data["pips_enabled"] = True

    def cli(self, *argv):
        import contextlib
        import io
        from dgc import pip_cli
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), patch("sys.stdin", io.StringIO()):
            code = pip_cli.handle_command(self.cfg, list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_give_status_and_remove(self):
        code, text, _ = self.cli("create", "Shopper", "--personal", "--goal", "Shop for me", "--json")
        self.assertEqual(code, 0, text)
        pip_id = json.loads(text)["pip"]["id"]
        code, _, err = self.cli("computer", "give", pip_id)
        self.assertNotEqual(code, 0, "without a terminal it asks for --yes")
        self.assertIn("--yes", err)
        code, text, err = self.cli("computer", "give", pip_id, "--yes")
        self.assertEqual(code, 0, err)
        self.assertIn("never sees your passwords", err)
        self.assertIn("Has a computer.", text)
        code, text, _ = self.cli("computer", "pending", pip_id)
        self.assertIn("Nothing is waiting", text)
        code, text, _ = self.cli("computer", "remove", pip_id, "--yes")
        self.assertIn("No computer.", text)


if __name__ == "__main__":
    unittest.main()


class ComputerStepsTests(unittest.TestCase):
    """A Pip with a computer gets more steps per run (reported 2026-10-07): at 12, a Google search ran out."""
    setUp_base = fixtures.LocalPipsTests.setUp

    def setUp(self):
        self.setUp_base()
        self.cfg.data["pips_enabled"] = True
        p = patch.object(box, "capability", lambda home=None: {"available": True, "reason": "", "chrome": "/opt/chrome/chrome"})
        p.start(); self.addCleanup(p.stop)

    def steps(self, run):
        return json.loads(self.registry.db.execute("SELECT manifest FROM pip_runs WHERE id=?", (run["id"],)).fetchone()[0])["model_settings"]["max_turns"]

    def test_a_computer_gives_a_pip_thirty_steps_in_its_tasks_and_chats(self):
        from dgc import pip_chat
        from dgc.pip_chat_options import validate_manifest
        pip = self.store.create(self.registry.personal()["id"], "Shopper", "Shop for me", "local-console")
        before = self.store.enqueue(pip["id"], "before", "local-console", self.cfg)
        self.assertEqual(self.steps(before), pips.STEPS)
        self.store.cancel(before["id"], "local-console")
        proposal = self.store.propose(pip["id"], 1, {"computer_plan": PLAN}, "local-console")
        self.store.accept(pip["id"], proposal["id"], 1, "local-console")
        after = self.store.enqueue(pip["id"], "after", "local-console", self.cfg)
        self.assertEqual(self.steps(after), pips.COMPUTER_STEPS)
        self.store.cancel(after["id"], "local-console")
        sent = pip_chat.send(self.store, pip["id"], "Search Google for DGC Pips", "chat-1", "local-console", self.cfg,
                             chat_options={"context_size": 8192, "thinking": "off"})
        self.assertEqual(self.steps(sent["run"]), pips.COMPUTER_STEPS)
        manifest = json.loads(self.registry.db.execute("SELECT manifest FROM pip_runs WHERE id=?", (sent["run"]["id"],)).fetchone()[0])
        self.assertEqual(validate_manifest(manifest), {"context_size": 8192, "thinking": "off"}, "a chat with reply options still validates")

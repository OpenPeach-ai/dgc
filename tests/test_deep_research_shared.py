"""Deep research is ONE module every surface runs (0.52, "one capability, one module"): ChatDGC's screen, a Work
session's deep_research tool and a Pip's. run_report runs it start to finish with nobody to edit the plan: the plan,
the rounds, the report and its citation check, the line on how it was researched, and the sources it cites.
A stand-in web and model (test_chatdgc_research_loop's); no network."""
import threading
import unittest

from dgc import deep_research
from test_chatdgc_research_loop import Model, Stand


class OneModule(unittest.TestCase):
    def test_chatdgc_research_is_the_shared_module(self):
        from dgc.chatdgc import research
        self.assertIs(research, deep_research, "the old name is the same module, so a change reaches every surface")


class RunReport(Stand):
    def report(self, **kwargs):
        heard = []
        out = deep_research.run_report(
            "Home loans in Pune", client_for=lambda: Model(self.world), room=32768, search=self.web.search,
            fetch=self.web.fetch, progress=heard.append, **kwargs)
        return out, heard

    def test_it_plans_reads_writes_and_checks_with_nobody_to_edit_the_plan(self):
        out, heard = self.report(depth="quick")
        kinds = [c["kind"] for c in self.world["calls"]]
        self.assertEqual(kinds[0], "plan", "a plan first")
        self.assertIn("write", kinds)
        self.assertIn("check", kinds, "every citation checked, as in ChatDGC")
        self.assertEqual(out["status"], "done")
        self.assertIn("Rates start at 7.5% [1]", out["report"])
        self.assertTrue(out["how"].startswith("How this was researched:"))
        self.assertEqual([s["n"] for s in out["sources"]], [1, 2], "the sources it cites, numbered as cited")
        self.assertTrue(all(s["url"].startswith("https://") and s["title"] for s in out["sources"]))
        self.assertEqual(out["plan"]["title"], "Home loans in Pune")
        self.assertTrue(heard and all(isinstance(line, str) and line for line in heard), "progress in plain words")

    def test_the_depth_bounds_the_reading(self):
        out, _ = self.report(depth="quick")
        self.assertLessEqual(out["read"], deep_research.depths(32768)["quick"]["pages"])
        self.assertEqual(out["depth"], "quick")
        out, _ = self.report(depth="no such depth")
        self.assertEqual(out["depth"], deep_research.DEFAULT_DEPTH, "an unknown depth is the default")

    def test_a_stop_ends_it_with_what_it_found(self):
        cancel = threading.Event()
        self.web.on_fetch = lambda url: cancel.set()
        with self.assertRaises(deep_research.ResearchError) as raised:
            self.report(depth="quick", cancel=cancel)
        self.assertIn("Stopped", str(raised.exception))

    def test_a_window_too_small_is_refused_before_anything_runs(self):
        with self.assertRaises(deep_research.ResearchError):
            deep_research.run_report("x", client_for=lambda: Model(self.world), room=8192, search=self.web.search,
                                     fetch=self.web.fetch)
        self.assertEqual(self.world["calls"], [], "nothing asked of the model")

    def test_tool_text_gives_the_report_and_its_sources_as_one_reply(self):
        out, _ = self.report(depth="quick")
        text = deep_research.tool_text(out)
        self.assertIn("Rates start at 7.5% [1]", text)
        self.assertIn("Sources:", text)
        self.assertIn("[1] ", text)
        self.assertIn(out["sources"][0]["url"], text)
        self.assertIn("How this was researched", text)


class Schema(unittest.TestCase):
    def test_one_tool_schema_for_every_surface(self):
        schema = deep_research.TOOL_SCHEMA
        self.assertEqual(schema["function"]["name"], "deep_research")
        params = schema["function"]["parameters"]
        self.assertEqual(params["required"], ["question"])
        self.assertEqual(set(params["properties"]["depth"]["enum"]), set(deep_research.DEPTHS))


class Window(unittest.TestCase):
    """The window a Work session's or a Pip's research works in (room_for), as ChatDGC decides it: on a model hosted
    elsewhere a bigger window costs none of the user's memory, so up to HOSTED_WINDOW; on this machine, never more
    than the window it already runs in (32k when none is set)."""

    def client(self, model="m", base="http://127.0.0.1:11434/v1", context=0, limit=262144):
        from types import SimpleNamespace
        return SimpleNamespace(model=model, base_url=base, context_size=context, model_context_limit=lambda: limit)

    def test_a_model_on_this_machine_keeps_its_window(self):
        self.assertEqual(deep_research.room_for(self.client(context=65536)), 65536)
        self.assertEqual(deep_research.room_for(self.client()), deep_research.LOCAL_WINDOW, "none set: 32k, not 128k")
        self.assertEqual(deep_research.room_for(self.client(base="http://gpu-box.local:11434")), deep_research.LOCAL_WINDOW)

    def test_a_hosted_model_reads_with_a_bigger_window(self):
        self.assertEqual(deep_research.room_for(self.client(model="deepseek-v4.1-flash:cloud")), deep_research.HOSTED_WINDOW)
        self.assertEqual(deep_research.room_for(self.client(base="https://api.example.com/v1", limit=65536)), 65536)
        self.assertEqual(deep_research.room_for(self.client(base="https://api.example.com/v1", context=200000)), 200000)

    def test_hosted_is_the_one_reading_chatdgc_uses(self):
        self.assertTrue(deep_research.hosted(self.client(base="https://api.example.com/v1")))
        self.assertFalse(deep_research.hosted(self.client(base="http://192.168.1.20:11434")))
        self.assertTrue(deep_research.hosted(self.client(model="x-cloud")))



class WhatTheScreenIsTold(unittest.TestCase):
    """A Reel take (1 Dec, ChatDGC deep research): a page that couldn't be read was named by the address DGC connected to
    ("403 ... for url: https://52.178.195.79/..."), and before the first page was read the screen only had the pages
    being fetched to count."""

    def test_why_a_page_was_skipped_is_said_in_words_never_by_address(self):
        class Refused(Exception):
            response = type("R", (), {"status_code": 403})()
        cases = ((Refused("403 Client Error: Forbidden for url: https://52.178.195.79/en/pub"), "the site refused it (403)"),
                 (Exception("404 Client Error: Not Found for url: https://1.2.3.4/x"), "it isn't there any more (404)"),
                 (Exception("503 Server Error: Unavailable for url: https://1.2.3.4/x"), "the site failed (503)"),
                 (TimeoutError("read timed out"), "it took too long"),
                 (Exception("Connection refused to 10.0.0.5:443 via https://10.0.0.5/abc"), "it couldn't be reached"),
                 (Exception("Page too large: 12 MB at https://1.2.3.4/x"), "Page too large: 12 MB"))
        for exc, said in cases:
            with self.subTest(said=said):
                words = deep_research._why_unread(exc)
                self.assertEqual(words, said)
                self.assertNotRegex(words, r"\d+\.\d+\.\d+\.\d+|https?://")

    def test_a_column_only_the_citation_marks_filled_goes_with_them(self):
        report = ("| Year | Price | Source basis |\n|---|---|---|\n| 2010 | $2.21/W | [4] |\n| 2024 | $0.13/W | [3][5] |\n\n"
                  "| Year | Price |\n|---|---|\n| 2010 | $2.21/W [4] |")
        out = deep_research.uncited(report, [{"n": n} for n in (3, 4, 5)])
        first, second = out.split("\n\n")
        self.assertEqual(first, "| Year | Price |\n| --- | --- |\n| 2010 | $2.21/W |\n| 2024 | $0.13/W |")
        self.assertEqual(second, "| Year | Price |\n|---|---|\n| 2010 | $2.21/W |", "a table with nothing emptied is as written")
        self.assertEqual(deep_research.uncited("| a | b |\n|---|---|\n| 1 |  |", [{"n": 1}]), "| a | b |\n|---|---|\n| 1 |  |",
                         "a column empty as written stays")

    def test_the_screen_counts_pages_read_from_the_start(self):
        run = object.__new__(deep_research.Research)
        run.lock, run.state, run.started = threading.Lock(), {"read": ["a", "b", "c", "d"], "plan": {}}, None
        run._seconds = lambda: 0
        shown = run.snapshot()
        self.assertEqual((shown["reads"], shown["opened"]), (4, 0), "4 being fetched, none read yet")

if __name__ == "__main__":
    unittest.main()

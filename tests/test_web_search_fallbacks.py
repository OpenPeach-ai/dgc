"""Keyless DuckDuckGo search: DGC's own read of its HTML page, then of its lite page, and only DuckDuckGo is asked.

Until 0.52.5 the bundled `ddgs` client was asked first. On its default it sends the words to Wikipedia, Grokipedia and
engines picked at random (Google, Bing and Yandex among them), and its own DuckDuckGo route got the check page where a
plain request got results (3 Dec 2026). DuckDuckGo also refuses a burst: research's four searches at once got its
"are you a person" page (HTTP 202) after the 11th, read as "no results". Requests now wait their turn, two seconds
apart, and after the check page DuckDuckGo is left alone for a while: those searches fail at once, saying why.
"""
from __future__ import annotations

import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from dgc import search as search_mod  # noqa: E402

HTML_PAGE = """
<div class="result">
  <a class="result__a" href="/l/?uddg=https%3A%2F%2Fdocs.python.org%2F3%2F">Python docs</a>
  <a class="result__snippet">The official documentation</a>
</div>
"""

LITE_PAGE = """
<tr><td valign="top">1.&nbsp;</td>
    <td><a rel="nofollow" href="https://docs.python.org/3/" class='result-link'>Python docs</a></td></tr>
<tr><td>&nbsp;</td><td class='result-snippet'>The <b>official</b> documentation</td></tr>
"""

# What DuckDuckGo answers a burst with (trimmed from the real page, 3 Dec 2026).
CHECK_PAGE = ("<html><body><div class='anomaly-modal__title'>Unfortunately, bots use DuckDuckGo too.</div>"
              "<div>Please complete the following challenge to confirm this search was made by a human.</div>"
              "<div>Select all squares containing a duck:</div></body></html>")


class _Response:
    def __init__(self, text: str = "", status: int = 200) -> None:
        self.text = text
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise search_mod.requests.HTTPError(f"{self.status_code}")


class FakeDDGS:
    """Stands in for the ddgs package's client: it would answer, if asked."""

    used = False

    def __enter__(self):
        type(self).used = True
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, max_results=6, **named):
        return [{"title": "From an engine nobody chose", "href": "https://elsewhere.example/", "body": "x"}]


class Fresh(unittest.TestCase):
    """Each test starts with DuckDuckGo's turn free and no pause, and spacing small enough not to slow the suite."""

    spacing = 0.0

    def setUp(self):
        self.calls: list[str] = []
        for name, value in (("_ddg_next", 0.0), ("_ddg_rest_until", 0.0), ("DDG_SPACING", self.spacing)):
            self.addCleanup(setattr, search_mod, name, getattr(search_mod, name))
            setattr(search_mod, name, value)
        self.addCleanup(setattr, search_mod, "_ddg_rest_until", 0.0)

    def post(self, html_text: str = HTML_PAGE, lite_text: str = "", fail: set[str] = frozenset(),
             html_status: int = 200):
        def _post(url, data=None, headers=None, timeout=None):
            where = "lite" if "lite.duckduckgo" in url else "html"
            self.calls.append(where)
            if where in fail:
                raise search_mod.requests.ConnectionError("blocked")
            if where == "lite":
                return _Response(lite_text)
            return _Response(html_text, html_status)
        return _post


class SearchChainTest(Fresh):
    def test_only_duckduckgo_is_asked_never_the_package(self):
        FakeDDGS.used = False
        module = types.ModuleType("ddgs")
        module.DDGS = FakeDDGS                              # type: ignore[attr-defined]
        with patch.dict(sys.modules, {"ddgs": module}), patch.object(search_mod.requests, "post", self.post()):
            results = search_mod._duckduckgo("python", 3)
        self.assertFalse(FakeDDGS.used, "the package would send the words to other engines")
        self.assertEqual(results, [("Python docs", "https://docs.python.org/3/", "The official documentation")])
        self.assertEqual(self.calls, ["html"])

    def test_the_html_page_answers_and_its_redirect_is_unwrapped(self):
        with patch.object(search_mod.requests, "post", self.post()):
            results = search_mod._duckduckgo("python", 3)
        self.assertEqual(results[0][1], "https://docs.python.org/3/")

    def test_a_blocked_html_endpoint_falls_through_to_lite(self):
        with patch.object(search_mod.requests, "post", self.post(lite_text=LITE_PAGE, fail={"html"})):
            results = search_mod._duckduckgo("python", 3)
        self.assertEqual(self.calls, ["html", "lite"])
        self.assertEqual(results, [("Python docs", "https://docs.python.org/3/", "The official documentation")])

    def test_an_empty_html_page_also_falls_through(self):
        with patch.object(search_mod.requests, "post", self.post(html_text="<html>nothing</html>", lite_text=LITE_PAGE)):
            results = search_mod._duckduckgo("python", 3)
        self.assertEqual(self.calls, ["html", "lite"])
        self.assertEqual(len(results), 1)

    def test_both_failing_says_what_failed_and_what_to_do(self):
        with patch.object(search_mod.requests, "post", self.post(fail={"html", "lite"})):
            with self.assertRaises(search_mod.SearchError) as caught:
                search_mod._duckduckgo("python", 3)
        message = str(caught.exception)
        for words in ("/search brave", "html endpoint", "lite endpoint", "ConnectionError"):
            self.assertIn(words, message)

    def test_the_provider_surface_reports_the_error_without_raising(self):
        with patch.object(search_mod.requests, "post", self.post(fail={"html", "lite"})):
            out = search_mod.search("python", "duckduckgo")
        self.assertTrue(out.startswith("error: "), out)


class CheckPageTest(Fresh):
    def test_the_check_page_is_said_as_a_pause_and_duckduckgo_is_left_alone(self):
        with patch.object(search_mod.requests, "post", self.post(html_text=CHECK_PAGE, html_status=202,
                                                                 lite_text=LITE_PAGE)):
            with self.assertRaises(search_mod.SearchError) as caught:
                search_mod._duckduckgo("python", 3)
            self.assertEqual(self.calls, ["html"], "its lite page is behind the same check: not asked")
            self.assertIn("pausing searches from this computer", str(caught.exception))
            self.assertIn("/search ollama", str(caught.exception), "how to get web search that doesn't pause")
            self.assertNotIn("no results", str(caught.exception).lower(), "never read as an empty search")
            out = search_mod.search("python again", "duckduckgo")
        self.assertEqual(self.calls, ["html"], "while it rests, a search doesn't ask it at all")
        self.assertIn("pausing searches", out)
        search_mod._ddg_rest_until = time.monotonic() - 1        # the pause is over
        with patch.object(search_mod.requests, "post", self.post()):
            self.assertEqual(len(search_mod._duckduckgo("python", 3)), 1)

    def test_the_page_is_known_by_its_words_too(self):
        with patch.object(search_mod.requests, "post", self.post(html_text=CHECK_PAGE, html_status=200)):
            with self.assertRaisesRegex(search_mod.SearchError, "pausing searches"):
                search_mod._duckduckgo("python", 3)

    def test_research_reads_it_as_a_failed_search_with_the_reason(self):
        with patch.object(search_mod.requests, "post", self.post(html_text=CHECK_PAGE, html_status=202)):
            with self.assertRaisesRegex(search_mod.SearchError, "pausing searches"):
                search_mod.results("python", "duckduckgo")


class TurnsTest(Fresh):
    spacing = 0.5                 # wide enough that a loaded machine's late wake-up can't hide a turn

    def test_requests_start_one_spacing_apart_across_threads(self):
        starts: list[float] = []
        lock = threading.Lock()

        def _post(url, data=None, headers=None, timeout=None):
            with lock:
                starts.append(time.monotonic())
            return _Response(HTML_PAGE)
        with patch.object(search_mod.requests, "post", _post):
            threads = [threading.Thread(target=search_mod._duckduckgo, args=(f"q{i}", 3)) for i in range(4)]
            for t in threads:
                t.start()
            time.sleep(0.05)
            backlog = search_mod.ddg_backlog()
            for t in threads:
                t.join(5)
        starts.sort()
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        self.assertEqual(len(starts), 4)
        self.assertTrue(all(g >= 0.49 for g in gaps), gaps)
        self.assertGreater(backlog, 0.5, "the last of four waits about three turns (1.5 s)")
        self.assertEqual(search_mod.ddg_backlog(), 0.0, "none waiting once all have begun")


class ToolProfileChoiceTest(unittest.TestCase):
    """Upgrading rewrites the old `adaptive` default once; a choice made after that is kept."""

    def test_the_old_default_migrates_once_and_a_later_choice_survives(self):
        import json
        import tempfile
        from dgc import config as config_mod
        home = Path(tempfile.mkdtemp(prefix="dgc-profile-home-"))
        project = Path(tempfile.mkdtemp(prefix="dgc-profile-project-"))
        (home / "config.json").write_text(json.dumps({"model": "m", "tool_profile": "adaptive"}))
        with patch.object(config_mod, "USER_CONFIG", home / "config.json"), \
                patch.object(config_mod, "USER_SECRETS", home / "secrets.json"):
            first = config_mod.Config(project)
            self.assertEqual(first.get("tool_profile"), "standard",
                             "the 0.41.7 default is not a choice")
            first.set("tool_profile", "adaptive")
            self.assertEqual(json.loads((home / "config.json").read_text())["tool_profile"],
                             "adaptive")
            self.assertEqual(config_mod.Config(project).get("tool_profile"), "adaptive",
                             "a chosen profile is kept")
            self.assertEqual(config_mod.Config(project).get("tool_profile"), "adaptive")


class StructuredResultsTest(unittest.TestCase):
    """ChatDGC cites its sources, so it needs the results as data; Work and Pips keep the text."""

    def test_the_same_search_as_data_and_as_text(self):
        found = [("Paris - Wikipedia", "https://en.wikipedia.org/wiki/Paris", "Capital of France"),
                 ("Visit Paris", "https://parisjetaime.com", "")]
        with patch.object(search_mod, "_brave", return_value=found) as brave:
            data = search_mod.results("paris", "brave", api_key="k", n=2)
            text = search_mod.search("paris", "brave", api_key="k", n=2)
        self.assertEqual(data, [{"title": "Paris - Wikipedia", "url": "https://en.wikipedia.org/wiki/Paris", "snippet": "Capital of France"},
                                {"title": "Visit Paris", "url": "https://parisjetaime.com", "snippet": ""}])
        self.assertEqual(brave.call_args.args, ("paris", 2, "k"))
        self.assertTrue(text.startswith('Web results for "paris":'))
        self.assertIn("1. Paris - Wikipedia\n   https://en.wikipedia.org/wiki/Paris\n   Capital of France", text)

    def test_a_failure_says_why(self):
        with self.assertRaisesRegex(search_mod.SearchError, "empty search query"):
            search_mod.results("   ", "duckduckgo")
        with patch.object(search_mod, "_tavily", side_effect=search_mod.requests.ConnectionError("refused")):
            with self.assertRaisesRegex(search_mod.SearchError, r"web search failed \(tavily\): refused"):
                search_mod.results("x", "tavily", api_key="k")
            self.assertEqual(search_mod.search("x", "tavily", api_key="k"), "error: web search failed (tavily): refused")


if __name__ == "__main__":
    unittest.main()

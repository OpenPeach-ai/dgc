"""A Pip's Terminal in careful mode keeps the browser's rule, and says why when it can't go somewhere (0.52.3).

Live on 29 Nov a Personal Pip at Do it all with careful mode on (the default) and no sites yet ran pip, git, micromamba
and npm in its Terminal: DGC's proxy refused GitHub, PyPI, conda, npm and Ubuntu with a bare "403 Forbidden", while its
browser opened new sites as routine. The Pip told the user the network blocked GitHub and PyPI, and kept that in its
notes. Now the Terminal follows the browser: at Approve for me or Do it all a public site it hasn't used yet is reached
and kept on its record; at Ask a refused site is an Allow card, the Pip is told it is careful mode and never the
network, and once the user allows it the Pip runs the command again.
"""
import types
import unittest
from unittest.mock import patch

from dgc import pip_chat, pip_computer, pip_computer_box
from dgc.pip_computer import Host


def computer(level, sites=()):
    held, kept = [], []
    host = types.SimpleNamespace(level=level, sites=set(sites), _terminal_new=None, held=held, kept=kept)
    host._careful_hold = lambda kind, summary, *a, **k: held.append((kind, summary)) or pip_computer.SITE_HELD
    return host


def public(host, port, **kw):
    return ["140.82.112.3"] if port in (80, 443) else []


class TerminalCareful(unittest.TestCase):
    def setUp(self):
        started = patch.object(pip_computer_box, "public_addresses", public)
        started.start()
        self.addCleanup(started.stop)

    def test_at_ask_it_reaches_the_users_sites_and_nothing_new(self):
        host = computer("ask", {"github.com"})
        policy = Host._terminal_policy(host)
        self.assertEqual(policy("api.github.com", 443), ["140.82.112.3"], "a site the user allowed")
        self.assertEqual(policy("pypi.org", 443), [], "a new one is refused at Ask")
        self.assertEqual(host._terminal_new, set(), "and nothing is kept")

    def test_at_do_it_all_a_new_public_site_is_reached_and_kept_on_its_record(self):
        for level in ("approve", "full"):
            with self.subTest(level=level):
                host = computer(level)
                policy = Host._terminal_policy(host)
                self.assertEqual(policy("files.pythonhosted.org", 443), ["140.82.112.3"])
                self.assertEqual(policy("pypi.org", 443), ["140.82.112.3"])
                recorded = []
                with patch.object(Host, "_level_record", lambda self, summary, what, ref: recorded.append((summary, ref))):
                    said = Host._terminal_sites(host, "pip install mido", [])
                self.assertEqual(said, "", "nothing to say: it went")
                self.assertEqual(host.sites, {"pythonhosted.org", "pypi.org"}, "its sites from now on, as the browser's")
                self.assertEqual(sorted(r[0]["site"] for r in recorded), ["pypi.org", "pythonhosted.org"])
                self.assertTrue(all(r[0]["terminal"] is True and r[0]["kind"] == "site" and r[1] == pip_computer.LEVEL_REF + r[0]["site"]
                                    for r in recorded), "kept on its record like the browser's first visit")
                self.assertEqual(host.held, [], "no card at its level")

    def test_at_ask_a_refused_site_is_an_allow_card_and_the_pip_hears_why(self):
        host = computer("ask")
        said = Host._terminal_sites(host, "pip install mido && git clone https://github.com/x/y",
                                    ["github.com", "api.github.com", "pypi.org", "files.pythonhosted.org", "conda.anaconda.org"])
        self.assertEqual([s["site"] for _, s in host.held], ["github.com", "pypi.org", "anaconda.org"],
                         "one card a site (its companions on it: pythonhosted.org rides on pypi.org's), three at most")
        self.assertEqual([s.get("also") for _, s in host.held], [["githubusercontent.com"], ["pythonhosted.org"], ["mamba.pm"]])
        for kind, summary in host.held:
            self.assertEqual(kind, "site")
            self.assertIs(summary["terminal"], True)
            self.assertEqual(summary["page"], "", "no page: it was the Terminal")
            self.assertIn("pip install mido", summary["command"])
        self.assertIn("Careful mode: your Terminal reaches only the sites the user has allowed for you", said)
        self.assertIn("Your network is fine: never say it is blocked or keep that in your notes", said)
        self.assertIn("github.com, pypi.org, anaconda.org", said)
        self.assertIn("run the command again", said)

    def test_one_card_covers_a_site_and_the_companions_its_tool_needs(self):
        host = computer("ask")
        Host._terminal_sites(host, "pip install mido", ["pypi.org"])
        [(_, card)] = host.held
        self.assertEqual((card["site"], card["also"]), ("pypi.org", ["pythonhosted.org"]),
                         "pip reads pypi.org and downloads from pythonhosted.org: one Allow, not two rounds")
        host = computer("ask", {"pythonhosted.org"})
        Host._terminal_sites(host, "pip install mido", ["pypi.org"])
        self.assertNotIn("also", host.held[0][1], "a companion it already has isn't asked again")
        host = computer("ask")
        Host._terminal_sites(host, "git clone", ["github.com", "githubusercontent.com"])
        self.assertEqual([c["site"] for _, c in host.held], ["github.com"], "a companion on a card gets no card of its own")

    def test_after_allow_the_pip_hears_both(self):
        told = []
        summary = {"kind": "site", "site": "pypi.org", "host": "pypi.org", "path": "/", "page": "", "terminal": True,
                   "also": ["pythonhosted.org"], "command": "pip install mido", "method": "GET"}
        with patch.object(pip_chat, "_owed_turn", lambda store, pip, text, *a, **k: told.append(text)), \
                patch.object(pip_chat, "_computer_conversation", lambda store, action: None):
            pip_chat.continue_after_computer(None, "pip_x", "compact_" + "b" * 32, summary, None)
        self.assertIn("you to visit pypi.org and pythonhosted.org (your Terminal may reach it now", told[0])

    def test_a_site_it_already_has_makes_no_card(self):
        host = computer("ask", {"github.com"})
        self.assertEqual(Host._terminal_sites(host, "git pull", ["github.com"]), "")
        self.assertEqual(host.held, [])

    def test_once_allowed_the_pip_is_told_to_run_the_command_again(self):
        told = []
        summary = {"kind": "site", "site": "pypi.org", "host": "pypi.org", "path": "/", "page": "", "terminal": True,
                   "command": "pip install mido", "method": "GET"}
        with patch.object(pip_chat, "_owed_turn", lambda store, pip, text, *a, **k: told.append(text)), \
                patch.object(pip_chat, "_computer_conversation", lambda store, action: None):
            pip_chat.continue_after_computer(None, "pip_x", "compact_" + "a" * 32, summary, None)
        self.assertIn("you to visit pypi.org (your Terminal may reach it now: run that command again: pip install mido)", told[0])

    def test_the_refusal_itself_says_careful_mode_and_never_the_network(self):
        # Said where it matters, in the step's answer (the computer's notice keeps its size budget).
        said = pip_computer.TERMINAL_SITES_HELD.format(sites="pypi.org")
        self.assertIn("Careful mode", said)
        self.assertIn("Your network is fine: never say it is blocked or keep that in your notes", said)


if __name__ == "__main__":
    unittest.main()

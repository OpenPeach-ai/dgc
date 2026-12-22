"""A Pip draws Generative UI cards in its chat (0.52.3).

The editor renders a ```dgc-ui card in a Pip's reply, and an editor chat's run is pinned generative_ui_supported, but
a native Pip's own system prompt never said the card exists: asked to "put that audit in a card", it answered with its
question buttons (offer_choices) or a checklist (29 Nov captures). Only subscription Pips heard it, appended to their
CLI's instructions. Now every Pip's editor chat hears it once, in the Pip's own words: without the Work-only line about
reading Pips with use_pips, and with what a card is for next to what offer_choices is for.
"""
import json
import os
import unittest
from unittest.mock import patch

from dgc import genui_prompt, pip_chat, pips
from tests import test_pip_brain   # its Turns harness, by module: importing the class would rerun its tests here
from tests.test_pip_eyes import catalog_setup

CARD_WORDS = "# Optional DGC interactive answer"
CARD = ('Here is the audit.\n\n```dgc-ui\n{"version":"1","title":"Audit","blocks":[{"type":"metrics","items":'
        '[{"label":"Files","value":"12"}]}]}\n```')


class NativePip(unittest.TestCase):
    setUp = catalog_setup

    def turn(self, replies, *, actor="editor-user", text="put that audit in a card", folder=False):
        from dgc.llm import ChatResult, LLMClient
        where = self.workspace["id"] if folder else self.registry.personal()["id"]
        pip = self.store.create(where, "Auditor", None, "editor-user", pip_type="rook" if folder else "lens",
                                model_choice={"mode": "model", "model": "deepseek-v4.1-flash:cloud"})
        run = pip_chat.send(self.store, pip["id"], text, "k-" + os.urandom(3).hex(), actor, self.cfg)["run"]
        manifest = json.loads(self.registry.db.execute("SELECT manifest FROM pip_runs WHERE id=?", (run["id"],)).fetchone()[0])
        seen, queue = [], list(replies)

        def chat(client, messages, tools=None, **kwargs):
            seen.append({"messages": json.loads(json.dumps(messages, default=str)), "tools": tools})
            return ChatResult(content=queue.pop(0))
        with patch.dict(os.environ, {"DGC_SESSION_POLICY": pips._json(pips.native_policy(personal=not folder))}), \
                patch.object(LLMClient, "chat", chat), patch("dgc.agent.discover_skills", return_value={}), \
                patch("dgc.agent.load_memories", side_effect=AssertionError("No ambient memory")):
            result = pips.execute_native(self.cfg, self.root, manifest, lambda e: None)
        system = "\n".join(m["content"] for m in seen[0]["messages"]
                           if m["role"] == "system" and isinstance(m["content"], str))
        return result, system, manifest

    def test_an_editor_chat_hears_the_card_words_once_in_a_pips_own_words(self):
        _, system, manifest = self.turn(["Here it is."])
        self.assertIs(manifest["generative_ui_supported"], True)
        self.assertEqual(system.count(CARD_WORDS), 1)
        self.assertIn("fenced `dgc-ui` JSON block", system)
        self.assertNotIn("use_pips", system, "a Pip has no use_pips: that line is Work's")

    def test_a_folder_pips_chat_hears_them_too(self):
        _, system, manifest = self.turn(["Here it is."], folder=True)
        self.assertIs(manifest["generative_ui_supported"], True)
        self.assertIn("You are a DGC Pip that works in one of the user's project folders.", system)
        self.assertEqual(system.count(CARD_WORDS), 1)
        self.assertIn("there is no card tool", system)

    def test_the_words_tell_its_question_buttons_from_a_card(self):
        _, system, _ = self.turn(["Here it is."])
        self.assertIn("there is no card tool", system, "its other cards come from tools; this one it writes itself")
        self.assertIn("Write the block as text inside your reply", system)
        self.assertIn("Never say you can't make a card, and never answer with offer_choices or a checklist instead", system)
        self.assertIn("offer_choices is something else: buttons for a question you are asking", system)

    def test_its_example_is_a_card_dgc_draws(self):
        import re
        example = re.search(r"```dgc-ui\n(.*?)\n```", genui_prompt.PIP_GUIDANCE, re.S)
        card = json.loads(example.group(1))
        self.assertEqual(card["version"], "1")
        self.assertEqual([b["type"] for b in card["blocks"]], ["steps", "choices"])
        self.assertTrue(all(isinstance(v, str) for b in card["blocks"] for item in b["items"] for v in item.values()),
                        "every value a short string, as the words say")

    def test_a_terminal_chat_hears_no_card_words(self):
        _, system, manifest = self.turn(["Here it is."], actor="local-console")
        self.assertIs(manifest["generative_ui_supported"], False)
        self.assertNotIn(CARD_WORDS, system)
        self.assertNotIn("dgc-ui", system)

    def test_the_card_it_writes_reaches_the_chat_as_written(self):
        result, _, _ = self.turn([CARD])
        self.assertIn("```dgc-ui", result["text"])
        self.assertIn('"title":"Audit"', result["text"])

    def test_work_keeps_its_own_words(self):
        self.assertIn("use_pips", genui_prompt.GUIDANCE)
        self.assertTrue(genui_prompt.PIP_GUIDANCE.startswith(genui_prompt.GUIDANCE.split("For a project-wide")[0]))


class SubscriptionPip(unittest.TestCase):
    setUp, act, turn = test_pip_brain.Turns.setUp, test_pip_brain.Turns.act, test_pip_brain.Turns.turn

    def test_its_cli_hears_the_card_words_once(self):
        _, seen, _ = self.turn("codex", [{"say": "Here it is."}], text="put that audit in a card", computer=False)
        self.assertEqual(seen["system"].count(CARD_WORDS), 1, "the Pip's prompt carries them; DGC adds no second copy")
        self.assertIn("there is no card tool", seen["system"])
        self.assertNotIn("use_pips", seen["system"])


if __name__ == "__main__":
    unittest.main()

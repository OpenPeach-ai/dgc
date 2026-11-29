"""redact_text remembers long strings (0.52.3).

Every session save redacts the whole transcript again. In a 118 MB session (1,241 messages, 46,600 strings) that was
2.2 s of regex work on each small change, and a goal's Clear in the editor waited on it until its 10 s timer said
"DGC timed out waiting for goal_changed" (reported 29 Nov). The result is a pure function of the text and the secrets,
and a str never changes, so long strings are remembered: the same answers, no regex work the second time, emptied
whenever the secrets change, and bounded.
"""
import unittest
from unittest.mock import patch

from dgc import redaction

KEY = "sk-live-" + "q7Zp" * 10
TEXTS = [
    "plain words " * 40,
    f"the key is {KEY} and more " * 20,
    "clone https://user:hunter2hunter2@example.com/repo.git then build " * 12,
    "Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789ABCD " * 10,
    '{"api_key": "abcd1234abcd1234abcd1234", "name": "shop"} ' * 12,
    "export OPENAI_API_KEY=abcd1234abcd1234abcd1234abcd ; " * 12,
    "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U " * 6,
    "-----BEGIN PRIVATE KEY-----\nMIIBVQIBADANBgkqhkiG9w0BAQEFAASCAT8wggE7AgEAAkEA\n-----END PRIVATE KEY-----\n" * 5,
    "already [REDACTED] here " * 30,
]


class RedactionCache(unittest.TestCase):
    def setUp(self):
        redaction._REDACT_CACHE.clear()
        redaction._REDACT_CACHE_SECRETS, redaction._REDACT_CACHE_CHARS = (), 0
        self.addCleanup(redaction._REDACT_CACHE.clear)

    def test_the_same_answers_as_without_it(self):
        for text in TEXTS:
            with self.subTest(text=text[:30]):
                first = redaction.redact_text(text, (KEY,))
                again = redaction.redact_text(text, (KEY,))
                self.assertEqual(first, redaction._redact_text(text, (KEY,)))
                self.assertEqual(again, first)
        self.assertNotIn(KEY, redaction.redact_text(TEXTS[1], [KEY]), "a list of secrets works as a tuple does")

    def test_a_long_string_is_redacted_once(self):
        calls = []
        real = redaction._redact_text
        with patch.object(redaction, "_redact_text", side_effect=lambda v, s=(): calls.append(1) or real(v, s)):
            for _ in range(5):
                for text in TEXTS:
                    redaction.redact_text(text, (KEY,))
        self.assertEqual(len(calls), len(TEXTS), "each long string's regex work happens once")

    def test_a_short_string_is_never_kept(self):
        redaction.redact_text("short " + KEY, (KEY,))
        self.assertEqual(redaction._REDACT_CACHE, {})

    def test_new_secrets_start_it_over(self):
        text = "the new one is zzzz-" + "9" * 30 + " " * 300
        self.assertIn("zzzz-", redaction.redact_text(text, (KEY,)))
        self.assertNotIn("zzzz-" + "9" * 30, redaction.redact_text(text, (KEY, "zzzz-" + "9" * 30)),
                         "a secret added since is redacted, never answered from before")

    def test_it_is_bounded(self):
        with patch.object(redaction, "_REDACT_CACHE_LIMIT", 2000):
            for i in range(20):
                redaction.redact_text(f"{i} " + "x" * 400, (KEY,))
            self.assertLessEqual(redaction._REDACT_CACHE_CHARS, 2000)
            self.assertLessEqual(sum(map(len, redaction._REDACT_CACHE)), 2000)

    def test_a_transcript_redacts_the_same_through_it(self):
        messages = [{"role": "user", "content": TEXTS[i % len(TEXTS)]} if i % 2 == 0 else
                    {"role": "assistant", "content": [{"type": "text", "text": TEXTS[(i + 1) % len(TEXTS)]}]}
                    for i in range(40)]
        first = redaction.redact_messages(messages, (KEY,))
        self.assertEqual(redaction.redact_messages(messages, (KEY,)), first)
        self.assertNotIn(KEY, str(first))


if __name__ == "__main__":
    unittest.main()

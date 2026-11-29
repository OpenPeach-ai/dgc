"""serve.log says which command was slow, and why (0.52.3).

A goal's Clear on a 118 MB session took over 10 s and left no trace of why: serve.log had no timings (reported 29 Nov).
A command that takes 2 s or more now leaves one line: its type only (never its payload), how long it waited for the
command ahead of it, and how long it ran.
"""
import io
import unittest
from unittest.mock import patch

from dgc import headless


class SlowCommandLine(unittest.TestCase):
    def line(self, arrived, ran, done):
        log = io.StringIO()
        with patch.object(headless.time, "monotonic", return_value=done):
            headless._note_slow_command(log, "set_goal", arrived, ran)
        return log.getvalue()

    def test_a_quick_command_leaves_nothing(self):
        self.assertEqual(self.line(100.0, 100.1, 101.9), "")

    def test_a_slow_one_says_its_type_its_wait_and_its_run(self):
        said = self.line(100.0, 108.0, 112.5)
        self.assertIn("slow command 'set_goal': 12.5s", said)
        self.assertIn("8.0s waiting for the command before it, 4.5s running", said)

    def test_never_more_than_the_type(self):
        log = io.StringIO()
        with patch.object(headless.time, "monotonic", return_value=50.0):
            headless._note_slow_command(log, "prompt"[:64], 40.0, 41.0)
        self.assertEqual(log.getvalue().count("\n"), 1)
        self.assertNotIn("text", log.getvalue())


if __name__ == "__main__":
    unittest.main()

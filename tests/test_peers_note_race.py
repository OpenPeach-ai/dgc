"""A peer note read while its writer replaces it is still read (0.52.3).

Every heartbeat and turn boundary replaces a process's note (os.replace). A reader that opened the old note just before
the replace sees its ctime change (the old file lost its name) and read_regular_bytes says "file changed while it was
being read": 0.65% of reads beside a busy writer. peers.others() skipped that note, so the process looked absent, and
where no chat lock can be made another window's Open here took a chat that process still held and it never heard
"moved" (test_chatdgc_held_lock, flaky on a CI runner, 29 Nov). others() reads such a note again.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from dgc import peers


class NoteReadRace(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="dgc-peers-race-"))
        self.notes = self.home / "peers"
        self.notes.mkdir()
        started = patch.object(peers, "peers_dir", return_value=self.notes)
        started.start()
        self.addCleanup(started.stop)
        # A live process that isn't this one, for the note to be about.
        self.child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(self.child.wait)
        self.addCleanup(self.child.kill)
        self.note = {"pid": self.child.pid, "proc_start": peers._proc_start(self.child.pid), "kind": "serve",
                     "heartbeat": time.time(), "chatdgc_take": 1, "chatdgc_held": ["chat_x"], "pad": "x" * 900}

    def write(self, n):
        tmp = self.notes / f".{self.child.pid}.json.{n}.tmp"
        tmp.write_text(json.dumps({**self.note, "n": n, "heartbeat": time.time()}))
        os.replace(tmp, self.notes / f"{self.child.pid}.json")

    def test_a_note_replaced_while_it_is_read_is_never_missing(self):
        self.write(0)
        stop = threading.Event()

        def writer():
            n = 0
            while not stop.is_set():
                n += 1
                self.write(n)
                time.sleep(0.001)          # a thousand replaces a second: far busier than any DGC's note
        thread = threading.Thread(target=writer)
        thread.start()
        try:
            missed, reads, end = 0, 0, time.monotonic() + 3
            while time.monotonic() < end:
                reads += 1
                found = [r for r in peers.others(here=False) if r.get("pid") == self.child.pid]
                missed += 0 if found and found[0].get("chatdgc_held") == ["chat_x"] else 1
        finally:
            stop.set()
            thread.join()
        self.assertGreater(reads, 20, "enough reads to meet the writer's replaces")
        self.assertEqual(missed, 0, f"{missed} of {reads} reads lost a live process's note while it was being replaced")

    def test_a_note_that_never_reads_is_skipped_as_before(self):
        (self.notes / "4242.json").write_text("{not json")
        self.write(0)
        self.assertEqual([r["pid"] for r in peers.others(here=False)], [self.child.pid])


if __name__ == "__main__":
    unittest.main()

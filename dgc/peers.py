"""Other DGC agents working in the same place, and how sure we are they are still there.

DGC spawns a `dgc serve` per window, so two DGCs really can be editing one checkout at the same
time -- and neither knew the other existed.

This is the smallest thing that fixes that: each agent leaves a note saying who and where it is,
and every agent can read the others. No daemon, no port, no protocol change.

The registry is ``~/.dgc/peers/<pid>.json``. NOT ``~/.dgc/agents/`` -- that directory already holds
named agent definitions (``<name>.md``) and must not be mixed with runtime state.

Liveness is deliberately three-valued. A pid alone is not identity: pids are recycled, so a stale
note whose pid now belongs to an unrelated process would otherwise read as a live DGC. The process
start time settles it exactly -- from /proc on Linux, from ``ps`` on macOS, which has no /proc and
where every verdict therefore used to degrade to ``unknown``. Where it cannot be read, the answer
is ``unknown`` and the caller says so, rather than claiming a peer is live or gone on a guess.
"""
from __future__ import annotations

import json
import math
import os
import sys
import subprocess
import threading
import time
from pathlib import Path

# A note older than this is not trusted even if its pid still resolves: the process may have been
# stopped in a way that left the file behind. Heartbeats are written far more often than this.
STALE_AFTER_S = 15 * 60.0
MAX_PEERS = 64                       # a listing bound, not a limit on how many may run
MAX_NOTE_SESSIONS = 32               # one process's chats, listed in its note
MAX_NOTE_BYTES = 1024 * 1024          # bounded even for a full multi-chat note
MAX_RELEASE_BYTES = 8192              # one bounded takeover request or answer
# The note is a slow courtesy, but a takeover ask is someone waiting at a keyboard, so one thread
# serves both: it ticks fast and only re-announces every ANNOUNCE_EVERY ticks. Both frontends read
# these from here -- two copies of a number that must agree is how most of this file's bugs began.
TICK_S = 2.0
ANNOUNCE_EVERY = 30                  # 2.0s x 30 = a 60s note refresh


def peers_dir() -> Path:
    # DGC's own home: an isolated SDK session (DGC_HOME) leaves no note in the account's ~/.dgc (reported 2026-10-14:
    # isolation wins over being seen by the editor's DGC).
    from .config import dgc_home
    return dgc_home() / "peers"


def _staging(directory: Path, name: str) -> Path:
    """A temp file no other writer shares. The heartbeat and a status change write the same note
    from two threads, and two DGCs can ask one holder at once: with one shared temp name a shorter
    record written over a longer one left its tail behind, and the note stopped being JSON."""
    return directory / f".{name}.{os.getpid()}.{threading.get_ident()}.tmp"


def _procfs() -> bool:
    """Same rule dgc.monitors and dgc.install_layout use, including the override.

    DGC_NO_PROCFS=1 forces the ps path, so a Linux test runs exactly what macOS runs instead of
    trusting a mock of it.
    """
    return os.environ.get("DGC_NO_PROCFS") != "1" and os.path.isdir("/proc")


def _ps_field(pid: int, field: str) -> str:
    """One `ps -o <field>=` value for pid; "" when ps cannot answer.

    stdin=DEVNULL, never inherited: under `dgc serve` this process's stdin is the editor protocol
    pipe, and a child that inherits it can steal protocol frames.
    """
    try:
        out = subprocess.run(["ps", "-o", f"{field}=", "-p", str(int(pid))],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=5, env=dict(os.environ, LC_ALL="C"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    return " ".join(out.stdout.split()) if out.returncode == 0 else ""


def _is_zombie(pid: int) -> bool:
    """A process that has exited but not been reaped still answers kill(pid, 0).

    Its parent has not collected it, so it is in the table and signallable while being, in every
    sense that matters here, gone. Without this a killed DGC reads as a live peer.
    """
    if not _procfs():
        # `ps -o stat=` reports Z for a zombie; anything else, including an empty answer for a pid
        # that has gone entirely, is not one.
        return _ps_field(pid, "stat").startswith("Z")
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as handle:
            raw = handle.read()
    except (OSError, ValueError):
        return False
    close = raw.rfind(b")")
    if close == -1:
        return False
    fields = raw[close + 2:].split()
    return bool(fields) and fields[0] == b"Z"


def _proc_start(pid: int) -> str:
    """A stable identity for a running process, so a recycled pid is not mistaken for it.

    Linux: field 22 of /proc/<pid>/stat, the start time in clock ticks. macOS has no /proc, so it
    asks ps for the start time instead -- without it, every verdict on a Mac degraded to
    ``unknown``, and a peer's note could never be told apart from a recycled pid's. Empty when it
    cannot be read on either, which is what makes the verdict ``unknown`` rather than a guess.
    """
    if not _procfs():
        return _ps_field(pid, "lstart")
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as handle:
            raw = handle.read()
    except (OSError, ValueError):
        return ""
    # The comm field is parenthesised and may itself contain spaces or brackets; split after it.
    close = raw.rfind(b")")
    if close == -1:
        return ""
    fields = raw[close + 2:].split()
    return fields[19].decode("ascii", "replace") if len(fields) > 19 else ""


def _alive(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True                  # it exists; it is simply not ours to signal
    except (OSError, ValueError, TypeError):
        return False


def _heartbeat(value) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        stamp = float(value)
    except OverflowError:
        return None
    return stamp if math.isfinite(stamp) else None


def liveness(record: dict, *, now: float | None = None) -> str:
    """``live``, ``stuck``, ``gone`` or ``unknown`` for one peer note. ``stuck``: its process is alive (the same one)
    but its heartbeat stopped: never deleted, because it may still hold a session.

    ``unknown`` is a real answer: it means the note looks current but this platform cannot prove
    the process behind the pid is the one that wrote it.
    """
    if not isinstance(record, dict):
        return "gone"
    pid = record.get("pid")
    if type(pid) is not int or pid <= 0:
        return "gone"
    seen = record.get("heartbeat")
    moment = time.time() if now is None else now
    stamp = _heartbeat(seen)
    if seen is not None and stamp is None:
        return "gone"
    if not _alive(pid) or _is_zombie(pid):
        return "gone"
    recorded = str(record.get("proc_start") or "")
    actual = _proc_start(pid)
    stale = stamp is not None and moment - stamp > STALE_AFTER_S
    if recorded and actual:
        if recorded != actual:
            return "gone"                                  # the pid was recycled
        # The process that wrote it is alive but has stopped refreshing it (13 Nov: a deadlocked turn froze one's
        # heartbeat, and deleting its note hid a process that still held a session). Kept, and said: "stuck".
        return "stuck" if stale else "live"
    return "gone" if stale else "unknown"


# Fields a note's `extra` may not replace: they are what every reader trusts the note by.
_CORE_FIELDS = frozenset({"pid", "proc_start", "kind", "session", "cwd", "project_root",
                          "git_common_dir", "status", "takeover", "heartbeat", "sessions"})


def editor_window() -> str:
    """The editor window that started this process, as the editor named it (DGC_EDITOR_WINDOW), or ""."""
    return str(os.environ.get("DGC_EDITOR_WINDOW") or "").strip()[:64]


def note_dir(owner) -> Path:
    """The peers folder `owner` (a session, a host, a terminal) writes its note in: the one of the DGC
    home it first wrote in, kept on it. A process has one home, so this changes nothing for a person;
    in one process that runs many DGCs in turn (the test suite), a leftover one's heartbeat wrote its
    note into the home of whichever came next, and its cleanup failed on the folder."""
    pinned = getattr(owner, "_peers_note_dir", None)
    if pinned is None:
        pinned = peers_dir()
        try:
            owner._peers_note_dir = pinned
        except Exception:            # noqa: BLE001 -- an owner that takes no attribute writes where it is now
            pass
    return pinned


def announce(*, kind: str, session: str = "", cwd: str = "", project_root: str = "",
             git_common_dir: str = "", status: str = "idle",
             takeover: bool = False, sessions: list | None = None,
             extra: dict | None = None, directory: Path | None = None) -> Path | None:
    """Write (or refresh) this process's note. Returns the path, or None if it could not be left.

    ``sessions`` lists every chat a backend holds, each in its own folder. The top-level fields
    stay the first chat's, so a DGC that predates the list still reads a true note. ``extra`` adds
    fields of the writer's own (a `dgc serve` that can run without a window says where its socket
    is, whether a window is attached, and what it is doing); readers that predate them ignore them.
    ``directory`` is the writer's own (note_dir): when the folder its DGC home was in is gone, the
    note is not left, and nothing of that home is made again.
    """
    try:
        if directory is None:
            directory = peers_dir()
        elif not directory.parent.parent.is_dir():
            return None              # the folder its .dgc was in is gone (a finished test's home)
        directory.mkdir(parents=True, exist_ok=True)
        try:
            directory.chmod(0o700)
        except OSError:
            pass
        pid = os.getpid()
        record = {
            "pid": pid,
            "proc_start": _proc_start(pid),
            "kind": str(kind)[:32],
            "session": str(session)[:4096],      # a path: 128 cut long ones, and they never matched
            "cwd": str(cwd)[:4096],
            "project_root": str(project_root)[:4096],
            "git_common_dir": str(git_common_dir)[:4096],
            "status": str(status)[:32],
            # Whether this build answers a takeover ask at all. A note from an older DGC simply
            # lacks the key, so an asker skips it and says so, instead of waiting on a reply that
            # is never coming.
            "takeover": bool(takeover),
            "heartbeat": time.time(),
        }
        for key, value in (extra or {}).items():
            if isinstance(key, str) and key not in _CORE_FIELDS and len(key) <= 64:
                record[key] = value
        # Which editor window started this process (the editor says so to every `dgc serve` it starts): its own
        # session tabs are never "another DGC" to the person. A terminal's DGC names none.
        window = editor_window()
        if window:
            record["window"] = window
        if sessions:
            record["sessions"] = [
                {"session": str(item.get("session") or "")[:4096],
                 "name": str(item.get("name") or "")[:200],
                 "cwd": str(item.get("cwd") or "")[:4096],
                 "project_root": str(item.get("project_root") or "")[:4096],
                 "git_common_dir": str(item.get("git_common_dir") or "")[:4096],
                 "status": str(item.get("status") or "idle")[:32]}
                for item in sessions[:MAX_NOTE_SESSIONS] if isinstance(item, dict)]
        path = directory / f"{pid}.json"
        tmp = _staging(directory, f"{pid}.json")
        encoded = json.dumps(record, ensure_ascii=True, allow_nan=False).encode("utf-8")
        if len(encoded) > MAX_NOTE_BYTES:
            return None
        tmp.write_bytes(encoded)
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        os.replace(tmp, path)
        return path
    except (OSError, ValueError, TypeError):
        return None                  # a peer note is a courtesy; never fail a turn over one


def withdraw(directory: Path | None = None) -> None:
    """Remove this process's note on a clean exit. A crash leaves it for liveness to judge."""
    try:
        ((directory or peers_dir()) / f"{os.getpid()}.json").unlink()
    except OSError:
        pass


def _places(record: dict) -> list[dict]:
    """The note itself, then every chat it lists: what each one is working on."""
    listed = record.get("sessions")
    extra = [item for item in listed if isinstance(item, dict)] if isinstance(listed, list) else []
    return [record, *extra[:MAX_NOTE_SESSIONS]]


def _same_place(record: dict, project_root: str, git_common_dir: str) -> bool:
    return any(_one_place(place, project_root, git_common_dir) for place in _places(record))


def _one_place(record: dict, project_root: str, git_common_dir: str) -> bool:
    """Whether a peer is working on the same checkout.

    The git common directory is the reliable test, because it is shared by every worktree of one
    repository -- two worktrees of the same repo genuinely do share history and branches. The
    project root is the fallback when git is not involved.
    """
    if git_common_dir and record.get("git_common_dir"):
        return os.path.normpath(str(record["git_common_dir"])) == os.path.normpath(git_common_dir)
    if project_root and record.get("project_root"):
        return os.path.normpath(str(record["project_root"])) == os.path.normpath(project_root)
    return False


def others(*, project_root: str = "", git_common_dir: str = "", here: bool = True,
           now: float | None = None) -> list[dict]:
    """Every other DGC that left a note, newest first, each with a ``liveness`` verdict.

    ``here`` restricts the answer to peers working on the same checkout, which is the only case
    where two agents can tread on each other.
    """
    mine = os.getpid()
    found: list[dict] = []
    try:
        entries = sorted(peers_dir().glob("*.json"))
    except OSError:
        return []
    from .workspace import read_regular_bytes
    for entry in entries[:MAX_PEERS * 4]:
        record = None
        # A note its writer replaces while it is read (os.replace, every heartbeat and turn) reads as "file changed
        # while it was being read": 0.65% of reads beside a busy writer. Skipped, the note's process looked absent, and
        # another window's Open here took a chat that process still held (a flaky CI run, 29 Nov). A fresh read gets
        # the new note, whole; a note that still can't be read after three is skipped as before.
        for attempt in range(3):
            if attempt:
                time.sleep(0.002 * attempt)           # the writer's replace is microseconds; a moment is enough
            try:
                # The account home itself may be a symlink; pin its resolved peer
                # directory while still refusing a symlinked note entry.
                raw, _version = read_regular_bytes(entry.parent.resolve(strict=True) / entry.name,
                                                   maximum=MAX_NOTE_BYTES)
                record = json.loads(raw)
                break
            except (OSError, ValueError, UnicodeError, RuntimeError):
                record = None
        if record is None:
            continue
        if not isinstance(record, dict) or record.get("pid") == mine:
            continue
        verdict = liveness(record, now=now)
        if verdict == "gone":
            try:
                entry.unlink()       # tidy as we go; a gone peer's note helps nobody
            except OSError:
                pass
            continue
        if here and not _same_place(record, project_root, git_common_dir):
            continue
        record["liveness"] = verdict
        found.append(record)
    found.sort(key=lambda r: _heartbeat(r.get("heartbeat")) or 0, reverse=True)
    return found[:MAX_PEERS]


def working(peers: list[dict]) -> list[dict]:
    """The peers that are doing something here. A DGC that is idle with nothing saved in any of its
    chats has changed nothing and is working on nothing: the editor's Sessions list keeps one
    `dgc serve` running (to list sessions and run the Pips), and every session tab beside it used to
    be told "1 other DGC is working in this folder" about it. Dropped only when its note PROVES
    that -- idle, and each chat's session file named and not on disk; a note that says less (an
    older DGC, a chat of this process) still counts."""
    def empty(place: dict) -> bool:
        session = str(place.get("session") or "")
        return bool(session) and os.path.isabs(session) and not os.path.exists(session)

    kept = []
    for peer in peers:
        places = _places(peer)
        if peer.get("status") == "idle" and all(p.get("status", "idle") == "idle" and empty(p) for p in places):
            continue
        kept.append(peer)
    return kept


def model_line(peers: list[dict]) -> str:
    """One line for the model. Empty when nothing is worth saying.

    Deliberately terse and factual. The model is told what is true and what to do about it; it is
    not asked to speculate about what another agent might be doing.
    """
    if not peers:
        return ""
    live = [p for p in peers if p.get("liveness") == "live"]
    unsure = [p for p in peers if p.get("liveness") == "unknown"]
    if not live and not unsure:
        return ""
    parts = []
    if live:
        parts.append(f"{len(live)} other DGC agent{'s' if len(live) != 1 else ''}")
    if unsure:
        parts.append(f"{len(unsure)} that may still be running")
    return ("<dgc-peers>" + " and ".join(parts) + " are working in this same checkout right now. "
            "Do not revert or 'fix' a change you did not make -- it is probably theirs and probably "
            "deliberate. If their work conflicts with yours, stop and tell the user instead of "
            "choosing for them.</dgc-peers>")



def strip_model_line(text: str) -> str:
    """Remove only the generated trailing peer note from human-facing history."""
    import re
    count = r"(?:[1-9][0-9]* other DGC agents?(?: and [1-9][0-9]* that may still be running)?|[1-9][0-9]* that may still be running)"
    # Keep the template coupled to the actual producer; arbitrary user XML stays visible.
    sample = model_line([{"liveness": "live"}])
    suffix = sample.split("1 other DGC agent", 1)[1]
    return re.sub(r"\n\n<dgc-peers>" + count + re.escape(suffix) + r"\s*\Z", "", text)


def _running_a_turn(peer: dict) -> bool:
    """Whether a peer runs a turn now. A note that doesn't say (an older DGC) counts as working."""
    if "status" not in peer:
        return True
    return any(str(place.get("status") or "") == "working" for place in _places(peer))


def _elsewhere(peer: dict) -> bool:
    """Whether a peer is somewhere the person would call "another": never a chat of this same process, and never a
    session tab of the editor window that started this one."""
    if peer.get("pid") == os.getpid():
        return False
    mine = editor_window()
    return not (mine and str(peer.get("window") or "") == mine)


def user_line(peers: list[dict]) -> str:
    """One line for the person. Empty when nothing is worth saying. "Working" only for one running a turn (live test
    14 Nov: four idle tabs read "4 other DGCs are working in this folder"); one that holds a session has it open.
    Nothing is said of this window's own session tabs (user test 24 Nov: a second tab read "1 other DGC has a chat open
    in this folder", as if a stranger were in the folder); the model is still told (model_line). A DGC an editor
    started is "a DGC window"."""
    peers = [p for p in peers if _elsewhere(p)]
    live = [p for p in peers if p.get("liveness") == "live"]
    unsure = [p for p in peers if p.get("liveness") == "unknown"]
    if not live and not unsure:
        return ""
    noun = "DGC window" if all(p.get("window") for p in live + unsure) else "DGC"

    def count(n: int) -> str:
        return f"Another {noun}" if n == 1 else f"{n} other {noun}s"

    if live and not unsure:
        busy = [p for p in live if _running_a_turn(p)]
        open_ = len(live) - len(busy)
        if not busy:
            return f"{count(open_)} {'has' if open_ == 1 else 'have'} a session open in this folder."
        line = f"{count(len(busy))} {'is' if len(busy) == 1 else 'are'} working in this folder"
        return line + (f", and {open_} more {'has' if open_ == 1 else 'have'} a session open." if open_ else ".")
    if unsure and not live:
        return f"{count(len(unsure))} may still be working in this folder."
    return (f"{count(len(live))} {'is' if len(live) == 1 else 'are'} working in this folder, "
            f"and {len(unsure)} more may be.")


# A refusal with no way out is the whole reason this exists: a window whose editor closed mid-turn
# holds the session lease forever, because the watchdog that would end an abandoned backend counts
# "a turn is running" as work worth staying alive for. The registry already knows who is holding
# it, so the asker can name the holder instead of saying "some other window" -- and, when the
# holder is one of ours whose editor has plainly gone, ask it to stand down.
#
# The holder decides. Nothing here forces a lock away, signals a process, or deletes a lease: a
# wrong takeover costs a running turn's work, and the 15-minute self-heal is always the fallback.
RELEASE_ANSWER_WAIT_S = 6.0          # how long an asker waits for a holder to answer
RELEASE_REQUEST_FRESH_S = 30.0       # a request older than this is ignored, not answered

# The two refusals whose WORDING the asking side changes its message for. They live here because
# `dgc serve` writes them and the asking Agent reads them, and matching prose across two modules is
# how the asker ended up telling someone their live window would "be handed over".
REFUSED_ON_SCREEN = "its editor window is on screen"
REFUSED_STILL_CONNECTED = "its editor window is still connected"


def session_key(path) -> str:
    """One spelling of a session file, however a process reached it.

    Two DGCs can name one file two ways: macOS reaches /tmp and /var through symlinks (/private/tmp,
    /private/var), and a home folder can be a symlink too. Compared as written, a terminal's Open here then
    asked a window for "another" session and the window never let go. The resolved real path is the file's
    identity; a part of it that does not exist yet is kept as written."""
    return os.path.normcase(os.path.realpath(os.path.expanduser(str(path))))


def _same_session(record: dict, session: str) -> bool:
    """Whether the note -- or any chat it lists -- holds this session."""
    if not session:
        return False
    want = session_key(session)
    return any(place.get("session") and session_key(place["session"]) == want
               for place in _places(record))


def session_holder(session: str, *, now: float | None = None) -> dict | None:
    """The peer note claiming this saved session, or None.

    Checkout-blind on purpose: a session path identifies a session wherever it is opened from, and
    the holder we need to name may be a terminal in a different directory.
    """
    if not session:
        return None
    found = [record for record in others(here=False, now=now) if _same_session(record, session)]
    # A DGC that says which sessions it has open (its `open_here`, 0.48) lists this one under `chats` when it is the holder
    # and under `viewing` when it only shows it, read-only. A note that says nothing either way (an older DGC) counts.
    stem = os.path.splitext(os.path.basename(str(session)))[0]
    for record in found:
        block = record.get("open_here")
        if isinstance(block, dict) and any(isinstance(chat, dict) and chat.get("session_id") == stem
                                           for chat in (block.get("chats") or [])):
            return record
    for record in found:
        block = record.get("open_here")
        if not isinstance(block, dict) or stem not in (block.get("viewing") or []):
            return record
    return None


def describe_holder(record: dict, session: str = "") -> str:
    """Name the holder for a person: who, where, and what it appears to be doing.

    With `session`, where and what are the chat that holds it. A note's top level is the agent on
    screen (a terminal) or the first chat (dgc serve), and a refusal named that one's folder when a
    second chat, or a background /new DIR agent, held the session."""
    place = next((item for item in _places(record)[1:]
                  if session and item.get("session")
                  and session_key(item["session"]) == session_key(session)), record)
    pid = record.get("pid")
    kind = str(record.get("kind") or "")
    where = str(place.get("cwd") or place.get("project_root") or "")
    what = {"serve": "a DGC editor window", "tui": "a DGC running in a terminal"}.get(
        kind, "another DGC")
    line = f"{what} (pid {pid}"
    if where:
        line += f", {where}"
    line += ")"
    if record.get("liveness") == "unknown":
        return line + ", which may or may not still be running"
    if record.get("liveness") == "stuck":
        return line + ", which has stopped answering"
    if str(place.get("status") or record.get("status") or "") == "working":
        return line + ", which is running a turn"
    return line


def takeover_dir() -> Path:
    """A SUBDIRECTORY, not a sibling of the notes.

    ``others`` treats every ``*.json`` in the peers directory as a peer note and unlinks the ones
    it judges gone -- a takeover file left beside them has no ``pid`` field and would be deleted
    out from under the exchange by any peer that happened to list at that moment.
    """
    return peers_dir() / "takeover"


def _release_path(pid: int, suffix: str) -> Path:
    return takeover_dir() / f"{int(pid)}.{suffix}.json"


def _release_json(pid: int, suffix: str):
    from .workspace import read_regular_bytes
    path = _release_path(pid, suffix)
    raw, _version = read_regular_bytes(path.parent.resolve(strict=True) / path.name,
                                       maximum=MAX_RELEASE_BYTES)
    return json.loads(raw)


def request_release(record: dict, session: str, *, open_here: bool = False, by: str = "") -> bool:
    """Ask the peer in ``record`` to give this session up. True when the ask was left.

    ``open_here``: the person pressed Open here (in a window, or in a terminal), so a holder that has the
    session open lets it go whenever nothing runs in it, its window on screen or not, and keeps showing it
    read-only; ``by`` names where it goes ("the terminal", "the editor")."""
    pid = record.get("pid")
    if not isinstance(pid, int) or pid <= 0 or not _same_session(record, session):
        return False
    try:
        directory = takeover_dir()
        directory.mkdir(parents=True, exist_ok=True)
        payload = {"session": str(session)[:4096], "asker": os.getpid(),
                   "holder": pid, "at": time.time()}
        if open_here:
            payload.update(open_here=True, by=str(by or "")[:80])
        path = _release_path(pid, "ask")
        tmp = _staging(directory, f"{pid}.ask")
        tmp.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        _forget_release(pid, "ans")      # never read the previous round's answer as this one's
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def pending_release(session: str, *, now: float | None = None) -> dict | None:
    """For a holder: a fresh, well-formed ask naming THIS process and THIS session.

    Stale asks are ignored rather than answered: the asker has long since given up, and answering
    would mean standing down for a window that is no longer waiting.
    """
    try:
        ask = _release_json(os.getpid(), "ask")
    except (OSError, ValueError, RuntimeError):
        return None
    if not isinstance(ask, dict) or ask.get("holder") != os.getpid():
        return None
    if not _same_session({"session": ask.get("session")}, session):
        return None
    moment = time.time() if now is None else now
    at = ask.get("at")
    stamp = _heartbeat(at)
    if stamp is None or not 0 <= moment - stamp <= RELEASE_REQUEST_FRESH_S:
        _forget_release(os.getpid(), "ask")
        return None
    return ask


def answer_release(*, granted: bool, reason: str = "") -> None:
    """For a holder: say yes or no to the ask, and consume it either way."""
    pid = os.getpid()
    try:
        payload = {"holder": pid, "granted": bool(granted),
                   "reason": str(reason)[:400], "at": time.time()}
        directory = takeover_dir()
        directory.mkdir(parents=True, exist_ok=True)
        tmp = _staging(directory, f"{pid}.ans")
        tmp.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        os.replace(tmp, _release_path(pid, "ans"))
    except OSError:
        pass
    _forget_release(pid, "ask")


def release_answer(pid: int) -> dict | None:
    """For an asker: the holder's reply, or None while it has not answered."""
    try:
        answer = _release_json(pid, "ans")
    except (OSError, ValueError, RuntimeError):
        return None
    return answer if isinstance(answer, dict) and answer.get("holder") == pid else None


def _forget_release(pid: int, suffix: str) -> None:
    try:
        _release_path(pid, suffix).unlink()
    except OSError:
        pass


def forget_release(pid: int) -> None:
    """Tidy both sides of one exchange. Safe to call when neither file exists."""
    _forget_release(pid, "ask")
    _forget_release(pid, "ans")

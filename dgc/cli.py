"""Interactive CLI for dgc — REPL, slash commands, streaming render,
approval prompts and plan-mode approval flow."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import threading
import time
import webbrowser
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.application import run_in_terminal
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from rich.console import Console
from rich.markup import escape as escape_markup
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import (__version__, attachments as attachments_mod, glyphs, logo as logo_mod,
               memory as memory_mod, render, sessions as sessions_mod)
from . import style as style_mod
from . import ui as ui_mod
from .agent import Agent
from .commands import (canonical_command_name, command_pairs_with_custom, command_specs,
                       custom_command_names, is_slash_command_text)
from .config import (PROVIDERS, SEARCH_PROVIDERS, USER_CONFIG, USER_HOME, Config,
                     normalize_custom_base_url)
from .llm import LLMError
from .menu import select as menu_select
from .permissions import DISPLAY, MODES, MODE_DESCRIPTIONS, Rule, rule_for
from .redaction import redact_text, redact_value, secret_values
from .style import (ANSI_DIM, ANSI_RESET, BRAND, BRAND_MAGENTA, DIM, section,
                    terminal_safe_text)
from .composer import tab_display
from .textsafety import clean_paste, trim_draft
from .tools import TOOL_SCHEMAS

from .update import (  # update-check lives in its own module so the TUI can share it
    UPDATE_CACHE, VERSION_URL, cached_update, refresh_update_async, run_update)


def _markup_literal(value) -> str:
    """Dynamic terminal data safe for insertion inside DGC-owned Rich markup."""
    return escape_markup(terminal_safe_text(value))


def _literal_cell(value, *, style: str | None = None) -> Text:
    """Literal terminal-safe cell for Rich tables and panels."""
    return Text(terminal_safe_text(value), style=style)


def auto_warning(console: Console) -> None:
    console.print(Panel(
        "full-auto approves [bold]every[/bold] file write and shell command with no prompts.\n"
        "Only use it on code and a directory you trust.",
        title="[bold red]⚠ auto mode[/bold red]", border_style="red", expand=False))


MODE_CYCLE = ["default", "acceptEdits", "plan", "auto"]
# mono + purple: muted / accent / lavender / red (auto stays red as a danger signal)
MODE_COLOR = {"default": "#9A9A9E", "acceptEdits": "#7C5CFF", "plan": "#A78BFA", "auto": "#DC5A64"}
THINK_LEVELS = ["off", "low", "medium", "high", "xhigh"]
DELEGATED_THINK_LEVELS = [*THINK_LEVELS, "max"]


# What a shell reports for a process a closed pipe (SIGPIPE, 13) ended: 128 + 13.
EXIT_READER_GONE = 141


class _StdoutConsole(Console):
    """The terminal's console. Rich answers a closed stdout with SystemExit(1) from inside whatever
    was printing, so `dgc -p … --output-format text | head -1` exited 1, the code of a failed turn,
    while the same run with --output-format json (its writes raise BrokenPipeError) exited 141."""

    def on_broken_pipe(self) -> None:
        self.quiet = True
        _silence_stdout()               # the interpreter's own last flush must not print a traceback
        raise SystemExit(EXIT_READER_GONE)


def _rerun_advice(rule: str, name: str, args: dict, mode: str = "") -> str:
    """How to permit a call that a non-interactive run had to deny.

    Always the exact rule, because that is the precise answer. A mode is offered only when that
    mode would really allow the call, and never the mode the run is already using.
    """
    from .permissions import modes_allowing
    advice = f'rerun with --allow-tool "{rule}"'
    modes = modes_allowing(name, args, exclude=str(mode or ""))
    if modes:
        advice += " or --mode " + "|".join(modes)
    return advice


class UI:
    """All user-facing rendering + interaction. The agent calls back into this."""

    # Fallbacks for a UI built without __init__ (tests and probes use object.__new__(UI)).
    _work_lock = threading.RLock()
    _work_label = "working"

    def __init__(self):
        self.console = _StdoutConsole(theme=render.markdown_theme(), highlight=False)
        self._theme_pushed = False   # did refresh_theme() already stack a palette on this console?
        self._thinking = False
        self._streamed = False
        self._rule_hook = None  # set by CLI: fn(rule_text) -> None
        self._live = None       # set by CLI during a live turn: the key-reader that owns stdin
        self._work_stop = None  # set while a "working…" spinner is running
        self._work_lock = threading.RLock()  # orders spinner frames against the wipe that ends them
        self._work_label = "working"
        self._tool_count = 0    # tools used in the current turn (for the done marker)
        self.deny_reason = ""   # optional steer captured when the user denies a tool
        self.plan_feedback = "" # one-shot steer captured when the user rejects a plan
        self.non_interactive = False   # `dgc -p`: never wait on a menu, answer on the spot
        self.permission_mode = ""      # set for a -p run, so a denial never suggests the mode in force
        # Where relative edit paths resolve, so the approval prompt can show the diff. Set by CLI
        # below; None falls back to the process's directory, which is where `dgc` was started.
        self.project_root = None
        # How file content is scrubbed before it reaches the screen. CLI installs the real one;
        # the identity default keeps a bare UI() (tests, probes) working.
        self.redact = lambda text: text

    def refresh_theme(self) -> None:
        """Re-resolve this console's palette after /bg or /theme changed it.

        A rich Theme is baked into a Console when it is built, so the console the classic CLI has
        been printing through kept emitting dark-palette markdown onto a canvas `/bg light` had
        just turned white. Push onto the SAME console object rather than building a new one:
        `CLI.console` is an alias of it, and a replacement would leave that alias behind.
        """
        if getattr(self, "_theme_pushed", False):
            self.console.pop_theme()
        self.console.push_theme(render.markdown_theme())
        self._theme_pushed = True

    # --------------------------------------------------- working indicator ---
    def start_working(self, label: str = "working") -> None:
        """Show a live spinner from submit until the first token/tool — so the user
        knows the model is loading/generating, not that the CLI hung."""
        if not sys.stdout.isatty():
            return
        label = terminal_safe_text(label).replace("\n", " ")
        lock = self._work_lock
        with lock:
            self.stop_working()
            stop = threading.Event()
            self._work_stop, self._work_label = stop, label

        def spin() -> None:
            frames = glyphs.THINK_FRAMES
            acc, dim, rst = style_mod.ansi_fg(style_mod.theme().accent), ANSI_DIM, ANSI_RESET
            t0, i = time.time(), 0
            while not stop.wait(0.14):
                el = int(time.time() - t0)
                et = f" {el}s" if el else ""
                frame = (f"\r  {acc}{frames[i % len(frames)]}{rst} {dim}{label}…{et}"
                         f"   {glyphs.MIDDOT} esc to stop{rst}\x1b[K")
                with lock:
                    # wait() can time out an instant before stop_working() sets the event, and a
                    # frame written after its wipe sits under the next row of output.
                    if stop.is_set():
                        return
                    sys.stdout.write(frame)
                    sys.stdout.flush()
                i += 1
        threading.Thread(target=spin, daemon=True, name="dgc-spinner").start()

    def stop_working(self) -> None:
        with self._work_lock:
            stop, self._work_stop = self._work_stop, None
            if stop and not stop.is_set():
                stop.set()
                if sys.stdout.isatty():
                    sys.stdout.write("\r\x1b[K")   # wipe the spinner line before real output
                    sys.stdout.flush()

    def _pause_working(self) -> str | None:
        """Wipe a live spinner so a row can print; return its label to resume it with, or None."""
        with self._work_lock:
            label = self._work_label if self._work_stop is not None else None
            self.stop_working()
        return label

    def turn_complete(self, elapsed: float, cancelled: bool = False,
                      failed: bool = False, paused: bool = False) -> None:
        """A clear end-of-turn delimiter so the user knows the model is done and it's
        their turn — not still working, not waiting on a follow-up."""
        self.stop_working()
        if self._streamed:                       # close off any mid-stream line
            self.console.print()
            self._streamed = False
        if not sys.stdout.isatty():              # scripts / pipes don't want a UX marker
            return
        verb = "stopped" if cancelled else ("failed" if failed else "paused" if paused else "done")
        parts = [f"{elapsed:.0f}s"]
        if self._tool_count:
            parts.append(f"{self._tool_count} tool" + ("" if self._tool_count == 1 else "s"))
        self.console.print(f"  [{DIM}]· {verb} · {' · '.join(parts)}[/]", highlight=False)

    def _yield_stdin(self) -> None:
        """If a live key-reader owns stdin during this turn, ask it to release before we input()."""
        self.stop_working()
        live = self._live
        if live and live["active"].is_set():
            live["stop"].set()
            live["released"].wait(timeout=2)

    # ------------------------------------------------ streaming callbacks ---
    def on_text(self, chunk: str) -> None:
        self.stop_working()
        if self._thinking:
            self.console.print()
            self._thinking = False
        self.console.print(terminal_safe_text(chunk), end="", markup=False, highlight=False,
                           soft_wrap=True)
        self.console.file.flush()  # stream live — rich/stdout otherwise buffers until a newline
        self._streamed = True

    def on_thinking(self, chunk: str, block=None) -> None:
        self.stop_working()
        key = getattr(block, "key", None)
        if not self._thinking or (block is not None and key != getattr(self, "_thinking_key", None)):
            if self._thinking:
                self.console.print()
            from .reasoning import cli_thinking_label
            label = cli_thinking_label(getattr(block, "source", "unknown"),
                                       getattr(block, "provider", ""))
            self.console.print(f"\n[dim italic]{_markup_literal(label)}[/] ", end="")
            self._thinking = True
        self._thinking_key = key
        self.console.print(terminal_safe_text(chunk), end="", markup=False, highlight=False,
                           style="dim italic")
        self.console.file.flush()
        self._streamed = True

    def on_thinking_end(self, block) -> None:
        source = getattr(block, "source", "unknown")
        if source == "withheld":
            self.stop_working()
            if self._streamed:
                self.console.print()
            from .reasoning import cli_thinking_label
            label = cli_thinking_label(source, getattr(block, "provider", ""))
            self.console.print(f"[dim italic]{_markup_literal(label)}[/]", highlight=False)
            self._streamed = False
            self._thinking = False
        elif source == "narration" and getattr(block, "placement", "") == "inline":
            self.console.print(" · summarized", end="", markup=False, highlight=False, style="dim")
            self.console.file.flush()

    def end_stream(self, phase: str = "") -> None:
        # The REPL prints one prose stream per round and has no turn envelope to designate an
        # answer inside, so the phase is accepted and intentionally unused.
        if self._streamed:
            self.console.print()
            self._streamed = False
            self._thinking = False

    def turn_activity(self, state: str, label: str, detail: str = "") -> None:
        """The REPL's spinner already names its own phase; the loop's activity adds nothing here."""

    def model_wait(self, label, detail: str = "", *, since=None, restore: bool = True,
                   origin=None) -> None:
        """A silent model request renames a live spinner ("No response from the model…"). Tokens
        resuming stop the spinner themselves, so clearing needs nothing here."""
        with self._work_lock:   # never revive a spinner the stream thread just stopped for prose
            if label and self._work_stop is not None and sys.stdout.isatty():
                self.start_working(str(label))

    # ------------------------------------------------------ tool rendering ---
    def tool_call(self, name: str, args: dict, call_id: str | None = None) -> None:
        self.stop_working()
        self._tool_count += 1
        summary = self._arg_summary(name, args)
        self.console.print(f"\n[bold {BRAND}]{glyphs.tool_icon(name)} {_markup_literal(name)}[/] "
                           f"[{DIM}]{_markup_literal(summary)}[/]", highlight=False)

    def tool_progress(self, name: str, message: str, *, progress=None, total=None,
                      level: str = "", call_id: str | None = None) -> None:
        self.stop_working()
        amount = ""
        if isinstance(progress, (int, float)) and not isinstance(progress, bool):
            if isinstance(total, (int, float)) and not isinstance(total, bool) and total:
                amount = f" · {progress:g}/{total:g} ({max(0, min(100, progress / total * 100)):.0f}%)"
            else:
                amount = f" · {progress:g}"
        color = "red" if level in ("error", "critical", "alert", "emergency") else DIM
        # MCP text is untrusted server output, not Rich markup.
        self.console.print(f"  · {terminal_safe_text(message)[:500]}{amount}", style=color, markup=False,
                           highlight=False)
        self.start_working(name)

    def tool_result(self, name: str, out: str, call_id: str | None = None) -> None:
        # A tool that reported progress (wait_tasks, an MCP server) or a sub-agent's forwarded
        # result left the spinner drawing on this row; the result printed after it, on the same line.
        self.stop_working()
        out = terminal_safe_text(ui_mod.shown_output(name, out))   # no sentence written for the model alone
        if "\n--- " in out or out.startswith("---"):
            diff = out[out.find("---"):]
            if len(diff) < 8000:
                self.console.print(render.render_diff(diff))
                self.start_working()                         # spin again until the next step
                return
        lines = out.splitlines()
        for ln in lines[:12]:                                # flat, 2-space indented (no box)
            self.console.print("  " + ln, style=DIM, markup=False, highlight=False, soft_wrap=True)
        if len(lines) > 12:
            self.console.print(f"  … ({len(lines) - 12} more lines)", style=DIM,
                               markup=False, highlight=False)
        self.start_working()                                 # spin again until the next step

    def tool_images(self, call_id, images, caption: str = "", *, items=None, omitted: int = 0,
                    meta=None) -> None:
        """images: one dim line per image the step produced; the pixels stay in the chat panels."""
        lines = []
        for row in (meta or []):
            if not isinstance(row, dict):
                continue
            width, height = int(row.get("width") or 0), int(row.get("height") or 0)
            shape = f"{width}×{height}" if width and height else ""
            path = terminal_safe_text(str((row.get("source_path") if str(caption).startswith("generated image")
                                           else "") or row.get("path") or ""))
            if path:
                lines.append(f"  ↳ image: {path}" + (f" ({shape})" if shape else ""))
            else:
                name = terminal_safe_text(str(row.get("name") or "image"))
                lines.append(f"  ↳ image: {name} (" + (f"{shape}, " if shape else "") + "not saved)")
        if omitted:
            lines.append(f"  ↳ {int(omitted)} more image{'s' if int(omitted) != 1 else ''} not kept")
        if not lines:
            return
        resume = self._pause_working()   # tool_result restarted the spinner, and storing images took time
        for line in lines:
            self.console.print(line, style=DIM, markup=False, highlight=False, soft_wrap=True)
        if str(caption).startswith("generated image") and self.console.is_terminal and not os.environ.get("NO_COLOR") \
                and self.console.color_system in ("truecolor", "256"):
            # A generated image: a small half-block picture of it, where the terminal shows colour.
            from .image_preview import ansi, cells
            for row in (meta or [])[:4]:
                try:
                    with open(str(row.get("source_path") or row.get("path") or ""), "rb") as handle:
                        picture = cells(handle.read(), 36, max_rows=18)
                except (OSError, TypeError):
                    picture = None
                if picture:
                    self.console.file.write("\n".join("    " + line for line in ansi(picture).splitlines()) + "\n")
                    self.console.file.flush()
        if resume is not None:
            self.start_working(resume)

    def tool_denied(self, name: str, args: dict, reason: str,
                    call_id: str | None = None) -> None:
        self.stop_working()
        self.console.print(
            f"[bold red]✗ {_markup_literal(name)} denied[/bold red] "
            f"[{DIM}]{_markup_literal(reason)}[/]", highlight=False)

    def hook_activity(self, event: str, status: str, *, configured: int = 0,
                      duration_ms: int = 0, message: str = "") -> None:
        if status == "started":
            return
        detail = f" · {terminal_safe_text(message)}" if message else ""
        resume = self._pause_working()   # a prompt, compaction or tool hook can land mid-spin
        self.console.print(
            f"  · hook {terminal_safe_text(event)} {terminal_safe_text(status)} · "
            f"{configured} configured · {duration_ms}ms{detail}",
            style="red" if status not in ("completed",) else DIM,
            markup=False, highlight=False)
        if resume is not None:
            self.start_working(resume)   # model_wait() only renames a live spinner

    @staticmethod
    def _arg_summary(name: str, args: dict) -> str:
        """The one argument worth showing beside a tool name — DGC's own keys first, then the keys
        a delegated vendor tool uses (Claude's `Read`/`Edit` carry `file_path`, Codex's `shell` a
        `command` list), so a subscription turn's cards are not blank."""
        if name in ("message_task", "close_task", "continue_task") and isinstance(args, dict):
            # The agent a message went to, by what it was asked to do, else its id.
            value = terminal_safe_text(args.get("agent") or args.get("id") or "").replace("\n", " ")
            return value[:120] + ("…" if len(value) > 120 else "")
        from .ui import _PIP_SAID_TOOLS, arg_summary
        if name in _PIP_SAID_TOOLS and isinstance(args, dict):        # in words, as the editor's card: never a Pip's id
            return terminal_safe_text(arg_summary(name, args))
        for key in ("path", "file_path", "command", "cmd", "pattern", "query", "url", "name",
                    "memory", "symbol", "operation", "description"):
            if key in args and args[key] not in (None, ""):
                raw = args[key]
                if isinstance(raw, (list, tuple)):
                    raw = " ".join(str(v) for v in raw)
                value = terminal_safe_text(raw).replace("\n", " ")
                return value[:120] + ("…" if len(value) > 120 else "")
        return ""

    # ---------------------------------------------------------- approvals ---
    def approve(self, name: str, args: dict, call_id: str | None = None) -> str:
        """Return 'once' | 'always' | 'no'."""
        if getattr(self, "non_interactive", False):
            # A one-shot run from a terminal used to block on this arrow menu. A script has
            # nobody to answer it: deny, and tell the model and the user how to pre-approve.
            rule = rule_for(name, args)
            # Name only the modes that would ACTUALLY allow this call, and never the one already in
            # force. The fixed "--mode acceptEdits|auto" told a `-p --mode acceptEdits` run to rerun
            # with acceptEdits -- which returns ASK for `task`, so the advice was a loop.
            advice = _rerun_advice(rule, name, args, getattr(self, "permission_mode", ""))
            self.stop_working()
            self.console.print(f"  [{DIM}]permission needed for {_markup_literal(name)} — denied: a -p run "
                               f"never waits on a menu; {_markup_literal(advice)}[/]", highlight=False)
            self.deny_reason = f"non-interactive run: permission was not granted; the user can {advice}"
            return "no"
        self._yield_stdin()
        section(self.console, "permission requested", name)
        if name == "bash":
            self.console.print(render.mono_syntax(
                terminal_safe_text(args.get("command", "")), "bash"))
        else:
            summary = self._arg_summary(name, args)
            if summary:
                self.console.print(f"  [{DIM}]{_markup_literal(summary)}[/]", highlight=False)
            # A bash command is its own preview; an edit tool's arguments are not. Without this the
            # prompt was the tool name and a truncated path, so a write_file that replaces a whole
            # file read exactly like a one-line fix.
            try:
                from pathlib import Path as _Path
                preview = ui_mod.edit_preview(
                    name, args, self.project_root or _Path.cwd())
            except Exception:
                preview = ""                             # never block an approval on its preview
            if preview:
                safe = terminal_safe_text(self.redact(preview))
                self.console.print(render.render_diff(safe.expandtabs(4)))
        rule = rule_for(name, args)
        from .agent import interaction_offers_always
        from .permissions import NO_ALWAYS_TOOLS as ALWAYS_ASK_TOOLS
        # A DGC Router change, a look on the network, and a call the user's own ask rule asks about: asked every time.
        if name in ALWAYS_ASK_TOOLS or not interaction_offers_always():
            idx = menu_select("Allow this?", ["allow once", "deny"], ["just this time", "block it"])
            idx = {0: 0, 1: 2}.get(idx, idx)
        else:
            idx = menu_select("Allow this?",
                              ["allow once", "always allow", "deny"],
                              ["just this time", f"add rule {terminal_safe_text(rule)}", "block it"])
        if idx in (0, 1):
            return {0: "once", 1: "always"}[idx]
        # denied (or esc) — capture optional feedback so the model can adjust in one step
        try:
            self.deny_reason = input("  why / what to do instead (optional) › ").strip()
        except (EOFError, KeyboardInterrupt):
            self.deny_reason = ""
        return "no"

    def present_plan(self, plan: str):
        """Return target mode string on approval, or None to keep planning."""
        if getattr(self, "non_interactive", False):
            self.stop_working()   # no tool row precedes a plan, and a -p run never yields stdin
        else:
            self._yield_stdin()
        section(self.console, "📋 proposed plan")
        self.console.print(render.render_markdown(terminal_safe_text(plan or "(empty plan)")))
        if getattr(self, "non_interactive", False):
            self.reported_plan = str(plan or "")     # what `dgc -p --mode plan` gives a pipe or --output
            self.console.print(f"  [{DIM}]plan reported, not executed: a -p run cannot approve it — "
                               f"rerun with --mode acceptEdits|auto to build it[/]", highlight=False)
            self.plan_feedback = ("non-interactive run: the plan cannot be approved here; stop and "
                                  "report it as your final answer")
            return None
        idx = menu_select("Approve this plan?",
                          ["build with acceptEdits", "build in default", "build in full-auto",
                           "keep planning"],
                          ["auto-approve edits", "ask per action", "approve everything",
                           "reject & refine"])
        target = {0: "acceptEdits", 1: "default", 2: "auto"}.get(idx)
        if target == "auto":
            auto_warning(self.console)
            try:
                confirmed = input("  execute this plan in full-auto? [y/N] › ").strip().lower() in ("y", "yes")
            except (EOFError, KeyboardInterrupt):
                confirmed = False
            if not confirmed:
                self.plan_feedback = "Full-auto was not confirmed; offer a safer execution mode."
                return None
        if target:
            self.plan_feedback = ""
            return target
        try:
            self.plan_feedback = input("  feedback for the plan (optional): ").strip()
        except EOFError:
            self.plan_feedback = ""
            return None
        if self.plan_feedback:
            self.console.print(f"  [{DIM}]feedback noted — the agent will see your denial[/]")
        return None

    def ask_questions(self, questions: list[dict], call_id=None) -> dict:
        """Model-driven questions: arrow menu per question, cursor on the recommended option.

        One question is asked directly; several get a review screen whose Submit settles the batch
        (an unanswered question counts as skipped). Esc closes the question without an answer.
        """
        if getattr(self, "non_interactive", False):
            self.stop_working()
            first = questions[0]["question"] if questions else ""
            self.console.print(f"  [{DIM}]question skipped in a -p run: {_markup_literal(first)}[/]",
                               highlight=False)
            return {"outcome": "unavailable", "answers": {}}
        self._yield_stdin()
        self.stop_working()
        answers: dict = {}
        if len(questions) == 1:
            entry = self._ask_one_question(questions[0])
            if entry is None:
                return {"outcome": "dismissed", "answers": {}}
            return {"outcome": "answered", "answers": {questions[0]["id"]: entry}}
        while True:
            def shown(q):
                entry = answers.get(q["id"])
                if entry is None:
                    return "not answered"
                picks = [q["options"][i]["label"] for i in entry["selected"]]
                text = ", ".join(picks + ([entry["other"]] if entry["other"] else []))
                return terminal_safe_text(text or "skipped")
            idx = menu_select("Questions — answer each, then Submit",
                              [terminal_safe_text(q["header"]) for q in questions] + ["Submit"],
                              [shown(q) for q in questions]
                              + [f"{len(answers)}/{len(questions)} answered · the rest are skipped"])
            if idx is None:
                return {"outcome": "dismissed", "answers": {}}
            if idx == len(questions):
                return {"outcome": "answered", "answers": {
                    q["id"]: answers.get(q["id"], {"selected": [], "other": ""}) for q in questions}}
            entry = self._ask_one_question(questions[idx])
            if entry is not None:
                answers[questions[idx]["id"]] = entry

    def _ask_one_question(self, q: dict) -> dict | None:
        """One question's answer ``{selected, other}``; None when the user pressed Esc."""
        from .questions import MAX_ANSWER
        options = q["options"]
        recommended = next((i for i, o in enumerate(options) if o["recommended"]), 0)
        hints = [("recommended · " if o["recommended"] else "") + terminal_safe_text(o["description"])
                 for o in options]
        if q.get("multi_select"):
            section(self.console, terminal_safe_text(q["question"]))
            for i, (o, hint) in enumerate(zip(options, hints), 1):
                self.console.print(f"  {i}) {_markup_literal(terminal_safe_text(o['label']))}"
                                   + (f"  [{DIM}]{_markup_literal(hint)}[/]" if hint else ""),
                                   highlight=False)
            try:
                raw = input("  comma-separated numbers (blank = skip) › ").strip()
                selected = sorted({int(part) - 1 for part in raw.replace(" ", ",").split(",") if part.strip()})
                note = input("  something else? (optional) › ").strip()
            except (EOFError, KeyboardInterrupt):
                return None
            except ValueError:
                self.info("Use the option numbers, separated by commas.")
                return self._ask_one_question(q)
            if any(not 0 <= i < len(options) for i in selected):
                self.info("Use the option numbers shown.")
                return self._ask_one_question(q)
            return {"selected": selected, "other": note[:MAX_ANSWER]}
        idx = menu_select(terminal_safe_text(q["question"] or "Choose one"),
                          [terminal_safe_text(o["label"]) for o in options] + ["Something else…", "Skip this question"],
                          hints + ["type your own answer", ""], initial=recommended)
        if idx is None:
            return None
        if idx == len(options):
            try:
                raw = input("  › ").strip()
            except (EOFError, KeyboardInterrupt):
                return None
            return {"selected": [], "other": raw[:MAX_ANSWER]}
        if idx == len(options) + 1:
            return {"selected": [], "other": ""}
        return {"selected": [idx], "other": ""}

    def options_resolved(self, call_id, outcome, questions, answers) -> None:
        from .questions import asked_summary
        if getattr(self, "non_interactive", False):
            return                      # a -p run already said the question was skipped
        lines = asked_summary(questions, answers, outcome)
        self.console.print(f"  [{DIM}]▸ {_markup_literal(terminal_safe_text(lines[0]))}[/]", highlight=False)
        for line in lines[1:]:
            self.console.print(f"    [{DIM}]{_markup_literal(terminal_safe_text(line))}[/]", highlight=False)

    def mcp_capabilities(self) -> dict:
        return {"sampling": {}, "elicitation": {"form": {}, "url": {}}}

    def mcp_input(self, server: str, kind: str, payload: dict, *, cancel=None) -> dict:
        """Review one MCP server request. Nothing is sampled, opened, or disclosed by default."""
        self._yield_stdin()
        self.stop_working()
        section(self.console, "MCP input requested", str(server)[:120])
        if cancel is not None and cancel.is_set():
            return {"action": "cancel"}
        if kind in ("sampling_request", "sampling_response"):
            title = ("Let this server ask your model?" if kind == "sampling_request"
                     else "Share this sampled response with the server?")
            self.console.print(title, style="bold", markup=False)
            self.console.print(terminal_safe_text(
                json.dumps(payload, ensure_ascii=False, indent=2))[:12_000],
                               style=DIM, markup=False, highlight=False, soft_wrap=True)
            idx = menu_select("MCP sampling consent", ["approve once", "decline", "cancel"],
                              ["continue this request", "tell the server no", "dismiss"])
            if cancel is not None and cancel.is_set():
                return {"action": "cancel"}
            return {"action": {0: "accept", 1: "decline"}.get(idx, "cancel")}
        if kind != "elicitation":
            return {"action": "cancel"}

        message = terminal_safe_text(payload.get("message") or "")
        self.console.print(message, markup=False, highlight=False, soft_wrap=True)
        if payload.get("mode") == "url":
            url = str(payload.get("url") or "")
            host = terminal_safe_text(payload.get("host") or "")
            self.console.print(f"Host: {host}", style="bold", markup=False)
            self.console.print(terminal_safe_text(url), style=DIM, markup=False, highlight=False,
                               soft_wrap=True)
            if payload.get("suspicious_host"):
                self.console.print("Warning: this host contains Punycode; inspect it carefully.",
                                   style="bold red", markup=False)
            idx = menu_select("Open this exact URL?", ["open in browser", "decline", "cancel"],
                              ["navigate outside DGC", "tell the server no", "dismiss"])
            if idx != 0:
                return {"action": "decline" if idx == 1 else "cancel"}
            if cancel is not None and cancel.is_set():
                return {"action": "cancel"}
            try:
                opened = webbrowser.open(url, new=2)
            except Exception:
                opened = False
            if not opened:
                code = payload.get("_dgc_device_code")
                if isinstance(code, str) and code:
                    # A sign-in with a code (no browser on this computer, over SSH say) works from any device.
                    self.console.print(f"Open {terminal_safe_text(url)} on any device and enter the code "
                                       f"{terminal_safe_text(code)}. DGC waits here.", style="bold",
                                       markup=False, highlight=False, soft_wrap=True)
                    return {"action": "accept"}
                self.error("could not open the MCP URL in a browser")
                return {"action": "cancel"}
            return {"action": "accept"}

        schema = payload.get("requestedSchema") or {}
        properties = schema.get("properties") or {}
        required = set(schema.get("required") or [])
        from .mcp import MCPInputError, _form_options, validate_elicitation_response

        while True:
            content: dict = {}
            try:
                for key, field in properties.items():
                    label = terminal_safe_text(field.get("title") or key)
                    optional = key not in required
                    options = _form_options(field)
                    kind_name = field.get("type")
                    if kind_name == "array":
                        shown = [terminal_safe_text(item.get("title")) for item in
                                 (field.get("items") or {}).get("anyOf", [])] or options
                        self.console.print(f"  {label}: " + ", ".join(
                            f"{i + 1}={name}" for i, name in enumerate(shown)), markup=False)
                        raw = input("  choose comma-separated numbers" +
                                    (" (blank skips)" if optional else "") + " › ").strip()
                        if not raw and optional:
                            continue
                        picks = [] if not raw else [int(part.strip()) - 1 for part in raw.split(",")]
                        content[key] = [options[i] for i in picks if 0 <= i < len(options)]
                    elif options:
                        labels = ([terminal_safe_text(item.get("title"))
                                   for item in field.get("oneOf", [])]
                                  or [terminal_safe_text(item)
                                      for item in (field.get("enumNames") or [])]
                                  or [terminal_safe_text(item) for item in options])
                        rows = list(labels) + (["skip"] if optional else [])
                        idx = menu_select(label, rows, [""] * len(rows))
                        if idx is None or (optional and idx == len(labels)):
                            continue
                        content[key] = options[idx]
                    elif kind_name == "boolean":
                        rows = ["yes", "no"] + (["skip"] if optional else [])
                        idx = menu_select(label, rows, [""] * len(rows))
                        if idx is None or (optional and idx == 2):
                            continue
                        content[key] = idx == 0
                    else:
                        default = field.get("default")
                        hint = f" [{default}]" if default is not None else ""
                        raw = input(f"  {label}{hint}{' (optional)' if optional else ''} › ").strip()
                        if not raw and default is not None:
                            value = default
                        elif not raw and optional:
                            continue
                        elif kind_name == "integer":
                            value = int(raw)
                        elif kind_name == "number":
                            value = float(raw)
                        else:
                            value = raw
                        content[key] = value
                candidate = validate_elicitation_response(
                    payload, {"action": "accept", "content": content})
            except (EOFError, KeyboardInterrupt):
                return {"action": "cancel"}
            except (ValueError, IndexError, MCPInputError) as exc:
                self.error(f"invalid form response: {exc}")
                continue
            self.console.print("Review before sharing:", style="bold", markup=False)
            self.console.print(terminal_safe_text(
                json.dumps(candidate["content"], ensure_ascii=False, indent=2)),
                               style=DIM, markup=False, highlight=False)
            idx = menu_select("Send this form to the MCP server?",
                              ["submit", "edit", "decline", "cancel"],
                              ["share these exact values", "change answers", "tell the server no", "dismiss"])
            if cancel is not None and cancel.is_set():
                return {"action": "cancel"}
            if idx == 0:
                return candidate
            if idx == 2:
                return {"action": "decline"}
            if idx != 1:
                return {"action": "cancel"}

    # ---------------------------------------------------------------- misc ---
    def on_todo(self, todos: list) -> None:
        self.stop_working()
        if not todos:
            return
        marks = {"done": "[green]☑[/green]", "in_progress": f"[{BRAND}]◐[/]", "pending": f"[{DIM}]☐[/]",
                 "blocked": "[red]⊘[/red]"}
        section(self.console, "todos")
        for t in todos:
            self.console.print(
                f"  {marks.get(t['status'], '☐')} {_markup_literal(t['content'])}",
                highlight=False)

    def artifact_ready(self, art) -> None:
        self.info(f"artifact ready: {art.name} · {art.url}")

    def artifact_changed(self, view, op) -> None:
        verb = "made" if op == "made" else "changed"
        self.info(f"{view['label'].lower()} {verb}: {view['title']} · version {view['version']} · "
                  f"dgc artifacts open {view['id']}")

    def files_ready(self, call_id, items) -> None:
        for item in items:
            self.info(f"file ready: {item.get('rel') or item.get('name')}")

    def goal_changed(self, goal: str, status: str) -> None:
        self.info(f"standing goal → {status}: {goal[:120]}")

    def video_job(self, job: dict, change: str) -> None:
        """A video this chat started ended: its line, where it is, and how to open it."""
        if job.get("state") not in ("done", "failed", "cancelled"):
            return
        from . import videos
        self.info(videos.line(job))
        path = (job.get("result") or {}).get("path")
        if path:
            self.info(f"{path} · Open: /videos open {job['id']}")

    def info(self, msg: str) -> None:
        self.stop_working()
        self.console.print(
            f"  [{DIM}]· {_markup_literal(msg)}[/]", highlight=False)

    def troupe_event(self, kind: str, fields: dict) -> None:
        from .troupe_agent import describe_event
        line = describe_event(kind, fields, self.__dict__.setdefault("_troupe_seen", set()), stop_hint=False)
        if line:
            self.info(line)

    def error(self, msg: str) -> None:
        self.stop_working()
        self.console.print(
            f"[bold red]error:[/bold red] {_markup_literal(msg)}")

    def add_permission_rule(self, name: str, args: dict) -> str | None:
        """Persist an allow-rule for this tool call — the 'always allow' path."""
        if self._rule_hook:
            rule = str(rule_for(name, args))
            self._rule_hook(rule)
            return rule


# ------------------------------------------------------------------- REPL ---

def _help_table(console, rows) -> None:
    """Render literal command syntax in a responsive two-column grid."""
    from rich.text import Text
    values = [(terminal_safe_text(token).replace("\n", " "),
               terminal_safe_text(description).replace("\n", " "))
              for token, description in rows]
    if not values:
        return
    terminal_width = max(32, int(console.size.width or 80))
    token_width = min(max(len(token) + 2 for token, _description in values),
                      max(14, terminal_width // 2), 40)
    table = Table.grid(expand=True, padding=(0, 2))
    table.add_column(width=token_width, no_wrap=True, overflow="ellipsis")
    table.add_column(ratio=1)
    for token, description in values:
        command = Text("  ")
        command.append(token, style=BRAND)
        table.add_row(command, _literal_cell(description, style=DIM))
    console.print(table)


def render_help(console, project_root: Path | None = None) -> None:
    """Render classic help from the same command registry used by every command palette."""
    from rich.text import Text
    console.print("[bold]chat[/bold]", highlight=False)
    _help_table(console, (
        ("just type", "ask dgc anything; it uses tools to act on your project"),
        ("#fact", "quick-add a memory to DGC.md"),
        ("!cmd", "run a shell command directly"),
        ("@path/to/file", "attach one exact bounded text or image file"),
    ))

    console.print()
    console.print("[bold]slash commands[/bold]", highlight=False)
    _help_table(console, (("/" + (spec.usage or spec.name), spec.description)
                          for spec in command_specs("classic")))

    if project_root is not None:
        custom = custom_command_names(project_root)
        if custom:
            console.print()
            console.print("[bold]custom prompt commands[/bold]", highlight=False)
            _help_table(console, (("/" + name + " [ARGS]",
                                   "project or personal prompt template") for name in custom))

    quit_spec = next(spec for spec in command_specs("classic") if spec.name == "quit")
    aliases = " and ".join("/" + name for name in quit_spec.aliases)
    console.print(Text(f"  {aliases} are aliases for /quit", style=DIM))
    console.print(Text(
        "  while a turn runs: type a follow-up + Enter to queue it · Esc to interrupt",
        style=DIM))


def _search_key_prompt(meta: dict, saved: bool = False) -> str:
    """The masked prompt for a web search provider's own key. Ollama's is optional: Enter keeps none, and a signed-in
    Ollama on this computer searches without one. With a key already saved for it, Enter keeps that key and a single
    `-` removes it."""
    if saved:
        what = "ollama.com API key" if meta.get("optional_key") else f"API key for {meta['label']}"
        return f"  {what}: one is saved (Enter keeps it, - removes it) › "
    if meta.get("optional_key"):
        return ("  ollama.com API key (ollama.com → Settings → API keys), or Enter for none "
                "if Ollama here is signed in › ")
    return f"  API key for {meta['label']} › "


def _provider_key(provider_id: str, prov: dict) -> str:
    """A model provider preset's key, asked in the terminal. OpenRouter first offers its sign-in in the browser
    (dgc.provider_connect: a key of the person's own, labelled DGC); a pasted key works for it too, and is the way for
    every other preset. Blank: no key typed."""
    from getpass import getpass
    if provider_id == "openrouter":
        answer = input("  Sign in with OpenRouter in your browser? [Y/n] (n: paste a key) › ").strip().lower()
        if answer in ("", "y", "yes"):
            from . import provider_connect
            try:
                return provider_connect.connect(say=lambda words: print("  " + words),
                                                ask_code=lambda url: input("  code › "))
            except provider_connect.ConnectError as exc:
                print(f"  {exc}")
    return getpass(f"  API key for {prov['label']} › ").strip()


def _ask_search_key(cfg, provider: str, meta: dict) -> str:
    """Ask, masked, for `provider`'s own web search key and keep it as that provider's, never another's. Says what
    happened: "saved", "kept", "removed" or "" (none typed, none saved)."""
    from getpass import getpass
    from .config import search_key_name
    slot = search_key_name(provider)
    if not slot:
        return ""
    saved = bool(cfg.get(slot, ""))
    typed = getpass(_search_key_prompt(meta, saved=saved)).strip()
    if saved and not typed:
        return "kept"
    if saved and typed == "-":
        cfg.set(slot, "")
        return "removed"
    if not typed:
        return ""
    cfg.set(slot, typed)
    return "saved"


def classic_paste_keys(say) -> KeyBindings:
    """A paste at the classic prompt is cleaned as it lands, as in the editor and the full-screen
    prompt, and `say` prints one dim line above the prompt with how many characters went."""
    keys = KeyBindings()

    @keys.add(Keys.BracketedPaste)
    def _paste(event):
        text, removed = clean_paste(event.data)
        if text:
            event.current_buffer.insert_text(text)
        if removed:
            run_in_terminal(lambda: say(removed))
    return keys


class ClassicSlashCompleter(Completer):
    """Live classic-REPL completion derived from the shared command registry."""

    def __init__(self, project_root: Path, config=None):
        self.project_root = project_root
        self.config = config

    def get_completions(self, document, complete_event):
        del complete_event
        from .composer import composer_token, completion_rows
        token = composer_token(document.text, document.cursor_position)
        if token is None or token[0] not in ("/", "$"):
            return
        trigger, query, start, _end = token
        from .skills import discover_skills
        skills = discover_skills(self.project_root, disabled_names=self.config.get("disabled_skills", []) if self.config else [])
        for row in completion_rows("classic", self.project_root, skills=skills, trigger=trigger, query=query):
            yield Completion(row["label"], start_position=start - document.cursor_position,
                             display=row["label"], display_meta=row["desc"])


class CLI:
    def __init__(self, config: Config, ui=None):
        self.config = config
        from . import termbg
        termbg.configure(config)
        self.ui = ui if ui is not None else UI()
        self.ui._rule_hook = self._add_rule
        self.ui.project_root = config.project_root
        self.ui.redact = lambda text: redact_text(text, secret_values(config))
        # Ctrl+B during a turn moves what it waits on to the background (dgc/background_now.py).
        # `dgc -p` builds this CLI too, and never offers it: nothing outlives its one turn.
        self.ui.background_now_enabled = True
        # Dev Mode's "Work on a subscription uses DGC's tools" (dgc/work_cli.py): this frontend runs a turn on Claude
        # Code or Codex as the Agent's own, with the CLI as its model only, when the switch is on (the classic prompt
        # and `dgc -p` alike).
        self.ui.cli_model_enabled = True
        self.agent = Agent(config, self.ui)
        self.console = self.ui.console

    def _context_window_size(self) -> int:
        effective = getattr(self.agent, "context_size", None)
        if callable(effective):
            return int(effective())
        return int(self.config.get("context_size", 32768))

    # ------------------------------------------------------------- banner ---
    # DGC wordmark — assembled from fixed-width block letters so it always aligns.
    _LOGO_D = ["██████╗ ", "██╔══██╗", "██║  ██║", "██║  ██║", "██████╔╝", "╚═════╝ "]
    _LOGO_G = [" ██████╗ ", "██╔════╝ ", "██║  ███╗", "██║   ██║", "╚██████╔╝", " ╚═════╝ "]
    _LOGO_C = [" ██████╗", "██╔════╝", "██║     ", "██║     ", "╚██████╗", " ╚═════╝"]
    _LOGO_COLORS = ["#22D3EE", "#3EC7EE", "#6FA6EE", "#9B84E8", "#C25FD8", "#E84CC6"]  # cyan → magenta

    def _logo(self) -> None:
        c = self.console
        c.print()
        if (c.size.width or 80) < 34:                        # minimal: no art, one dim brand line
            cfg = self.config
            c.print(f"  [bold {BRAND_MAGENTA}]dgc[/] [{DIM}]v{__version__} · "
                    f"{_markup_literal(cfg.model)} · "
                    f"{_markup_literal(cfg.data.get('mode', 'default'))}[/]", highlight=False)
            return
        logo_mod.show(c, animate=bool(self.config.get("logo_animation", True)))   # animated shimmer wordmark
        c.print(f"  [{DIM}]v{__version__} · a coding agent for the models you run[/]", highlight=False)
        c.print(f"  [{DIM}]Built by Mohit Kalra[/]\n", highlight=False)

    def banner(self) -> None:
        c = self.console
        cfg = self.config
        mode = cfg.data.get("mode", "default")
        engine = str(cfg.get("subscription_engine", "") or "").strip().lower()
        think = (str(cfg.get("subscription_effort", "") or "").strip()
                 or "off") if engine else cfg.data.get("thinking", "off")
        active_model = (str(cfg.get("subscription_model", "") or "").strip()
                        or f"{engine} default") if engine else cfg.model
        self._logo()
        if (c.size.width or 80) < 34:                        # minimal: skip the config block
            return
        def row(label, value):                               # dim padded label + value (peachd statusLine)
            safe_label = _markup_literal(label)
            c.print(f"  [{DIM}]{safe_label:<8}[/]  {_markup_literal(value)}", highlight=False)
        row("endpoint", f"{engine} CLI subscription" if engine else cfg.base_url)
        row("model", active_model)
        c.print(f"  [{DIM}]{'mode':<8}[/]  "
                f"[{MODE_COLOR.get(mode, 'white')}]{_markup_literal(mode)}[/]  "
                f"[{DIM}]· {_markup_literal(MODE_DESCRIPTIONS.get(mode, ''))}[/]",
                highlight=False)
        row("thinking", think)
        if cfg.get("ultra_mode", False):
            from .ultra import worker_limit
            row("profile", f"Ultra · up to {worker_limit(cfg)} parallel agents · permissions unchanged")
        row("project", cfg.project_root)
        if self.agent.skills:
            row("skills", ", ".join(self.agent.skills))
        proj_mem, user_mem = memory_mod.load_memories(cfg.project_root)
        loaded = [n for n, m in (("DGC.md", proj_mem), ("user DGC.md", user_mem)) if m]
        if loaded:
            row("memory", "loaded: " + ", ".join(loaded))
        row("search", cfg.get("search_provider", "duckduckgo"))
        c.print(f"  [{DIM}]{'context':<8}[/]  ", render.context_bar(self.agent.estimate_tokens(),
                self._context_window_size()), highlight=False)
        upd = cached_update()
        if upd:
            c.print(f"  [bold {BRAND_MAGENTA}]⬆ update available: "
                    f"v{_markup_literal(upd)}[/]  "
                    f"[{DIM}]— run [bold]dgc update[/bold][/]", highlight=False)
        if mode == "auto":
            auto_warning(c)
        c.print(f"  [{DIM}]type [bold]/help[/bold] for commands, [bold]/exit[/bold] to quit[/]\n")

    # ------------------------------------------------------- rule handling ---
    def _add_rule(self, rule_text: str) -> None:
        try:
            Rule.parse(rule_text, "allow")
        except ValueError as e:
            self.ui.error(str(e))
            return
        self.config.permissions["allow"].append(rule_text)
        self.config.save()
        self.ui.info(f"rule saved: allow {rule_text}")

    # ------------------------------------------------------ slash commands ---
    def handle_slash(self, line: str) -> bool:
        parts = line[1:].split(None, 1)
        cmd = canonical_command_name(parts[0] if parts else "", "classic")
        rest = parts[1] if len(parts) > 1 else ""
        cfg = self.config

        if cmd in ("exit", "quit", "q"):
            raise EOFError
        if cmd == "help":
            render_help(self.console, cfg.project_root)
        elif cmd == "connect":
            args = rest.split()
            if len(args) > 1:
                self.ui.error("API keys are not accepted inline — use the masked prompt, dgc setup, or DGC_API_KEY")
                return True
            if not args:
                from .menu import select
                pk = list(PROVIDERS)
                idx = select("Connect a provider", [PROVIDERS[k]["label"] for k in pk],
                             [PROVIDERS[k]["base_url"] for k in pk])
                if idx is not None:
                    prov = PROVIDERS[pk[idx]]
                    cfg.set("subscription_engine", "")
                    cfg.set("subscription_model", "")
                    cfg.set("subscription_effort", "")
                    cfg.set("base_url", prov["base_url"])
                    cfg.set("api_mode", "auto")
                    if prov["needs_key"]:
                        key = _provider_key(pk[idx], prov)
                        cfg.set("api_key", key or prov["api_key"])
                    else:
                        cfg.set("api_key", prov["api_key"])
                    self.agent.refresh_client()
                    self.ui.info(f"endpoint set to {cfg.base_url}  ·  model {cfg.model}")
            else:
                target = args[0]
                from . import subscriptions as subs
                engine = subs.get_engine(target)
                if engine is not None:
                    self._connect_engine(engine)
                    return True
                cfg.set("subscription_engine", "")
                cfg.set("subscription_model", "")
                cfg.set("subscription_effort", "")
                if target in PROVIDERS:
                    prov = PROVIDERS[target]
                    cfg.set("base_url", prov["base_url"])
                    cfg.set("api_mode", "auto")
                    if prov["needs_key"]:
                        key = _provider_key(target, prov)
                        cfg.set("api_key", key or prov["api_key"])
                    else:
                        cfg.set("api_key", prov["api_key"])
                else:
                    normalized, changed = normalize_custom_base_url(target)
                    cfg.set("base_url", normalized)
                    if changed:
                        self.ui.info(f"normalized endpoint to {normalized} (OpenAI-compatible path)")
                self.agent.refresh_client()
                self.ui.info(f"endpoint set to {cfg.base_url}  ·  model {cfg.model}")
        elif cmd == "models":
            try:
                models = self.agent.client.list_models()
            except (LLMError, Exception) as e:
                self.ui.error(str(e))
                return True
            if not models:
                self.ui.info("no models offered by the endpoint")
            else:
                from .menu import select
                mi = select("Model", models)
                if mi is not None:
                    self._set_model(models[mi])
        elif cmd == "model":
            _se = str(cfg.get("subscription_engine", "") or "").strip().lower()
            if _se:                                    # steer the subscription's model, not the endpoint
                if rest:
                    cfg.set("subscription_model", rest.strip())
                    self.ui.info(f"subscription model → {rest.strip()}")
                else:
                    self.ui.info(f"subscription model: {cfg.get('subscription_model', '') or f'{_se} default'}"
                                 f"  ·  /model <name> steers {_se}")
            elif rest:
                self._set_model(rest.strip())
            else:
                self.ui.info(f"model: {cfg.model}")
        elif cmd in ("mode",):
            if not rest:
                i = MODE_CYCLE.index(self.agent.mode) if self.agent.mode in MODE_CYCLE else 0
                rest = MODE_CYCLE[(i + 1) % len(MODE_CYCLE)]
            if rest not in MODES:
                self.ui.error(f"unknown mode {rest!r} — choose from {', '.join(MODES)}")
                return True
            # Mode is durable and shared with the full-screen route, and a connected subscription
            # runs the classic REPL's turns too, so its mode invariant holds here as well.
            from . import subscriptions as subs
            active_engine = str(cfg.get("subscription_engine", "") or "").strip().lower()
            try:
                subs.validate_engine_mode(active_engine, rest)
            except subs.EngineModeUnsupported as exc:
                self.ui.error(str(exc))
                return True
            if rest == "auto" and self.agent.mode != "auto":
                auto_warning(self.console)
                if input("  enable full-auto? [y/N] › ").strip().lower() in ("y", "yes"):
                    self.agent.set_mode("auto")
                    self.ui.info(f"mode → auto ({MODE_DESCRIPTIONS['auto']})")
                else:
                    self.ui.info(f"kept {self.agent.mode}")
            else:
                self.agent.set_mode(rest)
                self.ui.info(f"mode → {rest} ({MODE_DESCRIPTIONS[rest]})")
        elif cmd in ("plan", "review", "init"):
            from .workflows import activate_workflow, expand_workflow_prompt, prepare_workflow
            try:
                workflow = prepare_workflow(cmd, rest, self.agent)
                text = expand_workflow_prompt(workflow.prompt, self.expand_mentions) if workflow.prompt else ""
                activate_workflow(workflow, self.agent)
            except ValueError as exc:
                self.ui.error(str(exc))
                return True
            self.ui.info(f"mode → {self.agent.mode} ({MODE_DESCRIPTIONS[self.agent.mode]})")
            if text:
                self._run_turn_live(text, getattr(self, "_followup_queue", []))
        elif cmd in ("view-plan", "plan-view", "viewplan"):
            plan = (sessions_mod.load_plan(self.agent.session_file, cfg.project_root)
                    if self.agent.session_file else None)
            if plan:
                self.console.print(render.render_markdown(terminal_safe_text(plan)))
            else:
                self.ui.info("no saved plan yet — /mode plan, then ask for one")
        elif cmd == "goal":
            action = rest.strip()
            low = action.lower()
            if low.split(None, 1)[:1] == ["budget"]:
                from .goals import change_terminal_budget
                try:
                    self.ui.info(change_terminal_budget(self.agent, action))
                except ValueError as exc:
                    self.ui.error(str(exc))
            elif low in ("clear", "off", "none", "remove", "delete"):
                if self.agent.set_goal(""):
                    self.ui.info("standing goal cleared")
                else:
                    self.ui.error(self.agent._last_persist_error or "goal update was not saved")
            elif low in ("complete", "completed", "done"):
                if not self.agent.update_goal("completed"):
                    if self.agent._last_persist_error:
                        self.ui.error(self.agent._last_persist_error)
                    else:
                        self.ui.info("no standing goal to complete")
            elif low in ("blocked", "block", "pause", "paused"):
                if not self.agent.update_goal("blocked" if low in ("blocked", "block") else "paused"):
                    if self.agent._last_persist_error:
                        self.ui.error(self.agent._last_persist_error)
                    else:
                        self.ui.info("no standing goal to pause")
            elif low in ("resume", "active", "reactivate"):
                if not self.agent.update_goal("active"):
                    if self.agent._last_persist_error:
                        self.ui.error(self.agent._last_persist_error)
                    else:
                        self.ui.info("no standing goal to resume")
                else:
                    self.agent._pending_images = None
                    from .goals import resume_prompt
                    self._run_turn_live(
                        resume_prompt(checklist_cleared=self.agent.todo_clear_in_force()),
                        getattr(self, "_followup_queue", []))
            elif low in ("", "review", "status"):
                if self.agent.goal:
                    from .goals import review_markdown
                    self.console.print(render.render_markdown(terminal_safe_text(review_markdown(self.agent.goal_snapshot()))))
                else:
                    self.ui.info("no standing goal — /goal <objective> to start one")
            elif action:
                from .goal_inputs import start_terminal_goal, terminal_goal_review
                try:
                    review = terminal_goal_review(self.agent, action)
                    if review["current"]["text"] and review["current"]["status"] != "completed":
                        self.ui.info("Replace the unfinished goal?\nCurrent: "
                                     + terminal_safe_text(review["current"]["text"])
                                     + "\nNew: " + terminal_safe_text(review["objective"])
                                     + "\nReplacement resets usage and the token budget. New budget: "
                                     + (f'{review["budget"]:,}' if review["budget"] else "none"))
                        try:
                            accepted = input("  replace goal? [y/N] › ").strip().lower() in ("y", "yes")
                        except (EOFError, KeyboardInterrupt):
                            accepted = False
                        if not accepted:
                            self.ui.info("kept the current goal; the replacement remains in prompt history")
                            return True
                    notices = start_terminal_goal(action, self.agent, expected_review=review)
                except ValueError as exc:
                    self.ui.error(str(exc)); return True
                for notice in notices:
                    self.ui.info(notice)
                self.ui.info(f"standing goal → active: {self.agent.goal[:120]}")
                self._run_turn_live(self.agent.goal, getattr(self, "_followup_queue", []))
        elif cmd == "think":
            _se = str(cfg.get("subscription_engine", "") or "").strip().lower()
            if _se:                                    # /think steers the subscription's reasoning effort
                from . import subscriptions as subs
                eng = subs.get_engine(_se)
                if eng is not None and not eng.supports_effort():
                    self.ui.error(f"{eng.short_label} takes no reasoning-effort flag — steer it via /model")
                elif rest in ("off", "low", "medium", "high", "xhigh", "max"):
                    val = "" if rest == "off" else rest
                    cfg.set("subscription_effort", val)
                    self.ui.info(f"subscription effort → {val or 'default'}")
                else:
                    self.ui.info(f"subscription effort: {cfg.get('subscription_effort', '') or 'default'}"
                                 "  ·  /think off|low|medium|high|xhigh|max")
                return True
            if not rest:
                i = THINK_LEVELS.index(cfg.get("thinking", "off"))
                rest = THINK_LEVELS[(i + 1) % len(THINK_LEVELS)]
            if rest not in THINK_LEVELS:
                self.ui.error(f"unknown level {rest!r} — choose from {', '.join(THINK_LEVELS)}")
            else:
                cfg.set("thinking", rest)   # persisted across restarts
                self.ui.info(f"thinking → {rest}")
                from .llm import is_reasoning_model
                if rest == "off" and is_reasoning_model(cfg.get("model", "")):
                    self.ui.info("  tip: this looks like a reasoning model — /think high often does "
                                 "better on hard tasks")
        elif cmd == "ultra":
            val = rest.strip().lower()
            if val in ("on", "true", "1", "yes", "enable", "enabled"):
                cfg.set("ultra_mode", True)
                self.agent._refresh_system()
                from .ultra import summary
                self.ui.info(f"{summary(cfg)} → on (permission mode remains {self.agent.mode})")
            elif val in ("off", "false", "0", "no", "disable", "disabled"):
                cfg.set("ultra_mode", False)
                self.agent._refresh_system()
                self.ui.info("DGC Ultra → off")
            elif val in ("", "status"):
                state = "on" if cfg.get("ultra_mode", False) else "off"
                from .ultra import summary
                self.ui.info(f"{summary(cfg)} → {state}; /ultra on|off")
            else:
                self.ui.error("usage: /ultra [on|off]")
        elif cmd == "preserve-thinking":
            val = rest.strip().lower()
            if val in ("on", "true", "1", "show", "yes"):
                cfg.set("preserve_thinking", True)   # persisted across restarts
                self.ui.info("preserve thinking → on (prior-turn reasoning kept in context)")
            elif val in ("off", "false", "0", "hide", "no"):
                cfg.set("preserve_thinking", False)
                self.ui.info("preserve thinking → off")
            else:
                cur = "on" if cfg.get("preserve_thinking", False) else "off"
                self.ui.info(f"preserve thinking: {cur} — /preserve-thinking on|off")
        elif cmd in ("code-action", "codeaction", "python-tool"):
            val = rest.strip().lower()
            if val in ("on", "true", "1", "yes"):
                cfg.set("code_action", True)   # persisted across restarts
                self.ui.info("code-action → on (persistent `python` tool advertised)")
            elif val in ("off", "false", "0", "no"):
                cfg.set("code_action", False)
                self.ui.info("code-action → off")
            else:
                cur = "on" if cfg.get("code_action", False) else "off"
                self.ui.info(f"code-action: {cur} — /code-action on|off")
        elif cmd in ("autonomous-gate", "auto-gate"):
            val = rest.strip()
            if val.lower() in ("off", "none", "clear", "unset", ""):
                if not val:
                    gate = cfg.get("autonomous_gate", "") or ""
                    if gate:
                        self.ui.info(f"autonomous gate: `{gate}` — max {cfg.get('autonomous_max_turns', 30)} "
                                     "retries. /autonomous-gate off to clear")
                    else:
                        self.ui.info("autonomous gate: off — /autonomous-gate \"<cmd>\" to set one")
                else:
                    cfg.set("autonomous_gate", "")
                    self.agent.autonomous_gate = ""
                    self.ui.info("autonomous gate → off")
            else:
                cfg.set("autonomous_gate", val)
                self.agent.autonomous_gate = val
                self.ui.info(f"autonomous gate → `{val}` (must exit 0 before a turn may stop; "
                             f"max {cfg.get('autonomous_max_turns', 30)} retries)")
        elif cmd in ("export-training", "export-jsonl"):
            summary = export_training_core(cfg, out=(rest.strip() or "./dgc-training.jsonl"))
            if summary.get("error"):
                self.ui.error(summary["error"])
            else:
                self.ui.info(
                    f"export-training → wrote {summary['written']} session(s), "
                    f"skipped {summary['skipped']}, to {summary['out']} (secrets scrubbed)")
        elif cmd == "notes":
            from .notes import handle_command
            self.console.print(render.render_markdown(handle_command(self.agent, rest)))
        elif cmd == "trust":
            from .trust import handle_trust_command
            self.console.print(render.render_markdown(handle_trust_command(cfg, cfg.project_root, rest)))
        elif cmd == "permissions":
            self._permissions_cmd(rest)
        elif cmd == "memory":
            self._memory_cmd(rest)
        elif cmd == "skills":
            from .skills import manage_skills
            try:
                output = manage_skills(cfg, rest)
                self.agent.reload_skills()
                self.console.print(terminal_safe_text(redact_text(output, secret_values(cfg))), markup=False, highlight=False)
            except (OSError, ValueError) as exc:
                self.ui.error(str(exc))
        elif cmd == "router":
            from .router_cli import slash
            import getpass

            def ask_key(system_id, done, what="key"):
                text = getpass.getpass(f"{what[:1].upper() + what[1:]} for {system_id} (not shown, blank removes it): ").strip()
                done(text)
                self.console.print(f"{what} saved" if text else f"{what} removed", markup=False, highlight=False)
            body, line = slash(cfg, rest, ask_key=ask_key)
            if body:
                self.console.print(render.render_markdown(terminal_safe_text(redact_text(body, secret_values(cfg)))))
            if line:
                self.console.print(terminal_safe_text(line), markup=False, highlight=False)
            self.agent._refresh_system()
        elif cmd == "images":
            from .images_cli import slash as images_slash
            import getpass

            def ask_image_key(generator_id, done):
                text = getpass.getpass(f"Key for {generator_id} (not shown, blank removes it): ").strip()
                done(text)
                self.console.print("key saved" if text else "key removed", markup=False, highlight=False)
            body, line = images_slash(cfg, rest, ask_key=ask_image_key, project_root=cfg.project_root)
            if body:
                self.console.print(render.render_markdown(terminal_safe_text(redact_text(body, secret_values(cfg)))))
            if line:
                self.console.print(terminal_safe_text(line), markup=False, highlight=False)
        elif cmd == "videos":
            from .videos_cli import slash as videos_slash
            body, line = videos_slash(cfg, rest, project_root=cfg.project_root)
            if body:
                self.console.print(render.render_markdown(terminal_safe_text(redact_text(body, secret_values(cfg)))))
            if line:
                self.console.print(terminal_safe_text(line), markup=False, highlight=False)
        elif cmd == "pips":
            from .pip_cli import handle_command
            try:
                result = handle_command(cfg, shlex.split(rest), in_chat=True)
                if result == 0:
                    self.agent._refresh_system()
            except ValueError as exc:
                self.ui.error(str(exc))
        elif cmd == "mcp":
            from .mcp_management import manage_mcp
            from .mcp_context import stage_context
            try:
                self.agent.cancelled.clear()
                result = manage_mcp(cfg, self.agent.mcp, rest, agent=self.agent)
                if isinstance(result, dict):
                    stage_context(self.agent, result)
                    result = f"Attached {result['server']} · {result['identifier']} to the next prompt. /mcp context lists snapshots; /mcp clear-context removes them."
                self.console.print(terminal_safe_text(redact_text(result, secret_values(cfg))), markup=False, highlight=False)
            except (OSError, ValueError) as exc:
                self.ui.error(redact_text(str(exc), secret_values(cfg)))
        elif cmd == "hooks":
            from .hooks import hook_catalog
            catalog = hook_catalog(cfg)
            table = Table("event", "configured", "matchers", "state")
            for item in catalog["items"]:
                table.add_row(item["event"], str(item["configured"]),
                              _literal_cell(", ".join(item["matchers"]) or "—"),
                              "ready" if item["valid"] else "invalid")
            self.console.print(table)
            if catalog["invalid"]:
                self.ui.error(f"hook configuration has {catalog['invalid']} invalid or unsupported entry(s)")
        elif cmd == "skill":
            args = rest.split(None, 1)
            self.agent.reload_skills()
            sk = self.agent.skills.get(args[0]) if args else None
            if not sk:
                self.ui.error(f"unknown skill — try /skills")
            elif not sk.enabled:
                self.ui.error(f"Skill ${sk.name} is disabled. Use /skills enable {sk.name} first.")
            else:
                from .session_turn_events import foreground_turn
                with foreground_turn("foreground_prompt"):
                    self.agent.run_turn(f"${sk.name}\n\n" + (args[1] if len(args) > 1 else "Apply this skill to the current task."))
        elif cmd == "status":
            self.banner()
        elif cmd == "usage":
            from . import usage_ledger
            try:
                range_name, wanted = usage_ledger.parse_usage_args(rest)
                report, system, systems = usage_ledger.system_report(range_name, wanted)
            except ValueError as exc:
                self.ui.error(str(exc))
            else:
                self.console.print(render.render_markdown(usage_ledger.format_report(
                    report, system=system, by_system=None if system else systems)))
        elif cmd == "eta":
            from .eta import format_stats
            snapshot_fn = getattr(self.agent, "eta_snapshot", None)
            snapshot = snapshot_fn() if callable(snapshot_fn) else None
            if rest.strip().lower() in ("stats", "stat", "calibration") or snapshot is None:
                self.console.print(render.render_markdown(format_stats(self.agent.eta_stats_summary())))
                if snapshot is None and not rest.strip():
                    self.ui.info("no turn is running; the range appears in the status line 20 s into a turn")
            else:
                self.ui.info(f"{snapshot.label} · basis {snapshot.basis} · confidence {snapshot.confidence:.0%}"
                             if snapshot.visible else f"estimating… {snapshot.elapsed:.0f}s in")
        elif cmd == "context":
            used, size = self.agent.estimate_tokens(), self._context_window_size()
            self.console.print("  [bold]context[/bold]  ", render.context_bar(used, size), highlight=False)
            from .llm import server_window_note
            note = server_window_note(getattr(self.agent, "client", None))
            if note:
                self.ui.info(note)       # vLLM, SGLang, llama.cpp: the server sized the window when it started
        elif cmd in ("bg", "background"):
            from . import termbg
            if termbg.switch(cfg, rest.strip().lower()):
                self.ui.refresh_theme()      # the canvas moved; the console must move with it
                self.ui.info(f"background → {cfg.get('background')}"
                             + (" (applies on next launch)" if cfg.get("background") == "auto" else ""))
            else:
                self.ui.info(f"background: {cfg.get('background', 'inherit')} · /bg auto|dark|light|inherit")
        elif cmd == "theme":
            from . import termbg
            if not rest:
                self.ui.info(f"theme: {style_mod.theme().name}  ·  available: auto, dark, light")
            else:
                canvas_before = cfg.get("background")
                if termbg.switch_theme(cfg, rest.strip().lower()):
                    self.ui.refresh_theme()
                    self.banner()
                    canvas_after = cfg.get("background")
                    if canvas_after != canvas_before:   # readability forced the canvas to follow
                        self.ui.info(f"background → {canvas_after} — {rest.strip().lower()} text "
                                     f"would not have been readable on the {canvas_before} canvas")
                else:
                    # The handler takes auto as well; listing only style_mod.THEMES told the user
                    # that the value the info line offers them is not a value.
                    self.ui.error(f"unknown theme {rest!r} — choose from auto, dark, light")
        elif cmd == "compact":
            if not self.agent.maybe_compact(force=True, trigger="manual"):
                self.ui.error(self.agent._last_persist_error or "context compaction failed")
        elif cmd in ("branch", "fork"):
            if self.agent.fork_session(rest):
                self.ui.info(f"branched into {self.agent.session_name or 'a new chat'}"
                             " — this chat keeps everything up to here")
            else:
                self.ui.error(getattr(self.agent, "_last_persist_error", "")
                              or "the branch could not be saved")
        elif cmd == "new" and rest.strip():
            # `/new DIR` opens an agent in another folder, and only the full-screen terminal holds
            # more than one agent. Resetting here dropped the conversation and ignored the folder.
            text = rest.strip()
            if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
                text = text[1:-1]
            if text == "~" or text.startswith("~/"):      # quoted, ~ would not be expanded
                folder = "~" + ("/" + shlex.quote(text[2:]) if text[2:] else "")
            else:
                folder = shlex.quote(text)
            self.ui.error("/new DIR opens an agent in another folder in the full-screen terminal "
                          f"— here, run: cd {folder} && dgc --classic")
        elif cmd in ("clear", "new"):
            self.agent.reset()
            self.agent.session_file = sessions_mod.new_path(cfg.project_root)
            self.ui.info("new session started" if cmd == "new" else "conversation cleared")
        elif cmd == "todo":
            # The checklist outlives the turn that wrote it. `/todo clear` is the exit for a list
            # the model left behind or a resumed session brought back, short of a new chat.
            if rest.strip().lower() == "clear":
                # Through the agent's own callback (its UI is this one), so the ETA estimator
                # and the terminal see the same empty list.
                if self.agent.clear_todos():
                    self.ui.info("todo list cleared")
                else:
                    self.ui.error(self.agent._last_persist_error
                                  or "todo list cleared, but the session could not be saved")
            else:
                self.ui.error("usage: /todo clear")
        elif cmd == "rewind":
            pts = self.agent.checkpoints.listing()
            if not pts:
                self.ui.info("no checkpoints yet — run a turn first")
            else:
                from . import rewind_words
                from .menu import select        # local to handle_slash: another branch imports it too

                def restores(index, recorded):
                    try:
                        return self.agent.checkpoints.changes(index, limit=0)[1]
                    except Exception:
                        return recorded
                labels = []
                for (index, prev, nf) in pts:
                    n = restores(index, nf)
                    labels.append(f"{prev}  [{n} file{'' if n == 1 else 's'}]")
                mi = select("Rewind to (restores code + conversation)", labels)
                overwrite = keep = None
                if mi is not None:
                    from . import command_watch
                    command_watch.hear_saves()
                    try:
                        question = self.agent.checkpoints.undo_question(pts[mi][0], self.agent._turn_files_path)
                    except Exception:
                        question = {"merged": [], "held": [], "commands": []}
                    commanded = list(question.get("commands") or [])
                    held = rewind_words.overlapping(question)
                    for line in rewind_words.question_lines(question):
                        self.ui.info(line)
                    if commanded:
                        self.ui.info(rewind_words.also_puts_back(commanded))
                    if self.agent.checkpoints.git_moved_since(pts[mi][0]):
                        self.ui.info(rewind_words.GIT_LEFT_QUESTION)
                    keep = held or None
                    if commanded or held:
                        choices = [rewind_words.RESTORE_ALL if commanded else "Undo"]
                        if commanded:
                            choices.append(rewind_words.KEEP_EDITED)
                        if held:
                            choices.append(rewind_words.anyway_overlap(held))
                        choices.append("Cancel")
                        choice = select("Undo these turns?", choices)
                        picked = choices[choice] if choice is not None else "Cancel"
                        if picked == "Cancel":
                            mi = None
                        elif picked == rewind_words.KEEP_EDITED:
                            mine = self._pick_kept(commanded)
                            if mine is None:
                                mi = None
                            else:
                                keep = [*held, *mine] or None
                        elif held and picked == rewind_words.anyway_overlap(held):
                            overwrite, keep = held, None
                while mi is not None:
                    chosen = {key: value for key, value in (("overwrite", overwrite), ("keep", keep)) if value}
                    msgs, nfiles = self.agent.rewind(pts[mi][0], **chosen)
                    outcome = getattr(self.agent, "last_rewind", None) or {}
                    if msgs >= 0:
                        self.ui.info(rewind_words.done(nfiles, len(outcome.get("left") or []),
                                                       bool(outcome.get("git")),
                                                       merged=len(outcome.get("merged") or []),
                                                       kept_paths=outcome.get("kept") or [])
                                     + " The conversation was truncated.")
                        break
                    conflicts = [row for row in outcome.get("conflicts") or [] if row.get("path")]
                    if not conflicts or overwrite is not None and set(overwrite) >= {r["path"] for r in conflicts}:
                        self.ui.error("rewind could not complete; the recovery point was retained")
                        break
                    paths = [str(row["path"]) for row in conflicts]
                    overlaps = [str(row["path"]) for row in conflicts if row.get("reason") == "overlap"]
                    labels = ["Keep my changes", *([rewind_words.UNDO_THE_REST] if overlaps else []), "Undo anyway"]
                    question = rewind_words.anyway_question(paths)
                    if overlaps:
                        question = f"{question} {rewind_words.undo_the_rest(overlaps)}"
                    choice = select(question, labels)
                    picked = labels[choice] if choice is not None else ""
                    if picked == rewind_words.UNDO_THE_REST:
                        keep = [*(keep or []), *overlaps]
                        continue
                    if picked != "Undo anyway":
                        break
                    overwrite = paths
        elif cmd == "search":
            self._search_cmd(rest)
        elif cmd == "resume":
            self._resume_cmd()
        elif cmd in ("artifact", "artifacts"):
            from . import artifacts
            args = rest.split()
            if len(args) == 2 and args[0] in ("stop", "remove", "rm"):
                self.ui.info("artifact stopped" if artifacts.stop(args[1]) else f"no artifact {args[1]!r}")
            else:
                arts = artifacts.registry()
                if not arts:
                    self.ui.info("no project artifacts are running")
                else:
                    table = Table("id", "name", "URL", "age")
                    for art in arts:
                        table.add_row(*(_literal_cell(value) for value in
                                        (art.id, art.name, art.url, art.uptime)))
                    self.console.print(table)
        elif cmd in ("handoff", "handover"):
            md = self.agent.generate_handoff(save=True)
            path = self.agent._last_handoff_path
            if path:
                self.ui.info(f"handoff saved → {path}")
            elif self.agent._last_handoff_error:
                self.ui.error(self.agent._last_handoff_error)
            self.console.print(render.render_markdown(terminal_safe_text(md)))
        elif cmd == "name":
            if rest.strip():
                if self.agent.name_session(rest.strip()):
                    self.ui.info(f"session named: {rest.strip()}")
                else:
                    self.ui.error(self.agent._last_persist_error or "session rename failed")
            else:
                self.ui.info(f"current session: {self.agent.session_name or '(unnamed)'} — /name <name>")
        elif cmd == "worktree":
            self._worktree_cmd(rest)
        elif cmd == "tasks":
            self._tasks_cmd(rest)
        elif cmd == "update":
            run_update()
        elif cmd == "agents" and rest.strip().lower().split(maxsplit=1)[:1] == ["continue"]:
            # A finished helper continues with its memory, in the background (dgc/helper_memory.py).
            from . import helper_memory
            spec = rest.strip()[len("continue"):].strip().split(maxsplit=1)
            if len(spec) < 2:
                self.ui.info("usage: /agents continue <id> <what it should do now>")
                return True
            try:
                helper_memory.continue_helper(self.agent, spec[0], spec[1], by="you", background=True)
            except helper_memory.Refused as refused:
                self.ui.error(str(refused))
                return True
            name = self.agent._task_description(helper_memory.find(self.agent, spec[0])) or spec[0]
            self.ui.info(f"{name} · continued in the background, with its memory. Its report comes back here.")
        elif cmd == "agents":
            from .subagents import meta_text, recent_ids, summary_parts, tree_items
            from .helper_memory import terminal_marks
            registry = getattr(self.agent, "subagents", None)
            counts = registry.counts() if registry is not None else {}
            if counts.get("total"):              # this chat's task sub-agents, as the TUI lists them
                from .render import fmt_tokens
                snap = registry.snapshot()
                # What matters now, then "Earlier · N"; `/agents all` lists every one.
                shown = (None if rest.strip().lower() == "all"
                         else recent_ids(snap["items"], getattr(self.agent, "messages", None) or ()))
                marks = {"queued": glyphs.AGENT_QUEUED, "running": glyphs.AGENT_RUN,
                         "waiting": glyphs.AGENT_WAIT, "finished": glyphs.CHECK,
                         "failed": glyphs.CROSS, "stopped": glyphs.BLOCKED}
                self.console.print(Text("agents in this chat · " + " · ".join(summary_parts(counts))))
                listed = 0
                for level, item in tree_items(snap["items"]):
                    if shown is not None and item.get("id") not in shown:
                        continue
                    listed += 1
                    desc = " ".join(style_mod.terminal_safe_text(
                        item.get("description") or "(no description)").split())
                    meta = " ".join(style_mod.terminal_safe_text(meta_text(
                        item, main_model=str(cfg.model or ""), fmt_tokens=fmt_tokens,
                        finished_word=False)).split())
                    mark = marks.get(item.get("state"), glyphs.AGENT_IDLE)
                    runs = terminal_marks(self.agent).get(str(item.get("id") or ""))
                    if runs:
                        meta = " · ".join(part for part in (meta, runs) if part)
                    self.console.print(Text(f"  {'  ' * level}{mark} {desc}" + (f"  {meta}" if meta else "")))
                hidden = int(counts.get("total", 0)) - len(snap["items"])
                earlier = len(snap["items"]) - listed + max(0, hidden)
                if shown is not None and earlier > 0:
                    self.console.print(Text(f"  {glyphs.ELLIPSIS_V} Earlier · {earlier} agent{'' if earlier == 1 else 's'}"
                                            " · /agents all lists them"))
                elif shown is None and hidden > 0:
                    self.console.print(Text(f"  {glyphs.ELLIPSIS_V} {hidden} more not listed"))
            defs = self.agent.agent_defs
            sm = cfg.get("subagent_model") or f"(inherit main: {cfg.model})"
            sh = cfg.get("subagent_base_url") or f"(inherit main: {cfg.base_url})"
            st = cfg.get("subagent_api_mode") or "(inherit/infer)"
            self.console.print(
                f"[bold]Sub-agent defaults[/bold]  model [{BRAND}]{_markup_literal(sm)}[/]  ·  "
                f"host [{BRAND}]{_markup_literal(sh)}[/]  ·  "
                f"transport [{BRAND}]{_markup_literal(st)}[/]")
            self.console.print("[dim]/subagent model NAME  ·  /subagent host URL  ·  "
                               "/subagent transport MODE  ·  /subagent context TOKENS  ·  /subagent clear[/dim]")
            if defs:
                table = Table("agent", "description", "model", "host", "transport")
                for a in defs.values():
                    table.add_row(*(_literal_cell(value) for value in (
                        a.name, a.description + (" (built-in)" if a.builtin else ""),
                        a.model or "(default)",
                        a.base_url or "(default)", a.api_mode or "(inherit/infer)")))
                self.console.print(table)
            custom = [a for a in defs.values() if not a.builtin]
            if not custom:
                self.ui.info("add .dgc/agents/<name>.md to override a built-in or add your own "
                             "(frontmatter: model, base_url, api_mode, api_key_env, effort, context_size, tools)")
        elif cmd == "subagent":
            args = rest.split()
            if not args:
                from .config import subagent_window_text
                self.ui.info(f"sub-agent model: {cfg.get('subagent_model') or '(inherit main)'}  ·  "
                             f"host: {cfg.get('subagent_base_url') or '(inherit main)'}  ·  "
                             f"transport: {cfg.get('subagent_api_mode') or '(inherit/infer)'}  ·  "
                             f"context: {subagent_window_text(cfg)}  ·  "
                             f"thinking: {cfg.get('subagent_thinking') or '(same as the main chat)'}  ·  "
                             f"fallback: {cfg.get('subagent_fallback_model') or '(the main fallback)'}"
                             + (f" at {cfg.get('subagent_fallback_base_url')}" if cfg.get('subagent_fallback_base_url') else ""))
            elif args[0] == "fallback" and len(args) == 2:
                name = "" if args[1].lower() in ("none", "same") else args[1]
                cfg.set("subagent_fallback_model", name)
                self.ui.info(f"sub-agent fallback → {name}" if name else "sub-agent fallback → the main fallback")
            elif args[0] == "fallback-host" and len(args) > 1:
                if len(args) > 2:
                    self.ui.error("API keys are not accepted inline — use DGC_SUBAGENT_FALLBACK_API_KEY")
                    return True
                host = "" if args[1].lower() in ("none", "same") else args[1]
                cfg.set("subagent_fallback_base_url", host)
                self.ui.info(f"sub-agent fallback host → {host}" if host else "sub-agent fallback host → the main host")
            elif args[0] == "model" and len(args) > 1:
                cfg.set("subagent_model", args[1])
                self.ui.info(f"sub-agent model → {args[1]}")
            elif args[0] == "host" and len(args) > 1:
                if len(args) > 2:
                    self.ui.error("API keys are not accepted inline — use DGC_SUBAGENT_API_KEY")
                    return True
                cfg.set("subagent_base_url", args[1])
                self.ui.info(f"sub-agent host → {args[1]}")
            elif args[0] == "transport" and len(args) == 2:
                mode = args[1].lower()
                if mode not in ("auto", "ollama", "anthropic", "chat_completions", "responses"):
                    self.ui.error(
                        "transport must be auto, ollama, anthropic, chat_completions, or responses")
                    return True
                cfg.set("subagent_api_mode", mode)
                self.ui.info(f"sub-agent transport → {mode}")
            elif args[0] == "context" and len(args) == 2:
                from .config import subagent_window_arg
                size = subagent_window_arg(args[1])
                if size is None:
                    self.ui.error("context must be a token count of at least 2048, or 0 for the main window")
                    return True
                cfg.set("subagent_context_size", size)
                self.ui.info(f"sub-agent context → {size:,} tokens" if size else "sub-agent context → the main window")
            elif args[0] == "thinking" and len(args) == 2:
                level = args[1].lower()
                if level not in ("same", "off", "low", "medium", "high", "xhigh"):
                    self.ui.error("thinking must be same (the main chat's), off, low, medium, high or xhigh")
                    return True
                cfg.set("subagent_thinking", "" if level == "same" else level)
                self.ui.info("sub-agent thinking → the main chat's level" if level == "same"
                             else f"sub-agent thinking → {level}")
            elif args[0] == "clear":
                for k in ("subagent_model", "subagent_base_url", "subagent_api_key",
                          "subagent_api_mode", "subagent_context_size", "subagent_thinking", "subagent_fallback_model",
                          "subagent_fallback_base_url", "subagent_fallback_api_key", "subagent_fallback_api_mode"):
                    cfg.set(k, "" if k != "subagent_context_size" else 0)
                self.ui.info("sub-agent overrides cleared — inherits the main model/host")
            else:
                self.ui.error("usage: /subagent [model NAME | host URL | transport MODE | context TOKENS | "
                              "thinking same|off|low|medium|high|xhigh | fallback NAME|none | fallback-host URL|none | "
                              "clear]")
        else:
            from .commands import discover_commands, render_command
            custom = discover_commands(self.config.project_root)
            if cmd in custom:
                rendered = render_command(custom[cmd], rest, self.config.project_root)
                if rendered:
                    from .session_turn_events import foreground_turn
                    with foreground_turn("foreground_prompt"):
                        self.agent.run_turn(rendered)
            else:
                self.console.print(
                    f"[dim]unknown command /{_markup_literal(cmd)} — try /help[/dim]")
        return True

    def _pick_kept(self, commanded: list[str]) -> list[str] | None:
        """Keep the ones I edited: tick the files a command changed that the person edited themselves while it
        ran. The ticked ones, or None when cancelled."""
        from . import rewind_words
        from .menu import select
        chosen: set[str] = set()
        cursor = 0
        while True:
            labels = [f"{'[x]' if path in chosen else '[ ]'} {path}" for path in commanded]
            labels += [f"Undo, keeping {rewind_words.files(len(chosen))}" if chosen else "Undo, keeping none", "Cancel"]
            choice = select(rewind_words.PICK_QUESTION, labels, initial=cursor)
            if choice is None or choice == len(commanded) + 1:
                return None
            if choice == len(commanded):
                return [path for path in commanded if path in chosen]
            chosen.symmetric_difference_update({commanded[choice]})
            cursor = choice

    def _search_cmd(self, rest: str) -> None:
        cfg = self.config
        args = rest.split()
        if not args:
            from .config import SEARCH_KEYS
            keyed = [p for p, slot in SEARCH_KEYS.items() if cfg.get(slot, "")]
            self.ui.info(f"web search: {cfg.get('search_provider', 'duckduckgo')}  ·  "
                         f"options: {', '.join(SEARCH_PROVIDERS)}"
                         + (f"  ·  keys saved for: {', '.join(keyed)}" if keyed else ""))
            return
        p = args[0].lower()
        if p not in SEARCH_PROVIDERS:
            self.ui.error("providers: " + ", ".join(SEARCH_PROVIDERS))
            return
        meta = SEARCH_PROVIDERS[p]
        cfg.set("search_provider", p)
        key_said = ""
        if meta["needs_key"] or meta.get("optional_key"):
            if len(args) > 1:
                self.ui.error("API keys are not accepted inline — use the masked prompt, dgc setup, or DGC_SEARCH_API_KEY")
                return
            # This provider's own key: another provider's is never carried over to it.
            key_said = {"saved": "  ·  key saved", "kept": "  ·  saved key kept",
                        "removed": "  ·  key removed"}.get(_ask_search_key(cfg, p, meta), "")
        if meta["needs_url"]:
            url = args[1] if len(args) > 1 else input(f"  base URL for {meta['label']} › ").strip()
            cfg.set("search_url", url)
        self.ui.info(f"web search → {meta['label']}{key_said}")

    def _show_restored_todos(self) -> None:
        """Replay a resumed session's checklist, redacted like the transcript it came with."""
        todos = self.agent.todos
        if todos:
            self.ui.on_todo(redact_value(list(todos), secret_values(self.config)))

    def _resume_cmd(self) -> None:
        items = sessions_mod.listing(
            self.config.project_root, redact_secrets=secret_values(self.config))
        if not items:
            self.ui.info("no saved sessions in this directory")
            return
        from .menu import select
        labels = [f"{sessions_mod.when(ts)}  ({cnt} msgs)  {(nm + ' · ' if nm else '')}{prev}"
                  for (p, ts, prev, cnt, nm) in items[:20]]
        si = select("Resume a session", labels)
        if si is None:
            return
        n = self.agent.load_session(items[si][0], saved_mode=True)     # the person's own pick: its own mode
        self.ui.info(f"resumed session ({n} messages)"
                     + (f" — {self.agent.session_name}" if self.agent.session_name else ""))
        self._say_mode_note()
        self._show_restored_todos()
        self._check_owner()

    def _say_mode_note(self) -> None:
        """A reopened chat that ran in Auto or Accept edits, in a folder not trusted now: it is in Default, said once."""
        note = getattr(self.agent, "take_mode_restore_note", lambda: "")()
        if note:
            self.ui.info(note)

    def _say_holder(self) -> None:
        """A resumed session another window holds: where it is open and what runs there (dgc/holder_note.py), the
        same facts the editor's Open here line gives. Nothing when no window holds it, or an older DGC does."""
        try:
            from .holder_note import resume_note
            line = resume_note(getattr(self.agent, "session_file", None))
        except Exception:
            line = ""
        if line:
            self.ui.info(line)

    # ------------------------------------------------------- one writer per session ---
    def _check_owner(self, *, interactive: bool = True) -> bool:
        """A session opened here (dgc -c, --resume, /resume) that another DGC has open, idle or not: where it is open
        and what runs there, then Open here, a new session or quitting. True once this terminal holds it."""
        agent = self.agent
        if not agent.session_file or (not agent.session_taken and agent.own_session_soon()):
            return True
        agent.view_session()
        return self._owner_choices(interactive=interactive)

    def _may_write(self) -> bool:
        """A prompt for a session this terminal doesn't hold: the choices first."""
        agent = self.agent
        if not agent.session_file or (not agent.session_taken and agent.own_session()):
            return True
        agent.view_session()
        return self._owner_choices()

    def _owner_choices(self, *, interactive: bool = True) -> bool:
        from . import holder_note, session_owner
        agent = self.agent
        try:
            facts = holder_note.session_facts(Path(str(agent.session_file)).stem)
        except Exception:
            facts = {"found": False}
        if agent.session_taken:
            self.ui.info(holder_note.taken_line(facts, agent.session_taken))
        else:
            self.ui.info(holder_note.where_sentence(facts) or "This session is open in another DGC.")
        if not interactive:
            return False
        if holder_note.usable(facts):
            where = "DGC with no window" if facts.get("windowless") else holder_note.clean_editor(facts.get("editor"))
        else:
            where = agent.session_taken or "the other DGC"
        busy = holder_note.busy_reason(facts) if holder_note.usable(facts) else ""
        labels = [f"Open here — move it into this terminal; {where} shows it read-only" if not busy
                  else f"Open here — not until nothing runs there ({busy})",
                  f"Start a new session — this one stays open in {where}",
                  "Quit — leave it as it is"]
        from .menu import select
        while True:
            choice = select("This session is open elsewhere", labels, initial=1)   # Enter alone: a new session
            if choice == 0:
                ok, why = session_owner.take(agent, by=session_owner.BY_TERMINAL)
                if not ok:
                    self.ui.info(session_owner.not_now(why))
                    continue
                agent.load_session(agent.session_file, saved_mode=True)   # as it was saved there, last
                self.ui.info("Open here: this session is in this terminal now; the other side shows it read-only.")
                self._say_mode_note()
                self._announce_peer()
                return True
            if choice == 1:
                self.handle_slash("/new")
                self._announce_peer()
                return True
            if choice == 2:
                self._quit_requested = True
            return False

    def _announce_peer(self) -> None:
        """This terminal's note (dgc/peers.py): the session it holds and what runs in it, so a window showing it says
        "Open in the terminal" and can ask for it with Open here."""
        try:
            from . import holder_note, peers
            agent = self.agent
            root = str(getattr(self.config, "project_root", "") or "")
            busy = bool(getattr(self, "_turn_running", False))
            block = holder_note.terminal_block([(agent, holder_note.agent_counts(agent, working=busy))])
            peers.announce(kind="tui", session=str(getattr(agent, "session_file", "") or ""), cwd=root,
                           project_root=root, status="working" if busy else "idle", takeover=True,
                           extra={holder_note.NOTE_KEY: block}, directory=peers.note_dir(self))
        except Exception:
            pass

    def _start_peer_heartbeat(self) -> None:
        """The classic prompt's note, refreshed, and Open here asks answered: a window asking for the session it
        holds gets it when nothing runs, and this prompt says so before the next one."""
        if getattr(self, "_peer_stop", None) is not None:
            return
        from .peers import ANNOUNCE_EVERY, TICK_S
        stop = threading.Event()
        self._peer_stop = stop
        self._announce_peer()

        def beat() -> None:
            ticks = 0
            while not stop.wait(TICK_S):
                ticks += 1
                if ticks % ANNOUNCE_EVERY == 0:
                    self._announce_peer()
                try:
                    self._consider_release()
                except Exception:
                    pass
        threading.Thread(target=beat, name="dgc-peer-heartbeat", daemon=True).start()

    def _consider_release(self) -> None:
        from . import holder_note, peers, session_owner
        agent = self.agent
        session = str(getattr(agent, "session_file", "") or "")
        ask = peers.pending_release(session) if session else None
        if ask is None:
            return
        if not ask.get("open_here"):
            peers.answer_release(granted=False,
                                 reason="it is open in a DGC terminal, which hands a session over only to Open here")
            return
        if not agent.owns_session():
            peers.answer_release(granted=True)
            return
        reason = holder_note.busy_reason(holder_note.agent_counts(
            agent, working=bool(getattr(self, "_turn_running", False))))
        if reason:
            peers.answer_release(granted=False, reason=reason)
            return
        agent.let_go_session(str(ask.get("by") or "") or session_owner.BY_EDITOR)
        peers.answer_release(granted=True)
        self._pending_line = (f"This session is open in {agent.session_taken} now (Open here). It takes no more "
                              "prompts here: send one to take it back with Open here, or start a new session.")
        self._announce_peer()

    def _set_model(self, model: str) -> None:
        previous = str(self.config.model or "")
        self.config.set("model", model)
        self.agent.refresh_client()
        ctx = self.agent.window_after_switch(previous)
        if ctx:
            self.ui.info(f"model → {model}  ·  context {ctx // 1024}k")
        else:
            self.ui.info(f"model → {model}")

    def _worktree_cmd(self, rest: str) -> None:
        from . import worktree as wt
        root = self.config.project_root
        parts = rest.split()
        if not parts or parts[0] == "list":
            wts = wt.list_worktrees(root)
            if not wts:
                self.ui.info("not a git repo, or no worktrees — /worktree <name> to create one")
                return
            style_mod.section(self.console, "git worktrees")
            for w in wts:
                self.console.print(
                    f"  [{BRAND}]{_markup_literal(w.get('branch', '(detached)'))}[/]  "
                    f"[{DIM}]{_markup_literal(w['path'])}[/]", highlight=False)
            return
        if parts[0] == "remove" and len(parts) > 1:
            err = wt.remove(root, " ".join(parts[1:]))
            (self.ui.error if err else self.ui.info)(err or f"removed worktree '{parts[1]}'")
            return
        wt_path, branch, err = wt.create(root, rest.strip())
        if err:
            self.ui.error(err)
            return
        # `create` returns an EXISTING worktree rather than refusing, which is why was_created()
        # exists. Reporting "created" either way told the user a branch had been made for them when
        # they had been attached to whatever the existing worktree was already checked out on.
        made = wt.was_created(wt_path)
        self.ui.info(f"{'created' if made else 'attached to an existing'} worktree "
                     f"on branch {branch}")
        self._reroot(wt_path, f"worktree {branch}")

    def _tasks_cmd(self, rest: str) -> None:
        try:
            parts = shlex.split(rest)
        except ValueError as exc:
            self.ui.error(f"invalid /tasks arguments: {exc}")
            return
        action = parts[0].lower() if parts else "list"
        tasks, errors = self.agent.retained_tasks()
        if action in ("list", "show"):
            selected = tasks
            if action == "show":
                if len(parts) != 2:
                    self.ui.error("usage: /tasks show ID")
                    return
                selected = [task for task in tasks if task.id == parts[1]]
                if not selected:
                    self.ui.error(f"no retained task matching {parts[1]!r}")
                    return
            if not selected:
                self.ui.info("no retained sub-agent work for this project")
            else:
                table = Table("id", "state", "paths", "reason", "worktree")
                for task in selected[:100]:
                    state = ("legacy/manual" if task.legacy else
                             ("ready" if task.available else "stale"))
                    paths = ", ".join(task.display_paths[:5]) or "(none)"
                    if len(task.display_paths) > 5:
                        paths += f" (+{len(task.display_paths) - 5})"
                    table.add_row(*(_literal_cell(value) for value in (
                        task.id, state, paths, task.reason or "(unspecified)", task.path)))
                self.console.print(table)
                if len(selected) > 100:
                    self.ui.info(f"showing 100 of {len(selected)} records — /tasks show ID for one record")
            for error in errors:
                self.ui.error(error)
            if selected:
                self.ui.info("/tasks apply ID  ·  /tasks drop ID --confirm")
            return
        if action not in ("apply", "drop") or len(parts) < 2:
            self.ui.error("usage: /tasks [list | show ID | apply ID | drop ID --confirm]")
            return
        task_id = parts[1]
        if action == "drop" and "--confirm" not in parts[2:]:
            self.ui.info(f"drop permanently deletes the retained checkout; repeat: "
                         f"/tasks drop {shlex.quote(task_id)} --confirm")
            return
        result = self.agent.resolve_retained_task(task_id, action)
        if result.status == "applied":
            warning = f" Cleanup warning: {result.cleanup_error}." if result.cleanup_error else ""
            self.ui.info(f"applied retained task {task_id}: {len(result.paths)} path(s).{warning} "
                         "Use /rewind to undo.")
        elif result.status == "partial":
            # Some of it landed. Reporting this through the error branch below would call a partial
            # success a failure and hide the files that did change.
            held = f" Still held: {', '.join(result.conflicts[:12])}." if result.conflicts else ""
            self.ui.info(f"partly applied retained task {task_id}: {len(result.paths)} path(s).{held}"
                         " Use /rewind to undo what landed; the rest stays retained.")
        elif result.status == "clean":
            warning = f" Cleanup warning: {result.cleanup_error}." if result.cleanup_error else ""
            self.ui.info(f"retained task {task_id} had no remaining changes.{warning}")
        elif result.status == "dropped":
            self.ui.info(f"dropped retained task {task_id}")
        else:
            conflicts = f" Conflicts: {', '.join(result.conflicts[:12])}." if result.conflicts else ""
            self.ui.error(f"could not {action} retained task {task_id}: "
                          f"{result.error or result.status}.{conflicts}")

    def _reroot(self, new_root, label: str) -> None:
        import os as _os
        try:
            _os.chdir(new_root)
        except OSError:
            pass
        self.config.project_root = new_root
        self.agent.ctx.project_root = new_root
        # The approval preview resolves relative paths against this. Left behind, /worktree made
        # it diff the new edit against the OLD checkout's copy of the file.
        self.ui.project_root = new_root
        self.agent.reset()
        self.agent.session_file = sessions_mod.new_path(new_root)
        self.agent.session_name = label
        self.ui.info(f"switched to {new_root} — fresh session")

    def _permissions_cmd(self, rest: str) -> None:
        if not rest:
            from .permissions import invalid_rules
            broken = {(action, text): why
                      for action, text, why in invalid_rules(self.config.permissions)}
            for action in ("allow", "ask", "deny"):
                rules = self.config.permissions[action]
                self.console.print(f"[bold]{action}[/bold] ({len(rules)})")
                for r in rules:
                    # A line that does not parse is not in force. Saying so here is the only place
                    # the user finds out; it used to be listed exactly like a working rule.
                    why = broken.get((action, str(r)))
                    suffix = f"   (invalid — NOT in force: {why})" if why else ""
                    self.console.print(f"  {terminal_safe_text(r)}{terminal_safe_text(suffix)}",
                                       markup=False, highlight=False)
            return
        m = re.match(r"(allow|ask|deny)\s+(.+)", rest, re.S)
        if not m:
            self.ui.error("usage: /permissions allow|ask|deny Tool(pattern)")
            return
        action, rule_text = m.group(1), m.group(2).strip()
        try:
            Rule.parse(rule_text, action)
        except ValueError as e:
            self.ui.error(str(e))
            return
        self.config.permissions[action].append(rule_text)
        self.config.save()
        self.ui.info(f"rule saved: {action} {rule_text}")

    def _memory_cmd(self, rest: str) -> None:
        if not rest or rest == "show":
            proj, user = memory_mod.load_memories(
                self.config.project_root,
                sanitizer=lambda value: redact_text(value, secret_values(self.config)))
            self.console.print(Panel(
                _literal_cell(memory_mod.bounded_memory_view(proj or "(none)", 8000)),
                title="project DGC.md", expand=False))
            self.console.print(Panel(
                _literal_cell(memory_mod.bounded_memory_view(user or "(none)", 8000)),
                title="~/.dgc/DGC.md", expand=False))
            return
        m = re.match(r"add\s+(user\s+)?(.+)", rest, re.S)
        if not m:
            self.ui.error("usage: /memory [show] | /memory add [user] TEXT")
            return
        scope = "user" if m.group(1) else "project"
        self.agent.cancelled.clear()
        path = memory_mod.add_memory(
            m.group(2), self.config.project_root, scope, cancelled=self.agent.cancelled)
        self.ui.info(f"memory saved to {path}")

    # ----------------------------------------------------------- input prep ---
    def expand_mentions(self, text: str) -> str:
        """Prepare @path attachments through the shared explicit-user disclosure boundary."""
        self.agent._pending_images = None
        result = attachments_mod.expand_attachments(
            text, self.config.project_root,
            sanitizer=lambda value: redact_text(value, secret_values(self.config)),
            cancelled=self.agent.cancelled)
        self.agent._pending_images = list(result.images) or None
        for notice in result.notices:
            self.ui.info(notice)
        return result.text

    def run_bang(self, command: str) -> None:
        from .tools import direct_bash
        self.agent.cancelled.clear()
        out = direct_bash(command, self.agent.ctx)
        # Shell output is data, never Rich markup. This also keeps terminal control text from being
        # interpreted as a DGC status/card even when a build dependency prints hostile diagnostics.
        self.console.print(terminal_safe_text(out), markup=False, highlight=False, soft_wrap=True)

    # ---------------------------------------------------------------- loop ---
    def repl(self) -> None:
        self.banner()
        USER_HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
        session: PromptSession = PromptSession(
            history=FileHistory(str(USER_HOME / "history")),
            completer=ClassicSlashCompleter(self.config.project_root, self.config),
            complete_while_typing=True,
            input_processors=[tab_display()],
            key_bindings=classic_paste_keys(
                lambda removed: self.console.print(f"  [{DIM}]{removed}[/]", highlight=False)))
        from prompt_toolkit.formatted_text import ANSI
        queue: list[str] = []
        draft = ""
        self._followup_queue = queue
        self._start_peer_heartbeat()
        while True:
            if getattr(self, "_quit_requested", False):
                break
            pending = getattr(self, "_pending_line", "")
            if pending:
                self._pending_line = ""
                self.ui.info(pending)
            mode = self.agent.mode
            th = style_mod.theme()
            acc, dim, rst = style_mod.ansi_fg(th.accent), style_mod.ansi_fg(th.faint), style_mod.ANSI_RESET
            if queue and not getattr(self, "_queue_paused", False):
                line = queue.pop(0)
                self.console.print(
                    f"  [{DIM}]{glyphs.ARROW} {_markup_literal(line)}[/]", highlight=False)
            else:
                try:                                    # ❯ prefix + right-aligned `model · mode`
                    rp = ANSI(f"{dim}{terminal_safe_text(self._model_label())}  {glyphs.MIDDOT}  "
                              f"{terminal_safe_text(mode)}{rst}")
                    line = trim_draft(session.prompt(ANSI(f"{acc}{glyphs.ARROW}{rst} "), rprompt=rp, default=draft))
                    draft = ""
                except KeyboardInterrupt:
                    continue
                except EOFError:
                    break
            if not line:
                continue
            try:
                from .composer import composer_token, compose_prompt
                token = composer_token(line, len(line))
                if token and token[0] == "/" and token[2] > 0:
                    name, prefix = token[1], line[:token[2]].rstrip()
                    from .commands import resolve_command, discover_commands
                    if resolve_command(name, "classic"):
                        if name in ("goal", "plan", "review", "init"):
                            self.handle_slash("/" + name + " " + prefix)
                        else:
                            draft = prefix
                            self.handle_slash("/" + name)
                        continue
                    if name in discover_commands(self.config.project_root):
                        if re.match(r"(?i)^/goal(?:\s|$)", prefix):
                            self.handle_slash(line)
                            continue
                        line = compose_prompt(prefix, templates=[name], catalog=self.agent.skills,
                                              project_root=self.config.project_root)
                if is_slash_command_text(line):
                    self.handle_slash(line)
                elif line.startswith("#"):
                    self.agent.cancelled.clear()
                    path = memory_mod.add_memory(
                        line[1:], self.config.project_root, cancelled=self.agent.cancelled)
                    self.ui.info(f"memory saved to {path}")
                elif line.startswith("!"):
                    self.run_bang(line[1:])
                else:
                    if not self._may_write():
                        draft = line                    # kept in the box for after the choice
                        if getattr(self, "_quit_requested", False):
                            break
                        continue
                    self._turn_running = True
                    try:
                        self._run_turn_live(self.expand_mentions(line), queue)
                    finally:
                        self._turn_running = False
            except EOFError:
                break
            except KeyboardInterrupt:
                self.ui.info("interrupted")
            except Exception as e:  # keep the REPL alive
                self.ui.error(f"{type(e).__name__}: {e}")
        stop = getattr(self, "_peer_stop", None)
        if stop is not None:
            stop.set()
            try:
                from . import peers
                peers.withdraw(peers.note_dir(self))   # a clean exit leaves no note; a crash leaves one to expire
            except Exception:
                pass
        self.console.print("[dim]bye[/dim]")

    def _run_turn_body(self, text: str):
        """One turn: through the connected subscription CLI when there is one, else the native
        agent loop. _run_turn_live cleared stale state before exposing the interruptible turn, so
        neither path resets cancellation — an Esc that lands while the worker starts must hold."""
        # A turn the CLI runs whole (today's delegation), or the Agent's own: with Dev Mode's switch on, Claude Code or
        # Codex is only its model (dgc/work_cli.py).
        from .dev_mode import delegated
        engine = delegated(self.config)
        from .session_turn_events import foreground_turn
        if engine:
            _say_not_offered_once(self, self.config, engine, lambda line: self.ui.info(line))
            with foreground_turn("vendor"):
                return self._run_delegated_turn(engine, text)
        with foreground_turn("foreground_prompt"):
            return self.agent.run_turn(text, reset_cancel=False)

    def _run_delegated_turn(self, engine_key: str, prompt: str) -> bool:
        """The classic REPL's delegated turn. The vendor CLI's stream renders through the same
        inline callbacks a native turn uses, so the spinner, the tool cards and the done marker
        behave identically; Esc/Ctrl-C kills the vendor's whole process group. --classic used to
        fall back to the native model here, silently, whatever the user had connected."""
        from . import subscriptions as subs
        engine = subs.get_engine(engine_key)
        if engine is None:
            self.ui.error(f"unknown subscription engine '{engine_key}'")
            return False
        if getattr(self.agent, "_pending_images", None):
            self.agent._pending_images = None
            self.ui.error("subscription CLI delegation does not yet support DGC image attachments")
            return False
        try:
            subs.preflight(engine)
        except subs.EngineError as exc:
            self.ui.error(str(exc))
            return False
        self.ui.info(f"running this turn through {engine.label}…")
        self.ui.start_working(engine.short_label)     # info() cleared the spinner; spin to the first event
        try:
            res = subs.delegate_turn(self.config, self.agent, self.ui, engine, prompt)
        except subs.EngineError as exc:
            self.ui.error(str(exc))
            return False
        if res.get("cancelled"):
            return False
        if res.get("timeout"):
            self.ui.error("the delegated turn hit the time budget and was stopped")
            return False
        if res.get("error"):
            self.ui.error(str(res["error"]))
        elif res.get("rc") not in (0, None):
            self.ui.error(f"{engine.short_label} exited with status {res['rc']}")
        return bool(res.get("ok"))

    def _model_label(self) -> str:
        """What the prompt calls 'the model': the connected subscription's route when there is
        one (its own model if steered), else the endpoint model — as the full-screen app shows."""
        engine_key = str(self.config.get("subscription_engine", "") or "").strip().lower()
        if engine_key:
            from . import subscriptions as subs
            engine = subs.get_engine(engine_key)
            if engine is not None:
                model = str(self.config.get("subscription_model", "") or "").strip()
                return f"{engine.short_label} · {model}" if model else f"{engine.short_label} · subscription"
        return str(self.config.model)

    def _connect_engine(self, engine) -> None:
        """/connect <engine>: route this REPL's turns through the user's own subscription CLI."""
        from . import subscriptions as subs
        try:
            subs.preflight(engine)
        except subs.EngineError as exc:
            self.ui.error(str(exc))
            return
        try:
            subs.validate_engine_mode(engine.key, self.agent.mode)
        except subs.EngineModeUnsupported as exc:
            self.ui.error(f"{exc} — change it with /mode first, then /connect {engine.key}")
            return
        cfg = self.config
        cfg.set("subscription_engine", engine.key)
        cfg.set("subscription_model", "")
        cfg.set("subscription_effort", "")
        self.ui.info(f"{engine.label} now runs your turns  ·  "
                     "/model and /think steer its own model and effort  ·  "
                     "/connect <provider> returns to a model endpoint")

    # ---- Ctrl+B: run in background (dgc/background_now.py) ---------------------------------------
    def _background_now_say(self, line: str) -> None:
        resume = self.ui._pause_working()
        self.console.print(f"[dim]{_markup_literal(line)}[/dim]", highlight=False)
        if resume is not None and not self.agent.cancelled.is_set():
            self.ui.start_working(resume)

    def _background_now_move(self, target: str) -> None:
        moved, _ = self.agent.background_now(target)
        if not moved:
            self._background_now_say("↳ nothing to move: it has already finished")
            return
        for item in moved:
            what = "command" if item["kind"] == "command" else "helper"
            self._background_now_say(f"↳ moved to the background ({what}): {item['label'][:70]}")

    def _background_now_key(self) -> list | None:
        """Ctrl+B: move the one thing the turn waits on, or ask which when there are several."""
        items = self.agent.waiting_now()
        if not items:
            self._background_now_say("↳ the turn is not waiting on a helper or a command")
            return None
        if len(items) == 1:
            self._background_now_move(items[0]["id"])
            return None
        choices = "  ".join(f"{n} {item['label'][:40]}" for n, item in enumerate(items[:9], 1))
        self._background_now_say(f"Run in background: {choices}  a all  (Esc: cancel)")
        return items[:9]

    def _background_now_choice(self, items: list, ch: str) -> None:
        """The key after Ctrl+B's question: a number, a for all, anything else cancels."""
        if ch.lower() == "a":
            for item in items:
                self._background_now_move(item["id"])
        elif ch.isdigit() and 1 <= int(ch) <= len(items):
            self._background_now_move(items[int(ch) - 1]["id"])
        else:
            self._background_now_say("↳ not moved")
        return None

    def _run_turn_live(self, text: str, queue: list[str]) -> None:
        """Run a turn on a worker thread while the main thread watches the keyboard:
        Esc / Ctrl-C interrupts the turn; Enter steers native turns, Tab queues the next turn.
        The reader cleanly hands stdin back when a tool needs an approval prompt."""
        self._followup_queue = queue
        self._queue_paused = False
        self.agent.cancelled.clear()
        self.ui._tool_count = 0
        t0 = time.time()
        self.ui.start_working()          # live spinner until the first token / tool
        done = threading.Event()
        outcome = {"failed": False}

        def work() -> None:
            try:
                outcome["failed"] = self._run_turn_body(text) is False
            except Exception as e:
                outcome["failed"] = True
                self.ui.error(f"{type(e).__name__}: {e}")
            finally:
                take = getattr(self.agent, "take_deferred_steers", None)
                deferred = take() if callable(take) else []
                queue[:0] = deferred
                self._queue_paused = bool(queue) and (outcome["failed"] or self.agent.cancelled.is_set())
                if self._queue_paused:
                    self.ui.info("Follow-ups retained. Send a new prompt to continue the queue.")
                self.ui.stop_working()
                done.set()

        threading.Thread(target=work, daemon=True).start()

        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            done.wait()
            self.ui.turn_complete(time.time() - t0, self.agent.cancelled.is_set(),
                                  failed=outcome["failed"], paused=bool(getattr(self.agent, "_last_turn_pause", "")))
            return

        import select as _sel
        import termios
        import tty
        fd = sys.stdin.fileno()
        live = {"active": threading.Event(), "stop": threading.Event(), "released": threading.Event()}
        live["active"].set()
        self.ui._live = live
        old = termios.tcgetattr(fd)
        buf = ""
        import codecs
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        choosing: list | None = None            # Ctrl+B with several waiting: which one(s)
        try:
            tty.setcbreak(fd)  # char-at-a-time, ECHO off, but keep \n->\r\n and signals
            while not done.is_set():
                if live["stop"].is_set():
                    break                       # an approval prompt needs stdin — hand it over
                try:
                    r, _, _ = _sel.select([fd], [], [], 0.12)
                except (OSError, ValueError):
                    break
                if not r:
                    continue
                try:
                    ch = decoder.decode(os.read(fd, 1))
                except OSError:
                    break
                if choosing is not None:
                    choosing = self._background_now_choice(choosing, ch)
                    continue
                if ch == "\x02":                # Ctrl+B — run what the turn waits on in the background
                    choosing = self._background_now_key()
                    continue
                if ch in ("\x1b", "\x03"):       # Esc / Ctrl-C — interrupt this turn
                    self.agent.cancelled.set()
                    self.ui.stop_working()
                    self.console.print("\n[dim]⎋ interrupting…[/dim]", highlight=False)
                    buf = ""
                elif ch in ("\r", "\n", "\t"):
                    if buf.strip():
                        entry = buf.strip()
                        action = entry.lower()
                        # Every row below prints while the turn's spinner is drawing on this line.
                        resume = self.ui._pause_working()
                        from .commands import resolve_command
                        name, _, arguments = entry[1:].partition(" ") if entry.startswith("/") else ("", "", "")
                        spec = resolve_command(name, "classic")
                        if spec and spec.name == "skills":
                            from .skills import manage_skills
                            try:
                                output = manage_skills(self.config, arguments, catalog=self.agent.skills, read_only=True)
                                self.console.print(terminal_safe_text(redact_text(output, secret_values(self.config))), markup=False)
                            except (OSError, ValueError) as exc:
                                self.ui.error(str(exc))
                        elif spec and spec.name == "mode":
                            self.handle_slash(entry)
                        elif action in ("/goal pause", "/goal clear", "/goal delete"):
                            self.agent.request_goal_control("pause" if action.endswith("pause") else "clear")
                        elif action in ("/goal", "/goal review", "/goal status"):
                            from .goals import review_markdown
                            self.console.print(render.render_markdown(terminal_safe_text(review_markdown(self.agent.goal_snapshot()))))
                        elif ch != "\t" and not entry.startswith("/") and self.agent.steer(entry):
                            self.console.print("↳ applying follow-up", style="dim")
                        else:
                            queue.append(entry)
                            self.console.print(f"[dim]↵ queued: {_markup_literal(entry[:70])}[/dim]", highlight=False)
                        if resume is not None and not self.agent.cancelled.is_set():
                            self.ui.start_working(resume)
                    buf = ""
                elif ch == "\x7f":               # backspace
                    buf = buf[:-1]
                elif ch.isprintable():
                    buf += ch
        except KeyboardInterrupt:
            self.agent.cancelled.set()
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            live["active"].clear()
            live["released"].set()               # let a waiting approval proceed
            self.ui._live = None
        done.wait()
        self.ui.turn_complete(time.time() - t0, self.agent.cancelled.is_set(),
                              failed=outcome["failed"], paused=bool(getattr(self.agent, "_last_turn_pause", "")))


def pips_sandbox_note() -> str:
    """One line when Pulse and Patch commands can't run in their sandbox here and DGC knows the one-time fix (stock
    Ubuntu 23.10+ AppArmor, or no bubblewrap), else "". For `dgc doctor` and the end of `dgc setup`: a Pulse set up
    on such a machine was put off every 30 seconds without a word (ERP session review, 2026-10-18)."""
    try:
        from .pip_execution import capability, machine_fix
        fix = machine_fix()
        if fix is None or capability()["available"]:
            return ""
        return ("Pips: Pulse and Patch commands can't run in their sandbox on this computer ("
                + ("bubblewrap isn't installed" if "bubblewrap" in fix["steps"][0] else
                   "Ubuntu's AppArmor blocks bubblewrap's user namespaces")
                + "). Fix it once: dgc pips execution --fix. Local page checks run anyway.")
    except Exception:            # noqa: BLE001 - a hint, never the check's failure
        return ""


def pips_box_row() -> str:
    """On a Mac, `dgc doctor`'s row for the read-only box that live-data Pips' commands and Troupe checkers' shell run
    in (dgc/checker_box.py): Seatbelt, or why it can't run. "" elsewhere: Linux's says so with Pulse's sandbox."""
    if sys.platform != "darwin":
        return ""
    try:
        from .checker_box import unavailable_reason
        reason = unavailable_reason()
    except Exception as exc:     # noqa: BLE001 - a diagnostic, never the reason doctor fails
        reason = f"{type(exc).__name__}: {exc}"
    return ("Seatbelt (sandbox-exec): live-data Pips' commands and Troupe checkers' shell run read only"
            if not reason else "unavailable: " + reason)


def _doctor_node(c) -> None:
    """The Node.js that Claude Code, Codex and `npx` MCP servers run on: a warning when one is behind Node's latest
    security release or past end of life, with the command that updates it. Never fails doctor (0.52)."""
    from . import node_check
    try:
        findings = node_check.report()
    except Exception:                                   # noqa: BLE001 -- a diagnostic, never the reason doctor fails
        return
    c.print("  [bold]node.js[/bold] — what Claude Code, Codex and npx MCP servers run on")
    if not findings:
        c.print("    [dim]not installed[/dim] — only needed for Claude Code, Codex or MCP servers started with npx\n")
        return
    for f in findings:
        mark = "[green]✓[/green]" if f.state == "ok" else "[yellow]![/yellow]"
        # The version and what it means on one line; the path (copyable, so never folded) and the fix under it.
        c.print(f"    {mark} {_markup_literal(f.version or 'node')} {_markup_literal(f.words)}", highlight=False)
        c.print(f"      {_markup_literal(node_check.shown(f.path))}", highlight=False, soft_wrap=True)
        if f.fix:
            c.print(f"      → {_markup_literal(f.fix)}", highlight=False, soft_wrap=True)
    c.print("")


def run_doctor(config: Config) -> int:
    """`dgc doctor` — verify the endpoint is reachable and the model is available.

    Returns a process exit code: 0 ready, 1 not ready. It used to return nothing, so `dgc doctor`
    exited 0 after printing "✗ cannot reach <endpoint>" — which made it useless in the one place an
    exit code matters, a script or CI step gating on `dgc doctor && …`.
    """
    from . import sandbox
    from .llm import LLMClient
    c = Console()
    sandbox_report = sandbox.capabilities(config)
    sandbox_requested = sandbox.requested(config)
    c.print("[bold]DGC doctor[/bold] — checking your setup\n")
    c.print(f"  endpoint      {terminal_safe_text(config.base_url)}", markup=False,
            highlight=False)
    c.print(f"  model         {terminal_safe_text(config.model)}", markup=False, highlight=False)
    c.print(f"  mode          {terminal_safe_text(config.data.get('mode', 'default'))}", markup=False,
            highlight=False)
    c.print(f"  context_size  {config.get('context_size')}", markup=False, highlight=False)
    c.print(f"  config file   {terminal_safe_text(USER_CONFIG)}", markup=False, highlight=False)
    c.print(f"  sandbox       {'on' if sandbox_requested else 'off'} — "
            f"{terminal_safe_text(sandbox.describe(config))}\n", markup=False, highlight=False)
    if sandbox_requested and sandbox_report.available:
        c.print(f"  sandbox fs    {terminal_safe_text(sandbox_report.filesystem)}", markup=False,
                highlight=False)
        c.print(f"  sandbox home  {terminal_safe_text(sandbox_report.home)}", markup=False,
                highlight=False)
        c.print(f"  sandbox temp  {terminal_safe_text(sandbox_report.temporary)}", markup=False,
                highlight=False)
        c.print(f"  sandbox proc  {terminal_safe_text(sandbox_report.process)}", markup=False,
                highlight=False)
        c.print(f"  sandbox net   {terminal_safe_text(sandbox_report.network)}\n", markup=False,
                highlight=False)
    if sandbox_requested and not sandbox_report.available:
        c.print("  [bold red]✗[/bold red] sandbox is enabled but this platform has no supported backend")
        c.print("    → install bubblewrap on Linux, use sandbox-exec on macOS, or run [bold]/sandbox off[/bold]")
    # installation — which install runs, and which one `dgc update` would change
    try:
        from . import install_layout as _layout
        install_rows, install_notes = _layout.installation_report()
    except Exception as exc:  # a diagnostic must not stop the endpoint check below
        install_rows, install_notes = [], [f"could not inspect the installation: {type(exc).__name__}: {exc}"]
    c.print("  [bold]installation[/bold] — what runs and what `dgc update` changes")
    # soft_wrap: these are mostly paths, and a path folded at the console width cannot be copied.
    for label, value in install_rows:
        c.print(f"    {label:15}{terminal_safe_text(value)}", markup=False, highlight=False,
                soft_wrap=True)
    for note in install_notes:
        c.print(f"  [yellow]![/yellow] {_markup_literal(note)}", highlight=False, soft_wrap=True)
    pips_note = pips_sandbox_note()
    if pips_note:
        c.print(f"  [yellow]![/yellow] {_markup_literal(pips_note)}", highlight=False, soft_wrap=True)
    box_row = pips_box_row()
    if box_row:
        c.print(f"  read-only box {terminal_safe_text(box_row)}", markup=False, highlight=False, soft_wrap=True)
    c.print("")
    # Ask DGC to fix keeps one copy of each project it fixed (dgc/pip_fix.py). Their size is said here
    # and nowhere else; a copy nobody used for 14 days is removed by itself.
    try:
        from .pip_fix import doctor_rows, KEEP_UNUSED_S
        fix_rows = doctor_rows()
    except Exception:                                   # noqa: BLE001 -- a diagnostic, never the reason doctor fails
        fix_rows = []
    if fix_rows:
        c.print(f"  [bold]fix copies[/bold] — one per project Ask DGC to fix worked in; removed after "
                f"{KEEP_UNUSED_S // 86400} days unused")
        for row in fix_rows:
            size = row["bytes"]
            shown = (f"{size / (1024 ** 3):.1f} GB" if size >= 1024 ** 3 else f"{size / (1024 ** 2):.0f} MB"
                     if size >= 1024 ** 2 else f"{size // 1024} KB")
            when = row.get("last_used")
            days = f", last used {int((time.time() - when) // 86400)} days ago" if isinstance(when, (int, float)) else ""
            c.print(f"    {shown:>9}  {terminal_safe_text(row['project'])}{days}", markup=False, highlight=False,
                    soft_wrap=True)
        c.print("")
    # subscription engines — run your own plan through the official first-party CLI
    from . import subscriptions as _subs
    active = str(config.get("subscription_engine", "")).strip().lower()
    active_problem = ""
    c.print("  [bold]subscription engines[/bold] — run your own plan via the official CLI")
    subscription_status = _subs.status()
    for s in subscription_status:
        if s["auth_state"] == "signed_in":
            state = "[green]✓ signed in[/green]"
        elif s["auth_state"] == "check_on_launch":
            state = "[cyan]? auth checked by CLI on launch[/cyan]"
        elif s["auth_state"] == "signed_out":
            state = "[yellow]! not signed in[/yellow]"
        else:
            state = "[dim]not installed[/dim]"
        star = "  [bold cyan]← active[/bold cyan]" if s["key"] == active else ""
        c.print(f"    {s['key']:6} {state}{star}")
    if active in _subs.ENGINES:
        eng = _subs.ENGINES[active]
        c.print(f"  [cyan]→ delegating each turn to {terminal_safe_text(eng.label)}[/cyan] "
                f"(the model endpoint below is only the fallback)\n")
        active_status = next(s for s in subscription_status if s["key"] == active)
        if not active_status["installed"]:
            active_problem = f"the active {eng.short_label} CLI is not installed"
            c.print(f"  [yellow]![/yellow] {terminal_safe_text(active_problem)}\n")
        elif active_status["auth_state"] == "signed_out":
            active_problem = f"the active {eng.short_label} CLI is not signed in"
            c.print(f"  [yellow]![/yellow] but you are not signed in — run "
                    f"[bold]{terminal_safe_text(eng.login_cmd)}[/bold] once\n")
        elif eng.key == "kimi" and str(config.data.get("mode", "default")) != "auto":
            active_problem = "Kimi prompt mode requires DGC auto mode"
            c.print("  [yellow]![/yellow] Kimi's prompt mode is inherently auto-approved; "
                    "select [bold]/mode auto[/bold] or another engine\n")
    else:
        c.print("")
    _doctor_node(c)
    client = LLMClient(config.base_url, config.api_key, config.model,
                       api_mode=str(config.get("api_mode", "auto")))
    try:
        models = client.list_models()
    except Exception as e:
        c.print(f"  [bold red]✗[/bold red] cannot reach {_markup_literal(config.base_url)} — "
                f"{_markup_literal(type(e).__name__)}: {_markup_literal(e)}")
        c.print("    → start your server (ollama serve / llama-server / LM Studio) or fix the URL & key")
        c.print("    → run [bold]dgc setup[/bold] to reconfigure")
        c.print("\n  [bold red]not ready[/bold red] — the endpoint could not be reached.\n")
        return 1
    c.print(f"  [green]✓[/green] endpoint reachable — {len(models)} model(s) offered")
    if config.model in models:
        c.print(f"  [green]✓[/green] model '{_markup_literal(config.model)}' is available")
    else:
        c.print(f"  [yellow]![/yellow] model '{_markup_literal(config.model)}' not offered by this server")
        if models:
            shown = ", ".join(models[:12]) + ("…" if len(models) > 12 else "")
            c.print(f"    available: {terminal_safe_text(shown)}", markup=False, highlight=False)
        c.print("    → set one: [bold]dgc --model <name>[/bold]  or  [bold]dgc setup[/bold]")
    if active_problem:
        c.print(f"\n  [bold red]not ready[/bold red] — {terminal_safe_text(active_problem)}.\n")
        return 1
    if sandbox_requested and not sandbox_report.available:
        c.print("\n  [bold red]not ready[/bold red] — sandboxed shell commands will fail closed.\n")
        return 1
    if config.model not in models:
        # Not fatal: a proxy or gateway may serve a model it does not list. But it is not the
        # unqualified "ready" this printed before, which was the same green line a correct setup
        # got while the very next turn would ask for a model the server had never heard of.
        c.print("\n  [bold yellow]ready, with one warning[/bold yellow] — the selected model is not "
                "in this server's list; set one it offers if the first turn fails.\n")
        return 0
    c.print("\n  [bold green]ready[/bold green] — run [bold]dgc[/bold] to start.\n")
    return 0


def export_training_core(config, *, out: str = "./dgc-training.jsonl", all_projects: bool = False,
                         session: str | None = None, successful_only: bool = False,
                         min_turns: int = 1) -> dict:
    """Shared engine for `dgc export-training` and the `/export-training` slash command.

    Read-only over the persisted transcripts: selects the session files for the chosen scope,
    reshapes + deep-scrubs each into one training record, and writes them as JSONL. Returns a
    summary dict (``scope``/``written``/``skipped``/``out``/``successful_only``) or ``{"error": …}``.
    """
    from . import training_export
    secrets = secret_values(config)
    if session:
        p = sessions_mod.by_id(config.project_root, session)
        if p is None:
            found = sessions_mod.find_global(session)
            p = found[0] if found else None
        if p is None:
            return {"error": f"no session '{session}' found"}
        files = [p]
        scope = f"session {p.stem}"
    elif all_projects:
        files = [row[0] for row in sessions_mod.listing_all(redact_secrets=secrets)]
        scope = "all projects"
    else:
        files = [row[0] for row in sessions_mod.listing(
            config.project_root, redact_secrets=secrets)]
        scope = f"project {config.project_root.name}"
    total = len(files)
    records = list(training_export.iter_training_records(
        files, config, successful_only=successful_only, min_turns=max(1, int(min_turns or 1))))
    out_path = Path(out).expanduser()
    written = training_export.write_jsonl(records, out_path)
    return {"scope": scope, "written": written, "skipped": total - written,
            "out": out_path, "successful_only": successful_only}


def run_export_training(argv: list[str]) -> int:
    """`dgc export-training` — turn real DGC sessions into scrubbed, training-ready JSONL.

    Read-only over the persisted transcripts: reshapes each session into one OpenAI-style
    ``messages`` record (with ``tool_calls``) plus outcome ``meta``, deep-scrubs every field of
    every record through the redaction layer, and writes one JSON object per line.
    """
    parser = argparse.ArgumentParser(
        allow_abbrev=False, prog="dgc export-training",
        description="Export your real DGC sessions as scrubbed fine-tuning JSONL for a local model.")
    parser.add_argument("--out", default="./dgc-training.jsonl", metavar="FILE",
                        help="output JSONL path (default ./dgc-training.jsonl)")
    parser.add_argument("--all", action="store_true",
                        help="export sessions from every project (default: this project's sessions)")
    parser.add_argument("--session", metavar="ID",
                        help="export a single session by id (a unique prefix is accepted)")
    parser.add_argument("--successful-only", action="store_true",
                        help="keep only sessions that show successful work (an edit landed, no edit "
                             "failures, or a completed goal)")
    parser.add_argument("--min-turns", type=int, default=1, metavar="N",
                        help="drop sessions with fewer than N user turns (default 1)")
    args = parser.parse_args(argv)

    config = Config()
    c = Console()

    summary = export_training_core(
        config, out=args.out, all_projects=args.all, session=args.session,
        successful_only=args.successful_only, min_turns=args.min_turns)
    if summary.get("error"):
        c.print(f"  [yellow]![/yellow] {terminal_safe_text(summary['error'])}")
        return 1
    scope = summary["scope"]
    written = summary["written"]
    skipped = summary["skipped"]
    out_path = summary["out"]

    c.print("[bold]DGC export-training[/bold] — your sessions → scrubbed fine-tuning JSONL\n")
    c.print(f"  scope         {terminal_safe_text(scope)}", markup=False, highlight=False)
    c.print(f"  exported      {written} session(s)", markup=False, highlight=False)
    c.print(f"  skipped       {skipped} (empty / below --min-turns"
            + ("/ not successful" if args.successful_only else "") + ")",
            markup=False, highlight=False)
    c.print(f"  output        {terminal_safe_text(out_path)}", markup=False, highlight=False)
    c.print("  secrets       [green]scrubbed[/green] — every field deep-redacted before export")
    if written == 0:
        c.print("\n  [yellow]nothing exported[/yellow] — no matching sessions in this scope.\n")
    else:
        c.print(f"\n  [bold green]done[/bold green] — wrote {written} record(s) "
                f"to {terminal_safe_text(out_path)}\n", markup=True, highlight=False)
    return 0


# Voice is offered at setup, not packed into DGC (docs/CHATDGC.md): a model to write down what you say and a voice to
# read replies aloud, downloaded once and run on this computer. Settings -> Voice in the editor has every choice.
SETUP_VOICE = ("moonshine-base-en", "kitten-mini-en")


def offer_voice(console, *, manager=None, ask=input, interactive=None) -> bool:
    """The setup's last question: turn on voice? Installs SETUP_VOICE on a yes. Asked only at a terminal, and only
    when no voice model is installed yet. True when voice was turned on."""
    from .voice import catalog
    from .voice.manager import VoiceError, VoiceManager
    if not (sys.stdin.isatty() if interactive is None else interactive):
        return False
    manager = manager or VoiceManager()
    try:
        if any(m["installed"] for m in manager.state()["models"]):
            return False
    except Exception:                               # noqa: BLE001 -- an unreadable voice folder: don't ask
        return False
    models = [catalog.model(m) for m in SETUP_VOICE]
    size_mb = sum(m["size"] for m in models) / 1e6 + catalog.RUNTIME["size_mb"]
    console.print("\n  [bold]Voice[/bold]  talk to DGC in the editor, and hear replies read aloud")
    answer = ask(f"  turn on voice? a one-time download of about {size_mb:.0f} MB, run on this computer [y/N] › ").strip().lower()
    if answer not in ("y", "yes"):
        console.print("  voice: any time, in the editor's Settings → Voice", markup=False, highlight=False)
        return False
    for m in models:
        last = [0.0]

        def progress(stage: str, done: int, total: int, name=m["name"]) -> None:
            now = time.monotonic()
            if stage == "download" and total and now - last[0] < 0.5 and done < total:
                return
            last[0] = now
            said = {"runtime": "installing the voice engine", "download": f"downloading {done / 1e6:.0f} of {total / 1e6:.0f} MB",
                    "verify": "checking it", "unpack": "unpacking", "done": "done"}.get(stage, stage)
            print(f"\r  {name}: {said}\033[K", end="", flush=True)
        try:
            manager.install(m["id"], progress)
            print()
        except VoiceError as exc:
            print()
            console.print(f"  voice: {exc} — try again in the editor's Settings → Voice", markup=False, highlight=False)
            return False
    console.print("  voice is on: press the microphone in any DGC chat", markup=False, highlight=False)
    return True


def run_setup(config: Config) -> None:
    """`dgc setup` — interactive first-run wizard: pick a provider, key, model, context."""
    from .llm import LLMClient
    c = Console()
    c.print("\n[bold]DGC setup[/bold] — point DGC at a model you run\n")
    from .menu import select
    from . import subscriptions as _subs
    # Subscription engines first — run your own Claude/Codex/Qwen/Kimi plan via its official CLI.
    subs_status = _subs.status()
    sub_labels = [f"{s['label']} — your own subscription" for s in subs_status]
    sub_hints = [("✓ signed in" if s["auth_state"] == "signed_in"
                  else ("authentication checked securely by the CLI on launch"
                        if s["auth_state"] == "check_on_launch" else
                        f"not signed in · run: {s['login_cmd']}" if s["installed"]
                        else "CLI not installed")) for s in subs_status]
    keys = list(PROVIDERS)
    # ChatGPT · your plan (dgc/chatgpt_plan.py): DGC's own agent on a Plus or Pro plan, after the subscription apps.
    from . import chatgpt_plan as _plan
    plan_state = _plan.status()["state"]
    plan_label = ["ChatGPT · your plan (Plus or Pro): DGC's own agent on your plan"]
    plan_hint = ["✓ connected" if plan_state == "connected" else "sign in with ChatGPT in your browser"]
    prov_labels = sub_labels + plan_label + [PROVIDERS[k]["label"] for k in keys] + ["custom endpoint (enter your own URL)"]
    prov_hints = sub_hints + plan_hint + [PROVIDERS[k]["base_url"] for k in keys] + [""]
    idx = select("Provider", prov_labels, prov_hints)
    if idx is None:
        c.print("[dim]cancelled[/dim]"); return
    n_sub = len(subs_status)
    if idx < n_sub:
        s = subs_status[idx]
        try:
            _subs.validate_engine_mode(s["key"], str(config.get("mode", "default")))
        except _subs.EngineModeUnsupported:
            auto_warning(c)
            accepted = input(
                f"  {s['label'].split(' (')[0]} requires full-auto; enable it? [y/N] › "
            ).strip().lower() in ("y", "yes")
            if not accepted:
                c.print("  [dim]cancelled — provider and permission mode were not changed[/dim]\n")
                return
            config.set("mode", "auto")
        config.set("subscription_engine", s["key"])
        config.set("subscription_model", "")
        config.set("subscription_effort", "")
        c.print(f"\n  [bold green]selected[/bold green] {terminal_safe_text(s['label'])} — "
                f"DGC will run each turn through your subscription via the official CLI.")
        if s["auth_state"] == "signed_in":
            c.print("  [green]✓ already signed in.[/green]")
        elif s["auth_state"] == "check_on_launch":
            c.print("  [cyan]authentication will be verified by the official CLI on first run.[/cyan]")
        else:
            c.print(f"  [yellow]sign in first:[/yellow] run "
                    f"[bold]{terminal_safe_text(s['login_cmd'])}[/bold] once, then retry.")
        c.print('  try it:  [bold]dgc -p "list the files in this folder"[/bold]  ·  '
                "[bold]dgc doctor[/bold] to verify\n")
        return
    idx -= n_sub                          # shift back into the direct-model provider list
    on_plan = idx == 0
    if on_plan:
        if plan_state != "connected" and _plan.cli(["connect"]) != 0:
            c.print("  [dim]not connected — provider unchanged[/dim]\n")
            return
        base_url, api_key = _plan.API, _plan.PLAN_KEY
    idx -= 1
    if on_plan:
        pass
    elif idx < len(keys):
        prov = PROVIDERS[keys[idx]]
        base_url, api_key = prov["base_url"], prov["api_key"]
        if prov["needs_key"]:
            api_key = _provider_key(keys[idx], prov) or api_key
    else:
        base_url = input("  base URL (…/v1) › ").strip()
        if not base_url:
            c.print("[dim]cancelled[/dim]"); return
        base_url, _bu_changed = normalize_custom_base_url(base_url)
        if _bu_changed:
            c.print(f"  [dim]normalized endpoint to {base_url} (OpenAI-compatible path)[/dim]")
        from getpass import getpass
        api_key = getpass("  API key (blank for local) › ").strip() or "sk-local"
    config.set("subscription_engine", "")     # a direct model turns delegation back off
    config.set("base_url", base_url)
    if on_plan:
        config.set("api_mode", "responses")
    elif idx < len(keys):
        config.set("api_mode", "auto")
    config.set("api_key", api_key)
    client = LLMClient(config.base_url, config.api_key, config.model,
                       api_mode=str(config.get("api_mode", "auto")))
    try:
        models = client.list_models()
    except Exception as e:
        c.print(f"  [yellow]couldn't list models[/yellow] ({type(e).__name__}) — set one by name below.")
        models = []
    model_changed = False
    if models:
        mi = select("Model", models[:60])
        if mi is not None:
            config.set("model", models[mi])
            model_changed = True
    else:
        m = input(f"  model name [{config.model}] › ").strip()
        if m:
            config.set("model", m)
            model_changed = True
    if model_changed:
        from .agent import recommended_window
        selected_client = LLMClient(
            config.base_url, config.api_key, config.model,
            api_mode=str(config.get("api_mode", "auto")))
        suggested_context = recommended_window(config, selected_client, config.model)
        if suggested_context:
            config.set_model_window(suggested_context)
    cs = input(f"  context window in tokens [{config.get('context_size')}] › ").strip()
    if cs.isdigit():
        config.set("context_size", int(cs))
    skeys = list(SEARCH_PROVIDERS)
    si = select("Web search  (optional — powers the web_search tool)",
                [SEARCH_PROVIDERS[k]["label"] for k in skeys])
    sk = skeys[si] if si is not None else "duckduckgo"
    config.set("search_provider", sk)
    meta = SEARCH_PROVIDERS[sk]
    if meta["needs_key"] or meta.get("optional_key"):
        _ask_search_key(config, sk, meta)           # this provider's own key, never another's
    if meta["needs_url"]:
        config.set("search_url", input(f"  base URL for {meta['label']} › ").strip())
    offer_voice(c)
    c.print(f"\n  [bold green]saved[/bold green] → {_markup_literal(USER_CONFIG)}")
    c.print(f"  endpoint {terminal_safe_text(config.base_url)}  ·  "
            f"model {terminal_safe_text(config.model)}  ·  "
            f"context {config.get('context_size')}  ·  search {config.get('search_provider')}",
            markup=False, highlight=False)
    pips_note = pips_sandbox_note()
    if pips_note:
        c.print(f"  [yellow]![/yellow] {_markup_literal(pips_note)}", highlight=False, soft_wrap=True)
    c.print("  run [bold]dgc[/bold] to start  ·  [bold]dgc doctor[/bold] to verify\n")


def run_help() -> None:
    """`dgc help` — CLI commands + in-REPL commands, for new users."""
    c = Console()
    c.print("\n[bold]DGC[/bold] — a coding-agent CLI for the models you run  [dim](Built by Mohit Kalra)[/dim]\n")
    c.print("[bold]command line[/bold]")
    c.print("  dgc                     start the interactive agent")
    c.print("  dgc setup               configure provider / model / context")
    c.print("  dgc doctor              check the endpoint + model are reachable")
    c.print("  dgc help                this help")
    c.print("  dgc -p \"<task>\"         run one task and exit  (add --mode auto for hands-off)")
    c.print("  git diff | dgc -p \"…\"   piped input is appended to the prompt; -p - reads it as the prompt")
    c.print("  dgc -p … --output-format json   the dgc serve event stream, ending in a result object")
    c.print("  dgc -p … --output FILE --print-session-id      save the answer · print the id for --resume")
    c.print("  dgc --add-dir PATH --allow-tool RULE --sandbox on|off|read-only   per-run permissions")
    c.print("  dgc --mode MODE         default | acceptEdits | plan | auto")
    c.print("  dgc -c / --continue     resume the most recent session in this directory")
    c.print("  dgc --resume            pick a past session to resume")
    c.print("  dgc --classic           inline mode: the transcript stays in your terminal's scrollback")
    c.print("  dgc update              update DGC to the latest version")
    c.print("  dgc export [ID] [FILE]  save a session as Markdown")
    c.print("  dgc trust               list the folders the trust gate skips  (dgc trust revoke N|PATH|here)")
    c.print("  dgc notes [QUERY]       what this project already learned, across sessions")
    c.print("  dgc usage               tokens counted on this machine, by system, model and day  (--range R, --system NAME, --json)")
    c.print("  dgc export-training     export your sessions as scrubbed fine-tuning JSONL")
    c.print("  dgc protocol describe   inspect the installed headless/editor contract as JSON")
    c.print("  dgc skills              list, create, install and manage skill packages")
    c.print("  dgc mcp                 manage servers, resources, prompts and connections")
    c.print("  dgc pips                local manual jobs  (enable · create · run · report · context · serve)")
    c.print("  dgc serve · dgc acp     editor back-ends (JSON over stdio · Agent Client Protocol)")
    c.print("  dgc ps · dgc stop       what DGC is running here, a session with no window too · save and stop one")
    c.print("  dgc bug                 where to report a bug")
    c.print("  dgc <command> --help    usage for any of the above")
    c.print("  dgc --model N --base-url URL --api-key-env NAME   configure without exposing a key\n")
    render_help(c)


def run_usage(argv: list[str]) -> int:
    """`dgc usage [--range R] [--system NAME] [--json]`: the local token ledger, read-only.

    It never builds a Config or an Agent: reading the ledger needs no endpoint, key or project. The DGC Router's
    systems (to name each computer) are read from the user's config.json.
    """
    from . import usage_ledger
    parser = argparse.ArgumentParser(
        prog="dgc usage", allow_abbrev=False,
        description="Tokens and requests DGC counted on this machine, by system, by model and by day.")
    parser.add_argument("--range", dest="range_name", default="7d",
                        help="today, 7d, 30d, month or all (default 7d)")
    parser.add_argument("--system", default="",
                        help="one system only: a DGC Router system (NAS), This computer, or a cloud service "
                             "(Ollama Cloud, Anthropic)")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    try:
        args = parser.parse_args(argv)
        range_name = usage_ledger.normalize_range(args.range_name)
        report, system, systems = usage_ledger.system_report(range_name, args.system)
    except SystemExit as exc:
        return int(exc.code or 0)
    except ValueError as exc:
        print(f"dgc usage: {exc}", file=sys.stderr)
        return 2
    if args.json:
        # The terminal's JSON also lists every system of the range and the one it was filtered to (the editor
        # builds its By system list from the rows).
        out = {**report, "by_system": systems}
        if system:
            out["system"] = system
        print(json.dumps(out, indent=2))
    else:
        Console().print(render.render_markdown(usage_ledger.format_report(
            report, shell=True, system=system, by_system=None if system else systems)))
    return 1 if report.get("error") else 0


SUBCOMMAND_USAGE: dict[str, str] = {
    "setup": "dgc setup                          configure provider, model and context interactively",
    "doctor": "dgc doctor                         check that the endpoint and model are reachable",
    "watch-github": "dgc watch-github LINK              follow a pull request or an Actions run, one line per new thing",
    "readonly-db": "dgc readonly-db [show|set|clear|guide]  this project's read-only database, for Troupe checkers",
    "artifacts": "dgc artifacts [list|show|open|export|restore|rm]  the documents, decks, sheets, dashboards and pages DGC made",
    "mods": "dgc mods [allow|on|off|install|remove|validate|test|dev]  your mods, and the tools for writing one",
    "help": "dgc help                           the command overview",
    "update": "dgc update [--rollback|--version X|--list]  install the latest DGC beside this one, or switch versions",
    "export": "dgc export [ID] [FILE]             save a session as Markdown (default: the most recent, to ~/.dgc/exports)",
    "trust": "dgc trust [revoke N|PATH|here]     list the folders the trust gate skips, or forget one",
    "notes": "dgc notes [QUERY]                  what this project already learned; searches the trace",
    "usage": "dgc usage [--range today|7d|30d|month|all] [--system NAME] [--json]   tokens counted on this machine, by system, model and day",
    "export-training": "dgc export-training [--help]       export sessions as scrubbed fine-tuning JSONL",
    "chat": "dgc chat [QUESTION] [--resume ID] [--list [QUERY]] [--export ID [-o FILE]] [--model M] [--think L] [--search off|auto|on] [--temporary] [--file PATH] [--json]  ChatDGC in the terminal",
    "serve": "dgc serve                          headless JSON backend for editor front-ends (stdio)",
    "ps": "dgc ps [--json]                    the DGC processes on this computer: windows, work, sessions",
    "stop": "dgc stop PID|SESSION|--windowless [--force]  save and stop a DGC process (one running with no window)",
    "acp": "dgc acp                            Agent Client Protocol backend (JSON-RPC over stdio)",
    "protocol": "dgc protocol describe|validate     inspect or validate the editor/headless contract",
    "bug": "dgc bug                            where to report a bug or request a feature",
    "skills": "dgc skills [list|reload|show NAME|enable NAME|disable NAME|create NAME [--user]|install DIR [--user] [--allow-external]]",
    "plugin": "dgc plugin list|search [TEXT]|install NAME [--accept-license ID]|sign-in NAME [--scopes A,B|none]|show NAME|key NAME [--remove]|installed",
    "pips": "dgc pips enable|workspaces|workspace|list|create|show|run|runs|report|cancel|pause|resume-job|archive|restore|propose|accept|reject|versions|context|session-outcome|memory|notifications|activity|serve|status|health|stop|resume  (dgc pips COMMAND --help)",
    "chatgpt-plan": "dgc chatgpt-plan connect|status|sign-out [--json]  ChatGPT · your plan: DGC on your Plus or Pro plan",
    "router": "dgc router status|add|edit|remove|test|on|off|find|hardware|suggest [--json]  DGC Router: your other computers that run models (dgc router COMMAND --help)",
    "node": "dgc node serve|token|stats|install-service|uninstall-service  read-only hardware stats for DGC Router on another computer",
    "images": "dgc images list|add|edit|remove|test|default|generate [--json]  your image generators (dgc images COMMAND --help)",
    "videos": "dgc videos list|add|make|jobs|show|stop|open|library [--json]  video generation (dgc videos COMMAND --help)",
    "mcp": "dgc mcp ...                        manage MCP servers, resources, prompts and connections",
}


def _subcommand_help(name: str) -> int:
    """`--help` on a subcommand prints its usage and exits; it never runs the subcommand."""
    print("usage: " + SUBCOMMAND_USAGE[name])
    if name == "update":
        print("  Downloads install.sh from $DGC_BASE_URL (default https://vibedgc.com) to a temporary\n"
              "  file and runs it with bash. The new version is built in its own directory; the dgc\n"
              "  launcher switches to it only once it is complete, so a failed update leaves the\n"
              "  current version running.\n"
              "  --rollback     switch back to the version that was active before the last switch\n"
              "                 (when none is recorded, the newest kept version older than the active one)\n"
              "  --version X    switch to kept version X, or install X if it is the published release\n"
              "  --list         show the kept versions and which one is active\n"
              "  Exit status: 0 done, 1 failed (previous version still active), 2 usage error,\n"
              "  3 another update is running.")
    return 0



def _stdin_is_terminal() -> bool:
    try:
        return bool(sys.stdin) and sys.stdin.isatty()
    except (AttributeError, OSError, ValueError):
        return False


def _serve_config() -> Config:
    """The config `dgc serve` runs on. An SDK app's isolated session runs in the mode the app asked
    for, as a mode named with `dgc --mode` does: reopening a transcript never lowers it. Published
    SDK 0.6.9 cannot correct a restored mode after a resume (0.6.10 sends set_mode), so on CLI 0.47.0
    its sessions ran in whatever lower mode the transcript was saved in."""
    config = Config()
    if os.environ.get("DGC_SDK_ISOLATED") == "1":
        config.mode_explicit = True
    elif os.environ.get("DGC_EDITOR_SESSION") == "1" and config.get("mode") == "auto":
        # In the editor Auto is confirmed for one Work chat at a time (Settings
        # says so), so no editor process starts in a saved Auto: one 0.50.0
        # saved from an editor chat, or one chosen with `dgc` in a terminal.
        # The saved value stays; a CLI/SDK run that asks for Auto keeps it.
        config.hold("mode", "default")
    return config

def main(argv: list[str] | None = None) -> int | None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # A dgc started from a versioned install marks its version as in use, so an update's
    # retention never deletes the tree under a running process (no-op for any other install).
    from .install_layout import hold_runtime_lock
    hold_runtime_lock()
    # The editor's time zone by a name this system knows (an old ICU name from Windows, under WSL: dgc/wsl.py).
    from .wsl import settle_time_zone
    settle_time_zone()
    if raw_argv and raw_argv[0] in SUBCOMMAND_USAGE:
        # Every subcommand honours the universal help reflex BEFORE anything can run. Six of
        # eleven used to execute instead — `dgc update --help` piped a remote installer into bash.
        if any(value in ("--help", "-h") for value in raw_argv[1:]) and raw_argv[0] not in ("export-training", "protocol"):
            if raw_argv[0] == "pips":
                from .pip_cli import parser as pips_parser
                try:
                    pips_parser().parse_args(raw_argv[1:])
                except SystemExit as exc:
                    return int(exc.code or 0)
            if raw_argv[0] == "router":
                from .router_cli import main as router_main
                return router_main(raw_argv[1:])
            if raw_argv[0] == "node":
                from .node import main as node_main
                return node_main(raw_argv[1:])
            if raw_argv[0] == "images":
                from .images_cli import main as images_main
                return images_main(raw_argv[1:])
            if raw_argv[0] == "videos":
                from .videos_cli import main as videos_main
                return videos_main(raw_argv[1:])
            if raw_argv[0] == "chat":
                from .chat_cli import parser as chat_parser
                chat_parser().print_help()
                return 0
            return _subcommand_help(raw_argv[0])
        if raw_argv[0] == "mcp":
            from .mcp_management import manage_mcp, USAGE
            cfg = Config()
            from .mcp import MCPManager
            ui = UI()
            manager = MCPManager(cfg.project_root, disabled_names=cfg.get("disabled_mcp_servers", []),
                                 client_capabilities=Agent._mcp_client_capabilities(ui))
            agent = Agent(cfg, ui, mcp=manager)
            try:
                if len(raw_argv) >= 3 and raw_argv[1] in ("resources", "templates", "prompts", "read", "prompt"):
                    runtime = cfg.mcp_runtime_servers()
                    name = raw_argv[2]
                    if name not in runtime:
                        raise ValueError("Unknown MCP server")
                    manager.connect_all({name: runtime[name]}, cancel=agent.cancelled, input_handler=agent._handle_mcp_input)
                result = manage_mcp(cfg, agent.mcp, shlex.join(raw_argv[1:]), agent=agent)
                output = json.dumps(result, ensure_ascii=False, indent=2) if isinstance(result, dict) else result
                print(terminal_safe_text(redact_text(output, secret_values(cfg))))
                return 0
            except (OSError, ValueError) as exc:
                print(terminal_safe_text(redact_text(str(exc), secret_values(cfg))), file=sys.stderr)
                return 1
            finally:
                agent.mcp.stop_all()
        if raw_argv[0] == "skills":
            from .skills import manage_skills
            cfg = Config()
            try:
                print(terminal_safe_text(redact_text(manage_skills(cfg, shlex.join(raw_argv[1:])), secret_values(cfg))))
                return 0
            except (OSError, ValueError) as exc:
                print(terminal_safe_text(redact_text(str(exc), secret_values(cfg))), file=sys.stderr)
                return 1
        if raw_argv[0] == "plugin":
            from .mcp import MCPManager
            from .plugins import PluginError, handle as handle_plugin
            cfg = Config()
            ui = UI()
            manager = MCPManager(cfg.project_root, disabled_names=cfg.get("disabled_mcp_servers", []),
                                 client_capabilities=Agent._mcp_client_capabilities(ui))
            try:
                return handle_plugin(cfg, raw_argv[1:], ui=ui, manager=manager)
            except PluginError as exc:
                print(terminal_safe_text(str(exc)), file=sys.stderr)
                return 1
            finally:
                manager.stop_all()
        if raw_argv[0] == "help":
            run_help(); return
        if raw_argv[0] == "export-training":
            return run_export_training(raw_argv[1:])
        if raw_argv[0] == "bug":
            print("\n  Report a bug or request a feature:\n"
                  "    https://github.com/OpenPeach-ai/dgc/issues\n")
            return
        if raw_argv[0] == "update":
            return run_update(raw_argv[1:])
        if raw_argv[0] == "notes":
            from .notes import handle_command
            cfg = Config()
            agent = Agent(cfg, UI())
            Console().print(render.render_markdown(handle_command(agent, " ".join(raw_argv[1:]))))
            return 0
        if raw_argv[0] == "usage":
            return run_usage(raw_argv[1:])
        if raw_argv[0] == "watch-github":
            # A chat watches a pull request or CI (work-watch-events): the model runs this as a monitor.
            from .github_watch import main as watch_github
            return watch_github(raw_argv[1:])
        if raw_argv[0] == "trust":
            from .trust import handle_trust_command
            cfg = Config()
            message = handle_trust_command(cfg, cfg.project_root, " ".join(raw_argv[1:]))
            Console().print(render.render_markdown(message))
            # `dgc trust here` is a usage error — the working form is `dgc trust revoke here` —
            # and it exited 0, so a script could not tell it from a folder that was forgotten.
            return 2 if message.lstrip().lower().startswith("usage:") else 0
        if raw_argv[0] == "export":
            return run_export(raw_argv[1:])
        if raw_argv[0] == "serve":
            # headless JSON backend for editor front-ends — stdout is protocol-only,
            # so this returns before the banner / update-check ever run.
            from .headless import serve
            serve(_serve_config()); return
        if raw_argv[0] == "ps":
            from .ps_cli import run_ps
            return run_ps(raw_argv[1:])
        if raw_argv[0] == "stop":
            from .ps_cli import run_stop
            return run_stop(raw_argv[1:])
        if raw_argv[0] == "acp":
            # Agent Client Protocol (JSON-RPC over stdio) for Zed/JetBrains/Neovim/Emacs.
            from .acp import serve as acp_serve
            acp_serve(); return
        if raw_argv[0] == "pips":
            from .pip_daemon import handle_command
            return handle_command(Config(), raw_argv[1:])
        if raw_argv[0] == "chatgpt-plan":
            # ChatGPT · your plan (dgc/chatgpt_plan.py): sign in with ChatGPT; --json is how the editor asks.
            from .chatgpt_plan import cli as plan_cli
            return plan_cli(raw_argv[1:])
        if raw_argv[0] == "router":
            # DGC Router (dgc/router_cli.py): no model, no session; --json for scripts.
            from .router_cli import main as router_main
            return router_main(raw_argv[1:])
        if raw_argv[0] == "node":
            # dgc node (dgc/node.py): DGC Router's read-only hardware stats, on the other computer.
            from .node import main as node_main
            return node_main(raw_argv[1:])
        if raw_argv[0] == "images":
            # Image generators (dgc/images_cli.py): no model, no session; --json for scripts.
            from .images_cli import main as images_main
            return images_main(raw_argv[1:])
        if raw_argv[0] == "videos":
            # Video generation (dgc/videos_cli.py): no model, no session; --json for scripts.
            from .videos_cli import main as videos_main
            return videos_main(raw_argv[1:])
        if raw_argv[0] == "mods":
            # The user's mods, and the tools for writing one (dgc/mods/cli.py).
            from .mods.cli import main as mods_main
            return mods_main(raw_argv[1:])
        if raw_argv[0] == "artifacts":
            # Everything DGC made that the user keeps (dgc/artifact_cli.py): no model, no session.
            from .artifact_cli import main as artifacts_main
            return artifacts_main(raw_argv[1:])
        if raw_argv[0] == "readonly-db":
            # A connection string is a secret: `set` reads it from the terminal or a pipe, never argv.
            from .readonly_database import command as readonly_db_command
            if os.environ.get("DGC_AGENT_SHELL") == "1" and raw_argv[1:2] in (["set"], ["clear"]):
                print("dgc readonly-db: changing it is your decision; run it in your own terminal.", file=sys.stderr)
                return 2
            return readonly_db_command(Config().project_root, raw_argv[1:])
        if raw_argv[0] == "chat":
            # ChatDGC in the terminal: the editor's chats, its service in this process (dgc/chat_cli.py).
            from .chat_cli import main as chat_main
            cfg = Config()
            for warning in cfg.credential_warnings:
                print(f"warning: {warning}", file=sys.stderr)
            return chat_main(cfg, raw_argv[1:])
        if raw_argv[0] == "protocol":
            # Contract discovery/validation is intentionally side-effect-free: no Config, update
            # check, model endpoint, session, or user-state access.
            from .protocol_cli import main as protocol_main
            return protocol_main(raw_argv[1:])
        cfg = Config()
        for warning in cfg.credential_warnings:
            print(f"warning: {warning}", file=sys.stderr)
        if raw_argv[0] == "setup":
            try:
                run_setup(cfg)
            except KeyboardInterrupt:
                # Ctrl+C is how a person leaves a questionnaire: say so, never a traceback. Exit 130, as for SIGINT.
                print("\nSetup cancelled. Run dgc setup again when you're ready.", file=sys.stderr)
                raise SystemExit(130) from None
            return
        # The exit code is the whole point of `doctor` in a script.
        raise SystemExit(run_doctor(cfg))

    parser = argparse.ArgumentParser(
        allow_abbrev=False,
        prog="dgc", description="DGC — a coding-agent CLI for the models you run",
        epilog="commands: setup · doctor · help · update · export · export-training · usage · protocol · skills · plugin · mcp · "
               "pips · chat · serve · acp · bug  (dgc <command> --help for each)  ·  dgc -p '<task>' runs one task")
    parser.add_argument("-p", "--prompt", help="run a single prompt non-interactively and exit")
    parser.add_argument("--mode", choices=MODES, help="permission mode for this session")
    parser.add_argument("--think", choices=DELEGATED_THINK_LEVELS,
                        help="thinking level for this session (with -p --engine, that delegated turn only)")
    ultra_group = parser.add_mutually_exclusive_group()
    ultra_group.add_argument("--ultra", dest="ultra", action="store_true", default=None,
                             help="use extended reasoning and proactive bounded sub-agents for this session")
    ultra_group.add_argument("--no-ultra", dest="ultra", action="store_false",
                             help="disable the Ultra execution profile for this session")
    parser.add_argument("--model",
                        help="model name (interactive: saved as your default; with -p: this run only)")
    parser.add_argument("--engine", metavar="NAME", default=None,
                        help="with -p, run the one-shot turn through a subscription CLI "
                             "(claude|codex|qwen|kimi|copilot) via your own login, without changing config; "
                             "native: DGC's own model loop for this run, whatever route is saved")
    parser.add_argument("--base-url", help="OpenAI-compatible endpoint URL (interactive: saved; with -p: this run only)")
    parser.add_argument("--api-mode", choices=("auto", "ollama", "anthropic", "chat_completions", "responses"),
                        default=None, help="with -p: the endpoint's API for this run only (default: as saved)")
    parser.add_argument("--api-key-env", metavar="NAME",
                        help="read the endpoint API key from environment variable NAME without persisting it")
    parser.add_argument("--trust", action="store_true",
                        help="persist this workspace as trusted, then run non-interactive acceptEdits/auto")
    parser.add_argument("-c", "--continue", dest="cont", action="store_true",
                        help="resume the most recent session in this directory")
    parser.add_argument("--resume", nargs="?", const="", default=None, metavar="ID",
                        help="resume a past session by id (dgc --resume <id>), or pick one (dgc --resume)")
    parser.add_argument("--autonomous-gate", metavar="CMD", default=None,
                        help="a check command native local/API turns must pass before stopping; "
                             "delegated subscription turns bypass it")
    parser.add_argument("--autonomous-max-turns", type=int, default=None, metavar="N",
                        help="bound on failed --autonomous-gate retries before the turn stops (default 30)")
    parser.add_argument("--classic", action="store_true", help="use the classic inline REPL instead of the full-screen app")
    parser.add_argument("--output-format", choices=("text", "json"), default="text",
                        help="with -p: text, or the NDJSON event stream `dgc serve` speaks, ending in a result object")
    parser.add_argument("--output", metavar="FILE", default=None,
                        help="with -p: also write the final answer to FILE")
    parser.add_argument("--print-session-id", action="store_true",
                        help="with -p: print the session id on stderr, for --resume")
    parser.add_argument("--add-dir", action="append", metavar="PATH", default=None,
                        help="let this run read and edit files under PATH as well (repeatable)")
    parser.add_argument("--allow-tool", action="append", metavar="RULE", default=None,
                        help='pre-approve a tool for this run, e.g. "Bash(npm test)" or "Edit" (repeatable)')
    parser.add_argument("--sandbox", choices=("on", "off", "read-only"), default=None,
                        help="confine shell commands for this run; read-only also denies every file edit")
    parser.add_argument("--safe-mode", action="store_true",
                        help="run with every mod turned off (dgc mods lists them)")
    parser.add_argument("--version", action="version", version=f"dgc {__version__}")
    args = parser.parse_args(argv)
    if args.safe_mode:
        os.environ["DGC_SAFE_MODE"] = "1"        # every process this one starts runs with mods off too
    if not args.prompt:          # one-shot `-p` has no banner to show an update in — skip the check
        refresh_update_async()

    config = Config()
    for warning in config.credential_warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if args.engine is not None and args.prompt is None:
        parser.error("--engine is available only with -p/--prompt")
    if args.api_mode is not None and args.prompt is None:
        parser.error("--api-mode is available only with -p/--prompt")
    native = args.engine is not None and args.engine.strip().lower() == "native"
    if native:
        # DGC's own model loop for this run (a Pip's sub-agent with Work tools runs on the model its runner names):
        # never the subscription CLI the saved route may name. For this process only.
        args.engine = ""
        if str(config.get("subscription_engine", "") or "").strip():
            config.data["subscription_engine"] = ""
            config.mark_ephemeral("subscription_engine")
    for flag, given in (("--output-format json", args.output_format == "json"),
                        ("--output", args.output is not None),
                        ("--print-session-id", args.print_session_id)):
        if given and args.prompt is None:
            parser.error(f"{flag} is available only with -p/--prompt")
    apply_run_flags(config, args, parser)
    # Work out the one-shot route before applying native model/thinking overrides.  When a
    # subscription engine owns this turn, --model/--think are vendor-CLI pass-throughs for this
    # invocation only; they must not silently rewrite the fallback native route in config.json.
    _oneshot_engine = (str(args.engine if args.engine is not None
                           else config.get("subscription_engine", "")).strip().lower()
                       if args.prompt is not None else "")
    _interactive_engine = (
        str(config.get("subscription_engine", "") or "").strip().lower()
        if args.prompt is None else ""
    )
    _override_engine = _oneshot_engine or _interactive_engine
    if args.think == "max" and not _override_engine:
        parser.error("--think max is available only when a subscription route is active")
    if _override_engine:
        from . import subscriptions as _subscriptions
        _override_spec = _subscriptions.get_engine(_override_engine)
        if args.think and _override_spec is not None and not _override_spec.supports_effort():
            parser.error(f"{_override_spec.short_label} does not expose a reasoning-effort flag; "
                         "select its reasoning model with --model instead")
        if args.mode is not None or args.prompt is not None:
            try:
                _subscriptions.validate_engine_mode(
                    _override_engine, args.mode or str(config.get("mode", "default")))
            except _subscriptions.EngineModeUnsupported as exc:
                parser.error(str(exc))
    # One-shot runs are scripts and benchmarks: a --model/--base-url there is for THIS run and must
    # not become the user's default. The interactive launch keeps the documented behaviour of
    # `dgc --model N --base-url URL` as a way to configure without exposing a key.
    _persist_flags = args.prompt is None
    if args.base_url:
        config.set("base_url", args.base_url, persist=_persist_flags)
        if not _persist_flags:
            # persist=False only skips the save at THIS moment. save() diffs against the load-time
            # baseline, so the next save from anywhere in the process writes it anyway.
            config.mark_ephemeral("base_url")
    if args.api_mode is not None:
        config.set("api_mode", args.api_mode, persist=False)
        config.mark_ephemeral("api_mode")
    if args.api_key_env:
        if args.api_key_env not in os.environ:
            parser.error(f"environment variable {args.api_key_env!r} is not set")
        config.set_runtime_secret("api_key", os.environ[args.api_key_env])
    if args.model and not _oneshot_engine:
        if _interactive_engine:
            config.data["subscription_model"] = args.model
        else:
            config.set("model", args.model, persist=_persist_flags)
            if not _persist_flags:
                config.mark_ephemeral("model")
    # These are applied straight into `config.data`, so on a one-shot run they must be declared
    # ephemeral or the next save writes them as the user's standing configuration. That is exactly
    # what `--trust` did: `dgc -p --mode auto --trust` marked the workspace trusted AND left
    # `mode: auto` in config.json, so a flag meant for one scripted run became the permanent
    # permission mode. `--model`/`--base-url` above already had this via `persist=_persist_flags`;
    # these never got the same treatment.
    if args.mode:
        config.data["mode"] = args.mode
        config.mode_explicit = True                   # --continue/--resume keep it
        if not _persist_flags:
            config.mark_ephemeral("mode")
    if args.think and not _oneshot_engine:
        if _interactive_engine:
            config.data["subscription_effort"] = "" if args.think == "off" else args.think
            if not _persist_flags:
                config.mark_ephemeral("subscription_effort")
        else:
            config.data["thinking"] = args.think
            if not _persist_flags:
                config.mark_ephemeral("thinking")
    if args.ultra is not None:
        config.data["ultra_mode"] = args.ultra
        if not _persist_flags:
            config.mark_ephemeral("ultra_mode")
    if args.autonomous_gate is not None:
        config.data["autonomous_gate"] = args.autonomous_gate
        if not _persist_flags:
            config.mark_ephemeral("autonomous_gate")
    if args.autonomous_max_turns is not None:
        config.data["autonomous_max_turns"] = args.autonomous_max_turns
        if not _persist_flags:
            config.mark_ephemeral("autonomous_max_turns")
    if args.model and not _oneshot_engine and _interactive_engine and not _persist_flags:
        config.mark_ephemeral("subscription_model")   # the one --model branch that bypassed set()

    if args.prompt is not None:
        from .trust import is_trusted, mark_trusted, trust_for_this_run
        if args.trust:
            mark_trusted(config, config.project_root)
        elif os.environ.get("DGC_TRUST_THIS_RUN") == "1":
            trust_for_this_run(config, config.project_root)   # (a Pip's Work-tools sub-agent: this run only, never saved)
        elif config.data.get("mode") in ("acceptEdits", "auto") and not is_trusted(config, config.project_root):
            parser.error("non-interactive acceptEdits/auto requires a trusted workspace; review it, then add --trust")

    cli = CLI(config, ui=_json_oneshot_ui(config)
              if args.prompt is not None and args.output_format == "json" else None)

    # session persistence (transcripts resume across runs)
    # The person at the terminal reopened it (no -p, not a script on stdin): it comes back in the mode it had, even one
    # that asks less than the default. `dgc -p --continue` only lowers it (Agent._restore_session_mode).
    person_reopens = args.prompt is None and _stdin_is_terminal()
    if args.cont:
        p = sessions_mod.latest(config.project_root)
        if p:
            n = cli.agent.load_session(p, saved_mode=person_reopens)
            cli.ui.info(f"resumed session ({n} messages) — {p.name}")
            cli._show_restored_todos()
            if cli.agent.own_session_soon():
                cli.agent.compact_resumed_session()
        else:
            cli.ui.info("no previous session here — starting fresh")
            cli.agent.session_file = sessions_mod.new_path(config.project_root)
    elif args.resume is not None and args.resume != "":     # `dgc --resume <id>` → load it directly
        p = sessions_mod.by_id(config.project_root, args.resume)
        if p:
            n = cli.agent.load_session(p, saved_mode=person_reopens)
            cli.ui.info(f"resumed session ({n} messages) — {p.stem}")
            cli._show_restored_todos()
            if cli.agent.own_session_soon():
                cli.agent.compact_resumed_session()
        else:
            cli.ui.info(f"no session '{args.resume}' in this project — starting fresh")
            cli.agent.session_file = sessions_mod.new_path(config.project_root)
    elif args.resume is not None:                           # `dgc --resume` → pick from a list
        items = sessions_mod.listing(
            config.project_root, redact_secrets=secret_values(config))
        if items:
            from .menu import select
            labels = [f"{sessions_mod.when(ts)}  ({cnt} msgs)  {(nm + ' · ' if nm else '')}{prev}"
                      for (pp, ts, prev, cnt, nm) in items[:20]]
            si = select("Resume a session", labels)
            if si is not None:
                cli.agent.load_session(items[si][0], saved_mode=person_reopens)
                cli._show_restored_todos()
                if cli.agent.own_session_soon():
                    cli.agent.compact_resumed_session()
            else:
                cli.agent.session_file = sessions_mod.new_path(config.project_root)
        else:
            cli.agent.session_file = sessions_mod.new_path(config.project_root)
    else:
        cli.agent.session_file = sessions_mod.new_path(config.project_root)

    if args.prompt is not None:
        # A session another DGC has open: say where (the turn below is refused, and nothing is written).
        cli._check_owner(interactive=False)
        try:
            code = _run_oneshot(cli, config, args, parser,
                                _held_to_dgc_tools(config, _oneshot_engine, args.model, args.think))
            sys.stdout.flush()
        except BrokenPipeError:
            # The reader went away (`dgc -p ... | head -1`). Say nothing more: point stdout at
            # /dev/null so the interpreter's own final flush cannot print a traceback and exit 120.
            _silence_stdout()
            return EXIT_READER_GONE
        return code
    else:
        import atexit

        from . import termbg
        termbg.apply(config)                 # dark canvas on a light terminal, for the whole session
        atexit.register(termbg.reset)
        # atexit does NOT run when SIGTERM or SIGHUP takes the default disposition, and a closed
        # terminal window sends exactly those: without this the user's shell inherits DGC's canvas
        # and keeps it until they reset(1) by hand. Handle the signal, hand the colors back, then
        # finish dying the way an unhandled signal would (see termbg.resend).
        _stop_handlers: dict = {}

        def _restore_terminal_and_die(signum) -> None:
            termbg.reset()
            termbg.resend(signum, _stop_handlers)

        _stop_handlers.update(termbg.install_stop_handler(_restore_terminal_and_die))
        try:
            from .trust import confirm_trust
            if not confirm_trust(config, config.project_root):   # first-run trust gate
                return
            if config.get("artifact_autostart", True):   # bring saved artifact previews back up
                try:
                    from . import artifacts
                    artifacts.autostart_if_pending(
                        int(config.get("artifact_port", 45000)),
                        lan=(str(config.get("artifact_bind", "localhost")).lower() == "lan"),
                        hostname=str(config.get("artifact_hostname", "") or ""))
                except Exception:
                    pass
            if args.classic or not sys.stdout.isatty():
                # A session another DGC has open: where, what runs there, and the choices (the full screen asks
                # in its own way, once it is up).
                cli._check_owner()
                cli._say_mode_note()          # the full screen says it with the history it shows
                if not getattr(cli, "_quit_requested", False):
                    cli.repl()
            else:
                from .tui import TUI
                return TUI(config, agent=cli.agent).run()   # non-zero when a /update failed
        finally:
            termbg.restore_stop_handlers(_stop_handlers)
            termbg.reset()
            _print_resume_hint(cli.agent, config)   # after the alt-screen is restored — no blank lines


def _say_not_offered_once(owner, config, engine_key: str, say) -> None:
    """Dev Mode's switch is on but this CLI can't be held to DGC's tools (Kimi Code, Qwen Code, Copilot CLI): said once
    per session, in plain words, and the turn runs as before."""
    from .work_cli import not_offered_now
    reason = not_offered_now(config, engine_key)
    said = owner.__dict__.setdefault("_not_offered_said", set()) if hasattr(owner, "__dict__") else set()
    if reason and engine_key not in said:
        said.add(engine_key)
        say(reason)


def _held_to_dgc_tools(config, engine_key: str, model, think) -> str:
    """`dgc -p` with Dev Mode's "Work on a subscription uses DGC's tools" on: Claude Code or Codex is this run's model
    only (dgc/work_cli.py) and the turn is DGC's own. --model and --think go to that CLI, for this run only, as they do
    for a turn handed to it. Returns the engine to hand the turn to whole: "" when DGC runs it."""
    from . import dev_mode
    engine = str(engine_key or "").strip().lower()
    if (engine not in dev_mode.SUBSCRIPTION_TOOLS_ENGINES or not dev_mode.on(config)
            or config.get("dev_subscription_tools", False) is not True):
        return engine
    configured = str(config.get("subscription_engine", "") or "").strip().lower()
    changes = {"subscription_engine": engine}
    if model is not None:
        changes["subscription_model"] = str(model).strip()
    elif configured != engine:
        changes["subscription_model"] = ""            # another CLI than the saved one: its own default model
    if think is not None:
        changes["subscription_effort"] = "" if think == "off" else str(think)
    elif configured != engine:
        changes["subscription_effort"] = ""
    for key, value in changes.items():
        if config.data.get(key) != value:
            config.data[key] = value
            config.mark_ephemeral(key)               # this run's, never written as the default
    return ""


def _run_subscription_oneshot(config, agent, engine_key: str, prompt: str, cont: bool,
                              *, model_override: str | None = None,
                              effort_override: str | None = None) -> int:
    """One-shot turn delegated to the user's own logged-in first-party CLI (their
    subscription). DGC streams the vendor CLI's output; the vendor owns auth, the
    model call, its tools, and its ToS. Returns a process exit code."""
    from . import subscriptions as subs
    ui = agent.ui
    engine = subs.get_engine(engine_key)
    if engine is None:
        ui.error(f"unknown subscription engine {engine_key} — one of: {', '.join(subs.ENGINE_KEYS)}")
        return 1
    if getattr(agent, "_pending_images", None):
        agent._pending_images = None
        ui.error("subscription CLI delegation does not yet support DGC image attachments; "
                 "no vendor process was started")
        return 1
    try:
        subs.preflight(engine)
    except subs.EngineError as e:
        ui.error(str(e))
        return 1
    ui.info(f"running your turn through {engine.label}…")
    configured_engine = str(config.get("subscription_engine", "")).strip().lower()
    model = (str(model_override).strip() if model_override is not None else
             str(config.get("subscription_model", "")).strip()
             if configured_engine == engine.key else "")
    effort = (str(effort_override).strip() if effort_override is not None else
              str(config.get("subscription_effort", "")).strip()
              if configured_engine == engine.key else "")
    # Subscription configuration uses an empty value for the vendor's default effort.  Keep
    # --think off useful without sending a value that first-party CLIs do not accept.
    if effort == "off":
        effort = ""
    if effort and not engine.supports_effort():
        ui.error(f"{engine.short_label} does not expose a reasoning-effort flag; omit --think or "
                 "choose its reasoning model with --model")
        return 1
    try:
        # The run's UI renders the stream exactly as a native `dgc -p` turn does: text as it
        # arrives, tool cards with their edit diffs — inline, or as NDJSON events.
        res = subs.delegate_turn(config, agent, ui, engine, prompt,
                                 model=model, effort=effort, cont=bool(cont))
    except subs.EngineError as e:
        ui.error(str(e))
        return 1
    if res.get("timeout"):
        ui.error("the delegated turn hit the time budget and was stopped")
        return 1
    if res.get("cancelled"):
        ui.error("delegated turn was stopped")
        return 1
    if res.get("error"):
        ui.error(str(res["error"]))
    elif res.get("rc") not in (0, None):
        ui.error(f"{engine.short_label} exited with status {res['rc']}")
    return 0 if res.get("ok") else 1


_MAX_STDIN_BYTES = 2 * 1024 * 1024


def _piped_stdin() -> bool:
    """Whether stdin is something that was piped or redirected in, and can safely be read.

    Only a pipe or a regular file — `git diff | dgc -p …`, `dgc -p - < notes.txt`. A terminal is
    the user, and anything else (most importantly an inherited socket, which is what a supervisor,
    an editor or a background launcher hands down) is NOT input: reading it blocks until a peer
    that will never write decides to close. `dgc -p` hung forever in exactly that shape.
    """
    import stat as stat_mod
    stream = sys.stdin
    if stream is None:
        return False
    try:
        if stream.isatty():
            return False
        mode = os.fstat(stream.fileno()).st_mode
    except (AttributeError, OSError, ValueError):
        return False
    return stat_mod.S_ISFIFO(mode) or stat_mod.S_ISREG(mode)


_SILENT_PIPE_NOTE_S = 3.0


def _note_a_silent_pipe(stream) -> None:
    """A pipe is read to its end, as it should be (`slow-tests | dgc -p "why did it fail"`). But a pipe nobody writes
    to or closes looks the same: ssh without a terminal, `wsl.exe` over ssh, a CI step. `dgc -p` then waited with no
    word. Measured 2026-10-23 on Windows: four minutes of silence until the timeout. When nothing has arrived after a
    few seconds, say so once on stderr, and keep waiting: what was piped still counts."""
    try:
        import select
        ready, _, _ = select.select([stream.fileno()], [], [], _SILENT_PIPE_NOTE_S)
    except (OSError, ValueError, TypeError, AttributeError):
        return
    if not ready:
        try:
            sys.stderr.write("dgc: waiting for piped input on stdin. If there is none, run with < /dev/null.\n")
            sys.stderr.flush()
        except (OSError, ValueError):
            pass


def _oneshot_prompt(prompt: str) -> str:
    """`-p` reads piped input too: `git diff | dgc -p "review"` appends the diff to the prompt,
    and `-p -` is the input alone. A terminal, /dev/null, or an inherited socket contributes
    nothing."""
    stream = sys.stdin
    data = ""
    if _piped_stdin():
        _note_a_silent_pipe(stream)
        try:
            data = stream.read(_MAX_STDIN_BYTES + 1)
        except (OSError, ValueError):
            data = ""
    truncated = len(data) > _MAX_STDIN_BYTES
    data = data[:_MAX_STDIN_BYTES].rstrip("\n")
    if not data.strip():
        return "" if prompt == "-" else prompt
    note = "\n[input truncated at 2 MB]" if truncated else ""
    if prompt == "-":
        return data + note
    return f"{prompt}\n\n<input from stdin>\n{data}{note}\n</input>"


def _silence_stdout() -> None:
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError, AttributeError):
        pass


def _last_assistant_text(agent) -> str:
    for message in reversed(getattr(agent, "messages", []) or []):
        if isinstance(message, dict) and message.get("role") == "assistant":
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def apply_run_flags(config, args, parser) -> None:
    """--add-dir / --allow-tool / --sandbox apply to this run only.

    The rules go to ``config.session_permissions``, which the permission engine merges with the
    saved rules and ``config.save()`` never writes, and the sandbox choice is set without
    persisting. The plumbing already served the editor bridge; the CLI just never wired it.
    """
    from pathlib import Path
    from .permissions import Rule
    allow: list[str] = []
    deny: list[str] = []
    for raw in (getattr(args, "add_dir", None) or []):
        try:
            path = Path(str(raw)).expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            parser.error(f"--add-dir: {raw} does not exist")
        if not path.is_dir():
            parser.error(f"--add-dir: {raw} is not a directory")
        allow.append(f"ExternalDirectory({path})")
    for raw in (getattr(args, "allow_tool", None) or []):
        try:
            allow.append(Rule.parse(str(raw), "allow").render())
        except ValueError as exc:
            parser.error(f"--allow-tool: {exc}")
    choice = getattr(args, "sandbox", None)
    if choice:
        config.set("sandbox", choice != "off", persist=False)
        config.data["sandbox_read_only"] = choice == "read-only"
        # This function's contract is "this run only", for every surface that calls it. Without
        # marking them, the next save in the process writes both into config.json and a one-off
        # `--sandbox read-only` becomes the user's standing configuration.
        config.mark_ephemeral("sandbox", "sandbox_read_only")
        # The persistent interpreter runs OUTSIDE the OS sandbox -- bwrap wraps the shell, not the
        # kernel -- so asking for ANY confinement and leaving python available leaves exactly one
        # tool that can write anywhere the user can and read the home directory the sandbox just
        # masked from bash. `--sandbox on` needs this as much as `read-only` does; only read-only
        # additionally denies the edit tools. (permissions.UNSANDBOXED_CODE_TOOLS does the same for
        # a session policy, which is why it is a deny rule here rather than a refusal in the tool.)
        if choice != "off":
            deny.append("Python")
        if choice == "read-only":                      # deny wins over every mode and rule
            deny += ["Write", "Edit", "MultiEdit", "ApplyPatch"]
    if allow or deny:
        existing = getattr(config, "session_permissions", None) or {}
        config.session_permissions = {
            "allow": [*(existing.get("allow") or []), *allow],
            "ask": list(existing.get("ask") or []),
            "deny": [*(existing.get("deny") or []), *deny],
        }


def _json_oneshot_ui(config):
    """`-p --output-format json`: the `dgc serve` event stream on stdout, every blocking question
    answered on the spot — a script has nobody to ask — and a closing `result` object."""
    from .headless import HeadlessUI, permission_choices
    from .protocol import Emitter, PendingRequests

    class _OneShotJsonUI(HeadlessUI):
        non_interactive = True
        permission_mode = ""        # _run_oneshot sets the real one once the agent exists
        todo_clear_hint = ""        # a script has no slash line to type `/todo clear` into

        def __init__(self, emitter, pending):
            super().__init__(emitter, pending)
            # stdout carries only events; anything the CLI prints directly goes to stderr
            self.console = Console(file=sys.stderr, highlight=False)
            self.deny_reason = ""

        def approve_live(self, name, args, call_id=None, *, recheck=None):
            rule = str(rule_for(name, args))
            self.em.emit("permission_request", id=None, call_id=call_id, name=name, args=args,
                         command=(args.get("command") if name == "bash" else None),
                         suggested_rule=rule, choices=permission_choices(name),
                         decision="deny", reason="non-interactive run")
            self.deny_reason = ("non-interactive run: permission was not granted; the user can "
                                + _rerun_advice(rule, name, args,
                                                getattr(self, "permission_mode", "")))
            return "no"

        def present_plan(self, plan):
            self.em.emit("plan_proposal", id=None, plan=plan,
                         choices=["auto", "acceptEdits", "default", "reject"],
                         decision="reject", reason="non-interactive run")
            self.plan_feedback = ("non-interactive run: the plan cannot be approved here; stop and "
                                  "report it as your final answer")
            return None

        def ask_questions(self, questions, call_id=None):
            # The v14 request, answered on the spot like its permission/plan siblings.
            self.em.emit("options_request", id=None, call_id=call_id if isinstance(call_id, str) else None,
                         questions=list(questions), decision=None, reason="non-interactive run")
            return {"outcome": "unavailable", "answers": {}}

        def mcp_input(self, server, kind, payload, *, cancel=None):
            return {"action": "cancel"}

    return _OneShotJsonUI(Emitter(sys.stdout, sanitizer=lambda event: redact_value(
        event, secret_values(config))), PendingRequests())


def _end_one_shot_children(agent, *, grace_s: float = 10.0) -> int:
    """`dgc -p` exits with this turn. Stop the background sub-tasks still running, and let them settle.

    Their threads are daemons, so the exit used to kill them mid-step -- or mid-way through writing
    the user's files, the half-applied delta `wait_finalizers` exists to prevent. Stopped, a child
    keeps what it wrote in its own checkout as retained work (`/tasks` applies or drops it) instead
    of integrating it; one with no checkout of its own has already written into the project. Waits,
    bounded, for each to wind down, then for any integration already past its lease. Returns how
    many were stopped.
    """
    jobs = getattr(agent, "_detached_jobs", None) or {}
    stop = getattr(agent, "stop_detached", None)
    if not jobs or not callable(stop):
        return 0
    stopped = stop()
    deadline = time.monotonic() + grace_s
    while getattr(agent, "_detached_jobs", None) and time.monotonic() < deadline:
        time.sleep(0.05)
    waiter = getattr(agent, "wait_finalizers", None)
    still = waiter(2.0) if callable(waiter) else ""
    if stopped:
        print(f"dgc: stopped {stopped} background sub-task{'s' if stopped != 1 else ''} still "
              "running when this one-shot run ended; work in its own checkout is kept for /tasks.",
              file=sys.stderr)
    if still:
        print(f"dgc: {still}", file=sys.stderr)
    return stopped


def _run_oneshot(cli, config, args, parser, engine_key: str) -> int:
    """`dgc -p`: one turn, then exit with 0 on success — as text, or as NDJSON events."""
    json_mode = args.output_format == "json"
    prompt = _oneshot_prompt(args.prompt)
    if not prompt.strip():
        parser.error("-p - reads the prompt from stdin, which was empty")
    cli.ui.non_interactive = True
    cli.ui.permission_mode = str(getattr(cli.agent, "mode", "") or "")
    # A pipe or a file gets the answer and nothing else, as `codex exec` does: thinking, tool steps and notices
    # go to stderr, where a terminal still shows them. The model's reasoning used to land in
    # `answer=$(dgc -p …)`. A terminal sees the run exactly as before. A subscription engine too: its status line and
    # its streamed text go to stderr, its answer once to stdout (it printed both on stdout: the answer twice, 24 Nov).
    answer_only = not json_mode and not _stdout_is_terminal()
    if answer_only:
        cli.ui.console = cli.console = Console(file=sys.stderr, theme=render.markdown_theme(), highlight=False)
        cli.ui._theme_pushed = False
    started = time.time()
    prior_messages = getattr(cli.agent, "messages", []) or []
    prior_count = len(prior_messages)
    prior_tail = prior_messages[-1] if prior_messages else None

    def session_id() -> str:
        sf = getattr(cli.agent, "session_file", None)
        return sf.stem if sf else ""
    if json_mode:
        cli.ui.em.emit("turn_start", turn_id="t1", prompt=prompt, session_id=session_id())
    if engine_key:
        from .session_turn_events import foreground_turn
        _say_not_offered_once(cli, config, engine_key, lambda line: cli.ui.info(line))
        with foreground_turn("vendor"):
            ok = _run_subscription_oneshot(
                config, cli.agent, engine_key, cli.expand_mentions(prompt),
                bool(args.cont or args.resume is not None),
                model_override=args.model, effort_override=args.think) == 0
    else:
        if config.data.get("mode") == "auto" and not json_mode:
            print("⚠ auto mode: DGC will run every command and file write with no approval.", file=sys.stderr)
        from .session_turn_events import foreground_turn
        with foreground_turn("foreground_continue" if args.cont else "foreground_prompt"):
            ok = cli.agent.run_turn(cli.expand_mentions(prompt)) is not False
        if not json_mode:
            cli.ui.stop_working()   # -p never calls turn_complete(): a turn can end on a live spinner
        cli.ui.end_stream()
        if not json_mode:
            print(file=sys.stderr if answer_only else sys.stdout)
        _end_one_shot_children(cli.agent)
    current_messages = getattr(cli.agent, "messages", []) or []
    unchanged = len(current_messages) == prior_count and (not current_messages or current_messages[-1] is prior_tail)
    # A preflight refusal on a resumed session has no new answer. Never export
    # the previous turn's assistant text as this failed request's result.
    text = "" if not ok and unchanged else _last_assistant_text(cli.agent)
    # A plan-mode run's result is the plan it reported, not the sentence the model ended on.
    reported_plan = getattr(cli.ui, "reported_plan", "")
    if not json_mode and isinstance(reported_plan, str) and reported_plan.strip():
        text = reported_plan
    if args.output:
        from pathlib import Path
        target = Path(args.output).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + ("\n" if text and not text.endswith("\n") else ""), encoding="utf-8")
    if json_mode:
        cancelled = bool(getattr(cli.agent, "cancelled", None) and cli.agent.cancelled.is_set())
        cli.ui.em.emit("turn_end", turn_id="t1",
                       reason="completed" if ok else ("cancelled" if cancelled else "error"),
                       token_estimate=int(cli.agent.estimate_tokens() or 0))
        cli.ui.em.emit("result", ok=ok, text=text, session_id=session_id(),
                       elapsed_s=round(time.time() - started, 3),
                       usage=dict(getattr(cli.agent, "usage_totals", {}) or {}),
                       output=str(args.output) if args.output else None)
    elif args.print_session_id and session_id():
        print(f"session: {session_id()}", file=sys.stderr)
    if answer_only and text:
        try:
            sys.stdout.write(text if text.endswith("\n") else text + "\n")
            sys.stdout.flush()
        except BrokenPipeError:             # `dgc -p … | head -1`: the reader has what it wanted
            _silence_stdout()
            return EXIT_READER_GONE
    return 0 if ok else 1


def _stdout_is_terminal() -> bool:
    try:
        return sys.stdout.isatty()
    except (AttributeError, ValueError, OSError):
        return False


def run_export(argv: list[str]) -> int:
    """`dgc export [ID] [FILE]` — save a session as Markdown, the most recent one by default."""
    from rich.console import Console
    c = Console()
    cfg = Config()
    ident = argv[0] if argv and not argv[0].startswith("-") else ""
    target = argv[1] if len(argv) > 1 and not argv[1].startswith("-") else None
    path = sessions_mod.by_id(cfg.project_root, ident) if ident else sessions_mod.latest(cfg.project_root)
    if path is None:
        c.print("  [yellow]no session found[/yellow] "
                + ("for that id" if ident else "in this project — start one with dgc"))
        return 1
    try:
        record = sessions_mod.load_record(path, cfg.project_root)
        out = sessions_mod.export_markdown(
            path, cfg.project_root, record.get("messages", []), target=target,
            name=str(record.get("name") or ""), model=str(cfg.model or ""),
            redact_secrets=secret_values(cfg))
    except (OSError, ValueError) as exc:
        c.print(f"  [red]export failed:[/red] {_markup_literal(terminal_safe_text(str(exc)))}")
        return 1
    print(terminal_safe_text(str(out)))
    return 0


def _print_resume_hint(agent, config) -> None:
    """The single epilogue printed to the normal screen after the full-screen app exits — ONE block
    offering both ways to come back (the quick `--continue` and the exact `--resume <id>`), so there
    aren't two separate 'Resume this session' notices. Only when a real conversation happened, so a
    glance-and-quit leaves nothing behind."""
    sf = getattr(agent, "session_file", None)
    if not sf or len([m for m in getattr(agent, "messages", []) if m.get("role") != "system"]) < 2:
        return
    name = None
    try:
        name = sessions_mod.name_of(sf, config.project_root)
    except Exception:
        pass
    tty = sys.stdout.isatty()
    dim, bold, rst = ("\x1b[2m", "\x1b[1m", "\x1b[0m") if tty else ("", "", "")
    cont = "dgc --continue"
    res = f"dgc --resume {terminal_safe_text(sf.stem)}"
    exp = f"dgc export {terminal_safe_text(sf.stem)}"
    cls = "dgc --classic"
    w = max(len(cont), len(res), len(exp), len(cls)) + 4   # align the descriptions past the longest command
    safe_name = terminal_safe_text(name).replace("\n", " ") if name else ""
    nm = f" {dim}({safe_name}){rst}" if safe_name else ""
    sys.stdout.write(f"\n  Resume this session{nm}:\n")
    sys.stdout.write(f"    {bold}{cont}{rst}{' ' * (w - len(cont))}{dim}the most recent in this folder{rst}\n")
    sys.stdout.write(f"    {bold}{res}{rst}{' ' * (w - len(res))}{dim}this exact session{rst}\n")
    # Nothing the full-screen app showed survives in the terminal's scrollback; these do.
    sys.stdout.write(f"    {bold}{exp}{rst}{' ' * (w - len(exp))}{dim}save it as Markdown{rst}\n")
    sys.stdout.write(f"    {bold}{cls}{rst}{' ' * (w - len(cls))}{dim}inline mode: the transcript stays in your scrollback{rst}\n\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()

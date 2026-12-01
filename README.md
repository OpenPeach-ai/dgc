<div align="center">

<img src="docs/dgc-logo.png" alt="DGC" width="380">

# Vibe DGC

**A coding-agent CLI for the models *you* run** — the same `///` you see in the terminal.
Built by Mohit Kalra.

</div>

<p align="center"><img src="docs/demo.gif" alt="DGC in VS Code: one prompt, two helpers build an invoicing app side by side, the tests pass and the app runs" width="860"></p>
<p align="center"><sub>One prompt in VS Code: two helpers build a small invoicing app side by side, 29 tests pass, and it runs. Sped up from 19 minutes, on DeepSeek V4.1 Flash through Ollama.</sub></p>

---

DGC is an interactive coding agent that lives in your terminal and points at **the model endpoint you choose**: local Ollama, llama.cpp, LM Studio, or vLLM; native Anthropic or OpenAI; and compatible clouds such as OpenRouter, Groq, DeepSeek, Together, and Mistral.

It can also hand each turn to a coding subscription you already pay for (Claude Code, Codex, Qwen Code, Kimi or GitHub Copilot) through the vendor's official CLI, and the same harness sits in VS Code and Cursor, beside **ChatDGC**, a chat for everything else, and **DGC Pips**, for the work you come back to.

![DGC builds and tests an invoicing app from one prompt](.github/assets/dgc-demo-readme.gif)

<sub>One prompt in the editor: DGC builds an invoicing app, runs its tests, and opens the result.</sub>

![Vibe DGC — the CLI welcome screen](docs/welcome.png)

<sub>The welcome screen, pointed at your own local model — the `///` mark, the session menu, and the **mode · model** status line.</sub>

Pure Python 3.10+, five dependencies (`rich`, `prompt_toolkit`, `requests`, `ddgs` for web search, `pypdf` for reading PDFs). With a local model and local-only integrations, prompts and selected code can stay on your machine; cloud models and remote integrations receive the context or requests you direct to them. A configured language server receives workspace metadata and full text for documents queried through code intelligence.

![A Work session in VS Code: the side bar with Home, Work, Chat, Library and Pips, and one turn's sheet, document, slides, page and dashboard](docs/editor-work.webp)

<sub>The same agent inside your editor's side bar. One prompt made a sheet, a document, slides, a page and a dashboard, each opening in its own editor; the Edited card keeps its count and Undo in sight. Installs alongside the CLI ([VS Code · Cursor](https://vibedgc.com/vscode/)).</sub>

## Install

One line — nothing needs root:

```bash
curl -fsSL https://vibedgc.com/install.sh | bash
```

The installer also checksum-verifies the DGC extension and installs it into each of
`cursor`, `code` and `codium` it finds on `PATH`. Prefix the command with
`DGC_SKIP_EXTENSION=1` to install only the CLI.

Then point it at a model and go:

```bash
dgc setup     # pick a provider + model, interactively
dgc doctor    # check it can reach your model
dgc           # start the interactive agent
```

<sub>Prefer to do it by hand? See [Manual install](#manual-install). Want your own coding agent to set it up? See [Let your agent install it](#let-your-agent-install-it).</sub>

## In your editor: Home, Work, Chat, Library and Pips

The VS Code and Cursor extension keeps everything in one side bar, with a dock at its foot for the sessions, chats, Pips
and folders you pin.

- **Home** — cards you arrange: what needs you (answer some right on the card), what is new, what is running, your token
  use, quick starts, notes (lock one with a PIN), a clock and the weather.
- **Work** — DGC's coding sessions: the same agent as the terminal, with structured tools, readable diffs and an
  Edited card with Undo. **Goals**: type `/goal fix the flaky tests` and DGC works until it's done, checking in when it
  runs long. **Steps** tick off as a turn works, and "make a checklist for X and work through it" keeps a checklist you
  can see, with proof for each item. **Plan mode** asks what it needs on a question card, then shows the plan for you to
  approve in plain words. **Auto mode** runs routine steps and stops a risky one (outside the project, credentials,
  deleting, sending data out, system changes, publishing) and says why; what you asked for in so many words goes ahead.
  **Helpers** work beside the session on a model of your choice, and the agent map shows them all. A session keeps
  running through a window reload; archive the ones you're done with.
- **ChatDGC — a chat for everything else.** Ask anything that isn't code. It looks things up and cites every page,
  researches in depth, reads your files and draws the charts. Your own model answers, and your chats stay on your
  computer. Spaces, incognito chats, Study mode, interactive answers, the plugins you turned on, and your voice.
  [vibedgc.com/chatdgc](https://vibedgc.com/chatdgc) · [guide](docs/CHATDGC.md)
- **Library** — every document, deck, sheet, page, dashboard, checklist and design DGC made, and the pictures, videos
  and files you kept, with search, filters and favorites.
- **DGC Pips — for the work you come back to.** One kind of Pip: each has its own chat, its own computer (a real
  desktop with a browser, files and a terminal), and with a folder, its own copy of that folder, so nothing in your
  project changes until you apply its change. Choose how much it asks: **Ask me first**, **Approve for me** or **Do it
  all**; a payment stays inside the daily dollar limit you set. Give it routines, give it a folder later, or none.
  A Pip can hand a fix to a sub-agent (one with Work's tools when the fix needs your real folder), check the work and
  tell you when it's done. `@Tile checker check the tax rounding` from any chat hands a Pip the job, and its answer
  comes back where you asked. Pips run on Linux, macOS and Windows (DGC inside WSL 2), in the CLI (`dgc pips`), the
  extension and the SDK. [vibedgc.com/pips](https://vibedgc.com/pips) · [guide](docs/PIPS.md)
- **DGC Browser** — one Chrome, signed in as you, in its own walled profile, from the dock. Your Pips use it for the
  sites you allow ("Let Scout use this site?"); you can watch the tab they work in. Over Remote-SSH it streams into an
  editor tab, sharp and one to one.

![A Pip's chat: Tile checker answers questions about its folder, with Needs you and Your Pips in the side bar](docs/pip-chat.webp)

<sub>A Pip's chat. Tile checker works in its own copy of the project; what waits on you shows above its chat and under Needs you.</sub>

**What DGC makes, you can keep and change.** A document, slides, a sheet, a page, a dashboard over data you allow (it
refreshes when the data changes), a checklist, or a **design**: ask for "a landing page for my bakery, desktop and
phone" and DGC draws each artboard on a canvas while you watch; pick a part to change it, play it as a prototype,
download it. Every version is kept, with Compare. **Comment** on any of them: select a sentence, a cell or a part of a
design and ask DGC to change it, or accept its suggestion.

![A design on the canvas: a bakery's landing page drawn as a desktop and a phone artboard beside the Work chat](docs/design-canvas.webp)

<sub>"Design a landing page for a bakery, desktop and phone": both artboards on the canvas beside the chat.</sub>

**In all of them:** type `@` to name a plugin, an Output, a Pip or a file. One model picker, with a fallback model for
when yours can't answer and a separate model for helpers, shows what each model can do. Alt+Enter keeps a later message
above the box, where you can drag it, steer it in or remove it. **Trace** beside a finished answer replays what it did.
Point at a link for a preview. Pictures open in the chat, download to your computer and save to the Library. You need
only one provider: a signed-in Claude Code or Codex alone runs Work, ChatDGC and your Pips.

Pips can work together: a **Workflow** passes an exact result through two to four Pips, asking at each handoff or within
a route you reviewed. Core, your first Pip, can propose new Pips, and each waits for your Create.

## Plugins, apps and MCP

**Settings ▸ Plugins** lists the plugins DGC offers: GitHub, Linear, Notion, Sentry, Stripe, Supabase and Cloudflare, Cardboard, Runway and Higgsfield for video, connectors such as Composio, Zapier, Make, n8n and Arcade, and many more. Install one (or run `dgc plugin install NAME`) and its tools join the same list as the built-ins: one route, one permission prompt, one set of hooks and redaction. Hosted plugins need no Node.js: DGC connects to them itself. A plugin that comes with a card (MCP Apps, as in Claude and ChatGPT) shows it right in the chat, in Work, ChatDGC and a Pip's chat, fenced off from everything else, and the terminal opens it in your browser. Any MCP server works too; see [MCP servers](#whats-in-the-box).

## The SDK

Embed the DGC harness in an application or a CI job: `pip install dgc-sdk` for Python, or the TypeScript package `@vibedgc/sdk`. The same client reaches ChatDGC (`dgc.chat()`: ask, stream, deep research, Study mode, Trace), the Pips of your profile (`session.pips`), DGC Router (`session.router`), your picture and video generators (`session.images`, `session.videos`) and plugin cards (`session.cards`), and one session can move to another provider (`session.set_model`). See [vibedgc.com/sdk](https://vibedgc.com/sdk/) and [`sdk/`](sdk/).

## Connect any model in one command

`dgc setup` walks you through these with **arrow-key menus** (↑/↓ or j/k · enter · esc to go back) — as do `/connect`, `/models`, `/search` and `/resume` inside the REPL:

| Preset | Endpoint | Notes |
|---|---|---|
| `ollama` | `localhost:11434/v1` | local, default |
| `llamacpp` | `localhost:8080/v1` | `llama-server` from llama.cpp |
| `lmstudio` | `localhost:1234/v1` | LM Studio |
| `vllm` | `localhost:8000/v1` | vLLM |
| `openai` | `api.openai.com` | prompts for API key |
| `openrouter` | `openrouter.ai` | 100s of models, one key |
| `groq` · `deepseek` · `together` · `mistral` | — | cloud, prompt for key |

vLLM, SGLang and llama.cpp set the context window when they start (`--max-model-len`, `--context-length`, `-c`). DGC reads it from the server and uses it from the first turn; the context meter says **Set by the server: 32K** and how to change it there.

```
/connect ollama
/connect openrouter        # securely prompts for the key
/models                 # list what the endpoint serves
/model qwen3.6:27b-q8_0
```

## Native local/API permission modes

Switch live with `/mode` (cycles) or `/mode <name>`, or launch with `--mode`:

| Mode | Behavior |
|---|---|
| `default` | structured reads auto-run; model-requested file writes and shell commands ask by baseline |
| `acceptEdits` | file edits auto-approved by baseline; shell commands ask by baseline |
| `plan` | **read-only** — the agent researches and proposes a plan you approve |
| `auto` | **full-auto** — model-requested tools are approved; some integration consent prompts still require you |

Fine-grained rules on the native local/API loop (evaluated deny → ask → allow):

```
/permissions allow Bash(npm run *)
/permissions allow Edit(src/**)
/permissions deny  Bash(rm -rf *)
/permissions deny  Read(**/.env)
```

Delegated subscription turns map the selected mode into the vendor CLI's supported flags and policy.

Approval prompts offer **allow once / always allow / deny**. “Always allow” saves a
narrow rule only when the action arguments contain no detected credential.

## What's in the box

- **Multiple agents at once** — run a **fleet**: `Ctrl+N` spawns a new agent (even while one is running), `Ctrl+O` cycles, `Ctrl+\` opens the **dashboard** — every agent with its live state (● on screen · ⋮ working · ◆ needs you · ○ idle), where you attach, close, pin, and rename. A background agent that finishes or needs a decision flags itself in the bottom bar. The launch agent stays in your selected checkout; every additional agent in a Git project automatically gets an owner-private `dgc/fleet-*` worktree containing the source checkout's exact tracked and non-ignored untracked baseline. Each owns its model/config/MCP runtime and can write concurrently under its own crash-safe lease. Closing an untouched managed checkout cleans it up; changed, committed, uncertain, or still-running work is retained with its branch/path, and reopening the saved conversation safely reattaches to it. Non-Git fleets fall back explicitly to serialized shared-checkout writes. `/worktree <name>` remains available for a deliberately named long-lived branch, while delegated `task` work uses separate automatic task worktrees.
- **Interactive REPL** — streaming output, live tool-call display, diffs, todos, a highlighted prompt band, collapsible thinking sections, a per-phase status timer (`Thinking… 0.4s`), a top-right context-window meter (click it for a usage breakdown), and centered dialogs. When DGC records a native action as tracked or potentially workspace-mutating, `verify_before_done` holds only the attempted final answer until its configured verifier passes: a rejected completion claim never reaches the terminal, editor, headless, or ACP output and is replaced in resumable history, while genuine tool commentary still appears before its tool card. The opt-in persistent `python` tool is not mutation-tracked; review its effects and run verification explicitly. In a timed autonomous turn, an edit-only batch runs that explicit verifier immediately: red evidence reaches the next model request directly, while green evidence closes locally without a test-request or summary generation. Untimed interactive cadence remains model-authored, and its no-tools final reuses an exact verifier pass until a later mutation-unknown MCP call invalidates it instead of rerunning the same command; configured PostToolUse hooks conservatively retain the final controller check. Completed generations are also journaled under fixed argument-free controller reasons, making tool continuation, verifier recovery, steering, compaction, and auxiliary work distinguishable in usage reports without retaining prompts or model text.
- **Native plan mode** — on local/API routes, read-only research → `present_plan` → reject with feedback or approve into acceptEdits/default/auto. Native plans are saved beside the session, reopened with `/view-plan`, and rendered by default as a self-contained loopback-only preview. Full-auto approval has a separate warning gate. Subscription routes instead map `plan` to the vendor CLI's supported flag; that vendor owns its planning behavior and DGC does not synthesize a native plan artifact.
- **Artifacts** — the agent can serve a page/app/chart it builds. Project artifacts share one configurable server and persisted dropdown; proposed plans use a separate private loopback server so a LAN setting can never expose them. The server answers only to this machine's own addresses and never publishes dot-files, keys, unlinked source, or the rest of a project around a page written at its root. `/artifact` lists, opens, and stops both kinds.
- **Focus pane** — `/files` opens a file explorer *under* the transcript while the agent keeps working: three columns, previews, Git status, copy/cut/paste, rename, trash with undo (DGC's own trash or the OS trash via `trash_mode`), and **Enter** inserts `@path` into your prompt. Files the model changed this turn carry a mark. Writes follow the permission mode and stay inside the project; it never runs a shell. `/diff` opens the other occupant of the same pane: every changed file with its +/− counts and its diff, read live from Git while the turn runs; **Space** selects lines and **Enter** attaches them to your next prompt as a fenced diff, so a question can quote exactly the lines it is about.
- **Turn ETA** — the status line shows a calibrated range for the running turn (`~2–4 min left · 3/5 tasks`) learned from this project's own history and the turn's task list; `/eta stats` reports how often the range held. `/notify` pings the terminal when a turn finishes.
- **Standing goals** — `/goal <objective>` starts durable work in the CLI and editor, including selected skills, templates, file/image attachments and MCP snapshots. Native and subscription routes continue across work cycles, with completion evidence committed only after a successful cycle. The goal card supports pause, resume, edit, delete and review; work time excludes idle/offline time, and reopened active goals pause for review. `/goal --tokens N <objective>` adds an optional budget checked between requests or vendor turns. Three cycles without distinct tool progress block continuation for review. See [goals and selected context](docs/GOALS.md) for commands, route support and limits.
- **Continuation handoffs** — `/handoff` snapshots one generation-stable session, asks the configured model for a bounded self-contained continuation document, redacts it, and saves a new owner-private `HANDOFF-*.md` through the workspace mutation lease and atomic no-follow writer. Concurrent turns fail visibly instead of producing a mixed transcript. VS Code/Cursor renders the same typed result; headless controllers can request output-only or an atomic save.
- **In-app docs** — `/docs` opens a searchable how-to library right in the terminal (getting started, shortcuts, plan mode, artifacts, MCP, skills, sessions…), each page a scrollable reader.
- **Plan, review, and project guides** — `/plan TASK`, `/review [OPTIONS] [FOCUS]`, and `/init [FOCUS]` work in the interactive CLI, TUI, and editor. Inline selections preserve the draft until Send. Reviews inspect real changes in read-only mode; project guides use ordinary edit permissions after inspecting existing instructions. See [workflow commands](docs/WORKFLOWS.md).
- **Next-prompt suggestions** — after each turn DGC predicts a sensible follow-up as ghost text; press **Tab / →** to accept it (toggle with the `suggest` config). Title and suggestion generations wait for fleet-wide idle time, run serially with small output/stall caps, and are canceled before the next real prompt so they never compete with foreground local-model work.
- **Runs tiny local models** — if the endpoint has no native tool-calling, DGC auto-switches to a text tool-call protocol and parses it.
- **Code intelligence without lock-in** — `repo_map` inventories a project and `code_intel` finds symbols, exact definitions/references, and syntax diagnostics with a bounded built-in fallback. Configure a stdio language server for richer results; DGC confines returned paths to the project and safely reuses up to four project/spec sessions with serialized queries and idle cleanup. Set `code_intel_lsp_idle_s: 0` for one-shot isolation.
- **Adaptive tool and skill catalog** — ordinary coding turns keep the complete core read/edit/search/shell surface while web, artifact, skill-install, memory, goal, delegation, and reusable-skill metadata appear only when the request needs them. `bash_output`/`bash_kill` appear automatically only while that agent owns retained output/a background process, and full-auto omits the blocking options prompt. The system prefix stays stable throughout the day for provider/local prefix reuse, and text-only endpoints receive the same schemas as compact JSON instead of repeated formatting whitespace. This removes repeated irrelevant prefill for small local models; set `tool_profile: full` to expose the full catalog allowed by the current permission mode.
- **Auto context compaction** — near ~85% of your model's context window (configurable via `compact_threshold`), official OpenAI Responses endpoints use bounded loss-aware native compaction and durably replay its opaque continuation state; unsupported providers use the bounded local summarizer. Cancellation, malformed/oversized output, or summarizer failure falls back to a deterministic head-and-tail evidence brief instead of dropping prior context. `/compact` forces it.
- **Thinking modes** — `/think off|low|medium|high`; with thinking off, `think` / `think hard` / `ultrathink` in a prompt turn it on for that turn. `<think>` streams dim.
- **Memory** — `DGC.md` in your project (and `~/.dgc/DGC.md` personal) load into native local/API sessions; delegated vendor turns do not receive that DGC memory injection. `#a fact` quick-adds; `/init` writes a project guide.
- **Web search** — the model gets a `web_search` tool. DuckDuckGo works keyless out of the box; add Ollama web search (your Ollama sign-in, or an ollama.com API key), Brave/Tavily (API key) or SearXNG (self-hosted URL) via `dgc setup` or `/search`. Each provider keeps its own key, and a search sends only the key of the provider in use.
- **Session persistence** — every conversation is saved per project; `dgc --continue` resumes the most recent, `dgc --resume` picks one.
- **Credential-safe native loop and history** — live DGC/provider credentials plus high-confidence authorization, token, private-key, and password shapes are masked before the native model's context, DGC tool results, native terminal/editor/headless/ACP output, saved plans, and persisted session text. Masking survives arbitrary native-provider stream chunk boundaries and preserves opaque signed/encrypted continuation fields. Delegated vendor-CLI streams shown by the full-screen TUI or subscription one-shot CLI are displayed as that vendor emits them after terminal-control cleanup, so treat vendor output as sensitive. A delegated vendor process is unsandboxed and inherits DGC's ambient environment; use a trusted CLI and expose only the secrets it needs. A credential-bearing approval can run once but can never create a persistent permission rule. Exact file rewind snapshots stay byte-for-byte correct inside the owner-private session; they are not text-redacted.
- **Durable checkpoints & rewind** — `/rewind` restores the exact pre-turn conversation plus direct file-tool and integrated sub-agent changes, including binary files, executable modes, symlinks, deletions, and new files. Project-root snapshots live atomically inside the private session, so they survive `/resume` and transcript compaction; a direct edit is refused if its pre-edit state cannot be saved. In a Git project, what the chat's own commands and tool hooks change is looked at around each one: a file Git called clean is put back from Git's copy, a file a command created is removed, and anything else is named on the Edited card as changed by a command, which Undo leaves. Undo never overwrites somebody else's change without asking: it stops, names the files, and offers Undo anyway. Explicitly approved external-path snapshots remain current-process only rather than becoming restart-time authority outside the project.
- **Self-update** — `dgc` checks for a newer version and flags it in the banner; `dgc update` installs it.
- **Skills** — ships [22 built-in workflows](docs/BUNDLED_SKILLS.md), including browser testing, CI diagnosis, PR feedback, skill authoring and MCP server development. Type `$` or `/` after existing draft text to select skills; the editor attaches removable chips and terminal clients insert exact mentions. Project/personal `.dgc/skills` and portable `.agents/skills` packages support metadata, enable/disable, create/install and reload. Explicit instructions reach native and subscription turns through bounded inputs; skills retain normal tool permissions and do not install dependencies or grant service access.
- **Sub-agents** — the `task` tool hands a self-contained job to a fresh autonomous sub-agent with its own context, transient root-scoped config, MCP runtime, cancellation, and correlated tool UI. In a Git project DGC creates a private checkout containing the caller's tracked and non-ignored untracked baseline, then applies only the child's delta after a content-level conflict check. In full-auto mode, an all-`task` model response, or one `task` call that lists 2-32 helpers in `tasks`, fans independent work out concurrently (four workers by default, up to 32): every child receives the same leased baseline, completed UI traces replay without interleaving, and integration happens in model-call order. Set `max_parallel_tasks: 1` to disable this. A child never auto-overwrites a file that was already dirty; overlapping, conflicting, or incomplete work is retained with its path and branch, while successful changes join the parent checkpoint and usage/edit accounting. `/tasks` lists preserved work; `/tasks apply ID` revalidates and applies its conflict-free delta into `/rewind`, while `/tasks drop ID --confirm` explicitly discards it. The VS Code/Cursor command palette exposes the same typed recovery flow. Sub-agents can run on a *different* local model/host than the main loop — set `subagent_model` / `subagent_base_url` globally (with that host's key in `DGC_SUBAGENT_API_KEY`), or define named agents in `.dgc/agents/<name>.md` (frontmatter: name, description, model, base_url, `api_mode`, `api_key_env`, effort, `context_size`) and pick one with the task tool's `agent` argument. Project definitions load only after directory trust, because they can select a host and an environment key; personal definitions in `~/.dgc/agents/` remain available in any workspace. Isolated tasks and fleet workspaces use the approved source project's definitions. Another host never receives the main provider key and auto-detects its own transport; `subagent_api_mode` overrides it. `subagent_context_size` gives sub-agents their own context window. `/agents` lists this chat's agents, what matters now first (`/agents all` lists every one); `/subagent` sets the defaults. A finished helper can be asked to do more and carries on with its memory, in a fresh copy of the project as it is now and told what changed since: **Ask it to do more** on its card in the agent map or under its report, `/agents continue <id> <what to do>` in the terminal, or the model's `continue_task`. Its conversation is kept beside the saved session, so this works after a restart too. When the main model cannot read images (no `vision` in its capabilities), a vision-capable sub-agent model looks for it — `subagent_model` first, else a named agent whose `model` has vision (one named `viewer` first) — in one tool-free request: an attached image is described with your prompt as the question before the turn starts, and `view_image` / `read_file` on an image answer the model's `question` in text. The `view_image` step names the model that looked; capabilities are cached, never probed per request. With no vision model available DGC says how to set one (`/subagent model NAME`).
- **DGC Router** — use the other computers on your network that run models (Ollama, llama.cpp, vLLM, SGLang, TGI, LM Studio or any OpenAI-compatible server) for sub-agents and Pips. Give each computer its jobs, its workers, the models to use and the context each runs with; the main model places each helper on a free worker, a helper whose computer stops answering moves to another, and **Test** measures speed, how many requests a server really runs at once and whether a model calls tools correctly. Point a computer at an exporter you already run, or run the small read-only `dgc node` service there, and DGC shows its GPU and memory and works out how many workers fit. Token usage says what each computer did and what went to cloud services. Off by default, and off DGC works as before. See [DGC Router](docs/ROUTER.md).
- **Pictures and videos** — ask in plain words, in Work, ChatDGC or a Pip's chat, and the model makes them with your own generators: ComfyUI or an Automatic1111-style server on your computers, or OpenAI, Gemini, Black Forest Labs, fal.ai, Replicate and others with your own keys; short videos on fal.ai, Gemini, Replicate or a ComfyUI workflow. A paid picture or video shows its price on an Allow card before anything is sent, in every mode, a monthly limit per generator holds across every DGC window, and a key goes only to its own provider. What DGC makes stays in its own folder unless you save it into the project. See [Image generation](docs/IMAGES.md) and [Videos](docs/VIDEOS.md).
- **MCP servers** — connect stdio MCP servers (configured in `~/.dgc/config.json` → `mcp_servers`) and their tools join DGC's own. A configured server command is a trusted executable: its process starts unsandboxed in the workspace, outside DGC's tool permissions and workspace mutation lease. DGC negotiates the stateless MCP 2026 wire with a fresh-process fallback for handshake-era servers, exposes a deterministic bounded tool catalog, honors validated cache TTL/scope metadata, and consumes ID-correlated `tools/list_changed` subscriptions with legacy notification compatibility. Small catalogs retain direct zero-round-trip tools; oversized catalogs fit context-relevant definitions into a model-window budget and expose `mcp_search` plus approval-gated `mcp_call`, so hidden or individually oversized definitions remain discoverable and callable without resending megabytes of schema every turn. Schema construction and bounded lexical indexing happen once per catalog generation, including ordinary word inflections, rather than repeatedly serializing every parameter definition on each model round. It bounds inbound/outbound frames and stalled writes, and carries roots MRTR, cancellation, progress, severity-filtered logs, typed content, and visible process failures. Form/URL elicitation and tools-free sampling are capability-negotiated and always user-gated: forms reject credential/payment fields and are validated before disclosure, URLs are never fetched or opened without consent, and sampling uses no project transcript or tools and requires approval before generation and again before its result reaches the server. `/mcp` shows each server's negotiated era and catalog state. Headless controllers use the typed `list_mcp_tools` and `call_mcp_tool` commands; exact calls retain the same permission, hook, lease, progress/input, cancellation, redaction, and output boundaries as model-issued calls.
- **Lifecycle hooks** — native local/API turns can run bounded shell commands on `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PreCompact`, and `Stop` (config → `hooks`); delegated subscription turns expose only `SessionStart` and `Stop` because the vendor owns its prompt/tool loop. DGC-run hooks share the checkout lease, honor `/sandbox`, and expose command-free lifecycle status across terminal, editor, ACP, and headless clients. `/hooks` and typed `list_hooks` report only bounded event counts and redacted exact matchers—never configured commands or environment values.
- **Vision and file input** — on native local/API routes, the classic CLI and TUI share the same `@path/to/file` route. Text is
  redacted then bounded before entering context; images are byte-bounded and signature-checked.
  Quote paths containing spaces, for example `@"design references/home.png"`. An explicitly named
  external file is a one-file disclosure only—it does not grant the model access to its directory.
  Delegated subscription turns are text-only and reject pending image attachments.
- **Model fallback** — set `fallback_model` (and optional `fallback_base_url`) and DGC retries there if the primary model errors. Put another host's credential in `DGC_FALLBACK_API_KEY`; DGC never forwards the main provider key there, auto-detects its transport, and honors a `fallback_api_mode` override.
- **Custom slash-commands** — drop a Markdown prompt template in `.dgc/commands/*.md` and call it as `/name`; project commands appear in the classic/TUI/editor/ACP catalogs. Names begin with a lowercase letter/digit, then use lowercase letters/digits or `._-` (1–64 characters). Built-in names and aliases are reserved, catalogs/templates are bounded, and symlinked command directories or files are rejected.
- **Editor & ACP integration** — `dgc serve` backs the VS Code / Cursor extension through a generated protocol-v14 command/event contract with bounded frames and strict wire ordering. Permission, plan, option, and MCP decisions are exactly ID-correlated and first-response-wins; control frames bypass prompt backpressure, while expired, duplicate, mismatched, and post-restart responses fail closed. Typed `/skills` and `/handoff` routes render inert bounded metadata/Markdown and never forward built-in slash text to the model. Pasted images are count/byte bounded in the webview and revalidated by media signature before provider use; remote image URLs are rejected. Live multi-root changes are acknowledged and coalesced across active turns so added folders gain access and removed folders lose their session grant; editor context and `@file` mentions keep visible labels separate from typed canonical paths across roots. `dgc acp` speaks bounded UTF-8 Agent Client Protocol JSON-RPC over stdio, limits prompt blocks/text/images, and frames embedded resources as untrusted data.
- **A session survives a window reload** — the editor's session, and a ChatDGC reply, keeps working when its window reloads or closes, and the tab picks it up where it is when the window comes back, with nothing lost or shown twice. One window writes to a ChatDGC chat at a time: another window shows it read-only with Open here, which moves that one chat, mid-reply too. The read-only bar says where it is open and what runs there ("Open in Cursor · ~/shop-api · idle 6 min. 2 monitors and 1 background helper run there."). One DGC writes to a session at a time, idle or not: `dgc -c` of a session a window has open offers Open here, a new session or quitting, never writing it behind the window, and a window opening a session a terminal has open shows it read-only ("Open in the terminal") with Open here. With no window it saves and stops by itself: 2 minutes after its work finishes, after 1 hour waiting on an answer, after 12 hours at most. The window reaches it through an owner-only Unix socket, never a network port. `dgc ps` and Settings → Running sessions show what is running; `dgc stop` stops it. Opt-in by capability: the SDK, ACP and older editors behave exactly as before.
- **Run in background** — when the turn is waiting on a helper or a command, **Ctrl+B** in the terminal (or **Run in background** on its row in the editor) moves it to the background: the turn carries on, nothing restarts, the agents pill counts it, and its end wakes the chat with its report. With several waiting, it asks which, or all. Stop on the turn no longer reaches it; it stops from its own row or the agent map.
- **Mid-turn steering and queueing** — in the full-screen terminal, a follow-up typed during a native
  model turn is injected at its next tool boundary. During a delegated subscription turn or direct
  `!` shell command—or once final response ownership has closed—the text is retained in a count/size-bounded per-session FIFO and
  starts as the next turn, including after cancellation or failure. The editor/headless backend
  separately executes up to 32 submitted turns in a count/aggregate-byte-bounded FIFO. Overflow is
  rejected visibly, and prompts submitted while a cancelled turn unwinds are not stranded.
  Editor, ACP, and terminal interrupts also remain effective during worker startup.
- **Tools** — `read_file` · `repo_map` · `code_intel` · `glob` · `grep` · `write_file` · `edit_file` · `multi_edit` · `apply_patch` · `bash` · `bash_output` · `bash_kill` · `web_fetch` · `web_search` · `todo` · `skill` · `add_skill` · `task` · `artifact` · `save_memory` · `present_plan` · `propose_options` · `update_goal` · `generate_image` · `generate_video` · `router_status` · `router_update`.
  Foreground command output is drained continuously through credential masking into a bounded,
  process-local result; oversized results can be searched literally or paged with `bash_output`
  without relying on a host `/tmp` path that may be invisible inside the sandbox. Background and
  retained-result handles are isolated to the originating agent session and expire after 30 minutes.
  A background command (`bash` with `background: true`) takes the workspace mutation lease only
  while it starts and releases it once the process exists, so a dev server or watcher never blocks
  later edits and commands; do not use one to change files. In the terminal UI and the editor, the
  model is told once when a background command exits on its own.
  An explicit terminal `!cmd` uses the same sandbox, bounded output, cancellation, checkout lease,
  and process-tree cleanup without asking the model to interpret the command.

## REPL conveniences

```
just type            ask DGC — it uses tools to act on your project
#fact                atomically quick-add project memory (`/memory add user TEXT` for personal)
!cmd                 run directly with DGC's shell boundary (Esc cancels in the TUI)
@path/to/file        attach one exact, bounded text or image file
Tab / →              accept the ghost-text next-prompt suggestion
/help                available commands ·  /keys  keyboard cheatsheet
/docs                in-app how-to guides
/artifact            open / stop localhost artifact previews
/view-plan           reopen the plan saved in plan mode
/files [PATH]        file explorer in the focus pane · Enter inserts @path
/diff [PATH]         every changed file, its counts and its diff, live · select lines for your prompt
/todo clear          drop the checklist the model left behind
/bg light|white      readable light terminal mode · /bg dark · /bg inherit
/eta [stats]         how long the running turn still needs · calibration
/notify [on|off]     ping when the turn finishes
/goal <objective>    run objective · pause | resume | review | clear
/dashboard           session roster — open, switch, start, or delete sessions
```

## Commands

```
dgc                  interactive REPL
dgc setup            configure provider / model / context / web search
dgc doctor           verify the endpoint + model
dgc -c / --continue  resume the most recent session in this directory
dgc --resume         pick a past session to resume
dgc update           update DGC to the latest version
dgc serve            headless JSON backend (NDJSON over stdio) for editor extensions
dgc ps               every DGC running on this computer, and any session running with no window
dgc stop PID|SESSION save and stop one (--windowless: every session running with no window)
dgc acp              Agent Client Protocol backend (stdio) for Zed / Neovim / …
dgc protocol describe --compact    inspect the installed protocol + slash surfaces as JSON
dgc -p "fix the bug in auth.py" --mode auto    one-shot, non-interactive
DGC_API_KEY=... dgc --model NAME --base-url URL  use an environment credential
```

For a configured MCP server, a `dgc serve` controller sends
`{"type":"list_mcp_tools","request_id":"catalog-1","offset":0,"limit":50}` and then
`{"type":"call_mcp_tool","request_id":"invoke-1","call_id":"call-1","name":"mcp__server__tool","arguments":{}}`.
Answer any emitted `permission_request` with its existing ID and a typed `permission_response`;
completion is the correlated `mcp_call_complete` event. The generated protocol-v14 JSON Schema is
`schemas/editor-protocol-v14.schema.json` and is also bundled in the installed Python package.
`dgc protocol describe --compact` reports its SHA-256, byte limits, required/optional fields, every
headless command/event, and the exact discoverable TUI/classic/editor slash catalogs without loading configuration
or contacting a model. `dgc protocol schema` prints the installed schema; validate fixture or captured
NDJSON with `dgc protocol validate command FILE` or `dgc protocol validate event FILE` (`-` reads
stdin). Validation emits one correlated JSON row per input line and exits nonzero if any frame fails.

Python controllers can use the dependency-free synchronous client instead of hand-rolling process
and NDJSON handling:

```python
from dgc.client import DGCClient

with DGCClient(cwd=".") as client:
    config = client.request(
        {"type": "get_config", "request_id": "config-1"},
        "config",
        request_id="config-1",
    )
    skills = client.request(
        {"type": "list_skills", "request_id": "skills-1"},
        "skill_catalog",
    )
```

`DGCClient` accepts a complete argv sequence (never a shell string), validates both wire directions,
retains unrelated events for `next_event()` / `wait_for()`, enforces decision-request IDs, bounds all
frames and buffers, and gracefully shuts down then reaps its child (including the isolated process
group on POSIX). A client instance is deliberately one-shot; create a new one after `close()` or any
protocol/transport failure.

The same controller can verify skill precedence with
`{"type":"list_skills","request_id":"skills-1"}` and receive a correlated `skill_catalog` whose
entries identify `project`, `user`, or `builtin` without absolute paths. It can generate a continuation
document with `{"type":"generate_handoff","request_id":"handoff-1","save":false}`; set `save` to
`true` to request a new atomic project-root file. `handoff_started` opens the cancellable foreground
lifecycle and the correlated `handoff` event closes it only after the worker slot is reusable.

## Manual install

```bash
git clone <your-repo-or-tarball> dgc && cd dgc
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock
.venv/bin/pip install --no-deps -e .
.venv/bin/dgc setup
# optional: ln -sf "$PWD/.venv/bin/dgc" ~/.local/bin/dgc
```

## Let your agent install it

Paste this to any coding agent:

> Install DGC for me: run `curl -fsSL https://vibedgc.com/install.sh | bash`, then run `dgc setup` and connect it to my local Ollama (or ask me which provider). Verify with `dgc doctor`.

## Configuration

`~/.dgc/config.json` (created on first change; credentials are stored separately in owner-only
`~/.dgc/secrets.json`):

```json
{
  "base_url": "http://localhost:11434/v1",
  "model": "qwen3:8b",
  "api_mode": "auto",
  "provider_state": "stateless",
  "prompt_cache": true,
  "prompt_cache_ttl": "5m",
  "capability_cache_ttl_s": 300,
  "mode": "default",
  "thinking": "off",
  "context_size": 32768,
  "max_turns": 0,
  "max_parallel_tasks": 4,
  "fleet_worktree_root": "",
  "bash_timeout": 120,
  "sandbox": false,
  "sandbox_network": false,
  "plan_artifact": true,
  "artifact_in_plan": false,
  "compact_threshold": 0.85,
  "session_redaction": true,
  "search_provider": "duckduckgo",
  "permissions": {"allow": ["Bash(git status:*)"], "ask": [], "deny": ["Bash(rm -rf *)"]}
}
```

Set `context_size` to the operating window you want DGC to use — compaction timing and native
Ollama KV-cache allocation depend on it. Provider-reported hard limits clamp an oversized setting;
DGC never silently expands a local allocation to the model's trained maximum. `/model` applies a
memory-conscious recommendation for known model families (64K for Qwen3.8, whose native maximum is
256K); `/settings` or `/set context_size …` remains authoritative.
Set `subagent_worktree_root` only if private delegated checkouts should live somewhere other than
`~/.dgc/worktrees`; DGC rejects a task-worktree root inside the source repository.
`subagent_link_paths` is empty by default: a delegated checkout contains tracked files only, the
sub-agent is told which Git-ignored directories are absent, and it installs what it needs inside its
own throwaway checkout. List a path there to share the project's real directory with sub-agents
instead — one install rather than one per task, at the cost of their writes landing in your own copy
immediately. Only Git-ignored paths can be shared.
Set `fleet_worktree_root` only to move automatically managed TUI checkouts from
`~/.dgc/fleet-worktrees`; DGC rejects storage inside the source repository. Conversation files stay
in the source project's private session scope so `/resume` can safely reconnect retained work.
`max_parallel_tasks` defaults to 4 (up to 32); set it to 1 when a local model server should
process delegated work strictly serially. Each sub-agent is its own checkout and its own stream of
model requests: a cloud API rate-limits a wide fan-out, and a local Ollama serves only
`OLLAMA_NUM_PARALLEL` requests at once while the rest wait.
`session_redaction` defaults on and applies an additional credential pass whenever durable
conversation, checkpoint-message, goal, title, or plan state is written. Live model/tool/wire
credential masking and one-time-only sensitive approvals remain mandatory. Exact file rewind bytes
are intentionally unchanged and protected by the session directory's owner-only permissions.
A model request that hangs without an error (the server sends no response headers, opens a stream
and goes silent, or sends only keep-alives) is watched separately from `request_timeout`, which
stays the hard ceiling on socket silence. After `model_stall_notice_s` (45) the status line and
the editor say "No response from the model" with the model and host. Nothing useful within
`model_first_token_timeout_s` (`"auto"`: 900 for loopback, private, Tailscale or `*.local` hosts
and local server families, 300 otherwise) counts as a stall; streamed reasoning is progress, and
while a self-hosted Ollama reports the model still loading the clock pauses for up to
`model_load_timeout_s` (900). A stalled request is re-issued `model_stall_retries` (2) times, then
DGC switches to `fallback_model` when one is set or fails the turn naming the model and endpoint.
A stream silent for `model_idle_timeout_s` (300) after partial output is continued from what
already streamed. `0` turns a window off; Esc / Stop works in every phase.

With `api_mode: "auto"`, a directly detected Ollama endpoint uses its native `/api/chat`,
`/api/tags`, and `/api/show` contracts; DGC carries native thinking, tool history, `tool_name`, context/output
limits, sampling, keep-alive, multimodal data, and provider token counts without an OpenAI
translation layer. Set `api_mode` to `"ollama"` when Ollama sits behind a URL that cannot be
detected (for example, a loopback proxy), or to `"chat_completions"` to force compatibility mode.
Before the selected native model's first generation, DGC makes one bounded, short-lived metadata
request and caches the result by endpoint and model. Ollama's valid capability list selects native
tools, thinking, and vision before schemas are built; a text-only model therefore receives DGC's
text tool protocol on its first generation instead of spending a failed tool request. Anthropic's
Models API supplies the selected model's input/output limits and resolved ID, so impossible context
and output settings are clamped before use. Explicit capability and smaller operating limits still
win. Missing, malformed, oversized, or unavailable metadata is negative-cached briefly and falls
back to compatible behavior instead of blocking chat.
Context budgeting uses each adapter's provider-visible transcript and exact active tool schemas.
Validated base64 image transport is accounted through a bounded visual-dimension estimate rather
than misclassified as language text, so image compression does not cause premature compaction.
OpenAI-compatible tool streams preserve normal fragmented calls while also tolerating repeated or
cumulative ID/name/argument snapshots, string or omitted indices, and direct argument objects from
local gateways. Invalid non-object arguments are returned to the model for repair instead of
crashing the agent or executing a corrupted call.

A detected Anthropic endpoint uses the native `/v1/messages` contract and `x-api-key`
authentication rather than pretending Claude exposes Chat Completions. DGC maps canonical tool
schemas to `input_schema`, groups correlated `tool_result` blocks before following user content,
streams text/thinking/citations/tool JSON through the native event protocol, and replays valid
provider-signed thinking and server-owned continuation state exactly. Adaptive-capable Claude
generations receive adaptive thinking plus the selected effort control; older extended-thinking
models receive a bounded legacy budget below `max_tokens`. Unsupported
thinking is negotiated away once without abandoning the Messages transport. Anthropic model
discovery, cache-token accounting, cancellation, retry/backoff, base64 vision estimation, and error
responses use the same bounded lifecycle guarantees as the other native transports. Set
`api_mode` to `"anthropic"` only when a proxy hides the provider identity from its URL.

With `prompt_cache` on (the default), every Claude Messages request marks where its cached prefix ends,
as Anthropic documents it: the tool list, the system prompt, the newest message and the previous
request's end, four breakpoints at most. The next request then reads that prefix from Anthropic's cache
instead of paying full price for it again. `prompt_cache_ttl` is how long an entry lives: `"5m"` (the
default; a cache write costs 1.25x the input price, and every read refreshes the five minutes) or
`"1h"` (a write costs 2x; worth it when your replies are usually more than five minutes apart). An
Anthropic-compatible server that refuses the marker, or the one-hour lifetime, gets the request again
without it. `prompt_cache: false` sends no marker.

For OpenAI Responses, DGC defaults to `store: false`, locally preserves encrypted reasoning items
needed for tool-loop continuity, and derives a hashed cache-routing key when DGC creates the key;
an explicit `prompt_cache_key` of up to 64 characters is sent as configured. Set
`provider_state` to `"server"` only if you intentionally want provider-side response storage and
`previous_response_id` continuation. `provider_capabilities` can explicitly override feature flags
for a compatible endpoint; rejected features are retried after `capability_cache_ttl_s` rather than
being disabled forever. Across Responses, Chat Completions, native Anthropic Messages, and native
Ollama, transient retries
honor bounded `Retry-After` values but stop immediately on cancellation or a turn deadline; abandoned
streamed responses are always released before retry or transport fallback.

## Development

```bash
.venv/bin/python tests/run_tests.py   # units + end-to-end against a mock LLM server
./scripts/generate-editor-protocol.py # regenerate source/package JSON + TypeScript protocol contracts
./scripts/preflight.sh                # complete local release gate
```

See [AGENTS.md](AGENTS.md) for the layout and conventions.

## Repository layout

This repository is the DGC **product** only (Apache-2.0): CLI, editor, SDK, tests, and release scripts. The website (vibedgc.com) is not in this tree. Preflight fails if `site/`, `site-src/`, or other website paths are tracked.

| Path | What it is |
| --- | --- |
| `dgc/` | CLI |
| `editors/vscode/` | VS Code / Cursor extension |
| `sdk/` | Embed client (`dgc-sdk`) |
| `tests/`, `scripts/` | Tests and product release/build |
| `dgc/docs.py` | In-app `/docs` library |

Binaries live on [GitHub Releases](https://github.com/OpenPeach-ai/dgc/releases). The site is [vibedgc.com](https://vibedgc.com/).

## Security

DGC is a coding agent that runs shell commands and edits files on your machine. Worth knowing:

- **Ask-by-default.** In the shipped interactive native-loop `default` mode, reads are automatic while model-requested file writes and shell commands ask by baseline. Explicit deny/ask/allow rules are evaluated before that baseline. `auto` is the only mode whose baseline auto-approves both model-requested edits and shell commands, and DGC warns before entering it. A non-interactive `acceptEdits` run may apply structured file edits, but shell actions cannot proceed without an existing matching allow rule because there is no interactive approval path. Direct user `!cmd` commands are intentional user actions and do not prompt again. Subscription modes map into the vendor CLI's own flags. Use `default` / `acceptEdits` for anything you care about.
- **Your route, made explicit.** With a local model and local-only integrations, prompts and selected code can stay on your machine. A cloud model receives the conversation context it needs; remote web, search, MCP, and other integrations receive the requests or arguments you direct to them. A configured language server receives workspace metadata and the full text of queried documents.
- **Deny-rules** apply in every native local/API mode, including auto. They do not wrap a delegated vendor CLI's internal tools. Add native-loop hard blocks such as `/permissions deny Bash(rm -rf *)` or `/permissions deny Read(**/.env)`.
- **Prompt injection.** Web content is marked as untrusted data and private/link-local fetch targets are blocked. A hostile page or repository can still influence a model, so use `default` mode for untrusted work.
- **Optional OS confinement.** `/sandbox on` wraps native-loop spawned shell commands and hooks; it does not confine parent-process structured file tools or delegated vendor CLIs. Wrapped Linux/bubblewrap commands get private home/tmp/runtime and process namespaces; macOS/sandbox-exec instead uses policy enforcement with shared system temp paths. Both protect ambient home state and block network by default, normal approval prompts still apply, and unsupported platforms fail closed. `/sandbox` and `dgc doctor` report the exact active capability.
- **The installer** is non-root, builds each CLI version in its own directory and virtualenv under `~/.local/share/dgc/versions` and switches the launcher in `~/.local/bin` only once a build is complete (the previous two versions are kept for `dgc update --rollback`), and the production path requires a matching published SHA-256. A custom/private mirror can explicitly opt into `DGC_ALLOW_UNVERIFIED=1`. The installer discovers supported editor commands on `PATH` and macOS apps under `/Applications` or `~/Applications`, and installs the checksum-verified extension into each discovered editor unless `DGC_SKIP_EXTENSION=1` is set. Each release also publishes a CycloneDX SBOM and `provenance.json` (the Git commit it was built from and the archive's SHA-256). A release the tag workflow publishes itself also carries a GitHub build-provenance attestation (`gh attestation verify dgc.tar.gz --repo OpenPeach-ai/dgc`); 0.51.0 to 0.52.3 were published by hand after that workflow's test run failed, and have none.

## License

[Apache License 2.0](LICENSE) © 2026 Mohit Kalra.

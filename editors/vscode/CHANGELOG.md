# Changelog

## 0.36.5 — 2026-12-03

- **An archived Pip's page lines up.** Its purpose, Restore and Delete sat on the card's edge while one line was
  indented, behind a plain disclosure triangle. The page is now one group of rows, like a live Pip's page, each action
  with its button at the end, on one left edge at every width.
- **A deep research report reads cleanly.** The citation check's lists under a report showed its Markdown as written
  ("nominal):** $1.96/Wp"); they show words. A table column that held only citation marks ("Source basis") goes with
  them on screen and in Copy instead of staying empty, and "pages read" counts pages read, not pages being fetched.
- **A ChatDGC reply leaves you where you're reading.** When a reply finished, deep research's too, the chat went to the
  end of it: the message it answered comes back once more as the reply ends, and that counted as a new message of yours.
  While a reply is written, "at the end" was anything within 48 px of it, so a small step up (a trackpad's) was undone
  by its next words; deep research sends them every moment while it writes and checks its report. Any step up now stops
  the chat following the reply, and it follows again once you're back at the end, as Work and a Pip's chat do.
- **A produced file's chip has its mark on its name's line in every font.** The mark sat up to 0.8 px off the name's
  letters in some fonts (Arial-like ones among them); it now sits on the name's baseline, as a file link's mark does. A
  chip whose mark can't be drawn keeps its height.
- **DGC Browser's answer to what you did stays on screen.** An address DGC refuses ("This Pip uses only the sites you
  allowed it") was cleared by the next picture of the tab, a third of a second later in a Pip's tab and at once in your
  own, so it was barely seen. It now stays until your next action or its ×.
- **The dock sees a Pip's new DGC Browser tab within two seconds while a run is live**, as it says: every second or
  third look was skipped (a timer rounding), so it could take four.
- **The model picker answers at once** when you switch to a model for the first time (see the CLI changelog). This
  extension needs CLI 0.52.5 or newer.

## 0.36.4 — 2026-11-30

- **A file's mark never draws as an empty box.** A file named in a reply wears its kind's mark from a small icon font,
  which the panel fetched only when the first file link appeared. In Cursor over Remote-SSH that fetch could fail, and
  the mark drew as an empty box in its colour, as in "Written to [box] docs/plan.md". The font is now inside the panel's
  stylesheet, so nothing is fetched; if a page still can't use it, the marks are left out instead.
- **A file's mark sits on its name's line.** It was centred on capital letters, so beside a lowercase name like
  "calc.py" it sat about a pixel high, and on a produced file's chip a little more. It is now centred on the name's
  lowercase letters in both places (measured in Chrome, and held there by a test).
- **No Run in background on helpers with Claude Code or Codex as Main.** The app waits for its helpers' reports and
  nothing wakes it afterwards, so a helper moved out of its call would report to nobody until your next message.
- **Sub-agents says whose helpers run.** With Claude Code or Codex as Main and nothing chosen for Sub-agents, the tab
  said "Same as this session's model"; it now says "Claude Code's own helpers, on your plan". Choosing a model there
  makes them DGC's helpers, on that model (see the CLI changelog). This extension needs CLI 0.52.4 or newer.

## 0.36.3 — 2026-11-29

- **A goal's Clear says it's working, not "timed out".** In a long session a Clear or Pause can take seconds; the panel
  gave up at 10 seconds and said "DGC timed out waiting for goal_changed" for a Clear that then worked. Clear shows a
  spinner and both goal buttons wait until DGC answers; only a real refusal is said.
- **New session's buttons stay side by side** in a narrow side bar. At 285 px Cancel sat over Start session.
- **A Pip's chat never slides away as a whole.** Its box could be scrolled from code, taking its header with it; now
  only its messages scroll.
- **Careful mode's Terminal cards say so**: "Let the Pip's Terminal reach pypi.org?", with the command, and "Reach
  pypi.org from its Terminal" once answered (see the CLI changelog). This extension needs CLI 0.52.3 or newer.

## 0.36.2 — 2026-11-29

- **Words are whole in any font.** A Mac's own font is wider than the one DGC was sized in: "Reject them and archive"
  and "Forget saved sign-in…" ended in "…", "Home 99+" was cut in the side tabs, and Home's Pip cards opened instead
  of being answered at the usual side bar width. A button whose words don't fit grows to them (never past its row),
  the side tabs show words only where they fit, and a Home card puts its answers beside the small line before it
  opens instead.
- **On Windows, the Project Folder list shows Windows folders.** It showed /mnt/c/... paths, and a folder you picked,
  added or gave a Pip reached DGC in the wrong form. The Work list says ~\proj, filters by folder, and opens it.
- **On Windows, DGC's Linux system keeps your time zone**, so session times and a Pip's routines follow your clock
  (see the CLI changelog).
- **Pin to the dock works for every Pip in the list.** For a Project Pip in All Pips it did nothing.
- **After Clear, a Pip's next message is on Home at once.** If Clear's reads were answered while Home was reading your
  Pips, a Pip read that way stayed off Home, a new message too, until the next minute's look.

## 0.36.1 — 2026-11-28

- **A goal sent while DGC works says so on one line.** Under its bubble: "Goal · Steering · 12:17 AM", then
  "Goal · Steered · 12:17 AM". "Steering …" used to take a line of its own under "Goal".
- **"Goal" and its icon sit on the time's line.** They sat a little lower than "Steered · 12:17 AM"; every word in the
  row now stands on one line, with the icon centred on it.

## 0.36.0 — 2026-11-27

- **Work sessions use DGC Browser.** Opening a site there asks **Use example.com in DGC Browser?** with what it may do
  (read and act as you; never a password, never a payment), **Always allow** for that site alone, Deny and Allow once.
  Its steps read "DGC Browser · open …". The dock's Watch lists a Work session's tab ("Watch Work · lime_tiles").
- **A list carried on in a later turn says so.** When a turn stops (the provider's limit, Stop) and "continue" carries
  its Tasks on in a new list, the stopped turn's card says "Carried on in a later turn" with Show it, and the steps it
  hadn't finished step back instead of looking open; a list a later one replaced says "Replaced by a newer list". A list
  with every step done says nothing. The same after a reload.
- **A model error's chevron and × are on one line**: the × was measured before the error was shown, and sat 2px above
  the chevron. Every line's × is now set once the line is on the page, level with its first row (a row like the error's
  toggle by that row, else the first row of words).
- **A Pip's "Only you can do this" cards whose check isn't in its chat are a pill over its prompt box**, "Needs you" with
  the purple count Home's tab and the Pips list use, instead of cards at the chat's end, where a new reply in a narrow
  side bar went out of sight above them. The pill opens the same cards with the same answers; a card under its check
  stays in the chat.
- **A Pip's runs read as replies.** A run or a routine's result is a reply like any other: its whole text (a long result
  is fetched whole), what a check found as a list in its words, and the row every reply ends with (its time, Copy, Read
  aloud, Trace). No Open result, Report, See what happened or Ask DGC to fix: ask the Pip. A fix DGC made in a Work chat
  is said as a line.
- **A long goal turn folds after a reload.** Its steps fold under "Worked" with its prompt above and its answer below,
  instead of coming back page after page of open steps.
- **A background command a restart stopped is on the agent map**, with Run again on its card; the map's button says
  "Agent map · 1 stopped". The chat has no line for it.
- **DGC Browser at one to one**, as on a Pip's computer: sharp, never shrunk or cut off; a narrow tab scrolls to the
  rest of Chrome's window, and Fit / 100% is in a slim bar.
- **A Pip's page**: Edit sits under its face, and its top bar no longer slides under DGC's logo line.
- **Home says "Checking your Pips…"** until it has read them, never a false "Nothing needs you" at start.
- **Home's "Needs you" holds steady while a turn works**: a read of your Pips that failed or timed out on a busy machine
  was taken as "nothing waits", and the number fell to 0 for a moment. A failed read keeps what Home last knew.
- **A Pip's run at work looks like a reply at work**: Run now, a schedule or a routine shows the working row in its chat
  (its face at work, what it is doing, its time and the words it has written so far) with Stop in the prompt box, as a
  chat reply does; how it started is the row's tooltip. No Stop chip or "Started by you" line in the chat.
- **The dock's "+" → New work asks for the folder**, in the New session dialog the side bar's New opens.
- **What a Pip's check found is its reply, with no Open report**: every finding the post carries is in the list (no
  longer cut at 8); only a check that found more than its post holds offers "See the other 14".
- **No lone hollow dot in a prompt box**: with its sub-agents done and nothing running, a narrow box has no room for
  "Agent map", so the pill gives way until one runs or waits on you (Work and a Pip's chat).
- **A Pip's ⋯ menu closes after Run now**, as it does after its other rows.
- **A code block's Copy stays in its corner**: scrolled sideways, a long line no longer carries Copy (and the language
  label) into the middle of it; the code scrolls, the block doesn't. The same for a wide table. In Work, ChatDGC and a
  Pip's chat.
- **What only you can do is a card in the chat, where it came from**: under the check whose fix found it (or at the
  chat's end), and one line there once answered. Nothing is pinned at the top of a Pip's chat any more; the answered
  lines no longer stay open up there for a day.
- **One Pip menu**: a Project Pip's ⋯ menu is a Personal Pip's (Run now, Open in editor, Reports, Settings,
  Notifications, its folder), not every page its old page had; its schedule ("When it runs"), version history,
  handoffs, memory and context are on its Settings page. A Project Pip on the older page (in a remote window) keeps
  every page in its menu, as its Settings page has none of them.
- **When it runs is changed in place**: on a Pip's Settings page, Change opens the schedule editor its routines use and
  saves at once; the old reviewed-schedule page (Review schedule…, Reset, Waiting changes) is gone from its pages. A
  Pulse's row says what and when it runs, and its Change opens its plan and schedule (tests or live-data commands)
  at once. A Pip that reads your current files says it runs only when you ask, with nothing to change there: DGC
  doesn't schedule one.
- **A reply's row sits on one line**: in a Pip's chat, Read aloud's speaker sat 1.5 px off Copy and Trace, and the ⓘ
  (Response details) 1 px above them. On a Pip's Settings page, the "More: Handoffs · Memory · Context" line lines up
  with the rows above it.
- **A Pip's change card that is done has ×**: committed, undone or discarded, it can be taken out of the chat, and stays
  out after a reload. After a commit or an Undo every card is read again, so a card whose files that commit took too
  no longer offers Commit these files.
- **The dot beside "Pips" sits on the middle of the word**: the green dot after the Pips list's name sat on the middle
  of the capital P, so it read high beside "ips". It and the ⋯ on every page's header row (Work, Chat, Library, Pips)
  now sit on the middle of the small letters, where a middle dot "·" sits.
- **A Pip's chat opens with up to its last 200 messages**, read 50 at a time, as a Work session shows its long history
  (it opened with 20); Load earlier messages, when there is one, is a quiet button with room under it.
- **A held step shows what it would type**: a careful-mode card has the exact text in a box that scrolls, and one for
  its Terminal says "run this in its Terminal" instead of "put this on Terminal … from your apps".
- **No line under a pinned prompt**: stuck at the top, a prompt's ground ends in a soft shadow only; its hairline read as
  a stray white line across the panel under a folded long prompt.
- **Smaller artifact and file cards everywhere**: a 52 px card (was 76), its sheet 28 × 36 (was 44 × 56), 24 px buttons and
  the chat's small type, in Work, ChatDGC and a Pip's chat alike; one setting in media/shared/doccard.css.
- **A Pip's long run of passes is one line**: "Passed 200 times since Saturday, about every 30 minutes; the last at
  3:29 PM." instead of every time it ran; a few passes still list their times.
- **A goal's prompt says "Goal" under its bubble**, first in its time row ("Goal · 1:22 PM"), not over it. A goal set
  from the "/" menu's Goal row keeps the mark after a reload too (it sent its words alone, so the reopened chat lost it).
- **A checklist pops up when it's made, and when an item needs you** ("“Release list” needs you: Pick the version
  name"), not at each tick: its ticks are on its card and the Tasks pill, and the pop-up covered the prompt box.
- **Plain words**: the card offering Continue after a stop, and the line when DGC skips a repeated step.
- **No bright scrollbars**: every page keeps the slim bars (a slides editor's strip had a standard bar with arrows).
- **The Edited card starts folded** to its header after a reply, in Work and in a Pip's chat: its count, Undo and Session
  changes (or Review and Apply) stay in sight, and its chevron or its title opens the files.
- **DGC Browser never waits on "Opening DGC Browser…" for ever**: a screen the window couldn't ask for yet was dropped
  without a word; the tab is told why, tries again, then says so with Try again. And it always opens its own Chrome
  profile: a second profile in its folder (a Chrome sign-in or profile prompt makes one) opened Chrome's profile picker,
  no tab came, and it gave up after 15 seconds.

- **Checklist and Design are outputs** in Work's Output chip and `@` menu, ChatDGC's menu and a Pip's `@` outputs,
  beside Document, Slides, Spreadsheet, Page and Dashboard.
- **A pinned prompt looks pinned**: once its turn has scrolled past, it is one line with an ellipsis and an edge, so
  the answer is seen passing under it (a queued second turn made the first reply look missing).
- **Model picker**: the Fallback tag is quiet grey (red is for errors) and a Fallback line shows None or the model,
  with Choose or Change, under the models.
- **Auto mode says what it does**: "Everyday steps run; a risky one stops", in the menu and in the box that turns it
  on.
- **One kind of Pip in its words**: "No folder" or the folder it works in, never "Personal" or "Project Pip"; "Needs
  you" everywhere; Home counts things, not cards.
- **"Hand it to a Pip"** on a ChatDGC card offers every Pip, with the folder it works in (it listed only Pips with no
  folder).
- **Home's Recent is newest first**; what is new keeps its New mark where its time puts it (old unread items filled
  the card and hid what you did today).
- **A Pip's chat tab comes back after a window reload**, as Work's and ChatDGC's do.
- **"(step 4)" in a Pip's reply opens What it saw at that step.**
- **The Edited card's last button says "Session changes"**: it opens everything the session changed, file by file.
- **A reopened session's empty box shows its placeholder** after a window reload.
- **Sites Pips can use**: a site you allowed from a card says "may use this site" with Remove; Clear browsing data
  says it's done and what it cleared. Present takes the arrow keys and Esc at once; Esc closes Versions; What's new is
  on every tab's logo line; "Unsaved changes" clears when a change is put back.

- **Settings › Dev Mode › Work on a subscription uses DGC's tools** (off by default, with a plain warning the first
  time it is turned on): Claude Code or Codex is Work's model only, and DGC's tools, permissions and helpers do the
  work. A chat on it steers while it works (Enter to steer) and shows DGC's context window, as on any model.
- **A typed `/goal <objective>` starts that goal**, as Goal chosen from the `/` menu does. `/goal` alone shows the goal
  there is; `/goal pause`, `resume`, `clear` and `budget N` stay commands.
- **Sites Pips can use…** in DGC Browser's dock menu ("(N new)" while any is new): each site with All Pips, Some Pips
  or No Pips, and Sign out. A Pip's page lists its own sites with Remove. While a Pip works in DGC Browser, the dock
  tile says so ("Ava is working in it") and the Pip's chat has a small Watch button.
- **Comments on artifacts**: pick part of a doc, sheet, deck, page or checklist and a Comment button appears by it
  (Ctrl+Alt+M too); write a comment, or Ask DGC, which answers in that thread or makes the change and says so ("Changed
  it: … (version 2)"). Doc and page wording can come as a suggestion you accept or reject. You resolve threads; resolved
  ones fold into "N resolved". The rail sits beside the artifact from 960 px, under it below. The Library shows each
  artifact's open comments.
- **Compare in Versions answers again**: its answer never reached the panel, so Compare waited for nothing.
- **A page with no colours of its own is white in a dark editor**, as a browser shows it (its black words showed on
  the editor's dark ground); a page that does dark follows the editor.
- **A Pip working in DGC Browser**: a card in its chat asks to let it use a site there (Allow, Not now), and a sign-in
  card opens the site in your own tab (Open DGC Browser, I've signed in, Not now). Watch a Pip's tab from DGC
  Browser's dock menu.

- **Designs**: a design DGC makes opens as a canvas you pan (drag, two fingers, Space and drag) and zoom (Ctrl and
  scroll, pinch, + and -, Fit all, 100%), with its pages as tabs. Each artboard shows as DGC draws it; a frame not
  drawn yet says so. Select an artboard to move it (its edges snap to the others, and to the 80 and 120 px gaps),
  resize, rename, duplicate, delete, play, download or comment on it. Double-click one to open it: pick a part and
  change its text colour, background, font size and weight, padding, gap and corner radius in the panel beside, or
  double-click its words to change them in place. An artboard's declared tweaks are in the same panel. Add sticky
  notes, titles and pages. Each change is saved at once as your version. Play runs an interactive artboard and
  follows the links between artboards, as a prototype. Ask in chat puts a reference to the artboard (or the part
  picked in it) in the prompt box of the chat that made it. Every artboard is in a frame of its own with no origin
  and no way to reach the web, and its own scripts run only while it plays. The Library lists designs with their own
  icon and a Designs kind.
- **Checklists**: a checklist DGC makes for a job opens in a panel that looks like one: how far along it is, then each
  item with its tick box, its status as a chip, what done means, its note and its proof (test results, and pictures
  that open larger). Tick or reopen an item, pick a status, change what done means, add or remove an item, pin or
  unpin it: each is saved at once as your version, and if DGC changed the list meanwhile your change is made on the
  newer list. The Library lists checklists with their own icon and a Checklists kind, and Work shows the project's
  pinned checklists above its sessions, each with how far along it is and what is next (or which item needs you).
- **DGC Browser's tab as quick as a Pip's computer** (no screen where DGC runs, as over Remote-SSH): the tab shows
  Chrome's real window as it changes, with the Pip computer's own viewer; your clicks and keys go straight to it. Copy
  there lands on your clipboard; a paste brings yours.
- **Clear browsing data…** in DGC Browser's dock menu (right-click it): tick Browsing history, Sign-ins or Saved
  passwords, each with one line of what it removes, then the button that says what it clears. Nothing is cleared
  before that button.
- **Small things made right**: on light themes the green of added lines, ticks and dots is deep enough to read (the
  "+2" of a changed file was barely visible); "Use another account" wraps instead of being cut in a narrow side bar; a
  redraw of the Pips list no longer drops the keyboard's place on a menu button; when Keep running or Desktop
  notifications fails, the Controls menu closes so its error line (and its ×) can be reached.
- **A link's preview when you point at it**, in Work, ChatDGC and a Pip's chat: the site's icon, its picture, title and
  description, and Open. DGC reads public pages only: never a local, private or Tailscale address, and never a
  one-time link (a sign-in, a reset, a confirm or unsubscribe link), which shows its address alone. Only the page's
  head is read, without your cookies, and kept for a day. Settings › Security › Links says which sites previews read
  today, and turns them off.
- **The Library's tab comes back after a window reload**, with its tab, search and filters as you left them.
- **Favorites in the Library**: star anything (a purple star on its row, or Add to Favorites in its ⋯ menu), and
  filter any tab by Favorites, with search and the other filters. A star on Home's Artifacts card shows only your
  favorite artifacts. Favorites are kept by DGC, the same in every window and after a reload.
- **Dashboards stay live**: beside Refresh, choose how it refreshes by itself: every minute, 5, 15 or 60 minutes, or
  when its files change (a table file or a SQLite database it reads). Only while it shows; "Refreshed 09:40 · every 5
  min" says so. A failed refresh keeps the numbers it has and tries again later, twice as long each time (at most an
  hour). The choice is kept per dashboard by the editor; it isn't a change to the dashboard.
- **ChatDGC's @ list is as tall as its rows**, as a Pip's chat's is: one match is one row, never a tall empty box.
- **Every warning can be closed**: a line that says what went wrong, or what was done, and stays on screen now has a ×
  ("Dismiss"), the same one everywhere: Work's error lines, ChatDGC's notice, Home and the Work and Chat lists, the
  Library, Settings, the Pips page and a Pip's chat, a Pip's computer, DGC Browser's tab and an artifact's page.
  Closing one hides that message only; the next one shows again, and the keyboard's focus moves to the next control.
- **What's new, whenever you want it**: DGC's version and "What's new" sit at the far right of the side bar's logo
  line (Home and the Library), in grey; a click opens the slides again.
- **DGC Browser's tabs read like Chrome's**: the current tab is the address row's colour and joins it, on a strip a
  shade apart; the others are quieter, their titles fade at the end. A dark site's one-colour icon (GitHub's) is drawn
  light on a dark editor, as its own dark-mode icon looks.
- **Download works in the desktop app**: the Library's Save a copy stayed on "Preparing…", and a card's, a picture's or a
  chart's Download did nothing. The app drops a download a page starts, with no file and no dialog. Now the editor's
  own Save dialog opens on your computer. It starts in Downloads, then in the folder you used last. Over Remote-SSH,
  WSL or a container it browses your own computer, never the remote one, and if the editor can't save there your
  browser downloads the file instead. In the editor in a browser, the page still saves it.
- **Chat sessions name themselves CHAT** after the wordmark; Work stays VIBE.
- **Clean bubbles**: a goal's prompt bubble has no stripe down its side.
- **A colour's swatch sits level with its code** on a Mac's monospace font.
- **A Pip's chat in the side bar gets everything its editor tab gets**: a picture's Download in the pop-up, Copy, a file's
  "saved" note and commit links (the side bar passed on only a list, and those five were missing).
- **Wake-ups list one row each**: its time, what it's for, and Cancel at the end.
- **DGC Browser opens from the dock and Home's card, also over Remote-SSH.** The editor now passes their requests to
  DGC (it answered "Unknown Pips command." before), and a click starts the Pips runner when it isn't running.
- **Keep Pips running says what it's doing**: "Turning on…" while the system's service manager works (up to a few
  minutes), and plain words when that manager was busy, never a switch that looks stuck.
- **Every line on the Pips page has a ×** to close it; the next one shows again.
- **Errors and blocked steps are red**, the red removed lines use; olive is the SDK's colour alone. Auto mode stays purple.
- **Core's face on the Pips tab sits level with the word**, a pixel lower than before.
- **@ a Pip hands it a job, and its answer is one card.** Work's @ menu lists every Pip (each with the folder it works in), and ChatDGC's and a Pip's chat list every Pip too. The job is a card in the turn that handed it, drawn by one shared module in Work, ChatDGC and a Pip's chat: the Pip's face and name, where it stands (Waiting for you in its chat, Starts after its current reply, On it, Answered), its answer, and its change with Apply, Review (each file's diff in place), Discard and Undo, plus Open its chat. In the Pip's own chat the job is a "From …" line above its answer that opens where it was asked, and a job waiting at Ask me first is a card with Start and Not now. The turn that tells the asking chat is the Pip's own quiet note ("Tile checker answered"), never a bubble of yours. Needs Pips API 111.
- **A Pip works in any folder.** A Pip's page says how it reads a folder that isn't a Git project: "Your files as they are, in its own copy. DGC skips .env, keys and node_modules." Give it a folder… takes such a folder, and its confirmation says so.
- **The Personal list is one list again**: the "Folder" row on a Personal Pip's page, its New folder… menu and the list's folder headings are gone (they never reached a release). The filter line under the search still shows one project folder's Pips, and the Teams menu stays.
- **Give it a folder… and Remove its folder…, on a Pip's page and in its ⋯ menu.** A Pip for anything (never Core) has Give it a folder… at the end of its "Works in" row; a folder Pip has Remove its folder… there. Both are in its chat's and its page's ⋯ menu too, each with its own folder glyph. The folder comes from the picker New Pip uses (the folders DGC knows, this window's, Add a folder…). DGC says first what stays (its chat, notes, routines, computer, level, model) and what changes, in a confirmation; then the Pip opens again where it works now, on the page it was on, its header naming its folder. When DGC can't (it is working, the folder isn't a Git project with a commit), the dialog says why. Needs Pips API 110.
- **Work's plan looks like a plan**: the Tasks pill shows the step being worked on; it opens the plan's section (its time, a progress bar, a mark per step that turns, draws its check or is struck); in the conversation one card per turn updates in place as the plan changes.
- **Thinking is one slider, Faster to Smarter**, in Work, ChatDGC and a Pip's chat: a moving fill, Ultra's own colours and sparkles, the note behind its ?; press a stop, drag, or use the arrow keys.
- **DGC's products named and coloured**: VIBE after the side bar's and ChatDGC's wordmark, in Geist; the SDK's mark in olive; Home's GitHub, Docs, DGC-SDK and Settings always live in its ⋯.
- **The side bar's chosen tab is its name in purple**, with nothing behind it.
- **A question card in a Pip's chat** (Work's card): one question at a time, Next, Skip, Submit, Something else…
- **DGC Browser** on the dock and Home: Install Google Chrome, and your own tab streamed over Remote-SSH.
- **A sub-agent with Work tools from a Pip's fix card**, shown in the Pip's chat with Undo, and **a model that can see** for every chat (Settings > Models > A model that can see).
- **A Pip at Do it all asks in its chat**: no cards from it at that level.
- **Start a sub-agent with Work tools, from a Pip's fix card.** The card's More (its three dots) has the one row; the sub-agent's row and the agent map say "Work tools" beside its name, with its model; when it ends, what it changed in your folder is Work's changed-files card with Undo, and Undo names any file it left because you changed it since. Offered only by a DGC that runs one.
- **Download saves on your computer, everywhere**: every Download and Save a copy in DGC (a chat's pictures and files in Work, ChatDGC and a Pip's chat, output and artifact cards, videos, the Library in the side bar and its tab, a plugin card's file, a Pip's computer files, Notes' export) is saved by the page itself on the computer the editor runs on, never through the editor's save dialog, which in a remote window browses the remote machine. "Downloaded" is said where you clicked. A file larger than 512 MB, or one asked for from a command, goes to your browser instead. A folder of notes exports as one .zip. A Pip team file downloads the same way. Only Save to project… keeps a dialog: its place is the project. Download and Save a copy wear one icon everywhere, the arrow into a tray.
- **A picture in a chat opens in a pop-up inside the chat**: large over a dim backdrop, its name and size, and Download, Save to Library, Open in editor and Close as icons; Escape, a click outside and Close close it, the arrows step through the message's pictures, focus moves in and back. In ChatDGC and a Pip's chat; Work's own viewer has the same actions.
- **Save to Library on a picture**: on its row or card and in its pop-up; "In Library" (off) for one already there (a picture DGC made is, from the start), so nothing is kept twice. The Library says "saved by you from" the chat. An older DGC shows no Save to Library.
- **One model picker for Work, ChatDGC and a Pip's chat**: the model button opens the same picker on all three, centred over the page. Down its left are the connections you have, each as its company's mark: a small terminal marks a subscription app (Claude Code, Codex) and a small key an API key, so Claude Code and the Anthropic API are told apart at a glance; Ollama is one connection with its models in two sections, On this computer and Cloud. Beside them are the chosen connection's models under a search field that looks through every connection, each row with a line about it and small marks for what it can do (Thinks, Takes images). Under both is Thinking: the levels the model offers as one control, with Ultra in Work and a Pip's chat. Claude Code's models are listed by nickname (Fable, Opus, Sonnet, Haiku) with the version each last ran as, then fixed versions a session or a Pip can stay on. Arrow keys move in the rail and the list, Right and Left between them, Enter picks, Escape clears a search and then closes. A session's fallback (a row's ⋯), its sub-agents' model, thinking and context window, and a Pip's sub-agents are in it too. It replaces each surface's own model menu and thinking slider.
- **The Library is a tab of the side bar**: Home · Work · Chat · Pips · Library (icons in a narrow side bar), with a Library button beside Cards on Home. One list of everything DGC keeps: pages, sheets, docs, decks, dashboards, pictures and the files in your chats, each with a small preview and who made it ("made by Tile checker · 2h"); the name opens that Pip's chat, that session or that chat. One filter line: the type (All, Pages, Sheets, Docs, Decks, Dashboards, Widgets, Images, Files) and the maker (Anyone, Work, Chat, Pips, or one of them by name). A row opens in an editor tab; ⋯ has "Open the full Library". **Always allow is on every Pip card** a DGC that offers it can grant: a payment's and an order's ("Inside its daily limit"), what it read from your apps going to one site or into its own Terminal, and the command that could delete everything in its Files; each is listed on the Pip's page with Stop allowing. A new site still has no Always allow (Allow adds it). **Deep research** is named in its row, its progress reads as text, and the turn says how long that depth may read instead of a generic estimate. At the narrowest side bar a site's name on a Pip's card is never broken inside the word, and a card's buttons go one under the other instead of losing letters.
- **After the first live round: notes, the model menu, headers, corners and the narrowest side bar**: the Notes card on Home is a field that saves as you type, a new-note button and Open Notes; setting a PIN locks the note at once, an open locked note's lock button locks it again, Remove lock is in the note's menu, and the list says which locked notes are open now. The model menu has two tabs under the model row and the thinking slider, Main model and Sub-agents: in Work the Sub-agents tab has its own Thinking and Context window and its model list with Settings' choice first, and the list takes the menu's height; a Pip's menu has the same two tabs (its Sub-agents tab says they run on its own model, one at a time or up to 4 with Ultra, which is now on its slider); every row's menu button shows on hover only. Work's agent map lists the session's own sub-agents and no Pips. Work and Chat have the Pips tab's header row: the name, a menu at the right (archived ones, settings; an incognito chat and what DGC remembers on Chat), a line, then the search box; the Library button left both tabs, and Work's Project Folder dropdown has its own line at the left, as on the Pips tab. A Pip's chat header keeps back, its face and its name at the left, the conversation selector centred in a capped width with long names ending in "…", and the switch, its computer and the menu at the right: nothing moves when the conversation changes. Prompt boxes and the bar over them have the buttons' 6 px corner. Work asks "Start a sub-agent?", and a change DGC wants to make to a setting is asked in plain words: the setting, from what to what, and why. At VS Code's narrowest side bar no heading breaks inside a word any more ("Your Pips" stood one letter to a line): buttons beside a heading become their icons first, then the heading ends in "…"; cards put their buttons under their words; the prompt box no longer scrolls sideways under its grey words; Home's Needs you card never scrolls by itself. Also: Ollama at 127.0.0.1 is named Ollama, not "Custom host"; the thinking slider's row no longer says Off twice and its track has an edge; a right-click on a session's row opens the row's own menu; a Pip's voice button keeps its circle when the model menu opens.
- **A Pip's chat reads as a conversation, with its sub-agents**: the Pip's words read like Work's replies, with its face and name once per run of messages; what a check found is a list in its message, each file a link, with Open report; it asks in its own words above the ordinary permission card (Not now · Allow). A fix is a sub-agent's job: the Pip says it handed it over and you can keep writing to it; the sub-agent's row wears the Pip's face in black and white and says what it is doing, how long and which try, with Steps, Watch its computer and Stop. When it ends the Pip says what its check found, and the change is the changed-files card (Review · Apply, Discard in its menu; at Do it all, Applied to your folder with Review · Undo); after the last try, Try again · Leave it. The prompt box has the sub-agents pill, which opens the agent map for this Pip: the Pip at the root, its sub-agents under it with what each is doing, how long and its model, and one click to a sub-agent's card. Shown by a DGC that has sub-agents for Pips.
- **A polish pass on every screen**, measured in both themes, at 300, 440 and 700 px, with a mouse and on touch: text that read too faint now reads at 4.5:1 or more (menus, placeholders, counts, folder names, pointed-at rows, a Pip's page); controls that only showed on hover show on touch screens; words cut short now get their room (the Project Folder dropdown's "This window", "Open in browser", a Small card's name); focus rings are whole; the Notes PIN pad fits the Large card with no scroll, its ring is grey, and a ticked box says it is ticked to a screen reader; tooltips in the Pips view, Settings and a note's tab are DGC's own label, whole and inside the window.
- **A Work session can choose its own sub-agents model**: the model menu has a Sub-agents row that says what this session's sub-agents use ("Same as settings · qwen3-coder", or its own). It opens the same list the main model uses, every provider and its models, to choose for agents; Same as settings goes back. Claude Code and Codex are shown greyed with the reason (they run their own tools). A session's own choice is on the model button's tooltip, and every agent row in the agent map now names its model. Shown by a DGC that offers it.
- **Settings › Models › Sub-agents**: Model is a provider and one of its models. A model from another saved provider brings its address, API and key with it, so nobody types a host; Another host stays one click away.
- **A Pip's prompt box stays on one line** at every width: its labels give way to their icons at the widths Work's composer changes at, instead of the model dropping to a second line in a narrow side bar.
- **A settings change DGC made has Undo**: when DGC changes one of its own settings for you in a Work chat (a setting, a permission rule or a Dev Mode limit), one quiet line says what changed, with Undo; it then reads "Undone", or says why it couldn't be put back. Shown by a DGC that offers it.
- **Payments in dollars** on a Pip's page at Do it all: "Allow payments up to $___ a day" (required before it pays by itself; No limit is a choice, never the default), optional "At most ___ payments a day" and "Only on these sites", with what it used today; Pips settings has "All Pips together: up to $___ a day". The 3-a-day count is gone.
- **Knows about you**: a switch on every Pip's page (on by default); every Pip now shows what it remembers, its working notes, routines and a goal.
- **Sent to the web**: one row on a Pip's page lists each site its computer reached, how much went out and came back, and anything blocked for carrying a secret.
- On a Mac whose Pips can't have their own computer, one dialog says so, once.
- **The agent map has a Pips section**: Pips working on a job from this session (with Stop), then Pips of this folder that are running or need you (Open goes to their chat), then one quiet line ("2 more Pips in this folder are idle · 5 Pips elsewhere · All Pips"); Hide / Show; the map button shows when a Pip works for this session.
- **Your Pips moved into one list**: the first time the Pips tab opens after the update, someone who had Pips sees what moved (by folder, the Personal ones, any on Do it all) once; Pips settings has "How Pips work now" to see it again.
- **A Work session that used to get Pip cards** says once, quietly at its top, that Pips report in their own chats now, with a button to open each; × closes it for good.
- **Pip report cards in a Work chat go quiet** (with Pips API 96): one "Open in its chat"; no Ask DGC to fix, Dismiss or Try again.
- Attaching a Pip to a chat no longer promises its reports there (they stay in the Pip's own chat); a Pip's page no longer says which chats its reports reach, and a DGC at Pips API 96 is never asked for an owner session.
- **What's new in 0.52**: six slides the first time 0.52's side bar opens (a picture, the feature's name and what it does), with Skip, Next and Done and the arrow keys; it never comes back after Skip, Done or Esc, and "What's New" in the DGC view's title-bar ⋯ menu (and the Command Palette) shows it again.
- **"DGC made …" with Open**: when a Work, Chat or Pip turn makes or updates a page, document, slides, sheet, dashboard or widget, one notification says so with Open; a newer one replaces an unanswered older one, and it never repeats after a reload.
- **A session held by a DGC that stopped answering** says so in Settings › Running sessions ("Not responding since 12:00") with Stop, and Open Here names who holds it and offers "Stop it and open here".
- **"Let DGC change Dev Mode settings"** (Settings › Dev Mode, and a tick box in the dialog that turns Dev Mode on), off unless you switch it on; DGC can never turn on Dev Mode. Shown by a DGC that offers it.
- **Archive Work sessions and chats.** Archive is in a session's or chat's "…" menu; one quiet line says it with Undo for a few seconds. "Archived (N)" at the end of the list opens them, each with Restore and Delete (Delete asks first; it can't be undone). Archiving or deleting a session never asks about Pips: sessions no longer own Pips.
- **One kind of Pip.** The Pips view is one list: Core first, then the Pip with the latest news; each row says "Personal" or its folder; search on top and a filter (All Pips, Personal, each folder) under it. **New Pip** asks for a character, a name and a folder line (pre-filled from where you are), no goal: tell it in its chat. Every Pip has the same page and chat; a Pip with a folder shows its computer and its change cards like any other.
- **The level picker is in every Pip's chat box**, and choosing Do it all shows what it allows first, with Continue or Cancel.
- **A Pip talks about what it found, in its own chat**: its words, then the findings (each opening its file at its line), then, at Ask me first, one Allow card to fix them ("Fix 3 things in lime_tiles"), with "Start a helper with Work tools" in its menu. A fix in progress shows its steps; a ready fix waits as a change card (Apply, Review, Discard); an applied one says whether it is committed, with Undo and "Commit these files". What only you can do is pinned at the top of its chat. Needs attention gains Allow and Apply. (These need a DGC with Pips API 96.)
- A Pip in a folder has a **reports table**: when, what, files, model, time and tokens, findings; it stacks in a narrow side bar.
- **Weather** finds your place as you type: pick it from the suggestions (name, region, country), never a guessed name; the forecast follows its coordinates. The letters you type are sent to Open-Meteo by DGC to look it up. Adding the card asks for the place every time, with your saved place already in the field; **Change place** is on every size of the card; and if the weather can't be reached the card offers **Try again** and asks again by itself after a minute.
- **Clock** shows the time here and in up to three more cities (four in all): add any time zone by city or zone ("Kolkata", "Europe/Lisbon"), each with its offset now; an added city has an × to remove it. The Small card shows the time here only.
- **Pin a Work folder to the dock**: from the pin on each folder's row in the Project Folder menu (Right from a row reaches its pin on the keyboard), or a Folders card tile. On the dock it is the folder's icon; a click opens Work on that folder; its menu has New session here, Open in new window and Unpin.
- **Token usage** shows which models and providers the tokens went to (top 3 on Medium, 5 on Large), today's tooltip names its models, and "Open Token Usage" opens the usage page in Settings.
- **New means not seen**: a reply into the tab you are looking at (window focused) is never New; opening or coming back to that tab clears it, and Home's count drops.
- **Notes** is a full notes app on Home. Folders, a list you can sort and search (the found words are marked), and **Recently deleted**, where a deleted note waits 30 days. Formatting shows as you type: bold, italic, headings, bulleted and numbered lists, checklists you tick, links, with a format bar and Undo; underneath, a note is Markdown, so your old notes open as they were. A note can open wide in an editor tab, be duplicated, copied, or exported as a `.md` file (a folder as a folder of them). **DGC: New Note** is in the command palette. Up to 2,000 notes of 100,000 characters each.
- **Lock a note with a PIN** (4 to 8 digits, one PIN for every locked note). A locked note is encrypted on this computer, and its key is kept in the system keychain, wrapped by your PIN; its title stays readable in the list. Notes lock again with **Lock now**, when the window closes, and after 10 minutes without touching Notes. Five wrong tries, then waits that grow to an hour; nothing is ever erased on its own. A forgotten PIN cannot be reset: **Forgot PIN** deletes the locked notes and lets you start over. Where a computer has no keychain, Notes locks nothing and says so.
- Notes are now kept as files in DGC's own storage folder on this computer (the notes you had are carried over), not in your project folders.
- New cards: **Widgets** (your widgets, one or two at a time, paged) and **Artifacts** (your pages, documents, slides and sheets, paged), each opening the Library for the rest.
- **A Pip's report card in a Work session is calmer and clearer.** Severity is a small coloured dot with a quiet word (the dot is the card's only colour); each finding's place is a link ("voucher_sync.py, line 212") that opens the file at that line; three findings show and "Show all 7" gives the rest; one filled answer (Ask DGC to fix) and one quiet one (Open report), with Dismiss as the × on the first line. In a narrow side bar the card reads down: the Pip's whole name, what it found, the worst finding in whole words, then its answers. "Asked DGC" is a quiet line, and two Pips' cards folded into one line keep their words at 300 px. The line under a fix has room to say where the fix went ("Fixed in your files · not committed").
- **Home is cards.** Home is one scrolling page of cards you choose; the width chooses each card's form: in a narrow side bar every card is a Small square, two to a row; in a wider one each is Medium; wider still, Token usage, Recent and Folders take a Large block. A Small card opens to its full form with a click (Back or Escape returns). Cards glide to their new places as you drag the side bar's edge, and keep what you chose in them.
- **Cards** at the top right of Home (its mosaic is still until you point at it) opens the library: every card with a live preview, its name and one line, and Add or Remove; at its foot **Arrange Home** (drag a card, or Space, the arrows and Space again; × removes it; Done) and **Reset Home**. What is on Home and in what order is kept on this computer.
- The cards: **Needs you** (what waits for your answer), **Recent** (Work sessions, chats and Pips together; what is new sits at its top in bold, with its answers and Clear), **Running now**, **Token usage** (tokens, requests and cache saved per day, with the change against the period before), **Quick start**, **Work sessions**, **Chats**, **Pips**, **Folders** (your Work folders as folder icons with their names; a click opens Work on that folder), and **Clock**, **Weather** (a city you type; the forecast comes from Open-Meteo, asked by DGC on this computer, never by the page) and **Note**. A new Home starts with Needs you, Recent, Running now, Token usage and Quick start.
- Home's **Show** menu is gone: the cards you choose are what Home shows.
- **One shape for every control.** Buttons, fields, dropdowns, segmented controls, the tab bar and every hover box use the same 6-pixel corners on every surface (side bar, ChatDGC, a Pip's page, Settings, the Library); none is a pill any more.
- The **New** button reads in every theme: its words take the colour of the side bar's ground, never a see-through field colour (in Cursor it showed as a blank white button).
- The tab bar's tabs no longer change their words on hover; the side bar's tooltips wait a moment before they show, as the editor's own do.
- The header row's wordmark sits on the same line as its mark.
- **Project Folder** opens a menu that stays inside the side bar, above the dock, no taller than the room it has, with a search field at its top when there are many folders; each folder has its own folder icon, in a colour of its own.
- A double-click on a Work session or a chat opens it in an editor tab.
- **View all** in Work lists every session in place, in the list itself, with its own scroll: no pop-over.
- A Work session's new reply puts its card on Home, as a chat's does; a card's buttons, when they open, never cover its words.
- A session from another folder, listed under All projects, can be pinned to the dock too.
- The Pips tab shares the ground of Home, Work and Chat.
- The **Library** row's hover is a 6-pixel box round the row's words, in Work and in Chat. The Library's Artifacts tab scrolls.
- A ChatDGC project has a pinwheel of its own (still, turning only while one of its chats answers), its chats keep their marks when the project is open, and the project can be pinned to the dock. Work's folders keep folder icons.
- A menu's ground is one solid colour, also in themes whose raised grey is see-through (Home's **Show** menu let the card under it read through).

- **Chat details in a Pip's chat.** When a Pip's latest reply asks a yes-or-no question, a thumbs-up under it answers with its yes choice, in the Pip's own words ("Yes, send it"), exactly as a tap on that choice does. Other choices get no thumb.
- Pictures and files go with a message you send while a Pip is working. It reads them with that message when it can; otherwise they are its next turn, and nothing is lost. A queued message (Alt+Enter) is still words only.
- A Project Pip's box has the **+** too: pictures and files are reference beside the code it reads, with the same limits as a Personal Pip's.
- A picture you sent stands above your bubble, at its right edge; a click opens the original. A picture a Pip made also comes back as a row with its kind, its size and **Download**, which asks where to save it.
- Small things from the 0.51 checks, cleared together. On a Pip's report card in a Work chat, **Check sign-in** and **Open report** are never cut short, and an opened card says what happened once, in the sentence under the Pip's name. In a very narrow chat (190 px, with Settings open beside it) the card's buttons stay inside it: Open waits in the opened card, and the face gives its room to the words.
- A Pip's page keeps the Pip's name whole in its header in a narrow side bar; the page's own word (History, Settings, Notifications) goes first, since the page says it in its heading. History says what it is in two lines where it took six, and how to get a first result is said where there are none. Pips opened from a report card shows the same header.
- Opening Pips shows DGC's loading mark from the first frame until the list is there: no "Connecting to local DGC…" words first in a tab, and no empty project home for a moment before a project's Pips.
- In a remote window, a download link that was already used downloads the file again for five minutes, and after that says in words that it has ended and to choose Download again; it used to leave the browser waiting. Every download now goes through one forwarded port in place of a new one each time, so the editor's count of forwarded ports matches its list.
- A page's table downloaded as Excel keeps money and percentages as numbers ("$1,200.00", "₹1,20,390.00", "18%"), so every number column sits to the right as Qty did, reads as the page wrote it and can be added up. The heading of a column of numbers sits over them, in a page's workbook and a sheet's.
- **Several conversations with one Pip.** The Pip's name at the top of its chat opens its conversations: **New conversation**, then each one, the newest first, with a dot where something is unread, a ring where it is answering now, and how long ago it was written in. A row's **…** renames or archives it, and **Archived** lists those with Restore. In a wide chat (a Pip's own tab) the same list stands beside the chat as a column you can fold away. Each conversation keeps its own draft and its place; the Pip keeps one memory, its routines and its computers across all of them, and answers in them side by side. A new conversation takes its name from your first message. Its routines post in its first conversation, **Chat**, unless you move one (**Posts in** on the routine's row). With its own computer, New conversation asks whether to use it or add another (up to 3), and its page shows **Computers: N** with **Add another**. Needs DGC with Pips API 79; an older one shows the single chat as before.
- **A Project Pip has a level too**, on its chat's chip and its page, about the handoffs it is sent. Ask me first is as before. At Approve for me a review it is sent runs by itself, and so does a check whose commands you approved once. At Do it all a fix runs too, in its own copy, its diff waiting as a card. It never changes your files, commits, pushes or runs a command nobody reviewed. What its level took is listed under "What it did on its own". Needs a DGC with Pips API 80.
- **Ollama Cloud** is one of the providers in Settings › Models › + Add provider: Ollama's cloud models with no Ollama installed. **Get a key** opens ollama.com's API keys page; paste the key once and DGC checks it before saving (ollama.com lists its models to anyone, so the key is checked on its own, at no cost). A key it refuses is said at once in plain words and nothing is saved. If Ollama's web search has no key of its own, it uses this one.
- A Work session's context meter shows no percentage until the model has answered once: on a model DGC can't reach it showed a number about nothing.
- A ChatDGC chat's waiting wake-ups are a pill on the bar above its prompt box, as in Work ("Wakes 14:30"): it opens each one with its time, its reason and a Cancel. A wake-up's turn reads "Woke up as planned" with its reason, as a quiet line in the chat where a message bubble would be.
- Rearrange the dock by dragging: press a pinned item and drag it along the dock, the others slide apart to open a gap where it would land, and letting go puts it there. The order is kept on this computer with the pins. A short press is still a click, "+" stays last, Escape puts the item back, and letting go outside the dock snaps it back: a drag never removes anything.
- By keyboard, Alt+Left and Alt+Right move the focused dock item one place and say where it is now ("Moved to place 2 of 6"). Under reduced motion nothing slides: the gap just appears.
- Quiet text is a duller grey, in a Work session, ChatDGC and a Pip's chat: step and activity rows with their icons, times, the footer's mode and hint, placeholders, the wordmark. In a dark theme it is #8d8d8d (it was the editor's description colour, #9d9d9d in Dark Modern); in a light theme it is #6c6c6c, where it used to be the text colour itself. Body text and code are as bright as before, and high contrast themes are unchanged.
- Quiet words on a raised ground (a field, a pill above the prompt box, a menu) take a slightly firmer grey so they still read at 4.5:1.
- The **Pips** tab wears the Core Pip's face beside its name, small, at the height of the word. It breathes and blinks as Pips do everywhere, and keeps still under reduced motion. Home, Work and Chat stay names only; the tab is still read as "Pips", and the tabs fit a 240 px side bar as before.
- The side bar's header row is back at its top, above the tab bar: DGC's wordmark with its three slashes breathing in turn and its cursor. It holds the wordmark alone, since Pips is a tab now, and it stays on every tab. It fits a 240 px side bar; under reduced motion the slashes and the cursor keep still.
- **A page made arrives on Home.** When a Work session or a ChatDGC chat makes a page, a spreadsheet, a document, slides or a dashboard, it arrives on Home under New as a card of the same size and style as the others: the small sheet of its kind where a face or a session's mark would be, its title, and a line such as "Page made · version 1 · Fix the login redirect". Open opens it as its card in the chat does; Dismiss takes it off Home.
- A new version of the same thing changes its card ("Page changed · version 2") and never adds a second one; a thing that is removed takes its card with it. A card that was opened or dismissed does not come back when the thing changes again.
- These cards count in Home's number and in Show: under Work or Chat by where the thing was made, and under All only when nothing says where. They are kept on this computer, so they are still there after the side bar reloads, and so is a Dismiss. Home keeps the newest 20; older ones drop off. What a Pip, an app or the terminal makes does not arrive here.
- **Some cards on Home are answered on the card.** A card that shows everything needed to decide takes its answer there: a new Pip (Create or Reject), a Pip's change to itself (Apply or Not now), a Pip visiting a new site (Allow or Not now), and a Work session's command to run, shown whole on one line (Allow once or Deny). A quiet Review or Open at the card's left still leads to all of it.
- An answer given on a card is held for a few seconds: the card says what you chose, with Undo, and the answer is sent when the moment passes. Undo sends nothing. If the thing changed since the card showed it, the answer is refused and Home says so.
- Never answered on a card, whatever it says: a payment or a pay, buy or order step, anything sent to someone, a login, a step of a Pip's computer other than opening a new site, a new Pip that would also get apps, the web or a computer, a file change, a command too long to show whole, and a session or Pip with more than one thing waiting. Those open, as before. "Always allow" stays in the session.
- A Work session whose tab waits for your okay now says so in the side bar: it is listed first in Work, its dock item shows that it needs you, and Home has its card.
- Settings has a **Dev Mode** page, last in its menu, for people experimenting on a big machine. Its one switch is off by default. On, DGC's capacity limits are yours to set: how many things run at once, and how many are kept. Safety limits never move: the sandbox, redaction, approvals and what a Pip may do stay as they are.
- Turning Dev Mode on shows a plain warning once, saying what it does and that each raised limit costs memory, disk or model load. "Got it" puts it away for good in this editor.
- While Dev Mode is on the page has a **Limits** group, drawn from DGC's own list. Each line is a limit's name, what raising it costs in one line, today's default ("Today: 3") and a number box that takes any whole number, 1 or more, with no ceiling. An empty box keeps today's default. **Reset to defaults** empties every box. Like the rest of Settings, nothing changes until Save all.
- If DGC refuses a limit, its reason shows under that limit's line in the row, and the Save line names the limit. Turning Dev Mode off keeps your numbers for the next time; DGC ignores them while it is off.
- Every box has its name as a label and is read with its default and its cost; the switch, the boxes, Reset and Save are reached with Tab in that order. With a DGC that has no list of limits, Settings shows no Dev Mode page.
- DGC's side bar has one tab bar at its top, centred: **Home**, **Work**, **Chat** and **Pips**, as names only. It sits under the header row and takes the place of the header's Pips button, the Pips block over the sessions and the Work | Chat pair inside the list. The tab you are on is lit in DGC's purple, and so is a tab you point at, whose name turns over as it lights. The tab you were on is kept across a reload.
- By keyboard the tab bar is one stop: Left and Right move between the tabs and choose as they go, Home and End jump to the first and last, and Tab goes on into the tab's page. The four names fit a 240 px side bar; under 200 px Home's number becomes a dot, and the names still fit at 170 px. Under reduced motion a tab lights without turning.
- **Home** is where everything that needs you or is new arrives, each as one card of the same size and style: a Pip's face or a session's mark, where it came from and when, what it wants in a sentence, what exactly as chips, and one filled answer with one quiet one. Two groups, "Needs you" then "New". The Home tab shows how many cards there are.
- What arrives on Home: a session that wants your okay, a session still running with no window, a session that has finished, a chat that has finished answering, a Pip with something waiting for you (in its own words when it is one thing), a Pip that can't run, a new Pip to review, a Pip's failed runs and new findings, and a Pip's new messages.
- A card's answers: Open or Review goes to it (a Pip opens on the Pips tab, at what waits); Mark read marks a Pip's new messages read without opening its chat; Dismiss takes a finished session, a chat's answer or a Pip's news off Home. Clear, beside New, clears everything new at once and leaves what needs you. After any of them the keyboard stays on the card that took its place.
- Home's **Show** filter: All, Work, Chat, Personal Pips or Project Pips, each with its count. The choice is kept on this computer until you change it, and the Home tab's number still counts everything. With nothing waiting, Home says so in one line.
- **Work** lists this project's sessions with their marks, six at a time (every one that needs you, first), then "View all (N)". Under each name is what it is doing: Running, Wants your okay, Open in a tab, or how many messages. A running session has the purple dot where its age was. Its own search box and New are at the top. With a DGC that cannot search what was said, the box narrows the list by name.
- **Chat** lists your ChatDGC chats the same way: its mark, the name over its last words (after Pinned, its project and where it is open), its age, and the purple dot while it answers. It has its own search and New, and the Library and Projects as before. A DGC with no ChatDGC has no Chat tab.
- **Pips** is the Pips page as it was, with its Personal and Project tabs; the tab bar and the dock stay in place over a Pip's chat too. The Pips tab always leads to the list of your Pips.
- The dock is under every tab.
- Words on a card's source line, a row's second line when pointed at, and the Show menu's counts were made a step firmer so each reads at 4.5:1 on its ground in light and dark.
- A Work chat's waiting wake-ups are a pill on the bar above the prompt box ("Wakes 10:30"), with each one's time and reason and a Cancel. A wake-up's turn reads "Woke up as planned".
- A Pip at Do it all has its own rule for payments on its page: Ask me each time, or Let it pay. Payments a day, in the Pips view's Controls, is how many a Pip you let pay may make by itself (3 unless you change it). An order press never offers Always allow.
- A dock at the foot of DGC's side bar, on every screen of it (the home, the Pips view, a Pip's chat): what you pinned, then "+". Pin a Pip, a Work session, a ChatDGC chat, an artifact, a Library file or a widget with the new pin on its row; the pin stays filled while it is pinned, and a click unpins. A Pip shows its face, a session its mark, a file the small sheet of its kind, a widget its own mark. Pointing at the dock makes the items grow toward the pointer and names the one under it: a session's full title and what it is doing, a Pip's name and what waits on it. A click opens it.
- On a dock item: a quiet dot while it is open in an editor, a purple dot while it is running, and a number when it needs you. A right-click (or Shift+F10) offers Open, Unpin, Move left and Move right.
- "+" is always the last item: New Work session, New chat, New Pip, and Settings. Each starts at once.
- The dock by keyboard: Tab reaches it as one stop, Left and Right move between items, Home and End jump to the ends, Enter opens, and Escape closes a menu and returns to its item.
- Icons shrink as you pin more, down to 24 px. If they still can't fit, the dock steps aside until the side bar is wider; nothing is unpinned. Past the most it holds (8, which fit a 300 px side bar), pinning one more asks which to take off.
- Settings › General › Dock: show it Always (the default), When I point at the bottom (it rises over the page, and drops away about a second after the pointer leaves), or Never; the most items, up to 16; and the icon size.
- Pins are kept on this computer, across reloads and windows. A Work session and a project's Pip show in their own project's windows; a Personal Pip, a chat and anything from the Library show in every window. Deleting something pinned takes it off the dock.
- Every Work session and ChatDGC chat has a mark of its own, in one of twelve colours: a soft cube for a Work session, a soft rounded shape for a ChatDGC chat. A new session takes the first colour the sessions around it in its list don't have, and keeps it from then on, through reloads and whatever order the list is in. Only the session that is working moves (and the one whose tab you are in); the others rest, and nothing moves under reduced motion.
- Each of a Pip's computers has a mark of its own, an open frame in the colour of its desktop: its first computer violet, its second teal, its third lavender. The Pip's face still says which Pip; the frame says which of its computers. It stands before each name in the computer menu of a Pip's chat (with the computer's state as a small dot on its corner: open, working or needs you), beside each name on the Pip's page, in the bar of the computer's tab between the Pip's name and the computer's, and as the tab's own icon, so two computers open side by side are told apart at a glance. In a narrow tab the Pip's name gives way first, and the frame with the computer's name stays.
- A widget (a calculator, timer or quiz ChatDGC made for you) has a mark of its own too, a small stack of soft panels in one of the same twelve colours: on its card in the reply, in the chat's Widgets list, in the Library's Widgets tab, on the dock, and as the icon of its editor tab when it is open beside you. A widget keeps its colour everywhere, and new ones take a colour the widgets listed around them don't have.
- A session's editor tab shows its mark in place of the DGC or ChatDGC mark, so tabs can be told apart at a glance. A new session keeps the plain mark until it has something saved.
- A session's colour can be changed to any of the twelve from its "…" in the list, from the dock's right-click menu, or by clicking the mark in its own header. The choice is kept on this computer.
- A message to a Pip up to 256 KB goes through: the editor itself stopped one over 16 KB, though DGC took it.
- A new Pip turned down on the Pips page is turned down in the Work chat that made it too, at once: its card no longer offers Create Pip.
- ChatDGC and a Pip's chat have the same bar on the prompt box as Work: one line, in a soft shell round the bar and the box. In ChatDGC it shows the messages you queued, a file or a canvas being made, the chat being summarized, and its fallback model answering; in a Pip's chat, the messages queued for it, a routine of its running, its computer busy with another request, and a fix DGC is making for it. Wide, each is a pill with its words; narrow, an icon with its count; what does not fit goes behind "+N", which lists the rest. One thing alone is said in full on the same line ("2 queued messages"). Click a pill, or press Enter on it, and its detail opens just above: the queued messages to reorder, edit or remove, or what is happening and what you can do about it. Esc closes it and goes back to the pill. Nothing going on means no bar.
- The queue no longer takes room inside ChatDGC's box or as a block above a Pip's box: the box stays the same size and in the same place however many messages wait.
- Work: while a pill's detail was open, the bar's shading covered the top of the prompt box and hid what you were typing. The box now stays in front.
- Agent Map: pointing at the Pip's face beside a helper says that Pip's name, and a screen reader hears it.
- Attachments follow what the backend takes: Work's prompt up to 200 MB of images, ChatDGC up to 50 things a message, and a Pip's chat 20 MB photos, 50 files and 100 MB documents, 200 MB in all, from Pips API 79. An older backend keeps its own limits, so nothing is sent that it would refuse.
- Reject on a new Pip's card turns it down at once, on Personal and in a project alike, with a few seconds of "Rejected. No Pip was created. Undo" in case it was a slip. Needs attention opens when something is in it; fold it and it stays folded, even after a reload, until something new comes in. A page's Download offers PDF (and Word) as well as HTML and zip, as DGC exports it.
- A Pip's chat takes a message of up to 256 KB from a runtime at Pips API 79 (it was 4,000 characters); past that it says how long the message is and to attach the rest as a file, and sends nothing. An older runtime keeps its limit. A reply too long for the chat shows its document's card under its start.
- Something a chat made shows what kind it is at a glance: its card carries a small sheet of that kind (a page with a browser bar, slides with a frame, a sheet with a grid, a dashboard with bars, a document, a PDF, a CSV, a picture, code) with the kind's name on a coloured tab, where every kind had the same blue tile. Open is a pill in the text colour and Download a round icon whose menu offers that kind's own formats; in a narrow side bar the card is the sheet, the name, its line and the download icon, and a click anywhere else opens it. The same card in Work, ChatDGC and a Pip's chat, and the Library's rows carry the same sheets. The colours mark the kind only; the buttons stay in the editor's greys.
- One card for everything that asks you something: a small mark, what it wants in one sentence, what exactly as chips on one line (the ones that do not fit fold into "+2"), one filled answer and one quiet one, and Details that opens in place. Neutral greys, no purple. A Pip's cards use it first; Work's approval card and ChatDGC's app cards take its corner, mark and pill buttons.
- A change a Pip is waiting on you for reads as a sentence: "Mornings wants to read 4 web pages before each run", with a chip for each search and page, where it was one long line of its data ("Web pages: Search · …, Page · https://…") that ran to twenty lines in a narrow side bar. A new time reads "wants to run every day at 08:00"; several changes at once say how many, with a chip each.
- Allow on that card accepts the change at once: no review page first. Details shows every value in full, and "Open the full review" still opens the page. A change written for an older version of the Pip can't be allowed and the card says so; if DGC refuses it, its reason shows in the card. When two changes wait, each card says allowing it sets the other aside.
- The Pips page shows a new Pip waiting for you once, as a card in Needs attention: its face, "Create the Pip “Bills”?", what it would do, chips for its kind, where and when, and Review and Reject. The separate "1 new Pip waiting for you" section above the list, which showed the same request a second time, is gone. A project's Pips page has the same section for its own new Pips.
- A Pip's other cards share the look: connect an app, an email or event to send, a routine it suggests ("Add the routine “Bank alerts”?", with when it runs as a chip), your Chrome on loan (its sites as chips), and a form its computer holds, where what it would send is a chip for each field instead of a line run together.
- Work: what is going on sits in one bar on the prompt box, in a soft shell around both whose sides run straight from the bar down round the box, and the bar is one line at one height at any width: a pill for each kind (changed files, the checklist, Pip fixes, Pips running, monitors, a troupe, the goal, what Pips found, and the queue as "2 queued"). In a narrow side bar the pills are icons with counts; what still does not fit goes behind "+3", which lists the rest. One kind alone is the same line said in full ("2 queued messages · Steer all", "6 files +214 −37 · Review"). A pill opens its detail just above (Enter or Space, Esc to close, focus back on the pill), nothing going on means no bar, and the box never moves.
- One look on every page, taken from the editor itself: lines are hairlines of the text colour, quiet words are the text colour thinned (and readable on dark and light themes), corners are a little rounder, menus are a raised grey with one low shadow, and purple is kept for Send, links, DGC's mark and live marks (an unread dot, a spinner, a switch that is on).
- Work: the prompt you sent is a quiet grey bubble, flat, in place of the purple tint. A card's main button (Allow once, Next, Open) is filled with the text colour, so Send is the one purple button; a folded running step's label shimmers in the text colour; the prompt box has a rounder corner and a soft edge of its own.
- ChatDGC: your message is the same quiet grey bubble, the prompt box has the same rounder corner and soft edge, and Continue is filled with the text colour. Links in an answer stay purple.
- Your Pips: New Pip is the one filled button and it is the text colour, Create is an outline, New workflow is quiet text, the search box is a soft field with no line round it, and a number that needs you is a soft grey pill. The Pips wordmark and every face keep their colours.
- A Pip's chat: your message is the quiet grey bubble in the page's own text colour (it was white on solid purple), Undo and Details are quiet text, and the prompt box matches Work's and ChatDGC's.
- The side bar home: the search box is on top, then two quiet headings that fold, "Pips" and "Sessions". Open, a heading ends with what it offers (Open Pips; + for a new session, or a new chat on the Chat tab); folded, with its count ("2 need you", "6 new"; how many sessions, with a dot when one needs you). Sessions list three, or every one that needs you (running with no window), those first, then View all (N). Both folds are kept on this computer.
- Settings fills the width it has: no empty bar down the right, at any size. Its side menu is slimmer rows in smaller words, quiet until chosen, and folds to a column of icons (by its button, and by itself in a narrow tab); groups are cards on rounder corners; Save all is filled with the text colour, and only a switch that is on is purple. In a narrow tab a row puts its control under its words.
- The side bar home is calmer. The Pips block is a plain list with soft counts, and its chevron folds it under "Pips · 2 need you · 6 new" (kept on this computer, the count still updating). Dismiss all and Open Pips are quiet text, every block shares one 12 px edge, and New session is the one filled button. Work's sessions show the three newest, each title with its age ("5m", "3d", "1mo"), then "View all (N)", which opens a search over every session.
- A new Work session isn't a blank window: DGC's mark sits in the middle, muted (a faint wash of the text colour, never the accent); your first message takes its place. It fades in after a moment, so a chat you reopen doesn't flash it before its history arrives, and just appears with reduced motion.
- Work's prompt box stays where it is when you send: the line under it while a turn runs ("Enter to steer · Alt+Enter to queue") now has its room kept, so the box no longer jumps up on send and back down when the turn ends. The line is always one line, and in a short panel (under about 420 px tall) it is left out so the transcript keeps its rows.
- A Pip's chat is calmer: one column the Pip's words start from and your prompts end at, a steady rhythm between turns, bubbles on the shared corners, choices as outline rows with a quiet letter, the Soft permission card's second buttons as outlines, links in the one purple, figures in the UI font, a prompt box on the shared corner whose border firms on focus, and quieter top-bar buttons. Placeholder and control words now clear 4.5:1 in light and dark. The faces and how they move are unchanged.
- Work's "Edited N files" card takes the changed-files look: the + and − totals beside its title, then Undo, a chevron that folds the card and Open diff; under it the files grouped by folder in the order they came, each folder a row with its own counts that folds. One file stays one row with its folder dimmed before its name; a turn of more than six files starts with its folders folded.
- A Pip's report card in Work reads in words: "High · GST total skips cess · gst.py, line 88", the exact place in its tooltip and, opened, under a quiet "Show the code" with a failed run's technical detail; Fix and Ask DGC to fix are the card's one accent, as text, and Open and ✕ are small outline chips.
- A Pip's chat shows the document a run kept as the same card Work and ChatDGC draw: a coloured tile, its name, "Document · version 3", and a click anywhere on it opens it. It shows on the run's post in the Pips side bar and in a Pip's own tab, from Pips API 78.
- Enter in a new Work session before it is ready sends your message by itself once it is, with no second Enter. The line while it waits says "Starting this chat" (a real reconnect still says "reconnecting"), and it goes away once the chat is ready; before, it said "reconnecting" even for a first start and stayed in the chat for good. Switching to another chat first drops the waiting message rather than sending it there.
- Work's box at about 300 px wide no longer draws one button over another while a turn runs: Queue becomes the queue's icon (its name stays in the tooltip and for screen readers), the footer's buttons are 24 px below 320 px, and below 290 px the cache clock gives way, as the context meter already does.
- A schedule on any days is said in words: "Weekends at 10:00", "Mondays and Thursdays at 08:00", "Every day at 09:00", on a Pip's page, in its routines and on the line of a change it made (before, only weekdays and Mondays were, and the rest read as a cron line). In a Personal Pip's box the "/" list is as tall as its rows; the @ list keeps its one height.
- A waiting approval sits just above the prompt box, never only somewhere up in the chat, and the box stays yours to type in. Several wait one at a time, the card saying "1 of 3", then "2 of 3"; answered, each leaves its one quiet line where its step is in the chat ("bash · Denied · note for the model: …"). Show in the image viewer goes to it, on Allow once. A Pip's chat does the same with what its computer holds for your okay (Send once · Always allow · Reject).
- The approval card is one line: a quiet shield and what it asks ("Run bash"), and at the right Always allow, Deny and Allow once, only Allow once filled; the command sits in a small chip under it. The note for the model appears only after Deny, with Deny without a note and Send note. In a narrow panel the buttons go under the command, in the same order.
- An artifact or a document in Work or ChatDGC is one calm card: a coloured square tile with its icon, its name, and a quiet line saying what it is ("Document · version 1 · made", "Word document · 79 KB"); a click anywhere on it opens it, and Download or Save a copy sit small at its right. In a narrow chat the name stays beside the tile and the buttons take a line of their own.
- A Personal Pip's chat shows what it changed about itself, after the reply that did it: "Pitch updated its job: name, instructions · Undo · Details" (or "added a routine"); Undo puts it back, and the line says Undone. Typing / at the start of a Personal Pip's box offers /setup: a few questions, then it sets itself up. Needs Pips API 77.
- Model menus in Work, ChatDGC and a Pip: a long model or provider name stays on one line (its "…" at rest) and slides to show its end while you point at its row or reach it with the keyboard; it stays still if you asked your system for less motion. The ⋯ beside a row goes at once when the pointer leaves, so a Main or Fallback word never slides under it. The model button's name, its fallback word and its reasoning sit on one line; a session on Claude Code's or Codex's own model is named "Claude Code" (not "Claude Code default" beside "Default").
- Claude Code, Codex and DGC Router can be a fallback: in a Pip's model picker (all three), in ChatDGC's model menu (Claude Code or Codex), and in Work's model picker (Claude Code or Codex, beside it in Providers). The rows say Main and Fallback as for any model, and the prompt box names it in red while it answers.
- A fallback model for each Work session, chosen in Work's model picker (the ⋯ beside a model, a saved provider or a model an All models provider lists; Main and Fallback at the rows' end). While the fallback answers, the model button names it in red with the word fallback.
- Trace shows a model change: a failed model step says why ("X didn't answer: …"), and the fallback's steps after it say fallback.
- A fallback model for each ChatDGC chat, chosen the same way in its model menu (the ⋯ beside a model; Main and Fallback at the row's end). While the fallback writes a reply, the model button names it in red with the word fallback.
- A fallback model for each Pip, chosen in its model picker: the ⋯ beside a model offers Use as main and Use as fallback, and once one is set the rows say Main and Fallback. While the fallback answers, the prompt box names it in red with the word fallback. A reply the fallback answered says so before its time, the first of an outage only.
- Let Pips at Do it all pay: a switch in the Pips view's Controls, off by default. On, a Pip at Do it all pays by itself, at most 3 times a day across your Pips, and the switch says how many it paid in the last day.
- A Pip's card says when the fuse is why it asks: "It has done 25 things on its own in the last hour, so it asks before each one until 8:12 AM."
- A Pip's level is in its prompt box. A chip at the left, where Work's mode picker is, says the level's name: Ask me first, Approve for me or Do it all (the names Ask and Full access are gone). Its menu gives each level with one line saying what it means, a check on the chosen one, and a last row, What this Pip can do, which the shield used to open. The chip takes the shield's place. A change works while a reply runs and applies from the next step. The Pip's page says the same level, and a change in either place shows in the other. A Project Pip keeps its shield: it always asks.
- One prompt box in Work, ChatDGC and a Pip's chat: an attached picture is a pill (a small picture, its name, a remove button) and a click shows it large just above the box without moving the prompt; files dragged over the box say "Drop to attach"; Stop is a square inside a spinning arc. ChatDGC's "+" replaces the paperclip (Files and folders through @, your Library, or Upload from this computer, which alone opens the file window), and a Pip's "+" replaces its picture button (pictures and files, or @ for a Pip or an app).
- ChatDGC's Temporary is now Incognito, with a ghost in place of the checkbox (a white square in dark themes): the ghost and its word, lit when on, the ghost alone in a narrow box. The chat's header says Incognito too. As before, it's never saved, listed or remembered.
- One menu for "+" and every picker, in Work, ChatDGC and a Pip's chat: a soft lift, taller rows, plain words in place of the monospace hints, and the same keys everywhere (arrows, Home, End, Escape back to its button). Work's "+" menu comes in three groups, Add to the message, This chat and Go to, with key caps for @, $ and /.
- A link in a ChatDGC reply shows its site's favicon, as a link in Work does (and the bundled mark when the icon can't load). The dgc.linkFavicons setting now switches both.
- One purple, from one place. Pips had a purple of its own beside the panel's; now Pips, Settings, a Pip's computer and the canvas take every colour from the panel's one set of tokens. On light themes, high contrast light included, accent words and marks take the deeper purple, where the pale one read 2.6:1 on white.
- Finding severity in clearer colours: red for high and yellow for medium on dark themes, a deeper, higher-contrast red and yellow on light ones, where the old amber was hard to read.
- A Pip report card's face sits in the middle of the card, not at its top; an opened card keeps it beside the Pip's name.
- A Pip report card says "1 new · 3 still there" and names the new finding when its review said which findings are new.
- A held request that was lost, unsent, says why on its line: "Not sent, DGC restarted" (the Pip then does that step again) or "Not sent, its computer was stopped".
- Pip report cards in the chat draw every Pip's face at one size, the size of the faces stacked on a group's line: a clean run's face was smaller than the rest, and a card on its own drew it larger.
- A routine's failed run keeps its line in the Pip's chat after you chat again, and the same failure again is one line with a count. A routine with nothing to say is one faint line. A routine that was missed, or couldn't start, has a line where it fell. Each Pip's row and page say "Last ran 8:00 AM · worked · next 8:00 AM tomorrow", or "Can't run: Claude Code signed out" with Fix, which opens a terminal to sign it in.
- A Pip's chat says "Got stuck, started again" when a stuck run starts again by itself, and the reply keeps that line beside its time. What the stuck try had written so far goes from the screen as the new try begins.

## 0.35.0 — 2026-11-07

- One card per Pip in a chat: a Pip's newer report card takes the place of its older one, so a routine that runs morning and evening leaves one card, not two with the same Fix. It says "failed again" when it failed again, "fixed · nothing found" when a clean run follows a problem, and, opened, what it replaced. A card you acted on (its fix started, its prompt sent) stays. A refused key or sign-in offers Check sign-in, which opens Settings → Models, instead of Fix.
- Work never queues a run of Core, which works in its own chat: it says so before asking, instead of a run that failed at once. In a short editor the model menus scroll inside themselves instead of running past the top of the chat.
- A Pip's thinking slider follows the pointer while you drag it, and Work's slider takes arrow keys without closing its menu. A Connect card's line stays under the reply that asked.
- Choosing another default in Settings keeps the model you were running on in the list: it's saved as a provider first, instead of vanishing from Settings.
- A page downloads as Word and PDF, and as Excel when it holds a table, not only as a web page or a zip. Word holds what it says, PDF how it looks, Excel its tables. A dashboard's Download lists PDF first.
- The thinking slider in Work and a Pip's chat no longer draws a box around itself when dragged. The keyboard keeps a ring, on the slider's handle or the Pip's face.
- An answered form, site or plugin card in a Pip's chat stays as one quiet line where it was, "Allowed · Send a form to site.example". A reply that said "the card is below" while it waited no longer points at nothing. An open card keeps its look.
- The notice, the Pips home and the Pips page say one number for what's waiting. The notice used to take the larger of two counts, and could say 2 beside a home that said 1. A workflow's handoff waiting for review now has its row in Needs attention; reviews in a project are named apart in the notice.
- A Work chat that failed reads as failed when you open it again after a reload, with its Details, instead of "Stopped". Details also shows all of a provider's answer up to 2,000 characters, where it could stop mid-word.
- The digest panel says the number Needs attention says, with a project's reviews in their own words, as the notice does.
- A number means something needs you; a dot means there's something new to read. The Personal tab said the unread count, 5, beside Needs attention's 2; now both tabs say what waits there, and a tab with only something new has a dot. A Pip's row has its number for what waits on it and a dot, **Read** on hover, for what's new. The home says "Pips · 2 need you · 3 new", and Dismiss all still leaves what waits.
- With no provider there is no context meter in Work, ChatDGC or a Pip: it read 38%, 11% and 0% of a model nobody chose.
- A main chat's Allow card for a Pip's own tools reads in plain words with the Pip's name, never "Run resume_pip" and its JSON.
- Details in a Pip's chat and in ChatDGC show all of a failure and wrap. They stopped at 300 characters, mid-word.
- A failure in Work no longer stands under a "Gave up after 3 retries" row naming a host and port. The attempts are under its Details.
- A new Pip whose first message failed says so in its chat, with Settings → Models and Try again. It opened as an empty chat. A follow-up DGC sends for itself that fails says so too.
- The context ring keeps its value after a reload mid-reply.
- Details name Settings → Models in place of the terminal's flags and commands (`dgc --model`, `/connect`, `dgc doctor`). The terminal keeps its own words.
- Trace's popup is tighter: smaller type, shorter rows and a narrower window. Dragging its timeline no longer draws a box around it, and Play and Pause are drawn icons in a small purple circle.
- A plugin's card in a reopened Work chat waits for its plugin to connect, so a window reload no longer leaves it saying "isn't connected in this chat now" with a Retry.
- A Pip's Connect card lists your accounts by address and links only the one you choose, with Use another account always offered. With no connector for the app, its button opens Settings → Plugins at the directory, searching for that app. An Allow card names the account it runs on.
- Settings → Models: a provider can be saved with All models, and the Model field lists what the host offers. The default provider's row has a dropdown for its default model, Claude Code and Codex too. Work, ChatDGC and a Pip list everything that API offers.
- Pages open at their own forwarded address in a remote window, and Download on a card reaches your own computer there.
- No toast at every start about a provider key bound to another address; a line in the DGC Backend output.
- On Claude Code or Codex: no context window setter or percentage, and the @ list in Work says plugins aren't available there.
- Pips open behind DGC's slash logo. A Pip's thinking slider has no ring around the face, on a slimmer track. An Output's icon greys in a sent message.
- A plugin's card shows its own logo. Several cards from one tool in a reply say what differs, and the earlier ones start folded.

- A Pip's model menu opens over the Latest button. ChatDGC's model name no longer stays cut short after a window reload. "All quiet" on the home row takes its own line beside many faces.
- Upgrading keeps your working model: adding your first saved provider no longer moves the default or hides the model you already ran on.
- A Pip's effort slider shows its track in a light theme.
- A Pip's chat follows as Work's does. Sending brings your message into view from wherever you were, the reply is followed unless you scrolled away, the same Latest pill appears (New once more has arrived), and your message pins at the top by Work's rule while you read its answer. A Pip that opens with a long first message opens at its start, where you can read it.
- Every word on a Pip's approval card shows at any width: the two-line limit cut "Nothing has been sent." to "Nothing..." in the side bar.
- A Pip's model menu opens on the current provider's models, as Work's does. Under Claude Code or Codex it offers CLI default, that CLI's models and Enter another model, and the choice reaches the Pip's run.
- Stop all Pips and the other dialogs opened from Controls close that popover first: it hid the dialog's title.
- A Pip whose card waits says "Waiting for you", not "Waiting for the model".
- The home row and the Pips page show a Pip's latest in plain words, without "Pip 'X' finished:" under X's name or Markdown marks.

- A reload in the middle of a reply no longer puts "'set_workspace_roots' is unavailable while a turn is running" in the chat, or flashes "Changes not recorded · partial scan". Nothing is said while the folder grant waits for the running turn. A command refused mid-turn says so in plain words, whichever CLI refused it.
- With no provider saved, Work, ChatDGC, a Pip's chat and the status bar say "No provider" instead of naming a model that may not exist, and the button opens Settings → Models. Sending says so with a link to Settings → Models, and what you wrote stays in the box. After you save the first provider, a chat that had none moves to it.
- A failed model request reads plainly on every surface: "The model nope:1 isn't available. Choose another one, or add a provider." with a link where Settings can fix it, and the provider's own answer (its status, address and JSON) one click away under Details.
- With no tab open, the status bar follows the saved default, after saving a provider and after Close All Editors, with no window reload.
- Replies' file links with a line range (`billing.py:9-12`, also `a.py#L9-L12`, and names with a space) are links, and open with that range selected, in Work, ChatDGC and a Pip's chat. A Pip's tab now opens its reply's links and Settings → Models as the side bar does. A scheme or a URL never reads as a file.
- A run of numbered lines right under a line of text is a list, as a run starting at 1 always was ("**Second heading**\n5. e\n6. f"). Lists keep their written numbers: one starting at 7 keeps 7, and 1, 2, 4 stays that. One numbered line in a paragraph stays a sentence, and code is left alone.
- `/pips` in a Work tab opens the Pips page in the side bar, and is in the slash menu. The terminal's other commands say where the same thing is here, or that it's the terminal's, instead of "unknown command".
- A file you @ in Work and ChatDGC stays in the sentence the model reads, as it does in a Pip's chat; the file still attaches.
- Trace reads the same after a reload: same title and model, same times.
- ChatDGC's model name stays readable when the row is full: the chips give up their words first, Temporary's and then the rest.
- The cache clock's popup says "expired" once, and its cold clock is the product's mild amber, not the error red. Expired is normal.
- The provider menu in Work uses the name saved in Settings ("Ollama (local)"), as ChatDGC's and a Pip's do.
- No more "called recursively" warnings for every paste.
- The agent map's link and a Pip's settings card name Settings → Models, where sub-agent and Pip models now live. The marketplace description says what the extension is now: Work, ChatDGC and Pips, on your own models or a signed-in Claude Code or Codex.
- In Work, ChatDGC and a Pip's chat, invisible characters in a paste are now removed as it lands, and a quiet row above the prompt box says "Removed 5 invisible characters from the pasted text". It has a close control, and goes when you send or clear the draft. One undo brings the paste back as it was copied. Work's old Remove and Keep bar never appeared after a real paste in VS Code, and a paste folded into a chip skipped the check; both are fixed. Text you type stays as you typed it.
- A paste keeps the shape it was copied with. List numbers, bullets and nesting that a browser's plain text drops come back from the same copy's HTML, as plain text, and the first line's indentation now reaches the model and the sent message.
- After a paste in VS Code the Send button lights up and the draft is saved at once. Before, nothing noticed the paste until the next key.
- A form a Pip's computer holds is the Soft card in its chat: Send once, Always allow and Reject on the card, what Always allow covers in plain words (`POST /accounts/*/settings, whatever the ID`), and the rest under Details.
- Pay on a site means a real payment: it is reviewed first and has no Always allow, here and in the computer's tab. A false alarm is a form with one honest line and Always allow.
- A card an Always allow used to cover says why it came back: "Asked again because this tool changed."
- The cache clock in Work's prompt box opens its own small popup, with the time left, what your next message will do, and the tokens reported as cached. It no longer opens the context window details, and the keyboard can reach it.
- Cloudflare in Settings → Plugins, with its logo and sign-in. It only reads, so a daily traffic Pip needs no approval and no browser.
- A Pip's model menu lists every provider saved in Settings → Models, by name, with its models, as a Work session's does. The Pip keeps its choice after a reload. If you remove that provider, its prompt box and its next run say so. The menu now looks and works as Work's: plain rows with a check on the chosen one, and "Add provider in Settings…". Its search box is gone, and Refresh models stays only for a list that failed to load.
- `@` marks in ChatDGC's box and a Pip's chat box, the same as Work's: a plugin's logo and name, an Output's icon and name, a Pip's face and name, an `@file`. Each box lists only what it can really use. A sent bubble keeps them in place, in light grey, after a reload too. Draft saving, undo, voice, image attachments, mid-turn updates and the Queue all keep them, and copying from the box gives clean text.
- The marks are readable on a light theme: the same effects in darker steps of their colours.
- A sent Pip's face sits where it does in the box, and a connected plugin's mark in Work shows the plugin's own logo.
- A click on a mark in a prompt box leaves the caret just after it. With no caret before it, what you typed next used to go nowhere.
- A Pip always runs on the provider Settings saved. A message sent from a chat that had switched provider, or that was open when the default changed, no longer fails with "the configured endpoint changed".
- Settings → Models: with one provider it is simply the default; with several, each has a Default checkbox. A saved subscription whose CLI has gone or signed out says so and how to fix it.
- Updating the CLI from the editor runs from a neutral folder, so a folder named `dgc` in your home can't break it.
- ChatDGC and Pip replies have Trace too, the same word beside the reply's icons and the same dialog as Work: model rounds with their tokens, plugin calls, cards, searches with their hits, a Pip's tools and its routine runs. A reply with no recorded steps, such as one from an older chat, shows no Trace.
- A ChatDGC reply no longer ends with one of the app's own notes, such as "[You edited the canvas … here.]".
- Completed Work answers have a plain Trace action beside their existing response controls. It replays recorded model and tool spans with play and scrub controls, measured timing, reported token counts, and tool-specific details. Older turns without enough timing do not offer a guessed trace.
- Alt+Enter keeps a later prompt above the prompt box until its turn begins, in Work, ChatDGC and a Pip's chat. Drag a message or use the arrow keys to reorder it, steer it in, remove it, copy it or move it to the top. In Work, when other status pills are present, a compact Queue pill holds the pending messages and their controls.
- Model pickers keep Thinking in view while only the provider or model list scrolls. ChatDGC keeps its provider step, and a Pip's model picker now groups its DGC connection, Router and signed-in subscriptions before showing models, with its face on the effort slider.
- Opening a Pip from a home notification reveals its waiting card inside the chat history without moving the entire view or lifting the composer away from the editor bottom.
- Several Pips created in one Work reply appear in one expandable card with their animated faces and a Dismiss control. Open it for each Pip's status and links.
- A message sent to a Pip as its reply ends is always answered: if the reply finished without reading it, it becomes the Pip's next turn by itself, and several go in order, the rest waiting above the prompt box. If you stop the reply or it fails, the message says “Not sent” in plain words with Send again, and comes back to an empty box with its @ marks. “Steered” appears only once the model has read it.
- A message sent while a Pip is answering joins that reply without opening another run. Settings → Models keeps saved model hosts and signed-in subscription CLIs in one provider list. One default starts new Work and ChatDGC chats and Pips set to Default. Work and ChatDGC can each choose another saved provider and keep that choice after reload. API keys stay bound to their endpoint. A subscription needs no separate model host.
- Personal and Project Pips now have Workflows on their home pages. Review an exact two-to-four Pip sequence and choose review at every handoff or unattended routing; pause or remove it there. Project targets are read only. Each Pip's external action approvals remain separate. New Personal Pips start at Ask, while existing Pips keep their saved level.
- Ask Core to set up Personal Pips. Review each proposed job in the Pips view before it is created; Core's chat can show the waiting reviews.
- A plugin card whose page never finishes loading now replaces its spinner and empty frame with a compact message after 20 seconds. A page that loads but never starts is compact too. The card can still finish opening if its server recovers.
- A completed mid-turn Work prompt says “Steered · 11:01 PM” on its timestamp line, in the timestamp's colour and size. Restored chats place it with the right prompt. The two “Worked for” rows still show time before and after the update.
- Use it with DGC CLI 0.51.0 or newer. DGC Router, pictures, videos, plugin cards and token usage by system need
  it, and stay hidden with an older CLI.
- Settings → Models now holds every model choice in one page: Providers, Fallback, Sub-agents, Pips, Images & video
  and DGC Router ("Use my other computers"). The Agents page's settings moved here. It works in a narrow tab too.
- DGC Router in Settings. With the Router on, Sub-agents reads "Chosen by DGC Router · 3 systems · 9 workers free",
  and Systems lists each of your computers live: its status, server and address, jobs, models (use, workers, context
  each, thinking and a note), the total context with the server's own room check, the last test and how long ago it
  ran (kept current while Settings is open), its hardware and what it is working on. Each has Test, Suggest (the arithmetic, then Apply), Edit and Remove. + Add system finds
  the server and its models, asks for a key only when the server wants one, and the new system takes no work until
  you save it. Look on my network asks first. A system's key and a `dgc node` pairing token go to DGC once and are
  never shown again.
- Where each helper ran. The agent map and a helper's page say "on GPU box · qwen3:8b · thinking low", also in a
  reopened chat. In a narrow map the time and tokens give way first, a whole part at a time, so where it ran stays
  readable. The status bar shows `Router 9/11` (workers free of total) while the Router is on; click it, or run
  DGC: Router Settings, to open Settings → DGC Router.
- A Pip can run on DGC Router: "DGC Router (any Pip system)" or one system and model, in the Pips page's model menu
  and a Pip's settings. A Pip's model chip reads "Default (NAS · qwen3.5:9b)" on Default, and on the Router
  "DGC Router · GPU box", the computer the last reply came from, with the whole choice on hover.
- Thinking for helpers: Settings → Models → Sub-agents → Thinking (Same as the main chat, Off, Low, Medium, High or
  Extra high), and on DGC Router a Thinking column for each model (Same as the helper, Off, Low, Medium or High;
  "doesn't think" for a model that can't).
- A context size is one box you type in or pick from, for DGC Router's "Context each" and Sub-agents' "Context
  window": 4K to 256K, listed up to the model's own maximum, or any size typed (24K, 24k, 24576, 24,576) and said back
  as it will be saved. A note says when it is under 2K or past the model's maximum (DGC then uses the maximum), and
  beside it is what the choice costs on that computer ("≈ 4.4 GB each · 2 workers ≈ 8.8 GB of 53 GB free", or that
  it won't fit).
- Settings → Models → Images & video lists your picture and video generators: each one's provider and model, its
  price (for a video model, its price per second, lengths and resolutions), whether it works right now (works,
  needs credit, rate limited, bad key, server down, and what the provider said), the Default badge, its key (saved
  or from the environment, never the key itself) and this month's spend against its limit. Each row has "Asks
  before each image", or for a video model "Asks before each video", which is on until you turn it off there.
  - + Add generator asks what it makes (pictures or videos), then the provider, then its address or key. The key
    goes to DGC once, in a step of its own, and the generator is then tested. A video generator uses the key its
    pictures use unless you paste another.
  - A ComfyUI workflow shows where DGC found its prompt, seed, size and input image on one screen, to change and
    confirm before anything is saved.
  - Edit, Remove, Make default, Test and Test all sit on each row, with this project's choice, the automatic
    fallback and Save images in (blank for DGC's own folder, or a folder in the project) beside them. Every change is
    saved as you make it.
  - Before you save a fal, Replicate or Gemini key that doesn't look whole, the form says so ("fal keys have two
    parts with a ':' between them…"), and Add or Save again saves it anyway. A key the provider refused reads "Key not
    accepted: choose Edit and paste the whole key again".
- Pictures DGC makes show where you work. In Work a picture shows under the reply that made it, and its step keeps
  its tiles. In ChatDGC it shows under the reply, with Open and Save a copy, and a Pip's reply shows the pictures it
  made. Save to project… under a picture, in Work, ChatDGC and the Library, copies it into the folder open in VS
  Code (`assets/` unless you pick another place); otherwise pictures stay in DGC's own folder. The Library's Images
  list Work's pictures beside ChatDGC's, and Made in Work shows only those.
- A paid picture's card reads "Make this image with fal.ai FLUX Schnell?" with how many, the size, the price, this
  month's spend on its key once there is any or a limit is set ("this month $0.006 so far"), the prompt and, when the
  model saves it into the project, where it goes ("saves to web/hero.png"). Its buttons are Make it · about $0.003,
  Edit (ask again with a changed prompt), Always allow and Don't. In ChatDGC the card sits under the reply with the
  same facts and Make it, Edit and Don't, and nothing is made until you press Make it.
- Videos are drawn where a picture is, in Work, ChatDGC and a Pip's chat: first the job's progress (the provider's
  state, the time so far and Stop), then a player with its poster frame, its length and size, Open (your system
  player), Show in folder and Save to project…. Every video asks first, on a card with its length, resolution, price
  and this month's spend: Make it · about $0.15, Edit or Don't, and no Always allow. A reload keeps it. The Library
  has a Videos tab with every video DGC made, newest first, by where it was made.
- Pictures and videos in a reply fold away. Each block has one header row ("1 picture · a felt fox toy", "3
  pictures") with a chevron; a click, Enter or Space folds it to that line, and folded it still offers Open. Your
  choice holds after a reload and when the chat is opened again. Settings → General → Pictures in replies (Shown or
  Folded, the `dgc.picturesInReplies` setting) sets how a reply starts. In Work, ChatDGC and a Pip's chat.
- Plugin cards in the chat (MCP Apps). When a plugin offers a card, it shows under the step that used it in Work, above
  the reply in ChatDGC and under a Pip's reply, in your editor's light or dark theme. A change it asks for shows DGC's
  Allow card above it, a link to a site it didn't declare asks before it opens in your browser, and a file it makes goes
  through a save dialog. The button beside its name, or the card itself, opens it in a tab of its own. Cards stay as
  they are while a reply is still being written, and come back after a reload. A Pip's plugin call that runs after your
  Allow shows its card under that reply, and Don't leaves "Not run: you chose Don't for get-time." in the card's place.
  Collapse beside a card's name hides its page while keeping it live; Expand restores it. A failed plugin call no
  longer leaves a gallery loading, and an older failed card reopens as a compact error row.
- A plugin wears its own logo on ChatDGC's cards, a Pip's Allow cards and Work's Allow cards for its tools, as the
  "Used …" line under a reply does, in both themes. It is always the logo of the plugin DGC calls (Composio's for
  Composio's tools, never the app inside it). Higgsfield, Runway and Cardboard show their logos in Settings →
  Plugins, and every plugin in DGC's directory now has one.
- Token usage by system. With usage on more than one system, Settings → Token usage has a System picker under the
  range (All systems, then your computers, then the cloud services) that shows one system alone: its totals, days and
  models, in both the Everything and Pips views. All systems adds a By system list with each one's requests, tokens
  and share (unmetered requests marked); choose a name to see it alone. A model's row says where it ran ("NAS ·
  ollama"), with the address behind the ⓘ, and an Ollama cloud model counts as Ollama Cloud. With one system the page
  is as it was. The page fits beside a chat: a model's name wraps whole, and the tables give way (Cached, then
  Share) before they scroll sideways. The filter box reads "Model, system or host".
- Plusher Pips. Every Pip's felt now has soft fibres along its edge, a fine pile and a gentle sheen, drawn at twice
  the resolution so it stays sharp on high-density screens. Their eyes and the way they move are unchanged.
- Plugin sign-in from a remote window. The editor tells DGC its browser is on another computer, so a sign-in waits
  ten minutes. Where the service takes a code, you can sign in with a code on another device, and Signed in but
  nothing happened? on the sign-in card takes the address your browser ended on and finishes the sign-in with it.
  Set `DGC_EDITOR_REMOTE=1` for an editor shown from another computer some other way (over VNC, say).
- ChatDGC answers at once. Your message shows the moment you press Enter, and under it the reply waits for the model
  with its clock, "Waiting for deepseek-v4.1-flash… (4s · usually starts within 12s)", as Work does; Thinking, a
  search or the words take over when the model starts. A send refused before it started says so with Retry (your
  text is back in the box), Stop works from the first moment, and a reload mid-wait shows the reply still waiting.
- Allow cards in plain words. A batch of helpers reads "Start 3 helpers?", with each helper, where it runs when the
  model chose a system (otherwise DGC Router picks one as it starts), and its brief one click away. A plugin's tool
  reads "Use Get time from Example?", named as the plugin's card names it. One that sends or changes something
  shows every input it sends, in full; a read (find, get, list, search…) keeps its inputs one click away. A look on
  the network reads "Look for model servers on your network?" with the ports it checks.
- A card offers only the answers it takes. A DGC Router change, a look on the network, and a call one of your own
  ask rules asks about offer Allow once and Deny, with no Always allow.
- A Pip's card for a plugin you set to Always ask reads "You set Airtable to Always ask, so Ava asks you every time."
  and offers Allow once and Don't, with no Always allow.
- Composio's cards say each app call in plain words in Work and a Pip's chat too, as in ChatDGC ("Gmail · Fetch
  emails · 5 from Inbox · through Composio"), one line for every call in a batch, without Composio's plumbing.
  Inputs as sent, one click away on every plugin tool's card, shows everything it sends in full, an email's body
  included. Edit still edits the real inputs.
- Approving a plan into Auto, or into Accept edits, applies to that Work chat only, as its dialog says, and is never
  saved as your default for the terminal and new chats. The chat's mode chip and the status bar then show the mode
  the plan runs in; they kept saying plan.
- Settings → General → Permission mode now says it is this Work chat's mode. Auto is chosen for one chat at a time,
  so a new chat starts in Default, never in Auto.
- A Work chat reopens in the mode it had: opened from the list, opened again after you closed it, or after
  Developer: Reload Window. A chat set to Auto comes back in Auto, with "auto" on its mode chip at once and no Allow
  card for an edit; a chat in Plan comes back in Plan, and one in Default in Default. It reopened in Default whenever
  that asked more. In a folder that is no longer trusted, a chat saved in Auto or Accept edits reopens in Default and
  says so in the chat. New chat still starts in your default.
- Interactive reply cards show numbers. A table cell the model wrote as a number was blank, and a metric with a
  number value showed the card's raw code instead of the card.
- Interactive reply cards are live only in DGC's own reply in a chat, in Work, ChatDGC and a Pip's chat. A card in a
  skill's page, the docs, memory, a routine's post or a helper's report shows as code, and each choice shows the
  exact words it sends as your message.
- A plugin card that sends or changes something shows every input it sends before you press Send it now or Allow, in
  ChatDGC, Work and a Pip's chat: an email's recipient, subject and whole body, under its line, with no click. A
  read keeps its inputs one click away, in Inputs as sent.
- ChatDGC shows a plugin's card where it happened in the reply, and folds it into a short row once it's done.
- Open on a file a ChatDGC chat made no longer leaves another full copy in the temp folder each time. The window
  keeps each file's last copy only, in a private folder of its own, and removes it when the window closes.
- Work: scrolling up near the live Thinking row. Your own scroll up always wins, however small (a trackpad's few
  pixels used to be pulled back down by every tick), and following comes back only at the very end. The live row
  stays one line as its clocks and counts tick.
- A Work turn that a finished video woke reads "Woke as a video ended".
- "Too many pending Pip controls; wait and retry." on the Pips home or in a Pip's chat goes as soon as a later
  request gets through, instead of staying until a window reload.
- A Pip decides how its reply reads: one message, or several short ones it marks, so a poem or a draft comes as one
  piece.
- A step that failed ("Couldn't delegate", a command that failed) marks itself with a small cross where a step that
  worked has its round dot, live and after a reload. Its olive was easy to read as done.
- When a permanent Pip deletion leaves a saved Output it couldn't read, the Pips view says which folder it left, in
  a notice (not an error) that stays on screen. The home's count drops as soon as the deletion is done; it said
  "Showing 1 of 2" with one Pip left.
- A link in a mod's panel, band or command answer is its words: a click opens nothing, no site icon loads for it,
  and a choice card in a mod's Markdown can't be pressed. A code block's Copy still works.
- A web fetch step says it read a page, on the page's site: "Read a page on example.com", "Read 2 pages on 2 sites".
  It said "Searched the web".
- Settings → Plugins → Mods shows the mods of the Work chat you last worked in, as that chat's /mods does, and
  follows them as they change. With the chat in an editor tab, it said "Not running" with Turn on for mods the chat
  showed On.
- Opening the Turn on Auto mode? dialog no longer leaves a console error ("Blocked autofocusing on a <button>
  element in a cross-origin subframe"). It still starts at Cancel.
- A Pip fix or a helper keeps to its Work chat's mode as it is now. Set the chat to Auto after a fix started, and the
  fix no longer asks before each step with "auto" on the chip. Back in Default it asks again, with the chat in plan it
  asks before each change, and your ask and deny rules still apply.
- In a short Work chat (a low window, the terminal panel open, an editor split), the prompt you sent no longer pins
  over most of the transcript. At the end of a long answer it left only the reply's last line in view: after a
  video's Stop woke the chat, the reply read as one line under the prompt, with the rest of the turn out of sight
  under it. A prompt now pins only while it takes at most 40% of the transcript, as well as 30% of the window.
- Collapsing the diff on an Allow card, or opening its file from there, no longer answers the card. It denied the
  call, and the chat said "DGC command violated protocol v14: permission_response.decision is required". Only the
  card's own answers (Allow once, Always allow, Deny, Edit) answer it, on a Pip fix's card too.
- The agent map shows a Pip fix's Prompt: the brief its fixer was given, also after a window reload. It said "This
  agent's prompt was not kept in the chat."
- Pips → Controls shows the Keep Pips running switch again on Linux, in WSL and on a Mac. It said "The
  keep-running status is invalid" instead (on a Mac since DGC 0.50.0). When the switch still starts an older DGC,
  a line under it says so, and Refresh moves it to this one; while a Pip is working, Refresh waits.
- The home page's Pips row has Dismiss all: it marks every message read, so the Pips page's numbers clear too. Something
  new brings the row back with only the new count. If DGC refuses a read, the row stays dismissed, also after a reload.
- On the Pips page, a Pip's purple unread count reads "Read" when you point at it or reach it with the keyboard, and a
  click marks its whole chat read without opening it, in Personal and Project.
- The same on the home page's Pips row: a Pip's count reads "Read" on hover or focus, and a click marks it read.
- Acting on a project Pip's card in a Work chat (Dismiss, its ✕, or Fix) marks that run read, so the Pip's unread count
  drops on the Pips page and the home page.
- A Pip's chat keeps its messages clear of the scrollbar. Where the scrollbar is drawn over the page (as on a Mac), your
  messages ran under it and their times were cut ("12:03 A").

## 0.34.3 — 2026-11-02

- Auto mode confirmation applies to the current Work chat. New editor sessions start in Default if 0.50.0 saved Auto globally.
- Approval cards from parallel helpers name the helper and its requested step.
- Pip model menus omit embedding and reranking models reported by the DGC connection.
- Pip chats keep messages, selected text and face animations steady while replies and status updates arrive.
- Personal and Project tabs keep the Chat and Work tab alignment in wide editor views.
- Sessions home now receives unread Pip counts and message previews, with a visible retry if the count cannot load. Open Pips goes to the Pip list; selecting an unread row opens that conversation.
- Composio's current connected-account IDs work in Pip account selection and reviewed send flows.
- ChatDGC's Composio action cards now name the inner app and action in plain words, hide connection plumbing, and show Composio's logo. Sending a card lets the same reply finish with the action's result.

## 0.34.2 — 2026-11-01

- **Unread Pip messages are visible.** The Work Pips strip shows the latest two unread updates; Pip rows and Personal / Project tabs show counts. Reading the chat clears only what was shown, including scheduled all-clear results.
- **Delete archived Pips permanently.** An explicit confirmation requires the Pip's exact name before DGC erases its private history, computer and Pip-created artifacts. The Pip disappears from the Archived list after deletion.
- **Question replies keep their styling after a session reload.** The question appears as a
  separate quoted line in the user's answer bubble instead of literal `>` text.
- **Pips opened from Work stay in their own editor tab.** A running Pip or report can be opened
  without replacing the Work conversation. Completed connector requests leave the Pip chat after
  sign-in; the account remains available in Apps and Settings. Reopening a large Work conversation
  allows enough time for its saved history to load.
- **Pip computers distinguish setup from a blocked sandbox.** The computer tab shows the missing
  Ubuntu AppArmor step and disables the unusable dock instead of staying on “Setting up your Pip…”.
  After a Pip closes its browser, the viewer keeps it closed until you reopen it.
- **Generative UI across Work, ChatDGC and Pips.** DGC can show bounded metrics, steps,
  comparisons, tables and one-click follow-up choices in a reply. Choices send immediately using
  the normal chat permissions. Existing tool calls, agent cards, Pip fixes, widgets and artifacts keep
  their own UI.
- **Pip report dismissal follows the same run on home and chat replay.** Other unread runs remain.
- **Settings keeps its navigation in narrow tabs.** The side menu becomes an icon rail with hover labels and
  keyboard navigation; full labels return when the tab is wide enough.

- **Confirm before switching to Auto.** A warning explains access to files, terminal commands and connected apps.
  Cancel is focused first, Escape cancels, and the chat keeps its current mode until confirmation succeeds.
- **Artifact and Mod permission reviews stay tied to what you saw.** A dashboard source or Mod that changes while
  its Allow is open needs a fresh review. A failed connection cannot replay an already-failed artifact edit later.
- **Shown pictures keep their order and survive reopening the chat.** Delayed previews fall back to an openable
  file, and the viewer's zoom percentage follows the actual rendered size.
- **Your mods, in Work and in Chat.** A mod's status sits in one line above the prompt box under its name ("Tally 214
  steps"), cut short when it is long, with all of it when you point at it; its band is a thin strip above that, which
  you can fold. Its panel opens beside the chat ("From Tally"), from its status or from `/mods`, and its buttons,
  fields and choices work there. Its notices appear under its name. Its commands are in the `/` menu ("from Tally")
  and run at once, even while DGC is working, and never go to the model; what one answers shows as a small card under
  the mod's name. `/mods` lists every mod with what it can do, where it came from, and Allow, Turn on, Turn off or
  Reload.
- **Settings → Plugins → Mods** lists the same mods with what each can do in plain words and the same actions, and
  says how to get out of a broken one (`dgc --safe-mode`) and how to make one (`$mod-author`, `dgc mods dev`). A
  plugin's install review lists the mods it brings and what each can do; installing it is your Allow.
- **When DGC writes a mod for you,** a card in the chat asks once, "Turn on the mods DGC writes in this session?",
  showing the mod and what it can do, with Allow and Not now.
- **Microsoft Outlook and OneDrive in Settings → Plugins.** Choose Outlook Mail, Outlook Calendar or OneDrive, see
  under each what it lets DGC do, choose a personal or a work or school account, and sign in with Microsoft once. The
  dialog says up front that DGC's Microsoft app isn't verified by Microsoft yet: a personal account can approve it, and
  in a company an admin approves it once. The plugin's page shows which kind of account it signs in with.
- **Google Workspace's setup, ready for when Google approves DGC's app.** Once it appears in Settings → Plugins you
  choose Gmail, Google Calendar, Drive, Docs or Slides, see under each what it lets DGC do, and sign in with Google once
  for all of them.
- **Artifacts in VS Code.** The Artifact chip under the prompt, in Work and in Chat, chooses what the reply makes:
  Auto, Document, Slides, Spreadsheet, Page or Dashboard (a choice is a promise; it goes back to Auto after the
  reply). What DGC makes arrives as a card in the reply with its type, title and version, and opens beside the chat
  in its own editor: a document to edit, slides to rearrange and present, a sheet to sort and filter, a dashboard to
  refresh, a page in its frame. Every change is a version you can compare and restore, and Export saves it as Word,
  PDF, PowerPoint, Excel, CSV, Markdown or HTML. One Artifacts tab lists them all, by type and by where they came
  from.
- **A chat can read a folder, and Continue in Work.** The Folder chip in Chat lets it read a folder you choose; it
  never writes there. Continue in Work opens a Work session in that folder with a brief of the chat in its prompt
  box, unsent.
- **A Pip's reports and dashboards, on its page.** Choose whether a reviewing Pip also keeps its reviews as a
  document or a spreadsheet, and which of your dashboards a Pip refreshes after every run.
- **An image DGC shows you is a picture, not a file name.** When DGC shows you a screenshot or picture it made, the
  chat now draws it with what DGC said about it underneath, and keeps it there after the answer. Click it to see it
  full size, page through the others, or open the file. Other files stay as a chip, which now shows that description
  after the name instead of only when you hover. PNG, JPEG, GIF and WebP pictures up to 8 MB are drawn; anything
  else, or a file that has gone, stays a chip.
- **ChatDGC says "Writing a brief" in every window.** When you choose Continue in Work, another window showing the
  same chat said it was summarizing earlier messages; it now says a brief of the chat is being written for Work.
- **A Pip's report document or sheet is named on its page.** Under Reports it said only "Open"; it now names the
  document or sheet and how many reviews it holds.
- **A tall picture is shown whole in its tile.** A tall screenshot DGC looked at was cut to its middle in the chat's
  square tile; the whole picture now fits inside it.
- **ChatDGC's context window floats over the chat, as main DGC's does.** Opening it used to blank the chat beside
  it: the card sat in the footer and made it taller. It now floats above the message box with the chat visible
  around it, and shows its percentage the way main DGC does.
- **A delegation that never started says so.** When a helper couldn't be started, its step read "Delegated
  <task>" with no mark of failure, beside an agents count of 0. It reads "Couldn't delegate <task>" now, with the
  reason in the step (and "Couldn't message / stop / continue" for the other helper steps).

## 0.33.2 — 2026-10-27

- Requires DGC CLI 0.48.4. Everything in 0.33.1 below, which was not published on its own.
- **Lens's eyes keep their rounded ends everywhere.** They were clipped to the inside of its glasses, and Safari and
  every iPhone browser drew the clipped eyes square-ended, as rectangles. They are no longer clipped: Lens's eyes move
  a little less than the other Pips' and stay inside its glasses on their own.

## 0.33.1 — 2026-10-27

- Requires DGC CLI 0.48.3.
- **The prompt cache's clock is always in Work's footer.** Where DGC can't time the cache (Ollama Cloud, OpenAI,
  DeepSeek, a subscription CLI) it used to be hidden, which looked broken; it is now there, dimmed, with no minutes,
  and its tooltip names the provider: "Ollama Cloud may cache your prompt, but it doesn't say for how long, so DGC
  can't show a timer." On Anthropic or a local Ollama before anything is cached it says the timer starts after a reply.
  Click the clock to open the context meter's details, which now list the tokens the provider reported as cached
  beside in, out and requests. Warm (the minutes left) and cold (the clock in the error colour) look as before, and
  the footer no longer moves as you switch between models DGC can and can't time.

- **ChatDGC: at the end of an open thinking box, the wheel goes on to the chat on its first turn.** The box's lines
  were 18.6 px, so where it sat on the page could put its end between two pixels: following its words left it a
  fraction short, and the first turn of the wheel there (a whole swipe on a trackpad) moved it that fraction instead of
  scrolling the chat. Its lines are whole pixels now. Seen first in DejaVu Sans, Linux's usual default font.

- **Settings → ChatDGC: the Context window hint fits on one line in DejaVu Sans too**, Linux's usual default font,
  where it took two at a wide Settings tab: "What a chat holds before it summarizes."

## 0.33.0 — 2026-10-26

- **One DGC writes to a session at a time, idle or not** (with a DGC CLI that has it, 0.48). A session a terminal (or
  another DGC this window can't take over) has open shows read-only with Open here, and the bar says "Open in the
  terminal · ~/shop-api · idle 2 min."; Open here takes it from the terminal, which says so. When Open here in a
  terminal takes a session this window shows, the window turns read-only with the same bar, and its Open here takes it
  back. The window tells the CLI it shows such sessions read-only (`watch_session_owner`).

- **Run in background** (with a DGC CLI that has it, 0.48). When the turn waits on a helper, its line in the chat has a
  **Run in background** button, and so does its card in the agent map; a running command's row has one too, once the
  command has run a moment. The turn stops waiting and carries on, and the work keeps going: the helper becomes a
  background helper (the pill counts it, and its report comes back when it ends), the command a background command in
  the agent map's list, whose exit wakes the chat. The command's row then reads **Moved to the background**. A batch
  line with several helpers waiting asks which, each by name, or **All**. Once moved, Stop on the turn leaves it
  running; stop it from its own card. With an older CLI the button never shows.

- **Ask a finished helper to do more** (with a DGC CLI that has it, 0.48). A finished helper's card in the agent map, and
  its report line in the chat once opened, have a box: type what it should do now and press Continue (or Enter). The
  same helper carries on in the background with its memory, in a fresh copy of your project, and reports back like
  any background helper. Its row keeps its place and says **Continued · 2 runs**; its transcript shows each run after
  a divider, "Continued 18:42 · asked by you", with what the run before reported and what it was asked. An older CLI
  shows no box.

- **The agent map shows what matters now; the rest is one click away.** In a long chat it used to list every helper
  the chat ever ran. It now opens on the agents working, the ones your latest turn that started any started (a short
  follow-up that starts none leaves them in view), and any older one whose changes were held back, its row saying
  **Held back**, each with the agents that started it. The subtitle counts them: "2 working · 3 this turn · 14
  earlier". The rest is one row, **Earlier in this chat · 14 agents**, that opens to them grouped under the prompt
  that started them, newest first; each opens its card as before, and the map remembers per chat whether Earlier is
  open. **Open in agent map** on an agent's report opens Earlier when that agent is in it. Which turn started an
  agent comes from what the chat already has (the step that started it, or the turn the CLI named), so it works with
  any DGC CLI; a chat whose agents carry neither lists every agent, as before.

- **Opened, a group of Pip reports lists them one under another.** Two or more reports fold into one line ("2 Pip
  reports · 2 clear"); opened, the second row was drawn on top of the first. Each is now its own row, with a line
  between them.

- **"Open here" says where the chat is open and what runs there** (with a DGC CLI that has it, 0.48). The read-only
  bar of a Work session another window holds now says "**Open in Cursor · ~/shop-api · idle 6 min.** 2 monitors and
  1 background helper run there. Open here moves them to this window." instead of "This session is open in another
  window.": "working now" while a turn runs there, "Kept running by DGC with no window open" when no window has it,
  and each thing that runs or waits there named only when there is one (monitors, background helpers, background
  commands, queued prompts, questions waiting for an answer). The editor's name comes from the window (VS Code,
  Cursor, Windsurf...), and the folder is shown with `~` for your home folder, never as a full path. It is asked
  again every 30 seconds while the bar shows. After Open here, the window it came from says the same about the new
  one, asked of the side bar's DGC. A ChatDGC chat's bar says it too ("writing a reply now"). With an older CLI, or
  when DGC can't tell, the bar says what it always did.

- **Undo never loses your work** (with a DGC CLI that has it, 0.48):
  - **Your edits after DGC's are merged.** Undo's question says what it does with each file you or another program
    changed after DGC wrote it: "a.py: your later edits are kept and DGC's are taken out", or, where your edits
    overlap DGC's, "a.py: your edits overlap DGC's; it is left as it is" (**Undo anyway** puts it back too). The line
    after it says how many it merged: "↩ Undone; DGC restored 2 files and merged 1 with your edits."
  - When files it can't merge stop an Undo (binary, over 1 MiB, a link, deleted, permissions only), DGC names them and
    asks: "These files changed after DGC wrote them, by you or another program: a.py, b.py. Undo anyway puts back the
    version from before this turn and loses those changes." **Keep my changes** is the default; **Undo anyway** goes
    ahead for exactly those files; **Undo the rest** leaves a file whose edits came to overlap DGC's as it is.
  - An Undo that stops for any other reason says why, in the same words as the chat: "Undo stopped: couldn't write
    ro/b.py (Permission denied). Nothing was changed, and the recovery point was kept."
  - **Your saves are yours.** DGC hears the files you save in the chat's folders (a new `user_saved` command, sent
    only to a CLI that offers it), so a file you save while one of DGC's commands runs, a long test run say, is never
    taken for the command's change: Undo leaves your edit as it is. The window's DGC passes your saves on to a
    terminal `dgc` working in the same folder, so its Undo leaves them too.
  - **Your uncommitted work comes back.** A model's `git checkout .`, `git reset --hard`, `git clean -fd`, `git stash`
    or `rm` over files you had not committed is undone, and Undo's question names those files. When a command moved
    Git itself, the question and the line after say "Your files are put back; Git's commits, branches, stashes and
    staging are left as they are." A file DGC could not copy first says why in its row's tooltip (over 5 MB, past
    500 files in one command, or the session's room for copies used up).
  - **Nothing is put back unseen.** Undo's question names the files it puts back because they changed while a
    command ran: "Also puts back 2 files changed while a command ran: rates.py, README.md." (five at most, then "and
    N more"). **Keep the ones I edited…** lists them to tick the ones you edited yourself meanwhile, in an editor DGC
    can't hear: those are left as they are.
  - The Edited card marks a file one of the turn's commands changed that Undo can't put back as **Changed by a
    command — Undo leaves it**, Undo's question leaves it out of its count, and the line after an Undo says how many:
    "↩ Undone; DGC restored 2 files. 1 file changed by a command was left as it is." A clean file a command changed or
    deleted is restored like any other and listed like any other.
  - With an older CLI, Undo works as before.

- **The Edited card and Undo, four more cases** (with a DGC CLI that has them, 0.48):
  - A helper that finished in the background while the chat was idle is counted in the changes bar, and its row on
    the card opens its real diff, also in a reopened chat.
  - **Undo on an older turn's card** says how many later turns it takes back too and how many files it really
    restores across all of them: "Undo this turn and the 2 turns after it? DGC restores 5 files and rewinds the
    conversation to just before this prompt." With an older CLI it gives an upper bound ("up to 6 files"), never
    fewer. The newest turn's question is unchanged.
  - A reopened card marks a file outside the project that Undo can no longer put back (DGC keeps its earlier version
    only while the session that changed it runs) with **Can't undo**, and Undo's question leaves it out of its count.
  - A card redraws in place when a helper lands in its turn's recovery point after the window was reloaded.

- **A background command's card folds with the rest of the work once DGC has answered.** A command DGC ran in the
  background (a Docker build, a test run) that finished while it worked drew a card with up to 40 lines of its output,
  and the card stayed open under the answer after everything else had folded into "Worked for …". It now folds with
  the work, one click away on that row, live and after a reload. A monitor's card folds the same way, and a turn a
  background command woke keeps its "Woke on background command" line.

- **A background helper's report, one line in the chat.** When a helper you sent to work in the background finishes,
  the Work chat used to say only "Woke on agent · Review billing.py", and the helper's report was on its page in the
  agent map. Now that note is a quiet line per finished helper, folded, with a › at its end. Click it (or press Enter
  or Space) and it opens to the helper's whole report, drawn as its page draws it: what became of its changes
  ("completed and integrated", "partly integrated", or "NOT integrated" with where its worktree is kept, in the
  chat's own colour when work was held back), what it said, the files it named, and **Open in agent map**, which opens
  the map at that helper's card. A reload, or a window reload that reopens the chat, draws the same lines with the
  same reports. Needs a DGC CLI that offers `agent_reports` (0.48); with an older one the note stays as it was.

- **The Edited card lists every file Undo puts back, with true line counts.** A file a helper changed without DGC's
  own edit tools (a worker that fixed `billing.py` with a shell command in its own copy of the project) was restored
  by Undo but missing from the card, so the card said "Edited 1 file" while Undo put back two. With a DGC CLI that
  counts the card itself (0.48), the card shows exactly the files the turn's recovery point restores, with the lines
  added and removed as the CLI counted them: New for a new file, Deleted for a deleted one, Changed for a binary or
  very large one, and nothing for a file edited and then put back as it was. Undo's question names the same number
  of files, finds the right recovery point for a turn DGC started itself (a helper's result, a resumed goal), and a
  click on a row a helper changed still opens its diff. When a background helper finishes later and lands in an
  earlier turn's recovery point, that turn's card is redrawn in place. A reopened chat shows the same card. With an
  older CLI the card counts the edits as before.

- **A message you send while DGC is working shows its time**, under its bubble like every other prompt: a steered
  message, and a queued one you steer in with Steer now. A reopened chat shows each one's own time too.

- **Settings → Models → Advanced: Wait for the first word, and Wait between words.** How long DGC waits on a model,
  in plain words. **Wait for the first word** is Auto (as long as a model on this computer or your network is working
  on your request, which DGC asks its server; 5 minutes for a cloud model), a number of minutes, or Never. **Wait
  between words** is minutes of quiet once a model has started answering. A local model that is still working is
  never cut off either way. Needs a DGC CLI that answers `model_wait_settings` (0.48); with an older one the two rows
  are off and say to update the CLI. Save sends them only when you changed them.

- **The main chat's Pip model changes ask in plain words.** The permission card for changing a Pip lists its new
  **Model** ("glm-5.3:cloud", or "Claude Code, on your own plan") and **Context window** ("64K tokens") instead of
  "model choice [object Object]", says the change starts no work and leaves what the Pip may do as it is, and the line
  above it names the Pip. Changing the model every Pip on Default uses asks as **Change the Pips default model**, and a
  new Pip's card from the chat shows the window it starts with.

- **A Pip's context window changed from the main chat shows on its page.** The main chat can now change a Pip's model
  and context window (with a CLI on Pips API 66). The Pip's prompt box kept the window it first read while the view was
  open, showed that, and sent it with the next message, which saved it back over the chat's change. It now shows the
  window DGC keeps for the Pip at its next read (at most 4 seconds while its chat is open), except while it is saving
  a choice of your own. No protocol change.

- **A running Pip is seen while it runs.**
  - **In its own chat:** from the moment a run starts, the Pip's chat has one post for it: its face at work, what it
    is doing now ("Reading billing.py", "Waiting for the model"), a clock, **Stop**, and how it started ("Started by
    you", "On schedule · 9:00 AM", "From a new commit", "Asked by DGC", "First run"). When the run ends, that same
    post becomes its report, in the same place. It covers Run now, a schedule, an event, a DGC chat's `run_pip_now`
    and a setup card's first run, for Project and Personal Pips; a Personal Pip's routine runs as one too, and its
    reply takes its place. A window reload while it runs draws it again. A run you stop posts nothing, and the chat
    says so.
  - **In a Work chat:** while a Pip that reports to this chat runs, a chip above the box says so: "Billing audit
    running · 0:42", or "2 Pips running". A click opens that Pip's chat on the Pips page, at the run (with two or
    more, a list to pick from). It goes when the run ends, and the report card arrives as before. Pips that report to
    other chats show nothing. Needs a DGC CLI that offers it; an older one shows no chip.
  - **In the agent map:** the row for a Pip run this chat started stays live: what the Pip is doing, its clock, and
    Stop on its card (before, it said "Working" with no time and had no Stop).

- **Settings, redesigned on every page, and in your VS Code theme.** Every page and the side list now follow the VS
  Code theme, light and high contrast included; Settings was always dark before. Each page is a short title and one
  line, then a few groups of rows. A row's hint is one line; the rest is behind a small **?** beside its name, and a
  page's longer introduction is behind the **?** after its first line. Advanced settings fold away (Models: Transport,
  Responses state, Recheck refused features; General: Tool profile; an MCP server: your own sign-in app and what it
  logs). There is one **Save all** at the foot of every settings page, which saves every page's changes and says which
  pages have them ("Unsaved changes on Models and Agents"). In a narrow tab the side list becomes a page picker with
  every page's name. Pages, in short:
  - General: Turns (Permission mode, Thinking, DGC Ultra, Token cap per turn, Context window), What you see.
  - Models: Connection (Host with its Presets beside it, API key, Model), Subscription (Run turns on; its model and
    effort only when one is on), Cache.
  - Agents: Sub-agents (Model, **Run at once**, which moved here from General's Parallel sub-agents, Context window,
    and Another host), Fallback, Pips. A blank box says what blank means ("Same as the main model", "None").
  - Security: Sandbox (Run commands in a sandbox; its network switch works only with the sandbox on) and Previews,
    in plain words.
  - Web search keeps the search; **Search the web** for ChatDGC moved to the ChatDGC page, beside its other replies'
    settings.
  - MCP servers: plain words ("A command on this computer", "A URL", "NAME=value is kept privately"); **Forget saved
    sign-in** and **Remove server** sit in a "Can't be undone" area and each asks first. The "Clear stored credentials"
    checkbox beside everyday fields is gone. The Plugins page no longer has an MCPs tab: MCP servers has one page.
  - Plugins: the install review and a plugin's page no longer show DGC's own test notes; a plugin's details hide what
    its package doesn't provide; directory cards drop the package jargon.
  - Memory, Voice, Running sessions and Token usage: one line under each title, the rest behind **?**.
- **Every Model box in Settings lists the models at its own host.** Models → Connection, and Agents → Sub-agents and
  Fallback: open the box (or press Down) for the models that card's host has, a local Ollama's `:cloud` models
  included, or keep typing any name: a host that can't list, or a model it doesn't list, still works. It lists again a
  moment after you change that card's Host URL, Transport or API key, before you save, and a provider preset lists the
  host it fills in. When it can't, it says why under the box ("Couldn't list the models at this host: it needs an API
  key (HTTP 401)."). A saved key is only ever sent to the host it was saved for: type another host and it is asked
  with no key, or with the key you type beside it. The Subscription model stays a text box. Needs a DGC CLI that
  offers it (0.48); with an older one the boxes stay as they were.
- **Settings → Agents: the sub-agents' context window.** The Sub-agents card has **Context size**: how many tokens
  each sub-agent holds before it compacts. Blank (or 0) reads **Same as the main model** and keeps the main model's
  window; otherwise 2,048 to 16,777,216 tokens, checked as the main Context size is. Save writes it, which it could
  not before. Needs DGC CLI 0.41.6 or later; with an older one the box says to update.
- **New Pip: a big face with a list beside it.** The grid of seven character tiles is gone. **New Pip** shows the
  character's face on the left and a dropdown beside it, and the face changes as soon as you pick. For a Project Pip
  the dropdown asks **What should it do?** and lists the jobs in plain words, with the character's name beside each:
  Map out the project (Scout), Answer a question about the code (Lens), Fix files you approve (Patch), Review the code
  for bugs (Rook), Run tests you approve (Pulse), Look for security problems (Lock), Draft documentation (Quill). For
  a Personal Pip it is **Character**, the names. Each row has its small face, and a kind your DGC can't make yet stays
  in the list, greyed, with the reason. It works from the keyboard and with a screen reader: the arrow keys, Home and
  End move, typing a job's or a name's first letters goes to it, Enter or Space picks, Esc closes the list, Tab moves
  on. The list opens downward inside the dialog, or upward when there is more room above. The Pip it makes is the
  same as before. A Personal Pip's **Edit** face page picks its face with the same list.
- **A Project Pip has the Personal Pips page.** A project's Pips are the same list as your Personal ones, with a
  search, **New Pip**, and a **…** beside it for the project's context and notifications; new Pips the DGC chat set up
  wait above it. A Project Pip opens in its chat under the same top bar: back, its face and name with what its last run
  found, **Run now** (the play button: an audit, a draft, or the commands it runs; **Running…** while it works, which
  opens the run in History) and a **…** menu with History, Settings, Schedule, Handoffs, Changes, Memory, Context and
  Notifications. A change waiting for you stays in its chat and above each section, and new Pips waiting for you stay
  under the top bar. **New Pip** is the character picker, where a Project Pip's character is its kind of work, then
  its job, branch or commit and model; it makes the same Pip the old form did. Describing the job to DGC, a common
  job and **Import a shared Pip…** are one click from there. Needs a DGC CLI with Pips API 51 or later; with an older
  one, and in the remote view, a Project Pip keeps the earlier page.
- **A Project Pip's chat is the same as a Personal Pip's.** It looks and answers the same way: the Pip at work with its
  face, its name, what it is doing and its clock; its reply written into short bubbles as it comes, instead of typing
  dots and a "Still writing" block; time marks between messages; your message on the accent colour; the buttons under a
  message when you point at it; the same box ("Ask Billing audit"), with a line above it when Pips aren't running. Its
  page keeps what only a Project Pip has: History, Settings, and its runs with Ask DGC to fix, now in the same chat.
  Which code it reads is under What this Pip can do. A remote view keeps the chat it had.
- **Ask DGC to fix, followed in the Pip's own chat.** Once DGC is fixing a run, its message in the Pip's chat says
  **DGC is fixing this**; when it is done, **Fixed · 3 files**, and a click opens the Work chat it ran in, at its card,
  where Review and Undo are. A fix that didn't finish says so and offers **Ask DGC to fix again**; one that was undone
  offers Ask DGC to fix again. It updates while you look and says the same after a reload. Needs a DGC CLI with Pips
  API 65; with an older one, the message says Asked DGC, as before.
- **A finished Pip fix is one line.** "Fixed · 6 files changed +314 −13", its time, and Review, Undo and Watch. Its
  files, tests and summary open under that line with a click, and stay open while the card updates.
- **No thick accent bar down a card's left edge.** Pip report cards, monitor events and artifact cards lost theirs;
  their border and their own words say what they are.

- **Pips your code keeps.** A Personal Pip that your own app's code keeps from a template says so at the top of its
  page: **From your code**, "Your app keeps Dunning from its template, dunning. What you change here stays as you set
  it." When the app's new code would let the Pip do more (use a new change tool, ask less, run a change without asking,
  a routine on the app's event), the same place shows one card, **Your code asks to let Dunning do more**, each thing
  in plain words, with **Accept** and **Not now**. Nothing of it applies until you accept it. Needs a DGC CLI with Pips
  API 64; with an older one, nothing changes.

- **A routine on your own app's event.** In a Personal Pip's Settings, Routines, choose **When my app sends an
  event**, pick your app, and type the event or pick one it sent lately: "When the shop app sends order.created". The
  Pip runs it once for each event, with what the app sent. The choice shows when you have an app registered through
  DGC's SDK. Needs a DGC CLI with Pips API 63; with an older one, nothing changes.

- **A change your own app decided settles its card.** Your app can now accept or reject a Pip's change on its own
  screen. When it does before you, the Allow card in the Pip's chat is replaced by one quiet line: **Shop app accepted
  create_dispatch**, decided in Shop app, it ran once (or declined it, and nothing ran). An Allow pressed a moment late
  says the app had already decided and runs nothing more. Needs a DGC CLI with Pips API 62; with an older one, nothing
  changes.

- **Your own apps in the Pips view.** An app your code connected with DGC's SDK shows on Pips settings → Apps like
  any connection: **Shop app**, with 2 read tools, 1 change tool and its address. An update to it that would let
  your Pips do more waits there, in a line, with **Accept**. A change a Pip proposes in it is the Allow card you know
  from plugins, in plain words: **Run create_dispatch in Shop app?**, with Allow, Always allow (never for a tool that
  moves money), Edit and Don't. The app's secret is never shown. Needs a DGC CLI with Pips API 61; with an older one,
  nothing changes.

- **One line above the box with a Pip fix.** A Pip fix's chip now counts like the checklist: beside this chat's changes,
  the changes fold into a chip too, so the space above the prompt box stays one line instead of a chip line over a
  full row. When the fix's chip goes, the changes get their full row back.

- **A ChatDGC reply keeps running through a window reload.** Reload the window, close it, or reconnect after a
  dropped Remote SSH connection while ChatDGC is writing a reply: the reply carries on, and its tab, when the window
  comes back, shows it finished or still streaming, with nothing lost or shown twice. Its queued messages are still
  there. With no window it saves by itself once the reply is done. Needs a DGC CLI with the same feature; with an
  older one, nothing changes.
- **Closing a ChatDGC tab mid-reply asks once**, as a session's tab does: keep the reply running in the background,
  or stop it (what it wrote is saved), with **Remember my choice**. The same setting, `dgc.closingAWorkingTab`.
- **Settings → Running sessions** lists a ChatDGC chat that a closed window left answering, as a ChatDGC chat, for
  how long, with **Open** and **Stop**. Open shows it in a ChatDGC tab here, still writing.
- **Open here for a ChatDGC chat.** A chat open in another VS Code window shows read-only, as it was last saved,
  under the same bar as a Work session open elsewhere: "This chat is open in another window", with **Open here**.
  Open here brings that chat to this window, and only that chat: the other window's Pips, Sessions and Settings stay
  where they are. If its reply is still being written, it carries on and streams here, every line once; a message
  you type meanwhile waits and goes when the reply finishes. The other window goes read-only with an Open here of
  its own, and a chat it closes is yours by itself. Needs a DGC CLI with the same feature; with an older one, a chat
  opens as before.
- **Read-only means read-only.** While a chat or a Work session is open in another window, nothing that would change
  it looks usable: Send, attach, Deep research, Study, the model and the mic in the box, and in the transcript a
  card's choices, Edit, Try again, Continue, follow-ups, ratings, an approval's buttons and a widget's Delete are all
  shown off (and said to be off to a screen reader). Copy, Read aloud, links and files stay usable, and everything
  comes back once it is this window's again.

- **A new Pip's card shows the Pip once.** When a Pip is created with a first run, the run used to appear as a second
  card inside the first, the Pip's face and name again. Its first run is now the card's own status line ("First run:
  working", then "First run: report ready").

- **Build and test tools: @azure/msal-node 7.1.1, undici 8.12.3, fast-uri 3.1.9** (GHSA-xcx6-jx8p-x3h5 and the
  undici and fast-uri advisories of 24 October). msal-node is pinned under the publishing tools (vsce, ovsx), undici
  comes with the test DOM (jsdom), fast-uri with the JSON-schema checker (ajv).

- **DOMPurify 3.4.17** for Mermaid's diagram rendering (GHSA-cg2g-xh64-v4q7, GHSA-mrv2-3pqr-j5jr,
  GHSA-c6gr-qvv4-5v3f).

- **A Pip for live data.** A Pulse's **Plan & schedule** now asks what it runs: tests or page checks on a copy of the
  code, or **read-only commands on live data**, one a line (up to six), with what they can reach one click away. DGC
  runs only those exact commands, read-only, and the Pip's model sums up what they print. Saving them is a reviewed
  change, and a command that writes is refused with the reason. A setup card from the chat shows "3 read-only
  commands" and "Changes nothing", and Details lists each command. **Run now** on its History runs it; a run's page
  shows the summary, then each command, how it ended and what it printed. The summary posts in the Pip's chat, and
  all-clear runs fold into one message ("✓ All clear 12 times since Monday"); one that needs you has its output and
  **Ask DGC to fix** under it. On the Work chat's report card it reads "needs you" with the summary, or "finished ·
  all clear". Needs DGC CLI with Pips API 60; an older CLI shows a Pulse as before.

- **A finished turn folds its work into "Worked for 43s".** Once a turn has its answer, the one-line updates
  between tool calls, the tool rows, thinking and finished sub-agents fold into the turn's **Worked for** row, which
  moves to the top of the turn, so a turn reads as your prompt, one line and the answer. Click the row (or press
  Enter) to see the work again in place, under it; it folds again once your next prompt has its answer. A detailed
  message (a diagnosis, a plan), a message you sent mid-turn, question and approval cards, notices, a Pip's report,
  a sub-agent still working and the answer with its **Edited N files** card stay on screen. A stopped or failed turn
  does not fold, and a reload, a reattached session or a resumed chat draws the same fold as the live turn.

- **Ask DGC to fix, in the background.** On a Pip report's card, **Ask DGC to fix** (or **Fix**) no longer sends a
  message: DGC fixes the report in the background, in a copy of the project, and you keep chatting. The card becomes
  the fix's status, on a line of its own under its two: "Getting the fix copy ready", "Fixing · Running npm test",
  with how long it has worked, **Watch** (the helper's own page) and **Stop**. A permission it needs (installing the
  project's dependencies in the copy, copying a `.env` a test needs) is asked on the card, and the agents pill says an
  agent needs you. When it ends: "Fixed · 2 files changed +12 −3", the files (each opens its diff), whether the tests
  ran in the fix copy, and **Review** and **Undo** (Undo asks first, and keeps a file you have changed since). A file
  you changed on the same lines while it worked is held back, and the card says so. Stopped or failed, it says that
  nothing in your project changed, with **Try again**.
  - A **Pip fixes** chip on the chip line above the message box (never a new row) shows only Pip fixes while one works
    or until you've seen how it ended; it turns amber when one needs you and lists them, each going to its card.
  - A card with a fix leaves a folded group of reports, so a running fix stays in sight. After a reload, or a window
    reload with the session kept running, the card draws the fix as it is. From a Pip's own chat, **Ask DGC to fix**
    starts the same fix in the chat the Pip reports to.
  - Needs a DGC CLI with the same feature; with an older one, Ask DGC to fix sends its one message as before.

- **The prompt rail in Work chats,** out of sight until you want it (bring the pointer to the transcript's right edge, or
  press Alt+↑/↓), then as ChatDGC has it: in a session of five prompts or more, a short tick for each
  prompt sits in the transcript's right margin, centred, and the one you're reading is bright.
  - **Hover it** (or Tab to it) for a card of every prompt with its time under day headings, the one you're reading
    tinted. Click one to go there: the view eases to it (at once for a reader who asked for less motion), it rests
    where a pinned prompt rests, and it's outlined for a moment.
  - **Keys:** Alt+↑ and Alt+↓ go to the prompt before or after, from anywhere in the chat, the message box included;
    in the card, ↑ ↓, Home, End and Enter, and Esc closes it.
  - **Long sessions** open on their latest messages and still list every prompt, the ones folded away by compaction
    too; going to an early one draws the messages before it first. After a window reload, a session picked up where
    it was running, or a resume, the rail is right again. Needs a DGC CLI with the same feature; with an older one,
    the rail lists the prompts on screen and its card offers to load the earlier messages.
  - It belongs to the chat's own transcript: it isn't shown over Pips, an agent's page or the Sessions list.

- **A pasted image's chip shows its file name,** cut to fit; its type, size and
  dimensions are on hover. A screenshot copied straight to the clipboard has no name of its own and still
  reads like "PNG · 1920×1080". The sent prompt's chip reads the same.

- **Edited files lists only files that were edited.** The card at the end of a turn listed a script's printed
  headers as files (+0 −0, with an Undo), and a `git diff` a command printed as if the turn had made those
  changes. It now lists what DGC's file tools, or a subscription engine's own edit tools, changed; other
  diffs are still drawn where they appear.

- **vLLM, SGLang and llama.cpp: the context meter shows the window the server was started with.** In the meter's
  details, Window size reads **Set by the server: 32K** with one line on how to change it there (restart vLLM with
  `--max-model-len`, SGLang with `--context-length`, `llama-server` with `-c`), instead of offering sizes that can't
  apply. A smaller window of your own still decides when DGC compacts, and the line says so. **Settings → General →
  Context size** says the same. Needs a DGC CLI with the same feature; with an older one, nothing changes.

- **A session keeps running through a window reload.** Reload the window, close it, or reconnect after a dropped
  Remote SSH connection: a session that was working carries on, and its tab picks it up where it is when the window
  comes back, with nothing lost or shown twice. With no window it saves and stops by itself, 2 minutes after its
  work finishes, after 1 hour waiting on your answer (the question and **Continue** are there when you reopen it),
  or after 12 hours at most. Needs a DGC CLI with the same feature; with an older one, nothing changes.
- **One window at a time, never taken by itself.** A session shown in another window opens read-only here with
  **Open here**; Open here moves it, the work never stops, and the other window shows it read-only with its own
  Open here.
- **Closing a working tab asks once:** keep the session running in the background, or stop it, with **Remember my
  choice** (`dgc.closingAWorkingTab`). Closing a tab with nothing running ends it, as before.
- **Settings → Running sessions** lists each session running with no window, what it is doing and for how long, with
  **Open** and **Stop**; the Sessions list marks it **Running, no window**.

- **A clock for the prompt cache, after the context meter (Work chat only).** A small
  clock and the whole minutes left (**4m**) while the provider keeps this conversation cached, changing once a
  minute; the clock alone in the error colour once the cache has gone, with why in its tooltip (idle too long,
  the conversation was compacted, or Ollama unloaded the model). It appears only for Anthropic and a local
  Ollama, and only after a reply used the cache; everywhere else there is no clock. Reopening a chat whose cache
  has gone adds one line: "Idle 2h 5m. The prompt cache has likely expired, so your next message will re-cache
  about 180k tokens." ChatDGC and Pips don't show it.

- **The context meter says when the model holds less than you chose.** Its menu and tooltip read, for example,
  **256k · this model's max** when the window in use is the model's own maximum, below the one you picked. With a
  DGC CLI that remembers the window per model, switching back to a model shows the window you chose for it.

- **Settings → Models: Cache lifetime and Keep the model loaded.** **Cache lifetime** (5 minutes or 1 hour) is how
  long Anthropic keeps the conversation cached between replies; 1 hour costs more per write and suits replies that
  are further apart. For a local Ollama, **Keep the model loaded** says how long Ollama keeps the model in memory
  after the last reply (5 minutes to 24 hours, until Ollama stops, or Ollama's own default), so the next reply
  starts at once. Both need a DGC CLI that has them; with an older one they are shown but can't be changed.

- **Lend a Personal Pip your own Chrome, once (Pips API 59).** When a Pip asks to borrow your signed-in Chrome, its
  chat shows **Let PIP use your Chrome?** with the sites, why and the time limit, and **Allow once** or **Not now**
  (both wait until its reply is done; there is no Always allow). If DGC can't reach your Chrome yet, the card says how
  to turn on remote debugging. While it's lent: **Using your Chrome · SITE** with **Stop**. When it's over, one line:
  **Gave your Chrome back** (and why, if you stopped it or the time ran out), or that it didn't use your Chrome because
  you chose Cancel when Chrome asked. The host refuses the four requests to an older CLI, which shows no card.

- **Settings → Web search keeps a key for each provider, and can remove one.** With a DGC CLI that keeps one key per
  provider, the key field shows the chosen provider's own: "Saved", or empty, never the key itself, so switching to
  Ollama shows Ollama's, not the Brave key you saved. **Remove** beside it clears that provider's key at once, and only
  that one. A key typed for one provider is cleared when you choose another, so it is never saved as another
  provider's. With an older CLI the field works as before.
- **Settings → Web search offers Ollama.** Pick **Ollama (sign-in or key)**: if Ollama on this computer is signed in,
  there is nothing to add; otherwise paste an ollama.com API key (ollama.com → Settings → API keys) in the key field,
  which saves it where Brave and Tavily keys go and never shows it back. It is offered only by a DGC CLI that has it;
  an older CLI would refuse the whole save.
- **You can see the question card move on, and Submit sends your answers.** When DGC asks several questions at once,
  a pick used to jump to the next question in 150 ms, too fast to notice. Now your pick stays marked for a moment,
  then the next question streams in a word at a time and its options appear one after another. For a moment after the
  card moves on, a second click in the same spot, or a held-down Enter or number key, can't answer the new question by
  accident. Answering the last question no longer sends: the card stays put, reads "all answered" and focuses
  **Submit**, so you can page back and check or change any answer first. A single question still sends on one click.
  With reduced motion on, the next question simply appears.
- **Settings: Web search and ChatDGC have their own icons.** Both fell back to the Plugins icon, so three rows of the side menu looked alike. Web search is a globe; ChatDGC is a chat bubble with its three slashes.
- **The Pip speaks: its runs read like a chat with it, not a log.** Each finished run is a message from the Pip in its
  own chat (its face, name and the time) in short first-person words: "I found 4 issues, 3 of them serious. The worst
  is in billing.py: the GST total skips cess on every invoice.", "1 of 2 checks failed: GET …/api/invoices → 200.",
  "I couldn't finish this run. I ran out of time. Nothing in your project was changed. I'll try again tomorrow at
  9:00 AM." The words are made from the run's report alone, so every number, file and title the Pip says is the
  report's; a few wordings per kind of run keep a week of them from reading the same. The detail is a small
  attachment under the message, one click away: **Report · 4 findings ›** opens the top findings and **Open full
  report**; beside it **Ask DGC to fix** (as before), **See what happened** and **Run again now** for a run that
  stopped, **Open run** for one that found nothing.
  - **All-clear runs fold into one message that updates itself.** Checks that passed (or audits that found nothing)
    one after another are ONE message, "Both checks passed again. Nothing for you to do.", with **✓ Passed 12 times
    since Monday ›**, which opens to each time it ran, by day. A new pass updates that message where it is; a failure
    or a run that found something breaks the fold and gets its own message, and a message from you starts a new one.
    It replaces the quiet "✓ 9:29 PM · Checks: all 2 checks passed" lines and the day-old "N earlier runs" fold.
  - **A Personal Pip's result and a routine's reply** are its own words, starting short with **Show all**; a routine's
    reply says which routine it was.
  - A Pulse's own command-plan runs no longer add a **Test results** card each under the chat: their messages say it.

- **Personal | Project tabs on the Pips page.** The dropdown that listed your Personal Pips and every project DGC
  knows is two tabs now, the same as the Sessions home's **Chat | Work**: the same look, and the arrow keys, Home and
  End move between them. **Project** is the folder open in this window and nothing else: another project's Pips are
  never listed there, and one opened from a link says "NAME is another project's Pip. Open that project's folder to
  see it." With no folder open, the Project tab says "Open a project folder to see its Pips." The tab you chose last
  is the one the page opens on, in each window. A remote view, and a CLI without Personal Pips, have one workspace
  and no tabs, as before.

- **How much it asks, on a Personal Pip's page (Pips API 58).** A picker with **Ask**, **Approve for me** and **Full
  access**, the chosen level's one plain line under it ("Opens new sites, searches, adds to carts and saves drafts by
  itself. Asks before it orders, pays, sends to someone new, posts, deletes or changes an account."), said once more
  as the notice when you choose one. Once its level lets something through, **What it did on its own** lists the
  newest five right under the picker (with "nobody at the keyboard" for a routine) and **Ask me again from now on**.
  A card under a reply says why its level still asks ("It looks like a payment, so it asks at every level."), and the
  safety floor's card reads **Let PIP run this in its Terminal?** with **Allow once**. The host refuses both requests
  to an older CLI, which shows no picker.

- **Memory that learns, on screen.** A Work session's chat shows what DGC kept from it, once, as a quiet
  **Remembered: … · Forget** line (the panel asks for it with `memory_watch`, only from a CLI that offers it).
  **/learn [what]** in Work and in a Personal Pip's chat shows the drafted skill with **Save**, **Edit** and
  **Cancel**, and nothing is written until Save; a Pip's /learn is never sent to the Pip as a message. Settings →
  Memory says each fact's kind, where it was learned and the day it stops being used, and **History** lists every
  change with who made it and when, with **Undo** (an older CLI shows no history, and Delete all still says it can't
  be undone). A Personal Pip's page shows its **Working notes**, with **Edit**, and its **Daily log**, by day (Pips
  API 57; the host refuses both to an older CLI).

- **Save a login so a Pip signs in by itself (Pips API 56).** When a Pip meets a sign-in page it has no login for,
  its chat shows **Save a login for SITE so PIP can sign in itself?** with **Save login…** and **Not now**. The form
  takes the username, the password and an optional authenticator key, sends them to DGC once and keeps nothing: not
  in the chat, its draft or the view's saved state. A Pip's page shows **Logins**: each login it may use, with **All
  Pips** and **Remove**, and the ones saved for your other Pips with **Let PIP use it**. The host refuses all four
  login requests to a CLI below API 56.
- **follow-redirects 1.16.1** for the Open VSX publishing tool (GHSA-q3jh-wrc6-jgq8, GHSA-8r9p-f939-6h3c: credential headers kept across a cross-origin redirect). It is a build tool, not part of the extension.
- **markdown-it 15.0.3.** A security fix in the Markdown parser (GHSA-r7fv-28h4-cvq7: unmatched closing quotes with smart quotes took quadratic time).
- **A Pip's computer has apps (Pips API 54).** Its dock adds an image editor, Documents and a PDF viewer when the
  computer has them; when it doesn't, the computer tab asks once, in one line saying what and how big, with
  **Download** and **Not now**. A Pip that can see uses the whole desktop, and you see its cursor there as before.
- **A detailed message mid-turn reads like an answer.** When the model stops to write out something you should read in
  full before it goes on, such as a diagnosis or its plan for a large change, that message now has the room an answer
  has above and below it and uses the full width, instead of sitting 4px under a tool line like a one-line update. It
  stays in the chat after the turn ends. A message counts as detailed when it has a heading, a list, code, a table or
  a quote, two or more paragraphs, or more than about 320 characters; a one-line update is unchanged. A mid-turn line's
  Copy is also there while the turn runs; the last render used to remove it until the turn ended.
- **Card numbers stay out of the chat.** A card number typed in a Pip's chat is not sent and not kept (not even as a
  draft or in undo): one line says to type it on the Pip's screen, with **Open its computer**. DGC's own chat warns
  once ("whatever you send here goes to the model"); Enter again sends it as it is. Bill, UHID, phone and account
  numbers are not mistaken for cards.
- **What its computer holds shows in the Pip's chat.** A new site to allow (Allow this site / Not now) and a held form
  or payment (what it pays, Review… / Reject) now wait under the Pip's reply, not only in its computer tab: a reply
  said "Starting with the hospital bill on its pay page" while the Allow it needed sat in a tab the user hadn't opened.
  A payment is never sent from the chat in one tap; Review… shows the page and every field first.
- **A held payment says what it pays.** On a Pip's computer tab, a waiting payment reads "Pay on <site>" with what the
  form sends (a bill number and an amount, an order's sizes); a hidden card field never shows. It said only "Send a
  form to <site>".
- **See where a Pip clicks.** With DGC CLI on Pips API 53, a Pip's computer tab shows its cursor (an arrow with its name) where it last clicked, dragged or scrolled, over its browser or on its full screen, while it works. "What it saw…" draws each step's cursor, and a drag's path, on its screenshot.
- **Seeing, on a Personal Pip's page.** Its model sees its screen and your photos, or it can't: then the row says how it sees (it asks you, a model that can see looks for it, or not at all), changes it in one choice, and offers Switch to the model that can see.
- **A payment never offers Always allow**, in the Pips view or the computer tab; it asks every time.

- **Even gaps around progress lines.** Each line the model writes between steps kept an empty row under it for its hover Copy button, so every tool line had 44px above it and 8px below. The Copy button now sits at the end of the line itself, and a line sits just above the work it introduces.
- **One line per stretch of work.** Everything the model does between two of its sentences is one line now, such as "Ran 6 commands · thought 13s ›", folded once it is done. Thinking no longer splits that line: a model that thinks before every command drew "Thought for 2s · raw" and "Ran 1 command" six times over (twelve rows); it is one line, and opened it lists the six steps. Each thought sits on the step it led to as a small "thought 2s" mark that opens the same thought text as before. A thought just before a sentence, with no step around it, stays its own row; one that ends a stretch is the line's last row and counts on the line. A hidden ("withheld") thought is a mark with nothing to open. A sentence, a summarized note, a delegation and an approval still stand on their own, and an approval is never folded away.
- **The step running now, under the line.** While a stretch works, one row under its line says what it is doing: "Running npm test 2.1s" with a spinner, "Thinking… 3s" between steps, or the last step done until the next one starts. It changes in place, steps aside when the line is opened (the steps show themselves) and goes when the stretch ends. A chat reopened mid-stretch draws it again.

- **Pip report cards are two lines.** Line one: the Pip, what it found ("5 findings · 2 high", "failed", "nothing found") and when; line two: the worst finding or why it failed, with Fix · Open · ✕. A clean run is one line. A click (or Enter) opens the whole card. Cards that arrive together sit 4px apart instead of a block apart, and two or more fold into one line ("3 Pip reports · 1 failed · 5 findings · 1 clear"). Two quiet cards went from 134px to about 56px. The Pip's face on a card is alive, as in Pips: it breathes, blinks and looks at the pointer (still under reduced motion).

- **Steer now, Steer all.** A queued message ("you · queued", from Alt+Enter or a Pip report's Ask DGC to fix) has Steer now: it goes into the running turn the way Enter-while-working does, and the model reads it at its next step instead of after the turn. Steer all, beside "N queued", sends every one. A turn that can't take it says so and the message stays queued.

- **"Show more" on a long prompt no longer sits on its text.** It has a strip of its own under the first three lines; over the faded last line, the words ran into it.

- **A Pip's status opens its latest run.** "Report ready", "Last run failed" and the like under a Pip's name read like a link and did nothing; they open that run on the Runs tab now, scrolled to its report.

- **Ask DGC to fix sends, once.** On a Pip report card it sends DGC one message naming the run (queued behind a turn that is running) and becomes "Asked DGC", also after the chat is reopened. Before, it only filled the box, and a second click pasted the prompt again. A draft in the box is left alone.
- **The chip line's colours are the rows' colours again.** Blocked tasks and a blocked goal show their icon and "N blocked" in the olive error colour, waiting monitors and a Pips alert in amber, with no dot and no outline. Error text in light themes is a darker olive, readable on white.

### Phone photos in a Pip's chat (needs DGC with Pips API 52)

- **Send a Pip real photos.** A photo can be up to 8 MB and a message up to 32 MB of photos, with no four-photo
  cap; files can be up to 16 (a document up to 16 MB, a text or code file up to 1 MB, 32 MB in all). The extension
  hands them to DGC through its spool, as the Work chat does, so a phone photo of a bill goes as it is. With an
  older DGC the old limit stays (4 images and 4 files, 2 MB in all).
- **iPhone photos (HEIC) just work**, in a Pip's chat and the Work chat: add or paste one and DGC turns it into a
  JPEG. Its chip shows its name until it is sent, since VS Code can't draw HEIC. A computer that can't convert one
  says what to install in one sentence, and nothing is sent.
- **The chat keeps your original.** Every photo a message brought shows as a thumbnail (drawn small, so a chat of
  phone photos stays light), and clicking one opens the original at full size in an editor tab ("Photo 1.jpg").
  The model is sent a large photo at 2,500 pixels, which keeps small print readable.

### A Pip's runs in its own chat (needs DGC with Pips API 51)

- **Each run is a message from the Pip in its chat**, where you can ask about it: its face and name, "Today's
  audit found 5 things, 2 of them high", the top three findings with severity and file:line, **Open full report**
  and **Ask DGC to fix**. A failed run says what stopped it in plain words, that nothing in your project was
  changed and when it runs again, with **See what happened** and **Run again now**. A clean run is one quiet line.
  A Personal Pip's scheduled result is its message, with **Open full result**. A reload draws the same.
- **Runs is now History** (Results, for a Personal Pip). Each row says what the run found ("5 findings · 2 high",
  "Nothing found", "Didn't finish · …") instead of "Report ready", and Open full report lands there at that run.
- **The status under a Pip's name says what its last run found** ("Today's audit: 5 findings") and goes to that
  post in the chat.
- **Ask DGC to fix, from the Pip's chat**, sends the Work chat card's prompt to the chat the Pip reports to, in its
  tab (a new chat when it reports to none), once; the button then reads "Asked DGC".
- Runs nobody replied to that are more than a day old fold into one line ("4 earlier runs"), so a week of nightly
  runs doesn't bury the chat; History keeps every one.

### Pips: scheduled Pips run with VS Code closed

- Creating a Pip with a schedule, a commit trigger or a routine, or giving one a schedule, turns **Keep Pips running**
  on when it is off and you haven't turned it off yourself, and the Pips view says so: "Your scheduled Pips now run
  even when VS Code is closed. Turn this off in the Pips view, under Controls (Keep Pips running)…". A setup card
  with a schedule says so before you accept it.

### Monitors after a reload

- **A reload no longer loses the chat's monitors.** When the chat comes back after a window reload or a lost
  connection, each monitor that was running starts again with the same command, folder and sandbox, and the chat
  says what was missed: "Monitor "ERP sync" restarted after DGC reopened this chat; nothing was watched between 10:02
  and 10:05." It is on the monitors row and in the agent map with Stop, as before.
- One the chat's permissions no longer allow (plan mode, or an approval it did not need before) reads "stopped when
  DGC restarted" with **Restart**; your press is the approval. The same lines come back when the chat is reopened
  later, without the button. Needs a CLI with `monitor_restart`.
- **Commands, sub-agents and Troupes after a restart.** A background command or sub-agent that was running reads
  "stopped by a restart" in the chat, with **Run again** (and **Resume** for a sub-agent); nothing runs again until you
  press it. The agent map lists such a command with Run again on its card, apart from what is running. A Troupe picks
  up where it stopped, once. Needs a CLI with `task_interrupted`.

### Pip reports in the chat

- **A finished Pip run appears in the chat it reports to,** as a card in the transcript where it arrived (after
  the turn that was running, which carries on), not as another row above the message box: the Pip's face and name,
  what it found or why it failed, its worst findings with file and line, and **Ask DGC to fix** (puts a prompt
  naming the run in the message box after your draft; nothing is sent), **Open report** (the Pips view at that run)
  and **Dismiss** (saved with the chat). A clean run is one quiet line. It is saved with the chat, so a closed chat
  shows it when you open it, and a reload draws the same card. A Pip's Runs page says where its reports go, or how
  to attach it to a chat.

### Pips: Excluded folders and a size check (needs DGC with Pips API 50)

- **Source, on a Pip's page (Advanced):** a list of **Excluded folders** (add one, remove one; `uploads/`,
  `docs/screenshots/` or `*.mp4`, written as in `.gitignore`), saved with the current source rules. A Pip on the
  older rules says so: one file over 4 MiB or more than 64 MiB of code fails its every run, and Save moves it to the
  rules that leave such files out and list them. Saving the list keeps the Pip's schedule; only switching to your
  current files still turns it off.
- **Check size** checks the choice before you save it: whether it fits a run, what each run leaves out, and the
  biggest folders when it doesn't.
- **A run's report lists what its copy left out** (skipped files and why, and what your ignore files and Excluded
  folders left out).

### Agent map

- **The agents pill opens the agent map**, and so does `/agents`. The pill counts the agents
  working now and stays after the turn once the chat has had one.
  - **The map:** the chat as the root and every agent it started, in columns by depth (stacked in a narrow side bar):
    its face (swirling while it works), what it was asked, and its time and tokens, ticking. Failed agents are red,
    finished ones grey.
  - **Background tasks below it:** commands running in the background, monitors, Troupes, Pip runs started from this
    chat and artifact previews, each with Stop (or Open).
  - **An agent's card:** state, type, model, background or foreground, who started it, time and tokens, what it is
    doing or its result, its prompt, its tool calls, **Stop agent** and **Open transcript**: the agent's whole
    conversation, live, in a large window.
  - **Going back:** ←, Esc, or a click on the empty space around the window each go back one level: transcript, card,
    map, closed.
  - **Stop agent** stops one sub-agent without ending the turn (with a CLI that says it can); the main agent is told
    and carries on. A command's card shows its output, updated every second.
- **The pill counts the background tasks too.** Two commands running in the background read "2 tasks" (it said
  "0 agents" while the map listed them), beside an agent "1 agent · 2 tasks". It counts the map's own list, so the
  two always agree, and changes as each task starts and ends. A chat with no agent shows it while a task runs.
  - **Its label says it in words:** "1 agent working and 2 background tasks running". The dot is blue while an agent
    needs you, green while anything runs.
  - **A narrow footer** keeps the dot and the number of things running ("3"). Where the footer is only short of
    room, the model name truncates instead of running under Queue.

### ChatDGC

- **Thinking is collapsed by default**, while the model thinks and once it has answered, in new replies and in chats
  you open again. Click "Thinking" (or press Enter on it) to read it; what you choose stays for that reply while it
  streams and after.
- **"Thinking" no longer flickers.** Each streamed part drew the whole reply again, taking the thinking box out of the
  page and putting it back, so the label lost the pointer's hover with every part and the working line's pulse
  restarted. Now what a part doesn't change stays where it is. While the model works, "Thinking" and lines like
  "Searching the web for…" show Work's status mark: DGC's three slashes lighting in turn beside words that hold still
  (still too for a reader who asked for less motion).
- **An open thinking box scrolls on its own**, with the wheel, a trackpad or the keys (Tab reaches it; the arrows,
  Page Up and Down, Home and End move it). It follows the model's words while it's at its end; scroll it back and it
  stays where you put it while the reply goes on, and the chat stops pulling it away as the answer streams below. At
  its end, the wheel goes on to scroll the chat. The reply finishing keeps your place in it.
- **Sources only at the end of a reply.** The source chips in the middle of a reply's words are gone, and so are their
  hover cards; a reply that used the web ends with its sources ("Sources · 4" and their icons), which open beside the
  chat as before. The "[1]" marks the model cites with are taken out of what you read, with the space before them, so
  "Paris [1]." reads "Paris.". They stay in code, in a reply with no sources, and where a number names none of its
  sources ("array[0]"). Copy, a deep research report (in the chat, its reader and its Copy) and chats you open again
  read the same way.
- **No Search switch in the prompt box.** ChatDGC already looks things up whenever an answer depends on it, so the box's
  Search (which only made it search first) is gone; Deep research and Study stay. Web search is on unless you turn it
  off, in one place: **Settings → Web search → Search in ChatDGC**.
- **Widgets in a chat, from its header.** While a chat has widgets, its header shows **Widgets N** (the mark and the
  count in a narrow editor), styled as Work's header buttons. It opens "Widgets in this chat": each widget's name,
  when it was made and the prompt that asked for it, with:
  - **Open**, beside the chat (its page fetched when its reply isn't on screen);
  - **→**, which scrolls to its card and outlines it, loading the chat's earlier messages first when needed;
  - **Delete**, asked in the row ("Delete it?"), then deleted as the Library does: its card stays, marked deleted.
  The list's footer opens the Library on its Widgets tab. Esc closes the list, Tab and Enter work it, and a long chat
  opened on its latest messages still lists every widget (with a CLI that sends a chat's outline). The side bar's
  Library button now says it holds widgets too.
- **The prompt rail**, a table of contents for the chat: in a chat of five prompts or more, a short tick for each prompt
  sits in the right margin, centred, and the one you're reading is bright.
  - **Hover it** (or Tab to it) for a card of every prompt with its time under day headings (Today, Yesterday, the
    weekday), the widget each reply made, and the one you're reading tinted. Click a prompt to go there: the view
    eases to it (at once for a reader who asked for less motion) and outlines it for a moment.
  - **Keys:** Alt+↑ and Alt+↓ go to the prompt before or after, from anywhere in the chat, the message box included;
    in the card, ↑ ↓, Home, End and Enter, and Esc closes it.
  - **Long chats:** the ticks close up to 4px apart, then show a window around where you are, faded at both ends;
    they're shorter at side-bar width.
  - **Chats opened on their latest messages** still list every prompt (with a CLI that sends a chat's outline), and
    going to an early one loads the messages before it first.
- **A chat's header opens on DGC's wordmark**, as a Work session's does: ChatDGC's mark (the chat bubble with the three
  slashes inside it), "DGC" and the blinking cursor. The slashes in the bubble breathe in turn as Work's do, and stand
  still for a reader who asked for less motion.
- **Each prompt and reply says when it was sent or written**, in DGC's chat, ChatDGC and Pips: the time today,
  Yesterday or the weekday this week, then the date; the whole date on hover. A reopened chat shows its times too, and
  how long each finished turn worked.
- **Answered questions stay in the chat**: "Questions · Answered · 2 questions", every
  question with every option and its description, your picks marked (a filled circle for one choice, ticked boxes for
  several, "Your words" for an answer you typed). It no longer folds away inside "Used 1 tool".
- **A working agent's face swirls**, everywhere it is drawn, chips included; still once it ends, and still for a reader
  who asked for less motion.
- **An agent running in parallel says what each step worked on** ("Read README.md"), on its page and in the map,
  where it read a bare "Read".
- **Dictation, in every box.** DGC's chat, ChatDGC and Pips each have a microphone beside Send. While you speak, the
  box's bottom row becomes the voice bar:
  - **The bar:** ✕ Cancel, a live waveform with the time, ■ Stop and ↑ Send. Stop puts what you said in the box at
    the caret; Send puts it in and sends it.
  - **The waveform is your microphone:** DGC Voice measures how loud it is about every 50 ms, and each bar is
    200 ms of that. If the line stays flat for three seconds, the bar says "Not hearing anything — check your
    microphone".
  - **One box records at a time.** Esc cancels, and the first press with no model opens **Settings → Voice**.
  - **Settings → Voice:** lists each model with its download size and licence. **Install** downloads it with a
    progress bar you can cancel, then **Use** picks it and **Remove** deletes it.
  - **DGC Voice:** a small extension that records on the computer you're at, even in a Remote SSH window. It uses
    the recorder the system already has: AVAudioRecorder on macOS, the Windows audio API, or `arecord`,
    `pw-record` or `parecord` on Linux.
  - **Silent recordings:** a recording that is digitally silent is reported as a microphone the system withheld
    (macOS records zeros without permission), never sent as speech.
- **Read aloud.** A speaker under every reply, in DGC's chat, ChatDGC and Pips. The reply's voice plays as each
  sentence is made, and the speaker shows Stop while it reads. One reply is read at a time.
- **Voice mode, in ChatDGC and Pips.** While the box is empty, voice mode sits where Send is. It
  listens with a live waveform, and when you stop talking it writes it down and sends it. It reads the reply
  aloud, then listens again.
  - **When your turn ends:** after about 1.2 seconds of quiet, measured against the room's own hum.
  - **Its buttons:** Done ends your turn early, Stop cuts the reply short, and ✕ (or Esc) ends voice mode.
  - **What it needs:** a dictation model and a voice; without them it opens Settings → Voice. Nothing records
    while it speaks.
- **Voice offered once:** the first time DGC starts with voice available and nothing installed, a notification
  offers to set it up.
- **Voice mode has nothing to look at**: a spoken reply makes no canvas, file, widget or question
  card. Typing again brings them back.
- **Send while it answers.** In ChatDGC a message sent while a reply is being written (or while
  it summarizes) waits above the box and goes by itself when the reply finishes, one a reply, in order. Edit or ✕
  on each; ↑ in an empty box takes back the last. Stop, or a reply that fails, sends none of them: they come back
  to the box.
- **Used [logo] Aave:** a reply that read from a plugin says which under it, with the plugin's logo, once it's
  finished, in ChatDGC and in a Pip's chat.
- **Several questions in one card.** When the model needs a few things to go on, ChatDGC asks up to four questions
  in one card, numbered, the first answer of each chosen until you change it, and one button in the model's words
  (**Build my plan**) sends them all.
- **A Pip's page shows what it keeps in your one memory** (Pips API 46), and Forget there forgets it everywhere.
- **Chat, above Work.** The side bar lists your chats above this project's sessions (now **Work**), with
  one search over both. **New chat** (or **DGC: New Chat (ChatDGC)**) opens a chat in an editor tab of
  its own. Replies stream as Markdown, with code, tables and links that open only when you click them.
  You pick the model and how much it thinks; **Thought** shows what it thought. **Stop** keeps what was
  written, and **Continue** carries on. **Temporary** chats are never saved. The **⋯** menu renames,
  pins, archives or deletes a chat. Chats come back in their tabs after a window reload. Needs the DGC
  CLI with this release; with an older CLI the home shows no Chat list.
- **Web search in ChatDGC**, with numbered citations that open their page and a **Sources** list under the
  reply. Choose **Web: auto, always or off** in the box.
- **Settings → Web search** picks the one search Work, ChatDGC and your Pips share: DuckDuckGo, Brave,
  Tavily or your own SearXNG. A saved key is never shown back.
- **Attach files, paste images and long text** in ChatDGC: the paperclip opens VS Code's file picker; a
  pasted image is scaled to fit; a paste over 5,000 characters becomes an attachment. Chips show what
  goes with the message and stay on it once sent. Only files you picked can be sent.
- **Thumbnails** for images you sent (click to enlarge).
- **Drag files onto a chat**, from VS Code's Explorer or your file manager.
- **Seen by:** when the chat's model can't see, another model looks at the image, and **Seen by** under your
  message shows which one and what it saw.
- **Edit** a message you sent, or **Try again** on a reply. The old version stays: **‹ 2 / 3 ›** steps
  between them.
- **⋯ → Export…** saves a chat as Markdown or JSON.
- **Settings → ChatDGC:** what ChatDGC should know about you, how it should respond, and its personality.
- **Search finds a chat by anything said in it**, and shows the words around what it found.
- **Keyboard shortcuts**:
  - new chat: Ctrl/⌘+Shift+O;
  - copy the last reply: Ctrl/⌘+Shift+C;
  - copy the last code block: Ctrl/⌘+Shift+;;
  - focus the box: Shift+Esc;
  - the list of shortcuts: Ctrl/⌘+/.
- **Sources.** A fact a reply took from the web carries a pill with the site's favicon
  and name; point at it for the page's title and what it says. **Sources** under the reply opens every page it
  cited, and the other results it found, in a panel beside the chat. A site's icon sits on a white disc, so
  a dark logo still shows on a dark theme.
- **Follow-ups.** Under the latest reply, a few next messages you might send; click one to send it.
  **Settings → ChatDGC → Suggest follow-ups** turns them off.
- **Branch in new chat.** The branch button under a reply opens a new chat with the conversation up to there,
  in a tab of its own, marked where it branched (with a link back). The original stays as it was.
- **Projects**: chats, files and instructions together. They sit above your chats in the
  side bar; drag a chat onto one, or use **Move to project…**. A project's page shows its instructions, files,
  memory setting and chats, and its box starts a chat in it. Every chat in it reads its instructions and files,
  and a project can keep its memory to itself.
- **Plugins in chat.** Every plugin you turned on is ChatDGC's too. A read runs at once; a change shows a card
  under the reply with what it would do: **Send it now** (edit its inputs first if you like), **Hand it to a
  Pip** (offered first for something recurring), or **Don't**. A plugin that can move money always asks, and
  what the chat read from your apps never goes to a web search or out in a change without its card.
- **The Library.** **Library** in the side bar shows every file you attached in ChatDGC, by kind, searchable by
  name. Open where a file is, start a new chat with it, save a copy, add it to a project, or delete it. The
  paperclip lists your newest files before Upload.
- **ChatDGC has its own mark:** DGC's three slashes in a speech bubble, on its chat tabs, its project pages, the
  Library and the New Chat (ChatDGC) and Ask ChatDGC buttons, so a ChatDGC tab is never taken for a DGC session.
- **What fills the window.** ChatDGC's meter details show it as a usage sheet: a bar a colour a part,
  each part's tokens and share, every tool listed with its own, the room kept for summarizing and the free space.
  The parts fold under **Details** at first, with the bar and what's free shown at a glance. Main DGC's and a Pip's
  context menus fold the same way, and what you open stays open as the meter updates.
- **A welcome for the time of day.** A new chat greets you under ChatDGC's mark with a line that fits the hour.
- **ChatDGC's box, as main DGC's.** No purple ring around it; Search, Deep research and Study are plain buttons;
  the context meter is main DGC's (its details laid out the same, with **Window size** from 8K to 1M); and one
  button by Send names the model and opens a menu of the models with a **dial** for thinking: click a mark, drag,
  or use the arrow keys.
- **Maths in replies.** Formulas show typeset (KaTeX, loaded the first time one appears), not as raw `$…$`;
  dollar amounts and code are left alone, and Copy keeps the formula as written.
- **Interactive answers.** A calculator, converter, timer or quiz to use right away: it opens in a tab beside the
  chat, locked down (no network, no access to your chats or VS Code), in the editor's colours. ChatDGC checks what it
  shows once it's open and fixes it if it's wrong; if its code still fails, it says so. It opens again as you left it,
  and a widget open when VS Code closed comes back. A card under the reply has **Open** and **Show code**, and the
  Library's **Widgets** tab lists them all, to open again or delete.
- **Data analysis and charts.** Attach a spreadsheet and ask about it: answers come from exact queries (open
  **Analyzed the data** to see them). Replies can draw bar, line, area, pie and scatter charts: hover for values,
  click the legend, **Data**, **Copy data** and **Save image**.
- **Canvas.** A longer piece you'll work on together (an essay, a plan, a program) opens in an editor beside the
  chat. Edit it yourself; ChatDGC reads your version and changes it with small edits you can undo. Select a part and
  choose **Ask ChatDGC About This**; the title bar has shortcuts, **Canvas Versions…** (compare or bring back) and
  **Download Canvas…** (Word, PDF, Markdown, or the code file).
- **A canvas document opens formatted**: a page with headings, lists, tables and maths drawn, and
  a toolbar (style, bold, italic, strikethrough, code, link, lists, quote, divider, **Ask ChatDGC** on a selection,
  shortcuts). Type Markdown shortcuts as you would (`# `, `- `, `> `). It saves itself when you pause, and what
  ChatDGC changes lights up as it lands. **Open Canvas as Markdown** shows the same file as text, and **Open Canvas
  Formatted** brings the page back; only the parts you changed are rewritten. Code canvases open in the code editor.
- **Tables, maths and checklists in the formatted canvas.** Type in a table's cells (Tab to the next, Enter to the
  one below), and add or delete rows and columns or align a column from the table's own tools. Click a formula to edit
  it with its result drawn as you type; `$…$` becomes one as you type it, `$$` starts an equation. Checklist items
  have a box to tick; **Checklist** makes one.
- **Writing blocks.** A drafted email, message, letter or post comes in its own box: **Copy** (just the text, no
  stars or hashes), **Open in mail app** (address, subject and text filled in), and **Edit** in place, which the
  chat then works from. A reply's **Copy** now copies it as it reads: formatted in a mail app or document, clean
  text elsewhere.
- **Study mode.** **Study** in the box makes the chat a tutor until you turn it off: it asks what you know,
  teaches a step at a time, has you try, and checks with quick quizzes you answer with a click.
- **Files ChatDGC makes.** Ask for a document, PDF, spreadsheet or slides and the reply comes with a card:
  the file's kind, size and pages, **Open** (in its own app; Markdown and CSV in an editor tab) and **Save a
  copy…**. "Making Budget…" shows while it's laid out. The Library marks these files, and once ChatDGC has made
  one, shows **Uploaded** and **Made by ChatDGC** filters. Needs the DGC CLI with this release.
- **Pictures from the web, where seeing helps.** Ask what a place, a dish, an animal or a style looks like and
  a strip of up to four pictures shows above the answer as it's written, each with the site it's from. Click
  one to see it larger, with its title and **Open page**; the arrow keys step through them. A rules, prices or
  code question gets none. The pictures are fetched by DGC and kept with the chat: the chat screen never asks
  an image site itself.
- **Web search is always on in ChatDGC**: a question about facts that could be wrong or out
  of date (rules, rates, prices, news, people) is looked up before it's answered, with sources. The box's
  **Web** picker is gone; **Search** makes it search first for one message, and **Settings → Web search** can
  turn it off.
- **Memory.** ChatDGC remembers what you tell it about yourself, says so under the reply
  (with **Forget**), and knows your projects from your Work sessions. The same memory reaches your Work
  sessions and Pips. **Settings → Memory** shows it all: edit, delete, add, keep a project out, delete all,
  or turn it off.
- **Chat and Work are tabs** in the side bar, so a long list of chats no longer pushes your sessions out of
  sight. The search covers both, and each tab shows what it found.
- **Deep research.** Press **Deep research** in the box: a plan first (it starts in 15
  seconds unless you edit it), then its searching and reading as it happens, with a box to add to it, then a
  report whose every citation was checked against its source. **Open report** shows it full screen with
  contents and sources, and **Export…** saves it. If it finishes out of sight, VS Code tells you.
- **Questions in an answer.** When what comes next depends on something only you know, a
  reply can put a question to you as a card right where it asks: pick an answer, or type your own, and
  **Continue** sends the follow-up the model wrote for it. The reply goes on below the card.
- **A context meter** in the box (amber at 70%, red at 85%), with **Compact now** and **Continue in a new chat**.
  Near the limit, older messages are summarized. You see when it happens, the summary sits behind an
  **Earlier messages summarized** divider, and you can read it (as formatted text) and edit it. When
  everything before your last exchange is already summarized, the meter's details say so.
- **Settings → ChatDGC → Window:** 8k, 32k, 128k, or the model's maximum.

### Questions

- The Questions card's free-text hint fits its field: beside Skip and Continue in a side bar it says
  "Something else…" instead of a sentence cut off mid-word, and an empty field stays one line.

### Sessions

- **Thousands of sessions, and a search.** The Sessions list has **Search sessions**: it finds a
  session by its name, its first message or anything said in it, and shows the words it found. The
  list shows 200 at a time with **Load more** (it stopped at 500 before), and lists quickly however
  many there are. Needs the DGC CLI with this release.
- DGC opens on your project's **Sessions**: the side bar lists this project's sessions, newest
  first, with when each was last used and how many messages it has. **Open in Editor**, a
  double-click or Enter opens a session in an editor tab of its own; **New
  session** opens a new one in a tab. The Pips stay in the side bar.
- Each tab is a full chat with its own DGC process. It is named by its session's name, else its
  first prompt. A session open in a tab is marked **Open in a tab**, and opening it again brings that
  tab forward. Tabs come back on their sessions after a window reload.
- **DGC: New Session** and **+** open a new session's tab; `/new` in a chat still starts afresh in
  place. **DGC: Resume** shows the Sessions list.
- Palette commands (Add Selection, Add File, model, mode, Restart Backend and the rest) act on the
  tab you last used, and the status bar shows that tab's model and mode. Add Selection and Add File
  read what is in front of you first, then open a new session's tab if none is open.
- Deleting a session from the list asks first, and waits until its tab is closed.
- Your Pips sit above your sessions: the ones that need you, each with its face, what is waiting
  and a count, or a quiet row of faces when nothing is. A click opens that Pip. The Pips bell no
  longer appears above a session's composer.
- Token usage → Pips shows which models the Pips used (By model), and each Pip's own models.

### Fixed

- **Session and ChatDGC tabs keep their logo after a reload.** After Reload Window in a Remote SSH window (Cursor's
  too), or after installing a new DGC version, these editor tabs came back blank. VS Code redraws a saved tab's icon
  before DGC revives the tab, and a tab behind another is revived only when you show it. The icon was a link to
  DGC's file, which could not be fetched until the remote connection was up, or pointed at the old version's
  folder. Now the tab carries the picture itself, so it shows from the first moment, in the light and dark themes.
  A tab saved by an older version gets the fix the first time you show it.
- **A partial count says it is a floor.** When DGC can't check every file, the bar above the prompt box reads
  "At least 12 files changed in this chat", and its tooltip says the real totals may be higher. It used to put
  "partial scan" beside numbers that read as totals, and the totals themselves were wrong ("+1 −82173"); that part
  is fixed in DGC itself.
- **Install DGC Voice installs it.** DGC Voice isn't on the Marketplace or Open VSX yet, so the button opened the
  Extensions view on a search for `@id:vibedgc.dgc-voice` that found nothing. DGC now carries DGC Voice inside its
  own package and installs it from there (from the Marketplace instead, once it's there and not older), on the
  computer you're at even in a Remote SSH window. It starts at once, with no reload, and the box that asked says
  it's ready. If it can't install, it says why and where the file is, with **Install from VSIX…**.
- **Cmd+Z and Ctrl+Z in the prompt box undo what you did, in the order you did it**. The box
  keeps its own history now; the browser's did not keep up with it, and in VS Code it was what the keys reached:
  - A paste, dictated words, a picked completion and a message put back are each one step. They were undone
    together with everything typed before them; typing pauses for half a second end a step too.
  - Undoing and redoing a picked skill or @file brings back what it stands for, not just the pill, and a pill
    removed with Backspace comes back with Cmd+Z.
  - Cmd+Shift+Z and Cmd+Y redo (Ctrl+Shift+Z and Ctrl+Y on Windows and Linux), and the keys no longer also reach
    VS Code's own Undo, which ran the browser's history a second time.
  - A paste in VS Code no longer turns the pills already in the box into nothing.
  - Copying a selection with pills copies their words: `$skill`, `@file`, `/command` and a link's address
    (Chromium's copy left them out). Pasted back into the box, they are pills again.
  - Cmd+B and Cmd+I no longer make words bold or italic in a box that sends plain text.
- **Undo works in ChatDGC's box and a Pip's box too.** Words dictated into ChatDGC's box, a sent message, a queued
  message given back and a long paste folded into a chip can be undone; a Pip's box no longer forgets its undo
  history each time the page redraws around it (whenever a reply streams in).
- **Dictation over Remote SSH explains itself.** In Cursor or VS Code connected to another machine, the microphone
  said "Dictation records on the computer you're at" and nothing else. It now says DGC Voice must be installed in
  that editor on this computer while DGC runs on the remote host, and offers to install it.
- **A link to a file with its line is a link.** A Markdown link to `README.md:1` in a reply showed as raw text: a bare file
  name followed by a colon looked like a web address's scheme. The line comes off first now, so it opens README.md
  at line 1; `javascript:`, `command:` and the like are still refused, digits or not.
- **A Pip's plugin action shows its Allow card again.** Since every plugin turned on became every Pip's, what a
  Pip wanted to do in a plugin showed only as an "App action for you to check" row: the chat no longer knew
  which plugin the action's server belonged to. It finds it by the server now, with Allow, Always allow
  (never for a plugin that can move money), Edit and Don't.
- The Pips header no longer breaks when the runner reports an error: the error has its own row,
  and "Pips", "Start runner" and "Controls" keep their words on one line.
- A Pip's computer sets its desktop up itself the first time you open it: DGC downloads the desktop
  and Google Chrome into its own folder, with no password and nothing installed on your system, and
  the tab shows the progress, then the screen.
- A Pip's computer tab shows the Pip's face again (it showed a broken-image picture), keeps what
  you type in its browser's address bar while the screen refreshes, opens on an empty desktop with
  DGC's own wallpaper, and its Terminal says plainly that it is offline on purpose.
- A session's editor tab shows the DGC mark in white on dark themes (it was black).
- An image you send shows in your prompt as the same small chip it was in the composer (a tile
  beside its type and size; click to open it), not as a large picture. A prompt with an image
  now stays pinned at the top while you read its answer, like any other prompt: the large picture
  had made it too tall to pin.
- While background sub-agents work, the main model's long thought no longer streams as dozens
  of "Thought · raw" rows: a sub-agent's hidden steps and thoughts no longer close it, and a thought
  still streaming always continues in its own row.

### Chat

- **What's running sits on one line above the prompt box.** A goal, a troupe, monitors, the checklist and this
  chat's changes each took a full row there: five rows, 204px of a 460×820 side bar. With two or more showing, each
  is now a chip on one line (36px): "◎ 1:12:00", "Troupe 5/8", "2 monitors", "Tasks 4/7", "6 files +214 −37". Click
  a chip and its usual row opens just above the box, over the end of the chat, with every button it had: Stop,
  Pause, Edit, Review, Clear, the troupe's stages and the checklist (already open). Esc, a click elsewhere, × or the
  chip again closes it.
  - **Anything that needs you turns its chip amber and says why:** a blocked task ("1 blocked"), monitor events
    waiting for your next message ("3 waiting"), a blocked goal, a failed troupe, a Pips alert. A screen reader hears
    it in the chip's label.
  - **One kind alone keeps its full row**, as before.
  - **From the keyboard** the chips are one Tab stop: ←/→, Home and End move along them, Enter or Space opens one,
    and the focus goes into it and back to the chip when it closes.
  - **A troupe's popover** also opens its journal (the plan, every agent's result, the report) and shows the troupe
    in the agent map; the monitors' popover shows them there too.
  - **A narrow panel** drops the words first, then the line counts, then a chip's number when it needs you (the
    reason stays), and only then wraps onto a second line.
  - The invisible-characters notice keeps its own row: it is about the message you're typing. "2 queued" and
    **Workspace changes** move onto the chip line instead of taking rows of their own, and the Pips digest is a chip
    too.
- **What fills the window.** The context menu shows the session's window part by part, as ChatDGC's does: the
  messages and tool results, the system prompt, each tool (MCP tools by server), memory by file, skills and
  plugins, the room kept for summarizing, the free space, and the MCP tools held back until a search finds them.
- The model menu's note is three lines at most, with **Show more** to read the rest in place: Ollama's
  note about thinking levels took over the menu.

### Plugins

- **What DGC may do on GitHub.** Above Sign in with GitHub, a checklist: code, issues and pull requests, your
  organisations, and your profile and email are always on (ticked, not untickable); Notifications, Gists, Projects,
  Packages — read and Packages — write are off until you turn them on, each with a line on what it lets DGC do and the
  GitHub scope it asks for. Your choice is saved at once. Signed in, the page says what with ("Signed in with: code,
  issues, pull requests, organisations, profile, notifications"); after a change it says GitHub asks you to approve
  it and offers **Sign in again**. A permission a GitHub tool asked for is marked "A tool asked for this". Needs a DGC
  CLI with `plugin_sign_in_scopes`.
- Hosted plugins no longer need Node.js: the CLI connects to them itself and keeps their sign-ins in your system
  keychain. The MCP server form's transport now reads **Remote (Streamable HTTP or SSE)**.
- **A key field on the plugin's own page.** GitHub (personal access token), Brevo (MCP server API key) and Arize AX
  (API key) show a masked field under the plugin's name, with a link to where the key is made and the permissions it
  needs. Save hands it to DGC, which keeps it in your system keychain; the page then reads **Saved**, never the key,
  with **Remove** beside it, and Connect appears. Anything missing is said beside the field, as is a key the service
  refuses. The field comes with a CLI that offers `plugin_keys`.
- **Sign in with GitHub** appears on GitHub's page once DGC has its GitHub app: the editor shows the code, copies it
  and opens GitHub's device page, and the page shows the code again with Copy until you finish.
- **Asana and Docusign** in Apps, with a guided setup for the app you create for DGC in your own account: the steps,
  the redirect URL to register with a Copy button, and fields for its ID and secret (kept in secret storage). For
  Docusign, choose a developer or a production account.
- **Zoom** in Apps, with the same guided setup: build a General app, turn on Zoom's public client, register
  `http://127.0.0.1:3336/oauth/callback` (with Copy), add the listed scopes, and paste the public client ID. Zoom's
  public client has no secret, so the form has no secret field and nothing goes to secret storage.
- **Cancel on "Finish connecting … in your browser" works.** Once the browser had opened, Cancel cleared the banner
  but never reached DGC: the editor's connection to DGC refused a second answer to the same sign-in. DGC went on
  waiting for the service for up to two minutes, and the next Connect was refused as "unavailable while a turn is
  running". One Cancel after the browser opens now goes through; nothing else is answered twice.
- **Save and connect** on an MCP server that needs a sign-in now says "Finish connecting … in your browser" under
  the form, with Open browser and Cancel. Nothing on the page said a browser was waiting before.
- Typing in the plugin search boxes keeps every letter in order. Each key rebuilt the list and put
  the caret back at the start, so "Granola" typed key by key came out as "alonar".

### DGC on Windows

- **DGC in VS Code or Cursor on Windows, with nothing else to install.** DGC is a Linux and macOS program, so on
  Windows the extension runs it inside WSL, in a distro of its own named `DGC`, and translates every path that
  crosses: your `C:\work\proj` is `/mnt/c/work/proj` to DGC, and files DGC keeps for itself open from
  `\\wsl.localhost\DGC\...`. Your own WSL distros are never touched.
- **It sets itself up, one dialog at a time.** WSL off: "Turn on WSL for DGC?" (Windows asks for administrator
  permission, then a restart). No distro yet: "Set up DGC on Windows?" downloads Ubuntu 24.04 straight from its
  site, prepares it (DGC's user, Python's venv, bubblewrap for Pip computers) and installs DGC in it, with each step
  in a progress notification and the full output in the DGC Backend log. A step that fails says which.
- **The CLI update, `DGC: Notes` and the export terminal** run the DGC in that distro too.
- Settings: `dgc.windows.wslDistro` (the distro's name) and `dgc.windows.useWsl` (off, with `dgc.command`, runs a
  DGC you installed on Windows yourself).

### Troupes

- **A troupe is a row above the prompt box**, like the checklist and the goal, never a card in the chat. One line:
  its mark (four tiles in the sub-agents' colours, which light up in turn while it works), its title, the stage it
  is on ("Verify 2/6") with a small progress bar, and Stop. The chevron opens every stage with its progress bar
  ("Review 4 of 4 · 2 kept") and, when it ends, where its results are.
  - **When it ends**, the row says how ("Done · 5 kept", "Stopped") and stays until you dismiss it (✕) or send your
    next message. The turn its results start doesn't count as yours.
  - **Several at once:** the row leads with the newest one still working ("2 troupes"); open, each has its own Stop.
  - **A reconnect** brings back the ones still running, and a new or switched chat starts without any.
- **Its approval card** (outside auto mode) says what it will do: the plan in words, the goal and the items.
- **A troupe on a schedule:** "Schedule a troupe?" says when it runs, what it works through each time and which Pip
  reports. In the Pip's Settings, Routines, the routine shows "Troupe · Review → Verify · <project>"; its name and
  time can be changed, and what it does is kept as approved (ask in a chat for a new one).

### Settings

- **Settings and a Pip's Computer tab fit a narrow editor group** (about 230–270px): rows keep their words beside a
  control that wraps underneath, the usage figures stack, and the Computer title no longer runs under its button.
- **Token cap per turn** (Settings → General): what one turn may spend, sub-agents included; 0 means no cap. An older
  CLI shows it but can't save it.

### Pips

- **Dismiss a Pip's news on the side bar's home.** A row that is news (failed runs, new findings) has a ✕ beside its
  name, shown on hover or focus and always reached with Tab; it says what it dismisses ("Dismiss: GST watchdog — 1 run
  failed"). The Pip's news is marked seen, here, in the chat's Pips bar and in the digest, and the Pip comes back only
  when something new happens, such as another failed run. **Dismiss all** in the Pips heading does every news row at
  once. A row that waits for your answer has no ✕: it needs the answer. With the last row gone, your Pips sit in the
  quiet row of faces again. Needs the DGC CLI with this release (Pips API 48).
- **The home shows the 3 Pips that most need you, however many you have:** what waits for your answer first, then
  alerts, then failed runs, then new findings, then one line, "34 more need you · Show all", which opens the Pips view
  at Needs attention, open in full, with your Pips listed under it. 100 Pips with 37 needing you took 1,600px of the
  side bar and put Chat and Work two screens down; it is 204px now. A Pip with both failed runs and new findings says
  both ("1 run failed · 2 new findings"). The home also read only your first 50 Pips: one past those that needed you
  had no row.
- **A Pip opened from a chat opens, in its own project.** Clicking the name of a Pip the chat ran (its run line, or
  the agent map) opened the Pips view on your Personal Pips, showed only Core and said "This Pip is not available in
  the selected workspace. Refresh the dashboard." The Pips view now switches to the Pip's project and opens it at the
  run; a Pip that was deleted says "That Pip isn’t on this computer. It may have been deleted."
- **Which Core is which.** "Meet Core" says Core is also the character of DGC's main chat and that your Primary Pip
  uses it, and the Primary Pip's page and row say "Your Primary Pip, in the main chat's character" (they said
  "Personal helper"). A user had to ask what the Pip named Core was.
- **Pips settings stay readable in the side bar.** "How many Pips you can have" broke one letter per line; every
  settings row now keeps its words in a readable column, with the control underneath when the side bar is narrow.
- **A reply's details open into view** at the bottom of a conversation, where they used to open out of sight.
- **A Pip's context and thinking, in its message box, are the Pip's own:** "For this Pip: its replies and the work it
  does on its own", saved the moment you change them (with a DGC from before, still the next reply only). A run's
  details say **None** for the time, tool-call and step limits a run that keeps going doesn't have.
- **Patch helpers work until the run ends:** the Helpers section of a Patch handoff no longer promises 12 model
  requests, 64 tool calls and 5 minutes; helpers share the run's lifetime, and stopping the run stops them. A run saved
  under the old limits still opens with its receipts.

- **No daily limit in a Pip's Job tab:** Usage shows what it spent today and over 30 days, with its chart, and says
  Pips have no daily limit. The setup card no longer mentions a 200,000-token limit.

- **On Windows outside WSL, the Pips view says where Pips run:** "On Windows, Pips run in WSL", with how to get there.

- **What fills a Pip's window.** A Personal Pip's context menu shows it part by part: its instructions, each
  tool, its job, what it remembers, its skills, apps and references, as its last reply sent them, then its
  conversation brief and the messages its next reply sends.
- **Needs attention.** The Pips home lists, above Your Pips, every card your Personal Pips are waiting
  on you for: an email to Send, an event to add, a plugin action, a Connect card, a submit its computer
  holds, a robot check, a routine it suggested, a new Pip to create. Newest first, six until you choose
  Show all; each row opens that Pip at the card (the chat scrolls to it and it flashes; a held submit
  opens its computer). Each Pip's row counts what waits for you there, and the Sessions home only says
  "All quiet" when nothing does.
- **Change a draft right on its card.** Edit on an email's Allow card turns To, Subject and Message
  into fields; Send sends what the card shows ("Sent with your changes."). A calendar event a Pip
  drafted is now an Allow card too ("Add this event?", its time in its own zone), with Edit for the
  title, times, time zone, guests (who are invited) and description. A plugin action's Edit gives each
  input its own field (JSON for a list or an object). A field that won't read says so on the card and
  nothing is sent; Undo changes puts the card back.
- **What it remembers.** A Personal Pip's page lists what it remembers about you, notes it kept from
  your chat and ones you add there, each with Forget (Forget all asks first). Under a reply that kept
  one, the chat says "Remembered: …" with Forget. The Memory tab and its claims form are gone for
  Personal Pips.
- **Careful mode.** A Pip with a computer has a Careful mode switch on its page (on) and the sites it may
  visit, each with Remove. A new site waits as "Let Ava visit amazon.in?" with Allow this site; something
  it read from your apps waits as "Let Ava put this on …?" with Allow once. Neither has Always allow.
- **Pips settings → Plugins** shows which Pips use each plugin, with Remove for one, a count past 50,
  and the plugins added that no Pip uses.
- **Your own OAuth app for a remote MCP server.** Settings → MCP servers → a remote server has **Your own
  OAuth app**: its Client ID, Client secret and a fixed Callback port, for a service that doesn't let DGC
  register itself (Asana, Zoom, Docusign, or a Google app of your own). The form shows the redirect URL
  to add at the service (`http://localhost:<port>/oauth/callback`). The secret is kept in the editor's
  secret storage and handed to the sign-in bridge in an owner-only file, never on its command line;
  a blank secret keeps the saved one for the same client, and removing the server deletes the file.
- The 41 vendor plugins and Context7 show their own logos in Settings → Plugins (bundled; sources in
  `media/plugin-logos/SOURCES.md`); Google Workspace shows Google's mark.
- A search that finds no Pip says it looked in names, instructions and chats. Search snippets in
  Sessions and Pips start and end on whole words. A Pip says a card is below its reply, where it is.
- **As many Pips as you want.** Pips settings has **How many Pips you can have**: 100 unless you
  choose another number, up to 100,000; archived Pips don't count. The Pips home shows your most
  recent hundred (Core first) with **Load more** and a **Search your Pips** box over names and
  titles, and says how many there are ("Showing 100 of 5,000"). The search also finds a Pip by its
  instructions and by what was said in its chat, and shows the words around the match ("In its chat: …"). A Pip opened from elsewhere (the
  Sessions home, a notification) opens even when it is not in the pages read so far, and stays
  open as the list refreshes. A search that finds nothing no longer shows "Meet Core".
- **A Pip's prompt box works like DGC's.** The model chip names the model and its thinking level
  ("deepseek-v4.1-flash:cloud Off", not "Same as DGC off"). Its menu is DGC's: the model row, the
  thinking slider and a short note with **Show more**; the model list opens from the model row, and
  a Personal Pip switches model at once (a project Pip's change is still reviewed). The context chip
  shows how full the window is ("22%"), and its menu has DGC's meter: used and free tokens, recent
  messages and those in the chat's brief, and the window size. Clicking elsewhere closes either menu.
- **A Pip's reply shows what it is doing, as DGC's chat does.** While it answers, its row says what it
  is doing (loading the model, thinking, the tool it uses, writing) with the clock and tokens so
  far, "(12s · ↓ 340 tok)"; the reply reads as it is written (its stream is read every 400 ms, not at
  the chat's 4 s refresh) and shows the moment it is saved. Under each reply, what it took: "8.4s ·
  1.5k tokens" (in, out and model requests on hover).
- What you send is in the chat at once, and the box clears: it no longer sits in the box until the
  reply is queued. A choice you tap under a Pip's reply goes straight into the chat the same way.
- A Pip's face and name at the top of its chat have no outline around them: the face's movement touched it.
- **Plugins in Pips: each Pip asks first.** When a Pip needs one of the plugins you added to DGC,
  its chat shows "Let Ava use Airtable?" with **Allow** and **Not now**; no second sign-in. What it
  would then do in a plugin is an Allow card showing the tool and its inputs, with **Allow**,
  **Always allow** and **Don’t**. A plugin that can move money (1inch, Aave, Airwallex) has no
  Always allow: it asks every time. After you allow an action the chat reloads and the Pip carries
  on with what the plugin answered. Its page lists the plugins it may use, each with **Take back**.
  Needs the DGC CLI with Pips API 44.
- **A Personal Pip's page.** Its Settings are one clean page: its face, name and
  an optional title at the top, then **Info**, **Links**, **Media** and **Files**. Info has its
  **Instructions** (a full page to edit them), its **Routines**, a **Notifications** switch and
  **Share as template**. Links, Media and Files list what was shared in its chat (and its
  computer's Files). **Edit** under its face picks one of the eight Pip faces and a colour, with
  **Reset to default**; the face shows everywhere the Pip does. Share, **Copy ID**, **Pause** and
  **Archive** sit in the top bar. Model, usage and schedule forms are gone from the page: the model
  is chosen by the message box, and apps are in Pips settings. An **Always allow** you gave is listed
  on Info, with **Stop allowing**, only when there is one.
- **Routines.** **+ Add routine** takes a name, what to do, and when: every day, weekdays, every
  week, every few hours, once, when an email matching a Gmail search arrives, or before calendar
  events. Each routine has an on/off switch; tap one to edit or delete it. When a Pip suggests a
  routine in its chat, the card under its reply says what and when, with **Add routine** and
  **Not now**.
- **Pips settings** (the gear on Your Pips): **Computer** has **Update computer** (check now),
  **Reset** for each Pip's computer (asks first; its Files stay) and **Disk space**; **Apps** lists
  every account your Pips use and which Pips use it, with **Remove**, and the skills they use.
- When another of your Pips already uses an account, a Pip's app card asks **Let Ava use your
  Gmail?** with **Allow**, instead of a new sign-in.

- **Plain words across Pips.** The runner bar says "Pips running", "Pips not running" or "Pips
  stopped", with **Start Pips**, **Resume Pips…** and **Turn off Pips…**; a Personal Pip's work is
  "Working", "Done" or "Waiting to start", never "Auditing source" or "Report ready". The shield in the
  chat box opens **What <Pip> can do** (with a computer: its browser, online Terminal and files, and
  the apps you connected; anything it would send, submit or change waits for your Allow), replacing
  "Read-only Pip chat" with "no browser tools". The chat's hints, memory, live reply ("Still
  writing…"), model menu ("Same as DGC"), email and calendar dialogs (**Send this email?**, From the
  account's name, "Sent. Gmail accepted it"), change dialogs (**Change <Pip>?**, **Accept** / **Turn
  down**, app reads in words instead of JSON), Settings, results, notifications and the setup cards
  ("New Pip") follow, along with the turn-on screen (**Meet your Pips**, **Turn on Pips**) and the
  shared errors.
- No longer true, and gone: "It cannot also read your connected apps" and "You sign in yourself with
  Open browser" in **Give a computer** (it lists the browser, the online Terminal, connected apps,
  signing in with **Open its computer**, and that anything it would submit, send, pay or change waits
  for your OK); "the Job tab" (now Settings); "Connect an app once in DGC Settings" (Settings shows
  **Reads before each task** only for a Pip that has them; apps connect from the chat); the Terminal's
  old "Online like…" note; "A completed Pip run never performs one automatically".
- **Plain words for project Pips too.** Scout, Lens, Rook, Lock, Quill, Patch and Pulse no longer
  say runner, revision, proposal, receipt, artifact, invocation, digest or "Pips API 22". An audit is
  **Compared with the last audit** ("Found again", "Not found again", and that a finding not found
  again isn't fixed); Patch and Pulse results list **Test commands (1 of 1 ran)** as command lines
  rather than JSON, with how each ended ("Stopped: took too long", not "timed out"); a project
  Pip's change review is **Change <Pip>?** with **Accept** / **Turn down**, as a Personal Pip's is;
  handoffs, schedules, path triggers, Memory, claims, Context, notifications and check-command
  results say what they are, and who asked ("by you in the editor", not `editor-user`). Run IDs and
  hashes sit under **Technical details**, with the exact saved records. A DGC too old for something
  says what to update ("Update DGC to watch paths."), not "Update the computer to Pips API 22".
- No longer true, and gone: "Restore from Job" and "in Job" (now Settings), "update the lab", a
  Pip computer's "Its own browser and files" in a change review (it has a Terminal too), and a
  Personal Pip's finished task reading "Report ready" in the main chat (it is "Done").
- A Personal Pip has no **Run now**: you chat with it, or it works on its schedule.
  Its Results say what it made on its schedule, or how to give it one in its chat.
- **You can message Core.** Core's chat never sent: the choices and the send button stayed grey and
  Enter did nothing, because DGC's type list marks Core "not available" as a background Pip and the
  chat required an available type. Core's hello worked (DGC sends it), so it went unnoticed.
- A screen reader names a Pip's replies by the Pip's name, not its character's ("Shopper", not "Lens").
- A failed message says why on the line under it, for example "Failed · It stopped after 12 steps
  without finishing. Say “continue” and it carries on." (with a DGC that sends it), else "Failed · No
  reply".
- Pressing Enter while a Pip is answering keeps your message in the box and says "<Pip> is still
  answering. Send this when it is done." (it did nothing before).
- **A Pip computer's Terminal is online**: public websites only, never this computer or
  your network. Under each command it lists the sites reached and anything DGC blocked.
- **"Needs you" when a site checks for robots.** A Pip stops at a robot check; its chat shows
  **<Pip> needs you** with **Open its computer** and **I've done it**, and it carries on after.
- **Allow cards.** An email a Pip wrote shows in its chat as **Send this email?** with who it is from,
  to, subject and the text, and **Send**, **Always allow**, **Edit** and **Don't send**.
  Send uses the Gmail account connected to that Pip and sends exactly that draft, once;
  Always allow also lets it send from that account without asking (take it back in its Settings).
  Without a connected Gmail the card offers **Choose account…**, the full review as before.
- **A Pip's choices.** A Pip can end its message with 2 to 4 choices, shown as buttons under it (A, B,
  …); a tap answers it. A new Pip's hello offers its next steps this way. Choices under an older
  message are gone once you have answered; with words already in the box, a tap adds the choice to
  them instead of sending.
- **Connect your apps from a Pip's chat.** Ask a Pip to set up Gmail and it puts a **Connect Gmail**
  card in its chat; **Connect Gmail** opens Composio's sign-in in your browser (or uses the account
  Composio already has), and the card turns into **Gmail connected** by itself. The Pip carries on;
  it reads the app when you ask, and anything it would send still waits for your Allow. A Pip's
  **Settings** list its **Apps**, with **Disconnect**.
- A Pip the main chat proposes docks above the chat box, where questions dock: its face and name,
  what it will do, and chips for when it runs, what it reads and its model, with **Create Pip**,
  **Details** and **Not now** (the maintainers chose this over the card in the reply). **×** puts it
  aside; the reply keeps one line that says what became of it ("Waiting for you", "Morning Brief is
  on · First run Thu 8:00 AM", "Not created") with **Review**, **Open in Pips** and **Details**. A
  question that arrives meanwhile takes the place; the Pip docks again after it. In auto mode the Pip
  is created at once and only the line shows.
- Typing on a Pip computer's screen, such as a web address in its browser, no longer closes the screen.
- Approving one of two waiting changes for the same Pip says first that the other will be set aside
  (it was written for the same version, so it is not approved), and afterwards says what happened:
  "India Market Brief is updated. The other waiting change was set aside, not approved." instead
  of "Change recorded.". Notices in the Pips view go away after long enough to read them.
- The faces in the quiet Pips row above your sessions have room between them.
- Archiving a Pip takes you back to your Pips instead of leaving you in its chat; the notice says how
  to bring it back (Show archived).
- Pips are characters you meet, not jobs you configure (Pips API 43). The first time, the
  Pips view introduces **Core**, your Primary Pip; **Create Core** opens its chat and Core says
  hello. **New Pip** is a character and a name; its chat opens on its own greeting, where it
  guesses from its name what you want. Each Pip's chat has a header with its name, a **computer**
  button that opens its screen (or offers it one), and a menu for Results and Settings.
- A Pip's **Settings** is one short page: what it does, when it runs (when you ask, every day,
  weekdays or every few hours), what it can use, its model, what it may do without asking, usage,
  and pause or archive. Everything else is under **Advanced**, and the less-used sections are under
  **More** beside Chat, Results and Settings.
- Changes you make save straight away. There is no reason to type: DGC records it for you.
- Changes waiting for you show at the top of the Pip in plain words, with **Review** and **Reject**.
  Archiving a Pip that has some offers to reject them and archive, instead of refusing.
- A cleaner look: one purple action per section, quiet buttons for the rest, and more room.
- Send a Pip images and files: the attach button in its message box, paste, or drop them on it.
  Images, text and code files, PDF, Word, Excel, PowerPoint, OpenDocument, RTF, CSV and TSV; up to
  4 images and 4 files, 2 MB in all. They show above your message (files by name and size), and
  you can send them without text. Needs Pips API 43.
- Pips move more like characters: an idle Pip glances around and leans the way it looks, blinks
  (sometimes twice), and its eyes follow your pointer, settling back when you stop. Thinking looks
  up to each side, working reads and bobs, waiting hops for your attention, success bounces and
  failure droops. Reduced motion keeps them still.
- With the desktop programs installed, a Pip's computer tab is its real screen:
  Chrome, a file manager and a terminal on a desktop with a dock, which you use directly. While
  the Pip works you watch. Without them, the tab says what to install and shows the simpler view.
- A Pip's Settings shows its **Skills** (your DGC skills that fit everyday work) with **Manage
  skills…**, which opens them in DGC Settings.
- A Pip's computer opens as an editor tab, "Gmail · Computer": a desktop with a dock of three apps,
  each in its own window (minimise or close it; the browser comes up when the Pip starts using
  it): **Browser** (its
  live screen: click, type, scroll, go to an address), **Files** (its own folder: open folders,
  preview, add files, Save to…, remove) and **Terminal** (run a command; yours and the Pip's show
  together; no internet). What it would submit waits at the top with Send once, Always allow and
  Reject. The tab only ever touches that Pip's computer. Needs Pips API 43.
- Fixed: a busy page's live screen (an inbox, say) no longer shows "The browser view reply is
  invalid".
- The **Pips** button in the chat header shows Core, the main chat's Pip, breathing and
  blinking softly. It stays still when motion is reduced or the panel is hidden.
- The new Pips view opens beside the chat (the Pips button in the panel header, or **DGC: Open
  Pips**). Create Project and Personal Pips, review their setups, proposals, findings, handoffs
  and drafts, and talk to each Pip in its own conversation. Each Pip has its own plush character,
  whose pose follows its real state.
- **New** offers starter Pips: review each commit, a nightly security review, and a weekday
  morning brief. Pick one, choose the branch or time, and DGC prepares a setup card that opens
  straight into its review. Nothing is created until you approve the card.
- The Pips bar above the composer shows the day's digest when there is something to say: new
  findings, failed runs, reviews waiting and findings that went away after their file changed.
  Expand it to open a finding's report; **Dismiss** marks it seen until the next day. A new
  finding at a Pip's alert level brings it back straight away.
- A project reviewer's **Job** tab has **Notifications** (which findings reach the digest, which
  alert) and **What became of its findings**.
- A project reviewer or Quill can read open issues, open pull requests, CI checks and failed
  workflow runs from GitHub before each run, with your own GitHub login. Choose the reads under
  **GitHub reads** in its **Job** tab; the proposal review shows exactly what will be read.
- **Computer** in a Personal Pip's **Job** tab (Linux, Pips API 42): **Give this Pip a
  computer…** gives it its own browser and files in one step. **Open browser** shows its screen:
  click, type and go to an address to sign in to the sites it needs. What the Pip would submit
  appears under **Waiting for you**; **Review…** shows the screenshot and exactly what would be
  sent, then **Send once**, **Always allow** (the same submit on that site, from then on) or
  **Reject**. A payment waits for you like anything else, and its review says it sends card
  details. The Pips bar says when something is waiting.
  **Stop computer** closes it at once.
- **Always allow** beside Send once, Create once and Run once: the Pip does that kind of action
  again without asking, and you are told after. Its **Job** tab lists them under **Allowed without
  asking**, with **Stop allowing**. Actions waiting for you count in the Pips bar.
- **Settings → Token usage** has a **Pips** view: each Pip's tokens and runs for the range, its share,
  and how much of everything the Pips used.
- A Pip the chat sets up is approved on its permission card, which shows the Pip, its job, what it
  reads and when it runs, instead of raw arguments; once allowed it is created and on.
- **Share this Pip → Export…** in the Job tab and **Import a shared Pip…** under **New**: an
  imported Pip opens as a setup card for you to review.
- **Was this result useful?** under each finished Pip result, report and draft: a thumbs up or down
  and an optional note, which the Pip's later runs read. The job itself does not change.
- Each answer has **Make this a Pip**: it drafts the request in your composer to turn that task
  into a Pip on a schedule. Nothing is sent or created until you do.
- On Windows the Pips view says Pips run on Linux and macOS instead of asking you to update the CLI.
- **New** offers five more Personal starters (page watch, market brief, weekly research digest,
  release watch, news on a topic), each with an example of what to read. Starter schedules read
  "Weekdays at 08:30" or "Mondays at 09:00" instead of a cron expression.
- Each Pip's **Job** tab shows its token usage today and over 30 days, with a two-week chart, and
  takes a daily limit for its automatic runs.
- When a Pip finds something at its alert level or a new review is waiting, the editor says so
  once with **Open Pips**, even when the DGC panel is not on screen (`dgc.notifyPips`). The
  runner controls also switch the runner's desktop notifications on or off.
- **Keep Pips running** in the runner controls: one switch so the runner starts when you log in
  and after a restart, and restarts if it fails (Linux and macOS).
- On macOS, Patch and Pulse run under Seatbelt; their reviews state how that confinement is
  weaker than Linux's (sampled memory and process limits, readable system folders).
- Reference a Pip in the main chat with `@`. Setup cards, run rows and email, calendar and
  connector draft rows in the main chat open the matching review in the Pips view.
- Personal Pips: choose a connected account and exact app reads, add reviewed web reads (up to
  four https pages or searches), and review each email, calendar event or connector action
  before it is sent or created.

### Chat

- Tool groups start collapsed, during the turn and after a reload, and stay the way you leave
  them. A failure shows in the group's summary instead of opening it under you.
- A resolved permission request becomes a compact receipt you can expand to read.
- A pending question stays visible until you answer it, skip it or collapse it; it no longer
  folds itself away after 30 seconds.
- While a goal is running you can edit its objective or budget, or replace it, and the change
  applies at the turn's next step without stopping the turn. With no goal, a running turn can
  adopt one.
- Text follows the editor's font size.
- A sent prompt shows its first three lines, then **Show more**, so a pinned prompt takes less of
  the panel (it was five, from seven lines up).
- Chat tabs, redone. Every tab has the same height and the new chat's tab no longer gets a white
  border. Drag a tab to reorder your chats, or press Alt+Shift+Left/Right on it. With more chats
  than fit, tabs shrink first, then the strip scrolls (the mouse wheel scrolls it sideways), the
  chat on screen stays in view and a chevron lists every chat. The tabs are hidden on an agent's
  page.
- A tab's dot says what its chat is doing: purple and pulsing while it works, purple and still
  when it finished and you have not read it yet, green and pulsing when it needs your answer, grey
  when it is idle. Coming back to a chat that finished in the background no longer shows it
  working, and a chat that still waits on you keeps its dot after you look in and leave.
- When a chat you are not looking at needs your answer (an approval, a question or a plan), DGC
  says so in a notification once; **Open chat** goes straight to it. `dgc.notifyWhenWaiting`
  turns it off.
- A working specialist's mark moves and glows less, and its glow is no longer cut off on the left.

## 0.32.1 — 2026-10-02

- A prompt beginning with an absolute path such as `/workspace/project` is sent normally and keeps
  the editor's live file context instead of being treated as an unknown slash command.
- When the chat view narrows, footer controls collapse to their icons: model and reasoning becomes
  a lightning icon, permission mode and context keep their icons, and Settings remains available.
  Their full names remain in tooltips and screen-reader labels.
- A model or thinking change made while DGC is working now says exactly when it applies: the next
  model request for native providers, or the next turn for a delegated subscription CLI.
- An Ultra fan-out keeps the parent available for mid-turn steering while its independent sub-agents
  work. Transcript agent summaries use at most four agents per line, so eight agents appear as two
  stable lines instead of hiding half their identity marks.
- Sub-agent work pages are read-only: their composer clearly asks you to return to the chat, keeps
  the draft intact, and cannot accidentally send it to the parent conversation. Images viewed by a
  sub-agent open in the full image viewer from that page, as they do in the main chat.
- Typing `/goal` immediately removes the highlighted slash text and pins the existing Goal control
  inside the composer for that draft. The control disappears with the message; progress and
  lifecycle controls remain in the standing-goal row above the composer.

## 0.32.0 — 2026-10-02

- Every chat can have its own folder. **Open a chat in another folder** (in the header, and as
  *DGC: Open a Chat in Another Folder…*) opens one in a different project, with that project's
  settings, trust, MCP servers, skills, permission rules and mode. Its tab names the folder.
  A folder outside your window is asked about first, as `/new DIR` asks in the terminal: your
  MCP servers start there and your hooks run there before you type anything. Restart Backend,
  or recovery after a crash, brings the chat back on its own conversation.
- Chats share one `dgc serve` instead of one process each. A Stop
  ends only its own chat's turn and approval cards — before, one chat's Stop could expire another
  chat's open approval, and your answer to it was refused as stale. Closing a chat keeps the backend
  for the chats still on it. `dgc.shareBackend` turns sharing off. This extension needs DGC CLI
  0.47.1 or newer.
- While a turn runs you can rename the chat, open a saved session (it opens beside the running
  chat instead of being refused with "unavailable while a turn is running"), and install or remove
  a plugin. Cancel on a plugin's browser sign-in stops that install, not the turn on screen.
- A chat comes back in the permission mode it ran in when you reopen it, when that mode asks no
  less than the one you are in; a new chat after it starts in your mode again.
- Sub-agents working at the same time never share a face. The same eight faces, handed out
  seafoam, coral, violet, amber, lime first so look-alikes are never side by side, and kept
  through a reload, a chat switch and a restart. Chats saved before this keep their faces.
- A chat tab keeps its folder name whole; a long chat name gives way first.
- A message to a running sub-agent reads "Sent message to <what it was asked to do>", with a
  message mark, instead of "Used tool · message task" with a wrench. The other sub-agent tools wear
  the sub-agent mark.
- Sub-agents read as one quiet line for the agents started together, their
  faces first, then "Durable rules review, Remote web and Paper pip concept started working" — where
  each used to get a full-width row of its own. Only the names are links, each opening that agent's
  page, and Back or Escape brings you back to the name you used. The words change in place —
  started working, running, queued, waiting for your permission or your answer, finished, failed,
  stopped — and the names never move: "Durable rules review running · Remote web finished · Paper
  pip concept running". More than three read "A, B and 14 more", and "14 more" shows them all.
- The "⟳ sub-task", "↳ isolated checkout" and "↯ running N isolated sub-tasks" notices are gone;
  the agent's line says it, and its page says when it worked in an isolated checkout. When an
  agent's changes were only partly integrated or not integrated, its page says so, with where the
  worktree is kept.
- An agent started by another agent is a line on its parent's page instead of in the chat, and
  Back from it returns to the parent.
- A background sub-agent's late work no longer opens an empty "Working" turn or raises "New".
- A delegation that never started an agent reads "Delegated <what it was asked to do>" instead of
  "Used 1 tool".
- A reopened chat folds each finished run of tools, as the live chat did; it used to show every
  run open.
- The changes bar shows the turn's own edits in a folder too large for its workspace scan.
- A background sub-agent's step that is still running when your turn ends keeps its card: it no
  longer reads "stopped", its progress keeps arriving, and its result lands on it instead of on a
  second card with no command.
- The diagram renderer's DOMPurify moves to 3.4.16 (GHSA-p98j-92pf-mc4p, low severity; the
  affected IN_PLACE mode is not one mermaid uses, and the panel's content security policy blocks
  inline event handlers either way).
- A long message you sent no longer fills the screen. One that runs to seven lines or more shows
  its first five, fading out, with **Show more** when you point at it or Tab to it (always shown on
  touch screens and in high contrast). Open, **Show less** stays in reach at the bottom of the chat
  while you read down a long one. Attachments, images and the question an answer replies to always
  show in full, and Run again, Edit and Restore still use the whole message. Opening one while DGC
  is still answering keeps you where you are; **Latest** takes you back to the end. A message you
  opened stays open when you switch chats and come back.
- The message you sent stays at the top of the chat while you read DGC's answer to it.
  The next message takes its place, and scrolling back up brings the earlier one back. A long
  message stays there folded to its first five lines; one you opened with **Show more** scrolls
  with the answer instead. A message too tall to keep there in a short window (one with a
  screenshot, say) scrolls as before. Turns DGC starts on its own (a monitor or agent waking it, a
  resumed goal, a continued turn) keep the message they continue at the top. Click a message to go
  back to where you sent it. Tabbing to something behind it brings that into view below it.
- A message whose turn started before DGC confirmed receiving it is no longer drawn below its own
  answer, and a queued message drops its "queued for the next turn" line once its turn starts.
- A chat opened from its history shows a message you sent twice in a row (such as "continue")
  twice, as you sent it; only one used to show.
- **Latest** goes all the way to the end of the chat. It used to stop about 15 pixels short until
  the next line arrived.
- The DGC Backend log writes what a shared `dgc serve` says about itself — a traceback, a stop, its
  exit — once, however many chats run on it; with three chats every line appeared three times.
  Closing a chat is logged as that chat closing, with its folder, instead of as "dgc serve exited"
  while the process went on serving the other chats, and a chat that could not open says so
  instead of reading as a backend that failed to start.
- Requires CLI 0.47.1; editor protocol v14.

## 0.31.4 — 2026-09-30

- Undo takes back a pasted attachment. A paste big enough to fold into a chip, or a pasted image,
  changed no text in the box, so Ctrl+Z and Cmd+Z had nothing to act on and the chip could only be
  dismissed by finding its remove button. Undo now takes it back and redo returns it; typing after
  a paste is undone first, a run at a time.
- The changed-files bar no longer reads as broken when a scan could not reach far enough. On a large
  repository it stops at its limits and cannot say whether anything changed — it now says that,
  instead of "Changes unavailable".
- Requires CLI 0.46.4; editor protocol v14.

## 0.31.3 — 2026-09-30

- Pairs with CLI 0.46.3, which stops an interrupt mid-integration from leaving a half-applied
  checkout, stops a `git pull` during a delegation being reported as your own edit, and lets a
  message to a running sub-task add work rather than only correct it. The extension itself is
  unchanged; the handshake minimum moves with the CLI version it quotes.

## 0.31.2 — 2026-09-29

- The caret in an empty prompt box rests where your first character will appear. It sat at the end
  of "Ask DGC to build, fix or explain…" and the text then appeared back at the left.

- An open question's card stays on screen after the turn that asked it ends, and stays answerable:
  clicking an option a minute later starts a new turn with your answer. It used to be replaced by a
  single "Not answered" line the moment the model stopped talking, taking every option with it.
- Pointing at the card stops it folding. Only typing did before, so a card with several options to
  read folded away mid-read after thirty seconds.
- A question that has closed keeps its options on screen as the record of what was offered, dimmed
  and no longer clickable, instead of being emptied.
- An option's description no longer shrinks into a narrow column beside a long label: it takes a
  line of its own when there is not room to read it, and the "Recommended" badge stays on the
  label's line at every panel width.
- Build-time dependency lock refreshed: two advisories in packages used only to build and test
  the extension. The published VSIX has no runtime dependencies and is unaffected.
- Pairs with CLI 0.46.2.

## 0.31.1 — 2026-09-28

- Pairs with CLI 0.46.1, which stops a remote MCP sign-in from opening a browser before the editor
  asks for it on macOS. The extension itself is unchanged; the handshake minimum moves with the CLI
  version it quotes.

## 0.31.0 — 2026-09-28

0.30.0 was built and installed on one machine and never published. Auditing that build found 27
defects and a first real session found twelve more; those fixes and this release's new work are all
here, under one version number.

- **The chat panel now proves its window exists.** The panel says it is on screen every twenty
  seconds, and the backend decides a session handover on that rather than on whether some process
  is alive. A window reload takes the panel with it, which is the one thing an extension host left
  behind by that reload cannot fake -- so reloading a window and typing "continue" gets the session
  back in about two minutes instead of being refused for fifteen. Unchecking the chat view says
  which of the two went away, once, and still does not stop the backend. The statement is never
  queued: one that arrived late would move the backend's clock forward on behalf of a window that
  had already gone.

- **A paste can carry instructions you cannot see, and now says so.** A bar over the composer reads
  **Remove 3 invisible characters -- 2 can carry a hidden instruction**, with **Keep** beside it.
  Nothing is altered unless you ask. Arabic, Persian and Hebrew directional marks, multi-person
  emoji and the three subdivision flags never raise it.

- **The edited-files list folds again.** It could be expanded and then not collapsed. Paths in it
  are shortened the way a reader wants them: project-relative where it can be,
  `../packages/ui/x.ts` for a sibling in the same repository, `~/` under your home directory, and
  absolute only where the full path is the useful information.

- **A tool group you folded by hand stays folded.** It still opens itself the first time something
  inside it fails, but a later failure no longer throws it open under you.

- **A question you had started answering gives your words back.** Retiring the card used to take
  the half-typed answer with it; it is now appended to the composer, ready to send. Not on an
  explicit Skip, which is you deciding not to answer.

- **A blocked or paused goal says what blocked it.** The goal bar showed the objective, which you
  already knew, instead of the reason.

- **A goal is a control, not text you type.** Picking `/goal` opens a control in the composer
  footer beside the permission mode, carrying whatever you had already typed -- those words are the
  objective. Cancelling leaves your draft alone; saving moves the words into the goal. The goal is
  thread state rather than composer text. Typing `/goal TEXT` and pressing Enter is unchanged.

- **Pills lost their box, and the slash menu lost its sigils.** A skill or template is now a mark
  and its name in the accent colour, wearing the same icon its menu row shows; a bordered chip
  beside another bordered chip was two rectangles competing with the words between them. The menu
  rows show that icon and the bare name, because "/goal" beside "$code-review" read as two
  alphabets.

- **A paste keeps its shape, and a paste can no longer vanish.** Multi-line text was handed to the
  browser's own insert and trusted; what that does with consecutive blank lines is the host's
  business, so a numbered list came back flattened on some builds. The result is now checked and
  repaired. Separately, a clipboard carrying only rich text pasted NOTHING at all -- only the plain
  flavour was read, while the default action was prevented on every paste. Rich text is now taken
  for its words, with a newline at each block boundary; no markup ever enters the composer.

- **Token usage gets a filter, and hides what reported nothing.** A row there always ran at least
  one request, so "no counted tokens" means unmetered -- a provider that reported none, which local
  llama.cpp and vLLM builds often do. Those are hidden by default but not dropped, with a line
  saying how many are behind the checkbox. One search box covers model, provider and host.

What was already in 0.30.0:

- **A finished run of tools folds to the one line that describes it.** The group stays open while
  it works -- you can watch what is being done -- and folds once the model moves on, so a long
  transcript reads as a sequence of steps instead of a wall of cards. A group whose tools failed,
  were denied or were stopped stays open: an error is the one thing you should never have to
  expand to find.

- **"Edited N files" rebuilt.** The directory is dimmed and the filename is not, the totals sit
  under the title, Undo and Review moved into the header, counts line up on the right, and a list
  longer than three files collapses behind "Show N more files".

- **A file with no line count says so.** A brand-new file, a binary write, or a change too large
  to diff used to arrive as "+0 −0", which reads as "nothing changed" when it means "there was
  never a diff to count".

- **Auto mode is announced quietly.** The accent ring and focus glow around the composer are gone;
  the control that names the mode carries the colour instead.

- **The image viewer can keep a picture and scale it.** Save writes wherever you choose, and zoom
  steps with a live percentage, by button or with + and -.

## 0.29.1 — 2026-09-24

- **A file chip opens when you click it.** Clicking a produced PNG did nothing: the open path
  refused binary files and swallowed the error.
- **A chip looks like a chip**, not a white box, and stays legible on a light theme.
- **File marks are the icons they claim to be.** Six were wrong — an image drew an RSS feed — and
  the whole table had never actually rendered. They come from Seti now, with a mark per language:
  Go, Rust, Java, Kotlin, Swift, Ruby, PHP, C, C++, C#, React and SVG.
- **Two delegated agents keep their places** instead of trading rows on every tool call.
- **A sub-agent's page fills while it works**, rather than showing a timer and nothing else.
- Pairs with a CLI that, when another window has advanced the session, names the resume control
  and says the conversation is intact — instead of "start a new session".

Pairs with CLI 0.44.1.

## 0.29.0 — 2026-09-23

- **Files the agent makes appear as chips you can click.** Ask it to record something or export a
  report and the file shows up under the step that produced it, with its name, size and kind mark.
  Clicking opens it in the editor. The chip carries a path, not the file, so size costs nothing.
  Pairs with CLI 0.44.0, which adds the `show_file` tool the agent uses.

- **Links wear the site's own favicon**, both in the prompts you type and in the agent's answers.
  Only a link's origin is sent to fetch the icon — never its path or query — so a URL carrying a
  token discloses its host and nothing else. Turn it off with `dgc.linkFavicons`.

- **A URL you type in a prompt is now a link**, instead of plain text you had to select and copy.

- **Fixed: a file named in an answer never showed its kind.** A duplicate rule of equal specificity
  sat later in the stylesheet and won every cascade, so every file link drew one grey glyph and the
  entire per-kind table — python, shell, json and twelve more — never reached the screen.

- **Fixed: link text was below the readability minimum on both themes** (4.08:1 dark, 4.09:1 light,
  against a 4.5:1 floor). Links now take a tone chosen per theme, and the system's own link colour
  in high contrast. The underline under every link is gone; it appears on hover and on focus.

## 0.28.4 — 2026-09-23

- Pairs with CLI 0.43.4. Nothing in the extension changed; the CLI floor it quotes did.

## 0.28.3 — 2026-09-22

- Pairs with CLI 0.43.3. Nothing in the extension changed; the CLI floor it quotes did.

## 0.28.2 — 2026-09-22

- Pairs with CLI 0.43.2. Nothing in the extension changed; the CLI floor it quotes did.

## 0.28.1 — 2026-09-22

- Pairs with CLI 0.43.1, which fixes an install that left a broken dependency set. Nothing in the
  extension itself changed; the CLI floor it quotes did.

## 0.28.0 — 2026-09-22

- **As many chats at once as you want.** The **+** beside the model name opens another chat with
  its own `dgc serve`, its own model context and its own session file, so the chat you switch away
  from keeps working. A rail above the transcript shows them all: a pulsing dot while one is
  mid-turn, an amber square when it is waiting on a decision, a count of what it has said since
  you last looked. Switching rebuilds the incoming chat from its own backend's snapshot, so a chat
  you left mid-turn comes back where it is now. There is no built-in ceiling; set
  `dgc.maxLiveChats` if you want one. *DGC: Open a Second Chat* and *DGC: Switch Chat* do the same
  from the command palette.
- **A chat you switch away from mid-handshake no longer wedges.** A backend that became ready
  while you were in another chat could never finish its handshake — the roots acknowledgement is
  one of the events a background chat drops — so it accepted nothing and every prompt you typed
  there queued for ever. Coming back now picks the handshake up where it stopped.
- **A chat waiting on you says so.** An open question was never recorded against the chat you left
  (its event carries `ask_id`, and only `id` was read), so a chat stopped dead on a question
  showed the idle dot. A chat blocked on more than one thing now keeps its marker until all of
  them settle, instead of clearing on the first — and accepting a plan stops the marker, rather
  than leaving it lit for the rest of a turn that is already working.
- **A background chat no longer redraws the rail on every token.** A chat answering out of sight
  posted one message per streamed chunk, and the webview rebuilt every tab each time — which also
  took keyboard focus off a tab you were on. The count is now coalesced; anything needing an
  answer still appears at once.
- **A background chat's crash stays its own.** Its exit was recorded against whichever chat was on
  screen, marking a healthy running turn as interrupted by another chat's kill, and charging its
  crash to the shared recovery breaker. Closing a chat is also no longer written to the log as
  that chat losing its backend.
- **Capabilities no longer leak between chats.** `dgc.command` restarts only the active backend,
  so two chats really can run different CLI builds; five flags read off `ready` kept whichever
  chat set them last, and the panel offered an older CLI commands it rejects.
- **Permission rules that do not parse are marked.** The engine drops them but the file keeps
  them, so the list was showing a `deny` you could read back and believe was in force.

## 0.27.1 — 2026-09-22

- **Chats start again on a CLI older than 0.42.0.** 0.27.0 sent `open_asks` on every
  `set_workspace_roots`. That field arrived in CLI 0.42.0, and the editor protocol rejects a
  command carrying a field the CLI does not declare — so against an older CLI the handshake command
  was refused with *"invalid command: set_workspace_roots has undeclared field 'open_asks'"* and no
  chat could start at all. In Cursor it showed as *"DGC timed out waiting for sessions"*, and
  Resume reported *"No past DGC sessions in this project"*: one bug, three faces. The field is now
  sent only to a CLI that declared the capability.
- **The automatic CLI update works again.** It asked the installer for the exact CLI version this
  extension was built against, and the installer publishes exactly one build — the latest — and
  refuses any other by name. So the update could only fail, which is why it could not pull anyone
  forward onto the CLI that fixes the above. It now installs what is published.
- The minimum CLI is stated correctly (0.42.0) in the handshake, the walkthrough and the README.
  Nothing in the release scripts bumped that field, which is how it drifted to 0.41.6; a test now
  fails when it disagrees with the CLI in the checkout.
- A new test loads the schema of the oldest CLI this extension claims to support and fails if the
  extension would send anything that CLI cannot parse. Run against 0.27.0 it names `open_asks`.

## 0.27.0 — 2026-09-21

- **A question you can answer without stopping the work.** When the model needs a decision it can
  ask in the transcript and keep working while it waits: the card shows the question, why it is
  asking and any choices it offered. Your answer stays in the chat as a message of yours, carrying
  the question it answers, so nothing is lost when the card goes.
- **Copy a quoted block.** A drafted mail or a message to forward now reads as a block of its own
  with room at the top and bottom — it used to sit flush against its own edges — and a Copy button
  appears on hover, giving you the text without the `>` markers running down its left edge.
- **Attach a document.** Pick a `.docx`, `.xlsx`, `.pptx`, `.pdf` and the rest with `@`, and DGC
  reads the text out of it locally. The tool row says plainly that it is extracted text, so you
  know layout and images are not in what the model saw.
- **The `@` picker opens on the first `@`.** It used to show nothing until you typed another
  character, because the file list is fetched the first time it is needed.
- **A message sent mid-turn says what became of it**, on its own line under the message: steering,
  queued, or read by the model. It briefly sat inside the message bubble, where a status line read
  as something you had typed.
- **Specialists look like what they are doing.** A working specialist's mark glows in its own
  colour and breathes; a finished one is still. The list keeps the order they were first seen in —
  the rows used to swap places as the backend reported — and a mark whose artwork will not load
  falls back to its own coloured shape instead of a broken-image placeholder.
- **Paste more images.** Up to 32 MB per prompt with no count limit, when the DGC you are talking
  to supports it.

## 0.26.8 — 2026-09-20

- **Cleaner activity icons.** Every step, diff, card and notice in the chat now carries a thin outline icon in the same grey as its words, in place of the old `→ ✎ $ ✱ ▸` glyphs and the single wrench. The header above a run of steps shows what it actually did — a book for reading files, a pencil for edits, a terminal for commands — and steps that used to look alike (an update to the checklist, a skill, an image, an MCP call, a sub-agent) each have their own mark. An MCP form request no longer shows a blank square.
- **Reduced motion stops the running step's dot.** With "reduce motion" on, the dot beside a running step kept pulsing; the rule meant to switch it off was overruled by a later one.
- **Conversation text one step larger.** Prompts and answers are 13px (code 12px): 12px read too small. Prompts keep the answers' line spacing.
- **No ring around working sub-agents.** A running sub-agent's icon no longer has a pulsing coloured ring around it; the chip's "working" label shows it is running.
- **See the image you attached.** An image in the prompt box shows as a preview chip with its
  type, size and dimensions, the same way it appears once sent. It used to read "image".
- **A tidier agents list.** A finished agent's row in the agents list shows its status and stats only. Its report and the files it named are on the agent's own page, one path per line, under "Files to open" (it said "Edited" even for agents that edit nothing). A note beside a path stays plain text, and a folder is not offered as a file to open.

## 0.26.7 — 2026-09-19

- Requires CLI 0.41.6; editor protocol remains v14.
- **Set the context window from the prompt box.** The context meter's menu has a Window size row (8K to 1M, or Custom), and says when the model holds less than you picked.
- **Settings lists the models a host offers.** Pick the Ollama preset, or type a host, on the Models or Agents tab and the model field suggests that host's models (Ollama's list, or `/v1/models`).
- **Sub-agents get their own context window** (Settings → Agents), and the sub-agent model can change while a turn runs, as the main model can.
- **The token count no longer reads 0.** A turn made only of tool calls (glm-5.3 working without narrating) counts the arguments the model wrote.
- **Quieter conversation text.** Prompts and answers are 12px (code 11px), and a prompt uses the answers' line spacing.
- **Truthful thinking note.** The reasoning note says which levels the current model actually honours, and follows a model switch.
- **Every error line is shown again.** 0.26.6 hid an error whose text matched the previous error, so the backend-exit reason vanished after a reconnect replayed the chat, and a repeated failure on the next turn or in a new chat showed no reason. The skipped-event notice is still shown once per event type by the backend connection.

## 0.26.6 — 2026-09-18

- Requires CLI 0.41.5; editor protocol remains v14.
- Unknown backend events (for example `remote_status` from a remote-capable CLI) are skipped once. The connection stays up instead of reconnect-spamming the chat.

## 0.26.5 — 2026-09-18

- Requires CLI 0.41.5; editor protocol remains v14.
- Same Tasks-row behaviour as 0.26.4. Layout tests load bundled DejaVu fonts from the extension tree.

## 0.26.4 — 2026-09-18

- Built, not published to the registries; 0.26.5 shipped the same change.
- Requires CLI 0.41.4; editor protocol remains v14.
- **Tasks row matches the terminal.** When every item is done and the turn is idle, the Tasks list above the composer hides. A new prompt's checklist replaces a finished one instead of sitting at 4/4.

## 0.26.3 — 2026-09-17

- Requires CLI 0.41.3; editor protocol remains v14.
- **Sub-agent marks keep the same face.** A working agent no longer swaps to the colour-swirl file. The chip in the parent chat and that agent's page share the still identity mark; a live ring pulses while it works.

## 0.26.2 — 2026-09-17

- Requires CLI 0.41.3; editor protocol remains v14.
- **Sent attachments are chips.** Images, pastes, files and skills sit above the typed prompt in the sent bubble. Click a chip to open it. They are no longer shown as `[📷 image]` in the sentence.

## 0.26.1 — 2026-09-17

- Requires CLI 0.41.2; editor protocol remains v14.
- **Restored sub-agents stay with their spawn.** Compaction still summarises the model window. The human log keeps the `task` cards after that summary, and identity chips pin there instead of dumping under the last answer. A chip without a spawn card is not drawn. Opening a chip shows the child's saved tool steps when DGC kept them.
- **Thinking is one dial.** Settings → General → Thinking is the composer control. You can change it while a turn runs; the round already on the wire keeps its budget, and the next model round uses the new level.

## 0.26.0 — 2026-09-17

- Requires CLI 0.41.0; editor protocol remains v14.
- **Identity chips.** Each sub-agent is a coloured mark in the thread. The mark moves while it works and stills when it finishes. Click the chip, or its row in the agents list, for that agent's page: duration, answer, and files. Child greps and edits stay on that page, not in the parent chat.
- **Background specialists.** A task started with `background: true` keeps going after the turn ends. The composer stays free and the agents pill remains until it finishes. When it lands, DGC starts a wake turn with the child's summary.
- **Auto-mode outline.** The composer in auto mode uses a DGC lavender outline; the fill stays the normal surface.

## 0.25.3 — 2026-09-16

- Requires CLI 0.40.3; editor protocol remains v14.
- **Stacked option cards.** Each choice is its own rounded tile with a radio, a quiet Recommended tag, and Continue instead of Submit. Keyboard 1–4, Skip and free text stay.
- **Agents pill lasts the turn.** Finished, failed and stopped agents stay visible in the composer until the turn ends, then the pill clears. Transcript history is unchanged.
- **Switch models mid-turn.** The picker is no longer blocked while a turn runs. The in-flight generation keeps its client; the next model round uses the new one. A "Switched to …" line lands in the chat.
- **Viewed images stay on the tool card** even when the model cannot see them. Click the chip to open the image. After switching to a vision model, the next turn can send the pixels.

## 0.25.2 — 2026-09-16

- Requires CLI 0.40.2; editor protocol remains v14. Includes direct verified extension recovery, paired CLI recovery, checklist reminders and persisted approval cards from 0.25.1.
- The composer counts active agents rather than every agent ever started in the chat. Successful agents disappear immediately; failed or stopped agents remain for 30 seconds. Historical tool steps remain in the transcript; failed steps keep their failed status.
- CLI updates show progress, reconnect on success and retain the installer’s actual failure in Output → DGC update. Supported Python discovery handles Finder-launched editor environments.
- Option cards recognize recommendations containing a rationale. Browser documents have a named tool step. Reasoning controls explain the selected model’s native tiers and what Ultra changes.
- Token Usage consistently explains local counts, missing reports, subscription CLI accounting and retention, and identifies its top-100 model table.

## 0.25.1 — 2026-09-15

- **Requires CLI 0.40.1; editor protocol stays v14.** Automatic CLI recovery targets the release
  required by this extension instead of the latest potentially incompatible CLI. Compatibility
  shutdowns show connection guidance instead of a second misleading crash message.
- **Check for Extension Updates.** The command and daily optional checks work for every install
  channel. If a catalog lags, install a checksum-verified official VSIX after selecting Install
  Update, then reload when ready. A newer CLI offers the same extension recovery.
- **Permission decisions survive chat reopen.** Saved tool approvals return as read-only cards with
  Allowed once, the actual saved allow-rule, or Denied and its note. Denied tool results keep their
  denied label, including older histories whose result already recorded the denial.
- With CLI 0.40.1, printed todo JSON triggers a bounded request for an actual todo call, and work
  after a checklist update still prompts the model to record progress. Printed JSON alone never
  modifies the checklist; exhausted reminders are reported honestly.

## 0.25.0 — 2026-09-15

- **Editor protocol v14; requires DGC CLI 0.40.0.** Adds the agents list, model reconnect lines,
  question cards with a recommended option, thinking labelled by source, and the images the model
  looked at. A mismatched pair says which side to update.
- **Agents pill.** A pill under the prompt shows how many sub-agents the chat has started and
  whether any is working: `● 2 agents`, `◆` when one needs you, `○` when none is working any more.
  Hover it for how many are working; click it for the list, with a summary, one row per agent
  (state, task, what it is doing, run time, tool calls and tokens) updated as it works, and
  **Sub-agent settings**. Click a row to jump to that agent's step. The list comes back when the
  chat is reopened.
- **Reconnect lines.** A failed model request shows a muted line in the turn that changes in place:
  `Reconnecting 1/3 · connection refused by 127.0.0.1:11434`, `Server is busy, retrying 2/3`, then
  `Reconnected after 1 retry` or `Gave up after 3 retries`. Click it for the cause, model, endpoint,
  HTTP status, each attempt and a hint, with **Copy details**. When DGC gives up, the error leads
  with what failed and shows the hint underneath. Restarting DGC's own backend reads
  `Restarting the DGC backend`, so it is never mistaken for a model reconnect.
- **Questions dock in the prompt box.** When a choice is yours, the model's questions replace the
  text box while Stop and the pickers stay put. The recommended option carries a **Recommended**
  badge and starts checked, options show their descriptions, and **Something else…** takes your own
  words. Arrow keys move, digits and Enter pick, **Skip** leaves a question unanswered, and **×**
  closes the card without answering, which ends the turn. Nothing is sent until you act, what you
  had typed comes back, and answered questions stay in their step, after a reload too.
- **Thinking is labelled by source:** `Thought for 4s · raw`, `· summarized by Anthropic`,
  `· hidden by OpenAI`, or no label when DGC cannot tell, with a hover label that explains each.
  Short provider summaries between tool calls read inline and muted. Settings → General → **Show
  model thinking** offers inline, collapsed or hidden.
- **Images the model looked at.** A step that produced images (a browser screenshot, a workspace
  image, an MCP tool's image) shows a count; open it for thumbnails, and click one for a viewer with
  the image's name, size and source, ←/→ and Home/End between images, Z for actual size,
  **Open file** for DGC's stored copy, and **Stop** while a turn runs. If DGC needs you while it is
  open, the viewer says so and **Show** takes you there. Images come back after a reload or when the
  chat is reopened.
- **Queued messages are no longer lost.** After **DGC: Restart Backend**, a window reload or a
  backend exit, messages that were waiting behind a turn, and steering the backend had not applied
  yet, come back as not sent, ready to restore. Reloading only the DGC panel keeps them waiting.
- **Reloading the panel mid-turn keeps the turn running**, with Stop, one card per open permission,
  plan or question, and a streaming answer continuing in the same turn.
- A steered turn reopens as the finished turn it was, with one bubble per steering message.
- An answered permission, plan or MCP card ends with what was decided (Allowed once, Always allowed
  with its rule, Denied with your note, Approved · acceptEdits mode, Kept planning, Declined) and
  drops its note box.
- A refused artifact preview shows as a failed step; in a narrow panel the goal row leaves out an
  objective it has no room for.

## 0.24.0 — 2026-09-15

- **Editor protocol v13; requires DGC CLI 0.39.0.** Adds background monitors, token usage reports
  and resuming a turn the backend was interrupted in. A mismatched pair says which side to update.
- **The backend no longer stops a turn on its own.** A command the agent ran could leave the
  backend's input pipe non-blocking, and the backend took the next empty read for the editor closing
  and ended the turn as Stopped. That is fixed in DGC CLI 0.39.0. If the backend does exit, the
  panel now says why and offers **Continue**.
- **Tasks sit in the bar above the prompt, like the goal.** Collapsed, the row reads `Tasks 2/5`
  with the step in progress; expand it for the full list. The choice is remembered per chat, and
  **Clear** works while a turn runs.
- **A running command is shown once**, on its card. The group header and the activity row no
  longer repeat it.
- **Settings → Token Usage** shows input, output and cached tokens by model and by day, counted on
  this machine. Pick Today, 7 days, 30 days, This month or All time.
- **Background monitors.** When the agent watches a long-running command, each event is a card in
  the transcript and running monitors sit in a row above the prompt with a Stop button. A turn a
  monitor started is marked as such, never as something you typed. Turn wake-ups off with
  Settings → **Wake on monitor events**.
- **A quiet model request shows as waiting** on the activity row instead of looking frozen.
- **Undo in the prompt box.** Cmd/Ctrl+Z brings back a message you just sent, text you deleted, or
  a completion you did not mean to insert.
- The prompt box keeps its size when you come back to DGC from another view after a turn stopped.
- Queued messages survive slash commands, and a restart DGC holds until the turn ends.
- The editor tabs and activity bar show the DGC mark instead of a terminal glyph.
- An automatic CLI update runs `dgc update` in the installation it belongs to, and an older CLI's
  failed update is reported instead of passing silently.
- **Chat history keeps its shape.** A chat rebuilt after a backend restart, a window reload or a
  resume lost the space between prompts and answers. Queued messages were drawn twice and out of
  order, and the view jumped after the panel was resized. All fixed.
- **Stop never drops queued messages.** Messages waiting behind the stopped turn come back as not
  sent, ready to restore.
- **Continue survives a killed backend.** A running turn is saved at each step, so a backend that is
  killed or crashes still offers Continue for the turn it was on.
- **Security:** the artifact server never publishes dot-files, secret files or a project's source. A
  page at a project root publishes only what it links, and the server answers only to this machine's
  own addresses.
- In full-auto, asking to choose between options opens the options picker.
- Browser screenshots and images attached by @-mention, drag or Add File to Chat reach the model.
- Undo works on whole typing runs; drafts keep pasted-text chips across a reload; `/usage` opens
  Token Usage; the Update CLI terminal stays open with the installer's output; the prompt box shows
  no scrollbar beside one line on HiDPI screens; command titles no longer read "DGC: DGC:".

## 0.23.1 — 2026-09-14

- When the CLI is older than this extension, DGC now updates it and reconnects on its own, with a
  progress notification you can cancel, instead of asking you to run a command in a terminal.
  Editors update extensions by themselves, so the old behaviour told you your CLI was out of date
  because of a change you never made. Turn it off with `dgc.autoUpdateCli`.
- A CLI you chose yourself with `dgc.command` is never reinstalled over; that case still asks.
- Cancelling an update now stops the installer and everything it started, not just the process the
  extension spawned.
- The installer refuses to extract a release over a git checkout, so an automatic update can no
  longer revert uncommitted work in a contributor's tree. Override with `DGC_FORCE_OVERWRITE=1`.

## 0.23.0 — 2026-09-13

- **Editor protocol v12; requires DGC CLI 0.38.1.** The `history` snapshot now carries the session checklist and there is a `clear_todos` command, so the extension and the CLI move together — a mismatched pair says which side to update at the handshake.
- **One checklist for the session, above the composer.** Tasks used to be a card appended to the transcript on every turn, so a long piece of work left a trail of stale cards showing earlier states. There is now a single list in a fixed slot between the transcript and the composer, with a **Clear** button for a list the model left behind, and updating it never moves your scroll position. No more per-turn task cards.
- **A step can be blocked.** `blocked` is a first-class task status, drawn distinctly and excluded from the finish gate, so a model that cannot complete a step can say so instead of leaving it pending forever.
- **The checklist survives resume and reload.** Reopening a chat, or reloading the panel, restores the list as it stood; a new or cleared chat starts with none.

## 0.22.4 — 2026-09-13

- **A finished goal stops being a pinned goal.** A completed objective stayed on the rail with a play button, so the obvious next click resumed work that was already done — and did exactly that to a real goal. Paused and blocked goals still offer Resume; completed ones unpin, and the transcript keeps the record.
- **The backend's log survives even when nobody is watching.** An output channel only reaches disk once somebody opens one, which is never the case for an unattended run. `dgc serve`'s stderr and exit reason are now also appended, timestamped, to `backend.log` in the extension's log directory, bounded at 4MB.
- Pairs with DGC CLI 0.37.3; editor protocol v11 unchanged.

## 0.22.3 — 2026-09-12

- **When the backend dies, you can now find out why.** The extension forwarded `dgc serve`'s stderr to a webview message type that nothing handled, so every Python traceback it ever wrote was silently discarded — a backend could die repeatedly and leave no evidence anywhere. It goes to a **DGC Backend** output channel now, alongside the exit reason.
- **A killed backend is told apart from one that stopped cleanly.** The exit line collapsed both, because exit code `0` is falsy in JavaScript and the signal was thrown away entirely. It now names the code or the signal.
- **The goal clock stops when the backend does**, instead of counting wall-clock time against a dead process.
- **A sharper icon:** the tile was a 128×128 raster of the full lockup — the smallest size the marketplace accepts, upscaled and soft on every high-DPI screen, with a wordmark unreadable at the ~40px extension lists actually render. It is now the DGC mark alone, from the vector source at 512×512.
- Pairs with DGC CLI 0.37.2; editor protocol v11 unchanged.

## 0.22.3 — 2026-09-12

- **A sharper icon.** The tile was a 128×128 raster of the full DGC lockup — the smallest size the marketplace accepts, so it was upscaled and soft on every high-DPI screen, and the wordmark inside it was unreadable at the ~40px the extension lists actually render. It is now the DGC mark alone, drawn from the vector source at 512×512.

## 0.22.2 — 2026-09-12

- **DGC is now open source under the Apache License 2.0**, replacing PolyForm Noncommercial. Use it commercially, inside a company, on client work, with no separate agreement — and with an explicit grant of the patent rights contributors hold in the work.
- **The panel comes back on its own when its backend dies.** `dgc serve` is a plain child of the extension host, so an extension update, a window reload or a host crash takes it down with them — and the panel kept pointing at the dead process, so every later command wrote to a closed pipe and the only way out was finding **DGC: Restart Backend**. DGC now clears the dead backend and starts a replacement itself, bounded to three restarts in two minutes so a backend that genuinely cannot start is not respawned forever.
- **A goal interrupted that way picks itself back up.** A restored goal is deliberately paused — right when you deliberately reopen an old chat, wrong when the runner was killed under it seconds ago. DGC now tells those apart and continues the work, while a goal you paused yourself is never revived behind your back.
- In auto mode the model pill takes the auto colour too, instead of staying purple inside an olive composer.
- Pairs with DGC CLI 0.37.1; editor protocol v11 is unchanged.

## 0.22.1 — 2026-09-12

- **Saving a setting mid-run no longer fails on one you did not touch.** The settings form posts every field, so `base_url`, `api_key` and `model` arrived on every Save whether or not you changed them — and DGC asked to move the model route each time, which the CLI rightly refuses while a turn is running. Raising the context window during a run reported a model error and looked like it had not applied. The route is now only re-sent when it actually differs.
- **A selected control is a filled pill, with nothing under it.** The active settings tab and the Ultra model control each drew an accent line beneath an already-tinted background, which reads as a second, heavier element rather than as emphasis.
- **Coming back to the other copy of the chat works.** Opening DGC in the secondary side bar left the activity-bar copy showing "DGC is open in the secondary side bar" permanently — VS Code keeps both alive and resolves a view only once, so that notice never cleared, even when it was the only chat on screen. Whichever copy you look at now becomes the live chat.
- Pairs with DGC CLI 0.37.0; editor protocol v11 is unchanged, so this is not a lockstep upgrade.

## 0.22.0 — 2026-09-12

- **Diagrams render.** A ```mermaid fence in an answer becomes the diagram it describes, drawn in the panel's own colours and type, with the source kept underneath behind **Show source** so Copy still gives you the markup. A diagram the parser rejects keeps its code block instead of being replaced by an error graphic — a diagram that will not draw must not delete the text the model wrote. The renderer is fetched the first time a diagram appears, so a panel that never shows one never loads it.
- **The mode menu is no longer cut off.** Every picker menu was anchored to the button that opened it, and the mode and context triggers sit about 100px from the left edge — so their 310px cards grew straight off the side of the panel. At a 460px sidebar the permission menu started 44px past the left edge. Menus now anchor to the composer, so the panel's own gutters bound them at every width.
- **Removed lines are red again.** Auto mode's colour moved to olive and diff polarity was riding on the same token, so every deletion count — the `−12` on a changed file, the `-` gutter in a diff — turned green, the one colour that means the opposite of what it is saying. Deletions now have their own colour, independent of what error and auto mode look like.
- Long code fences fold past 24 lines, headings follow a real type scale rather than three sizes of bold, and rating an answer now tells a screen reader whether the rating is applied and that pressing again removes it.
- Editor protocol v11 — requires DGC CLI 0.37.0. An older CLI is refused at connect with the version to update to.

## 0.19.0 — 2026-09-11

- **A finished answer now ends with what it changed.** The files this turn touched, each with its additions and deletions and its own diff, and two actions: **Review** opens every change this chat has made, and **Undo** puts those files back as they were before the turn and rewinds the conversation with them. Undo identifies the turn by the prompt that opened its recovery point and refuses rather than guessing, because an undo that guesses loses work you did not ask it to.
- Under it: **copy** the answer as Markdown, **rate** it (kept in this workspace and sent nowhere), **branch into a new chat** from that point, **run the prompt again**, or **edit and resend** it. Branching is a real branch — the conversation comes with you and the chat you came from keeps everything it had. Requires CLI 0.34.0; editor protocol v8.
- **Reading back through a run no longer strands you.** Scrolling up mid-turn used to throw the view to the top: the transcript is a column flex layout, so a block whose rendering the browser skipped collapsed to nothing and the page got shorter under the scrollbar. An eight-turn chat reported 2,140px of scroll height for 5,169px of content. Blocks now hold their measured height, and a **Latest** pill floats over the end of the transcript while you are away from it, turning purple and reading **New** once something has arrived that you have not seen.
- **Every control says what it is.** One hover label in the panel's own type and surfaces, up in about a third of a second and shown on keyboard focus too, replacing the operating system's tooltip — which was slow, unstyled, and missing entirely on twenty buttons including all five settings tabs.
- **One design language.** The panel had grown 13 font sizes with half-pixels, seven weights, 17 corner radii, and monospace used as decoration in chrome that is not code. It is now five sizes, four weights, one 4px spacing unit and one 28px control height, with monospace kept for code, diffs, paths and numerals. Settings are rows — what it is on the left, the control on the right, the explanation beneath — instead of a column of full-width dropdowns.
- Fixed: the composer carried a permanently visible **Queue** and **Stop** button, because `hidden` does nothing on an element whose own rule sets `display`. The approval card printed the command twice and its optional denial note took four lines before you had written in it. A turn started anywhere but the composer — a slash command, an editor action, a queued follow-up — showed no prompt at all, so the chat read as answers to questions nobody asked. An edit printed its diff twice, once unreadably. A step that took no measurable time reported "0.0s".

## 0.18.1 — 2026-09-10

- **DGC: Show Context Notes** — what this project has already learned, across sessions: the failures, edits and passing tests DGC recorded as the work happened. The agent searches the same trace itself, so after a compaction it can see which fixes already failed instead of trying them again. Needs CLI 0.33.0; editor protocol v7 is unchanged, so this is not a lockstep upgrade.
- The chat is offered in the secondary side bar as well as the activity bar — open it in either and the same conversation follows.
- An older CLI now offers the fix instead of only naming it: **Update DGC CLI**, then **Restart Backend**.

## 0.18.0 — 2026-09-10

- Approve against the change: the permission card shows the step's summary and, for an edit, the diff it would apply, instead of raw JSON; **Deny** can carry a note the model reads as the reason. Editor protocol v7 — requires DGC CLI 0.32.0 (an older CLI is refused at connect with the version to update to).
- The agent sees the errors it made: each prompt carries diagnostics for every file this chat touched, not just the focused one. **DGC: Add File to Chat** from the explorer and tab context menus, or drag a file into the chat; palette entries that need a running backend appear once it is connected.
- No more first-run dead ends: Add Selection waits for the panel instead of dropping the selection when the view was never opened (and says so when nothing is selected); changing `dgc.command` restarts the backend; the install prompt offers Retry and a restart earns a fresh prompt instead of latching every command to a no-op after one dismissal.

## 0.17.2 — 2026-09-10

- Keep the autonomous gate and every model route under the user's control: **DGC: Autonomous Gate**, **DGC: Base Url**, **DGC: Subagent Base Url** and **DGC: Fallback Base Url** are now machine-scoped settings, so a cloned repository's `.vscode/settings.json` can no longer point the panel's model traffic at its own server or disable the gate. A workspace value for any of them is ignored and the user setting (or the default) is used.
- Stop fighting VS Code's own keys: focus the panel with Ctrl/Cmd+Alt+D (was Ctrl+Escape, the terminal toggle), add the selection with Ctrl/Cmd+Alt+I (was Ctrl+I, inline chat) and cycle the mode with Ctrl/Cmd+Alt+M (was Ctrl+Shift+M, the Problems panel). The bindings stay out of the terminal, so a shell keeps its shortcuts.
- Pairs with CLI 0.31.0; editor protocol v6 is unchanged, so CLI 0.30.0 and newer keep working exactly as before.

## 0.17.1 — 2026-09-09

- Update the packaging toolchain for a js-yaml advisory (GHSA-2883-xcg3-v3hh). It is a development-only dependency of the packager, so no shipped extension code changed.
- Recommend CLI 0.30.2, which stops the `/files` explorer from trashing the project root; protocol v6 compatibility is retained.
- No change to the panel, the turn ETA chip, or **DGC: Notify On Turn End**. This release exists so the published package and the reviewed source agree byte for byte.

## 0.17.0 — 2026-09-09

- Show the turn ETA beside the elapsed timer while a native turn runs: a calibrated range such as `~2–4 min left · 3/5 tasks`, sent by CLI 0.30.0 as the additive `turn_eta` protocol-v6 event and hidden on older CLIs.
- Add **DGC: Notify On Turn End** — a notification with a Show action when a turn longer than 20 seconds finishes while the DGC panel is not visible.
- Recommend CLI 0.30.0; protocol v6 compatibility is retained.

## 0.16.2 — 2026-09-08

- Keep native plan, permission and question cards pending until you respond or stop. Dismissing a question no longer silently selects its first option.
- Add an Other text answer to every question, plus separate question tabs, retained answers and one Submit action for grouped decisions.
- Browse and select skills while a turn runs. Skill installation, enablement and reload wait until it finishes.
- Send follow-ups into an active native-model turn with Enter or Send; use Alt+Enter or Queue for a later turn. Keep Stop available while drafting. Subscription CLI follow-ups queue for the next turn.
- Acknowledge steering delivery and restore unapplied inputs after cancellation or failure, including images and selected context.
- Change permission mode during a run and recheck pending approvals without bypassing explicit ask/deny rules or workspace trust. Delegated CLI permissions change on the next turn.
- Match the Settings Save button to the standard action-button style. Use CLI 0.29.2 for live controls; retain protocol v6 compatibility.

## 0.16.1 — 2026-09-07

- Fix new chats showing pre-existing Git changes as chat work. The composer card now shows changes recorded during this chat's runs; **Workspace changes** opens the separate repository review.
- Compare edits against actual pre-run file contents, including already modified files. Preserve saved previews across reloads, exclude edits made between runs, and clear the card on a new chat.
- Support live inspection, native and subscription runs, cancelled/error turns, and rewind. Chat snapshots remain private and are never supplied to the model.
- Recommend CLI 0.29.1; retain protocol v6 and gate chat inspection by capability. Older sessions have no retroactive chat baseline. Concurrent external edits during a run may be included; tracking covers the primary project folder.

## 0.16.0 — 2026-09-06

- Use `/` and `$` anywhere at a word boundary to choose commands, skills and prompt templates while preserving the draft. Add shared plan, review and project-guide workflows.
- Attach exact skill instructions and MCP resource/prompt snapshots to native, subscription and goal requests. Include 22 bundled skills, portable package discovery, create/install, and enable/disable controls.
- Preserve per-chat drafts, attachments and selected context across panel reloads and backend restarts, with recovery for rejected or uncertain delivery.
- Add per-server MCP reconnect/enablement, bounded context browsing and cancellable OAuth sign-in with desktop remote callback forwarding.
- Inspect workspace changes through the CLI without running repository filters; handle sparse checkouts, staged-only changes, duplicate folder labels and partial results.
- Fix subscription startup hanging on the editor input pipe, early native success after tests, interrupted-turn success and completed command pipe retention.
- Recommend CLI 0.29.0 for every feature; keep protocol v6 with additive capability checks. See the upgrade guide for editor auto-update and VSIX pinning.

## 0.15.0 — 2026-09-06

- Render complete CommonMark with syntax-highlighted code, exact-source copy and safe file/source links. Group tool activity and separate successful final responses from commentary, failures and cancellation.
- Run durable goals across native and subscription routes with pause, resume, edit, delete, evidence review and optional token budgets. Preserve work time and restore saved active goals as paused.
- Refine the model menu and reasoning slider with DGC purple accents and host theme colors.
- Review initial staged files and workspace diffs safely; disclose large or failed change scans.
- Preserve rejected prompts and attachments, page saved history, restore tool details and batch streaming renders.
- Require CLI 0.28.0 / editor protocol v6. Harden file navigation, worker acknowledgements, subscription output and legacy effort settings.

## 0.14.1 — 2026-09-06

- Added the `objective /goal` composer action: selecting or submitting the suffix now preserves the full objective, tags it as a goal, persists it, and starts the turn with one Enter.
- Kept `/goal <objective>` and goal-state commands intact while ensuring an inline `/goal` mentioned inside ordinary prose is never misclassified.
- Replaced the extension's fixed black shell with Cursor/VS Code theme tokens for the sidebar, transcript, composer, controls, text, and overlays, with DGC color retained for focused product accents.
- Verified the goal and pinned-composer flow in a real VS Code host at wide and narrow widths across both dark and light host themes.

## 0.14.0 — 2026-09-06

- Added a composer-attached changed-files rail backed by live Git state, with addition/deletion totals and one-click native VS Code side-by-side review.
- Rebuilt the standing-goal surface as a timed composer rail with direct pause/resume, edit, and clear controls; `/goal <objective>` remains a tagged action that starts that exact objective.
- Reworked the editor hierarchy for compact tools, readable diffs, transcript cadence, and the model/reasoning composer while keeping DGC purple to restrained identity and focus accents.
- Made active-turn goal pause/clear cancellation-safe, bounded change review for binary, oversized, and symlinked files, and verified the complete UI at wide and narrow Cursor/VS Code panel widths.

## 0.13.0 — 2026-09-06

- Added DGC Ultra, the combined model/reasoning control, and a live activity row that follows the newest response instead of floating above a scrolled transcript.
- Made `/goal <objective>` persist a visible timed goal and immediately run that exact objective; pause, resume, edit, and clear remain available above the composer.
- Added the current thread title to the header with automatic first-prompt naming and click-to-rename behavior across new and resumed sessions.
- Made Artifact Stop a single acknowledgement-driven action with an explicit stopping/error state, eliminating white disabled controls and double-click shutdowns.
- Bounded hidden-reasoning exhaustion so every turn ends with a visible answer or an explicit saved-progress error instead of appearing to stop silently.

## 0.12.1 — 2026-09-04

- Rebuilt the protocol-v5 editor against the corrected DGC 0.26.2 cross-platform baseline.
- Kept settings and MCP changes acknowledgement-driven, rollback-safe, and identity-bound.
- Retained the polished goal controls, streaming status, tool cards, diffs, and long-running chat behavior.

## 0.12.0 — 2026-09-04

- Moved the CLI/editor contract to protocol v5 with explicit route state and complete reasoning-effort support.
- Made settings and MCP changes acknowledgement-driven, rollback-safe, and honest about partial failures.
- Bound remote MCP credentials to an exact server identity and tightened persisted command and URL validation.
- Polished goal controls, streaming status, tool cards, diffs, and long-running chat behavior.

## 0.11.0 — 2026-09-02

- Added standing-goal controls and plan feedback above the editor transcript.
- Refined structured tool cards, readable diffs, and correlated lifecycle status.
- Moved the CLI/editor contract to protocol v4 with stricter decision and cancellation handling.

## 0.10.0 — 2026-08-31

- **Subscription delegation in the editor.** Selecting a subscription (Claude Code / Codex / Qwen / Kimi /
  Copilot) now delegates editor chat turns to that vendor's own CLI — streaming thinking, tool cards, diffs,
  and the final answer into the panel, with exact per-session resume and correct cancellation.
- Hardening from an independent audit: delegated turns now honor DGC's permission mode (plan/default no
  longer run full-auto), vendor stream schemas are normalized so a broken run fails visibly instead of
  returning an empty success, cancellation kills the whole vendor process group, and sign-in status
  distinguishes missing / signed-out / CLI-managed keychain auth.

## 0.9.0 — 2026-08-30

- **Bring your own subscription.** A new Subscription section in Settings → Models lets you run each
  turn through your own Claude Code, Codex/ChatGPT, Qwen, Kimi, or GitHub Copilot plan via its
  official CLI — with an optional model and reasoning-effort override, and a live sign-in status.
  DGC never handles the vendor's tokens; it launches the official CLI, which owns auth and terms.
- Added dedicated searchable Skills and Documentation browsers, including loaded source precedence,
  instruction detail, explicit skill reload, and one-click `$skill` insertion without transcript
  pollution.
- Added a SecretStorage-backed MCP manager for local STDIO and remote bridge servers, with safe
  metadata persistence, status/tool inspection, edit/remove/reload flows, and typed protocol-v4
  management commands.
- Expanded editor parity with dedicated Permissions, Memory, Hooks, Plan, Artifact, Goal, Handoff,
  Retained Tasks, session naming, compaction, and command-menu palette entries.
- Reorganized in-panel settings into General, Models, Agents, Security, and Extensions, adding
  reasoning display, suggestions, sandbox/network, plan/artifact, tool-profile, and parallel-task
  controls while retaining the existing DGC mono/black/purple design.
- Added protocol, backend, webview, accessibility, and feature-manager regression coverage.
- Hardening pass before ship: the MCP subsystem-error notice renders as inert text instead of
  raw HTML; persisted MCP specs now reject inline-secret arguments (`--api-key`, `--token`,
  `-H`/`--header`, …) as well as env/URL credentials; and pausing a standing goal interrupts any
  in-flight turn rather than only relabeling it. Covered by new Python and webview tests.

## 0.8.1 — 2026-08-21

- Rides the **v0.20.0 harness**: far more robust editing (a tiered matcher that forgives a local model's near-misses, plus a `multi_edit` batch tool), a **universal thinking switch** that actually turns reasoning off on any provider, an over-thinking watchdog, and loop guards. Same panel — pointed at a smarter backend. Run `dgc update` (or reinstall) to get it.
- Docs polish.

## 0.8.0 — 2026-08-19

- **Artifacts in the panel.** When the agent serves a localhost preview with the new `artifact` tool, DGC now shows an **"Artifact ready"** card with the URL and an **Open in browser** button (plus **Stop** to shut the preview down and free its port). Powered by the CLI's `artifact` tool + `dgc-design` skill, so previews look intentional by default.

## 0.7.3 — 2026-08-19

- **Readable, wrapping option prompts.** When the agent asks you to choose, options now render as a stacked list of full-width rows that **wrap** (long options no longer overflow the card), each numbered, with the recommended one marked by an accent bar instead of an unreadable solid-purple fill.
- **Polished task list.** Todos now use `□` pending · `▶` in-progress (gold, bold) · `✓` done (green, struck through) · `✗` cancelled (red), under a `Tasks n/N` header.

## 0.7.2 — 2026-08-19

- **Fixed: your prompt vanishing after resuming a session.** A resumed session's history could arrive *after* you'd already sent a prompt (slow session load), and rendering it wiped the whole log — including your just-sent message — while the turn kept streaming. History now renders non-destructively, above any live prompt/turn.

## 0.7.1 — 2026-08-19

- **New Marketplace icon** — the current `///` + `DGC` brand mark (on black), replacing the old pixel-block logo. Matches vibedgc.com and the CLI.

## 0.7.0 — 2026-08-19

- **Publisher renamed to `vibedgc`** (matching vibedgc.com). The extension id is now **`vibedgc.dgc`**. The old `daguccicode.dgc` is deprecated — reinstall from Open VSX / the Marketplace / vibedgc.com.

## 0.6.5 — 2026-08-19

- **Update the CLI from the editor.** New command **DGC: Update CLI to Latest** runs the installer in a terminal (parity with the CLI's `/update`), then prompts you to restart the backend.
- Tracks CLI **v0.17.5**: the new dotted `///` welcome mark and the built-in update nudge.

## 0.5.0 — 2026-08-18

- **New logo mark.** The three-stripe DGC mark now sits before the `DGC` wordmark in the panel header — inline SVG, single purple, sized to the header.
- **Animated thinking indicator.** While the agent is working, the `working…` indicator shows the mark with its three stripes lighting up one-by-one, holding all three, then repeating (~1.2s loop, CSS-driven), replacing the braille spinner. Reduced-motion renders all three stripes lit and static.

## 0.4.0 — 2026-08-18

- **New look — mono + one purple accent.** The whole panel now matches the CLI and vibedgc.com: near-black canvas, neutral greys, a single purple (`#7C5CFF`) accent with a lavender glint, and **no** other colours. Diffs render **mono + purple** (added lines purple-tinted, removed lines faint) instead of green/red. A slim `DGC` header shows the current model; the composer has a purple `❯` prompt.
- **Per-tool glyphs.** Tool cards lead with the CLI's glyph set — `→` read · `✎` write/edit · `$` shell · `✱` search · `▸` other — and show the raw tool name.
- **Editor-context injection.** Every prompt now carries a compact `<editor-context>` block — the focused file (path + language), your open tabs, and the current selection (truncated to ~2KB) — so the agent grounds on what you're looking at. `/command` prompts are left untouched. No change to the DGC CLI is required.
- **One status-bar item** — `model · mode`, click to change model.
- Pasted / attached images are now forwarded to vision models.

## 0.3.0 — 2026-08-17

- **In-composer controls** — model, permission mode and thinking level now live in the prompt box: inline model menu, mode/thinking picker, native VS Code (codicon) icons, and a context-usage pill that compacts on click. **Shift+Tab** cycles permission modes.
- **In-panel Settings page** (gear icon) — edit provider / host / API key / model, sub-agent model + host, fallback model + host, permission mode, thinking level and context size, all live. The same settings are also exposed as native VS Code settings (Settings UI → DGC), which override the CLI config when set.
- **Sub-agent model/host selection** — point the `task` tool's sub-agents at a different model or host from the settings.
- **Session resume** now renders the full transcript.

## 0.2.0

- **Markdown** rendering in responses (headings, bold, lists, code blocks with copy).
- **`@file` mentions** — type `@` in the composer to attach workspace files.
- **`/` slash-commands** — type `/` for model, connect, mode, thinking, resume, new, compact, clear.
- **Open file** from tool and diff cards.
- **Session resume** — `DGC: Resume Session` (and the panel toolbar).
- **Status bar** — model + permission mode, click to change.
- Fixed the self-hosted update-check (Cloudflare requires a User-Agent).

## 0.1.0

- First release. Chat panel (Webview) that drives the DGC CLI's `dgc serve` headless backend.
- Streaming text + thinking indicator, tool cards, inline diffs.
- Native QuickPicks for model, provider, permission mode, and thinking level.
- Inline permission prompts, plan-mode approval, options prompts.
- Works in both VS Code and Cursor.

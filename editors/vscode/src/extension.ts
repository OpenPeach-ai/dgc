import * as vscode from "vscode";
import { useLinkPreviewFolder } from "./linkPreview";
import { DgcViewProvider } from "./panel";
import { SessionTabs } from "./sessionTabs";
import { ChatDGC } from "./chatdgc";
import { Artifacts, ArtifactNotice } from "./artifacts";
import { checkForExtensionUpdates } from "./extensionupdate";
import { resolveDgcExecutable } from "./configuration";
import { heldCliTerminalOptions, updateCliWithProgress } from "./cliupdate";
import { hiddenWslDistro, keepWslZone, wslCli } from "./wslSetup";
import { setEditorEnv } from "./backend";
import { notesOf } from "./notes";
import { NoteTabs, notesEnv } from "./notesTab";
import { rememberDownloadsIn } from "./download";

export function activate(context: vscode.ExtensionContext): void | object {
  if (vscode.workspace.isTrusted === false) {
    void vscode.window.showWarningMessage(
      "DGC is disabled in Restricted Mode. Trust this workspace before starting the coding agent.");
    return;
  }
  // A remote window (SSH, WSL, a container): its browser is on another computer, so a plugin sign-in waits longer.
  // Which window this is: its own session tabs are never "another DGC window" to each other (dgc/peers.py user_line).
  setEditorEnv({ DGC_EDITOR_REMOTE: vscode.env?.remoteName || undefined, DGC_EDITOR_WINDOW: vscode.env?.sessionId || undefined });
  // (A download's Save dialog starts in the folder of the last one: src/download.ts.)
  rememberDownloadsIn(context.globalState);
  // On Windows: DGC's distro keeps this editor's time zone (a Pip's routine at its hour; src/wslSetup.ts). Never waits.
  { const distro = hiddenWslDistro(); if (distro) { void keepWslZone(distro, { appendLine: (text) => console.log(text) }); } }
  // A link's preview card keeps what it read for a day in the extension's own folder (src/linkPreview.ts).
  try { useLinkPreviewFolder(vscode.Uri.joinPath(context.globalStorageUri, "link-previews").fsPath); } catch { /* in memory only */ }
  const provider = new DgcViewProvider(context);
  // Artifacts: everything DGC makes that you keep, opened from any chat's cards and the Library, answered by the side
  // bar's dgc serve (as ChatDGC is) whichever chat made them.
  const artifacts = new Artifacts(context);
  provider.useArtifacts(artifacts, true);
  // The "Open" pop-up: one notification when a turn makes or updates something you keep (src/artifactNotice.ts).
  const madeNotice = new ArtifactNotice(context, artifacts);
  context.subscriptions.push(artifacts.listen((message) => madeNotice.heard(message)));
  // Notes (Home's Notes card): a note opens wide in an editor tab of its own, on the same notes; and what Notes asks of
  // the editor (the Save dialog for an export, the clipboard, the browser for a link) is given here.
  const noteTabs = new NoteTabs(context, notesOf(context));
  notesOf(context).env = notesEnv(noteTabs);
  // #3: the side bar is the Sessions home, and each session opens in an editor tab of its own.
  const tabs = new SessionTabs(context, provider, (init) => {
    const tab = new DgcViewProvider(context, init);
    tab.useArtifacts(artifacts, false);
    return tab;
  });
  provider.useSessionsHome(tabs);
  // A Pip chat's own tab comes back after a window reload, as Work's and ChatDGC's do (user test round 2, R1).
  context.subscriptions.push(vscode.window.registerWebviewPanelSerializer("dgc.pipChat", {
    deserializeWebviewPanel: async (panel: vscode.WebviewPanel, state: unknown) => { provider.restorePipChat(panel, state); },
  }));
  // ChatDGC: chats of their own, in editor tabs, on the side bar's dgc serve; the home lists them.
  const chatdgc = new ChatDGC(context);
  chatdgc.useArtifacts(artifacts);
  // A chat's document opens beside the chat that is showing it, by itself: that one needs no pop-up. A widget made
  // while no tab shows its chat is offered there.
  madeNotice.opensByItself = (message) => message?.surface === "chat" && message?.artifact?.type === "doc" && chatdgc.showsChat(String(message.conversation_id || ""));
  chatdgc.useMadeNotice(madeNotice);
  provider.useChatDGC(chatdgc);
  // The chat a palette command acts on: the tab you last worked in. `chat` opens a new session's tab
  // when none is open, for commands that put something in a chat; `current` falls back to the side
  // bar for the ones that only change a setting.
  const chat = () => tabs.current() ?? tabs.open("");
  const current = () => tabs.current() ?? provider;
  const every = () => [provider, ...tabs.all()];
  let commandPath = resolveDgcExecutable().command;

  const runCliInTerminal = (subcommand: "update" | "export-training" | "notes"): boolean => {
    if (vscode.workspace.isTrusted === false) {
      void vscode.window.showWarningMessage(
        "DGC is disabled in Restricted Mode. Trust this workspace before running the CLI.");
      return false;
    }
    const executable = resolveDgcExecutable();
    if (executable.ignoredWorkspaceOverride) {
      void vscode.window.showWarningMessage(
        "DGC ignored a workspace-level dgc.command override. Configure the executable in User Settings.");
    }
    // Launch an exact executable/argv pair. Interpolating a configurable path into shell text would
    // allow metacharacters in that setting to execute an unrelated command.
    // `update` also carries the install's own location and DGC_SKIP_EXTENSION (see
    // updateTerminalOptions): without the latter, the installer run from this terminal would
    // reinstall the published .vsix over the extension that is running it.
    // Every one of these prints its result and exits, and a terminal whose process has exited is
    // closed at once: the output has to be held on screen until it has been read.
    if (subcommand === "update") {
      // It reports its own progress and outcome, in step with the terminal.
      void updateCliWithProgress(executable.command, () => { for (const each of every()) each.restart("manual CLI update"); });
      return true;
    }
    // Under hidden WSL, the DGC in its distro, in this workspace's folder.
    const routed = wslCli([subcommand], vscode.workspace.workspaceFolders?.[0]?.uri.fsPath);
    const exe = routed?.executable ?? executable.command;
    const argv = (args: string[]) => routed?.args ?? args;
    const term = vscode.window.createTerminal(subcommand === "notes"
        ? heldCliTerminalOptions(exe, argv(["notes"]), "DGC notes",
          "Those are this project's context notes.", "DGC notes failed")
        : heldCliTerminalOptions(exe, argv(["export-training"]), "DGC export-training",
          "Export finished.", "DGC export-training failed"));
    term.show();
    return true;
  };

  context.subscriptions.push(
    // The same chat, offered in the activity bar and in the secondary sidebar. VS Code binds a
    // container to exactly one location, so a second container is how a view can live in both;
    // the provider keeps a single conversation and follows whichever one the user opens.
    vscode.window.registerWebviewViewProvider("dgc.chat", provider, {
      webviewOptions: { retainContextWhenHidden: true },
    }),
    vscode.window.registerWebviewViewProvider("dgc.chatSecondary", provider, {
      webviewOptions: { retainContextWhenHidden: true },
    }),
    tabs.register(),
    tabs,
    noteTabs.register(),
    noteTabs,
    chatdgc.register(),
    chatdgc,
    artifacts.register(),
    artifacts,
    vscode.commands.registerCommand("dgc.openArtifacts", () => chatdgc.openLibrary("artifacts")),
    provider,
    vscode.commands.registerCommand("dgc.focus", () => provider.focus()),
    vscode.commands.registerCommand("dgc.openCommandMenu", () => chat().openCommandMenu()),
    vscode.commands.registerCommand("dgc.newSession", () => { tabs.open(""); }),
    vscode.commands.registerCommand("dgc.newChatDGC", () => chatdgc.open("")),
    chatdgc.canvasContext(),
    vscode.commands.registerCommand("dgc.chatdgcCanvasAsk", () => chatdgc.canvasAsk()),
    vscode.commands.registerCommand("dgc.chatdgcCanvasShortcut", () => chatdgc.canvasShortcut()),
    vscode.commands.registerCommand("dgc.chatdgcCanvasVersions", () => chatdgc.canvasVersions()),
    vscode.commands.registerCommand("dgc.chatdgcCanvasDownload", () => chatdgc.canvasDownload()),
    vscode.commands.registerCommand("dgc.chatdgcCanvasMarkdown", () => chatdgc.canvasSwitch(false)),
    vscode.commands.registerCommand("dgc.chatdgcCanvasFormatted", () => chatdgc.canvasSwitch(true)),
    vscode.commands.registerCommand("dgc.newParallelChat", () => { tabs.open(""); }),
    vscode.commands.registerCommand("dgc.newChatInFolder", () => chat().newChatInFolder()),
    vscode.commands.registerCommand("dgc.switchChat", () => chat().pickChat()),
    vscode.commands.registerCommand("dgc.selectModel", () => current().selectModel()),
    vscode.commands.registerCommand("dgc.connect", () => current().connect()),
    vscode.commands.registerCommand("dgc.setMode", () => current().setMode()),
    vscode.commands.registerCommand("dgc.cycleMode", () => current().cycleMode()),
    vscode.commands.registerCommand("dgc.setThinking", () => current().setThinking()),
    // What to add is read from the editor in front of you first: with no session tab open, `chat()`
    // opens one, and that tab is then what is in front.
    vscode.commands.registerCommand("dgc.addSelection", () => {
      const selection = DgcViewProvider.selectionToAdd();
      if (selection) { chat().attachSelection(selection); }
    }),
    vscode.commands.registerCommand("dgc.addFile", (uri?: vscode.Uri, uris?: vscode.Uri[]) => {
      const files = DgcViewProvider.filesToAdd(uri, uris);
      if (files.length) { chat().attachFiles(files); }
    }),
    vscode.commands.registerCommand("dgc.restart", () => current().restart("command DGC: Restart Backend")),
    vscode.commands.registerCommand("dgc.resume", () => provider.resume()),
    vscode.commands.registerCommand("dgc.rewind", () => chat().rewind()),
    vscode.commands.registerCommand("dgc.nameSession", () => chat().nameSession()),
    vscode.commands.registerCommand("dgc.openSkills", () => chat().openSkills()),
    vscode.commands.registerCommand("dgc.openMcp", () => chat().openMcp()),
    vscode.commands.registerCommand("dgc.openDocs", () => chat().openDocs()),
    vscode.commands.registerCommand("dgc.openPermissions", () => chat().openPermissions()),
    vscode.commands.registerCommand("dgc.openMemory", () => chat().openMemory()),
    vscode.commands.registerCommand("dgc.openHooks", () => chat().openHooks()),
    vscode.commands.registerCommand("dgc.viewPlan", () => chat().runEditorAction("viewPlan")),
    vscode.commands.registerCommand("dgc.artifacts", () => chat().runEditorAction("artifacts")),
    vscode.commands.registerCommand("dgc.goal", () => chat().runEditorAction("goal")),
    vscode.commands.registerCommand("dgc.handoff", () => chat().runEditorAction("handoff")),
    vscode.commands.registerCommand("dgc.retainedTasks", () => chat().runEditorAction("retainedTasks")),
    vscode.commands.registerCommand("dgc.compact", () => chat().runEditorAction("compact")),
    vscode.commands.registerCommand("dgc.updateExtension", () => checkForExtensionUpdates(context, true)),
    vscode.commands.registerCommand("dgc.updateCli", () => {
      // Keep installer failures readable and reconnect after a successful CLI update.
      runCliInTerminal("update");
    }),
    vscode.commands.registerCommand("dgc.openNotes", () => {
      // The trace is a CLI surface, so the editor shows it by running the CLI — the same shape as
      // Update CLI and Export Training. A dedicated panel browser would need a protocol event, and
      // a second lockstep upgrade so soon after v7 costs users more than the browser is worth.
      if (runCliInTerminal("notes")) {
        void vscode.window.showInformationMessage(
          "Showing this project's context notes — see the terminal. The agent can also search them itself.");
      }
    }),
    vscode.commands.registerCommand("dgc.exportTraining", () => {
      // parity with the CLI's /export-training: run the read-only exporter in a terminal so its
      // full scrubbed-JSONL summary is visible; the subcommand writes ./dgc-training.jsonl.
      if (runCliInTerminal("export-training")) {
        vscode.window.showInformationMessage(
          "Exporting your DGC sessions as scrubbed fine-tuning JSONL — see the terminal.");
      }
    }),
    vscode.commands.registerCommand("dgc.openPips", () => provider.openPips()),
    // "What's New" (the DGC view's ⋯ menu): the side bar comes forward and shows the dialog again.
    vscode.commands.registerCommand("dgc.whatsNew", async () => {
      try { await vscode.commands.executeCommand("dgc.focus"); } catch { /* the view is shown as it is */ }
      provider.showWhatsNew();
    }),
    // "DGC: New Note" (no key of its own): the side bar comes forward on Home with a new note open in Notes.
    vscode.commands.registerCommand("dgc.newNote", async () => {
      try { await vscode.commands.executeCommand("dgc.focus"); } catch { /* the view is shown as it is */ }
      provider.newNote();
    }),
    vscode.commands.registerCommand("dgc.settings", () => provider.openSettings()),
    // The status line's `Router 9/11`: Settings -> Models, at DGC Router.
    vscode.commands.registerCommand("dgc.routerSettings", () => provider.openSettings("router")),
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration("dgc.command")) {
        // The backend is the configured executable; a new path used to take effect only on the
        // next window reload. Restart only when the path DGC resolves actually changed: the event
        // also fires for a workspace-scope edit DGC ignores (an agent or a checkout rewriting
        // .vscode/settings.json), and restarting on that killed the turn for nothing.
        const next = resolveDgcExecutable().command;
        if (next !== commandPath) {
          commandPath = next;
          for (const each of every()) each.commandPathChanged();
          return;
        }
      }
      if (e.affectsConfiguration("dgc")) { for (const each of every()) each.applyNativeSettings(); }
    }),
    vscode.workspace.onDidChangeWorkspaceFolders(() => { for (const each of every()) each.workspaceRootsChanged(); }),
  );

  checkForExtensionUpdates(context).catch(() => { /* never raise into activate */ });
  const testToken = process.env.DGC_EXTENSION_TEST_TOKEN;
  if (testToken) {
    return Object.freeze({
      testOnlyWebviewMessage: (token: string, message: any) =>
        provider.testOnlyWebviewMessage(token, message),
      testOnlyPostedMessages: (token: string) => provider.testOnlyPostedMessages(token),
      // The session tab palette commands act on (#3), or the side bar's chat when none is open.
      testOnlyTabPostedMessages: (token: string) => (tabs.current() ?? provider).testOnlyPostedMessages(token),
    });
  }
}

export function deactivate(): void { /* provider disposal handled by subscriptions */ }

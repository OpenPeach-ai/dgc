import * as vscode from "vscode";
import { trashFile } from "./trash";
import { createHash } from "crypto";
import { mkdtempSync, rmSync } from "fs";
import { tmpdir } from "os";
import { dirname, join } from "path";
import { FILE_ACTS, fileKind, projectFileAct } from "./fileActs";
import { CANVAS_DOC_VIEW, CanvasDocEditor } from "./canvasDoc";
import { tabIcon } from "./tabIcon";
import { keepRunningAfterClose } from "./closingTab";
import { holderFacts, holderLine, type HolderLine } from "./holderWords";
import type { Dictation, DictationOwner, ReadAloud } from "./voice";
import { mcpAppsHost } from "./mcpApps";
import { ARTIFACT_ID, formatLabel, forwardedArtifactPage, outputChoice, type Artifacts } from "./artifacts";
import { allowFromJobs, handleVideoMessage, videoPathAllowed, VIDEO_MESSAGES } from "./videoHost";
import { onPicturesSetting, pictureFoldsMessage, picturesFolded, rememberPictureFold } from "./pictureFolds";
import { sessionIcon, dockOf, type DockPin } from "./dock";
import { openCodePreview } from "./codePreview";
import { promises as fs } from "fs";
import { downloadBytes, downloadFile, downloadMade, DOWNLOAD_MESSAGE, takeSave, type DownloadPage } from "./download";
import { handleLinkPreview, LINK_PREVIEW_MESSAGE } from "./linkPreview";
import { displayMentions, workspaceFiles } from "./mentionsHost";

/**
 * ChatDGC in the editor: a chat tab of its own (one conversation each) and the home's Chat list.
 *
 * Chats are the process's, not a session's (dgc/chatdgc): the same list in every folder. They ride
 * on the side bar's `dgc serve`, the process whose handshake already gave it your model settings
 * and keys, and every `chatdgc_*` event that process sends comes here (DgcViewProvider routes them
 * before any session sees them). The process is asked for afresh on every send: a restarted side bar
 * has a new one, and a retired one must never be started again.
 */
export const CHATDGC_EDITOR = "dgc.chatdgcEditor";
export const CHATDGC_LIBRARY = "dgc.chatdgcLibrary";
/** What the side bar's Library tab may ask of the Library's host: all the Library's editor tab asks (they are one
 *  module, media/library.js), but a pin, which the side bar's own dock answers, and a maker's name and the settings,
 *  which the side bar opens itself. */
const SIDE_LIBRARY = new Set(["ready", "list", "image", "open", "use", "save", "saveToProject", "toProject", "remove",
  "artifactList", "artifactOpen", "artifactExport", "artifactRemove", "widgets", "widgetOpen", "widgetChat", "widgetRemove",
  "workImages", "workImage", "workImageOpen", "workImageReveal", "workImageSave", "workImageToProject",
  "videoList", "videoOpen", "videoReveal", "videoSave", "itemAct", "itemCopied", "charts", "workFiles", "workFilePic",
  "favorites", "favorite"]);
/** What can be a Favorite: every kind of thing the Library lists (dgc/favorites.py KINDS). */
const FAVORITE_KINDS = new Set(["artifact", "widget", "chart", "image", "video", "file", "workfile"]);
/** An item's menu in the Library (media/library.js): the eight things an item can be asked to do. */
const ITEM_ACTS = new Set(["open", "editor", "save", "copy", "path", "reveal", "rename", "remove"]);
/** The most an image may weigh to be handed to the page for the clipboard. */
const MAX_COPY_IMAGE = 20 * 1024 * 1024;
/** The Library's tabs, as a "view" the host may open it on. */
const LIBRARY_VIEWS = new Set(["artifacts", "artifacts-work", "widgets", "images", "videos", "files"]);
const LIBRARY_KINDS = new Set(["image", "pdf", "document", "spreadsheet", "presentation", "code", "text"]);
const ATTACHMENT_ID = /^att_[a-f0-9]{32}$/;
/** An image DGC made in Work: a picture file DGC saved (images_library), previewed up to this size. */
const WORK_IMAGE = /\.(png|jpe?g|webp|gif)$/i;
/** A picture attached in a Work session, as DGC hands it back: one of the picture kinds a page may draw, and no larger
 *  than a session keeps. */
const WORK_PICTURE_DATA = /^data:image\/(png|jpeg|gif|webp|bmp);base64,([A-Za-z0-9+/=]+)$/;
const MAX_WORK_PICTURE = 48 * 1024 * 1024;
const MAX_WORK_THUMB = 8 * 1024 * 1024;
const CONVERSATION_ID = /^chat_[a-f0-9]{32}$/;
const MESSAGE_ID = /^msg_[a-f0-9]{32}$/;
const PROJECT_ID = /^proj_[a-f0-9]{32}$/;
const PROJECT_COLORS = ["purple", "blue", "teal", "green", "yellow", "orange", "red", "pink", "gray"];
const THINKING = new Set(["off", "low", "medium", "high", "xhigh"]);
const SEARCH = new Set(["off", "auto", "on"]);
const MAX_TEXT = 1_000_000;
const TITLE_CHARS = 40;
const HOME_FIRST = 6;          // the home shows a few chats; "Show more" pages on
const HOME_PAGE = 50;
const MAX_REQUESTS = 512;
const MAX_ATTACHMENTS = 10;      // what a backend that doesn't say takes (ready.capabilities.chatdgc.attachments)
/** What one send may carry inline (pasted images and text), under the 4 MiB command frame; a picked file
 *  goes by its path and costs the frame nothing. */
const MAX_INLINE_CHARS = 3_000_000;
/** What a tab may not do while another window's DGC writes to its chat: anything that changes the chat. */
const READ_ONLY_REFUSES = new Set(["send", "continue", "edit", "regenerate", "version", "answer", "compact", "summary", "carry",
                                   "branch", "research", "researchStart", "steer", "stop", "draftEdit", "actionRun",
                                   "actionHand", "actionDismiss", "widgetRemove", "folderPick", "folderSet", "workBrief"]);
/** A folder as the backend names one (chatdgc_folder): a full path, or "" for none. */
const MAX_FOLDER_CHARS = 4096;
/** Continue in Work's brief: the chat summarized (a model's words), for a Work prompt box. */
const MAX_BRIEF_CHARS = 200_000;

/** What ChatDGC needs of the side bar: its process, and its home's webview. */
/** What a job's card may ask of Pips from a ChatDGC tab (Pips API 111): read the job, start or decline it, and its change. */
const PIP_JOB_COMMANDS = new Set(["get_pip_job", "start_pip_job", "decline_pip_job", "get_pip_project_change",
  "apply_pip_project_change", "discard_pip_project_change", "undo_pip_project_change"]);

export interface ChatDGCHost {
  /** "sent"; "starting" while its process comes up (sent again once it's ready); "old_cli" when it
   *  has no ChatDGC. */
  chatdgcSend(cmd: Record<string, unknown>): "sent" | "starting" | "old_cli";
  chatdgcModels(providerId?: string): Promise<{ ids: string[]; current: string; providerId?: string; defaultId?: string; profiles?: any[]; noProvider?: boolean; listError?: string; cli?: { versions: Record<string, string>; fixed: string[] }; host?: { name: string; mark: string; badge: string } }>;
  /** What a connection's provider says each of its models can do ("" the host DGC is on): {model: {thinks, images,
   *  tools}}, names only (src/modelcaps.ts). */
  chatdgcModelCaps?(providerId: string): Promise<Record<string, { thinks?: boolean; images?: boolean; tools?: boolean }>>;
  /** A file link in a reply: in the chat's own folder, else the window's. */
  chatdgcOpenFile?(path: string, line?: number, endLine?: number, folder?: string): Promise<void>;
  /** Resolve a saved native provider just before a model turn; its key never enters chat storage. */
  chatdgcProviderRoute?(model: string): Promise<Record<string, string>>;
  postHome(message: Record<string, unknown>): void;
  /** Settings at a section (Memory, from "Manage memory" under a reply). */
  openSettings?(section: string): void;
  /** The usage meter (0.52, src/usageLimits.ts): what a chat's model draws on and what that reported, by the model's
   *  value (`provider:<id>:<model>`, `subscription:<engine>…`, or the host's own); its page by name; and a call on
   *  every new report. */
  usageFor?(model: string, fresh?: boolean): Promise<Record<string, unknown>>;
  openUsagePage?(source: unknown, page: unknown): Promise<void>;
  watchUsage?(changed: () => void): { dispose(): void };
  /** ChatGPT · your plan's Connect from a chat's model picker (its steps said as planConnecting); Cancel. */
  connectPlan?(say: (message: Record<string, unknown>) => void, id?: string): Promise<boolean>;
  cancelPlanConnect?(): void;
  /** Who made a Library item, pressed in the Library's editor tab: that Work session in its tab, or that Pip's chat. */
  openMaker?(maker: { kind: string; id: string; name: string }): void;
  /** What its backend offers ChatDGC (ready.capabilities.chatdgc), or {} before it's ready. */
  chatdgcOffers?(): Record<string, unknown>;
  /** ChatDGC's context window, for every chat: one of CHATDGC_WINDOWS its backend offers. */
  chatdgcSetWindow?(preset: string): void;
  /** Dictation for every message box (src/voice.ts): recorded on the computer you're at, written down by the model
   *  Settings -> Voice chose. One box records at a time. */
  dictation?(): Dictation | undefined;
  /** Reading a reply aloud, one at a time across the window. */
  readAloud?(): ReadAloud | undefined;
  /** A plugin's logo by its id (a data: URI), for a reply's "Used Aave" line; "" when it has none. */
  pluginLogo?(plugin: string): string;
  /** Its process keeps a ChatDGC reply running when the window goes (set_detach_chatdgc): a tab closed mid-reply
   *  is then asked whether to keep it running. */
  chatdgcKeepsRunning?(): boolean;
  /** Its process holds the chats this window shows, one window writing to a chat at a time, and moves one with
   *  Open here (ready.capabilities.detach.chatdgc_open_here, on a backend that opted in with set_detach_chatdgc). */
  chatdgcOpenHere?(): boolean;
  /** Continue in Work: a Work session in `folder`, in a tab of its own, with `brief` in its prompt box, unsent. False
   *  when it didn't open (the person said no to a folder outside the window's). */
  openWork?(folder: string, brief: string): Promise<boolean>;
  /** Its backend draws plugins' cards in ChatDGC's replies (ready.capabilities.mcp_apps, MCP Apps). */
  mcpAppsOffered?(): boolean;
  /** Its backend lists every image DGC made (images_library, 0.51): the Library shows Work's beside ChatDGC's. */
  imagesOffered?(): boolean;
  imagesLibrary?(cmd: Record<string, unknown>): Promise<any>;
  /** Its backend lists what you attached in Work sessions (ready.capabilities.session_attachments, 16 Nov): the
   *  Library's Files shows them. `sessionAttachments` lists (list_session_attachments), `sessionAttachment` gives one
   *  back by the session file and the id its listing gave (get_session_attachment). */
  sessionAttachmentsOffered?(): boolean;
  sessionAttachments?(cmd: Record<string, unknown>): Promise<any>;
  sessionAttachment?(path: string, id: string): Promise<any>;
  /** Its backend keeps the Library's favorites (ready.capabilities.favorites, 0.52): `favorites` reads the list
   *  (favorites_list) or, with an item, stars it or takes its star off (favorites_set); both answer the whole list,
   *  `{ items: [{ kind, id, at }] }`. Rejects when DGC refuses the item. */
  favoritesOffered?(): boolean;
  favorites?(change?: { kind: string; id: string; on: boolean }): Promise<any>;
  /** Its backend makes videos (ready.capabilities.videos, 0.51): a card's Stop, and the Library's Videos. */
  videosOffered?(): boolean;
  videosStop?(job: string): Promise<Record<string, unknown> | undefined>;
  videosLibrary?(cmd: Record<string, unknown>): Promise<any>;
  /** ChatDGC's own mods (surface "chat"): what its backend offers (ready.capabilities.mods), and a page's request of
   *  them (media/mods.js), answered through `answer` when it couldn't be sent. */
  chatdgcMods?(): { version: number; offers?: number } | undefined;
  chatdgcModsSend?(message: Record<string, unknown>, answer: (ev: any) => void): boolean;
  /** A job's card (Pips API 111): one Pips control through the window's Pips channel, its result or DGC's words. */
  pipJob?(type: string, fields: Record<string, unknown>): Promise<any>;
  /** Open its chat, from a job's card: that Pip's chat in a tab of its own. */
  openPipChat?(pip: { id: string; name: string; pip_type: string }, conversation?: { id: string }): void;
}


/** Every video card's file in an event (a card's update, a chat opened, a reply sent again): its player may read it. */
function allowChatVideos(value: any, depth = 0): void {
  if (!value || typeof value !== "object" || depth > 6) return;
  if (Array.isArray(value)) { for (const item of value.slice(0, 400)) allowChatVideos(item, depth + 1); return; }
  if (value.kind === "video") {
    allowFromJobs(value.job_view);
    allowFromJobs(value.video);
    return;
  }
  for (const key of ["action", "actions", "message", "messages", "chat"]) {
    if (value[key]) allowChatVideos(value[key], depth + 1);
  }
}

interface Tab {
  panel: vscode.WebviewPanel;
  /** The icon its tab shows now (its blob, or ChatDGC's mark), so the same one is never set twice. */
  iconSaid?: string;
  /** This tab's box, as dictation knows it. */
  mic: DictationOwner;
  conversation: string;
  temporary: boolean;
  summary?: any;
  /** Commands held while the process starts. */
  held: Record<string, unknown>[];
  opened: boolean;
  /** Messages for the page once its chat has opened (one sent from a canvas, before the tab was ready). */
  waitingSend?: Record<string, unknown>[];
  /** A project's page (a new chat in that project), until it's sent. */
  project?: string;
  /** Files this tab's picker returned: the only paths a send may name, so a page can never have the
   *  backend read a file the user didn't choose. */
  picked: Set<string>;
  /** Library files chosen for this tab ("<chat or project>/<file>"), the only ones a send may copy. */
  pickedLibrary?: Set<string>;
  /** A Library file to attach once the tab has its chat (Use in a new chat). */
  waitingAttach?: Record<string, unknown>[];
  /** Its chat is held by another window's DGC (chatdgc_held): shown read-only, as last saved, with Open here.
   *  "moved": this window had it, and another took it. */
  elsewhere?: { state: "elsewhere" | "moved"; pid?: number; note?: HolderLine };
  /** Opened to be taken here at once (Settings › Running sessions › Open): its first ask is chatdgc_open_here. */
  take?: boolean;
  /** The folder its chat reads, as the process last said (chatdgc_folder): where the picker starts next time. */
  folder?: string;
  /** The model its page last said it is on, for the usage meter (usageFor). */
  usageModel?: string;
}

type Asker = { tab?: Tab; home?: boolean; kind: string; project?: string; libraryPanel?: vscode.WebviewPanel; path?: string; offset?: number;
               widgetPanel?: vscode.WebviewPanel;
               // An answer awaited (made): what the process said, or why it couldn't.
               done?: (ev: any) => void; failed?: (message: string) => void };

export function chatTitle(text: string): string {
  const flat = String(text || "").replace(/\s+/g, " ").trim();
  if (!flat) return "New chat";
  return flat.length > TITLE_CHARS ? `${flat.slice(0, TITLE_CHARS - 1).trimEnd()}…` : flat;
}

const CANVAS_ID = /^cv_[a-f0-9]{16}$/;

/** A widget's field as its page keeps it: by its place among the page's fields (and its id when it has one), a value
 *  or, for a checkbox or radio button, whether it's checked. */
export type WidgetField = { i: number; id: string; v?: string; c?: boolean };
const WIDGET_STATE_KEY = "dgc.chatdgcWidgetFields";
const MAX_WIDGET_STATES = 60;
const MAX_WIDGET_FIELDS = 200;

export function widgetName(title: unknown): string {
  return String(title || "Interactive").replace(/\s+/g, " ").trim().slice(0, 60) || "Interactive";
}
const escapeHtml = (text: string) => text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));

/** A widget page's fields as it said them, or null: anything else in it is dropped, and too much is refused. */
export function widgetFields(value: unknown): WidgetField[] | null {
  if (!Array.isArray(value) || value.length > MAX_WIDGET_FIELDS) return null;
  const out: WidgetField[] = [];
  for (const f of value) {
    if (!f || typeof f !== "object" || !Number.isInteger(f.i) || f.i < 0 || f.i >= MAX_WIDGET_FIELDS) return null;
    const id = typeof f.id === "string" ? f.id.slice(0, 100) : "";
    if (typeof f.c === "boolean") out.push({ i: f.i, id, c: f.c });
    else if (typeof f.v === "string" && f.v.length <= 2000) out.push({ i: f.i, id, v: f.v });
    else return null;
  }
  return JSON.stringify(out).length <= 64_000 ? out : null;
}

/** Which widget a tab shows, kept by VS Code with the tab so it opens again after a restart. */
export type WidgetRef = { id: string; chat: string; title: string };
export const CHATDGC_WIDGET = "dgc.chatdgcWidget";
/** An event for ChatDGC rather than a session: every chatdgc_* one, and a breakdown of a chat's window (one of a
 *  session's carries no conversation). */
export function isChatdgcEvent(ev: { type?: unknown; conversation_id?: unknown } | null | undefined): boolean {
  const type = typeof ev?.type === "string" ? ev.type : "";
  return type.startsWith("chatdgc_") || (type === "context_breakdown" && typeof ev?.conversation_id === "string" && !!ev.conversation_id);
}

/** ChatDGC's own mods' frames (surface "chat"), and the answers to its pages' requests of them (their request ids). */
export function isChatdgcModsEvent(ev: { type?: unknown; surface?: unknown; request_id?: unknown } | null | undefined): boolean {
  const type = typeof ev?.type === "string" ? ev.type : "";
  if (["mods", "mod_ui", "mod_toast", "mod_offer"].includes(type)) return ev?.surface === "chat";
  return (type === "mod_result" || type === "command_rejected") && String(ev?.request_id || "").startsWith("chatdgc-mods-");
}

/** The commands that run a chat's reply: they carry its provider's route, and its fallback (D14). */
const CHAT_TURNS = ["chatdgc_send", "chatdgc_continue", "chatdgc_edit", "chatdgc_regenerate",
  "chatdgc_answer", "chatdgc_research", "chatdgc_research_start", "chatdgc_action",
  "chatdgc_compact", "chatdgc_carry", "chatdgc_work_brief", "chatdgc_wake"];

/** ChatDGC's context window presets, as main DGC's sizes run (a backend offers the ones it takes). */
export const CHATDGC_WINDOWS = ["8k", "16k", "32k", "64k", "128k", "256k", "512k", "1m", "max"];
const WIDGET_ID = /^wg_[a-f0-9]{16}$/;

/** A widget's page: the model's HTML under a policy that loads nothing from anywhere and runs only its own inline
 *  code; network and peer-connection APIs gone before it runs; the theme's colours as CSS variables. */
export function widgetDocument(html: string, fields?: WidgetField[], ref?: WidgetRef): string {
  // JSON in an inline script: nothing in it can close the script or end a line.
  const inline = (value: unknown) => JSON.stringify(value).replace(/</g, "\\u003c").replace(/\u2028/g, "\\u2028").replace(/\u2029/g, "\\u2029");
  // The editor's own colours (a webview has them as --vscode-* variables), so it follows the theme as it changes. They
  // win over a page's own (a model often writes light ones, and prefers-color-scheme in a webview is the system's,
  // not VS Code's); color-scheme follows VS Code's theme too, for the form controls.
  const vars = "--bg:var(--vscode-editor-background)!important;--text:var(--vscode-editor-foreground)!important;"
    + "--muted:var(--vscode-descriptionForeground)!important;--accent:var(--vscode-button-background)!important;"
    + "--border:var(--vscode-panel-border,var(--vscode-widget-border,#80808059))!important;"
    + "--surface:var(--vscode-sideBar-background,var(--vscode-editorWidget-background))!important";
  const kind = (k: string) => `:root:has(>body[data-vscode-theme-kind="${k}"])`;
  const scheme = `${kind("vscode-light")},${kind("vscode-high-contrast-light")}{color-scheme:light}`
    + `${kind("vscode-dark")},${kind("vscode-high-contrast")}{color-scheme:dark}`;
  const guard = `(function(){for(const k of ["RTCPeerConnection","webkitRTCPeerConnection","RTCDataChannel","WebSocket","EventSource","Worker","SharedWorker","fetch","XMLHttpRequest"]){try{Object.defineProperty(window,k,{value:undefined,configurable:false,writable:false})}catch(e){}}`
    // A widget whose code fails says so, in the widget (to no one else): otherwise it just sits there showing dashes.
    + `function bar(m){try{var b=document.getElementById("dgc-widget-error");if(!b){b=document.createElement("div");b.id="dgc-widget-error";`
    + `b.setAttribute("role","alert");b.style.cssText="position:fixed;left:0;right:0;bottom:0;z-index:2147483647;padding:8px 12px;`
    + `font:12px/1.4 system-ui,sans-serif;background:var(--vscode-inputValidation-errorBackground,#5a1d1d);color:var(--vscode-foreground,#fff);`
    + `border-top:1px solid var(--vscode-inputValidation-errorBorder,#be1100)";(document.body||document.documentElement).appendChild(b)}`
    + `b.textContent="This widget hit an error, so it may not work: "+String(m||"unknown error").slice(0,240).replace(/\\.?$/,".")+" Ask ChatDGC to fix it."}catch(e){}}`
    + `var errors=[];function failed(m){errors.push(String(m||"unknown error").slice(0,300));bar(m)}`
    + `addEventListener("error",function(e){if(e&&e.message)failed(e.message)});`
    + `addEventListener("unhandledrejection",function(e){var r=e&&e.reason;failed(r&&r.message||r)});`
    // The only handle to VS Code, taken before the widget's own code runs (a second ask for it fails), and used for
    // two things: its fields as you change them, and what it shows once it's open.
    + `var api=null;try{api=acquireVsCodeApi()}catch(e){}function post(m){try{if(api)api.postMessage(m)}catch(e){}}`
    + `function controls(){return Array.prototype.slice.call(document.querySelectorAll("input,select,textarea"),0,${MAX_WIDGET_FIELDS})}`
    + `function kind(f){return String(f.type||"").toLowerCase()}`
    + `function snap(){return controls().map(function(f,i){var t=kind(f),id=String(f.id||"").slice(0,100);`
    + `return t==="checkbox"||t==="radio"?{i:i,id:id,c:!!f.checked}:{i:i,id:id,v:String(f.value==null?"":f.value).slice(0,2000)}})}`
    + `var timer=0;function changed(){clearTimeout(timer);timer=setTimeout(function(){post({type:"state",fields:snap()})},300)}`
    + `addEventListener("input",changed,true);addEventListener("change",changed,true);`
    + `var saved=${inline(fields || [])};`
    + (ref ? `try{if(api)api.setState({dgcWidget:${inline(ref)}})}catch(e){}` : "")
    + `function restore(){try{var list=controls(),done=[];saved.forEach(function(s){var f=(s.id&&document.getElementById(s.id))||list[s.i];`
    + `if(!f||list.indexOf(f)<0)return;var t=kind(f);if(typeof s.c==="boolean"){if(t==="checkbox"||t==="radio"){f.checked=s.c;done.push(f)}}`
    + `else if(t!=="file"&&t!=="checkbox"&&t!=="radio"&&typeof s.v==="string"){f.value=s.v;done.push(f)}});`
    + `done.forEach(function(f){f.dispatchEvent(new Event("input",{bubbles:true}));f.dispatchEvent(new Event("change",{bubbles:true}))})}catch(e){}}`
    + `addEventListener("load",function(){setTimeout(function(){if(saved.length)restore();setTimeout(function(){`
    // What it shows, its fields as they're set first (a page's text has no box's value, and lists a menu's every
    // choice): a check of its figures read a monthly-compounding widget as a yearly one without them.
    + `function named(f){return String((f.labels&&f.labels[0]&&f.labels[0].innerText)||f.getAttribute("aria-label")||f.placeholder||f.name||f.id||kind(f))`
    + `.replace(/\\s+/g," ").trim().slice(0,60)}`
    + `function valued(f){var t=kind(f);return f.tagName==="SELECT"?(f.selectedOptions[0]?f.selectedOptions[0].text:""):t==="checkbox"||t==="radio"?`
    + `(f.checked?"on":"off"):String(f.value==null?"":f.value)}`
    + `var b=document.getElementById("dgc-widget-error"),t=String(document.body&&document.body.innerText||"");if(b)t=t.replace(b.textContent,"");`
    + `var set=controls().filter(function(f){return kind(f)!=="hidden"&&kind(f)!=="file"}).slice(0,40).map(function(f){return named(f)+": "+valued(f).slice(0,80)}).join("\\n");`
    + `post({type:"report",text:((set?"Fields:\\n"+set+"\\n\\nPage:\\n":"")+t).slice(0,4000),errors:errors.slice(0,3)})},700)},0)});`
    + `})();`;
  // (Built, then returned: the chat page's tests find that page as the file's first `return` of a document.)
  const page = `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; form-action 'none'; base-uri 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>:root{${vars}}${scheme}html,body{margin:0;background:var(--bg);color:var(--text);font:13px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}body{padding:16px}</style>
<script>${guard}</script>
</head><body>${html}</body></html>`;
  return page;
}
// Absolute: POSIX, a drive, or DGC's own distro on Windows (hidden WSL: \\wsl.localhost\DGC\home\...).
const CANVAS_PATH = /^(?:\/|[A-Za-z]:\\|\\\\wsl(?:\.localhost|\$)\\).*[\\/]canvas[\\/](chat_[a-f0-9]{32})[\\/](cv_[a-f0-9]{16})[\\/][^\\/]+$/;
const attr = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));
/** dgc.linkFavicons: whether a link may wear its site's favicon. Read when a chat's page is written (its policy) and
 *  again when it is told (what it draws). */
function linkFavicons(): boolean {
  try { return vscode.workspace.getConfiguration("dgc").get<boolean>("linkFavicons", true) !== false; } catch { return true; }
}

/** The file a tab shows, as text or formatted (the canvas's own editor), or undefined. */
function canvasTabPath(tab: vscode.Tab): string | undefined {
  const input = tab.input;
  if (input instanceof vscode.TabInputText) return input.uri.fsPath;
  if (input instanceof vscode.TabInputCustom && input.viewType === CANVAS_DOC_VIEW) return input.uri.fsPath;
  return undefined;
}

// Its header opens on DGC's wordmark as Work's does (panel.ts, #phead .pm), with ChatDGC's own mark: the tab icon's
// bubble and slashes, inline so the slashes can move as Work's do (main.css styles both).
// img-src: the icon service's two hosts are there for one thing, a link's or a source's favicon (Google's, asked about
// the origin only: media/chatdgc.js faviconNode and a reply's and a sent message's links). Nothing else this page shows
// comes from them (its pictures are data: URIs and the editor's own files). So they are let in only while
// dgc.linkFavicons is on: off, the policy itself keeps an icon from being asked for, as Work's and the Pips tab's do.
const FAVICON_HOSTS = " https://www.google.com https://*.gstatic.com";
export function chatdgcDocument(asset: (name: string) => string, cspSource: string, favicons = true): string {
  const page = chatdgcPage(asset, cspSource);
  return favicons ? page : page.replace(`data:${FAVICON_HOSTS};`, "data:;");
}
function chatdgcPage(asset: (name: string) => string, cspSource: string): string {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${attr(cspSource)} data: https://www.google.com https://*.gstatic.com; font-src ${attr(cspSource)} data:; style-src ${attr(cspSource)} 'unsafe-inline'; script-src ${attr(cspSource)}; media-src blob:; frame-src http://127.0.0.1:* http://localhost:*;">
<link rel="stylesheet" href="${attr(asset("media/codicon.css"))}"><link rel="stylesheet" href="${attr(asset("media/main.css"))}"><link rel="stylesheet" href="${attr(asset("media/mentions.css"))}"><link rel="stylesheet" href="${attr(asset("media/messagequeue.css"))}"><link rel="stylesheet" href="${attr(asset("media/trace.css"))}"><link rel="stylesheet" href="${attr(asset("media/genui.css"))}"><link rel="stylesheet" href="${attr(asset("media/chatdgc.css"))}"><link rel="stylesheet" href="${attr(asset("media/voicebar.css"))}"><link rel="stylesheet" href="${attr(asset("media/mcpApps.css"))}">
<title>ChatDGC</title></head><body class="cd-blank" data-pictures-folded="${picturesFolded() ? "1" : ""}" data-katex="${attr(asset("dist/katex/katex.js"))}" data-katex-css="${attr(asset("dist/katex/katex.css"))}">
<header class="cd-head"><span class="pm"><svg class="mk mk-chat" viewBox="0 0 24 24" aria-hidden="true"><path class="mk-bubble" d="M5.5 2.5 H18.5 A4 4 0 0 1 22.5 6.5 V13.5 A4 4 0 0 1 18.5 17.5 H11 L6 21.5 V17.5 H5.5 A4 4 0 0 1 1.5 13.5 V6.5 A4 4 0 0 1 5.5 2.5 Z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><g class="mk-slashes" transform="translate(6.53 4.53) scale(0.4560)" fill="currentColor"><path d="M7.63 4.67 L3.44 6.76 L1 21.43 L5.19 19.33 Z"/><path d="M15.32 2.57 L11.13 4.67 L8.68 21.43 L12.87 19.33 Z"/><path d="M23 4.67 L18.81 6.76 L16.37 19.33 L20.56 17.24 Z"/></g></svg>DGC<span class="cur" aria-hidden="true"></span><span class="pm-product">CHAT</span></span><button type="button" id="cd-crumb" class="cd-crumb" hidden></button><h1 id="cd-title" class="cd-title">New chat</h1><span id="cd-temp-badge" class="cd-badge cd-incognito" hidden><svg class="cd-ghost" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 19.5V10a7 7 0 0 1 14 0v9.5c-1.17 1.17-2.33 1.17-3.5 0s-2.33-1.17-3.5 0-2.33 1.17-3.5 0-2.33-1.17-3.5 0Z"/><path d="M9.5 10.5h.01" stroke-width="2.6"/><path d="M14.5 10.5h.01" stroke-width="2.6"/></svg>Incognito</span>
<button type="button" id="cd-widgets" class="cd-head-btn" title="This chat's widgets" aria-label="Widgets in this chat" aria-haspopup="dialog" aria-expanded="false" hidden><span class="codicon codicon-play-circle" aria-hidden="true"></span><span class="cd-head-btn-label">Widgets</span><span id="cd-widgets-count" class="cd-head-btn-count"></span></button>
<button type="button" id="cd-work" class="cd-head-btn cd-work" data-changes="1" hidden><span id="cd-work-icon" class="codicon codicon-arrow-right" aria-hidden="true"></span><span id="cd-work-label" class="cd-head-btn-label">Continue in Work</span></button>
<button type="button" id="cd-keys-open" class="cd-icon" title="Keyboard shortcuts (Ctrl+/)" aria-label="Keyboard shortcuts"><span class="codicon codicon-keyboard" aria-hidden="true"></span></button>
<button type="button" id="cd-menu" class="cd-icon" title="Rename, pin, archive, export or delete" aria-label="Chat options" hidden></button>
<button type="button" id="cd-new" class="cd-icon" title="New chat" aria-label="New chat"><span class="codicon codicon-add" aria-hidden="true"></span></button></header>
<main id="cd-scroll" class="cd-scroll"><div class="cd-column">
<button type="button" id="cd-earlier" class="cd-earlier" hidden>Show earlier messages</button>
<div id="cd-log" class="cd-log" role="log" aria-label="Conversation"></div>
<section id="cd-empty" class="cd-empty" aria-live="polite"></section>
</div></main>
<button type="button" id="cd-to-latest" class="to-latest" title="Jump to the newest message" aria-label="Jump to the newest message" hidden><span class="codicon codicon-arrow-down" aria-hidden="true"></span><span id="cd-to-latest-label">Latest</span></button>
<footer class="cd-foot"><div class="cd-column">
<div id="cd-elsewhere" class="elsewhere-bar" role="status" hidden><span class="codicon codicon-multiple-windows" aria-hidden="true"></span><span id="cd-elsewhere-text" class="elsewhere-text"></span><button type="button" id="cd-elsewhere-open" class="act primary" title="Carry on with this chat in this window; the other window shows it read-only">Open here</button></div>
<p id="cd-notice" class="cd-notice" role="alert" hidden></p>
<div id="cd-context-pop" class="cd-pop dgc-popover" role="dialog" aria-label="Context window" hidden></div>
<div id="cd-mod-strip" class="mod-strip" hidden></div>
<div id="cd-tray-home" hidden><div id="cd-queue" class="cd-queue" role="region" aria-label="Queued messages" hidden></div></div>
<form id="cd-box" class="cd-box tray-box"><ul id="cd-chips" class="cd-chips" aria-label="Attached" hidden></ul>
<div id="cd-pop" class="pop pop-over" role="listbox" aria-label="Suggestions"></div>
<div id="cd-input" class="cd-input mention-box" contenteditable="true" role="textbox" aria-multiline="true" aria-label="Message ChatDGC" data-placeholder="Ask anything" data-maxlength="${MAX_TEXT}" aria-controls="cd-pop" aria-autocomplete="list" aria-haspopup="listbox" aria-expanded="false"></div>
<div id="cd-add-menu" class="cd-output-menu cd-add-menu dgc-menu" role="menu" aria-label="Add" hidden></div><div class="cd-tools">
<button type="button" id="cd-attach" class="cd-icon" data-changes="1" title="Add files and more (or paste, or drop)" aria-label="Add files and more" aria-haspopup="menu" aria-expanded="false"><span class="codicon codicon-add" aria-hidden="true"></span></button>
<span class="cd-picks" hidden><select id="cd-model" tabindex="-1" aria-hidden="true"></select><select id="cd-thinking" tabindex="-1" aria-hidden="true">
<option value="off">Off</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="xhigh">Extra high</option></select></span>
<button type="button" id="cd-research" class="cd-tool" data-changes="1" aria-pressed="false" aria-label="Deep research" title="Deep research: a plan to check, then many sources read, then a report with checked citations"><span class="codicon codicon-telescope" aria-hidden="true"></span><span class="cd-tool-label">Deep research</span></button>
<button type="button" id="cd-study" class="cd-tool" data-changes="1" aria-pressed="false" aria-label="Study" title="Study: it teaches you step by step, asks you questions and quizzes you, instead of handing over answers. It stays on in this chat until you turn it off"><span class="codicon codicon-mortar-board" aria-hidden="true"></span><span class="cd-tool-label">Study</span></button>
<span class="cd-output" id="cd-output-wrap" hidden><button type="button" id="cd-output" class="cd-tool" data-changes="1" aria-haspopup="menu" aria-expanded="false" aria-pressed="false" aria-label="Artifact: Auto. The model picks" title="Artifact: what the next reply should make. Auto lets the model pick"><span id="cd-output-icon" class="codicon codicon-output" aria-hidden="true"></span><span id="cd-output-label" class="cd-tool-label">Artifact</span></button><span id="cd-output-menu" class="cd-output-menu dgc-menu" role="menu" aria-label="Artifact" hidden></span></span>
<span class="cd-output cd-folder" id="cd-folder-wrap" hidden><button type="button" id="cd-folder" class="cd-tool" data-changes="1" aria-pressed="false" aria-label="Folder: give this chat a folder to read" title="Folder: give this chat a folder to read. It reads the files there and never changes them"><span id="cd-folder-icon" class="codicon codicon-folder" aria-hidden="true"></span><span id="cd-folder-label" class="cd-tool-label">Folder</span></button><span id="cd-folder-menu" class="cd-output-menu cd-folder-menu dgc-menu" role="menu" aria-label="Folder" hidden></span></span>
<label id="cd-temp-toggle" class="cd-toggle" title="Incognito: this chat isn't saved, listed or remembered"><input type="checkbox" id="cd-temporary" aria-label="Incognito chat" data-changes="1"><svg class="cd-ghost" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 19.5V10a7 7 0 0 1 14 0v9.5c-1.17 1.17-2.33 1.17-3.5 0s-2.33-1.17-3.5 0-2.33 1.17-3.5 0-2.33-1.17-3.5 0Z"/><path d="M9.5 10.5h.01" stroke-width="2.6"/><path d="M14.5 10.5h.01" stroke-width="2.6"/></svg><span class="cd-tool-label">Incognito</span></label>
<span class="cd-spacer"></span>
<div class="cd-tools-end"><button type="button" id="cd-context" class="cd-meter" aria-haspopup="dialog" aria-expanded="false" hidden><span class="codicon codicon-pie-chart" aria-hidden="true"></span><span id="cd-context-pct">0%</span></button><span id="cd-usage-slot" class="cd-usage-slot"></span><span id="cd-plan-note" class="cd-plan-note" title="Requests use your ChatGPT plan's allowance" hidden>Using ChatGPT plan</span>
<div class="cd-picker"><button type="button" id="cd-model-pill" class="cd-model-pill" data-changes="1" aria-haspopup="dialog" aria-expanded="false" hidden><span id="cd-model-name" class="cd-model-name">Model</span><svg class="cd-pill-arc" viewBox="0 0 16 10" aria-hidden="true"><path class="cd-arc-track" d="M2 9 A6 6 0 0 1 14 9"></path><path id="cd-pill-arc-fill" class="cd-arc-fill" d=""></path></svg><span class="codicon codicon-chevron-up cd-model-chevron" aria-hidden="true"></span></button>
</div>
<button type="button" id="cd-mic" class="cd-icon cd-mic" data-changes="1" title="Dictate" aria-label="Dictate"><span class="codicon codicon-mic" aria-hidden="true"></span></button>
<button type="button" id="cd-voicemode" class="cd-send cd-voicemode" data-changes="1" title="Voice mode: talk with ChatDGC" aria-label="Voice mode" hidden><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M3 6.5v3M6 4v8M10 3v10M13 6v4"/></svg></button>
<button type="submit" id="cd-send" class="cd-send" data-changes="1" title="Send (Enter)" aria-label="Send" disabled><span class="codicon codicon-arrow-up" aria-hidden="true"></span></button>
<button type="button" id="cd-stop" class="cd-send cd-stop" title="Stop (Esc)" aria-label="Stop" hidden><span class="codicon codicon-debug-stop" aria-hidden="true"></span></button></div>
</div><div id="cd-voice" class="cd-voice"></div></form>
<p class="cd-fine">ChatDGC answers with your own model. Check what matters.</p>
</div></footer>
<div id="cd-announce" class="sr-only" aria-live="polite"></div>
<dialog id="cd-keys" class="cd-keys dgc-dialog" aria-labelledby="cd-keys-title"><h2 id="cd-keys-title">Keyboard shortcuts</h2><dl id="cd-keys-list"></dl>
<button type="button" id="cd-keys-close" class="cd-edit-cancel">Close</button></dialog>
<script src="${attr(asset("media/shared/tip.js"))}"></script><script src="${attr(asset("media/shared/menu.js"))}"></script><script src="${attr(asset("media/shared/icons.js"))}"></script><script src="${attr(asset("media/shared/dismiss.js"))}"></script><script src="${attr(asset("media/shared/download.js"))}"></script><script src="${attr(asset("media/shared/picturepop.js"))}"></script><script src="${attr(asset("media/shared/linkpreview.js"))}"></script><script src="${attr(asset("media/shared/modelpicker.js"))}"></script><script src="${attr(asset("media/shared/usagemeter.js"))}"></script><script src="${attr(asset("media/shared/filemenu.js"))}"></script><script src="${attr(asset("media/shared/inline.js"))}"></script><script src="${attr(asset("media/shared/composer.js"))}"></script><script src="${attr(asset("media/shared/tray.js"))}"></script><script src="${attr(asset("media/shared/card.js"))}"></script><script src="${attr(asset("media/shared/pipjob.js"))}"></script><script src="${attr(asset("media/shared/tip.js"))}"></script><script src="${attr(asset("media/shared/filesheet.js"))}"></script><script src="${attr(asset("media/shared/marks.js"))}"></script><script src="${attr(asset("media/shared/blob.js"))}"></script><script src="${attr(asset("media/pasteclean.js"))}"></script><script src="${attr(asset("media/mentions.js"))}"></script><script src="${attr(asset("media/pips/plush.js"))}"></script><script src="${attr(asset("media/messagequeue.js"))}"></script><script src="${attr(asset("media/trace.js"))}"></script><script src="${attr(asset("media/mcpApps.js"))}"></script><script src="${attr(asset("dist/markdown.js"))}"></script><script src="${attr(asset("media/chart.js"))}"></script><script src="${attr(asset("media/breakdown.js"))}"></script><script src="${attr(asset("media/voicebar.js"))}"></script><script src="${attr(asset("media/msgtime.js"))}"></script><script src="${attr(asset("media/videoPlayer.js"))}"></script><script src="${attr(asset("media/pictureFold.js"))}"></script><script src="${attr(asset("media/pluginCalls.js"))}"></script><script src="${attr(asset("media/readaloud.js"))}"></script><script src="${attr(asset("media/voicemode.js"))}"></script><script src="${attr(asset("media/texthistory.js"))}"></script><script src="${attr(asset("media/numbered-list.js"))}"></script><script src="${attr(asset("media/promptrail.js"))}"></script><script src="${attr(asset("media/mods.js"))}"></script><script src="${attr(asset("media/chatdgc.js"))}"></script></body></html>`;
}

/** The Library in its own editor tab. The page holds only where it goes: the ONE Library module (media/library.js, the
 *  same one the side bar's Library tab mounts) draws the header row, the search field, the tabs, the filters and the
 *  rows into it, wide. */
export function libraryDocument(asset: (name: string) => string, cspSource: string): string {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${attr(cspSource)} data:; font-src ${attr(cspSource)} data:; style-src ${attr(cspSource)} 'unsafe-inline'; script-src ${attr(cspSource)}; media-src blob:;">
<link rel="stylesheet" href="${attr(asset("media/codicon.css"))}"><link rel="stylesheet" href="${attr(asset("media/main.css"))}"><link rel="stylesheet" href="${attr(asset("media/chatdgc.css"))}">
<title>Library</title></head><body class="lib-body">
<main id="library-root" aria-label="Library"></main>
<script src="${attr(asset("media/shared/tip.js"))}"></script><script src="${attr(asset("media/shared/filesheet.js"))}"></script><script src="${attr(asset("media/shared/icons.js"))}"></script><script src="${attr(asset("media/shared/dismiss.js"))}"></script><script src="${attr(asset("media/shared/download.js"))}"></script><script src="${attr(asset("media/shared/picturepop.js"))}"></script><script src="${attr(asset("media/shared/filemenu.js"))}"></script><script src="${attr(asset("media/shared/marks.js"))}"></script><script src="${attr(asset("media/shared/blob.js"))}"></script><script src="${attr(asset("media/videoPlayer.js"))}"></script><script src="${attr(asset("media/shared/pagehead.js"))}"></script><script src="${attr(asset("media/library.js"))}"></script></body></html>`;
}


/** Save to project…: where a picture goes in the open project, as the user picks it (assets/ by default). Its folder is
 *  made first; undefined when they cancel, or when no folder is open (said). */
async function projectTarget(name: string): Promise<vscode.Uri | undefined> {
  const folder = vscode.workspace.workspaceFolders?.[0]?.uri;
  if (!folder) {
    void vscode.window.showInformationMessage("Open a folder first: Save to project… copies the picture into it.");
    return undefined;
  }
  const safe = (String(name).split(/[\\/]/).pop() || "image.png").replace(/[:*?"<>|\x00-\x1f]+/g, " ").trim().slice(0, 120) || "image.png";
  const target = await vscode.window.showSaveDialog({ defaultUri: vscode.Uri.joinPath(folder, "assets", safe), saveLabel: "Save to project",
                                                      title: "Save to project", filters: { Images: ["png", "jpg", "jpeg", "webp", "gif"] } });
  if (!target || target.scheme !== "file") return undefined;
  try { await vscode.workspace.fs.createDirectory(vscode.Uri.joinPath(target, "..")); } catch { /* the write says what's wrong */ }
  return target;
}

export class ChatDGC implements vscode.WebviewPanelSerializer, vscode.Disposable {
  private readonly tabs = new Set<Tab>();
  private readonly requests = new Map<string, Asker>();
  // Open on a file a chat made: one private folder for this window's copies, made at the first Open and removed on
  // dispose, and in it only each file's last copy.
  private openedDir = "";
  private readonly openedCopies = new Map<string, string>();
  private seq = 0;
  private host?: ChatDGCHost;
  private canvasDocs?: CanvasDocEditor;
  private homeQuery = "";
  private homeShown = HOME_FIRST;
  private homeHeld = false;
  private homeTimer?: ReturnType<typeof setTimeout>;
  /** While a tab is read-only, how often its bar asks again where its chat is open (chatdgc_holder). */
  private holderTimer?: ReturnType<typeof setTimeout>;
  /** The chats with a reply being written, as the process said (chatdgc_turn, chatdgc_opened). */
  private readonly answering = new Set<string>();
  /** The window is going (a reload, a closed window): a tab's end is not the user closing it. */
  private closing = false;
  /** The chats this window's tabs show, as last said to its process (chatdgc_shown); "" after a new process. */
  private shownSaid = "";

  private artifacts?: Artifacts;

  constructor(private readonly context: vscode.ExtensionContext) {}

  attach(host: ChatDGCHost): void {
    this.host = host;
    // A new usage report (any backend, OpenRouter's key): each tab's meter is drawn again for its own model.
    this.usageWatch?.dispose();
    this.usageWatch = host.watchUsage?.(() => { for (const tab of this.tabs) if (tab.usageModel !== undefined) void this.usageMeter(tab, tab.usageModel); });
  }
  private usageWatch?: { dispose(): void };
  /** The usage meter of one tab: what its model draws on and what that reported ("Using ChatGPT plan" too). */
  private async usageMeter(tab: Tab, model: string, fresh = false): Promise<void> {
    tab.usageModel = model;
    const message = await this.host?.usageFor?.(model, fresh).catch(() => null);
    if (message && this.tabs.has(tab)) this.post(tab, message);
  }

  /** The "Open" pop-up (artifactNotice.ts): a widget a reply made while no tab shows its chat is offered there. */
  private madeNotice?: { offer(item: { key: string; version: number; title: string; updated: boolean; open: () => void }): void };
  useMadeNotice(notice: ChatDGC["madeNotice"]): void { this.madeNotice = notice; }

  /** Whether a tab of this window shows this chat (a reply's document or widget then opens beside it by itself). */
  showsChat(conversation: string): boolean {
    return !!conversation && [...this.tabs].some((tab) => tab.conversation === conversation && !tab.elsewhere);
  }

  /** Artifacts (artifacts.ts): a reply's cards open and export them, the Library lists them, and every one of them
   *  hears when one changes (a model's edit, the user's in its panel, a Pip's). */
  useArtifacts(hub: Artifacts): void {
    this.artifacts = hub;
    hub.listen((message) => {
      if (message.type === "artifactsOffered") {
        for (const tab of this.tabs) this.post(tab, { type: "artifacts", offered: message.offered ?? null });
        if (this.library) void this.library.webview.postMessage({ type: "artifactsOffered", on: !!message.offered });
        this.sidePanel.webview.postMessage({ type: "artifactsOffered", on: !!message.offered });
        // Home's Artifacts and Widgets cards, told again now: one asked before DGC was ready said "keeps no artifacts"
        // until its next look, five minutes later (user test 24 Nov).
        if (message.offered) { void this.homeArtifacts(); void this.homeCardsMessage({ type: "homeWidgetsGet" }); }
        return;
      }
      if (message.type === "artifactChanged") {
        for (const tab of this.tabs) this.post(tab, { type: "artifactChanged", artifact: message.artifact, op: message.op });
        if (this.library) void this.library.webview.postMessage({ type: "artifactChanged", artifact: message.artifact, op: message.op });
        this.sidePanel.webview.postMessage({ type: "artifactChanged", artifact: message.artifact, op: message.op });
      }
      // An artifact's comments changed: the Library's row counts the open ones.
      if (message.type === "artifactComments") {
        const said = { type: "artifactComments", id: message.id, open: message.open, all: message.all };
        if (this.library) void this.library.webview.postMessage(said);
        this.sidePanel.webview.postMessage(said);
      }
    });
  }

  /** The artifacts the process offers (ready.capabilities.artifacts), or undefined. */
  private artifactsOffer() { return this.artifacts?.offers(); }

  /** A folder the chat reads, and Continue in Work (ready.capabilities.chatdgc.folder): nothing of it is asked of a
   *  process that doesn't offer it. */
  private folderOffered(): boolean {
    try { return Number(this.host?.chatdgcOffers?.()?.folder) >= 1; } catch { return false; }
  }
  /** Save to Library on a chat's picture (ready.capabilities.chatdgc.library_picture): an older DGC shows no button. */
  private libraryPictureOffered(): boolean {
    try { return Number(this.host?.chatdgcOffers?.()?.library_picture) >= 1; } catch { return false; }
  }

  /** A chat's fallback model (D14, ready.capabilities.chatdgc.fallback): each chat's, as it opened or as you chose it
   *  in its model menu, added to every turn it sends. */
  private fallbacks = new Map<string, string>();
  private fallbackOffered(): boolean {
    try { return Number(this.host?.chatdgcOffers?.()?.fallback) >= 1; } catch { return false; }
  }

  /** A chat's wake-ups (ready.capabilities.chatdgc.wakeups): the row each chat last said (chatdgc_wakeups), for a tab
   *  that opens it later; the backend says when one is due and this sends its turn, with the chat's route. */
  private wakeRows = new Map<string, Array<{ id: string; at: string; why: string }>>();
  private wakesOffered(): boolean {
    try { return Number(this.host?.chatdgcOffers?.()?.wakeups) >= 1; } catch { return false; }
  }
  private wakeDue(conversation: string, id: string, model: string): void {
    // (A job's id, pipjob_...: the turn that tells the chat its Pip's answer, Pips API 111.)
    if (!this.wakesOffered() || !CONVERSATION_ID.test(conversation) || !/^(?:wake\d{1,9}|pipjob_[0-9a-f]{32})$/.test(id)) return;
    const tab = [...this.tabs].find((t) => t.conversation === conversation && !t.elsewhere);
    this.ask({ tab, kind: "wake" }, { type: "chatdgc_wake", conversation_id: conversation, id, ...(model ? { model } : {}) });
  }
  private cancelWakeup(conversation: string, id: string): void {
    if (!this.wakesOffered() || !CONVERSATION_ID.test(conversation) || !/^wake\d{1,9}$/.test(id)) return;
    this.host?.chatdgcSend({ type: "chatdgc_cancel_wakeup", conversation_id: conversation, id });
  }

  /** Which folder a tab's chat reads: asked as it opens, since a chat's summary doesn't carry it. */
  private askFolder(tab: Tab): void {
    if (!this.folderOffered() || !CONVERSATION_ID.test(tab.conversation)) return;
    this.ask({ tab, kind: "folderGet" }, { type: "chatdgc_folder", conversation_id: tab.conversation });
  }

  /** The Folder chip: VS Code's own folder picker (at the chat's folder, else the window's first), then the chat reads
   *  what was chosen. The page never names a path itself, so it can never point the chat anywhere the person didn't. */
  private async pickFolder(tab: Tab): Promise<void> {
    const conversation = tab.conversation;
    if (!this.folderOffered() || !CONVERSATION_ID.test(conversation)) {
      this.post(tab, { type: "folderError", message: this.folderOffered() ? "Wait for the chat to open, then choose its folder."
                                                                           : "This DGC can't give a chat a folder. Run “DGC: Update CLI”, then try again." });
      return;
    }
    const start = tab.folder || vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || "";
    let picked: readonly vscode.Uri[] | undefined;
    try {
      picked = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false, canSelectMany: false,
                                                    ...(start ? { defaultUri: vscode.Uri.file(start) } : {}),
                                                    openLabel: "Use this folder", title: "A folder this chat reads (it never changes it)" });
    } catch { picked = undefined; }
    if (!this.tabs.has(tab)) return;
    const path = picked?.[0]?.fsPath || "";
    if (!path || path.length > MAX_FOLDER_CHARS || tab.conversation !== conversation) { this.post(tab, { type: "folderPicked", cancelled: true }); return; }
    this.ask({ tab, kind: "folderSet" }, { type: "chatdgc_set_folder", conversation_id: conversation, folder: path });
  }

  /** Continue in Work, its brief written: the Work session opens in the folder with the brief in its box, unsent, and
   *  the chat it came from says where it went. */
  private async continueInWork(tab: Tab | undefined, folder: string, brief: string): Promise<void> {
    let opened = false, failed = "";
    try {
      if (!this.host?.openWork) failed = "This window can't open a Work session.";
      else opened = await this.host.openWork(folder, brief);
    } catch (err: any) { failed = String(err?.message || err || "it didn't open"); }
    if (tab && this.tabs.has(tab)) this.post(tab, { type: "workOpened", folder, opened, ...(failed ? { message: failed } : {}) });
  }

  /** What every artifact in this list is now (for a reply's cards after a reload): removed ones aren't listed. */
  private async artifactViews(post: (message: Record<string, unknown>) => void): Promise<void> {
    if (!this.artifacts || !this.artifactsOffer()) return;
    try { post({ type: "artifactViews", items: await this.artifacts.list() }); } catch { /* the cards stay as the reply left them */ }
  }

  register(): vscode.Disposable {
    const chats = vscode.window.registerWebviewPanelSerializer(CHATDGC_EDITOR, this);
    // A widget's tab open when VS Code closed comes back as it was (its page from the chat, its fields as left).
    const widgets = vscode.window.registerWebviewPanelSerializer(CHATDGC_WIDGET, {
      deserializeWebviewPanel: async (panel: vscode.WebviewPanel, state: any) => this.restoreWidget(panel, state) });
    // The Library's tab open when the window reloaded comes back, with its tabs, search and filters as they were.
    const library = vscode.window.registerWebviewPanelSerializer(CHATDGC_LIBRARY, {
      deserializeWebviewPanel: async (panel: vscode.WebviewPanel) => { this.libraryView = ""; this.adoptLibrary(panel); } });
    // A document canvas opens formatted (Canvas option B), over the same file the Markdown editor opens.
    this.canvasDocs = new CanvasDocEditor(this.context.extensionUri, {
      canvasOf: (path) => this.canvasOf(path),
      artifactOf: (path) => this.artifacts?.docAt(path),
      artifactVersions: (id, page) => this.artifacts?.docVersions(id, page),
      artifactExport: (id, page) => this.artifacts?.docExport(id, page),
      artifactBrowser: (id) => this.artifacts?.openInBrowser({ id, title: this.artifacts?.title(id) ?? "this document" }),
      artifactCommentsOffered: () => !!this.artifacts?.offers()?.comments,
      artifactCommentsWatch: (id, post) => this.artifacts?.watchComments(id, post),
      artifactComment: (id, message, post) => this.artifacts?.comment(id, message, post),
      canvasAskAbout: (conversation, canvas, text, start, end) => this.canvasAskAbout(conversation, canvas, text, start, end),
      canvasShortcut: () => this.canvasShortcut(),
    });
    const docs = this.canvasDocs.register();
    return { dispose: () => { chats.dispose(); widgets.dispose(); library.dispose(); docs.dispose(); } };
  }

  /** A conversation in a tab of its own (or the tab it is already in); "" starts a new chat. `take`: opened to carry
   *  on with it here (Settings › Running sessions › Open), so a chat another window's DGC holds is taken at once. */
  open(conversation = "", temporary = false, take = false): void {
    const id = CONVERSATION_ID.test(conversation) ? conversation : "";
    if (id) {
      for (const tab of this.tabs) {
        if (tab.conversation !== id) continue;
        tab.panel.reveal();
        if (take && tab.elsewhere) this.openHere(tab);
        return;
      }
    }
    const panel = vscode.window.createWebviewPanel(CHATDGC_EDITOR, "New chat", vscode.ViewColumn.Active, this.options());
    this.adopt(panel, id, temporary, "", take && !!id);
  }

  /** The backend holds the chats this window shows, and moves one with Open here. */
  private openHereOffered(): boolean {
    try { return !!this.host?.chatdgcOpenHere?.(); } catch { return false; }
  }

  /** Open here: take this tab's chat from the window (or the windowless DGC) holding it. Idle, it opens here from
   *  disk; mid-reply, the reply goes on where it is and streams here, and the chat is this window's once it ends. */
  private openHere(tab: Tab): void {
    if (!tab.conversation || !this.openHereOffered()) return;
    this.ask({ tab, kind: "open" }, { type: "chatdgc_open_here", conversation_id: tab.conversation });
  }

  /** Which chats this window's tabs show, said to its process whenever that changes: what it holds, so another window
   *  shows them read-only, and what it lets go when a tab closes. Only to a backend that holds chats. */
  private sayShown(): void {
    if (!this.openHereOffered()) return;
    const ids = [...new Set([...this.tabs].filter((tab) => !tab.temporary && CONVERSATION_ID.test(tab.conversation))
      .map((tab) => tab.conversation))].sort();
    const said = JSON.stringify(ids);
    if (said === this.shownSaid) return;
    if (this.host?.chatdgcSend({ type: "chatdgc_shown", conversation_ids: ids }) === "sent") this.shownSaid = said;
  }

  /** ChatDGC's own mark (DGC's three slashes in a speech bubble), so its tabs aren't taken for DGC's sessions. */
  private chatdgcIcon(): { light: vscode.Uri; dark: vscode.Uri } {
    return tabIcon(this.context.extensionUri, "chatdgc-tab");
  }

  private library?: vscode.WebviewPanel;
  private libraryView = "";
  /** The Work images the Library was shown (images_library): only these may be read, opened or copied from it. */
  private readonly workImagePaths = new Set<string>();
  /** The artifacts and the files the Library was shown, as the backend listed them: an item's menu acts on these, by
   *  the host's own record of each (its type, its title, its file), never on what the page says of an item. */
  private readonly libraryArtifacts = new Map<string, any>();
  private readonly libraryFiles = new Map<string, any>();
  /** The charts the Library (and Home's Widgets card) was shown, by "<chat>:<chart>": the reply each is in. Only these open. */
  private readonly libraryCharts = new Map<string, { chat: string; message: string; index: number }>();
  /** What you attached in Work sessions, as the Library was shown them: the host's own name for each (`wa_…`, which is
   *  all the page is given) and DGC's (the session's file and the attachment's id in it). Only these are ever asked for. */
  private readonly workRefs = new Map<string, { path: string; id: string; kind: "image" | "file"; name: string; project: string }>();

  /** A chat's model made pictures: an open Library lists them. */
  imagesMade(): void {
    if (this.library) void this.library.webview.postMessage({ type: "refresh" });
    this.sidePanel.webview.postMessage({ type: "refresh" });
  }

  /** The side bar's Library tab (media/library.js, mounted by media/main.js) as the Library's host sees it: a page
   *  that hears through the side bar ("sideLibrary"), so the tab and the Library's editor tab, one module, are answered
   *  by the same code. */
  private readonly sidePanel = { webview: { postMessage: (message: unknown): Thenable<boolean> => {
    // (A download is for the page itself, Work's, whose download module saves it: never wrapped for the Library.)
    const download = (message as { type?: string })?.type === DOWNLOAD_MESSAGE;
    try { this.host?.postHome(download ? message as Record<string, unknown> : { type: "sideLibrary", message }); } catch { /* the side bar is closed: nothing to tell */ }
    return Promise.resolve(true);
  } } } as unknown as vscode.WebviewPanel;

  /** What the side bar's Library tab asks: the messages the Library's editor tab sends (SIDE_LIBRARY), checked the
   *  same way. Never a pin: the side bar's own dock answers those. */
  async sideLibrary(message: any): Promise<void> {
    const type = String(message?.type || "");
    if (!SIDE_LIBRARY.has(type)) return;
    await this.fromLibrary(this.sidePanel, message);
  }

  /** The Library's videos (videos_library): a page of them, each with its poster frame as a small data URI, and how many
   *  were made where (Work, ChatDGC, Pips). */
  private async libraryVideos(panel: vscode.WebviewPanel, message: any): Promise<void> {
    if (!this.host?.videosOffered?.() || !this.host?.videosLibrary) { void panel.webview.postMessage({ type: "videosOffered", on: false }); return; }
    const seq = Number.isSafeInteger(message?.seq) ? message.seq : 0;
    const offset = Number.isInteger(message?.offset) && message.offset >= 0 ? message.offset : 0;
    const query = typeof message?.query === "string" ? message.query.trim().slice(0, 200) : "";
    const surface = typeof message?.surface === "string" && /^(work|chat|pip)$/.test(message.surface) ? message.surface : "";
    try {
      const ev = await this.host.videosLibrary({ ...(query ? { query } : {}), ...(surface ? { surface } : {}), limit: 30, offset });
      const rows = Array.isArray(ev?.videos) ? ev.videos.filter((v: any) => v && typeof v.path === "string") : [];
      allowFromJobs(rows);
      for (const row of rows) {
        if (typeof row.poster !== "string") continue;
        try {
          const info = await fs.stat(row.poster);
          if (info.size > 2_000_000) continue;
          const data = await fs.readFile(row.poster);
          if (data.length <= 2_000_000) row.poster_data = `data:image/jpeg;base64,${data.toString("base64")}`;
        } catch { /* no poster: the row shows a mark */ }
      }
      const counts: Record<string, number> = {};
      if (!offset && !surface && !query) {
        for (const where of ["work", "chat", "pip"]) {
          try { counts[where] = Number((await this.host.videosLibrary({ surface: where, limit: 1 }))?.total) || 0; } catch { counts[where] = 0; }
        }
      }
      void panel.webview.postMessage({ type: "videos", seq, offset, videos: rows, total: Number(ev?.total) || 0, next: ev?.next_offset ?? null,
        ...(Object.keys(counts).length ? { counts } : {}) });
    } catch (err: any) {
      void panel.webview.postMessage({ type: "videos", seq, offset, videos: [], total: 0, next: null, error: String(err?.message || err) });
    }
  }

  /** The Library's Images (images_library): every image DGC made or kept, in Work, ChatDGC and the Pips (one surface
   *  when the page asks for one), the fields it shows, each with who made it (`made_by`) and, for one the model kept on
   *  purpose, `kept` with its title and why. A path is one images_library listed. */
  private async workImages(panel: vscode.WebviewPanel, message: any): Promise<void> {
    const offered = !!this.host?.imagesOffered?.() && !!this.host?.imagesLibrary;
    if (!offered) { void panel.webview.postMessage({ type: "workImagesOffered", on: false }); return; }
    const seq = Number.isSafeInteger(message?.seq) ? message.seq : 0;
    const offset = Number.isInteger(message?.offset) && message.offset >= 0 ? message.offset : 0;
    const limit = Number.isInteger(message?.limit) && message.limit >= 1 && message.limit <= 60 ? message.limit : 60;
    const query = typeof message?.query === "string" ? message.query.trim().slice(0, 200) : "";
    const surface = typeof message?.surface === "string" && /^(work|chat|pip)$/.test(message.surface) ? message.surface : "";
    try {
      const ev = await this.host!.imagesLibrary!({ ...(query ? { query } : {}), ...(surface ? { surface } : {}), limit, offset });
      const images = (Array.isArray(ev?.images) ? ev.images : []).filter((img: any) => typeof img?.path === "string"
        && img.path.length <= 4096 && WORK_IMAGE.test(img.path)).slice(0, 60).map((img: any) => {
        if (this.workImagePaths.size >= 5000) this.workImagePaths.clear();
        this.workImagePaths.add(img.path);
        const words = (value: unknown, max: number) => typeof value === "string" ? value.slice(0, max) : "";
        const count = (value: unknown) => Number.isFinite(Number(value)) && Number(value) >= 0 ? Number(value) : 0;
        const by = img.made_by && typeof img.made_by === "object" ? img.made_by : null;
        return { path: img.path, rel: words(img.rel, 4096), prompt: words(img.prompt, 500), generator_name: words(img.generator_name, 64),
                 model: words(img.model, 256), project: words(img.project, 4096), created_at: words(img.created_at, 64),
                 width: count(img.width), height: count(img.height), bytes: count(img.bytes), surface: words(img.surface, 24),
                 ...(by ? { made_by: { kind: words(by.kind, 24), id: words(by.id, 128), name: words(by.name, 120) } } : {}),
                 ...(img.kept === true ? { kept: true, title: words(img.title, 200), why: words(img.why, 500), ...(img.kept_by === "you" ? { kept_by: "you" } : {}) } : {}) };
      });
      void panel.webview.postMessage({ type: "workImages", seq, offset, images, total: Number(ev?.total) || 0,
                                       next: Number.isInteger(ev?.next_offset) ? ev.next_offset : null });
    } catch (err: any) {
      void panel.webview.postMessage({ type: "workImages", seq, offset, images: [], total: 0, next: null,
                                       error: `The images couldn't be listed: ${String(err?.message || err)}` });
    }
  }

  /** One of Work's images, by a path the Library was given: its picture, opened, shown in its folder, or copied. */
  private async workImage(panel: vscode.WebviewPanel, message: any): Promise<void> {
    const path = typeof message?.path === "string" ? message.path : "";
    if (!this.workImagePaths.has(path)) return;
    const uri = vscode.Uri.file(path);
    try {
      if (message.type === "workImage") {
        const stat = await vscode.workspace.fs.stat(uri);
        if (stat.size > MAX_WORK_THUMB) { void panel.webview.postMessage({ type: "workImageData", path, error: "too large to preview" }); return; }
        const bytes = await vscode.workspace.fs.readFile(uri);
        const ext = (path.match(WORK_IMAGE)?.[1] || "png").toLowerCase();
        const mime = ext === "jpg" || ext === "jpeg" ? "image/jpeg" : `image/${ext}`;
        void panel.webview.postMessage({ type: "workImageData", path, data: `data:${mime};base64,${Buffer.from(bytes).toString("base64")}` });
      } else if (message.type === "workImageOpen") {
        await vscode.commands.executeCommand("vscode.open", uri);
      } else if (message.type === "workImageReveal") {
        await vscode.commands.executeCommand("revealFileInOS", uri);
      } else if (message.type === "workImageSave") {
        // Save a copy…: to the person's computer, from the Library's page (src/download.ts).
        await downloadFile(panel.webview, path, path.split(/[\\/]/).pop() || "image.png");
      } else if (message.type === "workImageToProject") {
        const target = await projectTarget(path.split(/[\\/]/).pop() || "image.png");
        if (!target) return;
        await vscode.workspace.fs.copy(uri, target, { overwrite: true });
        void vscode.window.showInformationMessage(`Saved ${vscode.workspace.asRelativePath(target, false)} in the project.`);
      }
    } catch (err: any) {
      if (message.type === "workImage") void panel.webview.postMessage({ type: "workImageData", path, error: "unreadable" });
      else void vscode.window.showWarningMessage(`${path.split(/[\\/]/).pop()}: ${String(err?.message || err)}`);
    }
  }

  /** The Library, in a tab of its own (one at a time); `view` opens it on that tab (LIBRARY_VIEWS). Its tab wears the
   *  Library's own icon, the maintainer's Iris books (media/icons/library-iris, the PNG as made, light and dark). */
  openLibrary(view = ""): void {
    // Shown again, it asks again: a file attached or made since is there (it keeps its filters).
    if (this.library) {
      this.library.reveal();
      if (view) void this.library.webview.postMessage({ type: "view", view });
      void this.library.webview.postMessage({ type: "refresh" });
      void this.favoritesSay(this.library);       // (starred in another window since: read again)
      return;
    }
    this.libraryView = view;                 // said once the page is ready to hear it
    this.adoptLibrary(vscode.window.createWebviewPanel(CHATDGC_LIBRARY, "Library", vscode.ViewColumn.Active,
      { enableScripts: true, retainContextWhenHidden: true, localResourceRoots: [this.context.extensionUri] }));
  }

  /** The Library's tab, opened here or brought back by the editor after a reload (its tabs, search and filters are the
   *  page's own kept state, so they come back with it). One at a time: a second one brought back is closed. */
  adoptLibrary(panel: vscode.WebviewPanel): void {
    if (this.library && this.library !== panel) { panel.dispose(); return; }
    panel.webview.options = { enableScripts: true, localResourceRoots: [this.context.extensionUri] };
    const iris = vscode.Uri.joinPath(this.context.extensionUri, "media", "icons", "library-iris", "png", "library-iris-32.png");
    panel.iconPath = { light: iris, dark: iris };
    this.library = panel;
    panel.onDidDispose(() => { if (this.library === panel) this.library = undefined; });
    panel.webview.onDidReceiveMessage((message) => { void this.fromLibrary(panel, message); });
    // What is pinned to the dock: each row's pin shows it, and follows a change made anywhere.
    const docked = dockOf(this.context).onChange(() => { void panel.webview.postMessage(dockOf(this.context).state()); });
    panel.onDidDispose(() => docked.dispose());
    const asset = (name: string) => panel.webview.asWebviewUri(vscode.Uri.joinPath(this.context.extensionUri, ...name.split("/"))).toString();
    panel.webview.html = libraryDocument(asset, panel.webview.cspSource);
  }

  /** A file as the Library names it: which chat or project it's in, and its id (nothing the page made up). */
  private libraryRef(file: any): Record<string, string> | undefined {
    const id = String(file?.id || "");
    if (!ATTACHMENT_ID.test(id)) return undefined;
    if (file?.source === "project" && PROJECT_ID.test(String(file.project_id || ""))) return { project_id: String(file.project_id), attachment_id: id };
    if (CONVERSATION_ID.test(String(file?.chat_id || ""))) return { conversation_id: String(file.chat_id), attachment_id: id };
    return undefined;
  }

  private libraryAsk(panel: vscode.WebviewPanel, kind: string, cmd: Record<string, unknown>): void {
    const requestId = this.nextId(kind);
    this.requests.set(requestId, { kind, libraryPanel: panel, ...(Number.isInteger(cmd.offset) ? { offset: cmd.offset as number } : {}) } as Asker);
    this.deliver({ kind }, { ...cmd, request_id: requestId });
  }

  // ---- Favorites in the Library: DGC keeps the list (dgc/favorites.py), one for every kind and every window --------------
  /** Its backend keeps favorites. An older DGC keeps none: the Library shows no star and no Favorites filter. */
  private favoritesOffer(): boolean {
    try { return !!this.host?.favoritesOffered?.() && !!this.host?.favorites; } catch { return false; }
  }
  /** DGC's list as the pages are given it: each favorite by its row's key in the Library ("artifact:<id>",
   *  "image:<path>", "chart:<chat>:<chart>", ...), never anything else of the item. */
  private favoriteKeys(ev: any): string[] {
    const keys: string[] = [];
    for (const row of Array.isArray(ev?.items) ? ev.items.slice(0, 5000) : []) {
      const kind = String(row?.kind || ""), id = typeof row?.id === "string" ? row.id : "";
      if (FAVORITE_KINDS.has(kind) && id && id.length <= 4096) keys.push(`${kind}:${id}`);
    }
    return keys;
  }
  /** Says the favorites to one page (the Library's editor tab or the side bar's Library tab), read from DGC now. */
  private async favoritesSay(panel: vscode.WebviewPanel): Promise<void> {
    if (!this.favoritesOffer()) { void panel.webview.postMessage({ type: "favorites", offered: false, keys: [] }); return; }
    try { void panel.webview.postMessage({ type: "favorites", offered: true, keys: this.favoriteKeys(await this.host!.favorites!()) }); }
    catch { /* not read this time: the page keeps the list it has */ }
  }
  /** The list changed: both places the Library shows hear it, and Home's Artifacts card reads its artifacts again. */
  private favoritesChanged(ev: any): void {
    const said = { type: "favorites", offered: true, keys: this.favoriteKeys(ev) };
    if (this.library) void this.library.webview.postMessage(said);
    void this.sidePanel.webview.postMessage(said);
    void this.homeArtifacts(new Set(said.keys));
  }
  /** An item as the page names it (media/library.js refOf), as DGC keeps a favorite: its kind and the id the Library
   *  lists it by. Only an item the Library was shown: one the page made up is nothing. */
  private favoriteItem(item: any): { kind: string; id: string } | undefined {
    const kind = String(item?.kind || ""), id = typeof item?.id === "string" ? item.id : "";
    if (kind === "artifact") return this.libraryArtifacts.has(id) ? { kind, id } : undefined;
    if (kind === "widget") return WIDGET_ID.test(id) && CONVERSATION_ID.test(String(item.chat_id || "")) ? { kind, id } : undefined;
    if (kind === "chart") { const key = `${String(item.chat_id || "")}:${id}`; return this.libraryCharts.has(key) ? { kind, id: key } : undefined; }
    if (kind === "workfile") { const ref = typeof item.ref === "string" ? item.ref : ""; return this.workRefs.has(ref) ? { kind, id: ref } : undefined; }
    if (kind === "image" || kind === "video") {
      const asked = typeof item.path === "string" ? item.path : "";
      const path = kind === "image" ? (this.workImagePaths.has(asked) ? asked : "") : (asked && videoPathAllowed(asked) === asked ? asked : "");
      return path ? { kind, id: path } : undefined;
    }
    if (kind === "file") {
      const ref = this.libraryRef({ id: item.id, source: item.source, project_id: item.project_id, chat_id: item.chat_id });
      const known = ref ? this.libraryFiles.get(ref.attachment_id) : undefined;
      if (!ref || !known || this.libraryRef(known)?.conversation_id !== ref.conversation_id || this.libraryRef(known)?.project_id !== ref.project_id) return undefined;
      return { kind, id: ref.attachment_id };
    }
    return undefined;
  }
  /** A row's star (or its menu's Add to / Remove from Favorites): asked of DGC, whose list is then said everywhere.
   *  Refused, the page is told the list as it is (its star goes back) and the person why. */
  private async favoriteSet(panel: vscode.WebviewPanel, message: any): Promise<void> {
    if (!this.favoritesOffer() || typeof message?.on !== "boolean") return;
    const item = this.favoriteItem(message.item);
    if (!item) { await this.favoritesSay(panel); return; }
    try { this.favoritesChanged(await this.host!.favorites!({ ...item, on: message.on })); }
    catch (err: any) {
      await this.favoritesSay(panel);
      void vscode.window.showWarningMessage(`That couldn't be ${message.on ? "added to" : "removed from"} your Favorites: ${String(err?.message || err)}`);
    }
  }
  /** Something left the Library (removed, deleted, moved to the trash): it is no favorite any more. Never throws. */
  private async favoriteForget(kind: string, id: string): Promise<void> {
    if (!this.favoritesOffer() || !id) return;
    try { this.favoritesChanged(await this.host!.favorites!({ kind, id, on: false })); } catch { /* it stays starred in DGC's list, and shows nowhere */ }
  }

  // ---- canvas: a document or code in a real editor beside the chat, that both of you change

  /** The chat and canvas a file belongs to, when it's a canvas's file (`<chat root>/canvas/<chat>/<canvas>/<file>`). */
  canvasOf(path: string): { conversation: string; canvas: string } | undefined {
    if (/(^|[\\/])\.\.([\\/]|$)/.test(String(path || ""))) return undefined;      // never a path that climbs out
    const m = CANVAS_PATH.exec(String(path || ""));
    return m ? { conversation: m[1], canvas: m[2] } : undefined;
  }

  /** The canvas in an editor beside the chat. A change the reply made goes into an open document as an edit (Undo
   *  takes it back) and is saved; a document with your unsaved typing is left alone: VS Code asks when you save. */
  private async showCanvas(conversation: string, view: any, focus: boolean): Promise<void> {
    const path = String(view?.path || "");
    if (this.canvasOf(path)?.conversation !== conversation) return;
    const uri = vscode.Uri.file(path);
    const open = vscode.workspace.textDocuments.find((d) => d.uri.fsPath === uri.fsPath);
    try {
      if (open && typeof view.text === "string" && open.getText() !== view.text) {
        if (open.isDirty) {
          void vscode.window.showWarningMessage(`ChatDGC changed “${view.title}” while you were typing in it. Your changes aren't saved yet: when you save, VS Code lets you compare and choose.`);
        } else {
          const edit = new vscode.WorkspaceEdit();
          edit.replace(uri, new vscode.Range(open.positionAt(0), open.positionAt(open.getText().length)), view.text);
          if (await vscode.workspace.applyEdit(edit)) await open.save();
        }
      }
      // Shown already, formatted or as Markdown, it stays as it is; a document opens formatted, code in the editor.
      const shown = vscode.window.tabGroups.all.some((g) => g.activeTab && canvasTabPath(g.activeTab) === uri.fsPath);
      if (!shown || focus) {
        const options = { viewColumn: vscode.ViewColumn.Beside, preserveFocus: !focus, preview: false };
        const open = vscode.window.tabGroups.all.flatMap((g) => g.tabs).find((t) => canvasTabPath(t) === uri.fsPath);
        if (open?.input instanceof vscode.TabInputText) await vscode.window.showTextDocument(uri, { ...options, viewColumn: open.group.viewColumn });
        else if (/\.md$/i.test(path)) await vscode.commands.executeCommand("vscode.openWith", uri, CANVAS_DOC_VIEW, open ? { ...options, viewColumn: open.group.viewColumn } : options);
        else await vscode.window.showTextDocument(uri, options);
      }
    } catch (err: any) {
      void vscode.window.showWarningMessage(`The canvas couldn't be opened: ${String(err?.message || err)}`);
    }
  }

  private unsavedCanvas(conversation: string): boolean {
    return vscode.workspace.textDocuments.some((d) => d.isDirty && this.canvasOf(d.uri.fsPath)?.conversation === conversation);
  }

  /** Before a message goes, a canvas's unsaved typing is saved: the model reads the file. */
  private async saveCanvases(conversation: string): Promise<void> {
    this.canvasDocs?.flush();
    for (const doc of vscode.workspace.textDocuments) {
      if (doc.isDirty && this.canvasOf(doc.uri.fsPath)?.conversation === conversation) {
        try { await doc.save(); } catch { /* it goes as it was */ }
      }
    }
  }

  /** The canvas in front of you, for its commands: in the Markdown or code editor, or formatted (no text editor). */
  private canvasHere(): { path: string; editor?: vscode.TextEditor; conversation: string; canvas: string } | undefined {
    const editor = vscode.window.activeTextEditor;
    const path = this.canvasDocs?.active()?.uri.fsPath ?? (editor ? editor.document.uri.fsPath : "");
    const found = path ? this.canvasOf(path) : undefined;
    if (!found) {
      void vscode.window.showInformationMessage("Open a ChatDGC canvas first: ask a chat for a document or code to work on together.");
      return undefined;
    }
    return { path, editor: this.canvasDocs?.active() ? undefined : editor, ...found };
  }

  /** A reference added to a chat's prompt box, unsent (Ask in chat, from a design's canvas): its tab opens or shows.
   *  False when that isn't a chat. */
  composeRef(conversation: string, text: string): boolean {
    if (!CONVERSATION_ID.test(conversation) || !text) return false;
    const message = { type: "composeRef", text: text.slice(0, 700) };
    const tab = [...this.tabs].find((t) => t.conversation === conversation);
    if (tab?.opened) { tab.panel.reveal(undefined, true); this.post(tab, message); return true; }
    const before = new Set(this.tabs);
    this.open(conversation);
    const fresh = [...this.tabs].find((t) => !before.has(t)) ?? [...this.tabs].find((t) => t.conversation === conversation);
    if (fresh) (fresh.waitingSend ??= []).push(message);
    return !!fresh;
  }

  /** A message to the canvas's chat, as if typed there: its tab opens (or shows), and the page sends it. */
  private sendFromCanvas(conversation: string, text: string, selection?: Record<string, unknown>): void {
    const message = { type: "sendFromEditor", text, ...(selection ? { canvasSelection: selection } : {}) };
    const tab = [...this.tabs].find((t) => t.conversation === conversation);
    if (tab?.opened) { tab.panel.reveal(undefined, true); this.post(tab, message); return; }
    const before = new Set(this.tabs);
    this.open(conversation);
    const fresh = [...this.tabs].find((t) => !before.has(t)) ?? [...this.tabs].find((t) => t.conversation === conversation);
    if (fresh) (fresh.waitingSend ??= []).push(message);
  }

  /** Ask ChatDGC about the selected part of a canvas (the line the cursor is on, with nothing selected). Formatted,
   *  the page finds the selection's lines and asks (canvasAskAbout). */
  async canvasAsk(): Promise<void> {
    const here = this.canvasHere();
    if (!here) return;
    if (!here.editor) { this.canvasDocs?.askSelection(); return; }
    const sel = here.editor.selection, doc = here.editor.document;
    const text = doc.getText(sel.isEmpty ? doc.lineAt(sel.active.line).range : sel);
    if (!text.trim()) { void vscode.window.showInformationMessage("Select the part of the canvas to ask about."); return; }
    const first = sel.isEmpty ? sel.active.line : sel.start.line;
    const last = sel.isEmpty ? sel.active.line : (sel.end.character === 0 && sel.end.line > sel.start.line ? sel.end.line - 1 : sel.end.line);
    await this.canvasAskAbout(here.conversation, here.canvas, text, first + 1, last + 1);
  }

  /** Ask about lines `start`–`end` (1-based) of a canvas: what to change or know, then it goes from the chat's tab. */
  async canvasAskAbout(conversation: string, canvas: string, text: string, start: number, end: number): Promise<void> {
    const ask = await vscode.window.showInputBox({ title: "Ask ChatDGC about the selection", prompt: "What should change, or what do you want to know?",
                                                    placeHolder: "Make this friendlier", ignoreFocusOut: true });
    if (!ask?.trim()) return;
    await this.saveCanvases(conversation);
    this.sendFromCanvas(conversation, ask.trim(), { canvas_id: canvas, start_line: start, end_line: end, text: text.slice(0, 20_000) });
  }

  /** The canvas in front, the other way: formatted to Markdown, or Markdown to formatted. */
  async canvasSwitch(formatted: boolean): Promise<void> {
    const here = this.canvasHere();
    if (!here || !/\.md$/i.test(here.path)) return;
    await this.saveCanvases(here.conversation);
    const uri = vscode.Uri.file(here.path);
    const tab = vscode.window.tabGroups.activeTabGroup.activeTab;
    await vscode.commands.executeCommand("vscode.openWith", uri, formatted ? CANVAS_DOC_VIEW : "default", vscode.window.tabGroups.activeTabGroup.viewColumn);
    // In the same group VS Code swaps the editor in place, and the old tab is gone; one left beside it is closed.
    const left = tab && vscode.window.tabGroups.all.some((g) => g.tabs.includes(tab)) && tab !== vscode.window.tabGroups.activeTabGroup.activeTab;
    if (left && canvasTabPath(tab) === here.path) await vscode.window.tabGroups.close(tab, true).then(undefined, () => undefined);
  }

  /** The canvas shortcuts, for a document or for code. */
  async canvasShortcut(): Promise<void> {
    const here = this.canvasHere();
    if (!here) return;
    const code = !/\.md$/i.test(here.path);
    const items: [string, string][] = code
      ? [["Review the code", "Review the code in the canvas and suggest improvements as comments in it."],
         ["Add comments", "Add clear comments to the code in the canvas."],
         ["Add logs", "Add helpful logging to the code in the canvas."],
         ["Fix bugs", "Find and fix the bugs in the code in the canvas."],
         ["Port to another language…", ""]]
      : [["Suggest edits", "Improve the canvas where it needs it, and say what you changed."],
         ["Make it shorter", "Make the canvas shorter, keeping what matters."],
         ["Make it longer", "Make the canvas longer, with more useful detail."],
         ["Change the reading level…", ""],
         ["Add final polish", "Give the canvas a final polish: grammar, clarity and flow, without changing what it says."]];
    const pick = await vscode.window.showQuickPick(items.map(([label, ask]) => ({ label, ask })), { placeHolder: "What should ChatDGC do with this canvas?" });
    if (!pick) return;
    let ask = pick.ask;
    if (!ask && code) {
      const to = await vscode.window.showInputBox({ prompt: "Port the code to which language?", placeHolder: "TypeScript" });
      if (!to?.trim()) return;
      ask = `Port the code in the canvas to ${to.trim()}, in a new canvas.`;
    } else if (!ask) {
      const level = await vscode.window.showQuickPick(["A young child", "Middle school", "High school", "College", "Graduate school"],
                                                      { placeHolder: "Rewrite it for which reader?" });
      if (!level) return;
      ask = `Rewrite the canvas for a reader at this level: ${level}.`;
    }
    await this.saveCanvases(here.conversation);
    this.sendFromCanvas(here.conversation, ask);
  }

  /** Versions: any one compared with the canvas now (VS Code's diff), or restored. */
  async canvasVersions(): Promise<void> {
    const here = this.canvasHere();
    if (!here) return;
    await this.saveCanvases(here.conversation);
    this.ask({ kind: "canvasVersions" }, { type: "chatdgc_canvas", conversation_id: here.conversation, canvas_id: here.canvas, op: "get" });
  }

  private async pickVersion(conversation: string, view: any): Promise<void> {
    const versions = (Array.isArray(view.versions) ? view.versions : [])
      .filter((v: any) => this.canvasOf(String(v?.path || "").replace(/[\\/]\.versions[\\/][^\\/]+$/, "/x"))?.conversation === conversation).reverse();
    if (!versions.length) return;
    const when = (at: string) => { const t = Date.parse(at); return Number.isFinite(t) ? new Date(t).toLocaleString() : ""; };
    const pick = await vscode.window.showQuickPick(versions.map((v: any) => ({
      label: `Version ${v.n}${v.n === view.version ? " (now)" : ""}`, description: `${v.by === "user" ? "You" : "ChatDGC"} · ${v.note || ""}`,
      detail: when(v.at), v })), { placeHolder: `${view.title}: compare a version with the canvas now, or restore it` });
    if (!pick) return;
    const v = (pick as any).v;
    const choice = v.n === view.version ? "Compare with now"
      : await vscode.window.showQuickPick(["Compare with now", "Restore this version"], { placeHolder: `Version ${v.n}` });
    if (!choice) return;
    if (choice === "Restore this version") {
      this.ask({ kind: "canvasRestore" }, { type: "chatdgc_canvas", conversation_id: conversation, canvas_id: view.id, op: "restore", version: v.n });
      return;
    }
    await vscode.commands.executeCommand("vscode.diff", vscode.Uri.file(v.path), vscode.Uri.file(view.path), `${view.title}: version ${v.n} ↔ now`);
  }

  /** Download: Word, PDF or Markdown for a document (made.py lays it out), or the code file as it is. */
  async canvasDownload(): Promise<void> {
    const here = this.canvasHere();
    if (!here) return;
    await this.saveCanvases(here.conversation);
    const file = here.path, name = file.split(/[\\/]/).pop() || "canvas";
    const code = !/\.md$/i.test(file);
    const format = code ? { label: "The code file", format: "file", ext: name.split(".").pop() || "txt" }
      : await vscode.window.showQuickPick([{ label: "Word document (.docx)", format: "docx", ext: "docx" }, { label: "PDF", format: "pdf", ext: "pdf" },
                                           { label: "Markdown (.md)", format: "md", ext: "md" }], { placeHolder: "Download the canvas as" });
    if (!format) return;
    const base = name.replace(/\.[^.]+$/, "");
    // Made by the process into a private folder, then saved on the person's computer by the chat's own page (or, with
    // no tab on it, their browser): src/download.ts.
    const page = [...this.tabs].find((t) => t.conversation === here.conversation)?.panel.webview;
    try {
      await downloadMade(page, `${base}.${format.ext}`, async (target) => {
        const ev = await this.made({ kind: "canvasExport" }, { type: "chatdgc_canvas", conversation_id: here.conversation, canvas_id: here.canvas,
                                                              op: "export", format: format.format, path: target });
        return typeof ev?.path === "string" ? ev.path : target;
      });
    } catch (err: any) { void vscode.window.showWarningMessage(`The canvas wasn't downloaded: ${String(err?.message || err)}`); }
  }

  /** The canvas commands show in an editor's title bar and menus when the file in front is a canvas, in the Markdown
   *  or code editor or formatted (dgc.chatdgcCanvasFormatted says which, for the switch between them). */
  canvasContext(): vscode.Disposable {
    const set = () => {
      const tab = vscode.window.tabGroups.activeTabGroup.activeTab;
      const path = tab ? canvasTabPath(tab) : undefined;
      const canvas = !!(path && this.canvasOf(path));
      void vscode.commands.executeCommand("setContext", "dgc.chatdgcCanvas", canvas);
      void vscode.commands.executeCommand("setContext", "dgc.chatdgcCanvasFormatted", canvas && tab?.input instanceof vscode.TabInputCustom);
    };
    set();
    return vscode.Disposable.from(vscode.window.onDidChangeActiveTextEditor(set), vscode.window.tabGroups.onDidChangeTabs(set),
                                  vscode.window.tabGroups.onDidChangeTabGroups(set), ...(this.canvasDocs ? [this.canvasDocs.onDidChangeActive(set)] : []));
  }

  /** A made file, written where DGC opens files: in its own app, or a Markdown or CSV file in an editor tab. */
  private async openMade(path: string): Promise<void> {
    const uri = vscode.Uri.file(path);
    try {
      if (/\.(md|csv)$/i.test(path)) { await vscode.window.showTextDocument(uri, { preview: false }); return; }
      if (await vscode.env.openExternal(uri)) return;
    } catch { /* said below */ }
    void vscode.window.showWarningMessage(`${path.split(/[\\/]/).pop()} couldn't be opened here. Use Save a copy… to keep it.`);
  }

  private async fromLibrary(panel: vscode.WebviewPanel, message: any): Promise<void> {
    // A row's pin (src/dock.ts keeps what is pinned).
    if (dockOf(this.context).handle(message, (state) => { void panel.webview.postMessage(state); })) return;
    const ref = this.libraryRef(message?.file);
    const widget = message?.widget && WIDGET_ID.test(String(message.widget.id || "")) && CONVERSATION_ID.test(String(message.widget.chat_id || ""))
      ? { id: String(message.widget.id), chat: String(message.widget.chat_id), title: widgetName(message.widget.title) } : undefined;
    const artifact = message?.artifact && ARTIFACT_ID.test(String(message.artifact.id || "")) ? message.artifact : undefined;
    if (VIDEO_MESSAGES.has(String(message?.type || ""))) {
      await handleVideoMessage(message, (m) => { void panel.webview.postMessage(m); },
        { stop: this.host?.videosStop ? (job) => this.host!.videosStop!(job) : undefined });
      return;
    }
    switch (message?.type) {
      case "itemAct":
        await this.libraryAct(panel, message);
        return;
      case "favorites":
        await this.favoritesSay(panel);
        return;
      case "favorite":
        await this.favoriteSet(panel, message);
        return;
      case "itemCopied":
        // The page was handed a picture for the clipboard and could not put it there.
        if (message.ok !== true) void vscode.window.showWarningMessage("That couldn't be copied to the clipboard here. Use Save a copy… instead.");
        return;
      case "maker": {
        // A maker's name was pressed in the Library's editor tab: back to that chat, project, session or Pip.
        const maker = message.maker && typeof message.maker === "object" ? message.maker : {};
        const kind = String(maker.kind || ""), id = String(maker.id || "");
        if (kind === "chat" && CONVERSATION_ID.test(id)) this.open(id);
        else if (kind === "project" && PROJECT_ID.test(id)) this.openProject(id);
        else if ((kind === "session" && /^[A-Za-z0-9_-]{1,128}$/.test(id)) || (kind === "pip" && /^pip_[0-9a-f]{32}$/.test(id))) this.host?.openMaker?.({ kind, id, name: String(maker.name || "").slice(0, 120) });
        return;
      }
      case "settings":
        this.host?.openSettings?.(message.section === "security" ? "security" : "general");
        return;
      case "videoList":
        await this.libraryVideos(panel, message);
        return;
      case "workImages":
        await this.workImages(panel, message);
        return;
      case "workImage": case "workImageOpen": case "workImageReveal": case "workImageSave": case "workImageToProject":
        await this.workImage(panel, message);
        return;
      case "artifactList": {
        if (!this.artifacts || !this.artifactsOffer()) { void panel.webview.postMessage({ type: "artifactsOffered", on: false }); return; }
        try {
          const items = await this.artifacts.list();
          this.libraryArtifacts.clear();
          for (const a of Array.isArray(items) ? items : []) if (a && ARTIFACT_ID.test(String(a.id || ""))) this.libraryArtifacts.set(String(a.id), a);
          void panel.webview.postMessage({ type: "artifacts", items });
        }
        catch (err: any) { void panel.webview.postMessage({ type: "error", message: `Your artifacts couldn't be listed: ${String(err?.message || err)}` }); }
        return;
      }
      case "artifactOpen":
        // (A file the page names is used only when it is that very artifact's working file, as the hub knows it.)
        if (artifact) this.artifacts?.open(String(artifact.id), { type: String(artifact.type || ""), title: String(artifact.title || ""),
                                                                   ...(typeof artifact.file === "string" && this.artifacts.docAt(artifact.file)?.id === String(artifact.id) ? { file: artifact.file } : {}) });
        return;
      case "artifactExport":
        if (artifact && typeof message.format === "string") {
          void this.artifacts?.exportArtifact({ id: String(artifact.id), title: String(artifact.title || "artifact").slice(0, 200), type: String(artifact.type || ""),
                                                exports: Array.isArray(artifact.exports) ? artifact.exports.filter((f: unknown) => typeof f === "string") : [] }, message.format,
                                                undefined, panel.webview);
        }
        return;
      case "artifactRemove":
        if (artifact && this.artifacts) {
          // Asked first, in VS Code's own words: it goes to DGC's trash, so it can be recovered.
          if (await this.artifacts.remove({ id: String(artifact.id), title: String(artifact.title || "this artifact").slice(0, 120) })) {
            void dockOf(this.context).forget("artifact", String(artifact.id));
            void this.favoriteForget("artifact", String(artifact.id));
            void panel.webview.postMessage({ type: "artifactRemoved", id: String(artifact.id) });
          }
        }
        return;
      case "widgets": {
        void panel.webview.postMessage({ type: "widgetsOffered", on: this.widgetLibrary() });
        if (!this.widgetLibrary()) return;
        const offset = Number.isInteger(message.offset) && message.offset >= 0 ? message.offset : 0;
        this.libraryAsk(panel, "widgets", { type: "chatdgc_widgets", op: "list", ...(typeof message.query === "string" && message.query.trim()
          ? { query: message.query.slice(0, 200) } : {}), limit: 60, offset });
        return;
      }
      case "charts": {
        // The charts ChatDGC's replies drew, for Widgets: only a ChatDGC that lists them is asked.
        void panel.webview.postMessage({ type: "chartsOffered", on: this.chartLibrary() });
        if (!this.chartLibrary()) return;
        const offset = Number.isInteger(message.offset) && message.offset >= 0 ? message.offset : 0;
        this.libraryAsk(panel, "charts", { type: "chatdgc_widgets", op: "charts", ...(typeof message.query === "string" && message.query.trim()
          ? { query: message.query.slice(0, 200) } : {}), limit: 60, offset });
        return;
      }
      case "workFiles":
        await this.workFiles(panel, message);
        return;
      case "workFilePic": {
        // A Work picture's own small picture, for its row.
        const ref = typeof message.ref === "string" ? message.ref : "", known = this.workRefs.get(ref);
        if (!known || known.kind !== "image") return;
        try { const got = await this.workFile(known); if (got.data) void panel.webview.postMessage({ type: "workFileData", ref, data: got.data }); else void panel.webview.postMessage({ type: "workFileData", ref }); }
        catch { void panel.webview.postMessage({ type: "workFileData", ref }); }
        return;
      }
      case "widgetOpen":
        if (widget) {
          const open = this.widgetPanels.get(widget.id);
          if (open) open.reveal(undefined, false);
          else this.libraryAsk(panel, "widgetGet", { type: "chatdgc_widgets", op: "get", conversation_id: widget.chat, widget_id: widget.id });
        }
        return;
      case "widgetChat":
        if (widget) this.open(widget.chat);
        return;
      case "widgetRemove": {
        if (!widget) return;
        const DELETE = "Delete";
        const choice = await vscode.window.showWarningMessage(
          `Delete the widget “${widget.title}”? Its card stays in the chat, marked as deleted. This can't be undone.`, { modal: true }, DELETE);
        if (choice === DELETE) { void dockOf(this.context).forget("widget", widget.id); void this.favoriteForget("widget", widget.id); }
        if (choice === DELETE) this.libraryAsk(panel, "widgetRemove", { type: "chatdgc_widgets", op: "remove", conversation_id: widget.chat, widget_id: widget.id });
        return;
      }
      case "ready":
        void panel.webview.postMessage(dockOf(this.context).state());     // what is pinned, for each row's pin
        void this.favoritesSay(panel);                                    // what is starred, for each row's star
        void panel.webview.postMessage({ type: "widgetsOffered", on: this.widgetLibrary() });
        void panel.webview.postMessage({ type: "workImagesOffered", on: !!this.host?.imagesOffered?.() && !!this.host?.imagesLibrary });
        void panel.webview.postMessage({ type: "artifactsOffered", on: !!this.artifactsOffer() });
        void panel.webview.postMessage({ type: "videosOffered", on: !!this.host?.videosOffered?.() && !!this.host?.videosLibrary });
        void panel.webview.postMessage({ type: "chartsOffered", on: this.chartLibrary() });
        void panel.webview.postMessage({ type: "workFilesOffered", on: this.workFilesOffered() });
        if (this.libraryView) { void panel.webview.postMessage({ type: "view", view: this.libraryView }); this.libraryView = ""; }
        // falls through: the files are asked for as a list is
      case "list": {
        const kind = LIBRARY_KINDS.has(String(message.kind)) ? String(message.kind) : "";
        const offset = Number.isInteger(message.offset) && message.offset >= 0 ? message.offset : 0;
        const origin = message.origin === "made" || message.origin === "uploaded" ? message.origin : "";
        this.libraryAsk(panel, "library", { type: "chatdgc_library", ...(typeof message.query === "string" && message.query.trim()
          ? { query: message.query.slice(0, 200) } : {}), ...(kind ? { kind } : {}), ...(origin ? { origin } : {}), limit: 60, offset });
        return;
      }
      case "image":
        if (ref?.conversation_id) this.libraryAsk(panel, "libraryImage", { type: "chatdgc_file", conversation_id: ref.conversation_id, attachment_id: ref.attachment_id });
        return;
      case "open":
        if (ref?.project_id) this.openProject(ref.project_id); else if (ref?.conversation_id) this.open(ref.conversation_id);
        return;
      case "use": {
        // Use in a new chat: a new chat's tab, with the file attached and waiting for what you'll ask.
        if (!ref) return;
        const before = new Set(this.tabs);
        this.open("");
        const tab = [...this.tabs].find((t) => !before.has(t));
        if (tab) tab.waitingAttach = [this.libraryItem(message.file, ref)];
        return;
      }
      case "save": {
        // Save a copy…: the process writes it into a private folder; the Library's page saves it on the person's computer.
        if (!ref) return;
        const name = String(message.file?.name || "file").replace(/[\\/:*?"<>|]+/g, " ").trim() || "file";
        try {
          await downloadMade(panel.webview, name, async (target) => {
            const ev = await this.made({ kind: "librarySave" }, { type: "chatdgc_library_file", op: "save", ...ref, path: target });
            return typeof ev?.path === "string" ? ev.path : target;
          });
        } catch (err: any) { void panel.webview.postMessage({ type: "error", message: String(err?.message || err) }); }
        return;
      }
      case "saveToProject": {
        // A picture in the Library, copied into the open project (assets/ unless you pick another place).
        if (!ref || message.file?.type !== "image") return;
        const target = await projectTarget(String(message.file?.name || "image.png"));
        if (target) this.libraryAsk(panel, "librarySave", { type: "chatdgc_library_file", op: "save", ...ref, path: target.fsPath });
        return;
      }
      case "toProject": {
        if (!ref) return;
        const projects = await this.projectList();
        const choice = await vscode.window.showQuickPick(projects.map((p) => ({ label: `$(folder) ${p.name}`, id: p.id })),
          { placeHolder: projects.length ? "Add a copy to a space: every chat in it can read it" : "No spaces yet: make one from the side bar" });
        if (!choice) return;
        this.libraryAsk(panel, "libraryChange", { type: "chatdgc_library_file", op: "to_project", ...ref, target_project: choice.id });
        return;
      }
      case "remove": {
        if (!ref) return;
        const DELETE = "Delete";
        const choice = await vscode.window.showWarningMessage(
          `Delete “${chatTitle(String(message.file?.name || "this file"))}” from your Library? The chat it's in keeps its name, marked as no longer available. This can't be undone.`,
          { modal: true }, DELETE);
        if (choice === DELETE) { void dockOf(this.context).forget("file", ref.attachment_id); void this.favoriteForget("file", ref.attachment_id); }
        if (choice === DELETE) this.libraryAsk(panel, "libraryChange", { type: "chatdgc_library_file", op: "remove", ...ref });
        return;
      }
    }
  }

  /** An item's menu in the Library (the side bar's tab and its editor tab alike): Open, Open in editor, Save a copy…,
   *  Copy, Copy path, Reveal in file manager, Rename…, Remove…. ONE route: the page names an item (its kind, and its id
   *  or its path) and which of the eight; everything else is the host's own. An item is acted on only if the Library
   *  was shown it (an artifact or a file the backend listed, an image images_library listed, a video videos_library
   *  listed), and its file, title and content are read from here, never taken from the page. What a kind cannot do
   *  is not done (the page's menu shows that row off, with why). */
  private async libraryAct(panel: vscode.WebviewPanel, message: any): Promise<void> {
    const act = String(message?.act || ""), item = message?.item && typeof message.item === "object" ? message.item : {};
    if (!ITEM_ACTS.has(act)) return;
    const say = (words: string) => { void panel.webview.postMessage({ type: "itemSaid", words }); };
    const copyText = async (text: string, words: string) => {
      try { await vscode.env.clipboard.writeText(text); say(words); }
      catch { void vscode.window.showWarningMessage("That couldn't be copied to the clipboard here."); }
    };
    const kind = String(item.kind || "");
    if (kind === "artifact") {
      const known = this.libraryArtifacts.get(String(item.id || ""));
      if (!known || !this.artifacts) return;
      const id = String(known.id), type = String(known.type || ""), title = String(known.title || "").slice(0, 200) || "this artifact";
      const file = type === "doc" && typeof known.file === "string" && known.file ? known.file as string : "";
      const formats: string[] = Array.isArray(known.exports) ? known.exports.filter((f: unknown) => typeof f === "string") : [];
      switch (act) {
        case "open": this.artifacts.open(id, { type, title, ...(file ? { file } : {}) }); return;
        case "editor":
          // A doc is a Markdown file: here it opens as one, in an editor tab (Open shows it formatted).
          if (file) { try { await vscode.window.showTextDocument(vscode.Uri.file(file), { preview: false }); } catch (err: any) { void vscode.window.showWarningMessage(`“${title}” couldn't be opened: ${String(err?.message || err)}`); } }
          return;
        case "save": {
          // The formats the editor offers for its kind (a page as .html), then its own save dialog.
          if (!formats.length) return;
          const format = formats.length === 1 ? formats[0]
            : (await vscode.window.showQuickPick(formats.map((f) => ({ label: formatLabel(type, f) || f.toUpperCase(), format: f })), { placeHolder: `Save a copy of “${title}” as` }) as any)?.format;
          if (typeof format === "string") await this.artifacts.exportArtifact({ id, title, type, exports: formats }, format, undefined, panel.webview);
          return;
        }
        case "copy": {
          if (type !== "doc") return;
          const now = await this.artifacts.detail(id);
          if (now && typeof now.content === "string") await copyText(now.content, "Text copied");
          else void vscode.window.showWarningMessage(`“${title}” couldn't be read to copy it.`);
          return;
        }
        case "path": if (file) await copyText(file, "Path copied"); return;
        case "reveal": if (file) await vscode.commands.executeCommand("revealFileInOS", vscode.Uri.file(file)); return;
        case "rename":
          if (type !== "page" && await this.artifacts.rename({ id, title, type })) void panel.webview.postMessage({ type: "artifactChanged" });
          return;
        case "remove":
          // Asked first (Artifacts.remove: a modal): it goes to DGC's trash, so it can be recovered.
          if (await this.artifacts.remove({ id, title: title.slice(0, 120) })) {
            this.libraryArtifacts.delete(id);
            void dockOf(this.context).forget("artifact", id);
            void this.favoriteForget("artifact", id);
            void panel.webview.postMessage({ type: "artifactRemoved", id });
          }
          return;
      }
      return;
    }
    if (kind === "widget") {
      // (A widget lives in its chat: opened beside it, or deleted from it, as its row's own buttons do.)
      const widget = { id: String(item.id || ""), chat_id: String(item.chat_id || "") };
      if (act === "open") await this.fromLibrary(panel, { type: "widgetOpen", widget });
      else if (act === "remove") await this.fromLibrary(panel, { type: "widgetRemove", widget });
      return;
    }
    if (kind === "chart") {
      // (A chart is its reply's: it opens its chat there, and nothing else.)
      const known = this.libraryCharts.get(`${String(item.chat_id || "")}:${String(item.id || "")}`);
      if (known && act === "open") this.openAt(known.chat, known.message, known.index);
      return;
    }
    if (kind === "workfile") {
      const known = this.workRefs.get(typeof item.ref === "string" ? item.ref : "");
      if (known) await this.workFileAct(panel, act, known, String(item.ref), say, copyText);
      return;
    }
    if (kind === "image" || kind === "video") {
      const asked = typeof item.path === "string" ? item.path : "";
      const path = kind === "image" ? (this.workImagePaths.has(asked) ? asked : "") : (asked && videoPathAllowed(asked) === asked ? asked : "");
      if (!path) return;
      const uri = vscode.Uri.file(path), name = path.split(/[\\/]/).pop() || kind;
      try {
        switch (act) {
          case "open": case "editor": await vscode.commands.executeCommand("vscode.open", uri); return;
          case "reveal": await vscode.commands.executeCommand("revealFileInOS", uri); return;
          case "path": await copyText(path, "Path copied"); return;
          case "save": {
            if (kind === "image") { await this.workImage(panel, { type: "workImageSave", path }); return; }
            await downloadFile(panel.webview, path, name);       // to the person's computer (src/download.ts)
            return;
          }
          case "copy": {
            // An image goes to the clipboard as a picture, which only the page can write: it is handed the bytes.
            if (kind !== "image") return;
            const stat = await vscode.workspace.fs.stat(uri);
            if (stat.size > MAX_COPY_IMAGE) { void vscode.window.showWarningMessage(`${name} is too large to copy. Use Save a copy… instead.`); return; }
            const bytes = await vscode.workspace.fs.readFile(uri);
            const ext = (path.match(WORK_IMAGE)?.[1] || "png").toLowerCase();
            void panel.webview.postMessage({ type: "itemCopy", key: `image:${path}`, data: `data:${ext === "jpg" || ext === "jpeg" ? "image/jpeg" : `image/${ext}`};base64,${Buffer.from(bytes).toString("base64")}` });
            return;
          }
          case "remove": {
            // Asked first. The file goes to the computer's trash (never deleted outright), with the note DGC wrote
            // beside it (and a video's poster): the Library lists only files that are still there.
            const TRASH = "Move to Trash";
            const choice = await vscode.window.showWarningMessage(`Remove “${name}”?`,
              { modal: true, detail: `${path} goes to the trash of the computer it's on, where it can be recovered. It leaves the Library.` }, TRASH);
            if (choice !== TRASH) return;
            // (Over Remote-SSH the editor has no trash for the remote's files: DGC uses that computer's own, src/trash.ts.)
            await trashFile(() => vscode.workspace.fs.delete(uri, { useTrash: true }), uri.fsPath || path);
            for (const beside of await this.besideMade(path)) { try { await trashFile(() => vscode.workspace.fs.delete(vscode.Uri.file(beside), { useTrash: true }), beside); } catch { /* the item itself is what was asked for */ } }
            if (kind === "image") this.workImagePaths.delete(path);
            void this.favoriteForget(kind, path);
            void panel.webview.postMessage({ type: "refresh" });
            this.imagesMade();
            return;
          }
        }
      } catch (err: any) {
        void vscode.window.showWarningMessage(`${name}: ${String(err?.message || err)}`);
      }
      return;
    }
    if (kind === "file") {
      const ref = this.libraryRef({ id: item.id, source: item.source, project_id: item.project_id, chat_id: item.chat_id });
      const known = ref ? this.libraryFiles.get(ref.attachment_id) : undefined;
      // (The file the backend listed under that id, in that chat or project: one named somewhere else is not it.)
      if (!ref || !known || this.libraryRef(known)?.conversation_id !== ref.conversation_id || this.libraryRef(known)?.project_id !== ref.project_id) return;
      if (act === "open" || act === "save" || act === "remove") { await this.fromLibrary(panel, { type: act, file: known }); return; }
      if (act === "copy" && known.type === "image" && ref.conversation_id) {
        this.libraryAsk(panel, "libraryCopy", { type: "chatdgc_file", conversation_id: ref.conversation_id, attachment_id: ref.attachment_id });
      }
    }
  }

  /** This ChatDGC lists the charts its replies drew (chatdgc_widgets op "charts"). */
  private chartLibrary(): boolean {
    try { return Number(this.host?.chatdgcOffers?.()?.chart_library) >= 1; } catch { return false; }
  }
  /** The charts DGC listed, as the pages are given them: each a reply's own (its id is its reply's, then which of the
   *  reply's charts), in a chat. Remembered, so only these open. */
  private chartsListed(ev: any): Array<Record<string, unknown>> {
    const out: Array<Record<string, unknown>> = [];
    if (this.libraryCharts.size >= 5000) this.libraryCharts.clear();
    for (const c of Array.isArray(ev?.widgets) ? ev.widgets : []) {
      const chat = String(c?.chat_id || ""), message = String(c?.message_id || ""), id = String(c?.id || ""), nth = /^(msg_[a-f0-9]{32}):(\d{1,4})$/.exec(id);
      if (!CONVERSATION_ID.test(chat) || !MESSAGE_ID.test(message) || !nth || nth[1] !== message) continue;
      this.libraryCharts.set(`${chat}:${id}`, { chat, message, index: Number(nth[2]) });
      out.push({ chat_id: chat, chat_title: String(c.chat_title || "").slice(0, 200), message_id: message, id, title: String(c.title || "").slice(0, 200) || "Chart", kind: "chart",
                 chart_type: String(c.chart_type || "").slice(0, 24), created_at: String(c.created_at || "").slice(0, 64),
                 ...(PROJECT_ID.test(String(c.project_id || "")) ? { project_id: String(c.project_id), project_name: String(c.project_name || "").slice(0, 120) } : {}) });
    }
    return out;
  }
  /** A chat in its tab, scrolled to one reply (and to one of its charts): the tab it is already in, or a new one, told
   *  once its chat has opened. */
  private openAt(conversation: string, message: string, chart?: number): void {
    if (!CONVERSATION_ID.test(conversation) || !MESSAGE_ID.test(message)) return;
    const say = { type: "showMessage", id: message, ...(Number.isInteger(chart) ? { chart } : {}) };
    const tab = [...this.tabs].find((t) => t.conversation === conversation);
    if (tab?.opened) { tab.panel.reveal(); this.post(tab, say); return; }
    const before = new Set(this.tabs);
    this.open(conversation);
    const fresh = [...this.tabs].find((t) => !before.has(t)) ?? [...this.tabs].find((t) => t.conversation === conversation);
    if (fresh) (fresh.waitingSend ??= []).push(say);
  }

  /** Its backend lists what you attached in Work sessions. */
  private workFilesOffered(): boolean {
    try { return !!this.host?.sessionAttachmentsOffered?.() && !!this.host?.sessionAttachments && !!this.host?.sessionAttachment; } catch { return false; }
  }
  /** The Library's Files, Work's part (list_session_attachments): the pictures you attached and the files you named
   *  with @ in Work sessions. The page is given each by a name of this host's own (`ref`), with its name, its kind,
   *  the session it is in and its project's name: never the session's file or a folder. */
  private async workFiles(panel: vscode.WebviewPanel, message: any): Promise<void> {
    void panel.webview.postMessage({ type: "workFilesOffered", on: this.workFilesOffered() });
    if (!this.workFilesOffered()) return;
    const seq = Number.isSafeInteger(message?.seq) ? message.seq : 0;
    const offset = Number.isInteger(message?.offset) && message.offset >= 0 ? message.offset : 0;
    const query = typeof message?.query === "string" ? message.query.trim().slice(0, 200) : "";
    try {
      const ev = await this.host!.sessionAttachments!({ ...(query ? { query } : {}), limit: 60, offset });
      if (this.workRefs.size >= 5000) this.workRefs.clear();
      const words = (value: unknown, max: number) => typeof value === "string" ? value.slice(0, max) : "";
      const files: Array<Record<string, unknown>> = [];
      for (const item of (Array.isArray(ev?.items) ? ev.items : []).slice(0, 60)) {
        const path = words(item?.path, 4096), id = words(item?.id, 32), kind = item?.kind === "image" ? "image" : item?.kind === "file" ? "file" : "";
        // (One of DGC's own session files, and an attachment's place in it: nothing else is ever asked for again.)
        const session = /[\\/]sessions[\\/][^\\/]+[\\/]([A-Za-z0-9_-]{1,128})\.json$/.exec(path);
        if (!kind || !session || /(^|[\\/])\.\.([\\/]|$)/.test(path) || !/^\d{1,6}:\d{1,4}$/.test(id)) continue;
        const name = (words(item.name, 200).split(/[\\/]/).pop() || "").replace(/[\u0000-\u001f]/g, "") || (kind === "image" ? "Picture" : "file");
        const ref = `wa_${createHash("sha256").update(`${path}\u0000${id}`).digest("hex").slice(0, 16)}`;
        this.workRefs.set(ref, { path, id, kind, name, project: words(item.project, 4096) });
        const at = Number(item.at);
        files.push({ ref, kind, name, ...(kind === "image" ? { mime: words(item.mime, 64), bytes: Number.isFinite(Number(item.bytes)) && Number(item.bytes) > 0 ? Number(item.bytes) : 0 } : {}),
                     created_at: Number.isFinite(at) && at > 0 ? new Date(at * 1000).toISOString() : "", session_name: words(item.session_name, 120), session_id: session[1], project_name: words(item.project_name, 120) });
      }
      void panel.webview.postMessage({ type: "workFiles", seq, offset, files, total: Number(ev?.total) || 0, next: Number.isInteger(ev?.next_offset) ? ev.next_offset : null });
    } catch (err: any) {
      void panel.webview.postMessage({ type: "workFiles", seq, offset, files: [], total: 0, next: null });
      void panel.webview.postMessage({ type: "error", message: `What you attached in Work couldn't be listed: ${String(err?.message || err)}` });
    }
  }
  /** One Work attachment, asked of DGC by what its listing gave and checked: the very attachment asked for, of the kind
   *  listed; a picture as a picture's data, a file as a place inside its own project. Throws when it is neither. */
  private async workFile(known: { path: string; id: string; kind: "image" | "file"; name: string; project: string }): Promise<{ data?: string; file?: string }> {
    const ev = await this.host!.sessionAttachment!(known.path, known.id);
    if (!ev || ev.id !== known.id || ev.kind !== known.kind) throw new Error(`${known.name} is no longer in its session.`);
    if (known.kind === "image") {
      if (typeof ev.data !== "string" || ev.data.length > MAX_WORK_PICTURE || !WORK_PICTURE_DATA.test(ev.data)) throw new Error(`${known.name} couldn't be read as a picture.`);
      return { data: ev.data };
    }
    const file = typeof ev.file_path === "string" ? ev.file_path : "", project = known.project.replace(/[\\/]+$/, "");
    const inside = !!project && (file.startsWith(`${project}/`) || file.startsWith(`${project}\\`)) && !/(^|[\\/])\.\.([\\/]|$)/.test(file) && !file.includes("\u0000");
    if (!file || file.length > 4096 || !inside) throw new Error(`${known.name} is not in its project any more.`);
    return { file };
  }
  /** An item's menu, for something you attached in a Work session. A picture is kept inside its session: Open shows a
   *  copy of it in the editor's picture viewer, Save a copy… writes one where you choose, Copy hands it to the page for
   *  the clipboard. A file is where it was, in its project: it opens in the editor, and has a path. Neither is renamed
   *  or removed here: a session is a record. */
  private async workFileAct(panel: vscode.WebviewPanel, act: string, known: { path: string; id: string; kind: "image" | "file"; name: string; project: string }, ref: string,
                            say: (words: string) => void, copyText: (text: string, words: string) => Promise<void>): Promise<void> {
    const picture = known.kind === "image";
    if (act === "rename" || act === "remove" || (picture && (act === "editor" || act === "path" || act === "reveal")) || (!picture && act === "copy")) return;
    try {
      const got = await this.workFile(known);
      if (picture) {
        const match = WORK_PICTURE_DATA.exec(got.data || "");
        if (!match) return;
        const bytes = Buffer.from(match[2], "base64"), ending = match[1] === "jpeg" ? "jpg" : match[1];
        const name = /\.[A-Za-z0-9]{1,5}$/.test(known.name) ? known.name : `${known.name}.${ending}`;
        if (act === "copy") { void panel.webview.postMessage({ type: "itemCopy", key: `workfile:${ref}`, data: got.data }); return; }
        if (act === "save") { await downloadBytes(panel.webview, name, bytes); return; }      // (src/download.ts)
        // Open: a copy of its own, for this user alone, in the editor's picture viewer.
        const folder = join(tmpdir(), "dgc-library-files", ref.slice(3));
        await fs.mkdir(folder, { recursive: true, mode: 0o700 });
        const target = join(folder, name.replace(/[\\/:*?"<>|]+/g, " "));
        await fs.writeFile(target, bytes, { mode: 0o600 });
        await vscode.commands.executeCommand("vscode.open", vscode.Uri.file(target), { preview: true });
        return;
      }
      const uri = vscode.Uri.file(got.file!);
      switch (act) {
        case "open": case "editor":
          try { await vscode.window.showTextDocument(uri, { preview: act === "open" }); }
          catch { await vscode.commands.executeCommand("vscode.open", uri); }       // not text: the editor's own viewer for it
          return;
        case "path": await copyText(got.file!, "Path copied"); return;
        case "reveal": await vscode.commands.executeCommand("revealFileInOS", uri); return;
        case "save": await downloadFile(panel.webview, got.file!, known.name); return;      // (src/download.ts)
      }
    } catch (err: any) {
      void vscode.window.showWarningMessage(`${known.name}: ${String(err?.message || err)}`);
    }
  }

  /** What DGC wrote beside an image or a video it made, to go to the trash with it: its note (`<name>.json`) and, for
   *  a video, the poster the note names. Only a note that is DGC's own and is about this very file: a project's own
   *  `<name>.json` is never touched. */
  private async besideMade(path: string): Promise<string[]> {
    const note = path.replace(/\.[^.\\/]+$/, ".json"), name = path.split(/[\\/]/).pop() || "";
    if (note === path) return [];
    try {
      const record = JSON.parse(Buffer.from(await vscode.workspace.fs.readFile(vscode.Uri.file(note))).toString("utf8"));
      if (!record || typeof record !== "object" || record.made_by !== "DGC" || record.file !== name) return [];
      const poster = typeof record.poster === "string" && /^[^\\/]+\.jpg$/i.test(record.poster) ? [path.slice(0, path.length - name.length) + record.poster] : [];
      return [note, ...poster];
    } catch { return []; }
  }

  /** A Library file as the composer shows it, and what a send says of it. */
  private libraryItem(file: any, ref: Record<string, string>): Record<string, unknown> {
    return { kind: "library", fileKind: String(file?.kind || "document"), name: String(file?.name || "file").slice(0, 120),
             size: Number(file?.size) || 0, chars: Number(file?.chars) || 0, ...ref };
  }

  /** A project's page: its chats, files and instructions, and a box that starts a chat in it. */
  openProject(project: string): void {
    if (!PROJECT_ID.test(project)) return;
    for (const tab of this.tabs) { if (tab.project === project) { tab.panel.reveal(); return; } }
    const panel = vscode.window.createWebviewPanel(CHATDGC_EDITOR, "Space", vscode.ViewColumn.Active, this.options());
    this.adopt(panel, "", false, project);
  }

  /** A tab VS Code kept across a reload: its webview remembered which conversation it showed. */
  async deserializeWebviewPanel(panel: vscode.WebviewPanel, state: any): Promise<void> {
    const id = CONVERSATION_ID.test(String(state?.conversation || "")) ? String(state.conversation) : "";
    if (id && [...this.tabs].some((tab) => tab.conversation === id)) { panel.dispose(); return; }
    panel.webview.options = this.options();
    this.adopt(panel, id, state?.temporary === true);
  }

  private options(): vscode.WebviewPanelOptions & vscode.WebviewOptions {
    return { enableScripts: true, retainContextWhenHidden: true, localResourceRoots: [this.context.extensionUri] };
  }

  // ---- interactive answers: a reply's widget (one self-contained HTML page) in a tab of its own beside the chat.
  // VS Code serves nothing to a frame inside a webview, and inline script in the chat page itself would open it up,
  // so a widget runs in its own webview: its own origin, a policy that loads nothing. Its page (DGC's part of it, which
  // holds the only handle to VS Code) says two things, and nothing else is heard: what its fields hold as you type
  // (kept, so it opens again as you left it) and, once open, what it shows (to the reply, which checks it).
  private readonly widgetPanels = new Map<string, vscode.WebviewPanel>();
  private readonly widgetPages = new Map<string, string>();         // the page each open tab shows
  private readonly widgetWaiting = new Map<string, string>();     // widget id -> its chat, while a reply waits

  /** The backend hears what a widget shows (ready.capabilities.chatdgc.widget_report). */
  private reportsWidgets(): boolean {
    try { return Number(this.host?.chatdgcOffers?.()?.widget_report) >= 1; } catch { return false; }
  }

  private widgetReport(id: string, report: { shown: boolean; text?: string; errors?: string[] }): void {
    const conversation = this.widgetWaiting.get(id);
    if (conversation === undefined) return;
    this.widgetWaiting.delete(id);
    this.host?.chatdgcSend({ type: "chatdgc_widget_report", request_id: this.nextId("widget"), conversation_id: conversation,
                             widget_id: id, shown: report.shown,
                             ...(report.shown ? { text: String(report.text || "").slice(0, 4000),
                                                  errors: (report.errors || []).slice(0, 3).map((e) => String(e).slice(0, 300)) } : {}) });
  }

  private widgetStates(): Record<string, { at: number; fields: WidgetField[] }> {
    try {
      const kept = this.context.globalState?.get<Record<string, { at: number; fields: WidgetField[] }>>(WIDGET_STATE_KEY);
      return kept && typeof kept === "object" ? kept : {};
    } catch { return {}; }
  }

  private keepWidgetState(key: string, fields: WidgetField[] | null): void {
    const all = this.widgetStates();
    if (fields) all[key] = { at: Date.now(), fields }; else delete all[key];
    const newest = Object.entries(all).sort((a, b) => b[1].at - a[1].at).slice(0, MAX_WIDGET_STATES);
    void Promise.resolve(this.context.globalState?.update(WIDGET_STATE_KEY, Object.fromEntries(newest))).catch(() => {});
  }

  private showWidget(id: string, html: string, title: string, focus: boolean, chat = ""): void {
    // One tab a widget: by its id, or (a ```widget block in a reply has none) by its page.
    const key = id || "page:" + createHash("sha256").update(html).digest("hex");
    const name = widgetName(title);
    const open = this.widgetPanels.get(key);
    if (open) {
      if (this.widgetPages.get(key) !== html) {
        // The reply fixed it: the new page, from its start.
        this.keepWidgetState(key, null);
        this.widgetPages.set(key, html);
        open.title = name;
        open.webview.html = widgetDocument(html, undefined, id && chat ? { id, chat, title: name } : undefined);
      }
      open.reveal(undefined, !focus);
      return;
    }
    const panel = vscode.window.createWebviewPanel(CHATDGC_WIDGET, name, { viewColumn: vscode.ViewColumn.Beside, preserveFocus: !focus },
                                                   { enableScripts: true, localResourceRoots: [] });
    this.adoptWidget(panel, key, id, chat, html, name);
  }

  private adoptWidget(panel: vscode.WebviewPanel, key: string, id: string, chat: string, html: string, name: string): void {
    panel.title = name;
    // Its tab's icon is its Folio at rest, in the palette the widget wears (src/dock.ts keeps it by the widget's id;
    // a page with no id yet wears the one its page gives it). It follows the palette once a list has given it one.
    const paint = () => {
      const icon = sessionIcon(this.context.extensionUri, "widget", key, dockOf(this.context).colour("widget", key));
      try { if (icon && String(panel.iconPath) !== String(icon)) panel.iconPath = icon; } catch { /* a tab on its way out */ }
    };
    paint();
    const worn = dockOf(this.context).onChange(paint);
    panel.onDidDispose(() => worn.dispose());
    panel.webview.html = widgetDocument(html, this.widgetStates()[key]?.fields, id && chat ? { id, chat, title: name } : undefined);
    this.widgetPanels.set(key, panel);
    this.widgetPages.set(key, html);
    panel.webview.onDidReceiveMessage((message: any) => {
      if (this.widgetPanels.get(key) !== panel || !message || typeof message !== "object") return;
      if (message.type === "state") {
        const fields = widgetFields(message.fields);
        if (fields) this.keepWidgetState(key, fields);
      } else if (message.type === "report" && id) {
        const errors = Array.isArray(message.errors) ? message.errors.filter((e: unknown) => typeof e === "string") : [];
        this.widgetReport(id, { shown: true, text: typeof message.text === "string" ? message.text : "", errors });
      }
    });
    panel.onDidDispose(() => { if (this.widgetPanels.get(key) === panel) { this.widgetPanels.delete(key); this.widgetPages.delete(key); } });
  }

  /** How many things one message may carry: what the backend says (ready.capabilities.chatdgc.attachments; 50 from the
   *  Limits for everyone, 10 Nov), or 10 from one that doesn't. */
  private attachmentLimit(): number {
    try {
      const said = this.host?.chatdgcOffers?.()?.attachments;
      return Number.isSafeInteger(said) && (said as number) >= 1 && (said as number) <= 500 ? said as number : MAX_ATTACHMENTS;
    } catch { return MAX_ATTACHMENTS; }
  }

  /** The window presets the backend takes (ready.capabilities.chatdgc.windows); none from one that doesn't say. */
  private windowPresets(): string[] {
    try {
      const offered = this.host?.chatdgcOffers?.()?.windows;
      return Array.isArray(offered) ? CHATDGC_WINDOWS.filter((w) => offered.includes(w)) : [];
    } catch { return []; }
  }

  /** The backend keeps widgets for the Library (ready.capabilities.chatdgc.widget_library). */
  private widgetLibrary(): boolean {
    try { return Number(this.host?.chatdgcOffers?.()?.widget_library) >= 1; } catch { return false; }
  }

  private readonly widgetRestores: { panel: vscode.WebviewPanel; id: string; chat: string }[] = [];

  /** A widget's tab VS Code kept across a restart: its page asked of the chat it's in, once the backend is up. */
  restoreWidget(panel: vscode.WebviewPanel, state: any): void {
    const ref = state?.dgcWidget;
    const id = String(ref?.id || ""), chat = String(ref?.chat || "");
    if (!WIDGET_ID.test(id) || !CONVERSATION_ID.test(chat) || this.widgetPanels.has(id)) { panel.dispose(); return; }
    panel.webview.options = { enableScripts: true, localResourceRoots: [] };
    panel.webview.html = widgetDocument(`<p style="color:var(--muted)">Opening ${escapeHtml(widgetName(ref?.title))}…</p>`, undefined,
                                        { id, chat, title: widgetName(ref?.title) });
    this.widgetRestores.push({ panel, id, chat });
    panel.onDidDispose(() => { const at = this.widgetRestores.findIndex((r) => r.panel === panel); if (at >= 0) this.widgetRestores.splice(at, 1); });
    this.restoreWidgets();
  }

  private restoreWidgets(): void {
    for (const waiting of [...this.widgetRestores]) {
      const offers = this.host?.chatdgcOffers?.() || {};
      if (!("version" in offers)) return;                // not ready yet: backendReady asks again
      this.widgetRestores.splice(this.widgetRestores.indexOf(waiting), 1);
      if (!this.widgetLibrary()) { waiting.panel.dispose(); continue; }
      const requestId = this.nextId("widgetRestore");
      this.requests.set(requestId, { kind: "widgetRestore", widgetPanel: waiting.panel });
      const outcome = this.host?.chatdgcSend({ type: "chatdgc_widgets", request_id: requestId, op: "get", conversation_id: waiting.chat, widget_id: waiting.id });
      if (outcome !== "sent") { this.requests.delete(requestId); this.widgetRestores.push(waiting); return; }
    }
  }


  private adopt(panel: vscode.WebviewPanel, conversation: string, temporary: boolean, project = "", take = false): void {
    panel.iconPath = this.chatdgcIcon();
    const tab: Tab = { panel, conversation, temporary, held: [], opened: false, picked: new Set(), ...(project ? { project } : {}),
                       ...(take ? { take } : {}), mic: { post: (message) => this.post(tab, message) } };
    this.tabs.add(tab);
    // Brought to the front, or covered by another tab: the home is told which chats are watched (a reply into the tab
    // the user is on is read as it comes; one into a tab in the background is New on Home until its tab is opened).
    let inFront = panel.visible;
    try { panel.onDidChangeViewState?.(() => { if (panel.visible !== inFront) { inFront = panel.visible; this.homeChanged(); } }); } catch { /* a panel that does not say */ }
    this.watchWindow();
    panel.onDidDispose(() => {
      this.tabs.delete(tab);
      for (const [id, asker] of this.requests) { if (asker.tab === tab) this.requests.delete(id); }
      this.host?.dictation?.()?.release(tab.mic);
      this.host?.readAloud?.()?.release(tab.mic);
      // Closed by the user while its reply is still being written: asked once, as a Work session's tab is.
      if (!this.closing) { this.closedMidReply(tab); this.sayShown(); }
    });
    panel.webview.onDidReceiveMessage((message) => { void this.fromTab(tab, message); });
    // Settings -> General -> Pictures in replies: this tab's pictures nobody folded or opened follow it at once.
    const pictures = onPicturesSetting((message) => this.post(tab, message));
    panel.onDidDispose(() => pictures.dispose());
    // The dock and this chat's colour: its tab's icon follows a change at once (and the page hears what the host keeps).
    this.paintIcon(tab);
    const docked = dockOf(this.context).onChange(() => { this.paintIcon(tab); this.post(tab, dockOf(this.context).state()); });
    panel.onDidDispose(() => docked.dispose());
    const asset = (name: string) => panel.webview.asWebviewUri(vscode.Uri.joinPath(this.context.extensionUri, ...name.split("/"))).toString();
    panel.webview.html = chatdgcDocument(asset, panel.webview.cspSource, linkFavicons());
  }

  /** A chat's tab icon is its Mote at rest, in the palette the chat wears: the same mark the dock and its own
   *  header show. A new chat with nothing sent yet, and a project's page, keep ChatDGC's plain mark. */
  private paintIcon(tab: Tab): void {
    const id = tab.conversation || "";
    const blob = id ? sessionIcon(this.context.extensionUri, "chat", id, dockOf(this.context).colour("chat", id)) : undefined;
    const icon = blob ?? this.chatdgcIcon(), said = String((icon as any).light ?? icon);
    if (tab.iconSaid === said) return;
    tab.iconSaid = said;
    try { tab.panel.iconPath = icon; } catch { /* a tab on its way out */ }
  }

  /** A click on something pinned to the dock: a chat in its tab; an artifact, a Library file or a widget where the
   *  Library's own row opens it. */
  async openFromDock(pin: DockPin): Promise<void> {
    if (pin.kind === "chat") { this.open(pin.id); return; }
    // A ChatDGC project pinned to the dock (13 Nov): its own page.
    if (pin.kind === "project") { if (PROJECT_ID.test(pin.id)) this.openProject(pin.id); return; }
    if (pin.kind === "artifact" && ARTIFACT_ID.test(pin.id)) {
      this.artifacts?.open(pin.id, { type: String(pin.look.type || ""), title: pin.title, ...(pin.ref.file ? { file: pin.ref.file } : {}) });
      return;
    }
    if (pin.kind === "file") {
      if (PROJECT_ID.test(String(pin.ref.project_id || ""))) this.openProject(pin.ref.project_id);
      else if (CONVERSATION_ID.test(String(pin.ref.chat_id || ""))) this.open(pin.ref.chat_id);
      return;
    }
    if (pin.kind === "widget" && WIDGET_ID.test(pin.id) && CONVERSATION_ID.test(String(pin.ref.chat_id || ""))) {
      const open = this.widgetPanels.get(pin.id);
      if (open) open.reveal(undefined, false);
      else this.ask({ kind: "widgetGet" }, { type: "chatdgc_widgets", op: "get", conversation_id: pin.ref.chat_id, widget_id: pin.id });
    }
  }

  // -- the wire

  private nextId(kind: string): string { return `cd-${kind}-${++this.seq}`; }

  /** Ask where each read-only tab's chat is open now (or after `first` ms), then every 30 seconds while any tab is
   *  read-only. Only a CLI that says it can (ready.capabilities.chatdgc.holder) is asked; otherwise the bar keeps its
   *  plain sentence. */
  private watchHolders(first = 0): void {
    if (this.holderTimer) { clearTimeout(this.holderTimer); this.holderTimer = undefined; }
    const chats = new Set([...this.tabs].filter((tab) => tab.elsewhere && tab.conversation).map((tab) => tab.conversation!));
    if (this.closing || !chats.size) return;
    let offered = false;
    try { offered = Number(this.host?.chatdgcOffers?.()?.holder) >= 1; } catch { offered = false; }
    if (first <= 0 && offered) {
      for (const conversation of chats) this.ask({ kind: "holder" }, { type: "chatdgc_holder", conversation_id: conversation });
    }
    this.holderTimer = setTimeout(() => { this.holderTimer = undefined; this.watchHolders(); }, first > 0 ? first : 30_000);
    (this.holderTimer as any).unref?.();
  }

  /** A request whose answer is awaited: the process's event, or its error's words as a rejection. */
  private made(asker: Omit<Asker, "done" | "failed">, cmd: Record<string, unknown>): Promise<any> {
    return new Promise((resolve, reject) => this.ask({ ...asker, done: resolve, failed: (message) => reject(new Error(message)) }, cmd));
  }

  private ask(asker: Asker, cmd: Record<string, unknown>): void {
    const requestId = this.nextId(asker.kind);
    this.requests.set(requestId, asker);
    while (this.requests.size > MAX_REQUESTS) { this.requests.delete(this.requests.keys().next().value as string); }
    this.deliver(asker, { ...cmd, request_id: requestId });
  }

  private deliver(asker: Asker, cmd: Record<string, unknown>): void {
    // D14: the chat's fallback goes with every turn it sends, and a saved provider's route with it, for that turn only.
    if (!("fallback" in cmd) && CHAT_TURNS.includes(String(cmd.type)) && this.fallbackOffered()
        && this.fallbacks.has(String(cmd.conversation_id || ""))) {
      const fallback = this.fallbacks.get(String(cmd.conversation_id || "")) || "";
      if (fallback.startsWith("provider:") && this.host?.chatdgcProviderRoute) {
        void this.host.chatdgcProviderRoute(fallback).then(
          (route) => { if (!this.closing) this.deliver(asker, { ...cmd, fallback, fallback_provider: route }); },
          () => { if (!this.closing) this.deliver(asker, { ...cmd, fallback: "" }); });   // its provider is gone: none
        return;
      }
      cmd = { ...cmd, fallback };
    }
    const model = String(cmd.model || asker.tab?.summary?.model || "");
    if (model.startsWith("provider:") && !cmd.provider && this.host?.chatdgcProviderRoute
        && CHAT_TURNS.includes(String(cmd.type))) {
      void this.host.chatdgcProviderRoute(model).then((provider) => {
        if (!this.closing) this.deliver(asker, { ...cmd, provider });
      }).catch((error) => {
        this.requests.delete(String(cmd.request_id || ""));
        if (asker.tab) this.post(asker.tab, { type: "error", message: String(error?.message || "Model provider unavailable.") });
      });
      return;
    }
    // Said as late as this: a command held while the backend started learns only now what it offers.
    if (cmd.type === "chatdgc_open" && !cmd.widget_reports && this.reportsWidgets()) cmd = { ...cmd, widget_reports: true };
    const outcome = this.host ? this.host.chatdgcSend(cmd) : "starting";
    if (outcome === "sent") return;
    if (outcome === "old_cli") {
      const message = "ChatDGC needs a newer DGC CLI. Run “DGC: Update CLI”, then open this chat again.";
      if (asker.tab) this.post(asker.tab, { type: "unavailable", message });
      if (asker.home) this.host?.postHome({ type: "chatdgc_list", available: false });
      return;
    }
    if (asker.tab) asker.tab.held.push(cmd);
    else if (asker.home) this.homeHeld = true;
  }

  /** The side bar's process finished its handshake: whatever waited for it goes now. `reattached`: it is the process
   *  this window left running (a ChatDGC reply kept it), so every chat already on screen is opened again from it,
   *  the reply so far in it; nothing is read from disk while that process holds the chat. */
  backendReady(reattached = false): void {
    this.answering.clear();
    // A new process knows nothing of what this window shows: said first, so each chat below opens as held or not.
    this.shownSaid = "";
    this.sayShown();
    for (const tab of this.tabs) {
      if (reattached && tab.opened && tab.conversation && !tab.held.some((cmd) => cmd.type === "chatdgc_open")) {
        this.ask({ tab, kind: "open" }, { type: "chatdgc_open", conversation_id: tab.conversation });
      }
      const held = tab.held.splice(0);
      for (const cmd of held) this.deliver({ tab, kind: "held" }, cmd);
      // A tab opened before the backend was ready asked for models too early: its picker showed nothing chosen.
      void this.models(tab);
    }
    // The home's list, asked again whatever happened before: an answer that came while the side bar's page wasn't
    // ready to hear it (or a request turned away mid-start) would otherwise leave the home without its Chat tab.
    this.homeHeld = false;
    if (this.host) this.homeRefresh();
    // A tab that loaded before the backend was up was told of no window sizes: now it knows them.
    for (const tab of this.tabs) { this.post(tab, { type: "windows", presets: this.windowPresets() }); this.post(tab, { type: "attachmentLimit", count: this.attachmentLimit() }); }
    for (const tab of this.tabs) this.post(tab, { type: "artifacts", offered: this.artifactsOffer() ?? null });
    // A new process's mods: each tab asks for them again.
    for (const tab of this.tabs) this.modsReady(tab);
    // And whether a chat can have a folder: a tab already open asks its chat's folder of this process.
    for (const tab of this.tabs) {
      this.post(tab, { type: "folderOffered", on: this.folderOffered() });
      this.post(tab, { type: "fallbackOffered", on: this.fallbackOffered() });
      this.post(tab, { type: "libraryOffered", on: this.libraryPictureOffered() });
      if (tab.opened && !tab.held.some((cmd) => cmd.type === "chatdgc_open")) this.askFolder(tab);
    }
    this.restoreWidgets();
  }

  /** The side bar's process went away: a reply in progress there has stopped. */
  backendLost(): void {
    this.answering.clear();
    this.shownSaid = "";
    for (const tab of this.tabs) {
      if (!tab.elsewhere) this.post(tab, { type: "lost", message: "DGC restarted, so this reply stopped. Continue it, or send again." });
    }
  }

  /** Q3 for a chat (closingTab.ts, dgc.closingAWorkingTab): its tab closed mid-reply. Kept running, the reply goes on
   *  and is saved (with no window too, set_detach_chatdgc); stopped, what it wrote so far is saved. Only where the
   *  process can keep it: an older CLI's reply goes on with the window, as it always did, and nothing is asked. */
  private closedMidReply(tab: Tab): void {
    const conversation = tab.conversation;
    if (!conversation || tab.elsewhere || !this.answering.has(conversation) || !this.host?.chatdgcKeepsRunning?.()) return;
    if ([...this.tabs].some((other) => other.conversation === conversation)) return;     // still shown in another tab
    const name = chatTitle(String(tab.summary?.title || tab.panel.title || "")).slice(0, 80);
    void keepRunningAfterClose({
      title: `“${name}” was still answering when you closed its tab`,
      keep: "The reply carries on and is saved, with no window too. Open the chat again from Chat to see it.",
      stop: "The reply stops now; what it wrote so far is saved.",
    }).then((keep) => {
      if (!keep && this.answering.has(conversation)) this.host?.chatdgcSend({ type: "chatdgc_cancel", conversation_id: conversation });
    }, () => { /* no answer: it goes on, as a dismissed question leaves it */ });
  }

  /** ChatDGC's own mods are the process's, one set for every chat: each tab draws them (media/mods.js) and keeps
   *  only the answers to its own requests. */
  onModsEvent(ev: any): void {
    for (const tab of this.tabs) this.post(tab, { type: "modsEvent", event: ev });
  }

  /** What each tab is told of its mods: whether there are any here, and whether DGC asks about the ones it writes. */
  private modsReady(tab: Tab): void {
    const offered = this.host?.chatdgcMods?.();
    this.post(tab, { type: "modsReady", capabilities: offered ? { mods: offered } : {} });
  }

  /** Every chatdgc_* event the side bar's process sends. */
  onEvent(ev: any): void {
    allowChatVideos(ev);                  // a video card's file: its player may read it (src/videoHost.ts)
    const requestId = typeof ev?.request_id === "string" ? ev.request_id : "";
    const asker = requestId ? this.requests.get(requestId) : undefined;
    const conversation = typeof ev?.conversation_id === "string" ? ev.conversation_id : "";
    // A tab whose chat another window's DGC holds shows it as last saved: nothing of a reply reaches it.
    const showing = (id: string) => [...this.tabs].filter((tab) => tab.conversation === id && !tab.elsewhere);
    const allShowing = (id: string) => [...this.tabs].filter((tab) => tab.conversation === id);
    switch (ev?.type) {
      case "chatdgc_held": {
        // Who writes to this chat: another window ("elsewhere", or "moved" when it took it from here), and its tabs
        // here are read-only with Open here; or this window ("here"), and a tab that wasn't waiting for that answer
        // opens it again, as it is now on this window's own backend.
        if (!CONVERSATION_ID.test(conversation)) return;
        const state = ev.state === "elsewhere" || ev.state === "moved" ? ev.state : ev.state === "here" ? "here" : "";
        if (!state) return;
        const pid = Number.isSafeInteger(ev.pid) && ev.pid > 0 ? Number(ev.pid) : undefined;
        const answering = asker?.kind === "open" ? asker.tab : undefined;      // its chatdgc_opened follows
        for (const tab of allShowing(conversation)) {
          if (state === "here") {
            tab.elsewhere = undefined;
            this.post(tab, { type: "elsewhere", state: "none", conversation });
            if (tab !== answering && tab.opened) this.ask({ tab, kind: "reopen" }, { type: "chatdgc_open", conversation_id: conversation });
          } else {
            const was = tab.elsewhere;
            const note = was && was.state === state ? was.note : undefined;   // the same holder, as last said
            tab.elsewhere = { state, ...(pid ? { pid } : {}), ...(note ? { note } : {}) };
            this.post(tab, { type: "elsewhere", state, conversation, ...(note ? { note } : {}) });
          }
        }
        if (state !== "here") this.answering.delete(conversation);        // not this window's reply to keep or stop
        // Where it is open and whether it is writing there: asked now, and again a moment after a move (the window
        // that took it names its editor once it has it).
        if (state !== "here") this.watchHolders(state === "moved" ? 3_000 : 0);
        return;
      }
      case "chatdgc_holder": {
        if (asker) this.requests.delete(requestId);
        if (asker?.kind !== "holder" || !CONVERSATION_ID.test(conversation)) return;
        const note = holderLine(holderFacts(ev), "chat");
        for (const tab of allShowing(conversation)) {
          if (!tab.elsewhere || JSON.stringify(tab.elsewhere.note) === JSON.stringify(note)) continue;
          if (note) tab.elsewhere.note = note; else delete tab.elsewhere.note;
          this.post(tab, { type: "elsewhere", state: tab.elsewhere.state, conversation, ...(note ? { note } : {}) });
        }
        return;
      }
      case "chatdgc_chats":
        if (asker?.kind === "projectChats") {
          this.requests.delete(requestId);
          const items = (Array.isArray(ev.chats) ? ev.chats : []).filter((chat: any) => CONVERSATION_ID.test(String(chat?.id || "")));
          if (asker.home) this.host?.postHome({ type: "chatdgc_project_chats", project: asker.project, items, total: Number(ev.total) || 0 });
          else if (asker.tab) this.post(asker.tab, { type: "projectChats", project: asker.project, items, total: Number(ev.total) || 0 });
          return;
        }
        if (asker?.kind === "archivedList") {
          // The archived chats, for "Archived (N)" at the Chat list's end: what Restore goes by is kept here.
          this.requests.delete(requestId);
          const items = (Array.isArray(ev.chats) ? ev.chats : []).filter((chat: any) => CONVERSATION_ID.test(String(chat?.id || "")));
          this.archivedListed = new Set(items.map((chat: any) => String(chat.id)));
          this.host?.postHome({ type: "chatdgc_archived", total: Number(ev.total) || 0, more: ev.next_offset !== null && ev.next_offset !== undefined, items });
          return;
        }
        if (asker?.home) {
          this.requests.delete(requestId);
          const chats = Array.isArray(ev.chats) ? ev.chats : [];
          this.host?.postHome({ type: "chatdgc_list", available: true, query: this.homeQuery, total: Number(ev.total) || 0,
                                more: ev.next_offset !== null && ev.next_offset !== undefined,
                                open: [...this.tabs].map((tab) => tab.conversation).filter(Boolean),
                                answering: [...this.answering],       // the chats writing a reply now (the dock's running dot)
                                watched: this.watchedChats(),         // the chats the user is on: a reply there is seen as it comes
                                items: chats.filter((chat: any) => CONVERSATION_ID.test(String(chat?.id || ""))) });
        }
        return;
      case "chatdgc_opened": {
        { const id = String(ev.conversation?.id || "");
          if (id) { if (ev.busy === true) this.answering.add(id); else this.answering.delete(id); }
          // D14: the chat's own fallback, as kept with its last reply (a new chat's: the last one you chose).
          if (id && !this.fallbacks.has(id)) this.fallbacks.set(id, typeof ev.conversation?.fallback === "string" ? ev.conversation.fallback.slice(0, 200) : ""); }
        if (asker?.kind === "branch") {
          // Branch in new chat: it opens in a tab of its own; the chat it came from stays.
          this.requests.delete(requestId);
          const id = String(ev.conversation?.id || "");
          if (CONVERSATION_ID.test(id)) this.open(id);
          this.homeChanged();
          return;
        }
        if (asker?.kind === "reopen") {
          // The chat is this window's now: shown as it is here, what you're typing and where you were reading kept.
          this.requests.delete(requestId);
          const tab = asker.tab;
          if (!tab || !this.tabs.has(tab) || tab.conversation !== String(ev.conversation?.id || "")) return;
          tab.summary = ev.conversation;
          this.post(tab, { type: "opened", conversation: ev.conversation, messages: ev.messages, earlier: ev.earlier,
                           busy: ev.busy === true, replyId: typeof ev.reply_id === "string" ? ev.reply_id : "", keep: true });
          this.askFolder(tab);                 // changed in the window that had it, perhaps
          return;
        }
        if (asker?.kind === "fork" || asker?.kind === "version") {
          // A new version, or another one shown: every tab on this chat shows the conversation as it is now. A
          // fork's request stays open: its turn is still to come.
          if (asker.kind === "version") this.requests.delete(requestId);
          const id = String(ev.conversation?.id || "");
          for (const tab of showing(id)) {
            this.post(tab, { type: "opened", conversation: ev.conversation, messages: ev.messages, earlier: ev.earlier,
                             busy: ev.busy === true, replyId: typeof ev.reply_id === "string" ? ev.reply_id : "", keep: true });
          }
          return;
        }
        if (!asker?.tab) return;
        this.requests.delete(requestId);
        const tab = asker.tab;
        if (tab.conversation !== String(ev.conversation?.id || "")) tab.folder = undefined;
        tab.conversation = String(ev.conversation?.id || "");
        this.paintIcon(tab);
        tab.temporary = ev.conversation?.temporary === true;
        tab.summary = ev.conversation;
        tab.opened = true;
        const page = tab.project && !(Array.isArray(ev.messages) && ev.messages.length) && ev.project?.name;
        tab.panel.title = page ? chatTitle(ev.project.name) : chatTitle(ev.conversation?.title);
        const waitingAttach = tab.waitingAttach?.splice(0) || [];
        this.post(tab, { type: "opened", conversation: ev.conversation, messages: ev.messages, earlier: ev.earlier,
                         busy: ev.busy === true, replyId: typeof ev.reply_id === "string" ? ev.reply_id : "",
                         ...(ev.project && typeof ev.project === "object" ? { project: ev.project } : {}) });
        if (waitingAttach.length) this.attachLibrary(tab, waitingAttach);
        for (const waiting of tab.waitingSend?.splice(0) || []) this.post(tab, waiting);
        this.askFolder(tab);
        this.sayShown();
        this.homeChanged();
        return;
      }
      case "chatdgc_folder": {
        // Asked, or changed (here or in another tab on the chat): every tab on it shows the folder it reads now.
        if (asker) this.requests.delete(requestId);
        if (!CONVERSATION_ID.test(conversation) || typeof ev.folder !== "string" || ev.folder.length > MAX_FOLDER_CHARS) return;
        const set = asker?.kind === "folderSet" ? asker.tab : undefined;
        for (const tab of allShowing(conversation)) {
          tab.folder = ev.folder;
          this.post(tab, { type: "folder", conversation, folder: ev.folder, ...(tab === set ? { mine: true } : {}) });
        }
        return;
      }
      case "chatdgc_work_brief": {
        // Continue in Work: the brief is written. Every tab on the chat stops showing it being written; the Work
        // session opens in the folder with the brief in its box, and nothing runs until the person sends it.
        if (asker) this.requests.delete(requestId);
        for (const tab of allShowing(conversation)) this.post(tab, { type: "briefing", on: false });
        if (asker?.kind !== "workBrief") return;
        const folder = typeof ev.folder === "string" ? ev.folder : "";
        const brief = typeof ev.brief === "string" ? ev.brief.slice(0, MAX_BRIEF_CHARS) : "";
        if (!folder || folder.length > MAX_FOLDER_CHARS || !brief.trim()) {
          if (asker.tab) this.post(asker.tab, { type: "workOpened", folder, opened: false, message: "DGC wrote no brief. Try Continue in Work again." });
          return;
        }
        void this.continueInWork(asker.tab, folder, brief);
        return;
      }
      case "chatdgc_library": {
        if (asker) this.requests.delete(requestId);
        if (asker?.kind === "libraryRecent") { this.recentWaiting.shift()?.(Array.isArray(ev.files) ? ev.files : []); return; }
        if (asker?.libraryPanel) {
          // What the Library is shown: an item's menu acts only on these (libraryAct).
          if (this.libraryFiles.size >= 5000) this.libraryFiles.clear();
          for (const f of Array.isArray(ev.files) ? ev.files : []) if (f && ATTACHMENT_ID.test(String(f.id || ""))) this.libraryFiles.set(String(f.id), f);
        }
        void asker?.libraryPanel?.webview.postMessage({ type: "library", files: Array.isArray(ev.files) ? ev.files : [], total: Number(ev.total) || 0,
          next: ev.next_offset ?? null, counts: ev.counts && typeof ev.counts === "object" ? ev.counts : {},
          origins: ev.origins && typeof ev.origins === "object" ? ev.origins : {} });
        return;
      }
      case "context_breakdown": {
        if (asker) this.requests.delete(requestId);
        if (!conversation) return;                        // a session's, not a chat's
        const breakdown = { window: ev.window, used: ev.used, source: ev.source, compact_at: ev.compact_at, buffer: ev.buffer,
                            free: ev.free, categories: Array.isArray(ev.categories) ? ev.categories : [],
                            ...(Array.isArray(ev.deferred) ? { deferred: ev.deferred } : {}) };
        for (const tab of showing(conversation)) this.post(tab, { type: "breakdown", conversation, breakdown });
        return;
      }
      case "chatdgc_widgets": {
        if (asker) this.requests.delete(requestId);
        if (asker?.kind === "widgets") {
          void asker.libraryPanel?.webview.postMessage({ type: "widgets", widgets: Array.isArray(ev.widgets) ? ev.widgets : [],
                                                         total: Number(ev.total) || 0, next: ev.next_offset ?? null });
          return;
        }
        if (asker?.kind === "charts") {
          void asker.libraryPanel?.webview.postMessage({ type: "charts", charts: this.chartsListed(ev), offset: asker.offset || 0, total: Number(ev.total) || 0, next: ev.next_offset ?? null });
          return;
        }
        if (asker?.kind === "homeWidgets") {
          // Home's Widgets card: the newest sixty, each with what its tile says and what opens it.
          const widgets = (Array.isArray(ev.widgets) ? ev.widgets : []).filter((w: any) => WIDGET_ID.test(String(w?.id || "")) && CONVERSATION_ID.test(String(w?.chat_id || "")))
            .map((w: any) => ({ id: String(w.id), title: widgetName(w.title), chat_id: String(w.chat_id), chat_title: String(w.chat_title || "").slice(0, 200), project_name: String(w.project_name || "").slice(0, 120), created_at: String(w.created_at || "") }));
          const more = ev.next_offset !== null && ev.next_offset !== undefined;
          // (The charts its replies drew are the Library's, under Widgets with its Kind filter; Home's card is the
          // widgets you use again, never a chart: decided 16 Nov.)
          this.host?.postHome({ type: "homeWidgets", offered: true, widgets: [...widgets, ...this.homeCards], more });
          return;
        }
        const w = ev.widget && typeof ev.widget === "object" ? ev.widget : null;
        const chat = String(ev.conversation_id || "");
        if (asker?.kind === "widgetGet" && w && WIDGET_ID.test(String(w.id || "")) && typeof w.html === "string") {
          this.showWidget(w.id, w.html, String(w.title || ""), true, chat);
        } else if (asker?.kind === "widgetRestore" && asker.widgetPanel && w && WIDGET_ID.test(String(w.id || "")) && typeof w.html === "string") {
          if (this.widgetPanels.has(w.id)) asker.widgetPanel.dispose();
          else this.adoptWidget(asker.widgetPanel, w.id, w.id, chat, w.html, widgetName(w.title));
        } else if (asker?.kind === "widgetRemove") {
          const id = String(ev.widget_id || "");
          this.widgetPanels.get(id)?.dispose();
          this.keepWidgetState(id, null);
          void asker.libraryPanel?.webview.postMessage({ type: "changed" });
          // Every tab on that chat hears it: its Widgets list marks it deleted, whether or not its reply is on screen.
          for (const tab of allShowing(chat)) this.post(tab, { type: "widgetRemoved", id });
          if (asker.tab) void this.library?.webview.postMessage({ type: "changed" });       // an open Library shows it gone too
        }
        return;
      }
      case "chatdgc_library_file": {
        if (asker) this.requests.delete(requestId);
        if (asker?.done) { asker.done(ev); return; }
        if (asker?.kind === "fileOpen" && typeof ev.path === "string" && ev.path === asker.path) { void this.openMade(ev.path); return; }
        if (asker?.kind === "fileEditor" && typeof ev.path === "string" && ev.path === asker.path) {
          void vscode.window.showTextDocument(vscode.Uri.file(ev.path), { preview: false }).then(undefined, () => { void this.openMade(ev.path); });
          return;
        }
        if (asker?.kind === "fileCopyText" && asker.tab && typeof ev.path === "string" && ev.path === asker.path) {
          // The copy was made to be read: its text goes to the clipboard (src/fileActs.ts checks it is text), and it is taken away.
          const tab = asker.tab, copy = ev.path;
          void projectFileAct("copy", copy, { say: (words) => this.post(tab, { type: "fileSaid", words }), picture: () => {}, copyFolder: async () => "", page: tab.panel.webview })
            .then(undefined, () => { void vscode.window.showWarningMessage("That file couldn't be read to copy it."); })
            .then(() => { try { rmSync(dirname(copy), { recursive: true, force: true }); } catch { /* on dispose */ } });
          return;
        }
        if (ev.op === "save" && typeof ev.path === "string") {
          void vscode.window.showInformationMessage(`Saved ${ev.path.split(/[\\/]/).pop()}.`);
        } else void asker?.libraryPanel?.webview.postMessage({ type: "changed" });
        return;
      }
      case "chatdgc_projects": {
        // Asked for, or broadcast after any change: the home's list and every tab (a project's page, a chat's
        // header) show them as they are now.
        if (asker) this.requests.delete(requestId);
        const projects = (Array.isArray(ev.projects) ? ev.projects : []).filter((p: any) => PROJECT_ID.test(String(p?.id || "")));
        if (asker?.kind === "projectsFor") { this.projectsWaiting.shift()?.(projects); return; }
        if (!asker || asker.home) this.host?.postHome({ type: "chatdgc_projects", projects });
        for (const tab of asker?.tab ? [asker.tab] : asker ? [] : [...this.tabs]) this.post(tab, { type: "projects", projects });
        return;
      }
      case "chatdgc_project": {
        if (asker) this.requests.delete(requestId);
        const id = String(ev.project?.id || "");
        const waiting = this.createWaiting.get(requestId);
        if (waiting) { this.createWaiting.delete(requestId); waiting(PROJECT_ID.test(id) ? id : ""); return; }
        if (asker?.kind === "projectCreate" && PROJECT_ID.test(id)) this.openProject(id);
        if (asker?.tab) this.post(asker.tab, { type: "projectSaved", project: ev.project ?? null });
        if (Array.isArray(ev.deleted) || ev.project === null) {
          // A deleted project: its page closes, and so does every tab on a chat that went with it.
          const gone = new Set((Array.isArray(ev.deleted) ? ev.deleted : []).map(String));
          for (const tab of [...this.tabs]) {
            if ((tab.project && tab.project === asker?.project) || gone.has(tab.conversation)) tab.panel.dispose();
          }
        }
        this.homeChanged();
        return;
      }
      case "chatdgc_earlier":
        if (asker?.tab) { this.requests.delete(requestId); this.post(asker.tab, { type: "earlier", messages: ev.messages, earlier: ev.earlier }); }
        return;
      case "chatdgc_outline":
        if (asker?.tab) {
          this.requests.delete(requestId);
          this.post(asker.tab, { type: "outline", conversation, prompts: Array.isArray(ev.prompts) ? ev.prompts : [] });
        }
        return;
      case "chatdgc_wakeups": {
        const items = (Array.isArray(ev.items) ? ev.items : []).filter((i: any) => i && typeof i.id === "string" && typeof i.at === "string")
          .slice(0, 8).map((i: any) => ({ id: String(i.id).slice(0, 32), at: String(i.at).slice(0, 40), why: String(i.why || "").slice(0, 200) }));
        if (conversation) { if (items.length) this.wakeRows.set(conversation, items); else this.wakeRows.delete(conversation); }
        for (const tab of showing(conversation)) this.post(tab, { type: "wakeups", items });
        return;
      }
      case "chatdgc_wakeup_due":
        this.wakeDue(conversation, String(ev.id || ""), String(ev.model || "").slice(0, 200));
        return;
      case "chatdgc_turn":
        if (ev.state === "ended" && requestId) this.requests.delete(requestId);
        if (conversation) { if (ev.state === "started") this.answering.add(conversation); else this.answering.delete(conversation); }
        this.homeChanged();                         // the side bar's dock shows which chats are answering
        if (ev.state === "ended") { try { this.host?.postHome({ type: "homeUsageStale" }); } catch { /* the side bar is closed */ } }   // Home's tokens
        for (const tab of showing(conversation)) this.post(tab, { type: "turn", state: ev.state, replyId: ev.reply_id });
        return;
      case "chatdgc_waiting":
        // The backend asked the model: the reply waits for it, with how long it usually takes to start (the screen
        // already shows the reply waiting from the moment Enter was pressed).
        for (const tab of showing(conversation)) {
          this.post(tab, { type: "waiting", messageId: ev.message_id, model: String(ev.model || "").slice(0, 200),
                           usual_s: typeof ev.usual_s === "number" && Number.isFinite(ev.usual_s) ? ev.usual_s : 0 });
        }
        return;
      case "chatdgc_delta":
        for (const tab of showing(conversation)) {
          this.post(tab, { type: "delta", messageId: ev.message_id, text: ev.text || "", thinking: ev.thinking || "" });
        }
        return;
      case "chatdgc_message":
        for (const tab of showing(conversation)) this.post(tab, { type: "message", message: ev.message });
        return;
      case "chatdgc_question":
        for (const tab of showing(conversation)) this.post(tab, { type: "question", messageId: ev.message_id, question: ev.question });
        return;
      case "chatdgc_images":
        for (const tab of showing(conversation)) this.post(tab, { type: "images", messageId: ev.message_id, images: ev.images });
        return;
      case "chatdgc_canvas": {
        const view = ev.canvas && typeof ev.canvas === "object" ? ev.canvas : null;
        if (!view || !CANVAS_ID.test(String(view.id || ""))) return;
        if (asker) this.requests.delete(requestId);
        if (asker?.kind === "canvasVersions") { void this.pickVersion(conversation, view); return; }
        // Asked to open it, a reply made or changed it, or a version came back: the editor beside the chat shows it.
        void this.showCanvas(conversation, view, asker?.kind === "canvasOpen");
        if (typeof ev.message_id === "string") {
          const card = { id: view.id, title: view.title, kind: view.kind, language: view.language, version: view.version, op: view.op };
          for (const tab of showing(conversation)) this.post(tab, { type: "canvas", messageId: ev.message_id, canvas: card });
        }
        return;
      }
      case "chatdgc_widget": {
        // An interactive answer: its card under the reply in every tab on the chat, and the widget itself in a tab
        // beside it (the chat keeps focus), as a canvas opens.
        const w = ev.widget && typeof ev.widget === "object" ? ev.widget : null;
        if (!w || !/^wg_[a-f0-9]{16}$/.test(String(w.id || "")) || typeof w.html !== "string" || w.html.length > 200_000) return;
        for (const tab of showing(conversation)) this.post(tab, { type: "widgetShown", messageId: ev.message_id, widget: w });
        // The reply waits to hear what it shows (from its page, once open), or at once that no tab shows the chat.
        if (this.reportsWidgets() && typeof conversation === "string" && conversation) this.widgetWaiting.set(w.id, conversation);
        if (showing(conversation).length) this.showWidget(w.id, w.html, String(w.title || ""), false, conversation);
        else {
          this.widgetReport(w.id, { shown: false });
          // Nobody is looking at that chat: the one "DGC made … · Open" notification offers it (once per page of it).
          const page = createHash("sha256").update(w.html).digest("hex").slice(0, 12);
          this.madeNotice?.offer({ key: `${w.id}.${page}`, version: 1, title: String(w.title || "A widget"), updated: this.widgetPages.has(w.id),
            open: () => this.showWidget(w.id, w.html, String(w.title || ""), true, typeof conversation === "string" ? conversation : "") });
        }
        return;
      }
      case "chatdgc_made":
        // A file the reply made: its card shows under the reply in every tab on the chat.
        if (ev.file && typeof ev.file === "object") for (const tab of showing(conversation)) this.post(tab, { type: "made", messageId: ev.message_id, file: ev.file });
        return;
      case "chatdgc_followups":
        if (Array.isArray(ev.followups)) {
          const followups = ev.followups.filter((f: unknown) => typeof f === "string").slice(0, 3);
          for (const tab of showing(conversation)) this.post(tab, { type: "followups", messageId: ev.message_id, followups });
        }
        return;
      case "mcp_app_card":
        // A plugin's own card (MCP Apps) a reply showed: every tab on the chat draws it above the reply's words.
        if (ev.surface === "chat") for (const tab of showing(String(ev.conversation_id || ""))) this.post(tab, { type: "mcpAppCard", card: ev });
        return;
      case "chatdgc_action":
        // A plugin's card under a reply, as it's put there or decided: every tab on the chat shows it.
        if (asker) this.requests.delete(requestId);
        if (ev.action && typeof ev.action === "object") {
          for (const tab of showing(conversation)) this.post(tab, { type: "action", messageId: ev.message_id, action: ev.action });
        }
        return;
      case "chatdgc_mentions":
        if (asker) this.requests.delete(requestId);
        if (asker?.tab) {
          this.post(asker.tab, { type: "mentionSources", offered: true, plugins: Array.isArray(ev.plugins) ? ev.plugins.slice(0, 40) : [],
                                 pips: Array.isArray(ev.pips) ? ev.pips.slice(0, 100) : [], error: typeof ev.error === "string" ? ev.error : "" });
        }
        return;
      case "chatdgc_pips": {
        if (asker) this.requests.delete(requestId);
        const pips = (Array.isArray(ev.pips) ? ev.pips : []).filter((p: any) => /^pip_[a-f0-9]{32}$/.test(String(p?.id || "")));
        this.pipsWaiting.shift()?.({ pips, error: typeof ev.error === "string" ? ev.error : "" });
        return;
      }
      case "chatdgc_research": {
        const research = ev.research && typeof ev.research === "object" ? ev.research : {};
        const tabs = showing(conversation);
        for (const tab of tabs) this.post(tab, { type: "research", messageId: ev.message_id, research });
        // Research takes minutes: when it ends out of sight, say so.
        if ((research.status === "done" || research.status === "failed") && !tabs.some((tab) => tab.panel.visible)) {
          const title = String(research.plan?.title || "your research").slice(0, 120);
          const said = research.status === "done" ? `Deep research finished: ${title}` : `Deep research didn't finish: ${title}`;
          void vscode.window.showInformationMessage(said, "Open").then((open) => { if (open) this.open(conversation); });
        }
        return;
      }
      case "chatdgc_file":
        if (asker?.tab && asker.kind === "fileCopyPicture") {
          // Copy, from a picture's menu in the chat: the picture, for the page to put on the clipboard.
          this.requests.delete(requestId);
          if (typeof ev.data === "string" && /^data:image\//.test(ev.data)) this.post(asker.tab, { type: "fileCopy", data: ev.data });
          else void vscode.window.showWarningMessage(`That picture couldn't be read to copy it${ev.error ? `: ${String(ev.error).slice(0, 200)}` : "."}`);
          return;
        }
        if (asker?.libraryPanel && asker.kind === "libraryCopy") {
          // Copy, from an item's menu: the picture, for the page to put on the clipboard.
          this.requests.delete(requestId);
          if (typeof ev.data === "string") void asker.libraryPanel.webview.postMessage({ type: "itemCopy", key: `file:${String(ev.attachment_id || "")}`, data: ev.data });
          else void vscode.window.showWarningMessage(`That file couldn't be read to copy it${ev.error ? `: ${String(ev.error).slice(0, 200)}` : "."}`);
          return;
        }
        if (asker?.libraryPanel) {
          this.requests.delete(requestId);
          void asker.libraryPanel.webview.postMessage({ type: "image", id: String(ev.attachment_id || ""),
            ...(typeof ev.data === "string" ? { data: ev.data } : { error: String(ev.error || "") }) });
          return;
        }
        if (asker?.tab) {
          this.requests.delete(requestId);
          this.post(asker.tab, { type: "image", id: String(ev.attachment_id || ""),
                                 ...(typeof ev.data === "string" ? { data: ev.data } : { error: String(ev.error || "") }) });
        }
        return;
      case "chatdgc_context":
        for (const tab of showing(conversation)) {
          this.post(tab, { type: "context", window: ev.window, limit: ev.limit, used: ev.used, preset: ev.preset,
                           source: ev.source, parts: ev.parts, compactable: ev.compactable });
        }
        return;
      case "chatdgc_library_picture":
        if (asker) this.requests.delete(requestId);
        asker?.done?.(ev);
        return;
      case "chatdgc_compacted":
        if (asker) this.requests.delete(requestId);
        for (const tab of showing(conversation)) this.post(tab, { type: "compacted", summary: ev.summary ?? null });
        return;
      case "chatdgc_exported":
        if (asker?.done) { this.requests.delete(requestId); asker.done(ev); return; }
        if (asker?.kind === "canvasExport") {
          this.requests.delete(requestId);
          void vscode.window.showInformationMessage(`Saved ${String(ev.path || "").split(/[\\/]/).pop()}.`);
          return;
        }
        if (asker) {
          this.requests.delete(requestId);
          const where = String(ev.path || "");
          void vscode.window.showInformationMessage(`Exported to ${where.split(/[\\/]/).pop()}.`, "Open").then((open) => {
            if (open) void vscode.window.showTextDocument(vscode.Uri.file(where));
          });
        }
        return;
      case "chatdgc_activity": {
        // Continue in Work's brief is written in the chat's turn slot, which says "compacting" as Compact now does:
        // its own request's activity is the brief being written, not earlier messages being summarized.
        const briefing = typeof ev.message_id === "string" && this.requests.get(ev.message_id)?.kind === "workBrief";
        for (const tab of showing(conversation)) {
          this.post(tab, briefing ? { type: "briefing", on: true }
                                  : { type: "activity", messageId: ev.message_id, kind: ev.kind, text: String(ev.text || "") });
        }
        return;
      }
      case "chatdgc_changed":
        for (const tab of allShowing(conversation)) {
          if (ev.summary) { tab.summary = { ...tab.summary, ...ev.summary }; tab.panel.title = chatTitle(ev.summary.title); }
          this.post(tab, { type: "changed", summary: ev.summary });
        }
        this.homeChanged();
        return;
      case "chatdgc_error": {
        if (asker) this.requests.delete(requestId);
        if (asker?.failed) { asker.failed(String(ev.message || "ChatDGC hit an error.")); return; }
        if (asker?.kind === "holder") return;             // the bar keeps what it says
        const message = String(ev.message || "ChatDGC hit an error.");
        const waiting = this.createWaiting.get(requestId);
        if (waiting) { this.createWaiting.delete(requestId); waiting(""); }
        if (asker?.kind === "widgetRestore") { asker.widgetPanel?.dispose(); return; }       // deleted since: no tab
        if (asker?.kind === "breakdown") return;          // the details show the meter's own lines instead
        if (asker?.kind === "folderGet") return;          // its chip shows no folder
        if (asker?.kind === "wake") return;               // a wake-up gone or not due: the backend says the row again
        if (asker?.kind === "folderSet") { if (asker.tab) this.post(asker.tab, { type: "folderError", message }); return; }
        if (asker?.kind === "workBrief") {
          // No brief (no folder any more, nothing sent yet, the model failed, or Stop): every tab stops showing it
          // being written, and the tab that asked says why.
          for (const tab of allShowing(conversation)) this.post(tab, { type: "briefing", on: false, ...(tab === asker.tab ? { error: message } : {}) });
          if (asker.tab && !allShowing(conversation).includes(asker.tab)) this.post(asker.tab, { type: "briefing", on: false, error: message });
          return;
        }
        if (asker?.libraryPanel) { void asker.libraryPanel.webview.postMessage({ type: "error", message }); return; }
        if (asker?.kind === "libraryRecent") { this.recentWaiting.shift()?.([]); return; }
        if (asker && !asker.tab && asker.kind !== "list") { void vscode.window.showErrorMessage(message); return; }
        if (asker?.tab) { this.post(asker.tab, { type: "error", message, opening: asker.kind === "open" }); return; }
        if (asker?.kind === "homeWidgets") { this.host?.postHome({ type: "homeWidgets", offered: true, widgets: [...this.homeCards] }); return; }      // Home's card says none of ChatDGC's, quietly
        if (asker?.home) { this.host?.postHome({ type: "chatdgc_list", available: true, error: message, items: [], query: this.homeQuery }); return; }
        for (const tab of showing(conversation)) this.post(tab, { type: "error", message });
        return;
      }
    }
  }

  private post(tab: Tab, message: Record<string, unknown>): void {
    void tab.panel.webview.postMessage(message);
  }

  // -- a tab's own requests

  private async fromTab(tab: Tab, message: any): Promise<void> {
    if (!message || typeof message !== "object" || typeof message.type !== "string") return;
    if (takeSave(tab.panel.webview, message)) return;
    const conversation = tab.conversation;
    if (tab.elsewhere && READ_ONLY_REFUSES.has(message.type)) {
      // Read-only while another window writes to it (the page offers none of these then; its process refuses them too).
      this.post(tab, { type: "error", message: "This chat is open in another window. Use Open here to carry on with it in this window." });
      return;
    }
    // A reply's pictures folded or opened (media/pictureFold.js): kept, so it holds after a reload and a reopen.
    if (rememberPictureFold(this.context, message)) return;
    // This chat's colour, picked from its header's blob (src/dock.ts keeps it).
    if (dockOf(this.context).handle(message, (state) => this.post(tab, state))) return;
    // A link's preview card: the page asks about an address, and is answered here (src/linkPreview.ts reads the page).
    if (message.type === LINK_PREVIEW_MESSAGE) { await handleLinkPreview(message, (m) => this.post(tab, m)); return; }
    if (VIDEO_MESSAGES.has(message.type)) {
      // A video card's player: its bytes, Open, Show in folder, Save to project… and Stop.
      await handleVideoMessage(message, (m) => this.post(tab, m as Record<string, unknown>),
        { stop: this.host?.videosStop ? (job) => this.host!.videosStop!(job) : undefined });
      return;
    }
    switch (message.type) {
      case "ready": {
        this.post(tab, pictureFoldsMessage(this.context));    // which pictures stay folded, and the setting
        this.post(tab, dockOf(this.context).state());         // each chat's chosen colour, for this one's blob
        // The webview (re)loaded: it shows what this tab holds, or a new chat. A recording it started is gone with
        // the page that showed it.
        this.host?.dictation?.()?.release(tab.mic);
        this.host?.readAloud?.()?.release(tab.mic);
        // A reloaded page shows what this tab knows of who holds its chat until its process says again.
        if (tab.elsewhere) {
          this.post(tab, { type: "elsewhere", state: tab.elsewhere.state, conversation,
                           ...(tab.elsewhere.note ? { note: tab.elsewhere.note } : {}) });
        }
        if (tab.take && conversation && this.openHereOffered()) {
          // Opened to carry on with it here: taken at once, live if its reply is still being written elsewhere.
          tab.take = false;
          this.openHere(tab);
        } else {
          this.ask({ tab, kind: "open" }, { type: "chatdgc_open", ...(conversation ? { conversation_id: conversation } : {}),
                                            ...(!conversation && tab.temporary ? { temporary: true } : {}),
                                            ...(!conversation && tab.project ? { project: tab.project } : {}) });
        }
        this.ask({ tab, kind: "projects" }, { type: "chatdgc_projects" });
        void this.models(tab);
        // A source's favicon, as Work's panel shows one: Google's icon service, asked about the origin only.
        // dgc.linkFavicons off: no request leaves for an icon.
        this.post(tab, { type: "favicons", on: linkFavicons() });
        this.post(tab, { type: "windows", presets: this.windowPresets() });
        this.post(tab, { type: "attachmentLimit", count: this.attachmentLimit() });
        this.post(tab, { type: "artifacts", offered: this.artifactsOffer() ?? null });
        this.post(tab, { type: "folderOffered", on: this.folderOffered() });
        this.post(tab, { type: "fallbackOffered", on: this.fallbackOffered() });
        this.post(tab, { type: "libraryOffered", on: this.libraryPictureOffered() });
        this.modsReady(tab);
        // Plugins' cards in a reply (MCP Apps): ChatDGC's screens draw them, once its backend offers them.
        if (this.host?.mcpAppsOffered?.()) this.host.chatdgcSend({ type: "watch_mcp_apps", surface: "chat" });
        return;
      }
      case "mcpApp":
        // A plugin's card in one of this tab's replies: what it asks of its server goes to ChatDGC's backend, links,
        // downloads and its own tab are the editor's (src/mcpApps.ts).
        mcpAppsHost(this.context.extensionUri).fromPage(message, (reply) => this.post(tab, reply),
                                                (command) => this.host?.chatdgcSend(command) === "sent");
        return;
      case "mods":
        // A request of ChatDGC's mods from this page: the extension host checks it and sends it with surface "chat".
        if (tab.elsewhere && !["list", "watch"].includes(message.op)) {
          this.post(tab, { type: "error", message: "This chat is open in another window. Use Open here before running a mod." });
          return;
        }
        this.host?.chatdgcModsSend?.(message, (ev) => this.post(tab, { type: "modsEvent", event: ev }));
        return;
      case "folderPick":
        void this.pickFolder(tab);
        return;
      case "folderSet":
        // Only taking the folder away comes from the page: a folder itself comes from VS Code's picker (folderPick).
        if (message.folder !== "" || !this.folderOffered() || !CONVERSATION_ID.test(conversation)) return;
        this.ask({ tab, kind: "folderSet" }, { type: "chatdgc_set_folder", conversation_id: conversation, folder: "" });
        return;
      case "workBrief":
        // Continue in Work: a brief of this chat for a Work session in its folder (a model call; it can take a while).
        if (!this.folderOffered() || !CONVERSATION_ID.test(conversation)) {
          this.post(tab, { type: "briefing", on: false, error: "This DGC can't continue a chat in Work. Run “DGC: Update CLI”, then try again." });
          return;
        }
        this.ask({ tab, kind: "workBrief" }, { type: "chatdgc_work_brief", conversation_id: conversation });
        return;
      case "artifactViews":
        void this.artifactViews((m) => this.post(tab, m));
        return;
      case "artifactOpen":
        if (typeof message.id === "string" && ARTIFACT_ID.test(message.id)) {
          this.artifacts?.open(message.id, { type: typeof message.artifactType === "string" ? message.artifactType : undefined,
                                             title: typeof message.title === "string" ? message.title.slice(0, 200) : undefined });
        }
        return;
      case "artifactExport":
        if (typeof message.id === "string" && ARTIFACT_ID.test(message.id) && typeof message.format === "string" && typeof message.artifactType === "string") {
          void this.artifacts?.exportArtifact({ id: message.id, title: String(message.title || "artifact").slice(0, 200), type: message.artifactType,
                                                exports: Array.isArray(message.exports) ? message.exports.filter((f: unknown) => typeof f === "string") : [] }, message.format,
                                                undefined, tab.panel.webview);
        }
        return;
      case "pipJob": {
        // A job this chat handed a Pip (Pips API 111): its card reads it, and Apply, Discard and Undo its change, through
        // the window's Pips channel, never this chat's process. Only the commands a job card sends.
        const id = String(message.id || "");
        const request = message.request && typeof message.request === "object" ? message.request : {};
        if (!/^pipjob-\d{1,9}$/.test(id)) return;
        const reply = (fields: Record<string, unknown>) => this.post(tab, { type: "pipJobReply", id, ...fields });
        if (!PIP_JOB_COMMANDS.has(String(request.type || "")) || !this.host?.pipJob) { reply({ ok: false, error: "Update DGC to follow a Pip's job here." }); return; }
        const { type, ...fields } = request as Record<string, unknown>;
        this.host.pipJob(String(type), fields).then((result) => reply({ ok: true, result }),
          (error) => reply({ ok: false, error: error instanceof Error ? error.message : "DGC couldn't do that." }));
        return;
      }
      case "pipJobOpen": {
        // Open its chat, from a job's card: that Pip's chat in a tab of its own (the window's one keeper of them).
        const pip = message.pip && typeof message.pip === "object" ? message.pip : null;
        if (!pip || !/^pip_[0-9a-f]{32}$/.test(String(pip.id || "")) || typeof pip.name !== "string") return;
        const conversation = /^conv_[0-9a-f]{32}$/.test(String(message.conversation || "")) ? { id: String(message.conversation) } : undefined;
        this.host?.openPipChat?.({ id: pip.id, name: pip.name.slice(0, 120), pip_type: String(pip.pip_type || "") }, conversation);
        return;
      }
      case "mentionSources":
        // What the box's @ list can name: asked of the backend, which knows what a reply can really use.
        if (Number(this.host?.chatdgcOffers?.()?.mentions) >= 1) this.ask({ tab, kind: "mentions" }, { type: "chatdgc_mentions" });
        else this.post(tab, { type: "mentionSources", offered: false });
        return;
      case "reqFiles":
        if (Number(this.host?.chatdgcOffers?.()?.mentions) >= 1) this.post(tab, { type: "files", files: await workspaceFiles() });
        return;
      case "mentionFile": {
        // A file picked from the @ list, or a draft's coming back: one this window has open is as good as one picked.
        const path = typeof message.path === "string" ? message.path : "";
        const uri = path ? vscode.Uri.file(path) : undefined;
        if (uri && vscode.workspace.getWorkspaceFolder?.(uri)) tab.picked.add(uri.fsPath);
        return;
      }
      case "pluginLogos": {
        // The logos of the plugins replies used ("Used [logo] Aave"), by id; "" for one with none (it shows a plug).
        const ids = Array.isArray(message.plugins) ? message.plugins.filter((id: unknown) => typeof id === "string" && /^[a-z0-9][a-z0-9-]{0,63}$/.test(id)).slice(0, 16) : [];
        if (!ids.length) return;
        const logos: Record<string, string> = {};
        for (const id of ids) logos[id] = this.host?.pluginLogo?.(id) || "";
        this.post(tab, { type: "pluginLogos", logos });
        return;
      }
      case "breakdown":
        // What fills this chat's window, part by part, for the meter's details (a backend that counts it).
        if (conversation && Number(this.host?.chatdgcOffers?.()?.context_breakdown) >= 1) {
          this.ask({ tab, kind: "breakdown" }, { type: "chatdgc_context_breakdown", conversation_id: conversation });
        }
        return;
      case "window": {
        // The window's size, chosen in the meter's details: for every chat, then this chat's meter again.
        const preset = String(message.preset || "");
        if (!this.windowPresets().includes(preset)) return;
        this.host?.chatdgcSetWindow?.(preset);
        if (conversation) this.ask({ tab, kind: "context" }, { type: "chatdgc_context", conversation_id: conversation });
        return;
      }
      case "reopenNew":                      // the chat it held is gone (a temporary one after a restart)
      case "newChat":
        tab.conversation = "";
        this.paintIcon(tab);
        tab.folder = undefined;
        tab.summary = undefined;
        tab.temporary = message.temporary === true;
        tab.project = undefined;
        tab.panel.title = "New chat";
        if (tab.elsewhere) { tab.elsewhere = undefined; this.post(tab, { type: "elsewhere", state: "none" }); }
        this.sayShown();                     // the chat it showed is let go of
        this.ask({ tab, kind: "open" }, { type: "chatdgc_open", ...(tab.temporary ? { temporary: true } : {}) });
        this.homeChanged();
        return;
      case "openHere":
        // The read-only bar's Open here: this window carries on with the chat.
        if (tab.elsewhere) this.openHere(tab);
        return;
      case "attach": {
        // From the box's "+" menu: "upload" goes straight to the computer's file window; "library" lists your recent
        // Library files (and says so when there are none). With neither (an older page), the Library first, then the window.
        const from = message.from === "upload" || message.from === "library" ? message.from : "";
        const recent = from === "upload" ? [] : await this.recentFiles();
        if (from === "library" && !recent.length) {
          void vscode.window.showInformationMessage("Your Library has nothing yet. Upload from this computer, or paste or drop a file into the box.");
          return;
        }
        if (recent.length) {
          type Pick = vscode.QuickPickItem & { file?: any };
          const UPLOAD: Pick = { label: "$(cloud-upload) Upload files…", description: "from this computer" };
          const picks: Pick[] = [UPLOAD, { label: "Recent files in your Library", kind: vscode.QuickPickItemKind?.Separator ?? -1 } as Pick,
            ...recent.map((file) => ({ label: `$(${file.kind === "image" ? "file-media" : "file"}) ${String(file.name || "file")}`,
                                       description: String(file.source === "project" ? file.project_name || "" : file.chat_title || ""), file }))];
          const chosen = await vscode.window.showQuickPick(picks, { placeHolder: "Attach a file", canPickMany: false });
          if (!chosen) return;
          if (chosen !== UPLOAD) {
            const ref = this.libraryRef(chosen.file);
            if (ref) this.attachLibrary(tab, [this.libraryItem(chosen.file, ref)]);
            return;
          }
        }
        const chosen = await vscode.window.showOpenDialog({ canSelectMany: true, openLabel: "Attach",
          title: "Attach files to this chat" });
        if (!chosen?.length) return;
        const items = [];
        for (const uri of chosen.slice(0, this.attachmentLimit())) {
          if (uri.scheme !== "file") continue;
          let size = 0;
          try { size = (await vscode.workspace.fs.stat(uri)).size; } catch { continue; }
          tab.picked.add(uri.fsPath);
          items.push({ kind: "file", path: uri.fsPath, name: uri.path.split("/").pop() || "file", size });
        }
        this.post(tab, { type: "attached", items });
        return;
      }
      case "image":
        if (conversation && /^att_[a-f0-9]{32}$/.test(String(message.id || ""))) {
          this.ask({ tab, kind: "image" }, { type: "chatdgc_file", conversation_id: conversation, attachment_id: message.id });
        }
        return;
      case "dropped": {
        // A webview can name arbitrary file URIs in a forged drop message. Confirm the exact paths in VS Code
        // before they become picked attachments; hidden folders are still reserved for the file picker.
        const items: { kind: string; path: string; name: string; size: number }[] = [];
        for (const raw of (Array.isArray(message.uris) ? message.uris : []).slice(0, this.attachmentLimit())) {
          let uri: vscode.Uri;
          try { uri = vscode.Uri.parse(String(raw), true); } catch { continue; }
          if (uri.scheme !== "file" || uri.path.split("/").some((part) => part.startsWith("."))) continue;
          let stat: vscode.FileStat;
          try { stat = await vscode.workspace.fs.stat(uri); } catch { continue; }
          if (stat.type !== vscode.FileType.File) continue;
          items.push({ kind: "file", path: uri.fsPath, name: uri.path.split("/").pop() || "file", size: stat.size });
        }
        if (!items.length) {
          this.post(tab, { type: "error", message: "Those can't be attached here. Use the paperclip to choose a file." });
          return;
        }
        const choice = await vscode.window.showWarningMessage("Attach these dropped files to ChatDGC?",
          { modal: true, detail: items.map((item) => item.path).join("\n") }, "Attach");
        if (choice !== "Attach" || !this.tabs.has(tab)) return;
        for (const item of items) tab.picked.add(item.path);
        this.post(tab, { type: "attached", items });
        return;
      }
      case "send": {
        const text = typeof message.text === "string" ? message.text : "";
        const attachments = this.attachmentsFrom(tab, message.attachments);
        if (attachments === undefined) {
          this.post(tab, { type: "error", message: "Those attachments are too large to send together. Attach big images as files instead." });
          return;
        }
        if (!conversation || (!text.trim() && !attachments.length) || text.length > MAX_TEXT) return;
        const model = typeof message.model === "string" && message.model.length <= 200 ? message.model : "";
        const thinking = typeof message.thinking === "string" && THINKING.has(message.thinking) ? message.thinking : "";
        const search = typeof message.search === "string" && SEARCH.has(message.search) ? message.search : "";
        const picked = message.canvas_selection, selection = picked && typeof picked === "object" && CANVAS_ID.test(String(picked.canvas_id || ""))
          && Number.isInteger(picked.start_line) && Number.isInteger(picked.end_line) && typeof picked.text === "string" && picked.text.length <= 20_000
          ? { canvas_id: picked.canvas_id, start_line: picked.start_line, end_line: picked.end_line, text: picked.text } : undefined;
        if (this.unsavedCanvas(conversation)) await this.saveCanvases(conversation);   // the model reads what's on screen
        const marks = Number(this.host?.chatdgcOffers?.()?.mentions) >= 1 ? displayMentions(message.display_mentions) : undefined;
        this.ask({ tab, kind: "send" }, { type: "chatdgc_send", conversation_id: conversation, text,
                                          ...(marks ? { display_mentions: marks } : {}),
                                          ...(model ? { model } : {}), ...(thinking ? { thinking } : {}),
                                          ...(search ? { search } : {}),
                                          // The Output chip: a choice other than Auto, to a process that offers artifacts.
                                          ...(outputChoice(message.output, this.artifactsOffer()) ? { output: outputChoice(message.output, this.artifactsOffer()) } : {}),
                                          ...(typeof message.study === "boolean" ? { study: message.study } : {}),
                                          // Spoken in voice mode, on a backend that knows it: the reply is to sound like speech.
                                          ...(message.voice === true && this.host?.chatdgcOffers?.()?.voice_replies === 1 ? { voice: true } : {}),
                                          ...(selection ? { canvas_selection: selection } : {}),
                                          ...(attachments.length ? { attachments } : {}) });
        return;
      }
      case "continue":
        if (!conversation || !MESSAGE_ID.test(String(message.messageId || ""))) return;
        this.ask({ tab, kind: "send" }, { type: "chatdgc_continue", conversation_id: conversation, message_id: message.messageId });
        return;
      case "edit":
      case "regenerate":
      case "answer": {
        if (!conversation || !MESSAGE_ID.test(String(message.messageId || ""))) return;
        const model = typeof message.model === "string" && message.model.length <= 200 ? message.model : "";
        const thinking = typeof message.thinking === "string" && THINKING.has(message.thinking) ? message.thinking : "";
        const search = typeof message.search === "string" && SEARCH.has(message.search) ? message.search : "";
        const chosen = { ...(model ? { model } : {}), ...(thinking ? { thinking } : {}), ...(search ? { search } : {}) };
        if (message.type === "edit") {
          const text = typeof message.text === "string" ? message.text : "";
          if (text.length > MAX_TEXT) return;
          this.ask({ tab, kind: "fork" }, { type: "chatdgc_edit", conversation_id: conversation, message_id: message.messageId,
                                            text, ...chosen });
        } else if (message.type === "answer") {
          // A choice on a reply's question card: the backend writes the message the model prepared for it.
          const choice = typeof message.choice === "string" ? message.choice.trim() : "";
          const question = Number(message.question);
          if (!choice || choice.length > 500 || !Number.isInteger(question) || question < 0 || question > 50) return;
          // A card of several questions answers them all at once, to a CLI that takes that (question_forms).
          const choices = message.choices === undefined ? null : message.choices;
          if (choices !== null && !(Array.isArray(choices) && choices.length >= 2 && choices.length <= 4
                                    && choices.every((c: unknown) => typeof c === "string" && !!c.trim() && c.length <= 500))) return;
          const forms = Number(this.host?.chatdgcOffers?.()?.question_forms) >= 1;
          this.ask({ tab, kind: "send" }, { type: "chatdgc_answer", conversation_id: conversation, message_id: message.messageId,
                                            question, choice, ...(choices && forms ? { choices: choices.map((c: string) => c.trim()) } : {}),
                                            ...chosen });
        } else {
          this.ask({ tab, kind: "fork" }, { type: "chatdgc_regenerate", conversation_id: conversation,
                                            message_id: message.messageId, ...chosen });
        }
        return;
      }
      case "compact":
        if (conversation) this.ask({ tab, kind: "compact" }, { type: "chatdgc_compact", conversation_id: conversation });
        return;
      case "summary": {
        const text = typeof message.text === "string" ? message.text : "";
        if (conversation && text.trim() && text.length <= 20_000) {
          this.ask({ tab, kind: "summary" }, { type: "chatdgc_summary", conversation_id: conversation, text });
        }
        return;
      }
      case "carry":
        // Answered by the new chat's chatdgc_opened, which this tab then shows (an "open" request, as a new chat's).
        if (conversation) this.ask({ tab, kind: "open" }, { type: "chatdgc_carry", conversation_id: conversation });
        return;
      case "branch": {
        const at = String(message.messageId || "");
        if (conversation && MESSAGE_ID.test(at)) {
          this.ask({ tab, kind: "branch" }, { type: "chatdgc_branch", conversation_id: conversation, message_id: at });
        }
        return;
      }
      case "openChat": {
        // The chat a branch came from (or any chat the screen names): its tab if open, else a new one.
        const id = String(message.id || "");
        if (CONVERSATION_ID.test(id)) this.open(id);
        return;
      }
      case "openProject":
        this.openProject(String(message.id || ""));
        return;
      case "widgetOpen": {
        // Open (again): the widget's own tab, beside the chat.
        const html = typeof message.html === "string" ? message.html : "";
        const id = /^wg_[a-f0-9]{16}$/.test(String(message.id || "")) ? String(message.id) : "";
        if (!html && id && conversation && this.widgetLibrary()) {
          // Named from the chat's Widgets list, its reply not on screen: its tab if open, else its page asked for.
          const open = this.widgetPanels.get(id);
          if (open) open.reveal(undefined, false);
          else this.ask({ tab, kind: "widgetGet" }, { type: "chatdgc_widgets", op: "get", conversation_id: conversation, widget_id: id });
          return;
        }
        if (!html || html.length > 200_000) return;
        this.showWidget(id, html, String(message.title || ""), true, conversation || "");
        return;
      }
      case "saveImage": {
        // A chart as a PNG, drawn by the page: saved where you choose.
        const data = typeof message.data === "string" ? message.data : "";
        const found = /^data:image\/png;base64,([A-Za-z0-9+/=]+)$/.exec(data);
        if (!found || data.length > 20_000_000) return;
        const name = String(message.name || "chart.png").replace(/[\\/:*?"<>|\x00-\x1f]+/g, " ").trim().slice(0, 80) || "chart.png";
        // (The page saves a chart itself; one sent here goes back to it as a download: src/download.ts.)
        await downloadBytes(tab.panel.webview, /\.png$/i.test(name) ? name : `${name}.png`, Buffer.from(found[1], "base64"), "image/png");
        return;
      }
      case "canvasOpen": {
        const canvasId = String(message.canvasId || "");
        if (!conversation || !CANVAS_ID.test(canvasId)) return;
        this.ask({ tab, kind: "canvasOpen" }, { type: "chatdgc_canvas", conversation_id: conversation, canvas_id: canvasId, op: "get" });
        return;
      }
      case "draftEdit": {
        // A writing block edited in place: the block's words as shown, and what replaces them.
        const messageId = String(message.messageId || "");
        const original = typeof message.original === "string" ? message.original : "";
        const text = typeof message.text === "string" ? message.text : "";
        if (!conversation || !MESSAGE_ID.test(messageId) || !original || !text.trim() || original.length > 60_000 || text.length > 60_000) return;
        this.ask({ tab, kind: "draft" }, { type: "chatdgc_draft", conversation_id: conversation, message_id: messageId, original, text });
        return;
      }
      case "openMail": {
        // An email draft into the user's mail app, as a new message with its fields filled in (RFC 6068). A body
        // too long for a mailto link (some apps cut it near 2,000) goes on the clipboard instead, and says so.
        const field = (value: unknown, max: number) => (typeof value === "string" ? value.slice(0, max) : "");
        const to = field(message.to, 500).replace(/[\r\n]/g, " ").trim(), subject = field(message.subject, 500).replace(/[\r\n]/g, " ");
        const body = field(message.body, 100_000);
        const enc = (v: string) => encodeURIComponent(v.replace(/\r?\n/g, "\r\n"));
        const head = [["cc", field(message.cc, 500)], ["bcc", field(message.bcc, 500)], ["subject", subject]]
          .filter(([, v]) => v.trim()).map(([k, v]) => `${k}=${enc(v.replace(/[\r\n]/g, " "))}`);
        let link = `mailto:${to.split(/\s*[,;]\s*/).filter(Boolean).map((a) => encodeURIComponent(a).replace(/%40/g, "@")).join(",")}`;
        const full = [...head, ...(body ? [`body=${enc(body)}`] : [])];
        const long = link.length + full.join("&").length > 1900;
        const query = long ? head : full;
        if (query.length) link += `?${query.join("&")}`;
        if (long) {
          await vscode.env.clipboard.writeText(body);
          void vscode.window.showInformationMessage("The email is long for a mail link, so its text is on your clipboard: paste it into the new message.");
        }
        const opened = await vscode.env.openExternal(vscode.Uri.parse(link, true));
        if (!opened) void vscode.window.showWarningMessage("No mail app opened. Use Copy and paste it into your email instead.");
        return;
      }
      case "fileAct": {
        // A pick from a file's menu in the chat (media/shared/filemenu.js), on a file DGC keeps for this chat (what you
        // attached, what a reply made). The page names the file by its id; DGC is asked for it, in this chat. Copy path
        // and Reveal are never done: DGC keeps this copy for the chat (the menu shows both off, and says why).
        const act = String(message.act || ""), fileId = String(message.fileId || "");
        if (!conversation || !FILE_ACTS.has(act) || act === "path" || act === "reveal" || !/^att_[a-f0-9]{32}$/.test(fileId)) return;
        const name = String(message.name || "file").replace(/[\\/:*?"<>|\x00-\x1f]+/g, " ").trim().slice(0, 120) || "file";
        const kind = fileKind(name);
        if (act === "open" || act === "save") { await this.fromTab(tab, { type: act === "open" ? "fileOpen" : "fileSave", messageId: message.messageId, fileId, name }); return; }
        if (act === "editor" && kind !== "text") return;
        if (act === "copy" && kind === "other" && message.picture !== true) return;
        if (act === "copy" && kind !== "text") {
          // A picture: its bytes go to the page, whose clipboard it is.
          this.ask({ tab, kind: "fileCopyPicture" }, { type: "chatdgc_file", conversation_id: conversation, attachment_id: fileId });
          return;
        }
        // Open in editor, or Copy on a text file: DGC writes a private copy (as Open's), which is shown, or read and taken away.
        let dir: string;
        try {
          if (!this.openedDir) this.openedDir = mkdtempSync(join(tmpdir(), "dgc-chatdgc-files-"));
          dir = mkdtempSync(join(this.openedDir, act === "copy" ? "copy-" : "open-"));
        } catch { return; }
        if (act === "editor") {
          const earlier = this.openedCopies.get(fileId);
          if (earlier) try { rmSync(earlier, { recursive: true, force: true }); } catch { /* still open elsewhere: on dispose */ }
          this.openedCopies.set(fileId, dir);
        }
        const path = join(dir, name);
        this.ask({ tab, kind: act === "editor" ? "fileEditor" : "fileCopyText", path }, { type: "chatdgc_library_file", op: "save", conversation_id: conversation, attachment_id: fileId, path });
        return;
      }
      case "fileOpen":
      case "fileSave": {
        // A file the reply made: saved where you choose, or into a folder of DGC's and opened in its own app (a
        // Markdown or CSV file in an editor tab). The backend writes it, as it saves a Library file.
        const fileId = String(message.fileId || "");
        if (!conversation || !/^att_[a-f0-9]{32}$/.test(fileId)) return;
        const name = String(message.name || "file").replace(/[\\/:*?"<>|\x00-\x1f]+/g, " ").trim().slice(0, 120) || "file";
        const ref = { type: "chatdgc_library_file", op: "save", conversation_id: conversation, attachment_id: fileId };
        if (message.type === "fileSave" && message.project === true) {
          // Save to project…: a picture the chat made, copied into the open project (assets/ unless you pick).
          const target = await projectTarget(name);
          if (target) this.ask({ tab, kind: "fileSave" }, { ...ref, path: target.fsPath });
          return;
        }
        if (message.type === "fileSave") {
          // Save a copy…: written by the process into a private folder, then saved on the person's computer by this
          // chat's page (src/download.ts).
          try {
            await downloadMade(tab.panel.webview, name, async (target) => {
              const ev = await this.made({ tab, kind: "fileSave" }, { ...ref, path: target });
              return typeof ev?.path === "string" ? ev.path : target;
            });
          } catch (err: any) { this.post(tab, { type: "error", message: String(err?.message || err) }); }
          return;
        }
        // A fresh private directory cannot be replaced by a pre-planted /tmp symlink before the backend writes. Each
        // copy's folder is inside this window's own private folder; opening a file again replaces its earlier copy.
        let dir: string;
        try {
          if (!this.openedDir) this.openedDir = mkdtempSync(join(tmpdir(), "dgc-chatdgc-files-"));
          dir = mkdtempSync(join(this.openedDir, "open-"));
        } catch { return; }
        const earlier = this.openedCopies.get(fileId);
        if (earlier) try { rmSync(earlier, { recursive: true, force: true }); } catch { /* still open elsewhere: on dispose */ }
        this.openedCopies.set(fileId, dir);
        const path = join(dir, name);
        this.ask({ tab, kind: "fileOpen", path }, { ...ref, path });
        return;
      }
      case "actionRun":
      case "actionDismiss":
      case "actionHand": {
        // A card's choice: only ids go to the backend, and edited inputs as one JSON object.
        const messageId = String(message.messageId || ""), actionId = String(message.actionId || "");
        if (!conversation || !MESSAGE_ID.test(messageId) || !/^act_[a-f0-9]{32}$/.test(actionId)) return;
        const base = { type: "chatdgc_action", conversation_id: conversation, message_id: messageId, action_id: actionId };
        if (message.type === "actionDismiss") { this.ask({ tab, kind: "action" }, { ...base, op: "dismiss" }); return; }
        if (message.type === "actionRun") {
          const edited = message.arguments && typeof message.arguments === "object" && !Array.isArray(message.arguments)
            && JSON.stringify(message.arguments).length <= 10_000 ? { arguments: message.arguments } : {};
          this.ask({ tab, kind: "action" }, { ...base, op: "run", ...edited });
          return;
        }
        const { pips, error } = await this.everyPip();
        if (!pips.length) {
          this.post(tab, { type: "actionIdle", actionId });
          void vscode.window.showInformationMessage(error || "You have no Pips yet. Make one in Pips, then hand this to it.");
          return;
        }
        const choice = await vscode.window.showQuickPick(pips.map((p: any) => ({ label: `$(hubot) ${String(p.name || "Pip")}`,
          description: [String(p.folder || "").slice(0, 40), String(p.goal || "").slice(0, 80)].filter(Boolean).join(" · "),
          id: String(p.id) })), { placeHolder: "Hand this to one of your Pips" });
        if (!choice) { this.post(tab, { type: "actionIdle", actionId }); return; }
        this.ask({ tab, kind: "action" }, { ...base, op: "hand", pip_id: choice.id });
        return;
      }
      case "projectChats": {
        const project = String(message.id || "");
        if (PROJECT_ID.test(project)) {
          this.ask({ tab, kind: "projectChats", project }, { type: "chatdgc_list", project, limit: 50 });
        }
        return;
      }
      case "projectSave": {
        const project = String(message.id || "");
        if (!PROJECT_ID.test(project)) return;
        const fields: Record<string, unknown> = {};
        if (typeof message.name === "string") fields.name = message.name.slice(0, 200);
        if (PROJECT_COLORS.includes(String(message.color))) fields.color = message.color;
        if (typeof message.instructions === "string") fields.instructions = message.instructions.slice(0, 20_000);
        if (message.memory === "shared" || message.memory === "project") fields.memory = message.memory;
        this.ask({ tab, kind: "projectSave", project }, { type: "chatdgc_project", op: "update", project_id: project, ...fields });
        return;
      }
      case "projectAddFiles": {
        // Picked here, sent from here: a page never names a file for the backend to read.
        const project = String(message.id || "");
        if (!PROJECT_ID.test(project)) return;
        const chosen = await vscode.window.showOpenDialog({ canSelectMany: true, openLabel: "Add to space",
          title: "Add files to this space: every chat in it can read them" });
        const items = (chosen || []).filter((uri) => uri.scheme === "file").slice(0, this.attachmentLimit())
          .map((uri) => ({ kind: "file", path: uri.fsPath }));
        if (items.length) {
          this.ask({ tab, kind: "projectFiles", project }, { type: "chatdgc_project", op: "add_files", project_id: project, attachments: items });
        }
        return;
      }
      case "projectRemoveFile": {
        const project = String(message.id || ""), file = String(message.fileId || "");
        if (PROJECT_ID.test(project) && /^att_[a-f0-9]{32}$/.test(file)) {
          this.ask({ tab, kind: "projectFiles", project }, { type: "chatdgc_project", op: "remove_file", project_id: project, file_id: file });
        }
        return;
      }
      case "projectDelete":
        await this.deleteProject(String(message.id || ""), String(message.name || ""), Number(message.chats) || 0, tab);
        return;
      case "version": {
        const parent = String(message.parent || "");
        if (!conversation || !(parent === "root" || MESSAGE_ID.test(parent)) || !Number.isInteger(message.index)
            || message.index < 0 || message.index > 1000) return;
        this.ask({ tab, kind: "version" }, { type: "chatdgc_version", conversation_id: conversation, parent_id: parent,
                                             index: message.index });
        return;
      }
      case "stop":
        if (conversation) this.deliver({ tab, kind: "stop" }, { type: "chatdgc_cancel", conversation_id: conversation });
        return;
      case "cancelWakeup":
        if (conversation) this.cancelWakeup(conversation, String(message.id || ""));
        return;
      case "earlier":
        if (!conversation || !MESSAGE_ID.test(String(message.before || ""))) return;
        this.ask({ tab, kind: "earlier" }, { type: "chatdgc_earlier", conversation_id: conversation, before: message.before });
        return;
      case "outline":
        // Every prompt of the chat and the widgets its replies made, for the rail and the Widgets list, when only its
        // latest pages are on screen (ready.capabilities.chatdgc.outline). An older CLI: the page makes do with what it has.
        if (conversation && Number(this.host?.chatdgcOffers?.()?.outline) >= 1) {
          this.ask({ tab, kind: "outline" }, { type: "chatdgc_outline", conversation_id: conversation });
        }
        return;
      case "widgetRemove": {
        // Deleted from the chat's Widgets list, after its own "Delete it?": the Library's delete, for this chat.
        const id = String(message.id || "");
        if (!conversation || !WIDGET_ID.test(id) || !this.widgetLibrary()) return;
        this.ask({ tab, kind: "widgetRemove" }, { type: "chatdgc_widgets", op: "remove", conversation_id: conversation, widget_id: id });
        return;
      }
      case "openLibrary":
        this.openLibrary(message.view === "widgets" && this.widgetLibrary() ? "widgets" : "");
        return;
      case "models":
        void this.models(tab, typeof message.provider === "string" ? message.provider : "");
        return;
      case "fallback": {
        // D14: this chat's fallback, chosen in its model menu: it goes with every turn it sends from now.
        const value = typeof message.value === "string" && message.value.length <= 200 ? message.value : "";
        if (conversation) this.fallbacks.set(conversation, value);
        return;
      }
      case "research": {
        const text = typeof message.text === "string" ? message.text : "";
        const model = typeof message.model === "string" && message.model.length <= 200 ? message.model : "";
        const thinking = typeof message.thinking === "string" && THINKING.has(message.thinking) ? message.thinking : "";
        if (!conversation || !text.trim() || text.length > MAX_TEXT) return;
        this.ask({ tab, kind: "send" }, { type: "chatdgc_research", conversation_id: conversation, text,
                                          ...(model ? { model } : {}), ...(thinking ? { thinking } : {}) });
        return;
      }
      case "researchStart": {
        if (!conversation || !MESSAGE_ID.test(String(message.messageId || ""))) return;
        const plan = message.plan && typeof message.plan === "object" && !Array.isArray(message.plan) ? message.plan : undefined;
        this.ask({ tab, kind: "send" }, { type: "chatdgc_research_start", conversation_id: conversation,
                                          message_id: message.messageId, ...(plan ? { plan } : {}),
                                          ...(message.write === true ? { write: true } : {}) });
        return;
      }
      case "steer": {
        const text = typeof message.text === "string" ? message.text.trim() : "";
        if (!conversation || !MESSAGE_ID.test(String(message.messageId || "")) || !text || text.length > 1000) return;
        this.ask({ tab, kind: "steer" }, { type: "chatdgc_research_steer", conversation_id: conversation,
                                           message_id: message.messageId, text });
        return;
      }
      case "forgetMemory":
        // "Forget" under a reply that saved a fact: the one memory every DGC surface shares.
        if (typeof message.id === "string" && /^mem_[0-9a-f]{12}$/.test(message.id)) {
          this.ask({ tab, kind: "memory" }, { type: "memory_forget", id: message.id });
        }
        return;
      case "micStart":
      case "micStop":
      case "micCancel":
      case "voiceCheck": {
        const dictation = this.host?.dictation?.();
        if (!dictation) { this.post(tab, { type: "mic", state: "idle", error: "Update the DGC CLI to use voice." }); return; }
        await dictation.handle(tab.mic, message);
        return;
      }
      case "speakStart":
      case "speakStop": {
        const reader = this.host?.readAloud?.();
        if (!reader) { this.post(tab, { type: "speak", id: String(message.id || ""), state: "idle", error: "Update the DGC CLI to use voice." }); return; }
        await reader.handle(tab.mic, message);
        return;
      }
      case "openMemory":
        this.host?.openSettings?.("memory");
        return;
      case "libraryPicture": {
        // Save to Library on a picture of this chat (image_keep): whether it is there already, and, with keep, kept
        // there by you. The answer goes back to the page by the picture's id.
        const fileId = String(message.fileId || "");
        if (!conversation || !/^att_[a-f0-9]{32}$/.test(fileId) || !this.libraryPictureOffered()) return;
        try {
          const ev = await this.made({ tab, kind: "libraryPicture" }, { type: "chatdgc_library_picture", conversation_id: conversation,
                                                                      attachment_id: fileId, keep: message.keep === true });
          this.post(tab, { type: "libraryPicture", fileId, in_library: ev?.in_library === true, kept: ev?.kept === true });
        } catch (err: any) {
          this.post(tab, { type: "libraryPicture", fileId, in_library: false, kept: false, error: String(err?.message || err).slice(0, 300) });
        }
        return;
      }
      case "exportReport":
        if (conversation && MESSAGE_ID.test(String(message.messageId || ""))) {
          void this.exportReport(tab, conversation, message.messageId, String(message.title || ""));
        }
        return;
      case "menu":
        await this.menu(tab);
        return;
      case "copy":
        if (typeof message.text === "string" && message.text.length <= MAX_TEXT * 2) {
          await vscode.env.clipboard.writeText(message.text);
          this.post(tab, { type: "copied" });
        }
        return;
      case "openModels":
        this.host?.openSettings?.("models");
        return;
      case "usageFor":
        // The page's model changed, or a reply finished (fresh: OpenRouter's key is asked again, at most once a minute).
        if (typeof message.model === "string" && message.model.length <= 512) void this.usageMeter(tab, message.model, message.fresh === true);
        return;
      case "openUsagePage":
        void this.host?.openUsagePage?.(message.source, message.page);
        return;
      case "connectPlan":
        // Connected: the picker lists the plan's models (its list comes again, with the plan saved).
        void this.host?.connectPlan?.((said) => this.post(tab, said), typeof message.id === "string" ? message.id : "")
          .then((ok) => { if (ok && this.tabs.has(tab)) void this.models(tab, ""); });
        return;
      case "cancelPlanConnect":
        this.host?.cancelPlanConnect?.();
        return;
      case "codePreview":
        openCodePreview(message);  // a reply's HTML or SVG, drawn in a tab beside that runs nothing (src/codePreview.ts)
        return;
      case "openLink": {
        const target = typeof message.target === "string" ? message.target : "";
        if (/^https?:\/\/[^\s]+$/i.test(target) && target.length <= 8192) {
          // A link to DGC's artifact page, in a remote window: a page's own forwarded address (src/artifacts.ts); null
          // when the person dismissed the pick of pages, so nothing opens.
          const page = await forwardedArtifactPage(target);
          if (page === null) return;
          await vscode.env.openExternal(page ?? vscode.Uri.parse(target, true));
        } else if (message.kind === "file" && target && target.length <= 8192) {
          // A file the reply named: in the folder this chat reads, else the window's. Checked there as Work's are; one
          // that isn't in either says so.
          await this.host?.chatdgcOpenFile?.(target, message.line, message.endLine, tab.folder);
        }
        return;
      }
    }
  }

  /** What a send may carry: files this tab's picker returned (by path), pasted images (PNG, JPEG, GIF or WebP
   *  data: URIs) and pasted text, together small enough for one frame. undefined: too large. */
  private attachmentsFrom(tab: Tab, raw: unknown): Record<string, string>[] | undefined {
    if (!Array.isArray(raw)) return [];
    const out: Record<string, string>[] = [];
    let inline = 0;
    for (const item of raw.slice(0, this.attachmentLimit())) {
      const name = typeof item?.name === "string" ? item.name.slice(0, 120) : "";
      if (item?.kind === "file" && typeof item.path === "string" && tab.picked.has(item.path)) {
        out.push({ kind: "file", path: item.path, ...(name ? { name } : {}) });
      } else if (item?.kind === "image" && typeof item.data === "string"
                 && /^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/.test(item.data)) {
        inline += item.data.length;
        out.push({ kind: "image", data: item.data, ...(name ? { name } : {}) });
      } else if (item?.kind === "text" && typeof item.text === "string" && item.text.trim()) {
        inline += item.text.length * 3;            // what it may weigh as UTF-8 in the frame
        out.push({ kind: "text", text: item.text, ...(name ? { name } : {}) });
      } else if (item?.kind === "library" && ATTACHMENT_ID.test(String(item.attachment_id || ""))) {
        const holder: Record<string, string> | undefined = CONVERSATION_ID.test(String(item.conversation_id || ""))
          ? { conversation_id: String(item.conversation_id) }
          : PROJECT_ID.test(String(item.project_id || "")) ? { project_id: String(item.project_id) } : undefined;
        const key = holder ? `${Object.values(holder)[0]}/${item.attachment_id}` : "";
        if (holder && tab.pickedLibrary?.has(key)) out.push({ kind: "library", ...holder, attachment_id: String(item.attachment_id) });
      }
    }
    return inline > MAX_INLINE_CHARS ? undefined : out;
  }

  private recentWaiting: ((files: any[]) => void)[] = [];
  private pipsWaiting: ((answer: { pips: any[]; error: string }) => void)[] = [];

  /** Every Pip, for "Hand it to a Pip", each with the folder it works in (none, and why, when Pips are off or don't
   * answer). */
  private everyPip(): Promise<{ pips: any[]; error: string }> {
    return new Promise((resolve) => {
      const requestId = this.nextId("pips");
      this.requests.set(requestId, { kind: "pips" });
      this.pipsWaiting.push(resolve);
      const outcome = this.host ? this.host.chatdgcSend({ type: "chatdgc_pips", request_id: requestId }) : "starting";
      if (outcome !== "sent") { this.pipsWaiting.splice(this.pipsWaiting.indexOf(resolve), 1); resolve({ pips: [], error: "" }); return; }
      setTimeout(() => { const i = this.pipsWaiting.indexOf(resolve); if (i >= 0) { this.pipsWaiting.splice(i, 1); resolve({ pips: [], error: "Pips didn't answer." }); } }, 10_000);
    });
  }

  /** The newest files in the Library, for the paperclip ([] if it can't say quickly). */
  private recentFiles(): Promise<any[]> {
    return new Promise((resolve) => {
      const requestId = this.nextId("libraryRecent");
      this.requests.set(requestId, { kind: "libraryRecent" });
      this.recentWaiting.push(resolve);
      const outcome = this.host ? this.host.chatdgcSend({ type: "chatdgc_library", limit: 8, request_id: requestId }) : "starting";
      if (outcome !== "sent") { this.recentWaiting.splice(this.recentWaiting.indexOf(resolve), 1); resolve([]); return; }
      setTimeout(() => { const i = this.recentWaiting.indexOf(resolve); if (i >= 0) { this.recentWaiting.splice(i, 1); resolve([]); } }, 3000);
    });
  }

  /** Library files into a tab's box: shown as chips, and the only Library files its next send may name. */
  private attachLibrary(tab: Tab, items: Record<string, unknown>[]): void {
    tab.pickedLibrary ??= new Set();
    for (const item of items) tab.pickedLibrary.add(`${item.conversation_id || item.project_id}/${item.attachment_id}`);
    this.post(tab, { type: "attached", items });
  }

  /** The saved providers changed: every open chat lists its models again. */
  modelsChanged(): void { for (const tab of this.tabs) void this.models(tab); }

  private async models(tab: Tab, providerId = ""): Promise<void> {
    if (!this.host) return;
    try {
      const { ids, current, profiles, defaultId, providerId: selected, noProvider, listError, cli, host } = await this.host.chatdgcModels(providerId);
      this.post(tab, { type: "models", ids, current, ...(noProvider === true ? { noProvider: true } : {}), ...(listError ? { listError: true } : {}),
                       ...(profiles ? { profiles } : {}), ...(defaultId ? { defaultId } : {}),
                       ...(selected ? { providerId: selected } : {}), ...(cli ? { cli } : {}), ...(host ? { host } : {}) });
      // What its provider says each of these models can do: the picker's marks, as a message of its own (24 Nov).
      if (!noProvider && this.host.chatdgcModelCaps) {
        const id = selected || "", caps = await this.host.chatdgcModelCaps(id).catch(() => ({}));
        if (Object.keys(caps).length) this.post(tab, { type: "modelCaps", id, caps });
      }
    } catch (err: any) {
      this.post(tab, { type: "models", ids: [], current: "", error: String(err?.message || err || "") });
    }
  }

  /** A finished research report as a Markdown file, with its sources and what the citation check found. */
  private async exportReport(tab: Tab, conversation: string, messageId: string, title: string): Promise<void> {
    const name = chatTitle(title).replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim() || "report";
    // Written by the process into a private folder, then saved on the person's computer by this chat's page.
    await this.exportTo(tab, `${name}.md`, { type: "chatdgc_export", conversation_id: conversation, format: "report", message_id: messageId });
  }

  /** An export (chatdgc_export) the process writes into a private folder, then this chat's page saves on the person's
   *  computer (src/download.ts): a chat as Markdown or JSON, a research report. */
  private async exportTo(tab: Tab, name: string, cmd: Record<string, unknown>): Promise<void> {
    try {
      await downloadMade(tab.panel.webview, name, async (target) => {
        const ev = await this.made({ tab, kind: "export" }, { ...cmd, path: target });
        return typeof ev?.path === "string" ? ev.path : target;
      });
    } catch (err: any) { this.post(tab, { type: "error", message: `Not exported: ${String(err?.message || err)}` }); }
  }

  private async menu(tab: Tab): Promise<void> {
    const conversation = tab.conversation;
    if (!conversation || tab.temporary) return;      // a new chat that was never sent says so if asked
    const pinned = tab.summary?.pinned === true;
    const all = [
      { label: "$(edit) Rename", id: "rename" },
      { label: pinned ? "$(pinned) Unpin" : "$(pin) Pin", id: "pin" },
      { label: "$(archive) Archive", id: "archive" },
      { label: "$(folder) Move to space…", id: "move" },
      { label: "$(export) Export…", id: "export" },
      { label: "$(trash) Delete", id: "delete" },
    ];
    // Read-only while another window writes to it: only what leaves the chat as it is.
    const picks = tab.elsewhere ? all.filter((pick) => pick.id === "export") : all;
    const choice = await vscode.window.showQuickPick(picks, { placeHolder: chatTitle(tab.summary?.title) });
    if (!choice) return;
    if (choice.id === "rename") {
      const title = await vscode.window.showInputBox({ prompt: "Rename this chat", value: String(tab.summary?.title || ""),
        validateInput: (value) => (value.trim() ? undefined : "Give the chat a name.") });
      if (title === undefined) return;
      this.ask({ tab, kind: "update" }, { type: "chatdgc_update", conversation_id: conversation, title: title.slice(0, 120) });
    } else if (choice.id === "pin") {
      this.ask({ tab, kind: "update" }, { type: "chatdgc_update", conversation_id: conversation, pinned: !pinned });
    } else if (choice.id === "move") {
      await this.moveToProject(conversation, String(tab.summary?.project || ""), tab);
    } else if (choice.id === "export") {
      const name = chatTitle(tab.summary?.title).replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim() || "chat";
      // Which kind of file (the save dialog's filter said it before); then the chat's page saves it on this computer.
      const kind = await vscode.window.showQuickPick([{ label: "Markdown (.md)", format: "markdown", ext: "md" }, { label: "JSON (.json)", format: "json", ext: "json" }],
                                                     { placeHolder: "Export this chat as" });
      if (!kind) return;
      await this.exportTo(tab, `${name}.${kind.ext}`, { type: "chatdgc_export", conversation_id: conversation, format: kind.format });
    } else if (choice.id === "archive") {
      this.ask({ tab, kind: "update" }, { type: "chatdgc_update", conversation_id: conversation, archived: true });
      tab.panel.dispose();
    } else if (choice.id === "delete") {
      if (await this.confirmDelete(String(tab.summary?.title || ""))) {
        void dockOf(this.context).forget("chat", conversation);     // a deleted chat leaves the dock
        this.ask({ kind: "update" }, { type: "chatdgc_update", conversation_id: conversation, delete: true });
        tab.panel.dispose();
      }
    }
  }

  /** Move to project…: a project, a new one, or out of the one it's in. */
  private async moveToProject(conversation: string, current: string, tab?: Tab): Promise<void> {
    const projects = await this.projectList();
    const picks: (vscode.QuickPickItem & { id: string })[] = [
      ...projects.filter((p) => p.id !== current).map((p) => ({ label: `$(folder) ${p.name}`, description: `${p.chats} chat${p.chats === 1 ? "" : "s"}`, id: p.id })),
      { label: "$(new-folder) New space…", id: "new" },
      ...(current ? [{ label: "$(close) Remove from space", description: projects.find((p) => p.id === current)?.name, id: "" }] : []),
    ];
    const choice = await vscode.window.showQuickPick(picks, { placeHolder: "Move this chat to a space" });
    if (!choice) return;
    let target = choice.id;
    if (target === "new") {
      const name = await vscode.window.showInputBox({ prompt: "Name the new space", placeHolder: "Goa trip",
        validateInput: (value) => (value.trim() ? undefined : "Give the space a name.") });
      if (!name) return;
      target = (await this.createProject(name)) || "";
      if (!target) return;
    }
    this.ask({ tab, kind: "move" }, { type: "chatdgc_move", conversation_id: conversation, project_id: target });
  }

  private projectsWaiting: ((projects: any[]) => void)[] = [];
  private createWaiting = new Map<string, (id: string) => void>();

  /** The projects as the backend has them now. */
  private projectList(): Promise<{ id: string; name: string; chats: number }[]> {
    return new Promise((resolve) => {
      const requestId = this.nextId("projects");
      this.requests.set(requestId, { kind: "projectsFor", home: false });
      this.projectsWaiting.push(resolve);
      this.deliver({ kind: "projectsFor" }, { type: "chatdgc_projects", request_id: requestId });
      setTimeout(() => { const i = this.projectsWaiting.indexOf(resolve); if (i >= 0) { this.projectsWaiting.splice(i, 1); resolve([]); } }, 5000);
    });
  }

  /** A new project, its id once the backend has made it ("" if it couldn't). */
  private createProject(name: string): Promise<string> {
    return new Promise((resolve) => {
      const requestId = this.nextId("projectNew");
      this.requests.set(requestId, { kind: "projectNew" });
      this.createWaiting.set(requestId, resolve);
      this.deliver({ kind: "projectNew" }, { type: "chatdgc_project", op: "create", name: name.trim().slice(0, 200), request_id: requestId });
      setTimeout(() => { if (this.createWaiting.delete(requestId)) resolve(""); }, 5000);
    });
  }

  /** Delete a project with its chats, or keep its chats as your own. */
  private async deleteProject(project: string, name: string, chats: number, tab?: Tab): Promise<void> {
    if (!PROJECT_ID.test(project)) return;
    const ALL = chats ? `Delete space and ${chats} chat${chats === 1 ? "" : "s"}` : "Delete space";
    const KEEP = "Delete space, keep its chats";
    const choice = await vscode.window.showWarningMessage(
      `Delete the space “${chatTitle(name)}”? Its files and instructions go${chats ? `; its chats too, unless you keep them` : ""}. This can't be undone.`,
      { modal: true }, ALL, ...(chats ? [KEEP] : []));
    if (!choice) return;
    this.ask({ tab, kind: "projectDelete", project }, { type: "chatdgc_project", op: "delete", project_id: project,
                                                        keep_chats: choice === KEEP });
  }

  private async confirmDelete(title: string): Promise<boolean> {
    const DELETE = "Delete";
    const choice = await vscode.window.showWarningMessage(`Delete the chat “${chatTitle(title)}”? This can't be undone.`,
      { modal: true }, DELETE);
    return choice === DELETE;
  }

  // -- the home's Chat list

  /** The archived chats as last listed, the ones archived from the list since (Undo comes before the next listing),
   *  and how many are asked for. */
  private archivedListed = new Set<string>();
  private archivedFromHome = new Set<string>();
  private archivedShown = HOME_PAGE;

  homeRefresh(): void {
    // (The archived ones first: the list itself stays the last thing asked.)
    this.ask({ home: true, kind: "archivedList" }, { type: "chatdgc_list", archived: true, limit: this.archivedShown, ...(this.homeQuery ? { query: this.homeQuery } : {}) });
    this.ask({ home: true, kind: "list" }, { type: "chatdgc_list", limit: this.homeShown, ...(this.homeQuery ? { query: this.homeQuery } : {}) });
    this.ask({ home: true, kind: "projects" }, { type: "chatdgc_projects" });
  }

  private homeChanged(): void {
    if (this.homeTimer) clearTimeout(this.homeTimer);
    this.homeTimer = setTimeout(() => { this.homeTimer = undefined; this.homeRefresh(); }, 250);
  }

  /** The chats being watched: their tab is the one in front in its editor group AND this window has the focus. A reply
   *  there is read as it arrives; one into a tab in the background (or in a window the user has left) is New on Home
   *  until its tab is watched ("New" means not seen, 13 Nov). */
  private watchedChats(): string[] {
    let focused = true;
    try { focused = vscode.window.state?.focused !== false; } catch { focused = true; }
    if (!focused) return [];
    return [...new Set([...this.tabs].filter((tab) => tab.panel.visible === true && CONVERSATION_ID.test(tab.conversation)).map((tab) => tab.conversation))];
  }
  private windowWatch?: vscode.Disposable;
  /** The window gained or lost the focus: the home is told again which chats are watched. */
  private watchWindow(): void {
    if (this.windowWatch) return;
    try { this.windowWatch = vscode.window.onDidChangeWindowState?.(() => { if (!this.closing && this.tabs.size) this.homeChanged(); }); } catch { /* an editor that does not say */ }
  }

  /** Home's Widgets and Artifacts cards (media/shared/homecards.js): what the Library lists, as the cards take it, and
   *  what a card opens. Nothing here is the page's word for what to open: ids are checked as the Library's are. */
  /** The cards a reply drew, as Home's Widgets card lists them beside ChatDGC's widgets (read when the card asks). */
  private homeCards: Array<{ id: string; title: string; card: boolean; surface: string; created_at: string }> = [];
  /** Home's Artifacts card: what the Library's Artifacts tab lists, the newest first, each favorite marked.
   *  `known`: the favorites just read (a star changed), so DGC is not asked twice. */
  private async homeArtifacts(known?: Set<string>): Promise<void> {
    if (!this.artifacts || !this.artifactsOffer()) { this.host?.postHome({ type: "homeArtifacts", offered: false, items: [] }); return; }
    try {
      // (As the Library's Artifacts tab: a reply's card and a ChatDGC widget are Widgets, not counted here.)
      // Which are favorites (the card's star shows only those): `favorites` says whether this DGC keeps any.
      let starred = known;
      if (!starred && this.favoritesOffer()) { try { starred = new Set(this.favoriteKeys(await this.host!.favorites!())); } catch { starred = new Set(); } }
      const items = (await this.artifacts.list()).filter((a: any) => ARTIFACT_ID.test(String(a?.id || "")) && !a.made_as).map((a: any) => ({ id: String(a.id), type: String(a.type || ""), title: String(a.title || "").slice(0, 200),
        version: Number(a.version) || 1, surface: String(a.origin?.surface || ""), at: String(a.updated || a.created || ""), ...(starred?.has(`artifact:${a.id}`) ? { favorite: true } : {}) }))
        .sort((a, b) => b.at.localeCompare(a.at));
      // (The newest sixty, and every favorite older than those: the star must find them all.)
      const shown = [...items.slice(0, 60), ...items.slice(60).filter((a) => a.favorite).slice(0, 140)];
      this.host?.postHome({ type: "homeArtifacts", offered: true, items: shown, more: items.length > 60, ...(starred ? { favorites: true } : {}) });
    } catch { this.host?.postHome({ type: "homeArtifacts", offered: true, items: [] }); }
  }

  /** ChatDGC's widgets, held while its charts are asked for (Home is told of both at once). */
  async homeCardsMessage(message: any): Promise<void> {
    switch (message?.type) {
      case "homeWidgetsGet": {
        // What the Library's Widgets tab lists: ChatDGC's widgets, and the cards a reply drew (artifacts made as a
        // card; made as a widget too, when this ChatDGC lists none). Home said "No widgets yet" over a Library with one,
        // and counted the cards among its artifacts (L2, user test 15 Nov).
        const live = this.widgetLibrary();
        try { this.homeCards = (this.artifacts && this.artifactsOffer() ? await this.artifacts.list() : []).filter((a: any) => ARTIFACT_ID.test(String(a?.id || "")) && (a.made_as === "card" || (a.made_as === "widget" && !live)))
          .map((a: any) => ({ id: String(a.id), title: String(a.title || "").slice(0, 200), card: true, surface: String(a.origin?.surface || ""), created_at: String(a.updated || a.created || "") })).slice(0, 60); }
        catch { this.homeCards = []; }
        if (!live) { this.host?.postHome({ type: "homeWidgets", offered: this.homeCards.length > 0, widgets: this.homeCards }); return; }
        this.ask({ kind: "homeWidgets" }, { type: "chatdgc_widgets", op: "list", limit: 60, offset: 0 });
        return;
      }
      case "homeArtifactsGet":
        await this.homeArtifacts();
        return;
      case "homeWidgetOpen": {
        const id = String(message.id || ""), chat = String(message.chat_id || "");
        if (!WIDGET_ID.test(id) || !CONVERSATION_ID.test(chat) || !this.widgetLibrary()) return;
        const open = this.widgetPanels.get(id);
        if (open) open.reveal(undefined, false);
        else this.ask({ kind: "widgetGet" }, { type: "chatdgc_widgets", op: "get", conversation_id: chat, widget_id: id });
        return;
      }
      case "homeLibraryOpen":
        // "Open the Library in the editor", from the side bar's Library: on the tab it was on.
        this.openLibrary(typeof message.view === "string" && LIBRARY_VIEWS.has(message.view) ? message.view : "");
        return;
    }
  }

  /** A message from the home's webview, if it is ChatDGC's. */
  async homeMessage(message: any): Promise<boolean> {
    switch (message?.type) {
      case "chatdgcOpen":
        this.open(String(message.id || ""));
        return true;
      case "chatdgcNew":
        this.open("", message.temporary === true);
        return true;
      case "chatdgcSearch":
        this.homeQuery = String(message.query || "").slice(0, 200);
        this.homeShown = this.homeQuery ? HOME_PAGE : HOME_FIRST;
        this.archivedShown = HOME_PAGE;
        this.homeRefresh();
        return true;
      case "chatdgcMore":
        this.homeShown = Math.min(200, this.homeShown + HOME_PAGE);
        this.homeRefresh();
        return true;
      case "chatdgcProjectOpen":
        this.openProject(String(message.id || ""));
        return true;
      case "chatdgcProjectNew": {
        const name = await vscode.window.showInputBox({ prompt: "Name the new space: its chats, files and instructions stay together",
          placeHolder: "Goa trip", validateInput: (value) => (value.trim() ? undefined : "Give the space a name.") });
        if (!name) return true;
        const id = await this.createProject(name);
        if (id) this.openProject(id);
        return true;
      }
      case "chatdgcProjectChats": {
        const project = String(message.id || "");
        if (PROJECT_ID.test(project)) this.ask({ home: true, kind: "projectChats", project }, { type: "chatdgc_list", project, limit: 20 });
        return true;
      }
      case "chatdgcMove": {
        // A chat dragged onto a project in the side bar ("" : dragged back to your chats).
        const id = String(message.id || ""), project = String(message.project || "");
        if (CONVERSATION_ID.test(id) && (!project || PROJECT_ID.test(project))) {
          this.ask({ kind: "move" }, { type: "chatdgc_move", conversation_id: id, project_id: project });
        }
        return true;
      }
      case "chatdgcArchive": {
        // Archive from a chat's "…" on the list: as its own menu's Archive (its tab closes). No question: Undo is offered.
        const id = String(message.id || "");
        if (!CONVERSATION_ID.test(id)) return true;
        for (const tab of [...this.tabs]) { if (tab.conversation === id) tab.panel.dispose(); }
        this.archivedFromHome.add(id);
        this.ask({ kind: "update" }, { type: "chatdgc_update", conversation_id: id, archived: true });
        this.host?.postHome({ type: "chatdgc_note", kind: "archived", id, title: String(message.title || "").replace(/\s+/g, " ").trim().slice(0, 200) || "New chat" });
        return true;
      }
      case "chatdgcRestore": {
        // Undo, and Restore on an archived chat's row: only one DGC listed as archived, or archived from here.
        const id = String(message.id || "");
        if (!CONVERSATION_ID.test(id) || !(this.archivedListed.has(id) || this.archivedFromHome.has(id))) return true;
        this.archivedListed.delete(id); this.archivedFromHome.delete(id);
        this.ask({ kind: "update" }, { type: "chatdgc_update", conversation_id: id, archived: false });
        return true;
      }
      case "chatdgcArchivedMore":
        this.archivedShown = Math.min(200, this.archivedShown + HOME_PAGE);
        this.homeRefresh();
        return true;
      case "chatdgcDelete": {
        const id = String(message.id || "");
        if (!CONVERSATION_ID.test(id)) return true;
        if (!(await this.confirmDelete(String(message.title || "")))) return true;
        for (const tab of [...this.tabs]) { if (tab.conversation === id) tab.panel.dispose(); }
        void dockOf(this.context).forget("chat", id);     // a deleted chat leaves the dock
        this.ask({ kind: "update" }, { type: "chatdgc_update", conversation_id: id, delete: true });
        return true;
      }
    }
    return false;
  }

  dispose(): void {
    this.closing = true;
    try { this.windowWatch?.dispose(); } catch { /* gone */ }
    this.windowWatch = undefined;
    if (this.openedDir) try { rmSync(this.openedDir, { recursive: true, force: true }); } catch { /* the OS clears it */ }
    this.openedDir = "";
    this.openedCopies.clear();
    if (this.homeTimer) clearTimeout(this.homeTimer);
    if (this.holderTimer) clearTimeout(this.holderTimer);
    this.tabs.clear();
    this.requests.clear();
  }
}

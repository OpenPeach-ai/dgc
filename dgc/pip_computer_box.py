"""Pip computers: a Personal Pip's own sandboxed browser and files (Linux, bubblewrap).

A Pip computer is a folder (``state/computers/<pip_id>/home``) plus a Chromium that runs inside
a bubblewrap box with that folder as its only writable home. The box has no network of its own:
its one way out is a forwarder inside the box that relays to a Unix socket owned by DGC, where
an egress proxy lets the browser reach public web servers and nothing on this computer or the
local network. Chromium is driven over ``--remote-debugging-pipe``, so the box listens on
nothing.

Reading is free. A write made within the Pip's or user's action window is held before it is
sent; approval releases that exact request. Page-initiated background XHR/fetch and hidden-frame
posts outside that window, and browser telemetry, pass through so ordinary pages can load.
WebSockets are blocked because the gate cannot inspect their messages, and the box has no UDP.
A payment initiated by the Pip is held for the user, with card details identified in its review.

The gate's state is per tab (0.52, for DGC Browser): each tab has an owner (a Pip, or the person), its own last
action, sign-in pass and dialog, and each owner its own careful-mode gate, so two Pips in one browser never bleed into
each other. A browser shared with the person (``shared``: DGC Browser) never gates the person's own tabs; each Pip's
tab there (its lane) is gated on that tab alone through Chrome's own controls, and confined to the sites the person let
that Pip use.

This module is the mechanism only. Who may start a computer, how held requests become reviews
and how runs use it live in ``pip_computer``.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import select
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from .browser import _SNAPSHOT_JS, MAX_FRAME_BYTES, BrowserError, BrowserSession, DEFAULT_VIEWPORT

BOX_PROXY_PORT = 8899                 # the in-box forwarder; only the browser inside sees it
MAX_CONNECTIONS = 64
IDLE_SECONDS = 120
READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# Telemetry a page sends by itself (sendBeacon, <a ping>, CSP reports): never a change the user approves.
TELEMETRY_KINDS = frozenset({"Ping", "CSPViolationReport"})
# A page's own background requests (XHR, fetch). A write is the Pip's (or the user's) when it follows
# their click, typing, key or choice within ACTION_SECONDS, on the same page; then it waits for Allow.
BACKGROUND_KINDS = frozenset({"XHR", "Fetch", "EventSource"})
ACTION_SECONDS = 5.0
MAX_HELD = 8                          # held writes per browser; more are dropped, not queued
MAX_SUMMARY_FIELDS = 24
SECRET_FIELD = re.compile(r"pass|pwd|secret|token|otp|cvv|cvc|pin\b(?![\W_]*code)|card|iban|ssn", re.I)

# What a Pip that can see is never shown (BoxedBrowser.screenshot_for_model): these run in DGC's own isolated
# world, so the page's scripts can neither see them nor change the built-ins they use.
# A password, card number, expiry, security code or one-time code: by its type, its autocomplete token, its
# name, label or placeholder, or a value that looks like a card number. A frame a payment provider puts on the
# page (Stripe, Braintree, Adyen...) is covered whole.
_SECRET_BOXES_JS = r"""function () {
  const NAME = /pass(word|wd|code)?|pwd|otp|one.?time|cvv|cvc|csc|card.?(num|no|number)|cc.?(num|no|number)|security.?code|expir|exp.?(date|month|year|mm|yy)|iban|ssn|\bpin\b/i;
  const FRAME = /stripe|braintree|adyen|checkout\.com|paypal|squareup|razorpay|recurly|spreedly|worldpay|cybersource|authorize\.net|klarna|verygoodsecurity|basistheory|payment|card|cvc|secure.?field|pci/i;
  const secret = (el) => {
    // A box DGC typed a saved password or one-time code into (pip_login_fill), whatever the page calls it.
    if (el.hasAttribute('data-dgc-secret')) return true;
    const type = (el.getAttribute('type') || el.type || '').toLowerCase();
    if (type === 'password') return true;
    const auto = (el.getAttribute('autocomplete') || '').toLowerCase().split(/\s+/);
    if (auto.some((t) => /^(cc-|current-password$|new-password$|one-time-code$)/.test(t))) return true;
    const words = [el.name, el.id, el.getAttribute('aria-label'), el.getAttribute('placeholder'),
                   el.getAttribute('data-elements-stable-field-name')].join(' ');
    // An Indian delivery address's "PIN code" is a postal code, not a secret: a Pip typed 411045 and then told
    // the user the field "looks masked to me" (three-asks test, 2026-10-20).
    if (auto.includes('postal-code') || /pin.?code|postal|zip/i.test(words)) return false;
    if (NAME.test(words)) return true;
    if (/\d{4}\s?\d{4}\s?\d{4}/.test(el.getAttribute('placeholder') || '')) return true;
    const digits = String(el.value || '').replace(/[\s-]/g, '');
    return /^\d{13,19}$/.test(digits);
  };
  const shown = (r) => r.width > 0 && r.height > 0 && r.right > 0 && r.bottom > 0;
  const boxes = [];
  const visit = (doc, ox, oy, depth) => {
    for (const el of doc.querySelectorAll('input, textarea, select')) {
      if (!secret(el)) continue;
      const r = el.getBoundingClientRect();
      if (shown(r)) boxes.push([ox + r.left, oy + r.top, r.width, r.height]);
    }
    // Frames are asked one by one (screenshot_for_model): only a payment provider's is covered whole here.
    for (const f of doc.querySelectorAll('iframe, frame')) {
      const r = f.getBoundingClientRect();
      if (shown(r) && FRAME.test([f.src, f.name, f.title, f.id].join(' '))) boxes.push([ox + r.left, oy + r.top, r.width, r.height]);
    }
  };
  visit(document, 0, 0, 0);
  return {boxes: boxes.slice(0, 200), width: window.innerWidth, height: window.innerHeight,
          ratio: window.devicePixelRatio || 1};
}"""
# The screenshot redrawn in an OffscreenCanvas (never on the page): fitted to its size, the boxes blacked out.
_COMPOSE_JS = r"""async function (b64, boxes, width, height, perCss, quality, mark, kind) {
  const bin = atob(b64), bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const picture = await createImageBitmap(new Blob([bytes], {type: kind || 'image/jpeg'}));
  const canvas = new OffscreenCanvas(width, height), g = canvas.getContext('2d');
  g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
  g.drawImage(picture, 0, 0, width, height);
  g.fillStyle = '#000';
  for (const b of boxes) g.fillRect(b[0] * perCss - 3, b[1] * perCss - 3, b[2] * perCss + 6, b[3] * perCss + 6);
  if (mark) {
    // Where the mouse is after the Pip's last step (and the path of a drag): a red ring it can see.
    const x = mark[0] * perCss, y = mark[1] * perCss;
    if (mark.length > 3 && mark[2] !== null) {
      g.setLineDash([5, 4]); g.lineWidth = 2; g.strokeStyle = 'rgba(230, 30, 30, 0.75)';
      g.beginPath(); g.moveTo(mark[2] * perCss, mark[3] * perCss); g.lineTo(x, y); g.stroke(); g.setLineDash([]);
    }
    g.beginPath(); g.arc(x, y, 9, 0, Math.PI * 2); g.lineWidth = 4; g.strokeStyle = 'rgba(255, 255, 255, 0.9)'; g.stroke();
    g.beginPath(); g.arc(x, y, 9, 0, Math.PI * 2); g.lineWidth = 2; g.strokeStyle = 'rgba(230, 30, 30, 0.95)'; g.stroke();
  }
  const blob = await canvas.convertToBlob({type: 'image/jpeg', quality: quality});
  const out = new Uint8Array(await blob.arrayBuffer());
  let text = '';
  for (let i = 0; i < out.length; i += 0x8000) text += String.fromCharCode.apply(null, out.subarray(i, i + 0x8000));
  return {data: btoa(text), width: width, height: height};
}"""
# What is at a point, in a few words: its role and its name, never what a field holds.
# The words a form gives its own submit buttons (Pips API 58, pip_levels): of the form a held request goes to, and of
# the form holding what has focus (Enter in its field sends it). Read in DGC's own isolated world, never a value typed.
_FORM_CUES_JS = r"""function (want) {
  const clean = (s) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const label = (el) => clean([el.innerText || el.value || '', el.getAttribute('aria-label') || '', el.getAttribute('title') || ''].join(' '));
  let target = null;
  try { target = new URL(want, location.href); } catch (e) { target = null; }
  const forms = [];
  for (const f of document.forms) {
    try {
      const a = new URL(f.getAttribute('action') || location.href, location.href);
      if (target && a.origin === target.origin && a.pathname === target.pathname) forms.push(f);
    } catch (e) { /* a form without a readable action */ }
  }
  const active = document.activeElement;
  const own = active && (active.form || (active.closest && active.closest('form')));
  if (own && !forms.includes(own)) forms.unshift(own);
  const buttons = [];
  for (const f of forms.slice(0, 3)) {
    for (const b of f.querySelectorAll('button, input[type=submit], input[type=image]')) {
      const type = (b.getAttribute('type') || 'submit').toLowerCase();
      if (type === 'submit' || type === 'image') buttons.push(label(b));
    }
  }
  return {buttons: buttons.filter(Boolean).slice(0, 6), title: clean(document.title)};
}"""


_ELEMENT_AT_JS = r"""function (x, y) {
  let doc = document, el = document.elementFromPoint(x, y), ox = 0, oy = 0;
  for (let depth = 0; el && /^(IFRAME|FRAME)$/.test(el.tagName) && depth < 4; depth++) {
    let inner = null;
    try { inner = el.contentDocument; } catch (e) { inner = null; }
    if (!inner) return 'a frame from another site';
    const r = el.getBoundingClientRect(); ox += r.left; oy += r.top;
    doc = inner; el = inner.elementFromPoint(x - ox, y - oy);
  }
  if (!el) return 'nothing (outside the page)';
  const target = el.closest('a, button, input, textarea, select, label, summary, [role], [onclick], [contenteditable], canvas, video, img, svg') || el;
  const tag = target.tagName.toLowerCase();
  const type = (target.getAttribute('type') || '').toLowerCase();
  const role = target.getAttribute('role') || ({a: 'link', button: 'button', textarea: 'text box', select: 'dropdown',
    canvas: 'canvas', img: 'image', svg: 'icon', label: 'label', video: 'video', summary: 'summary'})[tag]
    || (tag === 'input' ? (['checkbox', 'radio', 'file', 'range', 'color'].includes(type) ? type : ['submit', 'button', 'reset'].includes(type) ? 'button' : 'text field') : tag);
  const clean = (v) => String(v || '').replace(/\s+/g, ' ').trim().slice(0, 60);
  const name = clean(target.getAttribute('aria-label') || target.getAttribute('alt') || target.getAttribute('title')
    || (tag === 'input' || tag === 'textarea' ? target.getAttribute('placeholder') || target.getAttribute('name') : target.innerText));
  return role + (name ? ' "' + name + '"' : '');
}"""

# Inside the box: a TCP listener for Chromium's --proxy-server, relaying each connection to the
# Unix socket DGC bound into the box. Plain stdlib Python; it is the only process besides Chrome. A selector, never
# select(), which refuses sockets numbered past 1024.
FORWARDER = r'''
import selectors, socket, threading
def pump(a, b):
    waiting = selectors.DefaultSelector()
    try:
        waiting.register(a, selectors.EVENT_READ); waiting.register(b, selectors.EVENT_READ)
        while True:
            ready = waiting.select(300)
            if not ready:
                return
            for key, _ in ready:
                s = key.fileobj
                data = s.recv(65536)
                if not data:
                    return
                (b if s is a else a).sendall(data)
    except (OSError, ValueError):
        pass
    finally:
        waiting.close(); a.close(); b.close()
server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", %d))
server.listen(64)
while True:
    client, _ = server.accept()
    upstream = socket.socket(socket.AF_UNIX)
    try:
        upstream.connect("/run/dgc/egress.sock")
    except OSError:
        client.close(); upstream.close(); continue
    threading.Thread(target=pump, args=(client, upstream), daemon=True).start()
''' % BOX_PROXY_PORT

# The exec shim: put the two pipe ends on fds 3 and 4 (Chromium's devtools pipe), then become
# bubblewrap. No preexec_fn in a threaded controller.
_PIPE_EXEC = ("import os,sys; r,w=int(sys.argv[1]),int(sys.argv[2]); os.dup2(r,3); os.dup2(w,4); "
              "os.execvp(sys.argv[3], sys.argv[3:])")

_CHROME_FLAGS = (
    "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run",
    "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-default-apps",
    "--disable-background-networking", "--disable-component-update", "--disable-domain-reliability",
    "--disable-client-side-phishing-detection", "--metrics-recording-only", "--mute-audio",
    "--disable-features=Translate,OptimizationHints,MediaRouter,DialMediaRouteProvider,AutofillServerCommunication",
    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
    f"--proxy-server=http://127.0.0.1:{BOX_PROXY_PORT}", "--proxy-bypass-list=<-loopback>",
    "--remote-debugging-pipe", "--user-data-dir=/home/pip/.browser",
    # A real Chrome, not marked as automated (navigator.webdriver), so Google's search
    # answers instead of asking "are you a robot" every time (reported 2026-10-07). A check that
    # still appears stops the Pip and asks the user (pip_computer.human_check); it never solves one.
    "--disable-blink-features=AutomationControlled",
    # Without it Chrome puts "You are using an unsupported command-line flag" (the one above) across the top of every
    # window the person watches; it keeps only Chrome's start-up bars away.
    "--test-type",
)
# What pages are told about the network: online, an ordinary connection (see BoxedBrowser._guard).
ONLINE = {"offline": False, "latency": 40, "downloadThroughput": 12_500_000, "uploadThroughput": 2_500_000,
          "connectionType": "ethernet"}
# A step on a tab whose page is asking a question (confirm or prompt): nothing else runs there until it is answered.
DIALOG_OPEN = "the page is asking a question (a dialog is open); answer it with dialog first"
PERSON = "person"                     # the owner of a tab that is no Pip's: the person's own (see BoxedBrowser.owner_of)
# A new window on the computer's screen opens here.
HOME_PAGE = "https://www.google.com/"


def host_timezone() -> str | None:
    """This computer's IANA time zone, for every box of a Pip's computer: pages see the user's own
    clock. A box without one ran in UTC, and a UTC clock on an Indian address was the one difference
    between the Pip's Chrome and a plain Chrome when Google answered the Pip with "are you a robot"."""
    names = [os.environ.get("TZ", "").lstrip(":")]
    try:
        target = os.readlink("/etc/localtime")          # Linux and macOS: .../zoneinfo/Area/City
        names.append(target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else "")
    except OSError:
        pass
    try:
        names.append(Path("/etc/timezone").read_text(encoding="utf-8").strip())
    except OSError:
        pass
    for name in names:
        if (name and re.fullmatch(r"[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+){0,2}", name)
                and ".." not in name and (Path("/usr/share/zoneinfo") / name).is_file()):
            return name
    return None


def timezone_args() -> list[str]:
    """bwrap's --setenv TZ for the host's zone, or nothing when it cannot be told."""
    zone = host_timezone()
    return ["--setenv", "TZ", zone] if zone else []


class BoxError(BrowserError):
    """The computer cannot start or was refused; the message is for the user."""


# --------------------------------------------------------------------------- egress policy

def public_addresses(host: str, port: int, *, resolve=socket.getaddrinfo) -> list[str]:
    """The addresses a box may connect to for ``host``: all of them public, or none at all.

    Resolved here, once, and the proxy connects to the address it checked, so a name that
    resolves differently the second time cannot reach a private address.
    """
    name = str(host or "").strip().strip("[]").rstrip(".").lower()
    if not name or name == "localhost" or name.endswith(".localhost") or port not in (80, 443):
        return []
    try:
        infos = resolve(name, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []
    addresses = []
    for info in infos:
        raw = str(info[4][0]).split("%", 1)[0]
        try:
            address = ipaddress.ip_address(raw)
        except ValueError:
            return []
        if not address.is_global:
            return []
        if raw not in addresses:
            addresses.append(raw)
    return addresses


class EgressProxy:
    """The only way out of a box: CONNECT to public :443, or plain HTTP to public :80."""

    def __init__(self, path: Path, *, policy=None, secrets=None, sent_log: Path | None = None):
        self.path = Path(path)
        self.policy = policy or public_addresses
        self.log: list[tuple[str, str]] = []           # (outcome, host) -- bounded, no URLs
        # Leak guards 2 and 4 (0.52): plain HTTP carrying a secret is blocked (``secrets``: what DGC knows now);
        # each connection is kept in the Pip's ``sent_log`` (when, the site, bytes out and back). HTTPS is a sealed
        # tunnel: only its site and size are known.
        self.secrets = secrets
        self.sent_log = Path(sent_log) if sent_log is not None else None
        self.connections = 0
        self._server: socket.socket | None = None
        self._lock = threading.Lock()
        self._stopped = threading.Event()

    def start(self) -> None:
        if self.path.exists() or self.path.is_symlink():
            self.path.unlink()
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(self.path))
        os.chmod(self.path, 0o600)
        server.listen(MAX_CONNECTIONS)
        self._server = server
        threading.Thread(target=self._serve, name="pip-computer-egress", daemon=True).start()

    def stop(self) -> None:
        self._stopped.set()
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
        try:
            self.path.unlink()
        except OSError:
            pass

    def _note(self, outcome: str, host: str) -> None:
        with self._lock:
            self.log.append((outcome, host[:255]))
            del self.log[:-200]

    def _serve(self) -> None:
        while not self._stopped.is_set():
            try:
                client, _ = self._server.accept()
            except OSError:
                return
            with self._lock:
                busy = self.connections >= MAX_CONNECTIONS
                if not busy:
                    self.connections += 1
            if busy:
                client.close()
                continue
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _sent(self, kind: str, host: str, up: int = 0, down: int = 0) -> None:
        if self.sent_log is None:
            return
        from .leak_guard import record_sent
        from .workspace_registry import utc_now
        record_sent(self.sent_log, {"at": utc_now(), "host": (host or "?")[:255], "kind": kind, "up": up, "down": down})

    def _carries_secret(self, data: bytes) -> bool:
        if self.secrets is None:
            return False
        try:
            from .redaction import contains_secret
            return contains_secret(data.decode("utf-8", "replace"), tuple(self.secrets()))
        except Exception:                        # noqa: BLE001 - a check that can't run blocks
            return True

    def _handle(self, client: socket.socket) -> None:
        upstream = None
        try:
            client.settimeout(30)
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = client.recv(8192)
                if not chunk or len(head) + len(chunk) > 65536:
                    return
                head += chunk
            line = head.split(b"\r\n", 1)[0].decode("latin-1")
            parts = line.split(" ")
            if len(parts) != 3:
                return self._refuse(client, "?")
            method, target, version = parts
            if method == "CONNECT":
                host, _, port = target.rpartition(":")
                if port != "443":
                    return self._refuse(client, host)
                upstream = self._open(host, 443)
                if upstream is None:
                    return self._refuse(client, host)
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                rest = head.split(b"\r\n\r\n", 1)[1]
                if rest:
                    upstream.sendall(rest)
                self._note("tunnel", host)
                kind, sent_host, first = "tunnel", host, len(rest)
            else:
                parsed = urlsplit(target)
                if parsed.scheme != "http" or not parsed.hostname:
                    return self._refuse(client, parsed.hostname or "?")
                # Plain HTTP is readable: its address, headers and a body up to 1 MiB are checked for a secret first.
                headers, _, body = head.partition(b"\r\n\r\n")
                length = 0
                for header in headers.split(b"\r\n")[1:]:
                    name, _, value = header.partition(b":")
                    if name.strip().lower() == b"content-length" and value.strip().isdigit():
                        length = int(value.strip())
                if length > 1024 * 1024:
                    return self._refuse(client, parsed.hostname)
                while len(body) < length:
                    chunk = client.recv(min(65536, length - len(body)))
                    if not chunk:
                        return
                    body += chunk
                if self._carries_secret(headers + b"\r\n\r\n" + body):
                    self._note("refused", parsed.hostname)
                    self._sent("blocked", parsed.hostname)
                    try:
                        client.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                    except OSError:
                        pass
                    return
                upstream = self._open(parsed.hostname, parsed.port or 80)
                if upstream is None:
                    return self._refuse(client, parsed.hostname)
                origin_form = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
                forwarded = (f"{method} {origin_form} {version}".encode("latin-1")
                             + b"\r\n" + headers.split(b"\r\n", 1)[1] + b"\r\n\r\n" + body)
                upstream.sendall(forwarded)
                self._note("http", parsed.hostname)
                kind, sent_host, first = "http", parsed.hostname, len(forwarded)
            up, down = self._pump(client, upstream)
            self._sent(kind, sent_host, first + up, down)
        except OSError:
            pass
        finally:
            for s in (client, upstream):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            with self._lock:
                self.connections -= 1

    def _open(self, host: str, port: int) -> socket.socket | None:
        for address in self.policy(host, port):
            try:
                return socket.create_connection((address, port), timeout=15)
            except OSError:
                continue
        return None

    def _refuse(self, client: socket.socket, host: str) -> None:
        self._note("refused", host)
        self._sent("refused", host)
        try:
            client.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass

    @staticmethod
    def _pump(a: socket.socket, b: socket.socket) -> tuple[int, int]:
        """Carry bytes both ways until either side ends; (bytes from the box out, bytes back in)."""
        a.settimeout(None); b.settimeout(None)
        counts = [0, 0]
        while True:
            ready = _readable([a, b], IDLE_SECONDS)
            if not ready:
                return counts[0], counts[1]
            for s in ready:
                try:
                    data = s.recv(65536)
                except OSError:
                    return counts[0], counts[1]
                if not data:
                    return counts[0], counts[1]
                counts[0 if s is a else 1] += len(data)
                (b if s is a else a).sendall(data)


# --------------------------------------------------------------------------- the box

GOOGLE_CHROME = ("/opt/google/chrome/chrome",)
OTHER_CHROMIUM = ("/opt/chromium/chrome", "/usr/lib/chromium/chromium")


def _real_binary(path) -> bool:
    """An executable program, not a launcher script and not a snap: only that runs inside a box."""
    try:
        with open(path, "rb") as handle:
            magic = handle.read(4)
    except OSError:
        return False
    return magic == b"\x7fELF" and os.access(path, os.X_OK) and "/snap/" not in os.path.realpath(path)


def find_chrome(home: Path | None = None) -> Path | None:
    """The browser a Pip's computer runs: Google Chrome when it is installed;
    otherwise a Playwright Chromium build, or a system Chromium.

    Snap-packaged Chromium cannot run inside another sandbox, so it is never chosen, and neither is
    a launcher script standing in for Chrome.
    """
    if sys.platform == "darwin":
        # On a Mac, Chrome is inside the computer's VM (pip_container), once its image is built.
        from . import pip_container
        return Path(pip_container.CHROME) if pip_container.status()["state"] == "ready" else None
    for path in GOOGLE_CHROME:
        if _real_binary(path):
            return Path(path)
    # The Google Chrome DGC downloaded itself (pip_screen_setup): no admin password needed.
    from . import pip_screen_setup
    own = pip_screen_setup.chrome_path()
    if own is not None and _real_binary(own):
        return own
    home = home or Path.home()
    roots = [Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])] if os.environ.get("PLAYWRIGHT_BROWSERS_PATH") else []
    roots.append(home / ".cache" / "ms-playwright")
    builds = [b for root in roots for b in root.glob("chromium-*/chrome-linux*/chrome")]
    for build in sorted(builds, key=lambda b: b.parent.parent.name, reverse=True):
        if os.access(build, os.X_OK):
            return build
    for path in OTHER_CHROMIUM:
        if _real_binary(path):
            return Path(path)
    return None


def browser_name(path) -> str:
    return "Google Chrome" if str(path) in GOOGLE_CHROME or str(path).endswith("/opt/google/chrome/chrome") else "Chromium"


def _own_libraries(chrome: Path) -> list[str]:
    """Libraries the downloaded Chrome brought (DGC's copy, mounted at /opt/desk): bwrap arguments.
    The system's Chrome and Chromium need none."""
    from . import pip_screen_setup
    root = pip_screen_setup.current_root()
    if root is None or not chrome.is_relative_to(root) or not (root / "usr" / "lib").is_dir():
        return []
    libs = ":".join(f"/opt/desk/usr/lib/{triplet}" for triplet in ("aarch64-linux-gnu", "x86_64-linux-gnu")) + ":/opt/desk/usr/lib"
    return ["--ro-bind", str(root / "usr"), "/opt/desk/usr", "--setenv", "LD_LIBRARY_PATH", libs]


# Ubuntu's own profile for bubblewrap (shipped, off by default): bwrap may make namespaces, and what runs inside gets
# no capabilities -- enough for a Pip's box, whose browser is held by the box and its proxy, not its own sandbox.
UBUNTU_BWRAP_PROFILE = ("sudo apt update && sudo apt install apparmor-profiles && sudo install -m 0644 "
                        "/usr/share/apparmor/extra-profiles/bwrap-userns-restrict /etc/apparmor.d/ && "
                        "sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict")
_BOX_PROBE: dict = {}


def box_runs() -> tuple[bool, str]:
    """Whether bubblewrap can build a Pip's box here, and if not why, in its own words. Installed is not enough: a
    stock Ubuntu 24.04 has bwrap but lets no program without an AppArmor profile make user namespaces. A box with the
    computer's own isolation is tried once (cached per bwrap binary)."""
    bwrap = shutil.which("bwrap")
    if not bwrap:
        return False, ""
    try:
        info = os.stat(bwrap)
    except OSError:
        return False, ""
    key = (bwrap, info.st_size, info.st_mtime)
    if key not in _BOX_PROBE:
        try:
            probe = subprocess.run([bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
                                    "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "true"],
                                   capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL,
                                   env={k: os.environ[k] for k in ("PATH", "LANG") if k in os.environ})
            said = (probe.stderr or "").strip().splitlines()
            result = (probe.returncode == 0, said[-1][:200] if said else "")
        except (OSError, subprocess.SubprocessError) as error:
            result = (False, str(error)[:200])
        if not result[0]:
            return result             # tried again next time: the user may have just turned the profile on
        _BOX_PROBE[key] = result
    return _BOX_PROBE[key]


def box_refused_reason(said: str) -> str:
    """What to tell the user when bubblewrap is here but can't build a box."""
    from .browser_setup import container_reason, in_container, userns_restricted
    if in_container():
        return container_reason("a Pip's computer")
    if userns_restricted():
        return ("Ubuntu lets only programs with an AppArmor profile make the namespaces a Pip's computer needs, and "
                "bubblewrap has none here. Turn on Ubuntu's own profile for it, once, in a terminal: "
                + UBUNTU_BWRAP_PROFILE)
    return "bubblewrap can't build a Pip's computer on this machine" + (f" ({said})" if said else "") + "."


def capability(home: Path | None = None) -> dict:
    """Whether this computer can host Pip computers, and in one sentence why not."""
    if sys.platform == "darwin":
        from . import pip_container
        ok, why = pip_container.supported()
        if not ok:
            return {"available": False, "reason": why}
        setup = pip_container.status()
        if setup["state"] == "ready":
            return {"available": True, "reason": "", "chrome": pip_container.CHROME}
        if setup["state"] == "failed" and setup["error"]:
            return {"available": False, "reason": f"DGC could not set up its computer: {setup['error']}"[:400]}
        return {"available": False, "reason": "Setting up its computer. This happens once."}
    if not sys.platform.startswith("linux"):
        return {"available": False, "reason": "On Windows, Pips and their computers run in DGC inside WSL 2."}
    from . import wsl
    if wsl.version() == 1:
        return {"available": False, "reason": "This distro runs on WSL 1, which has no Linux kernel of its own, so a "
                "Pip can't have a computer. Switch it to WSL 2 in Windows: "
                f"`wsl --set-version {wsl.distro() or '<distro>'} 2`."}
    if not shutil.which("bwrap"):
        return {"available": False, "reason": "Install bubblewrap (sudo apt install bubblewrap) to give Pips a computer."}
    works, said = box_runs()
    if not works:
        return {"available": False, "reason": box_refused_reason(said)}
    chrome = find_chrome(home)
    if chrome is None:
        # DGC fetches Chrome itself (pip_screen_setup): say that, not an install command, while it can.
        from . import pip_screen_setup
        setup = pip_screen_setup.status()
        if pip_screen_setup.supported()[0] and setup.get("state") in ("none", "running"):
            return {"available": False, "reason": "Setting up its computer. This happens once."}
        if setup.get("state") == "failed" and setup.get("error"):
            return {"available": False, "reason": f"DGC could not set up its computer: {setup['error']}"[:400]}
        return {"available": False, "reason": "No usable Chromium was found. Run: npx playwright install chromium"}
    return {"available": True, "reason": "", "chrome": str(chrome)}


# Chrome's own offers to keep a card or an address are for a person at their own browser. On a Pip's
# computer "Save card?" covered the page after every checkout, and saying yes would keep a card in the
# Pip's profile. Off before each start; Chrome rewrites Preferences on exit and keeps what it doesn't own.
_QUIET_AUTOFILL = {"credit_card_enabled": False, "profile_enabled": False}
# Nor does Chrome keep passwords there: a saved login lives in DGC's sealed store (pip_logins) only, and a password the
# user types on its screen stays theirs. "Save password?" and its breach check are off with it.
_QUIET_PASSWORDS = {"password_manager_enabled": False, "password_manager_leak_detection": False}


def quiet_profile(profile: Path) -> None:
    """Turn off card and address saving in a Pip's browser profile. Never fails a start: a Preferences
    file it can't read is left as it is, and a link in its place is never followed."""
    path = profile / "Default" / "Preferences"
    try:
        if any(p.is_symlink() for p in (profile, path.parent, path)):
            return
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            return
        autofill = data.get("autofill") if isinstance(data.get("autofill"), dict) else {}
        profile_prefs = data.get("profile") if isinstance(data.get("profile"), dict) else {}
        if (all(autofill.get(k) is v for k, v in _QUIET_AUTOFILL.items())
                and all(profile_prefs.get(k) is v for k, v in _QUIET_PASSWORDS.items())
                and data.get("credentials_enable_service") is False):
            return
        data["autofill"] = {**autofill, **_QUIET_AUTOFILL}
        data["profile"] = {**profile_prefs, **_QUIET_PASSWORDS}
        data["credentials_enable_service"] = False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    except (OSError, ValueError):
        return


def _font_args() -> list[str]:
    """The fonts DGC fetched for its computers (pip_screen_setup.font_args); none where it can't say."""
    try:
        from . import pip_screen_setup
        return pip_screen_setup.font_args()
    except Exception:                    # noqa: BLE001 -- a font never costs a computer its browser
        return []


@dataclass
class Box:
    """One running box: bubblewrap around Chromium, with its devtools pipe."""
    home: Path
    egress_socket: Path
    chrome: Path
    viewport: tuple[int, int] = DEFAULT_VIEWPORT
    proc: subprocess.Popen | None = None
    read_fd: int = -1
    write_fd: int = -1
    display_dir: Path | None = None       # a desktop's X socket directory: the browser draws there
    files_dir: Path | None = None         # a Pip's second computer: the first one's Files, shared (pip_computer.Pool)
    window_size: tuple[int, int] | None = None   # on a desktop: its screen above the dock (pc-fills-tab); else 1280x724

    def argv(self, forwarder: Path) -> list[str]:
        from .pip_screen import TOP_BAR              # the desktop's bar at the top: the window starts below it
        chrome_dir = self.chrome.parent
        flags = list(_CHROME_FLAGS)
        if self.display_dir is not None:
            # A window on the Pip's desktop; still driven and gated here.
            # Sized to leave the dock's strip at the bottom of the screen free, whenever the dock appears.
            flags = [f for f in flags if f != "--headless=new"] + [f"--window-position=0,{TOP_BAR}", "--password-store=basic",
                                                                  "--disable-session-crashed-bubble"]
        # On a desktop the browser opens no window of its own: DGC's first page is its only tab.
        window = getattr(self, "window_size", None) or (1280, 800 - TOP_BAR - 76)
        size = (f"--window-size={self.viewport[0]},{self.viewport[1]}" if self.display_dir is None
                else f"--window-size={int(window[0])},{int(window[1])}")
        chrome = ["/opt/chrome/" + self.chrome.name, *flags, size,
                  *(["--no-startup-window"] if self.display_dir is not None else ["about:blank"])]
        display = ([] if self.display_dir is None else
                   ["--bind", str(self.display_dir), "/tmp/.X11-unix", "--setenv", "DISPLAY", ":1"])
        inner = "python3 /run/dgc/forward.py & sleep 0.3; exec " + shlex.join(chrome)
        return ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
                "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/bin", "/bin",
                "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/sbin", "/sbin",
                "--ro-bind", "/etc/fonts", "/etc/fonts", "--ro-bind-try", "/etc/ssl", "/etc/ssl",
                "--ro-bind-try", "/etc/ca-certificates", "/etc/ca-certificates",
                "--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache",
                "--dev", "/dev", "--proc", "/proc", "--size", str(512 * 1024 * 1024), "--tmpfs", "/tmp", *display,
                "--bind", str(self.home), "/home/pip", "--setenv", "HOME", "/home/pip",
                *(["--bind", str(self.files_dir), "/home/pip/Files"] if self.files_dir is not None else []),
                "--setenv", "TMPDIR", "/tmp", "--unsetenv", "DBUS_SESSION_BUS_ADDRESS", *timezone_args(),
                "--ro-bind", str(chrome_dir), "/opt/chrome", *_own_libraries(self.chrome),
                "--dir", "/run/dgc", "--bind", str(self.egress_socket), "/run/dgc/egress.sock",
                "--ro-bind", str(forwarder), "/run/dgc/forward.py",
                *_font_args(),                        # CJK and emoji fonts DGC fetched where this machine has none
                "sh", "-c", inner]

    def start(self, log_path: Path) -> None:
        forwarder = self.home.parent / "forward.py"
        forwarder.write_text(FORWARDER)
        quiet_profile(self.home / ".browser")
        command_read, command_write = os.pipe()          # browser reads commands on fd 3
        reply_read, reply_write = os.pipe()              # browser writes replies on fd 4
        env = {k: os.environ[k] for k in ("PATH", "LANG") if k in os.environ}
        try:
            with open(log_path, "ab") as log:
                self.proc = subprocess.Popen(
                    [sys.executable, "-c", _PIPE_EXEC, str(command_read), str(reply_write), *self.argv(forwarder)],
                    pass_fds=(command_read, reply_write), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    env=env, start_new_session=True)
        except BaseException:
            for fd in (command_read, command_write, reply_read, reply_write):
                os.close(fd)
            raise
        os.close(command_read); os.close(reply_write)
        self.write_fd, self.read_fd = command_write, reply_read

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            from .pip_computer_files import _end_box        # its group, and its inside (in a session of its own)
            _end_box(self.proc.pid)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        for fd in (self.read_fd, self.write_fd):
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self.read_fd = self.write_fd = -1


# --------------------------------------------------------------------------- devtools over the pipe

def _readable(objects, timeout: float | None) -> list:
    """Which of these sockets or descriptors can be read within `timeout` seconds. poll(), never select(): select()
    refuses a descriptor above 1024, and a busy Pips supervisor holds more than that (18 Nov: the full test run did)."""
    poller = select.poll()
    by_fd = {}
    for item in objects:
        fd = item if isinstance(item, int) else item.fileno()
        by_fd[fd] = item
        poller.register(fd, select.POLLIN | select.POLLPRI)
    events = poller.poll(None if timeout is None else max(0, int(timeout * 1000)))
    return [by_fd[fd] for fd, _ in events if fd in by_fd]


class _Pipe:
    """NUL-delimited JSON over Chromium's devtools pipe, with the WebSocket client's interface."""

    def __init__(self, read_fd: int, write_fd: int):
        self.read_fd, self.write_fd = read_fd, write_fd
        # A read never blocks: if anything else ever reads this pipe, it can take the data select()
        # announced, and a blocking read would then hold the computer's lock forever (a test that drove
        # the browser without the lock did exactly that on a Mac). Only lock holders read it.
        os.set_blocking(read_fd, False)
        self._buffer = b""
        self._timeout = 30.0
        self._write_lock = threading.Lock()

    def settimeout(self, timeout: float) -> None:
        self._timeout = timeout

    def send(self, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8") + b"\0"
        with self._write_lock:
            view = memoryview(data)
            while view:
                written = os.write(self.write_fd, view)
                view = view[written:]

    def recv(self) -> dict:
        deadline = time.monotonic() + self._timeout
        while b"\0" not in self._buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout("devtools pipe read timed out")
            ready = _readable([self.read_fd], remaining)
            if not ready:
                raise socket.timeout("devtools pipe read timed out")
            try:
                chunk = os.read(self.read_fd, 1 << 20)
            except BlockingIOError:
                continue
            if not chunk:
                raise BrowserError("the computer's browser closed its devtools pipe")
            self._buffer += chunk
            if len(self._buffer) > MAX_FRAME_BYTES:
                raise BrowserError("devtools message exceeded the size ceiling")
        raw, self._buffer = self._buffer.split(b"\0", 1)
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except ValueError as error:
            raise BrowserError(f"devtools sent unreadable JSON: {error}") from error

    def close(self) -> None:
        pass                                              # the Box owns the descriptors


class _PageChannel:
    """The page session's view of the pipe: every command carries the session id."""

    def __init__(self, pipe: _Pipe, session_id: str):
        self.pipe, self.session_id = pipe, session_id

    def settimeout(self, timeout: float) -> None:
        self.pipe.settimeout(timeout)

    def send(self, payload: dict) -> None:
        self.pipe.send({**payload, "sessionId": self.session_id})

    def recv(self) -> dict:
        return self.pipe.recv()

    def close(self) -> None:
        pass


@dataclass
class HeldWrite:
    """A request the browser wanted to send that changes something; it waits, unsent."""
    request_id: str
    session_id: str
    method: str
    url: str
    fields: list[tuple[str, str]] = field(default_factory=list)
    body_bytes: int = 0
    held_at: float = 0.0
    payment: bool = False           # carries a payment card number: the review says so
    site: bool = False              # careful mode: a page on a site this Pip hasn't visited (pip_careful)
    card_missing: bool = False      # a payment form sent with its card number empty (see card_missing)
    owner: str = PERSON             # whose tab sent it: a Pip's id (its lane in DGC Browser), or the person

    def summary(self) -> dict:
        parts = urlsplit(self.url)
        value = {"method": self.method, "host": parts.hostname or "", "path": (parts.path or "/")[:300],
                 "fields": [{"name": name[:80], "value": value[:200]} for name, value in self.fields[:MAX_SUMMARY_FIELDS]],
                 "more_fields": max(0, len(self.fields) - MAX_SUMMARY_FIELDS), "body_bytes": self.body_bytes}
        if not self.site:
            from .pip_action_grants import route_of
            value["route"] = route_of(value["path"], parts.query, self.fields)[:400]   # what an Always allow pins
        if self.payment:
            value["payment"] = True
        if self.site:
            from .pip_careful import shown_host, site_of
            value.update(kind="site", site=site_of(parts.hostname or ""), shown=shown_host(parts.hostname or ""))
        return value


def _luhn(digits: str) -> bool:
    total, double = 0, False
    for ch in reversed(digits):
        n = int(ch) * (2 if double else 1)
        total += n - 9 if n > 9 else n
        double = not double
    return total % 10 == 0


def _fields(post_data: str, content_type: str) -> list[tuple[str, str]]:
    """What a person reviewing the write should see: field names, values masked where secret."""
    pairs: list[tuple[str, str]] = []
    text = post_data or ""
    if "json" in content_type:
        try:
            value = json.loads(text)
        except ValueError:
            value = None
        if isinstance(value, dict):
            pairs = [(str(k), v if isinstance(v, str) else json.dumps(v)[:200]) for k, v in value.items()]
    elif "x-www-form-urlencoded" in content_type or (text and "=" in text and "\n" not in text[:2000]):
        pairs = parse_qsl(text, keep_blank_values=True)
    return [(name, "•••" if SECRET_FIELD.search(name) else value) for name, value in pairs]


# A form's card-number field: card_number, cardnumber, cc-number, ccnum, card[number], card_no, pan.
CARD_NUMBER_FIELD = re.compile(r"card[\W_]*(?:no\b|num)|cc[\W_]*num|^pan$|\[number\]", re.I)


def card_missing(post_data: str, content_type: str) -> bool:
    """A payment form sent with its card-number field empty: pressing Pay before anyone typed the card. A Pip that did
    it made a hold the user could only reject (three-asks test, 2026-10-20)."""
    text = post_data or ""
    if "json" in content_type:
        try:
            value = json.loads(text)
        except ValueError:
            return False
        pairs = [(str(k), v if isinstance(v, str) else "x") for k, v in value.items()] if isinstance(value, dict) else []
    elif "x-www-form-urlencoded" in content_type or (text and "=" in text and "\n" not in text[:2000]):
        pairs = parse_qsl(text, keep_blank_values=True)
    else:
        return False
    fields = [(name, value) for name, value in pairs if CARD_NUMBER_FIELD.search(name)]
    return bool(fields) and all(not str(value).strip() for _, value in fields) and not carries_card_number(text)


def carries_card_number(post_data: str, *, loose: bool = False) -> bool:
    # A Luhn-valid number alone is not evidence of a payment: analytics and session IDs can
    # pass Luhn too. Look for it in a card field (including nested JSON), or in a form's
    # `number` field. This also keeps unrelated telemetry from being
    # labelled "Pay" and hiding Always allow for a Pip's routine browser requests.
    from urllib.parse import unquote_plus
    text = post_data or ""
    def valid(value) -> bool:
        if not isinstance(value, str):
            return False
        for run in re.findall(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)", unquote_plus(value)):
            digits = re.sub(r"\D", "", run)
            if 13 <= len(digits) <= 19 and _luhn(digits):
                return True
        return False

    def card_field(name: str) -> bool:
        flat = re.sub(r"[^a-z0-9]", "", name.lower())
        if CARD_NUMBER_FIELD.search(name) or ("card" in flat and "number" in flat):
            return True
        if flat in ("number", "pan", "card", "creditcard", "debitcard", "paymentcard", "cc"):
            return True
        return False

    def structured(value) -> bool:
        if isinstance(value, dict):
            return any((card_field(str(key)) and valid(item))
                       or structured(item) for key, item in value.items())
        if isinstance(value, list):
            return any(structured(item) for item in value)
        return False

    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        parsed = None
    if isinstance(parsed, (dict, list)):
        return structured(parsed) or (loose and valid(text))
    if "=" in text and "\n" not in text[:2000]:
        pairs = parse_qsl(text, keep_blank_values=True)
        return any(card_field(name) and valid(value) for name, value in pairs) or (loose and valid(text))
    return loose and valid(text)


@dataclass
class _Tab:
    """One tab's own gate state: whose it is, its last action, a sign-in's one pass and its open dialog."""
    owner: str = PERSON
    acted_at: float = 0.0           # its last click, typing, key or choice (see acting())
    login_pass: object = None       # a saved login's one submit (pip_login_fill.LoginPass), while DGC signs in on it
    dialog: dict | None = None      # its open confirm or prompt: {type, message, default, session, url}
    dialog_seq: int = 0             # when it opened (the newest is told first)


@dataclass
class Lane:
    """One owner's settings in a browser: a Pip's (its lane in DGC Browser, or its own computer) or the person's."""
    owner: str = PERSON
    site_gate: object = None        # careful mode during its run (pip_careful): url -> whether its site may load
    hold_dialogs: bool = False      # during its run a confirm or prompt waits for its answer (dialog)
    grants: object = None           # DGC Browser: the sites its lane may use (dgc_browser.Grants); None, no confinement
    refused: list = field(default_factory=list)    # why its lane was refused a page or a write, newest last
    # The same refusals, for its run to act on (DGC Browser's tool): (counter, host shown, a write?, address, why), newest
    # last.
    refusals: list = field(default_factory=list)


class BoxedBrowser(BrowserSession):
    """A BrowserSession in a box that holds writes associated with Pip or user actions."""

    def __init__(self, home: Path, egress_socket: Path, *, chrome: Path | None, log_path: Path,
                 viewport: tuple[int, int] = DEFAULT_VIEWPORT, on_write=None, shared: bool = False):
        super().__init__(chrome, allow_unsandboxed=True, viewport=viewport)
        # Who each tab is (owner_of): a Pip's computer is one owner's, every tab gated. DGC Browser (shared) is the
        # person's, whose own tabs DGC never gates, plus a lane per Pip (open_lane), gated and confined on that tab.
        self.shared = bool(shared)
        self.default_owner = PERSON
        self._tabs: dict[str, _Tab] = {}          # targetId (a tab) -> its gate state
        self._lanes: dict[str, Lane] = {}         # owner -> its settings
        self._loose = _Tab()                      # what is set before any tab exists, and for a request with no tab
        self._opened: set[str] = set()            # tabs DGC opened itself: only those become a Pip's lane
        self.lane_sent = None                     # DGC Browser: what each lane sent (dgc_browser.LaneSent)
        self._lane_requests: dict[tuple, tuple] = {}   # (session, requestId) -> (owner, host, bytes up)
        self._dialog_seq = 0
        self.home = Path(home)
        self.display_dir: Path | None = None      # set by the Host when the computer has a desktop
        self.files_dir: Path | None = None        # set by the Host of a Pip's second or later computer: shared Files
        self.egress_socket = Path(egress_socket)
        self.log_path = Path(log_path)
        self.on_write = on_write            # called with a HeldWrite after it is held
        # Starts the box process. bwrap --die-with-parent follows the THREAD that started it, so
        # the owner passes a launcher that runs on a thread living as long as the computer.
        self.launch = lambda start: start()
        self.held: dict[str, HeldWrite] = {}
        self._box: Box | None = None
        self._pipe: _Pipe | None = None
        self._attached: dict[str, str] = {}      # targetId -> its first (gated) session
        self._pages: set[str] = set()             # the targets that are tabs (their main frame's id)
        self._kinds: dict[str, str] = {}          # targetId -> page, iframe, worker...
        self._parents: dict[str, str] = {}        # targetId -> the session it was attached from ("" the browser)
        self._drag_data = None                    # an HTML drag Chrome caught during drag() (Input.dragIntercepted)
        self._chooser = None                      # a file chooser the page opened while DGC answers it (set_files)
        # Careful mode (pip_careful), during a run: url -> True when its site may load (site_gate, per owner). A page on
        # any other site waits, like a submit, until the user allows the site. The last click, typing, key or choice
        # (acted_at, see acting()) and a saved login's one submit while DGC signs the Pip in (login_pass, let through
        # once) are the tab's own: the properties below read and set the tab in front's.
        self.login_sent: list[str] = []
        # What a step changed and what the page reported (pip_browser_steps): every note carries a number from one
        # counter, so a step asks for what came after the number it started at (``since``).
        self.seq = 0
        self.notes: list[dict] = []                # failed requests, console and uncaught errors, alerts, opened tabs
        self.downloads: dict[str, dict] = {}       # guid -> {name, state, received, total, seq}
        self._requests: dict[tuple, tuple] = {}    # (session, requestId) -> (method, url, type)
        self._inflight: dict[tuple, tuple] = {}    # (session, requestId) -> (type, when) until it finishes or fails
        # During a run (Host.begin): a confirm or prompt waits for the Pip's answer (dialog, the tab's own) instead of
        # being dismissed (hold_dialogs, per owner), and a file picker the page opens waits for upload. With no run,
        # both are answered at once, as before.
        self.chooser: dict | None = None           # a file picker the page opened: {backendNodeId, mode, session}
        self._intercepting = False
        self._choosing = False                     # set_files is answering a picker itself
        self._tab_names: dict[str, str] = {}       # targetId -> t1, t2..., never reused while the browser runs
        self._next_tab = 1
        self._openers: dict[str, str] = {}         # targetId -> the tab that opened it
        self._orphaned = ""                        # the tab in front, when it closed by itself

    # -- whose each tab is, and its own state ------------------------------------------------

    def _tab_of(self, target: str | None) -> str | None:
        """The tab a target belongs to: itself for a tab, the tab whose page holds it for a frame from another site or
        its worker; None for one with no tab (a service worker) or one not known."""
        for _ in range(8):
            if not target:
                return None
            if target in self._pages:
                return target
            parent = self._parents.get(target, "")
            target = self._session_target(parent) if parent else None
        return None

    def owner_of(self, target: str | None) -> str:
        """Whose a tab (or a frame or worker in it) is: a Pip's id for its lane, or the person ("person"). A tab a page
        opens is its opener's; a target with no tab is the browser's own owner's."""
        tab = self._tab_of(target)
        return self._tabs[tab].owner if tab in self._tabs else self.default_owner

    def lane(self, owner: str) -> Lane:
        """One owner's settings (made on first use)."""
        if owner not in self._lanes:
            self._lanes[owner] = Lane(owner=owner)
        return self._lanes[owner]

    def _front_tab(self) -> _Tab:
        target = self.page_target()
        return self._tabs.get(target, self._loose) if target else self._loose

    def _front_owner(self) -> str:
        target = self.page_target()
        return self._tabs[target].owner if target in self._tabs else self.default_owner

    # What a step reads and sets is the tab in front's (the one DGC drives), and its owner's.
    @property
    def acted_at(self) -> float:
        return self._front_tab().acted_at

    @acted_at.setter
    def acted_at(self, value: float) -> None:
        self._front_tab().acted_at = float(value)

    @property
    def login_pass(self):
        return self._front_tab().login_pass

    @login_pass.setter
    def login_pass(self, value) -> None:
        self._front_tab().login_pass = value

    @property
    def site_gate(self):
        lane = self._lanes.get(self._front_owner())
        return lane.site_gate if lane is not None else None

    @site_gate.setter
    def site_gate(self, value) -> None:
        self.lane(self._front_owner()).site_gate = value

    @property
    def hold_dialogs(self) -> bool:
        lane = self._lanes.get(self._front_owner())
        return lane.hold_dialogs if lane is not None else False

    @hold_dialogs.setter
    def hold_dialogs(self, value: bool) -> None:
        self.lane(self._front_owner()).hold_dialogs = bool(value)

    @property
    def dialog(self) -> dict | None:
        """The open confirm or prompt the tab in front has, or else the newest one on another tab of the same owner."""
        front = self._front_tab()
        if front.dialog is not None:
            return front.dialog
        held = [t for t in self._tabs.values() if t.owner == front.owner and t.dialog is not None]
        return max(held, key=lambda t: t.dialog_seq).dialog if held else None

    @dialog.setter
    def dialog(self, value: dict | None) -> None:
        if value is None:
            owner = self._front_tab().owner
            for tab in (self._loose, *self._tabs.values()):
                if tab.owner == owner:
                    tab.dialog = None
        else:
            self._tab_state(value.get("session")).dialog = value

    def _tab_state(self, session) -> _Tab:
        """The state of the tab a session belongs to; the browser's loose state for one with no tab."""
        tab = self._tab_of(self._session_target(session)) if session else None
        return self._tabs.get(tab, self._loose) if tab else self._loose

    # -- DGC Browser: a lane per Pip ---------------------------------------------------------

    def open_lane(self, pip_id: str, url: str, grants=None) -> str:
        """A new tab for a Pip (its lane), at ``url``, gated and confined to ``grants`` (dgc_browser.Grants) from its
        first request, and driven by DGC without bringing it to the front: the person's view stays theirs. Returns its
        target id."""
        self.start()
        try:
            made = str(self._browser_call("Target.createTarget", {"url": "about:blank", "background": True}).get("targetId", ""))
        except BrowserError:
            made = str(self._browser_call("Target.createTarget", {"url": "about:blank"}).get("targetId", ""))
        self._wait_attached(made)
        self._opened.add(made)
        self._make_lane(made, pip_id, grants)
        self.switch_tab(made, settle=2.0, activate=False)
        self.navigate(url)
        return made

    def _wait_attached(self, made: str) -> None:
        deadline = time.monotonic() + 10
        while made not in self._attached and time.monotonic() < deadline:
            self._pipe.settimeout(max(0.05, deadline - time.monotonic()))
            try:
                self._observe(self._pipe.recv())
            except socket.timeout:
                break
        if made not in self._attached:
            raise BrowserError("the new tab did not open")

    def _make_lane(self, target: str, pip_id: str, grants=None) -> None:
        """Make a blank tab DGC just opened a Pip's lane: its owner, its settings, and (in DGC Browser) its gate on that
        tab alone, before it loads anything. A tab the person uses, or another Pip's, never becomes one."""
        if not isinstance(pip_id, str) or not pip_id or pip_id == PERSON:
            raise BrowserError("a lane is a Pip's")
        tab = self._tabs.get(target)
        if tab is None or target not in self._pages:
            raise BrowserError("that tab has closed; tabs lists the open ones")
        if tab.owner != pip_id and (tab.owner != PERSON or target not in self._opened):
            raise BrowserError("only a tab DGC opened for this Pip becomes its lane")
        first = tab.owner != pip_id
        tab.owner = pip_id
        lane = self.lane(pip_id)
        if grants is not None:
            lane.grants = grants
        session = self._attached.get(target)
        if first and self.shared and session:
            self._guard(session)
            self._guard_lane(session)

    def _guard_lane(self, session: str) -> None:
        """A Pip's lane in DGC Browser, on its own tab (and each frame and worker in it): what the gate can't see is
        off (a WebSocket, WebTransport or WebRTC connection carries whatever the page puts in it, and DGC Browser has
        the computer's own network), no service worker answers for it around the gate, and third-party cookies are off
        there whatever the profile says (decision 2)."""
        from .pip_borrow import _OFF_JS
        self._fire("Page.addScriptToEvaluateOnNewDocument", {"source": _OFF_JS, "runImmediately": True}, session)
        self._fire("Runtime.evaluate", {"expression": _OFF_JS}, session)      # a worker, which has no Page
        self._fire("Network.setBypassServiceWorker", {"bypass": True}, session)
        self._fire("Network.setCookieControls", {"enableThirdPartyCookieRestriction": True,
                                                 "disableThirdPartyCookieMetadata": True,
                                                 "disableThirdPartyCookieHeuristics": True}, session)

    def _confine(self, lane: Lane, owner: str, tab, params: dict, session: str, url: str, verb: str, kind: str) -> bool:
        """A Pip's lane may open pages only on its sites and their exact sign-in hosts, and never send a write anywhere
        else: a submit (a form, in any frame), or what the page sends right after the Pip acted. A read from another
        site (a picture, a script, a frame) and the page's own background traffic load. True when refused."""
        host = (urlsplit(url).hostname or "").lower()
        if lane.grants.admits(host):
            return False
        top = kind == "Document" and str(params.get("frameId", "")) in self._pages
        write = verb not in READ_METHODS
        if not ((top and not write) or (write and (kind == "Document" or self._acting_for(tab)))):
            return False
        shown = host or url.split(":", 1)[0][:20]
        reason = (f"DGC didn't open {shown} for this Pip: in DGC Browser it uses only the sites you allowed it "
                  f"({lane.grants.words()})." if not write else
                  f"DGC didn't send this to {shown}: in DGC Browser this Pip sends only to the sites you allowed it "
                  f"({lane.grants.words()}).")
        lane.refused.append(reason)
        del lane.refused[:-20]
        self.seq += 1
        lane.refusals.append((self.seq, shown, write, url[:2000], reason))
        del lane.refusals[:-20]
        self._note("refused", session, url=url[:300], reason=reason)
        if self.lane_sent is not None:
            self.lane_sent.refused(owner, shown)
        self._fire("Fetch.failRequest", {"requestId": str(params.get("requestId", "")), "errorReason": "BlockedByClient"},
                   session)
        return True

    def _lane_traffic(self, method: str, params: dict, session: str) -> None:
        """What a Pip's lane sent, per site, from its own tab's Network events (decision 8); a request counts once it
        finished. Never the person's tabs."""
        key = (session, str(params.get("requestId", "")))
        if method == "Network.requestWillBeSent":
            owner = self.owner_of(self._session_target(session))
            request = params.get("request") or {}
            host = (urlsplit(str(request.get("url", ""))).hostname or "").lower()
            if owner == PERSON or not host:
                return
            post = request.get("postData")
            up = (len(str(post).encode("utf-8")) if post else
                  sum(len(str(e.get("bytes", ""))) * 3 // 4 for e in request.get("postDataEntries") or [] if isinstance(e, dict)))
            self._lane_requests[key] = (owner, host, up)
            while len(self._lane_requests) > 400:
                self._lane_requests.pop(next(iter(self._lane_requests)))
        elif method == "Network.loadingFinished":
            found = self._lane_requests.pop(key, None)
            if found is not None:
                self.lane_sent.add(found[0], found[1], up=found[2], down=int(params.get("encodedDataLength") or 0))
        else:
            self._lane_requests.pop(key, None)

    # -- lifecycle -------------------------------------------------------------------------

    def start(self) -> None:
        if self._ws is not None:
            return
        if self.binary is None:
            # The computer was made while DGC was still fetching Chrome (pip_screen_setup): look
            # again now instead of keeping the answer from then.
            self.binary = find_chrome()
            if self.binary is None:
                raise BoxError(capability().get("reason") or "No browser is available for this computer yet.")
        if sys.platform == "darwin":
            from .pip_container import ContainerBox     # Chrome in the computer's VM, the same pipe
            self._box = ContainerBox(self.home, self.egress_socket, self.viewport, on_screen=self.display_dir is not None)
        else:
            self._box = Box(self.home, self.egress_socket, self.binary, self.viewport, display_dir=self.display_dir,
                            files_dir=self.files_dir, window_size=getattr(self, "window_size", None))
        self.launch(lambda: self._box.start(self.log_path))
        self._pipe = _Pipe(self._box.read_fd, self._box.write_fd)
        try:
            self._browser_call("Browser.getVersion", timeout=25)
            # Every page -- this one and any popup a site opens -- is attached paused, gated, and
            # only then allowed to run. Set before the first page exists, so none is missed.
            self._browser_call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True})
            target = self._browser_call("Target.createTarget", {"url": HOME_PAGE if self.display_dir is not None else "about:blank"})["targetId"]
            deadline = time.monotonic() + 10
            while target not in self._attached and time.monotonic() < deadline:
                self._observe(self._pipe.recv())
            session = self._attached.get(target)
            if not session:
                raise BrowserError("the page never attached")
        except (BrowserError, socket.timeout, OSError) as error:
            self._cleanup()
            raise BoxError(f"The Pip's computer did not start: {error}") from error
        self._ws = _PageChannel(self._pipe, session)
        for domain in ("Page", "Runtime", "Log", "Network"):
            self.command(f"{domain}.enable")
        # DGC's page is the one the Pip and the user share, so the browser starts with that tab alone: on a desktop a
        # profile that kept its sign-ins also remembers its last tabs, and headless Chrome opens its own blank one.
        try:
            for info in self._browser_call("Target.getTargets").get("targetInfos", []):
                if info.get("type") == "page" and info.get("targetId") != target:
                    self._browser_call("Target.closeTarget", {"targetId": info["targetId"]})
        except (BrowserError, socket.timeout, OSError):
            pass
        self._tab_name(target)
        # Downloads land in the computer's Files, which the Files app and the Terminal see; their events say when.
        try:
            self._browser_call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": "/home/pip/Files/Downloads",
                                                               "eventsEnabled": True})
        except (BrowserError, socket.timeout, OSError):
            pass
        if self._intercepting:
            self._intercepting = False
            self.watch_choosers(True)

    def alive(self) -> bool:
        """Started, and its process still running (a window the user closed may have ended it)."""
        return (self._ws is not None and self._box is not None and self._box.proc is not None
                and self._box.proc.poll() is None)

    def _browser_call(self, method: str, params: dict | None = None, *, timeout: float = 20) -> dict:
        self._next_id += 1
        want = self._next_id
        self._pipe.settimeout(timeout)
        self._pipe.send({"id": want, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = self._pipe.recv()
            if message.get("id") == want:
                if "error" in message:
                    raise BrowserError(f"{method}: {message['error'].get('message', 'devtools error')}")
                return message.get("result", {}) or {}
            self._observe(message)
        raise socket.timeout(f"{method} timed out")

    def _fire(self, method: str, params: dict | None = None, session: str | None = None) -> None:
        """Send without waiting; the reply is observed and ignored."""
        self._next_id += 1
        message = {"id": self._next_id, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        self._pipe.send(message)

    def _guard(self, session: str) -> None:
        """Gate one target: intercept every request, block WebSockets."""
        # Every request, by URL alone: patterns by resource type missed form POSTs (Document) in Chrome 155.
        self._fire("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]}, session)
        self._fire("Network.enable", {}, session)
        self._fire("Network.setBlockedURLs", {"urls": ["ws://*", "wss://*"]}, session)
        # The box's only way out is DGC's proxy, so Chrome sees no network of its own and tells pages it
        # is offline (navigator.onLine false) while it loads them: the box-only signal that made Google
        # ask the Pip "are you a robot" when a plain Chrome on the same machine got results. Pages see
        # the connection they really have. (Reported state only; replies to unsupported targets ignored.)
        self._fire("Network.overrideNetworkState", ONLINE, session)

    def _cleanup(self) -> None:
        self._ws = None
        self.chooser = None                        # it went with the pages, as each tab's dialog does
        if self.lane_sent is not None:
            self.lane_sent.flush()
        self._tabs.clear()
        self._opened.clear()
        self._lane_requests.clear()
        self._loose.dialog = None
        self._tab_names, self._next_tab = {}, 1   # a restarted browser's first tab is t1 again
        self._attached.clear()
        self._pages.clear()
        self._kinds.clear()
        self._parents.clear()
        self._openers.clear()
        self._orphaned = ""
        if self._box is not None:
            self._box.stop()
            self._box = None
        self._pipe = None
        self._proc = None
        self._profile = ""           # the profile lives in the Pip's home; never removed here

    # -- the write gate --------------------------------------------------------------------

    def _observe(self, message: dict) -> None:
        method = message.get("method", "")
        params = message.get("params", {}) or {}
        if method == "Target.attachedToTarget":
            child = params.get("sessionId", "")
            info = params.get("targetInfo", {}) or {}
            if child:
                self._attached.setdefault(str(info.get("targetId", "")), child)
                self._kinds.setdefault(str(info.get("targetId", "")), str(info.get("type", "")))
                self._parents.setdefault(str(info.get("targetId", "")), str(message.get("sessionId", "")))
                if info.get("type") == "page":
                    target = str(info.get("targetId", ""))
                    self._pages.add(target)
                    owner = self.default_owner
                    if info.get("openerId"):
                        # A link with target=_blank or a popup: the step that caused it moves the Pip there (opened_since).
                        self._openers[target] = str(info["openerId"])
                        self._note("opened", "", target=target, opener=str(info["openerId"]))
                        owner = self.owner_of(str(info["openerId"]))      # what a lane opens is its Pip's
                    self._tabs.setdefault(target, _Tab(owner=owner))
                owner = self.owner_of(str(info.get("targetId", "")))
                if not (self.shared and owner == PERSON):
                    # DGC Browser never gates the person's own tabs; everything else is gated before it runs.
                    self._guard(child)
                    if self.shared:
                        self._guard_lane(child)
                self._fire("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, child)
                self._fire("Runtime.runIfWaitingForDebugger", {}, child)
        elif method == "Target.detachedFromTarget":
            gone = str(params.get("targetId") or self._session_target(params.get("sessionId")) or "")
            if gone and self._attached.get(gone) == params.get("sessionId"):
                for table in (self._attached, self._kinds, self._parents):
                    table.pop(gone, None)
                self._pages.discard(gone)
                self._tabs.pop(gone, None)              # its dialog and pass went with it
                self._opened.discard(gone)
                if self._ws is not None and params.get("sessionId") == getattr(self._ws, "session_id", None):
                    self._orphaned = gone       # the tab in front closed itself: recover_tab moves on
            for tab in (self._loose, *self._tabs.values()):
                if tab.dialog is not None and tab.dialog.get("session") == params.get("sessionId"):
                    tab.dialog = None
        elif method == "Fetch.requestPaused":
            self._gate(params, message.get("sessionId", ""))
        elif method == "Input.dragIntercepted":
            self._drag_data = params.get("data")
        elif method == "Page.fileChooserOpened" and isinstance(params.get("backendNodeId"), int):
            self._chooser = params
            if self._intercepting and not self._choosing:
                self.chooser = {**params, "session": str(message.get("sessionId", ""))}
                self._note("chooser", str(message.get("sessionId", "")))
        elif method == "Page.frameNavigated" and not (params.get("frame") or {}).get("parentId"):
            state = self._tab_state(str(message.get("sessionId", "")))
            state.acted_at = 0.0         # a new page in that tab: its own requests are not the last action's effect
            if self.lane_sent is not None and state.owner != PERSON:
                self.lane_sent.flush(state.owner)
            if self.chooser is not None and self.chooser.get("session") == message.get("sessionId"):
                self.chooser = None
        elif method == "Page.javascriptDialogOpening":
            self._dialog_opened(params, str(message.get("sessionId", "")))
            return                       # answered here (or held for the Pip), never by the plain session's rule
        elif method == "Page.javascriptDialogClosed":
            state = self._tab_state(str(message.get("sessionId", "")))
            if state.dialog is not None and state.dialog.get("session") == message.get("sessionId"):
                state.dialog = None      # the user answered it on the computer's screen
            return
        elif method in ("Browser.downloadWillBegin", "Browser.downloadProgress"):
            self._download(method, params)
        elif method in ("Network.requestWillBeSent", "Network.responseReceived", "Network.loadingFailed",
                        "Network.loadingFinished", "Log.entryAdded", "Runtime.consoleAPICalled", "Runtime.exceptionThrown"):
            self._health(method, params, str(message.get("sessionId", "")))
            if self.lane_sent is not None and method in ("Network.requestWillBeSent", "Network.loadingFinished",
                                                         "Network.loadingFailed"):
                self._lane_traffic(method, params, str(message.get("sessionId", "")))
        super()._observe(message)

    # -- what a step changed, what the page reported --------------------------------------------

    def _note(self, kind: str, session: str, **fields) -> None:
        self.seq += 1
        self.notes.append({"seq": self.seq, "kind": kind, "session": session, **fields})
        del self.notes[:-200]

    def since(self, mark: int, *, kinds=None, sessions=None) -> list[dict]:
        """The notes after ``mark`` (a step's starting ``seq``), of these kinds, from these tabs' sessions."""
        return [n for n in self.notes if n["seq"] > mark and (kinds is None or n["kind"] in kinds)
                and (sessions is None or n["session"] in sessions or not n["session"])]

    def downloads_since(self, mark: int) -> list[dict]:
        return [d for d in self.downloads.values() if d["seq"] > mark]

    _BENIGN_FAILURES = ("net::ERR_ABORTED", "net::ERR_BLOCKED_BY_CLIENT")    # a page left, a download, DGC's own gate

    def busy(self, session: str | None = None) -> int:
        """How many of the tab's own page loads and API calls are still waiting for an answer (not a long-lived
        EventSource, nor one older than a minute)."""
        session = getattr(self._ws, "session_id", None) if session is None else session
        now = time.monotonic()
        return sum(1 for (where, _), (kind, since) in list(self._inflight.items())
                   if where == session and kind in ("Document", "XHR", "Fetch") and now - since < 60)

    def _health(self, method: str, params: dict, session: str) -> None:
        key = (session, str(params.get("requestId", "")))
        if method in ("Network.loadingFinished", "Network.loadingFailed"):
            self._inflight.pop(key, None)
        if method == "Network.requestWillBeSent":
            request = params.get("request") or {}
            self._requests[key] = (str(request.get("method", "GET"))[:10], str(request.get("url", ""))[:2000],
                                   str(params.get("type", "")))
            self._inflight[key] = (str(params.get("type", "")), time.monotonic())
            for table in (self._requests, self._inflight):
                while len(table) > 400:
                    table.pop(next(iter(table)))
        elif method == "Network.responseReceived":
            response = params.get("response") or {}
            status = response.get("status")
            if isinstance(status, (int, float)) and status >= 400:
                verb, _, _ = self._requests.get((session, str(params.get("requestId", ""))), ("GET", "", ""))
                self._note("request", session, method=verb, url=str(response.get("url", ""))[:2000],
                           type=str(params.get("type", "")), status=int(status))
        elif method == "Network.loadingFailed":
            error = str(params.get("errorText", ""))
            if params.get("canceled") or error in self._BENIGN_FAILURES or params.get("blockedReason"):
                return
            verb, url, kind = self._requests.get((session, str(params.get("requestId", ""))), ("GET", "", ""))
            self._note("request", session, method=verb, url=url, type=str(params.get("type", "") or kind),
                       status=f"failed ({error[:60]})")
        elif method == "Log.entryAdded":
            entry = params.get("entry") or {}
            text = str(entry.get("text", ""))
            # Chrome's own "Failed to load resource" line repeats a failed request, which is reported as one.
            if entry.get("level") == "error" and not text.startswith("Failed to load resource"):
                self._note("console", session, text=text[:300])
        elif method == "Runtime.consoleAPICalled":
            if params.get("type") in ("error", "assert"):
                said = " ".join(str(a.get("value", a.get("description", ""))) for a in (params.get("args") or []))
                self._note("console", session, text=said[:300])
        elif method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails") or {}
            said = (details.get("exception") or {}).get("description") or details.get("text") or ""
            self._note("error", session, text=str(said).split("\n", 1)[0][:300])

    def _download(self, method: str, params: dict) -> None:
        guid = str(params.get("guid", ""))
        if method == "Browser.downloadWillBegin":
            name = Path(str(params.get("suggestedFilename") or "download")).name or "download"
            self.seq += 1
            self.downloads[guid] = {"name": name[:200], "state": "inProgress", "received": 0, "total": 0, "seq": self.seq}
            while len(self.downloads) > 20:
                self.downloads.pop(next(iter(self.downloads)))
            return
        found = self.downloads.get(guid)
        if found is None:
            return
        found["received"], found["total"] = int(params.get("receivedBytes") or 0), int(params.get("totalBytes") or 0)
        state = str(params.get("state") or "")
        if state in ("completed", "canceled") and found["state"] != state:
            found["state"] = state
            if state == "completed" and params.get("filePath"):
                found["name"] = Path(str(params["filePath"])).name[:200] or found["name"]
            self.seq += 1
            found["seq"] = self.seq

    # -- a page's dialogs ------------------------------------------------------------------------

    def _dialog_opened(self, params: dict, session: str) -> None:
        kind = str(params.get("type", "alert"))
        state = self._tab_state(session)
        lane = self._lanes.get(state.owner)
        opened = {"type": kind, "message": str(params.get("message", ""))[:2000],
                  "default": str(params.get("defaultPrompt", ""))[:500], "session": session,
                  "url": str(params.get("url", ""))[:500]}
        if self.shared and state.owner == PERSON:
            # The person's own tab in DGC Browser: they answer it in its window; DGC only knows it is open.
            state.dialog = opened
            return
        if lane is not None and lane.hold_dialogs and kind in ("confirm", "prompt"):
            # Left open, on its tab: the Pip whose run holds dialogs reads it in the step's answer and answers it with
            # its dialog step. What its OK then makes the page send is held like any submit.
            self._dialog_seq += 1
            state.dialog, state.dialog_seq = opened, self._dialog_seq
            self._note("dialog", session)
            return
        # An alert, leaving the page (beforeunload), or no run: answered at once, on the tab it came from.
        self._fire("Page.handleJavaScriptDialog", {"accept": kind == "beforeunload"}, session or None)
        if kind == "alert" and lane is not None and lane.hold_dialogs:
            self._note("alert", session, text=str(params.get("message", ""))[:300])

    def _session_call(self, session: str, method: str, params: dict | None = None, *, timeout: float = 10) -> dict:
        """One command to a tab by its session (a dialog on a tab not in front); its reply comes back by id."""
        self._next_id += 1
        want = self._next_id
        self._pipe.send({"id": want, "method": method, "params": params or {}, "sessionId": session})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._pipe.settimeout(max(0.05, deadline - time.monotonic()))
            message = self._pipe.recv()
            if message.get("id") == want:
                if "error" in message:
                    raise BrowserError(f"{method}: {message['error'].get('message', 'devtools error')}")
                return message.get("result", {}) or {}
            self._observe(message)
        raise socket.timeout(f"{method} timed out")

    def answer_dialog(self, accept: bool, text: str | None = None) -> dict:
        """Answer the page's open confirm or prompt: OK (with a prompt's answer) or Cancel. Like a click, it starts
        the window in which what the page sends next is the Pip's, so a submit it leads to is held."""
        dialog = self.dialog
        if dialog is None:
            raise BrowserError("No dialog is open. status says whether one is.")
        params = {"accept": bool(accept)}
        if accept and dialog["type"] == "prompt" and text is not None:
            params["promptText"] = str(text)[:2000]
        state = self._tab_state(dialog["session"])
        state.acted_at = time.monotonic()
        self._session_call(dialog["session"], "Page.handleJavaScriptDialog", params)
        if state.dialog is dialog:
            state.dialog = None
        state.acted_at = time.monotonic()
        return dialog

    def dismiss_dialog(self) -> None:
        """A run that ended with a dialog open: Cancel each one its tabs hold, so no page is left stuck for the user.

        A busy machine can make the browser miss the Cancel's 10 s wait. Forgetting the dialog then left the page
        blocked while DGC believed it free, and the next command to that page waited 30 s for nothing (seen 26 and
        30 Nov). So a missed wait gets one more Cancel with a longer wait (when the first one landed late, the browser
        answers that no dialog is showing: the page is free), and a dialog the browser still doesn't answer for stays
        known, so a command to that page refuses at once instead of hanging."""
        for _ in range(len(self._tabs) + 1):
            dialog = self.dialog
            if dialog is None:
                return
            try:
                self.answer_dialog(False)
            except socket.timeout:             # before OSError: a timeout is one (TimeoutError)
                if not self._cancel_again(dialog):
                    return
            except (BrowserError, OSError):     # no dialog showing any more, its tab gone, or the browser gone
                self._tab_state(dialog.get("session")).dialog = None

    def _cancel_again(self, dialog: dict) -> bool:
        """dismiss_dialog's second Cancel, waiting longer. True when the page is free (answered now, or earlier)."""
        state = self._tab_state(dialog.get("session"))
        try:
            self._session_call(dialog["session"], "Page.handleJavaScriptDialog", {"accept": False}, timeout=30)
        except socket.timeout:
            return False
        except (BrowserError, OSError):     # "No dialog is showing" (the first Cancel landed late) or the tab is gone
            pass
        if state.dialog is dialog:
            state.dialog = None
        return True

    def _blocked_by_dialog(self, method: str) -> bool:
        """A tab with an open dialog answers nothing that runs in its page (a script, a screenshot, input) until it
        is answered; the browser, its targets and the dialog itself still answer."""
        dialog = self._front_tab().dialog
        return (dialog is not None and dialog.get("session") == getattr(self._ws, "session_id", None)
                and not method.startswith(("Page.handleJavaScriptDialog", "Page.getNavigationHistory", "Target.", "Browser.")))

    def command(self, method: str, params: dict | None = None, *, timeout: float = 30.0) -> dict:
        """BrowserSession.command, for a page that may open a dialog: a command the dialog would block refuses at
        once, and one that was running when it opened (the click that opened it) stops waiting for its reply."""
        if self._blocked_by_dialog(method):
            raise BrowserError(DIALOG_OPEN)
        if self._ws is None:
            raise BrowserError("the browser session is not running")
        self._next_id += 1
        message_id = self._next_id
        self._ws.settimeout(timeout)
        self._ws.send({"id": message_id, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout
        while True:
            if time.monotonic() > deadline:
                raise BrowserError(f"{method} timed out after {timeout:.0f}s")
            message = self._ws.recv()
            if message.get("id") == message_id:
                if "error" in message:
                    raise BrowserError(f"{method}: {message['error'].get('message', 'unknown devtools error')}")
                return message.get("result", {}) or {}
            self._observe(message)
            if self._blocked_by_dialog(method):
                return {}            # its reply comes once the dialog is answered, and is ignored then

    # -- tabs --------------------------------------------------------------------------------------

    def _tab_name(self, target: str) -> str:
        if target not in self._tab_names:
            self._tab_names[target] = f"t{self._next_tab}"
            self._next_tab += 1
        return self._tab_names[target]

    # Each tab's refs are its own: tab tN's start after (N - 1) * REFS_PER_TAB (t1 keeps e1, e2...), so a ref read on
    # another tab is never some element here. Measured 2026-10-21: a Pip back from a list of its tabs clicked e11 from
    # the other tab's page, and the tab in front had an e11 of its own.
    REFS_PER_TAB = 10000

    def snapshot(self) -> dict:
        self.start()
        current = self.page_target()
        offset = (int(self._tab_name(current)[1:]) - 1) * self.REFS_PER_TAB if current else 0
        offset = offset if offset + self.REFS_PER_TAB < 1_000_000 else 0      # refs stay e + at most six digits
        raw = self.evaluate_json(_SNAPSHOT_JS.replace("const ref = 'e' + counter;", f"const ref = 'e' + (counter + {offset});", 1))
        try:
            data = json.loads(raw) if isinstance(raw, str) else {}
        except ValueError as error:
            raise BrowserError(f"could not read the page snapshot: {error}") from error
        if not isinstance(data, dict):
            raise BrowserError("the page snapshot came back in an unexpected shape")
        return data

    def tab_of_ref(self, ref: str) -> str:
        """The tab whose page a ref was read on (t1, t2...), or "" when it isn't a ref."""
        found = re.fullmatch(r"e(\d{1,6})", str(ref or ""))
        return f"t{(int(found.group(1)) - 1) // self.REFS_PER_TAB + 1}" if found and int(found.group(1)) > 0 else ""

    def current_tab(self) -> str:
        current = self.page_target()
        return self._tab_name(current) if current else ""

    def tab_list(self) -> list[dict]:
        """This browser's tabs, oldest first: [{tab, target, title, url, current}]."""
        self.start()
        current = self.page_target()
        tabs = []
        for info in self._browser_call("Target.getTargets").get("targetInfos", []):
            target, url = str(info.get("targetId", "")), str(info.get("url", ""))
            if info.get("type") != "page" or target not in self._pages or url.startswith(("devtools://", "chrome://")):
                continue
            tabs.append({"tab": self._tab_name(target), "target": target, "title": str(info.get("title", ""))[:200],
                         "url": url[:500], "current": target == current})
        return sorted(tabs, key=lambda t: int(t["tab"][1:]))

    def find_tab(self, name: str) -> dict:
        wanted = str(name or "").strip().lower()
        found = next((t for t in self.tab_list() if t["tab"] == wanted), None)
        if found is None:
            raise BrowserError(f"there is no tab {name or '(none given)'}; tabs lists them (t1, t2...)")
        return found

    def opened_since(self, mark: int) -> str | None:
        """The newest tab the page in front opened after ``mark`` (a target=_blank link, a popup), if it is still open."""
        current = self.page_target()
        for note in reversed(self.since(mark, kinds=("opened",))):
            if note["opener"] == current and note["target"] in self._pages:
                return note["target"]
        return None

    def recover_tab(self) -> str:
        """After the tab in front closed by itself (a sign-in popup that finished): the tab that opened it, or the
        newest open one, is in front instead. Returns its name, or "" when nothing moved."""
        if self._ws is not None and self._pipe is not None:
            self._pump(0.05)                     # between steps nobody reads the pipe: its news is still waiting
        gone, self._orphaned = self._orphaned, ""
        if not gone or self._ws is None or getattr(self._ws, "session_id", None) in self._attached.values():
            return ""
        open_tabs = [t for t in self._pages if t in self._attached]
        if not open_tabs:
            return ""
        back = self._openers.get(gone)
        follow = back if back in open_tabs else max(open_tabs, key=lambda t: int(self._tab_name(t)[1:]))
        self.switch_tab(follow, settle=2.0, activate=self._may_activate(follow))
        return self._tab_name(follow)

    def _may_activate(self, target: str) -> bool:
        """Whether DGC may bring a tab to the front: never a Pip's lane in DGC Browser (the window is the person's)."""
        return not (self.shared and self.owner_of(target) != PERSON)

    def switch_tab(self, target: str, *, settle: float = 8.0, activate: bool = True) -> None:
        """Make a tab the one the Pip (and the user's view of the browser) uses, and wait for it to load. ``activate``
        False: DGC drives it without bringing it to the front, so a Pip's step never takes the person's view."""
        session = self._attached.get(target)
        if not session or target not in self._pages:
            raise BrowserError("that tab has closed; tabs lists the open ones")
        self._ws = _PageChannel(self._pipe, session)
        self._page = type(self._page)()
        for domain in ("Page", "Runtime", "Log"):
            self.command(f"{domain}.enable")
        if self._intercepting:
            try:
                self.command("Page.setInterceptFileChooserDialog", {"enabled": True})
            except BrowserError:
                pass
        if activate:
            try:
                self._browser_call("Target.activateTarget", {"targetId": target})
            except (BrowserError, socket.timeout):
                pass
        self._tab_name(target)
        self.settle(settle)

    def settle(self, seconds: float = 8.0) -> None:
        """Wait (at most ``seconds``) for the tab in front to leave about:blank and finish loading: a tab a link just
        opened starts blank, and its load event may have passed before DGC was listening to it."""
        deadline = time.monotonic() + seconds
        blank_until = time.monotonic() + min(3.0, seconds)
        while time.monotonic() < deadline:
            try:
                here = json.loads(self.evaluate_json("JSON.stringify([location.href, document.readyState])") or "[]")
            except (BrowserError, ValueError, TypeError):
                here = []
            if self.dialog is not None:
                return
            if len(here) == 2:
                self.current_url = str(here[0])
                if here[1] == "complete" and (here[0] != "about:blank" or time.monotonic() >= blank_until):
                    break
            self._pump(0.25)
        quiet = time.monotonic() + 1.5
        while time.monotonic() < min(quiet, deadline + 1.5):
            self._pump(0.3)
            if time.monotonic() - self._page.last_activity >= 0.6:
                break

    def open_tab(self, url: str) -> str:
        """A new tab at ``url``, made the one in front. Returns its target id. A tab a Pip's step opens from its lane
        in DGC Browser is its lane too, and stays out of the person's view."""
        self.start()
        owner = self._front_owner()
        made = str(self._browser_call("Target.createTarget", {"url": "about:blank"}).get("targetId", ""))
        self._wait_attached(made)
        lane = self.shared and owner != PERSON
        if lane:
            self._opened.add(made)
            self._make_lane(made, owner)
        self.switch_tab(made, settle=2.0, activate=not lane)
        self.navigate(url)
        return made

    def close_tab(self, target: str) -> str | None:
        """Close a tab; closing the one in front moves to the tab that opened it, or the newest other one. Returns the
        tab now in front."""
        tabs = self.tab_list()
        if len(tabs) <= 1:
            raise BrowserError("that is your only tab; open another page instead of closing it")
        current = self.page_target()
        self._browser_call("Target.closeTarget", {"targetId": target})
        deadline = time.monotonic() + 3
        while target in self._pages and time.monotonic() < deadline:
            self._pipe.settimeout(0.2)
            try:
                self._observe(self._pipe.recv())
            except socket.timeout:
                continue
        self._pages.discard(target)
        if target != current:
            return current
        left = [t["target"] for t in tabs if t["target"] != target]
        back = self._openers.get(target)
        follow = back if back in left else left[-1]
        self.switch_tab(follow, settle=2.0, activate=self._may_activate(follow))
        return follow

    # -- a run's file pickers ------------------------------------------------------------------------

    def watch_choosers(self, on: bool) -> None:
        """During a run, a file picker the page opens waits for the Pip's upload (status says it is open); with no run
        the page's own picker opens for the user, as before."""
        if on == self._intercepting:
            return
        self._intercepting = on
        if not on:
            self.chooser = None
        if self._ws is None:
            return
        try:
            # Short: a page whose form submit is held answers nothing until it is decided, and a run ending on a hold
            # waited 30 s here (measured 2026-10-21).
            self.command("Page.setInterceptFileChooserDialog", {"enabled": on}, timeout=5.0)
        except BrowserError:
            pass

    # -- hands by ref --------------------------------------------------------------------------------

    def hover_ref(self, ref: str) -> str:
        self.start()
        x, y, label = self._centre_of(ref)
        self.hover_at(x, y)
        self._pump(0.4)
        return label

    def drag_ref(self, ref: str, to: str) -> tuple[str, str]:
        """Drag one element onto another, both by ref, as drag() does by position."""
        self.start()
        x1, y1, first = self._centre_of(ref)
        raw = self.evaluate_json(
            "(() => { const el = " + self._locator(to) + "; if (!el) return JSON.stringify({ok: false});"
            " const r = el.getBoundingClientRect();"
            " return JSON.stringify({ok: r.width > 0 && r.height > 0, x: r.left + r.width / 2, y: r.top + r.height / 2,"
            "  shown: r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth,"
            "  label: (el.innerText || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim().slice(0, 80)}); })()")
        try:
            box = json.loads(raw) if isinstance(raw, str) else {}
        except ValueError:
            box = {}
        if not box.get("ok"):
            raise BrowserError(f"{to} is not on the page, or has no size. Take a fresh read: refs change whenever the page does.")
        if not box.get("shown"):
            raise BrowserError(f"{to} is off the screen while {ref} is on it; scroll so both show, then drag again")
        self.drag(x1, y1, float(box["x"]), float(box["y"]))
        self._pump(0.4)
        return first, str(box.get("label", ""))

    _CHECKED_JS = ("(() => { const el = %s; if (!el) return JSON.stringify({ok: false, missing: true});"
                   " const type = (el.type || '').toLowerCase(), native = el.tagName === 'INPUT' && (type === 'checkbox' || type === 'radio');"
                   " const aria = el.getAttribute('aria-checked') ?? el.getAttribute('aria-pressed');"
                   " const label = ((el.labels && el.labels[0] && el.labels[0].innerText) || el.getAttribute('aria-label') || el.innerText"
                   "  || el.name || '').replace(/\\s+/g, ' ').trim().slice(0, 80);"
                   " return JSON.stringify({ok: native || aria !== null, on: native ? el.checked : aria === 'true',"
                   "  radio: type === 'radio' || el.getAttribute('role') === 'radio', label: label, disabled: !!el.disabled}); })()")

    def checked(self, ref: str) -> dict:
        """Whether a checkbox, radio button or switch is on: {ok, on, radio, label, disabled}."""
        raw = self.evaluate_json(self._CHECKED_JS % self._locator(ref))
        try:
            return json.loads(raw) if isinstance(raw, str) else {}
        except ValueError:
            return {}

    def set_checked(self, ref: str, want: bool) -> tuple[str, bool]:
        """Check or uncheck it by clicking it, as a person does (its page sees the click), and say whether it took:
        (its label, whether it was already so)."""
        self.start()
        state = self.checked(ref)
        if state.get("missing"):
            raise BrowserError(f"{ref} is not on the page. Take a fresh read: refs change whenever the page does.")
        if not state.get("ok"):
            raise BrowserError(f"{ref} is not a checkbox, radio button or switch; use click for it")
        if state.get("disabled"):
            raise BrowserError(f"{ref} is disabled")
        if bool(state.get("on")) == want:
            return str(state.get("label", "")), True
        if state.get("radio") and not want:
            raise BrowserError("a radio button can't be unchecked; choose another option of the same question instead")
        try:
            self.click(ref)
        except BrowserError as error:
            if "has no size" not in str(error):
                raise
            # A styled box that hides its input: the page's own label or the input itself, clicked in the page.
            self.acted_at = time.monotonic()
            self.evaluate_json("(() => { const el = " + self._locator(ref) + "; (el.labels && el.labels[0] || el).click();"
                               " return true; })()")
        self._pump(0.3)
        after = self.checked(ref)
        if bool(after.get("on")) != want:
            raise BrowserError(f"the page kept {ref} {'unchecked' if want else 'checked'}")
        return str(state.get("label", "")), False

    def forward(self) -> None:
        self.evaluate_json("(() => { history.forward(); return true; })()")

    def reload(self) -> str:
        self.acted_at = time.monotonic()        # a page made by a submit is sent again: held like any submit
        self._page = type(self._page)()
        self.command("Page.reload", {})
        return self._await_load()

    def acting(self) -> bool:
        """Whether the Pip or the user acted on the tab in front, or another tab of its owner, in the last
        ACTION_SECONDS."""
        return self._acting_for(self.page_target())

    def _acting_for(self, tab: str | None) -> bool:
        """Whether a tab's owner acted on any of its tabs in the last ACTION_SECONDS (one Pip's action never makes
        another's or the person's traffic its own). A request from no tab (a service worker) goes by the browser's own
        owner's tabs, as one action covered the whole browser before lanes."""
        owner = self._tabs[tab].owner if tab in self._tabs else self.default_owner
        now = time.monotonic()
        tabs = [t for t in self._tabs.values() if t.owner == owner] + ([self._loose] if tab not in self._tabs else [])
        return any(now - t.acted_at <= ACTION_SECONDS for t in tabs)

    # The Pip's actions (and the user's own hands below) start the window in which a write is theirs.
    def click(self, ref: str) -> str:
        self.acted_at = time.monotonic()
        return super().click(ref)

    def type_text(self, ref: str, text: str, *, replace: bool = True) -> str:
        self.acted_at = time.monotonic()
        return super().type_text(ref, text, replace=replace)

    def press(self, key: str) -> str:
        self.acted_at = time.monotonic()
        return super().press(key)

    def select_option(self, ref: str, value: str) -> str:
        self.acted_at = time.monotonic()
        return super().select_option(ref, value)

    def _gate(self, params: dict, session: str) -> None:
        request = params.get("request", {}) or {}
        request_id = str(params.get("requestId", ""))
        verb = str(request.get("method", "GET")).upper()
        kind = str(params.get("resourceType", ""))
        # Whose request it is: its tab's (a frame or worker in a tab is that tab's), with that tab's own state and its
        # owner's settings. One Pip's run, sign-in or action never decides another's request, nor the person's.
        tab = self._tab_of(self._session_target(session))
        state = self._tabs.get(tab, self._loose) if tab else self._loose
        owner = state.owner if tab else self.default_owner
        lane = self._lanes.get(owner)
        if (lane is not None and lane.grants is not None and owner != PERSON
                and self._confine(lane, owner, tab, params, session, str(request.get("url", "")), verb, kind)):
            return
        gate = lane.site_gate if lane is not None else None
        if (gate is not None and kind == "Document" and verb in READ_METHODS
                and str(params.get("frameId", "")) in self._attached and not gate(str(request.get("url", "")))):
            # A tab's own page (never a frame inside one) on a site the Pip hasn't visited for this user. A
            # write to such a site is held below like any submit, with its fields; never as a "visit".
            if len(self.held) >= MAX_HELD:
                self._fire("Fetch.failRequest", {"requestId": request_id, "errorReason": "BlockedByClient"}, session)
                return
            held = HeldWrite(request_id, session, verb, str(request.get("url", ""))[:2000], [], 0, time.time(), site=True,
                             owner=owner)
            self.held[request_id] = held
            if self.on_write is not None:
                self.on_write(held)
            return
        login = state.login_pass
        if login is not None and verb not in READ_METHODS:
            headers = {str(k).lower(): str(v) for k, v in (request.get("headers") or {}).items()}
            if login.admits(str(request.get("url", "")), str(request.get("postData", "") or ""), headers.get("content-type", "")):
                # The sign-in form DGC just filled with a saved login, sent to that login's site from the tab it filled:
                # the saved login is the user's say-so for this one request. The pass is spent, and what the page sends
                # next is its own.
                state.login_pass = None
                parts = urlsplit(str(request.get("url", "")))
                self.login_sent.append(f"{verb} {parts.hostname or ''}{parts.path or '/'}"[:300])
                del self.login_sent[:-20]
                for other in (self._loose, *self._tabs.values()):
                    if other.owner == owner:
                        other.acted_at = 0.0
                self._fire("Fetch.continueRequest", {"requestId": request_id}, session)
                return
        inner_form = kind == "Document" and str(params.get("frameId", "")) not in self._pages
        if (verb in READ_METHODS or kind in TELEMETRY_KINDS
                or (kind in BACKGROUND_KINDS or inner_form) and not self._acting_for(tab)):
            # A read, telemetry, or the page's own background traffic: nothing the Pip did. Holding it
            # made every page with analytics ask for approval (and kept Google's own checks from running).
            # That includes a form a page posts into a hidden frame by itself, as Facebook's pixel does with a
            # large event: held, it stopped the page loading and paused the Pip (battle test, 2026-10-09).
            self._fire("Fetch.continueRequest", {"requestId": request_id}, session)
            return
        post = str(request.get("postData", "") or "")
        if len(self.held) >= MAX_HELD:
            self._fire("Fetch.failRequest", {"requestId": request_id, "errorReason": "BlockedByClient"}, session)
            return
        headers = {str(k).lower(): str(v) for k, v in (request.get("headers") or {}).items()}
        held = HeldWrite(request_id, session, verb, str(request.get("url", ""))[:2000],
                         _fields(post, headers.get("content-type", "")), len(post.encode("utf-8")), time.time(),
                         payment=carries_card_number(post, loose=kind == "Document"),
                         card_missing=card_missing(post, headers.get("content-type", "")), owner=owner)
        self.held[request_id] = held
        if self.on_write is not None:
            self.on_write(held)

    def release(self, request_id: str) -> None:
        """Send one held request, exactly as the page made it."""
        held = self.held.pop(request_id)
        self._fire("Fetch.continueRequest", {"requestId": held.request_id}, held.session_id)

    def drop(self, request_id: str) -> None:
        held = self.held.pop(request_id, None)
        if held is not None:
            self._fire("Fetch.failRequest", {"requestId": held.request_id, "errorReason": "BlockedByClient"}, held.session_id)

    # -- hands by position: the user's live view, and a Pip that can see --------------------
    # Every one of these starts the window in which a write is the Pip's (or the user's), so a
    # submit a click by position causes is held exactly as one a click on a ref causes.

    def click_at(self, x: float, y: float, *, button: str = "left", count: int = 1) -> None:
        self.acted_at = time.monotonic()
        x, y = float(x), float(y)
        self.command("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
        mask = {"left": 1, "right": 2, "middle": 4}.get(button, 1)
        # A right click is for the page's own menu. The browser's menu would open on the computer's screen, where
        # the Pip can neither see nor use it and it stays until someone closes it: DGC's own isolated world cancels
        # it for this one click (the page's handlers still run).
        world = self._quiet_menu() if button == "right" else None
        try:
            for click in range(1, max(1, int(count)) + 1):
                for kind in ("mousePressed", "mouseReleased"):
                    self.command("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": button,
                                                              "buttons": mask if kind == "mousePressed" else 0,
                                                              "clickCount": click})
        finally:
            if world is not None:
                try:
                    self._in_world(world, "function () { window.removeEventListener('contextmenu', window.__dgcQuiet, true); return true; }")
                except (BrowserError, socket.timeout, OSError):
                    pass

    def _quiet_menu(self):
        try:
            world = self._isolated()
            self._in_world(world, "function () { window.__dgcQuiet = (e) => e.preventDefault();"
                                  " window.addEventListener('contextmenu', window.__dgcQuiet, true); return true; }")
            return world
        except (BrowserError, socket.timeout, OSError, KeyError, TypeError, ValueError):
            return None

    def hover_at(self, x: float, y: float) -> None:
        self.acted_at = time.monotonic()
        self.command("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": float(x), "y": float(y),
                                                  "button": "none", "buttons": 0})

    def drag(self, x1: float, y1: float, x2: float, y2: float, *, steps: int = 12) -> None:
        """Press at one point, move there in real steps, release at the other: canvas editors (a T-shirt
        designer, a drawing app) only see a drag that moves. An HTML drag-and-drop the page starts is
        caught by Chrome and finished with drag events at the same points."""
        self.acted_at = time.monotonic()
        x1, y1, x2, y2 = float(x1), float(y1), float(x2), float(y2)
        steps = max(2, min(int(steps), 40))
        self._drag_data = None
        intercept = True
        try:
            self.command("Input.setInterceptDrags", {"enabled": True})
        except BrowserError:
            intercept = False                   # an older Chrome: mouse moves only
        try:
            self.command("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x1, "y": y1, "button": "none", "buttons": 0})
            self.command("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x1, "y": y1, "button": "left",
                                                      "buttons": 1, "clickCount": 1})
            dragging = False
            for step in range(1, steps + 1):
                x = x1 + (x2 - x1) * step / steps
                y = y1 + (y2 - y1) * step / steps
                if self._drag_data is not None:
                    self.command("Input.dispatchDragEvent", {"type": "dragOver" if dragging else "dragEnter",
                                                             "x": x, "y": y, "data": self._drag_data})
                    dragging = True
                else:
                    self.command("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "left",
                                                              "buttons": 1})
                self._pump(0.02)
            if self._drag_data is not None:
                self.command("Input.dispatchDragEvent", {"type": "drop", "x": x2, "y": y2, "data": self._drag_data})
            self.command("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x2, "y": y2, "button": "left",
                                                      "buttons": 0, "clickCount": 1})
        finally:
            self._drag_data = None
            if intercept:
                try:
                    self.command("Input.setInterceptDrags", {"enabled": False})
                except BrowserError:
                    pass
        self.acted_at = time.monotonic()

    def scroll_at(self, x: float, y: float, dy: float, dx: float = 0.0) -> None:
        self.acted_at = time.monotonic()
        self.command("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": float(x), "y": float(y),
                                                  "deltaX": float(dx), "deltaY": float(dy)})

    def insert_text(self, text: str) -> None:
        self.acted_at = time.monotonic()
        self.command("Input.insertText", {"text": str(text)[:2000]})

    def type_into_focus(self, text: str) -> None:
        """Type into whatever has focus, a key at a time (an editor's canvas text box listens for keys)."""
        self.acted_at = time.monotonic()
        text = str(text)[:2000]
        if len(text) > 400:
            self.command("Input.insertText", {"text": text})
            return
        for ch in text:
            if ch == "\n":
                self.press("enter")
                continue
            self.command("Input.dispatchKeyEvent", {"type": "keyDown", "text": ch, "unmodifiedText": ch, "key": ch})
            self.command("Input.dispatchKeyEvent", {"type": "keyUp", "key": ch})
        self.acted_at = time.monotonic()

    def scroll_by(self, dy: float) -> None:
        self.command("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": self.viewport[0] / 2,
                                                  "y": self.viewport[1] / 2, "deltaX": 0, "deltaY": float(dy)})

    def screenshot_jpeg(self, quality: int = 60) -> bytes:
        """A review frame small enough to travel in one Pips reply (about 60 KB)."""
        import base64
        result = self.command("Page.captureScreenshot", {"format": "jpeg", "quality": quality}, timeout=30)
        return base64.b64decode(result.get("data", ""))

    # -- the Pip's eyes ------------------------------------------------------------------------

    def css_viewport(self) -> tuple[float, float]:
        """The page's visible area in CSS pixels: what a click at (x, y) is measured against."""
        metrics = self.command("Page.getLayoutMetrics")
        view = metrics.get("cssLayoutViewport") or metrics.get("layoutViewport") or {}
        width, height = float(view.get("clientWidth") or 0), float(view.get("clientHeight") or 0)
        if width <= 0 or height <= 0:
            width, height = float(self.viewport[0]), float(self.viewport[1])
        return width, height

    def _isolated(self) -> int:
        """A fresh isolated world in the page: DGC's own scripts there see the page's DOM with the browser's
        own built-ins, never the page's scripts, and the page sees nothing of them."""
        tree = self.command("Page.getFrameTree")
        frame_id = ((tree.get("frameTree") or {}).get("frame") or {}).get("id")
        if not frame_id:
            raise BrowserError("the page has no frame to look at")
        made = self.command("Page.createIsolatedWorld", {"frameId": frame_id, "worldName": "dgc-eyes",
                                                         "grantUniveralAccess": False})
        return int(made["executionContextId"])

    def _in_world(self, context: int, function: str, *args, timeout: float = 20) -> object:
        result = self.command("Runtime.callFunctionOn", {
            "functionDeclaration": function, "executionContextId": context, "awaitPromise": True,
            "returnByValue": True, "arguments": [{"value": arg} for arg in args]}, timeout=timeout)
        if result.get("exceptionDetails"):
            raise BrowserError("the screen could not be prepared")
        return (result.get("result") or {}).get("value")

    def secret_boxes(self) -> dict:
        """Where passwords, card numbers, security codes and one-time codes are on the screen, in CSS
        pixels ({boxes: [[x, y, width, height]...], width, height, ratio}): fields in the page and in each
        of its frames (same site or not, in this process or another), and the whole of every frame a
        payment provider puts on the page. ``width``/``height`` are the window's CSS size, ``ratio`` its
        device pixels per CSS pixel. A frame DGC can't ask is covered whole."""
        found = self._in_world(self._isolated(), _SECRET_BOXES_JS)
        if not isinstance(found, dict):
            raise BrowserError("the screen could not be checked for passwords")
        boxes = list(found.get("boxes") or [])
        # Frames in this tab's own process (same site, or another site Chrome keeps here): each asked in
        # its own isolated world, its fields placed by the box of the frame that holds them.
        tree = self.command("Page.getFrameTree").get("frameTree") or {}
        pending = list(tree.get("childFrames") or [])
        while pending:
            node = pending.pop()
            pending.extend(node.get("childFrames") or [])
            frame_id = str((node.get("frame") or {}).get("id", ""))
            if not frame_id or frame_id in self._attached:
                continue                       # a frame from another site in its own process: below
            origin = self._frame_origin(frame_id)
            if origin is None:
                continue                       # not on the screen
            try:
                made = self.command("Page.createIsolatedWorld", {"frameId": frame_id, "worldName": "dgc-eyes",
                                                                 "grantUniveralAccess": False})
                inner = self._in_world(int(made["executionContextId"]), _SECRET_BOXES_JS)
            except (BrowserError, KeyError, TypeError, ValueError, socket.timeout):
                inner = None
            if not isinstance(inner, dict):
                boxes.append(origin[2])        # couldn't ask it: all of it
                continue
            boxes.extend([origin[0] + float(b[0]), origin[1] + float(b[1]), float(b[2]), float(b[3])]
                         for b in (inner.get("boxes") or [])[:50])
        # A frame from another site in its own process: asked through its own session, placed by the box of
        # the frame on this tab that holds it (the frame itself, or the one it is nested in).
        page_session = getattr(self._ws, "session_id", "")
        for target, session in list(self._attached.items()):
            if self._kinds.get(target) != "iframe":
                continue
            top, hops = target, 0
            while self._parents.get(top) not in (page_session, None) and hops < 8:
                parent = self._session_target(self._parents.get(top))
                if parent is None:
                    break
                top, hops = parent, hops + 1
            if self._parents.get(top) != page_session:
                continue                      # a frame of another tab
            try:
                inner = self._session_eval(session, "(" + _SECRET_BOXES_JS + ")()")
            except (BrowserError, socket.timeout, OSError):
                inner = None
            if isinstance(inner, dict) and not inner.get("boxes"):
                continue
            origin = self._frame_origin(top)
            if origin is None:
                continue
            if top == target and isinstance(inner, dict):
                boxes.extend([origin[0] + float(b[0]), origin[1] + float(b[1]), float(b[2]), float(b[3])]
                             for b in inner["boxes"][:50])
            else:
                boxes.append(origin[2])       # nested deeper, or it would not answer: all of it
        found["boxes"] = [[float(v) for v in b[:4]] for b in boxes if isinstance(b, (list, tuple)) and len(b) >= 4][:200]
        return found

    def _frame_origin(self, frame_id: str):
        """Where a frame's content starts on the screen, and its whole box: (left, top, [x, y, w, h]), or
        None when it isn't shown. A frame DGC can't place covers the whole screen."""
        try:
            owner = self.command("DOM.getFrameOwner", {"frameId": frame_id})
            model = self.command("DOM.getBoxModel", {"backendNodeId": owner["backendNodeId"]}).get("model") or {}
        except BrowserError as error:
            if "box model" in str(error).lower() or "could not compute" in str(error).lower():
                return None                    # not rendered (display: none)
            return 0.0, 0.0, [0.0, 0.0, 1e5, 1e5]
        except (KeyError, TypeError):
            return 0.0, 0.0, [0.0, 0.0, 1e5, 1e5]
        try:
            content = [float(v) for v in model.get("content") or []]
            border = [float(v) for v in model.get("border") or []]
            left, top = min(content[0::2]), min(content[1::2])
            bx, by = min(border[0::2]), min(border[1::2])
            return left, top, [bx, by, max(border[0::2]) - bx, max(border[1::2]) - by]
        except (ValueError, IndexError):
            return 0.0, 0.0, [0.0, 0.0, 1e5, 1e5]

    def _session_target(self, session):
        for target, known in self._attached.items():
            if known == session:
                return target
        return None

    def _session_eval(self, session: str, expression: str):
        """Evaluate in another target's session (a frame from another site); its reply comes back by id."""
        self._next_id += 1
        want = self._next_id
        self._pipe.send({"id": want, "method": "Runtime.evaluate", "sessionId": session,
                         "params": {"expression": expression, "returnByValue": True, "awaitPromise": True}})
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self._pipe.settimeout(max(0.05, deadline - time.monotonic()))
            message = self._pipe.recv()
            if message.get("id") == want:
                if "error" in message or (message.get("result") or {}).get("exceptionDetails"):
                    raise BrowserError("frame evaluation failed")
                return ((message.get("result") or {}).get("result") or {}).get("value")
            self._observe(message)
        raise socket.timeout("frame evaluation timed out")

    def screenshot_for_model(self, *, max_width: int = 1280, max_height: int = 800, quality: int = 70,
                             mark: dict | None = None) -> dict:
        """What a Pip that can see is shown: the browser's visible page as a JPEG of at most
        max_width x max_height, with every password and payment-card field blacked out first.

        Returns {data, width, height, scale, masked}: ``scale`` is image pixels per CSS pixel, so a point
        the model names in the image is (x / scale, y / scale) on the page. A screen whose secret fields
        can't be blacked out is never returned: BrowserError instead."""
        import base64
        from . import image_views
        self.start()
        found = self.secret_boxes()
        boxes = found["boxes"]
        shot = self.command("Page.captureScreenshot", {"format": "jpeg", "quality": 88}, timeout=30)
        data = str(shot.get("data", ""))
        raw = base64.b64decode(data) if data else b""
        size = image_views.dimensions(raw) if raw else None
        if not size or not size[0] or not size[1]:
            raise BrowserError("the browser returned an empty screenshot")
        shot_width, shot_height = int(size[0]), int(size[1])
        fit = min(1.0, max_width / shot_width, max_height / shot_height)
        width, height = max(1, round(shot_width * fit)), max(1, round(shot_height * fit))
        css_width = float(found.get("width") or 0) or float(shot_width)
        per_css = shot_width / css_width * fit             # image pixels per CSS pixel
        # Always re-encoded in DGC's own isolated world: the boxes blacked out, the size fitted, one quality.
        context = self._isolated()
        ring = ([float(mark["x"]), float(mark["y"]), mark.get("from_x"), mark.get("from_y")]
                if isinstance(mark, dict) and "x" in mark and "y" in mark else None)
        done = self._in_world(context, _COMPOSE_JS, data, boxes, width, height, per_css, quality / 100, ring, timeout=30)
        if not isinstance(done, dict) or not isinstance(done.get("data"), str) or not done["data"]:
            raise BrowserError("the screen has a password or card field DGC could not hide")
        out = base64.b64decode(done["data"])
        measured = image_views.dimensions(out)
        if not measured or (int(measured[0]), int(measured[1])) != (width, height):
            raise BrowserError("the screen could not be prepared")
        return {"data": out, "width": width, "height": height, "scale": per_css, "masked": len(boxes)}

    def element_at(self, x: float, y: float) -> str:
        """What is at a point, in a few words (its role and name; never what a field holds)."""
        try:
            context = self._isolated()
            said = self._in_world(context, _ELEMENT_AT_JS, float(x), float(y))
        except (BrowserError, socket.timeout, OSError):
            return ""
        return str(said or "")[:120]

    def form_cues(self, url: str) -> dict:
        """The submit buttons' words of the form a held request goes to (pip_levels.classify), or {} when the page
        won't say. Never what a field holds."""
        try:
            said = self._in_world(self._isolated(), _FORM_CUES_JS, str(url or "")[:2000], timeout=5)
        except (BrowserError, socket.timeout, OSError):
            return {}
        if not isinstance(said, dict):
            return {}
        buttons = [str(b)[:80] for b in said.get("buttons") or [] if isinstance(b, str)][:6]
        return {"buttons": buttons, "title": str(said.get("title") or "")[:120]}

    def page_target(self) -> str | None:
        """The target id of DGC's own tab (the one the Pip and the user share)."""
        return self._session_target(getattr(self._ws, "session_id", None))

    def desktop_secrets(self) -> dict:
        """For a picture of the whole desktop (pip_desktop_eyes): every window this browser has, where it is, and on
        DGC's own tab, whether it is the one showing and where its password and card fields are.

        {"windows": [{"id", "left", "top", "width", "height", "state", "own"}], "visible": bool, "inner": [w, h],
         "ratio": float, "boxes": [[x, y, w, h] in the page's CSS pixels]}. Raises BrowserError when it can't say."""
        self.start()
        own = self.page_target()
        if not own:
            raise BrowserError("the browser's own tab is not attached")
        windows, seen = [], set()
        for info in self._browser_call("Target.getTargets").get("targetInfos", []):
            if info.get("type") != "page":
                continue
            try:
                found = self._browser_call("Browser.getWindowForTarget", {"targetId": info["targetId"]})
            except (BrowserError, KeyError):
                continue                      # a tab closing as it was asked about
            window, bounds = found.get("windowId"), found.get("bounds") or {}
            if window in seen and info.get("targetId") != own:
                continue
            seen.add(window)
            row = {"id": window, "left": float(bounds.get("left") or 0), "top": float(bounds.get("top") or 0),
                   "width": float(bounds.get("width") or 0), "height": float(bounds.get("height") or 0),
                   "state": str(bounds.get("windowState") or "normal"), "own": info.get("targetId") == own}
            windows = [w for w in windows if w["id"] != window] + [row] if row["own"] else windows + [row]
        state = self._in_world(self._isolated(), "function(){return [document.visibilityState, innerWidth, innerHeight,"
                                                 " devicePixelRatio || 1];}")
        if not isinstance(state, list) or len(state) != 4:
            raise BrowserError("the browser's tab could not be measured")
        visible = state[0] == "visible"
        boxes = self.secret_boxes()["boxes"] if visible else []
        return {"windows": windows, "visible": visible, "inner": [float(state[1]), float(state[2])],
                "ratio": float(state[3] or 1), "boxes": boxes}

    def screen_offset(self) -> tuple[float, float] | None:
        """Where the page's top-left corner is on the computer's screen (a window on its desktop)."""
        if self.display_dir is None:
            return None
        try:
            context = self._isolated()
            spot = self._in_world(context, "function(){return [window.screenX, window.screenY, window.outerWidth,"
                                           " window.innerWidth, window.outerHeight, window.innerHeight];}")
            sx, sy, ow, iw, oh, ih = (float(v) for v in spot)
        except (BrowserError, socket.timeout, OSError, TypeError, ValueError):
            return None
        return sx + max(0.0, (ow - iw) / 2), sy + max(0.0, oh - ih)

    def set_files(self, paths: list[str], *, ref: str = "", point: tuple[float, float] | None = None) -> str:
        """Put files (paths inside the box) into a page's file input: a ref to an <input type=file>, or
        the button (by ref or by point) that opens the page's file chooser, which DGC answers itself.
        Choosing a file sends nothing: the page's own upload, when it makes one, is held like any write."""
        self.start()
        pending = self.chooser
        if pending is not None:
            # The page already opened its file picker (a click before this step): answer that one.
            self.chooser = None
            files = list(paths)[:1] if pending.get("mode") == "selectSingle" else list(paths)
            self._session_call(pending.get("session") or getattr(self._ws, "session_id", ""), "DOM.setFileInputFiles",
                               {"files": files, "backendNodeId": pending["backendNodeId"]})
            self.acted_at = time.monotonic()
            return "chooser"
        if ref and point is None:
            element = self._locator(ref)
            kind = self.evaluate_json("(() => { const el = " + element + "; return el ? (el.tagName === 'INPUT'"
                                      " && (el.type || '').toLowerCase() === 'file' ? 'input' : 'other') : 'missing'; })()")
            if kind == "missing":
                raise BrowserError(f"{ref} is not on the page. Take a fresh read: refs change whenever the page does.")
            if kind == "input":
                node = self.command("Runtime.evaluate", {"expression": element})
                object_id = (node.get("result") or {}).get("objectId")
                if not object_id:
                    raise BrowserError(f"{ref} could not be used")
                self.command("DOM.setFileInputFiles", {"files": list(paths), "objectId": object_id})
                self.acted_at = time.monotonic()
                return "input"
        self._chooser = None
        self._choosing = True
        self.command("Page.setInterceptFileChooserDialog", {"enabled": True})
        try:
            if point is not None:
                self.click_at(point[0], point[1])
            else:
                self.click(ref)
            deadline = time.monotonic() + 5
            while self._chooser is None and time.monotonic() < deadline:
                self._pump(0.2)
            chooser = self._chooser
        finally:
            self._chooser = None
            self._choosing = False
            if not self._intercepting:            # a run keeps catching pickers (watch_choosers)
                try:
                    self.command("Page.setInterceptFileChooserDialog", {"enabled": False})
                except BrowserError:
                    pass
        if chooser is None:
            raise BrowserError("that did not open a file chooser. Use the page's file field or its upload button.")
        if chooser.get("mode") == "selectSingle":
            paths = list(paths)[:1]
        self.command("DOM.setFileInputFiles", {"files": list(paths), "backendNodeId": chooser["backendNodeId"]})
        self.acted_at = time.monotonic()
        return "chooser"

    def pump(self, seconds: float) -> None:
        """Let the page run (and the gate see its requests) for a while."""
        self._pump(seconds)
        if self.lane_sent is not None:
            self.lane_sent.flush_due()

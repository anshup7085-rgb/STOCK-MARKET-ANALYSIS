#!/usr/bin/env python3
"""
The dashboard's web server: it serves state/dashboard (the pages), a few read-only answers, and takes three kinds of
input: the holder's daily view for the human desk (brain/human.py), the holder's typed confirmation of a PRACTICE
ticket (trading/fno/rehearsal.py), which places no order, and today's Kite login from the phone (tools/kite_web.py).

    PYTHONPATH=. .venv/bin/python dashboard/serve.py 127.0.0.1 8080     # behind the Gmail login (Cloudflare)
    PYTHONPATH=. .venv/bin/python dashboard/serve.py 100.x.y.z 8080     # on the Tailscale address, as before
    PYTHONPATH=. .venv/bin/python dashboard/serve.py 127.0.0.1 8081 --tailscale-serve   # https, via `tailscale serve`

Who can reach it. It listens only on the address it is given, never on the public internet:
  127.0.0.1    only programs on this server, which means the Cloudflare tunnel (deploy/PUBLIC_DASHBOARD.md).
               Cloudflare asks for the holder's Gmail before a request is let through, and adds the address it
               checked as the Cf-Access-Authenticated-User-Email header. As a second lock, every request on this
               address must carry that header with an address listed in state/access/allowed_emails.txt (one a
               line; written by the holder on the server, never in git). No list, or no header: refused.
  a Tailscale address   only the holder's own devices, as Tailscale already checks; no second lock.
  127.0.0.1 with --tailscale-serve   the https door `tailscale serve` opens on the tailnet (TRADING.md, "Log in from
               the phone"). Tailscale removes any Tailscale-User-Login header a device sends and adds the login it
               checked, so every request here must carry one: a request without it did not come through Tailscale's
               door for the holder's devices (or came through Funnel, the public one) and is refused.

    GET  /api/state   the session a view written now is about, its deadline, and the view that stands
    GET  /api/built   when the pages were last built (the page reloads itself when they are newer)
    GET  /api/india   NIFTY 50, NIFTY BANK, SENSEX and India VIX through the day (dashboard/india_live.py)
    POST /api/view    {"up": 0-100, "big": 0-100, "note": "..."}: records a view (either chance may be blank)
    GET  /api/tickets the practice tickets waiting for a typed confirmation (trading/fno/rehearsal.py)
    POST /api/confirm {"id": "...", "phrase": "SELL 1 SENSEX 85000 STRADDLE"}: the typed confirmation of one; refused
                      unless that ticket is waiting and the phrase is its own. Practice: nothing is ever sent
    GET  /login       today's Kite login: Zerodha's button, or "already logged in"
    GET  /kite/callback   where Zerodha sends the phone back with the login code
    POST /kite/login  the login code and the API secret (a form): refused unless sent from this dashboard's own page

It accepts nothing else: no other path is written to, bodies over 4 KB are refused, a view must be sent as JSON
(so another web site cannot post one through the holder's browser), the login only from this site's own page
(its Origin), every field is checked (brain/human.py, tools/kite_web.py), and the pages cannot be framed by another
site. It places no order. During a phone login it holds the API secret for one call and the day's token until the
paper runners have it; neither is kept, written down or logged (the login code is cut out of the log too). When the
checked-out code changes it restarts itself with the new code (tools/selfupdate.py), never in the middle of a login.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PAGES = REPO / "state" / "dashboard"
ALLOWED = REPO / "state" / "access" / "allowed_emails.txt"
LOGIN_HEADER = "Cf-Access-Authenticated-User-Email"
TS_HEADER = "Tailscale-User-Login"
PAGE_CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
_SCRUB = re.compile(r"(/kite/[^\s?]*)\?\S*|request_token=[^\s&\"]*")
LOCAL = ("127.0.0.1", "localhost", "::1")
MAX_BODY = 4096


def allowed_emails(path: Path = ALLOWED) -> set[str]:
    try:
        return {ln.strip().lower() for ln in path.read_text().splitlines() if "@" in ln and not ln.strip().startswith("#")}
    except OSError:
        return set()


class Handler(SimpleHTTPRequestHandler):
    human_root: Path | None = None
    practice_root: Path | None = None
    cal = None
    need_login = False
    allowed_path: Path = ALLOWED
    india = None
    behind_tailscale_serve = False
    env_file: Path | None = None
    kite_ls = None                                              # tests: what `tmux ls` would say
    kite_finish = None                                          # tests: the login after Zerodha's page

    def end_headers(self):
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def list_directory(self, path):                             # no file lists, only the pages themselves
        self.send_error(404)
        return None

    def _let_in(self) -> bool:
        """The second lock on the tunnel's address (or Tailscale's https door); True if the request may go on."""
        if self.behind_tailscale_serve:
            if (self.headers.get(TS_HEADER) or "").strip():
                return True
            self._json(403, {"ok": False, "error": "this door is only for the holder's devices, through Tailscale"})
            return False
        if not self.need_login:
            return True
        who = (self.headers.get(LOGIN_HEADER) or "").strip().lower()
        ok = allowed_emails(self.allowed_path)
        if who and who in ok:
            return True
        msg = ("no Gmail address is allowed yet: write yours to state/access/allowed_emails.txt on the server"
               if not ok else "this address is not on the dashboard's list" if who else
               "not signed in: open the dashboard through its Gmail login")
        self._json(403, {"ok": False, "error": msg})
        return False

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, code: int, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", PAGE_CSP)
        self.end_headers()
        self.wfile.write(body)

    def _kite_ls(self):
        from tools import kite_web
        return self.kite_ls or kite_web._tmux_ls

    def _from_this_site(self) -> bool:
        """A form sent by this dashboard's own page, not by another site through the holder's browser."""
        from urllib.parse import urlparse
        if (self.headers.get("Sec-Fetch-Site") or "").lower() in ("cross-site", "same-site"):
            return False
        origin = urlparse((self.headers.get("Origin") or "").strip())
        hosts = {(self.headers.get(h) or "").strip().lower() for h in ("Host", "X-Forwarded-Host")} - {""}
        if origin.scheme in ("http", "https") and origin.netloc.lower() in hosts:
            return True
        return (self.headers.get("Sec-Fetch-Site") or "").lower() == "same-origin"

    def _kite_get(self, path: str):
        from urllib.parse import parse_qs, urlparse
        from tools import kite_web
        key, up = kite_web.api_key(self.env_file), kite_web.running(self._kite_ls())
        if path == "/login":
            return self._html(200, kite_web.login_page(key, up))
        q = parse_qs(urlparse(self.path).query, max_num_fields=12)
        code = (q.get("request_token") or [""])[0].strip()
        status = (q.get("status") or [""])[0].strip()
        if not kite_web.CODE.fullmatch(code):                 # keep Zerodha's own reason if it gave one
            code, status = "", status if status not in ("", "success") else "no login code in the address"
        return self._html(200, kite_web.callback_page(key, code, up, status=status))

    def _kite_post(self):
        from urllib.parse import parse_qs
        from tools import kite_web
        if not self._from_this_site():
            return self._html(403, kite_web.page("Refused", "<p class=bad>This login can only be sent from the "
                                                            "dashboard's own page. Open /login and try again.</p>"))
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/x-www-form-urlencoded"):
            return self._html(415, kite_web.page("Refused", "<p class=bad>Send it from the login page.</p>"))
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if size <= 0 or size > MAX_BODY:
            return self._html(413 if size > MAX_BODY else 400, kite_web.page("Refused", "<p class=bad>Nothing was "
                                                                              "sent, or too much.</p>"))
        try:
            form = parse_qs(self.rfile.read(size).decode("utf-8"), max_num_fields=8)
        except (UnicodeDecodeError, ValueError):
            return self._html(400, kite_web.page("Refused", "<p class=bad>That form could not be read.</p>"))
        address, secret = (form.get("address") or [""])[0], (form.get("secret") or [""])[0]
        form.clear()
        finish = self.kite_finish or kite_web.finish
        key = kite_web.api_key(self.env_file)
        try:
            res = finish(address, secret, env_file=self.env_file, ls=self._kite_ls())
        except kite_web.LoginError as exc:
            secret = ""                                         # noqa: F841 - drop the reference
            if getattr(exc, "keep_code", False):
                try:
                    code = kite_web.code_from(address, key)
                except kite_web.LoginError:
                    code = ""
                if code:
                    return self._html(400, kite_web.callback_page(key, code, [], error=str(exc)))
            return self._html(400, kite_web.login_page(key, kite_web.running(self._kite_ls()), error=str(exc)))
        secret = ""                                             # noqa: F841
        return self._html(200, kite_web.done_page(res))

    def do_GET(self):                                           # noqa: N802 - the library's name
        if not self._let_in():
            return None
        path = self.path.split("?")[0]
        if path in ("/login", "/kite/callback"):
            return self._kite_get(path)
        if path == "/api/built":
            try:
                built = Path(self.directory, "index.html").stat().st_mtime
            except OSError:
                built = 0
            return self._json(200, {"built": built})
        if path == "/api/india":
            if self.india is None:
                from dashboard.india_live import IndiaLive
                type(self).india = IndiaLive()
            return self._json(200, self.india.snapshot())
        if path == "/api/tickets":
            from trading.fno import rehearsal
            return self._json(200, {"tickets": rehearsal.pending(self.practice_root or rehearsal.OUT)})
        if path == "/api/state":
            from brain import human
            from datetime import datetime
            now = datetime.now(human.IST)
            return self._json(200, {"target": human.target(now, self.cal), "mine": human.latest(now, self.cal, self.human_root)})
        return super().do_GET()

    def do_HEAD(self):                                          # noqa: N802
        if self._let_in():
            super().do_HEAD()

    def do_POST(self):                                          # noqa: N802
        if not self._let_in():
            return None
        path = self.path.split("?")[0]
        if path == "/kite/login":
            return self._kite_post()
        if path not in ("/api/view", "/api/confirm"):
            return self._json(404, {"ok": False, "error": "not found"})
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            return self._json(415, {"ok": False, "error": "send it as JSON"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if size <= 0 or size > MAX_BODY:
            return self._json(413 if size > MAX_BODY else 400, {"ok": False, "error": "body missing or too large"})
        try:
            data = json.loads(self.rfile.read(size).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"ok": False, "error": "not JSON"})
        if path == "/api/confirm":
            from trading.fno import rehearsal
            who = (self.headers.get(LOGIN_HEADER) or "").strip().lower() or "tailscale or this server"
            try:
                rec = rehearsal.answer(data.get("id"), data.get("phrase"), who, self.practice_root or rehearsal.OUT)
            except ValueError as exc:
                return self._json(400, {"ok": False, "error": str(exc)})
            return self._json(200, {"ok": True, "confirmed": rec})
        from brain import human
        try:
            rec = human.submit(data.get("up"), data.get("big"), data.get("note", ""), cal=self.cal, root=self.human_root)
        except human.Invalid as exc:
            return self._json(400, {"ok": False, "error": str(exc)})
        return self._json(200, {"ok": True, "view": rec})

    def log_message(self, fmt, *args):                          # one short line per request, to logs/dashboard.log
        if (getattr(self, "path", "") or "").startswith(("/api/built", "/api/india", "/api/tickets")) \
                and len(args) > 1 and str(args[1])[:1] in "23":
            return                                              # the page's once-a-minute asks, when they succeed
        line = _SCRUB.sub(lambda m: (m.group(1) + "?...") if m.group(1) else "request_token=...", fmt % args)
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), line))


def make_server(host: str, port: int, pages: Path = PAGES, human_root: Path | None = None, cal=None,
                need_login: bool | None = None, allowed_path: Path = ALLOWED, india=None,
                practice_root: Path | None = None, behind_tailscale_serve: bool = False,
                env_file: Path | None = None, kite_ls=None, kite_finish=None) -> ThreadingHTTPServer:
    """need_login defaults to True on this server's own address (the tunnel's way in), False elsewhere.
    behind_tailscale_serve: the https door of `tailscale serve`, on this server's own address only."""
    if cal is None:
        from market.calendar import load_calendar
        cal = load_calendar()
    if behind_tailscale_serve and host not in LOCAL:
        raise ValueError("--tailscale-serve listens on this server's own address only (127.0.0.1)")
    if need_login is None:
        need_login = host in LOCAL and not behind_tailscale_serve
    handler = type("DeskHandler", (Handler,), {"human_root": human_root, "cal": cal, "need_login": need_login,
                                               "allowed_path": allowed_path, "india": india,
                                               "practice_root": practice_root,
                                               "behind_tailscale_serve": behind_tailscale_serve,
                                               "env_file": env_file, "kite_ls": staticmethod(kite_ls) if kite_ls else None,
                                               "kite_finish": staticmethod(kite_finish) if kite_finish else None})
    return ThreadingHTTPServer((host, port), partial(handler, directory=str(pages)))


def _restart_on_new_code(log=print) -> None:
    """Runs beside the server: new code checked out -> wait for any login to finish -> restart with it."""
    from tools import kite_web
    from tools.selfupdate import Watcher
    w = Watcher("dashboard.serve, tools.kite_web", log=lambda m: log(m, flush=True))
    while True:
        time.sleep(5)
        if w.due():
            kite_web.wait_idle(300)
            time.sleep(2)                                       # a reply still being written goes out first
            w.restart()


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    if not args:
        print("usage: dashboard/serve.py <address> [port] [--tailscale-serve]")
        return 2
    host, port = args[0], int(args[1]) if len(args) > 1 else 8080
    ts = "--tailscale-serve" in flags
    PAGES.mkdir(parents=True, exist_ok=True)
    srv = make_server(host, port, behind_tailscale_serve=ts)
    lock = ("; only through `tailscale serve` (its login header)" if ts else
            f"; second lock on: {len(allowed_emails())} address(es) allowed" if host in LOCAL else "")
    print(f"serving {PAGES} on http://{host}:{port}{lock}", flush=True)
    threading.Thread(target=_restart_on_new_code, daemon=True).start()
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())

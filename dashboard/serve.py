#!/usr/bin/env python3
"""
The dashboard's web server: it serves state/dashboard (the pages), a few read-only answers, and takes two kinds of
input: the holder's daily view for the human desk (brain/human.py), and the holder's typed confirmation of a
PRACTICE ticket (trading/fno/rehearsal.py), which places no order.

    PYTHONPATH=. .venv/bin/python dashboard/serve.py 127.0.0.1 8080     # behind the Gmail login (Cloudflare)
    PYTHONPATH=. .venv/bin/python dashboard/serve.py 100.x.y.z 8080     # on the Tailscale address, as before

Who can reach it. It listens only on the address it is given, never on the public internet:
  127.0.0.1    only programs on this server, which means the Cloudflare tunnel (deploy/PUBLIC_DASHBOARD.md).
               Cloudflare asks for the holder's Gmail before a request is let through, and adds the address it
               checked as the Cf-Access-Authenticated-User-Email header. As a second lock, every request on this
               address must carry that header with an address listed in state/access/allowed_emails.txt (one a
               line; written by the holder on the server, never in git). No list, or no header: refused.
  a Tailscale address   only the holder's own devices, as Tailscale already checks; no second lock.

    GET  /api/state   the session a view written now is about, its deadline, and the view that stands
    GET  /api/built   when the pages were last built (the page reloads itself when they are newer)
    GET  /api/india   NIFTY 50, NIFTY BANK, SENSEX and India VIX through the day (dashboard/india_live.py)
    POST /api/view    {"up": 0-100, "big": 0-100, "note": "..."}: records a view (either chance may be blank)
    GET  /api/tickets the practice tickets waiting for a typed confirmation (trading/fno/rehearsal.py)
    POST /api/confirm {"id": "...", "phrase": "SELL 1 SENSEX 85000 STRADDLE"}: the typed confirmation of one; refused
                      unless that ticket is waiting and the phrase is its own. Practice: nothing is ever sent

It accepts nothing else: no other path is written to, bodies over 4 KB are refused, a view must be sent as JSON
(so another web site cannot post one through the holder's browser), every field is checked (brain/human.py),
and the pages cannot be framed by another site. It holds no secret and places no order.
"""

from __future__ import annotations

import json
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PAGES = REPO / "state" / "dashboard"
ALLOWED = REPO / "state" / "access" / "allowed_emails.txt"
LOGIN_HEADER = "Cf-Access-Authenticated-User-Email"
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

    def end_headers(self):
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def list_directory(self, path):                             # no file lists, only the pages themselves
        self.send_error(404)
        return None

    def _let_in(self) -> bool:
        """The second lock on the tunnel's address; True if the request may go on."""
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

    def do_GET(self):                                           # noqa: N802 - the library's name
        if not self._let_in():
            return None
        path = self.path.split("?")[0]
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
        if self.path.startswith(("/api/built", "/api/india", "/api/tickets")) and len(args) > 1 and str(args[1])[:1] in "23":
            return                                              # the page's once-a-minute asks, when they succeed
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))


def make_server(host: str, port: int, pages: Path = PAGES, human_root: Path | None = None, cal=None,
                need_login: bool | None = None, allowed_path: Path = ALLOWED, india=None,
                practice_root: Path | None = None) -> ThreadingHTTPServer:
    """need_login defaults to True on this server's own address (the tunnel's way in), False elsewhere."""
    if cal is None:
        from market.calendar import load_calendar
        cal = load_calendar()
    if need_login is None:
        need_login = host in LOCAL
    handler = type("DeskHandler", (Handler,), {"human_root": human_root, "cal": cal, "need_login": need_login,
                                               "allowed_path": allowed_path, "india": india,
                                               "practice_root": practice_root})
    return ThreadingHTTPServer((host, port), partial(handler, directory=str(pages)))


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: dashboard/serve.py <address> [port]")
        return 2
    host, port = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8080
    PAGES.mkdir(parents=True, exist_ok=True)
    srv = make_server(host, port)
    lock = (f"; second lock on: {len(allowed_emails())} address(es) allowed" if host in LOCAL else "")
    print(f"serving {PAGES} on http://{host}:{port}{lock}", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())

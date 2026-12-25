"""
tools/kite_web.py and the dashboard's phone login (dashboard/serve.py) on a fake Zerodha and a fake shell: the login
page links to Zerodha's own page; Zerodha's code comes back and only the API secret is asked for; a wrong secret
keeps the code; a used-up code, the API key pasted, a second login while the runners run, and a form from another
site are refused with a reason; the token reaches deploy/start_day.sh only through its environment; neither the
secret, the token nor the login code reaches a page, an error, the log or a file; Tailscale's https door lets in
only what came through it; and `morning` and the phone login share deploy/start_day.sh.
Run: PYTHONPATH=. python tests/test_kite_web.py
"""

from __future__ import annotations

import http.client
import io
import json
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlencode

from tools import kite_web as kw

REPO = Path(__file__).resolve().parents[1]
KEY, SECRET, CODE, TOKEN = "abcd1234key", "s3cr3t-API-secret-value", "Rq7TokenFromZerodha0042", "AccessTok9Z"


class FakeKite:
    calls: list = []

    def __init__(self, api_key):
        self.api_key = api_key

    def generate_session(self, code, api_secret):
        FakeKite.calls.append((self.api_key, code))
        if code == "UsedUpCode0001":
            raise Exception("Token is invalid or has expired.")
        if api_secret != SECRET:
            raise Exception("Invalid `checksum`.")
        return {"access_token": TOKEN, "user_id": "XX0000"}


class Shell:
    """What subprocess.run would have run, and the environment it got; the runners are 'up' after start_day.sh."""

    def __init__(self, ok=True):
        self.cmds, self.envs, self.ok, self.up = [], [], ok, False

    def __call__(self, cmd, cwd=None, env=None, stdin=None, stdout=None, stderr=None, timeout=None, check=False):
        self.cmds.append(list(cmd))
        self.envs.append(dict(env or {}))
        if cmd[:2] == ["bash", "deploy/start_day.sh"] and self.ok:
            self.up = True
        return subprocess.CompletedProcess(cmd, 0 if self.ok else 1)

    def ls(self):
        return "login\nfno-explore\nfno-v\n" if self.up else "login\n"


def _env(tmp: Path, key: str | None = KEY) -> Path:
    p = tmp / "env"
    p.write_text("MARKET_PROVIDER=yfinance\n" + (f"export KITE_API_KEY='{key}'\n" if key else ""))
    return p


def test_the_api_key_comes_from_the_env_file_and_the_login_link_goes_to_zerodha():
    tmp = Path(tempfile.mkdtemp())
    assert kw.api_key(_env(tmp)) == KEY
    assert kw.api_key(_env(tmp, None)) == "" and kw.api_key(tmp / "missing") == ""
    (tmp / "bad").write_text("KITE_API_KEY=has spaces; rm -rf /\n")
    assert kw.api_key(tmp / "bad") == ""
    assert kw.login_url(KEY) == f"https://kite.zerodha.com/connect/login?v=3&api_key={KEY}"
    assert b"kite.zerodha.com/connect/login" in kw.login_page(KEY, [])
    assert b"Already logged in" in kw.login_page(KEY, ["fno-explore"])
    assert b"no KITE_API_KEY" in kw.login_page("", [])


def test_a_login_starts_the_day_with_the_token_in_the_environment_only():
    tmp = Path(tempfile.mkdtemp())
    sh = Shell()
    res = kw.finish(f"https://dash.example/kite/callback?action=login&status=success&request_token={CODE}", SECRET,
                    env_file=_env(tmp), repo=tmp, kite_cls=FakeKite, run=sh, ls=sh.ls)
    assert res["ok"] and res["running"] == ["fno-explore", "fno-v"]
    assert sh.cmds[0][:2] == ["git", "pull"] and sh.cmds[1] == ["bash", "deploy/start_day.sh"]
    assert sh.envs[1]["KITE_ACCESS_TOKEN"] == TOKEN and sh.envs[1]["KITE_API_KEY"] == KEY
    assert "KITE_ACCESS_TOKEN" not in sh.envs[0]                                 # git never gets it
    for cmd in sh.cmds:                                                          # never an argument
        assert TOKEN not in " ".join(cmd) and SECRET not in " ".join(cmd)
    for f in tmp.rglob("*"):                                                     # never a file, nor the log
        if f.is_file():
            text = f.read_text(errors="ignore")
            assert TOKEN not in text and SECRET not in text and CODE not in text, f
    assert (tmp / "logs").is_dir() and list((tmp / "logs").glob("start-day-*.log"))
    # a second login while the runners run is refused before Zerodha is asked
    n = len(FakeKite.calls)
    try:
        kw.finish(CODE, SECRET, env_file=_env(tmp), repo=tmp, kite_cls=FakeKite, run=sh, ls=sh.ls)
        raise AssertionError("a second login went through")
    except kw.LoginError as exc:
        assert "Already logged in" in str(exc)
    assert len(FakeKite.calls) == n


def test_bad_logins_are_refused_with_a_reason_that_holds_no_secret():
    tmp = Path(tempfile.mkdtemp())

    def refused(text, secret, key=KEY, run=None):
        sh = run or Shell()
        try:
            kw.finish(text, secret, env_file=_env(tmp, key), repo=tmp, kite_cls=FakeKite, run=sh, ls=sh.ls)
        except kw.LoginError as exc:
            assert SECRET not in str(exc) and TOKEN not in str(exc) and "wrong-one" not in str(exc)
            return exc
        raise AssertionError("not refused")

    assert "does not match" in str(e := refused(CODE, "wrong-one")) and e.keep_code
    assert "used up or too old" in str(e := refused("UsedUpCode0001", SECRET)) and not e.keep_code
    assert "API key" in str(refused(KEY, SECRET))                                # the key pasted, not the code
    assert "login link" in str(refused(kw.login_url(KEY), SECRET))               # the login link pasted back
    assert "not a login code" in str(refused("<script>x</script>", SECRET))
    assert "API secret" in str(e := refused(CODE, "  ")) and e.keep_code
    assert "KITE_API_KEY" in str(refused(CODE, SECRET, key=None))
    assert "did not start" in str(refused(CODE, SECRET, run=Shell(ok=False)))
    # one login at a time
    assert kw._busy.acquire(blocking=False)
    try:
        assert "already finishing" in str(refused(CODE, SECRET))
    finally:
        kw._busy.release()


def _server(tmp: Path, sh: Shell, ts: bool = False, host: str = "127.0.0.1"):
    from dashboard import serve
    pages = tmp / "pages"
    pages.mkdir(exist_ok=True)
    (pages / "index.html").write_text("<p>hi</p>")
    env = _env(tmp)

    def finish(text, secret, env_file=None, ls=None):
        return kw.finish(text, secret, env_file=env, repo=tmp, kite_cls=FakeKite, run=sh, ls=sh.ls)
    srv = serve.make_server(host, 0, pages=pages, human_root=tmp / "human", need_login=None if ts else False,
                            behind_tailscale_serve=ts, env_file=env, kite_ls=sh.ls, kite_finish=finish)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def _call(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    return r.status, r.read().decode(), dict(r.getheaders())


def test_the_phone_login_through_the_dashboard():
    from dashboard import serve
    tmp, sh = Path(tempfile.mkdtemp()), Shell()
    srv, port = _server(tmp, sh)
    log = io.StringIO()
    real_err, sys.stderr = sys.stderr, log
    try:
        code, body, h = _call(port, "GET", "/login")
        assert code == 200 and "Log in at Zerodha" in body and kw.login_url(KEY).replace("&", "&amp;") in body
        assert "form-action 'self'" in h["Content-Security-Policy"] and h["Cache-Control"] == "no-store"
        code, body, _ = _call(port, "GET", f"/kite/callback?action=login&type=login&status=success&request_token={CODE}")
        assert code == 200 and "Zerodha logged you in" in body and f"value='{CODE}'" in body
        assert "autocomplete=current-password" in body and "autocomplete=username" in body
        code, body, _ = _call(port, "GET", "/kite/callback?status=cancelled")
        assert "did not log you in" in body and "cancelled" in body
        form = urlencode({"address": CODE, "username": KEY, "secret": SECRET})
        good = {"Content-Type": "application/x-www-form-urlencoded", "Origin": f"http://127.0.0.1:{port}"}
        # another site posting through the holder's browser: refused, Zerodha never asked
        n = len(FakeKite.calls)
        for bad in ({**good, "Origin": "https://evil.example"}, {k: v for k, v in good.items() if k != "Origin"},
                    {**good, "Sec-Fetch-Site": "cross-site"}):
            assert _call(port, "POST", "/kite/login", form, bad)[0] == 403
        assert _call(port, "POST", "/kite/login", form, {**good, "Content-Type": "application/json"})[0] == 415
        assert _call(port, "POST", "/kite/login", "x" * 5000, good)[0] == 413
        assert len(FakeKite.calls) == n
        # a wrong secret: the same code is asked for again, with the reason
        code, body, _ = _call(port, "POST", "/kite/login", urlencode({"address": CODE, "secret": "nope"}), good)
        assert code == 400 and "does not match" in body and f"value='{CODE}'" in body and "nope" not in body
        # the right one: logged in, runners up; the page shows neither the token nor the secret
        code, body, _ = _call(port, "POST", "/kite/login", form, good)
        assert code == 200 and "Logged in at" in body and "fno-explore, fno-v" in body
        assert TOKEN not in body and SECRET not in body
        assert "Already logged in" in _call(port, "GET", "/login")[1]
        assert sh.envs[-1]["KITE_ACCESS_TOKEN"] == TOKEN
    finally:
        sys.stderr = real_err
        srv.shutdown()
    text = log.getvalue()
    assert "/kite/callback?..." in text and CODE not in text and SECRET not in text and TOKEN not in text, text
    assert serve._SCRUB.sub(lambda m: (m.group(1) + "?...") if m.group(1) else "request_token=...",
                            "x request_token=AbC123 y") == "x request_token=... y"


def test_tailscales_https_door_lets_in_only_what_came_through_it():
    from dashboard import serve
    tmp, sh = Path(tempfile.mkdtemp()), Shell()
    try:
        serve.make_server("100.64.0.9", 0, pages=tmp, behind_tailscale_serve=True)
        raise AssertionError("the door opened on another address")
    except ValueError:
        pass
    srv, port = _server(tmp, sh, ts=True)
    try:
        assert srv.RequestHandlerClass.func.need_login is False
        assert _call(port, "GET", "/index.html")[0] == 403                       # not through Tailscale: closed
        assert _call(port, "GET", "/login", headers={serve.LOGIN_HEADER: "me@gmail.com"})[0] == 403
        code, body, _ = _call(port, "GET", "/login", headers={serve.TS_HEADER: "holder@github"})
        assert code == 200 and "Log in at Zerodha" in body
    finally:
        srv.shutdown()


def test_morning_and_the_phone_login_share_the_days_start():
    morning = (REPO / "deploy" / "morning.sh").read_text()
    start = (REPO / "deploy" / "start_day.sh").read_text()
    assert 'deploy/start_day.sh "$@"' in morning and "deploy/fno_day.sh" not in morning.split("main() {")[1].split("}")[0]
    for job in ("deploy/fno_day.sh", "save_expiring_options.py", "trading.fno.rehearsal", "trading.fno.expiry_paper",
                "sample_spreads.py", "record_context.py"):
        assert job in start, job
    assert "KITE_ACCESS_TOKEN:?" in start and 'export KITE_API_KEY="$key" KITE_ACCESS_TOKEN="$tok"' in start
    src = (REPO / "tools" / "kite_web.py").read_text()
    for call in ("place_order", "modify_order", "cancel_order", "exit_order", "place_gtt", "open(", "write_text"):
        assert call not in src.split("def start_day")[0], call                  # no order, no file before the start
    assert "TOTP" not in src.replace("never reads a TOTP seed", "")


def test_a_running_process_restarts_only_on_new_code_that_imports():
    from tools.selfupdate import Watcher, clean_env, command
    t, v, ok, logs = [0.0], ["aaa1111"], [True], []
    w = Watcher("x", version_fn=lambda: v[0], imports_fn=lambda m: ok[0], log=logs.append, every_s=60,
                clock=lambda: t[0])
    assert not w.due()
    t[0], v[0] = 61, "aaa1111"
    assert not w.due()                                                           # same code
    t[0], v[0], ok[0] = 130, "bbb2222", False
    assert not w.due() and "does not import" in logs[-1]                         # broken new code: keep the old
    t[0] = 200
    assert not w.due() and len(logs) == 1                                        # said once
    t[0], v[0], ok[0] = 300, "ccc3333", True
    assert w.due() and "restarting" in logs[-1]
    import os
    os.environ["TELEGRAM_BOT_TOKEN"] = "123:x"
    try:
        assert "TELEGRAM_BOT_TOKEN" not in clean_env() and "PATH" in clean_env()
    finally:
        del os.environ["TELEGRAM_BOT_TOKEN"]
    cmd = command(["tools/telegram_alert.py", "--run"])
    assert cmd[1:] == ["-u", "tools/telegram_alert.py", "--run", "--reloaded"]
    assert command(cmd[2:])[1:] == cmd[1:]                                       # marked once


if __name__ == "__main__":
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
        except Exception:
            failed += 1
            print(f"  FAIL  {fn.__name__}")
            traceback.print_exc()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)

#!/usr/bin/env python3
"""
Today's Kite login from the phone, through the dashboard (dashboard/serve.py): no laptop, no AWS console, no terminal.

    GET  /login          Zerodha's login button, and whether today's runners are already up
    GET  /kite/callback  where Zerodha sends the phone back after the password and 2FA (the Kite app's redirect URL,
                         once the dashboard has an https address: TRADING.md, "Log in from the phone")
    POST /kite/login     the login code and the API secret, typed or filled in by the phone's password manager

The rules are `morning`'s (tools/kite_session.py). The exchange requires a person to log in by hand once a day, and
this keeps that person: it never logs in for anyone, never sees the password or a 2FA code (those are typed into
Zerodha's own page), never reads a TOTP seed, and never stores the API secret or the day's token. Neither is written
to disk, a log or a page. The secret is used for one call and dropped; the token goes only into the environment of
deploy/start_day.sh, which starts the same paper runners `morning` starts. Paper only: nothing here or there can
place an order.
"""

from __future__ import annotations

import html
import os
import re
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

REPO = Path(__file__).resolve().parents[1]
ENV_FILE = Path(os.environ.get("NSE_TRADER_ENV") or Path.home() / ".config" / "nse-trader" / "env")
RUNNERS = ("fno-explore", "fno-v")
KITE_LOGIN = "https://kite.zerodha.com/connect/login"
CODE = re.compile(r"[A-Za-z0-9]{8,64}")
PULL_S, START_S = 45, 180
_busy = threading.Lock()                       # one login at a time; dashboard/serve.py waits on it before a restart


class LoginError(Exception):
    """A login that did not finish. Its text is shown on the page: it never holds the secret or a token.
    keep_code: the login code is still good (only the secret was wrong or missing), so the page asks again for it."""

    def __init__(self, msg: str, keep_code: bool = False):
        super().__init__(msg)
        self.keep_code = keep_code


def api_key(env_file: Path | None = None) -> str:
    """KITE_API_KEY from the server's environment file. Not a secret: it is in every login link."""
    try:
        lines = (env_file or ENV_FILE).read_text().splitlines()
    except OSError:
        return ""
    got = [ln.split("=", 1)[1].strip().strip("'\"") for ln in lines
           if re.match(r"^\s*(export\s+)?KITE_API_KEY=", ln)]
    return got[-1] if got and CODE.fullmatch(got[-1]) else ""


def login_url(key: str) -> str:
    return f"{KITE_LOGIN}?{urlencode({'v': 3, 'api_key': key})}"


def _tmux_ls() -> str:
    try:
        r = subprocess.run(["tmux", "ls", "-F", "#S"], capture_output=True, text=True, timeout=10,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def running(ls=_tmux_ls) -> list[str]:
    """Today's paper runners that are up. `morning` stops when they are: a second login can cut them off."""
    names = set(ls().split())
    return [s for s in RUNNERS if s in names]


def code_from(text: str, key: str) -> str:
    """The login code from what came back: the code itself, or the whole address of the page Zerodha landed on."""
    from tools.kite_session import not_a_request_token, request_token_from
    code = request_token_from((text or "").strip())
    why = not_a_request_token(code, key)
    if why:
        raise LoginError(why.replace("Paste the address", "Paste the whole address"))
    if not CODE.fullmatch(code):
        raise LoginError("That is not a login code. Copy the whole address of the page Zerodha left you on "
                         "(it has request_token= in it) and paste it.")
    return code


def exchange(key: str, code: str, secret: str, kite_cls=None) -> str:
    """The day's access token for this login code and API secret. The secret is used for this one call."""
    if kite_cls is None:
        from kiteconnect import KiteConnect as kite_cls
    try:
        data = kite_cls(api_key=key).generate_session(code, api_secret=secret)
    except Exception as exc:                                # Zerodha's errors name the problem, never the secret
        said = str(exc).replace(secret, "***").replace(code, "***")[:120] if secret else str(exc)[:120]
        low = said.lower()
        if "checksum" in low:
            raise LoginError("That API secret does not match this Kite app. Check it and send again: the login code "
                             "still works for a few minutes.", keep_code=True) from None
        if "expired" in low or "invalid" in low:
            raise LoginError("This login code is used up or too old. Tap Log in again.") from None
        raise LoginError(f"Zerodha did not finish the login: {said or type(exc).__name__}") from None
    token = (data or {}).get("access_token") or ""
    if not token:
        raise LoginError("Zerodha answered without a token. Tap Log in again.")
    return token


def start_day(key: str, token: str, repo: Path = REPO, run=subprocess.run, env_file: Path | None = None,
              day: str | None = None) -> None:
    """`morning`'s start after its login: update the code, then deploy/start_day.sh with the day's login in its
    environment only (never an argument, a file or the log)."""
    from market.config import IST
    day = day or datetime.now(IST).date().isoformat()
    (repo / "logs").mkdir(exist_ok=True)
    keep = ("HOME", "PATH", "LANG", "LC_ALL", "USER", "LOGNAME", "SHELL", "TZ")
    base = {k: v for k, v in os.environ.items() if k in keep}
    base.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    base["NSE_TRADER_ENV"] = str(env_file or ENV_FILE)
    with open(repo / "logs" / f"start-day-{day}.log", "a") as log:
        log.write(f"--- phone login at {datetime.now(IST):%H:%M:%S} IST\n")
        log.flush()
        try:
            run(["git", "pull", "-q", "--ff-only"], cwd=repo, env=base, stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, timeout=PULL_S, check=False)
        except (OSError, subprocess.SubprocessError):
            log.write("(could not update the code; carrying on with what is here)\n")
            log.flush()
        env = {**base, "PYTHONPATH": ".", "KITE_API_KEY": key, "KITE_ACCESS_TOKEN": token}
        try:
            r = run(["bash", "deploy/start_day.sh"], cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT, timeout=START_S, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise LoginError(f"Logged in, but the runners did not start ({type(exc).__name__}): "
                             f"see logs/start-day-{day}.log.") from None
    if r.returncode != 0:
        raise LoginError(f"Logged in, but the runners did not start: see logs/start-day-{day}.log on the server.")


def finish(text: str, secret: str, env_file: Path | None = None, repo: Path = REPO, kite_cls=None,
           run=subprocess.run, ls=_tmux_ls, now: datetime | None = None) -> dict:
    """The login after Zerodha's page: the code (or the address it came in), the API secret, then the runners.
    Returns what is running; raises LoginError with the reason for the page."""
    from market.config import IST
    if not _busy.acquire(blocking=False):
        raise LoginError("A login is already finishing. Wait a few seconds, then reload this page.")
    try:
        up = running(ls)
        if up:
            raise LoginError(f"Already logged in today ({', '.join(up)} running). Nothing to do: "
                             "a second login could cut them off.")
        key = api_key(env_file)
        if not key:
            raise LoginError("The server has no KITE_API_KEY in its environment file yet "
                             "(TRADING.md, \"Log in from the phone\", step 1).")
        code = code_from(text, key)
        if not (secret or "").strip():
            raise LoginError("Type or fill in the API secret.", keep_code=True)
        token = exchange(key, code, secret.strip(), kite_cls)
        secret = ""                                             # noqa: F841 - drop the reference
        try:
            start_day(key, token, repo, run, env_file)
        finally:
            token = ""                                          # noqa: F841
        when = (now or datetime.now(IST)).astimezone(IST)
        return {"ok": True, "at": f"{when:%H:%M}", "running": running(ls)}
    finally:
        _busy.release()


def wait_idle(timeout: float = 300.0) -> bool:
    """Hold the login lock (for a restart of the server): True once no login is finishing."""
    return _busy.acquire(timeout=timeout)


# ---- the pages ------------------------------------------------------------------------------------------------

STYLE = ("body{font:16px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#0f1115;"
         "color:#e8e8e8}main{max-width:30rem;margin:0 auto;padding:1.2rem}h1{font-size:1.25rem;margin:.2rem 0 1rem}"
         "p{margin:.6rem 0}.ok{color:#7ddc8b}.bad{color:#ff8a80}.dim{color:#9aa0a6;font-size:.9rem}"
         "label{display:block;margin:.8rem 0 .25rem;color:#c7c7c7}input{box-sizing:border-box;width:100%;"
         "font:inherit;padding:.65rem;border-radius:.5rem;border:1px solid #3a3f47;background:#181b21;color:#fff}"
         "a.btn,button{display:block;box-sizing:border-box;width:100%;text-align:center;margin:1rem 0 .4rem;"
         "padding:.85rem;border-radius:.6rem;border:0;background:#2f6fed;color:#fff;font:600 1.05rem system-ui,"
         "sans-serif;text-decoration:none}details{margin-top:1.2rem}summary{color:#9aa0a6}")


def page(title: str, body: str) -> bytes:
    return (f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport "
            f"content='width=device-width,initial-scale=1'><meta name=robots content=noindex><title>"
            f"{html.escape(title)}</title><style>{STYLE}</style></head><body><main><h1>{html.escape(title)}</h1>"
            f"{body}<p class=dim><a href=/ style='color:#9aa0a6'>dashboard</a></p></main></body></html>").encode()


def secret_fields(key: str) -> str:
    """The API key (shown, not secret) and the secret, named so a password manager saves and fills the pair."""
    return (f"<label for=u>Kite API key</label><input id=u name=username autocomplete=username "
            f"value='{html.escape(key, quote=True)}' readonly>"
            "<label for=s>API secret</label><input id=s name=secret type=password autocomplete=current-password "
            "required autofocus><p class=dim>Filled in by your phone's password manager after the first time. "
            "Used once for today's login, never kept.</p>")


def login_page(key: str, up: list[str], error: str = "") -> bytes:
    if up:
        return page("Logged in today", f"<p class=ok>Already logged in: {html.escape(', '.join(up))} running "
                                       "(paper). Nothing to do.</p>")
    if not key:
        return page("Today's login", "<p class=bad>The server has no KITE_API_KEY in its environment file yet: "
                                     "TRADING.md, \"Log in from the phone\", step 1.</p>")
    err = f"<p class=bad>{html.escape(error)}</p>" if error else ""
    return page("Today's login", (
        f"{err}<p>Not logged in yet today. Zerodha's own page asks for your password and 2FA; the server never "
        f"sees them.</p><a class=btn href='{html.escape(login_url(key), quote=True)}' rel=noreferrer>"
        "Log in at Zerodha</a><p class=dim>Then Zerodha brings you back here by itself (once its redirect URL is "
        "this dashboard's https address).</p>"
        "<details><summary>Zerodha left you on a page that does not load?</summary>"
        "<form method=post action=/kite/login><p>Copy that page's whole address (tap the address bar, then copy), "
        "come back here and paste it:</p><label for=a>Address after login</label><input id=a name=address "
        "autocomplete=off required>" + secret_fields(key) + "<button>Finish today's login</button></form></details>"))


def callback_page(key: str, code: str, up: list[str], error: str = "", status: str = "success") -> bytes:
    if up:
        return login_page(key, up)
    if status not in ("success", "") or not code:
        return page("Not logged in", f"<p class=bad>Zerodha did not log you in"
                                     f"{' (it said: ' + html.escape(status[:40]) + ')' if status else ''}. "
                                     "</p><a class=btn href=/login>Try again</a>")
    err = f"<p class=bad>{html.escape(error)}</p>" if error else ""
    return page("Finish today's login", (
        f"{err}<p class=ok>Zerodha logged you in.</p><form method=post action=/kite/login>"
        f"<input type=hidden name=address value='{html.escape(code, quote=True)}'>" + secret_fields(key) +
        "<button>Finish today's login</button></form>"))


def done_page(res: dict) -> bytes:
    up = ", ".join(res.get("running") or []) or "starting"
    return page("Logged in", f"<p class=ok>Logged in at {html.escape(res.get('at', ''))} IST. Paper runners: "
                             f"{html.escape(up)}.</p><p>The day's other jobs start by themselves (on an expiry day: "
                             "the practice ticket at 13:00, the option saving, the spread samples). Nothing real is "
                             "traded. You can close this page.</p>")

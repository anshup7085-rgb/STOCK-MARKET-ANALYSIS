#!/usr/bin/env python3
"""
Telegram alerts for the practice ticket (trading/fno/rehearsal.py), so 13:00 on a SENSEX Thursday is not missed.

    PYTHONPATH=. .venv/bin/python tools/telegram_alert.py --setup   # once: finds your chat id, sends a test
    deploy/telegram.sh                                             # after each server restart: asks for the
                                                                   # token (hidden), then runs for weeks

What it sends, and when (IST). Nothing else:
    12:30   on a SENSEX expiry day, if `morning` has not run: run it before 13:00 for the ticket
    16:00   the same day, if it still has not: the SENSEX forward test needs a login before the day ends
    12:55   once the practice run is waiting for 13:00: open the dashboard
    13:00   the ticket: the line to type, and the time it closes
    13:02   if the ticket is still not confirmed: 60 seconds left
    after   the practice result (not confirmed, would not have filled, or closed with its paper net)
    ~16:00  on every trading day, the evening report's short text once tools/evening_report.py has built it
            (state/reports/YYYY-MM-DD.json), with the link to its page
A message carries the strike and the line to type, never the account's margin or balance.

The bot token is typed by the holder in their own shell (deploy/telegram.sh) and held only in this process's
memory: never written to disk, never logged, never given to the Kite runners, and this process never gets the Kite
login. TELEGRAM_CHAT_ID (not a secret) and DASHBOARD_URL (optional) come from the server's environment file. This
confirms nothing: confirmation stays on the dashboard, behind its login. Every send is journaled in
state/rehearsal/telegram.jsonl (hash-chained: TG_SENT with the time it went out, TG_FAILED with why), so the time
from the alert to the confirmation is measured.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import time as _time
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from market.config import IST                                   # noqa: E402
from trading.fno import rehearsal                               # noqa: E402

OUT = rehearsal.OUT
REPORTS = REPO / "state" / "reports"
REPORT_UNTIL = time(23, 30)
API = "https://api.telegram.org"
POLL_S, RETRY_S = 5, 30
LOGIN_FIRST, LOGIN_SECOND = (time(12, 30), time(13, 0)), (time(16, 0), time(23, 30))
HEADS_UP = (time(12, 55), time(13, 0))
LAST_MINUTE_S = 60


class AlertError(RuntimeError):
    """A send that did not go through. Its text never holds the token."""


def _call(token: str, method: str, body: dict | None = None, urlopen=urllib.request.urlopen, timeout: float = 15):
    req = urllib.request.Request(f"{API}/bot{token}/{method}", data=json.dumps(body or {}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=timeout) as r:
            got = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:                       # its URL holds the token: keep only the code
        hint = {401: " (the token is wrong)", 400: " (the chat id is wrong, or you have not pressed Start in the bot)",
                403: " (the bot was blocked in Telegram)"}.get(exc.code, "")
        raise AlertError(f"Telegram said HTTP {exc.code}{hint}") from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise AlertError(f"could not reach Telegram ({type(exc).__name__})") from None
    if not got.get("ok"):
        raise AlertError(f"Telegram refused it: {str(got.get('description'))[:80].replace(token, '***')}")
    return got.get("result")


def sender(token: str, chat_id: str, urlopen=urllib.request.urlopen):
    def send(text: str) -> None:
        _call(token, "sendMessage", {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}, urlopen)
    return send


def is_sensex_day(day: date, cal=None) -> bool:
    from brain import events
    return any("SENSEX weekly expiry" in e.event for e in events.expiries(day, day, cal))


def _marker(root: Path, day: date) -> dict | None:
    try:
        m = json.loads((root / "today.json").read_text())
    except (OSError, ValueError):
        return None
    return m if m.get("day") == day.isoformat() else None


def _result(root: Path, day: date) -> str | None:
    from trading.journal import Journal
    p = root / "journal.jsonl"
    if not p.exists():
        return None
    recs = [r for r in Journal(p, "rehearsal").records(("RH_UNCONFIRMED", "RH_NOT_FILLED", "RH_EXIT"))
            if r["asof"] == day.isoformat()]
    if not recs:
        return None
    r = recs[-1]
    if r["type"] == "RH_UNCONFIRMED":
        return "Practice: the ticket was not confirmed within 3 minutes, so no trade today. That is a result too."
    if r["type"] == "RH_NOT_FILLED":
        return "Practice: confirmed, but a bid had fallen below the ticket's floor: the sale would not have filled."
    p = r["payload"]
    how = f"at the stop, {p['exit_at'][11:16]}" if p.get("reason") == "stop" else "at 15:15"
    return f"Practice trade closed {how}: net Rs{p['net']:+,.0f} on paper. No order was sent."


def _report(reports: Path | None, day: date) -> str | None:
    if reports is None:
        return None
    try:
        return json.loads((reports / f"{day.isoformat()}.json").read_text()).get("telegram") or None
    except (OSError, ValueError):
        return None


def due(now: datetime, root: Path = OUT, cal=None, link: str = "", sensex: bool | None = None,
        reports: Path | None = None) -> list[tuple[str, str]]:
    """The messages that should have gone out by `now`, each with a key that makes it go out once."""
    day, t = now.date(), now.time()
    d = day.isoformat()
    tail = f"\n{link}" if link else ""
    out = []
    marker = _marker(root, day)
    if sensex is None:
        sensex = is_sensex_day(day, cal)
    if sensex and marker is None:
        if LOGIN_FIRST[0] <= t < LOGIN_FIRST[1]:
            out.append((f"{d}:login-1", "SENSEX expiry today and `morning` has not run. "
                                       "Run it before 13:00 for the practice ticket."))
        if LOGIN_SECOND[0] <= t < LOGIN_SECOND[1]:
            out.append((f"{d}:login-2", "SENSEX expiry today, and still no login. Run `morning` before the day ends: "
                                       "the SENSEX forward test saves today's options with it."))
    if marker and marker.get("ticket") and HEADS_UP[0] <= t < HEADS_UP[1]:
        out.append((f"{d}:heads-up", "Practice ticket at 13:00, in a few minutes. Open the dashboard now." + tail))
    for tk in rehearsal.pending(root, now):
        ends = datetime.fromisoformat(tk["expires_at"])
        out.append((f"{tk['id']}:ticket", f"PRACTICE ticket. On the dashboard, type this by {ends:%H:%M:%S}:\n"
                                          f"{tk['phrase']}\nNo real order is sent." + tail))
        if (ends - now).total_seconds() <= LAST_MINUTE_S:
            out.append((f"{tk['id']}:last-minute", f"60 seconds left to confirm. Type: {tk['phrase']}" + tail))
    res = _result(root, day)
    if res:
        out.append((f"{d}:result", res))
    rep = _report(reports, day) if t < REPORT_UNTIL else None
    if rep:
        out.append((f"{d}:report", rep + (f"\n{link.rstrip('/')}/report.html" if link else "")))
    return out


class Notifier:
    def __init__(self, send, root: Path = OUT, cal=None, link: str = "", log=print, reports: Path | None = None):
        from trading.journal import Journal
        self.send, self.root, self.cal, self.link, self.log, self.reports = send, root, cal, link, log, reports
        self.j = Journal(root / "telegram.jsonl", "telegram")
        self.sent = {r["payload"]["key"] for r in self.j.records(("TG_SENT",))}
        self.retry_at: dict[str, datetime] = {}
        self._day: tuple[date, bool] | None = None

    def _sensex(self, day: date) -> bool:
        if not self._day or self._day[0] != day:
            self._day = (day, is_sensex_day(day, self.cal))
        return self._day[1]

    def step(self, now: datetime) -> list[str]:
        went = []
        for key, text in due(now, self.root, self.cal, self.link, self._sensex(now.date()), self.reports):
            if key in self.sent or self.retry_at.get(key, now) > now:
                continue
            try:
                self.send(text)
            except AlertError as exc:
                self.retry_at[key] = now + timedelta(seconds=RETRY_S)
                self.j.append("TG_FAILED", asof=now.date().isoformat(), key=key, why=str(exc))
                self.log(f"telegram: {key} not sent ({exc}); retrying in {RETRY_S} s")
                continue
            self.sent.add(key)
            self.j.append("TG_SENT", asof=now.date().isoformat(), key=key, at=now.isoformat(timespec="seconds"),
                          text=text)
            self.log(f"telegram: sent {key}")
            went.append(key)
        return went


def run(send, now_fn=lambda: datetime.now(IST), sleep=_time.sleep, root: Path = OUT, cal=None, link: str = "",
        log=print, until: datetime | None = None, reports: Path | None = None) -> None:
    n = Notifier(send, root, cal, link, log, reports)
    while until is None or now_fn() < until:
        n.step(now_fn())
        sleep(POLL_S)


def setup(token: str, env_file: Path, urlopen=urllib.request.urlopen, log=print) -> str | None:
    """Find the private chat that pressed Start in the bot, keep its id in the environment file, send a test."""
    updates = _call(token, "getUpdates", {}, urlopen) or []
    chats = {}
    for u in updates:
        c = (u.get("message") or {}).get("chat") or {}
        if c.get("type") == "private" and c.get("id") is not None:
            chats[str(c["id"])] = c.get("first_name") or c.get("username") or ""
    if len(chats) != 1:
        log("found no chat: open your bot in Telegram, press Start (or send it any message), then run this again"
            if not chats else f"more than one person has written to this bot ({len(chats)}): make a new bot with "
            "BotFather and use only that one")
        return None
    chat_id, name = next(iter(chats.items()))
    sender(token, chat_id, urlopen)("Market Lab: this chat will get the practice ticket alerts. No reply needed.")
    text = env_file.read_text() if env_file.exists() else ""
    lines = text.splitlines()
    have = [ln.split("=", 1)[1].strip() for ln in lines if ln.strip().startswith("TELEGRAM_CHAT_ID=")]
    if have and have[-1] != chat_id:
        log(f"{env_file} already has TELEGRAM_CHAT_ID={have[-1]}; this bot's chat is {chat_id}. Change it by hand.")
    elif not have:
        env_file.parent.mkdir(parents=True, exist_ok=True)
        with env_file.open("a") as fh:
            fh.write(("" if not text or text.endswith("\n") else "\n") + f"TELEGRAM_CHAT_ID={chat_id}\n")
        log(f"kept TELEGRAM_CHAT_ID={chat_id} in {env_file} (a chat id is not a secret)")
    log(f"test message sent to {name or 'your chat'}. Next: deploy/telegram.sh, and paste the token there")
    return chat_id


def _token() -> str:
    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    return tok or getpass.getpass("Telegram bot token (hidden as you paste it; then Enter): ").strip()


def main() -> int:
    if "--setup" in sys.argv:
        env_file = Path(os.environ.get("NSE_TRADER_ENV") or Path.home() / ".config" / "nse-trader" / "env")
        try:
            return 0 if setup(_token(), env_file) else 1
        except AlertError as exc:
            print(f"setup failed: {exc}")
            return 1
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not chat:
        print("TELEGRAM_CHAT_ID is not set: run `tools/telegram_alert.py --setup` first (TRADING.md, Alerts)")
        return 2
    send = sender(_token(), chat)
    try:
        send("Market Lab alerts are on. On SENSEX Thursdays the 13:00 practice ticket comes here, "
             "and the evening report every trading day after the close.")
    except AlertError as exc:
        print(f"could not send the first message: {exc}")
        return 1
    if "--test" in sys.argv:
        print("test message sent")
        return 0
    from market.calendar import load_calendar
    print(f"telegram alerts running from {datetime.now(IST):%Y-%m-%d %H:%M:%S} IST", flush=True)
    run(send, cal=load_calendar(), link=os.environ.get("DASHBOARD_URL", "").strip(), reports=REPORTS)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""
tools/telegram_alert.py on a fake clock and a fake Telegram: on a SENSEX Thursday it sends the heads-up at 12:55,
the practice ticket the moment it appears, a last-minute reminder, and the result, each once (a restart does not
send again); it reminds to log in when `morning` has not run, and says nothing on other days; a failed send is
journaled and retried; no message carries the account's margin; and the token never reaches a log, an error or
the journal.
Run: PYTHONPATH=. python tests/test_telegram_alert.py
"""

from __future__ import annotations

import io
import json
import tempfile
import urllib.error
from datetime import date, datetime
from pathlib import Path

from tests.test_expiry_paper import Clock
from tests.test_rehearsal import MarginKite
from tools import telegram_alert as tg
from trading.fno import rehearsal as rh
from trading.journal import Journal

TOKEN = "123456:SECRET-test-token"


def _keys(root):
    return [r["payload"]["key"] for r in Journal(root / "telegram.jsonl", "telegram").records(("TG_SENT",))]


def test_a_practice_thursday_alerts_heads_up_ticket_reminder_and_result_once():
    c, out = Clock(9, 30), Path(tempfile.mkdtemp())
    got = []
    n = tg.Notifier(got.append, out, link="https://dash.example", log=lambda *a: None)
    real_sleep = c.sleep

    def sleep(s):                                   # the alerter looks every 5 s while the practice run waits
        end = c.t.timestamp() + s
        while c.t.timestamp() < end:
            real_sleep(min(5, end - c.t.timestamp()))
            n.step(c.now())
            tickets = rh.pending(out, c.now())
            if tickets and (c.now() - datetime.fromisoformat(tickets[0]["created_at"])).total_seconds() >= 150:
                rh.answer(tickets[0]["id"], tickets[0]["phrase"], "holder@test", out, c.now())

    res = rh.run(MarginKite(c), c.now, sleep, out, log=lambda *a: None)
    n.step(c.now())
    assert res["result"] == "time"
    keys = _keys(out)
    assert keys == ["2026-12-10:heads-up", "20261210-SENSEX-85000:ticket", "20261210-SENSEX-85000:last-minute",
                    "2026-12-10:result"], keys
    sent = {r["payload"]["key"]: r["payload"] for r in Journal(out / "telegram.jsonl", "telegram").records()}
    assert sent["2026-12-10:heads-up"]["at"][11:16] == "12:55"
    assert "13:00:0" in sent["20261210-SENSEX-85000:ticket"]["at"]          # within one look of the ticket
    assert "SELL 1 SENSEX 85000 STRADDLE" in got[1] and "https://dash.example" in got[1] and "13:03:00" in got[1]
    assert got[3].startswith("Practice trade closed at 15:15") and "on paper" in got[3]
    for text in got:                                                        # never the account's money
        assert "available" not in text and "margin" not in text.lower() and "50,000" not in text
    assert json.loads((out / "today.json").read_text())["ticket"] is True
    # a restart sends nothing again
    again = []
    assert tg.Notifier(again.append, out, log=lambda *a: None).step(c.now()) == [] and again == []


def test_it_reminds_to_log_in_on_a_sensex_day_only():
    out = Path(tempfile.mkdtemp())
    thu = lambda h, m: Clock(h, m).now()                                     # noqa: E731 - Thu 10 Dec 2026
    assert [k for k, _ in tg.due(thu(8, 44), out)] == []
    assert [k for k, _ in tg.due(thu(8, 46), out)] == ["2026-12-10:login-0"]
    assert [k for k, _ in tg.due(thu(12, 29), out)] == ["2026-12-10:login-0"]
    assert [k for k, _ in tg.due(thu(12, 31), out)] == ["2026-12-10:login-1"]
    for t in (thu(8, 46), thu(12, 31), thu(16, 5)):                          # each carries the phone login link
        (_, text), = tg.due(t, out, link="https://dash.example/")
        assert "https://dash.example/login" in text, text
        (_, text), = tg.due(t, out)
        assert "Run `morning`" in text and "/login" not in text
    assert [k for k, _ in tg.due(thu(14, 0), out)] == []
    assert [k for k, _ in tg.due(thu(16, 5), out)] == ["2026-12-10:login-2"]
    tue = thu(12, 31).replace(day=8)
    assert tg.due(tue, out) == []                                            # NIFTY's Tuesday: not this alert's
    rh.mark_today(out, date(2026, 12, 10), None, "started")                  # morning ran: no reminder
    assert tg.due(thu(12, 31), out) == [] and tg.due(thu(16, 5), out) == []
    rh.mark_today(out, date(2026, 12, 10), False, "started after 13:01")    # and no heads-up without a ticket
    assert tg.due(thu(12, 56), out) == []


def test_it_answers_the_holders_chat_only_and_only_reads():
    out, reports = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    (reports / "2026-12-09.json").write_text(json.dumps({"telegram": "Dip bought on a small day."}))
    now = Clock(14, 0).now()                                                  # between the day's reminders
    inbox, got, ran = [], [], []

    def status():
        ran.append(1)
        return "status at 2026-12-10 20:00 (server time)"
    n = tg.Notifier(got.append, out, link="https://dash.example", log=lambda *a: None, reports=reports,
                    poll=lambda: [inbox.pop(0)] if inbox else [], status=status)
    ts = int(now.timestamp())
    from datetime import timedelta
    for text in ("/status@market_lab_bot", "status", "login", "morning", "report", "sell everything"):
        inbox.append((ts, text))
        n.step(now)
        now += timedelta(seconds=11)                                         # it looks every 10 s
    assert got[0].startswith("status at") and len(ran) == 1                    # a status again within 30 s: no
    assert "https://dash.example/login" in got[1] and got[1] == got[2]         # "morning" is read as login
    assert got[3].startswith("Evening report of 2026-12-09:") and "report.html" in got[3]
    assert got[4] == tg.HELP and "cannot trade" in got[4]                      # anything else: what it can do
    assert len(got) == 5
    replies = [r["payload"]["command"] for r in Journal(out / "telegram.jsonl", "telegram").records(("TG_REPLY",))]
    assert replies == ["status", "login", "login", "report", "help"]
    inbox.append((ts - 3600, "status"))                                        # sent an hour ago, while down
    n.step(now.replace(minute=5))
    assert len(got) == 5

    def api(req, timeout):                                                     # the real poller drops other chats
        body = json.loads(req.data)
        assert body["offset"] in (0, 13)
        return io.BytesIO(json.dumps({"ok": True, "result": [
            {"update_id": 11, "message": {"chat": {"id": 42}, "date": ts, "text": "status"}},
            {"update_id": 12, "message": {"chat": {"id": 999}, "date": ts, "text": "status"}},
            {"update_id": 12, "message": {"chat": {"id": 42}, "date": ts}}]}).encode())
    poll = tg.poller(TOKEN, "42", urlopen=api)
    assert poll() == [(ts, "status")]
    poll()                                                                     # and asks past what it has read
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        import subprocess
        return subprocess.CompletedProcess(cmd, 0, stdout="x" * 5000, stderr="")
    import os
    os.environ["TELEGRAM_BOT_TOKEN"] = TOKEN
    try:
        text = tg.server_status(run=fake_run)
    finally:
        del os.environ["TELEGRAM_BOT_TOKEN"]
    assert "TELEGRAM_BOT_TOKEN" not in seen["env"] and len(text) < 4096 and "cut" in text


def test_new_code_restarts_the_alerts_in_the_same_process():
    class Done(Exception):
        pass

    class W:
        looks = 0

        def due(self):
            W.looks += 1
            return W.looks == 3

        def restart(self):
            raise Done()
    c = Clock(10, 0)
    try:
        tg.run(lambda t: None, now_fn=c.now, sleep=c.sleep, root=Path(tempfile.mkdtemp()), log=lambda *a: None,
               watcher=W())
        raise AssertionError("did not restart")
    except Done:
        assert W.looks == 3
    src = (Path(__file__).resolve().parents[1] / "tools" / "telegram_alert.py").read_text()
    assert '"--reloaded" not in sys.argv' in src                              # no hello again on a restart


def test_a_failed_send_is_journaled_and_retried():
    out = Path(tempfile.mkdtemp())
    tries = []

    def flaky(text):
        tries.append(text)
        if len(tries) == 1:
            raise tg.AlertError("could not reach Telegram (URLError)")

    n = tg.Notifier(flaky, out, log=lambda *a: None)
    t = Clock(12, 31).now()
    assert n.step(t) == []
    assert n.step(t.replace(second=10)) == []                                # waits 30 s before trying again
    assert n.step(t.replace(minute=32)) == ["2026-12-10:login-1"]
    kinds = [r["type"] for r in Journal(out / "telegram.jsonl", "telegram").records()]
    assert kinds == ["TG_FAILED", "TG_SENT"] and len(tries) == 2


def test_the_token_never_reaches_an_error_or_the_journal():
    seen = {}

    def ok(req, timeout):
        seen["url"], seen["body"] = req.full_url, json.loads(req.data)
        return io.BytesIO(b'{"ok": true, "result": {"message_id": 1}}')

    tg.sender(TOKEN, "42", urlopen=ok)("hello")
    assert seen["url"] == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert seen["body"] == {"chat_id": "42", "text": "hello", "disable_web_page_preview": True}

    def refused(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    try:
        tg.sender(TOKEN, "42", urlopen=refused)("hello")
        raise AssertionError("must fail")
    except tg.AlertError as exc:
        assert TOKEN not in str(exc) and "SECRET" not in repr(exc) and "token is wrong" in str(exc)
        assert exc.__cause__ is None and exc.__suppress_context__

    def says_no(req, timeout):
        return io.BytesIO(json.dumps({"ok": False, "description": f"bad {TOKEN}"}).encode())

    try:
        tg.sender(TOKEN, "42", urlopen=says_no)("hello")
        raise AssertionError("must fail")
    except tg.AlertError as exc:
        assert TOKEN not in str(exc)

    out = Path(tempfile.mkdtemp())
    n = tg.Notifier(tg.sender(TOKEN, "42", urlopen=refused), out, log=lambda *a: None)
    n.step(Clock(12, 31).now())
    assert TOKEN not in (out / "telegram.jsonl").read_text() and "SECRET" not in (out / "telegram.jsonl").read_text()


def test_setup_finds_the_one_private_chat_and_keeps_its_id():
    env = Path(tempfile.mkdtemp()) / "env"
    env.write_text("KITE_API_KEY=abc\n")
    calls = []

    def api(req, timeout):
        method = req.full_url.rsplit("/", 1)[1]
        calls.append(method)
        if method == "getUpdates":
            return io.BytesIO(json.dumps({"ok": True, "result": [
                {"update_id": 1, "message": {"chat": {"id": 777, "type": "private", "first_name": "A"}}},
                {"update_id": 2, "message": {"chat": {"id": 777, "type": "private", "first_name": "A"}}}]}).encode())
        return io.BytesIO(b'{"ok": true}')

    assert tg.setup(TOKEN, env, urlopen=api, log=lambda *a: None) == "777"
    assert calls == ["getUpdates", "sendMessage"]
    assert env.read_text() == "KITE_API_KEY=abc\nTELEGRAM_CHAT_ID=777\n" and TOKEN not in env.read_text()
    tg.setup(TOKEN, env, urlopen=api, log=lambda *a: None)
    assert env.read_text().count("TELEGRAM_CHAT_ID") == 1

    def nobody(req, timeout):
        return io.BytesIO(b'{"ok": true, "result": []}')

    msgs = []
    assert tg.setup(TOKEN, Path(tempfile.mkdtemp()) / "env", urlopen=nobody, log=msgs.append) is None
    assert "press Start" in msgs[0]


def test_the_bot_token_is_refused_beside_the_kite_login_and_in_the_env_file():
    import os
    import subprocess

    from trading.fno import feeds
    os.environ["TELEGRAM_BOT_TOKEN"] = "x"
    try:
        feeds.refuse_secrets_in_env()
        raise AssertionError("must refuse")
    except Exception as exc:                                                 # noqa: BLE001
        assert "TELEGRAM_BOT_TOKEN" in str(exc)
    finally:
        del os.environ["TELEGRAM_BOT_TOKEN"]
    env = Path(tempfile.mkdtemp()) / "env"
    env.write_text("TELEGRAM_CHAT_ID=1\nTELEGRAM_BOT_TOKEN=x\n")
    repo = Path(__file__).resolve().parents[1]
    r = subprocess.run(["bash", "-c", f'. "{repo}/deploy/lib.sh"; forbidden_in "{env}"'], capture_output=True, text=True)
    assert r.returncode == 0 and "TELEGRAM_BOT_TOKEN" in r.stdout and "TELEGRAM_CHAT_ID" not in r.stdout
    script = (repo / "deploy" / "telegram.sh").read_text()
    assert "read -rs" in script and "unset KITE_ACCESS_TOKEN KITE_API_KEY" in script
    assert 'TELEGRAM_BOT_TOKEN="$tg" TELEGRAM_CHAT_ID' in script and "setsid nohup" in script


if __name__ == "__main__":
    import sys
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

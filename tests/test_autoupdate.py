"""
tools/autoupdate.py on real git repositories in a temporary folder (an origin, the server's checkout of it, and a
developer's clone) with a fake test runner. It updates only between 06:30 and 08:30 IST, and only to the commit whose
tests passed, checked out on its own; it holds back failing tests (once a day, unless a newer commit comes), a
rewritten history and a file changed by hand that the new code changes too; it waits while the runners, a login or
the setup run; it turns off for good once live trading is switched on, or with AUTO_UPDATE=off; one check at a time.
The real test runner gives a test no secret; every test file is on the server's list; Telegram says it once from
08:00 and the status shows it; the phone login no longer pulls; cron starts the check.
Run: PYTHONPATH=. python tests/test_autoupdate.py
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import tempfile
from datetime import date, datetime
from pathlib import Path

from market.config import IST
from tools import autoupdate as au

REPO = Path(__file__).resolve().parents[1]
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
AT = datetime(2026, 12, 28, 6, 45, tzinfo=IST)


def sh(cwd: Path, *args: str) -> str:
    r = subprocess.run([*GIT, *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


def world() -> tuple[Path, Path, Path]:
    """An origin, the server's checkout of it, and a developer's clone, sharing one commit."""
    tmp = Path(tempfile.mkdtemp())
    origin, server, dev = tmp / "origin.git", tmp / "server", tmp / "dev"
    sh(tmp, "init", "-q", "--bare", "-b", "main", str(origin))
    sh(tmp, "clone", "-q", str(origin), str(dev))
    (dev / "deploy").mkdir()
    (dev / "deploy" / "setup_server.sh").write_text("say x\nfor t in tests/test_a.py \\\n  tests/test_b.py; do\n"
                                                    "  run \"$t\"\ndone\n")
    (dev / "app.py").write_text("v = 1\n")
    sh(dev, "add", "-A")
    sh(dev, "commit", "-qm", "first")
    sh(dev, "push", "-q", "origin", "HEAD:main")
    sh(tmp, "clone", "-q", str(origin), str(server))
    return tmp, server, dev


def push(dev: Path, text: str = "v = 2\n", msg: str = "second", path: str = "app.py") -> str:
    (dev / path).write_text(text)
    sh(dev, "add", "-A")
    sh(dev, "commit", "-qm", msg)
    sh(dev, "push", "-q", "origin", "HEAD:main")
    return sh(dev, "rev-parse", "HEAD")


class Tests:
    """The test runner: what it was shown (app.py's text, the files, the folder), and the files told to fail."""

    def __init__(self, fail=()):
        self.fail, self.seen = list(fail), []

    def __call__(self, checkout: Path, files: list[str]) -> list[str]:
        self.seen.append(((checkout / "app.py").read_text(), list(files), checkout))
        return [f for f in files if f in self.fail]


def look(server: Path, tests, now=AT, ls=lambda: "", procs=lambda p: False, env: Path | None = None,
         force=False, logs: list | None = None):
    return au.check(server, now=now, ls=ls, procs=procs, tests=tests, env_file=env or server.parent / "no-env",
                    force=force, log=logs.append if logs is not None else (lambda m: None),
                    scratch=server.parent / "check")


def head(server: Path) -> str:
    return sh(server, "rev-parse", "HEAD")


def test_it_updates_in_the_morning_only_to_the_commit_whose_tests_passed():
    tmp, server, dev = world()
    first, t = head(server), Tests()
    assert look(server, t, now=AT.replace(hour=9)) is None                      # after 08:30: nothing at all
    assert look(server, t, now=AT.replace(hour=6, minute=15)) is None
    assert not (server / "state" / "update" / "last.json").exists()
    assert look(server, t)["result"] == "current" and look(server, t) is None   # nothing new, said once
    new = push(dev)
    rec = look(server, t)
    assert rec["result"] == "updated" and rec["to"] == new and rec["changes"] == 1 and rec["tests"] == 2, rec
    assert head(server) == new and (server / "app.py").read_text() == "v = 2\n"
    shown, files, folder = t.seen[-1]
    assert shown == "v = 2\n" and files == ["tests/test_a.py", "tests/test_b.py"]   # the new code, its own list
    assert folder != server and not folder.exists()                              # its own checkout, removed after
    assert len(sh(server, "worktree", "list").splitlines()) == 1
    assert look(server, t) is None                                               # nothing new: 08:00's news is kept
    assert json.loads((server / "state" / "update" / "last.json").read_text())["result"] == "updated"
    third = push(dev, "v = 3\n", "third")                                       # a second one the same morning
    rec = look(server, t, now=AT.replace(hour=7, minute=30))
    assert rec["result"] == "updated" and rec["from"] == first and rec["changes"] == 2 and head(server) == third


def test_failing_tests_hold_it_back_and_it_is_said_once():
    tmp, server, dev = world()
    was = head(server)
    push(dev)
    t = Tests(fail=["tests/test_b.py"])
    rec = look(server, t)
    assert rec["result"] == "held" and "1 of 2 test files failed on it (tests/test_b.py)" in rec["why"], rec
    assert head(server) == was and (server / "app.py").read_text() == "v = 1\n"
    n = len(t.seen)
    assert look(server, t, now=AT.replace(hour=7)) is None and len(t.seen) == n   # not tried again today
    assert look(server, t, force=True)["result"] == "held" and len(t.seen) == n + 1   # `--now` by hand: tried
    fixed = push(dev, "v = 3\n", "the fix")                                     # a fix the same morning is tried
    assert look(server, Tests(), now=AT.replace(hour=7, minute=15))["result"] == "updated" and head(server) == fixed
    push(dev, "pandas\n", "needs a package", path="requirements.txt")
    rec = look(server, Tests(fail=["tests/test_a.py"]), now=AT.replace(day=29))
    assert rec["result"] == "held" and "`git pull`, then `deploy/setup_server.sh`" in rec["why"]


def test_it_waits_while_the_runners_a_login_or_the_setup_run():
    tmp, server, dev = world()
    was = head(server)
    push(dev)
    for ls, procs in ((lambda: "fno-explore\n", lambda p: False), (lambda: "fno-v\n", lambda p: False),
                      (lambda: "login\n", lambda p: False), (lambda: "", lambda p: p == "deploy/start_day.sh"),
                      (lambda: "", lambda p: p == "deploy/morning.sh"),
                      (lambda: "", lambda p: p == "deploy/setup_server.sh")):
        assert look(server, Tests(), ls=ls, procs=procs) is None
    assert head(server) == was and not (server / "state" / "update" / "last.json").exists()
    logs: list = []
    assert look(server, Tests(), ls=lambda: "fno-v\n", force=True, logs=logs) is None and "fno-v running" in logs[-1]
    answers = iter(["", "fno-explore\n"])                                        # the runners start during the tests
    t = Tests()
    rec = look(server, t, ls=lambda: next(answers))
    assert rec["result"] == "waiting" and head(server) == was
    assert look(server, t, now=AT.replace(hour=7))["result"] == "updated" and len(t.seen) == 1   # not tested twice


def test_it_holds_back_a_rewritten_history_and_a_hand_change_the_new_code_also_changes():
    tmp, server, dev = world()
    (server / "app.py").write_text("v = 'typed on the server'\n")
    push(dev)
    rec = look(server, Tests())
    assert rec["result"] == "held" and "changed by hand" in rec["why"] and "app.py" in rec["why"], rec
    assert (server / "app.py").read_text() == "v = 'typed on the server'\n"
    sh(server, "checkout", "--", "app.py")
    setup = server / "deploy" / "setup_server.sh"                               # a hand change the update leaves alone
    setup.write_text(setup.read_text() + "# a note typed on the server\n")
    assert look(server, Tests(), now=AT.replace(day=29))["result"] == "updated"
    assert "a note typed on the server" in setup.read_text() and (server / "app.py").read_text() == "v = 2\n"
    sh(dev, "reset", "-q", "--hard", "HEAD~1")
    (dev / "app.py").write_text("v = 'another past'\n")
    sh(dev, "commit", "-qam", "rewritten")
    sh(dev, "push", "-q", "-f", "origin", "HEAD:main")
    rec = look(server, Tests(), now=AT.replace(day=30))
    assert rec["result"] == "held" and "history was rewritten" in rec["why"] and (server / "app.py").read_text() == "v = 2\n"


def test_it_turns_off_for_good_once_live_trading_is_switched_on():
    tmp, server, dev = world()
    push(dev)
    env = tmp / "env"
    env.write_text("AUTO_UPDATE=off\n")
    rec = look(server, Tests(), env=env)
    assert rec["result"] == "off" and "AUTO_UPDATE=off" in rec["why"] and look(server, Tests(), env=env) is None
    env.write_text("AUTO_UPDATE=on\n")
    (server / "state" / "live").mkdir(parents=True)                             # an empty folder (reading the gates)
    assert look(server, Tests(), env=env)["result"] == "updated"                # is not live trading
    (server / "state" / "live" / "journal.jsonl").write_text("")
    push(dev, "v = 3\n", "third")
    rec = look(server, Tests(), env=env, now=AT.replace(day=29))
    assert rec["result"] == "off" and "state/live/journal.jsonl" in rec["why"] and "only by hand" in rec["why"]
    logs: list = []
    assert look(server, Tests(), env=env, now=AT.replace(day=30), force=True, logs=logs) is None
    assert "auto-update is off" in logs[-1] and (server / "app.py").read_text() == "v = 2\n"
    # books kept elsewhere (TRADING_STATE_DIR, absolute or relative to the repo) count too
    tmp2, server2, dev2 = world()
    push(dev2)
    books = tmp2 / "books"
    (books / "live").mkdir(parents=True)
    (books / "live" / "book.json").write_text("{}")
    env2 = tmp2 / "env"
    env2.write_text(f"export TRADING_STATE_DIR='{books}'\n")
    assert look(server2, Tests(), env=env2)["result"] == "off"
    env2.write_text("TRADING_STATE_DIR=books\n")
    assert au.state_roots(server2, env2) == [server2 / "state", server2 / "books"]
    assert au.live_on(server2, env2) == ""


def test_one_check_at_a_time():
    tmp, server, dev = world()
    push(dev)
    out = server / "state" / "update"
    out.mkdir(parents=True)
    with open(out / "lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        logs: list = []
        assert look(server, Tests(), force=True, logs=logs) is None and "another update check" in logs[-1]
    assert look(server, Tests())["result"] == "updated"


def test_the_real_test_runner_gives_a_test_no_secret_and_reports_failures():
    tmp = Path(tempfile.mkdtemp())
    (tmp / "tests").mkdir()
    (tmp / "helper_mod.py").write_text("X = 1\n")                               # found through PYTHONPATH=.
    (tmp / "tests" / "test_ok.py").write_text(
        "import os, sys\nimport helper_mod\nsecret = ('TELEGRAM_BOT_TOKEN', 'KITE_ACCESS_TOKEN', 'KITE_API_KEY', "
        "'LIVE_TRADING_ACK')\nsys.exit(1 if any(k in os.environ for k in secret) else 0)\n")
    (tmp / "tests" / "test_bad.py").write_text("raise SystemExit(3)\n")
    os.environ["TELEGRAM_BOT_TOKEN"] = "123456:not-a-real-token"
    try:
        got = au.run_tests(tmp, ["tests/test_ok.py", "tests/test_bad.py", "tests/test_missing.py"])
    finally:
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
    assert got == ["tests/test_bad.py", "tests/test_missing.py"], got


def test_every_test_file_is_on_the_servers_list():
    files = au.test_files(REPO)
    on_disk = sorted(str(p.relative_to(REPO)) for p in (REPO / "tests").glob("test_*.py"))
    assert sorted(files) == on_disk and len(files) == len(set(files)), set(files) ^ set(on_disk)


def test_telegram_says_it_once_from_8_and_the_status_shows_it():
    from tools import telegram_alert as ta
    tmp = Path(tempfile.mkdtemp())
    out = tmp / "state" / "update"
    out.mkdir(parents=True)
    rec = {"day": "2026-12-28", "at": "2026-12-28T06:45:10+05:30", "result": "updated", "from": "a" * 40,
           "to": "b" * 40, "why": "2 change(s), and all 45 test files passed first", "changes": 2,
           "subject": "Phone login"}
    (out / "last.json").write_text(json.dumps(rec))
    key, text = au.note(out, date(2026, 12, 28))
    assert key == "2026-12-28:update:updated:bbbbbbb" and "updated at 06:45" in text and "Phone login" in text
    assert au.note(out, date(2026, 12, 29)) is None
    root = tmp / "rehearsal"
    assert not [k for k, _ in ta.due(datetime(2026, 12, 28, 7, 59, tzinfo=IST), root, sensex=False, updates=out)
                if ":update" in k]
    assert (key, text) in ta.due(datetime(2026, 12, 28, 8, 0, tzinfo=IST), root, sensex=False, updates=out)
    assert (key, text) not in ta.due(datetime(2026, 12, 28, 8, 0, tzinfo=IST), root, sensex=False)
    sent: list = []
    n = ta.Notifier(sent.append, root, updates=out, log=lambda m: None)
    n._day = (date(2026, 12, 28), False)
    n.step(datetime(2026, 12, 28, 8, 1, tzinfo=IST))
    n.step(datetime(2026, 12, 28, 9, 30, tzinfo=IST))
    assert sum("Server code updated" in s for s in sent) == 1, sent
    for res, words in (("held", "NOT updated"), ("error", "failed"), ("off", "Auto-update is off")):
        (out / "last.json").write_text(json.dumps({**rec, "result": res, "why": "a reason"}))
        assert words in au.note(out, date(2026, 12, 28))[1]
    (out / "last.json").write_text(json.dumps({**rec, "result": "current", "why": "nothing new"}))
    assert au.note(out, date(2026, 12, 28)) is None
    assert au.line(tmp) == "auto-update: current at 2026-12-28 06:45 (bbbbbbb): nothing new"
    assert "none yet" in au.line(tmp / "nowhere")


def test_the_phone_login_no_longer_pulls_and_cron_starts_the_check():
    src = (REPO / "tools" / "kite_web.py").read_text()
    assert '"git"' not in src and "'git'" not in src
    cron = (REPO / "deploy" / "crypto.sh").read_text()
    assert 'if [ ! -t 1 ] && ! pgrep -f "tools/autoupdate.py" >/dev/null; then' in cron
    assert "tools/autoupdate.py >>logs/update.log 2>&1 </dev/null &" in cron
    assert subprocess.run(["bash", "-n", str(REPO / "deploy" / "crypto.sh")]).returncode == 0


if __name__ == "__main__":
    tests = [(k, v) for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    for name, fn in tests:
        fn()
        print(f"  PASS  {name}")
    print(f"\n{len(tests)}/{len(tests)} passed")

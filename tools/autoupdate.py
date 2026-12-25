#!/usr/bin/env python3
"""
The server updates its own code, so no laptop is needed for that (agreed with the holder, 25 Dec 2026). Cron runs
this every 15 minutes through deploy/crypto.sh; it acts only between 06:30 and 08:30 IST, before the logins and the
market, and only on code whose tests have passed.

What it does, and every reason it stops:
  1. Off for good once live trading has been switched on (a live journal, book or execution policy in a state
     folder's live/), or with AUTO_UPDATE=off in the server's environment file. From then on code reaches the server
     only by hand (`git pull`), where the holder sees it. A live path added later must be covered by live_on().
  2. Waits: outside the window, or while code is in use that must not change under it: the paper runners, a login
     (`morning`, or the phone login's deploy/start_day.sh) or deploy/setup_server.sh. Also while another check runs.
  3. `git fetch` of the branch the checkout follows. Nothing new: nothing to do.
  4. Holds back: the new commit is not a plain step forward from what runs (its history was rewritten), or a file
     changed by hand on the server is one the new commit changes too.
  5. Holds back: any test fails. The new commit is checked out on its own (a git worktree outside the repository)
     and the test files deploy/setup_server.sh runs are run there, one by one, with the server's own Python, in a
     clean environment; nothing of the running checkout is touched. A commit held back is not tried again that
     day unless a newer one arrives (or `--now` is run by hand).
  6. Moves the checkout to exactly the commit it tested (`git merge --ff-only <commit>`). The Telegram alerts and the
     dashboard's server restart themselves on it (tools/selfupdate.py); cron's jobs use it from their next run. The
     phone login does not pull: tested code arrives this way, or by the holder's own `git pull` or `morning`.

It never installs packages: new code that needs one fails its tests and is held back, with what to run by hand.
Each result is written to state/update/last.json and printed to logs/update.log; the Telegram alerts say it once,
from 08:00 (note()), and tools/status.py shows the last one (line()).

    PYTHONPATH=. .venv/bin/python tools/autoupdate.py           # what cron runs: acts only when it is time
    PYTHONPATH=. .venv/bin/python tools/autoupdate.py --now     # check now, whatever the hour (every other rule holds)
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime, time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

ENV_FILE = Path(os.environ.get("NSE_TRADER_ENV") or Path.home() / ".config" / "nse-trader" / "env")
WINDOW = (time(6, 30), time(8, 30))
NOTE_FROM = time(8, 0)
LIVE_FILES = ("journal.jsonl", "book.json", "execution_policy.json")    # in <state folder>/live/ (trading/config.py)
BUSY_SESSIONS = ("fno-explore", "fno-v", "login")                      # tmux: the paper runners, `morning`'s login
BUSY_PROCS = ("deploy/start_day.sh", "deploy/morning.sh", "deploy/setup_server.sh")
TEST_TIMEOUT_S = 600


def _git(repo: Path, *args: str, timeout: float = 180) -> subprocess.CompletedProcess:
    from tools.selfupdate import clean_env
    env = clean_env({"GIT_TERMINAL_PROMPT": "0"})
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")                # never wait for a passphrase in cron
    try:
        return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(["git", *args], 1, "", type(exc).__name__)


def _out(r: subprocess.CompletedProcess) -> str:
    return (r.stdout or "").strip()


def _err(r: subprocess.CompletedProcess) -> str:
    return " ".join((r.stderr or r.stdout or "").split())[-160:]


def _env_values(name: str, env_file: Path | None = None) -> list[str]:
    try:
        lines = (env_file or ENV_FILE).read_text().splitlines()
    except OSError:
        return []
    return [ln.split("=", 1)[1].strip().strip("'\"") for ln in lines if re.match(rf"^\s*(export\s+)?{name}=", ln)]


def state_roots(repo: Path = REPO, env_file: Path | None = None) -> list[Path]:
    """Where trading keeps its books: the repo's state/, and TRADING_STATE_DIR if this shell or the env file sets one
    (relative to the repo, as trading/config.py reads it)."""
    roots = [repo / "state"]
    for v in [os.environ.get("TRADING_STATE_DIR", ""), *_env_values("TRADING_STATE_DIR", env_file)[-1:]]:
        if v.strip():
            p = Path(v.strip()).expanduser()
            roots.append(p if p.is_absolute() else repo / p)
    return list(dict.fromkeys(roots))


def live_on(repo: Path = REPO, env_file: Path | None = None) -> str:
    """The first sign that live trading has been switched on, or "". Reading the gates creates none of these."""
    for root in state_roots(repo, env_file):
        for f in LIVE_FILES:
            p = root / "live" / f
            if p.exists():
                return str(p.relative_to(repo)) if p.is_relative_to(repo) else str(p)
    return ""


def switched_off(env_file: Path | None = None) -> bool:
    vals = _env_values("AUTO_UPDATE", env_file)
    return bool(vals) and vals[-1].lower() in ("off", "0", "no", "false")


def _tmux_ls() -> str:
    try:
        r = subprocess.run(["tmux", "ls", "-F", "#S"], capture_output=True, text=True, timeout=10,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def _pgrep(pattern: str) -> bool:
    try:
        return subprocess.run(["pgrep", "-f", pattern], capture_output=True, timeout=10,
                              stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def busy(ls=_tmux_ls, procs=_pgrep) -> list[str]:
    """What is running that the code must not change under."""
    names = set(ls().split())
    return [s for s in BUSY_SESSIONS if s in names] + [p.split("/")[-1] for p in BUSY_PROCS if procs(p)]


def test_files(checkout: Path) -> list[str]:
    """The test files deploy/setup_server.sh runs on the server (its `for t in ...; do` list), in that checkout."""
    try:
        src = (checkout / "deploy" / "setup_server.sh").read_text()
    except OSError:
        return []
    m = re.search(r"\nfor t in (.*?); do", src, re.S)
    return re.findall(r"tests/test_\w+\.py", m.group(1)) if m else []


def run_tests(checkout: Path, files: list[str], python: str = sys.executable, run=subprocess.run) -> list[str]:
    """The files that failed (or did not finish), each run as deploy/setup_server.sh runs it: a clean environment."""
    env = {"HOME": os.environ.get("HOME", "/tmp"), "PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONPATH": "."}
    failed = []
    for f in files:
        try:
            ok = run([python, f], cwd=checkout, env=env, capture_output=True, text=True, timeout=TEST_TIMEOUT_S,
                     stdin=subprocess.DEVNULL).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if not ok:
            failed.append(f)
    return failed


def _read(p: Path) -> dict:
    try:
        got = json.loads(p.read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(out: Path, now: datetime, result: str, why: str, log=print, **extra) -> dict:
    rec = {"day": now.date().isoformat(), "at": now.isoformat(timespec="seconds"), "result": result, "why": why, **extra}
    tmp = out / "last.json.tmp"
    tmp.write_text(json.dumps(rec, indent=1))
    tmp.replace(out / "last.json")
    log(f"{now:%Y-%m-%d %H:%M} update: {result}: {why}")
    return rec


def _tested(repo: Path, new: str, tests, scratch: Path | None) -> tuple[list[str], list[str]]:
    """(the test files, those that failed) for commit `new`, checked out on its own and removed afterwards."""
    checkout = scratch or Path(tempfile.gettempdir()) / f"market-lab-update-check-{os.getuid()}"

    def clear():
        _git(repo, "worktree", "remove", "--force", str(checkout))
        shutil.rmtree(checkout, ignore_errors=True)
        _git(repo, "worktree", "prune")

    clear()
    add = _git(repo, "worktree", "add", "--detach", "--force", str(checkout), new)
    if add.returncode != 0:
        return [], [f"(could not check it out: {_err(add)})"]
    try:
        files = test_files(checkout)
        return files, (tests(checkout, files) if files else ["(no test list in deploy/setup_server.sh)"])
    finally:
        clear()


def check(repo: Path = REPO, now: datetime | None = None, ls=_tmux_ls, procs=_pgrep, tests=run_tests,
          env_file: Path | None = None, force: bool = False, log=print, scratch: Path | None = None) -> dict | None:
    """One look. Returns the record written, or None when there was nothing to do or say."""
    from market.config import IST
    now = (now or datetime.now(IST)).astimezone(IST)
    out = repo / "state" / "update"
    out.mkdir(parents=True, exist_ok=True)
    fh = open(out / "lock", "a")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        if force:
            log("another update check is running: try again in a few minutes")
        return None
    try:
        return _check(repo, now, out, ls, procs, tests, env_file, force, log, scratch)
    finally:
        fh.close()


def _check(repo, now, out, ls, procs, tests, env_file, force, log, scratch) -> dict | None:
    last = _read(out / "last.json")
    today = now.date().isoformat()
    marker = live_on(repo, env_file)
    if marker or switched_off(env_file):
        why = (f"live trading is switched on ({marker}), so new code reaches the server only by hand now" if marker
               else "AUTO_UPDATE=off in the server's environment file")
        if last.get("result") == "off" and last.get("why") == why:
            if force:
                log(f"auto-update is off: {why}")
            return None
        return _write(out, now, "off", why, log)
    if not force and not WINDOW[0] <= now.time() < WINDOW[1]:
        return None
    up = busy(ls, procs)
    if up:
        if force:
            log(f"not now: {', '.join(up)} running, and code is not changed under it")
        return None
    if _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}").returncode != 0:
        return _write(out, now, "error", "the checkout follows no branch (git rev-parse @{u} failed)", log)
    f = _git(repo, "fetch", "-q", timeout=300)
    if f.returncode != 0:
        return _write(out, now, "error", f"could not fetch the new code: {_err(f)}", log)
    head, new = _out(_git(repo, "rev-parse", "HEAD")), _out(_git(repo, "rev-parse", "@{u}"))
    if not head or not new:
        return _write(out, now, "error", "could not read the commits", log)
    same_day = last.get("day") == today
    if new == head:
        if same_day and last.get("result") in ("updated", "current"):    # keep the morning's news for 08:00
            if force:
                log(f"nothing new: the server runs the newest code ({head[:7]})")
            return None
        return _write(out, now, "current", "nothing new", log, sha=head)
    if not force and same_day and last.get("result") == "held" and last.get("to") == new:
        return None                                                     # held back today already: said once
    start = (last.get("from") or head) if same_day and last.get("result") == "updated" and last.get("to") == head \
        else head
    base = {"from": start, "to": new}
    if _git(repo, "merge-base", "--is-ancestor", head, new).returncode != 0:
        return _write(out, now, "held", "the new code is not a plain step forward from what runs (its history was "
                                        "rewritten): `git pull` by hand to look at it", log, **base)
    changed = _out(_git(repo, "diff", "--name-only", head, new)).splitlines()
    dirty = [ln[3:].split(" -> ")[-1] for ln in (_git(repo, "status", "--porcelain", "--untracked-files=no").stdout
                                                 or "").splitlines() if len(ln) > 3]      # "XY path": not stripped
    clash = sorted(set(dirty) & set(changed))
    if clash:
        return _write(out, now, "held", f"a file changed by hand on the server is changed by the new code too "
                                        f"({', '.join(clash[:3])}): keep or drop the hand change, then `git pull`",
                      log, **base)
    count = int(_out(_git(repo, "rev-list", "--count", f"{start}..{new}")) or 0)
    base.update(changes=count, subject=_out(_git(repo, "log", "-1", "--format=%s", new))[:120])
    if last.get("tested_ok") != new:
        files, failed = _tested(repo, new, tests, scratch)
        if failed:
            hint = ("; it also changes requirements.txt: `git pull`, then `deploy/setup_server.sh`, by hand, installs "
                    "the new packages" if "requirements.txt" in changed else "")
            what = (f"{len(failed)} of {len(files)} test files failed on it ({', '.join(failed[:3])})" if files
                    else failed[0])
            return _write(out, now, "held", what + hint, log, failed=failed, **base)
        base["tests"] = len(files)
    else:
        base["tests"] = last.get("tests")
    up = busy(ls, procs)
    if up or live_on(repo, env_file):                                   # it may have changed while the tests ran
        return _write(out, now, "waiting", f"tested, but {', '.join(up) or 'live trading'} started meanwhile: it "
                                           "updates at the next check", log, tested_ok=new, **base)
    m = _git(repo, "merge", "--ff-only", "-q", new)
    if m.returncode != 0:
        return _write(out, now, "error", f"the update failed: {_err(m)}", log, tested_ok=new, **base)
    return _write(out, now, "updated", f"{count} change(s), and all {base['tests']} test files passed first", log,
                  **base)


def note(out: Path, day: date) -> tuple[str, str] | None:
    """Today's result for Telegram, as (a key that sends it once, the text); None when there is nothing to say."""
    r = _read(out / "last.json")
    if r.get("day") != day.isoformat():
        return None
    res, why, at, to = r.get("result"), r.get("why", ""), str(r.get("at", ""))[11:16], (r.get("to") or "")[:7]
    if res == "updated":
        text = f"Server code updated at {at}: {why}." + (f"\nLatest: {r['subject']}" if r.get("subject") else "")
    elif res == "held":
        text = f"Server code NOT updated: {why}. It keeps running the code it had."
    elif res == "error":
        text = f"Server code update failed at {at}: {why}. It keeps running the code it had and tries again later."
    elif res == "off":
        text = f"Auto-update is off: {why}."
    else:
        return None
    return f"{r['day']}:update:{res}" + (f":{to}" if res in ("updated", "held") else ""), text


def line(repo: Path = REPO) -> str:
    """One line for tools/status.py."""
    r = _read(repo / "state" / "update" / "last.json")
    if not r:
        return "auto-update: none yet (it checks each morning, 06:30 to 08:30 IST)"
    sha = (r.get("to") or r.get("sha") or "")[:7]
    return (f"auto-update: {r.get('result')} at {str(r.get('at', ''))[:16].replace('T', ' ')}"
            + (f" ({sha})" if sha else "") + f": {r.get('why', '')}")


def main() -> int:
    force = "--now" in sys.argv[1:]
    rec = check(force=force)
    if force and rec is None:
        print(line())
    return 1 if rec and rec.get("result") == "error" else 0


if __name__ == "__main__":
    sys.exit(main())

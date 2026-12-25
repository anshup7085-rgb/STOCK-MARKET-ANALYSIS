#!/usr/bin/env python3
"""
A long-running process (the Telegram alerts, the dashboard's server) restarts itself on new code, so a `git pull`
needs no restart by hand. It looks at the checked-out commit about once a minute; when the commit changes, it first
imports the new code in a separate, clean process (no token in its environment), and only if that works replaces
itself with the same command (os.execv: same process id, same environment, so a token typed into it stays in its
memory and nowhere else). If the new code does not import, it keeps running the old one and says so once.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time as _time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EVERY_S = 60
SECRET_ENV = ("TELEGRAM_BOT_TOKEN", "KITE_ACCESS_TOKEN", "KITE_API_KEY")


def version(repo: Path = REPO) -> str:
    """The checked-out commit, or "" if it cannot be read."""
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, timeout=20,
                           env=clean_env())
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def clean_env(extra: dict | None = None) -> dict:
    """This process's environment without the day's login or the bot token: for every child it starts."""
    env = {k: v for k, v in os.environ.items() if k not in SECRET_ENV}
    env.update(extra or {})
    return env


def imports(module: str, repo: Path = REPO) -> bool:
    """Whether `module` imports in a fresh process, from the code now on disk."""
    try:
        r = subprocess.run([sys.executable, "-c", f"import {module}"], cwd=repo, capture_output=True, timeout=90,
                           env=clean_env({"PYTHONPATH": str(repo)}), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def command(argv: list[str] | None = None) -> list[str]:
    """The command to restart with: this interpreter, unbuffered, the same script and arguments, marked --reloaded."""
    argv = list(sys.argv if argv is None else argv)
    if "--reloaded" not in argv:
        argv.append("--reloaded")
    return [sys.executable, "-u", *argv]


class Watcher:
    """`due(now)` is True once the commit has changed and the new code imports; then call `restart()`."""

    def __init__(self, module: str, repo: Path = REPO, version_fn=None, imports_fn=None, log=print,
                 every_s: float = EVERY_S, clock=_time.monotonic):
        self.module, self.repo, self.log, self.every_s, self.clock = module, repo, log, every_s, clock
        self.version_fn = version_fn or (lambda: version(repo))
        self.imports_fn = imports_fn or (lambda m: imports(m, repo))
        self.start = self.version_fn()
        self.next_look = clock() + every_s
        self.refused: str | None = None

    def due(self) -> bool:
        if self.clock() < self.next_look:
            return False
        self.next_look = self.clock() + self.every_s
        now = self.version_fn()
        if not now or not self.start or now == self.start or now == self.refused:
            return False
        if not self.imports_fn(self.module):
            self.refused = now
            self.log(f"new code ({now[:7]}) does not import: still running {self.start[:7]}")
            return False
        self.log(f"new code {self.start[:7]} -> {now[:7]}: restarting with it")
        return True

    @staticmethod
    def restart(argv: list[str] | None = None):                 # pragma: no cover - replaces the process
        cmd = command(argv)
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(cmd[0], cmd)

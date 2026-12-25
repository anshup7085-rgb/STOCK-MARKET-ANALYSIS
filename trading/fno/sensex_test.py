"""
The forward test of the expiry-day straddle on SENSEX (research/PREREGISTRATION_5.md, forward slot 2).

    PYTHONPATH=. .venv/bin/python -m trading.fno.sensex_test           # where it stands

It reads, never trades:
  the days       SENSEX expiry days from 10 Dec 2026: the expiry date of the saved contracts where a save
                 exists, else the Thursday of the week, or the trading day before it on a holiday
                 (data/nse_holidays.json; a year missing from it is said)
  each day's R   the replay's `cautious` R (0.5% half-spread) from state/fno_replay/journal.jsonl, written by
                 trading/fno/straddle_replay.py; a day with no at-the-money pair at 13:00 is R = 0; a day not
                 yet filled waits for Dhan's minutes, and one that neither source can give is R = -1 once an
                 XT_UNFILLABLE record says so (section 3)
  the bar        the larger of 2.5758 and the 99.5th percentile of t over 20,000 draws of 110 exploration
                 SENSEX R values moved to a mean of zero (section 4); computed once, journaled as XT_BAR in
                 state/fno_replay/sensex_test.jsonl with the SHA-256 of the values used, never recomputed

The verdict is written once, as XT_VERDICT, when all 110 days have an R. Before that it is RUNNING, and the
running numbers decide nothing.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REGISTRATION = REPO / "research" / "PREREGISTRATION_5.md"
REGISTRATION_SHA256 = "f69581b9a1c1414c9a4f670681cce9f0c0434baa5d25c7badea6acb6abe09389"
FIRST_DAY = date(2026, 12, 10)
N_DAYS, Z_BAR, NULL_DRAWS, SEED = 110, 2.5758293035489004, 20000, 20261207
EXPLORATION = REPO / "state" / "dhan" / "explore" / "power_expiry.json"
REPLAY = REPO / "state" / "fno_replay"


class RegistrationMismatch(RuntimeError):
    pass


def check_registration(path: Path = REGISTRATION) -> str:
    got = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if got != REGISTRATION_SHA256:
        raise RegistrationMismatch(f"{path} has SHA-256 {got}, not the bound {REGISTRATION_SHA256}: the test refuses to run")
    return got


def expiry_days(through: date, saved: set[date], holidays: set[str], years_known: set[int]) -> list[tuple[date, bool]]:
    """(SENSEX expiry day, whether the day is known) for every week from FIRST_DAY to `through`. A saved contract's
    expiry in the week decides it; else Thursday, stepping back over weekends and listed holidays. A day is not
    known when it rests on a year the holiday file does not cover."""
    out, thursday = [], FIRST_DAY
    while thursday - timedelta(days=3) <= through:
        week = [thursday - timedelta(days=k) for k in range(3, -1, -1)]          # Monday .. Thursday
        got = [d for d in week if d in saved]
        if got:
            day, known = got[-1], True
        else:
            day = thursday
            while day.weekday() >= 5 or day.isoformat() in holidays:
                day -= timedelta(days=1)
            known = day.year in years_known
        if day <= through:
            out.append((day, known))
        thursday += timedelta(days=7)
    return out


def calibrate(values: list[float], n: int = N_DAYS) -> dict:
    import numpy as np
    r = np.asarray(values, dtype=float)
    r = r - r.mean()
    s = r[np.random.default_rng(SEED).integers(0, len(r), (NULL_DRAWS, n))]
    t = s.mean(axis=1) / (s.std(axis=1, ddof=1) / math.sqrt(n))
    q = float(np.quantile(t, 0.995))
    return {"bar": round(max(Z_BAR, q), 4), "calibrated": round(q, 4), "normal": round(Z_BAR, 4), "n": n,
            "draws": NULL_DRAWS, "seed": SEED, "values": len(values),
            "values_sha256": hashlib.sha256(json.dumps([round(v, 6) for v in values]).encode()).hexdigest()}


def the_bar(journal, exploration: Path = EXPLORATION) -> dict | None:
    """The journaled bar, or, the first time, computed from exploration's SENSEX trades and journaled."""
    for r in journal.records(("XT_BAR",)):
        return r["payload"]
    if not exploration.exists():
        return None
    values = [t["R_a"] for t in json.loads(exploration.read_text())["trades"] if t.get("index") == "SENSEX"]
    if len(values) < 20 or len(set(values)) < 2:
        return None
    rec = journal.append("XT_BAR", asof=None, source="state/dhan/explore/power_expiry.json (index SENSEX, R_a)",
                         **calibrate(values))
    return rec["payload"]


def status(repo: Path = REPO, now: datetime | None = None, check: bool = True) -> dict:
    from market.calendar import load_calendar
    from market.config import IST
    from trading.journal import Journal
    if check:
        check_registration(repo / "research" / "PREREGISTRATION_5.md")
    now = (now or datetime.now(IST)).astimezone(IST)
    through = now.date() if now.time() >= time(15, 20) else now.date() - timedelta(days=1)
    replay_dir = repo / "state" / "fno_replay"
    tj = Journal(replay_dir / "sensex_test.jsonl", "sensex-test")
    bar = the_bar(tj, repo / "state" / "dhan" / "explore" / "power_expiry.json")
    rj = replay_dir / "journal.jsonl"
    recs = [r for r in Journal(rj, "fno-replay").records() if r["payload"].get("underlying") == "SENSEX"] if rj.exists() else []
    by_day = {}
    for r in recs:                          # each day is written once; a result written later (a fill from Dhan's
        k, have = r["payload"]["expiry"], by_day.get(r["payload"]["expiry"])         # minutes) replaces "missed"
        if have is None or (have["type"] == "XR_MISSED" and r["type"] in ("XR_TRADE", "XR_NONE")):
            by_day[k] = r
    unfillable = {r["payload"]["expiry"]: r["payload"].get("why", "") for r in tj.records(("XT_UNFILLABLE",))}
    saved = {date.fromisoformat(k) for k in by_day}
    folder = repo / "state" / "option_minutes" / "SENSEX"
    if folder.exists():
        for p in folder.glob("20*"):
            try:
                saved.add(date.fromisoformat(p.name))
            except ValueError:
                pass
    cal = load_calendar()
    years = {int(k[:4]) for k in cal.holidays}
    days = expiry_days(through, saved, set(cal.holidays), years)[:N_DAYS]
    counted, waiting, unknown = [], [], []
    for day, known in days:
        rec = by_day.get(day.isoformat())
        if rec and rec["type"] == "XR_TRADE":
            counted.append({"day": day.isoformat(), "R": rec["payload"]["cautious"]["R"],
                            "net": rec["payload"]["cautious"]["net"], "net_02": rec["payload"]["result"]["net"]})
        elif rec and rec["type"] == "XR_NONE":
            counted.append({"day": day.isoformat(), "R": 0.0, "net": 0.0, "net_02": 0.0, "why": rec["payload"].get("why")})
        elif day.isoformat() in unfillable:
            counted.append({"day": day.isoformat(), "R": -1.0, "net": None, "net_02": None, "why": unfillable[day.isoformat()]})
        else:
            waiting.append(day.isoformat())
        if not known:
            unknown.append(day.isoformat())
    rs = [c["R"] for c in counted]
    n = len(rs)
    mean = sum(rs) / n if n else None
    sd = math.sqrt(sum((x - mean) ** 2 for x in rs) / (n - 1)) if n > 1 else None
    t = mean / (sd / math.sqrt(n)) if n > 1 and sd else None
    out = {"first_day": FIRST_DAY.isoformat(), "n_needed": N_DAYS, "days_due": len(days), "counted": n,
           "waiting": waiting, "holiday_year_missing": unknown, "mean_R": mean, "sd_R": sd, "t": t,
           "bar": bar, "net": round(sum(c["net"] or 0 for c in counted), 2),
           "net_02": round(sum(c["net_02"] or 0 for c in counted), 2),
           "worst_R": min(rs) if rs else None, "days": counted, "verdict": "RUNNING"}
    done = [r["payload"] for r in tj.records(("XT_VERDICT",))]
    if done:
        out["verdict"] = done[0]["verdict"]
    elif n == N_DAYS and not waiting and bar and t is not None:
        verdict = "PASS" if t >= bar["bar"] else "FAIL"
        tj.append("XT_VERDICT", asof=now.date().isoformat(), verdict=verdict, t=round(t, 4), bar=bar["bar"], n=n,
                  mean_R=round(mean, 6), sd_R=round(sd, 6), days=[c["day"] for c in counted])
        out["verdict"] = verdict
    return out


def line(s: dict) -> str:
    bar = f"bar t >= {s['bar']['bar']:.2f}" if s.get("bar") else "bar not yet set (exploration file missing)"
    if not s["counted"]:
        head = f"SENSEX forward test (slot 2): 0 of {s['n_needed']} expiry days counted, first {s['first_day']}"
    else:
        head = (f"SENSEX forward test (slot 2): {s['counted']} of {s['n_needed']} days, mean R {s['mean_R']:+.3f}"
                + (f", t {s['t']:+.2f}" if s["t"] is not None else "")
                + f", Rs{s['net']:+,.0f} at 0.5% spread (Rs{s['net_02']:+,.0f} at 0.2%)")
    tail = f"; {s['verdict']}"
    if s["waiting"]:
        tail += f"; {len(s['waiting'])} day(s) to fill from Dhan: {', '.join(s['waiting'][-3:])}"
    return f"{head}; {bar}{tail}"


def main() -> int:
    s = status()
    print(line(s))
    if s["holiday_year_missing"]:
        print(f"  holiday list missing for: {', '.join(s['holiday_year_missing'][-3:])} (add the year's circular)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

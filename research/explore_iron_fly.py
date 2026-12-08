"""
EXPLORATION, NOT EVIDENCE: the iron fly beside the 13:00 expiry-day straddle, on SENSEX (and NIFTY for
comparison), exploration years only (to 31 Oct 2024). Rules and reading were fixed in
research/IRON_FLY_2026-12-08.md before this file was written.

    PYTHONPATH=. .venv/bin/python research/explore_iron_fly.py

Both structures: entry on the bar that closes at 13:00, stop at a net loss of 30% of the credit on all legs
together, every cost included, otherwise out at 15:15 (research/explore_expiry.replay, the code of
exploration 4). The iron fly's wings sit at the strikes nearest the straddle's break-evens: the strike plus
and minus the straddle's price at entry, rounded to the strike step, at least one step. Half-spreads 0.2%
and 0.5%. Margin is not in the data: the latest reading of Kite's calculator from a practice Thursday
(trading/fno/rehearsal.py, RH_FLY_MARGIN) scales each structure's mean net a day per Rs1 lakh of margin.
Reads Dhan's minutes only; writes state/dhan/explore/iron_fly.json.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from research.explore_expiry import line, replay
from research.explore_straddle import half_spread
from trading.fno import dhan_data as dd

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "state" / "dhan" / "explore" / "iron_fly.json"
JOURNAL = REPO / "state" / "rehearsal" / "journal.jsonl"
ENTRY, STOP = "12:59", 0.30
SPREADS = (0.002, 0.005)
READ_AT = 0.005                                     # (b) is read at the SENSEX test's own half-spread
INDEXES = {"SENSEX": {"lot": 20, "step": 100.0}, "NIFTY": {"lot": 65, "step": 50.0}}
EXPLORATION_4 = "exploration 4 (NIFTY, wings fixed at +/-300, 0.2%): iron fly +Rs8,277, straddle +Rs30,496"


def wing_for(bars: dict, step: float, entry: str = ENTRY) -> float | None:
    """The distance to the strikes nearest the straddle's break-evens, in points."""
    c = (bars.get(entry) or {}).get((0, "CALL"))
    if c is None or c.close <= 0:
        return None
    p = dd.at_strike(bars, entry, c.strike, "PUT")
    if p is None or p.close <= 0:
        return None
    return max(step, round((c.close + p.close) / step) * step)


def replay_day(bars: dict, lot: int, step: float, spread: float) -> tuple[dict | None, dict | None, float | None]:
    h = half_spread(spread)
    s = replay(bars, ENTRY, STOP, "straddle", h, lot=lot)
    w = wing_for(bars, step)
    f = replay(bars, ENTRY, STOP, "iron fly", h, lot=lot, wing=w) if (s and w) else None
    if f:
        f["wing"] = w
    return s, f, w


def worst(trades: list[dict]) -> float:
    return min((t["net"] for t in trades), default=0.0)


def margin_reading(path: Path = JOURNAL) -> dict | None:
    """The latest practice Thursday on which Kite priced both structures."""
    if not path.exists():
        return None
    from trading.journal import Journal
    got = [r["payload"] | {"asof": r["asof"]} for r in Journal(path, "rehearsal").records(("RH_FLY_MARGIN",))
           if r["payload"].get("straddle_needed") and r["payload"].get("fly_needed")]
    return got[-1] if got else None


def reading(fly_totals: dict[float, float], per_lakh: dict[str, float] | None) -> str:
    if not all(v > 0 for v in fly_totals.values()):
        return "(a) fails: the iron fly is not net positive at both half-spreads on SENSEX. By the rule: DROPPED."
    if per_lakh is None:
        return ("(a) holds: net positive at both half-spreads. (b) waits for Kite's margin on a practice Thursday; "
                "run this again after one.")
    if per_lakh["iron fly"] >= per_lakh["straddle"]:
        return ("(a) and (b) hold: by the rule the iron fly is paper-tracked beside the SENSEX test from the next "
                "Thursday (never part of its verdict).")
    return ("(a) holds, (b) fails: per rupee of margin the straddle earns more. By the rule the wings are insurance "
            "that costs return: the test and the practice stay the straddle.")


def expiry_days_of(name: str) -> tuple[list, Path]:
    if name == "SENSEX":
        from research.explore_expiry_more import MORE, expiry_days, sessions
        root = MORE / name
        return expiry_days(sessions(root), lambda d: dd.load_day(d, offsets=(0,), root=root)), root
    from trading.fno import vh
    chain = set(vh.weekly_chain(vh.Archive(vh.RAW).expiries()))
    return [d for d in dd.sessions() if dd.EXPLORE_FROM <= d <= dd.EXPLORE_TO and d in chain], dd.ROOT


def study(name: str, days: list, load) -> dict:
    u = INDEXES[name]
    res = {"days": [d.isoformat() for d in days], "missing_wings": 0, "by": {}}
    for spread in SPREADS:
        res["by"][spread] = {"straddle": [], "iron fly": []}
    for d in days:
        bars = load(d)
        if not bars:
            continue
        for spread in SPREADS:
            s, f, _ = replay_day(bars, u["lot"], u["step"], spread)
            if s and not f and spread == SPREADS[0]:
                res["missing_wings"] += 1
            if s and f:                                    # compared on the days both could be replayed
                for k, t in (("straddle", s), ("iron fly", f)):
                    t["day"] = d.isoformat()
                    res["by"][spread][k].append(t)
    return res


def per_lakh_of(res: dict, m: dict | None) -> dict[str, float] | None:
    if not m:
        return None
    out, scale = {}, INDEXES["SENSEX"]["lot"] / (m.get("lot") or INDEXES["SENSEX"]["lot"])   # Kite's lot -> 20
    for k, need in (("straddle", m["straddle_needed"]), ("iron fly", m["fly_needed"])):
        ts = res["by"][READ_AT][k]
        out[k] = (sum(t["net"] for t in ts) / len(ts)) / (need * scale) * 100_000 if ts else 0.0
    return out


def main() -> int:
    m = margin_reading()
    print("EXPLORATION, NOT EVIDENCE: the iron fly (wings at the break-evens) beside the 13:00 expiry-day straddle, "
          "stop 30%, to 31 Oct 2024; rules fixed in research/IRON_FLY_2026-12-08.md before the run")
    saved = {"written": datetime.now().isoformat(timespec="seconds"), "margin": m, "indexes": {}}
    for name in INDEXES:
        try:
            days, root = expiry_days_of(name)
        except Exception as exc:                                # noqa: BLE001 - said, and the other index runs
            print(f"\n{name}: could not list expiry days ({type(exc).__name__}: {str(exc)[:80]})")
            continue
        if not days:
            print(f"\n{name}: no expiry days in the data (download missing?)")
            continue
        res = study(name, days, lambda d: dd.load_day(d, root=root))
        n = len(res["by"][SPREADS[0]]["straddle"])
        print(f"\n{name}: {len(days)} expiry days, {days[0]} to {days[-1]}, lot {INDEXES[name]['lot']}; both "
              f"replayed on {n}; the iron fly not replayable on {res['missing_wings']} (a wing outside Dhan's window)")
        for spread in SPREADS:
            for k in ("straddle", "iron fly"):
                ts = res["by"][spread][k]
                print(f"  {k:<8} half-spread {spread:.1%}: {line(ts)}; worst day Rs{worst(ts):,.0f}")
        if name == "SENSEX":
            pl = per_lakh_of(res, m)
            if pl:
                print(f"  per Rs1 lakh of Kite's margin ({m['asof']}: straddle Rs{m['straddle_needed']:,.0f}, iron fly "
                      f"Rs{m['fly_needed']:,.0f}; today's margin on old days, a rough scale), at {READ_AT:.1%}: "
                      f"straddle Rs{pl['straddle']:+,.0f} a day, iron fly Rs{pl['iron fly']:+,.0f} a day")
            else:
                print("  margin: not yet read from Kite (the practice ticket asks it each SENSEX Thursday)")
            totals = {sp: sum(t["net"] for t in res["by"][sp]["iron fly"]) for sp in SPREADS}
            print(f"  reading: {reading(totals, pl)}")
            res["reading"] = reading(totals, pl)
        else:
            print(f"  for comparison, {EXPLORATION_4}")
        res["by"] = {f"{sp:.3f}": v for sp, v in res["by"].items()}
        saved["indexes"][name] = res
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(saved, indent=1, default=str))
    print(f"\nsaved: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

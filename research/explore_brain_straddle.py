"""
EXPLORATION, NOT EVIDENCE: can the brain keep the expiry-day straddle away from its bad days? Exploration
years only (Dhan's minutes, to 31 Oct 2024); the held-back years stay unread.

    PYTHONPATH=. .venv/bin/python research/explore_brain_straddle.py

Two findings stand in this project: the expiry-day straddle (sell the at-the-money call and put at 13:00
on expiry day, stop at 30% of the credit) is positive on all five indexes tried, but its rare large losses
are its weakness (INTRADAY_LOG steps 25, 28, 33); and the NIFTY brain forecasts BIG days (a move larger
than usual) with skill, +4.55% in 8 of 9 years (step 24). If the brain's BIG forecast for an expiry day is
high, a seller should perhaps stand aside. This checks whether it would have helped.

EVERYTHING BELOW WAS FIXED ON 2 DEC 2026, BEFORE THIS WAS RUN.

The forecast   the brain's walk-forward P(BIG) for the expiry session, from the model fitted only on earlier
               months (brain.model.walk_forward, as run_brain.py backfill), written after the previous
               session's close: known the evening before, hours before the 13:00 entry.
The filter     skip the straddle when that P(BIG) is in the top third of every forecast the brain made
               before it (the cut moves with time and never sees later forecasts).
The trades     research/explore_expiry.replay, entry 13:00, stop 30% of the credit, out at 15:15, today's
               lots and Zerodha fees; a half-spread of 0.2% (NIFTY's measured figure), and 0.5% beside it.
               NIFTY's expiry days from NSE's files; SENSEX, BANKNIFTY, FINNIFTY and MIDCPNIFTY by the rule
               of research/explore_expiry_more.py; all use NIFTY's forecast (the brain forecasts NIFTY only).

THE READING, FIXED IN ADVANCE, at the 0.2% half-spread:
  ADOPT FOR PAPER if, on NIFTY, the mean net of the skipped (top-third) days is below the mean of the kept
  days, at least half of NIFTY's worst tenth of trades fall on skipped days (a third would by chance), and
  on at least 3 of the 4 other indexes the skipped days' mean is below the kept days' mean.
  NOT ADOPTED otherwise.
ADOPT means only that the filter joins the forward replay (trading/fno/straddle_replay.py) as a second
variant beside the unfiltered one. No held-back data is read and no test slot is spent.
"""

from __future__ import annotations

import json
import statistics
import sys
from datetime import date, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "state" / "dhan" / "explore" / "brain_straddle.json"
ENTRY_BAR, STOP = "12:59", 0.30
SPREADS = (0.002, 0.005)
TOP = 2 / 3                      # the top third is skipped
MIN_PRIOR = 250                  # forecasts needed before a cut is trusted
WORST = 0.10


def forecast_for(expiry: date, preds: list[dict]) -> dict | None:
    """The forecast about `expiry`: made after the last session before it, within 6 days (a forecast older
    than that is about another session)."""
    before = [p for p in preds if date.fromisoformat(p["day"]) < expiry]
    if not before:
        return None
    last = before[-1]
    if (expiry - date.fromisoformat(last["day"])).days > 6:
        return None
    prior = [p["p"] for p in before[:-1]]
    if len(prior) < MIN_PRIOR:
        return None
    cut = statistics.quantiles(prior, n=300)[int(TOP * 300) - 1]
    return {"made_after": last["day"], "p": last["p"], "cut": round(cut, 4), "skip": last["p"] >= cut}


def stats(trades: list[dict]) -> dict:
    """trades: {day, net, skip}. The two groups, and where the worst trades fall."""
    kept = [t["net"] for t in trades if not t["skip"]]
    skipped = [t["net"] for t in trades if t["skip"]]
    worst_n = max(1, round(WORST * len(trades)))
    worst = sorted(trades, key=lambda t: t["net"])[:worst_n]
    return {"n": len(trades), "kept": len(kept), "skipped": len(skipped),
            "mean_all": round(statistics.mean(t["net"] for t in trades), 1) if trades else 0.0,
            "mean_kept": round(statistics.mean(kept), 1) if kept else None,
            "mean_skipped": round(statistics.mean(skipped), 1) if skipped else None,
            "total_all": round(sum(t["net"] for t in trades), 0), "total_kept": round(sum(kept), 0),
            "worst_all": round(min((t["net"] for t in trades), default=0.0), 0),
            "worst_kept": round(min(kept, default=0.0), 0),
            "worst_tenth_on_skipped": round(sum(t["skip"] for t in worst) / len(worst), 3) if worst else 0.0}


def judge(by_index: dict[str, dict]) -> tuple[bool, str]:
    n = by_index.get("NIFTY")
    if not n or n["mean_kept"] is None or n["mean_skipped"] is None:
        return False, "no NIFTY result"
    nifty_ok = n["mean_skipped"] < n["mean_kept"] and n["worst_tenth_on_skipped"] >= 0.5
    others = [k for k in by_index if k != "NIFTY"]
    agree = sum(1 for k in others if by_index[k]["mean_skipped"] is not None and by_index[k]["mean_kept"] is not None
                and by_index[k]["mean_skipped"] < by_index[k]["mean_kept"])
    ok = nifty_ok and agree >= 3
    why = (f"NIFTY: skipped days' mean {'below' if n['mean_skipped'] < n['mean_kept'] else 'NOT below'} the kept days', "
           f"{n['worst_tenth_on_skipped']:.0%} of its worst tenth on skipped days (needed 50%); "
           f"other indexes agreeing: {agree} of {len(others)} (needed 3)")
    return ok, why


def brain_forecasts() -> list[dict]:
    import run_brain                                    # the brain's own record: the same start and the same line
    from brain import data, features, model
    rows = [r for r in features.build(data.load_indexes(), data.load_fii_long_share()) if r["day"] <= run_brain.EXPLORE_TO]
    return model.walk_forward(rows, "big", first=run_brain.RECORD_FROM, last=run_brain.EXPLORE_TO)


def main() -> int:
    from research.explore_expiry import replay
    from research.explore_expiry_more import LOTS, MORE, expiry_days, sessions
    from research.explore_straddle import half_spread
    from research.power_expiry import nifty_days
    from trading.fno import dhan_data as dd
    print("EXPLORATION, NOT EVIDENCE: the expiry-day straddle with the brain's BIG forecast as a filter; rules and "
          "reading fixed on 2 Dec 2026, before this ran")
    preds = brain_forecasts()
    if not preds:
        print("no brain forecasts: NSE's index files are not on this machine")
        return 2
    plan = [("NIFTY", dd.ROOT, 65, nifty_days())]
    for name, lot in LOTS.items():
        root = MORE / name
        plan.append((name, root, lot, expiry_days(sessions(root), lambda d, r=root: dd.load_day(d, offsets=(0,), root=r))))
    results: dict[str, dict] = {}
    trades_out: dict[str, list] = {}
    for name, root, lot, days in plan:
        rows = {s: [] for s in SPREADS}
        for d in days:
            f = forecast_for(d, preds)
            if f is None:
                continue
            bars = dd.load_day(d, root=root)
            for s in SPREADS:
                t = replay(bars, ENTRY_BAR, STOP, "straddle", half_spread(s), lot=lot)
                if t:
                    rows[s].append({"day": d.isoformat(), "net": t["net"], "R": t["R"], "reason": t["reason"], **f})
        if not rows[SPREADS[0]]:
            print(f"  {name}: no expiry day with both a forecast and minutes")
            continue
        results[name] = {f"{s:.1%}": stats(rows[s]) for s in SPREADS}
        trades_out[name] = rows[SPREADS[0]]
        a = results[name][f"{SPREADS[0]:.1%}"]
        b = results[name][f"{SPREADS[1]:.1%}"]
        print(f"  {name:<10} {a['n']:3d} expiry days, {a['skipped']} skipped: mean net Rs{a['mean_kept']:+,.0f} kept, "
              f"Rs{(a['mean_skipped'] or 0):+,.0f} skipped; total Rs{a['total_all']:+,.0f} all, Rs{a['total_kept']:+,.0f} kept; "
              f"worst Rs{a['worst_all']:+,.0f} all, Rs{a['worst_kept']:+,.0f} kept; worst tenth on skipped days "
              f"{a['worst_tenth_on_skipped']:.0%} | at 0.5%: kept Rs{b['mean_kept']:+,.0f}, skipped Rs{(b['mean_skipped'] or 0):+,.0f}")
    ok, why = judge({k: v[f"{SPREADS[0]:.1%}"] for k, v in results.items()})
    print(f"\nby the reading fixed in advance: {'ADOPT FOR PAPER' if ok else 'NOT ADOPTED'} ({why})")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"written": datetime.now().isoformat(timespec="seconds"), "results": results,
                               "verdict": "ADOPT FOR PAPER" if ok else "NOT ADOPTED", "why": why,
                               "trades": trades_out}, indent=1))
    print(f"saved: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

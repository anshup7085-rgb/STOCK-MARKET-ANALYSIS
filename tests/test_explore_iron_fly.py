"""
research/explore_iron_fly.py on made-up SENSEX days: the wings sit at the strikes nearest the break-evens; on a
quiet afternoon both structures win and the straddle wins more; on a jump the iron fly's loss stays inside its
wings while the straddle's does not; a wing outside Dhan's window is counted, never filled in; Kite's margin is
scaled to the replay's lot; and the reading fixed in research/IRON_FLY_2026-12-08.md comes out as written.
Run: PYTHONPATH=. python tests/test_explore_iron_fly.py
"""

from __future__ import annotations

import math
import tempfile
from datetime import date
from pathlib import Path

from research import explore_iron_fly as ef
from research.explore_straddle import minutes
from trading.fno.dhan_data import Bar
from trading.journal import Journal


def day(jump_at: str | None = None, jump: float = 600.0, tv: float = 400.0) -> dict:
    """SENSEX at 85,010, or 85,010 + jump from jump_at; each option is intrinsic value plus time value melting to
    15:30 and falling off fast away from the index, as on an expiry afternoon; Dhan's window is ATM-10 to ATM+10
    around the index at each minute."""
    out = {}
    for i, hm in enumerate(minutes("09:15", "15:29")):
        s = 85010.0 + (jump if jump_at and hm >= jump_at else 0.0)
        left = (375 - i) / 375
        atm = round(s / 100) * 100
        bars = {}
        for off in range(-10, 11):
            k = atm + 100 * off
            for right in ("CALL", "PUT"):
                intrinsic = max(s - k, 0) if right == "CALL" else max(k - s, 0)
                px = round(intrinsic + 2 + tv * left * math.exp(-((k - s) / 200) ** 2), 2)
                bars[(off, right)] = Bar(k, px, px, px, px, 1000, 1000, None, s)
        out[hm] = bars
    return out


def test_the_wings_sit_at_the_break_evens():
    b = day()
    c, p = b["12:59"][(0, "CALL")], b["12:59"][(0, "PUT")]
    assert c.strike == 85000 and round((c.close + p.close) / 100) * 100 == ef.wing_for(b, 100.0)
    assert ef.wing_for(b, 100.0) % 100 == 0 and ef.wing_for(b, 100.0) >= 100


def test_quiet_day_both_win_the_straddle_more_and_a_jump_is_capped_only_by_the_wings():
    s, f, w = ef.replay_day(day(), 20, 100.0, 0.005)
    assert s["net"] > f["net"] > 0 and f["wing"] == w
    s, f, w = ef.replay_day(day(jump_at="14:00", jump=900.0), 20, 100.0, 0.005)
    assert s["reason"] == "stop" and s["exit"] == "14:00" and s["net"] < -0.3 * s["credit"] * 2   # far past its stop
    assert f["net"] > s["net"]                                              # the wings paid on the jump
    assert f["net"] >= -(w * 20) - 600                                     # never past the wings, plus costs


def test_a_wing_outside_the_window_is_counted_not_filled():
    days = [date(2024, 1, 4), date(2024, 1, 11)]
    wide = day(tv=4000.0)                                                   # a credit so big the wings fall outside
    res = ef.study("SENSEX", days, lambda d: day() if d == days[0] else wide)
    assert res["missing_wings"] == 1
    assert len(res["by"][0.002]["straddle"]) == len(res["by"][0.002]["iron fly"]) == 1


def test_margin_is_read_from_the_practice_journal_and_scaled_to_the_lot():
    root = Path(tempfile.mkdtemp())
    j = Journal(root / "journal.jsonl", "rehearsal")
    assert ef.margin_reading(root / "journal.jsonl") is None
    j.append("RH_FLY_MARGIN", asof="2026-12-10", lot=20, straddle_needed=None, fly_needed=None, note="not read")
    assert ef.margin_reading(root / "journal.jsonl") is None
    j.append("RH_FLY_MARGIN", asof="2027-01-07", lot=25, straddle_needed=250000.0, fly_needed=50000.0)
    m = ef.margin_reading(root / "journal.jsonl")
    assert m["asof"] == "2027-01-07"
    res = {"by": {0.005: {"straddle": [{"net": 1000.0}], "iron fly": [{"net": 300.0}]}}}
    pl = ef.per_lakh_of(res, m)                                             # 25-lot margins scaled to 20 lots
    assert round(pl["straddle"], 2) == round(1000 / 200000 * 100000, 2) and round(pl["iron fly"], 2) == 750.0


def test_the_reading_is_the_one_fixed_in_advance():
    assert "DROPPED" in ef.reading({0.002: 100.0, 0.005: -1.0}, None)
    assert "waits for Kite" in ef.reading({0.002: 100.0, 0.005: 1.0}, None)
    assert "paper-tracked" in ef.reading({0.002: 1.0, 0.005: 1.0}, {"straddle": 100.0, "iron fly": 100.0})
    assert "insurance that costs return" in ef.reading({0.002: 1.0, 0.005: 1.0}, {"straddle": 100.0, "iron fly": 99.0})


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

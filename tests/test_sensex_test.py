"""
trading/fno/sensex_test.py on made-up records: the registration is bound; the SENSEX expiry days are Thursdays,
stepping back over holidays, unless a saved contract says otherwise; the bar is computed once from
exploration and never again; days count from the replay journal (no trade = 0, unfillable = -1, unsaved =
waiting); the verdict comes only at day 110 and is written once.
Run: PYTHONPATH=. python tests/test_sensex_test.py
"""

from __future__ import annotations

import json
import random
import shutil
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from market.config import IST
from trading.fno import sensex_test as st
from trading.journal import Journal

REPO = Path(__file__).resolve().parents[1]


def _repo(tmp: Path, exploration: list[float] | None) -> Path:
    (tmp / "research").mkdir(parents=True)
    shutil.copyfile(REPO / "research" / "PREREGISTRATION_5.md", tmp / "research" / "PREREGISTRATION_5.md")
    if exploration is not None:
        p = tmp / "state" / "dhan" / "explore" / "power_expiry.json"
        p.parent.mkdir(parents=True)
        trades = [{"index": "SENSEX", "R_a": r} for r in exploration] + [{"index": "NIFTY", "R_a": -9.0}]
        p.write_text(json.dumps({"trades": trades}))
    return tmp


def _trade(j: Journal, day: date, r: float) -> None:
    j.append("XR_TRADE", asof=day.isoformat(), underlying="SENSEX", expiry=day.isoformat(), strike=85000.0, lot=20,
             result={"net": r * 2000 + 50, "R": r + 0.02}, cautious={"net": r * 2000, "R": r})


def test_the_registration_is_bound():
    assert st.check_registration() == st.REGISTRATION_SHA256
    tmp = Path(tempfile.mkdtemp()) / "r.md"
    tmp.write_text((REPO / "research" / "PREREGISTRATION_5.md").read_text() + " ")
    try:
        st.check_registration(tmp)
        raise AssertionError("an edited registration must be refused")
    except st.RegistrationMismatch:
        pass


def test_expiry_days_are_thursdays_unless_a_holiday_or_a_saved_contract_says_otherwise():
    days = st.expiry_days(date(2026, 12, 31), set(), {"2026-12-24"}, {2026})
    assert [d for d, _ in days] == [date(2026, 12, 10), date(2026, 12, 17), date(2026, 12, 23), date(2026, 12, 31)]
    assert all(k for _, k in days)
    days = st.expiry_days(date(2027, 1, 8), {date(2027, 1, 6)}, set(), {2026})
    assert days[-1] == (date(2027, 1, 6), True)                                  # Kite's own expiry date decides
    assert st.expiry_days(date(2027, 1, 14), set(), set(), {2026})[-1] == (date(2027, 1, 14), False)  # 2027 list missing
    assert st.expiry_days(date(2026, 12, 9), set(), set(), {2026}) == []


def test_the_bar_is_computed_once_from_exploration_and_kept():
    tmp = _repo(Path(tempfile.mkdtemp()), [g.gauss(0.3, 1.0) for g in [random.Random(1)] for _ in range(69)] + [-4.7])
    now = datetime(2026, 12, 9, 12, 0, tzinfo=IST)
    s = st.status(tmp, now)
    assert s["counted"] == 0 and s["verdict"] == "RUNNING" and s["bar"]["bar"] >= 2.5758
    assert s["bar"]["values"] == 70                                              # SENSEX only
    p = tmp / "state" / "dhan" / "explore" / "power_expiry.json"
    p.write_text(json.dumps({"trades": [{"index": "SENSEX", "R_a": x} for x in (5.0, -5.0) * 20]}))
    again = st.status(tmp, now)
    assert again["bar"] == s["bar"]                                              # never recomputed
    bars = Journal(tmp / "state" / "fno_replay" / "sensex_test.jsonl", "sensex-test").records(("XT_BAR",))
    assert len(bars) == 1
    assert "bar t >= " in st.line(s) and "0 of 110" in st.line(s)


def test_days_count_from_the_replay_and_the_verdict_comes_once_at_day_110():
    tmp = _repo(Path(tempfile.mkdtemp()), [g.gauss(0.3, 1.0) for g in [random.Random(2)] for _ in range(69)])
    j = Journal(tmp / "state" / "fno_replay" / "journal.jsonl", "fno-replay")
    days = [d for d, _ in st.expiry_days(date(2029, 6, 1), set(), set(), {2026})][:110]
    rng = random.Random(3)
    for d in days[:3]:
        _trade(j, d, rng.gauss(0.4, 1.0))
    j.append("XR_TRADE", asof=days[0].isoformat(), underlying="NIFTY", expiry=days[0].isoformat(),
             result={"net": 1, "R": 9.0}, cautious={"net": 1, "R": 9.0})       # NIFTY's: not counted
    j.append("XR_NONE", asof=days[3].isoformat(), underlying="SENSEX", expiry=days[3].isoformat(), why="halt")
    s = st.status(tmp, datetime.combine(days[5], datetime.min.time(), IST).replace(hour=20))
    assert s["counted"] == 4 and s["days"][3]["R"] == 0.0
    assert s["waiting"] == [days[4].isoformat(), days[5].isoformat()]           # not saved: to fill from Dhan
    assert s["verdict"] == "RUNNING" and "to fill from Dhan" in st.line(s)
    tj = Journal(tmp / "state" / "fno_replay" / "sensex_test.jsonl", "sensex-test")
    tj.append("XT_UNFILLABLE", asof=None, expiry=days[4].isoformat(), why="neither Kite nor Dhan")
    for d in days[5:]:
        _trade(j, d, rng.gauss(0.4, 1.0))
    end = datetime.combine(days[-1] + timedelta(days=1), datetime.min.time(), IST)
    s = st.status(tmp, end)
    assert s["counted"] == 110 and s["waiting"] == [] and s["days"][4]["R"] == -1.0
    assert s["verdict"] in ("PASS", "FAIL") and s["verdict"] == ("PASS" if s["t"] >= s["bar"]["bar"] else "FAIL")
    _trade(j, days[-1] + timedelta(days=7), -50.0)                               # day 111 changes nothing
    again = st.status(tmp, end + timedelta(days=8))
    assert again["verdict"] == s["verdict"] and again["counted"] == 110
    assert len(tj.records(("XT_VERDICT",))) == 1


def test_a_day_marked_missed_counts_once_a_fill_writes_its_result():
    tmp = _repo(Path(tempfile.mkdtemp()), [0.3] * 40 + [-0.2] * 29)
    j = Journal(tmp / "state" / "fno_replay" / "journal.jsonl", "fno-replay")
    days = [d for d, _ in st.expiry_days(date(2027, 3, 1), set(), set(), {2026, 2027})][:3]
    j.append("XR_MISSED", asof=days[0].isoformat(), underlying="SENSEX", expiry=days[0].isoformat(),
             why="the expiry day's minutes were not saved (no login that day)")
    at = datetime.combine(days[2], datetime.min.time(), IST).replace(hour=20)
    assert st.status(tmp, at)["waiting"][0] == days[0].isoformat()             # missed: still to fill
    _trade(j, days[0], 0.5)                                                      # the fill, written later
    _trade(j, days[0], -3.0)                                                     # a second result changes nothing
    s = st.status(tmp, at)
    assert s["days"][0]["day"] == days[0].isoformat() and s["days"][0]["R"] == 0.5, s["days"]
    assert days[0].isoformat() not in s["waiting"]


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

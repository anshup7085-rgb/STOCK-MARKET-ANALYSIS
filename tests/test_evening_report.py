"""
tools/evening_report.py on a fake feed: it reads a dip that was bought on a small day, a fall in fear and the
sector flows; it gives the real paper result and the every-signal what-if from the journals; on an expiry day it
waits for the straddle replay until 17:00 and then reports it; it builds only on a trading day after 15:50 and
once; the page escapes what it shows; and the Telegram alerts send the report's text once, with the page's link.
Run: PYTHONPATH=. python tests/test_evening_report.py
"""

from __future__ import annotations

import json
import tempfile
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from market.calendar import load_calendar
from market.config import IST
from tools import evening_report as er
from tools import telegram_alert as tg
from trading.journal import Journal

DAY = date(2026, 12, 18)                    # a Friday, no expiry
THU = date(2026, 12, 24)                    # a SENSEX expiry


def _minutes(day: date, open_: float, low: float, high: float, close: float) -> pd.DataFrame:
    """09:15 to 15:29: open, down to the low by 09:40, up to the high by 14:00, ease to the close."""
    idx = pd.date_range(datetime.combine(day, time(9, 15)), periods=375, freq="1min", tz="Asia/Kolkata")
    path = []
    for i in range(375):
        if i <= 25:
            v = open_ + (low - open_) * i / 25
        elif i <= 285:
            v = low + (high - low) * (i - 25) / 260
        else:
            v = high + (close - high) * (i - 285) / 89
        path.append(v)
    s = pd.Series(path, index=idx)
    return pd.DataFrame({"Open": s, "High": s + 0.5, "Low": s - 0.5, "Close": s})


class Feed:
    """Every symbol: 29 sessions before `day` with a 300-point range (or 3% of price), then `day` as asked."""

    def __init__(self, day: date, moves: dict | None = None):
        self.day, self.moves = day, moves or {}

    def _spec(self, sym):
        base = {"^NSEI": 25000.0, "^BSESN": 82000.0, "^NSEBANK": 63000.0, "^INDIAVIX": 15.0}.get(sym, 10000.0)
        prev = base + 280 if base > 1000 else base
        if sym == "^NSEI":
            return prev, (prev * 1.0028, prev - 80, prev + 140, prev + 120)
        if sym == "^INDIAVIX":
            return prev, (prev, prev * 0.96, prev * 1.01, prev * 0.967)
        c = prev * (1 + self.moves.get(sym, 0.3) / 100)
        return prev, (prev, min(prev, c) * 0.998, max(prev, c) * 1.002, c)

    def daily(self, sym):
        prev, (_, _, _, close) = self._spec(sym)
        days = pd.bdate_range(end=pd.Timestamp(self.day) - pd.Timedelta(days=1), periods=29, tz="Asia/Kolkata")
        closes = [prev - 10 * (28 - i) for i in range(29)]
        rng = 150 if prev > 1000 else prev * 0.015
        d = pd.DataFrame({"Close": closes, "High": [c + rng for c in closes], "Low": [c - rng for c in closes]},
                         index=days)
        today = pd.DataFrame({"Close": [close], "High": [close], "Low": [close]},
                             index=pd.DatetimeIndex([pd.Timestamp(self.day, tz="Asia/Kolkata")]))
        return pd.concat([d, today])

    def minutes(self, sym):
        _, (o, lo, hi, c) = self._spec(sym)
        return _minutes(self.day, o, lo, hi, c)

    def closes(self, symbols):
        idx = pd.DatetimeIndex([pd.Timestamp(self.day, tz="Asia/Kolkata") - pd.Timedelta(days=1),
                                pd.Timestamp(self.day, tz="Asia/Kolkata")])
        cols = {s: [100.0, 100.0 * (1.01 if n % 3 else 0.98)] for n, s in enumerate(symbols[:9])}
        cols["SUNPHARMA"] = [100.0, 104.4]
        return pd.DataFrame(cols, index=idx)


def _root() -> Path:
    return Path(tempfile.mkdtemp())


def _now(d: date, h: int, m: int = 0) -> datetime:
    return datetime.combine(d, time(h, m), tzinfo=IST)


def test_a_bought_dip_on_a_small_day_is_read_and_says_no_trade():
    r = er.build(DAY, Feed(DAY, {"^CNXPSUBANK": 1.6, "^CNXFMCG": -0.56}), _root(), load_calendar(), _now(DAY, 16))
    n = r["indexes"]["NIFTY"]
    assert abs(n["prev"] - 25280) < 1e-6 and abs(n["close"] - 25400) < 1e-6, n
    assert n["low_at"] == "09:40" and n["high_at"] == "14:00", n
    assert r["headline"] == "Dip bought on a small day", r["headline"]        # 220 points against 300
    names = [p[0] for p in r["patterns"]]
    assert names == ["Dip bought", "A small day", "Fear easing", "Money into PSU Bank, out of FMCG"], names
    assert "Reasons not checked" in r["patterns"][3][1] and "SUNPHARMA +4.4%" in r["patterns"][3][1]
    assert r["verdict"] == "NO TRADE"
    t = r["telegram"]
    assert t.startswith("Evening report, Fri 18 Dec") and "System: NO TRADE" in t, t
    assert "If every signal had been traded" in t and "Paper today" in t, t
    assert "Tue 22 Dec: NIFTY expiry" in t and "Thu 24 Dec: SENSEX expiry" in t, t
    assert any("description, not a forecast" in x for x in r["limits"])
    assert r["nifty_5m"][0] == ["09:15", round(n["open"], 2)] and len(r["nifty_5m"]) > 70


def test_the_shape_of_other_days():
    base = {"prev": 100.0, "open": 100.0, "chg_pct": 0.0}
    assert er.shape({**base, "high": 101.0, "high_at": "10:00", "low": 99.0, "low_at": "15:00", "close": 99.2})[0] \
        == "Rally sold"
    assert er.shape({**base, "high": 101.0, "high_at": "15:20", "low": 99.95, "low_at": "09:15", "close": 100.9})[0] \
        == "Steady climb"
    assert er.shape({**base, "high": 101.0, "high_at": "10:00", "low": 99.0, "low_at": "13:00", "close": 100.0})[0] \
        == "Two-way day"
    assert er.size({"high": 104.0, "low": 100.0, "avg_range20": 2.0})[0] == "big"
    assert er.fear({"close": 16.0, "chg_pct": 5.0})[0] == "Fear rising"


def test_the_paper_result_and_the_what_if_come_from_the_journals():
    root = _root()
    ex = Journal(root / "state" / "fno_explore" / "journal.jsonl", "fno-explore")
    ex.append("XP_EXIT", asof="2026-12-01", id="a-1", net=-500.0, R=-1.0, reason="stop", t="x")
    ex.append("XP_EXIT", asof=DAY.isoformat(), id="b-1", net=1200.0, R=0.8, reason="target", t="x")
    wi = Journal(root / "state" / "fno_whatif" / "journal.jsonl", "fno-explore")
    for k in range(3):
        wi.append("XP_EXIT", asof=DAY.isoformat(), id=f"w-{k}", net=-100.0, R=-0.2, reason="stop", t="x")
    lines = er.paper(root, DAY, load_calendar())
    assert lines[0] == "Paper today: 1 trade(s), net ₹+1,200 (₹+700 over 2 in all).", lines
    assert lines[1] == "If every signal had been traded: 3 trade(s), net ₹-300 (₹-300 over 3 in all).", lines
    assert er.paper(_root(), DAY, load_calendar())[0].startswith("Paper today: no trades")


def _logged_in(root: Path, day: date) -> None:
    p = root / "state" / "rehearsal" / "today.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"day": day.isoformat(), "ticket": True, "why": "a ticket at 13:00"}))


def test_an_expiry_day_with_no_login_is_reported_missed_without_waiting():
    cal, root, out = load_calendar(), _root(), _root()
    assert er.reason_to_wait(_now(THU, 15, 50), cal, out, root) is None          # no replay is coming
    got = [x for x in er.paper(root, THU, cal) if x.startswith("SENSEX")]
    assert got == ["SENSEX expiry today: MISSED, no login today, so its option minutes were not saved. "
                   "The forward test must fill it from Dhan later."], got
    r = er.build(THU, Feed(THU), root, cal, _now(THU, 16))
    assert "SENSEX expiry today: MISSED" in r["telegram"], r["telegram"]


def test_an_expiry_day_waits_for_the_replay_then_reports_it():
    cal, root, out = load_calendar(), _root(), _root()
    _logged_in(root, THU)
    assert er.reason_to_wait(_now(THU, 16, 0), cal, out, root).startswith("waiting until 17:00 for the SENSEX")
    assert er.reason_to_wait(_now(THU, 17, 0), cal, out, root) is None           # builds without it after 17:00
    assert any("not written yet" in x for x in er.paper(root, THU, cal))
    rj = Journal(root / "state" / "fno_replay" / "journal.jsonl", "fno-replay")
    rj.append("XR_TRADE", asof=THU.isoformat(), underlying="SENSEX", expiry=THU.isoformat(),
              result={"net": 2500.0}, cautious={"net": 1800.0, "R": 0.42})
    assert er.reason_to_wait(_now(THU, 16, 0), cal, out, root) is None
    got = [x for x in er.paper(root, THU, cal) if x.startswith("SENSEX")]
    assert got == ["SENSEX expiry straddle, replayed: net ₹+2,500 at the 0.2% spread, ₹+1,800 at 0.5% (+0.42R)."], got


def test_it_builds_only_on_a_trading_day_after_1550_and_once():
    cal, out, root = load_calendar(), _root(), _root()
    assert er.reason_to_wait(_now(date(2026, 12, 19), 16), cal, out, root) == "not a trading day"   # Saturday
    assert er.reason_to_wait(_now(DAY, 15, 49), cal, out, root).startswith("builds between")
    assert er.reason_to_wait(_now(DAY, 23, 5), cal, out, root).startswith("builds between")
    assert er.reason_to_wait(_now(DAY, 15, 50), cal, out, root) is None
    (out / f"{DAY}.json").write_text("{}")
    assert er.reason_to_wait(_now(DAY, 16), cal, out, root) == "already built today"


def test_missing_bars_are_no_data_not_a_guess():
    class Empty(Feed):
        def minutes(self, sym):
            return pd.DataFrame(columns=["Open", "High", "Low", "Close"])
    try:
        er.build(DAY, Empty(DAY), _root(), load_calendar())
    except er.NoData as exc:
        assert "no minutes" in str(exc)
    else:
        raise AssertionError("built a report without today's bars")


def test_the_page_escapes_what_it_shows():
    r = er.build(DAY, Feed(DAY), _root(), load_calendar(), _now(DAY, 16))
    r["sectors"]["<b>x</b>"] = 0.1
    r["nifty_5m"].append(["15:29", 1.0])
    r["paper"] = ["</script><script>alert(1)</script>"]
    p = er.page(r)
    assert "<b>x</b>" not in p and "&lt;b&gt;x&lt;/b&gt;" in p
    assert "<script>alert(1)" not in p
    assert p.count("</script>") == 2                             # the data block and the chart, nothing more
    assert "NO TRADE" in p and "href=index.html" in p


def test_telegram_sends_the_report_once_with_its_link():
    rep, root, got = _root(), _root(), []
    (rep / f"{DAY}.json").write_text(json.dumps({"telegram": "Evening report, Fri 18 Dec\nSystem: NO TRADE"}))
    n = tg.Notifier(got.append, root, link="https://dash.example/", log=lambda *a: None, reports=rep)
    assert n.step(_now(DAY, 16, 5)) == [f"{DAY}:report"]
    assert got == ["Evening report, Fri 18 Dec\nSystem: NO TRADE\nhttps://dash.example/report.html"], got
    assert n.step(_now(DAY, 16, 10)) == []                         # once
    again = tg.Notifier(got.append, root, log=lambda *a: None, reports=rep)
    assert again.step(_now(DAY, 17, 0)) == []                      # a restart does not send it again
    late = tg.Notifier([].append, _root(), log=lambda *a: None, reports=rep)
    assert late.step(_now(DAY, 23, 45)) == []                      # too late in the day
    none = tg.Notifier(got.append, _root(), log=lambda *a: None)
    assert none.step(_now(DAY, 16, 5)) == []                       # no reports folder given: nothing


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

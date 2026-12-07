"""
trading/fno/expiry_paper.py on a fake Kite with a clock: it sells the at-the-money SENSEX straddle at the bid at
13:00, marks it at the ask every 10 seconds, and buys it back at 15:15 on a quiet afternoon or at the stop on a
sharp move; it skips a start after 13:01 and a kill switch; a restart picks up the open trade; NIFTY is left to the
explorer; and nothing but instruments, last prices and quotes is asked of Kite.
Run: PYTHONPATH=. python tests/test_expiry_paper.py
"""

from __future__ import annotations

import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from market.config import IST
from trading.fno import expiry_paper as ep
from trading.journal import Journal

THU = date(2026, 12, 10)


class Clock:
    def __init__(self, h, m, s=0):
        self.t = datetime(2026, 12, 10, h, m, s, tzinfo=IST)

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += timedelta(seconds=s)


class FakeKite:
    """SENSEX at 85,010 until `jump_at`, then 85,700; each option's mid is its intrinsic value plus time value that
    melts towards 15:30; the spread is 1 rupee either side. Only the three read methods exist."""

    def __init__(self, clock, jump_at=None, nifty=True):
        self.clock, self.jump_at, self.nifty, self.asked = clock, jump_at, nifty, []

    def instruments(self, exch):
        self.asked.append(("instruments", exch))
        if exch == "NFO":
            return [{"name": "NIFTY", "instrument_type": "CE", "expiry": THU, "strike": 26000.0, "lot_size": 65,
                     "tradingsymbol": "NIFTY26D1026000CE"}] if self.nifty else []
        return [{"name": "SENSEX", "instrument_type": t, "expiry": THU, "strike": float(k), "lot_size": 20,
                 "tradingsymbol": f"SENSEX26D10{k}{t}"} for k in (84800, 84900, 85000, 85100, 85200) for t in ("CE", "PE")]

    def level(self):
        hm = self.clock.t.strftime("%H:%M")
        return 85700.0 if self.jump_at and hm >= self.jump_at else 85010.0

    def ltp(self, keys):
        self.asked.append(("ltp", tuple(keys)))
        return {keys[0]: {"last_price": self.level()}}

    def quote(self, keys):
        self.asked.append(("quote", len(keys)))
        s = self.level()
        left = max(0.0, (datetime(2026, 12, 10, 15, 30, tzinfo=IST) - self.clock.t).total_seconds() / 9000)
        out = {}
        for key in keys:
            k, typ = float(key[-7:-2]), key[-2:]
            mid = (max(s - k, 0) if typ == "CE" else max(k - s, 0)) + 2 + 150 * left
            out[key] = {"depth": {"buy": [{"price": round(mid - 1, 2), "quantity": 100}],
                                  "sell": [{"price": round(mid + 1, 2), "quantity": 100}]}}
        return out


def test_a_quiet_afternoon_is_sold_at_the_bid_and_bought_back_at_the_ask_at_1515():
    c, out = Clock(9, 30), Path(tempfile.mkdtemp())
    kite = FakeKite(c)
    recs = ep.run(kite, c.now, c.sleep, out, log=lambda *a: None)
    assert [r["underlying"] for r in recs] == ["SENSEX"]                         # NIFTY is the explorer's
    r = recs[0]
    assert r["strike"] == 85000.0 and r["reason"] == "time" and r["exit_at"][11:19] == "15:15:00"
    assert r["lot"] == 20 and r["net"] > 0 and r["R"] > 0
    e = Journal(out / "journal.jsonl", "expiry-paper").records(("EP_ENTRY",))[0]["payload"]
    assert e["entry_at"][11:19] == "13:00:00"
    assert e["sold"] == {"CE": 161.0, "PE": 151.0}                             # the bids at 13:00 (mids 162 and 152)
    assert abs(r["credit"] - sum(e["sold"].values()) * 20) < 0.01
    assert {a[0] for a in kite.asked} == {"instruments", "ltp", "quote"}       # read-only
    ticks = (out / "ticks" / "2026-12-10.jsonl").read_text().splitlines()
    assert 805 <= len(ticks) <= 815                                              # every 10 seconds, 13:00 to 15:15
    b = ep.book(out)
    assert b["trades"] == 1 and b["by"]["SENSEX"]["wins"] == 1 and "1 trade(s)" in ep.line(b)


def test_a_sharp_move_hits_the_stop():
    c = Clock(12, 50)
    out = Path(tempfile.mkdtemp())
    r = ep.run(FakeKite(c, jump_at="14:00"), c.now, c.sleep, out, log=lambda *a: None)[0]
    assert r["reason"] == "stop" and r["exit_at"][11:16] == "14:00" and r["net"] < 0
    assert r["net"] <= -0.3 * r["credit"]


def test_too_late_or_killed_means_no_trade_and_says_why():
    c, out = Clock(13, 5), Path(tempfile.mkdtemp())
    recs = ep.run(FakeKite(c), c.now, c.sleep, out, log=lambda *a: None)
    assert recs == [{"underlying": "SENSEX", "day": "2026-12-10",
                     "why": "started after 13:01, too late for the 13:00 entry (the replay still keeps the day)"}]
    assert ep.run(FakeKite(c), c.now, c.sleep, out, log=lambda *a: None) == []  # decided once a day
    c, out = Clock(11, 0), Path(tempfile.mkdtemp())
    (out / "KILL").write_text("holder said stop")
    recs = ep.run(FakeKite(c), c.now, c.sleep, out, log=lambda *a: None)
    assert "kill switch engaged" in recs[0]["why"]


def test_a_restart_picks_up_the_open_trade():
    c = Clock(12, 59)
    out = Path(tempfile.mkdtemp())
    kite = FakeKite(c)
    p = ep.pick(kite, "SENSEX", kite.instruments("BFO"))
    c.t = c.t.replace(hour=13, minute=0)
    t = ep.open_trade("SENSEX", p, c.now())
    Journal(out / "journal.jsonl", "expiry-paper").append("EP_ENTRY", asof="2026-12-10", **t)
    c.t = c.t.replace(hour=14, minute=30)                                        # the server came back at 14:30
    recs = ep.run(kite, c.now, c.sleep, out, log=lambda *a: None)
    assert len(recs) == 1 and recs[0]["reason"] == "time" and recs[0]["strike"] == t["strike"]
    assert len(Journal(out / "journal.jsonl", "expiry-paper").records(("EP_ENTRY",))) == 1


def test_a_day_with_nothing_expiring_does_nothing():
    c = Clock(9, 30)
    c.t = c.t.replace(day=9)
    assert ep.run(FakeKite(c), c.now, c.sleep, Path(tempfile.mkdtemp()), log=lambda *a: None) == []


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

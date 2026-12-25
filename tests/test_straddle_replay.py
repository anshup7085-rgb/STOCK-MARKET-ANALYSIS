"""
trading/fno/straddle_replay.py on made-up saved minutes: the at-the-money strike is found by put-call parity;
a quiet expiry afternoon ends at the 15:15 square-off with a profit and a sharp move ends at the stop; the
cautious spread costs more; an expiry day whose minutes were never saved is marked missed once; future
expiries and the held-back years are not read; a live paper trade of the same day is shown beside it.
Run: PYTHONPATH=. python tests/test_straddle_replay.py
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from market.config import IST
from trading.fno import straddle_replay as sr

STRIKES = (25950, 26000, 26050)


def _spot(t: datetime, jump_at: str | None, base: float = 26010.0) -> float:
    s = base
    if jump_at and t.strftime("%H:%M") >= jump_at:
        s += 300.0
    return s


def _write(folder: Path, day: date, jump_at: str | None = None, sessions=(0,), manifest=True,
           strikes=STRIKES, base=26010.0, name="NIFTY", lot=None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for k in strikes:
        for right in ("CE", "PE"):
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["time", "open", "high", "low", "close", "volume", "oi"])
            for back in sessions:
                d = day - timedelta(days=back)
                t = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST)
                while t.strftime("%H:%M") <= "15:29":
                    s = _spot(t, jump_at if back == 0 else None, base)
                    left = (datetime(d.year, d.month, d.day, 15, 30, tzinfo=IST) - t).total_seconds() / 22500
                    tv = 2 + 60 * left
                    px = round(max(s - k, 0) + tv if right == "CE" else max(k - s, 0) + tv, 2)
                    w.writerow([t.isoformat(), px, px, px, px, 1000, 50000])
                    t += timedelta(minutes=1)
            fname = f"{name}26D{day.day:02d}{k}{right}.csv.gz"
            (folder / fname).write_bytes(gzip.compress(buf.getvalue().encode()))
            files[fname] = {"strike": float(k), "type": right, **({"lot": lot} if lot else {})}
    if manifest:
        (folder / "manifest.json").write_text(json.dumps({"files": files}))


AFTER = datetime(2026, 12, 15, 20, 0, tzinfo=IST)


def test_a_quiet_afternoon_and_a_sharp_move():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        quiet, jump = date(2026, 12, 1), date(2026, 12, 8)
        _write(root / "min" / quiet.isoformat(), quiet)
        _write(root / "min" / jump.isoformat(), jump, jump_at="14:00", manifest=False)    # strikes read from names
        out = sr.run(root / "min", root / "out", root, log=lambda *a: None, now=AFTER)
        by = {r["expiry"]: r for r in out}
        q, j = by[quiet.isoformat()], by[jump.isoformat()]
        assert q["strike"] == 26000 and j["strike"] == 26000
        assert q["result"]["reason"] == "time" and q["result"]["exit"] == "15:14" and q["result"]["net"] > 0
        assert j["result"]["reason"] == "stop" and j["result"]["exit"] == "14:00" and j["result"]["net"] < 0
        assert q["cautious"]["net"] < q["result"]["net"]
        assert sr.run(root / "min", root / "out", root, log=lambda *a: None, now=AFTER) == []      # written once
        s = sr.summary(root / "out")
        assert s["trades"] == 2 and s["wins"] == 1 and s["missed"] == []


def test_missed_future_and_held_back_days():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        missed = date(2026, 12, 1)
        _write(root / "min" / missed.isoformat(), missed, sessions=(7,))     # saved a week before, not on the day
        _write(root / "min" / "2026-12-22", date(2026, 12, 22))              # not yet expired
        _write(root / "min" / "2026-10-13", date(2026, 10, 13))              # in the held-back years
        out = sr.run(root / "min", root / "out", root, log=lambda *a: None, now=AFTER)
        assert out == [{"underlying": "NIFTY", "expiry": "2026-12-01",
                        "why": "the expiry day's minutes were not saved (no login that day)"}]
        assert sr.run(root / "min", root / "out", root, log=lambda *a: None, now=AFTER) == []
        assert sr.summary(root / "out")["missed"] == ["2026-12-01"]
        # on the expiry day itself before 15:20, nothing is read or marked
        today = date(2026, 12, 22)
        assert sr.run(root / "min", root / "out", root, log=lambda *a: None,
                      now=datetime(2026, 12, 22, 15, 0, tzinfo=IST)) == []
        del today


def test_the_live_paper_trade_of_the_day_is_shown_beside_it():
    from trading.journal import Journal
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        day = date(2026, 12, 1)
        _write(root / "min" / day.isoformat(), day)
        j = Journal(root / "state" / "fno_explore" / "journal.jsonl", "fno-explore")
        j.append("XP_INIT", "2026-11-01", capital=500000.0, feed_name="x", fee_card="x", note="")
        j.append("XP_EXIT", day.isoformat(), id="expiry_straddle-1", net=1234.0, R=0.2)
        out = sr.run(root / "min", root / "out", root, log=lambda *a: None, now=AFTER)
        assert out[0]["live_paper"] == {"net": 1234.0, "R": 0.2}


def test_sensex_thursdays_are_replayed_beside_nifty_with_their_own_lot():
    from trading.journal import Journal
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        nifty, sensex = date(2026, 12, 8), date(2026, 12, 10)
        _write(root / "min" / nifty.isoformat(), nifty)
        _write(root / "min" / "SENSEX" / sensex.isoformat(), sensex, strikes=(84900, 85000, 85100), base=85020.0,
               name="SENSEX", lot=20)
        # a NIFTY record written before the underlying was recorded still counts as NIFTY's
        j = Journal(root / "out" / "journal.jsonl", "fno-replay")
        j.append("XR_MISSED", asof="2026-12-08", expiry="2026-12-08", why="old record")
        out = sr.run(root / "min", root / "out", root, log=lambda *a: None, now=AFTER)
        assert [(r["underlying"], r["expiry"]) for r in out] == [("SENSEX", "2026-12-10")]
        t = out[0]
        assert t["strike"] == 85000 and t["lot"] == 20 and t["live_paper"] is None
        assert t["result"]["reason"] == "time" and t["cautious"]["net"] < t["result"]["net"]
        s = sr.summary(root / "out")
        assert set(s["by"]) == {"NIFTY", "SENSEX"} and s["by"]["SENSEX"]["trades"] == 1
        assert s["by"]["NIFTY"]["missed"] == ["2026-12-08"] and s["trades"] == 1


def test_expiry_days_with_nothing_saved_are_counted_missed_from_the_calendar():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        _write(root / "min" / "2026-12-01", date(2026, 12, 1))               # replayed
        _write(root / "min" / "2026-12-22", date(2026, 12, 22))              # saved, not yet replayed: pending
        sr.run(root / "min", root / "out", root, log=lambda *a: None, now=AFTER)
        plain = sr.summary(root / "out")
        assert plain["by"]["NIFTY"]["missed"] == [] and "SENSEX" not in plain["by"]   # as before, without `through`
        s = sr.summary(root / "out", through=date(2026, 12, 24), minutes=root / "min")
        assert s["by"]["NIFTY"]["unsaved"] == ["2026-12-08", "2026-12-15"], s["by"]["NIFTY"]
        assert s["by"]["NIFTY"]["missed"] == ["2026-12-08", "2026-12-15"] and s["by"]["NIFTY"]["trades"] == 1
        assert s["by"]["SENSEX"]["missed"] == ["2026-12-10", "2026-12-17", "2026-12-24"], s["by"]["SENSEX"]
        early = sr.summary(root / "out", through=date(2026, 12, 9), minutes=root / "min")
        assert early["by"]["NIFTY"]["missed"] == ["2026-12-08"] and "SENSEX" not in early["by"]


def test_the_lot_comes_from_the_manifest_else_the_days_exchange_lot():
    assert sr.lot_for("SENSEX", date(2026, 12, 10), {"files": {"a": {"lot": 20}, "b": {"lot": 20}}}) == 20
    assert sr.lot_for("SENSEX", date(2026, 12, 31), {}) == 20
    assert sr.lot_for("SENSEX", date(2027, 1, 7), {}) == 25
    assert sr.lot_for("NIFTY", date(2026, 12, 8), {"files": {"a": {"strike": 1}}}) == 65


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")

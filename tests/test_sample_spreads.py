"""
tools/sample_spreads.py on a fake Kite: it samples only indexes expiring today, waits for 13:00:05 and 15:15:05,
measures the half-spread of the strikes nearest the index, skips a one-sided quote, and stops past 15:15.
Run: PYTHONPATH=. python tests/test_sample_spreads.py
"""

from __future__ import annotations

import importlib.util
import tempfile
from datetime import date, datetime
from pathlib import Path

from market.config import IST
from trading.journal import Journal

spec = importlib.util.spec_from_file_location(
    "sample_spreads", Path(__file__).resolve().parents[1] / "tools" / "sample_spreads.py")
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

THU = date(2026, 12, 10)


class FakeKite:
    def __init__(self):
        self.quoted = []

    def instruments(self, exch):
        if exch != "BFO":
            return [{"name": "NIFTY", "instrument_type": "CE", "expiry": date(2026, 12, 15), "strike": 26000.0,
                     "tradingsymbol": "NIFTY26D1526000CE"}]
        return [{"name": "SENSEX", "instrument_type": t, "expiry": THU, "strike": float(k),
                 "tradingsymbol": f"SENSEX26D10{k}{t}"} for k in (84800, 84900, 85000, 85100, 85200) for t in ("CE", "PE")]

    def ltp(self, keys):
        return {keys[0]: {"last_price": 85010.0}}

    def quote(self, keys):
        self.quoted.append(keys)
        out = {}
        for k in keys:
            if k.endswith("85100PE"):
                out[k] = {"depth": {"buy": [{"price": 0, "quantity": 0}], "sell": [{"price": 101.0, "quantity": 20}]}}
            else:
                out[k] = {"depth": {"buy": [{"price": 99.0, "quantity": 40}], "sell": [{"price": 101.0, "quantity": 20}]}}
        return out


def test_it_samples_sensex_on_its_expiry_day_at_entry_and_square_off():
    clock = [datetime(2026, 12, 10, 9, 30, tzinfo=IST)]
    waits = []

    def sleep(s):
        waits.append(round(s))
        clock[0] = clock[0].fromtimestamp(clock[0].timestamp() + s, IST)

    out = Path(tempfile.mkdtemp())
    kite = FakeKite()
    recs = ss.run(kite, lambda: clock[0], sleep, out, log=lambda *a: None)
    assert [(r["underlying"], r["when"]) for r in recs] == [("SENSEX", "entry"), ("SENSEX", "square-off")]
    assert waits[0] == (13 * 3600 + 5) - (9 * 3600 + 30 * 60)
    r = recs[0]
    assert r["atm_strike"] == 85000.0 and abs(r["atm_half_spread"] - 0.01) < 1e-9
    assert sorted({leg["strike"] for leg in r["legs"]}) == [84900.0, 85000.0, 85100.0]
    assert any(leg.get("error") == "no two-sided quote" for leg in r["legs"])
    assert len(Journal(out / "journal.jsonl", "spreads").records(("SPREAD",))) == 2


def test_nothing_expiring_or_too_late_does_nothing():
    out = Path(tempfile.mkdtemp())
    assert ss.run(FakeKite(), lambda: datetime(2026, 12, 9, 10, 0, tzinfo=IST), lambda s: None, out, log=lambda *a: None) == []
    assert ss.run(FakeKite(), lambda: datetime(2026, 12, 10, 15, 30, tzinfo=IST), lambda s: None, out, log=lambda *a: None) == []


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

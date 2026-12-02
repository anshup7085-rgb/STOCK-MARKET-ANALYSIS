"""
research/explore_brain_straddle.py's logic on made-up forecasts and trades: the forecast used for an expiry
day is the one written after the session before it; the skip cut is the top third of earlier forecasts
only, never later ones; the groups and the worst tenth are counted right; the reading needs NIFTY and
three of the four other indexes.
Run: PYTHONPATH=. python tests/test_brain_straddle.py
"""

from __future__ import annotations

from datetime import date, timedelta

from research import explore_brain_straddle as bs


def _preds(n=400, start=date(2016, 1, 4)):
    out, d = [], start
    for i in range(n):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append({"day": d.isoformat(), "p": round(0.3 + 0.4 * ((i * 37) % 100) / 100, 4), "base": 0.5, "y": i % 2})
        d += timedelta(days=1)
    return out


def test_the_forecast_is_the_evening_before_and_the_cut_sees_only_the_past():
    preds = _preds()
    expiry = date.fromisoformat(preds[300]["day"])
    f = bs.forecast_for(expiry, preds)
    assert f["made_after"] == preds[299]["day"] and f["p"] == preds[299]["p"]
    late = [dict(q, p=0.99) for q in preds[300:]]                 # later forecasts must not move the cut
    assert bs.forecast_for(expiry, preds[:300] + late)["cut"] == f["cut"]
    assert bs.forecast_for(date.fromisoformat(preds[100]["day"]), preds) is None      # too few earlier forecasts
    assert bs.forecast_for(date(2030, 1, 1), preds) is None                           # a stale forecast is not used


def test_groups_worst_tenth_and_the_reading():
    trades = [{"day": str(i), "net": float(n), "skip": s} for i, (n, s) in enumerate(
        [(100, False)] * 7 + [(-500, True), (-400, True), (50, True)])]
    st = bs.stats(trades)
    assert st["kept"] == 7 and st["skipped"] == 3 and st["mean_kept"] == 100 and st["worst_all"] == -500
    assert st["worst_kept"] == 100 and st["worst_tenth_on_skipped"] == 1.0 and st["total_kept"] == 700
    good = {"NIFTY": st, **{k: st for k in ("SENSEX", "BANKNIFTY", "FINNIFTY")}, "MIDCPNIFTY": {**st, "mean_skipped": 200.0}}
    assert bs.judge(good)[0] is True
    two = {"NIFTY": st, "SENSEX": st, "BANKNIFTY": st, "FINNIFTY": {**st, "mean_skipped": 200.0}, "MIDCPNIFTY": {**st, "mean_skipped": 200.0}}
    assert bs.judge(two)[0] is False                                  # only two others agree
    weak = {**good, "NIFTY": {**st, "worst_tenth_on_skipped": 0.4}}
    assert bs.judge(weak)[0] is False                                 # NIFTY's worst trades not concentrated


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")

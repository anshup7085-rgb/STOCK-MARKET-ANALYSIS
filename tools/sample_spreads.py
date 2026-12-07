#!/usr/bin/env python3
"""
On an expiry day, write down the spread actually quoted for the at-the-money options at the straddle's entry
(13:00) and square-off (15:15): the yardstick for the half-spread the replay assumes (0.5% for SENSEX in
research/PREREGISTRATION_5.md section 6; 0.2% measured for NIFTY).

    `morning` starts it in the background with the day's login. It looks at which indexes expire today
    (NIFTY, SENSEX and the monthly ones, as tools/save_expiring_options.py lists them), waits until 13:00:05
    and 15:15:05 IST, and each time reads the best bid and ask of the call and put at the three strikes
    nearest the index. Past 15:15 or nothing expiring: it says so and stops.
    PYTHONPATH=. python tools/sample_spreads.py --now     # one sample at once (needs the login)

Read-only: instruments, last prices and quotes; it never touches an order endpoint. Each sample is one record
in state/spreads/journal.jsonl (hash-chained). Prints the median half-spread, never a price.
"""

from __future__ import annotations

import importlib.util
import os
import statistics
import sys
import time as _time
from datetime import date, datetime
from datetime import time as dtime
from pathlib import Path

from market.config import IST

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "state" / "spreads"
TIMES = (("entry", dtime(13, 0, 5)), ("square-off", dtime(15, 15, 5)))
NEAR = 3                                    # strikes nearest the index


def _underlyings() -> dict:
    spec = importlib.util.spec_from_file_location("save_expiring_options", REPO / "tools" / "save_expiring_options.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.UNDERLYINGS


def expiring_today(kite, today: date, underlyings: dict) -> dict[str, list[dict]]:
    """underlying -> its options expiring today (empty indexes left out)."""
    out, lists = {}, {}
    for name, u in underlyings.items():
        if u["fno"] not in lists:
            lists[u["fno"]] = kite.instruments(u["fno"])
        rows = [r for r in lists[u["fno"]] if str(r.get("name")) == name and r.get("expiry") == today
                and r.get("instrument_type") in ("CE", "PE")]
        if rows:
            out[name] = rows
    return out


def half(q: dict) -> dict | None:
    """Best bid and ask of one quote, and the half-spread as a fraction of the mid."""
    d = q.get("depth") or {}
    bids = [b for b in d.get("buy") or [] if b.get("price") and b.get("quantity")]
    asks = [a for a in d.get("sell") or [] if a.get("price") and a.get("quantity")]
    if not bids or not asks:
        return None
    bid, ask = float(bids[0]["price"]), float(asks[0]["price"])
    mid = (bid + ask) / 2
    if mid <= 0 or ask < bid:
        return None
    return {"bid": bid, "ask": ask, "half_spread": round((ask - bid) / 2 / mid, 6), "bid_qty": bids[0]["quantity"],
            "ask_qty": asks[0]["quantity"]}


def sample(kite, name: str, u: dict, rows: list[dict], when: str, now: datetime) -> dict:
    exch, sym = u["index"]
    level = (kite.ltp([f"{exch}:{sym}"]).get(f"{exch}:{sym}") or {}).get("last_price")
    if not level:
        return {"underlying": name, "when": when, "error": "no index level"}
    strikes = sorted({r["strike"] for r in rows}, key=lambda k: abs(k - level))[:NEAR]
    picked = [r for r in rows if r["strike"] in strikes]
    keys = [f"{u['fno']}:{r['tradingsymbol']}" for r in picked]
    quotes = kite.quote(keys) if keys else {}
    legs = []
    for r, k in zip(picked, keys):
        h = half(quotes.get(k) or {})
        legs.append({"symbol": r["tradingsymbol"], "strike": r["strike"], "type": r["instrument_type"],
                     **(h or {"error": "no two-sided quote"})})
    nearest = min(strikes, key=lambda k: abs(k - level))
    atm = [x["half_spread"] for x in legs if x["strike"] == nearest and "half_spread" in x]
    return {"underlying": name, "when": when, "at": now.isoformat(timespec="seconds"), "expiry": rows[0]["expiry"].isoformat(),
            "atm_strike": nearest, "atm_half_spread": statistics.median(atm) if atm else None, "legs": legs}


def run(kite, now_fn=lambda: datetime.now(IST), sleep=_time.sleep, out: Path = OUT, once: bool = False,
        log=print) -> list[dict]:
    from trading.journal import Journal
    j = Journal(out / "journal.jsonl", "spreads")
    today = now_fn().date()
    todo = expiring_today(kite, today, _underlyings())
    if not todo:
        log(f"spreads: nothing expires today ({today})")
        return []
    us = _underlyings()
    plan = [("now", now_fn().time())] if once else [(w, t) for w, t in TIMES if now_fn().time() < t]
    if not plan:
        log("spreads: past 15:15, nothing left to sample today")
        return []
    written = []
    for when, at in plan:
        wait = (datetime.combine(today, at, IST) - now_fn()).total_seconds()
        if wait > 0:
            sleep(wait)
        for name, rows in todo.items():
            try:
                rec = sample(kite, name, us[name], rows, when, now_fn())
            except Exception as exc:                            # noqa: BLE001 - one index failing must not stop the rest
                rec = {"underlying": name, "when": when, "error": f"{type(exc).__name__}: {str(exc)[:100]}"}
            j.append("SPREAD", asof=today.isoformat(), **rec)
            written.append(rec)
            hs = rec.get("atm_half_spread")
            log(f"spreads {name} {when}: " + (f"at-the-money half-spread {hs:.2%}" if hs is not None else rec.get("error", "no quote")))
    return written


def main() -> int:
    from kiteconnect import KiteConnect

    from trading.fno.feeds import refuse_secrets_in_env
    refuse_secrets_in_env()
    key, token = os.getenv("KITE_API_KEY"), os.getenv("KITE_ACCESS_TOKEN")
    if not key or not token:
        print("needs the day's login (KITE_API_KEY and KITE_ACCESS_TOKEN): `morning` starts this")
        return 2
    kite = KiteConnect(api_key=key)
    kite.set_access_token(token)
    run(kite, once="--now" in sys.argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())

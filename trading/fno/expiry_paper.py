"""
The expiry-day straddle on LIVE PRICES, PAPER: SENSEX on its Thursdays, and BANKNIFTY, FINNIFTY and MIDCPNIFTY
on their monthly expiry days. NIFTY's is traded by the live paper explorer (trading/fno/explore.py), so it is
left out here.

    `morning` starts it in the background with the day's login. On a day with none of these expiring it says so
    and stops. On an expiry day it waits for 13:00 and runs to 15:15.
    PYTHONPATH=. .venv/bin/python -m trading.fno.expiry_paper           # the same, by hand (needs the login)
    PYTHONPATH=. .venv/bin/python -m trading.fno.expiry_paper --book    # the paper book so far, no login needed

The rule is the replay's and the registered test's (research/PREREGISTRATION_5.md section 2): at 13:00 sell the
call and put of the at-the-money strike (the one, of the three nearest the index, whose call and put are closest
in price); buy both back if the loss reaches 30% of the credit, else at 15:15. What differs is the price:
  - fills at the touch of Kite's live quotes: each sale at the best bid, each purchase at the best ask, so the
    spread is paid as it really stood, not assumed;
  - the stop is checked every 10 seconds at the ask, nearer a stop resting at the exchange than the replay's
    once-a-minute close; a quote missing or one-sided keeps the last good ask (counted as carried);
  - fees from the fee card (Zerodha's F&O card, 1 April 2026) on every order; the lot Kite lists.
R = net / (1.5 x the stop + the costs in and out), as in the replay. It is reported beside the SENSEX test, never
part of its verdict (section 6 of the registration).

PAPER: Kite's instrument lists, last prices and quotes only; no order endpoint is touched and no broker order
exists. A KILL file (state/expiry_paper/KILL or state/KILL) stops new entries; open paper trades still close.
Records: state/expiry_paper/journal.jsonl (hash-chained: EP_ENTRY, EP_EXIT, EP_SKIP) and every mark in
state/expiry_paper/ticks/DATE.jsonl. A restart the same day picks up an open trade from the journal.
"""

from __future__ import annotations

import json
import os
import sys
import time as _time
from datetime import date, datetime, time
from pathlib import Path

from market.charges import FNO_ZERODHA, option_order_costs
from market.config import IST
from trading.fno.underlyings import UNDERLYINGS, expiring_today

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "state" / "expiry_paper"
TRADED = ("SENSEX", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
ENTRY_AT, ENTRY_UNTIL, SQUARE_OFF = time(13, 0, 0), time(13, 1, 0), time(15, 15, 0)
CHECK_S, RETRY_S, STOP, SLIP, NEAR = 10, 5, 0.30, 1.5, 3


def _cost(px: float, side: str, lot: int) -> float:
    return option_order_costs(px, lot, side, FNO_ZERODHA).total


def touch(q: dict | None) -> tuple[float, float] | None:
    """(best bid, best ask) of a live quote, or None when it is not two-sided."""
    d = (q or {}).get("depth") or {}
    bids = [b for b in d.get("buy") or [] if b.get("price") and b.get("quantity")]
    asks = [a for a in d.get("sell") or [] if a.get("price") and a.get("quantity")]
    if not bids or not asks or float(asks[0]["price"]) < float(bids[0]["price"]):
        return None
    return float(bids[0]["price"]), float(asks[0]["price"])


def pick(kite, name: str, rows: list[dict]) -> dict | None:
    """The at-the-money pair at this moment, with its touch, or None with no two-sided pair near the index."""
    u = UNDERLYINGS[name]
    exch, sym = u["index"]
    level = (kite.ltp([f"{exch}:{sym}"]).get(f"{exch}:{sym}") or {}).get("last_price")
    if not level:
        return None
    strikes = sorted({r["strike"] for r in rows}, key=lambda k: abs(k - level))[:NEAR]
    legs = {(r["strike"], r["instrument_type"]): r for r in rows if r["strike"] in strikes}
    keys = {k: f"{u['fno']}:{r['tradingsymbol']}" for k, r in legs.items()}
    quotes = kite.quote(list(keys.values()))
    best = None
    for k in strikes:
        ce, pe = touch(quotes.get(keys.get((k, "CE"), ""))), touch(quotes.get(keys.get((k, "PE"), "")))
        if ce is None or pe is None:
            continue
        gap = abs(sum(ce) / 2 - sum(pe) / 2)
        if best is None or gap < best["gap"]:
            best = {"gap": gap, "strike": k, "level": level, "ce": legs[(k, "CE")], "pe": legs[(k, "PE")],
                    "ce_touch": ce, "pe_touch": pe, "keys": [keys[(k, "CE")], keys[(k, "PE")]]}
    return best


def open_trade(name: str, p: dict, at: datetime) -> dict:
    lot = int(p["ce"].get("lot_size") or 0)
    sold = {"CE": p["ce_touch"][0], "PE": p["pe_touch"][0]}                   # sold at the best bid
    credit = sum(sold.values()) * lot
    cin = sum(_cost(px, "SELL", lot) for px in sold.values())
    cout_est = sum(_cost(px, "BUY", lot) for px in sold.values())
    stop = STOP * credit
    return {"underlying": name, "day": at.date().isoformat(), "entry_at": at.isoformat(timespec="seconds"),
            "strike": p["strike"], "index_level": p["level"], "lot": lot, "keys": p["keys"],
            "symbols": [p["ce"]["tradingsymbol"], p["pe"]["tradingsymbol"]], "sold": sold,
            "entry_half_spread": {t: round((a - b) / (a + b), 6) for t, (b, a) in (("CE", p["ce_touch"]), ("PE", p["pe_touch"]))},
            "credit": round(credit, 2), "costs_in": round(cin, 2), "stop": round(stop, 2),
            "risk": round(stop * SLIP + cin + cout_est, 2), "last_ask": {"CE": p["ce_touch"][1], "PE": p["pe_touch"][1]},
            "carried": 0, "label": "PAPER at the live touch; no order was sent"}


def mark(t: dict, quotes: dict) -> float:
    """Update the trade's last asks from the quotes and return its net Rs if bought back now, at the ask."""
    for key, typ in zip(t["keys"], ("CE", "PE")):
        tt = touch(quotes.get(key))
        if tt is None:
            t["carried"] += 1
        else:
            t["last_ask"][typ] = tt[1]
    lot = t["lot"]
    gross = sum(t["sold"][x] - t["last_ask"][x] for x in ("CE", "PE")) * lot
    return gross - t["costs_in"] - sum(_cost(t["last_ask"][x], "BUY", lot) for x in ("CE", "PE"))


def close(t: dict, net: float, at: datetime, reason: str) -> dict:
    return {"underlying": t["underlying"], "day": t["day"], "strike": t["strike"], "lot": t["lot"],
            "symbols": t["symbols"], "sold": t["sold"], "bought": dict(t["last_ask"]), "credit": t["credit"],
            "net": round(net, 2), "R": round(net / t["risk"], 4) if t["risk"] else None, "risk": t["risk"],
            "reason": reason, "exit_at": at.isoformat(timespec="seconds"), "carried": t["carried"],
            "label": "PAPER at the live touch; no order was sent"}


def _wait_until(at: time, now_fn, sleep) -> None:
    now = now_fn()
    wait = (datetime.combine(now.date(), at, IST) - now).total_seconds()
    if wait > 0:
        sleep(wait)


def run(kite, now_fn=lambda: datetime.now(IST), sleep=_time.sleep, out: Path = OUT, log=print,
        traded=TRADED) -> list[dict]:
    from trading.journal import Journal
    from trading.risk import KillSwitch
    j = Journal(out / "journal.jsonl", "expiry-paper")
    kill = KillSwitch([out / "KILL", out.parent / "KILL"])
    today = now_fn().date()
    done = [r for r in j.records() if r["asof"] == today.isoformat()]
    closed = {r["payload"]["underlying"] for r in done if r["type"] in ("EP_EXIT", "EP_SKIP")}
    open_ = {r["payload"]["underlying"]: dict(r["payload"]) for r in done
             if r["type"] == "EP_ENTRY" and r["payload"]["underlying"] not in closed}
    todo = {k: v for k, v in expiring_today(kite, today, traded).items() if k not in closed}
    if not todo and not open_:
        log(f"expiry paper: none of {', '.join(traded)} expires today ({today})")
        return []
    written = []

    def skip(name: str, why: str) -> None:
        rec = {"underlying": name, "day": today.isoformat(), "why": why}
        j.append("EP_SKIP", asof=today.isoformat(), **rec)
        written.append(rec)
        log(f"expiry paper {name}: no trade, {why}")

    for name in [n for n in todo if n not in open_]:                          # entries
        if now_fn().time() > ENTRY_UNTIL:
            skip(name, "started after 13:01, too late for the 13:00 entry (the replay still keeps the day)")
            continue
        _wait_until(ENTRY_AT, now_fn, sleep)
        why = kill.engaged()
        if why:
            skip(name, f"kill switch engaged ({why})")
            continue
        p = None
        while p is None and now_fn().time() <= ENTRY_UNTIL:
            try:
                p = pick(kite, name, todo[name])
            except Exception as exc:                                          # noqa: BLE001 - retried until 13:01
                log(f"expiry paper {name}: quote failed ({type(exc).__name__}), retrying")
            if p is None:
                sleep(RETRY_S)
        if p is None:
            skip(name, "no two-sided at-the-money call and put near the index by 13:01")
            continue
        t = open_trade(name, p, now_fn())
        if t["lot"] <= 0 or t["credit"] <= 0:
            skip(name, "no lot size or no credit in Kite's list")
            continue
        j.append("EP_ENTRY", asof=today.isoformat(), **t)
        open_[name] = t
        log(f"expiry paper {name}: sold the {t['strike']:.0f} straddle at the bid, credit Rs{t['credit']:,.0f} "
            f"(lot {t['lot']}); stop at a loss of Rs{t['stop']:,.0f}")
    ticks = out / "ticks" / f"{today.isoformat()}.jsonl"
    ticks.parent.mkdir(parents=True, exist_ok=True)
    while open_:                                                              # marks, stops, square-off
        now = now_fn()
        last = now.time() >= SQUARE_OFF
        keys = [k for t in open_.values() for k in t["keys"]]
        try:
            quotes = kite.quote(keys)
        except Exception as exc:                                              # noqa: BLE001 - the last asks stand
            quotes = {}
            log(f"expiry paper: quote failed ({type(exc).__name__}); last asks kept")
        for name, t in list(open_.items()):
            net = mark(t, quotes)
            with ticks.open("a") as fh:
                fh.write(json.dumps({"t": now.isoformat(timespec="seconds"), "underlying": name,
                                     "ask": t["last_ask"], "net": round(net, 2)}) + "\n")
            if net <= -t["stop"] or last:
                rec = close(t, net, now, "stop" if net <= -t["stop"] else "time")
                j.append("EP_EXIT", asof=today.isoformat(), **rec)
                written.append(rec)
                del open_[name]
                log(f"expiry paper {name}: bought back at the ask ({rec['reason']} at {now:%H:%M:%S}), "
                    f"net Rs{rec['net']:+,.0f}, R {rec['R']:+.3f}")
        if open_:
            nxt = min(CHECK_S, max(0.0, (datetime.combine(now.date(), SQUARE_OFF, IST) - now).total_seconds()))
            sleep(nxt if nxt > 0 else CHECK_S)
    return written


def book(out: Path = OUT) -> dict:
    """The paper book: every closed trade, totals overall and by index."""
    from trading.journal import Journal
    p = out / "journal.jsonl"
    recs = Journal(p, "expiry-paper").records() if p.exists() else []
    exits = [r["payload"] for r in recs if r["type"] == "EP_EXIT"]
    by: dict[str, dict] = {}
    for e in exits:
        b = by.setdefault(e["underlying"], {"trades": 0, "net": 0.0, "wins": 0})
        b["trades"] += 1
        b["net"] = round(b["net"] + e["net"], 2)
        b["wins"] += e["net"] > 0
    return {"trades": len(exits), "net": round(sum(e["net"] for e in exits), 2), "by": by,
            "skips": sum(r["type"] == "EP_SKIP" for r in recs), "last": exits[-1] if exits else None}


def line(b: dict) -> str:
    if not b["trades"]:
        return f"expiry straddle at live prices (paper): no trade yet; {b['skips']} day(s) skipped"
    each = "; ".join(f"{u} {v['trades']} trade(s) Rs{v['net']:+,.0f}" for u, v in b["by"].items())
    return f"expiry straddle at live prices (paper): {b['trades']} trade(s), net Rs{b['net']:+,.0f} ({each})"


def main() -> int:
    if "--book" in sys.argv:
        print(line(book()))
        return 0
    from kiteconnect import KiteConnect

    from trading.fno.feeds import refuse_secrets_in_env
    refuse_secrets_in_env()
    key, token = os.getenv("KITE_API_KEY"), os.getenv("KITE_ACCESS_TOKEN")
    if not key or not token:
        print("needs the day's login (KITE_API_KEY and KITE_ACCESS_TOKEN): `morning` starts this")
        return 2
    kite = KiteConnect(api_key=key)
    kite.set_access_token(token)
    run(kite)
    print(line(book()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

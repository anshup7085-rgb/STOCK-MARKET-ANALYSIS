"""
THE LIVE PATH, IN PRACTICE MODE: the SENSEX expiry-day straddle run exactly as a live trade would be, except that
no order exists. It is the development phase of research/DECISION_2026-12-07.md: everything a live step needs is
built and practised now, so that a PASS of research/PREREGISTRATION_5.md can be followed by a small live step
without months of building. Until then, and until ROADMAP's gates and the holder say so, it stays practice.

    `morning` starts it in the background with the day's login, beside the paper trader. On a SENSEX expiry day:
    13:00:00   it builds the TICKET: the strike, one lot, the price limits, the margin Kite's calculator asks for and
               what the account has (both read-only), the stop, the worst case, the charges, and the phrase to type
    13:00-13:03  the ticket waits on the dashboard (Today). The holder confirms by typing the phrase back
               (`SELL 1 SENSEX 85000 STRADDLE`), not by pressing a button: a reflex is not a decision
               (trading/confirm.py). Not confirmed by 13:03: no trade, journaled, and that is a result too
    on confirmation  the ORDERS it would send are written down exactly as Kite takes them: two SELL LIMIT orders
               priced at the bid when confirmed (never below the ticket's floor), and a resting stop-limit BUY per
               leg as protection if this program dies; then they are filled at the live touch, in practice
    13:03-15:15  it watches the pair every 10 seconds at the ask; at a loss of 30% of the credit, or at 15:15,
               it writes down the closing orders (cancel the resting stops; BUY LIMIT at the ask) and fills them

What it can never do: there is no order call in this file or anything it imports. Kite is asked only for its
instrument list, last prices, quotes, the margin calculator and the account's margins, all read-only. A KILL file
(state/rehearsal/KILL or state/KILL) stops new tickets. Records: state/rehearsal/journal.jsonl (hash-chained:
RH_TICKET, RH_FLY_MARGIN, RH_CONFIRMED, RH_UNCONFIRMED, RH_NOT_FILLED, RH_ORDERS, RH_EXIT), tickets and answers as files under
state/rehearsal/ for the dashboard (dashboard/serve.py: GET /api/tickets, POST /api/confirm), and
state/rehearsal/today.json, which tells the Telegram alerts (tools/telegram_alert.py) a ticket is coming.

The stop. The tested rule's stop is on the pair's combined loss, which no exchange order can hold. So the program
holds it (checked every 10 seconds), and each leg also carries a resting stop-limit at the exchange, far enough out
to fire only if the program has stopped watching: trigger at the leg's sale price plus twice the stop's distance,
limit 20% above the trigger. Stop-loss market orders are not allowed on index options (exchanges, since Sept 2021),
so a stop-limit is the nearest; in a jump past its limit it does not fill. Unchecked until a live step: whether
BSE's price bands accept that limit, and Kite's exact margin answer for a short straddle.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time as _time
from datetime import datetime, time, timedelta
from pathlib import Path

from market.config import IST
from research.explore_straddle import tick as _tick
from trading.fno.expiry_paper import STOP, _cost, close, mark, open_trade, pick, touch
from trading.fno.underlyings import UNDERLYINGS, expiring_today

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "state" / "rehearsal"
UNDERLYING = "SENSEX"
LOTS = 1
TICKET_AT, TICKET_UNTIL, SQUARE_OFF = time(13, 0, 0), time(13, 1, 0), time(15, 15, 0)
CONFIRM_S, POLL_S, CHECK_S = 180, 2, 10
FLOOR = 0.90                       # a sale is never priced below 90% of the ticket's bid
CATASTROPHE, CAT_LIMIT = 2.0, 1.2  # each leg's resting stop: trigger at sale + 2 x the stop's distance, limit +20%
TAG = "mlab-practice"


def phrase_of(underlying: str, strike: float, lots: int = LOTS) -> str:
    return f"SELL {lots} {underlying} {strike:.0f} STRADDLE"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().upper()


def pending(root: Path = OUT, now: datetime | None = None) -> list[dict]:
    """Tickets still waiting for the holder, for the dashboard: not answered and not expired."""
    now = now or datetime.now(IST)
    out = []
    for p in sorted((root / "tickets").glob("*.json")):
        try:
            t = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if (root / "answers" / p.name).exists() or datetime.fromisoformat(t["expires_at"]) <= now:
            continue
        out.append({k: t[k] for k in ("id", "underlying", "created_at", "expires_at", "phrase", "lines")})
    return out


def answer(ticket_id: str, phrase: str, who: str, root: Path = OUT, now: datetime | None = None) -> dict:
    """The holder's typed confirmation, from the dashboard. Refused unless the ticket is waiting and the phrase is
    the ticket's own, typed back."""
    now = now or datetime.now(IST)
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", str(ticket_id or "")):
        raise ValueError("no such ticket")
    p = root / "tickets" / f"{ticket_id}.json"
    if not p.exists():
        raise ValueError("no such ticket")
    t = json.loads(p.read_text())
    a = root / "answers" / p.name
    if a.exists():
        raise ValueError("this ticket is already answered")
    if datetime.fromisoformat(t["expires_at"]) <= now:
        raise ValueError("too late: the ticket expired at " + t["expires_at"][11:19])
    if _norm(phrase) != _norm(t["phrase"]):
        raise ValueError(f"the phrase does not match; type exactly: {t['phrase']}")
    rec = {"id": t["id"], "confirmed_at": now.isoformat(timespec="seconds"), "by": who, "phrase": _norm(phrase)}
    a.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec))
    os.replace(tmp, a)
    return rec


def margin_check(kite, orders: list[dict]) -> dict:
    """What Kite's calculator says the pair needs, and what the account has; both read-only, both may be unknown."""
    out: dict = {"needed": None, "available": None, "note": ""}
    try:
        m = kite.basket_order_margins(orders, consider_positions=True, mode="compact")
        total = (m.get("final") or m.get("initial") or {}).get("total")
        out["needed"] = round(float(total), 2) if total is not None else None
    except Exception as exc:                                    # noqa: BLE001 - said on the ticket
        out["note"] += f"margin calculator not read ({type(exc).__name__}). "
    try:
        eq = kite.margins("equity")
        out["available"] = round(float(eq.get("net")), 2) if eq.get("net") is not None else None
    except Exception as exc:                                    # noqa: BLE001 - said on the ticket
        out["note"] += f"account margins not read ({type(exc).__name__}). "
    if out["needed"] is not None and out["available"] is not None and out["available"] < out["needed"]:
        out["note"] += "THE ACCOUNT IS SHORT OF MARGIN: a live order would be rejected. "
    return out


def entry_orders(p: dict, lot: int, prices: dict | None = None) -> list[dict]:
    u = UNDERLYINGS[p["underlying"]]
    prices = prices or {"CE": p["ce_touch"][0], "PE": p["pe_touch"][0]}
    return [{"variety": "regular", "exchange": u["fno"], "tradingsymbol": p[leg.lower()]["tradingsymbol"],
             "transaction_type": "SELL", "quantity": lot * LOTS, "product": "MIS", "order_type": "LIMIT",
             "price": prices[leg], "validity": "DAY", "tag": TAG} for leg in ("CE", "PE")]


def protection_orders(t: dict, exch: str) -> list[dict]:
    dist = STOP * sum(t["sold"].values())                           # the stop's distance, in points of the pair
    out = []
    for sym, leg in zip(t["symbols"], ("CE", "PE")):
        trig = _tick(t["sold"][leg] + CATASTROPHE * dist, True)
        out.append({"variety": "regular", "exchange": exch, "tradingsymbol": sym, "transaction_type": "BUY",
                    "quantity": t["lot"] * LOTS, "product": "MIS", "order_type": "SL", "trigger_price": trig,
                    "price": _tick(trig * CAT_LIMIT, True), "validity": "DAY", "tag": TAG})
    return out


def fly_wings(p: dict, rows: list[dict]) -> dict | None:
    """The iron fly of research/IRON_FLY_2026-12-08.md beside the ticket: a call bought at the listed strike nearest
    the pair's upper break-even (the strike plus the two bids), a put at the one nearest the lower."""
    k, credit = p["strike"], p["ce_touch"][0] + p["pe_touch"][0]
    ces = {r["strike"]: r for r in rows if r["instrument_type"] == "CE" and r["strike"] > k}
    pes = {r["strike"]: r for r in rows if r["instrument_type"] == "PE" and r["strike"] < k}
    if not ces or not pes:
        return None
    kc = min(ces, key=lambda x: abs(x - (k + credit)))
    kp = min(pes, key=lambda x: abs(x - (k - credit)))
    return {"ce": ces[kc], "pe": pes[kp]}


def fly_margin(kite, p: dict, rows: list[dict], lot: int, straddle_needed: float | None) -> dict:
    """What Kite's calculator says the iron fly would need, beside the straddle's figure (read-only; a comparison
    for research/explore_iron_fly.py, never traded)."""
    w = fly_wings(p, rows)
    if w is None:
        return {"lot": lot, "straddle_needed": straddle_needed, "fly_needed": None, "note": "no listed wing strikes"}
    u = UNDERLYINGS[p["underlying"]]
    keys = {leg: f"{u['fno']}:{w[leg.lower()]['tradingsymbol']}" for leg in ("CE", "PE")}
    q = kite.quote(list(keys.values()))
    asks = {}
    for leg, key in keys.items():
        t = touch(q.get(key))
        if t is None:
            return {"lot": lot, "straddle_needed": straddle_needed, "fly_needed": None,
                    "note": f"no two-sided quote on the {leg} wing"}
        asks[leg] = t[1]
    buys = [{"variety": "regular", "exchange": u["fno"], "tradingsymbol": w[leg.lower()]["tradingsymbol"],
             "transaction_type": "BUY", "quantity": lot * LOTS, "product": "MIS", "order_type": "LIMIT",
             "price": asks[leg], "validity": "DAY", "tag": TAG} for leg in ("CE", "PE")]
    m = margin_check(kite, buys + entry_orders(p, lot))
    k = p["strike"]
    width = max(w["ce"]["strike"] - k, k - w["pe"]["strike"])
    net_pts = p["ce_touch"][0] + p["pe_touch"][0] - asks["CE"] - asks["PE"]
    return {"lot": lot, "strike": k, "wings": {"CE": w["ce"]["strike"], "PE": w["pe"]["strike"]}, "wing_asks": asks,
            "net_credit_pts": round(net_pts, 2), "worst_loss_before_costs": round((width - net_pts) * lot * LOTS, 2),
            "straddle_needed": straddle_needed, "fly_needed": m["needed"], "note": m["note"].strip()}


def ticket(p: dict, lot: int, margin: dict, now: datetime) -> dict:
    name, k = p["underlying"], p["strike"]
    ce_bid, pe_bid = p["ce_touch"][0], p["pe_touch"][0]
    credit = (ce_bid + pe_bid) * lot * LOTS
    stop = STOP * credit
    costs = sum(_cost(x, "SELL", lot) + _cost(x, "BUY", lot) for x in (ce_bid, pe_bid))
    tid = f"{now:%Y%m%d}-{name}-{k:.0f}"
    floor = {"CE": _tick(ce_bid * FLOOR, False), "PE": _tick(pe_bid * FLOOR, False)}
    need = "not read" if margin["needed"] is None else f"Rs{margin['needed']:,.0f}"
    have = "not read" if margin["available"] is None else f"Rs{margin['available']:,.0f}"
    lines = [
        ["Mode", "PRACTICE: no real order exists or can be sent"],
        ["Instrument", f"{name} {k:.0f} call and put, expiring today ({UNDERLYINGS[name]['fno']})"],
        ["Side / quantity", f"SELL {LOTS} lot of each ({lot * LOTS} units)"],
        ["Order type / price", f"LIMIT at the bid when you confirm, not below Rs{floor['CE']:.2f} (call) and "
                               f"Rs{floor['PE']:.2f} (put); intraday (MIS), today only"],
        ["Now", f"bid Rs{ce_bid:.2f} / Rs{pe_bid:.2f}; credit about Rs{credit:,.0f}"],
        ["Stop", f"both bought back if the loss reaches Rs{stop:,.0f} (30% of the credit), watched every 10 s; "
                 "each leg also gets a resting stop-limit far out, in case the program stops"],
        ["Time exit", "15:15 today"],
        ["Margin", f"needed {need}, available {have}. {margin['note']}".strip()],
        ["Estimated loss at the stop", f"Rs{stop + costs:,.0f} with charges. A fast jump can lose several times "
                                       "that: the worst day seen in exploration was about 4.7 times the planned risk"],
        ["Estimated charges", f"Rs{costs:,.0f} round trip"],
        ["Reason", "the expiry-day straddle (research/PREREGISTRATION_5.md); its test has NOT passed: practice only"],
        ["Data", f"Kite live quotes at {now:%H:%M:%S}; index {p['level']:,.2f}"],
    ]
    return {"id": tid, "underlying": name, "strike": k, "lot": lot, "created_at": now.isoformat(timespec="seconds"),
            "expires_at": (now + timedelta(seconds=CONFIRM_S)).isoformat(timespec="seconds"),
            "phrase": phrase_of(name, k), "floor": floor, "bid_at_ticket": {"CE": ce_bid, "PE": pe_bid},
            "credit": round(credit, 2), "stop": round(stop, 2), "margin": margin, "lines": lines,
            "symbols": [p["ce"]["tradingsymbol"], p["pe"]["tradingsymbol"]]}


def _wait_until(at: time, now_fn, sleep) -> None:
    now = now_fn()
    wait = (datetime.combine(now.date(), at, IST) - now).total_seconds()
    if wait > 0:
        sleep(wait)


def mark_today(out: Path, today, ticket: bool | None, why: str) -> None:
    """state/rehearsal/today.json: this ran today, and whether a ticket is coming (tools/telegram_alert.py reads it)."""
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / "today.json.tmp"
    tmp.write_text(json.dumps({"day": today.isoformat(), "ticket": ticket, "why": why}))
    tmp.replace(out / "today.json")


def run(kite, now_fn=lambda: datetime.now(IST), sleep=_time.sleep, out: Path = OUT, log=print,
        underlying: str = UNDERLYING) -> dict | None:
    from trading.journal import Journal
    from trading.risk import KillSwitch
    j = Journal(out / "journal.jsonl", "rehearsal")
    today = now_fn().date()
    if any(r["asof"] == today.isoformat() for r in j.records(("RH_TICKET",))):
        log("practice: today's ticket was already made")
        return None
    mark_today(out, today, None, "started")
    rows = expiring_today(kite, today, (underlying,)).get(underlying)
    if not rows:
        mark_today(out, today, False, f"{underlying} does not expire today")
        log(f"practice: {underlying} does not expire today ({today})")
        return None
    if now_fn().time() > TICKET_UNTIL:
        mark_today(out, today, False, "started after 13:01")
        log("practice: started after 13:01, no ticket today")
        return None
    mark_today(out, today, True, "a ticket at 13:00")
    _wait_until(TICKET_AT, now_fn, sleep)
    why = KillSwitch([out / "KILL", out.parent / "KILL"]).engaged()
    if why:
        log(f"practice: kill switch engaged ({why}), no ticket")
        return None
    p = None
    while p is None and now_fn().time() <= TICKET_UNTIL:
        try:
            p = pick(kite, underlying, rows)
        except Exception as exc:                                # noqa: BLE001 - retried until 13:01
            log(f"practice: quote failed ({type(exc).__name__}), retrying")
        if p is None:
            sleep(5)
    if p is None:
        log("practice: no two-sided pair near the index by 13:01, no ticket")
        return None
    p["underlying"] = underlying
    lot = int(p["ce"].get("lot_size") or 0)
    straddle_margin = margin_check(kite, entry_orders(p, lot))
    tk = ticket(p, lot, straddle_margin, now_fn())
    (out / "tickets").mkdir(parents=True, exist_ok=True)
    (out / "tickets" / f"{tk['id']}.json").write_text(json.dumps(tk, indent=1))
    j.append("RH_TICKET", asof=today.isoformat(), **tk)
    log(f"practice: ticket {tk['id']} on the dashboard until {tk['expires_at'][11:19]}; type: {tk['phrase']}")
    try:                                                        # after the ticket is up, so it never delays it
        fm = fly_margin(kite, p, rows, lot, straddle_margin["needed"])
    except Exception as exc:                                    # noqa: BLE001 - a comparison only
        fm = {"lot": lot, "straddle_needed": straddle_margin["needed"], "fly_needed": None,
              "note": f"not read ({type(exc).__name__})"}
    j.append("RH_FLY_MARGIN", asof=today.isoformat(), id=tk["id"], **fm)
    log(f"practice: Kite's margin, straddle {fm['straddle_needed']}, iron fly {fm['fly_needed']} {fm.get('note', '')}")
    ans = out / "answers" / f"{tk['id']}.json"
    while not ans.exists() and now_fn() < datetime.fromisoformat(tk["expires_at"]):
        sleep(POLL_S)
    if not ans.exists():
        j.append("RH_UNCONFIRMED", asof=today.isoformat(), id=tk["id"], why="not confirmed within 3 minutes")
        log("practice: not confirmed in time, no trade (that is a result too)")
        return {"id": tk["id"], "result": "unconfirmed"}
    a = json.loads(ans.read_text())
    j.append("RH_CONFIRMED", asof=today.isoformat(), **a)
    legs = {"CE": p["ce"], "PE": p["pe"]}
    exch = UNDERLYINGS[underlying]["fno"]
    keys = [f"{exch}:{legs[x]['tradingsymbol']}" for x in ("CE", "PE")]
    q = kite.quote(keys)
    now_t = {x: touch(q.get(k)) for x, k in zip(("CE", "PE"), keys)}
    if any(v is None or v[0] < tk["floor"][x] for x, v in now_t.items()):
        j.append("RH_NOT_FILLED", asof=today.isoformat(), id=tk["id"], touch=now_t, floor=tk["floor"],
                 why="a bid was missing or below the ticket's floor when confirmed")
        log("practice: confirmed, but a bid had fallen below the floor: the sale would not have filled")
        return {"id": tk["id"], "result": "not filled"}
    p2 = {**p, "ce_touch": now_t["CE"], "pe_touch": now_t["PE"]}
    t = open_trade(underlying, p2, now_fn())
    sent = entry_orders(p2, lot) + protection_orders(t, exch)
    j.append("RH_ORDERS", asof=today.isoformat(), id=tk["id"], stage="entry", orders=sent, trade=t,
             note="practice: these are the orders a live step would send; none was sent")
    log(f"practice: confirmed by {a['by']} at {a['confirmed_at'][11:19]}; sold at Rs{t['sold']['CE']:.2f} + "
        f"Rs{t['sold']['PE']:.2f}, credit Rs{t['credit']:,.0f}")
    while True:
        now = now_fn()
        try:
            quotes = kite.quote(t["keys"])
        except Exception:                                       # noqa: BLE001 - the last asks stand
            quotes = {}
        net = mark(t, quotes)
        if net <= -t["stop"] or now.time() >= SQUARE_OFF:
            rec = close(t, net, now, "stop" if net <= -t["stop"] else "time")
            exits = [{"cancel": "the resting stop-limit on " + s} for s in t["symbols"]] + [
                {"variety": "regular", "exchange": exch, "tradingsymbol": s, "transaction_type": "BUY",
                 "quantity": t["lot"] * LOTS, "product": "MIS", "order_type": "LIMIT", "price": t["last_ask"][x],
                 "validity": "DAY", "tag": TAG} for s, x in zip(t["symbols"], ("CE", "PE"))]
            j.append("RH_EXIT", asof=today.isoformat(), id=tk["id"], orders=exits, **rec)
            log(f"practice: closed ({rec['reason']} at {now:%H:%M:%S}), net Rs{rec['net']:+,.0f}")
            return {"id": tk["id"], "result": rec["reason"], "net": rec["net"]}
        left = (datetime.combine(now.date(), SQUARE_OFF, IST) - now).total_seconds()
        sleep(max(1.0, min(CHECK_S, left)))


def summary(out: Path = OUT) -> dict:
    from trading.journal import Journal
    p = out / "journal.jsonl"
    recs = Journal(p, "rehearsal").records() if p.exists() else []
    kinds = [r["type"] for r in recs]
    exits = [r["payload"] for r in recs if r["type"] == "RH_EXIT"]
    return {"tickets": kinds.count("RH_TICKET"), "confirmed": kinds.count("RH_CONFIRMED"),
            "unconfirmed": kinds.count("RH_UNCONFIRMED"), "not_filled": kinds.count("RH_NOT_FILLED"),
            "trades": len(exits), "net": round(sum(e["net"] for e in exits), 2)}


def line(s: dict) -> str:
    if not s["tickets"]:
        return "live path in practice: no ticket yet (the first is on a SENSEX Thursday at 13:00)"
    return (f"live path in practice: {s['tickets']} ticket(s), {s['confirmed']} confirmed in time, {s['unconfirmed']} not; "
            f"{s['trades']} practice trade(s), net Rs{s['net']:+,.0f}; {s['not_filled']} would not have filled")


def main() -> int:
    if "--summary" in sys.argv:
        print(line(summary()))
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
    print(line(summary()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

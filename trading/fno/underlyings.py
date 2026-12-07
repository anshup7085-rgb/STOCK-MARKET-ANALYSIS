"""
The index option chains the system saves, replays and paper-trades, in one place.

underlying -> its options' exchange (Kite's segment), its index's (exchange, Kite symbol), the strikes the option
saver keeps (within this fraction of the index), and its folder under state/option_minutes. NIFTY keeps the whole
near-money chain at the top of that folder, as since October 2026; the others keep enough for the expiry-day
straddle (an intraday move of 6-8% is rarer than once a decade). Expiry days: NIFTY weekly on Tuesday, SENSEX weekly
on Thursday (BSE), BANKNIFTY, FINNIFTY and MIDCPNIFTY monthly on the last Tuesday (SEBI, from 1 Sep 2025).
"""

UNDERLYINGS = {
    "NIFTY": {"fno": "NFO", "index": ("NSE", "NIFTY 50"), "band": 0.15, "folder": ""},
    "SENSEX": {"fno": "BFO", "index": ("BSE", "SENSEX"), "band": 0.08, "folder": "SENSEX"},
    "BANKNIFTY": {"fno": "NFO", "index": ("NSE", "NIFTY BANK"), "band": 0.06, "folder": "BANKNIFTY"},
    "FINNIFTY": {"fno": "NFO", "index": ("NSE", "NIFTY FIN SERVICE"), "band": 0.06, "folder": "FINNIFTY"},
    "MIDCPNIFTY": {"fno": "NFO", "index": ("NSE", "NIFTY MID SELECT"), "band": 0.06, "folder": "MIDCPNIFTY"},
}


def expiring_today(kite, today, names=None) -> dict:
    """underlying -> its options (calls and puts) expiring today, from Kite's instrument lists; indexes with none
    are left out. Each exchange's list is asked once."""
    out, lists = {}, {}
    for name, u in UNDERLYINGS.items():
        if names is not None and name not in names:
            continue
        if u["fno"] not in lists:
            lists[u["fno"]] = kite.instruments(u["fno"])
        rows = [r for r in lists[u["fno"]] if str(r.get("name")) == name and r.get("expiry") == today
                and r.get("instrument_type") in ("CE", "PE")]
        if rows:
            out[name] = rows
    return out

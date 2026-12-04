"""
India, right now: NIFTY 50, NIFTY BANK, SENSEX and India VIX through the trading day, for the dashboard.

Where each number comes from, said on the page too:
  the price through the day   Yahoo Finance's public chart data (query1.finance.yahoo.com, read 4 Dec 2026):
                              unofficial, free, may be delayed; the time of the last price is shown with it
  the previous close          NSE's own daily index file (state/nse_archive), for the three NSE indexes. Yahoo's
                              own "previous close" for these was a session behind on 4 Dec 2026 (NIFTY 25,670.0,
                              the close of 2 Dec, not 3 Dec's 25,648.5), so it is not used; SENSEX is BSE's and
                              has no NSE file, so its previous close is Yahoo's daily close before the session

Polite by design: asked only while someone has the dashboard open, at most once a minute in market hours and
once in fifteen minutes outside them; a refusal or a failure keeps the last good numbers, marked stale, and
waits five minutes. Prices only: nothing here can place an order.
"""

from __future__ import annotations

import json
import threading
import time as _time
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[1]
IST = ZoneInfo("Asia/Kolkata")
URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval={iv}"
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
INDEXES = (("NIFTY 50", "^NSEI", "nifty 50"), ("NIFTY BANK", "^NSEBANK", "nifty bank"),
           ("SENSEX", "^BSESN", None), ("INDIA VIX", "^INDIAVIX", "india vix"))
OPEN_TTL, CLOSED_TTL, FAIL_WAIT = 60, 900, 300
SOURCE = ("Yahoo Finance (unofficial, may be delayed); previous close from NSE's own file "
          "(SENSEX: Yahoo's daily close)")


def fetch(url: str, timeout: float = 15.0) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
        return r.read(3_000_000)


def market_open(now: datetime) -> bool:
    now = now.astimezone(IST)
    return now.weekday() < 5 and time(9, 0) <= now.time() <= time(15, 45)


def parse_intraday(raw: bytes) -> dict:
    """Yahoo's chart answer -> the last price, its time, and the minute closes of the latest session."""
    res = json.loads(raw)["chart"]["result"][0]
    meta, ts = res["meta"], res.get("timestamp") or []
    closes = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    bars = [(t, c) for t, c in zip(ts, closes) if c is not None]
    if not bars:
        raise ValueError("no minutes in the answer")
    session = datetime.fromtimestamp(bars[-1][0], IST).date()
    bars = [(t, c) for t, c in bars if datetime.fromtimestamp(t, IST).date() == session]
    last = meta.get("regularMarketPrice") or bars[-1][1]
    at = meta.get("regularMarketTime") or bars[-1][0]
    return {"session": session.isoformat(), "last": float(last),
            "time": datetime.fromtimestamp(at, IST).isoformat(timespec="seconds"),
            "bars": [[t, round(float(c), 2)] for t, c in bars]}


def parse_daily(raw: bytes) -> dict[str, float]:
    """Yahoo's daily answer -> {session: close}."""
    res = json.loads(raw)["chart"]["result"][0]
    closes = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    return {datetime.fromtimestamp(t, IST).date().isoformat(): float(c)
            for t, c in zip(res.get("timestamp") or [], closes) if c is not None}


def nse_prev_close(name: str, session: date, root: Path) -> tuple[float, str] | None:
    """The close of `name` on the last NSE file before `session`, and that file's day."""
    from brain import data
    files = data._files("index_close", root / "state" / "nse_archive", root / "state" / "market_context" / "raw")
    before = [d for d in files if d < session]
    for d in sorted(before, reverse=True)[:3]:
        bar = data.parse_index_file(files[d].read_bytes()).get(name)
        if bar:
            return bar.close, d.isoformat()
    return None


class IndiaLive:
    """One cached snapshot, refreshed on demand; safe to share between the server's threads."""

    def __init__(self, root: Path = REPO, get=fetch, clock=lambda: datetime.now(IST), sleep_until=_time.monotonic):
        self.root, self.get, self.clock, self.mono = root, get, clock, sleep_until
        self.lock = threading.Lock()
        self.snap: dict | None = None
        self.next_ask = 0.0
        self.daily: dict[str, dict] = {}                  # Yahoo daily closes, asked once a day a symbol

    def _prev(self, label: str, sym: str, nse_name: str | None, session: date) -> dict:
        if nse_name:
            got = nse_prev_close(nse_name, session, self.root)
            if got:
                return {"prev": got[0], "prev_day": got[1], "prev_source": "NSE"}
            return {"prev": None, "prev_day": None, "prev_source": "no NSE file before this session on the server"}
        key = f"{sym}|{session}"
        if key not in self.daily:
            self.daily[key] = parse_daily(self.get(URL.format(sym=sym, rng="10d", iv="1d")))
        before = sorted(d for d in self.daily[key] if d < session.isoformat())
        if not before:
            return {"prev": None, "prev_day": None, "prev_source": "Yahoo had no close before this session"}
        return {"prev": self.daily[key][before[-1]], "prev_day": before[-1], "prev_source": "Yahoo daily"}

    def _ask(self) -> dict:
        rows = []
        for label, sym, nse_name in INDEXES:
            x = parse_intraday(self.get(URL.format(sym=sym, rng="1d", iv="1m")))
            x.update(self._prev(label, sym, nse_name, date.fromisoformat(x["session"])))
            x["change"] = round(x["last"] / x["prev"] - 1, 6) if x.get("prev") else None
            rows.append({"name": label, "symbol": sym, **x})
        return {"asked": self.clock().isoformat(timespec="seconds"), "source": SOURCE, "stale": False, "indexes": rows}

    def snapshot(self) -> dict:
        with self.lock:
            now = self.mono()
            if self.snap is not None and now < self.next_ask:
                return self.snap
            try:
                self.snap = self._ask()
                self.next_ask = now + (OPEN_TTL if market_open(self.clock()) else CLOSED_TTL)
            except Exception as exc:                         # noqa: BLE001 - a failed ask keeps the last good numbers
                err = f"{type(exc).__name__}: {str(exc)[:120]}"
                self.snap = ({**self.snap, "stale": True, "error": err} if self.snap else
                             {"asked": self.clock().isoformat(timespec="seconds"), "source": SOURCE, "stale": True,
                              "error": err, "indexes": []})
                self.next_ask = now + FAIL_WAIT
            return self.snap


if __name__ == "__main__":                                  # a by-hand check: python -m dashboard.india_live
    s = IndiaLive().snapshot()
    for r in s["indexes"]:
        ch = f"{r['change']:+.2%}" if r["change"] is not None else "n/a"
        print(f"{r['name']:<10} {r['last']:>10,.2f} {ch:>8}  at {r['time'][11:16]}  prev {r['prev']} ({r['prev_source']} {r['prev_day']})")
    if s.get("error"):
        print("error:", s["error"])

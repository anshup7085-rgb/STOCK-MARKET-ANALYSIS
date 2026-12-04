"""
React: how much did the market move after each item, against how much it moves anyway?

  crypto items (and the Fed's)  the coin named (BTC if none) over 5 and 60 minutes from the publisher's
                                time, from the server's own recorded Binance minutes; "normal" is the
                                median move of that coin over that horizon in the 7 days before
  NIFTY 50 company items         the company's own share over the first session after the item, less NIFTY's
                                move that session, against the median of the same over the 250 sessions
                                before (NSE's daily share file, news/equity.py)
  India items                   NIFTY 50 over the first session that starts after the item, close to close,
                                from NSE's daily file; "normal" is the median daily move of the 250
                                sessions before. An item published during market hours is measured on the
                                next session, so a reaction within the same day is not seen yet: that needs
                                NIFTY's minutes, recorded only on days the holder runs `morning`

ratio = |move| / normal: 1 is an ordinary move, 2 twice an ordinary one. The baseline (how often a random
moment shows a ratio of 2 or more) is measured from the same data and kept beside it, so the library can
say whether news is followed by bigger moves than chance.

Stored, never edited: state/news/reactions.jsonl, one measure of one item a line.
"""

from __future__ import annotations

import csv
import json
import math
import re
import statistics
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from news.collect import IST, ROOT
from news.tags import tag

REPO = Path(__file__).resolve().parents[1]
CRYPTO_H = (5, 60)
MIN = 60_000
BIG = 2.0


# ---------------------------------------------------------------- crypto minutes, as the server records them

def _minutes(live: Path, sym: str, days: list[date], cache: dict) -> dict[int, float]:
    out: dict[int, float] = {}
    for d in days:
        key = (sym, d)
        if key not in cache:
            m: dict[int, float] = {}
            p = live / sym / f"{d.isoformat()}.csv"
            if p.exists():
                with p.open() as fh:
                    for r in csv.DictReader(fh):
                        try:
                            m[int(r["t"])] = float(r["close"])
                        except (KeyError, ValueError):
                            continue
            cache[key] = m
        out.update(cache[key])
    return out


def _utc_days(a: datetime, b: datetime) -> list[date]:
    d, out = a.astimezone(timezone.utc).date(), []
    while d <= b.astimezone(timezone.utc).date():
        out.append(d)
        d += timedelta(days=1)
    return out


def crypto_normal(m: dict[int, float], end_ms: int, h: int) -> tuple[float | None, float | None]:
    """Median |h-minute move| over the 7 days before end_ms (every 15 minutes), and the share of those
    moves at least BIG times the median: the random-moment baseline."""
    moves = []
    t = end_ms - 7 * 86400_000
    while t + h * MIN < end_ms:
        a, b = m.get(t), m.get(t + h * MIN)
        if a and b:
            moves.append(abs(math.log(b / a)))
        t += 15 * MIN
    if len(moves) < 50:
        return None, None
    med = statistics.median(moves)
    if med <= 0:
        return None, None
    return med, sum(x >= BIG * med for x in moves) / len(moves)


def measure_crypto(item: dict, pub: datetime, now: datetime, live: Path, cache: dict) -> list[dict]:
    coins = tag(item)["coins"] or ["BTC"]
    sym = coins[0] + "USDT"
    start = (int(pub.timestamp() * 1000) // MIN) * MIN - MIN        # the last minute closed before the item
    out = []
    m = _minutes(live, sym, _utc_days(pub - timedelta(days=7, minutes=5), pub + timedelta(minutes=max(CRYPTO_H) + 2)), cache)
    p0 = m.get(start)
    for h in CRYPTO_H:
        if now < pub + timedelta(minutes=h + 2):
            continue
        ph = m.get(start + h * MIN)
        if not p0 or not ph:
            continue
        normal, base = crypto_normal(m, start, h)
        if not normal:
            continue
        move = math.log(ph / p0)
        out.append({"measure": f"{sym[:-4]} {h}m", "move": round(move, 6), "normal": round(normal, 6),
                    "ratio": round(abs(move) / normal, 3), "baseline_big": round(base, 4)})
    return out


# ---------------------------------------------------------------- NIFTY's daily closes, from NSE's files

def nifty_closes(root: Path | None = None, n: int = 400) -> dict[date, float]:
    from brain import data
    base = root or REPO
    files = data._files("index_close", base / "state" / "nse_archive", base / "state" / "market_context" / "raw")
    out = {}
    for d in list(files)[-n:]:
        bar = data.parse_index_file(files[d].read_bytes()).get("nifty 50")
        if bar:
            out[d] = bar.close
    return out


def measure_nifty(pub: datetime, closes: dict[date, float]) -> list[dict]:
    days = sorted(closes)
    after = [d for d in days if datetime.combine(d, time(9, 15), IST) > pub]
    if not after:
        return []
    s = after[0]
    i = days.index(s)
    if i < 251:
        return []
    rets = [abs(math.log(closes[days[k]] / closes[days[k - 1]])) for k in range(i - 250, i)]
    usual = statistics.median(rets)
    move = math.log(closes[s] / closes[days[i - 1]])
    base = sum(r >= BIG * usual for r in rets) / len(rets)
    return [{"measure": "NIFTY next session", "session": s.isoformat(), "move": round(move, 6), "normal": round(usual, 6),
             "ratio": round(abs(move) / usual, 3), "baseline_big": round(base, 4)}]


def measure_stock(symbol: str, pub: datetime, eq: dict[str, dict[date, tuple[float, float]]],
                  closes: dict[date, float]) -> list[dict]:
    """The company's own share on the first session after the item, less NIFTY's move that session, against
    the median of the same over the 250 sessions before (from NSE's daily share file, news/equity.py)."""
    shares = eq.get(symbol) or {}
    days = sorted(d for d in shares if d in closes)
    after = [d for d in days if datetime.combine(d, time(9, 15), IST) > pub]
    if not after:
        return []
    s = after[0]
    nifty_days = sorted(closes)

    def excess(d: date) -> float | None:
        i = nifty_days.index(d) if d in closes else -1
        if i < 1:
            return None
        prev, close = shares[d]
        if prev <= 0:
            return None
        return (close / prev - 1) - (closes[d] / closes[nifty_days[i - 1]] - 1)
    before = [d for d in days if d < s][-250:]
    past = [x for x in (excess(d) for d in before) if x is not None]
    move = excess(s)
    if move is None or len(past) < 120:
        return []
    normal = statistics.median(abs(x) for x in past)
    if normal <= 0:
        return []
    base = sum(abs(x) >= BIG * normal for x in past) / len(past)
    return [{"measure": "stock vs NIFTY, next session", "session": s.isoformat(), "symbol": symbol,
             "move": round(move, 6), "normal": round(normal, 6), "ratio": round(abs(move) / normal, 3),
             "baseline_big": round(base, 4)}]


# ---------------------------------------------------------------- the pass

def done(root: Path) -> set[tuple[str, str]]:
    p = root / "reactions.jsonl"
    out = set()
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                r = json.loads(line)
                out.add((r["id"], r["measure"]))
            except (ValueError, KeyError):
                continue
    return out


def react(items: list[dict], root: Path | None = None, repo: Path | None = None, now: datetime | None = None) -> int:
    """Measure every item that can now be measured and is not yet; returns how many measures were written."""
    root = root or ROOT
    repo = repo or REPO
    now = (now or datetime.now(IST)).astimezone(IST)
    have = done(root)
    live = repo / "state" / "crypto" / "live"
    cache: dict = {}
    closes = None
    eq = None
    rows = []
    for it in items:
        if not it.get("published"):
            continue
        pub = datetime.fromisoformat(it["published"]).astimezone(IST)
        t = tag(it)
        got: list[dict] = []
        if t["market"] in ("CRYPTO", "US") or t["coins"]:
            got += measure_crypto(it, pub, now, live, cache)
        if t["market"] in ("IN", "US"):
            if closes is None:
                closes = nifty_closes(repo)
            got += measure_nifty(pub, closes)
        if t["symbol"]:
            if eq is None:
                from news import equity
                from news.collect import nifty50
                eq = equity.load(set(nifty50(root, get=lambda u: b"").values()), root)
            if closes is None:
                closes = nifty_closes(repo)
            got += measure_stock(t["symbol"], pub, eq, closes)
        for g in got:
            if (it["id"], g["measure"]) in have:
                continue
            have.add((it["id"], g["measure"]))
            rows.append({"id": it["id"], **g, "measured": now.isoformat(timespec="seconds")})
    if rows:
        root.mkdir(parents=True, exist_ok=True)
        with (root / "reactions.jsonl").open("a") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")
    return len(rows)


def reactions(root: Path | None = None) -> list[dict]:
    p = (root or ROOT) / "reactions.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def library(items: list[dict], reacts: list[dict]) -> list[dict]:
    """By kind of news and measure: how many, the median ratio, how often a move was BIG or more, and how
    often a random moment was (the baseline). One move is counted once per kind, however many items of that
    kind it followed: a NIFTY or share session once, and a crypto window once, so an item whose window
    overlaps one already counted for its kind is left out. Feeds re-send a story with an edited headline, and
    one move draws a burst of stories (the quantum scare of 3 Dec 2026: 40 items, several within an hour);
    counting each would make news look followed by big moves more often than it is."""
    by_id = {i["id"]: i for i in items}
    groups: dict[tuple[str, str], list[dict]] = {}
    sessions_seen: set[tuple[str, str, str, str]] = set()
    windows: dict[tuple[str, str], list[datetime]] = {}
    for r in sorted((r for r in reacts if r["id"] in by_id), key=lambda r: by_id[r["id"]].get("published") or ""):
        it = by_id[r["id"]]
        kind = tag(it)["kind"]
        if r.get("session"):                     # items of one kind on one day share one move: count it once
            key = (kind, r["measure"], r["session"], r.get("symbol", ""))
            if key in sessions_seen:
                continue
            sessions_seen.add(key)
        h = re.search(r" (\d+)m$", r["measure"])
        if h and it.get("published"):            # items of one kind within one window share one move too
            start = datetime.fromisoformat(it["published"])
            starts = windows.setdefault((kind, r["measure"]), [])
            if any(abs((start - s).total_seconds()) < int(h.group(1)) * 60 for s in starts):
                continue
            starts.append(start)
        groups.setdefault((kind, r["measure"]), []).append(r)
    out = []
    for (kind, measure), rs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        out.append({"kind": kind, "measure": measure, "n": len(rs),
                    "median_ratio": round(statistics.median(r["ratio"] for r in rs), 2),
                    "big_share": round(sum(r["ratio"] >= BIG for r in rs) / len(rs), 3),
                    "baseline_big": round(statistics.mean(r["baseline_big"] for r in rs), 3)})
    return out

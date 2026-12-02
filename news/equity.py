"""
NSE's daily share prices, for the news lab's company reactions: one file a session,
nsearchives.nseindia.com/products/content/sec_bhavdata_full_DDMMYYYY.csv (checked 2 Dec 2026), kept as published,
compressed: state/news/equity/YEAR/DDMMYYYY.csv.gz. Each row has a share's close and NSE's previous close,
which NSE adjusts for splits and bonuses, so close / previous close is a clean daily return.

The first runs build about a year of history a few files at a time (politely; NSE is fetched at most 40
times a run); later runs fetch only new sessions. A session whose file stays missing three days after it is
recorded as missing and not asked for again.
"""

from __future__ import annotations

import csv
import gzip
import io
from datetime import date, datetime, timedelta
from pathlib import Path

from news.collect import IST, ROOT, fetch

URL = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"
HISTORY_DAYS = 380
MAX_NEW = 40


def _path(root: Path, d: date) -> Path:
    return root / "equity" / str(d.year) / f"{d:%d%m%Y}.csv.gz"


def update(root: Path | None = None, cal=None, now: datetime | None = None, get=fetch, max_new: int = MAX_NEW) -> dict:
    """Fetch missing session files, newest first; returns counts."""
    root = root or ROOT
    now = (now or datetime.now(IST)).astimezone(IST)
    missing_file = root / "equity" / "missing.txt"
    missing = set(missing_file.read_text().split()) if missing_file.exists() else set()
    counts = {"new": 0, "missing": 0, "failed": 0}
    d = now.date()
    if now.hour < 19:                                    # today's file is published in the evening
        d -= timedelta(days=1)
    tried = 0
    while d >= now.date() - timedelta(days=HISTORY_DAYS) and tried < max_new:
        is_day = cal.is_trading_day(d) if cal is not None else d.weekday() < 5
        p = _path(root, d)
        if is_day and not p.exists() and d.isoformat() not in missing:
            tried += 1
            try:
                body = get(URL.format(d=d))
            except Exception as exc:                     # noqa: BLE001 - one day must not stop the rest
                if "404" in str(exc) and (now.date() - d).days > 3:
                    missing.add(d.isoformat())
                    counts["missing"] += 1
                else:
                    counts["failed"] += 1
                d -= timedelta(days=1)
                continue
            if body.lstrip().startswith(b"SYMBOL"):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(gzip.compress(body, mtime=0))
                counts["new"] += 1
        d -= timedelta(days=1)
    if missing:
        missing_file.parent.mkdir(parents=True, exist_ok=True)
        missing_file.write_text("\n".join(sorted(missing)) + "\n")
    return counts


def load(symbols: set[str], root: Path | None = None) -> dict[str, dict[date, tuple[float, float]]]:
    """symbol -> {session: (previous close, close)}, ordinary (EQ) shares only."""
    root = root or ROOT
    out: dict[str, dict[date, tuple[float, float]]] = {}
    for p in sorted((root / "equity").glob("*/*.csv.gz")):
        try:
            d = datetime.strptime(p.name[:8], "%d%m%Y").date()
        except ValueError:
            continue
        text = gzip.decompress(p.read_bytes()).decode("utf-8", errors="replace")
        for r in csv.DictReader(io.StringIO(text), skipinitialspace=True):
            r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
            if r.get("SERIES") != "EQ" or r.get("SYMBOL") not in symbols:
                continue
            try:
                out.setdefault(r["SYMBOL"], {})[d] = (float(r["PREV_CLOSE"]), float(r["CLOSE_PRICE"]))
            except (KeyError, ValueError):
                continue
    return out

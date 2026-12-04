"""
Collect: fetch each source, parse RSS 2.0, Atom or NSE's own feed, keep what is new.

Stored, never edited: state/news/items/YYYY-MM.jsonl, one item a line: id, source, title, link, summary
(at most 300 characters; the article itself is never copied), published (the publisher's own time, in IST)
and seen (when this collector first saw it). The publisher's time is what reactions are measured from; the
time first seen says how late the item reached us. Each source's last run is in state/news/sources.json.

Politeness: a source is asked no more often than its `every` (news/sources.py). A site that answers 429 (too
many requests) or 503 (busy) is not asked again for an hour, then two, four and so on up to a day while it keeps
saying so, or for as long as its Retry-After asks if that is longer; one good answer resets the wait.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from news.sources import NIFTY50_LIST, SOURCES, Source

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO / "state" / "news"
IST = ZoneInfo("Asia/Kolkata")
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}          # as the project's other NSE readers send
SLOW_DOWN = (429, 503)                     # the site says: too many requests, or busy
FIRST_WAIT = timedelta(hours=1)
LONGEST_WAIT = timedelta(hours=24)
SLACK = timedelta(minutes=2)               # the 15-minute job never starts on the exact second
MAX_BYTES = 6_000_000
SUMMARY_MAX = 300
ATOM = "{http://www.w3.org/2005/Atom}"


def fetch(url: str, timeout: float = 20.0) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("feed larger than 6 MB")
    return body


def _text(s: str | None) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")                 # summaries may carry HTML
    s = s.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", s).strip()


def when(raw: str | None) -> datetime | None:
    """A feed's date in any of the forms seen: RFC 822, NSE's 01-Dec-2026 13:42:53 (IST), ISO 8601."""
    raw = (raw or "").strip()
    if not raw:
        return None
    for parse in (lambda x: parsedate_to_datetime(x),
                  lambda x: datetime.strptime(x, "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST),
                  lambda x: datetime.fromisoformat(x.replace("Z", "+00:00"))):
        try:
            d = parse(raw)
        except (TypeError, ValueError, IndexError):
            continue
        if d is not None:
            return (d if d.tzinfo else d.replace(tzinfo=IST)).astimezone(IST)
    return None


def parse(body: bytes, source: Source, seen: datetime) -> list[dict]:
    root = ET.fromstring(body)
    out = []
    entries = root.findall("./channel/item") or root.findall(f"{ATOM}entry")
    for e in entries:
        if e.tag == f"{ATOM}entry":
            title = e.findtext(f"{ATOM}title")
            link_el = e.find(f"{ATOM}link")
            link = link_el.get("href") if link_el is not None else ""
            summary = e.findtext(f"{ATOM}summary") or e.findtext(f"{ATOM}content")
            date = e.findtext(f"{ATOM}published") or e.findtext(f"{ATOM}updated")
            guid = e.findtext(f"{ATOM}id")
        else:
            title, link = e.findtext("title"), e.findtext("link")
            summary, date, guid = e.findtext("description"), e.findtext("pubDate"), e.findtext("guid")
        title = _text(title)
        if not title:
            continue
        pub = when(date)
        key = f"{source.key}|{guid or link or ''}|{title}|{pub.isoformat() if pub else ''}"
        out.append({"id": hashlib.sha1(key.encode()).hexdigest()[:16], "source": source.key, "title": title[:300],
                    "link": (link or "").strip()[:500], "summary": _text(summary)[:SUMMARY_MAX],
                    "published": pub.isoformat() if pub else None, "seen": seen.isoformat(timespec="seconds")})
    return out


def _norm(name: str) -> str:
    name = name.lower().replace("&", " and ")
    name = re.sub(r"\b(ltd|limited|the|co|company|corporation|corp)\b\.?", " ", name)
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


def nifty50(root: Path | None = None, get=fetch, now: datetime | None = None) -> dict[str, str]:
    """Normalised company name -> NSE symbol, from NSE's own list, cached for a week."""
    root = root or ROOT
    path = root / "nifty50.csv"
    now = now or datetime.now(IST)
    fresh = path.exists() and (now.timestamp() - path.stat().st_mtime) < 7 * 86400
    if not fresh:
        try:
            body = get(NIFTY50_LIST)
            if body.startswith(b"Company Name"):
                root.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
        except Exception:                                        # noqa: BLE001 - the cached list serves
            pass
    if not path.exists():
        return {}
    rows = csv.DictReader(io.StringIO(path.read_text()))
    return {_norm(r["Company Name"]): r["Symbol"].strip() for r in rows if r.get("Symbol")}


def _month_file(root: Path, d: datetime) -> Path:
    return root / "items" / f"{d:%Y-%m}.jsonl"


def known_ids(root: Path, now: datetime) -> set[str]:
    """The ids already stored this month and last month: enough to tell a new item from one seen before."""
    last_month = now.replace(day=1) - timedelta(days=1)
    ids = set()
    for d in (now, last_month):
        p = _month_file(root, d)
        if p.exists():
            for line in p.read_text().splitlines():
                try:
                    ids.add(json.loads(line)["id"])
                except (ValueError, KeyError):
                    continue
    return ids


def _due(s: Source, st: dict, now: datetime) -> bool:
    """Neither inside a wait the site asked for nor sooner than the source's own interval since the last ask."""
    wait = st.get("wait_until")
    if wait and now < datetime.fromisoformat(wait):
        return False
    last = st.get("last_try")
    return not last or now - datetime.fromisoformat(last) >= timedelta(minutes=s.every) - SLACK


def _retry_after(exc: Exception, now: datetime) -> timedelta:
    """The Retry-After a refusal carried, in seconds or as a date; nothing if absent or unreadable."""
    raw = str((getattr(exc, "headers", None) or {}).get("Retry-After") or "").strip()
    try:
        if raw.isdigit():
            return timedelta(seconds=int(raw))
        return max(parsedate_to_datetime(raw) - now, timedelta(0)) if raw else timedelta(0)
    except (TypeError, ValueError):
        return timedelta(0)


def collect(sources=SOURCES, root: Path | None = None, get=fetch, now: datetime | None = None, log=print) -> dict:
    """One pass over every source; returns counts per source."""
    root = root or ROOT
    now = (now or datetime.now(IST)).astimezone(IST)
    root.mkdir(parents=True, exist_ok=True)
    names = nifty50(root, get, now)
    have = known_ids(root, now)
    status_path = root / "sources.json"
    try:
        status = json.loads(status_path.read_text())
    except (OSError, ValueError):
        status = {}
    counts, new_items = {}, []
    for s in sources:
        st = status.setdefault(s.key, {})
        if not _due(s, st, now):
            continue
        try:
            items = parse(get(s.url), s, now)
        except Exception as exc:                                 # noqa: BLE001 - one source must not stop the rest
            st.update(last_try=now.isoformat(timespec="seconds"), error=f"{type(exc).__name__}: {str(exc)[:120]}")
            if getattr(exc, "code", None) in SLOW_DOWN:
                n = st.get("throttled", 0) + 1
                wait = min(max(FIRST_WAIT * 2 ** (n - 1), _retry_after(exc, now)), LONGEST_WAIT)
                st.update(throttled=n, wait_until=(now + wait).isoformat(timespec="seconds"))
            counts[s.key] = None
            continue
        if s.companies_only:
            items = [i for i in items if _norm(i["title"]) in names]
            for i in items:
                i["symbol"] = names[_norm(i["title"])]
        fresh = [i for i in items if i["id"] not in have]
        for i in fresh:
            have.add(i["id"])
        new_items += fresh
        counts[s.key] = len(fresh)
        st.update(last_try=now.isoformat(timespec="seconds"), last_ok=now.isoformat(timespec="seconds"), error=None,
                  in_feed=len(items), new=len(fresh), total=st.get("total", 0) + len(fresh), throttled=0, wait_until=None)
    if new_items:
        path = _month_file(root, now)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh:
            for i in new_items:
                fh.write(json.dumps(i, ensure_ascii=False) + "\n")
    tmp = status_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, indent=1))
    os.replace(tmp, status_path)
    return counts


def items(root: Path | None = None, months: int = 2, now: datetime | None = None) -> list[dict]:
    """The items of the last `months` month files, oldest first."""
    root = root or ROOT
    files = sorted((root / "items").glob("*.jsonl"))[-months:]
    out = []
    for p in files:
        for line in p.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out

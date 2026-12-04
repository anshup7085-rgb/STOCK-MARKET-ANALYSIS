"""
The news lab on made-up feeds and prices: RSS, Atom and NSE's own feed parse to the same items with times in
IST; a second pass keeps nothing twice; a source that fails is recorded and the rest go on; NSE's company
feeds keep only NIFTY 50 companies; tags follow their rules; a coin's jump after an item reads as a big
reaction and a quiet one does not; NIFTY's next session is measured against a usual day and counted once
per session in the library; the dashboard escapes what feeds say.
Run: PYTHONPATH=. python tests/test_news.py
"""

from __future__ import annotations

import json
import math
import random
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from news import collect, react
from news.sources import Source
from news.tags import tag

IST = collect.IST
NOW = datetime(2026, 12, 1, 18, 0, tzinfo=IST)
RSS = b"""<rss version="2.0"><channel><title>x</title>
<item><title>RBI keeps the &lt;b&gt;repo rate&lt;/b&gt; unchanged</title><link>https://example.org/a</link>
<description>&lt;p&gt;The Monetary Policy Committee voted&lt;/p&gt;</description><pubDate>Fri, 04 Dec 2026 10:02:00 +0530</pubDate></item>
<item><title></title><link>https://example.org/empty</link></item>
</channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>c</title>
<entry><title>Bitcoin ETF sees record inflows</title><link href="https://example.org/b"/><id>tag:b</id>
<updated>2026-12-01T06:30:00Z</updated><summary>BTC rose</summary></entry></feed>"""
NSE_FEED = b"""<rss version="2.0"><channel>
<item><title>Infosys Limited</title><link>https://nsearchives.nseindia.com/x.pdf</link>
<description>Infosys Limited has informed the Exchange regarding Acquisition |SUBJECT: Acquisition</description><pubDate>01-Dec-2026 13:42:53</pubDate></item>
<item><title>Some Small Company Limited</title><link>https://nsearchives.nseindia.com/y.pdf</link>
<description>Board meeting |SUBJECT: General</description><pubDate>01-Dec-2026 13:40:01</pubDate></item>
</channel></rss>"""
N50 = b"Company Name,Industry,Symbol,Series,ISIN Code\nInfosys Ltd.,Information Technology,INFY,EQ,INE009A01021\n"


def test_three_feed_forms_parse_alike():
    s = Source("rbi", "RBI", "u", "IN", False, "")
    a = collect.parse(RSS, s, NOW)
    assert len(a) == 1 and a[0]["title"] == "RBI keeps the repo rate unchanged" and a[0]["summary"] == "The Monetary Policy Committee voted"
    assert a[0]["published"] == "2026-12-04T10:02:00+05:30"
    b = collect.parse(ATOM, Source("coindesk", "c", "u", "CRYPTO", False, ""), NOW)
    assert b[0]["published"] == "2026-12-01T12:00:00+05:30" and b[0]["link"] == "https://example.org/b"
    c = collect.parse(NSE_FEED, Source("nse-announcements", "n", "u", "IN", True, ""), NOW)
    assert c[0]["published"] == "2026-12-01T13:42:53+05:30" and len({x["id"] for x in a + b + c}) == 4


def test_collect_keeps_new_items_once_and_survives_a_bad_source():
    feeds = {"u-nse": NSE_FEED, "u-rbi": RSS}

    def get(url):
        if url.endswith("ind_nifty50list.csv"):
            return N50
        if url == "u-bad":
            raise OSError("refused")
        return feeds[url]
    srcs = (Source("nse-announcements", "n", "u-nse", "IN", True, ""), Source("rbi", "r", "u-rbi", "IN", False, ""),
            Source("fed", "f", "u-bad", "US", False, ""))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        assert collect.collect(srcs, root, get, NOW) == {"nse-announcements": 1, "rbi": 1, "fed": None}
        assert collect.collect(srcs, root, get, NOW + timedelta(minutes=15)) == {"nse-announcements": 0, "rbi": 0, "fed": None}
        its = collect.items(root)
        assert [i.get("symbol") for i in its] == ["INFY", None]
        st = json.loads((root / "sources.json").read_text())
        assert st["fed"]["error"].startswith("OSError") and st["rbi"]["total"] == 1 and st["rbi"]["error"] is None


def test_a_site_that_asks_us_to_slow_down_is_left_alone_for_a_while():
    from email.message import Message
    from urllib.error import HTTPError
    calls, site = [], {"busy": True, "retry": "7200"}

    def get(url):
        if url.endswith("ind_nifty50list.csv"):
            return N50
        calls.append(url)
        if url == "u-cd" and site["busy"]:
            h = Message()
            h["Retry-After"] = site["retry"]
            raise HTTPError(url, 429, "Too Many Requests", h, None)
        return ATOM
    srcs = (Source("coindesk", "c", "u-cd", "CRYPTO", False, "", every=60), Source("cointelegraph", "t", "u-ct", "CRYPTO", False, ""))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)

        def st():
            return json.loads((root / "sources.json").read_text())["coindesk"]
        t = NOW
        assert collect.collect(srcs, root, get, t) == {"coindesk": None, "cointelegraph": 1}
        assert st()["throttled"] == 1 and st()["wait_until"] == (t + timedelta(hours=2)).isoformat()   # its 2 hours beat our 1
        calls.clear()
        for k in range(1, 8):                                     # inside the wait: only the other source is asked
            collect.collect(srcs, root, get, t + timedelta(minutes=15 * k))
        assert calls == ["u-ct"] * 7
        site["retry"] = "60"                                      # still busy two hours on: our wait doubles
        collect.collect(srcs, root, get, t + timedelta(hours=2))
        assert st()["throttled"] == 2 and st()["wait_until"] == (t + timedelta(hours=4)).isoformat()
        site["busy"] = False
        assert collect.collect(srcs, root, get, t + timedelta(hours=4))["coindesk"] == 1
        assert st()["throttled"] == 0 and st()["wait_until"] is None and st()["error"] is None
        calls.clear()
        for k in range(1, 5):                                     # well again: asked hourly, not every 15 minutes
            collect.collect(srcs, root, get, t + timedelta(hours=4, minutes=15 * k))
        assert calls.count("u-cd") == 1 and calls.count("u-ct") == 4


def test_tags_follow_their_rules():
    assert tag({"source": "rbi", "title": "RBI keeps the repo rate unchanged"}) == \
        {"market": "IN", "kind": "policy", "symbol": None, "coins": [], "importance": "high"}
    t = tag({"source": "coindesk", "title": "Solana and Ethereum ETF filings", "summary": ""})
    assert t["market"] == "CRYPTO" and t["coins"] == ["ETH", "SOL"] and t["kind"] == "crypto-market"
    t = tag({"source": "nse-announcements", "title": "Infosys Limited", "summary": "Financial Results for Q2", "symbol": "INFY"})
    assert t["kind"] == "results" and t["importance"] == "medium"
    assert tag({"source": "mint-markets", "title": "Markets end flat"})["importance"] == "low"


def _minutes(live: Path, start: datetime, days: int, jump_at: datetime | None, seed=1):
    rng, p = random.Random(seed), 60000.0
    t = start
    while t < start + timedelta(days=days):
        p *= math.exp(rng.gauss(0, 0.0005))
        if jump_at and t == jump_at:
            p *= 1.03                                          # a 3% jump in one minute
        f = live / "BTCUSDT" / f"{t.astimezone(timezone.utc).date().isoformat()}.csv"
        f.parent.mkdir(parents=True, exist_ok=True)
        new = not f.exists()
        with f.open("a") as fh:
            if new:
                fh.write("t,open,high,low,close,volume,quote,trades\n")
            fh.write(f"{int(t.timestamp() * 1000)},{p},{p},{p},{p},1,1,1\n")
        t += timedelta(minutes=1)


def test_a_jump_after_an_item_is_a_big_reaction_and_a_quiet_minute_is_not():
    with tempfile.TemporaryDirectory() as d:
        repo, nroot = Path(d), Path(d) / "state" / "news"
        live = repo / "state" / "crypto" / "live"
        start = datetime(2026, 11, 22, 0, 0, tzinfo=timezone.utc)
        pub = datetime(2026, 11, 30, 12, 0, 30, tzinfo=timezone.utc)
        _minutes(live, start, 9, jump_at=datetime(2026, 11, 30, 12, 2, tzinfo=timezone.utc))
        hot = {"id": "a", "source": "coindesk", "title": "Bitcoin jumps", "published": pub.astimezone(IST).isoformat()}
        calm = {"id": "b", "source": "coindesk", "title": "Bitcoin is quiet", "published": (pub - timedelta(days=1)).astimezone(IST).isoformat()}
        early = {"id": "c", "source": "coindesk", "title": "Bitcoin news", "published": (pub + timedelta(hours=8, minutes=30)).astimezone(IST).isoformat()}
        now = (pub + timedelta(hours=9)).astimezone(IST)
        n = react.react([hot, calm, early], nroot, repo, now)
        rs = {(r["id"], r["measure"]): r for r in react.reactions(nroot)}
        assert rs[("a", "BTC 5m")]["ratio"] > 5 and rs[("a", "BTC 5m")]["move"] > 0
        assert rs[("b", "BTC 5m")]["ratio"] < 5
        assert ("c", "BTC 60m") not in rs and ("c", "BTC 5m") in rs       # 60 minutes have not passed yet
        assert 0 < rs[("a", "BTC 5m")]["baseline_big"] < 0.5
        assert react.react([hot, calm, early], nroot, repo, now) == 0 and n == 5    # never measured twice


HEAD = "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,P/E\n"


def test_nifty_next_session_and_the_library_count_a_session_once():
    with tempfile.TemporaryDirectory() as d:
        repo, nroot = Path(d), Path(d) / "state" / "news"
        rng, c, day, days = random.Random(2), 20000.0, date(2025, 9, 1), []
        while len(days) < 300:
            if day.weekday() < 5:
                days.append(day)
            day += timedelta(days=1)
        for i, dd in enumerate(days):
            c *= math.exp(rng.gauss(0, 0.008)) * (1.04 if i == 299 else 1)    # a 4% day at the end
            p = repo / "state" / "nse_archive" / "index_close" / str(dd.year) / f"ind_close_all_{dd:%d%m%Y}.csv"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(HEAD + f"Nifty 50,{dd:%d-%m-%Y},1,1,1,{c:.4f},20\n")
        before = days[298]
        items = [{"id": f"x{k}", "source": "nse-announcements", "title": "Infosys Limited", "symbol": "INFY",
                  "summary": "Acquisition of a company",
                  "published": datetime.combine(before, datetime.min.time(), IST).replace(hour=11 + k).isoformat()}
                 for k in range(3)]
        react.react(items, nroot, repo, datetime.combine(days[-1], datetime.min.time(), IST).replace(hour=20))
        rs = react.reactions(nroot)
        assert len(rs) == 3 and all(r["session"] == days[299].isoformat() and r["ratio"] > 2 for r in rs)
        lib = react.library(items, rs)
        assert lib == [{"kind": "deal", "measure": "NIFTY next session", "n": 1, "median_ratio": lib[0]["median_ratio"],
                        "big_share": 1.0, "baseline_big": lib[0]["baseline_big"]}]


def test_a_burst_of_stories_about_one_crypto_move_counts_it_once():
    def item(k, hhmm):
        return {"id": f"c{k}", "source": "coindesk", "title": f"Bitcoin falls on quantum fears ({k})", "summary": "",
                "published": f"2026-12-03T{hhmm}:00+05:30"}
    its = [item(0, "14:26"), item(1, "14:26"), item(2, "14:43"), item(3, "16:53")]   # a re-titled copy, a follow-up, a later one
    rs = [{"id": i["id"], "measure": f"BTC {h}m", "move": -0.05, "normal": 0.002, "ratio": 25.0, "baseline_big": 0.05}
          for i in its for h in (5, 60)]
    lib = {g["measure"]: g["n"] for g in react.library(its, rs)}
    assert lib == {"BTC 5m": 3, "BTC 60m": 2}       # 5 minutes: 14:26, 14:43, 16:53; an hour: 14:26 and 16:53


def test_the_dashboard_escapes_what_feeds_say():
    from dashboard import build
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        nroot = root / "state" / "news" / "items"
        nroot.mkdir(parents=True)
        (nroot / "2026-12.jsonl").write_text(json.dumps({
            "id": "z", "source": "rbi", "title": "<script>alert(1)</script> repo rate", "link": "javascript:alert(1)",
            "summary": "", "published": "2026-12-01T10:00:00+05:30", "seen": "2026-12-01T10:05:00+05:30"}) + "\n")
        html = "".join(build.news_section(root))
        assert "<script>" not in html and "&lt;script&gt;" in html and "javascript:" not in html
        assert "Could not build" not in build.build(root)


EQ_HEAD = "SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"


def test_share_files_are_fetched_politely_and_missing_days_recorded():
    import urllib.error
    from news import equity
    calls = []

    def get(url):
        calls.append(url)
        if "01122026" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        return (EQ_HEAD + " INFY, EQ, 01-Dec-2026, 100, 0, 0, 0, 0, 101, 0, 0, 0, 0, 0, 0\n").encode()
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        c = equity.update(root, None, datetime(2026, 12, 7, 20, 0, tzinfo=IST), get, max_new=5)   # 7, 4, 3, 2, 1 Dec
        assert c == {"new": 4, "missing": 1, "failed": 0} and len(calls) == 5
        assert "2026-12-01" in (root / "equity" / "missing.txt").read_text()
        again = equity.update(root, None, datetime(2026, 12, 7, 20, 0, tzinfo=IST), get, max_new=5)
        assert all("01122026" not in u for u in calls[5:]) and again["new"] == 5   # older days, never the missing one
        loaded = equity.load({"INFY"}, root)
        assert loaded["INFY"][date(2026, 12, 7)] == (100.0, 101.0)


def test_a_companys_own_move_is_measured_against_its_usual_and_counted_once():
    with tempfile.TemporaryDirectory() as d:
        repo, nroot = Path(d), Path(d) / "state" / "news"
        rng, c, px, day, days = random.Random(5), 20000.0, 1000.0, date(2025, 9, 1), []
        while len(days) < 300:
            if day.weekday() < 5:
                days.append(day)
            day += timedelta(days=1)
        for i, dd in enumerate(days):
            r_n = rng.gauss(0, 0.008)
            c *= 1 + r_n
            prev = px
            px *= 1 + r_n + rng.gauss(0, 0.012) + (0.08 if i == 299 else 0)      # an 8% excess move on the last day
            p = repo / "state" / "nse_archive" / "index_close" / str(dd.year) / f"ind_close_all_{dd:%d%m%Y}.csv"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(HEAD + f"Nifty 50,{dd:%d-%m-%Y},1,1,1,{c:.4f},20\n")
            e = nroot / "equity" / str(dd.year) / f"{dd:%d%m%Y}.csv.gz"
            e.parent.mkdir(parents=True, exist_ok=True)
            import gzip as _gz
            e.write_bytes(_gz.compress((EQ_HEAD + f"INFY, EQ, {dd:%d-%b-%Y}, {prev:.4f}, 0, 0, 0, 0, {px:.4f}, 0, 0, 0, 0, 0, 0\n").encode()))
        (nroot / "nifty50.csv").write_text(N50.decode())
        items = [{"id": f"i{k}", "source": "nse-announcements", "title": "Infosys Limited", "symbol": "INFY",
                  "summary": "Bagging/Receiving of orders",
                  "published": datetime.combine(days[298], datetime.min.time(), IST).replace(hour=16 + k).isoformat()}
                 for k in range(2)]
        react.react(items, nroot, repo, datetime.combine(days[-1], datetime.min.time(), IST).replace(hour=20))
        st = [r for r in react.reactions(nroot) if r["measure"].startswith("stock")]
        assert len(st) == 2 and all(r["symbol"] == "INFY" and r["session"] == days[299].isoformat() and r["ratio"] > 4 for r in st)
        lib = [g for g in react.library(items, react.reactions(nroot)) if g["measure"].startswith("stock")]
        assert lib[0]["n"] == 1 and lib[0]["kind"] == "orders"                 # one company, one session: counted once


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")

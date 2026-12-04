"""
Where the news lab reads from. Free public feeds only; no key, no login.

`checked` says whether the address was seen to work: the NSE feeds were read from the research workspace
on 1 Dec 2026; the others are from memory and are proved, or not, by the server's first runs (their health
is recorded in state/news/sources.json and shown on the dashboard).

`every` is how often a source is asked, in minutes (the collector runs every 15). CoinDesk answered "429:
Too Many Requests" on 4 Dec 2026 after a day of 15-minute asks, so it is asked hourly; any site that answers
429 or 503 is also left alone for a while (news/collect.py). Reactions are measured from the publisher's own
time, so asking less often costs nothing but how soon an item is seen.

Company feeds from NSE carry every listed company's filings, hundreds a day; only the NIFTY 50's are kept,
whose moves the project can measure and which move the index.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    url: str
    market: str                 # IN, US, CRYPTO
    companies_only: bool        # keep only items about NIFTY 50 companies
    checked: str                # when the address was seen to work, or "" if not yet
    every: int = 15             # minutes between asks


NSE = "https://nsearchives.nseindia.com/content/RSS"
SOURCES = (
    Source("nse-announcements", "NSE company announcements", f"{NSE}/Online_announcements.xml", "IN", True, "2026-12-01"),
    Source("nse-results", "NSE financial results", f"{NSE}/Financial_Results.xml", "IN", True, "2026-12-01"),
    Source("nse-board", "NSE board meetings", f"{NSE}/Board_Meetings.xml", "IN", True, "2026-12-01"),
    Source("nse-circulars", "NSE circulars", f"{NSE}/Circulars.xml", "IN", False, "2026-12-01"),
    Source("rbi", "RBI press releases", "https://www.rbi.org.in/pressreleases_rss.xml", "IN", False, ""),
    Source("fed", "US Fed press releases", "https://www.federalreserve.gov/feeds/press_all.xml", "US", False, ""),
    Source("et-markets", "Economic Times, markets", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", "IN", False, ""),
    Source("mint-markets", "Mint, markets", "https://www.livemint.com/rss/markets", "IN", False, ""),
    Source("coindesk", "CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "CRYPTO", False, "", every=60),
    Source("cointelegraph", "Cointelegraph", "https://cointelegraph.com/rss", "CRYPTO", False, ""),
)
NIFTY50_LIST = "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv"

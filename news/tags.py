"""
Tag: what an item is about, by plain rules anyone can read (no AI yet: sorting by a language model costs
money and waits for the holder's yes, research/BLUEPRINT.md). Tags are computed when needed, never stored,
so a better rule re-tags the whole library at once.

  market       IN, US or CRYPTO, from the source
  kind         policy, macro, results, deal, payout, orders, business-update, management, capital,
               board-meeting, press-release, rating,
               regulation, legal, crypto-market, other (NSE's company filings name their category in words
               these rules read: "bagging of orders", "change in directors", "production")
  symbol       the NIFTY 50 company, for NSE's company feeds
  coins        BTC, ETH, SOL, BNB, XRP named in the text
  importance   high, medium or low, by source and kind

There is no good-or-bad tag: a word list guesses mood badly. The lab measures the market's move instead.
"""

from __future__ import annotations

import re

from news.sources import SOURCES

MARKET = {s.key: s.market for s in SOURCES}
KINDS = (                                   # the first rule that matches wins
    ("policy", r"\b(repo rate|monetary policy|mpc|policy rate|rate (cut|hike)|fomc|federal funds|interest rates?)\b"),
    ("macro", r"\b(inflation|cpi|wpi|gdp|iip|industrial production|jobs report|payrolls|unemployment|trade deficit|fiscal deficit|budget)\b"),
    ("results", r"\b(financial results|quarterly results|q[1-4]\b|profit|earnings|revenue|net loss)"),
    ("deal", r"\b(acquisition|acquire|merger|amalgamation|stake|takeover|joint venture|incorporation of subsidiary|agreements?)\b"),
    ("payout", r"\b(dividend|bonus|buy-?back|split)\b"),
    ("orders", r"\b(bagging|receiving of orders?|orders? (win|received|worth)|contract award|letter of award)\b"),
    ("business-update", r"\b(production|sales|off-?take|capacity addition|business updates?|operational updates?|volumes?|e-?auction)\b"),
    ("management", r"\b(change in directors|senior management|kmp|resignation|cessation|appointment|re-?designation|ceo|managing director)\b"),
    ("capital", r"\b(allotment|esop|esos|preferential issue|qip|rights issue|fund raising|debentures?|ncds?)\b"),
    ("board-meeting", r"\b(board meeting|outcome of board meeting)\b"),
    ("press-release", r"\b(press release|media release)\b"),
    ("rating", r"\b(credit rating|rating|upgrade|downgrade)\b"),
    ("regulation", r"\b(sebi|circular|regulation|margin|ban|guideline|framework|compliance|penalty)\b"),
    ("legal", r"\b(court|tribunal|nclt|litigation|order|lawsuit|sec charges|indictment)\b"),
    ("crypto-market", r"\b(etf|hack|exploit|listing|delist|stablecoin|halving|liquidat\w*|whale)\b"),
)
COINS = (("BTC", r"\b(bitcoin|btc)\b"), ("ETH", r"\b(ether|ethereum|eth)\b"), ("SOL", r"\b(solana|sol)\b"),
         ("BNB", r"\b(bnb|binance coin)\b"), ("XRP", r"\b(xrp|ripple)\b"))


def tag(item: dict) -> dict:
    text = f"{item.get('title', '')} {item.get('summary', '')}".lower()
    kind = next((k for k, rx in KINDS if re.search(rx, text)), "other")
    coins = [c for c, rx in COINS if re.search(rx, text)]
    market = MARKET.get(item.get("source", ""), "IN")
    src = item.get("source", "")
    if src in ("rbi", "fed") or kind == "policy":
        importance = "high"
    elif item.get("symbol") or kind in ("macro", "regulation") or src == "nse-circulars":
        importance = "medium"
    else:
        importance = "low"
    return {"market": market, "kind": kind, "symbol": item.get("symbol"), "coins": coins, "importance": importance}

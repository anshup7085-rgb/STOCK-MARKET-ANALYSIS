#!/usr/bin/env python3
"""
The news lab's command line (research/BLUEPRINT.md, part 5). It reads public feeds and measures; it trades
nothing.

    PYTHONPATH=. .venv/bin/python run_news.py tick      # collect new items, then measure what can be measured
    PYTHONPATH=. .venv/bin/python run_news.py report    # the library: which kinds of news moved markets
    PYTHONPATH=. .venv/bin/python run_news.py sources   # each source's last run

deploy/crypto.sh runs `tick` every 15 minutes (cron), so the lab runs by itself.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from news import collect, react
from news.collect import IST, ROOT
from news.sources import SOURCES


def cmd_tick(args=None) -> int:
    now = datetime.now(IST)
    counts = collect.collect(log=lambda *a: None)
    new = sum(v for v in counts.values() if v)
    failed = [k for k, v in counts.items() if v is None]
    from market.calendar import load_calendar
    from news import equity
    eq = equity.update(cal=load_calendar(), now=now)                 # NSE's daily share file, a few at a time
    measured = react.react(collect.items(now=now), now=now)
    print(f"{now:%Y-%m-%d %H:%M} news: {new} new item(s), {measured} measure(s); share files +{eq['new']}"
          + (f"; unreachable: {', '.join(failed)}" if failed else ""), flush=True)
    return 0


def cmd_report(args=None) -> int:
    its, rs = collect.items(), react.reactions()
    lib = react.library(its, rs)
    print(f"the news lab: {len(its)} item(s) in the last two months, {len(rs)} measure(s)")
    if not lib:
        print("  nothing measured yet")
    for g in lib:
        print(f"  {g['kind']:<14} {g['measure']:<20} n {g['n']:4}  median {g['median_ratio']:.2f}x normal  "
              f"big moves {g['big_share']:.0%} (random moments {g['baseline_big']:.0%})")
    return 0


def cmd_sources(args=None) -> int:
    try:
        st = json.loads((ROOT / "sources.json").read_text())
    except (OSError, ValueError):
        st = {}
    for s in SOURCES:
        x = st.get(s.key, {})
        state = "never run" if not x else ("ERROR " + x["error"] if x.get("error") else f"ok, {x.get('total', 0)} kept")
        print(f"  {s.name:<28} {state:<50} last try {x.get('last_try', '-')}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="the news lab: collect, tag, measure; trades nothing")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, h in (("tick", cmd_tick, "collect, then measure"), ("report", cmd_report, "the library"),
                        ("sources", cmd_sources, "each source's last run")):
        sub.add_parser(name, help=h).set_defaults(fn=fn)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())

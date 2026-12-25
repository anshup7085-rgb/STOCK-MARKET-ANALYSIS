#!/usr/bin/env python3
"""
The evening report: one short page after the close, built by itself (the holder asked for it, 18 Dec 2026).

    PYTHONPATH=. .venv/bin/python tools/evening_report.py           # today, once (a second run does nothing)
    PYTHONPATH=. .venv/bin/python tools/evening_report.py --force   # build today's again, at any hour
    PYTHONPATH=. .venv/bin/python tools/evening_report.py --print   # build and show the short text; write nothing

deploy/crypto.sh calls it every 15 minutes from cron. It builds only on a trading day, between 15:50 and 23:00 IST,
once a day; a fetch that fails is tried again at the next call. On an expiry day it waits until 17:00 for the
straddle replay of the day's saved minutes. It reads public prices (Yahoo, delayed: the same feed as run_scan.py's
default) and the paper books on disk, and trades nothing. It writes:

    state/reports/YYYY-MM-DD.json   the numbers, and the short text the Telegram alerts send once
    state/dashboard/report.html     the page (the dashboard's REPORT link)

It gives the real paper result and the "if every signal had been traded" what-if (CLAUDE.md). What it says about
the day is description, not a forecast: NIFTY's intraday direction family has no edge (STATUS.md, 2 Dec).
"""

from __future__ import annotations

import html
import json
import os
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from market.config import IST                                   # noqa: E402

OUT = REPO / "state" / "reports"
PAGE = REPO / "state" / "dashboard" / "report.html"
FROM, UNTIL, EXPIRY_WAIT = time(15, 50), time(23, 0), time(17, 0)
INDEXES = {"NIFTY": "^NSEI", "SENSEX": "^BSESN", "BANKNIFTY": "^NSEBANK", "VIX": "^INDIAVIX"}
SECTORS = {"PSU Bank": "^CNXPSUBANK", "Pharma": "^CNXPHARMA", "IT": "^CNXIT", "Metal": "^CNXMETAL",
           "Energy": "^CNXENERGY", "Auto": "^CNXAUTO", "Realty": "^CNXREALTY", "FMCG": "^CNXFMCG"}
VERDICT = "NO TRADE"            # nothing has passed its test (STATUS.md); change this only when something has
WHY = "nothing has passed its test yet"
SOURCE = "Yahoo, delayed; not NSE's official closing file"


class NoData(RuntimeError):
    """Today's bars are not there (yet)."""


class Yahoo:
    """The public feed. Tests pass a fake with the same three methods."""

    def daily(self, sym):
        import yfinance as yf
        return yf.Ticker(sym).history(period="2mo", interval="1d")

    def minutes(self, sym):
        import yfinance as yf
        return yf.Ticker(sym).history(period="1d", interval="1m")

    def closes(self, symbols):
        import yfinance as yf
        got = yf.download([s + ".NS" for s in symbols], period="1mo", interval="1d", progress=False,
                          auto_adjust=False, threads=True)
        c = got["Close"]
        c.columns = [str(k).removesuffix(".NS") for k in c.columns]
        return c


# ---- the numbers -----------------------------------------------------------------------------------------------

def index_day(src, sym: str, day: date):
    d = src.daily(sym)
    if d is None or d.empty:
        raise NoData(f"{sym}: no daily bars")
    dates = [i.date() for i in d.index]
    before = d[[x < day for x in dates]]
    if len(before) < 2:
        raise NoData(f"{sym}: no close before {day}")
    m = src.minutes(sym)
    if m is not None and not m.empty:
        m = m[[i.date() == day for i in m.index]]
    if m is None or m.empty:
        raise NoData(f"{sym}: no minutes for {day}")
    today = d[[x == day for x in dates]]
    close = float(today["Close"].iloc[-1]) if len(today) else float(m["Close"].iloc[-1])
    prev = float(before["Close"].iloc[-1])
    ranges = (before["High"] - before["Low"]).tail(20)
    x = {"prev": prev, "prev_day": max(x for x in dates if x < day).isoformat(), "open": float(m["Open"].iloc[0]),
         "high": float(m["High"].max()), "low": float(m["Low"].min()),
         "high_at": m["High"].idxmax().strftime("%H:%M"), "low_at": m["Low"].idxmin().strftime("%H:%M"),
         "close": close, "last_bar": m.index[-1].strftime("%H:%M"), "chg_pct": round(100 * (close / prev - 1), 3),
         "avg_range20": float(ranges.mean()) if len(ranges) else None}
    return x, m


def five_minutes(m, open_: float) -> list[list]:
    s = m["Close"].resample("5min").last().dropna()
    pts = [[i.strftime("%H:%M"), round(float(v), 2)] for i, v in s.items()]
    return [[m.index[0].strftime("%H:%M"), round(open_, 2)]] + pts


def breadth(src, symbols: list[str], day: date) -> dict:
    c = src.closes(symbols)
    moves = {}
    for sym in c.columns:
        s = c[sym].dropna()
        if len(s) >= 2 and s.index[-1].date() == day:
            moves[sym] = round(100 * (float(s.iloc[-1]) / float(s.iloc[-2]) - 1), 2)
    order = sorted(moves.items(), key=lambda kv: kv[1])
    return {"n": len(moves), "of": len(symbols), "up": sum(v > 0 for v in moves.values()),
            "down": sum(v < 0 for v in moves.values()),
            "best": [list(kv) for kv in order[::-1][:3] if kv[1] > 0],
            "worst": [list(kv) for kv in order[:3] if kv[1] < 0]}


# ---- the reading (pure: tested without a feed) -----------------------------------------------------------------

def _n(v: float) -> str:
    return f"{v:,.0f}" if v >= 1000 else f"{v:,.2f}"


def _p(v: float, dp: int = 2) -> str:
    return f"{'+' if v > 0 else '−' if v < 0 else ''}{abs(v):.{dp}f}%"


def shape(x: dict) -> tuple[str, str]:
    """The day's path: which came first, the low or the high, and where the close sat in the range."""
    span = x["high"] - x["low"]
    pos = (x["close"] - x["low"]) / span if span > 0 else 0.5
    gap = 100 * (x["open"] / x["prev"] - 1)
    low_first = x["low_at"] < x["high_at"]
    dip = (x["open"] - x["low"]) / x["prev"] > 0.002
    pop = (x["high"] - x["open"]) / x["prev"] > 0.002
    if low_first and pos >= 2 / 3:
        name = "Dip bought" if dip else "Steady climb"
    elif not low_first and pos <= 1 / 3:
        name = "Rally sold" if pop else "Steady slide"
    elif pos >= 2 / 3:
        name = "Closed near the high"
    elif pos <= 1 / 3:
        name = "Closed near the low"
    else:
        name = "Two-way day"
    opened = "flat" if abs(gap) < 0.1 else f"{'up' if gap > 0 else 'down'} {abs(gap):.2f}%"
    a, b = (("low", x["low"], x["low_at"]), ("high", x["high"], x["high_at"]))[::1 if low_first else -1]
    text = (f"Opened {opened} at {_n(x['open'])}; {a[0]} {_n(a[1])} at {a[2]}, then {b[0]} {_n(b[1])} at {b[2]}; "
            f"closed {_n(x['close'])} ({_p(x['chg_pct'])}).")
    return name, text


def size(x: dict) -> tuple[str, str]:
    span, avg = x["high"] - x["low"], x.get("avg_range20")
    if not avg:
        return "", f"Range {span:,.0f} points (no 20-day average to compare)."
    r = span / avg
    word = "small" if r < 0.8 else "big" if r > 1.25 else "normal"
    return word, f"Range {span:,.0f} points against a 20-day average of {avg:,.0f}: {r:.0%} of a normal day."


def fear(v: dict) -> tuple[str, str]:
    c = v["chg_pct"]
    name = "Fear easing" if c < -2 else "Fear rising" if c > 2 else "Fear steady"
    tail = (" Option prices are cheaper than yesterday." if c < -2 else
            " Option prices are dearer than yesterday." if c > 2 else "")
    return name, f"India VIX {v['close']:.2f} ({_p(c, 1)}).{tail}"


def flows(sectors: dict, br: dict | None) -> tuple[str, str]:
    order = sorted(sectors.items(), key=lambda kv: kv[1])
    strong = [(k, v) for k, v in order[::-1][:2] if v > 0]
    weak = [(k, v) for k, v in order[:2] if v < 0]
    bits = []
    if strong:
        bits.append("Strongest: " + ", ".join(f"{k} {_p(v)}" for k, v in strong) + ".")
    if weak:
        bits.append("Weakest: " + ", ".join(f"{k} {_p(v)}" for k, v in weak) + ".")
    if br and br["n"]:
        movers = [f"{k} {_p(v, 1)}" for k, v in (br["best"][:2] + br["worst"][:2])]
        bits.append(f"Of {br['n']} large stocks, {br['up']} rose and {br['down']} fell"
                    + (f" ({', '.join(movers)})" if movers else "") + ". Reasons not checked.")
    name = (f"Money into {strong[0][0]}" + (f", out of {weak[0][0]}" if weak else "")) if strong else \
        (f"Selling led by {weak[0][0]}" if weak else "Sectors flat")
    return name, " ".join(bits) or "No sector data."


# ---- the paper books ---------------------------------------------------------------------------------------------

def _book(path: Path, day: str) -> dict | None:
    if not path.exists():
        return None
    from trading.journal import Journal
    exits = Journal(path, "fno-explore").records(("XP_EXIT",))
    today = [r["payload"]["net"] for r in exits if r.get("asof") == day]
    return {"today_n": len(today), "today_net": round(sum(today), 2), "all_n": len(exits),
            "all_net": round(sum(r["payload"]["net"] for r in exits), 2)}


def expiring(day: date, cal=None) -> list[str]:
    from brain import events
    return sorted({e.event.split()[0] for e in events.expiries(day, day, cal)})


def replayed(root: Path, day: str) -> dict:
    p = root / "state" / "fno_replay" / "journal.jsonl"
    if not p.exists():
        return {}
    from trading.journal import Journal
    out = {}
    for r in Journal(p, "fno-replay").records():
        q = r["payload"]
        if q.get("expiry") == day:
            out.setdefault(q.get("underlying", "NIFTY"), r)
    return out


def logged_in(root: Path, day: date) -> bool:
    """Whether `morning` ran on `day`: it starts the practice run, which marks the day (trading/fno/rehearsal.py)."""
    from tools.telegram_alert import _marker
    return _marker(root / "state" / "rehearsal", day) is not None


def paper(root: Path, day: date, cal=None) -> list[str]:
    d = day.isoformat()
    lines = []
    ex = _book(root / "state" / "fno_explore" / "journal.jsonl", d)
    wi = _book(root / "state" / "fno_whatif" / "journal.jsonl", d)
    if ex and ex["today_n"]:
        lines.append(f"Paper today: {ex['today_n']} trade(s), net ₹{ex['today_net']:+,.0f} "
                     f"(₹{ex['all_net']:+,.0f} over {ex['all_n']} in all).")
    else:
        lines.append("Paper today: no trades (the Kite runners run only on login days)"
                     + (f"; in all ₹{ex['all_net']:+,.0f} over {ex['all_n']}." if ex else "."))
    if wi and wi["today_n"]:
        lines.append(f"If every signal had been traded: {wi['today_n']} trade(s), net ₹{wi['today_net']:+,.0f} "
                     f"(₹{wi['all_net']:+,.0f} over {wi['all_n']} in all).")
    else:
        lines.append("If every signal had been traded: no signals today"
                     + (f"; in all ₹{wi['all_net']:+,.0f} over {wi['all_n']}." if wi else "."))
    got = replayed(root, d)
    for u in expiring(day, cal):
        r = got.get(u)
        if r is None and not logged_in(root, day):
            lines.append(f"{u} expiry today: MISSED, no login today, so its option minutes were not saved."
                         + (" The forward test must fill it from Dhan later." if u == "SENSEX" else ""))
        elif r is None:
            lines.append(f"{u} expiry today: the straddle replay is not written yet.")
        elif r["type"] == "XR_TRADE":
            p = r["payload"]
            lines.append(f"{u} expiry straddle, replayed: net ₹{p['result']['net']:+,.0f} at the 0.2% spread, "
                         f"₹{p['cautious']['net']:+,.0f} at 0.5% ({p['cautious']['R']:+.2f}R).")
        elif r["type"] == "XR_MISSED":
            lines.append(f"{u} expiry today: MISSED, no option minutes were saved (no login).")
        else:
            lines.append(f"{u} expiry today: no trade ({r['payload'].get('why', 'no at-the-money pair at 13:00')}).")
    try:
        from tools.telegram_alert import _result
        res = _result(root / "state" / "rehearsal", day)
        if res:
            lines.append(res)
    except Exception:                                           # noqa: BLE001 - the report stands without it
        pass
    return lines


def upcoming(day: date, cal=None) -> list[str]:
    from brain import events
    seen, out = set(), []
    for e in events.expiries(day + timedelta(days=1), day + timedelta(days=10), cal):
        u = e.event.split()[0]
        if u in seen:
            continue
        seen.add(u)
        out.append(f"{e.at:%a %d %b}: {u} expiry")
    return out


# ---- the report ----------------------------------------------------------------------------------------------------

def build(day: date, src=None, root: Path = REPO, cal=None, now: datetime | None = None) -> dict:
    from market.universe import DEFAULT_UNIVERSE
    src = src or Yahoo()
    idx, minutes = {}, {}
    for k, sym in INDEXES.items():
        idx[k], minutes[k] = index_day(src, sym, day)
    sectors = {}
    for k, sym in SECTORS.items():
        try:
            sectors[k] = index_day(src, sym, day)[0]["chg_pct"]
        except NoData:
            pass
    try:
        br = breadth(src, DEFAULT_UNIVERSE, day)
    except Exception:                                           # noqa: BLE001 - breadth is a nice-to-have
        br = None
    n = idx["NIFTY"]
    s_name, s_text = shape(n)
    z_word, z_text = size(n)
    f_name, f_text = fear(idx["VIX"])
    m_name, m_text = flows(sectors, br)
    headline = f"{s_name} on a {z_word} day" if z_word else s_name
    nxt = upcoming(day, cal)
    report = {
        "day": day.isoformat(), "built_at": (now or datetime.now(IST)).isoformat(timespec="seconds"),
        "source": SOURCE, "headline": headline, "verdict": VERDICT, "why": WHY,
        "indexes": idx, "sectors": sectors, "breadth": br,
        "patterns": [[s_name, s_text], [f"A {z_word} day" if z_word else "The range", z_text], [f_name, f_text],
                     [m_name, m_text]],
        "paper": paper(root, day, cal), "next": nxt,
        "nifty_5m": five_minutes(minutes["NIFTY"], n["open"]),
        "limits": [f"Prices: {SOURCE}. SENSEX's last bar {idx['SENSEX']['last_bar']}.",
                   (f"Breadth from {br['n']} of {br['of']} large stocks with a bar today." if br else
                    "Breadth not read this time."),
                   "Not read: news, the option chain, FII/DII flows.",
                   "The day's pattern is description, not a forecast: NIFTY's intraday direction has no edge "
                   "(STATUS.md, 2 Dec)."],
    }
    report["telegram"] = telegram_text(report)
    return report


def telegram_text(r: dict) -> str:
    i = r["indexes"]
    d = date.fromisoformat(r["day"])
    lines = [f"Evening report, {d:%a %d %b}",
             f"NIFTY {_n(i['NIFTY']['close'])} ({_p(i['NIFTY']['chg_pct'])}) · SENSEX {_n(i['SENSEX']['close'])} "
             f"({_p(i['SENSEX']['chg_pct'])}) · VIX {i['VIX']['close']:.2f} ({_p(i['VIX']['chg_pct'], 1)})",
             f"{r['headline']}. {r['patterns'][0][1]}",
             r["patterns"][3][1].replace(" Reasons not checked.", ""),
             *r["paper"][:2],
             *[x for x in r["paper"][2:] if "expiry" in x],
             f"System: {r['verdict']} ({r['why']})."]
    if r["next"]:
        lines.append("Next: " + "; ".join(r["next"]) + ". Log in before 12:30 on those days (the Telegram link, "
                     "or `morning`).")
    return "\n".join(lines)


# ---- the page ------------------------------------------------------------------------------------------------------

CSS = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#120d0b);--ink:light-dark(#0d0d0d,#f4ece8);--soft:light-dark(#5b5b5b,#b9aca6);
--red:light-dark(#e8401a,#ff5a2e);--grn:light-dark(#0a8f55,#5fd49a);--line:light-dark(#e3e3e3,#2c221e);--panel:light-dark(#f4f4f4,#1a1310)}
*{box-sizing:border-box;min-width:0}
body{background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;overflow-x:clip}
h1,h2,.big{font-family:"Arial Narrow","Roboto Condensed",system-ui,sans-serif;font-stretch:condensed;font-weight:800;line-height:1.05;margin:0}
h1{font-size:clamp(32px,5.4vw,54px);max-width:18ch}h2{font-size:clamp(24px,3vw,32px)}p{margin:0}
.band{padding-block:clamp(24px,4vw,48px);padding-left:max(5vw,16px);padding-right:max(5vw,16px)}
.wrap{max-width:1100px;margin:0 auto}.meta{color:var(--soft);font-size:14px;margin-bottom:12px}
.no{display:inline-block;background:var(--red);color:#fff;padding:0 10px}
.figs{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:16px;margin-top:22px}
.figs div{border-top:3px solid var(--ink);padding-top:8px}.big{font-size:clamp(28px,3.4vw,38px);display:block}
.figs small{color:var(--soft);font-size:14px}.up{color:var(--grn);font-weight:600}.dn{color:var(--red);font-weight:600}
#chart{display:block;width:100%;height:clamp(220px,34vw,320px);margin-top:24px}
#chart text{font:13px system-ui,sans-serif;fill:var(--soft)}#chart .k{fill:var(--ink);font-weight:600}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr));gap:clamp(24px,4vw,56px)}
.pts{display:grid;gap:14px;margin:16px 0 0;padding:0;list-style:none}
.pts li{display:grid;grid-template-columns:2em minmax(0,1fr);gap:0 10px}
.pts b{font-family:"Arial Narrow",system-ui,sans-serif;font-size:26px;line-height:1;color:var(--red)}
.secs{display:grid;gap:8px;margin-top:16px}
.sec{display:grid;grid-template-columns:5.5em minmax(0,1fr) 4.2em;align-items:center;gap:10px;font-size:15px}
.sec .t{position:relative;height:20px}.sec .t::before{content:"";position:absolute;left:50%;top:-3px;bottom:-3px;border-left:1px solid var(--soft)}
.sec i{position:absolute;top:0;bottom:0}.sec span:last-child{text-align:right;font-weight:600}
.panel{background:var(--panel)}.panel ul{margin:12px 0 0;padding-left:1.1em}.panel li{margin:4px 0}
.small{font-size:14px;color:var(--soft);margin-top:12px}a{color:inherit}
"""

SCRIPT = """
{const D=JSON.parse(document.getElementById("d").textContent),S=D.s,prev=D.prev,svg=document.getElementById("chart"),NS="http://www.w3.org/2000/svg";
function el(t,a,txt){const e=document.createElementNS(NS,t);for(const k in a)e.setAttribute(k,a[k]);if(txt)e.textContent=txt;svg.appendChild(e);return e}
const mins=t=>{const[a,b]=t.split(":").map(Number);return(a-9)*60+b-15};
function draw(){svg.innerHTML="";const W=svg.clientWidth,H=svg.clientHeight;if(!W||!S.length)return;svg.setAttribute("viewBox",`0 0 ${W} ${H}`);
const vals=S.map(p=>p[1]).concat([prev,D.lo,D.hi]),lo=Math.min(...vals),hi=Math.max(...vals),pad=(hi-lo)*.08||1;
const L=8,R=W<500?86:96,T=26,B=26,N=375,x=i=>L+(W-L-R)*i/N,y=v=>T+(H-T-B)*(hi+pad-v)/(hi-lo+2*pad);
el("line",{x1:L,x2:W-R,y1:y(prev),y2:y(prev),stroke:"var(--soft)","stroke-dasharray":"4 4"});
el("text",{x:W-R+6,y:y(prev)+4},"prev "+D.prevt);
const pts=S.map(([t,v])=>`${x(mins(t)).toFixed(1)},${y(v).toFixed(1)}`),end=S[S.length-1];
el("path",{d:`M${pts.join("L")}L${x(mins(end[0]))},${H-B}L${x(mins(S[0][0]))},${H-B}Z`,fill:"var(--red)",opacity:.12});
el("path",{d:"M"+pts.join("L"),fill:"none",stroke:"var(--red)","stroke-width":2.5,"stroke-linejoin":"round"});
el("circle",{cx:x(mins(end[0])),cy:y(end[1]),r:4.5,fill:"var(--red)"});el("text",{x:W-R+6,y:y(end[1])-8,class:"k"},D.closet);
el("text",{x:Math.min(x(mins(D.lot))+6,W-R-150),y:y(D.lo)+16},"low "+D.lotx);
el("text",{x:Math.min(x(mins(D.hit)),W-R-150),y:y(D.hi)-8},"high "+D.hitx);
for(const t of["09:15","11:00","13:00","15:00"])el("text",{x:x(mins(t)),y:H-6},t)}
const ro=new ResizeObserver(draw);ro.observe(svg)}
"""


def page(r: dict) -> str:
    e = html.escape
    i = r["indexes"]
    d = date.fromisoformat(r["day"])
    built = datetime.fromisoformat(r["built_at"])

    def fig(label, k, dp=None):
        v = i[k]
        val = f"{v['close']:.2f}" if dp else _n(v["close"])
        cls = "up" if v["chg_pct"] > 0 else "dn" if v["chg_pct"] < 0 else ""
        return (f"<div><small>{e(label)}</small><span class=big>{e(val)}</span>"
                f"<span class={cls}>{e(_p(v['chg_pct'], 1 if dp else 2))}</span></div>")

    mx = max([abs(v) for v in r["sectors"].values()] + [0.5])
    secs = "".join(
        f"<div class=sec><span>{e(k)}</span><span class=t><i style='{'left' if v >= 0 else 'right'}:50%;"
        f"width:{abs(v) / mx * 50:.1f}%;background:var({'--grn' if v >= 0 else '--red'})'></i></span>"
        f"<span class={'up' if v >= 0 else 'dn'}>{e(_p(v))}</span></div>"
        for k, v in sorted(r["sectors"].items(), key=lambda kv: -kv[1]))
    pts = "".join(f"<li><b>{n}</b><p><strong>{e(t)}.</strong> {e(x)}</p></li>"
                  for n, (t, x) in enumerate(r["patterns"], 1))
    n = i["NIFTY"]
    data = {"s": r["nifty_5m"], "prev": n["prev"], "prevt": _n(n["prev"]), "closet": _n(n["close"]),
            "lo": n["low"], "hi": n["high"], "lot": n["low_at"], "hit": n["high_at"],
            "lotx": f"{_n(n['low'])} · {n['low_at']}", "hitx": f"{_n(n['high'])} · {n['high_at']}"}
    li = lambda xs: "".join(f"<li>{e(x)}</li>" for x in xs)                       # noqa: E731
    back = "<a href=index.html>← dashboard</a> · "
    blob = json.dumps(data).replace("</", "<\\/")
    return ("<!doctype html><html lang=en><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Evening report {d:%d %b}</title><style>{CSS}</style></head><body>"
            f"<header class=band><div class=wrap><p class=meta>{back}{d:%a %d %b %Y} · built {built:%H:%M} IST · "
            f"{e(r['source'])}</p><h1>{e(r['headline'])}. System: <span class=no>{e(r['verdict'])}</span></h1>"
            f"<div class=figs>{fig('NIFTY 50', 'NIFTY')}{fig('SENSEX', 'SENSEX')}{fig('BANK NIFTY', 'BANKNIFTY')}"
            f"{fig('India VIX', 'VIX', 2)}</div>"
            "<svg id=chart role=img aria-label='NIFTY today, every 5 minutes, against the previous close'></svg>"
            "<p class=small>NIFTY today, every 5 minutes. Changes are against the previous close.</p></div></header>"
            f"<section class=band style='padding-top:0'><div class='wrap two'><div><h2>Today's pattern</h2>"
            f"<ul class=pts>{pts}</ul></div><div><h2>Sectors today</h2><div class=secs>{secs}</div></div></div></section>"
            f"<section class='band panel'><div class=wrap><h2>Paper, and the what-if</h2><ul>{li(r['paper'])}</ul>"
            f"<p class=small>The system's output: {e(r['verdict'])}, because {e(r['why'])}.</p></div></section>"
            f"<section class=band><div class=wrap><h2>Next</h2><ul>{li(r['next'] or ['No expiry in the next 10 days.'])}</ul>"
            f"<p class=small>Run <code>morning</code> before 12:30 on an expiry day.</p>"
            f"<p class=small><strong>Limits:</strong> {e(' '.join(r['limits']))}</p></div></section>"
            f"<script id=d type=application/json>{blob}</script>"
            f"<script>{SCRIPT}</script></body></html>")


# ---- when to build -------------------------------------------------------------------------------------------------

def reason_to_wait(now: datetime, cal, out: Path = OUT, root: Path = REPO) -> str | None:
    """Why not to build now, or None to build."""
    day = now.date()
    if not cal.is_trading_day(day):
        return "not a trading day"
    if not (FROM <= now.time() < UNTIL):
        return f"builds between {FROM:%H:%M} and {UNTIL:%H:%M}"
    if (out / f"{day}.json").exists():
        return "already built today"
    if now.time() < EXPIRY_WAIT and logged_in(root, day):     # no login: no replay is coming
        due = [u for u in expiring(day, cal) if u not in replayed(root, day.isoformat())]
        if due:
            return f"waiting until {EXPIRY_WAIT:%H:%M} for the {', '.join(due)} straddle replay"
    return None


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    from market.calendar import load_calendar
    cal = load_calendar()
    now = datetime.now(IST)
    force, show = "--force" in argv, "--print" in argv
    if not (force or show):
        why = reason_to_wait(now, cal)
        if why:
            return 0                                             # cron calls every 15 minutes: stay quiet
    try:
        r = build(now.date(), cal=cal, now=now)
    except NoData as exc:
        print(f"{now:%Y-%m-%d %H:%M} evening report not built: {exc}; tried again at the next call")
        return 1
    if show:
        print(r["telegram"])
        return 0
    _write(OUT / f"{r['day']}.json", json.dumps(r, indent=1, ensure_ascii=False))
    _write(PAGE, page(r))
    print(f"{now:%Y-%m-%d %H:%M} evening report built: {r['headline']}; {PAGE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

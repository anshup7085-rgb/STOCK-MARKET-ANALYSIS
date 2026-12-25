#!/usr/bin/env python3
"""
The whole system in a few lines, to paste into the chat: what ran, when, and what it recorded. Read-only;
it prints counts, dates and paper results, never a token or a secret.

    PYTHONPATH=. .venv/bin/python tools/status.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(os.environ.get("STATUS_ROOT") or Path(__file__).resolve().parents[1])     # the override is for tests


def running(pattern: str) -> bool:
    try:
        return subprocess.run(["pgrep", "-f", pattern], capture_output=True).returncode == 0
    except OSError:
        return False


def journal(sub: str, mode: str) -> list[dict]:
    from trading.journal import Journal
    p = ROOT / "state" / sub / "journal.jsonl"
    return Journal(p, mode).records() if p.exists() else []


def last_asof(recs: list[dict]) -> str:
    days = [r.get("asof") for r in recs if r.get("asof")]
    return max(days) if days else "never"


def lines() -> list[str]:
    out = [f"status at {datetime.now():%Y-%m-%d %H:%M} (server time)"]
    # India: the Kite runners and their paper books
    ex = journal("fno_explore", "fno-explore")
    exits = [r for r in ex if r["type"] == "XP_EXIT"]
    exp = [r for r in exits if str(r["payload"].get("id", "")).startswith("expiry_straddle")]
    out.append(f"India explorer: last active {last_asof(ex)}; {len(exits)} paper trades, net Rs{sum(r['payload']['net'] for r in exits):+,.0f};"
               f" expiry straddle {len(exp)} trade(s), net Rs{sum(r['payload']['net'] for r in exp):+,.0f}")
    sm = journal("fno_small", "fno-explore")
    sx = [r for r in sm if r["type"] == "XP_EXIT"]
    out.append(f"option-buying book: last active {last_asof(sm)}; {len(sx)} trades, net Rs{sum(r['payload']['net'] for r in sx):+,.0f}")
    out.append(f"Kite runners now: {'running' if running('fno explore run') else 'not running'}")
    from trading.fno import straddle_replay
    from market.config import IST
    now_ = datetime.now(IST)                                    # an expiry day counts once its 15:20 has passed
    through = now_.date() if now_.time() >= time(15, 20) else now_.date() - timedelta(days=1)
    rp = straddle_replay.summary(ROOT / "state" / "fno_replay", through=through, minutes=ROOT / "state" / "option_minutes")
    for u, v in (rp["by"] or {"NIFTY": rp}).items():
        out.append(f"expiry straddle, replayed from saved minutes, {u}: {v['trades']} expiry day(s), net Rs{v['net']:+,.0f} "
                   f"(Rs{v['net_cautious']:+,.0f} at the cautious spread); missed {len(v['missed'])}"
                   + (f" (last {v['missed'][-1]})" if v["missed"] else ""))
    from trading.fno import expiry_paper
    out.append(expiry_paper.line(expiry_paper.book(ROOT / "state" / "expiry_paper")))
    try:
        from trading.fno import sensex_test
        out.append(sensex_test.line(sensex_test.status(ROOT)))
    except Exception as exc:                                    # noqa: BLE001 - the status stands without it
        out.append(f"SENSEX forward test: not read ({type(exc).__name__})")
    try:
        from trading.fno import rehearsal
        out.append(rehearsal.line(rehearsal.summary(ROOT / "state" / "rehearsal")))
    except Exception as exc:                                    # noqa: BLE001 - the status stands without it
        out.append(f"live path in practice: not read ({type(exc).__name__})")
    reps = sorted((ROOT / "state" / "reports").glob("20*.json"))
    out.append(f"evening report: last built {reps[-1].stem}" if reps else
               "evening report: none yet (built by itself after 15:50 on trading days; deploy/crypto.sh)")
    out.append("Telegram alerts: " + ("running" if running("tools/telegram_alert.py --run")
                                      else "not running (start them: deploy/telegram.sh)"))
    for label, sub in (("NIFTY", "NIFTY_50"), ("SENSEX", "SENSEX")):
        mins = sorted(p.name[:4] for p in (ROOT / "state" / "index_minutes" / sub).glob("*.csv.gz"))
        out.append(f"{label} minutes on disk: {mins[0] + ' to ' + mins[-1] if mins else 'none yet (needs one `morning`)'}")
    # the brains
    for label, sub, mode, kind in (("NIFTY brain", "brain", "brain", "BRAIN"),
                                   ("crypto brain", "crypto/brain", "crypto-brain", "CRYPTO")):
        recs = journal(sub, mode)
        fc = [r["payload"] for r in recs if r["type"] == f"{kind}_FORECAST"]
        sc = [r["payload"] for r in recs if r["type"] == f"{kind}_SCORED" and not r["payload"].get("late")]
        score = "; ".join(f"{q.upper()} {sum((s['p'] > 0.5) == bool(s['y']) for s in sc if s['question'] == q)}/"
                          f"{sum(1 for s in sc if s['question'] == q)}" for q in ("up", "big"))
        out.append(f"{label}: last forecast after {max((f['after'] for f in fc), default='never')}; live score {score}")
    # crypto recorder
    live = sorted((ROOT / "state" / "crypto" / "live" / "BTCUSDT").glob("*.csv"))
    last_min = "none"
    if live:
        tail = live[-1].read_text().strip().splitlines()
        if len(tail) > 1:
            t = int(tail[-1].split(",")[0]) / 1000 + 60
            last_min = f"{datetime.fromtimestamp(t, timezone.utc):%Y-%m-%d %H:%M} UTC"
    out.append(f"crypto recorder: {'running' if running('run_crypto.py live') else 'NOT running'}; last BTC minute {last_min}")
    from crypto import paper
    rows = paper.summary(ROOT / "state" / "crypto" / "paper")
    if rows:
        out.append(f"crypto paper book ({rows[0]['days']} days to {rows[0]['day']}): " + "; ".join(
            f"{r['rule']} {r['coin']} Rs{r['free']:,.0f}/Rs{r['india']:,.0f}/Rs{(r.get('spec') or 0):,.0f}" for r in rows)
            + " (no tax / VDA / as business)")
    else:
        out.append("crypto paper book: not started")
    # the news lab and the human desk
    import json as _json
    try:
        st = _json.loads((ROOT / "state" / "news" / "sources.json").read_text())
    except (OSError, ValueError):
        st = {}
    if st:
        ok = sum(1 for v in st.values() if v.get("last_ok") and not v.get("error"))
        bad = sorted(k + (f" (asked us to slow down; next ask after {v['wait_until'][11:16]})" if v.get("wait_until") else "")
                     for k, v in st.items() if v.get("error"))
        last = max((v.get("last_try", "") for v in st.values()), default="")
        kept = sum(v.get("total", 0) for v in st.values())
        shares = len(list((ROOT / "state" / "news" / "equity").glob("*/*.csv.gz")))
        out.append(f"news lab: last tick {last[:16]}; {ok} of {len(st)} sources working; {kept} items kept; "
                   f"{shares} sessions of NSE share prices"
                   + (f"; not reachable: {', '.join(bad)}" if bad else ""))
    else:
        out.append("news lab: not started (deploy/crypto.sh runs it every 15 minutes once the code is pulled)")
    try:
        from brain import human
        hs = human.summary(ROOT / "state" / "human")
        views = [r for r in human.records(ROOT / "state" / "human") if r["type"] == "HUMAN_VIEW"]
        last_view = views[-1]["payload"]["session"] if views else "none yet"
        out.append(f"human desk: last view for {last_view}; scored UP {hs['up']['n']}, BIG {hs['big']['n']}")
    except Exception as exc:                                    # noqa: BLE001 - a status line must not break the rest
        out.append(f"human desk: unreadable ({type(exc).__name__})")
    serving = running("dashboard/serve.py") or running("http.server 8080")
    try:
        allowed = sum(1 for ln in (ROOT / "state" / "access" / "allowed_emails.txt").read_text().splitlines() if "@" in ln)
    except OSError:
        allowed = 0
    try:
        built = datetime.fromtimestamp((ROOT / "state" / "dashboard" / "index.html").stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        built = "never"
    out.append(f"dashboard: {'serving' if serving else 'not serving'}, last built {built}; Gmail login: tunnel "
               f"{'running' if running('cloudflared') else 'not running'}, {allowed} address(es) allowed")
    try:
        from tools import autoupdate
        out.append(autoupdate.line(ROOT))
    except Exception as exc:                                    # noqa: BLE001 - a status line must not break the rest
        out.append(f"auto-update: unreadable ({type(exc).__name__})")
    try:
        out.append(f"free disk: {shutil.disk_usage(ROOT).free / 1e9:.0f} GB")
    except OSError:
        pass
    return out


def main() -> int:
    print("\n".join(lines()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

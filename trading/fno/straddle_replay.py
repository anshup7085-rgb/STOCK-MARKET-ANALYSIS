"""
The expiry-day straddle, replayed from saved minutes: the forward record that does not need the holder at
13:00. PAPER, NOT A FILL: it is a replay at an assumed spread, kept apart from the live paper explorer.

    PYTHONPATH=. .venv/bin/python -m trading.fno.straddle_replay          # every saved expiry not yet replayed

The rule is the explorer's `expiry_straddle` (trading/fno/library.py), replayed with the same code as the
exploration that found the effect (research/explore_expiry.replay, INTRADAY_LOG steps 8, 25, 33): sell the
at-the-money NIFTY call and put at 13:00 on their expiry day (the bar closing at 13:00), close both if the
loss reaches 30% of the credit, else at 15:15; Zerodha's fees on every order; fills at the minute's close
less (selling) or plus (buying) a half-spread: 0.2% of the price, NIFTY's measured figure, with 0.5% beside
it as the cautious check. The strike is the one whose call and put were closest in price at 13:00 (the
at-the-money strike by put-call parity), so NIFTY's own level is not needed.

Its input is tools/save_expiring_options.py's files: on any day the holder logs in, that tool keeps the
whole minute history of every NIFTY contract expiring within 7 days. So a login at any time on the expiry
day itself, even after 13:00, gives that day's record. Expiry days without the day's minutes (no login that
day) are listed as missed, never guessed.

Forward data only: expiries after the held-back years (trading/fno/dhan_data.HOLDOUT_TO). Each replay is
written once to state/fno_replay/journal.jsonl (hash-chained), with the SHA-256 of the files it read and,
where the live paper explorer traded the same day, its result beside it.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import re
import sys
from datetime import date, datetime, time
from pathlib import Path

from research.explore_expiry import LOT, replay
from research.explore_straddle import LAST_BAR, half_spread
from trading.fno.dhan_data import HOLDOUT_TO, Bar

REPO = Path(__file__).resolve().parents[2]
MINUTES = REPO / "state" / "option_minutes"
OUT = REPO / "state" / "fno_replay"
ENTRY_BAR = "12:59"                 # the bar closing at 13:00
STOP = 0.30
SPREADS = (0.002, 0.005)


def contract_of(name: str, manifest: dict) -> tuple[float, str] | None:
    """(strike, CALL or PUT) of a saved file: from the manifest when it says, else from the trading symbol,
    whose last five digits before CE or PE are the strike (NIFTY's strikes have five digits)."""
    info = manifest.get("files", {}).get(name, {})
    if info.get("strike") and info.get("type") in ("CE", "PE"):
        return float(info["strike"]), "CALL" if info["type"] == "CE" else "PUT"
    m = re.search(r"(\d{5})(CE|PE)\.csv\.gz$", name)
    if not m:
        return None
    return float(m.group(1)), "CALL" if m.group(2) == "CE" else "PUT"


def day_bars(folder: Path, day: date) -> tuple[dict, dict[str, str]]:
    """HH:MM -> {(offset from the at-the-money strike, right): Bar} for one session, and the SHA-256 of
    every file read."""
    try:
        manifest = json.loads((folder / "manifest.json").read_text())
    except (OSError, ValueError):
        manifest = {}
    by_min: dict[str, dict[tuple[float, str], Bar]] = {}
    sums = {}
    for p in sorted(folder.glob("*.csv.gz")):
        c = contract_of(p.name, manifest)
        if c is None:
            continue
        raw = p.read_bytes()
        sums[p.name] = hashlib.sha256(raw).hexdigest()
        strike, right = c
        for r in csv.DictReader(gzip.decompress(raw).decode().splitlines()):
            t = datetime.fromisoformat(r["time"])
            if t.date() != day:
                continue
            try:
                b = Bar(strike, float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
                        float(r["volume"] or 0), float(r["oi"] or 0), None, None)
            except ValueError:
                continue
            by_min.setdefault(t.strftime("%H:%M"), {})[(strike, right)] = b
    out = {}
    for hm, m in by_min.items():
        both = [k for (k, r) in m if r == "CALL" and (k, "PUT") in m]
        if not both:
            continue
        atm = min(both, key=lambda k: (abs(m[(k, "CALL")].close - m[(k, "PUT")].close), k))
        steps = sorted({k for k, _ in m})
        gap = min((b - a for a, b in zip(steps, steps[1:])), default=50.0) or 50.0
        out[hm] = {(int(round((k - atm) / gap)), r): b for (k, r), b in m.items()}
    return out, sums


def complete(bars: dict) -> bool:
    """The day's minutes reach the entry and the square-off for the at-the-money pair."""
    first = bars.get(ENTRY_BAR, {})
    ce = first.get((0, "CALL"))
    if ce is None or (0, "PUT") not in first:
        return False
    last = bars.get(LAST_BAR, {})
    return any(b.strike == ce.strike for (_, r), b in last.items() if r == "CALL") and \
        any(b.strike == ce.strike for (_, r), b in last.items() if r == "PUT")


def live_result(day: date, root: Path) -> dict | None:
    from trading.journal import Journal
    p = root / "state" / "fno_explore" / "journal.jsonl"
    if not p.exists():
        return None
    for r in Journal(p, "fno-explore").records():
        if r["type"] == "XP_EXIT" and r.get("asof") == day.isoformat() and str(r["payload"].get("id", "")).startswith("expiry_straddle"):
            return {"net": r["payload"].get("net"), "R": r["payload"].get("R")}
    return None


def run(minutes: Path | None = None, out: Path | None = None, repo: Path | None = None, log=print,
        now: datetime | None = None) -> list[dict]:
    from trading.journal import Journal
    from market.config import IST
    minutes, out, repo = minutes or MINUTES, out or OUT, repo or REPO
    now = (now or datetime.now(IST)).astimezone(IST)
    out.mkdir(parents=True, exist_ok=True)
    j = Journal(out / "journal.jsonl", "fno-replay")
    done = {r["payload"]["expiry"] for r in j.records() if r["type"] in ("XR_TRADE", "XR_NONE", "XR_MISSED")}
    written = []
    for folder in sorted(p for p in minutes.glob("20*") if p.is_dir()):
        try:
            day = date.fromisoformat(folder.name)
        except ValueError:
            continue
        if day <= HOLDOUT_TO or folder.name in done:
            continue
        if day > now.date() or (day == now.date() and now.time() < time(15, 20)):
            continue                                            # not yet expired, or the day is not over
        bars, sums = day_bars(folder, day)
        if not complete(bars):
            if day < now.date():                                # Kite drops an expired contract: no later save
                rec = {"expiry": folder.name, "why": "the expiry day's minutes were not saved (no login that day)"}
                j.append("XR_MISSED", asof=folder.name, **rec)
                written.append(rec)
                log(f"{day}: missed, no minutes of the day were saved")
            continue
        results = {}
        for spread in SPREADS:
            results[f"{spread:.1%}"] = replay(bars, ENTRY_BAR, STOP, "straddle", half_spread(spread), lot=LOT)
        main = results[f"{SPREADS[0]:.1%}"]
        if main is None:
            rec = {"expiry": folder.name, "why": "no at-the-money pair with prices at 13:00", "files": sums}
            j.append("XR_NONE", asof=folder.name, **rec)
            written.append(rec)
            continue
        strike = bars[ENTRY_BAR][(0, "CALL")].strike
        rec = {"expiry": folder.name, "strike": strike, "lot": LOT, "entry": "13:00", "stop_frac": STOP,
               "result": main, "cautious": results[f"{SPREADS[1]:.1%}"], "live_paper": live_result(day, repo),
               "files": sums, "label": "replayed from saved minutes at an assumed spread; not a fill"}
        j.append("XR_TRADE", asof=folder.name, **rec)
        written.append(rec)
        log(f"{day}: strike {strike:.0f}, credit Rs{main['credit']:,.0f}, net Rs{main['net']:+,.0f} ({main['reason']} "
            f"at {main['exit']}); at 0.5% spread Rs{rec['cautious']['net']:+,.0f}")
    return written


def summary(out: Path | None = None) -> dict:
    from trading.journal import Journal
    p = (out or OUT) / "journal.jsonl"
    recs = Journal(p, "fno-replay").records() if p.exists() else []
    trades = [r["payload"] for r in recs if r["type"] == "XR_TRADE"]
    return {"trades": len(trades), "net": round(sum(t["result"]["net"] for t in trades), 2),
            "net_cautious": round(sum(t["cautious"]["net"] for t in trades if t.get("cautious")), 2),
            "wins": sum(t["result"]["net"] > 0 for t in trades), "last": trades[-1]["expiry"] if trades else None,
            "missed": sorted(r["payload"]["expiry"] for r in recs if r["type"] == "XR_MISSED"), "list": trades}


def main() -> int:
    run()
    s = summary()
    print(f"expiry-day straddle, replayed: {s['trades']} expiry day(s), net Rs{s['net']:+,.0f} at 0.2% spread "
          f"(Rs{s['net_cautious']:+,.0f} at 0.5%); PAPER, replayed, not fills")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""
HOW MANY TRADES WOULD PROVE THE EXPIRY-DAY STRADDLE? Exploration trades only (to 31 Oct 2024).

    PYTHONPATH=. .venv/bin/python research/trades_needed.py

Step 33's power check measured V's betting statistic, which a single trade at -2R ends, so it could
not pass on two held-back years. This asks the plainer question for a fixed-size test instead: with
the mean R and spread exploration saw (state/dhan/explore/power_expiry.json, written by
research/power_expiry.py), how many trades does a one-sided test of "mean R above zero" need to pass,
at alpha 0.005 (the project's bar) and 0.05, with a 50% and an 80% chance, at the effect seen and at
half of it? Also the chance of a PASS in 200 trades drawn from exploration (about two held-back years
of NIFTY and SENSEX weekly expiries).

Normal approximation: n = ((z_alpha + z_power) x sd / mean)^2. It flatters a trade like this one: a
sample that happens to miss the rare crash shows a high mean and a small spread together, so a plain
t-test passes too often when there is no effect. So the drawn check first measures that: exploration
trades moved to a mean of exactly zero, 20,000 draws of 200, how often t clears the textbook bar (the
false-PASS rate), and the bar that keeps false PASSes at alpha (the calibrated bar). The chances of a
PASS are then given at the calibrated bar. Nothing here looks at a held-back day.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "state" / "dhan" / "explore" / "power_expiry.json"
ALPHAS, POWERS = (0.005, 0.05), (0.5, 0.8)
N_DRAWN, DRAWS, NULL_DRAWS, SEED = 200, 4000, 20000, 20261207
# expiries a year: NIFTY (Tuesdays) and SENSEX (Thursdays) weekly, about 50 each; BANKNIFTY, FINNIFTY and
# MIDCPNIFTY monthly since SEBI's change of November 2024, 12 each
PER_YEAR = {"NIFTY": 50, "SENSEX": 50, "NIFTY and SENSEX": 100, "all five indexes": 136}


def needed(mean: float, sd: float, alpha: float, power: float) -> float:
    if mean <= 0:
        return math.inf
    z = NormalDist().inv_cdf
    return ((z(1 - alpha) + z(power)) * sd / mean) ** 2


def t_stats(r: np.ndarray, n: int, draws: int, rng) -> np.ndarray:
    s = r[rng.integers(0, len(r), (draws, n))]
    return s.mean(axis=1) / (s.std(axis=1, ddof=1) / math.sqrt(n))


def calibrated(r: np.ndarray, alpha: float, rng) -> tuple[float, float, float]:
    """(textbook bar, false-PASS rate at it when the true mean is zero, the bar that keeps it at alpha)."""
    bar = NormalDist().inv_cdf(1 - alpha)
    null = t_stats(r - r.mean(), N_DRAWN, NULL_DRAWS, rng)
    return bar, float((null > bar).mean()), max(bar, float(np.quantile(null, 1 - alpha)))


def report(label: str, r: np.ndarray, rng) -> None:
    pace = PER_YEAR[label]
    m, sd = float(r.mean()), float(r.std(ddof=1))
    print(f"\n{label}: {len(r)} exploration trades, mean R {m:+.3f}, sd {sd:.3f}, worst {r.min():+.2f}; ~{pace} expiries a year")
    bars = {}
    for a in ALPHAS:
        bar, false_rate, bars[a] = calibrated(r, a, rng)
        print(f"  a={a:g}: textbook bar t>{bar:.2f} passes {false_rate:.2%} of no-effect samples of {N_DRAWN}; "
              f"calibrated bar t>{bars[a]:.2f}")
    for frac, name in ((1.0, "effect as seen"), (0.5, "half of it")):
        mm = m * frac
        cells = []
        for a in ALPHAS:
            for p in POWERS:
                n = needed(mm, sd, a, p)
                cells.append(f"a={a:g} {p:.0%}: {n:,.0f} (~{n / pace:.1f} yr)" if math.isfinite(n) else f"a={a:g} {p:.0%}: never")
        print(f"  {name:<15} trades needed  " + "; ".join(cells))
        shifted = r - m * (1 - frac)
        got = "; ".join(f"a={a:g}: {float((t_stats(shifted, N_DRAWN, DRAWS, rng) > bars[a]).mean()):.0%}" for a in ALPHAS)
        print(f"  {'':<15} chance of a PASS in {N_DRAWN} drawn trades, at the calibrated bar  {got}")


def main() -> int:
    if not SRC.exists():
        print(f"missing {SRC}: run research/power_expiry.py first (it needs the Dhan exploration data)")
        return 2
    trades = json.loads(SRC.read_text())["trades"]
    print("HOW MANY TRADES WOULD PROVE THE EXPIRY-DAY STRADDLE (entry 13:00, stop 30%, half-spread 0.5%); "
          "exploration trades only")
    rng = np.random.default_rng(SEED)
    pools = {"NIFTY": ["NIFTY"], "SENSEX": ["SENSEX"], "NIFTY and SENSEX": ["NIFTY", "SENSEX"],
             "all five indexes": None}
    for label, names in pools.items():
        r = np.array([t["R_a"] for t in trades if names is None or t["index"] in names], dtype=float)
        if len(r) >= 20:
            report(label, r, rng)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# Roadmap

Where this project is, where it goes, and — the part that matters — what
evidence is required before it touches money. **Today's state is in `STATUS.md`;**
the gates and kill criteria below still bind.

## Where we are

| Capability | State |
|---|---|
| Indicators, levels, sizing | Verified — 26/26 offline tests, incl. no-lookahead and pivot-confirmation causality |
| Score discrimination | Fixed — R:R 1 → 43 distinct values; regime moved to a scan-level deduction |
| Backtest harness | Built — 752-trade control on random walks returns Spearman +0.021, correctly finding nothing |
| Honest failure | Verified — dead feed gives regime unknown, zero candidates, NO TRADE |
| Market data | **Unblocked** 2026-10-17 — Yahoo allowlisted; 10 years of EOD NSE history |
| Does the score predict? | **No.** Gate 1 failed on real data, 2026-10-17: Spearman −0.015 over 10,399 non-overlapping trades, net expectancy +0.008R with a 95% CI spanning zero. Kill criterion 1 applies — the score is retired as a ranking tool. See `reports/2026-10-17-gate1.md` |
| Pre-registered strategies | **A, B and B+A all failed**, 2026-10-17: the index trend filter cut drawdown (−45% → −26%) but lost on Sharpe and switched too often; 12-1 momentum showed no excess over equal weight (t = −0.20). Rebuilt independently from the spec — same pass/fail on every criterion. See `reports/2026-10-17-strategies-AB.md` |
| Round 2 (ETF trend timing, T) | **Not evaluable → FAIL**, 2026-10-22: Yahoo's NIFTYBEES/GOLDBEES history has zero volume for most of 2012–13 and 10×/100× price errors around the December 2019 unit splits; the registered rules forbid repairs after the data is seen. Confirmed by two clean-room rebuilds. Says nothing about trend timing itself. See `reports/2026-10-22-round2.md` |
| Round 3 (F&O, strategy V) | **Drafted 2026-10-22, revised after three independent reviews, bound 2026-10-23 before any real option price was seen, amended once the same day before the book started (NSE's settlement file read correctly).** A defined-risk NIFTY weekly iron condor, paper-traded forward from live option quotes, settled at NSE's final settlement price. The engine (`trading/fno/`) is built and tested offline. It starts when a data plan (Kite Connect or Groww) and a market-hours machine exist. It is judged by an anytime-valid betting test; a simulation showed a t-test passes noise 1.6–4.5% of the time on skewed option P&L. A missed week counts as a full loss, so skipping weeks cannot flatter it. See `research/PREREGISTRATION_3.md` |
| F&O intraday explorer | **Built 2026-10-23, paper only.** Many intraday strategies at once on NIFTY futures and options, in any combination of legs (covered calls FUT+ CE−, synthetic puts CE+ FUT−, spreads, straddles, condors, flies, ratios). Contracts by rule, fills at the touch, risk fixed in rupees at entry, every cost on the fee card, a hash-chained journal. Exploration, not evidence: its screen (the betting statistic at α/m) only picks strategies for a registered forward test. See `TRADING.md` |
| Round 4 (V-H, V on NSE's daily files 2019–2026) | **Bound 2026-10-30, run 2026-10-31: FAIL.** 243 trades over 390 weekly cycles: won 69.5% of the time and still lost (mean R −0.021, net −₹24,558; roughly break-even even with no fill penalty). Under the registrations, V never takes a live step; its forward paper track continues as a cost and fill measurement. See `research/PREREGISTRATION_4.md`, `research/ROUND4_LOG.md` |
| Research budget | Historical family: 6 of 10 slots spent on Indian price history to 2026-10-18 (slot 6: V-H, failed). Forward family (declared in PREREGISTRATION_3): V holds forward slot 1 of 10 (bound 2026-10-23); the SENSEX expiry-day straddle holds forward slot 2 (PREREGISTRATION_5, bound 2026-12-07) |
| Strategy with a measured edge | **None.** The correct trading output is NO TRADE. V's paper record is a test in progress, not an edge |
| Sector / breadth | Not built |
| Tradability gates | Partial — corporate-action detection and a restricted list built; holiday calendar built, holding the rest of 2026 from secondary sources and **unverified** until checked against the NSE circular; F&O ban is not a cash-segment restriction |
| Portfolio correlation | Built — pre-trade, in the risk engine |
| Execution | Built in `trading/` — paper by default; live gated on this ladder (see `TRADING.md`) |
| Paper-trading loop | Built — real-time, hash-chained journal; Gate 2 reads it |
| Gates as code | Built — `python run_trader.py gates` |

## The promotion ladder

Four rungs. Each upward step requires **all** of its evidence, not the best two
items of it. Each stage can be demoted if its criteria stop being met.

```
RESEARCH ──gate 1──▶ PAPER ──gate 2──▶ SMALL LIVE ──gate 3──▶ SCALED
   ▲                   │                   │                    │
   └───────────────────┴───────────────────┴────────────────────┘
                      fail your criteria → drop a rung
```

### Gate 1 — research to paper

- Backtest on **real NSE data**, out of sample
- Spearman correlation between score and outcome **> 0.15**
- **n > 300** non-overlapping trades
- Positive expectancy **after** modelled brokerage, STT and slippage
- Higher score bands beat lower ones — not merely the top band beating the mean

### Gate 2 — paper to small live

- **≥ 60 paper trades** logged in real time, with no retrospective edits
- Realised slippage within **0.2R** of the backtest's assumption
- Every tradability gate built and firing: F&O ban list, NSE holiday calendar,
  corporate-action detection

### Gate 3 — small live to scaled

- **≥ 40 live trades** at 0.25% risk per trade
- Realised expectancy within **0.3R** of paper — a wide gap means paper lied
- Maximum drawdown inside the plan
- Correlation checks clean: no month where the book was effectively one bet

These gates are encoded in `trading/gates.py` and the live path reads them:
autonomous execution requires Gates 1 and 2; per-order-confirmed live trading
without them needs an explicit, journaled override. The live risk cap of 0.25%
per trade is Gate 3's "small live" stage, applied in code.

These thresholds are set **now**, before results exist. That is the only moment
they can be set honestly; after the first encouraging backtest every one of them
becomes negotiable.

## Horizons

**Now (days)** — as of 10 Nov 2026, see `STATUS.md`, "Next, in order"
- ~~Unblock a market feed~~ — done 17 Oct (Yahoo), 26 Oct (Kite), 4 Nov (Dhan)
- ~~Run the backtest on real NSE history and publish the number~~ — done 17 Oct: failed
- Intraday F&O: more index data, replication of the expiry-day effect, the buyer's side

**Next (weeks)**
- Sector rotation and breadth, so the regime call stops resting on one index
- F&O ban list, NSE holiday calendar, corporate-action detection
- Portfolio-level correlation and concentration checks
- Universe from 47 names to the full F&O list

**Later (months)**
- ~~Paper-trading loop with real-time logging and no retrospective edits~~ — built
- Position management: trailing stops, partial exits at T1
- Regime-adaptive weights — only if the backtest justifies them
- ~~Broker authorisation model, per-order confirmation, complete decision log~~ — built
- Notifications on cycle alerts (exit code 3 is the hook)

Ordering note: widening the universe is deliberately late. Widening a scanner
whose ranking is unvalidated just produces more confidently-ranked noise.

## Kill criteria

Deciding in advance what would make us stop is the cheapest risk control
available. Abandon the scoring model as a ranking tool if:

- The backtest on real data shows **no relationship** between score and outcome,
  and no honest variation fixes it.
- Expectancy is positive gross but **negative after costs** — the edge exists and
  belongs to the broker.
- Results hold only with parameters tuned **after** seeing the test set. That is
  a curve fit, not a strategy.
- Live results diverge sharply from paper and the divergence cannot be explained.

A negative result is not a wasted project. It is the most valuable thing this
system can tell you, and it is built to be able to say it.

## The blocker of October 2026 (resolved; kept as the record)

Resolved: Yahoo was allowlisted on 17 Oct; the server in Mumbai reads Kite (from 26 Oct), NSE's
archives and Dhan directly. What follows is the note as written then.

No market feed is reachable. Yahoo, NSE and BSE all return 403 to the egress
gateway; a headless Chromium hits the identical wall, and a no-proxy request
still returns 403, so the allowlist is enforced at the network layer rather than
in the HTTP client. This is an environment network-policy setting.

Two ways out:

- **Free** — allowlist `query1.finance.yahoo.com`, `query2.finance.yahoo.com` and
  `fc.yahoo.com`. EOD NSE history, roughly twenty years, enough to run Gate 1.
- **Paid** — Kite Connect, per `SETUP.md` §4. Adds intraday bars and real open
  interest, lifting the derivatives block from UNAVAILABLE. Costs a manual 2FA
  token each morning; do not automate that.

## Blueprint — who does what, in order

Written 2026-10-17, when the trading system (PR #1) was complete and unproven.
Each step waits on the one before it. Every step ends at a gate that can say
"stop" — and stopping is a valid result.

| # | Step | Who | Done when | Stop if |
|---|---|---|---|---|
| 0 | Merge PR #1; allowlist the three Yahoo hosts above in this environment | **You** | Feed reachable | — |
| 1 | **Gate 1** — run `run_backtest.py` on real NSE history and publish the number, whatever it is | Claude (once the feed is open), or you on your own machine | `run_trader.py gates --backtest F` passes Gate 1 | No relationship between score and outcome, or negative after costs — redesign the score before anything else. **Ran 2026-10-17: FAILED — stop applies. Next is a pre-registered new strategy, step 1a.** |
| 1a | New strategy, pre-registered: hypothesis, rules, data split and pass criteria written and committed **before** the hold-out is touched; developed on 2017–2022, judged once on 2023–2026 | Claude, you approve the hypothesis | Passes Gate 1 on the hold-out | Fails the hold-out — that hypothesis is dead; do not re-test on the same hold-out. **Ran 2026-10-17: A, B and B+A all FAILED. The 2023–2026 hold-out is now spent; the next hypothesis needs new data (point-in-time constituents) or a forward test from today. Round 2 (T, ETF trend timing) registered 2026-10-19: not evaluable on Yahoo's data, FAIL. Next: forward-only registrations, paper-traded from their commit date.** |
| 2 | Replay the whole system on the same history, both fee cards | Claude | Trades per month, net expectancy, worst drawdown known | Replay loses money after costs. **Ran 2026-10-17 on the retired score: the −2% daily-loss breaker fired on 2017-08-10 and, unreleased, froze entries for 2,264 of 2,500 sessions — the breaker works; the strategy is moot. Replay now reports such halts.** |
| 3 | Small cloud server with a static IP; cron `cycle --mode paper` daily at 16:20 | **You** set it up; Claude writes the setup script | First real-time paper trade journaled | — |
| 4 | **Gate 2** — 60 paper trades on a real feed, positive net expectancy; holiday calendar verified | Time | `gates` passes Gate 2 | Paper expectancy ≤ 0 |
| 5 | Broker setup for live: Kite Connect and/or Groww API plan, static IP registered, DDPI, verified charge rates from a real contract note | **You** | One-share test order placed and protected by hand-watched `cycle` + `watch` | Any step of the order lifecycle misbehaves — fix before sizing up |
| 6 | **Small live** — 0.25% risk per trade, every order typed back, one broker | **You** confirm each order | 40 live trades | Live diverges from paper by more than 0.3R, or drawdown breaches the plan |
| 7 | **Gate 3** — then, and only then, consider raising risk or the signed autonomous policy | **You** decide | `gates` passes Gate 3 | — |

Pace, honestly: on synthetic data the system closed about two trades a week.
At that pace Gate 2's 60 paper trades take about seven months, and Gate 3's 40
live trades another five. Step 2 will replace that guess with the real pace.
The gates are not shortened to save time — see the note at the top of the
promotion ladder.

Building alongside (no gate needed, each as its own PR):

- ~~**Alerts** — cycle exit code 3 to Telegram or email, so an UNPROTECTED alert reaches a phone~~ — WhatsApp + call, `trading/alerts.py`
- ~~**Server setup script** — venv, cron lines, log retention~~ — `deploy/setup_server.sh` (paper only). The live 15:40 `watch` settling pass stays a hand-run step by design: `watch` is live-only, and no live job goes in cron
- **Breadth and sector rotation** — so the regime call stops resting on one index
- **Holiday calendar from the exchange** — once NSE is reachable, fetch and verify instead of copying
- **Trailing stops / partial exits at T1** — only if replay shows they help *after* costs
- **Both brokers at once** — today a live book is bound to one broker

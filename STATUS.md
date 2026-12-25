# Status: the one page that is kept true (2 Dec 2026)

Read this first. Where another document disagrees with this page, this page is right and that
document is out of date.

## The goal, and the money behind it

- **Goal:** Market Lab (`research/BLUEPRINT.md`): a system that finds what really works in the markets,
  with proof, and later earns from it steadily. Paper first, then real money, with the holder
  confirming every live order.
- **Capital:** to be arranged in future, once a strategy has passed its test (the holder, 26 Nov 2026;
  the holder expects to qualify as a Chartered Accountant by the end of 2027). Research is not limited by
  account size: selling options, spreads and futures are all in scope. The size of each trade will be set
  from the capital available then, at about 1% of it at risk a trade.
- **True at any size:** income is capital times a proven edge; no market pays 10% a day.

## What runs (by itself, except the Indian paper books: those run on days the holder types `morning`, agreed for Tuesdays, the NIFTY expiry day)

| What | Where | State |
|---|---|---|
| Intraday explorer, paper | `trading/fno/explore.py` | Running since 26 Oct. Exploration, not evidence |
| What-if book (every signal, one lot) | `state/fno_whatif` | Running |
| Option-buying paper book | `state/fno_small` | Off by default since 26 Nov (`fno explore run --small` turns it on); its replay lost (`research/INTRADAY_LOG.md` step 21) |
| Strategy V, paper (weekly iron condor) | `trading/fno/strategy_v.py` | Running as a cost and fill measurement only; V never goes live (V-H failed) |
| Market context recorder (FII positions, VIX, option OI) | `trading/fno/context.py` | Running |
| Option minutes of expiring contracts, saved from Kite | `tools/save_expiring_options.py` | Running |
| NIFTY and VIX minutes since 2015, from Kite | `tools/index_minutes_download.py` | Starts on the next `morning` |
| The live path in PRACTICE: a 13:00 ticket on SENSEX Thursdays, typed back on the phone | `trading/fno/rehearsal.py` | From Thu 10 Dec; no order call exists in it (step 65) |
| Telegram alerts: the 13:00 ticket, reminders, the result | `tools/telegram_alert.py` | Running since 7 Dec; after a server restart, `deploy/telegram.sh` again (step 66). From step 70 they answer `status`, `login`, `report` and restart themselves on new code |
| The evening report: one short page after the close, sent to Telegram | `tools/evening_report.py` | From 18 Dec, built by itself on trading days (step 68); the alerts send it after their one restart (step 70) |
| The phone login: a Telegram link, Zerodha's page, done (no laptop) | `tools/kite_web.py`, `deploy/start_day.sh` | Built 25 Dec (step 70); needs the one-time setup in TRADING.md, "Log in from the phone" |
| The server updates its own code each morning, only once its tests pass (no laptop) | `tools/autoupdate.py` | Built 25 Dec, the holder's yes (step 71); starts after one last `git pull` by hand; off for good once live trading is switched on |

## The plan from 20 Nov 2026: Market Lab

Agreed with the holder: several markets (India and crypto first, then the US and others), many strategies on
paper, a news lab, the holder's own daily view scored beside the machine's, and one private dashboard.
The plan: `research/BLUEPRINT.md`. Built so far: the dashboard (`dashboard/build.py`, served by
`deploy/dashboard.sh`; from 4 Dec one page in segments, rebuilt every 15 minutes, reached behind a Gmail login
through a Cloudflare tunnel, `deploy/PUBLIC_DASHBOARD.md`, or on the holder's Tailscale network), with a themes section and, from 27 Nov, a live-terminal look (live crypto
prices and charts on the phone, a sector heatmap, NIFTY candles; `dashboard/themes.py`, `dashboard/live.js`) and a
DESK page of live order flow (`desk.html`, `dashboard/desk.py`), the events calendar and the human desk (served by
`dashboard/serve.py`).

## The market brain (from 12 Nov 2026)

A second line of work beside the F&O tests: a system that reads NSE's free daily files, forecasts the next
session as probabilities and scores itself, and trades nothing until a score proves skill. Plan and stages:
`research/BRAIN.md`. Stage 1 (its record on history, `run_brain.py backfill`) is built; its first run on
real data is pending.

## What has been tested, and what it said

| Tested | Result |
|---|---|
| Equity score (swing trades) | **Failed** Gate 1, 17 Oct. Retired |
| Strategies A, B, B+A; T (ETF timing) | **Failed** (T: not evaluable on the data) |
| V-H: weekly iron condor on 2019–2026 | **Failed**, 31 Oct: won 69.5% of weeks and still lost |
| The explorer's nine strategies, replayed on Oct 2021–Oct 2024 | All lose or are flat after costs |
| Opening-range breakout, by future and by bought option | Both fail. Fees take the future's; time decay takes the option's |
| Selling the straddle only when options are dear | Adds nothing outside expiry day |
| NIFTY intraday momentum (the first half hour against the last) and fading the opening gap, 2015–2024 | **Both NO**, 2 Dec: gross effects of 1–2 bps a day against 7.7 bps of futures costs (2.9 on options before time decay); the gap's sign does not hold across years. NIFTY's intraday direction family is closed |
| The brain's BIG forecast as a filter for the expiry-day straddle (skip its top third), 5 indexes, 2021–2024 | **Not adopted**, 2 Dec: it marks somewhat weaker days on NIFTY and BANKNIFTY but does not catch the large losses (25% of NIFTY's worst tenth on skipped days, needed 50%; 2 of 4 other indexes agree, needed 3) |
| Crypto futures desk (the idea of a post the holder showed: tree model, trades ranked by profit per minute), five coins, Jan 2022 to Oct 2024 (`research/perps_lab.py`) | **No edge**, 27 Nov: the model does predict, but 1 to 8 bps a trade against 16 bps of costs; it loses at 15-, 60- and 240-minute horizons on every coin. With limit orders and honest fills (`research/perps_maker.py`) it still loses 3.4 bps a trade: closed |
| **Selling the at-the-money straddle on expiry day** | The one effect standing, and on 15 Nov it repeated on all four other indexes tried (SENSEX, BANKNIFTY, FINNIFTY, MIDCPNIFTY), by a rule fixed before their data was read. Still exploration, not a passed test; it is a seller's trade: one lot needs roughly ₹1.5–2.5 lakh of margin. A power check (23 Nov) found a held-back test would pass only about 8% of the time even if the effect is real, so no test slot is spent; it is followed forward on paper. That check measured only the betting statistic; a fixed-size test, measured on 7 Dec (`research/trades_needed.py`), reads 34% (needed 50%): still no slot. NIFTY alone would need about 19 years of Tuesdays; SENSEX alone about 1.3–2.2 years of Thursdays (`research/DECISION_2026-12-07.md`). **So SENSEX is tested forward:** `research/PREREGISTRATION_5.md` (forward slot 2, bound 7 Dec), the first 110 SENSEX expiry days from Thu 10 Dec 2026, about 2.2 years; only day 110 decides |

Nothing has a measured edge. The correct trading output today is **NO TRADE**.

## Next, in order

1. **The expiry-day straddle, followed forward on paper**, **replayed from saved minutes** (`trading/fno/straddle_replay.py`,
   step 54): a login at any time on the expiry day is enough for that day's record. **Log in every Tuesday (NIFTY) and
   every Thursday (SENSEX, the forward test, step 63).** **25 Dec: no login since 8 Dec. The Telegram reminders
   went out at 12:30 and 16:00 on all three SENSEX Thursdays (10, 17, 24 Dec) and none was answered, so the test is
   at 0 of 110 with 3 days to fill, and the practice ticket has never run (step 69). The holder's reason: the login
   takes the laptop, the AWS console and the terminal. So it now takes a phone: a Telegram link at 08:45, Zerodha's
   own page, done (step 70; one-time setup first), and new code arrives by itself each morning, tested (step 71).** A Thursday missed is not lost: it can be filled later from
   Dhan's expired-option data, at the cost of a month of Dhan's plan. **Log in before 13:00 on Thursdays** and the
   SENSEX straddle is also paper-traded at live prices, sold at the bid, bought back at the ask (step 64).
   **The development phase has begun (step 65):** at 13:00 on those Thursdays a practice ticket appears on the
   dashboard. Set a phone alarm for 13:00, open the dashboard, and type the ticket's line back within 3 minutes.
   Nothing real is sent; it measures what a live step needs: your confirmation in time, Kite's margin, the fill.
2. ~~Momentum and the opening gap~~: both NO (2 Dec, step 55). Dhan's renewal is not needed: turn it off before 4 Dec.
3. **Market Lab** (`research/BLUEPRINT.md`): the crypto head runs (steps 31 to 44; the futures desk found no
   edge after costs); the themes page (27 Nov), the human desk (27 Nov) and the news lab (1 Dec, `run_news.py`) are
   built; next, the company's own share move after its news, and India's reactions within the day.
4. **The events calendar** is built (27 Nov, `brain/events.py`); next, tag past sessions with it so research can
   ask whether policy and expiry days behave differently. The **human desk** is live on the dashboard: write a view
   before 09:15 IST, scored each evening beside the brain.
5. **A daily check of the simulator** against what the paper book really did.
5a. **Rule changes:** from 7 Dec 2026 expiring index options settle on a 15:00-15:30 VWAP and F&O trades until 15:45
   (reported; `research/RULES_2026-12.md`). Our settlement reads NSE's own price; the option saver was fixed; the live
   path's close time must follow 15:45 before any live use. SEBI's and NSE's originals are still to be read.
6. **The live order path** only after something passes: today `trading/fno/` cannot place an order.

**Can this reach the goal at all?** The audit of 10 Nov (`research/AUDIT_2026-11-10.md`) was written for
₹20,000 of capital, a limit lifted on 26 Nov; its finding that no market pays 10% a day stands at any size.

The full review behind this list: `research/REVIEW_2026-11-10.md`. Every step is logged in
`research/INTRADAY_LOG.md`. What could help and what it costs: `research/OPPORTUNITY_MAP.md`.

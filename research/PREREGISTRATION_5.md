# Pre-registration — round 5: the expiry-day straddle on SENSEX, forward

Drafted **2026-12-07**. The account holder approved the plan the same day ("yes brother, add
SENSEX Thursdays"), after reading the plain summary: a fixed test after about 110 SENSEX expiries,
with NIFTY followed alongside. **Bound 2026-12-07** by the commit that records this file's SHA-256
in `trading/fno/sensex_test.py`; the code that judges the test refuses any other text. No SENSEX
option price dated after the binding had been seen when it was bound: the first day it counts is
Thursday 10 Dec 2026.

## What the author has seen

Stated before binding, so a reader can judge what could have shaped the rules:

- **SENSEX exploration trades, Oct 2021 to Oct 2024** (Dhan's expired-option minutes; INTRADAY_LOG
  steps 25–33): 69 expiry days at this rule, mean R +0.339, sd 1.049, worst −1.21R.
- **The same rule on NIFTY, BANKNIFTY, FINNIFTY and MIDCPNIFTY** over the same years: mean R +0.091
  to +0.218; NIFTY's worst day −4.74R.
- **The power check of 7 Dec** (INTRADAY_LOG step 62), read from those exploration trades. SENSEX
  was chosen for this test **after** it showed the largest effect and the best power. A winner picked
  this way usually looks better than it is, so the true effect is probably smaller than +0.339.
  Section 5 states the test's chance if it is half as large.
- **No SENSEX option price from the held-back years** (Nov 2024 to Oct 2026), to the author's
  knowledge. Their download printed counts only.
- **Forward NIFTY replays:** two expiry days (1 and 2 Dec 2026), +₹566 in all.
- **SENSEX's index level through recent days,** on the dashboard (Yahoo). This is the index only,
  not its options.

## Summary

| | |
|---|---|
| Hypothesis 7 | Selling SENSEX's at-the-money straddle at 13:00 on its expiry day earns a positive mean R per expiry day, after every cost and a half-spread on every fill |
| Why | The one effect left standing in exploration (STATUS.md). The held-back years cannot test it with useful power (INTRADAY_LOG steps 33 and 62) |
| Days | The first **110** SENSEX expiry days from Thursday **10 Dec 2026**, in order, every one of them (section 3) |
| The trade | The replay of `trading/fno/straddle_replay.py` (section 2), at a **0.5%** half-spread |
| Statistic | One-sided t = mean R ÷ (sd ÷ √110). **PASS** when t is at least the bar of section 4 (α = 0.005) |
| Budget | **Forward slot 2 of 10**, the forward family of PREREGISTRATION_3 section 14 (α = 0.005 each). Slot 1 is V's forward test |
| A PASS | Is reported. It opens the question of a small live step, which section 7 bounds; it is not a permission to trade |
| A FAIL | No live step for the expiry-day straddle, on SENSEX or on any index (section 7) |

## 1. What the test can and cannot say

- **It tests the rule on minute prices, not real fills.** Every fill is the minute's close, worse by a
  half-spread of 0.5% of the price (at least ₹0.05). No order is sent. Section 6 reports the spreads
  actually quoted, beside it.
- **It covers the market as it is now:**
  - one weekly index expiry per exchange;
  - expiring index options stop trading at 15:30 on expiry day;
  - index options settle on the 15:00–15:30 average of the stocks' prices, from 7 Dec 2026.
  The last two are as reported on 7 Dec 2026 (SEBI circular of 15 Oct 2026); the circulars
  themselves are not yet read. The square-off at 15:15 comes before trading stops.
- **The stop is checked once a minute, at the minute's close.** A real stop resting at the exchange
  can fill worse in a crash, or not at all if its limit is passed (section 7).

## 2. The trade on each expiry day

The rule is exactly the exploration's (`research/explore_expiry.replay`, the one in INTRADAY_LOG
steps 25, 33 and 62), run by `trading/fno/straddle_replay.py` as bound here:

- **Entry, at the bar closing at 13:00:**
  - Sell the call and the put of the at-the-money strike.
  - The at-the-money strike is the one whose call and put are closest in price at that minute.
- **Stop:** if the loss reaches 30% of the credit at any later minute's close, both legs are bought
  back at that close.
- **Otherwise:** both legs are bought back at the bar closing at 15:15.
- **Fills:** each sale at the close less 0.5% of the price, each purchase at the close plus 0.5%;
  at least ₹0.05 either way, rounded to the tick.
- **Costs:** the fee card of exploration (Zerodha's F&O options card, 1 April 2026) on every order.
  BSE's own charges differ a little from NSE's; exploration used this card, so the test does too.
- **Lot:** the lot Kite lists for the day's contracts: 20 until December 2026, 25 for contracts
  expiring from January 2027 (BSE notice 20260930-58). R is measured against the trade's own risk, so
  the lot barely moves it.
- **R** = net ₹ ÷ (1.5 × the stop in ₹ + the costs in and out), the replay's `R` at the 0.5% spread
  (its `cautious` result).

## 3. Every expiry day counts

- **The days:** every SENSEX weekly expiry day from 10 Dec 2026, in order, until 110 are counted.
  - That is the Thursday of each week, or the trading day before it when Thursday is a holiday. The
    expiry date of the contracts Kite lists decides it.
  - If SENSEX's weekly contracts are withdrawn, its monthly expiry days count from then on.
- **The source:** the minutes saved from Kite on the day (`tools/save_expiring_options.py`).
- **A day not saved,** or saved incomplete, **is filled before the verdict** from Dhan's
  expired-option minutes:
  - the nearest weekly expiry, at-the-money ±10 strikes, the same source as exploration;
  - by the same replay, at the same settings.
- **A day neither source can give** counts as **R = −1**, recorded with its reason. So skipping a day
  can never help the test.
- **A day with no at-the-money pair priced at 13:00** (a halt, say) counts as **R = 0**, no trade,
  recorded with its reason.
- **Each day is written once,** to `state/fno_replay/journal.jsonl` (hash-chained), with the SHA-256
  of every file read. It is never rewritten.

## 4. The statistic and its bar

- **t** = mean R ÷ (sample sd of R ÷ √110), over exactly the 110 days of section 3.
- **The bar** is the larger of these two:
  - 2.5758, the one-sided 0.5% point of the normal curve;
  - the bar that keeps false PASSes at 0.5% on trades like SENSEX's. This guards against a sample
    that misses the rare crash looking too good.
- **How that second bar is found** (`research/trades_needed.py`'s method):
  - take exploration's SENSEX R values (`state/dhan/explore/power_expiry.json`, index SENSEX);
  - move them to a mean of exactly zero;
  - draw 110 at random 20,000 times (numpy `default_rng(20261207)`), compute t each time, and take
    the 99.5th percentile.
- **It is computed once,** from exploration data only, and journaled with the SHA-256 of the values
  it used (`state/fno_replay/sensex_test.jsonl`, record `XT_BAR`). It is never recomputed.
- **PASS** if t ≥ the bar once the 110th day is counted; otherwise **FAIL**.
- **No early verdict either way.** The running numbers are shown as the days come in, but only the
  110th day decides.

## 5. Its power, said before it runs

From exploration's SENSEX trades (INTRADAY_LOG step 62), the chance of a PASS in 110 days:

| If the true effect is | Chance of a PASS |
|---|---|
| As exploration saw (mean R +0.339) | about 79% |
| Half of that | about 19% |

So a FAIL will not prove the effect absent. It will prove that it is too small to be worth its tail
risk at this size.

The 110 days take about 2.2 years of Thursdays (about early 2029).

## 6. Reported beside the verdict (none of it changes it)

- The same days at a 0.2% half-spread, NIFTY's measured figure.
- The running ₹ result, the worst day, and the deepest fall from a peak.
- **Spreads actually quoted:** the bid and ask of the at-the-money SENSEX call and put at 13:00 and
  15:14 on expiry days when the morning login was before 13:00 (`tools/sample_spreads.py`).
- **Followed alongside, without a test:**
  - NIFTY's weekly expiries;
  - the monthly BANKNIFTY, FINNIFTY and MIDCPNIFTY expiries.
  NIFTY alone would need about 950 days for an even chance (step 62).

## 7. What follows

- **A PASS** allows the holder to consider a small live step on SENSEX. It needs all of these:
  - the ROADMAP gates;
  - one lot at first;
  - every order confirmed by the holder on the phone;
  - the risk limits of `trading/`, never loosened for it.
- **Before any such step, the stop must rest at the exchange.**
  - Stop-loss market orders are not allowed on index options. A stop-limit with a wide limit is the
    nearest.
  - The size must survive a day several times worse than the stop: exploration's worst on any index
    was −4.74R.
- **A FAIL** ends the expiry-day straddle as a candidate for real money, on every index. The
  followed-alongside records cannot revive it; a new idea would need a new slot.

## 8. What could interrupt it, and what happens then

- **SEBI ends weekly index options:** monthly SENSEX expiry days count instead (section 3), and the
  110 then take years longer. The holder is told when it happens.
- **Kite stops serving BSE's options:** the days are filled from Dhan (section 3).
- **A rule change moves the trading hours past the 15:15 square-off, or removes it:** the test runs
  on as bound. A note in INTRADAY_LOG records the change on the day it takes effect.
- **This text cannot change.** Any change to the rules needs a new registration and a new slot.

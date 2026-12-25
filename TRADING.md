# Trading system

The execution half of this project. `market/` measures and plans; `trading/`
acts on the plan — on paper by default, live only through an opt-in that
checks the evidence first.

Nothing here makes the strategy profitable. Whether the score predicts
anything on real NSE data is still **unmeasured** (ROADMAP Gate 1). This system
exists so that when that answer comes in, there is a disciplined, audited way to
act on it — and so that paper trading can start collecting evidence now.

## How a trade happens

```
run_scan pipeline ──► intent ──► risk engine ──► confirmation ──► broker ──► journal
 (market/scan.py)   (sized on    (19 checks,    (paper: none;    (paper sim  (hash-chained,
                     NET loss)    21 live,       live: you type   or Kite)    every decision)
                                  all logged)    "BUY 12 TCS")
```

Once per trading day, `run_trader.py cycle`:

1. **Scans** with exactly the pipeline `run_scan.py` prints — same levels, same
   score, same economics. A still-forming daily bar is dropped first (today's bar
   counts only after 16:00 IST, once NSE's closing price is final).
2. **Syncs** — paper simulates the new bar; live needs nothing.
3. **Reconciles** every active trade: entry filled? protection in place? stop or
   target hit? held too long? Protection is always checked before anything else.
4. **Circuit breakers** — a daily loss or drawdown beyond the limit engages the kill
   switch. Release is manual.
5. **Entries** — each shortlisted name becomes a sized intent, passes or fails the
   risk engine (every check and its reason journaled), is confirmed, then sent.
6. **Persists** the book and journals the cycle summary.

## The strategy, precisely

It uses the levels, target and time exit `run_scan.py` prints and
`run_backtest.py` measures. It is **not identical** to the backtest: the
backtest enters at the signal bar's close and takes every scored setup, while
the system enters with a limit order next session (which may not fill) and only
trades names that pass the net R:R floor and every risk limit. Gate 1 asks
whether the *score* predicts; `replay` measures *this system*, and paper trading
measures it forward.

| | |
|---|---|
| Universe | `market/universe.py` default list, or `--symbols` |
| Side | Long only. Retail cannot carry a short overnight in the cash segment |
| Product | CNC (delivery) |
| Entry | BUY LIMIT at the top of the scanner's entry zone, valid one session |
| Stop | Scanner's stop. Sent as a stop-**limit** 1% below (`STOP_LIMIT_BUFFER_PCT`) |
| Target | Scanner's Target 2 |
| Protection | Stop and target as one GTT one-cancels-other order, resting at the broker |
| Time exit | After 20 sessions (`MAX_HOLD_BARS`) — the backtest horizon |
| Size | Largest quantity whose **net** loss at the stop (charges + slippage) fits the risk budget, capped at 20% of capital |
| Filters | Score ≥ 60, coverage ≥ 55%, **net** R:R ≥ 2.0, plus every risk check below |

## Risk controls

**Per order (the risk engine, `trading/risk.py`).** Kill switch off, long CNC
only, score, coverage and net R:R floors, levels ordered, not on
`data/restricted.txt`, no existing position in the name, max open positions,
max entries per cycle, max orders per day, net loss within the per-trade budget,
position within the concentration cap, total open risk within the portfolio cap,
capital available (and, live, the broker's available cash), entry within 10% of
the last close, live price still above the stop, charges below 15% of the rupee
risk, and correlation ≤ 0.75 with everything already held.

**Account level.** A daily loss of 2% (`DAILY_LOSS_LIMIT_PCT`) or a drawdown of
10% from peak (`MAX_DRAWDOWN_PCT`) engages the kill switch. The kill switch is a
file (`state/KILL`, or `state/<mode>/KILL`) — create it by hand, by cron, or
over SSH from a phone, and nothing needs to be running to honour it. It blocks
new entries and cancels pending ones; **it never removes a protective stop.**

**Order flow.** LIMIT orders only — the system never sends a MARKET order.
Order-placing calls are throttled to ≤ 5 per second, half the 10/second level at
which the exchange treats a strategy as a registered algo. Every order carries a
client tag; after a crash the engine asks the broker for that tag before
sending anything again.

**Live caps.** Risk per trade is capped at **0.25%** in live mode
(`LIVE_MAX_RISK_PER_TRADE_PCT`), whatever `RISK_PER_TRADE_PCT` says — ROADMAP
Gate 3's "small live" stage.

## Modes

### Paper — start here

```bash
python run_trader.py init  --mode paper --equity 500000
python run_trader.py cycle --mode paper            # once a day, after 16:00 IST
python run_trader.py status --mode paper
```

Fills are simulated on daily bars, and every ambiguity goes against you: an
order never fills on the bar its signal came from, a limit must be traded
**through** (not touched), a bar that spans stop and target takes the stop, the
target is never credited on the day of entry, a gap below the stop fills at the
open — and a gap below the stop-*limit* leaves the position **unprotected**,
because that is what a real stop-limit does. The engine then sends an emergency
exit, as it would live.

Run it daily from cron (an example is under the daily routine below). The paper
journal is the evidence Gate 2 reads, so it is strict about what counts: only
trades on a **real** data feed (the paper book refuses `--provider mock`; use
`replay --provider mock` for wiring checks), journaled within five days of the
market date they concern. A week of missed cron runs costs evidence rather than
inventing it.

### Replay — the system through history

```bash
python run_trader.py replay --equity 500000 --start 2024-01-01      # real feed
python run_trader.py replay --provider mock --equity 500000         # wiring check
```

The same engine, session by session, on history truncated at each date: same
sizing, risk limits, correlation check, kill switch, fill rules and charges.
Where `run_backtest.py` asks "does the score predict?", replay asks "what would
this whole system have done?". Each run gets its own directory under
`state/replays/`. Replay results are research, not Gate 2 evidence.

### Live

```bash
export LIVE_TRADING_ACK="I accept that this places real orders with real money"
python run_trader.py init  --mode live --equity 200000     # capital the system may use

# Zerodha
python run_trader.py cycle --mode live --broker kite  --provider kite  --backtest scans/backtest.json
python run_trader.py watch --mode live --broker kite  --provider kite      # during the session

# or Groww
python run_trader.py cycle --mode live --broker groww --provider groww --backtest scans/backtest.json
python run_trader.py watch --mode live --broker groww --provider groww
```

`--broker` defaults to `LIVE_BROKER`, else `kite`. A live book is bound to the
broker of its first live cycle — order ids from one broker mean nothing to the
other — so switching brokers means closing out and starting a new live book.

The live path refuses unless all of the following hold:

1. `LIVE_TRADING_ACK` is set to exactly the phrase above.
2. Broker credentials minted by hand today are present — `KITE_API_KEY` +
   `KITE_ACCESS_TOKEN`, or `GROWW_ACCESS_TOKEN` — and **no** TOTP seed, password or
   PIN is in the environment.
3. ROADMAP **Gates 1 and 2 pass** (`python run_trader.py gates`). If they do not, you
   may still trade **with per-order confirmation** by passing
   `--override-gates "<your reason>"`; the reason is journaled before anything
   else happens. Autonomous mode has no override.
4. Each order is confirmed at the terminal by typing it back (`BUY 12 TCS`). With
   no terminal attached — e.g. from cron — nothing is sent.

**What a confirmation covers.** The whole plan on the ticket: the entry, the
stop/target protection placed once it fills, and the time or emergency exit the plan
already names. Those follow-on orders only ever reduce or close the confirmed
position, like a bracket order. Anything off the ticket (`flatten`) needs its
own confirmation.

**Autonomous live** (no per-order confirmation) needs both gates passed **and** a
policy file you write and sign at `state/live/execution_policy.json`:

```json
{"autonomous_live": true,
 "acknowledged_by": "Your Name",
 "acknowledged_on": "2026-10-16",
 "max_risk_per_trade_pct": 0.25,
 "max_open_positions": 3,
 "max_orders_per_day": 6}
```

The policy can only tighten the configured limits, never loosen them.

## What to set up and pay for (live)

Check every item below against the broker's and exchange's current pages
before you pay or trade — these rules changed in 2025–26 and may change again.

| Item | Why | Notes |
|---|---|---|
| Zerodha account + Kite Connect app | Order API and, on the paid plan, market data | Zerodha's support pages (checked 2026-10-19): the **Personal** plan is free and covers orders and account APIs but no live or historical data; the **Connect** plan is Rs500/month per API key with live data and historical candles. From October 2026 Zerodha credits the Rs500 in months where you pay at least Rs2,000 of brokerage. Orders alone work on the free plan with `--provider yfinance`; the live price check needs the paid plan or Groww data. |
| **Static IP**, whitelisted on the app | Zerodha accepts API **orders** only from a registered static IP from 1 April 2026; read-only calls work from anywhere | Up to two IPs (primary + secondary). Simplest: a small VPS with a static IP, which is also where cron runs. IPs may only be shared within immediate family. |
| Demat debit authorisation (DDPI) | Automated **sell** orders of delivery holdings — every stop and target here — need it | Without it, sells wait for a per-sell CDSL authorisation and GTT legs can fail. Zerodha charges Rs100 + GST (Rs118) once to activate it (support page, checked 2026-10-19). |
| A daily manual login | Access tokens expire each morning; SEBI's framework expects a human 2FA login each trading day | `eval "$(python tools/kite_session.py --eval)"` — you log in on Zerodha's page and paste the address you land on; the token is set in your shell without being shown. It never stores your secret, the token or a TOTP seed. |
| Algo ID, if required | The exchange framework tags algo orders | Ask Zerodha whether a self-built strategy at this order rate needs one. If they issue one, `export KITE_ALGO_ID=...` and every order carries it. |

**Groww**, if you trade through it instead:

| Item | Notes |
|---|---|
| Groww trading-API subscription | groww.in/trade-api (checked 2026-10-19): a free trial with orders but no data; Rs499 + GST a month (shown as an early-bird price against Rs2,000), or Rs4,999 + GST a year. |
| Static IP | SEBI's framework expects API orders from a registered static IP — check how Groww registers yours. |
| DDPI | Same reason as Zerodha: automated sells of delivery holdings. |
| Daily token | Mint `GROWW_ACCESS_TOKEN` yourself (SETUP.md §3b). Never store the TOTP seed — the adapter refuses to start if it sees one. |

Data: use the same broker for data and orders (`--provider kite --broker kite`,
or `--provider groww --broker groww`) so the scan, the live price check and the
orders all see the same prices.

### How protection differs between the two brokers

| | Zerodha | Groww |
|---|---|---|
| Stop + target | One **GTT one-cancels-other** order, held by Zerodha | Groww offers OCO only for F&O and intraday, **not delivery** — so two separate **GTTs** (stop: DOWN trigger; target: UP trigger) |
| When one fires | Zerodha cancels the other | **This system** cancels the other the moment it sees one leave ACTIVE (every cycle, and every minute under `watch`) |
| Gap risk between the two | none | A few seconds: if price hits one leg and then the other before the system looks, the second sell targets shares already sold. For CNC that is rejected — **unless you hold more of that stock outside the system**, which it would then sell. Don't hand-trade the same stock in the account the system uses. |
| Fill price after a trigger | Read from the order the GTT placed | Read from the order the GTT placed if Groww names it; else the single exact matching sell in today's order book; else **UNKNOWN** — the system alerts and you book it with `record-exit` from your contract note. It never guesses a price. |
| Order rate | ≤ 5/second | ≤ 4/second (Groww's published order limit is 250/minute) |

The Groww adapter was written against the `growwapi` 1.5.0 source and Groww's
documented response fields, and tested against a fake client — like the Kite
adapter, it has not yet placed an order on a real account. Run it first with a
one-share position you are willing to lose, and watch every step.

## Daily routine

**Paper** — after the close, from cron on a machine with market data. On a
fresh Linux server (Ubuntu/Debian, Python 3.10+, an ordinary user account — the
script refuses to run as root):

```bash
sudo apt install python3-venv git cron          # stock Ubuntu/Debian lack python3-venv
git clone <repo> && cd <repo>
deploy/setup_server.sh --paper-equity 500000 --install-cron
```

It builds `.venv`, installs the requirements (`--broker kite` / `--broker groww`
add the SDKs), runs the three test suites on that machine and checks that the
market feed is reachable. It writes `~/.config/nse-trader/env` (mode 600, no
secrets, for you to fill in), creates the paper book, and installs two cron jobs
between marker lines, leaving your other jobs alone: the paper cycle at 16:20
IST Mon–Fri, and `verify` of the journal on Saturdays. The server's time zone
must be IST or UTC all year; a zone with daylight saving, or any other offset,
is refused rather than guessed. Re-running it is safe; a damaged marker block
is refused and left for you to fix. Logs go to `logs/` (kept 400 days). The
journal in `state/` is the record. To keep the env file elsewhere, set
`NSE_TRADER_ENV=/path/to/env` when running setup; the cron lines carry it.

Cron tells nobody when a job fails. `deploy/cron_cycle.sh` does: a cycle that
exits with anything but 0 or 3, or a journal that does not verify, is sent to
your WhatsApp through `run_trader.py notify` once alerts are configured. Before
that it is only in `logs/`. The wrapper also refuses to run, with exit 78, if the
env file is not yours and mode 600, or holds a TOTP seed, password, PIN, broker
API secret or the live ack phrase.

The script installs **no live job** and never sets `LIVE_TRADING_ACK`. A paper
cycle runs whatever strategy `trading/strategy.py` holds — today that is the
score Gate 1 retired, so a paper book now measures the plumbing (fills, alerts,
journal) and gives a forward read on the score, not a strategy worth money.

**Live** — by hand, because each order needs you:

1. ~09:00 — mint today's token (`eval "$(python tools/kite_session.py --eval)"` for
   Zerodha; your own token step for Groww).
2. ~09:20 — `python run_trader.py cycle --mode live --broker kite --provider kite --backtest ...`
   (or `--broker groww --provider groww`).
   It reconciles, scans on yesterday's completed bar, checks each name's live
   price against its stop, and asks you to confirm each order.
3. Leave `python run_trader.py watch --mode live --broker ... --provider ...` running.
   It places the stop/target the moment an entry fills, cancels the surviving
   Groww leg the moment the other fires, books exits as they happen, cancels a
   stranded stop leg so an emergency exit can go out, and makes one settling
   pass at 15:40 before it ends — Kite's order book only lasts the day.
   **Without it, a position bought at 09:25 is unprotected until the next cycle.**
   `watch` and `flatten` only reduce risk, so they need the ack phrase but not
   the evidence gates.
4. Anything odd: `python run_trader.py kill --reason "..."`. Then look.

## Commands

| Command | Does |
|---|---|
| `init --mode M --equity N` | Create a book. Never overwrites an existing one |
| `cycle --mode M` | One daily cycle |
| `watch --mode live` | Reconcile-only loop during the session |
| `status --mode M` | Equity, open risk, active trades, kill switch, journal integrity |
| `verify --mode M` | Re-hash the journal chain; reports the first edited line |
| `gates [--backtest F]` | Evaluate ROADMAP Gates 1–3 from recorded evidence |
| `kill --reason R [--mode M]` | Engage the kill switch (all modes if no `--mode`) |
| `release --reason R` | Release it (journaled) |
| `flatten --mode M --reason R` | Exit everything at a marketable limit (live: type FLATTEN) |
| `record-exit --trade-id T --qty N --price P --note S` | Book a fill the broker could not report, from your contract note. Sends nothing; journaled |
| `replay --equity N [...]` | Walk the whole system through history |

## F&O paper trading — strategy V

A separate, **paper-only** engine in `trading/fno/` trades one pre-registered
idea: a defined-risk NIFTY weekly iron condor (`research/PREREGISTRATION_3.md`).

- **What it trades.** Each week it sells a call and a put about one
  straddle-width from the index and buys protection 100 points beyond each. It
  holds the position to expiry and settles it at NSE's final settlement price.
- **Size.** Paper capital is fixed at ₹5,00,000 and the risk budget at ₹5,000 a
  trade. The most a trade can lose is fixed when it opens.
- **What it is not.** It places no order anywhere. There is no `--mode`, no
  operator exit, and no way to go live.
- **Bound.** The rules bound on 2026-10-23: the text's hash is recorded in code,
  and the engine refuses a real feed if the text, the parameters or the
  checked-out code differ from what was committed.

**What you need**

| Item | Why |
|---|---|
| A market-data plan: **Kite Connect** (Zerodha, paid Connect plan) or the **Groww trading API** (paid plan) | Live option quotes with bid, ask and depth. Yahoo has no option data. Both were listed at about Rs500 a month when last checked; check the current price before you pay. Kite's quotes carry depth and a quote timestamp; Groww's quote format is not yet confirmed |
| A machine that is on from 09:45 to 17:15 IST on trading days | A small VPS or your own computer. Zerodha says read-only API calls need no static IP; for Groww, check |
| Two minutes each trading morning, **before 10:00** | Mint the day's access token by hand (`python tools/kite_session.py` for Zerodha), export it, start the runner |
| `pip install kiteconnect` or `pip install growwapi` | The feed's SDK |

**First morning**

```bash
python run_trader.py fno probe --feed kite      # response shapes (no prices), NSE settlement file reachability
python run_trader.py fno init  --feed kite      # probes quotes, then starts the one paper book
```

Send the `probe` output for review. It shows:

- whether the lot size, strike interval and expiry weekday match what V
  expects (none of them is hard-coded);
- whether quotes carry depth and a timestamp;
- whether NSE's settlement file is reachable from your machine.

**Every trading morning, before 10:00**

```bash
export KITE_API_KEY=... KITE_ACCESS_TOKEN=...   # minted by hand today
tmux new -s fno 'python run_trader.py fno run --feed kite'
```

The runner:

- makes a settlement pass at start;
- makes one entry pass at each of the 17 slots, 10:00 to 14:00 every 15
  minutes;
- makes settlement passes at 16:00, 16:30 and 17:00, then exits.

**A slot it misses on an eligible day makes that week count as a full loss in
the test.** For a Tuesday expiry, the eligible days are the Wednesday and
Thursday before it. This rule is deliberate: without it, skipping weeks that
look dangerous could flatter the result.

**Commands**

| Command | Does |
|---|---|
| `fno status` | Every trade and its legs, missed weeks, the verdict if reached, journal integrity |
| `fno evaluate [--json F]` | The registered statistic and verdict, plus the descriptive record, from the journal alone |
| `fno verify` | Re-hash the journal chain |
| `fno pass --feed F` | One settlement-only pass now (entries happen only in the runner's slots) |
| `fno settle --expiry D --file F` | Supply NSE's F&O bhavcopy for the expiry, downloaded by hand, only after an automatic attempt on a later trading day failed. The price is derived from the file; a typed value is never accepted |
| `fno anchor --append` | Append the journal's head hash to `research/ROUND3_LOG.md`; commit and push it weekly (or send the line to be committed). A PASS cannot be reported without these anchors |
| `fno switch-feed --feed F --reason R --expiries E1 E2` | Move the book to the other feed, once, only after two adjacent weeks were missed because the bound feed failed |
| `fno demo` | Synthetic wiring check in a temp directory. Never touches the paper book |
| `kill --reason R` | For faults or absence only. It blocks entries, and a blocked week counts as missed |

**What to expect.** At most about 50 trades a year, and fewer in quiet weeks.
At ₹5,000 risk and a lot of 65, one lot needs a credit of about 25.6 points
or more. Each trade earns a small credit most weeks, and occasionally loses up
to its fixed maximum.

- **The verdict needs a large edge**, about 0.15R a trade. That would show up
  in about 2.5 years of weekly trades. A smaller edge will most likely end in
  FAIL.
- **Paper profit is not evidence until the verdict says PASS.** The record
  still measures real costs and fill quality, and any later F&O idea needs
  those.
- **Live trading is far off.** Even after a PASS, V could not be traded live on
  ₹5,00,000: at the 0.25% live risk cap, one lot needs about ₹16–21 lakh.

## F&O intraday explorer — many strategies, futures and options, paper

V is one strategy, registered and judged. The explorer is the opposite: a
workbench that paper-trades **many intraday strategies at once** on NIFTY
futures and options, so the promising ones can be found and then registered
for a test of their own.

**EXPLORATION, NOT EVIDENCE.** Watch ten strategies for a month and one will
look good by luck. A strategy earns a claim only through its own registered
forward test (forward slots 2–10 in `ROADMAP.md`). The explorer's screen says
which strategies have earned that test; nothing more.

**What it can trade.** Any mix of legs, written one token per leg:

| Notation | Structure |
|---|---|
| `FUT+` / `FUT-` | long or short near-month future |
| `FUT+ CE-@ATM+2` | covered call: long future, short weekly call two strikes up |
| `CE+@ATM FUT-` | synthetic put: short future, long at-the-money call (defined risk) |
| `FUT+ PE+@ATM` | protective put (defined risk) |
| `CE+@ATM CE-@ATM+2` | bull call spread |
| `CE-@ATM PE-@ATM` | short straddle |
| `CE-@EM+0.5 PE-@EM-0.5 CE+@EM+1.0 PE+@EM-1.0` | iron condor, strikes set by the at-the-money straddle |
| `CE-@PREM:20` | the call whose premium is the highest at or below 20 |
| `PE+2@ATM/next_weekly` | two lots of next week's at-the-money put |

`python run_trader.py fno explore library` lists the templates (futures
breakout, covered call and put, synthetic put, protective put, debit and credit
spreads, long options, short straddle and strangle, iron fly and condor, long
straddle, ratio spread). `config/fno_strategies.example.json` picks the ones to
run and sets each one's budget. To change it, copy it to
`config/fno_strategies.json`, which is gitignored and read first. Editing a
tracked file would leave uncommitted changes, and V's runner refuses to start
while there are any. A strategy can use one legs string for every signal,
or one per direction: `{"long": "...", "short": "..."}`.

**Triggers.**

| Trigger | Fires when |
|---|---|
| `at` | its window opens |
| `orb` | the index breaks the 09:15 to `range_end` range by `buffer_pct`: long above it, short below it |
| `move` | the index is `pct`% from the open: long or short |
| `range` | the index is still within `pct`% of the open |

Triggers read only readings the runner has already taken. The open and the
opening range come from the exchange's own day open, high and low, which
Kite sends with each index reading (a reading's figures are kept only if
taken after 09:15 and the price sits inside them). So a runner started late
still knows the open, and still knows the opening range if it took a reading
within 3 minutes of `range_end`. On a feed without those figures, the open
is the first reading if it was taken by 09:17, and the range is the readings
themselves. Otherwise the trigger does not fire.

**How a trade is decided, every pass (one a minute).**

1. **Contracts by rule** from the day's contract master. Lot sizes, strikes and
   expiries come from the feed; none is hard-coded.
2. **Quote checks on every leg.**
   - Two-sided.
   - Spread within ₹1 or 10% of the mid; 0.02% for a future.
   - Exchange timestamp under 60 s old.
   - Top-of-book quantity at least the order's size.
3. **Risk, fixed in rupees at entry.**
   - **Defined structures:** the worst loss over a ±20% index band, plus
     round-trip costs. The structure's value cannot leave its payoff's range,
     so this bounds the loss at any moment, not just at expiry.
   - **Undefined ones** (futures, short straddles, covered calls, ratio
     spreads): the stop × 1.5, plus costs. The stop is checked once a minute
     and can be overrun. These strategies must have a stop, set in points,
     rupees or a multiple of the credit.
4. **Size.** The most units the strategy's budget allows, capped by the freeze
   quantity.
5. **Margin** must fit in 80% of capital. The broker's own figure for the order
   (Zerodha's basket margin, read-only) decides when it is available; otherwise an
   estimate does. The estimate for a spread is only its worst loss, far below what
   a broker blocks, so until 10 Nov 2026, when the estimate alone decided, the
   paper book used up to 94% of its capital by Zerodha's figures.
6. **Fill at the touch:** buy at the ask, sell at the bid.
7. **Mark and exit every pass, at the touch, net of every cost.** A position
   closes on the first of:
   - its stop;
   - its trailing lock;
   - its target;
   - its exit time (15:15 at the latest);
   - the day's loss limit (₹15,000 by default), which also halts the day;
   - the kill switch.

**What happens when there is no price.** Feeds fail, so two rules decide what
the record says.

- **No quote at 15:29.** A position with no quote by the last call is booked at
  its last mark if that mark is under 15 minutes old. Otherwise it is booked at
  −1R.
- **Left open overnight.** A position the runner did not square off is closed
  the same way on the next pass.

Both are flagged and counted separately in the report.

**The screen.**

- **The test.** Each strategy's R (net ÷ risk), in trade order, is fed to the
  same anytime-valid betting statistic V uses.
- **The threshold** is m / 0.05 for m strategies in the configuration. This is
  a Bonferroni split of e-values, valid however long the explorer runs.
- **When it resets.** Changing the configuration starts a new generation, and
  the screen restarts.
- **When it is void.** A trade below −2R voids a strategy's screen.
- **What a pass means.** A strategy that passes is a candidate for registration,
  not a result.

**Commands**

| Command | Does |
|---|---|
| `fno explore library` | The templates, their legs, triggers and exits |
| `fno explore payoff "FUT+ CE-@ATM+2" [--feed kite]` | One structure: its legs at the touch, credit or debit, defined or not, worst loss on the band, costs, break-evens, margin estimate, and its P&L for index moves of ±0.5–5%. Mock prices unless a feed is named |
| `fno explore demo [--days 5]` | SYNTHETIC wiring check in a temp directory |
| `fno explore init --feed kite` | Start the explorer's paper book, once |
| `fno explore run --feed kite` | From 09:10: one pass a minute until 15:30, then the scoreboard |
| `fno explore pass --feed kite` | One pass now |
| `fno explore report [--json F]` | Per strategy: trades, win rate, mean R, net ₹, drawdown, costs, exits by reason, the screen |
| `fno explore status` / `verify` | The current book; the journal's hash chain |

**What it needs.** The same data plan and machine as V, on from 09:10 to 15:30.
The explorer and V can run side by side: they share no state. Each morning:

```bash
cd ~/STOCK-MARKET-ANALYSIS && set -a && . ~/.config/nse-trader/env && set +a
eval "$(.venv/bin/python tools/kite_session.py --eval)"   # today's login, by hand
deploy/fno_day.sh        # both runners in tmux, logging to logs/
```

**The option-buying book.** A third paper book, off by default: `fno explore run --small` runs it
beside the explorer, in `state/fno_small`, from `config/fno_small.example.json` (copy it to
`config/fno_small.json` to change it). Its strategies only buy one option lot: a cheap
out-of-the-money option on the opening-range breakout, the same on a 0.5% move by 14:30, and
the at-the-money option with a tight stop. Its replay on 2021–2024 lost (`research/INTRADAY_LOG.md`
step 21). The evening report shows it in its own section when it has run.

**What to expect.**

- **Costs are large.** At the 2026 fee card, a one-lot NIFTY futures round trip
  costs about ₹1,000–1,250, most of it STT. A 40-point stop on one lot is a
  ₹2,600 loss before costs.
- **A ₹5,00,000 paper book holds only a couple of positions at once.** A short
  straddle or a future needs roughly ₹2 lakh of margin.
- **Some strategies will skip often**, for budget, margin, spread or depth.
  Each skip is journaled once a day with its reason.

## The live path in practice — SENSEX Thursdays (`trading/fno/rehearsal.py`)

The step before a real order. It runs every part of a live order except sending it.

1. `morning` starts it. On a SENSEX expiry day at 13:00 it builds a **ticket**: 1 lot of the at-the-money
   straddle, the live bids, the stop in rupees, the estimated loss at the stop, the time exit, and the margin
   Kite says it needs against what the account has.
2. The ticket shows at the top of the dashboard. **Type its line back** (e.g. `SELL 1 SENSEX 85000 STRADDLE`)
   within 3 minutes. Case and spaces do not matter; anything else is refused. No answer, no trade.
3. Once confirmed it writes down the **exact Kite orders** a live step would send: two SELL LIMIT (MIS, tag
   `mlab-practice`) and a resting stop-limit BUY per leg far out, in case the program dies. It fills them on paper
   at the live touch, not below 90% of the ticket's bid.
4. It watches every 10 s and buys back at the 30% stop or at 15:15, writing down the cancel and exit orders.

```bash
PYTHONPATH=. .venv/bin/python -m trading.fno.rehearsal --summary   # tickets, confirmed, practice trades
```

Journal: `state/rehearsal/journal.jsonl`; tickets and answers in `state/rehearsal/tickets/` and `answers/`.
**No order call exists in this code**, and a test checks it. A real order needs the ROADMAP gates, a review of the
confirmation channel, and the holder's own shell, as **Modes** above says.

## Known gaps — read before trusting it

- **No strategy is validated.** Gate 1 ran on real data on 17 Oct 2026 and the
  equity score failed it; V-H failed on 31 Oct; no intraday strategy has passed a
  registered test. Paper trading costs nothing, but its results are not
  validation. Today's state: `STATUS.md`.
- **Gaps through the stop.** Sizing caps the loss *at the stop*. A gap through it
  loses more, and a gap through the stop-limit leaves the position open until the
  emergency exit fills.
- **The fill-to-protection window, live.** An entry that fills mid-session is
  protected only once `watch` (or the next cycle) sees it.
- **Partial fills.** A partly filled entry is protected only once its order
  completes or expires at the close.
- **Holiday calendar is unverified and short.** `data/nse_holidays.json` holds the
  rest of 2026 from secondary sources that agreed with each other. Confirm it
  against the NSE circular, add 2027 when published, and set `verified_on` — Gate 2
  checks it.
- **Charge rates are unverified defaults.** There are two fee cards in
  `market/charges.py`: Zerodha-style (`delivery`, zero delivery brokerage) and
  `groww_delivery` (lower of Rs20 or 0.1% per order, Rs5 floor, ~Rs20 + GST DP per
  sell). The live path picks Groww's card automatically for `--broker groww`;
  paper uses `CHARGE_SCHEDULE` (default `delivery`). Check each against a real
  contract note and set `verified_on`.
- **Holdings reconciliation is approximate** and only raises alerts; a person
  resolves mismatches.
- **Alerts depend on Twilio and WhatsApp's rules.** Without an approved WhatsApp
  template, alerts arrive only within 24 hours of your last message to the
  number; calls to Indian numbers come from a foreign number and can be flagged.
  Run `alert-test` after any change.
- **Corporate actions** are detected from price fingerprints and rejected, not
  adjusted.
- **No live entries the morning after a long weekend.** Staleness is measured in
  calendar days, so on a Tuesday after a Monday holiday yesterday's "last
  completed bar" is four-plus days old and every name is rejected as stale. The
  system errs to NO TRADE that morning.
- **An order call that fails has an unknown outcome.** The engine asks the
  broker for the order's tag and adopts it if it landed; when the broker cannot
  say, the trade waits up to two minutes for the next reconcile to settle it.

## Alerts — WhatsApp, and a phone call when it is urgent

| What happened | You get |
|---|---|
| **Urgent** (live): a position without protection, a stop leg stranded below the market, an exit that may not have gone out, an exit blocked after 3 rejections, the kill switch tripping, shares missing at the broker | A **phone call**. If you don't pick up (no answer, busy, voicemail) → **WhatsApp** with the details |
| Urgent in **paper** | WhatsApp only — a simulated position cannot lose money (`ALERT_CALLS=always` to ring anyway) |
| Any other alert | WhatsApp |
| End of the daily cycle | A one-message summary on WhatsApp (`ALERT_DAILY_SUMMARY=0` to turn off) |

The same alert is sent once per 30 minutes (`ALERT_DEDUP_MINUTES`), so `watch`
does not ring you every minute while a condition lasts — and an alert that
failed to deliver is retried on the next tick. A call rings on a background
thread, so `watch` keeps protecting positions while your phone rings. Alerts
can never stop trading: every failure is journaled as `ALERT_FAILED`.

**Setup** (Twilio does both WhatsApp and calls from one account):

1. Create a Twilio account and an **API key** (Console → API keys). Keep the
   key secret out of the repo — put it in the server's environment file with
   `chmod 600`.
2. **Calls:** buy a voice-capable Twilio number. Calls to Indian numbers must come
   from a non-Indian number, and Indian phones may label it spam — **save it in
   your contacts as "TRADING ALERT"**.
3. **WhatsApp, for testing:** join the Twilio WhatsApp sandbox from your phone
   (Console → Messaging → Try WhatsApp) and use its `whatsapp:+1...` number.
   Sandbox messages only arrive within 24 hours of your last message to it.
4. **WhatsApp, for real:** register a WhatsApp sender, create a Messaging
   Service, and get a *utility* template approved with one variable, e.g.
   `Trading alert: {{1}}`. Set its Content SID below. Without a template,
   WhatsApp refuses business-initiated messages outside the 24-hour window
   (Twilio error 63016).
5. Set the variables (see `.env.example`), then:

```bash
python run_trader.py alert-test --channel whatsapp
python run_trader.py alert-test --channel call      # rings you; don't answer to test the fallback
```

Per-message and per-minute call charges apply — check Twilio's current pricing.

### Telegram: the practice ticket on your phone (free)

`tools/telegram_alert.py` sends, and only this: at 08:45 on a SENSEX expiry day, if nobody has logged in, the
phone login link (below), again at 12:30, and at 16:00 (the forward test needs a login that day); at 12:55 a
heads-up; at 13:00 the ticket's line to type and when it closes; at 13:02 a last-minute reminder if not yet
confirmed; then the day's practice result; and on every trading day, once the evening report is built (about 16:00),
its short text with the page's link. Messages never carry the account's margin or balance. It confirms nothing: you
still type the line on the dashboard, behind its login.

It also answers you, in your own chat only: `status` (the server's status, the same text as `tools/status.py`:
paste it into the chat with Claude instead of opening the laptop), `login` (the phone login link; `morning` works
too), `report` (the latest evening report), and anything else gets the list. It only reads: no message can trade,
log in or change anything. When new code arrives (the morning update, below, or a `git pull`) it restarts itself in
the same process, keeping the token in its memory, so only a server restart needs the token typed again.

**The token rule.** The bot token is typed into `deploy/telegram.sh` and lives only in that one process's memory:
never on disk (the environment-file check refuses it), never beside the Kite login (the runners refuse to start
with it), never in a log. Never paste it into a chat.

Setup, once:

1. In Telegram, open **@BotFather** (blue tick), send `/newbot`, give it a name, then a username ending in `bot`.
   BotFather replies with the token. Keep it in your password manager.
2. Open your new bot and press **Start**.
3. On the server: `cd ~/STOCK-MARKET-ANALYSIS && PYTHONPATH=. .venv/bin/python tools/telegram_alert.py --setup`,
   paste the token (hidden). It finds your chat, writes `TELEGRAM_CHAT_ID` to the environment file, and sends a test.
4. `deploy/telegram.sh` (later just `alerts`), paste the token again: the alerts run until the server restarts.
   `morning` says so when they are not running. Turn on sound for the bot's chat in Telegram.

Every send is journaled in `state/rehearsal/telegram.jsonl` (when it went out, or why it failed; replies to
your messages as TG_REPLY, with the command only).

### Log in from the phone (no laptop)

Nothing can stay logged in for good. The exchange requires a person to log in by hand once a day (Zerodha: "it is
mandatory by the exchange that a user has to login manually at least once in a day"), and every API session ends
before the next trading day. A robot login, with the password and TOTP seed stored on the server, is refused here:
whoever got into the server would hold the whole account. What can go is everything around the login: the laptop,
the AWS console, the terminal and the copying. On an expiry day Telegram sends a link at 08:45. Tap it, log in on
Zerodha's own page, let the phone fill in the API secret, tap Finish. The server then starts the same paper runners
and jobs `morning` starts (`deploy/start_day.sh`). About 30 seconds.

What it never does: see your password or 2FA (they are typed into Zerodha's page only), read a TOTP seed, keep the
API secret or the day's token (neither is written to disk, a page or a log; the secret is used for one call), or
place an order. The login page is `tools/kite_web.py`, served by the dashboard.

Setup, once (about 10 minutes, on the laptop), after `cd ~/STOCK-MARKET-ANALYSIS && git pull`: the last pull you
need by hand, since from then on the server updates its own code each morning (below).

1. On the server, put the API key in the environment file. It is not a secret (it is in every login link):
   `echo 'KITE_API_KEY=your_api_key' >> ~/.config/nse-trader/env`
2. Give the dashboard an https address on your own devices. Zerodha sends you back only to an https address.
   1. Tailscale admin console (login.tailscale.com), the DNS page: MagicDNS on, then HTTPS Certificates: Enable.
      (Tailscale warns that the machine's name goes into public certificate logs: the name says nothing about the
      account, but keep it plain.)
   2. On the server: `sudo tailscale serve --bg http://127.0.0.1:8081`. It prints the address, like `https://NAME.TAILNET.ts.net`,
      and stays on after restarts. Never `tailscale funnel`: that is the public internet (the dashboard refuses it).
   3. In the environment file, set `DASHBOARD_URL=https://NAME.TAILNET.ts.net` (replace the old line).
3. At developers.kite.trade, your app, Redirect URL: `https://NAME.TAILNET.ts.net/kite/callback`. `morning` keeps
   working: on the laptop that page may not load; copy its address into `morning` as before.
4. Restart the dashboard and the alerts once, so they run the new code (from then on both restart themselves when
   new code arrives): `deploy/dashboard.sh --restart`, then `alerts` and paste the bot token.
5. On the phone: the Tailscale app connected (Android: Settings, VPN, Tailscale, Always-on VPN). Send `login` to the
   bot, tap the link, log in. The first time, let the phone's password manager save the API key and secret.

Every day after: tap the link Telegram sends (or send `login`), log in at Zerodha, tap Finish. If you already are
logged in, the page says so and does nothing (a second login could cut the runners off). The phone login does not pull
new code: the morning update brings it, tested (below). `morning` still pulls, as before.

Without step 2 the page still works on the plain Tailscale address (`http://100.x.y.z:8080/login`): after Zerodha,
copy the address of the page that does not load, come back, and paste it into the page's second box.

### The server updates its own code (no laptop)

Every morning between 06:30 and 08:30 IST, before any login or market hour, the server fetches new code and moves to
it only once all of the server's test files have passed on it (`tools/autoupdate.py`, started every 15 minutes by
`deploy/crypto.sh`; log: `logs/update.log`). The new commit is tested in a copy of its own, outside the checkout, so
nothing running is touched; the checkout then moves to exactly that commit, and the Telegram alerts and the dashboard
restart themselves on it. From 08:00 Telegram says once what happened; `status` shows the last result.

It holds back, keeps the code it has and says why when a test fails (tried again only when a newer commit arrives, or
by hand); when the new code needs a new Python package (it never installs one: `git pull`, then
`deploy/setup_server.sh`, by hand); when a file changed by hand on the server is one the new code changes too; and when
the history was rewritten. It waits while the paper runners, a login (`morning` or the phone login) or
`deploy/setup_server.sh` are running.

It stops for good once live trading is switched on (a live journal, book or execution policy exists): from then on new
code reaches the server only when you pull it yourself and look. To stop it sooner:
`echo 'AUTO_UPDATE=off' >> ~/.config/nse-trader/env`.

    PYTHONPATH=. .venv/bin/python tools/autoupdate.py --now   # check now, whatever the hour (every other rule holds)

The risk, said plainly: whatever is pushed to the server's branch runs there the next morning once its tests pass,
without your eyes on it first, and the tests catch only what they test. The update itself never sees the Kite login or
the bot token (each test runs without either), but the code it brings runs with them later, as pulled code always
has. While everything is paper, the worst case is a bad paper day; that is why it ends when live trading starts.

### The evening report (built by itself)

`tools/evening_report.py` builds one short page after the close on every trading day: the verdict first, NIFTY's
day as a chart, the day's pattern (which came first, the low or the high; the range against its 20-day average; VIX;
sector flows and how many large stocks rose), the real paper result, the "if every signal had been traded" what-if,
and the next expiry days. Cron runs it through `deploy/crypto.sh` every 15 minutes; it builds once, between 15:50 and
23:00 IST, and on an expiry day it waits until 17:00 for the straddle replay. Prices are Yahoo's, delayed: the page
says so. Its pattern lines describe the day; they forecast nothing (STATUS.md: NIFTY's intraday direction has no edge).

    PYTHONPATH=. .venv/bin/python tools/evening_report.py --print   # see today's text now, write nothing
    PYTHONPATH=. .venv/bin/python tools/evening_report.py --force   # build today's again

It writes `state/reports/YYYY-MM-DD.json` and `state/dashboard/report.html` (the dashboard's REPORT link). The
Telegram alerts send its text, and send it again when you write `report` to the bot.

## State layout

```
state/                       gitignored — account data never goes to git
  KILL                       global kill switch (if present)
  paper/  live/
    book.json                trades, capital, marks — rewritten every cycle
    journal.jsonl            hash-chained audit log — append only
    paper_broker.json        paper only: simulated orders
    execution_policy.json    live only, optional: your signed autonomous policy
    KILL                     mode kill switch (circuit breakers write here)
  replays/<run-id>/replay/   one directory per replay run
  paper_fno/                 F&O paper book for strategy V (always under the repo's state/)
    journal.jsonl            hash-chained; the record — state is rebuilt from it every pass
    book.json                a readable snapshot of the journal, not the record
    master/YYYY-MM-DD.json   the day's first contract master, used by every pass that day
    KILL                     F&O-only kill switch
    runner.lock              one pass at a time
  fno_explore/               the intraday explorer's paper book (always under the repo's state/)
    journal.jsonl            hash-chained decisions: config generations, entries, exits, skips, halts
    ticks/YYYY-MM-DD.jsonl   each pass's index reading and open marks (observations, not the record)
    master/YYYY-MM-DD.json   the day's contract master, options and futures
    book.json  KILL  runner.lock
```

## Sources for the regulatory and broker notes

Broker and exchange rules change; these were the references when this was
written. Re-check them.

- Zerodha support — static IP for Kite Connect order placement:
  https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/static-ip
- Kite Connect fee revision thread: https://kite.trade/forum/discussion/comment/49630
- FYERS notice on the SEBI retail-algo framework from 1 April 2026 (static IP,
  daily 2FA, 10 orders/second): https://fyers.in/notice-board/new-sebi-framework-for-retail-algo-trading-from-april-01-2026/
- 5paisa on 2FA and audit-trail requirements: https://www.5paisa.com/news/sebi-tightens-algo-trading-rules-with-mandatory-2fa-and-audit-trails-from-april-1

The primary documents are SEBI's circular on safer retail participation in
algorithmic trading and NSE's implementation circulars. Read those, not a
summary, before going live.

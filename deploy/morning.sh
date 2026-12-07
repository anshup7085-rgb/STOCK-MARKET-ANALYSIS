#!/usr/bin/env bash
# The whole trading morning in one command, short enough to type on a phone:
# update the code, today's Zerodha login (by hand), then both paper runners.
#
#   deploy/morning.sh            # or just `morning`, once deploy/setup_server.sh has added the alias
#
# If the connection drops while it waits (a phone switching apps), type `morning`
# again: it returns to the same screen.
#
# The login's token goes from this script straight to the runners' tmux sessions:
# it is never shown, and never written to disk. Paper only.
set -euo pipefail

main() {   # parsed whole before it runs, so the pull below cannot change it mid-run
  local repo
  repo="$(cd "$(dirname "$0")/.." && pwd)"
  cd "$repo"
  git pull -q --ff-only 2>/dev/null || echo "(could not update the code; carrying on with what is here)"
  set -a
  # shellcheck disable=SC1090
  . "${NSE_TRADER_ENV:-$HOME/.config/nse-trader/env}"
  set +a
  eval "$(.venv/bin/python tools/kite_session.py --eval)"
  deploy/fno_day.sh "$@"
  # Yesterday's NSE files published after last night's evening run: catch them now, in the
  # background (the runners are already up), without the Kite login in its environment.
  mkdir -p logs
  env -u KITE_ACCESS_TOKEN -u KITE_API_KEY PYTHONPATH=. setsid nohup timeout 300 \
    .venv/bin/python tools/record_context.py >>"logs/context-$(date +%F).log" 2>&1 </dev/null &
  # After the close: save the minute history of every index contract expiring within 7 days (NIFTY,
  # SENSEX on Thursdays, the monthly ones), before Kite drops it at expiry (read-only; waits until 15:50).
  # SENSEX's Thursdays are the forward test of research/PREREGISTRATION_5.md: log in every Thursday, any time.
  PYTHONPATH=. setsid nohup timeout 43200 .venv/bin/python -u tools/save_expiring_options.py \
    >>"logs/options-save-$(date +%F).log" 2>&1 </dev/null &
  # SENSEX's Thursdays (and the monthly BANKNIFTY, FINNIFTY, MIDCPNIFTY days): the expiry-day straddle as a PAPER
  # trade at live prices, sold at the bid at 13:00, bought back at the ask (trading/fno/expiry_paper.py). Log in
  # before 13:00 for it; it does nothing on other days. No order is sent.
  PYTHONPATH=. setsid nohup timeout 43200 .venv/bin/python -u -m trading.fno.expiry_paper \
    >>"logs/expiry-paper-$(date +%F).log" 2>&1 </dev/null &
  # SENSEX's Thursdays: the live path in PRACTICE (trading/fno/rehearsal.py). At 13:00 a ticket appears on the
  # dashboard; type its line back within 3 minutes. It writes down the exact orders a live step would send and
  # fills them at live prices on paper. The code has no order call: nothing real can go out.
  PYTHONPATH=. setsid nohup timeout 43200 .venv/bin/python -u -m trading.fno.rehearsal \
    >>"logs/rehearsal-$(date +%F).log" 2>&1 </dev/null &
  # On an expiry day, before 15:15: the bid and ask actually quoted at the straddle's 13:00 entry and 15:15
  # square-off, the yardstick for the replay's assumed spread (read-only; does nothing on other days).
  PYTHONPATH=. setsid nohup timeout 43200 .venv/bin/python -u tools/sample_spreads.py \
    >>"logs/spreads-$(date +%F).log" 2>&1 </dev/null &
  # NIFTY 50 and INDIA VIX minute candles since 2015 (read-only): the first run fetches about eleven
  # years in a few minutes; later runs only the current year. Same login, for the same reason as below.
  PYTHONPATH=. setsid nohup timeout 1200 .venv/bin/python -u tools/index_minutes_download.py \
    >>"logs/index-minutes-$(date +%F).log" 2>&1 </dev/null &
  # Once: what this Kite app's historical API can fetch (counts and dates only, read-only). It
  # needs today's login; a second login could end the runners' one, so it rides on this one.
  if [ ! -e logs/kite-history-check.done ]; then
    PYTHONPATH=. setsid nohup timeout 600 .venv/bin/python tools/kite_history_check.py \
      >"logs/kite-history-check-$(date +%F).log" 2>&1 </dev/null &
  fi
  if [ -n "${TELEGRAM_CHAT_ID:-}" ] && ! pgrep -f "tools/telegram_alert.py --run" >/dev/null; then
    echo "Telegram alerts are not running (did the server restart?). Start them: $repo/deploy/telegram.sh"
  fi
  echo
  echo "All set. You can close this window and switch off your laptop or phone."
}

# On a phone, switching to the browser to log in drops the terminal, and the
# waiting login with it. So the login runs inside tmux: after a drop, typing
# `morning` again brings back the same waiting screen. It gives up after 30 min.
if [ -z "${TMUX:-}" ] && [ "${1:-}" != "--inside" ] && command -v tmux >/dev/null; then
  # If today's runners are already up, stop here: a second Kite login can end the token the running
  # ones use, and a login window still open is only counting down its last two minutes. A login
  # still waiting (a dropped phone, runners not yet started) is resumed below.
  running="$(tmux ls -F '#S' 2>/dev/null | grep -E '^fno-(explore|v)$' | tr '\n' ' ' || true)"
  if [ -n "$running" ]; then
    echo "Already running today: $running"
    echo "Nothing to do. A second login could cut off the running ones, so morning stops here."
    exit 0
  fi
  self="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
  exec tmux new-session -A -s login \
    "timeout --foreground 1800 $(printf '%q ' "$self" --inside "$@"); echo; echo 'This window closes in 2 minutes.'; sleep 120"
fi
[ "${1:-}" = "--inside" ] && shift
main "$@"

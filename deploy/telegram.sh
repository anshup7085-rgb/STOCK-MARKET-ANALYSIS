#!/usr/bin/env bash
# Telegram alerts for the practice ticket (tools/telegram_alert.py): the 13:00 ticket on SENSEX Thursdays, a
# reminder if `morning` has not run, and the day's practice result.
#
#   deploy/telegram.sh      # or `alerts`: once after each server restart, or when told a new version needs it
#
# It asks for the bot token (hidden as you paste it) and starts the alerts in the background; they run until the
# server restarts. The token stays in that one process's memory: never written to disk, never shown, never given
# to the Kite runners, and that process never gets the Kite login. First time: run the --setup step in TRADING.md.
set -uo pipefail
cd "$(dirname "$0")/.."
ENV_FILE="${NSE_TRADER_ENV:-$HOME/.config/nse-trader/env}"
chat="$(grep -E '^TELEGRAM_CHAT_ID=' "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d "\"' ")"
link="$(grep -E '^DASHBOARD_URL=' "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d "\"' ")"
if [ -z "$chat" ]; then
  echo "No TELEGRAM_CHAT_ID in $ENV_FILE yet. First run:"
  echo "  PYTHONPATH=. .venv/bin/python tools/telegram_alert.py --setup"
  exit 2
fi
read -rs -p "Telegram bot token (hidden as you paste it; then Enter): " tg || tg=""
echo
if [ -z "$tg" ]; then
  echo "No token, nothing started."
  exit 2
fi
pkill -f "tools/telegram_alert.py --run" 2>/dev/null && sleep 1
mkdir -p logs
(                                  # exported in a subshell, so the token is never on a command line
  unset KITE_ACCESS_TOKEN KITE_API_KEY
  export TELEGRAM_BOT_TOKEN="$tg" TELEGRAM_CHAT_ID="$chat" DASHBOARD_URL="$link" PYTHONPATH=.
  exec setsid nohup .venv/bin/python -u tools/telegram_alert.py --run >>logs/telegram.log 2>&1 </dev/null
) &
unset tg
sleep 4
if pgrep -f "tools/telegram_alert.py --run" >/dev/null; then
  echo "Telegram alerts are running. A 'Market Lab alerts are on' message should be on your phone now."
else
  echo "The alerts stopped at once. Why:"
  tail -3 logs/telegram.log
fi

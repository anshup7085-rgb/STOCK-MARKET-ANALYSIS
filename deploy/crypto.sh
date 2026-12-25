#!/usr/bin/env bash
# The crypto head's minute recorder (run_crypto.py live), in the background, around the clock. It also
# tops up the price history every hour and, just after midnight UTC (05:30 IST), writes the crypto
# brain's forecast and rebuilds the dashboard. Run by cron, it also runs the news lab's 15-minute tick.
# Public data only; it trades nothing.
#
#   deploy/crypto.sh                  # start it if it is not running
#   deploy/crypto.sh --install-cron   # once: keep it (and the dashboard) running after a reboot, and run
#                                     # the NIFTY brain by itself at 19:35 IST on weekdays (no login needed)
set -uo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
mkdir -p logs
if [ "${1:-}" = "--install-cron" ]; then
  block="# >>> market-lab >>>
@reboot sleep 90 && $REPO/deploy/crypto.sh >/dev/null 2>&1; $REPO/deploy/dashboard.sh >/dev/null 2>&1
*/15 * * * * $REPO/deploy/crypto.sh >/dev/null 2>&1
35 19 * * 1-5 cd $REPO && PYTHONPATH=. .venv/bin/python run_brain.py today --fetch >>logs/brain.log 2>&1; $REPO/deploy/dashboard.sh >/dev/null 2>&1
# <<< market-lab <<<"
  others="$(crontab -l 2>/dev/null | sed '/^# >>> market-lab >>>/,/^# <<< market-lab <<</d')"
  printf '%s\n%s\n' "$others" "$block" | sed '/./,$!d' | crontab -
  echo "cron installed: the crypto recorder is checked every 15 minutes and restarted after a reboot;"
  echo "the NIFTY brain runs by itself at 19:35 on weekdays (log: logs/brain.log)"
  crontab -l | sed -n '/^# >>> market-lab >>>/,/^# <<< market-lab <<</p' | sed 's/^/    /'
fi
# The news lab: collect and measure (run_news.py), every time cron calls this script (every 15 minutes),
# then rebuild the dashboard so it shows what was just collected (deploy/dashboard.sh also restarts a stopped
# dashboard server). Both run under time limits and in the background; a failure never stops the recorder below.
if [ ! -t 1 ]; then
  setsid nohup bash -c 'PYTHONPATH=. timeout 300 .venv/bin/python -u run_news.py tick >>logs/news.log 2>&1;
    timeout 240 deploy/dashboard.sh >>logs/dashboard-build.log 2>&1' </dev/null >/dev/null 2>&1 &
fi
# The expiry-day straddle, replayed from the option minutes saved on login days (trading/fno/straddle_replay.py),
# once the saver has finished; each expiry is written once.
if [ ! -t 1 ] && ! pgrep -f save_expiring_options >/dev/null; then
  PYTHONPATH=. setsid nohup timeout 600 .venv/bin/python -m trading.fno.straddle_replay >>logs/straddle-replay.log 2>&1 </dev/null &
fi
# The evening report (tools/evening_report.py): it decides for itself whether to build (a trading day, 15:50 to
# 23:00 IST, once a day; on an expiry day it waits until 17:00 for the replay above); the Telegram alerts send it.
if [ ! -t 1 ] && ! pgrep -f "tools/evening_report.py" >/dev/null; then
  PYTHONPATH=. setsid nohup timeout 300 .venv/bin/python tools/evening_report.py >>logs/evening-report.log 2>&1 </dev/null &
fi
# The code's own update (tools/autoupdate.py): it decides for itself (06:30 to 08:30 IST, only a commit whose tests
# pass, never under the paper runners or a login, never once live trading is switched on). Log: logs/update.log.
if [ ! -t 1 ] && ! pgrep -f "tools/autoupdate.py" >/dev/null; then
  PYTHONPATH=. setsid nohup timeout 3600 .venv/bin/python -u tools/autoupdate.py >>logs/update.log 2>&1 </dev/null &
fi
if pgrep -f "run_crypto.py live" >/dev/null; then
  [ -t 1 ] && echo "the crypto recorder is running:  tail -5 logs/crypto-live.log"
  exit 0
fi
if [ ! -d state/crypto/klines/BTCUSDT/1d ]; then
  echo "first, the price history (a few minutes):"
  PYTHONPATH=. .venv/bin/python run_crypto.py download || exit 1
fi
PYTHONPATH=. setsid nohup .venv/bin/python -u run_crypto.py live >>logs/crypto-live.log 2>&1 </dev/null &
echo "the crypto recorder started:  tail -5 logs/crypto-live.log"

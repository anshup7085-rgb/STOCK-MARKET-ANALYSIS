#!/usr/bin/env bash
# The whole trading morning in one command, short enough to type on a phone:
# update the code, today's Zerodha login (by hand), then both paper runners.
#
#   deploy/morning.sh            # or just `morning`, once deploy/setup_server.sh has added the alias
#
# No laptop: the dashboard's phone login does the same from a Telegram link (tools/kite_web.py,
# TRADING.md "Log in from the phone"). Both end in deploy/start_day.sh.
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
  deploy/start_day.sh "$@"                 # the runners and the day's jobs: shared with the phone login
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

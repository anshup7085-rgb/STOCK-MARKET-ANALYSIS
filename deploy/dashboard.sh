#!/usr/bin/env bash
# The dashboard: build the pages and serve them, never on the public internet.
#
#   deploy/dashboard.sh             # build the pages and serve them (again, if a server stopped)
#   deploy/dashboard.sh --restart   # the same, restarting the servers so new code takes effect
#
# It serves on two addresses:
#   127.0.0.1:8080   this server only. The Cloudflare tunnel carries it to your phone behind a Gmail login
#                    (deploy/PUBLIC_DASHBOARD.md); the server also checks the login itself
#                    (state/access/allowed_emails.txt), so nothing gets in without it.
#   Tailscale:8080   as before, if Tailscale is installed and connected.
# Cron calls this every 15 minutes (deploy/crypto.sh), so the pages stay current and a stopped server restarts.
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p logs state/dashboard
PYTHONPATH=. timeout 180 .venv/bin/python dashboard/build.py || exit 1
restart=0
[ "${1:-}" = "--restart" ] && restart=1

serve() {                                            # serve <address> <what it is for>
  local host="$1"
  if [ "$restart" = 1 ]; then pkill -f "dashboard/serve.py $host " 2>/dev/null && sleep 1; fi
  if pgrep -f "dashboard/serve.py $host " >/dev/null; then
    echo "already serving on $host:8080 ($2)"
    return
  fi
  PYTHONPATH=. setsid nohup .venv/bin/python dashboard/serve.py "$host" 8080 >>logs/dashboard.log 2>&1 </dev/null &
  sleep 1
  echo "serving on $host:8080 ($2)"
}

serve 127.0.0.1 "the Gmail login, through the Cloudflare tunnel"
if command -v tailscale >/dev/null; then
  ip="$(tailscale ip -4 2>/dev/null | head -1)"
  if [ -n "$ip" ]; then
    pkill -f "http.server 8080 --bind $ip" 2>/dev/null && sleep 1          # the plain file server of before 27 Nov
    serve "$ip" "Tailscale: http://$ip:8080"
  fi
fi
if ! grep -q "@" state/access/allowed_emails.txt 2>/dev/null; then
  echo "no Gmail address is allowed yet, so the login door stays shut: deploy/PUBLIC_DASHBOARD.md, step 5"
fi
if ! pgrep -x cloudflared >/dev/null; then
  echo "the Cloudflare tunnel is not running on this server yet: deploy/PUBLIC_DASHBOARD.md, steps 1 to 4"
fi

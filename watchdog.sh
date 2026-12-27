#!/bin/bash
# Shepherd Night Patrol watchdog: keep serve + loop alive on the Sprite.
# Start ONE watchdog (setsid, so an exec session ending cannot take it
# down); it relaunches whichever child died, inheriting this shell's
# environment (PINECONE_GATEWAY, BOX_GATEWAY, PATROL_COOLDOWN_S, ...).
#   setsid nohup bash watchdog.sh > data/watchdog.log 2>&1 < /dev/null &
# Stop everything with the bracket trick (plain "agent.py serve" would
# match the exec shell's own command line and kill the restart):
#   pkill -f "[w]atchdog.sh"; pkill -f "[a]gent.py serve"; pkill -f "[a]gent.py loop"
set -u
cd "$(dirname "$0")"
mkdir -p data
PORT="${PORT:-8080}"
CHECK_S="${WATCHDOG_CHECK_S:-30}"

start_serve() {
  setsid nohup python3 agent.py serve --port "$PORT" \
    > data/serve.log 2>&1 < /dev/null &
  echo "$(date -Is) watchdog: serve (re)started pid $!"
}
start_loop() {
  setsid nohup python3 agent.py loop > data/loop.log 2>&1 < /dev/null &
  echo "$(date -Is) watchdog: loop (re)started pid $!"
}

while true; do
  # Serve is healthy only if the process exists AND answers /healthz.
  # A stale body still counts as alive (data freshness is the loop's
  # job); no answer at all means restart it.
  if ! pgrep -f "[a]gent.py serve" > /dev/null \
     || ! python3 -c "
import sys, urllib.request
try:
    body = urllib.request.urlopen(
        'http://127.0.0.1:$PORT/healthz', timeout=5).read().decode()
    sys.exit(0 if body.startswith(('ok', 'stale')) else 1)
except Exception:
    sys.exit(1)"; then
    pkill -f "[a]gent.py serve" 2>/dev/null
    sleep 1
    start_serve
  fi
  if ! pgrep -f "[a]gent.py loop" > /dev/null; then
    start_loop
  fi
  sleep "$CHECK_S"
done

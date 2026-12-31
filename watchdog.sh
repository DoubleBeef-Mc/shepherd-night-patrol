#!/usr/bin/env bash
set -uo pipefail
while true; do
  if ! pgrep -f "agent.py" >/dev/null 2>&1; then
    ./run.sh --run-once
  fi
  sleep 300
done

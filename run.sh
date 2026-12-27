#!/bin/bash
# One-command start on the Sprite: first patrol round, then the watchdog
# keeps dashboard + resident loop alive (either one dying is relaunched).
set -e
cd "$(dirname "$0")"
mkdir -p data
python3 agent.py run || echo "First patrol round failed; loop will retry at the scheduled hour"
exec bash watchdog.sh

#!/bin/bash
# One-command start on the Sprite: first patrol round, then resident loop + dashboard
set -e
cd "$(dirname "$0")"
mkdir -p data
python3 agent.py run || echo "First patrol round failed; loop will retry at the scheduled hour"
python3 agent.py loop &
exec python3 agent.py serve --port "${PORT:-8080}"

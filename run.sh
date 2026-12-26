#!/bin/bash
# Sprite 上一键启动：先跑一轮巡逻，再常驻 loop + 主屏 serve
set -e
cd "$(dirname "$0")"
mkdir -p data
python3 agent.py run || echo "首轮巡逻失败，loop 会在固定时刻重试"
python3 agent.py loop &
exec python3 agent.py serve --port "${PORT:-8080}"

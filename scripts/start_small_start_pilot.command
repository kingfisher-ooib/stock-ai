#!/bin/zsh
set -eu
cd /Users/yuki/dev/stock-pj
exec .venv/bin/python scripts/run_small_start_pilot_web.py

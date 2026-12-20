#!/bin/zsh
# Verification-only entry point. It does not alter the production capture path.
set -eu
readonly REPOSITORY="/Users/yuki/dev/stock-pj"
readonly PYTHON="$REPOSITORY/.venv/bin/python"
exec "$PYTHON" "$REPOSITORY/scripts/verify_marketspeed_visitor.py" \
  --output-root "$REPOSITORY/data/visitor-experiment" \
  observe \
  --sessions "$REPOSITORY/config/marketspeed-visitor-observation-sessions-2026-12-v1.json"

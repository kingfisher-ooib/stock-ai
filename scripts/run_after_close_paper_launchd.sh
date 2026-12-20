#!/bin/zsh
# Candidate runner only.  It is inert until the user explicitly installs the
# accompanying LaunchAgent template into ~/Library/LaunchAgents.
set -euo pipefail

readonly REPOSITORY="/Users/yuki/dev/stock-pj"
readonly PYTHON="${REPOSITORY}/.venv/bin/python"
readonly RUNNER="${REPOSITORY}/scripts/run_after_close_paper_rehearsal.py"

[[ -x "${PYTHON}" && -f "${RUNNER}" ]] || exit 2
exec "${PYTHON}" "${RUNNER}" --evidence-root "${REPOSITORY}/data/after-close-paper" --run-id "scheduled-synthetic-rehearsal"

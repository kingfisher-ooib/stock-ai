#!/usr/bin/env python3
"""Print a read-only, fail-closed summary of an existing market preflight."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from stock_ai.paper_loop.market_gate_diagnostics import MarketGateDiagnosticError, summarize_blocked_market_preflight


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = summarize_blocked_market_preflight(args.preflight)
    except MarketGateDiagnosticError as exc:
        print(json.dumps({"status": "DIAGNOSTIC_FAILED", "reason": str(exc), "authorized_runs": 0, "pnl_runs": 0}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

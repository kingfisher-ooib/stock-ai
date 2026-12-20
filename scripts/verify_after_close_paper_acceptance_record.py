#!/usr/bin/env python3
"""Verify a saved after-close acceptance record against the current sources."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from stock_ai.paper_loop.acceptance_records import AcceptanceRecordError, verify_acceptance_record


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("--repository-root", type=Path, default=ROOT)
    args = parser.parse_args()
    try:
        result = verify_acceptance_record(args.record, repository_root=args.repository_root)
    except AcceptanceRecordError as exc:
        print(json.dumps({"status": "INVALID", "reason": str(exc), "orders_sent": 0, "broker_adapter_calls": 0}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "VERIFIED" else 3


if __name__ == "__main__":
    raise SystemExit(main())

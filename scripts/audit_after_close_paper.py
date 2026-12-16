#!/usr/bin/env python3
"""Read-only verification of after-close paper evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from stock_ai.paper_loop.audit import AuditError, audit_evidence
from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.ledger import EventLedger, LedgerError


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit after-close paper evidence without changing it")
    parser.add_argument("--evidence-root", type=Path, default=Path("data/after-close-paper"))
    args = parser.parse_args()
    try:
        required = (
            args.evidence_root,
            args.evidence_root / "events" / "synthetic",
            args.evidence_root / "checkpoints" / "synthetic",
            args.evidence_root / "locks",
        )
        if any(not path.is_dir() or path.is_symlink() for path in required):
            raise AuditError("evidence root is not initialized; audit does not create it")
        ledger = EventLedger(args.evidence_root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
        result = audit_evidence(ledger).document()
    except (AuditError, LedgerError) as exc:
        print(json.dumps({"status": "AUDIT_FAILED", "reason": str(exc), "orders_sent": 0, "broker_adapter_calls": 0}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

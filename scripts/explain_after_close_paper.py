#!/usr/bin/env python3
"""Optionally append a local-Ollama explanation to frozen synthetic evidence."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from stock_ai.paper_loop.audit import audit_evidence
from stock_ai.paper_loop.checkpoints import publish_dashboard_checkpoint
from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.explanation_records import append_local_explanation
from stock_ai.paper_loop.ledger import EventLedger


def main() -> int:
    parser = argparse.ArgumentParser(description="Append explanation only; never change a paper decision")
    parser.add_argument("--model-digest", required=True, help="SHA-256 of the locally installed Ollama model")
    parser.add_argument("--evidence-root", type=Path, default=Path("data/after-close-paper"))
    parser.add_argument("--run-id", default="local-ai-explanation")
    args = parser.parse_args()
    ledger = EventLedger(args.evidence_root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    event = append_local_explanation(
        ledger, model_digest=args.model_digest,
        recorded_at=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        run_id=args.run_id,
    )
    publish_dashboard_checkpoint(ledger, trade_date=event.trade_date, run_id=args.run_id)
    audit = audit_evidence(ledger)
    print(f"event_type: {event.event_type}")
    print(f"decision_sha256: {event.payload['decision_sha256']}")
    print(f"audit_status: {audit.status}")
    print("orders_sent: 0")
    print("broker_adapter_calls: 0")
    return 0 if audit.status == "VERIFIED" else 2


if __name__ == "__main__":
    raise SystemExit(main())

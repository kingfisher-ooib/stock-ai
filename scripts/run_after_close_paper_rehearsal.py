#!/usr/bin/env python3
"""Create only synthetic evidence for the after-close dashboard rehearsal."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from stock_ai.paper_loop.audit import audit_evidence
from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.rehearsal import run_synthetic_rehearsal


def main() -> int:
    parser = argparse.ArgumentParser(description="Run synthetic after-close paper rehearsal")
    parser.add_argument("--evidence-root", type=Path, default=Path("data/after-close-paper"))
    parser.add_argument(
        "--trade-date",
        default=datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat(),
        help="ISO date used only as the synthetic rehearsal session label",
    )
    parser.add_argument("--policy", type=Path, default=Path("config/after-close-paper-v1.json"))
    parser.add_argument("--run-id", default="synthetic-rehearsal")
    args = parser.parse_args()
    result = run_synthetic_rehearsal(
        evidence_root=args.evidence_root,
        trade_date=args.trade_date,
        policy_path=args.policy,
        run_id=args.run_id,
    )
    audit = audit_evidence(EventLedger(
        args.evidence_root, experiment_id="after-close-paper-v1",
        mode=RunMode.SYNTHETIC_REHEARSAL,
    ))
    if audit.status != "VERIFIED":
        raise SystemExit(f"synthetic rehearsal evidence is not verified: {audit.status}")
    print("synthetic rehearsal completed")
    print(f"events: {len(result.published.events)}")
    print(f"checkpoint: {result.checkpoint_path}")
    print("orders_sent: 0")
    print("broker_adapter_calls: 0")
    print("market_data_used: false")
    print(f"audit_status: {audit.status}")
    print(f"replay_sha256: {audit.replay_sha256}")
    print(f"semantic_outcome_sha256: {result.require_expected_semantic_outcome()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import pytest

from stock_ai.paper_loop.analysis import AnalysisError, analyze_synthetic_ledger
from stock_ai.paper_loop.contracts import EventEnvelope, RunMode
from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.rehearsal import run_synthetic_rehearsal


def test_fixed_synthetic_analysis_is_exploratory_and_insufficient_until_30_closes(tmp_path):
    root = tmp_path / "evidence"
    run_synthetic_rehearsal(
        evidence_root=root, trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z",
    )
    analysis = analyze_synthetic_ledger(EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL))
    assert analysis.status == "INSUFFICIENT_SAMPLE"
    assert analysis.research_state == "EXPLORATORY"
    assert analysis.modeled_closed_positions == analysis.wins == 1
    assert analysis.losses == analysis.breakeven == 0
    assert analysis.total_modeled_pnl_yen == analysis.cohorts["signals"][0].total_modeled_pnl_yen
    assert analysis.cohorts["signals"][0].label == "A+C"
    assert analysis.cohorts["exit_reason"][0].label == "TIME_EXIT"


def test_analysis_rejects_close_without_traceable_order_exit_chain(tmp_path):
    root = tmp_path / "evidence"
    ledger = EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    ledger.append(EventEnvelope(
        event_id="close-only", event_type="MODEL_CLOSED", mode=RunMode.SYNTHETIC_REHEARSAL,
        trade_date="2026-12-16", sequence=1, stage="MODEL_CLOSE", idempotency_key="close-only",
        recorded_at="2026-12-16T07:05:00Z", policy_sha256="a" * 64,
        source_manifest_sha256="a" * 64, input_sha256="a" * 64,
        payload={"schema": "stock-ai-after-close-model-close-1", "synthetic": True,
                 "symbol": "1475", "synthetic_modeled_pnl_yen": "1"},
    ), run_id="analysis-test")
    with pytest.raises(AnalysisError, match="traced exit"):
        analyze_synthetic_ledger(ledger)

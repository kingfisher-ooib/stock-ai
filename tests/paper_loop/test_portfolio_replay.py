from __future__ import annotations

from decimal import Decimal

import pytest

from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.portfolio_replay import PortfolioReplayError, replay_synthetic_portfolio
from stock_ai.paper_loop.rehearsal import run_synthetic_rehearsal
from stock_ai.paper_loop.settlement import SettlementError, append_cash_settlement


def test_portfolio_replay_keeps_closed_sale_proceeds_unsettled(tmp_path):
    root = tmp_path / "evidence"
    run_synthetic_rehearsal(
        evidence_root=root, trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z",
    )
    state = replay_synthetic_portfolio(EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL))
    assert state.positions == state.pending_orders == {}
    assert state.reserved_cash_yen == Decimal("0")
    assert state.cash_book_yen == Decimal("95998.000")
    assert state.unsettled_proceeds_yen == Decimal("4197.9000")
    assert state.available_cash_yen == state.cash_book_yen
    assert state.realized_modeled_pnl_yen == Decimal("195.9000")


def test_portfolio_replay_rejects_non_decimal_initial_cash(tmp_path):
    ledger = EventLedger(tmp_path / "evidence", experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    with pytest.raises(PortfolioReplayError, match="initial_cash"):
        replay_synthetic_portfolio(ledger, initial_cash_yen="100000")  # type: ignore[arg-type]


def test_settlement_requires_evidence_and_releases_only_replayed_unsettled_proceeds(tmp_path):
    root = tmp_path / "evidence"
    run_synthetic_rehearsal(
        evidence_root=root, trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z",
    )
    ledger = EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    last = ledger.scan().events[-1]
    settled = append_cash_settlement(
        ledger=ledger, trade_date="2026-12-19", amount_yen=Decimal("4197.9000"),
        availability_evidence_id="synthetic-session-20261219", availability_evidence_sha256="b" * 64,
        policy_sha256=last.policy_sha256, source_manifest_sha256=last.source_manifest_sha256,
        recorded_at="2026-12-19T07:05:00Z", run_id="settlement-test",
    )
    assert settled is not None and settled.event_type == "CASH_SETTLED"
    state = replay_synthetic_portfolio(ledger)
    assert state.unsettled_proceeds_yen == 0
    assert state.available_cash_yen == Decimal("100195.9000")
    with pytest.raises(SettlementError, match="exceeds"):
        append_cash_settlement(
            ledger=ledger, trade_date="2026-12-20", amount_yen=Decimal("1"),
            availability_evidence_id="synthetic-session-20261220", availability_evidence_sha256="b" * 64,
            policy_sha256=last.policy_sha256, source_manifest_sha256=last.source_manifest_sha256,
            recorded_at="2026-12-20T07:05:00Z", run_id="settlement-test",
        )

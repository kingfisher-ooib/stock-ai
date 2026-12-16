from dataclasses import replace
from decimal import Decimal

import pytest

from stock_ai.paper_loop.contracts import EventEnvelope, RunMode
from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.orchestrator import plan_synthetic_day, publish_synthetic_plan
from stock_ai.paper_loop.policy import load_policy_config
from stock_ai.paper_loop.portfolio import EntryTerms
from stock_ai.paper_loop.readiness import SyntheticReadiness, SyntheticSource
from stock_ai.paper_loop.recovery import (
    ChainCheckpoint,
    RecoveryError,
    create_chain_checkpoint,
    replay_snapshot,
    replay_state_machine,
    validate_chain_checkpoint,
)
from stock_ai.paper_loop.selection import ConfirmedBar, SymbolHistory
from stock_ai.paper_loop.state_machine import PaperState


POLICY = load_policy_config("config/after-close-paper-v1.json")
SHA_A = "a" * 64
SHA_B = "b" * 64


def _ledger_with_event(tmp_path) -> EventLedger:
    bars = tuple(
        ConfirmedBar(Decimal(101 + index), Decimal(99 + index), Decimal(100 + index), 100)
        for index in range(61)
    )
    bars = bars[:-1] + (ConfirmedBar(Decimal("201"), Decimal("199"), Decimal("200"), 300),)
    plan = plan_synthetic_day(
        trade_date="2026-12-15",
        readiness=SyntheticReadiness("fixture", SHA_A, (SyntheticSource("bars", SHA_B, True),)),
        histories=[SymbolHistory("1475", bars, True, True)],
        entry_terms_by_symbol={"1475": EntryTerms("1475", Decimal("200"), Decimal("2"), 10, "basis", True)},
        policy=POLICY, policy_sha256=SHA_A, source_manifest_sha256=SHA_B,
        available_cash_yen=Decimal("100000"), open_positions=0, pending_open_count=0,
    )
    ledger = EventLedger(tmp_path / "ledger", experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    publish_synthetic_plan(plan, ledger=ledger, recorded_at="2026-12-15T07:05:00Z", run_id="run")
    return ledger


def test_checkpoint_is_accepted_only_after_full_replay(tmp_path) -> None:
    ledger = _ledger_with_event(tmp_path)
    checkpoint = create_chain_checkpoint(ledger)

    replay = validate_chain_checkpoint(ledger, checkpoint)
    assert replay.event_count == 1
    assert replay.event_type_counts == {"ORDER_INTENT": 1}


@pytest.mark.parametrize(
    "change",
    [
        {"event_count": 999},
        {"tail_hash": "f" * 64},
        {"next_sequence": 999},
        {"event_type_counts": {"NO_TRADE": 1}},
        {"replay_sha256": "e" * 64},
        {"schema": "other"},
    ],
)
def test_tampered_checkpoint_is_never_trusted(tmp_path, change: dict[str, object]) -> None:
    ledger = _ledger_with_event(tmp_path)
    checkpoint = replace(create_chain_checkpoint(ledger), **change)

    with pytest.raises(RecoveryError):
        validate_chain_checkpoint(ledger, checkpoint)


def test_replay_rejects_snapshot_metadata_disagreement(tmp_path) -> None:
    ledger = _ledger_with_event(tmp_path)
    snapshot = ledger.scan()
    broken = replace(snapshot, next_sequence=999)
    with pytest.raises(RecoveryError, match="metadata"):
        replay_snapshot(broken)


def test_checkpoint_and_summary_are_immutable(tmp_path) -> None:
    checkpoint = create_chain_checkpoint(_ledger_with_event(tmp_path))
    with pytest.raises(Exception):
        checkpoint.event_type_counts["NO_TRADE"] = 1  # type: ignore[index]


def test_state_replay_keeps_pending_open_and_rejects_illegal_close(tmp_path) -> None:
    ledger = _ledger_with_event(tmp_path)
    assert replay_state_machine(ledger.scan()).symbol_states == {"1475": PaperState.PENDING_OPEN}
    first = ledger.scan().events[0]
    invalid = EventEnvelope(
        event_id="bad-close", event_type="MODEL_CLOSED", mode=RunMode.SYNTHETIC_REHEARSAL,
        trade_date="2026-12-16", sequence=2, stage="MODEL_CLOSE", idempotency_key="bad-close",
        recorded_at="2026-12-16T07:05:00Z", parent_event_sha256=first.record_hash,
        expected_parent_event_sha256=first.record_hash, policy_sha256=SHA_A,
        source_manifest_sha256=SHA_B, input_sha256="c" * 64,
        payload={"symbol": "1475", "synthetic": True},
    )
    ledger.append(invalid, run_id="bad")
    with pytest.raises(RecoveryError, match="illegal state transition"):
        replay_state_machine(ledger.scan())
    with pytest.raises(RecoveryError, match="illegal state transition"):
        create_chain_checkpoint(ledger)

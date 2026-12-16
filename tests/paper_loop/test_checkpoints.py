from __future__ import annotations

import json

import pytest

from stock_ai.paper_loop.checkpoints import (
    CheckpointError,
    build_dashboard_checkpoint,
    load_dashboard_checkpoint,
    publish_dashboard_checkpoint,
)
from stock_ai.paper_loop.contracts import EventEnvelope, RunMode
from stock_ai.paper_loop.ledger import EventLedger


SHA = "a" * 64


def event(*, sequence: int, parent: str | None, event_id: str) -> EventEnvelope:
    return EventEnvelope(
        schema="stock-ai-after-close-event-1",
        event_id=event_id,
        event_type="NO_TRADE",
        experiment_id="after-close-paper-v1",
        mode=RunMode.SYNTHETIC_REHEARSAL,
        trade_date="2026-12-16",
        sequence=sequence,
        stage="decision",
        idempotency_key=f"key-{event_id}",
        recorded_at="2026-12-16T16:00:00Z",
        parent_event_sha256=parent,
        expected_parent_event_sha256=parent,
        policy_sha256=SHA,
        source_manifest_sha256=SHA,
        input_sha256=SHA,
        payload={"reason": "synthetic"},
    )


def ledger(tmp_path) -> EventLedger:
    return EventLedger(
        tmp_path / "evidence",
        experiment_id="after-close-paper-v1",
        mode=RunMode.SYNTHETIC_REHEARSAL,
    )


def test_checkpoint_is_replay_verified_immutable_and_idempotent(tmp_path):
    value = ledger(tmp_path)
    first = event(sequence=1, parent=None, event_id="first")
    value.append(first, run_id="checkpoint-test")

    path, published = publish_dashboard_checkpoint(
        value, trade_date="2026-12-16", run_id="checkpoint-test"
    )
    assert path.relative_to(value.checkpoints_root).as_posix() == "2026-12-16/00000000000000000001-checkpoint.json"
    assert published.event_count == 1
    assert published.tail_hash == first.record_hash
    assert load_dashboard_checkpoint(path) == published

    retry_path, retry = publish_dashboard_checkpoint(
        value, trade_date="2026-12-16", run_id="checkpoint-retry"
    )
    assert retry_path == path
    assert retry == published


def test_checkpoint_is_rejected_when_ledger_advances_after_publication(tmp_path):
    value = ledger(tmp_path)
    first = event(sequence=1, parent=None, event_id="first")
    value.append(first, run_id="checkpoint-test")
    _, saved = publish_dashboard_checkpoint(
        value, trade_date="2026-12-16", run_id="checkpoint-test"
    )
    second = event(sequence=2, parent=first.record_hash, event_id="second")
    value.append(second, run_id="checkpoint-test")
    current = build_dashboard_checkpoint(value, trade_date="2026-12-16")
    assert current != saved
    assert current.event_count == 2


def test_checkpoint_loader_rejects_tampering(tmp_path):
    value = ledger(tmp_path)
    path, _ = publish_dashboard_checkpoint(
        value, trade_date="2026-12-16", run_id="checkpoint-test"
    )
    document = json.loads(path.read_text())
    document["event_count"] = 2
    path.write_text(json.dumps(document))
    with pytest.raises(CheckpointError, match="next_sequence"):
        load_dashboard_checkpoint(path)


def test_checkpoint_rejects_invalid_trade_date(tmp_path):
    with pytest.raises(CheckpointError):
        build_dashboard_checkpoint(ledger(tmp_path), trade_date="2026/12/16")

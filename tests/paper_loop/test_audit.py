from __future__ import annotations

import pytest

from stock_ai.paper_loop.audit import AuditError, audit_evidence
from stock_ai.paper_loop.contracts import EventEnvelope, RunMode
from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.rehearsal import run_synthetic_rehearsal


def test_read_only_audit_verifies_chain_state_machine_and_checkpoint(tmp_path):
    root = tmp_path / "evidence"
    run_synthetic_rehearsal(
        evidence_root=root, trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z",
    )
    result = audit_evidence(EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL))
    assert result.status == result.dashboard_checkpoint_status == "VERIFIED"
    assert result.event_count == 4
    assert result.symbol_states == {"1475": "CLOSED"}
    assert result.dashboard_checkpoint_count == 1
    assert result.policy_sha256
    assert result.source_manifest_sha256


def test_audit_script_has_no_market_broker_or_gui_adapter():
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    script = (root / "scripts/audit_after_close_paper.py").read_text()
    for forbidden in ("MARKETSPEED", "osascript", "requests.", "selenium", "broker_adapter("):
        assert forbidden not in script


def test_audit_rejects_chain_valid_event_without_explicit_synthetic_declaration(tmp_path):
    root = tmp_path / "evidence"
    run_synthetic_rehearsal(
        evidence_root=root, trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z",
    )
    ledger = EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    snapshot = ledger.scan()
    ledger.append(
        EventEnvelope(
            event_id="audit-non-synthetic", event_type="NO_TRADE",
            mode=RunMode.SYNTHETIC_REHEARSAL, trade_date="2026-12-17",
            sequence=snapshot.next_sequence, stage="SELECTION", idempotency_key="audit-non-synthetic-key",
            recorded_at="2026-12-17T07:05:00Z", parent_event_sha256=snapshot.tail_hash,
            expected_parent_event_sha256=snapshot.tail_hash, policy_sha256="a" * 64,
            source_manifest_sha256="b" * 64, input_sha256="c" * 64,
            payload={"synthetic": False},
        ),
        run_id="audit-test",
    )
    with pytest.raises(AuditError, match="payload.synthetic=true"):
        audit_evidence(ledger)


def test_audit_rejects_chain_valid_event_with_a_mixed_policy_hash(tmp_path):
    root = tmp_path / "evidence"
    run_synthetic_rehearsal(
        evidence_root=root, trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z",
    )
    ledger = EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    snapshot = ledger.scan()
    ledger.append(
        EventEnvelope(
            event_id="audit-mixed-policy", event_type="NO_TRADE",
            mode=RunMode.SYNTHETIC_REHEARSAL, trade_date="2026-12-17",
            sequence=snapshot.next_sequence, stage="SELECTION", idempotency_key="audit-mixed-policy-key",
            recorded_at="2026-12-17T07:05:00Z", parent_event_sha256=snapshot.tail_hash,
            expected_parent_event_sha256=snapshot.tail_hash, policy_sha256="f" * 64,
            source_manifest_sha256=snapshot.events[0].source_manifest_sha256, input_sha256="c" * 64,
            payload={"synthetic": True},
        ),
        run_id="audit-test",
    )
    with pytest.raises(AuditError, match="mixes policy"):
        audit_evidence(ledger)

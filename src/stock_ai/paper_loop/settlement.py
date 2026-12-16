"""Explicit release of modeled sale proceeds after certified settlement evidence."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from .contracts import EventEnvelope, RunMode, canonical_json_bytes, make_idempotency_key, sha256_hex
from .ledger import EventLedger
from .portfolio_replay import replay_synthetic_portfolio


class SettlementError(ValueError):
    """Raised when unsettled modeled cash lacks certified availability evidence."""


def append_cash_settlement(
    *, ledger: EventLedger, trade_date: str, amount_yen: Decimal,
    availability_evidence_id: str, availability_evidence_sha256: str,
    policy_sha256: str, source_manifest_sha256: str, recorded_at: str, run_id: str,
) -> EventEnvelope | None:
    """Release only evidenced proceeds; this never infers the next JPX session."""
    if not isinstance(ledger, EventLedger) or ledger.mode is not RunMode.SYNTHETIC_REHEARSAL:
        raise SettlementError("synthetic ledger is required")
    try:
        date.fromisoformat(trade_date)
    except (TypeError, ValueError) as exc:
        raise SettlementError("trade_date must be ISO date") from exc
    if not isinstance(amount_yen, Decimal) or not amount_yen.is_finite() or amount_yen <= 0:
        raise SettlementError("amount_yen must be positive finite Decimal")
    if not isinstance(availability_evidence_id, str) or not availability_evidence_id:
        raise SettlementError("availability evidence ID is required")
    if not all(isinstance(value, str) and len(value) == 64 and set(value) <= set("0123456789abcdef") for value in (availability_evidence_sha256, policy_sha256, source_manifest_sha256)):
        raise SettlementError("evidence and manifest hashes must be lowercase SHA-256")
    payload = {
        "schema": "stock-ai-after-close-cash-settlement-1", "synthetic": True,
        "amount_yen": str(amount_yen), "available_on": trade_date,
        "availability_evidence_id": availability_evidence_id,
        "availability_evidence_sha256": availability_evidence_sha256,
    }
    input_sha256 = sha256_hex(canonical_json_bytes(payload))
    key = make_idempotency_key(
        experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL,
        trade_date=trade_date, stage="CASH_SETTLEMENT", subject_id=availability_evidence_id,
    )
    with ledger.acquire_run_lock(run_id=run_id):
        snapshot = ledger.scan()
        existing = next((event for event in snapshot.events if event.idempotency_key == key), None)
        if existing is not None:
            if existing.input_sha256 != input_sha256:
                raise SettlementError("cash settlement idempotency conflict")
            return existing
        state = replay_synthetic_portfolio(ledger)
        if amount_yen > state.unsettled_proceeds_yen:
            raise SettlementError("cash settlement exceeds replayed unsettled proceeds")
        event = EventEnvelope(
            event_id=f"cash-settlement-{input_sha256[:16]}", event_type="CASH_SETTLED",
            mode=RunMode.SYNTHETIC_REHEARSAL, trade_date=trade_date,
            sequence=snapshot.next_sequence, stage="CASH_SETTLEMENT", idempotency_key=key,
            recorded_at=recorded_at, parent_event_sha256=snapshot.tail_hash,
            expected_parent_event_sha256=snapshot.tail_hash, policy_sha256=policy_sha256,
            source_manifest_sha256=source_manifest_sha256, input_sha256=input_sha256, payload=payload,
        )
        return ledger.append_locked(event)

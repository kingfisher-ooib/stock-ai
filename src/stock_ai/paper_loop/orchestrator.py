"""Synthetic-only daily decision planning before append-only publication."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import re
from typing import Any, Mapping, Sequence

from .contracts import RunMode, canonical_json_bytes, make_idempotency_key, sha256_hex
from .contracts import EventEnvelope
from .ledger import EventLedger, LedgerSnapshot
from .policy import AfterClosePaperPolicy
from .portfolio import EntryTerms, OrderIntent, create_order_intent
from .readiness import SyntheticReadiness, require_run_readiness
from .selection import SelectionResult, SymbolHistory, select_candidates


class OrchestrationError(ValueError):
    """Raised when a daily decision cannot be planned from fixed inputs."""


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class PlannedDecision:
    event_type: str
    stage: str
    subject_id: str
    idempotency_key: str
    input_sha256: str
    payload: Mapping[str, object]


@dataclass(frozen=True)
class SyntheticDecisionPlan:
    trade_date: str
    readiness_sha256: str
    selection: tuple[SelectionResult, ...]
    decisions: tuple[PlannedDecision, ...]
    plan_sha256: str


@dataclass(frozen=True)
class PublishedSyntheticPlan:
    plan_sha256: str
    events: tuple[EventEnvelope, ...]


def _sha256(value: Mapping[str, Any]) -> str:
    return sha256_hex(canonical_json_bytes(value))


def _decimal_text(value: Decimal) -> str:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise OrchestrationError("event decimal values must be finite Decimal")
    return str(value)


def _decision(
    *, trade_date: str, stage: str, subject_id: str, event_type: str, payload: Mapping[str, object]
) -> PlannedDecision:
    input_sha256 = _sha256({"stage": stage, "subject_id": subject_id, "payload": payload})
    return PlannedDecision(
        event_type=event_type,
        stage=stage,
        subject_id=subject_id,
        idempotency_key=make_idempotency_key(
            experiment_id="after-close-paper-v1",
            mode=RunMode.SYNTHETIC_REHEARSAL,
            trade_date=trade_date,
            stage=stage,
            subject_id=subject_id,
        ),
        input_sha256=input_sha256,
        payload=payload,
    )


def plan_synthetic_day(
    *,
    trade_date: str,
    readiness: SyntheticReadiness,
    histories: Sequence[SymbolHistory],
    entry_terms_by_symbol: Mapping[str, EntryTerms],
    policy: AfterClosePaperPolicy,
    policy_sha256: str,
    source_manifest_sha256: str,
    available_cash_yen: Decimal,
    open_positions: int,
    pending_open_count: int,
) -> SyntheticDecisionPlan:
    """Produce deterministic synthetic events without I/O, orders, or model fills."""
    require_run_readiness(RunMode.SYNTHETIC_REHEARSAL, readiness)
    if type(trade_date) is not str:
        raise OrchestrationError("trade_date must be ISO formatted")
    try:
        date.fromisoformat(trade_date)
    except ValueError as exc:
        raise OrchestrationError("trade_date must be ISO formatted") from exc
    for name, value in (
        ("policy_sha256", policy_sha256),
        ("source_manifest_sha256", source_manifest_sha256),
    ):
        if type(value) is not str or _SHA256_RE.fullmatch(value) is None:
            raise OrchestrationError(f"{name} must be lowercase SHA-256 hex")
    if not isinstance(entry_terms_by_symbol, Mapping):
        raise OrchestrationError("entry_terms_by_symbol must be a mapping")
    candidates = select_candidates(
        histories,
        policy=policy,
        open_positions=open_positions,
        pending_open_count=pending_open_count,
    )
    decisions: list[PlannedDecision] = []
    if not candidates:
        decisions.append(
            _decision(
                trade_date=trade_date,
                stage="SELECTION",
                subject_id="portfolio",
                event_type="NO_TRADE",
                payload={
                    "schema": "stock-ai-after-close-selection-1",
                    "candidate_count": 0,
                    "synthetic": True,
                    "readiness_sha256": readiness.readiness_sha256,
                    "policy_sha256": policy_sha256,
                    "source_manifest_sha256": source_manifest_sha256,
                },
            )
        )
    remaining_cash = available_cash_yen
    for candidate in candidates:
        terms = entry_terms_by_symbol.get(candidate.symbol)
        if not isinstance(terms, EntryTerms) or terms.symbol != candidate.symbol:
            raise OrchestrationError("every selected symbol requires matching certified entry terms")
        intent = create_order_intent(terms, policy=policy, available_cash_yen=remaining_cash)
        if intent is None:
            decisions.append(
                _decision(
                    trade_date=trade_date,
                    stage="INTENT_FREEZE",
                    subject_id=candidate.symbol,
                    event_type="CANCELLED_SIZE",
                    payload={
                        "schema": "stock-ai-after-close-order-intent-1",
                        "symbol": candidate.symbol,
                        "reason": "CANCELLED_SIZE",
                        "synthetic": True,
                        "policy_sha256": policy_sha256,
                        "source_manifest_sha256": source_manifest_sha256,
                    },
                )
            )
            continue
        remaining_cash -= intent.reserved_cash_yen
        decisions.append(
            _decision(
                trade_date=trade_date,
                stage="INTENT_FREEZE",
                subject_id=candidate.symbol,
                event_type="ORDER_INTENT",
                payload=_intent_payload(
                    intent, candidate, readiness, policy_sha256, source_manifest_sha256
                ),
            )
        )
    plan_document = {
        "trade_date": trade_date,
        "readiness_sha256": readiness.readiness_sha256,
        "decisions": [
            {
                "event_type": item.event_type,
                "stage": item.stage,
                "subject_id": item.subject_id,
                "idempotency_key": item.idempotency_key,
                "input_sha256": item.input_sha256,
                "payload": item.payload,
            }
            for item in decisions
        ],
    }
    return SyntheticDecisionPlan(
        trade_date=trade_date,
        readiness_sha256=readiness.readiness_sha256,
        selection=candidates,
        decisions=tuple(decisions),
        plan_sha256=_sha256(plan_document),
    )


def _intent_payload(
    intent: OrderIntent,
    candidate: SelectionResult,
    readiness: SyntheticReadiness,
    policy_sha256: str,
    source_manifest_sha256: str,
) -> Mapping[str, object]:
    return {
        "schema": "stock-ai-after-close-order-intent-1",
        "symbol": intent.symbol,
        "quantity": intent.quantity,
        "lot_size": intent.lot_size,
        "lot_basis_id": intent.lot_basis_id,
        "buy_limit_yen": _decimal_text(intent.buy_limit_yen),
        "stop_reference_yen": _decimal_text(intent.stop_reference_yen),
        "one_way_impact_bps": _decimal_text(intent.one_way_impact_bps),
        "fee_per_side_yen": _decimal_text(intent.fee_per_side_yen),
        "reserved_cash_yen": _decimal_text(intent.reserved_cash_yen),
        "signals": list(candidate.signals),
        "prior20_volume_ratio": _decimal_text(candidate.prior20_volume_ratio),
        "turnover_yen": _decimal_text(candidate.turnover_yen),
        "readiness_sha256": readiness.readiness_sha256,
        "policy_sha256": policy_sha256,
        "source_manifest_sha256": source_manifest_sha256,
        "synthetic": True,
    }


def publish_synthetic_plan(
    plan: SyntheticDecisionPlan,
    *,
    ledger: EventLedger,
    recorded_at: str,
    run_id: str,
) -> PublishedSyntheticPlan:
    """Append a plan in stage order under one ledger lock, safely replaying it."""
    if not isinstance(plan, SyntheticDecisionPlan):
        raise OrchestrationError("plan must be SyntheticDecisionPlan")
    if not isinstance(ledger, EventLedger) or ledger.mode is not RunMode.SYNTHETIC_REHEARSAL:
        raise OrchestrationError("synthetic EventLedger is required")
    events: list[EventEnvelope] = []
    with ledger.acquire_run_lock(run_id=run_id):
        for decision in plan.decisions:
            snapshot: LedgerSnapshot = ledger.scan()
            existing = next(
                (
                    event
                    for event in snapshot.events
                    if event.idempotency_key == decision.idempotency_key
                ),
                None,
            )
            if existing is not None:
                if existing.input_sha256 != decision.input_sha256:
                    raise OrchestrationError("existing event conflicts with planned input")
                events.append(existing)
                continue
            payload = decision.payload
            event_id = f"{decision.stage.lower()}-{decision.subject_id}-{decision.input_sha256[:16]}"
            event = EventEnvelope(
                event_id=event_id,
                event_type=decision.event_type,
                mode=RunMode.SYNTHETIC_REHEARSAL,
                trade_date=plan.trade_date,
                sequence=snapshot.next_sequence,
                stage=decision.stage,
                idempotency_key=decision.idempotency_key,
                recorded_at=recorded_at,
                parent_event_sha256=snapshot.tail_hash,
                expected_parent_event_sha256=snapshot.tail_hash,
                policy_sha256=payload["policy_sha256"],  # type: ignore[arg-type]
                source_manifest_sha256=payload["source_manifest_sha256"],  # type: ignore[arg-type]
                input_sha256=decision.input_sha256,
                payload=payload,
            )
            events.append(ledger.append_locked(event))
    return PublishedSyntheticPlan(plan_sha256=plan.plan_sha256, events=tuple(events))

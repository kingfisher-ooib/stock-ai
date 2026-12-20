"""Deterministic, local-only synthetic rehearsal for the dashboard bootstrap."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from .checkpoints import DashboardCheckpoint, publish_dashboard_checkpoint
from .accounting import CertifiedDistributions, calculate_close, calculate_entry
from .contracts import EventEnvelope, RunMode, canonical_json_bytes, make_idempotency_key, sha256_hex
from .ledger import EventLedger
from .orchestrator import PublishedSyntheticPlan, SyntheticDecisionPlan, plan_synthetic_day, publish_synthetic_plan
from .policy import AfterClosePaperPolicy, get_policy_sha256, load_policy_config
from .portfolio import (
    EntryTerms,
    OpenObservation,
    create_exit_intent,
    create_order_intent,
    model_close,
    model_fill,
)
from .readiness import SyntheticReadiness, SyntheticSource
from .selection import ConfirmedBar, SymbolHistory


SYNTHETIC_FIXTURE_ID = "built-in-after-close-rehearsal-v1"
EXPECTED_SYNTHETIC_OUTCOME_SHA256 = "306af191681b5fb2b1cb0c063be2c0c3fc281425bd8824c3eb9cdf1afb7d5700"


@dataclass(frozen=True)
class SyntheticRehearsalResult:
    fixture_sha256: str
    source_manifest_sha256: str
    plan: SyntheticDecisionPlan
    published: PublishedSyntheticPlan
    lifecycle_events: tuple[EventEnvelope, ...]
    checkpoint_path: Path
    checkpoint: DashboardCheckpoint

    @property
    def semantic_outcome_sha256(self) -> str:
        """Date-independent fingerprint of the fixed fixture's business result."""
        selected = [
            {"symbol": item.symbol, "signals": list(item.signals),
             "prior20_volume_ratio": None if item.prior20_volume_ratio is None else str(item.prior20_volume_ratio),
             "turnover_yen": None if item.turnover_yen is None else str(item.turnover_yen)}
            for item in self.plan.selection if item.eligible
        ]
        lifecycle = [
            {"event_type": event.event_type, "payload": {
                key: event.payload[key] for key in (
                    "symbol", "quantity", "reference_open_yen", "modeled_effective_price_yen",
                    "entry_cash_yen", "net_exit_cash_yen", "synthetic_modeled_pnl_yen",
                ) if key in event.payload
            }}
            for event in self.lifecycle_events
        ]
        return sha256_hex(canonical_json_bytes({"fixture_sha256": self.fixture_sha256, "selected": selected, "lifecycle": lifecycle}))

    def require_expected_semantic_outcome(self) -> str:
        actual = self.semantic_outcome_sha256
        if actual != EXPECTED_SYNTHETIC_OUTCOME_SHA256:
            raise ValueError("fixed synthetic fixture semantic outcome changed")
        return actual


def _bars(*, selected: bool) -> tuple[ConfirmedBar, ...]:
    values = [
        ConfirmedBar(
            high=Decimal(101 + index), low=Decimal(99 + index),
            close=Decimal(100 + index), volume=100,
        )
        for index in range(61)
    ]
    # The last complete bar is deliberately artificial.  Only 1475 clears the
    # fixed prior-20 volume rule; it proves an ORDER_INTENT path without using
    # a price, volume, or signal from a market source.
    values[-1] = ConfirmedBar(
        high=Decimal("201"), low=Decimal("199"), close=Decimal("200"),
        volume=300 if selected else 149,
    )
    return tuple(values)


def _fixture_document() -> dict[str, Any]:
    histories = []
    for symbol in ("1475", "1306", "1321", "1346", "2558"):
        histories.append(
            {
                "symbol": symbol,
                "bars": [
                    {
                        "high": str(bar.high), "low": str(bar.low),
                        "close": str(bar.close), "volume": bar.volume,
                    }
                    for bar in _bars(selected=symbol == "1475")
                ],
            }
        )
    return {
        "schema": "stock-ai-after-close-synthetic-fixture-1",
        "fixture_id": SYNTHETIC_FIXTURE_ID,
        "synthetic": True,
        "histories": histories,
    }


def run_synthetic_rehearsal(
    *,
    evidence_root: str | Path,
    trade_date: str,
    policy_path: str | Path = "config/after-close-paper-v1.json",
    recorded_at: str | None = None,
    run_id: str = "synthetic-rehearsal",
) -> SyntheticRehearsalResult:
    """Publish one synthetic-only ORDER_INTENT/NO_TRADE rehearsal and checkpoint.

    This function has no network, broker, GUI, or market-data adapter.  The
    deterministic fixture is explicitly marked synthetic in every source and
    event it creates.
    """
    date.fromisoformat(trade_date)
    policy = load_policy_config(policy_path)
    policy_sha256 = get_policy_sha256(policy_path)
    fixture = _fixture_document()
    fixture_sha256 = sha256_hex(canonical_json_bytes(fixture))
    source_manifest_sha256 = sha256_hex(
        canonical_json_bytes(
            {
                "schema": "stock-ai-after-close-synthetic-source-manifest-1",
                "fixture_id": SYNTHETIC_FIXTURE_ID,
                "fixture_sha256": fixture_sha256,
                "producer": "paper_loop.rehearsal",
                "market_data_used": False,
                "broker_adapter_calls": 0,
            }
        )
    )
    readiness = SyntheticReadiness(
        fixture_id=SYNTHETIC_FIXTURE_ID,
        fixture_sha256=fixture_sha256,
        sources=(SyntheticSource("built-in-synthetic-bars", fixture_sha256, True),),
    )
    histories = tuple(
        SymbolHistory(symbol, _bars(selected=symbol == "1475"), True, True)
        for symbol in policy.allowed_symbols
    )
    terms = {
        "1475": EntryTerms("1475", Decimal("200"), Decimal("2"), 10, "synthetic-lot-v1", True)
    }
    plan = plan_synthetic_day(
        trade_date=trade_date,
        readiness=readiness,
        histories=histories,
        entry_terms_by_symbol=terms,
        policy=policy,
        policy_sha256=policy_sha256,
        source_manifest_sha256=source_manifest_sha256,
        available_cash_yen=policy.initial_cash_yen,
        open_positions=0,
        pending_open_count=0,
    )
    ledger = EventLedger(
        evidence_root,
        experiment_id="after-close-paper-v1",
        mode=RunMode.SYNTHETIC_REHEARSAL,
    )
    timestamp = recorded_at or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    published = publish_synthetic_plan(plan, ledger=ledger, recorded_at=timestamp, run_id=run_id)
    lifecycle_events = _publish_synthetic_lifecycle(
        ledger=ledger,
        policy=policy,
        policy_sha256=policy_sha256,
        source_manifest_sha256=source_manifest_sha256,
        fixture_sha256=fixture_sha256,
        trade_date=trade_date,
        recorded_at=timestamp,
        run_id=run_id,
    )
    checkpoint_path, checkpoint = publish_dashboard_checkpoint(
        ledger, trade_date=trade_date, run_id=run_id
    )
    return SyntheticRehearsalResult(
        fixture_sha256=fixture_sha256,
        source_manifest_sha256=source_manifest_sha256,
        plan=plan,
        published=published,
        lifecycle_events=lifecycle_events,
        checkpoint_path=checkpoint_path,
        checkpoint=checkpoint,
    )


def _synthetic_open(price: Decimal) -> OpenObservation:
    return OpenObservation(
        symbol="1475", reference_open_yen=price, halted=False,
        tick_size_yen=Decimal("0.1"), lower_limit_yen=Decimal("180"),
        upper_limit_yen=Decimal("220"), lot_basis_id="synthetic-lot-v1", terms_certified=True,
    )


def _append_lifecycle_event(
    *, ledger: EventLedger, trade_date: str, stage: str, event_type: str,
    payload: dict[str, Any], policy_sha256: str, source_manifest_sha256: str,
    recorded_at: str,
) -> EventEnvelope:
    input_sha256 = sha256_hex(canonical_json_bytes({"stage": stage, "payload": payload}))
    key = make_idempotency_key(
        experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL,
        trade_date=trade_date, stage=stage, subject_id="1475",
    )
    snapshot = ledger.scan()
    existing = next((event for event in snapshot.events if event.idempotency_key == key), None)
    if existing is not None:
        if existing.input_sha256 != input_sha256:
            raise ValueError("synthetic lifecycle input conflicts with existing evidence")
        return existing
    event = EventEnvelope(
        event_id=f"{stage.lower()}-1475-{input_sha256[:16]}", event_type=event_type,
        mode=RunMode.SYNTHETIC_REHEARSAL, trade_date=trade_date,
        sequence=snapshot.next_sequence, stage=stage, idempotency_key=key,
        recorded_at=recorded_at, parent_event_sha256=snapshot.tail_hash,
        expected_parent_event_sha256=snapshot.tail_hash, policy_sha256=policy_sha256,
        source_manifest_sha256=source_manifest_sha256, input_sha256=input_sha256,
        payload=payload,
    )
    return ledger.append_locked(event)


def _publish_synthetic_lifecycle(
    *, ledger: EventLedger, policy: AfterClosePaperPolicy, policy_sha256: str,
    source_manifest_sha256: str, fixture_sha256: str, trade_date: str,
    recorded_at: str, run_id: str,
) -> tuple[EventEnvelope, ...]:
    """Add a fixed fill/exit/close sequence using only the built-in fixture."""
    next_date = (date.fromisoformat(trade_date) + timedelta(days=1)).isoformat()
    close_date = (date.fromisoformat(trade_date) + timedelta(days=2)).isoformat()
    terms = EntryTerms("1475", Decimal("200"), Decimal("2"), 10, "synthetic-lot-v1", True)
    intent = create_order_intent(terms, policy=policy, available_cash_yen=policy.initial_cash_yen)
    if intent is None:
        raise ValueError("fixed synthetic fixture must create an order intent")
    fill = model_fill(intent, _synthetic_open(Decimal("200")))
    if fill.modeled_effective_price_yen is None:
        raise ValueError("fixed synthetic fixture must produce a model fill")
    entry = calculate_entry(
        modeled_entry_price=fill.modeled_effective_price_yen,
        quantity=intent.quantity, entry_fee_yen=intent.fee_per_side_yen,
    )
    exit_intent = create_exit_intent(
        symbol=intent.symbol, quantity=intent.quantity, lot_basis_id=intent.lot_basis_id,
        stop_reference_yen=intent.stop_reference_yen, close_yen=Decimal("205"),
        sma20_yen=Decimal("200"), holding_sessions=policy.max_holding_sessions, policy=policy,
    )
    if exit_intent is None:
        raise ValueError("fixed synthetic fixture must create an exit intent")
    close = model_close(exit_intent, _synthetic_open(Decimal("210")))
    if close.modeled_effective_price_yen is None:
        raise ValueError("fixed synthetic fixture must produce a model close")
    accounting = calculate_close(
        entry, modeled_exit_price=close.modeled_effective_price_yen,
        quantity=intent.quantity, exit_fee_yen=exit_intent.fee_per_side_yen,
        certified_distributions=CertifiedDistributions(
            amount_yen=Decimal("0"), evidence_id="synthetic-no-distribution-v1",
            evidence_sha256=fixture_sha256,
        ),
    )
    common = {"synthetic": True, "symbol": "1475", "lot_basis_id": intent.lot_basis_id}
    with ledger.acquire_run_lock(run_id=run_id):
        filled = _append_lifecycle_event(
            ledger=ledger, trade_date=next_date, stage="MODEL_OPEN", event_type="MODEL_FILLED",
            payload={**common, "schema": "stock-ai-after-close-model-fill-1",
                "quantity": intent.quantity, "reference_open_yen": str(fill.reference_open_yen),
                "modeled_effective_price_yen": str(fill.modeled_effective_price_yen),
                "entry_cash_yen": str(entry.entry_cash_yen)}, policy_sha256=policy_sha256,
            source_manifest_sha256=source_manifest_sha256, recorded_at=recorded_at,
        )
        exiting = _append_lifecycle_event(
            ledger=ledger, trade_date=next_date, stage="EXIT_FREEZE", event_type="EXIT_INTENT",
            payload={**common, "schema": "stock-ai-after-close-exit-intent-1", "quantity": intent.quantity,
                "reason": exit_intent.reason.value, "stop_reference_yen": str(exit_intent.stop_reference_yen)},
            policy_sha256=policy_sha256, source_manifest_sha256=source_manifest_sha256, recorded_at=recorded_at,
        )
        closed = _append_lifecycle_event(
            ledger=ledger, trade_date=close_date, stage="MODEL_CLOSE", event_type="MODEL_CLOSED",
            payload={**common, "schema": "stock-ai-after-close-model-close-1", "quantity": intent.quantity,
                "reference_open_yen": str(close.reference_open_yen),
                "modeled_effective_price_yen": str(close.modeled_effective_price_yen),
                "entry_cash_yen": str(entry.entry_cash_yen), "net_exit_cash_yen": str(accounting.net_exit_cash_yen),
                "synthetic_modeled_pnl_yen": str(accounting.realized_modeled_pnl_yen),
                "distribution_evidence_id": accounting.distribution_evidence_id,
                "distribution_evidence_sha256": accounting.distribution_evidence_sha256},
            policy_sha256=policy_sha256, source_manifest_sha256=source_manifest_sha256, recorded_at=recorded_at,
        )
    return (filled, exiting, closed)

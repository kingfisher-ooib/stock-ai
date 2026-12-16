"""Append-only optional local-AI explanations for already frozen synthetic decisions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .ai_explainer import (
    AIExplanation,
    CandidateForExplanation,
    DecisionSnapshot,
    NoDecisionExplanation,
    request_local_explanation,
)
from .contracts import EventEnvelope, RunMode, canonical_json_bytes, make_idempotency_key, sha256_hex
from .ledger import EventLedger, LedgerConflict


class ExplanationRecordError(ValueError):
    """Raised when frozen synthetic evidence cannot be explained safely."""


@dataclass(frozen=True)
class FrozenDecision:
    snapshot: DecisionSnapshot
    policy_sha256: str
    source_manifest_sha256: str
    trade_date: str


def frozen_decision(ledger: EventLedger) -> FrozenDecision:
    if not isinstance(ledger, EventLedger) or ledger.mode is not RunMode.SYNTHETIC_REHEARSAL:
        raise ExplanationRecordError("synthetic ledger is required")
    intents = [event for event in ledger.scan().events if event.event_type == "ORDER_INTENT"]
    if not intents:
        raise ExplanationRecordError("no frozen ORDER_INTENT exists")
    policies = {event.policy_sha256 for event in intents}
    manifests = {event.source_manifest_sha256 for event in intents}
    if len(policies) != 1 or len(manifests) != 1:
        raise ExplanationRecordError("ORDER_INTENT evidence mixes fixed inputs")
    candidates: list[CandidateForExplanation] = []
    for event in intents:
        payload = event.payload
        if payload.get("synthetic") is not True:
            raise ExplanationRecordError("ORDER_INTENT is not explicit synthetic evidence")
        signals = payload.get("signals")
        if not isinstance(signals, tuple):
            raise ExplanationRecordError("ORDER_INTENT signals are invalid")
        candidates.append(CandidateForExplanation(
            str(payload.get("symbol", "")), signals,
            str(payload.get("prior20_volume_ratio", "")), str(payload.get("turnover_yen", "")),
        ))
    candidates.sort(key=lambda item: item.symbol)
    identity = {
        "schema": "stock-ai-after-close-frozen-decision-1",
        "order_intent_hashes": sorted(event.record_hash for event in intents),
        "candidates": [item.document() for item in candidates],
    }
    return FrozenDecision(
        DecisionSnapshot(sha256_hex(canonical_json_bytes(identity)), tuple(candidates)),
        next(iter(policies)), next(iter(manifests)), max(event.trade_date for event in intents),
    )


def append_local_explanation(
    ledger: EventLedger, *, model_digest: str, recorded_at: str, run_id: str,
    transport: Callable[[bytes], bytes] | None = None,
) -> EventEnvelope:
    """Record explanation text only; Python's decision snapshot stays immutable."""
    frozen = frozen_decision(ledger)
    kwargs = {} if transport is None else {"transport": transport}
    result = request_local_explanation(frozen.snapshot, model_digest=model_digest, **kwargs)
    if isinstance(result, AIExplanation):
        event_type = "AI_EXPLANATION"
        payload = {
            "schema": "stock-ai-after-close-ai-explanation-1", "synthetic": True,
            "decision_sha256": result.decision_sha256, "model": result.model,
            "model_digest": result.model_digest, "summary": result.summary,
            "candidate_notes": [
                {"symbol": note.symbol, "explanation": note.explanation, "risks": list(note.risks)}
                for note in result.candidate_notes
            ], "counterexamples": list(result.counterexamples),
            "next_version_hypotheses": list(result.next_version_hypotheses),
        }
    elif isinstance(result, NoDecisionExplanation):
        event_type = "NO_DECISION_EXPLANATION"
        payload = {"schema": "stock-ai-after-close-no-decision-explanation-1", "synthetic": True,
                   "decision_sha256": result.decision_sha256, "reason_code": result.reason_code}
    else:  # pragma: no cover - defensive boundary against a changed client
        raise ExplanationRecordError("local AI returned an unsupported result")
    input_sha256 = sha256_hex(canonical_json_bytes(payload))
    key = make_idempotency_key(experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL,
                               trade_date=frozen.trade_date, stage="LOCAL_AI_EXPLANATION",
                               subject_id=frozen.snapshot.decision_sha256)
    with ledger.acquire_run_lock(run_id=run_id):
        snapshot = ledger.scan()
        existing = next((event for event in snapshot.events if event.idempotency_key == key), None)
        if existing is not None:
            if existing.input_sha256 != input_sha256:
                raise ExplanationRecordError("existing explanation conflicts with frozen decision")
            return existing
        event = EventEnvelope(
            event_id=f"local-ai-{input_sha256[:16]}", event_type=event_type,
            mode=RunMode.SYNTHETIC_REHEARSAL, trade_date=frozen.trade_date,
            sequence=snapshot.next_sequence, stage="LOCAL_AI_EXPLANATION", idempotency_key=key,
            recorded_at=recorded_at, parent_event_sha256=snapshot.tail_hash,
            expected_parent_event_sha256=snapshot.tail_hash, policy_sha256=frozen.policy_sha256,
            source_manifest_sha256=frozen.source_manifest_sha256, input_sha256=input_sha256, payload=payload,
        )
        try:
            return ledger.append_locked(event)
        except LedgerConflict as exc:
            raise ExplanationRecordError(str(exc)) from exc

"""Replay validation for ledger-derived checkpoints; never trusts checkpoint state alone."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .contracts import canonical_json_bytes, sha256_hex
from .ledger import EventLedger, LedgerSnapshot
from .state_machine import PaperState, StateTransitionError, TransitionEvent, transition


class RecoveryError(ValueError):
    """Raised when a checkpoint differs from deterministic event replay."""


_KNOWN_EVENT_TYPES = frozenset(
    {
        "NO_TRADE",
        "ORDER_INTENT",
        "CANCELLED_SIZE",
        "MODEL_FILLED",
        "CANCELLED_GAP",
        "CANCELLED_EVENT",
        "EXIT_INTENT",
        "MODEL_CLOSED",
        "POSITION_EVENT_BLOCKED",
        "RESOLUTION",
        "CASH_SETTLED",
        "AI_EXPLANATION",
        "NO_DECISION_EXPLANATION",
    }
)


@dataclass(frozen=True)
class ReplaySummary:
    event_count: int
    tail_hash: str | None
    next_sequence: int
    event_type_counts: Mapping[str, int]
    replay_sha256: str


@dataclass(frozen=True)
class ChainCheckpoint:
    schema: str
    event_count: int
    tail_hash: str | None
    next_sequence: int
    event_type_counts: Mapping[str, int]
    replay_sha256: str


@dataclass(frozen=True)
class StateReplay:
    """The current state of each symbol after replaying only legal transitions."""

    symbol_states: Mapping[str, PaperState]


def replay_snapshot(snapshot: LedgerSnapshot) -> ReplaySummary:
    if not isinstance(snapshot, LedgerSnapshot):
        raise RecoveryError("snapshot must be LedgerSnapshot")
    counts: dict[str, int] = {}
    prior_sequence = 0
    prior_hash: str | None = None
    for event in snapshot.events:
        if event.sequence != prior_sequence + 1:
            raise RecoveryError("replay sequence is not contiguous")
        if event.parent_event_sha256 != prior_hash:
            raise RecoveryError("replay parent hash mismatch")
        if event.expected_parent_event_sha256 != prior_hash:
            raise RecoveryError("replay CAS hash mismatch")
        if event.event_type not in _KNOWN_EVENT_TYPES:
            raise RecoveryError(f"unknown event type in replay: {event.event_type}")
        counts[event.event_type] = counts.get(event.event_type, 0) + 1
        prior_sequence = event.sequence
        prior_hash = event.record_hash
    if snapshot.tail_hash != prior_hash or snapshot.next_sequence != prior_sequence + 1:
        raise RecoveryError("ledger snapshot metadata disagrees with replay")
    document = {
        "schema": "stock-ai-after-close-replay-1",
        "event_count": len(snapshot.events),
        "tail_hash": prior_hash,
        "next_sequence": prior_sequence + 1,
        "event_type_counts": dict(sorted(counts.items())),
        "event_hashes": [event.record_hash for event in snapshot.events],
    }
    return ReplaySummary(
        event_count=len(snapshot.events),
        tail_hash=prior_hash,
        next_sequence=prior_sequence + 1,
        event_type_counts=MappingProxyType(dict(sorted(counts.items()))),
        replay_sha256=sha256_hex(canonical_json_bytes(document)),
    )


def replay_state_machine(snapshot: LedgerSnapshot) -> StateReplay:
    """Fail closed if a ledger's per-symbol events violate the registered FSM."""
    if not isinstance(snapshot, LedgerSnapshot):
        raise RecoveryError("snapshot must be LedgerSnapshot")
    states: dict[str, PaperState] = {}
    for envelope in snapshot.events:
        if envelope.event_type in {"NO_TRADE", "CASH_SETTLED", "AI_EXPLANATION", "NO_DECISION_EXPLANATION"}:
            continue
        try:
            event = TransitionEvent(envelope.event_type)
        except ValueError as exc:
            raise RecoveryError(f"event type has no state-machine transition: {envelope.event_type}") from exc
        symbol = envelope.payload.get("symbol")
        if not isinstance(symbol, str) or not symbol:
            raise RecoveryError(f"state-machine event lacks symbol: {envelope.event_type}")
        current = states.get(symbol, PaperState.INITIAL)
        resolution_target = None
        if event is TransitionEvent.RESOLUTION:
            raw_target = envelope.payload.get("resolution_target")
            try:
                resolution_target = PaperState(raw_target)
            except (TypeError, ValueError) as exc:
                raise RecoveryError("RESOLUTION lacks valid resolution_target") from exc
        try:
            states[symbol] = transition(current, event, resolution_target)
        except StateTransitionError as exc:
            raise RecoveryError(
                f"illegal state transition for {symbol}: {current.value} + {event.value}"
            ) from exc
    return StateReplay(symbol_states=MappingProxyType(dict(sorted(states.items()))))


def create_chain_checkpoint(ledger: EventLedger) -> ChainCheckpoint:
    if not isinstance(ledger, EventLedger):
        raise RecoveryError("ledger must be EventLedger")
    snapshot = ledger.scan()
    replay = replay_snapshot(snapshot)
    replay_state_machine(snapshot)
    return ChainCheckpoint(
        schema="stock-ai-after-close-checkpoint-1",
        event_count=replay.event_count,
        tail_hash=replay.tail_hash,
        next_sequence=replay.next_sequence,
        event_type_counts=replay.event_type_counts,
        replay_sha256=replay.replay_sha256,
    )


def validate_chain_checkpoint(
    ledger: EventLedger, checkpoint: ChainCheckpoint
) -> ReplaySummary:
    """Recompute all evidence before accepting a checkpoint as a recovery point."""
    if not isinstance(ledger, EventLedger) or not isinstance(checkpoint, ChainCheckpoint):
        raise RecoveryError("ledger and ChainCheckpoint are required")
    if checkpoint.schema != "stock-ai-after-close-checkpoint-1":
        raise RecoveryError("invalid checkpoint schema")
    replay = replay_snapshot(ledger.scan())
    if (
        checkpoint.event_count != replay.event_count
        or checkpoint.tail_hash != replay.tail_hash
        or checkpoint.next_sequence != replay.next_sequence
        or dict(checkpoint.event_type_counts) != dict(replay.event_type_counts)
        or checkpoint.replay_sha256 != replay.replay_sha256
    ):
        raise RecoveryError("CHECKPOINT_MISMATCH")
    return replay

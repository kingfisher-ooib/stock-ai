"""Immutable, replay-verified dashboard checkpoints for the paper loop."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from .contracts import ContractValidationError, canonical_json_bytes, parse_strict_json_object, sha256_hex
from .ledger import EventLedger, LedgerConflict
from .recovery import RecoveryError, create_chain_checkpoint, validate_chain_checkpoint


class CheckpointError(ValueError):
    """Raised for an invalid, mismatched, or non-immutable checkpoint."""


_SCHEMA = "stock-ai-after-close-dashboard-checkpoint-1"
_FIELDS = frozenset(
    {
        "schema",
        "experiment_id",
        "mode",
        "trade_date",
        "event_count",
        "tail_hash",
        "next_sequence",
        "event_type_counts",
        "replay_sha256",
        "checkpoint_sha256",
    }
)


@dataclass(frozen=True)
class DashboardCheckpoint:
    schema: str
    experiment_id: str
    mode: str
    trade_date: str
    event_count: int
    tail_hash: str | None
    next_sequence: int
    event_type_counts: Mapping[str, int]
    replay_sha256: str
    checkpoint_sha256: str

    def _without_hash(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "experiment_id": self.experiment_id,
            "mode": self.mode,
            "trade_date": self.trade_date,
            "event_count": self.event_count,
            "tail_hash": self.tail_hash,
            "next_sequence": self.next_sequence,
            "event_type_counts": dict(sorted(self.event_type_counts.items())),
            "replay_sha256": self.replay_sha256,
        }

    def to_document(self) -> dict[str, Any]:
        document = self._without_hash()
        document["checkpoint_sha256"] = self.checkpoint_sha256
        return document

    def to_json_bytes(self) -> bytes:
        return canonical_json_bytes(self.to_document())


def _require_sha(value: object, name: str, *, allow_none: bool = False) -> str | None:
    if allow_none and value is None:
        return None
    if not isinstance(value, str) or len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise CheckpointError(f"{name} must be a lowercase SHA-256")
    return value


def _from_document(document: Mapping[str, Any]) -> DashboardCheckpoint:
    if set(document) != _FIELDS:
        raise CheckpointError("checkpoint fields do not match schema")
    try:
        date.fromisoformat(document["trade_date"])
    except (TypeError, ValueError) as exc:
        raise CheckpointError("trade_date must be ISO date") from exc
    counts = document["event_type_counts"]
    if not isinstance(counts, dict) or any(
        not isinstance(key, str) or not isinstance(value, int) or isinstance(value, bool) or value < 1
        for key, value in counts.items()
    ):
        raise CheckpointError("event_type_counts must contain positive integer counts")
    checkpoint = DashboardCheckpoint(
        schema=document["schema"],
        experiment_id=document["experiment_id"],
        mode=document["mode"],
        trade_date=document["trade_date"],
        event_count=document["event_count"],
        tail_hash=_require_sha(document["tail_hash"], "tail_hash", allow_none=True),
        next_sequence=document["next_sequence"],
        event_type_counts=dict(sorted(counts.items())),
        replay_sha256=_require_sha(document["replay_sha256"], "replay_sha256"),
        checkpoint_sha256=_require_sha(document["checkpoint_sha256"], "checkpoint_sha256"),
    )
    if checkpoint.schema != _SCHEMA or checkpoint.experiment_id != "after-close-paper-v1":
        raise CheckpointError("unsupported checkpoint identity")
    if checkpoint.mode not in {"SYNTHETIC_REHEARSAL", "MARKET_OBSERVATION"}:
        raise CheckpointError("unsupported checkpoint mode")
    if not isinstance(checkpoint.event_count, int) or isinstance(checkpoint.event_count, bool) or checkpoint.event_count < 0:
        raise CheckpointError("event_count must be non-negative integer")
    if not isinstance(checkpoint.next_sequence, int) or checkpoint.next_sequence != checkpoint.event_count + 1:
        raise CheckpointError("next_sequence must equal event_count + 1")
    if sum(checkpoint.event_type_counts.values()) != checkpoint.event_count:
        raise CheckpointError("event type count total does not match event_count")
    if checkpoint.event_count == 0 and (checkpoint.tail_hash is not None or checkpoint.event_type_counts):
        raise CheckpointError("empty checkpoint must have no tail or event counts")
    if checkpoint.event_count > 0 and checkpoint.tail_hash is None:
        raise CheckpointError("non-empty checkpoint requires tail hash")
    if sha256_hex(canonical_json_bytes(checkpoint._without_hash())) != checkpoint.checkpoint_sha256:
        raise CheckpointError("checkpoint SHA mismatch")
    return checkpoint


def build_dashboard_checkpoint(ledger: EventLedger, *, trade_date: str) -> DashboardCheckpoint:
    """Recompute the event chain before materializing a dashboard read model."""
    if not isinstance(ledger, EventLedger):
        raise CheckpointError("ledger must be EventLedger")
    try:
        date.fromisoformat(trade_date)
        chain = create_chain_checkpoint(ledger)
        validate_chain_checkpoint(ledger, chain)
    except (RecoveryError, ValueError) as exc:
        raise CheckpointError(f"replay validation failed: {exc}") from exc
    payload = {
        "schema": _SCHEMA,
        "experiment_id": ledger.experiment_id,
        "mode": ledger.mode.value,
        "trade_date": trade_date,
        "event_count": chain.event_count,
        "tail_hash": chain.tail_hash,
        "next_sequence": chain.next_sequence,
        "event_type_counts": dict(chain.event_type_counts),
        "replay_sha256": chain.replay_sha256,
    }
    return _from_document(
        dict(payload, checkpoint_sha256=sha256_hex(canonical_json_bytes(payload)))
    )


def publish_dashboard_checkpoint(
    ledger: EventLedger, *, trade_date: str, run_id: str
) -> tuple[Path, DashboardCheckpoint]:
    """Create one immutable checkpoint; exact retry returns the existing one."""
    with ledger.acquire_run_lock(run_id=run_id):
        checkpoint = build_dashboard_checkpoint(ledger, trade_date=trade_date)
        filename = f"{checkpoint.event_count:020d}-checkpoint.json"
        path = ledger.checkpoints_root / trade_date / filename
        try:
            written = ledger.publish_checkpoint_locked(
                trade_date=trade_date, filename=filename, data=checkpoint.to_json_bytes()
            )
            return written, checkpoint
        except LedgerConflict:
            try:
                existing = load_dashboard_checkpoint(path)
            except (OSError, ContractValidationError, CheckpointError) as exc:
                raise CheckpointError("existing checkpoint is invalid") from exc
            if existing != checkpoint:
                raise CheckpointError("checkpoint path collision has different content")
            return path, existing


def load_dashboard_checkpoint(path: str | Path) -> DashboardCheckpoint:
    target = Path(path)
    if target.is_symlink() or not target.is_file():
        raise CheckpointError("checkpoint must be a regular file")
    try:
        document = parse_strict_json_object(target.read_bytes())
    except (OSError, ContractValidationError) as exc:
        raise CheckpointError(f"unable to read checkpoint: {exc}") from exc
    return _from_document(document)

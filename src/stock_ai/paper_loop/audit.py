"""Read-only evidence audit for the after-close paper loop."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from .checkpoints import CheckpointError, build_dashboard_checkpoint, load_dashboard_checkpoint
from .contracts import RunMode
from .ledger import EventLedger
from .recovery import RecoveryError, replay_snapshot, replay_state_machine


class AuditError(ValueError):
    """Raised when evidence cannot be inspected without trusting it."""


@dataclass(frozen=True)
class EvidenceAudit:
    status: str
    event_count: int
    replay_sha256: str
    symbol_states: Mapping[str, str]
    dashboard_checkpoint_status: str
    dashboard_checkpoint_count: int
    policy_sha256: str | None
    source_manifest_sha256: str | None

    def document(self) -> dict[str, object]:
        return {
            "schema": "stock-ai-after-close-evidence-audit-1",
            "status": self.status,
            "event_count": self.event_count,
            "replay_sha256": self.replay_sha256,
            "symbol_states": dict(self.symbol_states),
            "dashboard_checkpoint_status": self.dashboard_checkpoint_status,
            "dashboard_checkpoint_count": self.dashboard_checkpoint_count,
            "policy_sha256": self.policy_sha256,
            "source_manifest_sha256": self.source_manifest_sha256,
            "orders_sent": 0,
            "broker_adapter_calls": 0,
        }


def _checkpoint_paths(ledger: EventLedger) -> list[Path]:
    paths: list[Path] = []
    for path in ledger.checkpoints_root.rglob("*"):
        if path.is_symlink():
            raise AuditError("checkpoint symlink is forbidden")
        if path.is_dir() or path.name.startswith(".tmp-"):
            continue
        if path.suffix != ".json" or path.parent.parent != ledger.checkpoints_root:
            raise AuditError("invalid checkpoint artifact")
        paths.append(path)
    return sorted(paths)


def _require_synthetic_only_evidence(ledger: EventLedger) -> tuple[str | None, str | None]:
    """Reject a valid hash chain that is not explicitly synthetic evidence."""
    if ledger.mode is not RunMode.SYNTHETIC_REHEARSAL:
        raise AuditError("audit only accepts the synthetic rehearsal ledger")
    events = ledger.scan().events
    policy_hashes: set[str] = set()
    source_manifest_hashes: set[str] = set()
    for event in events:
        if event.mode is not RunMode.SYNTHETIC_REHEARSAL:
            raise AuditError("synthetic ledger contains a non-synthetic event")
        if event.payload.get("synthetic") is not True:
            raise AuditError("synthetic ledger event lacks payload.synthetic=true")
        policy_hashes.add(event.policy_sha256)
        source_manifest_hashes.add(event.source_manifest_sha256)
    if len(policy_hashes) > 1:
        raise AuditError("synthetic ledger mixes policy SHA-256 values")
    if len(source_manifest_hashes) > 1:
        raise AuditError("synthetic ledger mixes source manifest SHA-256 values")
    return (
        next(iter(policy_hashes), None),
        next(iter(source_manifest_hashes), None),
    )


def audit_evidence(ledger: EventLedger) -> EvidenceAudit:
    """Verify every read dependency without writing, repairing, or deleting evidence."""
    if not isinstance(ledger, EventLedger):
        raise AuditError("ledger must be an EventLedger")
    try:
        snapshot = ledger.scan()
        policy_sha256, source_manifest_sha256 = _require_synthetic_only_evidence(ledger)
        replay = replay_snapshot(snapshot)
        states = replay_state_machine(snapshot)
        paths = _checkpoint_paths(ledger)
        checkpoint_status = "NO_CHECKPOINT"
        if paths:
            latest = load_dashboard_checkpoint(paths[-1])
            current = build_dashboard_checkpoint(ledger, trade_date=latest.trade_date)
            checkpoint_status = "VERIFIED" if latest == current else "STALE_CHECKPOINT"
    except (RecoveryError, CheckpointError) as exc:
        raise AuditError(str(exc)) from exc
    return EvidenceAudit(
        status="VERIFIED" if checkpoint_status == "VERIFIED" else checkpoint_status,
        event_count=replay.event_count,
        replay_sha256=replay.replay_sha256,
        symbol_states=MappingProxyType({symbol: state.value for symbol, state in states.symbol_states.items()}),
        dashboard_checkpoint_status=checkpoint_status,
        dashboard_checkpoint_count=len(paths),
        policy_sha256=policy_sha256,
        source_manifest_sha256=source_manifest_sha256,
    )

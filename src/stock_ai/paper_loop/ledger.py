"""Append-only event persistence for the after-close paper loop."""

from __future__ import annotations

import fcntl
import os
import re
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterator, Mapping, Any

from .contracts import (
    ContractValidationError,
    EventEnvelope,
    RunMode,
    canonical_json_bytes,
    parse_strict_json_object,
)


class LedgerError(RuntimeError):
    """Base error for ledger persistence and validation failures."""


class LedgerConflict(LedgerError):
    """Raised for CAS, idempotency, or exclusive-publication conflicts."""


class LedgerCorruption(LedgerError):
    """Raised when persisted evidence does not replay as one valid chain."""


class LedgerAlreadyRunning(LedgerError):
    """Raised when another process owns the experiment-mode lock."""


_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
_EVENT_FILE_RE = re.compile(
    r"^(?P<sequence>\d{20})-(?P<event_id>[A-Za-z0-9][A-Za-z0-9._-]{0,95})\.json$"
)

_EVENT_FIELDS = {
    "schema",
    "event_id",
    "event_type",
    "experiment_id",
    "mode",
    "trade_date",
    "sequence",
    "stage",
    "idempotency_key",
    "recorded_at",
    "parent_event_sha256",
    "expected_parent_event_sha256",
    "policy_sha256",
    "source_manifest_sha256",
    "input_sha256",
    "payload",
    "record_hash",
}


@dataclass(frozen=True)
class LedgerSnapshot:
    events: tuple[EventEnvelope, ...]
    tail_hash: str | None
    next_sequence: int


def _mode_directory(mode: RunMode) -> str:
    if mode is RunMode.SYNTHETIC_REHEARSAL:
        return "synthetic"
    if mode is RunMode.MARKET_OBSERVATION:
        return "market"
    raise LedgerError("unsupported run mode")


def _event_from_document(document: Mapping[str, Any]) -> EventEnvelope:
    if set(document) != _EVENT_FIELDS:
        missing = sorted(_EVENT_FIELDS - set(document))
        unknown = sorted(set(document) - _EVENT_FIELDS)
        raise LedgerCorruption(
            f"event fields mismatch: missing={missing}, unknown={unknown}"
        )
    try:
        mode = RunMode(document["mode"])
        return EventEnvelope(
            schema=document["schema"],
            event_id=document["event_id"],
            event_type=document["event_type"],
            experiment_id=document["experiment_id"],
            mode=mode,
            trade_date=document["trade_date"],
            sequence=document["sequence"],
            stage=document["stage"],
            idempotency_key=document["idempotency_key"],
            recorded_at=document["recorded_at"],
            parent_event_sha256=document["parent_event_sha256"],
            expected_parent_event_sha256=document[
                "expected_parent_event_sha256"
            ],
            policy_sha256=document["policy_sha256"],
            source_manifest_sha256=document["source_manifest_sha256"],
            input_sha256=document["input_sha256"],
            payload=document["payload"],
            record_hash=document["record_hash"],
        )
    except (ContractValidationError, KeyError, TypeError, ValueError) as exc:
        raise LedgerCorruption(f"invalid persisted event: {exc}") from exc


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _mkdir_no_symlinks(root: Path, *parts: str) -> Path:
    current = root
    for part in parts:
        current = current / part
        if current.exists() and current.is_symlink():
            raise LedgerError(f"ledger directory must not be a symlink: {part}")
        current.mkdir(exist_ok=True)
        if not current.is_dir():
            raise LedgerError(f"ledger path is not a directory: {part}")
    return current


def _publish_no_replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise LedgerError("event directory must not be a symlink")
    temporary = path.parent / f".tmp-{secrets.token_hex(16)}.json"
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )
    linked = False
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, path, follow_symlinks=False)
        except FileExistsError as exc:
            raise LedgerConflict(f"event path already exists: {path.name}") from exc
        linked = True
        _fsync_directory(path.parent)
    finally:
        if temporary.exists():
            temporary.unlink()
            _fsync_directory(path.parent)
    if not linked:
        raise LedgerConflict("event publication did not create a final hard link")


class EventLedger:
    def __init__(
        self,
        root: str | Path,
        *,
        experiment_id: str,
        mode: RunMode,
    ) -> None:
        if experiment_id != "after-close-paper-v1":
            raise LedgerError("unsupported experiment_id")
        if not isinstance(mode, RunMode):
            raise LedgerError("mode must be a RunMode")
        requested_root = Path(root)
        if requested_root.exists() and requested_root.is_symlink():
            raise LedgerError("ledger root must not be a symlink")
        requested_root.mkdir(parents=True, exist_ok=True)
        self.root = requested_root.resolve()
        self.experiment_id = experiment_id
        self.mode = mode
        self.events_root = _mkdir_no_symlinks(
            self.root, "events", _mode_directory(mode)
        )
        self.checkpoints_root = _mkdir_no_symlinks(
            self.root, "checkpoints", _mode_directory(mode)
        )
        self.locks_root = _mkdir_no_symlinks(self.root, "locks")

    @property
    def lock_path(self) -> Path:
        return self.locks_root / f"{self.experiment_id}-{self.mode.value}.lock"

    @contextmanager
    def acquire_run_lock(self, *, run_id: str) -> Iterator[None]:
        if _SAFE_ID_RE.fullmatch(run_id) is None:
            raise LedgerError("run_id must be a safe identifier")
        if self.lock_path.is_symlink():
            raise LedgerError("ledger lock must not be a symlink")
        lock_flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self.lock_path, lock_flags, 0o600)
        except OSError as exc:
            raise LedgerError("unable to open ledger lock safely") from exc
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise LedgerAlreadyRunning("experiment-mode ledger is already running") from exc
            metadata = canonical_json_bytes(
                {
                    "pid": os.getpid(),
                    "run_id": run_id,
                    "started_at": datetime.now(timezone.utc)
                    .isoformat(timespec="seconds")
                    .replace("+00:00", "Z"),
                }
            )
            os.ftruncate(descriptor, 0)
            os.lseek(descriptor, 0, os.SEEK_SET)
            remaining = memoryview(metadata)
            while remaining:
                written = os.write(descriptor, remaining)
                if written < 1:
                    raise LedgerError("unable to write ledger lock metadata")
                remaining = remaining[written:]
            os.fsync(descriptor)
            yield
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)

    def _event_paths(self) -> list[Path]:
        paths: list[Path] = []
        for path in self.events_root.rglob("*"):
            if path.is_symlink():
                raise LedgerCorruption("symlink event artifacts are forbidden")
            if path.is_dir():
                continue
            if path.name.startswith(".tmp-"):
                continue
            if path.suffix != ".json":
                raise LedgerCorruption(f"unexpected event artifact: {path.name}")
            paths.append(path)
        return paths

    def scan(self) -> LedgerSnapshot:
        loaded: list[tuple[int, EventEnvelope]] = []
        for path in self._event_paths():
            match = _EVENT_FILE_RE.fullmatch(path.name)
            if match is None:
                raise LedgerCorruption(f"invalid event filename: {path.name}")
            try:
                document = parse_strict_json_object(path.read_bytes())
            except (OSError, ContractValidationError) as exc:
                raise LedgerCorruption(f"unreadable event {path.name}: {exc}") from exc
            event = _event_from_document(document)
            file_sequence = int(match.group("sequence"))
            if event.sequence != file_sequence:
                raise LedgerCorruption("event filename sequence mismatch")
            if event.event_id != match.group("event_id"):
                raise LedgerCorruption("event filename ID mismatch")
            if path.parent.name != event.trade_date:
                raise LedgerCorruption("event directory trade_date mismatch")
            if event.experiment_id != self.experiment_id or event.mode is not self.mode:
                raise LedgerCorruption("event belongs to another ledger chain")
            loaded.append((file_sequence, event))

        loaded.sort(key=lambda item: item[0])
        events: list[EventEnvelope] = []
        idempotency_keys: set[str] = set()
        previous_hash: str | None = None
        for expected_sequence, (file_sequence, event) in enumerate(loaded, start=1):
            if file_sequence != expected_sequence:
                raise LedgerCorruption("global event sequence is not contiguous")
            if event.parent_event_sha256 != previous_hash:
                raise LedgerCorruption("event parent hash does not match chain tail")
            if event.expected_parent_event_sha256 != previous_hash:
                raise LedgerCorruption("event CAS parent does not match chain tail")
            if event.idempotency_key in idempotency_keys:
                raise LedgerCorruption("duplicate persisted idempotency key")
            idempotency_keys.add(event.idempotency_key)
            events.append(event)
            previous_hash = event.record_hash
        return LedgerSnapshot(
            events=tuple(events),
            tail_hash=previous_hash,
            next_sequence=len(events) + 1,
        )

    def append(self, event: EventEnvelope, *, run_id: str) -> EventEnvelope:
        with self.acquire_run_lock(run_id=run_id):
            return self.append_locked(event)

    def append_locked(self, event: EventEnvelope) -> EventEnvelope:
        """Append while the caller owns ``acquire_run_lock`` for this ledger."""
        if not isinstance(event, EventEnvelope):
            raise LedgerError("event must be an EventEnvelope")
        if event.experiment_id != self.experiment_id or event.mode is not self.mode:
            raise LedgerConflict("event belongs to another ledger chain")
        if _SAFE_ID_RE.fullmatch(event.event_id) is None:
            raise LedgerError("event_id must be safe for an evidence filename")

        snapshot = self.scan()
        for existing in snapshot.events:
            if existing.idempotency_key != event.idempotency_key:
                continue
            if existing.input_sha256 == event.input_sha256:
                return existing
            raise LedgerConflict("idempotency key already has a different input SHA")

        if event.sequence != snapshot.next_sequence:
            raise LedgerConflict("event sequence does not match global next sequence")
        if event.parent_event_sha256 != snapshot.tail_hash:
            raise LedgerConflict("event parent does not match current tail")
        if event.expected_parent_event_sha256 != snapshot.tail_hash:
            raise LedgerConflict("event CAS expected parent does not match current tail")

        final_path = (
            self.events_root
            / event.trade_date
            / f"{event.sequence:020d}-{event.event_id}.json"
        )
        _publish_no_replace(final_path, event.to_json_bytes())
        confirmed = self.scan()
        if confirmed.tail_hash != event.record_hash:
            raise LedgerCorruption("published event did not become the verified tail")
        return event

    def publish_checkpoint_locked(
        self, *, trade_date: str, filename: str, data: bytes
    ) -> Path:
        """Publish one immutable checkpoint while the caller owns the run lock.

        Checkpoints are derived read models, never ledger events.  Keeping them
        outside ``events`` means an interrupted checkpoint write cannot change
        the evidence chain.  A caller must replay and validate the chain before
        calling this method.
        """
        try:
            date.fromisoformat(trade_date)
        except (TypeError, ValueError) as exc:
            raise LedgerError("checkpoint trade_date must be ISO date") from exc
        if not isinstance(filename, str) or _SAFE_ID_RE.fullmatch(filename) is None:
            raise LedgerError("checkpoint filename must be a safe identifier")
        if not filename.endswith(".json"):
            raise LedgerError("checkpoint filename must end in .json")
        if not isinstance(data, bytes) or not data:
            raise LedgerError("checkpoint data must be non-empty bytes")
        final_path = _mkdir_no_symlinks(self.checkpoints_root, trade_date) / filename
        _publish_no_replace(final_path, data)
        return final_path

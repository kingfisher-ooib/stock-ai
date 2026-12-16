import fcntl
import json
import os
from pathlib import Path

import pytest

from stock_ai.paper_loop.contracts import EventEnvelope, RunMode
import stock_ai.paper_loop.ledger as ledger_module
from stock_ai.paper_loop.ledger import (
    EventLedger,
    LedgerAlreadyRunning,
    LedgerConflict,
    LedgerCorruption,
    LedgerError,
)


SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


def _event(
    *,
    sequence: int = 1,
    parent: str | None = None,
    event_id: str = "event-1",
    idempotency_key: str = "key-1",
    input_sha256: str = SHA_C,
    trade_date: str = "2026-12-15",
    mode: RunMode = RunMode.SYNTHETIC_REHEARSAL,
) -> EventEnvelope:
    return EventEnvelope(
        event_id=event_id,
        event_type="ORDER_INTENT",
        mode=mode,
        trade_date=trade_date,
        sequence=sequence,
        stage="INTENT_FREEZE",
        idempotency_key=idempotency_key,
        recorded_at="2026-12-15T07:05:00Z",
        parent_event_sha256=parent,
        expected_parent_event_sha256=parent,
        policy_sha256=SHA_A,
        source_manifest_sha256=SHA_B,
        input_sha256=input_sha256,
        payload={"symbol": "1475", "quantity": 10},
    )


def _ledger(tmp_path: Path, mode: RunMode = RunMode.SYNTHETIC_REHEARSAL) -> EventLedger:
    return EventLedger(
        tmp_path / "ledger",
        experiment_id="after-close-paper-v1",
        mode=mode,
    )


def test_append_persists_global_chain_across_trade_dates(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    first = ledger.append(_event(), run_id="run-1")
    second = ledger.append(
        _event(
            sequence=2,
            parent=first.record_hash,
            event_id="event-2",
            idempotency_key="key-2",
            trade_date="2026-12-16",
        ),
        run_id="run-2",
    )

    snapshot = ledger.scan()
    assert snapshot.events == (first, second)
    assert snapshot.tail_hash == second.record_hash
    assert snapshot.next_sequence == 3
    assert [event.sequence for event in snapshot.events] == [1, 2]


def test_synthetic_and_market_chains_are_separate(tmp_path: Path) -> None:
    synthetic = _ledger(tmp_path, RunMode.SYNTHETIC_REHEARSAL)
    market = _ledger(tmp_path, RunMode.MARKET_OBSERVATION)

    synthetic.append(_event(), run_id="synthetic-run")
    market_event = _event(mode=RunMode.MARKET_OBSERVATION, event_id="market-1")
    market.append(market_event, run_id="market-run")

    assert synthetic.scan().next_sequence == 2
    assert market.scan().events == (market_event,)


def test_same_idempotency_key_and_input_returns_existing_event(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    existing = ledger.append(_event(), run_id="run-1")
    retry = _event(event_id="retry-event")

    assert ledger.append(retry, run_id="run-2") == existing
    assert ledger.scan().events == (existing,)


def test_same_idempotency_key_with_different_input_conflicts(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    ledger.append(_event(), run_id="run-1")

    with pytest.raises(LedgerConflict, match="different input SHA"):
        ledger.append(_event(input_sha256="d" * 64), run_id="run-2")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"sequence": 2}, "global next sequence"),
        ({"parent": SHA_A}, "parent does not match"),
    ],
)
def test_append_rejects_sequence_and_parent_cas_conflicts(
    tmp_path: Path, changes: dict[str, object], message: str
) -> None:
    ledger = _ledger(tmp_path)

    with pytest.raises(LedgerConflict, match=message):
        ledger.append(_event(**changes), run_id="run-1")  # type: ignore[arg-type]


def test_append_rejects_wrong_mode_and_unsafe_event_id(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    with pytest.raises(LedgerConflict, match="another ledger chain"):
        ledger.append(
            _event(mode=RunMode.MARKET_OBSERVATION),
            run_id="run-1",
        )
    with pytest.raises(LedgerError, match="event_id must be safe"):
        ledger.append(_event(event_id="../escape"), run_id="run-1")


def test_publication_uses_final_file_and_removes_temporary_link(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    event = ledger.append(_event(), run_id="run-1")
    date_dir = ledger.events_root / event.trade_date
    files = list(date_dir.iterdir())

    assert [path.name for path in files] == [f"{1:020d}-event-1.json"]
    assert os.stat(files[0]).st_nlink == 1
    assert files[0].read_bytes() == event.to_json_bytes()


def test_scan_ignores_crash_left_temporary_file(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    event = ledger.append(_event(), run_id="run-1")
    temporary = ledger.events_root / event.trade_date / ".tmp-crash.json"
    temporary.write_text("partial", encoding="utf-8")

    assert ledger.scan().events == (event,)


def test_scan_detects_tampered_event_content(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    event = ledger.append(_event(), run_id="run-1")
    path = next((ledger.events_root / event.trade_date).glob("*.json"))
    document = json.loads(path.read_text(encoding="utf-8"))
    document["payload"]["quantity"] = 999
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(LedgerCorruption, match="invalid persisted event"):
        ledger.scan()


def test_scan_detects_sequence_gap_and_parent_corruption(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    date_dir = ledger.events_root / "2026-12-15"
    date_dir.mkdir(parents=True)
    gap_event = _event(sequence=2, event_id="event-2")
    (date_dir / f"{2:020d}-event-2.json").write_bytes(gap_event.to_json_bytes())

    with pytest.raises(LedgerCorruption, match="not contiguous"):
        ledger.scan()


def test_scan_rejects_symlink_event(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    date_dir = ledger.events_root / "2026-12-15"
    date_dir.mkdir(parents=True)
    target = tmp_path / "outside.json"
    target.write_bytes(_event().to_json_bytes())
    (date_dir / f"{1:020d}-event-1.json").symlink_to(target)

    with pytest.raises(LedgerCorruption, match="symlink"):
        ledger.scan()


def test_scan_rejects_symlink_trade_date_directory(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (ledger.events_root / "2026-12-15").symlink_to(outside, target_is_directory=True)

    with pytest.raises(LedgerCorruption, match="symlink"):
        ledger.scan()


def test_initialization_rejects_symlinked_control_directory(tmp_path: Path) -> None:
    root = tmp_path / "ledger"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "events").symlink_to(outside, target_is_directory=True)

    with pytest.raises(LedgerError, match="must not be a symlink"):
        EventLedger(
            root,
            experiment_id="after-close-paper-v1",
            mode=RunMode.SYNTHETIC_REHEARSAL,
        )


def test_hard_link_collision_never_replaces_and_cleans_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _ledger(tmp_path)

    def collide(*args: object, **kwargs: object) -> None:
        raise FileExistsError("synthetic collision")

    monkeypatch.setattr(ledger_module.os, "link", collide)
    with pytest.raises(LedgerConflict, match="already exists"):
        ledger.append(_event(), run_id="run-1")

    assert list(ledger.events_root.rglob("*.json")) == []


def test_nonblocking_lock_rejects_concurrent_owner_and_keeps_metadata(
    tmp_path: Path,
) -> None:
    ledger = _ledger(tmp_path)
    with ledger.acquire_run_lock(run_id="owner-run"):
        with pytest.raises(LedgerAlreadyRunning):
            with ledger.acquire_run_lock(run_id="other-run"):
                pytest.fail("concurrent lock unexpectedly acquired")
    metadata = json.loads(ledger.lock_path.read_text(encoding="utf-8"))
    assert metadata["run_id"] == "owner-run"
    assert metadata["pid"] == os.getpid()


def test_external_lock_holder_blocks_append(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    descriptor = os.open(ledger.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        with pytest.raises(LedgerAlreadyRunning):
            ledger.append(_event(), run_id="blocked-run")
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def test_invalid_ledger_identity_and_run_id_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(LedgerError, match="unsupported experiment_id"):
        EventLedger(
            tmp_path / "ledger",
            experiment_id="other",
            mode=RunMode.SYNTHETIC_REHEARSAL,
        )
    ledger = _ledger(tmp_path)
    with pytest.raises(LedgerError, match="run_id"):
        ledger.append(_event(), run_id="../unsafe")

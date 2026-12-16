from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from stock_ai.paper_loop.contracts import (
    ContractValidationError,
    EventEnvelope,
    RunMode,
    canonical_json_bytes,
    make_idempotency_key,
    parse_strict_json_object,
    sha256_hex,
)


SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


def _event(**changes: object) -> EventEnvelope:
    values = {
        "event_id": "event-1",
        "event_type": "ORDER_INTENT",
        "mode": RunMode.SYNTHETIC_REHEARSAL,
        "trade_date": "2026-12-15",
        "sequence": 1,
        "stage": "INTENT_FREEZE",
        "idempotency_key": "intent-key",
        "recorded_at": "2026-12-15T07:05:00Z",
        "parent_event_sha256": None,
        "expected_parent_event_sha256": None,
        "policy_sha256": SHA_A,
        "source_manifest_sha256": SHA_B,
        "input_sha256": SHA_C,
        "payload": {"amount_yen": "5000", "quantity": 10},
    }
    values.update(changes)
    return EventEnvelope(**values)  # type: ignore[arg-type]


def test_strict_json_parser_accepts_utf8_object() -> None:
    assert parse_strict_json_object('{"label":"合成","quantity":10}'.encode()) == {
        "label": "合成",
        "quantity": 10,
    }


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b'{"a":1,"a":2}', "duplicate JSON key"),
        (b"[]", "JSON root must be an object"),
        (b'{"ratio":1.5}', "JSON float is forbidden"),
        (b'{"ratio":NaN}', "non-finite JSON number"),
        (b'{"ratio":Infinity}', "non-finite JSON number"),
        (b'{"broken":', "invalid JSON"),
        (b'\xff', "valid UTF-8"),
    ],
)
def test_strict_json_parser_rejects_ambiguous_input(raw: bytes, message: str) -> None:
    with pytest.raises(ContractValidationError, match=message):
        parse_strict_json_object(raw)


def test_strict_json_parser_rejects_text_instead_of_bytes() -> None:
    with pytest.raises(ContractValidationError, match="must be bytes"):
        parse_strict_json_object("{}")  # type: ignore[arg-type]


def test_canonical_json_is_sorted_utf8_compact_and_has_one_newline() -> None:
    result = canonical_json_bytes({"z": 1, "a": "日本"})

    assert result == '{"a":"日本","z":1}\n'.encode()
    assert result.endswith(b"\n")
    assert not result.endswith(b"\n\n")


@pytest.mark.parametrize(
    "value",
    [
        {"amount": 1.25},
        {"amount": Decimal("1.25")},
        {1: "non-string-key"},
        {"unsupported": object()},
    ],
)
def test_canonical_json_rejects_ambiguous_types(value: object) -> None:
    with pytest.raises(ContractValidationError):
        canonical_json_bytes(value)  # type: ignore[arg-type]


def test_sha256_helper_is_deterministic_and_bytes_only() -> None:
    assert sha256_hex(b"same") == sha256_hex(b"same")
    assert len(sha256_hex(b"same")) == 64
    with pytest.raises(ContractValidationError, match="must be bytes"):
        sha256_hex("same")  # type: ignore[arg-type]


def test_event_computes_hash_excluding_record_hash_and_serializes_it() -> None:
    event = _event()
    document = event.to_document()

    assert event.record_hash == event.compute_record_hash()
    assert document["record_hash"] == event.record_hash
    assert b'"record_hash"' in event.to_json_bytes()
    assert event.to_json_bytes().endswith(b"\n")


def test_event_hash_matches_registered_golden_value() -> None:
    assert (
        _event().record_hash
        == "d7842016744c05f7e0a721d71401bf86e505674c98b612af596c9aa90e531a8b"
    )


def test_event_rejects_supplied_hash_that_does_not_match() -> None:
    with pytest.raises(ContractValidationError, match="does not match"):
        _event(record_hash="d" * 64)


def test_event_payload_is_deeply_immutable_and_detached() -> None:
    source = {"nested": {"values": ["1", "2"]}}
    event = _event(payload=source)
    source["nested"]["values"].append("3")  # type: ignore[index,union-attr]

    assert event.to_document()["payload"] == {"nested": {"values": ["1", "2"]}}
    with pytest.raises(TypeError):
        event.payload["extra"] = "blocked"  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        event.sequence = 2  # type: ignore[misc]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"schema": "wrong"}, "invalid event schema"),
        ({"experiment_id": "other"}, "invalid experiment_id"),
        ({"event_id": " "}, "event_id must be a nonempty string"),
        ({"event_type": ""}, "event_type must be a nonempty string"),
        ({"stage": ""}, "stage must be a nonempty string"),
        ({"mode": "SYNTHETIC_REHEARSAL"}, "mode must be a RunMode"),
        ({"trade_date": "2026-02-30"}, "trade_date must be an ISO date"),
        ({"sequence": 0}, "sequence must be a positive integer"),
        ({"sequence": True}, "sequence must be a positive integer"),
        ({"recorded_at": "2026-12-15T07:05:00+09:00"}, "ending in Z"),
        ({"recorded_at": "2026-13-15T07:05:00Z"}, "ending in Z"),
        ({"policy_sha256": "A" * 64}, "lowercase SHA-256"),
        ({"parent_event_sha256": "short"}, "lowercase SHA-256"),
        ({"payload": {"ratio": 1.5}}, "Decimal strings"),
    ],
)
def test_event_rejects_invalid_fields(
    changes: dict[str, object], message: str
) -> None:
    with pytest.raises(ContractValidationError, match=message):
        _event(**changes)


def test_idempotency_key_is_deterministic_and_identity_sensitive() -> None:
    arguments = {
        "experiment_id": "after-close-paper-v1",
        "mode": RunMode.SYNTHETIC_REHEARSAL,
        "trade_date": "2026-12-15",
        "stage": "INTENT_FREEZE",
        "subject_id": "1475",
    }
    first = make_idempotency_key(**arguments)  # type: ignore[arg-type]

    assert first == make_idempotency_key(**arguments)  # type: ignore[arg-type]
    assert first != make_idempotency_key(
        **{**arguments, "subject_id": "1306"}  # type: ignore[arg-type]
    )
    assert len(first) == 64
    assert first == "a0fe7a273e566cb758bd3eb9af19fd1d6e05eca8fe9e258c3caadfcd0ace8235"


@pytest.mark.parametrize(
    "changes",
    [
        {"experiment_id": "other"},
        {"mode": "SYNTHETIC_REHEARSAL"},
        {"trade_date": "2026-02-30"},
        {"stage": ""},
        {"subject_id": " "},
    ],
)
def test_idempotency_key_rejects_invalid_identity(changes: dict[str, object]) -> None:
    arguments = {
        "experiment_id": "after-close-paper-v1",
        "mode": RunMode.SYNTHETIC_REHEARSAL,
        "trade_date": "2026-12-15",
        "stage": "INTENT_FREEZE",
        "subject_id": "1475",
    }
    arguments.update(changes)

    with pytest.raises(ContractValidationError):
        make_idempotency_key(**arguments)  # type: ignore[arg-type]

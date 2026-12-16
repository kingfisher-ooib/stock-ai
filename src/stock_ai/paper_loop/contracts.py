"""Deterministic, I/O-free contracts for the after-close event ledger."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping


class ContractValidationError(ValueError):
    """Raised when a contract value cannot be represented unambiguously."""


class RunMode(str, Enum):
    SYNTHETIC_REHEARSAL = "SYNTHETIC_REHEARSAL"
    MARKET_OBSERVATION = "MARKET_OBSERVATION"


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UTC_RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$"
)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ContractValidationError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ContractValidationError(f"non-finite JSON number: {value}")


def _reject_float(value: str) -> None:
    raise ContractValidationError(
        f"JSON float is forbidden; encode money and ratios as strings: {value}"
    )


def parse_strict_json_object(data: bytes) -> dict[str, Any]:
    """Parse one UTF-8 JSON object without ambiguous keys or numeric floats."""
    if not isinstance(data, bytes):
        raise ContractValidationError("JSON input must be bytes")
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ContractValidationError("JSON input must be valid UTF-8") from exc
    try:
        value = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
            parse_float=_reject_float,
        )
    except json.JSONDecodeError as exc:
        raise ContractValidationError(f"invalid JSON: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise ContractValidationError("JSON root must be an object")
    return value


def _normalize_json(value: Any, path: str = "$") -> Any:
    if value is None or type(value) in (str, bool, int):
        return value
    if isinstance(value, (float, Decimal)):
        raise ContractValidationError(
            f"{path} must encode money and ratios as Decimal strings, not numbers"
        )
    if isinstance(value, Mapping):
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise ContractValidationError(f"{path} contains a non-string key")
            normalized[key] = _normalize_json(item, f"{path}.{key}")
        return normalized
    if isinstance(value, (list, tuple)):
        return [_normalize_json(item, f"{path}[{index}]") for index, item in enumerate(value)]
    raise ContractValidationError(f"{path} contains unsupported type {type(value).__name__}")


def canonical_json_bytes(value: Mapping[str, Any]) -> bytes:
    """Serialize a JSON object deterministically with exactly one final newline."""
    normalized = _normalize_json(value)
    return (
        json.dumps(
            normalized,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        + b"\n"
    )


def sha256_hex(data: bytes) -> str:
    if not isinstance(data, bytes):
        raise ContractValidationError("SHA-256 input must be bytes")
    return hashlib.sha256(data).hexdigest()


def _freeze_json(value: Any) -> Any:
    normalized = _normalize_json(value)
    if isinstance(normalized, dict):
        return MappingProxyType({key: _freeze_json(item) for key, item in normalized.items()})
    if isinstance(normalized, list):
        return tuple(_freeze_json(item) for item in normalized)
    return normalized


def _require_nonempty(name: str, value: Any) -> None:
    if type(value) is not str or not value.strip():
        raise ContractValidationError(f"{name} must be a nonempty string")


def _require_sha256(name: str, value: Any, *, nullable: bool = False) -> None:
    if value is None and nullable:
        return
    if type(value) is not str or _SHA256_RE.fullmatch(value) is None:
        raise ContractValidationError(f"{name} must be a lowercase SHA-256 hex string")


def _require_trade_date(value: Any) -> None:
    if type(value) is not str or _ISO_DATE_RE.fullmatch(value) is None:
        raise ContractValidationError("trade_date must be an ISO date")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ContractValidationError("trade_date must be an ISO date") from exc


def _require_recorded_at(value: Any) -> None:
    if type(value) is not str or _UTC_RFC3339_RE.fullmatch(value) is None:
        raise ContractValidationError("recorded_at must be UTC RFC 3339 ending in Z")
    try:
        parsed = datetime.fromisoformat(value.removesuffix("Z") + "+00:00")
    except ValueError as exc:
        raise ContractValidationError("recorded_at must be UTC RFC 3339 ending in Z") from exc
    if parsed.tzinfo != timezone.utc:
        raise ContractValidationError("recorded_at must be UTC RFC 3339 ending in Z")


@dataclass(frozen=True)
class EventEnvelope:
    event_id: str
    event_type: str
    mode: RunMode
    trade_date: str
    sequence: int
    stage: str
    idempotency_key: str
    recorded_at: str
    policy_sha256: str
    source_manifest_sha256: str
    input_sha256: str
    payload: Mapping[str, Any]
    parent_event_sha256: str | None = None
    expected_parent_event_sha256: str | None = None
    schema: str = "stock-ai-after-close-event-1"
    experiment_id: str = "after-close-paper-v1"
    record_hash: str = field(default="")

    def __post_init__(self) -> None:
        if self.schema != "stock-ai-after-close-event-1":
            raise ContractValidationError("invalid event schema")
        if self.experiment_id != "after-close-paper-v1":
            raise ContractValidationError("invalid experiment_id")
        for name in ("event_id", "event_type", "stage", "idempotency_key"):
            _require_nonempty(name, getattr(self, name))
        if not isinstance(self.mode, RunMode):
            raise ContractValidationError("mode must be a RunMode")
        _require_trade_date(self.trade_date)
        if type(self.sequence) is not int or self.sequence < 1:
            raise ContractValidationError("sequence must be a positive integer")
        _require_recorded_at(self.recorded_at)
        _require_sha256("parent_event_sha256", self.parent_event_sha256, nullable=True)
        _require_sha256(
            "expected_parent_event_sha256",
            self.expected_parent_event_sha256,
            nullable=True,
        )
        for name in ("policy_sha256", "source_manifest_sha256", "input_sha256"):
            _require_sha256(name, getattr(self, name))
        if not isinstance(self.payload, Mapping):
            raise ContractValidationError("payload must be a mapping")
        object.__setattr__(self, "payload", _freeze_json(self.payload))

        computed = self.compute_record_hash()
        if self.record_hash:
            _require_sha256("record_hash", self.record_hash)
            if self.record_hash != computed:
                raise ContractValidationError("record_hash does not match event content")
        else:
            object.__setattr__(self, "record_hash", computed)

    def document_without_record_hash(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "event_id": self.event_id,
            "event_type": self.event_type,
            "experiment_id": self.experiment_id,
            "mode": self.mode.value,
            "trade_date": self.trade_date,
            "sequence": self.sequence,
            "stage": self.stage,
            "idempotency_key": self.idempotency_key,
            "recorded_at": self.recorded_at,
            "parent_event_sha256": self.parent_event_sha256,
            "expected_parent_event_sha256": self.expected_parent_event_sha256,
            "policy_sha256": self.policy_sha256,
            "source_manifest_sha256": self.source_manifest_sha256,
            "input_sha256": self.input_sha256,
            "payload": _normalize_json(self.payload),
        }

    def compute_record_hash(self) -> str:
        return sha256_hex(canonical_json_bytes(self.document_without_record_hash()))

    def to_document(self) -> dict[str, Any]:
        document = self.document_without_record_hash()
        document["record_hash"] = self.record_hash
        return document

    def to_json_bytes(self) -> bytes:
        return canonical_json_bytes(self.to_document())


def make_idempotency_key(
    *,
    experiment_id: str,
    mode: RunMode,
    trade_date: str,
    stage: str,
    subject_id: str,
) -> str:
    if experiment_id != "after-close-paper-v1":
        raise ContractValidationError("invalid experiment_id")
    if not isinstance(mode, RunMode):
        raise ContractValidationError("mode must be a RunMode")
    _require_trade_date(trade_date)
    _require_nonempty("stage", stage)
    _require_nonempty("subject_id", subject_id)
    identity = {
        "experiment_id": experiment_id,
        "mode": mode.value,
        "trade_date": trade_date,
        "stage": stage,
        "subject_id": subject_id,
    }
    return sha256_hex(canonical_json_bytes(identity))

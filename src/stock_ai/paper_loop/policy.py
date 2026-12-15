"""Strict policy loading for the after-close paper research loop."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping


class PolicyValidationError(ValueError):
    """Raised when a policy document is not the pre-registered policy."""


_EXPECTED_RAW_POLICY_JSON = """{
  "schema": "stock-ai-after-close-paper-policy-1",
  "experiment_id": "after-close-paper-v1",
  "allowed_symbols": ["1475", "1306", "1321", "1346", "2558"],
  "initial_cash_yen": "100000",
  "trade_risk_yen": "100",
  "max_position_ratio": "0.05",
  "max_positions": 3,
  "max_holding_sessions": 5,
  "history_sessions": 60,
  "volume_lookback_sessions": 20,
  "prior20_volume_ratio_minimum": "1.5",
  "entry_cap_ratio": "1.01",
  "spread_bps": "6",
  "slippage_bps": "2",
  "fee_per_side_yen": "0",
  "decision_data_deadline_jst": "16:00:00",
  "ai_may_change_decision": false,
  "broker_adapter_allowed": false,
  "automatic_promotion_allowed": false
}"""


def _expected_raw_policy() -> dict[str, Any]:
    return json.loads(_EXPECTED_RAW_POLICY_JSON)


@dataclass(frozen=True)
class AfterClosePaperPolicy:
    schema: str
    experiment_id: str
    allowed_symbols: tuple[str, ...]
    initial_cash_yen: Decimal
    trade_risk_yen: Decimal
    max_position_ratio: Decimal
    max_positions: int
    max_holding_sessions: int
    history_sessions: int
    volume_lookback_sessions: int
    prior20_volume_ratio_minimum: Decimal
    entry_cap_ratio: Decimal
    spread_bps: Decimal
    slippage_bps: Decimal
    fee_per_side_yen: Decimal
    decision_data_deadline_jst: str
    ai_may_change_decision: bool
    broker_adapter_allowed: bool
    automatic_promotion_allowed: bool

    @property
    def one_way_modeled_impact_bps(self) -> Decimal:
        return self.spread_bps / Decimal("2") + self.slippage_bps


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise PolicyValidationError(f"duplicate key: {key}")
        result[key] = value
    return result


def _reject_non_finite(value: str) -> None:
    raise PolicyValidationError(f"non-finite JSON number: {value}")


def _read_document(config_path: str | Path) -> dict[str, Any]:
    path = Path(config_path)
    try:
        value = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except json.JSONDecodeError as exc:
        raise PolicyValidationError(f"invalid policy JSON: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise PolicyValidationError("policy root must be a JSON object")
    return value


def _same_json_value(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            _same_json_value(actual[key], expected[key]) for key in expected
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _same_json_value(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def validate_policy_document(document: Mapping[str, Any]) -> None:
    expected_policy = _expected_raw_policy()
    actual_keys = set(document)
    expected_keys = set(expected_policy)
    missing = sorted(expected_keys - actual_keys)
    unknown = sorted(actual_keys - expected_keys)
    if missing:
        raise PolicyValidationError(f"missing required keys: {missing}")
    if unknown:
        raise PolicyValidationError(f"unknown keys: {unknown}")

    for key, expected in expected_policy.items():
        if not _same_json_value(document[key], expected):
            raise PolicyValidationError(
                f"invalid fixed value or JSON type for {key}: {document[key]!r}"
            )


def canonical_policy_json_bytes(document: Mapping[str, Any]) -> bytes:
    """Return the deterministic UTF-8 representation used for policy identity."""
    return json.dumps(
        dict(document),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def policy_sha256(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_policy_json_bytes(document)).hexdigest()


def get_policy_sha256(config_path: str | Path) -> str:
    document = _read_document(config_path)
    validate_policy_document(document)
    return policy_sha256(document)


def load_policy_config(
    config_path: str | Path, expected_sha256: str | None = None
) -> AfterClosePaperPolicy:
    document = _read_document(config_path)
    validate_policy_document(document)
    actual_sha256 = policy_sha256(document)
    if expected_sha256 is not None and not hmac.compare_digest(
        actual_sha256, expected_sha256
    ):
        raise PolicyValidationError(
            f"policy SHA-256 mismatch: expected {expected_sha256}, got {actual_sha256}"
        )

    policy = AfterClosePaperPolicy(
        schema=document["schema"],
        experiment_id=document["experiment_id"],
        allowed_symbols=tuple(document["allowed_symbols"]),
        initial_cash_yen=Decimal(document["initial_cash_yen"]),
        trade_risk_yen=Decimal(document["trade_risk_yen"]),
        max_position_ratio=Decimal(document["max_position_ratio"]),
        max_positions=document["max_positions"],
        max_holding_sessions=document["max_holding_sessions"],
        history_sessions=document["history_sessions"],
        volume_lookback_sessions=document["volume_lookback_sessions"],
        prior20_volume_ratio_minimum=Decimal(
            document["prior20_volume_ratio_minimum"]
        ),
        entry_cap_ratio=Decimal(document["entry_cap_ratio"]),
        spread_bps=Decimal(document["spread_bps"]),
        slippage_bps=Decimal(document["slippage_bps"]),
        fee_per_side_yen=Decimal(document["fee_per_side_yen"]),
        decision_data_deadline_jst=document["decision_data_deadline_jst"],
        ai_may_change_decision=document["ai_may_change_decision"],
        broker_adapter_allowed=document["broker_adapter_allowed"],
        automatic_promotion_allowed=document["automatic_promotion_allowed"],
    )
    if policy.one_way_modeled_impact_bps != Decimal("5"):
        raise PolicyValidationError("one-way modeled impact must equal 5 bps")
    return policy

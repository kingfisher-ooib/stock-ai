import json
from decimal import Decimal
from pathlib import Path

import pytest

from stock_ai.paper_loop.policy import (
    PolicyValidationError,
    canonical_policy_json_bytes,
    get_policy_sha256,
    load_policy_config,
    policy_sha256,
)


ROOT = Path(__file__).parents[2]
POLICY_PATH = ROOT / "config" / "after-close-paper-v1.json"
BASE_DOCUMENT = json.loads(POLICY_PATH.read_text(encoding="utf-8"))


def _write_policy(tmp_path: Path, changes: dict[str, object]) -> Path:
    document = {**BASE_DOCUMENT, **changes}
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_loads_pre_registered_policy_without_float_conversion() -> None:
    policy = load_policy_config(POLICY_PATH)

    assert policy.allowed_symbols == ("1475", "1306", "1321", "1346", "2558")
    assert policy.initial_cash_yen == Decimal("100000")
    assert policy.max_position_ratio == Decimal("0.05")
    assert policy.spread_bps == Decimal("6")
    assert policy.one_way_modeled_impact_bps == Decimal("5")
    assert policy.ai_may_change_decision is False
    assert policy.broker_adapter_allowed is False
    assert policy.automatic_promotion_allowed is False


@pytest.mark.parametrize("key", sorted(BASE_DOCUMENT))
def test_rejects_every_missing_key(tmp_path: Path, key: str) -> None:
    document = dict(BASE_DOCUMENT)
    document.pop(key)
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(PolicyValidationError, match="missing required keys"):
        load_policy_config(path)


def test_rejects_unknown_key(tmp_path: Path) -> None:
    path = _write_policy(tmp_path, {"force_market_mode": True})

    with pytest.raises(PolicyValidationError, match="unknown keys"):
        load_policy_config(path)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("initial_cash_yen", 100000),
        ("max_positions", "3"),
        ("spread_bps", 6),
        ("spread_bps", "8"),
        ("ai_may_change_decision", 0),
        ("broker_adapter_allowed", "false"),
        ("allowed_symbols", ["1306", "1475", "1321", "1346", "2558"]),
        ("entry_cap_ratio", "1.02"),
    ],
)
def test_rejects_changed_fixed_value_or_json_type(
    tmp_path: Path, key: str, value: object
) -> None:
    path = _write_policy(tmp_path, {key: value})

    with pytest.raises(PolicyValidationError, match="invalid fixed value or JSON type"):
        load_policy_config(path)


def test_rejects_duplicate_keys(tmp_path: Path) -> None:
    path = tmp_path / "policy.json"
    path.write_text('{"schema":"first","schema":"second"}', encoding="utf-8")

    with pytest.raises(PolicyValidationError, match="duplicate key: schema"):
        load_policy_config(path)


@pytest.mark.parametrize(
    ("raw_json", "message"),
    [
        ("[]", "policy root must be a JSON object"),
        ('{"schema": NaN}', "non-finite JSON number"),
        ('{"schema":', "invalid policy JSON"),
    ],
)
def test_rejects_invalid_json_forms(
    tmp_path: Path, raw_json: str, message: str
) -> None:
    path = tmp_path / "policy.json"
    path.write_text(raw_json, encoding="utf-8")

    with pytest.raises(PolicyValidationError, match=message):
        load_policy_config(path)


def test_canonical_bytes_and_sha_ignore_formatting_and_key_order(tmp_path: Path) -> None:
    reversed_document = dict(reversed(list(BASE_DOCUMENT.items())))
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(reversed_document, indent=4), encoding="utf-8")

    expected_bytes = canonical_policy_json_bytes(BASE_DOCUMENT)
    assert canonical_policy_json_bytes(reversed_document) == expected_bytes
    assert get_policy_sha256(path) == policy_sha256(BASE_DOCUMENT)


def test_expected_sha_matches_and_mismatch_fails_closed() -> None:
    expected_sha = get_policy_sha256(POLICY_PATH)

    assert load_policy_config(POLICY_PATH, expected_sha).schema == BASE_DOCUMENT["schema"]
    with pytest.raises(PolicyValidationError, match="policy SHA-256 mismatch"):
        load_policy_config(POLICY_PATH, "0" * 64)


def test_policy_is_immutable() -> None:
    policy = load_policy_config(POLICY_PATH)

    with pytest.raises(AttributeError):
        policy.max_positions = 4  # type: ignore[misc]

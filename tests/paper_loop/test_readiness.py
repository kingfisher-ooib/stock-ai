from dataclasses import FrozenInstanceError

import pytest

from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.readiness import (
    MarketEvidence,
    MarketReadiness,
    ReadinessError,
    SyntheticReadiness,
    SyntheticSource,
    require_market_readiness,
    require_run_readiness,
)


SHA_A = "a" * 64
SHA_B = "b" * 64


def _source(source_id: str = "fixture-bars") -> SyntheticSource:
    return SyntheticSource(source_id=source_id, sha256=SHA_A, synthetic=True)


def _readiness(**changes: object) -> SyntheticReadiness:
    values = {
        "fixture_id": "paper-loop-fixture-1",
        "fixture_sha256": SHA_B,
        "sources": (_source(),),
    }
    values.update(changes)
    return SyntheticReadiness(**values)  # type: ignore[arg-type]


def test_synthetic_mode_accepts_only_synthetic_readiness_and_is_never_market_qualified() -> None:
    readiness = _readiness()

    assert require_run_readiness(RunMode.SYNTHETIC_REHEARSAL, readiness) is readiness
    assert readiness.qualified_for_market_observation is False
    assert readiness.document()["qualified_for_market_observation"] is False


def test_readiness_hash_is_deterministic_independent_of_source_tuple_order() -> None:
    left = _readiness(sources=(_source("b"), _source("a")))
    right = _readiness(sources=(_source("a"), _source("b")))

    assert left.readiness_sha256 == right.readiness_sha256


def test_market_observation_is_fail_closed() -> None:
    with pytest.raises(ReadinessError, match="MARKET_OBSERVATION is blocked"):
        require_run_readiness(RunMode.MARKET_OBSERVATION, _readiness())


def _market_evidence(known_at: str = "2026-12-16T07:00:00Z") -> tuple[MarketEvidence, ...]:
    categories = (
        "ohlcv_calendar", "trading_halt", "lot_history", "tick_and_price_limit",
        "corporate_actions", "distributions", "execution_cost", "model_fill_assumption",
        "period_classification",
    )
    return tuple(MarketEvidence(category, "PASS", f"evidence-{index}", SHA_A, known_at)
                 for index, category in enumerate(categories))


def test_market_readiness_requires_all_named_pass_evidence_before_decision() -> None:
    readiness = MarketReadiness("1475", "2026-12-16", SHA_A, "2026-12-16T07:05:00Z", _market_evidence())
    assert require_market_readiness(readiness, symbol="1475", trade_date="2026-12-16", policy_sha256=SHA_A) is readiness


def test_market_readiness_rejects_missing_late_or_mismatched_evidence() -> None:
    with pytest.raises(ReadinessError, match="every evidence"):
        MarketReadiness("1475", "2026-12-16", SHA_A, "2026-12-16T07:05:00Z", _market_evidence()[:-1])
    with pytest.raises(ReadinessError, match="after decision"):
        MarketReadiness("1475", "2026-12-16", SHA_A, "2026-12-16T07:05:00Z", _market_evidence("2026-12-16T07:06:00Z"))


@pytest.mark.parametrize(
    "changes",
    [
        {"fixture_id": ""},
        {"fixture_sha256": "A" * 64},
        {"fixture_sha256": "short"},
        {"sources": ()},
        {"sources": [_source()]},
        {"sources": (_source(), _source())},
        {"schema": "other"},
    ],
)
def test_synthetic_readiness_rejects_missing_or_ambiguous_contract_values(
    changes: dict[str, object]
) -> None:
    with pytest.raises(ReadinessError):
        _readiness(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"source_id": ""},
        {"sha256": "A" * 64},
        {"sha256": "short"},
        {"synthetic": False},
        {"synthetic": 1},
    ],
)
def test_source_rejects_unknown_or_non_synthetic_input(changes: dict[str, object]) -> None:
    values = {"source_id": "fixture-bars", "sha256": SHA_A, "synthetic": True}
    values.update(changes)
    with pytest.raises(ReadinessError):
        SyntheticSource(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize("mode", ["SYNTHETIC_REHEARSAL", True, None])
def test_mode_type_confusion_is_rejected(mode: object) -> None:
    with pytest.raises(ReadinessError, match="mode must be"):
        require_run_readiness(mode, _readiness())  # type: ignore[arg-type]


def test_readiness_and_source_records_are_immutable() -> None:
    readiness = _readiness()
    with pytest.raises(FrozenInstanceError):
        readiness.fixture_id = "other"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        readiness.sources[0].synthetic = False  # type: ignore[misc]

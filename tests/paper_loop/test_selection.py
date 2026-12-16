from decimal import Decimal

import pytest

from stock_ai.paper_loop.policy import load_policy_config
from stock_ai.paper_loop.selection import (
    ConfirmedBar,
    ExclusionReason,
    SelectionValidationError,
    SymbolHistory,
    evaluate_symbol,
    select_candidates,
)


POLICY = load_policy_config("config/after-close-paper-v1.json")


def _trend_bars(*, current_volume: int = 300, breakout: bool = True) -> tuple[ConfirmedBar, ...]:
    bars = []
    for index in range(61):
        close = Decimal("100") + Decimal(index)
        bars.append(
            ConfirmedBar(
                high=close + Decimal("1"),
                low=close - Decimal("1"),
                close=close,
                volume=100,
            )
        )
    latest = bars[-1]
    close = Decimal("200") if breakout else latest.close
    bars[-1] = ConfirmedBar(
        high=close + Decimal("1"),
        low=close - Decimal("1"),
        close=close,
        volume=current_volume,
    )
    return tuple(bars)


def _history(symbol: str = "1475", **changes: object) -> SymbolHistory:
    values = {
        "symbol": symbol,
        "bars": _trend_bars(),
        "readiness_pass": True,
        "volume_scale_certified": True,
    }
    values.update(changes)
    return SymbolHistory(**values)  # type: ignore[arg-type]


def test_c_signal_uses_previous_20_average_not_existing_feature_volume_ratio() -> None:
    result = evaluate_symbol(_history(), policy=POLICY)

    assert result.eligible
    assert "C" in result.signals
    assert result.prior20_volume_ratio == Decimal("3")
    assert result.turnover_yen == Decimal("60000")


def test_integer_volume_gate_is_exact_at_1_point_5_and_below_it_fails() -> None:
    exact = evaluate_symbol(_history(bars=_trend_bars(current_volume=150)), policy=POLICY)
    below = evaluate_symbol(_history(bars=_trend_bars(current_volume=149)), policy=POLICY)

    assert exact.eligible and exact.prior20_volume_ratio == Decimal("1.5")
    assert below.exclusion_reason is ExclusionReason.VOLUME_GATE_FAILED


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"readiness_pass": False}, ExclusionReason.READINESS_BLOCKED),
        ({"bars": _trend_bars()[:60]}, ExclusionReason.INSUFFICIENT_HISTORY),
        ({"volume_scale_certified": False}, ExclusionReason.VOLUME_SCALE_UNCERTIFIED),
        ({"has_open_position": True}, ExclusionReason.ALREADY_OPEN),
        ({"has_pending_open": True}, ExclusionReason.PENDING_OPEN),
    ],
)
def test_safety_gates_exclude_before_candidate_signal_calculation(
    changes: dict[str, object], reason: ExclusionReason
) -> None:
    assert evaluate_symbol(_history(**changes), policy=POLICY).exclusion_reason is reason


def test_zero_prior_volume_fails_closed_without_division_or_invented_ratio() -> None:
    bars = list(_trend_bars())
    for index in range(-21, -1):
        bar = bars[index]
        bars[index] = ConfirmedBar(bar.high, bar.low, bar.close, 0)

    result = evaluate_symbol(_history(bars=tuple(bars)), policy=POLICY)
    assert result.exclusion_reason is ExclusionReason.VOLUME_GATE_FAILED
    assert result.prior20_volume_ratio is None


def test_no_signal_is_distinct_from_safety_block() -> None:
    bars = list(_trend_bars())
    bars[-1] = ConfirmedBar(
        high=Decimal("151"), low=Decimal("149"), close=Decimal("150"), volume=300
    )

    result = evaluate_symbol(_history(bars=tuple(bars)), policy=POLICY)
    assert result.exclusion_reason is ExclusionReason.NO_SIGNAL
    assert result.prior20_volume_ratio == Decimal("3")


def test_ranking_uses_signal_count_volume_ratio_turnover_and_fixed_symbol_order() -> None:
    first = _history("1475", bars=_trend_bars(current_volume=300))
    second = _history("1306", bars=_trend_bars(current_volume=400))
    third = _history("1321", bars=_trend_bars(current_volume=400))

    selected = select_candidates(
        [third, first, second], policy=POLICY, open_positions=0, pending_open_count=0
    )
    assert [result.symbol for result in selected] == ["1306", "1321", "1475"]


def test_capacity_includes_open_and_pending_positions() -> None:
    selected = select_candidates(
        [_history("1475"), _history("1306")],
        policy=POLICY,
        open_positions=2,
        pending_open_count=0,
    )
    assert [result.symbol for result in selected] == ["1475"]
    assert (
        select_candidates(
            [_history()], policy=POLICY, open_positions=3, pending_open_count=0
        )
        == ()
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"bars": list(_trend_bars())},
        {"readiness_pass": 1},
        {"volume_scale_certified": "true"},
    ],
)
def test_history_contract_rejects_type_confusion(changes: dict[str, object]) -> None:
    with pytest.raises(SelectionValidationError):
        _history(**changes)


def test_evaluation_rejects_unallowed_symbol() -> None:
    with pytest.raises(SelectionValidationError, match="not allowed"):
        evaluate_symbol(_history("9999"), policy=POLICY)


@pytest.mark.parametrize(
    "bar",
    [
        (Decimal("0"), Decimal("0"), Decimal("0"), 0),
        (Decimal("100"), Decimal("101"), Decimal("100"), 1),
        (Decimal("100"), Decimal("99"), Decimal("101"), 1),
        (Decimal("100"), Decimal("99"), Decimal("100"), True),
    ],
)
def test_bar_contract_rejects_invalid_prices_and_volume(
    bar: tuple[Decimal, Decimal, Decimal, object]
) -> None:
    with pytest.raises(SelectionValidationError):
        ConfirmedBar(*bar)  # type: ignore[arg-type]


def test_duplicate_and_unallowed_symbol_lists_are_rejected() -> None:
    with pytest.raises(SelectionValidationError, match="unique"):
        select_candidates(
            [_history(), _history()], policy=POLICY, open_positions=0, pending_open_count=0
        )
    with pytest.raises(SelectionValidationError, match="not allowed"):
        select_candidates(
            [_history("9999")], policy=POLICY, open_positions=0, pending_open_count=0
        )


@pytest.mark.parametrize("count", [True, 1.0, "1", -1])
def test_position_capacity_rejects_type_confusion_and_negative_counts(count: object) -> None:
    with pytest.raises(SelectionValidationError):
        select_candidates(
            [_history()], policy=POLICY, open_positions=count, pending_open_count=0  # type: ignore[arg-type]
        )

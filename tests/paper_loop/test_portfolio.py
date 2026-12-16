from decimal import Decimal

import pytest

from stock_ai.paper_loop.policy import load_policy_config
from stock_ai.paper_loop.portfolio import (
    EntryOutcome,
    EntryTerms,
    ExitOutcome,
    ExitReason,
    OpenObservation,
    PortfolioValidationError,
    create_order_intent,
    create_exit_intent,
    model_close,
    model_fill,
)


POLICY = load_policy_config("config/after-close-paper-v1.json")


def _terms(**changes: object) -> EntryTerms:
    values = {"symbol": "1475", "previous_close": Decimal("100"), "atr14": Decimal("2"), "lot_size": 10, "lot_basis_id": "basis-1", "certified": True}
    values.update(changes)
    return EntryTerms(**values)  # type: ignore[arg-type]


def _intent():
    result = create_order_intent(_terms(), policy=POLICY, available_cash_yen=Decimal("100000"))
    assert result is not None
    return result


def _open(**changes: object) -> OpenObservation:
    values = {"symbol": "1475", "reference_open_yen": Decimal("100"), "halted": False, "tick_size_yen": Decimal("0.1"), "lower_limit_yen": Decimal("80"), "upper_limit_yen": Decimal("120"), "lot_basis_id": "basis-1", "terms_certified": True}
    values.update(changes)
    return OpenObservation(**values)  # type: ignore[arg-type]


def test_order_intent_freezes_cap_stop_lot_fee_and_reservation() -> None:
    intent = _intent()
    assert intent.buy_limit_yen == Decimal("101")
    assert intent.stop_reference_yen == Decimal("98")
    assert intent.one_way_impact_bps == Decimal("5")
    assert intent.quantity % intent.lot_size == 0
    assert intent.reserved_cash_yen == Decimal("101.0505") * intent.quantity


def test_order_intent_returns_none_when_minimum_lot_is_not_feasible() -> None:
    assert create_order_intent(_terms(lot_size=1000), policy=POLICY, available_cash_yen=Decimal("100000")) is None


@pytest.mark.parametrize("cash", [Decimal("0"), Decimal("100"), Decimal("-1"), "100000", 100000])
def test_order_intent_rejects_invalid_or_insufficient_cash(cash: object) -> None:
    if cash in (Decimal("0"), Decimal("100")):
        assert create_order_intent(_terms(), policy=POLICY, available_cash_yen=cash) is None
    else:
        with pytest.raises(PortfolioValidationError):
            create_order_intent(_terms(), policy=POLICY, available_cash_yen=cash)  # type: ignore[arg-type]


def test_model_fill_uses_only_open_observation_and_keeps_reference_separate() -> None:
    fill = model_fill(_intent(), _open())
    assert fill.outcome is EntryOutcome.MODEL_FILLED
    assert fill.reference_open_yen == Decimal("100")
    assert fill.modeled_effective_price_yen == Decimal("100.0500")


@pytest.mark.parametrize(
    ("changes", "outcome", "reason"),
    [
        ({"reference_open_yen": Decimal("102")}, EntryOutcome.CANCELLED_GAP, "CAP_GAP"),
        ({"reference_open_yen": Decimal("98")}, EntryOutcome.CANCELLED_GAP, "STOP_GAP"),
        ({"halted": True}, EntryOutcome.CANCELLED_EVENT, "TRADING_HALT"),
        ({"terms_certified": False}, EntryOutcome.CANCELLED_EVENT, "UNCERTIFIED_TERMS"),
        ({"tick_size_yen": None}, EntryOutcome.CANCELLED_EVENT, "UNCERTIFIED_TERMS"),
        ({"lot_basis_id": "other"}, EntryOutcome.CANCELLED_EVENT, "UNCERTIFIED_TERMS"),
        ({"reference_open_yen": Decimal("100.05")}, EntryOutcome.CANCELLED_EVENT, "INVALID_REFERENCE_OPEN"),
    ],
)
def test_model_fill_cancels_on_all_certified_open_gate_failures(changes: dict[str, object], outcome: EntryOutcome, reason: str) -> None:
    fill = model_fill(_intent(), _open(**changes))
    assert fill.outcome is outcome
    assert fill.reason == reason


def test_model_fill_rejects_mismatched_symbol() -> None:
    with pytest.raises(PortfolioValidationError, match="symbols differ"):
        model_fill(_intent(), _open(symbol="1306"))


@pytest.mark.parametrize("changes", [{"previous_close": Decimal("0")}, {"atr14": Decimal("100")}, {"lot_size": True}, {"certified": False}])
def test_entry_terms_fail_closed(changes: dict[str, object]) -> None:
    if changes == {"atr14": Decimal("100")}:
        with pytest.raises(PortfolioValidationError, match="stop reference"):
            create_order_intent(_terms(**changes), policy=POLICY, available_cash_yen=Decimal("100000"))
    else:
        with pytest.raises(PortfolioValidationError):
            _terms(**changes)


def _exit_intent(**changes: object):
    values = {
        "symbol": "1475",
        "quantity": 10,
        "lot_basis_id": "basis-1",
        "stop_reference_yen": Decimal("98"),
        "close_yen": Decimal("100"),
        "sma20_yen": Decimal("90"),
        "holding_sessions": 1,
        "policy": POLICY,
    }
    values.update(changes)
    return create_exit_intent(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"close_yen": Decimal("98"), "sma20_yen": Decimal("110"), "holding_sessions": 5}, ExitReason.STOP_SIGNAL),
        ({"close_yen": Decimal("100"), "sma20_yen": Decimal("100"), "holding_sessions": 5}, ExitReason.SMA_EXIT),
        ({"holding_sessions": 5}, ExitReason.TIME_EXIT),
    ],
)
def test_exit_priority_is_stop_then_sma_then_time(changes: dict[str, object], reason: ExitReason) -> None:
    intent = _exit_intent(**changes)
    assert intent is not None
    assert intent.reason is reason


def test_exit_intent_is_not_created_without_a_fixed_exit_condition() -> None:
    assert _exit_intent() is None


def test_model_close_uses_open_only_and_halt_remains_pending() -> None:
    intent = _exit_intent(holding_sessions=5)
    assert intent is not None
    closed = model_close(intent, _open())
    halted = model_close(intent, _open(halted=True))

    assert closed.outcome is ExitOutcome.MODEL_CLOSED
    assert closed.reference_open_yen == Decimal("100")
    assert closed.modeled_effective_price_yen == Decimal("99.9500")
    assert halted.outcome is ExitOutcome.PENDING_EXIT
    assert halted.reference_open_yen is None


@pytest.mark.parametrize(
    "changes",
    [
        {"terms_certified": False},
        {"tick_size_yen": None},
        {"lot_basis_id": "other"},
        {"reference_open_yen": Decimal("100.05")},
    ],
)
def test_model_close_blocks_position_on_unknown_or_invalid_market_terms(changes: dict[str, object]) -> None:
    intent = _exit_intent(holding_sessions=5)
    assert intent is not None
    assert model_close(intent, _open(**changes)).outcome is ExitOutcome.POSITION_EVENT_BLOCKED


@pytest.mark.parametrize("changes", [{"quantity": True}, {"holding_sessions": 0}, {"stop_reference_yen": Decimal("0")}, {"symbol": ""}])
def test_exit_intent_rejects_type_confusion_and_invalid_values(changes: dict[str, object]) -> None:
    with pytest.raises(PortfolioValidationError):
        _exit_intent(**changes)

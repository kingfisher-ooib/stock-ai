"""Frozen entry intents and next-open model-fill checks; no broker integration."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN
from enum import Enum
from typing import Any

from .policy import AfterClosePaperPolicy


class PortfolioValidationError(ValueError):
    """Raised for missing certified market terms or ambiguous money values."""


class EntryOutcome(str, Enum):
    MODEL_FILLED = "MODEL_FILLED"
    CANCELLED_GAP = "CANCELLED_GAP"
    CANCELLED_EVENT = "CANCELLED_EVENT"
    CANCELLED_SIZE = "CANCELLED_SIZE"


class ExitReason(str, Enum):
    STOP_SIGNAL = "STOP_SIGNAL"
    SMA_EXIT = "SMA_EXIT"
    TIME_EXIT = "TIME_EXIT"


class ExitOutcome(str, Enum):
    MODEL_CLOSED = "MODEL_CLOSED"
    PENDING_EXIT = "PENDING_EXIT"
    POSITION_EVENT_BLOCKED = "POSITION_EVENT_BLOCKED"


def _decimal(name: str, value: Any, *, positive: bool = False) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise PortfolioValidationError(f"{name} must be a finite nonnegative Decimal")
    if positive and value == 0:
        raise PortfolioValidationError(f"{name} must be positive")
    return value


def _quantity(value: Any, name: str = "quantity") -> int:
    if type(value) is not int or value < 1:
        raise PortfolioValidationError(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True)
class EntryTerms:
    symbol: str
    previous_close: Decimal
    atr14: Decimal
    lot_size: int
    lot_basis_id: str
    certified: bool

    def __post_init__(self) -> None:
        if type(self.symbol) is not str or not self.symbol:
            raise PortfolioValidationError("symbol is required")
        _decimal("previous_close", self.previous_close, positive=True)
        _decimal("atr14", self.atr14, positive=True)
        _quantity(self.lot_size, "lot_size")
        if type(self.lot_basis_id) is not str or not self.lot_basis_id:
            raise PortfolioValidationError("lot_basis_id is required")
        if self.certified is not True:
            raise PortfolioValidationError("entry terms must be certified")


@dataclass(frozen=True)
class OrderIntent:
    symbol: str
    quantity: int
    lot_size: int
    lot_basis_id: str
    buy_limit_yen: Decimal
    stop_reference_yen: Decimal
    one_way_impact_bps: Decimal
    fee_per_side_yen: Decimal
    reserved_cash_yen: Decimal


@dataclass(frozen=True)
class OpenObservation:
    symbol: str
    reference_open_yen: Decimal
    halted: bool
    tick_size_yen: Decimal | None
    lower_limit_yen: Decimal | None
    upper_limit_yen: Decimal | None
    lot_basis_id: str | None
    terms_certified: bool

    def __post_init__(self) -> None:
        if type(self.symbol) is not str or not self.symbol:
            raise PortfolioValidationError("symbol is required")
        _decimal("reference_open_yen", self.reference_open_yen, positive=True)
        if type(self.halted) is not bool or type(self.terms_certified) is not bool:
            raise PortfolioValidationError("halted and terms_certified must be bool")
        for name, value in (
            ("tick_size_yen", self.tick_size_yen),
            ("lower_limit_yen", self.lower_limit_yen),
            ("upper_limit_yen", self.upper_limit_yen),
        ):
            if value is not None:
                _decimal(name, value, positive=True)
        if self.lot_basis_id is not None and (
            type(self.lot_basis_id) is not str or not self.lot_basis_id
        ):
            raise PortfolioValidationError("lot_basis_id must be nonempty when present")


@dataclass(frozen=True)
class ModelFill:
    outcome: EntryOutcome
    reference_open_yen: Decimal
    modeled_effective_price_yen: Decimal | None
    reserved_cash_yen: Decimal
    reason: str


@dataclass(frozen=True)
class ExitIntent:
    symbol: str
    quantity: int
    lot_basis_id: str
    stop_reference_yen: Decimal
    reason: ExitReason
    one_way_impact_bps: Decimal
    fee_per_side_yen: Decimal


@dataclass(frozen=True)
class ModelClose:
    outcome: ExitOutcome
    reference_open_yen: Decimal | None
    modeled_effective_price_yen: Decimal | None
    reason: str


def _impact(policy: AfterClosePaperPolicy) -> Decimal:
    if not isinstance(policy, AfterClosePaperPolicy):
        raise PortfolioValidationError("policy must be AfterClosePaperPolicy")
    impact = policy.spread_bps / Decimal("2") + policy.slippage_bps
    if impact != Decimal("5"):
        raise PortfolioValidationError("policy one-way impact must equal 5 bps")
    return impact


def _round_down_lot(quantity: Decimal, lot_size: int) -> int:
    lots = (quantity / lot_size).to_integral_value(rounding=ROUND_DOWN)
    return int(lots) * lot_size


def create_order_intent(
    terms: EntryTerms,
    *,
    policy: AfterClosePaperPolicy,
    available_cash_yen: Decimal,
) -> OrderIntent | None:
    """Freeze a next-open intent, or return None when no minimum lot is feasible."""
    cash = _decimal("available_cash_yen", available_cash_yen)
    impact = _impact(policy)
    cap = terms.previous_close * policy.entry_cap_ratio
    stop = terms.previous_close - terms.atr14
    if stop <= 0:
        raise PortfolioValidationError("stop reference must be positive")
    effective_entry = cap * (Decimal("1") + impact / Decimal("10000"))
    effective_stop = stop * (Decimal("1") - impact / Decimal("10000"))
    per_unit_loss = effective_entry - effective_stop
    if per_unit_loss <= 0:
        raise PortfolioValidationError("per-unit modeled loss must be positive")
    round_trip_fee = policy.fee_per_side_yen * Decimal("2")
    risk_quantity = (policy.trade_risk_yen - round_trip_fee) / per_unit_loss
    position_quantity = (policy.initial_cash_yen * policy.max_position_ratio) / effective_entry
    cash_quantity = (cash - policy.fee_per_side_yen) / effective_entry
    quantity = _round_down_lot(
        min(risk_quantity, position_quantity, cash_quantity), terms.lot_size
    )
    if quantity < terms.lot_size:
        return None
    reservation = effective_entry * quantity + policy.fee_per_side_yen
    return OrderIntent(
        symbol=terms.symbol,
        quantity=quantity,
        lot_size=terms.lot_size,
        lot_basis_id=terms.lot_basis_id,
        buy_limit_yen=cap,
        stop_reference_yen=stop,
        one_way_impact_bps=impact,
        fee_per_side_yen=policy.fee_per_side_yen,
        reserved_cash_yen=reservation,
    )


def _is_tick_aligned(price: Decimal, tick: Decimal) -> bool:
    return (price / tick).to_integral_value() * tick == price


def model_fill(intent: OrderIntent, observation: OpenObservation) -> ModelFill:
    """Decide a model fill from next-open-only data; never treats it as real execution."""
    if not isinstance(intent, OrderIntent) or not isinstance(observation, OpenObservation):
        raise PortfolioValidationError("intent and observation have required contract types")
    if intent.symbol != observation.symbol:
        raise PortfolioValidationError("intent and open observation symbols differ")
    if observation.halted:
        return ModelFill(EntryOutcome.CANCELLED_EVENT, observation.reference_open_yen, None, intent.reserved_cash_yen, "TRADING_HALT")
    if (
        observation.terms_certified is not True
        or observation.tick_size_yen is None
        or observation.lower_limit_yen is None
        or observation.upper_limit_yen is None
        or observation.lot_basis_id != intent.lot_basis_id
    ):
        return ModelFill(EntryOutcome.CANCELLED_EVENT, observation.reference_open_yen, None, intent.reserved_cash_yen, "UNCERTIFIED_TERMS")
    if not (
        observation.lower_limit_yen <= observation.reference_open_yen <= observation.upper_limit_yen
        and _is_tick_aligned(observation.reference_open_yen, observation.tick_size_yen)
    ):
        return ModelFill(EntryOutcome.CANCELLED_EVENT, observation.reference_open_yen, None, intent.reserved_cash_yen, "INVALID_REFERENCE_OPEN")
    if observation.reference_open_yen <= intent.stop_reference_yen:
        return ModelFill(EntryOutcome.CANCELLED_GAP, observation.reference_open_yen, None, intent.reserved_cash_yen, "STOP_GAP")
    effective = observation.reference_open_yen * (
        Decimal("1") + intent.one_way_impact_bps / Decimal("10000")
    )
    required_cash = effective * intent.quantity + intent.fee_per_side_yen
    if effective > intent.buy_limit_yen:
        return ModelFill(EntryOutcome.CANCELLED_GAP, observation.reference_open_yen, effective, intent.reserved_cash_yen, "CAP_GAP")
    if required_cash > intent.reserved_cash_yen:
        return ModelFill(EntryOutcome.CANCELLED_GAP, observation.reference_open_yen, effective, intent.reserved_cash_yen, "RESERVATION_INSUFFICIENT")
    return ModelFill(EntryOutcome.MODEL_FILLED, observation.reference_open_yen, effective, intent.reserved_cash_yen, "MODEL_OPEN_FILL")


def create_exit_intent(
    *,
    symbol: str,
    quantity: int,
    lot_basis_id: str,
    stop_reference_yen: Decimal,
    close_yen: Decimal,
    sma20_yen: Decimal,
    holding_sessions: int,
    policy: AfterClosePaperPolicy,
) -> ExitIntent | None:
    """Freeze an exit only when the pre-registered priority rule is triggered."""
    if type(symbol) is not str or not symbol:
        raise PortfolioValidationError("symbol is required")
    _quantity(quantity)
    if type(lot_basis_id) is not str or not lot_basis_id:
        raise PortfolioValidationError("lot_basis_id is required")
    stop = _decimal("stop_reference_yen", stop_reference_yen, positive=True)
    close = _decimal("close_yen", close_yen, positive=True)
    sma20 = _decimal("sma20_yen", sma20_yen, positive=True)
    if type(holding_sessions) is not int or holding_sessions < 1:
        raise PortfolioValidationError("holding_sessions must be a positive integer")
    impact = _impact(policy)
    if close <= stop:
        reason = ExitReason.STOP_SIGNAL
    elif close <= sma20:
        reason = ExitReason.SMA_EXIT
    elif holding_sessions >= policy.max_holding_sessions:
        reason = ExitReason.TIME_EXIT
    else:
        return None
    return ExitIntent(
        symbol=symbol,
        quantity=quantity,
        lot_basis_id=lot_basis_id,
        stop_reference_yen=stop,
        reason=reason,
        one_way_impact_bps=impact,
        fee_per_side_yen=policy.fee_per_side_yen,
    )


def model_close(intent: ExitIntent, observation: OpenObservation) -> ModelClose:
    """Model a next-open close from open-only data; halted exits remain pending."""
    if not isinstance(intent, ExitIntent) or not isinstance(observation, OpenObservation):
        raise PortfolioValidationError("intent and observation have required contract types")
    if intent.symbol != observation.symbol:
        raise PortfolioValidationError("intent and open observation symbols differ")
    if observation.halted:
        return ModelClose(ExitOutcome.PENDING_EXIT, None, None, "TRADING_HALT")
    if (
        observation.terms_certified is not True
        or observation.tick_size_yen is None
        or observation.lower_limit_yen is None
        or observation.upper_limit_yen is None
        or observation.lot_basis_id != intent.lot_basis_id
    ):
        return ModelClose(ExitOutcome.POSITION_EVENT_BLOCKED, None, None, "UNCERTIFIED_TERMS")
    if not (
        observation.lower_limit_yen <= observation.reference_open_yen <= observation.upper_limit_yen
        and _is_tick_aligned(observation.reference_open_yen, observation.tick_size_yen)
    ):
        return ModelClose(ExitOutcome.POSITION_EVENT_BLOCKED, None, None, "INVALID_REFERENCE_OPEN")
    effective = observation.reference_open_yen * (
        Decimal("1") - intent.one_way_impact_bps / Decimal("10000")
    )
    return ModelClose(
        ExitOutcome.MODEL_CLOSED,
        observation.reference_open_yen,
        effective,
        "MODEL_OPEN_CLOSE",
    )

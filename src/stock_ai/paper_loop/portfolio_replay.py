"""Deterministic synthetic portfolio replay; never creates fills or prices."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Mapping

from .ledger import EventLedger


class PortfolioReplayError(ValueError):
    """Raised when an event cannot be applied to the modeled portfolio state."""


def _money(
    payload: Mapping[str, object], field: str, *, positive: bool = False, allow_negative: bool = False
) -> Decimal:
    value = payload.get(field)
    if not isinstance(value, str):
        raise PortfolioReplayError(f"{field} must be a Decimal string")
    try:
        result = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise PortfolioReplayError(f"{field} must be a Decimal string") from exc
    if not result.is_finite() or (not allow_negative and result < 0) or (positive and result == 0):
        raise PortfolioReplayError(f"{field} must be finite and {'positive' if positive else 'nonnegative'}")
    return result


def _symbol(payload: Mapping[str, object]) -> str:
    value = payload.get("symbol")
    if not isinstance(value, str) or not value:
        raise PortfolioReplayError("event requires symbol")
    return value


def _quantity(payload: Mapping[str, object]) -> int:
    value = payload.get("quantity")
    if type(value) is not int or value < 1:
        raise PortfolioReplayError("event requires positive integer quantity")
    return value


@dataclass(frozen=True)
class ReplayedPosition:
    symbol: str
    quantity: int
    entry_cash_yen: Decimal
    exit_pending: bool


@dataclass(frozen=True)
class ReplayedPortfolio:
    initial_cash_yen: Decimal
    cash_book_yen: Decimal
    reserved_cash_yen: Decimal
    unsettled_proceeds_yen: Decimal
    realized_modeled_pnl_yen: Decimal
    pending_orders: Mapping[str, Decimal]
    positions: Mapping[str, ReplayedPosition]

    @property
    def available_cash_yen(self) -> Decimal:
        return self.cash_book_yen - self.reserved_cash_yen


def replay_synthetic_portfolio(
    ledger: EventLedger, *, initial_cash_yen: Decimal = Decimal("100000")
) -> ReplayedPortfolio:
    """Replay frozen synthetic events and keep unsettled sale proceeds unavailable."""
    if not isinstance(ledger, EventLedger):
        raise PortfolioReplayError("ledger must be an EventLedger")
    if not isinstance(initial_cash_yen, Decimal) or not initial_cash_yen.is_finite() or initial_cash_yen < 0:
        raise PortfolioReplayError("initial_cash_yen must be nonnegative Decimal")
    cash = initial_cash_yen
    reserved = Decimal("0")
    unsettled = Decimal("0")
    realized = Decimal("0")
    pending: dict[str, Decimal] = {}
    positions: dict[str, ReplayedPosition] = {}
    for event in ledger.scan().events:
        payload = event.payload
        if event.event_type == "ORDER_INTENT":
            symbol = _symbol(payload)
            if symbol in pending or symbol in positions:
                raise PortfolioReplayError("duplicate pending or open symbol")
            amount = _money(payload, "reserved_cash_yen", positive=True)
            if reserved + amount > cash:
                raise PortfolioReplayError("reserved cash exceeds book cash")
            pending[symbol] = amount
            reserved += amount
        elif event.event_type in {"CANCELLED_GAP", "CANCELLED_EVENT", "CANCELLED_SIZE"}:
            symbol = _symbol(payload)
            amount = pending.pop(symbol, None)
            if amount is None:
                raise PortfolioReplayError("cancellation has no pending order")
            reserved -= amount
        elif event.event_type == "MODEL_FILLED":
            symbol = _symbol(payload)
            amount = pending.pop(symbol, None)
            if amount is None:
                raise PortfolioReplayError("MODEL_FILLED has no pending order")
            entry_cash = _money(payload, "entry_cash_yen", positive=True)
            quantity = _quantity(payload)
            if entry_cash > amount or entry_cash > cash:
                raise PortfolioReplayError("model fill exceeds reservation or cash")
            reserved -= amount
            cash -= entry_cash
            positions[symbol] = ReplayedPosition(symbol, quantity, entry_cash, False)
        elif event.event_type == "EXIT_INTENT":
            symbol = _symbol(payload)
            position = positions.get(symbol)
            if position is None or position.exit_pending:
                raise PortfolioReplayError("EXIT_INTENT has no open position")
            positions[symbol] = ReplayedPosition(symbol, position.quantity, position.entry_cash_yen, True)
        elif event.event_type == "MODEL_CLOSED":
            symbol = _symbol(payload)
            position = positions.pop(symbol, None)
            if position is None or not position.exit_pending:
                raise PortfolioReplayError("MODEL_CLOSED has no pending exit")
            if _quantity(payload) != position.quantity:
                raise PortfolioReplayError("model close quantity differs from position")
            net_exit = _money(payload, "net_exit_cash_yen", positive=True)
            pnl = _money(payload, "synthetic_modeled_pnl_yen", allow_negative=True)
            if pnl != net_exit - position.entry_cash_yen:
                raise PortfolioReplayError("model close PnL differs from entry and exit cash")
            unsettled += net_exit
            realized += pnl
        elif event.event_type == "CASH_SETTLED":
            amount = _money(payload, "amount_yen", positive=True)
            if amount > unsettled:
                raise PortfolioReplayError("cash settlement exceeds unsettled proceeds")
            unsettled -= amount
            cash += amount
    return ReplayedPortfolio(
        initial_cash_yen=initial_cash_yen, cash_book_yen=cash,
        reserved_cash_yen=reserved, unsettled_proceeds_yen=unsettled,
        realized_modeled_pnl_yen=realized,
        pending_orders=MappingProxyType(dict(sorted(pending.items()))),
        positions=MappingProxyType(dict(sorted(positions.items()))),
    )

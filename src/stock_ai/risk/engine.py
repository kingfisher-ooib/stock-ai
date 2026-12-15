"""Deterministic risk gate. It has no broker or network adapter."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from math import floor, isfinite

from stock_ai.ai.mlx_client import TradeDecision
from stock_ai.config import Settings


@dataclass(frozen=True)
class OrderCandidate:
    symbol: str
    action: str
    quantity: int
    reference_price: float
    stop_price: float | None


@dataclass(frozen=True)
class RiskAssessment:
    approved: bool
    reason: str
    candidate: OrderCandidate | None = None


class RiskEngine:
    def __init__(self, lot_size: int = 10, settings: Settings | None = None):
        self.settings = settings or Settings()
        if type(lot_size) is not int or lot_size < 1:
            raise ValueError("lot_size must be a positive integer")
        self.lot_size = lot_size

    def assess(self, decision: TradeDecision, *, symbol: str, equity: float,
               daily_pnl: float, price: float, stop_price: float | None,
               current_quantity: int = 0,
               estimated_round_trip_fee_yen: float = 0.0,
               available_cash: float | None = None,
               estimated_buy_fee_yen: float = 0.0) -> RiskAssessment:
        def finite_number(value):
            if isinstance(value, bool):
                return False
            try:
                return isfinite(value)
            except (TypeError, ValueError, OverflowError):
                return False
        if (not isinstance(symbol, str) or not symbol.strip()
                or type(current_quantity) is not int or current_quantity < 0
                or not all(finite_number(v) for v in (
                    equity, daily_pnl, price, estimated_round_trip_fee_yen))):
            return RiskAssessment(False, "invalid account or price data")
        if equity <= 0 or price <= 0 or current_quantity < 0 or estimated_round_trip_fee_yen < 0:
            return RiskAssessment(False, "invalid account or price data")
        if decision.action == "HOLD":
            return RiskAssessment(False, "HOLD signal")
        if decision.confidence < self.settings.min_ai_confidence:
            return RiskAssessment(False, "AI confidence below minimum")
        if decision.action == "SELL":
            if current_quantity < self.lot_size:
                return RiskAssessment(False, "no full lot to exit")
            quantity = (current_quantity // self.lot_size) * self.lot_size
            return RiskAssessment(True, "exit candidate", OrderCandidate(symbol, "SELL", quantity, price, None))
        if daily_pnl <= -equity * self.settings.max_daily_loss_ratio:
            return RiskAssessment(False, "daily loss limit reached")
        if current_quantity:
            return RiskAssessment(False, "existing position; new buys disabled")
        # Equity includes invested assets and is not a buying-power balance.
        # Do not create a candidate when the caller cannot supply cash.
        if (not finite_number(available_cash) or not finite_number(estimated_buy_fee_yen)
                or available_cash < 0 or available_cash > equity or estimated_buy_fee_yen < 0
                or estimated_buy_fee_yen > estimated_round_trip_fee_yen):
            return RiskAssessment(False, "valid available cash required")
        if not finite_number(stop_price) or stop_price <= 0 or stop_price >= price:
            return RiskAssessment(False, "valid protective stop required")
        # Convert declared decimal values to exact rational quantities before
        # flooring: binary rounding can otherwise approve a lot costing more
        # than the declared cash, or exceeding the stated risk budget.
        def exact(value):
            return Fraction(Decimal(str(value)))
        unit_price, stop = exact(price), exact(stop_price)
        funds, buy_fee = exact(available_cash), exact(estimated_buy_fee_yen)
        total_equity = exact(equity)
        per_unit_risk = unit_price - stop
        risk_after_fees = total_equity * exact(self.settings.max_trade_loss_ratio) - exact(estimated_round_trip_fee_yen)
        max_by_risk = floor(risk_after_fees / per_unit_risk)
        max_by_position = floor(total_equity * exact(self.settings.max_position_ratio) / unit_price)
        max_by_cash = floor((funds - buy_fee) / unit_price)
        quantity = min(max_by_risk, max_by_position, max_by_cash)
        quantity = (quantity // self.lot_size) * self.lot_size
        if quantity < self.lot_size:
            return RiskAssessment(False, "minimum lot exceeds risk or position limit")
        return RiskAssessment(True, "buy candidate only; no broker connected",
                              OrderCandidate(symbol, "BUY", quantity, price, stop_price))

"""Deterministic A/B/C candidate selection from confirmed synthetic history."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Iterable

from stock_ai.features.technical import compute_features

from .policy import AfterClosePaperPolicy


class SelectionValidationError(ValueError):
    """Raised for malformed candidate inputs or a non-fixed policy."""


class ExclusionReason(str, Enum):
    READINESS_BLOCKED = "READINESS_BLOCKED"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
    INVALID_OHLCV = "INVALID_OHLCV"
    VOLUME_SCALE_UNCERTIFIED = "VOLUME_SCALE_UNCERTIFIED"
    VOLUME_GATE_FAILED = "VOLUME_GATE_FAILED"
    NO_SIGNAL = "NO_SIGNAL"
    ALREADY_OPEN = "ALREADY_OPEN"
    PENDING_OPEN = "PENDING_OPEN"


@dataclass(frozen=True)
class ConfirmedBar:
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int

    def __post_init__(self) -> None:
        for name, value in (
            ("high", self.high),
            ("low", self.low),
            ("close", self.close),
        ):
            if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
                raise SelectionValidationError(f"{name} must be a positive finite Decimal")
        if self.low > self.close or self.high < self.close or self.low > self.high:
            raise SelectionValidationError("invalid high/low/close relationship")
        if type(self.volume) is not int or self.volume < 0:
            raise SelectionValidationError("volume must be a nonnegative integer")


@dataclass(frozen=True)
class SymbolHistory:
    symbol: str
    bars: tuple[ConfirmedBar, ...]
    readiness_pass: bool
    volume_scale_certified: bool
    has_open_position: bool = False
    has_pending_open: bool = False

    def __post_init__(self) -> None:
        if type(self.symbol) is not str or not self.symbol:
            raise SelectionValidationError("symbol must be a nonempty string")
        if type(self.readiness_pass) is not bool:
            raise SelectionValidationError("readiness_pass must be bool")
        if type(self.volume_scale_certified) is not bool:
            raise SelectionValidationError("volume_scale_certified must be bool")
        if type(self.has_open_position) is not bool or type(self.has_pending_open) is not bool:
            raise SelectionValidationError("position flags must be bool")
        if not isinstance(self.bars, tuple) or not all(
            isinstance(bar, ConfirmedBar) for bar in self.bars
        ):
            raise SelectionValidationError("bars must be a tuple of ConfirmedBar")


@dataclass(frozen=True)
class SelectionResult:
    symbol: str
    signals: tuple[str, ...]
    prior20_volume_ratio: Decimal | None
    turnover_yen: Decimal | None
    stop_reference_yen: Decimal | None
    exclusion_reason: ExclusionReason | None

    @property
    def eligible(self) -> bool:
        return self.exclusion_reason is None

    @property
    def true_signal_count(self) -> int:
        return len(self.signals)


def _require_fixed_policy(policy: AfterClosePaperPolicy) -> None:
    if not isinstance(policy, AfterClosePaperPolicy):
        raise SelectionValidationError("policy must be AfterClosePaperPolicy")
    if (
        policy.history_sessions != 60
        or policy.volume_lookback_sessions != 20
        or policy.prior20_volume_ratio_minimum != Decimal("1.5")
        or policy.max_positions != 3
    ):
        raise SelectionValidationError("selection requires the fixed v1 policy")


def _features(history: SymbolHistory) -> dict[str, float]:
    bars = history.bars
    return compute_features(
        [float(bar.high) for bar in bars],
        [float(bar.low) for bar in bars],
        [float(bar.close) for bar in bars],
        [float(bar.volume) for bar in bars],
    )


def _prior20_volume_ratio(bars: tuple[ConfirmedBar, ...]) -> Decimal:
    current = bars[-1].volume
    previous_total = sum(bar.volume for bar in bars[-21:-1])
    if previous_total == 0:
        raise SelectionValidationError("previous 20-session volume mean is zero")
    return Decimal(current * 20) / Decimal(previous_total)


def _volume_gate_passes(bars: tuple[ConfirmedBar, ...]) -> bool:
    current = bars[-1].volume
    previous_total = sum(bar.volume for bar in bars[-21:-1])
    # Equivalent to current >= 1.5 * mean(previous 20), without float rounding.
    return 20 * current * 2 >= 3 * previous_total


def evaluate_symbol(
    history: SymbolHistory, *, policy: AfterClosePaperPolicy
) -> SelectionResult:
    """Evaluate one allowed symbol, returning a fail-closed exclusion when needed."""
    _require_fixed_policy(policy)
    if history.symbol not in policy.allowed_symbols:
        raise SelectionValidationError("symbol is not allowed by the fixed policy")
    if not history.readiness_pass:
        return SelectionResult(history.symbol, (), None, None, None, ExclusionReason.READINESS_BLOCKED)
    if len(history.bars) < policy.history_sessions + 1:
        return SelectionResult(history.symbol, (), None, None, None, ExclusionReason.INSUFFICIENT_HISTORY)
    if not history.volume_scale_certified:
        return SelectionResult(
            history.symbol,
            (),
            None,
            None,
            None,
            ExclusionReason.VOLUME_SCALE_UNCERTIFIED,
        )
    if history.has_open_position:
        return SelectionResult(history.symbol, (), None, None, None, ExclusionReason.ALREADY_OPEN)
    if history.has_pending_open:
        return SelectionResult(history.symbol, (), None, None, None, ExclusionReason.PENDING_OPEN)

    try:
        features = _features(history)
        ratio = _prior20_volume_ratio(history.bars)
    except (SelectionValidationError, ValueError, OverflowError) as exc:
        if isinstance(exc, SelectionValidationError):
            return SelectionResult(
                history.symbol, (), None, None, None, ExclusionReason.VOLUME_GATE_FAILED
            )
        return SelectionResult(
            history.symbol, (), None, None, None, ExclusionReason.INVALID_OHLCV
        )

    close = history.bars[-1].close
    previous20_high = max(bar.high for bar in history.bars[-21:-1])
    signals: list[str] = []
    if (
        float(close) > features["sma20"] > features["sma60"]
        and features["macd_histogram"] > 0
    ):
        signals.append("A")
    if (
        features["sma20"] > features["sma60"]
        and float(close) < features["sma20"]
        and 40 <= features["rsi14"] <= 50
    ):
        signals.append("B")
    if (
        features["sma20"] > features["sma60"]
        and close > previous20_high
        and _volume_gate_passes(history.bars)
    ):
        signals.append("C")

    turnover = close * history.bars[-1].volume
    stop = close - Decimal(str(features["atr14"]))
    if not _volume_gate_passes(history.bars):
        return SelectionResult(
            history.symbol,
            tuple(signals),
            ratio,
            turnover,
            stop,
            ExclusionReason.VOLUME_GATE_FAILED,
        )
    if not signals:
        return SelectionResult(
            history.symbol, (), ratio, turnover, stop, ExclusionReason.NO_SIGNAL
        )
    return SelectionResult(history.symbol, tuple(signals), ratio, turnover, stop, None)


def select_candidates(
    histories: Iterable[SymbolHistory],
    *,
    policy: AfterClosePaperPolicy,
    open_positions: int,
    pending_open_count: int,
) -> tuple[SelectionResult, ...]:
    """Rank eligible symbols using the fixed lexicographic v1 priority tuple."""
    _require_fixed_policy(policy)
    if type(open_positions) is not int or type(pending_open_count) is not int:
        raise SelectionValidationError("position counts must be integers")
    if open_positions < 0 or pending_open_count < 0:
        raise SelectionValidationError("position counts must be nonnegative")
    supplied = tuple(histories)
    symbols = [history.symbol for history in supplied]
    if len(symbols) != len(set(symbols)):
        raise SelectionValidationError("symbol histories must be unique")
    if any(symbol not in policy.allowed_symbols for symbol in symbols):
        raise SelectionValidationError("symbol is not allowed by the fixed policy")
    capacity = max(0, policy.max_positions - open_positions - pending_open_count)
    evaluated = [evaluate_symbol(history, policy=policy) for history in supplied]
    eligible = [result for result in evaluated if result.eligible]
    fixed_index = {symbol: index for index, symbol in enumerate(policy.allowed_symbols)}
    eligible.sort(
        key=lambda result: (
            -result.true_signal_count,
            -result.prior20_volume_ratio,  # type: ignore[operator]
            -result.turnover_yen,  # type: ignore[operator]
            fixed_index[result.symbol],
        )
    )
    return tuple(eligible[:capacity])

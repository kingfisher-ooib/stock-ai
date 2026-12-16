"""Fixed, deterministic analysis of synthetic modeled closes from the event ledger."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Mapping

from .ledger import EventLedger


class AnalysisError(ValueError):
    """Raised when a modeled close cannot be traced to fixed synthetic evidence."""


_EXIT_REASONS = frozenset({"STOP_SIGNAL", "SMA_EXIT", "TIME_EXIT"})


def _decimal(value: object, name: str) -> Decimal:
    if not isinstance(value, str):
        raise AnalysisError(f"{name} must be a Decimal string")
    try:
        parsed = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise AnalysisError(f"{name} must be a Decimal string") from exc
    if not parsed.is_finite():
        raise AnalysisError(f"{name} must be finite")
    return parsed


@dataclass(frozen=True)
class CohortMetric:
    label: str
    closed_positions: int
    wins: int
    losses: int
    breakeven: int
    total_modeled_pnl_yen: Decimal

    def document(self) -> dict[str, object]:
        return {
            "label": self.label,
            "closed_positions": self.closed_positions,
            "wins": self.wins,
            "losses": self.losses,
            "breakeven": self.breakeven,
            "total_modeled_pnl_yen": str(self.total_modeled_pnl_yen),
        }


@dataclass(frozen=True)
class SyntheticAnalysis:
    schema: str
    status: str
    research_state: str
    modeled_closed_positions: int
    wins: int
    losses: int
    breakeven: int
    total_modeled_pnl_yen: Decimal
    profit_factor: Decimal | None
    cohorts: Mapping[str, tuple[CohortMetric, ...]]

    def document(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "status": self.status,
            "research_state": self.research_state,
            "modeled_closed_positions": self.modeled_closed_positions,
            "wins": self.wins,
            "losses": self.losses,
            "breakeven": self.breakeven,
            "total_modeled_pnl_yen": str(self.total_modeled_pnl_yen),
            "profit_factor": None if self.profit_factor is None else str(self.profit_factor),
            "cohorts": {name: [item.document() for item in values] for name, values in self.cohorts.items()},
        }


@dataclass(frozen=True)
class _OpenSyntheticPosition:
    signals: tuple[str, ...]
    volume_ratio: Decimal
    turnover_yen: Decimal
    exit_reason: str | None = None


def _band_volume(value: Decimal) -> str:
    if value < Decimal("1.5"):
        return "below_1.5"
    if value < Decimal("2"):
        return "1.5_to_1.99"
    return "2_or_more"


def _band_turnover(value: Decimal) -> str:
    if value < Decimal("1000000"):
        return "under_1m_yen"
    if value < Decimal("10000000"):
        return "1m_to_9.99m_yen"
    return "10m_or_more_yen"


def _metric(label: str, values: list[Decimal]) -> CohortMetric:
    return CohortMetric(
        label=label,
        closed_positions=len(values),
        wins=sum(value > 0 for value in values),
        losses=sum(value < 0 for value in values),
        breakeven=sum(value == 0 for value in values),
        total_modeled_pnl_yen=sum(values, Decimal("0")),
    )


def analyze_synthetic_ledger(ledger: EventLedger) -> SyntheticAnalysis:
    """Analyze only fully traceable synthetic ORDER→EXIT→CLOSE sequences.

    This does not select candidates, tune settings, or promote a strategy.
    Missing links fail closed instead of attributing a close to a guessed trade.
    """
    open_positions: dict[str, _OpenSyntheticPosition] = {}
    by_signal: dict[str, list[Decimal]] = {}
    by_volume: dict[str, list[Decimal]] = {}
    by_turnover: dict[str, list[Decimal]] = {}
    by_exit: dict[str, list[Decimal]] = {}
    all_pnl: list[Decimal] = []
    for event in ledger.scan().events:
        payload = event.payload
        symbol = payload.get("symbol")
        if event.event_type not in {"ORDER_INTENT", "MODEL_FILLED", "EXIT_INTENT", "MODEL_CLOSED"}:
            continue
        if not isinstance(symbol, str) or not symbol or payload.get("synthetic") is not True:
            raise AnalysisError("synthetic event must have a symbol and synthetic=true")
        if event.event_type == "ORDER_INTENT":
            signals = payload.get("signals")
            if not isinstance(signals, tuple) or not signals or any(item not in {"A", "B", "C"} for item in signals):
                raise AnalysisError("ORDER_INTENT signals must be a nonempty A/B/C tuple")
            if symbol in open_positions:
                raise AnalysisError("duplicate open synthetic position")
            open_positions[symbol] = _OpenSyntheticPosition(
                signals=tuple(signals),
                volume_ratio=_decimal(payload.get("prior20_volume_ratio"), "prior20_volume_ratio"),
                turnover_yen=_decimal(payload.get("turnover_yen"), "turnover_yen"),
            )
        elif event.event_type == "MODEL_FILLED":
            if symbol not in open_positions:
                raise AnalysisError("MODEL_FILLED has no ORDER_INTENT")
        elif event.event_type == "EXIT_INTENT":
            position = open_positions.get(symbol)
            reason = payload.get("reason")
            if position is None or reason not in _EXIT_REASONS:
                raise AnalysisError("EXIT_INTENT lacks traced position or fixed reason")
            open_positions[symbol] = _OpenSyntheticPosition(
                signals=position.signals, volume_ratio=position.volume_ratio,
                turnover_yen=position.turnover_yen, exit_reason=reason,
            )
        else:
            position = open_positions.pop(symbol, None)
            if position is None or position.exit_reason is None:
                raise AnalysisError("MODEL_CLOSED lacks traced exit intent")
            pnl = _decimal(payload.get("synthetic_modeled_pnl_yen"), "synthetic_modeled_pnl_yen")
            all_pnl.append(pnl)
            by_signal.setdefault("+".join(position.signals), []).append(pnl)
            by_volume.setdefault(_band_volume(position.volume_ratio), []).append(pnl)
            by_turnover.setdefault(_band_turnover(position.turnover_yen), []).append(pnl)
            by_exit.setdefault(position.exit_reason, []).append(pnl)
    if open_positions:
        # An open modeled position is valid, but cannot contribute to a closed-trade analysis.
        pass
    gross_profit = sum((value for value in all_pnl if value > 0), Decimal("0"))
    gross_loss = -sum((value for value in all_pnl if value < 0), Decimal("0"))
    profit_factor = None if gross_loss == 0 else gross_profit / gross_loss
    cohort_sets = {
        "signals": by_signal,
        "prior20_volume_ratio": by_volume,
        "turnover_yen": by_turnover,
        "exit_reason": by_exit,
    }
    return SyntheticAnalysis(
        schema="stock-ai-after-close-analysis-1",
        status="INSUFFICIENT_SAMPLE" if len(all_pnl) < 30 else "EXPLORATORY_ONLY",
        research_state="EXPLORATORY",
        modeled_closed_positions=len(all_pnl),
        wins=sum(value > 0 for value in all_pnl),
        losses=sum(value < 0 for value in all_pnl),
        breakeven=sum(value == 0 for value in all_pnl),
        total_modeled_pnl_yen=sum(all_pnl, Decimal("0")),
        profit_factor=profit_factor,
        cohorts=MappingProxyType({
            name: tuple(_metric(label, values) for label, values in sorted(groups.items()))
            for name, groups in cohort_sets.items()
        }),
    )

"""Provisional observed history for the existing signal-history arithmetic.

This module does not execute strategies or certify any market input.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import re

from stock_ai.data.jquants_history import ObservedHistory
from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.signal_history import build_signal_history
from stock_ai.data.swing_v3_schema import instant


@dataclass(frozen=True)
class DeclaredSplit:
    """A source-linked split declaration, not authenticated market evidence."""
    symbol: str
    market_switch_date: str
    ratio_new_per_old: str
    observed_at: str
    source_sha256: str

    @property
    def available_at(self):
        return self.observed_at


@dataclass(frozen=True)
class ProvisionalSignalHistory:
    symbol: str
    decision_day: str
    rows: tuple[dict, ...]
    source_manifests: tuple[str, ...]
    split_source_hashes: tuple[str, ...]
    calendar_authenticated: bool = False
    split_history_authenticated: bool = False
    qualified_for_real_data: bool = False


def prepare_observed_signal_history(history, *, symbol, sessions, decision_day, split_declarations):
    """Connect observed bars to the existing engine's history arithmetic.

    Every caller-supplied session must have a price observed by the fixed
    decision cutoff; missing and provider-no-trade sessions stop processing.
    Split declarations and their completeness are *not* authenticated here.
    The result is provisional and must never be treated as an execution permit.
    """
    if not isinstance(history,ObservedHistory) or history.qualified_for_real_data is not False:
        raise ValueError('unqualified observed history required')
    if (not history.source_manifests or any(not isinstance(h,str) or not re.fullmatch(r'[0-9a-f]{64}',h)
                                            for h in history.source_manifests)):
        raise ValueError('source manifest hashes required')
    if symbol not in CANDIDATES:raise ValueError('fixed candidate required')
    if (not isinstance(sessions,list) or len(sessions)<60 or sessions!=sorted(set(sessions))
            or any(date.fromisoformat(d).isoformat()!=d for d in sessions)
            or sessions[-1]!=decision_day):
        raise ValueError('at least 60 ordered sessions through the decision day required')
    cutoff=instant(decision_day+'T07:00:00Z')
    if instant(history.decision_at)!=cutoff:raise ValueError('history must use fixed decision cutoff')
    if not isinstance(split_declarations,(tuple,list)):
        raise ValueError('explicit split declarations required')
    seen=set();hashes=[]
    for split in split_declarations:
        if not isinstance(split,DeclaredSplit) or split.symbol!=symbol:
            raise ValueError('candidate-specific split declaration required')
        if date.fromisoformat(split.market_switch_date).isoformat()!=split.market_switch_date:
            raise ValueError('canonical split date required')
        if split.market_switch_date in seen:raise ValueError('duplicate split session')
        seen.add(split.market_switch_date)
        if not re.fullmatch(r'[0-9a-f]{64}',split.source_sha256):raise ValueError('split source SHA required')
        try:ratio=Decimal(split.ratio_new_per_old)
        except (InvalidOperation,TypeError):raise ValueError('invalid split ratio') from None
        if not ratio.is_finite() or ratio<=0:raise ValueError('invalid split ratio')
        if instant(split.observed_at)>cutoff:raise ValueError('split observed after decision')
        hashes.append(split.source_sha256)
    expected=set(sessions)
    by_date={}
    for bar in history.bars:
        if bar.symbol==symbol and bar.session in expected:
            if bar.session in by_date:raise ValueError('duplicate observed price')
            by_date[bar.session]=bar
    if set(by_date)!=expected:
        raise ValueError('incomplete observed price history')
    if any((symbol,d) in history.unavailable_sessions or (symbol,d) in history.no_trade_unverified for d in sessions):
        raise ValueError('unavailable or no-trade session cannot be a price bar')
    for bar in by_date.values():
        prices=(bar.open,bar.high,bar.low,bar.close)
        if instant(bar.observed_at)<instant(bar.session+'T07:00:00Z'):
            raise ValueError('daily bar observed before session close')
        if (any(not isinstance(p,Decimal) or not p.is_finite() for p in prices)
                or not 0<bar.low<=min(bar.open,bar.close)<=max(bar.open,bar.close)<=bar.high
                or type(bar.volume) is not int or bar.volume<=0
                or not re.fullmatch(r'[0-9a-f]{64}',bar.source_sha256)
                or instant(bar.observed_at)>cutoff):
            raise ValueError('invalid or unavailable observed bar')
    rows=build_signal_history(bars=tuple(by_date[d] for d in sessions),splits=split_declarations,
                              symbol=symbol,decision_day=decision_day)
    return ProvisionalSignalHistory(symbol=symbol,decision_day=decision_day,rows=tuple(rows),
        source_manifests=history.source_manifests,split_source_hashes=tuple(sorted(set(hashes))))

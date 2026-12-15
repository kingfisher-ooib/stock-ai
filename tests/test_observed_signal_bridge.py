from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from stock_ai.data.jquants_history import ObservedBar, ObservedHistory
from stock_ai.data.observed_signal_bridge import DeclaredSplit, prepare_observed_signal_history
from stock_ai.backtest.swing import signal


@pytest.fixture
def observed_context():
    days=[];day=date(2025,1,1)
    while len(days)<65:
        if day.weekday()<5:days.append(day.isoformat())
        day+=timedelta(days=1)
    bars=tuple(ObservedBar('1475',d,Decimal('100'),Decimal('110'),Decimal('90'),Decimal('105'),
                           1000,Decimal('100000'),'a'*64,d+'T07:00:00Z') for d in days)
    history=ObservedHistory(decision_at=days[-1]+'T07:00:00Z',bars=bars,unavailable_sessions=(),
                            no_trade_unverified=(),source_manifests=('b'*64,))
    split=DeclaredSplit('1475',days[30],'2',days[29]+'T07:00:00Z','c'*64)
    return history,days,split


def test_observed_bridge_uses_existing_strategy_history_without_granting_qualification(observed_context):
    history,days,split=observed_context
    result=prepare_observed_signal_history(history,symbol='1475',sessions=days,decision_day=days[-1],
                                           split_declarations=[split])
    assert result.rows[0]['close']==52.5 and result.rows[0]['volume']==2000
    assert result.rows[-1]['close']==105 and result.split_source_hashes==('c'*64,)
    assert not result.qualified_for_real_data and not result.split_history_authenticated
    # The exact existing strategy function consumes the prepared synthetic fixture.
    assert len(signal(list(result.rows),'A'))==3


def test_observed_bridge_rejects_missing_session_and_late_split(observed_context):
    history,days,split=observed_context
    args=dict(symbol='1475',sessions=days,decision_day=days[-1])
    missing=replace(history,bars=history.bars[:-2]+history.bars[-1:])
    with pytest.raises(ValueError,match='incomplete observed'):
        prepare_observed_signal_history(missing,split_declarations=[],**args)
    with pytest.raises(ValueError,match='split observed after'):
        prepare_observed_signal_history(history,split_declarations=[replace(split,observed_at=days[-1]+'T07:00:01Z')],**args)
    with pytest.raises(ValueError,match='fixed decision cutoff'):
        prepare_observed_signal_history(replace(history,decision_at=days[-1]+'T07:00:01Z'),split_declarations=[],**args)


def test_observed_bridge_rejects_bar_observed_before_its_own_close(observed_context):
    history,days,_=observed_context
    bars=list(history.bars);bars[0]=replace(bars[0],observed_at=days[0]+'T06:59:59Z')
    with pytest.raises(ValueError,match='observed before session close'):
        prepare_observed_signal_history(replace(history,bars=tuple(bars)),symbol='1475',sessions=days,
                                        decision_day=days[-1],split_declarations=[])

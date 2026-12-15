from datetime import date, timedelta
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest

from stock_ai.data.jquants_history import ObservedBar
from stock_ai.data.signal_history import build_signal_history
from stock_ai.data.swing_v3_schema import Bar


def test_observed_and_synthetic_bars_use_same_prior_known_split():
    days=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(60)]
    common=dict(symbol='1475',open='100',high='110',low='90',close='105',volume=1000)
    synthetic=[Bar(**common,session_date=d,unit_basis_id='old',source_id='fixture',available_at=d+'T07:00:00Z') for d in days]
    observed=[ObservedBar('1475',d,*[Decimal(common[k]) for k in ('open','high','low','close')],
                          1000,Decimal('100000'),'a'*64,d+'T07:00:00Z') for d in days]
    split=SimpleNamespace(symbol='1475',market_switch_date=days[30],available_at=days[29]+'T07:00:00Z',ratio_new_per_old='2')
    args=dict(splits=[split],symbol='1475',decision_day=days[-1])
    a=build_signal_history(bars=synthetic,**args);b=build_signal_history(bars=observed,**args)
    assert a==b and a[0]['close']==52.5 and a[0]['volume']==2000
    assert a[-1]['close']==105 and a[-1]['volume']==1000
    split.available_at=days[-1]+'T07:00:01Z'
    with pytest.raises(ValueError,match='split history not known'):
        build_signal_history(bars=observed,**args)


def test_signal_history_rejects_future_data_and_missing_decision_bar():
    days=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(60)]
    bars=[ObservedBar('1475',d,Decimal('100'),Decimal('110'),Decimal('90'),Decimal('105'),
                      1000,Decimal('100000'),'a'*64,d+'T07:00:00Z') for d in days]
    args=dict(splits=[],symbol='1475',decision_day=days[-1])
    bars[-1]=ObservedBar('1475',days[-1],Decimal('100'),Decimal('110'),Decimal('90'),Decimal('105'),
                         1000,Decimal('100000'),'a'*64,days[-1]+'T07:00:01Z')
    with pytest.raises(ValueError,match='unavailable'):
        build_signal_history(bars=bars,**args)
    with pytest.raises(ValueError,match='unavailable'):
        build_signal_history(bars=bars[:-1],**args)


def test_observed_bar_must_be_received_after_its_own_decision_cutoff():
    days=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(60)]
    bars=[ObservedBar('1475',d,Decimal('100'),Decimal('110'),Decimal('90'),Decimal('105'),
                      1000,Decimal('100000'),'a'*64,d+'T07:00:00Z') for d in days]
    bars[0]=replace(bars[0],observed_at=days[0]+'T06:59:59Z')
    with pytest.raises(ValueError,match='observed before session close'):
        build_signal_history(bars=bars,splits=[],symbol='1475',decision_day=days[-1])

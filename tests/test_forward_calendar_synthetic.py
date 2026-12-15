import hashlib
import json
from dataclasses import replace
from decimal import Decimal
import pytest
from stock_ai.backtest.cash_v3 import BuyRequest,attach_synthetic_next_session
from stock_ai.backtest.positions_v3 import execute_buy,freeze_portfolio_buys
from test_forward_portfolio_synthetic import setup_state,roll


def calendar(previous,current,**changes):
    data=dict(schema='stock-ai-synthetic-next-session-1',synthetic=True,
              prior_session=previous.sessions[-1],next_session=current.sessions[-1],
              available_at=previous.sessions[-1]+'T06:30:00Z')
    data.update(changes);raw=json.dumps(data).encode()
    return raw,hashlib.sha256(raw).hexdigest()


def attached(previous,current,state,**changes):
    raw,sha=calendar(previous,current,**changes)
    return replace(state,cash=attach_synthetic_next_session(previous,state.cash,calendar_raw=raw,calendar_sha256=sha))


def test_calendar_freezes_next_open_without_future_bar_and_carries_cash():
    previous,current,state=setup_state();day=previous.sessions[-1];target=current.sessions[-1]
    assert all(b.session_date!=target for b in previous.bars)
    state=attached(previous,current,state)
    request=BuyRequest('next-buy','ETF-Y',2,1,Decimal('101'),Decimal('0'),Decimal('1'))
    frozen=freeze_portfolio_buys(previous,state,decision_at=day+'T07:00:00Z',target_session=target,requests=(request,))
    with pytest.raises(ValueError,match='opening bar missing'):
        execute_buy(previous,frozen,order_id='next-buy',at=target+'T00:00:00Z',stop=Decimal('90'))
    assert frozen.cash.purchase_debits==301 and len(frozen.positions)==1
    rebound=roll(previous,current,frozen)['portfolio']
    filled=execute_buy(current,rebound,order_id='next-buy',at=target+'T00:00:00Z',stop=Decimal('90'))
    assert filled.cash.purchase_debits==502 and len(filled.positions)==2
    assert filled.cash.lots[0].amount==Decimal('99498')
    assert frozen.cash.reservations[-1].status=='pending' and not filled.qualified_for_real_data


@pytest.mark.parametrize('changes',[
    {'synthetic':False}, {'schema':'other'}, {'next_session':'2025-01-01'},
    {'available_at':'2099-01-01T00:00:00Z'}, {'extra':'unexpected'}])
def test_invalid_or_late_calendar_rejected(changes):
    previous,current,state=setup_state()
    with pytest.raises(ValueError):attached(previous,current,state,**changes)
    assert state.cash.synthetic_calendar_json is None


def test_hash_mismatch_and_calendar_conflict_rejected():
    previous,current,state=setup_state();raw,_=calendar(previous,current)
    with pytest.raises(ValueError):
        attach_synthetic_next_session(previous,state.cash,calendar_raw=raw,calendar_sha256='0'*64)
    wrong=attached(previous,current,state,next_session='2025-12-31')
    with pytest.raises(ValueError,match='calendar conflicts'):
        roll(previous,current,wrong)

from dataclasses import replace
from decimal import Decimal
import pytest
from stock_ai.backtest.cash_v3 import BuyRequest
from stock_ai.backtest.entitlement_v3 import _snapshot_hash
from stock_ai.backtest.forward_portfolio_synthetic import roll_synthetic_portfolio
from stock_ai.backtest.positions_v3 import SellInstruction,execute_buy,freeze_portfolio_buys,mark_close,new_portfolio
from test_forward_snapshot_synthetic import snapshots
from test_swing_v3_schema import BLOB,load


def setup_state():
    old,new=snapshots();previous=load(old);current=load(new);days=previous.sessions
    state=new_portfolio(previous,as_of=days[-2]+'T07:00:00Z')
    state=freeze_portfolio_buys(previous,state,decision_at=days[-2]+'T07:00:00Z',target_session=days[-1],
        requests=(BuyRequest('owned','ETF-X',3,1,Decimal('101'),Decimal('0'),Decimal('1')),))
    state=execute_buy(previous,state,order_id='owned',at=days[-1]+'T00:00:00Z',stop=Decimal('90'))
    state=mark_close(previous,state,session=days[-1])
    return previous,current,state


def roll(previous,current,state,**kwargs):
    options=dict(expected_previous_sha256=_snapshot_hash(previous),previous_source_blobs={'s':BLOB},
                 current_source_blobs={'s':BLOB});options.update(kwargs)
    return roll_synthetic_portfolio(previous,current,state,**options)


def test_open_position_and_cash_are_preserved_without_processing_new_session():
    previous,current,state=setup_state();result=roll(previous,current,state);after=result['portfolio']
    assert after.positions==state.positions and after.entries==state.entries
    assert after.cash.lots==state.cash.lots and after.cash.reservations==state.cash.reservations
    assert after.cash.as_of==state.cash.as_of and after.cash.snapshot_sha256==_snapshot_hash(current)
    assert state.cash.snapshot_sha256==_snapshot_hash(previous)
    assert result['orders_sent']==result['pnl_runs']==0 and not result['qualified_for_real_data']


@pytest.mark.parametrize('kind',['wrong_hash','wrong_clock','changed_history','bad_source'])
def test_invalid_transition_cannot_change_original_state(kind):
    previous,current,state=setup_state();original=state
    kwargs={}
    if kind=='wrong_hash':kwargs['expected_previous_sha256']='0'*64
    if kind=='wrong_clock':state=replace(state,cash=replace(state.cash,as_of=previous.sessions[-2]+'T07:00:00Z'))
    if kind=='changed_history':
        data=current.model_dump();data['bars'][0]['close']='100';current=load(data)
    if kind=='bad_source':kwargs['current_source_blobs']={'s':b'wrong'}
    with pytest.raises(ValueError):roll(previous,current,state,**kwargs)
    assert original.cash.snapshot_sha256==_snapshot_hash(previous)
    assert original.positions[0].quantity==3 and original.cash.purchase_debits==301


def test_pending_exit_is_blocked_instead_of_silently_lost():
    previous,current,state=setup_state()
    exit_order=SellInstruction('exit','owned',previous.sessions[-1]+'T07:00:00Z','2099-01-01',
                               Decimal('0'),Decimal('1'),'synthetic')
    with pytest.raises(ValueError,match='pending instruction'):
        roll(previous,current,replace(state,exits=(exit_order,)))
    assert state.positions[0].quantity==3 and not state.trades

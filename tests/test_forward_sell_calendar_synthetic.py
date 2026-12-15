import hashlib
import json
from dataclasses import replace
from decimal import Decimal
import pytest
from stock_ai.backtest.cash_v3 import attach_synthetic_next_session,available_cash
from stock_ai.backtest.positions_v3 import execute_sell,plan_exit
from test_forward_portfolio_synthetic import setup_state,roll
from test_swing_v3_schema import fixture


def calendar(previous,current,**changes):
    data=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,
        prior_session=previous.sessions[-1],next_session=current.sessions[-1],
        following_session=fixture()['sessions'][62],available_at=previous.sessions[-1]+'T06:30:00Z')
    data.update(changes);raw=json.dumps(data).encode()
    return raw,hashlib.sha256(raw).hexdigest()


def prepare():
    previous,current,state=setup_state();raw,sha=calendar(previous,current)
    cash=attach_synthetic_next_session(previous,state.cash,calendar_raw=raw,calendar_sha256=sha)
    state=replace(state,cash=cash)
    state=plan_exit(previous,state,sell_id='forward-exit',position_id='owned',
        decision_at=previous.sessions[-1]+'T07:00:00Z',target_session=current.sessions[-1],
        impact_bps=Decimal('0'),fee=Decimal('1'),reason='synthetic')
    return previous,current,state


def test_frozen_sell_carries_forward_without_future_prices_or_same_day_reuse():
    previous,current,state=prepare();target=current.sessions[-1];following=fixture()['sessions'][62]
    with pytest.raises(ValueError,match='opening bar missing'):
        execute_sell(previous,state,sell_id='forward-exit',at=target+'T00:00:00Z')
    assert state.cash.sale_credits==0 and state.positions[0].quantity==3
    rebound=roll(previous,current,state)['portfolio']
    sold=execute_sell(current,rebound,sell_id='forward-exit',at=target+'T00:00:00Z')
    assert not sold.positions and sold.trades[0].net_proceeds==299
    assert sold.executed_exits==state.exits and sold.cash.sale_credits==299
    assert available_cash(current,sold.cash,as_of=target+'T07:00:00Z')==Decimal('99699')
    assert available_cash(current,sold.cash,as_of=following+'T07:00:00Z')==Decimal('99998')
    assert not sold.qualified_for_real_data


def test_following_session_must_be_after_target():
    previous,current,state=setup_state();raw,sha=calendar(previous,current,following_session=current.sessions[-1])
    with pytest.raises(ValueError,match='following session'):
        attach_synthetic_next_session(previous,state.cash,calendar_raw=raw,calendar_sha256=sha)


def test_wrong_expected_session_does_not_credit_cash():
    previous,current,state=prepare()
    with pytest.raises(ValueError):execute_sell(previous,state,sell_id='forward-exit',at=previous.sessions[-1]+'T00:00:00Z')
    assert state.cash.sale_credits==0 and not state.trades

from dataclasses import replace
import pytest
from stock_ai.backtest.forward_portfolio_synthetic import roll_synthetic_portfolio
from stock_ai.backtest.forward_terminal_synthetic import liquidate_synthetic_forward_terminal
from test_forward_open_synthetic import prepared


def test_terminal_price_outside_band_never_becomes_cash():
    previous,current,state,kwargs=prepared(upper='100.5')
    state=replace(state,exits=(),cash=replace(state.cash,reservations=state.cash.reservations[:-1]))
    rebound=roll_synthetic_portfolio(previous,current,state,expected_previous_sha256=kwargs['expected_previous_sha256'],
        previous_source_blobs=kwargs['previous_source_blobs'],current_source_blobs=kwargs['current_source_blobs'])['portfolio']
    with pytest.raises(ValueError,match='terminal gate blocked'):
        liquidate_synthetic_forward_terminal(previous,current,rebound,registered_at='2025-01-01T00:00:00Z',
            planned_start=previous.sessions[-1],planned_end=current.sessions[-1],gate_raw=kwargs['gate_raw'],gate_source_id='g',
            previous_source_blobs=kwargs['previous_source_blobs'])
    assert rebound.cash.sale_credits==0 and len(rebound.positions)==1


def test_forward_terminal_uses_registered_plan_start_not_earlier_warmup():
    previous,current,state,kwargs=prepared(shifted=True)
    state=replace(state,exits=(),cash=replace(state.cash,reservations=state.cash.reservations[:-1]))
    rebound=roll_synthetic_portfolio(previous,current,state,expected_previous_sha256=kwargs['expected_previous_sha256'],
        previous_source_blobs=kwargs['previous_source_blobs'],current_source_blobs=kwargs['current_source_blobs'])['portfolio']
    registered=previous.sessions[-2]+'T06:00:00Z'
    result=liquidate_synthetic_forward_terminal(previous,current,rebound,registered_at=registered,
        planned_start=previous.sessions[-1],planned_end=current.sessions[-1],gate_raw=kwargs['gate_raw'],
        gate_source_id='g',previous_source_blobs=kwargs['previous_source_blobs'])
    assert not result['portfolio'].positions and result['portfolio'].trades[0].reason=='period_end'

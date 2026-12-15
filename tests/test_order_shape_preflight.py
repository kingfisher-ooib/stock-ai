from copy import deepcopy
import pytest
from stock_ai.data.order_shape_preflight import frozen_buy_order, sell_execution_diagnostic


@pytest.fixture
def args():
    return dict(symbol='1475',sessions=['2025-01-06','2025-01-07'],decision_at='2025-01-06T16:00:00+09:00',
        target_session='2025-01-07',prior_close='990.10',quantity=10,lower='800',upper='1200',corporate_action_known=False,
        rules=[dict(symbol='1475',start='2025-01-06',end='2025-01-07',lot=10,tick_table='topix500',
                    source_id='synthetic',available_at='2025-01-06T06:00:00Z')])


def test_boundary_and_next_session_rule(args):
    r=frozen_buy_order(**args)
    assert r['status']=='SHAPE_ONLY' and r['limit']=='1000.0'
    assert r['actual_allocation']=='unconfirmed' and not r['qualified_for_real_data']


def test_unknown_band_is_blocked_not_unfilled(args):
    args.update(lower=None,upper=None)
    r=frozen_buy_order(**args)
    assert r['status']=='BLOCKED' and 'band_unconfirmed' in r['reason_code']


def test_rule_future_or_missing_is_blocked(args):
    args['rules'][0]['available_at']='2025-01-06T08:00:00Z'
    assert frozen_buy_order(**args)['reason_code']=='dated_rule_unavailable_at_decision'
    args['rules']=[]
    assert frozen_buy_order(**args)['reason_code']=='dated_rule_missing'


def test_known_corporate_action_expires_without_fill(args):
    args['corporate_action_known']=True
    r=frozen_buy_order(**args)
    assert r['status']=='EXPIRED' and r['limit'] is None and not r['qualified_for_real_data']


def test_lot_change_is_checked_at_target(args):
    args['rules'][0]['lot']=100
    assert 'quantity_not_lot_multiple' in frozen_buy_order(**args)['reason_code']


@pytest.mark.parametrize('field,value',[('decision_at','2025-01-07T16:00:00+09:00'),
    ('target_session','2025-01-06'),('quantity',True),('corporate_action_known','unknown')])
def test_invalid_order_inputs_refused(args,field,value):
    args[field]=value
    with pytest.raises(ValueError):frozen_buy_order(**args)


def test_overlapping_rules_refused(args):
    args['rules'].append(deepcopy(args['rules'][0]))
    with pytest.raises(ValueError,match='overlapping'):frozen_buy_order(**args)


def test_unknown_corporate_action_blocks(args):
    args['corporate_action_known']=None
    assert frozen_buy_order(**args)['reason_code']=='corporate_action_state_unknown'


def test_terminal_sell_cannot_use_rules_first_known_after_open(args):
    rule=deepcopy(args['rules'][0]);rule['available_at']='2025-01-07T06:45:00Z'
    result=sell_execution_diagnostic(symbol='1475',session='2025-01-07',
        decision_at='2025-01-06T07:00:00Z',check_at='2025-01-07T07:00:00Z',
        quantity=10,owned_quantity=10,reference_price='1000',rules=[rule],
        lower='800',upper='1200',action_state=False,execution_point='predeclared_terminal_close')
    assert result['status']=='BLOCKED' and result['reason_code']=='dated_rule_not_known_at_execution'
    rule['available_at']='2025-01-07T00:00:00Z'
    assert sell_execution_diagnostic(symbol='1475',session='2025-01-07',
        decision_at='2025-01-06T07:00:00Z',check_at='2025-01-07T07:00:00Z',
        quantity=10,owned_quantity=10,reference_price='1000',rules=[rule],
        lower='800',upper='1200',action_state=False,execution_point='predeclared_terminal_close')['status']=='SHAPE_ONLY'


def test_sell_rejects_other_session_check_time(args):
    with pytest.raises(ValueError,match='check time'):
        sell_execution_diagnostic(symbol='1475',session='2025-01-07',
            decision_at='2025-01-06T07:00:00Z',check_at='2025-01-08T00:00:00Z',
            quantity=10,owned_quantity=10,reference_price='1000',rules=args['rules'],
            lower='800',upper='1200',action_state=False,execution_point='next_open')


def test_terminal_sell_rejects_decision_after_open(args):
    with pytest.raises(ValueError,match='precede session opening'):
        sell_execution_diagnostic(symbol='1475',session='2025-01-07',
            decision_at='2025-01-07T06:00:00Z',check_at='2025-01-07T07:00:00Z',
            quantity=10,owned_quantity=10,reference_price='1000',rules=args['rules'],
            lower='800',upper='1200',action_state=False,execution_point='predeclared_terminal_close')

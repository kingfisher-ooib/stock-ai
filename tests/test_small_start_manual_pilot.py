import json
import hashlib
from copy import deepcopy
from pathlib import Path

import pytest

from stock_ai.backtest.small_start_manual_pilot import (
    build_manual_order_ticket,load_manual_pilot_policy,record_manual_execution_report)


ROOT=Path(__file__).resolve().parents[1]


def policy():return load_manual_pilot_policy(ROOT/'config/small-start-manual-pilot-v1.json')


def intent():
    return {
        'intent_id':'manual-20261215-001','trade_date':'2026-12-15','symbol':'1475',
        'account_type':'cash','side':'BUY',
        'signal_source':'user_decision_not_system_recommendation',
        'limit_price':'401','stop_price':'396','exit_deadline':'2026-12-18',
        'lot_size':10,'tick_size':'0.1','available_cash_yen':'69857','entry_fee_yen':'0',
        'exit_fee_yen':'0','spread_bps':'2','slippage_bps':'1',
        'round_trip_cost_reserve_yen':'50','open_positions':0,'orders_today':0,
        'unresolved_orders':0,'realized_pnl_today_yen':'0',
        'quote_evidence':{'source_id':'marketspeed-quote-1',
            'observed_at':'2026-12-15T10:00:00+09:00','reference_price':'400'},
        'market_evidence':{'source_id':'marketspeed-market-1',
            'observed_at':'2026-12-15T10:00:00+09:00','trading_state':'open',
            'restriction_state':'none','acceptance_state':'accepting',
            'lower_price_limit':'300','upper_price_limit':'500'},
        'lot_evidence':{'source_id':'rakuten-lot-1','certified':True},
        'tick_evidence':{'source_id':'jpx-tick-1','certified':True},
        'corporate_evidence':{'source_id':'issuer-actions-1','certified':True,
            'action_state':'no_action','distribution_state':'no_event',
            'clear_through':'2026-12-18'},
        'user_confirmations':{'symbol_selected_by_user':True,
            'gap_risk_acknowledged':True,'strategy_not_validated_acknowledged':True,
            'manual_order_entry_only':True}}


def build(value):
    p,sha=policy()
    return build_manual_order_ticket(intent=value,as_of='2026-12-15T10:05:00+09:00',
        policy=p,policy_sha256=sha,
        quantity_policy_path=ROOT/'config/market-quantity-action-policy-v1.json')


def test_ready_ticket_is_one_lot_and_never_sends_an_order():
    result=build(intent())
    assert result['status']=='READY_FOR_USER_MANUAL_ENTRY_NOT_STRATEGY_VALIDATION'
    assert result['manual_ticket']['quantity']==10
    assert result['calculation']['modeled_loss_yen']=='100'
    assert result['calculation']['notional_yen']=='4010'
    assert result['orders_sent']==result['broker_adapter_calls']==result['pnl_runs']==0
    assert result['qualified_for_real_data'] is False


@pytest.mark.parametrize(('path','value','reason'),[
    (('lot_evidence','certified'),False,'current_lot_not_certified'),
    (('corporate_evidence','certified'),False,'corporate_state_not_certified'),
    (('tick_evidence','certified'),False,'current_tick_not_certified'),
    (('market_evidence','trading_state'),'halted','market_not_confirmed_open'),
    (('user_confirmations','gap_risk_acknowledged'),False,'required_user_confirmation_missing'),
])
def test_uncertainty_blocks_ticket(path,value,reason):
    data=intent();data[path[0]][path[1]]=value;result=build(data)
    assert result['manual_ticket'] is None and reason in result['reason_codes']


def test_stale_observation_blocks_ticket():
    data=intent();data['quote_evidence']['observed_at']='2026-12-15T09:00:00+09:00'
    assert 'quote_observation_stale_or_future' in build(data)['reason_codes']


@pytest.mark.parametrize(('field','value','reason'),[
    ('open_positions',1,'open_position_limit_reached'),
    ('orders_today',1,'daily_order_limit_reached'),
    ('unresolved_orders',1,'unresolved_order_exists'),
    ('realized_pnl_today_yen','-100','daily_loss_stop_reached'),
])
def test_account_stop_conditions_block(field,value,reason):
    data=intent();data[field]=value
    assert reason in build(data)['reason_codes']


def test_one_lot_over_risk_budget_blocks_without_rounding_up():
    data=intent();data['stop_price']='390';data['round_trip_cost_reserve_yen']='10'
    result=build(data)
    assert result['manual_ticket'] is None
    assert 'one_lot_exceeds_cash_notional_or_risk_budget' in result['reason_codes']


def test_underreserved_cost_blocks():
    data=intent();data['round_trip_cost_reserve_yen']='0'
    assert 'round_trip_cost_reserve_below_declared_model' in build(data)['reason_codes']


def test_policy_is_exact_and_cannot_enable_adapter(tmp_path):
    raw=json.loads((ROOT/'config/small-start-manual-pilot-v1.json').read_text())
    raw['broker_adapter_allowed']=True;path=tmp_path/'policy.json';path.write_text(json.dumps(raw))
    with pytest.raises(ValueError,match='fixed contract'):load_manual_pilot_policy(path)


def test_malformed_or_non_cash_intent_is_rejected():
    data=intent();data['account_type']='margin'
    with pytest.raises(ValueError,match='cash BUY'):build(data)
    data=intent();del data['quote_evidence']
    with pytest.raises(ValueError,match='exact manual intent'):build(data)


def test_implementation_contains_no_broker_or_ui_adapter():
    module=(ROOT/'src/stock_ai/backtest/small_start_manual_pilot.py').read_text()
    cli=(ROOT/'scripts/build_small_start_manual_ticket.py').read_text()
    for forbidden in ('osascript','MARKETSPEED','requests.','selenium','注文'):
        assert forbidden not in module+cli


def ready_ticket_raw():
    return (json.dumps(build(intent()),ensure_ascii=False,sort_keys=True)+'\n').encode()


def report(raw,**changes):
    value={'ticket_sha256':hashlib.sha256(raw).hexdigest(),
        'reported_at':'2026-12-15T10:10:00+09:00','source_id':'broker-report-hash-1',
        'outcome':'filled','filled_quantity':10,'average_price':'400.5',
        'broker_order_id_sha256':'a'*64,'protective_exit_status':'entered_and_verified'}
    value.update(changes);return value


def test_explicit_manual_fill_is_recorded_without_pnl_or_adapter_call():
    raw=ready_ticket_raw()
    receipt=record_manual_execution_report(ticket_raw=raw,report=report(raw),
        as_of='2026-12-15T10:11:00+09:00')
    assert receipt['status']=='MANUAL_FILL_RECORDED_EXIT_VERIFIED'
    assert receipt['user_manual_orders_reported']==1
    assert receipt['orders_sent']==receipt['broker_adapter_calls']==receipt['pnl_runs']==0
    assert receipt['metrics'] is None


def test_partial_fill_halts_and_never_infers_remainder():
    raw=ready_ticket_raw()
    receipt=record_manual_execution_report(ticket_raw=raw,
        report=report(raw,outcome='partially_filled',filled_quantity=5),
        as_of='2026-12-15T10:11:00+09:00')
    assert receipt['status']=='HALT_PARTIAL_FILL_MANUAL_RECONCILIATION_REQUIRED'
    assert receipt['filled_quantity']==5 and receipt['pnl_runs']==0


def test_fill_above_limit_is_recorded_but_halts():
    raw=ready_ticket_raw()
    receipt=record_manual_execution_report(ticket_raw=raw,
        report=report(raw,average_price='402'),
        as_of='2026-12-15T10:11:00+09:00')
    assert receipt['status']=='HALT_EXECUTION_PRICE_ABOVE_LIMIT_MANUAL_RECONCILIATION_REQUIRED'
    assert receipt['average_price']=='402' and receipt['pnl_runs']==0


def test_execution_report_rejects_wrong_ticket_or_forged_fill():
    raw=ready_ticket_raw();bad=report(raw);bad['ticket_sha256']='0'*64
    with pytest.raises(ValueError,match='SHA-256'):record_manual_execution_report(
        ticket_raw=raw,report=bad,as_of='2026-12-15T10:11:00+09:00')
    with pytest.raises(ValueError,match='full fill'):record_manual_execution_report(
        ticket_raw=raw,report=report(raw,filled_quantity=9),
        as_of='2026-12-15T10:11:00+09:00')

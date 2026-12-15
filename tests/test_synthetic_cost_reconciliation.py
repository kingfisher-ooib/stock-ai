from copy import deepcopy
import pytest
from stock_ai.backtest.synthetic_cost_reconciliation import audit_synthetic_costs
from stock_ai.backtest.evaluation_v3 import evaluate_v3
from stock_ai.backtest.experiment_v3 import _jsonable
from stock_ai.backtest.swing import SwingConfig
from stock_ai.backtest.swing_v4_gated import run_swing_v4_gated
from test_swing_v4_gated import setup
from test_swing_v3_schema import AS_OF,BLOB,load


def result_with_fee():
    snap,rules,bands,actions=setup();data=snap.model_dump()
    for rule in data['execution_rules']:rule['fee_per_side']='3'
    snap=load(data)
    result=run_swing_v4_gated(snap,as_of=AS_OF,source_blobs={'s':BLOB},strategy='hold',priority=snap.symbols,
        gate_rules=rules,daily_bands=bands,action_states=actions,config=SwingConfig(fee_per_side=3))
    evaluation=evaluate_v3(snap,result,as_of=AS_OF)
    outcome=_jsonable(dict(status='COMPLETED',synthetic=True,qualified_for_real_data=False,
                           result=result,evaluation=evaluation))
    return snap,outcome


def test_two_symbol_costs_reconcile_fee_impact_and_cash_once():
    snap,out=result_with_fee();audit=audit_synthetic_costs(snap,out)
    assert audit['status']=='SYNTHETIC_COST_RECONCILED' and audit['trades']==2
    assert not audit['qualified_for_real_data'] and audit['actual_allocation']=='unconfirmed'
    assert out['evaluation']['metrics']['fee_cost_yen']=='12'


@pytest.mark.parametrize('mutation',['basis','sale','impact','fee','summary','duplicate','unowned','cash',
                                     'entry_basis','entry_time','trade_entry_date','holding','trade_basis',
                                     'trade_pnl','terminal_day','terminal_decision','exit_reason'])
def test_cost_tampering_fails(mutation):
    snap,out=result_with_fee();p=out['result']['portfolio'];entry=p['entries'][0];trade=p['trades'][0];order=p['cash']['reservations'][0]
    if mutation=='basis':entry['total_cost_basis']='0'
    if mutation=='sale':trade['net_proceeds']='999999'
    if mutation=='impact':order['request']['impact_bps']='0'
    if mutation=='fee':trade['exit_fee']='0'
    if mutation=='summary':out['evaluation']['metrics']['total_cost_yen']='0'
    if mutation=='duplicate':p['entries'].append(deepcopy(entry))
    if mutation=='unowned':trade['quantity']+=1
    if mutation=='cash':order['allocations'][0][1]='1'
    if mutation=='entry_basis':entry['unit_basis_id']='wrong'
    if mutation=='entry_time':order['decision_at']=entry['entry_session']+'T07:00:00Z'
    if mutation=='trade_entry_date':trade['entry_session']='2025-03-28'
    if mutation=='holding':trade['holding_sessions']+=1
    if mutation=='trade_basis':trade['total_cost_basis']='0'
    if mutation=='trade_pnl':trade['price_pnl']='999999'
    if mutation=='terminal_day':trade['exit_session']='2025-04-10'
    if mutation=='terminal_decision':trade['decision_at']='2025-04-11T07:00:00Z'
    if mutation=='exit_reason':trade['reason']='unknown'
    with pytest.raises(ValueError):audit_synthetic_costs(snap,out)


def test_incomplete_has_no_cost_metrics_or_market_eligibility():
    snap,out=result_with_fee();out['status']='STOPPED';out['result']=None;out['evaluation']=None
    audit=audit_synthetic_costs(snap,out)
    assert audit['status']=='NOT_EVALUATED' and audit['metrics'] is None and not audit['qualified_for_real_data']


def test_real_or_self_approved_outcome_rejected():
    snap,out=result_with_fee();out['qualified_for_real_data']=True
    with pytest.raises(ValueError):audit_synthetic_costs(snap,out)

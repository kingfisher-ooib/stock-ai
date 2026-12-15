from decimal import Decimal
import hashlib
import json
import pytest
from stock_ai.backtest.forward_checkpoint_synthetic import recover_synthetic_journal_state,save_synthetic_checkpoint
from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
from stock_ai.backtest.forward_report_synthetic import report_synthetic_forward,save_synthetic_forward_report
from test_forward_checkpoint_replay_synthetic import setup,initialized
from test_forward_snapshot_journal import transition,observation
from test_swing_v3_schema import fixture


def completed(setup,monkeypatch,active):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True)
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',
        lambda h,s:(active,h[-1]['close']-1,h[-1]['close']-2))
    prior=previous.sessions[-1]
    calendar=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
        next_session=current.sessions[-1],following_session=fixture()['sessions'][63],available_at=prior+'T06:00:00Z')
    raw=json.dumps(calendar).encode()
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    row=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g',
            calendar_raw=raw,calendar_sha256=hashlib.sha256(raw).hexdigest()))
    args=dict(run_id='sample',plan_sha256=sha,expected_tail=row['record_hash'],snapshot=current,source_blobs=kwargs['current_source_blobs'])
    state=recover_synthetic_journal_state(root,**args)['portfolio']
    checkpoint=save_synthetic_checkpoint(root,portfolio=state,**args)
    return root,dict(args,checkpoint_sha256=checkpoint['sha256']),state


def test_closed_synthetic_report_reconciles_costs_and_limits_claims(setup,monkeypatch):
    root,args,state=completed(setup,monkeypatch,True)
    result=report_synthetic_forward(root,**args);metrics=result['metrics']
    assert metrics['trade_count']==2 and Decimal(metrics['net_pnl_yen'])==sum(t.price_pnl for t in state.trades)
    assert result['termination_category']=='planned_period_complete'
    assert result['cash_benchmark']['net_pnl_yen']=='0' and result['excess_vs_cash_yen']==metrics['net_pnl_yen']
    assert all(v['decision_yen']==v['restated_yen'] for v in result['decision_and_restated_equity'])
    assert result['unexecutable_order_count'] is None
    assert Decimal(metrics['total_cost_yen'])>0 and metrics['expectancy_95pct'] is None
    assert result['unavailable_reasons']['expectancy_95pct']=='fewer_than_30_trades'
    assert result['sample_adequacy']=='INSUFFICIENT_TRADES' and result['registered_session_count']==2
    assert not result['qualified_for_real_data'] and not result['statistical_edge_confirmed'] and not result['adopted']
    assert result['real_pnl_runs']==result['orders_sent']==0
    monkeypatch.setattr('stock_ai.backtest.forward_report_synthetic._synthetic_runtime_hashes',lambda:{'changed':'0'*64})
    with pytest.raises(ValueError,match='pinned synthetic replay'):
        report_synthetic_forward(root,**args)


def test_no_trades_yields_explicit_unavailable_metrics(setup,monkeypatch):
    root,args,_=completed(setup,monkeypatch,False)
    result=report_synthetic_forward(root,**args)
    assert result['metrics']['net_pnl_yen']=='0' and result['metrics']['trade_count']==0
    assert result['metrics']['expectancy_yen'] is None and result['metrics']['profit_factor'] is None
    assert result['unavailable_reasons']['expectancy_yen']=='no_trades'
    saved=save_synthetic_forward_report(root,**args)
    assert (root/saved['path']).is_file() and not saved['qualified_for_real_data']
    with pytest.raises(FileExistsError):save_synthetic_forward_report(root,**args)


def test_stopped_synthetic_run_is_saved_without_complete_metrics(setup,monkeypatch):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True)
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    stopped=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=dict(gate_raw=b'changed',gate_source_id='g'))
    args=dict(run_id='sample',plan_sha256=sha,expected_tail=stopped['record_hash'],checkpoint_sha256=None,
              snapshot=None,source_blobs=None)
    report=report_synthetic_forward(root,**args)
    assert report['status']=='SYNTHETIC_FORWARD_STOPPED' and report['metrics'] is None
    assert report['sample_adequacy']=='NOT_EVALUATED' and report['unobserved_session_rate']==0.5
    assert report['stop_reason']=='snapshot_continuity_failed' and report['unobserved_sessions']==1
    assert report['termination_category']=='integrity_or_other_unresolved'
    assert report['decision_and_restated_equity'] is None and report['unexecutable_order_count'] is None
    assert not report['adopted'] and not report['qualified_for_real_data']
    saved_report=save_synthetic_forward_report(root,**args)
    assert (root/saved_report['path']).is_file()


def test_terminal_gate_stop_is_recorded_without_pnl(setup,monkeypatch):
    from test_swing_v3_schema import load
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True)
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',
        lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    data=current.model_dump();bar=next(b for b in data['bars'] if b['symbol']=='1475' and b['session_date']==current.sessions[-1])
    bar.update(high='1001',close='1001');current=load(data,source_blobs=kwargs['current_source_blobs'])
    prior=previous.sessions[-1];cal=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
        next_session=current.sessions[-1],following_session=fixture()['sessions'][63],available_at=prior+'T06:00:00Z')
    raw=json.dumps(cal).encode();trans=transition(previous,current)
    trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    stopped=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g',
            calendar_raw=raw,calendar_sha256=hashlib.sha256(raw).hexdigest()))
    assert stopped['status']=='STOPPED' and stopped['reason_code']=='synthetic_execution_gate_blocked'
    report=report_synthetic_forward(root,run_id='sample',plan_sha256=sha,expected_tail=stopped['record_hash'],
        checkpoint_sha256=None,snapshot=None,source_blobs=None)
    assert report['metrics'] is None and report['stop_reason']=='synthetic_execution_gate_blocked'
    assert report['termination_category']=='execution_or_corporate_evidence'


def test_stop_categories_do_not_treat_risk_or_missing_observations_as_completed():
    from stock_ai.backtest.forward_report_synthetic import _stop_category
    assert _stop_category('synthetic_risk_condition')=='risk_condition'
    assert _stop_category('source_outside_window')=='observation_or_timing'
    assert _stop_category('unknown_error')=='integrity_or_other_unresolved'

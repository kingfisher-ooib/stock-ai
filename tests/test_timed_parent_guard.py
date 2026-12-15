import pytest
from stock_ai.backtest.rehearsal_runner import run_parent_rehearsal
from stock_ai.backtest.trial_ledger import rehearsal_inventory
from test_rehearsal_runner import bound
from test_parent_registration import plan


def run(bound):
    root,parent,case=bound
    return run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)


@pytest.mark.parametrize('bound',['v4timed'],indirect=True)
def test_timed_parent_runs_synthetic_with_shared_ledger(bound):
    result=run(bound)
    assert result['status']=='COMPLETED' and not result['qualified_for_real_data']
    assert result['cost_reconciliation']['status']=='SYNTHETIC_COST_RECONCILED'
    assert rehearsal_inventory(bound[0])['consumed']==1
    with pytest.raises(ValueError,match='already consumed'):run(bound)


@pytest.mark.parametrize('bound',['v4timed_late','v4timed_mismatch'],indirect=True)
def test_pinned_but_late_or_divergent_gate_stops_before_child(bound):
    result=run(bound)
    assert result['status']=='FAILED' and result['reason_code']=='timed_gate_preflight_failed'
    assert rehearsal_inventory(bound[0])['consumed']==1
    assert not list((bound[0]/'child/attempts').glob('*.json'))


@pytest.mark.parametrize('bound',['v4timed'],indirect=True)
def test_changed_timed_gate_code_cannot_run(bound):
    (bound[0]/'src/stock_ai/backtest/timed_gate_rehearsal.py').write_text('changed')
    result=run(bound)
    assert result['status']=='FAILED' and result['synthetic_outcome'] is None
    assert not list((bound[0]/'child/attempts').glob('*.json'))


@pytest.mark.parametrize('bound',['v4timed_trade'],indirect=True)
def test_timed_gate_with_actual_synthetic_trades(bound,monkeypatch):
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.signal',lambda h,s:(h[-1]['bar_date']<'2025-01-08',h[-1]['close']-1,h[-1]['close']-2))
    result=run(bound)
    assert result['status']=='COMPLETED'
    assert result['synthetic_outcome']['evaluation']['metrics']['trade_count']>0
    assert result['cost_reconciliation']['trades']>0
    assert result['real_pnl_runs']==0


@pytest.mark.parametrize('bound',['v4timed_trade'],indirect=True)
def test_cost_audit_failure_does_not_publish_parent_result(bound,monkeypatch):
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.signal',lambda h,s:(h[-1]['bar_date']<'2025-01-08',h[-1]['close']-1,h[-1]['close']-2))
    def reject(*args):raise ValueError('synthetic audit failure')
    monkeypatch.setattr('stock_ai.backtest.synthetic_cost_reconciliation.audit_synthetic_costs',reject)
    result=run(bound)
    assert result['status']=='FAILED' and result['reason_code']=='synthetic_cost_audit_failed'
    assert result['synthetic_outcome'] is None and result['cost_reconciliation'] is None
    assert rehearsal_inventory(bound[0])['consumed']==1


@pytest.mark.parametrize('bound',['v4timed_exit_block'],indirect=True)
def test_unexecutable_synthetic_exit_stops_without_metrics(bound,monkeypatch):
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.signal',lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    result=run(bound)
    assert result['status']=='STOPPED'
    assert result['synthetic_outcome']['evaluation'] is None
    assert result['cost_reconciliation']['status']=='NOT_EVALUATED'
    assert rehearsal_inventory(bound[0])['consumed']==1

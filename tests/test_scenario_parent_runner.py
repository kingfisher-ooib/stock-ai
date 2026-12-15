import json
import pytest
from stock_ai.backtest.scenario_parent_runner import run_scenario_parent_rehearsal
from stock_ai.backtest.trial_ledger import rehearsal_inventory
from test_rehearsal_runner import bound
from test_parent_registration import plan


def run(bound):
    root,parent,case=bound
    return run_scenario_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child')


@pytest.mark.parametrize('bound',['v4scenario'],indirect=True)
def test_registered_parent_scenario_reaches_synthetic_engine(bound):
    output=run(bound)
    assert output['parent_rehearsal']['status']=='COMPLETED'
    assert output['fill_scenario_audit']['status']=='BLOCKED_FOR_REAL_MARKET'
    assert output['corporate_interval_audit']['findings']==[]
    assert not output['qualified_for_real_data']
    assert rehearsal_inventory(bound[0])['consumed']==1
    with pytest.raises(ValueError):run(bound)


@pytest.mark.parametrize('bound',['v4scenario'],indirect=True)
@pytest.mark.parametrize('path',['child/fill-scenario.json','src/stock_ai/backtest/fill_scenario.py',
                                  'src/stock_ai/backtest/scenario_parent_runner.py',
                                  'src/stock_ai/backtest/rehearsal_runner.py',
                                  'src/stock_ai/backtest/execution_cost_check.py',
                                  'src/stock_ai/backtest/corporate_rehearsal.py',
                                  'src/stock_ai/data/corporate_intervals.py'])
def test_changed_pins_cannot_start(bound,path):
    (bound[0]/path).write_text('changed')
    with pytest.raises(ValueError):run(bound)
    assert rehearsal_inventory(bound[0])['consumed']==0


@pytest.mark.parametrize('bound',['v4'],indirect=True)
def test_existing_v4_parent_without_scenario_cannot_use_new_entry(bound):
    with pytest.raises((ValueError,FileNotFoundError)):run(bound)
    assert rehearsal_inventory(bound[0])['consumed']==0


@pytest.mark.parametrize('bound',['v4scenario'],indirect=True)
def test_corporate_findings_block_before_parent_start(bound,monkeypatch):
    monkeypatch.setattr('stock_ai.backtest.scenario_parent_runner.audit_snapshot_intervals',
                        lambda *a,**k:dict(findings=[dict(reason='split_transition_missing')]))
    with pytest.raises(ValueError,match='corporate interval gate blocked'):run(bound)
    assert rehearsal_inventory(bound[0])['consumed']==0
    assert not list((bound[0]/'child/attempts').glob('*.json'))


@pytest.mark.parametrize('bound',['v4scenario'],indirect=True)
def test_common_runner_cannot_bypass_corporate_gate(bound,monkeypatch):
    from stock_ai.backtest.rehearsal_runner import run_parent_rehearsal
    root,parent,case=bound
    monkeypatch.setattr('stock_ai.backtest.scenario_parent_runner.audit_snapshot_intervals',
                        lambda *a,**k:dict(findings=[dict(reason='split_transition_missing')]))
    result=run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)
    assert result['status']=='FAILED' and result['reason_code']=='scenario_preflight_failed'
    assert rehearsal_inventory(root)['consumed']==1
    assert not list((root/'child/attempts').glob('*.json'))


@pytest.mark.parametrize('bound',['v4scenario'],indirect=True)
def test_common_runner_accepts_valid_scenario(bound):
    from stock_ai.backtest.rehearsal_runner import run_parent_rehearsal
    root,parent,case=bound
    result=run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)
    assert result['status']=='COMPLETED' and not result['qualified_for_real_data']


@pytest.mark.parametrize('bound',['v4timed_unknown_scenario_evidence'],indirect=True)
def test_unregistered_scenario_evidence_rejected_before_start(bound):
    with pytest.raises(ValueError,match='scenario evidence not registered'):
        run(bound)
    assert rehearsal_inventory(bound[0])['consumed']==0


@pytest.mark.parametrize('bound',['v4timed_unknown_scenario_evidence'],indirect=True)
def test_common_runner_cannot_bypass_unknown_scenario_evidence(bound):
    from stock_ai.backtest.rehearsal_runner import run_parent_rehearsal
    root,parent,case=bound
    result=run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)
    assert result['status']=='FAILED' and result['reason_code']=='scenario_preflight_failed'
    assert rehearsal_inventory(root)['consumed']==1
    assert not list((root/'child/attempts').glob('*.json'))

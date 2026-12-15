import json
import pytest
from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
from test_forward_snapshot_journal import setup,prepare,transition,observation


@pytest.mark.parametrize('fault',['missing','other_id','missing_evidence','late','missing_limitations','unsupported_fill_model'])
def test_unfixed_or_unsupported_scenario_stops_before_replay(setup,monkeypatch,fault):
    root,sha,(previous,current,_)=prepare(setup,monkeypatch)
    scenario=dict(scenario_id='synthetic',purpose='test assumption',rationale='conditional replay',
        limitations=['actual_allocation_unconfirmed','intraday_order_unobserved'],evidence_ids=['s'],
        registered_at='2025-01-01T00:00:00Z',fill_model='synthetic_full_if_shape_and_limit')
    if fault=='other_id':scenario['scenario_id']='other'
    if fault=='missing_evidence':scenario['evidence_ids']=['unknown']
    if fault=='late':scenario['registered_at']='2099-01-01T00:00:00Z'
    if fault=='missing_limitations':scenario['limitations']=[]
    if fault=='unsupported_fill_model':scenario['fill_model']='guaranteed_real_fill'
    raw=None if fault=='missing' else json.dumps(scenario).encode()
    result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=None,
        observation=observation(current),snapshot_transition=transition(previous,current),checkpoint_mode=True,
        replay_mode=True,replay_scenario_raw=raw)
    assert result['status']=='STOPPED' and result['observation'] is None
    assert 'portfolio_state' not in result and result['pnl_runs']==result['orders_sent']==0
    assert not result['qualified_for_real_data']

from datetime import datetime,timezone
import pytest
from stock_ai.backtest.forward_checkpoint_replay_synthetic import replay_checkpointed_synthetic_open
from stock_ai.backtest.forward_checkpoint_synthetic import save_synthetic_checkpoint
from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
from stock_ai.backtest.positions_v3 import mark_close
from test_forward_open_synthetic import prepared
from test_forward_plan_synthetic import setup,run
from test_forward_snapshot_journal import transition,observation
from test_swing_v3_schema import load


def initialized(setup,monkeypatch,*,empty=False,strategy='A',replay_mode=False,third_session=False,fourth_session=False,history_shape=None):
    root,plan=setup;previous,current,state,kwargs=prepared(shifted=True)
    if history_shape is not None:
        import math
        def shaped(snapshot):
            data=snapshot.model_dump();dates=data['sessions']
            for bar in data['bars']:
                i=min(dates.index(bar['session_date']),61)
                if history_shape=='B':
                    price=round(100+i*.2+math.sin(i*.7)*1.2-(2 if i==61 else 0))
                else:
                    price=round(100+i*.3)+(2 if history_shape=='C' and i==61 else 0)
                bar.update(open=str(price),high=str(price+1),low=str(price-1),close=str(price),
                           volume=1000 if history_shape=='C' and i==61 else 100)
            return load(data,source_blobs=kwargs['previous_source_blobs'])
        previous=shaped(previous);current=shaped(current)
    data=previous.model_dump();data['sessions']=data['sessions'][:-1]
    data['bars']=tuple(b for b in data['bars'] if b['session_date'] in data['sessions'])
    data['evaluation_end_session']=data['sessions'][-1]
    for rule in data['execution_rules']:rule['end_session']=data['sessions'][-1]
    before=load(data,source_blobs=kwargs['previous_source_blobs'])
    plan['sessions']=[previous.sessions[-1],current.sessions[-1]]
    if third_session or fourth_session:
        from test_swing_v3_schema import fixture
        plan['sessions'].append(fixture()['sessions'][63])
    if fourth_session:plan['sessions'].append(fixture()['sessions'][64])
    plan['strategy']=strategy
    plan['reconciliation_deadline']='2025-04-07' if fourth_session else '2025-04-04'
    monkeypatch.setattr('stock_ai.backtest.forward_plan_synthetic._now',lambda:datetime(2025,1,1,tzinfo=timezone.utc))
    run(setup)
    import hashlib
    sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    trans=transition(before,previous);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['previous_source_blobs']
    scenario=None
    if replay_mode:
        import json
        scenario=json.dumps(dict(scenario_id=plan['scenario_id'],purpose='synthetic replay',rationale='fixed test assumption',
            limitations=['actual_allocation_unconfirmed','intraday_order_unobserved'],evidence_ids=['s'],
            registered_at='2025-01-01T00:00:00Z',fill_model='synthetic_full_if_shape_and_limit')).encode()
    record=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=None,
        observation=observation(previous),snapshot_transition=trans,checkpoint_mode=True,replay_mode=replay_mode,
        replay_scenario_raw=scenario)
    assert record['status']=='OBSERVED_SYNTHETIC'
    if empty:
        from stock_ai.backtest.positions_v3 import new_portfolio
        state=new_portfolio(previous,as_of=previous.sessions[-1]+'T07:00:00Z')
    saved=save_synthetic_checkpoint(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        snapshot=previous,source_blobs=kwargs['previous_source_blobs'],portfolio=state)
    return root,sha,record,saved,previous,current,state,kwargs


def test_checkpointed_open_replay_and_next_journal_record(setup,monkeypatch):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch)
    result=replay_checkpointed_synthetic_open(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        checkpoint_sha256=saved['sha256'],previous=previous,current=current,
        previous_source_blobs=kwargs['previous_source_blobs'],current_source_blobs=kwargs['current_source_blobs'],
        gate_raw=kwargs['gate_raw'],gate_source_id='g')
    assert result['status']=='SYNTHETIC_CHECKPOINTED_OPEN_REPLAYED'
    assert [p.symbol for p in result['portfolio'].positions]==['1306'] and not result['qualified_for_real_data']
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    next_record=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,previous_checkpoint_sha256=saved['sha256'])
    assert next_record['status']=='OBSERVED_SYNTHETIC'
    end_state=mark_close(current,result['portfolio'],session=current.sessions[-1])
    next_checkpoint=save_synthetic_checkpoint(root,run_id='sample',plan_sha256=sha,expected_tail=next_record['record_hash'],
        snapshot=current,source_blobs=kwargs['current_source_blobs'],portfolio=end_state)
    assert next_checkpoint['status']=='SYNTHETIC_CHECKPOINT_SAVED'


def test_checkpointed_replay_rejects_wrong_state_hash(setup,monkeypatch):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch)
    with pytest.raises(ValueError,match='SHA'):
        replay_checkpointed_synthetic_open(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
            checkpoint_sha256='0'*64,previous=previous,current=current,
            previous_source_blobs=kwargs['previous_source_blobs'],current_source_blobs=kwargs['current_source_blobs'],
            gate_raw=kwargs['gate_raw'],gate_source_id='g')
    assert state.cash.sale_credits==0


def test_initial_anchor_requires_cash_only_registered_strategy_decision(setup,monkeypatch):
    import hashlib,json
    from stock_ai.backtest.forward_decision_synthetic import prepare_checkpointed_synthetic_decision
    from stock_ai.backtest.forward_rights_continuation_synthetic import _verify_cash_only_origin
    from test_swing_v3_schema import fixture
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True,third_session=True)
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',
        lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    day=previous.sessions[-1];target=current.sessions[-1]
    calendar=json.dumps(dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=day,
        next_session=target,following_session=fixture()['sessions'][63],available_at=day+'T06:00:00Z')).encode()
    calendar_sha=hashlib.sha256(calendar).hexdigest()
    decision=prepare_checkpointed_synthetic_decision(root,run_id='sample',plan_sha256=sha,
        expected_tail=record['record_hash'],checkpoint_sha256=saved['sha256'],snapshot=previous,
        source_blobs=kwargs['previous_source_blobs'],calendar_raw=calendar,calendar_sha256=calendar_sha,
        gate_raw=kwargs['gate_raw'],gate_source_id='g')
    rights_plan=dict(setup[1],run_id='rights',sessions=[target,fixture()['sessions'][63]],
        first_rights_gate_sha256=hashlib.sha256(kwargs['gate_raw']).hexdigest(),first_rights_gate_source_id='g',
        initial_anchor=dict(run_id='sample',plan_sha256=sha,journal_tail=record['record_hash'],
                            checkpoint_sha256=saved['sha256'],calendar_sha256=calendar_sha))
    assert _verify_cash_only_origin(root,plan=rights_plan,snapshot=previous,source_blobs=kwargs['previous_source_blobs'],
        initial_state=decision['portfolio'],calendar_raw=calendar,gate_raw=kwargs['gate_raw'])
    with pytest.raises(ValueError,match='initial holdings or orders differ'):
        _verify_cash_only_origin(root,plan=rights_plan,snapshot=previous,source_blobs=kwargs['previous_source_blobs'],
            initial_state=state,calendar_raw=calendar,gate_raw=kwargs['gate_raw'])
    with pytest.raises(ValueError,match='anchor input mismatch'):
        _verify_cash_only_origin(root,plan=rights_plan,snapshot=previous,source_blobs=kwargs['previous_source_blobs'],
            initial_state=decision['portfolio'],calendar_raw=calendar+b' ',gate_raw=kwargs['gate_raw'])
    with pytest.raises(ValueError,match='strategy mismatch'):
        _verify_cash_only_origin(root,plan=dict(rights_plan,strategy='B'),snapshot=previous,
            source_blobs=kwargs['previous_source_blobs'],initial_state=decision['portfolio'],
            calendar_raw=calendar,gate_raw=kwargs['gate_raw'])
    bad_anchor=dict(rights_plan['initial_anchor'],checkpoint_sha256='0'*64)
    with pytest.raises(ValueError,match='checkpoint SHA mismatch'):
        _verify_cash_only_origin(root,plan=dict(rights_plan,initial_anchor=bad_anchor),snapshot=previous,
            source_blobs=kwargs['previous_source_blobs'],initial_state=decision['portfolio'],
            calendar_raw=calendar,gate_raw=kwargs['gate_raw'])

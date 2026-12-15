import hashlib
import json
import pytest
from stock_ai.backtest.forward_decision_synthetic import prepare_checkpointed_synthetic_decision
from stock_ai.backtest.forward_open_synthetic import replay_synthetic_open
from stock_ai.backtest.forward_checkpoint_replay_synthetic import replay_checkpointed_synthetic_open
from stock_ai.backtest.entitlement_v3 import _snapshot_hash
from test_forward_checkpoint_replay_synthetic import setup,initialized
from test_swing_v3_schema import fixture


def decision_context(setup,monkeypatch,strategy='A',history_shape=None):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,strategy=strategy,history_shape=history_shape)
    prior=previous.sessions[-1]
    calendar=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
        next_session=current.sessions[-1],following_session=fixture()['sessions'][63],available_at=prior+'T06:00:00Z')
    raw=json.dumps(calendar).encode()
    params=dict(run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],checkpoint_sha256=saved['sha256'],
        snapshot=previous,source_blobs=kwargs['previous_source_blobs'],calendar_raw=raw,
        calendar_sha256=hashlib.sha256(raw).hexdigest(),gate_raw=kwargs['gate_raw'],gate_source_id='g')
    return root,params,previous,current,state,kwargs


def test_fixed_strategy_creates_prior_frozen_orders_then_replays(setup,monkeypatch):
    root,params,previous,current,state,kwargs=decision_context(setup,monkeypatch)
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    result=prepare_checkpointed_synthetic_decision(root,**params);frozen=result['portfolio']
    assert result['strategy']=='A' and result['target_session']==current.sessions[-1]
    assert len(frozen.cash.reservations)==2 and all(r.request.stop is not None for r in frozen.cash.reservations)
    assert not frozen.positions and state.cash.purchase_debits==0 and not result['qualified_for_real_data']
    replay=replay_synthetic_open(previous,current,frozen,expected_previous_sha256=_snapshot_hash(previous),
        previous_source_blobs=kwargs['previous_source_blobs'],current_source_blobs=kwargs['current_source_blobs'],
        gate_raw=kwargs['gate_raw'],gate_source_id='g')
    assert len(replay['portfolio'].positions)==2 and replay['orders_sent']==0
    integrated=replay_checkpointed_synthetic_open(root,run_id='sample',plan_sha256=params['plan_sha256'],
        expected_tail=params['expected_tail'],checkpoint_sha256=params['checkpoint_sha256'],previous=previous,current=current,
        previous_source_blobs=kwargs['previous_source_blobs'],current_source_blobs=kwargs['current_source_blobs'],
        gate_raw=kwargs['gate_raw'],gate_source_id='g',calendar_raw=params['calendar_raw'],calendar_sha256=params['calendar_sha256'])
    assert integrated['portfolio']==replay['portfolio']


@pytest.mark.parametrize('strategy',['A','B','C'])
def test_real_signal_on_flat_synthetic_data_creates_no_orders(setup,monkeypatch,strategy):
    root,params,previous,current,state,kwargs=decision_context(setup,monkeypatch,strategy)
    result=prepare_checkpointed_synthetic_decision(root,**params)
    assert not result['portfolio'].cash.reservations and result['strategy']==strategy


def test_decision_rejects_unpinned_gate_or_checkpoint(setup,monkeypatch):
    root,params,*_=decision_context(setup,monkeypatch)
    with pytest.raises(ValueError,match='gate source'):
        prepare_checkpointed_synthetic_decision(root,**dict(params,gate_raw=b'changed'))
    with pytest.raises(ValueError,match='SHA'):
        prepare_checkpointed_synthetic_decision(root,**dict(params,checkpoint_sha256='0'*64))


def test_decision_rejects_changed_fixed_strategy_config(setup,monkeypatch):
    root,params,*_=decision_context(setup,monkeypatch)
    path=root/'config/swing.yaml';path.write_text(path.read_text()+'\n# changed\n')
    with pytest.raises(ValueError,match='strategy source changed'):
        prepare_checkpointed_synthetic_decision(root,**params)


@pytest.mark.parametrize('strategy',['A','B','C'])
def test_registered_strategy_generates_frozen_orders_from_synthetic_history(setup,monkeypatch,strategy):
    root,params,previous,current,state,kwargs=decision_context(setup,monkeypatch,strategy,history_shape=strategy)
    decision=prepare_checkpointed_synthetic_decision(root,**params)
    reservations=decision['portfolio'].cash.reservations
    assert decision['strategy']==strategy and len(reservations)==2
    assert all(r.target_session==current.sessions[-1] and r.request.stop is not None for r in reservations)
    assert not decision['portfolio'].positions and not decision['qualified_for_real_data']
    replay=replay_synthetic_open(previous,current,decision['portfolio'],expected_previous_sha256=_snapshot_hash(previous),
        previous_source_blobs=kwargs['previous_source_blobs'],current_source_blobs=kwargs['current_source_blobs'],
        gate_raw=kwargs['gate_raw'],gate_source_id='g')
    assert len(replay['portfolio'].positions)==2 and replay['real_pnl_runs']==0

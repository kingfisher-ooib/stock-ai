from stock_ai.backtest.forward_checkpoint_synthetic import save_synthetic_checkpoint
from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
from stock_ai.backtest.positions_v3 import new_portfolio
from test_forward_snapshot_journal import setup,prepare,transition,observation
from test_swing_v3_schema import BLOB


def append(root,sha,tail,previous,current,**options):
    return append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=tail,
        observation=observation(current),snapshot_transition=transition(previous,current),checkpoint_mode=True,**options)


def test_checkpoint_mode_requires_prior_persisted_state_before_next_observation(setup,monkeypatch):
    root,sha,(first,second,third)=prepare(setup,monkeypatch)
    first_record=append(root,sha,None,first,second)
    state=new_portfolio(second,as_of=second.sessions[-1]+'T07:00:00Z')
    saved=save_synthetic_checkpoint(root,run_id='sample',plan_sha256=sha,expected_tail=first_record['record_hash'],
        snapshot=second,source_blobs={'s':BLOB},portfolio=state)
    next_record=append(root,sha,first_record['record_hash'],second,third,previous_checkpoint_sha256=saved['sha256'])
    assert next_record['status']=='OBSERVED_SYNTHETIC' and next_record['checkpoint_mode'] is True
    assert not next_record['qualified_for_real_data'] and next_record['pnl_runs']==next_record['orders_sent']==0


def test_checkpoint_mode_fails_closed_when_state_is_missing(setup,monkeypatch):
    root,sha,(first,second,third)=prepare(setup,monkeypatch)
    first_record=append(root,sha,None,first,second)
    stopped=append(root,sha,first_record['record_hash'],second,third,previous_checkpoint_sha256='0'*64)
    assert stopped['status']=='STOPPED' and stopped['reason_code']=='snapshot_continuity_failed'


def test_checkpoint_mode_cannot_be_disabled_midrun(setup,monkeypatch):
    root,sha,(first,second,third)=prepare(setup,monkeypatch)
    first_record=append(root,sha,None,first,second)
    stopped=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=first_record['record_hash'],
        observation=observation(third),snapshot_transition=transition(second,third))
    assert stopped['status']=='STOPPED' and stopped['reason_code']=='checkpoint_mode_mismatch'

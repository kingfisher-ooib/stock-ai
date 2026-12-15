import hashlib
from copy import deepcopy
from datetime import datetime,timezone
import pytest
from stock_ai.backtest.entitlement_v3 import _snapshot_hash
from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
from test_forward_plan_synthetic import setup,run
from test_swing_v3_schema import BLOB,fixture,load


def prepare(setup,monkeypatch):
    root,plan=setup;data=fixture();days=data['sessions']
    data['sources'][0]['retrieved_at']='2025-01-01T00:00:00Z'
    rename={'ETF-X':'1475','ETF-Y':'1306'}
    data['symbols']=[rename[s] for s in data['symbols']]
    for key in ('bars','unit_bases','lots','execution_rules'):
        for row in data[key]:row['symbol']=rename[row['symbol']]
    plan['sessions']=days[61:63];plan['reconciliation_deadline']=days[63]
    monkeypatch.setattr('stock_ai.backtest.forward_plan_synthetic._now',lambda:datetime(2025,1,1,tzinfo=timezone.utc))
    run(setup)
    sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    def snapshot(end):
        snap=deepcopy(data);snap['sessions']=days[:end+1]
        snap['bars']=[b for b in snap['bars'] if b['session_date'] in snap['sessions']]
        snap['evaluation_end_session']=days[end]
        for rule in snap['execution_rules']:rule['end_session']=days[end]
        return load(snap)
    return root,sha,[snapshot(i) for i in (60,61,62)]


def transition(previous,current):
    return dict(previous=previous,current=current,previous_sha256=_snapshot_hash(previous),
                previous_source_blobs={'s':BLOB},current_source_blobs={'s':BLOB})


def observation(snapshot):
    date=snapshot.sessions[-1];digest=hashlib.sha256(BLOB).hexdigest()
    return dict(session=date,decision_at=date+'T07:00:00Z',sources=[dict(symbol=s,
        observed_at=date+'T07:00:00Z',source_sha256=digest) for s in snapshot.symbols])


def append(root,sha,tail,snapshot_step,obs):
    return append_synthetic_observation(root,run_id='sample',plan_sha256=sha,
        expected_tail=tail,observation=obs,snapshot_transition=snapshot_step)


def test_incremental_snapshots_are_bound_to_journal_tail(setup,monkeypatch):
    root,sha,(first,second,third)=prepare(setup,monkeypatch)
    a=append(root,sha,None,transition(first,second),observation(second))
    b=append(root,sha,a['record_hash'],transition(second,third),observation(third))
    assert a['status']==b['status']=='OBSERVED_SYNTHETIC'
    assert a['snapshot_sha256']==_snapshot_hash(second) and b['snapshot_sha256']==_snapshot_hash(third)
    assert b['previous_hash']==a['record_hash'] and not b['qualified_for_real_data']
    assert b['pnl_runs']==b['orders_sent']==0
    assert a['synthetic_timing']['target_session']==third.sessions[-1]
    assert b['synthetic_timing']['target_session'] is None
    assert a['synthetic_timing']['independently_verified'] is False
    assert all(x['bar_available_at']==second.sessions[-1]+'T07:00:00Z'
               and x['observed_at']==second.sessions[-1]+'T07:00:00Z'
               for x in a['synthetic_timing']['sources'])


def test_delayed_observation_cannot_rewrite_prior_decision(setup,monkeypatch):
    root,sha,(first,second,third)=prepare(setup,monkeypatch)
    late=observation(second)
    late['sources'][0]['observed_at']=third.sessions[-1]+'T07:00:00Z'
    stopped=append(root,sha,None,transition(first,second),late)
    assert stopped['status']=='STOPPED' and stopped['reason_code']=='source_outside_window'
    assert stopped['observation'] is None and 'synthetic_timing' not in stopped
    with pytest.raises(ValueError,match='cannot resume'):
        append(root,sha,stopped['record_hash'],transition(first,second),observation(second))


@pytest.mark.parametrize('mutation',['old_hash','changed_history','wrong_source','missing_transition','wrong_session'])
def test_snapshot_failure_is_recorded_as_irreversible_stop(setup,monkeypatch,mutation):
    root,sha,(first,second,third)=prepare(setup,monkeypatch)
    a=append(root,sha,None,transition(first,second),observation(second))
    tr=transition(second,third);obs=observation(third)
    if mutation=='old_hash':tr['previous_sha256']='0'*64
    if mutation=='changed_history':
        data=third.model_dump();data['bars'][0]['close']='100';tr['current']=load(data)
    if mutation=='wrong_source':obs['sources'][0]['source_sha256']='0'*64
    if mutation=='missing_transition':tr=None
    if mutation=='wrong_session':tr['current']=second
    stopped=append(root,sha,a['record_hash'],tr,obs)
    assert stopped['status']=='STOPPED' and stopped['observation'] is None
    assert stopped['reason_code'] in ('snapshot_mode_mismatch','snapshot_continuity_failed')
    with pytest.raises(ValueError,match='cannot resume'):
        append(root,sha,stopped['record_hash'],transition(second,third),observation(third))


def test_diagnostic_journal_cannot_be_promoted_midrun(setup,monkeypatch):
    root,sha,(first,second,third)=prepare(setup,monkeypatch)
    a=append(root,sha,None,None,observation(second))
    stopped=append(root,sha,a['record_hash'],transition(second,third),observation(third))
    assert stopped['status']=='STOPPED' and stopped['reason_code']=='snapshot_mode_mismatch'

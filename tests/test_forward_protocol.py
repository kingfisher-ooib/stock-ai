import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from stock_ai.backtest.forward_protocol import register_conditional_forward_protocol, preview_synthetic_forward_schedule


def sha(raw):return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def setup(tmp_path):
    repo=Path(__file__).resolve().parents[1]
    for name in ('config/swing.yaml','config/forward-protocol-v1.json','docs/multi-etf/plan-v2.md',
                 'docs/multi-etf/research-policy-v3-2026-12-01.md'):
        path=tmp_path/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes((repo/name).read_bytes())
    raw=(tmp_path/'config/forward-protocol-v1.json').read_bytes()
    return tmp_path,raw


def test_conditional_registration_does_not_start_a_run_or_overwrite(setup):
    root,raw=setup
    result=register_conditional_forward_protocol(root,raw,sha256=sha(raw))
    assert result['status']=='CONDITIONAL_NOT_STARTED' and result['start_date'] is None
    assert not result['qualified_for_real_data'] and result['authorized_pnl_runs']==result['orders_sent']==0
    saved=json.loads((root/result['path']).read_text())
    assert saved['protocol']['scheduled_sessions']==126 and saved['protocol']['trade_risk_yen']==100
    with pytest.raises(FileExistsError):register_conditional_forward_protocol(root,raw,sha256=sha(raw))


@pytest.mark.parametrize('field,value',[('trade_risk_yen',200),('scheduled_sessions',252),
    ('qualifies_market_data',True),('authorized_pnl_runs',1),('candidate_priority',['1475']),('extra',True)])
def test_modified_protocol_cannot_be_registered_with_new_hash(setup,field,value):
    root,raw=setup;plan=json.loads(raw);plan[field]=value;altered=json.dumps(plan).encode()
    with pytest.raises(ValueError,match='fixed protocol'):
        register_conditional_forward_protocol(root,altered,sha256=sha(altered))
    assert not (root/'data/forward-protocol-registry').exists()


def test_synthetic_schedule_uses_next_session_and_fixed_length_without_release(setup):
    _,raw=setup;start=date(2027,1,1);sessions=[]
    while len(sessions)<180:
        if start.weekday()<5:sessions.append(start.isoformat())
        start+=timedelta(days=1)
    calendar=dict(synthetic=True,sessions=sessions)
    result=preview_synthetic_forward_schedule(raw,sha256=sha(raw),calendar=calendar,
        registration_at='2027-01-04T06:00:00Z',assumed_eligibility_at='2027-01-05T06:00:00Z')
    assert result['sessions'][0]=='2027-01-06' and len(result['sessions'])==126
    assert result['reconciliation_deadline']==sessions[sessions.index('2027-01-06')+135]
    assert not result['eligibility_verified'] and not result['registered_run']
    assert result['orders_sent']==result['authorized_pnl_runs']==0
    calendar['synthetic']=False
    with pytest.raises(ValueError,match='synthetic calendar'):
        preview_synthetic_forward_schedule(raw,sha256=sha(raw),calendar=calendar,
            registration_at='2027-01-04T06:00:00Z',assumed_eligibility_at='2027-01-05T06:00:00Z')

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import pytest
from stock_ai.backtest.forward_plan_synthetic import register_synthetic_forward_plan, PRIMARY_COST_ASSUMPTION


def digest(raw): return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def setup(tmp_path,monkeypatch):
    from stock_ai.backtest import forward_plan_synthetic as module
    monkeypatch.setattr(module,'_now',lambda:datetime(2026,11,26,0,tzinfo=timezone.utc))
    repo=Path(__file__).resolve().parents[1]
    for name in ('config/swing.yaml','docs/multi-etf/plan-v2.md'):
        raw=(repo/name).read_bytes()
        p=tmp_path/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
    plan=dict(run_id='sample',synthetic=True,strategy='A',symbols=['1475','1306'],
              sessions=['2026-11-27','2026-11-30'],reconciliation_deadline='2026-12-01',
              scenario_id='synthetic',cost_assumption=PRIMARY_COST_ASSUMPTION,
              config_sha256=digest((tmp_path/'config/swing.yaml').read_bytes()),
              plan_sha256=digest((tmp_path/'docs/multi-etf/plan-v2.md').read_bytes()))
    return tmp_path,plan


def run(e):
    root,plan=e;raw=json.dumps(plan).encode()
    return register_synthetic_forward_plan(root,raw,sha256=digest(raw))


def test_exclusive_future_plan_not_real_forward(setup):
    r=run(setup)
    assert r['status']=='PLANNED_SYNTHETIC_ONLY' and r['pnl_runs']==0
    assert not r['qualified_for_real_data'] and not r['market_calendar_verified']
    with pytest.raises(FileExistsError):run(setup)


@pytest.mark.parametrize('field,value',[('synthetic',False),('run_id','../old'),('strategy','AI'),
    ('symbols',['1306','1475']),('symbols',['1475','1475']),('sessions',['2026-11-26']),
    ('sessions',['2026-11-30','2026-11-27']),('sessions',['2026-11-27','2026-11-27']),
    ('reconciliation_deadline','2026-11-30'),('config_sha256','0'*64),('extra',True)])
def test_invalid_plan_never_creates_registration(setup,field,value):
    root,plan=setup;plan[field]=value
    with pytest.raises(ValueError):run(setup)
    assert not (root/'data/synthetic-forward-registry/sample.json').exists()


def test_input_and_pinned_bytes_checked(setup):
    root,plan=setup;raw=json.dumps(plan).encode()
    with pytest.raises(ValueError):register_synthetic_forward_plan(root,raw,sha256='0'*64)
    (root/'docs/multi-etf/plan-v2.md').write_bytes(b'changed')
    with pytest.raises(ValueError):run(setup)


def test_reject_duplicate_json_keys_and_timezone_boundary(setup,monkeypatch):
    root,plan=setup
    raw=b'{"synthetic": true, "synthetic": false}'
    with pytest.raises(ValueError):register_synthetic_forward_plan(root,raw,sha256=digest(raw))
    from stock_ai.backtest import forward_plan_synthetic as module
    monkeypatch.setattr(module,'_now',lambda:datetime(2026,11,26,16,tzinfo=timezone.utc))
    with pytest.raises(ValueError,match='first session'):
        run(setup)


def test_self_hashed_relaxed_budget_is_not_fixed_config(setup):
    root,plan=setup;path=root/'config/swing.yaml'
    path.write_text(path.read_text().replace('trade_risk_yen: 100','trade_risk_yen: 200'))
    plan['config_sha256']=digest(path.read_bytes())
    with pytest.raises(ValueError,match='original fixed'):run(setup)
    assert not (root/'data/synthetic-forward-registry/sample.json').exists()


def test_self_hashed_strategy_change_is_not_fixed_plan(setup):
    root,plan=setup;path=root/'docs/multi-etf/plan-v2.md'
    path.write_text(path.read_text()+'\nchanged\n');plan['plan_sha256']=digest(path.read_bytes())
    with pytest.raises(ValueError,match='original fixed'):run(setup)


def test_unregistered_cost_profile_rejected(setup):
    setup[1]['cost_assumption']='zero costs'
    with pytest.raises(ValueError,match='fixed primary cost'):run(setup)


def test_distribution_policy_must_be_fixed_and_present_at_registration(setup):
    root,plan=setup
    policy=(Path(__file__).resolve().parents[1]/'config/synthetic-distribution-policy-v1.json').read_bytes()
    path=root/'config/synthetic-distribution-policy-v1.json'
    path.write_bytes(policy)
    plan['distribution_policy_sha256']='0'*64
    with pytest.raises(ValueError,match='SHA mismatch'):run(setup)
    altered=policy.replace(b'"tax": "excluded"',b'"tax": "included"')
    path.write_bytes(altered);plan['distribution_policy_sha256']=digest(altered)
    with pytest.raises(ValueError,match='fixed synthetic distribution policy'):run(setup)
    assert not (root/'data/synthetic-forward-registry/sample.json').exists()


@pytest.mark.parametrize('fields',[
    {'first_rights_gate_sha256':'0'*64},
    {'first_rights_gate_sha256':'0'*63,'first_rights_gate_source_id':'g'},
    {'first_rights_gate_sha256':'0'*64,'first_rights_gate_source_id':'../bad'},
])
def test_first_rights_gate_registration_requires_canonical_digest_and_source(setup,fields):
    setup[1].update(fields)
    with pytest.raises(ValueError):run(setup)
    assert not (setup[0]/'data/synthetic-forward-registry/sample.json').exists()


@pytest.mark.parametrize('change',[{'run_id':'sample'},{'plan_sha256':'bad'},{'extra':'x'}])
def test_initial_anchor_must_be_separate_and_pinned(setup,change):
    plan=setup[1];plan.update(first_rights_gate_sha256='0'*64,first_rights_gate_source_id='g')
    anchor=dict(run_id='other',plan_sha256='1'*64,journal_tail='2'*64,
                checkpoint_sha256='3'*64,calendar_sha256='4'*64)
    anchor.update(change);plan['initial_anchor']=anchor
    with pytest.raises(ValueError,match='initial anchor'):run(setup)

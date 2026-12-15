from copy import deepcopy
import hashlib,json
from pathlib import Path
import pytest
from stock_ai.backtest.blocked_parent_plan import build_blocked_parent_plan
from stock_ai.backtest.parent_registration import register_parent
from test_parent_registration import plan


def build(fixture,checks):
    source,root=fixture
    return build_blocked_parent_plan(config_raw=(root/'config/swing.yaml').read_bytes(),
                                     parent_id='blocked_new',pins=source['pins'],checks=checks)


def test_all_excluded_parent_registers_without_trials(plan):
    body=build(plan,[]);root=plan[1]
    assert len(body['decisions'])==450 and all(d['status']=='EXCLUDED' for d in body['decisions'])
    assert all('diagnostic_missing' in reason for d in body['decisions'] for reason in d['reasons'])
    raw=json.dumps(body).encode();record=register_parent(raw,sha256=hashlib.sha256(raw).hexdigest(),source_root=root)
    assert record['authorized_runs']==record['pnl_runs']==0 and not record['qualified_for_real_data']
    assert not (root/'data/parent-research-rehearsals').exists()


def test_reasons_are_scoped_to_fixed_candidates(plan):
    checks=[dict(symbol='1475',category='ohlcv_warmup',status='BLOCKED',reason_code='missing_observations')]
    body=build(plan,checks)
    a=next(x for x in body['decisions'] if x['case_id']=='validation_1475_primary_A')
    b=next(x for x in body['decisions'] if x['case_id']=='validation_1306_primary_A')
    assert any('1475:ohlcv_warmup:missing_observations'==r for r in a['reasons'])
    assert all(not r.startswith('1475:') for r in b['reasons'])
    assert body==build(plan,checks)


def test_pass_diagnostics_or_changed_config_cannot_authorize(plan):
    with pytest.raises(ValueError):build(plan,[dict(symbol='1475',category='ohlcv_warmup',status='PASS',reason_code='yes')])
    (plan[1]/'config/swing.yaml').write_text('initial_cash: 200000')
    with pytest.raises(ValueError):build(plan,[])


def test_duplicate_and_oversized_reasons_rejected(plan):
    c=dict(symbol='1475',category='ohlcv_warmup',status='BLOCKED',reason_code='x')
    with pytest.raises(ValueError):build(plan,[c,c])
    c['reason_code']='x'*200
    with pytest.raises(ValueError,match='limit'):build(plan,[c])


def test_missing_execution_rules_exclude_registered_comparison_before_trials(plan):
    from stock_ai.data.dated_rules import audit_execution_schedule
    from stock_ai.data.preflight_summary import execution_rule_diagnostics
    audit=audit_execution_schedule(rules=[],sessions=['2025-01-07'],symbols=['1475'],
        daily_evidence=[],decision_at='2025-01-06T07:00:00Z')
    body=build(plan,execution_rule_diagnostics(audit))
    row=next(x for x in body['decisions'] if x['case_id']=='validation_1475_primary_A')
    assert row['status']=='EXCLUDED'
    assert any('1475:execution_rules:' in reason and 'missing_or_unknown' in reason for reason in row['reasons'])
    record=register_parent(json.dumps(body).encode(),sha256=hashlib.sha256(json.dumps(body).encode()).hexdigest(),
                           source_root=plan[1])
    assert record['authorized_runs']==record['pnl_runs']==0

import hashlib,json
import pytest
from stock_ai.backtest.synthetic_readiness_plan import build_synthetic_readiness_parent
from stock_ai.backtest.parent_registration import register_parent
from stock_ai.backtest.trial_ledger import start_rehearsal
from test_parent_registration import plan
from test_readiness_synthetic import all_pass


def build(fixture,checks,synthetic=True):
    data,root=fixture
    return build_synthetic_readiness_parent(config_raw=(root/'config/swing.yaml').read_bytes(),
                    parent_id='synthetic_fixture_parent',pins=data['pins'],checks=checks,synthetic=synthetic)


def test_all_blocked_registers_without_trials(plan):
    result=build(plan,[]);raw=json.dumps(result).encode()
    reg=register_parent(raw,sha256=hashlib.sha256(raw).hexdigest(),source_root=plan[1])
    assert len(reg['body']['decisions'])==450
    assert all(d['status']=='EXCLUDED' for d in reg['body']['decisions'])
    assert reg['authorized_runs']==reg['pnl_runs']==0
    with pytest.raises(ValueError,match='excluded'):
        start_rehearsal(plan[1],parent_id=reg['parent_id'],case_id=result['decisions'][0]['case_id'])


def test_single_missing_symbol_excludes_fixed_portfolio_not_others(plan):
    checks=[r for r in all_pass() if not (r['symbol']=='1475' and r['category']=='cash_availability')]
    result=build(plan,checks);rows={r['case_id']:r for r in result['decisions']}
    portfolio=rows['validation_portfolio_primary_A']
    assert portfolio['status']=='EXCLUDED' and portfolio['excluded_symbols']==['1475']
    assert '1475:cash_availability:diagnostic_missing' in portfolio['reasons']
    assert rows['validation_1306_primary_A']['status']=='PLANNED'
    assert rows['validation_1475_primary_A']['status']=='EXCLUDED'


def test_synthetic_pass_registers_but_never_authorizes_market(plan):
    result=build(plan,all_pass());raw=json.dumps(result).encode()
    record=register_parent(raw,sha256=hashlib.sha256(raw).hexdigest(),source_root=plan[1])
    assert all(d['status']=='PLANNED' for d in record['body']['decisions'])
    assert record['authorized_runs']==record['pnl_runs']==0 and not record['qualified_for_real_data']


def test_real_flag_and_malformed_checks_fail(plan):
    with pytest.raises(ValueError):build(plan,all_pass(),synthetic=False)
    checks=all_pass();checks[0]['status']='OUT_OF_SCOPE'
    with pytest.raises(ValueError):build(plan,checks)


def test_synthetic_planned_slot_uses_shared_rehearsal_ledger(plan):
    result=build(plan,all_pass());raw=json.dumps(result).encode()
    reg=register_parent(raw,sha256=hashlib.sha256(raw).hexdigest(),source_root=plan[1])
    case=result['decisions'][0]['case_id']
    start=start_rehearsal(plan[1],parent_id=reg['parent_id'],case_id=case)
    assert start['synthetic_rehearsal_only'] and start['authorized_real_runs']==0
    with pytest.raises(ValueError,match='already consumed'):
        start_rehearsal(plan[1],parent_id=reg['parent_id'],case_id=case)

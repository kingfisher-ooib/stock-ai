from copy import deepcopy
import pytest
from stock_ai.data.readiness_synthetic import summarize_synthetic_readiness, OPTIONAL
from stock_ai.data.preflight_summary import REQUIRED, summarize_blocked_checks
from stock_ai.data.official_inventory import CANDIDATES


def row(symbol,category,status='PASS'):
    return dict(symbol=symbol,category=category,status=status,reason_code='fixture_'+status.lower(),
                evidence_ids=['fixture_source'] if status=='PASS' else [],assumption_id='fixture_assumption')


def all_pass():return [row(s,c) for s in CANDIDATES for c in REQUIRED]


def test_all_pass_is_synthetic_and_never_authorizes():
    checks=all_pass();out=summarize_synthetic_readiness(checks=checks,synthetic=True)
    assert out['synthetic_ready_count']==5 and out['status']=='SYNTHETIC_DIAGNOSTICS_ONLY'
    assert out['authorized_runs']==out['pnl_runs']==0 and not out['qualified_for_real_data']
    assert out==summarize_synthetic_readiness(checks=checks,synthetic=True)
    assert all(f['status']=='OUT_OF_SCOPE' for r in out['inventory'] for f in r['findings'] if f['category'] in OPTIONAL)


def test_one_blocked_or_missing_does_not_pass():
    checks=all_pass();checks[0]=row('1475',REQUIRED[0],'BLOCKED')
    checks=[r for r in checks if not (r['symbol']=='1306' and r['category']==REQUIRED[1])]
    out=summarize_synthetic_readiness(checks=checks,synthetic=True)
    assert [r['status'] for r in out['inventory'][:2]]==['EXCLUDED','EXCLUDED']
    assert 'diagnostic_missing' in out['inventory'][1]['exclusion_reasons']
    assert out['synthetic_ready_count']==3


def test_all_excluded_has_null_metrics_and_zero_runs():
    out=summarize_synthetic_readiness(checks=[],synthetic=True)
    assert out['status']=='ALL_EXCLUDED' and out['metrics'] is None
    assert all(r['metrics'] is None and r['status']=='EXCLUDED' for r in out['inventory'])
    assert out['authorized_runs']==out['pnl_runs']==0


@pytest.mark.parametrize('mutation',['duplicate','required_out','unknown','pass_no_source','real','extra'])
def test_invalid_or_real_claims_rejected(mutation):
    checks=all_pass();synthetic=True
    if mutation=='duplicate':checks.append(deepcopy(checks[0]))
    if mutation=='required_out':checks[0]['status']='OUT_OF_SCOPE'
    if mutation=='unknown':checks[0]['category']='invented'
    if mutation=='pass_no_source':checks[0]['evidence_ids']=[]
    if mutation=='real':synthetic=False
    if mutation=='extra':checks[0]['eligible_for_real_data']=True
    with pytest.raises(ValueError):summarize_synthetic_readiness(checks=checks,synthetic=synthetic)


def test_synthetic_pass_cannot_enter_real_blocked_aggregator():
    out=summarize_synthetic_readiness(checks=all_pass(),synthetic=True)
    diagnostic=out['inventory'][0]['findings'][0]
    with pytest.raises(ValueError):summarize_blocked_checks([diagnostic])

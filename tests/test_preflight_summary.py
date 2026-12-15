import pytest
from stock_ai.data.preflight_summary import summarize_blocked_checks, REQUIRED


def test_empty_diagnostics_do_not_pass():
    r=summarize_blocked_checks([])
    assert len(r['inventory'])==5 and r['status']=='ALL_EXCLUDED'
    assert all(len(x['findings'])==len(REQUIRED) and x['metrics'] is None for x in r['inventory'])
    assert r['authorized_runs']==r['pnl_runs']==0 and not r['qualified_for_real_data']


def test_reason_is_scoped_and_deterministic():
    checks=[dict(symbol='1475',category='ohlcv_warmup',status='BLOCKED',reason_code='missing')]
    r=summarize_blocked_checks(checks)
    assert r==summarize_blocked_checks(checks)
    assert r['inventory'][0]['findings'][0]['reason_code']=='missing'
    assert r['inventory'][1]['findings'][0]['reason_code']=='diagnostic_missing'


@pytest.mark.parametrize('changes',[{'status':'PASS'},{'symbol':'FX'},{'category':'unknown'},
                                     {'reason_code':''},{'extra':True}])
def test_untrusted_or_invalid_diagnostics_refused(changes):
    c=dict(symbol='1475',category='ohlcv_warmup',status='BLOCKED',reason_code='missing');c.update(changes)
    with pytest.raises(ValueError):summarize_blocked_checks([c])


def test_duplicate_diagnostic_refused():
    c=dict(symbol='1475',category='ohlcv_warmup',status='BLOCKED',reason_code='missing')
    with pytest.raises(ValueError,match='duplicate'):summarize_blocked_checks([c,c])


def test_cost_scenario_connects_to_blocked_preflight():
    from stock_ai.data.preflight_summary import execution_cost_diagnostics
    from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption
    audit=audit_execution_cost_assumption(assumption_id='primary',spread_bps=6,slippage_bps=2,fee_yen=0,
          evidence_ids=[],fee_status='unconfirmed',execution_evidence_status='unconfirmed')
    item=execution_cost_diagnostics('1475',audit)
    row=summarize_blocked_checks([item])['inventory'][0]
    findings={r['category']:r for r in row['findings']}
    assert 'broker_fee_conditions_unconfirmed' in findings['execution_cost']['reason_code']
    assert row['status']=='EXCLUDED' and row['metrics'] is None


@pytest.mark.parametrize('change',[{'status':'PASS'},{'qualified_for_real_data':True},
    {'realized_cost_verified':True},{'actual_allocation':'filled'},{'reasons':[]}])
def test_cost_adapter_rejects_self_qualification(change):
    from stock_ai.data.preflight_summary import execution_cost_diagnostics
    audit=dict(status='BLOCKED',qualified_for_real_data=False,realized_cost_verified=False,
               actual_allocation='unconfirmed',reasons=['missing'])
    audit.update(change)
    with pytest.raises(ValueError):execution_cost_diagnostics('1475',audit)

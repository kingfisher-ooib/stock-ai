"""Synthetic coverage only: none of these prices are market observations."""
from copy import deepcopy
from datetime import date,timedelta

import pytest
from test_parent_registration import plan

from stock_ai.data.synthetic_coverage import audit_synthetic_coverage
from stock_ai.data.preflight_summary import synthetic_coverage_diagnostics,summarize_blocked_checks


@pytest.fixture
def coverage():
    sessions=[(date(2025,1,1)+timedelta(days=n)).isoformat() for n in range(66)]
    return dict(synthetic=True,sessions=sessions,symbols=['1475','1306'],
        periods={'development':[sessions[60],sessions[62]],'validation':[sessions[63],sessions[65]]},
        bars=[],halts=[],as_of='2026-01-01T00:00:00Z')


def test_warmups_fixed_periods_and_exclusion(coverage):
    result=audit_synthetic_coverage(**coverage)
    assert result==audit_synthetic_coverage(**coverage)
    for item in result['inventory']:
        assert len(item['periods']['development']['warmup'])==60
        assert len(item['periods']['validation']['fixed'])==3
        assert all(r['price_status']=='missing_record' for r in item['periods']['development']['warmup'])
    summary=summarize_blocked_checks(synthetic_coverage_diagnostics(result))
    assert summary['status']=='ALL_EXCLUDED' and summary['pnl_runs']==0
    assert 'warmup_unpriced' in summary['inventory'][0]['findings'][0]['reason_code']


def test_coverage_diagnostics_exclude_fixed_parent_before_any_trial(coverage,plan):
    from pathlib import Path
    from stock_ai.backtest.blocked_parent_plan import build_blocked_parent_plan
    config=(Path(__file__).resolve().parents[1]/'config/swing.yaml').read_bytes()
    checks=synthetic_coverage_diagnostics(audit_synthetic_coverage(**coverage))
    parent=build_blocked_parent_plan(config_raw=config,parent_id='synthetic_coverage',pins=plan[0]['pins'],checks=checks)
    assert len(parent['decisions'])==450
    assert all(row['status']=='EXCLUDED' for row in parent['decisions'])
    assert any('1475:ohlcv_warmup:' in reason for row in parent['decisions'] for reason in row['reasons'])


def test_provider_no_trade_and_halt_remain_distinct_from_prices(coverage):
    day=coverage['sessions'][60]
    coverage['bars']=[dict(symbol='1475',session=day,status='provider_no_trade',ohlc=None,volume=None,
                           source_id='synthetic-price',observed_at=day+'T07:00:00Z')]
    coverage['halts']=[dict(symbol='1475',session=day,source_id='synthetic-halt',observed_at=day+'T08:00:00Z')]
    result=audit_synthetic_coverage(**coverage)
    row=result['inventory'][0]['periods']['development']['fixed'][0]
    assert row['price_status']=='provider_no_trade' and row['halt_status']=='declared_full_session_halt'
    assert 'halt_requires_review' in synthetic_coverage_diagnostics(result)[0]['reason_code']
    coverage['bars'][0].update(status='raw_ohlcv',ohlc=dict(open=100,high=110,low=90,close=105),volume=10)
    with pytest.raises(ValueError,match='conflicts'):audit_synthetic_coverage(**coverage)


@pytest.mark.parametrize('mutation', ['duplicate','no_trade_price','missing_volume','early','future','overlap','real'])
def test_invalid_or_unavailable_inputs_are_rejected(coverage,mutation):
    day=coverage['sessions'][60]
    row=dict(symbol='1475',session=day,status='raw_ohlcv',ohlc=dict(open=100,high=110,low=90,close=105),
             volume=10,source_id='synthetic-price',observed_at=day+'T07:00:00Z')
    coverage['bars']=[row]
    if mutation=='duplicate':coverage['bars'].append(deepcopy(row))
    if mutation=='no_trade_price':row['status']='provider_no_trade'
    if mutation=='missing_volume':row['volume']=None
    if mutation=='early':row['observed_at']=day+'T06:59:59Z'
    if mutation=='future':row['observed_at']='2027-01-01T00:00:00Z'
    if mutation=='overlap':coverage['periods']['validation'][0]=day
    if mutation=='real':coverage['synthetic']=False
    with pytest.raises(ValueError):audit_synthetic_coverage(**coverage)

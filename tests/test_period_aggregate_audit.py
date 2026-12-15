from copy import deepcopy
import hashlib
import json

import pytest

from stock_ai.data.period_aggregate_audit import (audit_period_aggregates,audit_secondary_daily_comparison,
                                                   bind_period_aggregate_audit)
from stock_ai.data.official_inventory import CANDIDATES


def fixture():
    sessions=['2024-01-04','2024-01-05','2024-02-01']
    rows=[dict(symbol=s,date=day,status='raw_ohlcv_available',
        ohlc=dict(open=10,high=12,low=9,close=11),volume=100) for s in CANDIDATES for day in sessions]
    segments=[]
    for s in CANDIDATES:
        segments.extend([
            dict(symbol=s,year_month='202401',first_date='2024-01-04',last_date='2024-01-05',
                open=10,high=12,low=9,close=11,non_tostnet_volume=200,days_traded=2),
            dict(symbol=s,year_month='202402',first_date='2024-02-01',last_date='2024-02-01',
                open=10,high=12,low=9,close=11,non_tostnet_volume=100,days_traded=1)])
    return sessions,rows,segments


def test_complete_period_aggregates_preserve_daily_and_halt_limits():
    sessions,rows,segments=fixture();out=audit_period_aggregates(calendar_sessions=sessions,
        daily_rows=rows,monthly_segments=segments,independent_month_end='2024-02')
    assert all(value['AGGREGATES_MATCH']==2 for value in out['status_counts'].values())
    assert all(row['aggregate_differences']==0 and not row['daily_bar_values_independently_verified']
               and not row['exceptional_or_intraday_halts_verified'] for row in out['inventory'])
    assert out['authorized_runs']==out['pnl_runs']==0 and not out['qualified_for_real_data']


def test_known_volume_difference_is_recorded_not_corrected():
    sessions,rows,segments=fixture();segments[0]['non_tostnet_volume']=203
    out=audit_period_aggregates(calendar_sessions=sessions,daily_rows=rows,
        monthly_segments=segments,independent_month_end='2024-02')
    finding=next(row for row in out['segments'] if row['symbol']=='1475' and row['year_month']=='202401')
    assert finding['status']=='DIFFERENCES'
    assert finding['differences']['volume']=={'official':'203','observed':'200','difference':'-3'}


@pytest.mark.parametrize('mutation',('missing_daily','duplicate_daily','missing_month','reordered_calendar'))
def test_incomplete_or_ambiguous_inputs_are_rejected(mutation):
    sessions,rows,segments=fixture()
    if mutation=='missing_daily':rows.pop()
    elif mutation=='duplicate_daily':rows.append(deepcopy(rows[0]))
    elif mutation=='missing_month':segments.pop()
    else:sessions.reverse()
    with pytest.raises(ValueError):audit_period_aggregates(calendar_sessions=sessions,
        daily_rows=rows,monthly_segments=segments,independent_month_end='2024-02')


def test_secondary_daily_comparison_records_match_difference_and_missing_without_fill():
    sessions,rows,_=fixture();secondary=[]
    for row in rows:
        secondary.append(dict(symbol=row['symbol'],date=row['date'],open=10,high=12,low=9,close=11,volume=100))
    secondary[0]['close']=11.5;secondary[1]['volume']=None
    out=audit_secondary_daily_comparison(calendar_sessions=sessions,daily_rows=rows,
        secondary_rows=secondary,periods={'fixed':['2024-01-04','2024-02-01']})
    first=out['inventory'][0]
    assert first['matches']==1 and first['differences']==1 and first['missing_values']==1
    assert first['difference_dates']==[{'date':'2024-01-04','fields':['close']}]
    assert first['missing']==[{'date':'2024-01-05','fields':['volume']}]
    assert not first['daily_values_independently_certified'] and out['pnl_runs']==0


def test_secondary_daily_comparison_requires_complete_unique_calendar():
    sessions,rows,_=fixture();secondary=[dict(symbol=row['symbol'],date=row['date'],
        open=10,high=12,low=9,close=11,volume=100) for row in rows]
    with pytest.raises(ValueError,match='complete'):
        audit_secondary_daily_comparison(calendar_sessions=sessions,daily_rows=rows,
            secondary_rows=secondary[:-1],periods={'fixed':['2024-01-04','2024-02-01']})


def bound_fixture():
    inventory=[dict(symbol=s,aggregate_differences=0,qualified_for_real_data=False,
        daily_bar_values_independently_verified=False,exceptional_or_intraday_halts_verified=False)
        for s in CANDIDATES]
    secondary=[dict(symbol=s,period=p,daily_values_independently_certified=False)
        for s in CANDIDATES for p in ('development','validation','seen_reference')]
    value=dict(role='full_period_monthly_aggregate_diagnostic_not_daily_certification',
        fixed_period=['2024-01-04','2026-11-13'],as_of='2026-12-03T00:00:00Z',
        config_sha256='a',calendar_sha256='b',snapshot_index_sha256='c',rakuten_index_sha256='d',
        inventory=inventory,secondary_daily_audit=dict(
            role='full_period_secondary_daily_diagnostic_not_independent_certification',inventory=secondary,
            qualified_for_real_data=False,authorized_runs=0,pnl_runs=0),
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)
    raw=json.dumps(value).encode();return value,raw,hashlib.sha256(raw).hexdigest()


def test_blocked_period_audit_binds_without_promoting_aggregate_agreement():
    _,raw,digest=bound_fixture();out=bind_period_aggregate_audit(raw=raw,sha256=digest,
        as_of='2026-12-04T00:00:00Z',expected_hashes=dict(config_sha256='a',calendar_sha256='b',
        snapshot_index_sha256='c',rakuten_index_sha256='d'))
    assert out['status']=='PERIOD_AGGREGATE_AUDIT_BOUND_BLOCKED'
    assert not out['daily_values_independently_certified']
    assert not out['exceptional_or_intraday_halts_verified'] and out['pnl_runs']==0


@pytest.mark.parametrize('mutation',('hash','qualified','halts','late','source_hash','secondary_ready'))
def test_forged_period_audit_is_rejected(mutation):
    value,raw,digest=bound_fixture()
    if mutation=='hash':digest='0'*64
    elif mutation=='qualified':value['qualified_for_real_data']=True
    elif mutation=='halts':value['inventory'][0]['exceptional_or_intraday_halts_verified']=True
    elif mutation=='late':value['as_of']='2026-12-05T00:00:00Z'
    elif mutation=='source_hash':value['calendar_sha256']='wrong'
    else:value['secondary_daily_audit']['inventory'][0]['daily_values_independently_certified']=True
    if mutation!='hash':raw=json.dumps(value).encode();digest=hashlib.sha256(raw).hexdigest()
    with pytest.raises(ValueError):bind_period_aggregate_audit(raw=raw,sha256=digest,
        as_of='2026-12-04T00:00:00Z',expected_hashes=dict(config_sha256='a',calendar_sha256='b',
        snapshot_index_sha256='c',rakuten_index_sha256='d'))

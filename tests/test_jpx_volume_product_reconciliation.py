from copy import deepcopy
import hashlib
import json

import pytest

from stock_ai.data.jpx_volume_product_reconciliation import (
    bind_volume_product_period_reconciliation,bind_volume_product_reconciliation,
    reconcile_volume_products)
from stock_ai.data.official_inventory import CANDIDATES


def fixture():
    days=('2024-05-01','2024-05-02')
    daily=[dict(symbol=s,date=d,status='raw_ohlcv_available',volume=100) for s in CANDIDATES for d in days]
    monthly=[dict(symbol=s,year_month='202405',non_tostnet_volume=200) for s in CANDIDATES]
    quotes=[dict(symbol=s,on_auction_daily_average_volume=100) for s in CANDIDATES]
    return daily,monthly,quotes


def test_reconciliation_preserves_official_product_difference_without_repair():
    daily,monthly,quotes=fixture();monthly[1]['non_tostnet_volume']=203
    out=reconcile_volume_products(daily_rows=daily,monthly_segments=monthly,quote_rows=quotes)
    row=out['inventory'][1]
    assert row['status']=='QUOTE_MATCH_MARKET_TABLE_DIFFERS'
    assert row['daily_union_volume']=='200' and row['official_product_difference']=='3'
    assert not row['daily_volume_independently_certified'] and out['pnl_runs']==0


@pytest.mark.parametrize('mutation',('missing_daily','duplicate_daily','missing_monthly','fractional_average'))
def test_reconciliation_rejects_incomplete_or_ambiguous_inputs(mutation):
    daily,monthly,quotes=fixture()
    if mutation=='missing_daily':daily.pop()
    elif mutation=='duplicate_daily':daily.append(deepcopy(daily[0]))
    elif mutation=='missing_monthly':monthly.pop()
    else:quotes[0]['on_auction_daily_average_volume']='100.00001'
    with pytest.raises(ValueError):reconcile_volume_products(
        daily_rows=daily,monthly_segments=monthly,quote_rows=quotes)


def test_binding_rechecks_source_hashes_and_keeps_daily_volume_blocked(tmp_path):
    root=tmp_path;left=root/'left.xlsx';right=root/'right.xlsx';left.write_bytes(b'a');right.write_bytes(b'b')
    value=dict(role='jpx_official_volume_product_reconciliation_not_daily_certification',year_month='202405',
        etf_quote_matches=5,monthly_market_table_matches=3,as_of='2026-12-04T00:00:00Z',
        unresolved_official_product_differences=[{'symbol':'1306','difference':'1000'},
                                                {'symbol':'1321','difference':'3'}],
        source_files=[{'path':'left.xlsx','sha256':hashlib.sha256(b'a').hexdigest()},
                      {'path':'right.xlsx','sha256':hashlib.sha256(b'b').hexdigest()}],
        inventory=[dict(symbol=s,daily_volume_independently_certified=False) for s in CANDIDATES],
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)
    path=root/'audit.json';raw=json.dumps(value).encode();path.write_bytes(raw)
    out=bind_volume_product_reconciliation(source_root=root,audit_path=path,
        audit_sha256=hashlib.sha256(raw).hexdigest(),as_of='2026-12-04T01:00:00Z')
    assert out['status']=='OFFICIAL_VOLUME_PRODUCTS_BOUND_DAILY_VOLUME_BLOCKED'
    assert not out['daily_volume_independently_certified'] and out['pnl_runs']==0


def test_binding_rejects_tampered_source(tmp_path):
    root=tmp_path;left=root/'left.xlsx';right=root/'right.xlsx';left.write_bytes(b'a');right.write_bytes(b'b')
    value=dict(role='jpx_official_volume_product_reconciliation_not_daily_certification',year_month='202405',
        etf_quote_matches=5,monthly_market_table_matches=3,as_of='2026-12-04T00:00:00Z',
        unresolved_official_product_differences=[{'symbol':'1306','difference':'1000'},
                                                {'symbol':'1321','difference':'3'}],
        source_files=[{'path':'left.xlsx','sha256':hashlib.sha256(b'a').hexdigest()},
                      {'path':'right.xlsx','sha256':hashlib.sha256(b'b').hexdigest()}],
        inventory=[dict(symbol=s,daily_volume_independently_certified=False) for s in CANDIDATES],
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)
    path=root/'audit.json';raw=json.dumps(value).encode();path.write_bytes(raw);left.write_bytes(b'changed')
    with pytest.raises(ValueError,match='source hash'):
        bind_volume_product_reconciliation(source_root=root,audit_path=path,
            audit_sha256=hashlib.sha256(raw).hexdigest(),as_of='2026-12-04T01:00:00Z')


def test_period_binding_requires_all_165_quote_matches_and_preserves_two_differences(tmp_path):
    sources=[]
    for i in range(66):
        path=tmp_path/f'{i}.xlsx';content=str(i).encode();path.write_bytes(content)
        sources.append(dict(path=path.name,sha256=hashlib.sha256(content).hexdigest()))
    months=[]
    for year in range(2024,2027):
        for month in range(1,13):
            ym=f'{year}{month:02d}'
            if ym>'202609':continue
            months.append(dict(year_month=ym,inventory=[dict(
                symbol=s,daily_volume_independently_certified=False) for s in CANDIDATES]))
    value=dict(role='jpx_official_volume_product_period_reconciliation_not_daily_certification',
        period=['202401','202609'],month_count=33,symbol_month_count=165,
        etf_quote_matches=165,monthly_market_table_matches=163,as_of='2026-12-04T00:00:00Z',
        unresolved_official_product_differences=[dict(year_month='202405',symbol='1306',difference='1000'),
                                                dict(year_month='202405',symbol='1321',difference='3')],
        source_files=sources,months=months,qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)
    path=tmp_path/'period.json';raw=json.dumps(value).encode();path.write_bytes(raw)
    out=bind_volume_product_period_reconciliation(source_root=tmp_path,audit_path=path,
        audit_sha256=hashlib.sha256(raw).hexdigest(),as_of='2026-12-04T01:00:00Z')
    assert out['etf_quote_matches']==165 and out['monthly_market_table_matches']==163
    assert not out['daily_volume_independently_certified'] and out['pnl_runs']==0

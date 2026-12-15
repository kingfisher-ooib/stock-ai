import pytest

from stock_ai.data.jpx_daily_price_pdf import (bind_jpx_daily_price_audit,
                                                bind_jpx_daily_price_period_audit,
                                                compare_jpx_daily_prices,
                                                parse_jpx_daily_price_pages)


TEXT = '''約定年月日 銘柄コード 銘柄名称 前場始値 前場高値 前場安値 前場終値 後場始値 後場高値 後場安値 後場終値
20240501 13060 ＮＦ ＴＯＰＩＸ 2876.5 2889.5 2868.5 2881 2884 2895 2880.5 2881.5
20240501 13210 ＮＦ 日経２２５ 39760 39970 39710 39870 39920 40130 39920 39930
'''


def test_parse_sessions_and_compare_daily_ohlc():
    rows = parse_jpx_daily_price_pages([TEXT], symbols=['1306','1321'], year_month='2024-05')
    assert rows[0]['daily_ohlc'] == {'open':'2876.5','high':'2895','low':'2868.5','close':'2881.5'}
    csv_rows = {
        ('1306','2024-05-01'):{'open':'2876.5','high':'2895','low':'2868.5','close':'2881.5'},
        ('1321','2024-05-01'):{'open':'39760','high':'40130','low':'39710','close':'39930'},
    }
    result = compare_jpx_daily_prices(official_rows=rows,csv_rows=csv_rows,
        symbols=['1306','1321'],expected_sessions=['2024-05-01'])
    assert result['matched_symbol_days'] == 2 and result['differing_symbol_days'] == 0
    assert result['full_day_price_presence'] is True
    assert result['volume_certified'] is False and result['intraday_halts_certified'] is False
    assert result['qualified_for_real_data'] is False and result['pnl_runs'] == 0


def test_difference_is_recorded_without_substitution():
    rows = parse_jpx_daily_price_pages([TEXT], symbols=['1306','1321'], year_month='2024-05')
    csv_rows = {(row['symbol'],row['date']):dict(row['daily_ohlc']) for row in rows}
    csv_rows[('1306','2024-05-01')]['close'] = '1'
    result = compare_jpx_daily_prices(official_rows=rows,csv_rows=csv_rows,
        symbols=['1306','1321'],expected_sessions=['2024-05-01'])
    assert result['differing_symbol_days'] == 1
    assert next(x for x in result['comparisons'] if x['symbol']=='1306')['differing_fields'] == ['close']


@pytest.mark.parametrize('text', [
    '20240501 13060 name 10 9 8 9 10 11 9 10',
    '20240501 13060 name 10 11 - 10 10 11 9 10',
    '20240601 13060 name 10 11 9 10 10 11 9 10',
])
def test_invalid_session_or_month_is_rejected(text):
    with pytest.raises(ValueError):
        parse_jpx_daily_price_pages([text],symbols=['1306'],year_month='2024-05')


def test_missing_official_day_is_rejected():
    with pytest.raises(ValueError,match='coverage mismatch'):
        compare_jpx_daily_prices(official_rows=[],csv_rows={},symbols=['1306'],
                                 expected_sessions=['2024-05-01'])


def test_bind_rechecks_result_and_pdf_provenance(tmp_path):
    import hashlib,json
    raw=b'%PDF synthetic'; source=tmp_path/'source';source.mkdir()
    (source/'original.pdf').write_bytes(raw)
    manifest={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
    mblob=json.dumps(manifest).encode();(source/'manifest.json').write_bytes(mblob)
    audit={'as_of':'2026-12-04T00:00:00Z',
        'role':'official_jpx_daily_price_certification_without_volume_or_intraday_halt_certification',
        'year_month':'2024-05','source':{'directory':'source',
            'manifest_sha256':hashlib.sha256(mblob).hexdigest(),'raw_sha256':hashlib.sha256(raw).hexdigest()},
        'comparison':{'expected_symbol_days':105,'official_symbol_days':105,'matched_symbol_days':105,
            'differing_symbol_days':0,'volume_certified':False,'intraday_halts_certified':False},
        'qualified_for_real_data':False,'authorized_runs':0,'pnl_runs':0}
    ablob=json.dumps(audit).encode();path=tmp_path/'audit.json';path.write_bytes(ablob)
    result=bind_jpx_daily_price_audit(source_root=tmp_path,audit_path=path,
        audit_sha256=hashlib.sha256(ablob).hexdigest(),as_of='2026-12-04T01:00:00Z')
    assert result['matched_symbol_days']==105 and result['qualified_for_real_data'] is False
    audit['comparison']['volume_certified']=True
    forged=json.dumps(audit).encode();path.write_bytes(forged)
    with pytest.raises(ValueError):
        bind_jpx_daily_price_audit(source_root=tmp_path,audit_path=path,
            audit_sha256=hashlib.sha256(forged).hexdigest(),as_of='2026-12-04T01:00:00Z')


def test_period_binding_requires_ordered_months_and_sums_price_only_scope(tmp_path):
    import hashlib,json
    specs=[]
    for month,count in (('2024-05',105),('2024-06',100)):
        source=tmp_path/month;source.mkdir();raw=b'%PDF'+month.encode();(source/'original.pdf').write_bytes(raw)
        manifest={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
        mblob=json.dumps(manifest).encode();(source/'manifest.json').write_bytes(mblob)
        audit={'as_of':'2026-12-04T00:00:00Z',
            'role':'official_jpx_daily_price_certification_without_volume_or_intraday_halt_certification',
            'year_month':month,'source':{'directory':month,'manifest_sha256':hashlib.sha256(mblob).hexdigest(),
                'raw_sha256':hashlib.sha256(raw).hexdigest()},
            'comparison':{'expected_symbol_days':count,'official_symbol_days':count,'matched_symbol_days':count,
                'differing_symbol_days':0,'volume_certified':False,'intraday_halts_certified':False},
            'qualified_for_real_data':False,'authorized_runs':0,'pnl_runs':0}
        blob=json.dumps(audit).encode();apath=tmp_path/f'{month}.json';apath.write_bytes(blob)
        specs.append({'year_month':month,'path':apath.name,'sha256':hashlib.sha256(blob).hexdigest()})
    index={'role':'official_jpx_daily_price_period_index_without_volume_or_intraday_halt_certification',
        'as_of':'2026-12-04T00:30:00Z','audits':specs,'matched_symbol_days':205,
        'qualified_for_real_data':False,
        'authorized_runs':0,'pnl_runs':0}
    blob=json.dumps(index).encode();path=tmp_path/'index.json';path.write_bytes(blob)
    out=bind_jpx_daily_price_period_audit(source_root=tmp_path,audit_path=path,
        audit_sha256=hashlib.sha256(blob).hexdigest(),as_of='2026-12-04T01:00:00Z')
    assert out['months']==['2024-05','2024-06'] and out['matched_symbol_days']==205
    assert not out['volume_certified'] and out['pnl_runs']==0

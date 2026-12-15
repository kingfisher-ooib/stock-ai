import hashlib,json
import pytest
from stock_ai.backtest.observation_timing_path import (audit_jpx_daily_report_timing,
    audit_jquants_daily_timing,bind_observation_timing_path)


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def fixture(tmp_path):
    policy=tmp_path/'policy.json';policy.write_text(json.dumps({'schema':'stock-ai-market-observation-timing-policy-1',
        'policy_id':'multi_etf_same_session_close_timing_v1','decision_cutoff_jst':'16:00:00',
        'required_session_relation':'same_trading_session','required_observation':'complete_daily_ohlcv_after_close_and_by_decision_cutoff',
        'late_or_next_business_day':'stop_before_signal_state_execution_or_metrics','orders_allowed':False,
        'qualified_for_real_data':False,'registered_at':'2026-12-05T14:15:00+09:00'}))
    source=tmp_path/'source';source.mkdir();html=source/'original.html'
    html.write_text('立会日の翌営業日に掲載します。 「相場表」には個別銘柄ごとの四本値や売買高等を掲載しています。')
    manifest=source/'manifest.json';manifest.write_text(json.dumps({
        'role':'official_jpx_daily_report_publication_schedule_original',
        'source_url':'https://www.jpx.co.jp/markets/statistics-equities/daily/01.html',
        'retrieved_at_utc':'2026-12-05T05:10:50+00:00','original':'original.html',
        'sha256':sha(html),'bytes':html.stat().st_size,'qualified_for_real_data':False}))
    return policy,manifest


def audit(tmp_path):
    policy,manifest=fixture(tmp_path)
    result=audit_jpx_daily_report_timing(source_root=tmp_path,policy_path=policy,policy_sha256=sha(policy),
        manifest_path=manifest,manifest_sha256=sha(manifest),as_of='2026-12-05T14:20:00+09:00',
        output_path='out/audit.json')
    return result,json.loads((tmp_path/result['path']).read_text())


def test_next_business_day_path_is_explicitly_not_timely(tmp_path):
    result,value=audit(tmp_path)
    assert result['status']=='PATH_NOT_TIMELY_FOR_FIXED_DECISION'
    assert not value['same_session_cutoff_met'] and value['decision_cutoff_jst']=='16:00:00'
    bound=bind_observation_timing_path(source_root=tmp_path,path=result['path'],sha256=result['sha256'],
        as_of='2026-12-05T14:20:00+09:00')
    assert bound['metrics'] is None and bound['orders_sent']==0


def test_missing_official_schedule_phrase_fails_without_output(tmp_path):
    policy,manifest=fixture(tmp_path);m=json.loads(manifest.read_text());original=manifest.parent/'original.html'
    original.write_text('missing');m['sha256']=sha(original);m['bytes']=original.stat().st_size;manifest.write_text(json.dumps(m))
    with pytest.raises(ValueError,match='statements missing'):
        audit_jpx_daily_report_timing(source_root=tmp_path,policy_path=policy,policy_sha256=sha(policy),
            manifest_path=manifest,manifest_sha256=sha(manifest),as_of='2026-12-05T14:20:00+09:00',
            output_path='out/audit.json')
    assert not (tmp_path/'out/audit.json').exists()


@pytest.mark.parametrize('key,value',[('same_session_cutoff_met',True),('qualified_for_real_data',True),
    ('orders_sent',1),('authorized_runs',1),('pnl_runs',1),('metrics',{})])
def test_binding_rejects_forged_timely_path(tmp_path,key,value):
    result,record=audit(tmp_path);record[key]=value;p=tmp_path/'forged.json';p.write_text(json.dumps(record))
    with pytest.raises(ValueError,match='not-timely'):
        bind_observation_timing_path(source_root=tmp_path,path=p,sha256=sha(p),
            as_of='2026-12-05T14:20:00+09:00')


def jquants_fixture(tmp_path):
    policy,_=fixture(tmp_path)
    source=tmp_path/'jquants';source.mkdir();html=source/'original.html'
    html.write_text('提供データの更新タイミング /ja/spec/eq-bars-daily 株価四本値 日次 16:30頃')
    manifest=source/'manifest.json';manifest.write_text(json.dumps({
        'role':'official_jquants_data_update_schedule_original',
        'source_url':'https://jpx-jquants.com/ja/spec/data-update',
        'retrieved_at_utc':'2026-12-05T05:17:12+00:00','original':'original.html',
        'sha256':sha(html),'bytes':html.stat().st_size,'qualified_for_real_data':False}))
    return policy,manifest


def jquants_audit(tmp_path):
    policy,manifest=jquants_fixture(tmp_path)
    result=audit_jquants_daily_timing(source_root=tmp_path,policy_path=policy,policy_sha256=sha(policy),
        manifest_path=manifest,manifest_sha256=sha(manifest),as_of='2026-12-05T14:20:00+09:00',
        output_path='out/jquants.json')
    return result,json.loads((tmp_path/result['path']).read_text())


def test_jquants_around_1630_is_explicitly_not_timely(tmp_path):
    result,value=jquants_audit(tmp_path)
    assert value['path_id']=='jquants_daily_ohlcv'
    assert value['documented_publication_relation']=='around_16_30_jst'
    assert value['decision_cutoff_jst']=='16:00:00' and not value['same_session_cutoff_met']
    bound=bind_observation_timing_path(source_root=tmp_path,path=result['path'],sha256=result['sha256'],
        as_of='2026-12-05T14:20:00+09:00')
    assert bound['metrics'] is None and bound['orders_sent']==0


def test_jquants_missing_update_schedule_fails_without_output(tmp_path):
    policy,manifest=jquants_fixture(tmp_path);m=json.loads(manifest.read_text());original=manifest.parent/'original.html'
    original.write_text('提供データの更新タイミング');m['sha256']=sha(original)
    m['bytes']=original.stat().st_size;manifest.write_text(json.dumps(m))
    with pytest.raises(ValueError,match='schedule statements missing'):
        audit_jquants_daily_timing(source_root=tmp_path,policy_path=policy,policy_sha256=sha(policy),
            manifest_path=manifest,manifest_sha256=sha(manifest),as_of='2026-12-05T14:20:00+09:00',
            output_path='out/jquants.json')
    assert not (tmp_path/'out/jquants.json').exists()


@pytest.mark.parametrize('key,value',[('same_session_cutoff_met',True),('qualified_for_real_data',True),
    ('orders_sent',1),('authorized_runs',1),('pnl_runs',1),('metrics',{}),
    ('path_id','jpx_daily_stock_report'),('documented_publication_relation','next_business_day')])
def test_jquants_binding_rejects_forged_timely_path(tmp_path,key,value):
    result,record=jquants_audit(tmp_path);record[key]=value;p=tmp_path/'forged-jquants.json'
    p.write_text(json.dumps(record))
    with pytest.raises(ValueError,match='not-timely'):
        bind_observation_timing_path(source_root=tmp_path,path=p,sha256=sha(p),
            as_of='2026-12-05T14:20:00+09:00')

"""Audit whether an official data path meets the fixed same-session cutoff."""
import hashlib,json
from pathlib import Path

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import verified_bytes


EXPECTED={'schema':'stock-ai-market-observation-timing-policy-1',
    'policy_id':'multi_etf_same_session_close_timing_v1','decision_cutoff_jst':'16:00:00',
    'required_session_relation':'same_trading_session',
    'required_observation':'complete_daily_ohlcv_after_close_and_by_decision_cutoff',
    'late_or_next_business_day':'stop_before_signal_state_execution_or_metrics',
    'orders_allowed':False,'qualified_for_real_data':False}
PHRASES=('立会日の翌営業日に掲載します。','「相場表」には個別銘柄ごとの四本値や売買高等を掲載しています。')
JQUANTS_PHRASES=('提供データの更新タイミング','/ja/spec/eq-bars-daily','株価四本値','日次','16:30頃')


def _sha(raw):return hashlib.sha256(raw).hexdigest()


def audit_jpx_daily_report_timing(*,source_root,policy_path,policy_sha256,
        manifest_path,manifest_sha256,as_of,output_path):
    root=Path(source_root).resolve()
    def inside(value):
        p=Path(value);p=(root/p).resolve() if not p.is_absolute() else p.resolve()
        if not p.is_relative_to(root):raise ValueError('observation timing path outside workspace')
        return p
    out=inside(output_path)
    if out.exists():raise FileExistsError(out)
    raw=verified_bytes(inside(policy_path),policy_sha256);policy=json.loads(raw,object_pairs_hook=_object)
    if (not isinstance(policy,dict) or set(policy)!=set(EXPECTED)|{'registered_at'}
            or timestamp(policy['registered_at'])>timestamp(as_of)
            or any(policy[k]!=v for k,v in EXPECTED.items())):
        raise ValueError('fixed observation timing policy required')
    manifest=json.loads(verified_bytes(inside(manifest_path),manifest_sha256),object_pairs_hook=_object)
    if (manifest.get('role')!='official_jpx_daily_report_publication_schedule_original'
            or manifest.get('source_url')!='https://www.jpx.co.jp/markets/statistics-equities/daily/01.html'
            or timestamp(manifest.get('retrieved_at_utc'))>timestamp(as_of)
            or manifest.get('qualified_for_real_data') is not False):
        raise ValueError('official JPX daily report guide manifest required')
    original=inside(manifest_path).parent/manifest.get('original','')
    html=verified_bytes(original,manifest.get('sha256'))
    if len(html)!=manifest.get('bytes') or any(phrase.encode() not in html for phrase in PHRASES):
        raise ValueError('JPX publication schedule statements missing')
    result={'schema':'stock-ai-market-observation-timing-path-audit-1',
        'status':'PATH_NOT_TIMELY_FOR_FIXED_DECISION','as_of':as_of,'policy_id':policy['policy_id'],
        'path_id':'jpx_daily_stock_report','decision_cutoff_jst':policy['decision_cutoff_jst'],
        'documented_publication_relation':'next_business_day',
        'content_scope':'individual_issue_ohlcv','same_session_cutoff_met':False,
        'reason_codes':['published_next_business_day_after_same_session_decision_cutoff'],
        'source':{'manifest_path':str(inside(manifest_path).relative_to(root)),
            'manifest_sha256':manifest_sha256,'raw_sha256':manifest['sha256'],
            'source_url':manifest['source_url'],'retrieved_at_utc':manifest['retrieved_at_utc']},
        'next_route':'stop_before_signal_state_execution_or_metrics',
        'observation_loads':0,'state_initializations':0,'adapter_calls':0,'orders_sent':0,
        'authorized_runs':0,'pnl_runs':0,'metrics':None,'qualified_for_real_data':False}
    out.parent.mkdir(parents=True,exist_ok=True);_write_new(out,result)
    return {'status':result['status'],'path':str(out.relative_to(root)),'sha256':_sha(out.read_bytes()),
        'authorized_runs':0,'pnl_runs':0,'qualified_for_real_data':False}


def audit_jquants_daily_timing(*,source_root,policy_path,policy_sha256,
        manifest_path,manifest_sha256,as_of,output_path):
    """Record that the documented daily-bar update is later than 16:00 JST."""
    root=Path(source_root).resolve()
    def inside(value):
        p=Path(value);p=(root/p).resolve() if not p.is_absolute() else p.resolve()
        if not p.is_relative_to(root):raise ValueError('observation timing path outside workspace')
        return p
    out=inside(output_path)
    if out.exists():raise FileExistsError(out)
    raw=verified_bytes(inside(policy_path),policy_sha256);policy=json.loads(raw,object_pairs_hook=_object)
    if (not isinstance(policy,dict) or set(policy)!=set(EXPECTED)|{'registered_at'}
            or timestamp(policy['registered_at'])>timestamp(as_of)
            or any(policy[k]!=v for k,v in EXPECTED.items())):
        raise ValueError('fixed observation timing policy required')
    manifest=json.loads(verified_bytes(inside(manifest_path),manifest_sha256),object_pairs_hook=_object)
    if (manifest.get('role')!='official_jquants_data_update_schedule_original'
            or manifest.get('source_url')!='https://jpx-jquants.com/ja/spec/data-update'
            or timestamp(manifest.get('retrieved_at_utc'))>timestamp(as_of)
            or manifest.get('qualified_for_real_data') is not False):
        raise ValueError('official J-Quants update schedule manifest required')
    original=inside(manifest_path).parent/manifest.get('original','')
    html=verified_bytes(original,manifest.get('sha256'))
    if len(html)!=manifest.get('bytes') or any(phrase.encode() not in html for phrase in JQUANTS_PHRASES):
        raise ValueError('J-Quants daily bar update schedule statements missing')
    result={'schema':'stock-ai-market-observation-timing-path-audit-1',
        'status':'PATH_NOT_TIMELY_FOR_FIXED_DECISION','as_of':as_of,'policy_id':policy['policy_id'],
        'path_id':'jquants_daily_ohlcv','decision_cutoff_jst':policy['decision_cutoff_jst'],
        'documented_publication_relation':'around_16_30_jst',
        'content_scope':'individual_issue_daily_ohlcv','same_session_cutoff_met':False,
        'reason_codes':['documented_update_around_16_30_after_16_00_decision_cutoff'],
        'source':{'manifest_path':str(inside(manifest_path).relative_to(root)),
            'manifest_sha256':manifest_sha256,'raw_sha256':manifest['sha256'],
            'source_url':manifest['source_url'],'retrieved_at_utc':manifest['retrieved_at_utc']},
        'next_route':'stop_before_signal_state_execution_or_metrics',
        'observation_loads':0,'state_initializations':0,'adapter_calls':0,'orders_sent':0,
        'authorized_runs':0,'pnl_runs':0,'metrics':None,'qualified_for_real_data':False}
    out.parent.mkdir(parents=True,exist_ok=True);_write_new(out,result)
    return {'status':result['status'],'path':str(out.relative_to(root)),'sha256':_sha(out.read_bytes()),
        'authorized_runs':0,'pnl_runs':0,'qualified_for_real_data':False}


def bind_observation_timing_path(*,source_root,path,sha256,as_of):
    root=Path(source_root).resolve();p=Path(path);p=(root/p).resolve() if not p.is_absolute() else p.resolve()
    if not p.is_relative_to(root):raise ValueError('observation timing audit outside workspace')
    value=json.loads(verified_bytes(p,sha256),object_pairs_hook=_object)
    path_relation=(value.get('path_id'),value.get('documented_publication_relation'))
    if (value.get('schema')!='stock-ai-market-observation-timing-path-audit-1'
            or value.get('status')!='PATH_NOT_TIMELY_FOR_FIXED_DECISION'
            or timestamp(value.get('as_of'))>timestamp(as_of)
            or path_relation not in {('jpx_daily_stock_report','next_business_day'),
                ('jquants_daily_ohlcv','around_16_30_jst')}
            or value.get('same_session_cutoff_met') is not False
            or value.get('metrics') is not None or value.get('qualified_for_real_data') is not False
            or any(value.get(k)!=0 for k in ('observation_loads','state_initializations','adapter_calls',
                'orders_sent','authorized_runs','pnl_runs'))):
        raise ValueError('verified not-timely observation path audit required')
    return value

import hashlib,json
import pytest

from stock_ai.backtest.completion_dependency_audit import audit_remaining_completion_dependencies


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture(tmp_path):
    timing=tmp_path/'timing.json';timing.write_text(json.dumps({
        'schema':'stock-ai-blocked-source-timing-checkpoint-1','status':'SOURCE_TIMING_BLOCKED',
        'as_of':'2026-12-05T14:00:00+09:00','historical_publication_time_certified':False,
        'version_at_each_decision_certified':False,'qualified_for_real_data':False,'metrics':None,
        **{k:0 for k in ('observation_loads','state_initializations','adapter_calls','orders_sent','authorized_runs','pnl_runs')}}))
    preflight=tmp_path/'preflight.json';preflight.write_text(json.dumps({
        'schema':'stock-ai-market-research-preflight-1','status':'ALL_EXCLUDED',
        'as_of':'2026-12-05T14:00:00+09:00','qualified_for_real_data':False,'metrics':None,
        'authorized_runs':0,'pnl_runs':0,'parent_plan':{'decisions':[{'status':'EXCLUDED'} for _ in range(450)]}}))
    observations=[]
    for path_id in ('jpx_daily_stock_report','jquants_daily_ohlcv'):
        path=tmp_path/f'{path_id}.json';path.write_text(json.dumps({
            'schema':'stock-ai-market-observation-timing-path-audit-1',
            'status':'PATH_NOT_TIMELY_FOR_FIXED_DECISION','as_of':'2026-12-05T14:00:00+09:00',
            'path_id':path_id,'same_session_cutoff_met':False,'qualified_for_real_data':False,
            'metrics':None,**{k:0 for k in ('observation_loads','state_initializations','adapter_calls',
                'orders_sent','authorized_runs','pnl_runs')}}))
        observations.append({'path':path,'sha256':sha(path)})
    forward=tmp_path/'forward.json';forward.write_text(json.dumps({
        'schema':'stock-ai-blocked-market-forward-start-registration-1','status':'FORWARD_START_BLOCKED',
        'as_of':'2026-12-05T14:00:00+09:00','qualified_for_real_data':False,'metrics':None,
        **{k:0 for k in ('observation_loads','state_initializations','adapter_calls','orders_sent','authorized_runs','pnl_runs')}}))
    return timing,preflight,observations,forward


def run(tmp_path):
    timing,preflight,observations,forward=fixture(tmp_path)
    return audit_remaining_completion_dependencies(source_root=tmp_path,
        source_timing_path=timing,source_timing_sha256=sha(timing),preflight_path=preflight,
        preflight_sha256=sha(preflight),observation_paths=observations,
        forward_registration_path=forward,forward_registration_sha256=sha(forward),
        as_of='2026-12-05T15:00:00+09:00',output_path='out/audit.json')


def test_records_dependency_closed_blockers_without_run(tmp_path):
    result=run(tmp_path);value=json.loads((tmp_path/result['path']).read_text())
    assert result['status']=='NO_IN_SCOPE_COMPLETION_RELEASE'
    assert [row['item'] for row in value['items']]==['D1.2','D1.3','D1.5','D4.2','D4.3','D4.4','D4.5']
    assert value['completed_main_items']==7 and value['completed_subitems']==34
    assert value['completion_claims_authorized']==value['authorized_runs']==value['pnl_runs']==0


@pytest.mark.parametrize('target,key,value',[('timing','historical_publication_time_certified',True),
    ('preflight','status','QUALIFIED'),('forward','orders_sent',1)])
def test_rejects_forged_release_or_side_effect(tmp_path,target,key,value):
    timing,preflight,observations,forward=fixture(tmp_path)
    path={'timing':timing,'preflight':preflight,'forward':forward}[target]
    record=json.loads(path.read_text());record[key]=value;path.write_text(json.dumps(record))
    with pytest.raises(ValueError):
        audit_remaining_completion_dependencies(source_root=tmp_path,
            source_timing_path=timing,source_timing_sha256=sha(timing),preflight_path=preflight,
            preflight_sha256=sha(preflight),observation_paths=observations,
            forward_registration_path=forward,forward_registration_sha256=sha(forward),
            as_of='2026-12-05T15:00:00+09:00',output_path='out/audit.json')


def test_requires_both_distinct_official_observation_paths(tmp_path):
    timing,preflight,observations,forward=fixture(tmp_path)
    with pytest.raises(ValueError,match='both audited'):
        audit_remaining_completion_dependencies(source_root=tmp_path,
            source_timing_path=timing,source_timing_sha256=sha(timing),preflight_path=preflight,
            preflight_sha256=sha(preflight),observation_paths=observations[:1],
            forward_registration_path=forward,forward_registration_sha256=sha(forward),
            as_of='2026-12-05T15:00:00+09:00',output_path='out/audit.json')

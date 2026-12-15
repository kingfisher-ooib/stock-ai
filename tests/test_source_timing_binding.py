import hashlib,json
import pytest

from stock_ai.backtest.source_timing_binding import (bind_source_timing_checkpoint,
    bind_source_timing_policy,register_blocked_source_timing_checkpoint)


REQUIRED=['readiness','rakuten_index','official_daily_price','official_daily_stock_report']
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture(tmp_path):
    policy=tmp_path/'policy.json';policy.write_text(json.dumps({
        'schema':'stock-ai-market-source-timing-policy-1','policy_id':'multi_etf_historical_publication_version_gate_v1',
        'required_evidence_pins':REQUIRED,'publication_requirement':'independently_verified_historical_publication_time',
        'version_requirement':'independently_verified_version_available_at_each_decision',
        'retrieval_time_is_publication_time':False,'pdf_metadata_is_publication_time':False,
        'unknown_action':'stop_before_observation_state_execution_or_metrics',
        'qualified_for_real_data':False,'registered_at':'2026-12-05T09:05:00+09:00'}))
    preflight=tmp_path/'preflight.json';preflight.write_text(json.dumps({
        'schema':'stock-ai-market-research-preflight-1','status':'ALL_EXCLUDED',
        'as_of':'2026-12-05T08:45:00+09:00','qualified_for_real_data':False,
        'authorized_runs':0,'pnl_runs':0,'parent_plan':{'pins':[
            {'pin_id':pin,'role':'evidence','sha256':str(i)*64} for i,pin in enumerate(REQUIRED,1)]}}))
    return policy,preflight


def register(tmp_path):
    policy,preflight=fixture(tmp_path)
    result=register_blocked_source_timing_checkpoint(source_root=tmp_path,policy_path=policy,
        policy_sha256=sha(policy),preflight_path=preflight,preflight_sha256=sha(preflight),
        as_of='2026-12-05T09:10:00+09:00',output_path='out/checkpoint.json')
    return result,json.loads((tmp_path/result['path']).read_text())


def test_policy_rejects_metadata_as_publication_time(tmp_path):
    policy,_=fixture(tmp_path);value=json.loads(policy.read_text());value['pdf_metadata_is_publication_time']=True
    raw=json.dumps(value).encode()
    with pytest.raises(ValueError,match='fixed plan'):
        bind_source_timing_policy(raw=raw,sha256=hashlib.sha256(raw).hexdigest(),
            as_of='2026-12-05T09:10:00+09:00')


def test_checkpoint_pins_required_sources_and_stays_blocked(tmp_path):
    result,value=register(tmp_path)
    assert result['status']=='SOURCE_TIMING_BLOCKED'
    assert value['required_evidence_pins']==REQUIRED
    assert set(value['evidence_sha256'])==set(REQUIRED)
    assert not value['historical_publication_time_certified']
    bound=bind_source_timing_checkpoint(source_root=tmp_path,path=result['path'],
        sha256=result['sha256'],as_of='2026-12-05T09:10:00+09:00')
    assert bound['metrics'] is None and bound['pnl_runs']==0


def test_missing_required_pin_fails_without_output(tmp_path):
    policy,preflight=fixture(tmp_path);value=json.loads(preflight.read_text())
    value['parent_plan']['pins'].pop();preflight.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='required timing evidence'):
        register_blocked_source_timing_checkpoint(source_root=tmp_path,policy_path=policy,
            policy_sha256=sha(policy),preflight_path=preflight,preflight_sha256=sha(preflight),
            as_of='2026-12-05T09:10:00+09:00',output_path='out/checkpoint.json')
    assert not (tmp_path/'out/checkpoint.json').exists()


@pytest.mark.parametrize('key,value',[('historical_publication_time_certified',True),
    ('version_at_each_decision_certified',True),('qualified_for_real_data',True),
    ('authorized_runs',1),('pnl_runs',1),('orders_sent',1),('metrics',{})])
def test_checkpoint_rejects_forged_release(tmp_path,key,value):
    result,record=register(tmp_path);record[key]=value
    path=tmp_path/'forged.json';path.write_text(json.dumps(record))
    with pytest.raises(ValueError,match='verified blocked'):
        bind_source_timing_checkpoint(source_root=tmp_path,path=path,sha256=sha(path),
            as_of='2026-12-05T09:10:00+09:00')

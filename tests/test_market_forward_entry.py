import hashlib
import json

import pytest

from stock_ai.backtest.market_forward_entry import (
    bind_market_forward_entry_policy, register_blocked_market_forward_start,
    route_registered_market_forward)
from stock_ai.data.official_inventory import CANDIDATES


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture(tmp_path):
    policy = tmp_path / 'policy.json'
    policy.write_text(json.dumps({'schema':'stock-ai-market-forward-entry-policy-1',
        'policy_id':'multi_etf_audited_market_forward_entry_v1',
        'protocol_id':'multi_etf_forward_20261201_v1','candidate_priority':list(CANDIDATES),
        'methods':['cash','hold','A','B','C'],'initial_cash_yen_per_method':100000,
        'required_market_gate':'all_required_evidence_qualified_before_state_initialization',
        'timely_data_requirement':'observed_after_session_close_and_available_before_fixed_decision_cutoff',
        'execution_route':'registered_conditional_local_paper_adapter_only',
        'blocked_route':'stop_before_observation_load_state_initialization_execution_or_metrics',
        'orders_allowed':False,'qualified_for_real_data':False,
        'registered_at':'2026-12-05T08:50:00+09:00'}))
    protocol = tmp_path / 'protocol.json'
    protocol.write_text(json.dumps({'schema':'stock-ai-conditional-forward-protocol-record-1',
        'status':'CONDITIONAL_NOT_STARTED','start_date':None,'market_evidence_approved':False,
        'qualified_for_real_data':False,'authorized_pnl_runs':0,'orders_sent':0,
        'protocol':{'protocol_id':'multi_etf_forward_20261201_v1',
            'candidate_priority':list(CANDIDATES),'methods':['cash','hold','A','B','C'],
            'initial_cash_yen_per_method':100000}}))
    decisions=[{'status':'EXCLUDED'} for _ in range(450)]
    preflight = tmp_path / 'preflight.json'
    preflight.write_text(json.dumps({'schema':'stock-ai-market-research-preflight-1',
        'status':'ALL_EXCLUDED','as_of':'2026-12-05T08:45:00+09:00','metrics':None,
        'qualified_for_real_data':False,'authorized_runs':0,'pnl_runs':0,
        'parent_plan':{'decisions':decisions},'summary':{'inventory':[
            {'symbol': symbol, 'status':'EXCLUDED'} for symbol in CANDIDATES]}}))
    timing=tmp_path/'timing.json';timing.write_text(json.dumps({
        'schema':'stock-ai-blocked-source-timing-checkpoint-1','status':'SOURCE_TIMING_BLOCKED',
        'as_of':'2026-12-05T08:55:00+09:00','historical_publication_time_certified':False,
        'version_at_each_decision_certified':False,'retrieval_time_used_as_publication_time':False,
        'pdf_metadata_used_as_publication_time':False,'observation_loads':0,'state_initializations':0,
        'adapter_calls':0,'orders_sent':0,'authorized_runs':0,'pnl_runs':0,'metrics':None,
        'qualified_for_real_data':False}))
    observation_timing=tmp_path/'observation-timing.json';observation_timing.write_text(json.dumps({
        'schema':'stock-ai-market-observation-timing-path-audit-1',
        'status':'PATH_NOT_TIMELY_FOR_FIXED_DECISION','as_of':'2026-12-05T08:56:00+09:00',
        'path_id':'jpx_daily_stock_report',
        'documented_publication_relation':'next_business_day','same_session_cutoff_met':False,
        'observation_loads':0,'state_initializations':0,'adapter_calls':0,'orders_sent':0,
        'authorized_runs':0,'pnl_runs':0,'metrics':None,'qualified_for_real_data':False}))
    return policy, protocol, preflight, timing, observation_timing


def register(tmp_path):
    policy, protocol, preflight, timing, observation_timing = fixture(tmp_path)
    result = register_blocked_market_forward_start(source_root=tmp_path,
        policy_path=policy,policy_sha256=sha(policy),protocol_record_path=protocol,
        protocol_record_sha256=sha(protocol),preflight_path=preflight,
        preflight_sha256=sha(preflight),source_timing_path=timing,
        source_timing_sha256=sha(timing),observation_timing_path=observation_timing,
        observation_timing_sha256=sha(observation_timing),as_of='2026-12-05T09:00:00+09:00',
        output_path='out/registration.json')
    return result, json.loads((tmp_path/result['path']).read_text())


def test_policy_binding_requires_exact_registered_stop_only_contract(tmp_path):
    policy,_,_,_,_=fixture(tmp_path)
    out=bind_market_forward_entry_policy(raw=policy.read_bytes(),sha256=sha(policy),
        as_of='2026-12-05T09:00:00+09:00')
    assert out['methods']==['cash','hold','A','B','C'] and not out['orders_allowed']
    value=json.loads(policy.read_text());value['orders_allowed']=True
    forged=json.dumps(value).encode()
    with pytest.raises(ValueError,match='fixed plan'):
        bind_market_forward_entry_policy(raw=forged,sha256=hashlib.sha256(forged).hexdigest(),
            as_of='2026-12-05T09:00:00+09:00')


def test_blocked_start_registration_records_all_methods_without_creating_state(tmp_path):
    result,record=register(tmp_path)
    assert result['status']=='FORWARD_START_BLOCKED'
    assert [row['method'] for row in record['method_initialization']]==['cash','hold','A','B','C']
    assert all(not row['state_created'] and row['positions']==[] for row in record['method_initialization'])
    assert record['observation_loads']==record['adapter_calls']==record['orders_sent']==0
    with pytest.raises(FileExistsError):
        register_blocked_market_forward_start(source_root=tmp_path,policy_path='policy.json',
            policy_sha256=sha(tmp_path/'policy.json'),protocol_record_path='protocol.json',
            protocol_record_sha256=sha(tmp_path/'protocol.json'),preflight_path='preflight.json',
            preflight_sha256=sha(tmp_path/'preflight.json'),source_timing_path='timing.json',
            source_timing_sha256=sha(tmp_path/'timing.json'),
            observation_timing_path='observation-timing.json',
            observation_timing_sha256=sha(tmp_path/'observation-timing.json'),
            as_of='2026-12-05T09:00:00+09:00',
            output_path='out/registration.json')


def test_route_never_calls_observation_or_execution_when_gate_is_blocked(tmp_path):
    _,record=register(tmp_path);calls=[]
    out=route_registered_market_forward(registration=record,
        observation_loader=lambda: calls.append('observation'),
        execution_adapter=lambda _: calls.append('execution'))
    assert calls==[] and out['status']=='STOPPED_BEFORE_OBSERVATION_AND_EXECUTION'
    assert out['metrics'] is None and out['orders_sent']==out['pnl_runs']==0
    with pytest.raises(ValueError,match='verified blocked'):
        route_registered_market_forward(registration=None,
            observation_loader=lambda: None,execution_adapter=lambda _: None)


@pytest.mark.parametrize('mutation',[
    ('status','QUALIFIED'),('qualified_for_real_data',True),('authorized_runs',1),
    ('pnl_runs',1),('orders_sent',1),('metrics',{}),('observation_loads',1),
    ('state_initializations',1),('adapter_calls',1)])
def test_route_rejects_forged_release_or_side_effects(tmp_path,mutation):
    _,record=register(tmp_path);record[mutation[0]]=mutation[1]
    with pytest.raises(ValueError,match='verified blocked'):
        route_registered_market_forward(registration=record,
            observation_loader=lambda: None,execution_adapter=lambda _: None)


def test_route_rejects_reason_relabeling(tmp_path):
    _,record=register(tmp_path);record['reason_codes']=['other']
    with pytest.raises(ValueError,match='verified blocked'):
        route_registered_market_forward(registration=record,
            observation_loader=lambda: None,execution_adapter=lambda _: None)


def test_route_rejects_unknown_observation_path(tmp_path):
    _,record=register(tmp_path);record['observation_timing_path_id']='unverified'
    with pytest.raises(ValueError,match='verified blocked'):
        route_registered_market_forward(registration=record,
            observation_loader=lambda: None,execution_adapter=lambda _: None)


def test_registration_rejects_non_excluded_preflight_without_writing(tmp_path):
    policy,protocol,preflight,timing,observation_timing=fixture(tmp_path);value=json.loads(preflight.read_text())
    value['parent_plan']['decisions'][0]['status']='PLANNED';preflight.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='all-excluded'):
        register_blocked_market_forward_start(source_root=tmp_path,policy_path=policy,
            policy_sha256=sha(policy),protocol_record_path=protocol,protocol_record_sha256=sha(protocol),
            preflight_path=preflight,preflight_sha256=sha(preflight),
            source_timing_path=timing,source_timing_sha256=sha(timing),
            observation_timing_path=observation_timing,
            observation_timing_sha256=sha(observation_timing),
            as_of='2026-12-05T09:00:00+09:00',output_path='out/registration.json')
    assert not (tmp_path/'out/registration.json').exists()

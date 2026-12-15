"""Bind unresolved historical publication/version status to market-forward entry."""
import hashlib
import json
from pathlib import Path

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import verified_bytes


EXPECTED = {
    'schema':'stock-ai-market-source-timing-policy-1',
    'policy_id':'multi_etf_historical_publication_version_gate_v1',
    'required_evidence_pins':['readiness','rakuten_index','official_daily_price','official_daily_stock_report'],
    'publication_requirement':'independently_verified_historical_publication_time',
    'version_requirement':'independently_verified_version_available_at_each_decision',
    'retrieval_time_is_publication_time':False,
    'pdf_metadata_is_publication_time':False,
    'unknown_action':'stop_before_observation_state_execution_or_metrics',
    'qualified_for_real_data':False,
}


def _sha(raw):return hashlib.sha256(raw).hexdigest()


def bind_source_timing_policy(*,raw,sha256,as_of):
    if not isinstance(raw,bytes) or _sha(raw)!=sha256:raise ValueError('source timing policy SHA-256 mismatch')
    value=json.loads(raw,object_pairs_hook=_object)
    if not isinstance(value,dict) or set(value)!=set(EXPECTED)|{'registered_at'}:
        raise ValueError('exact source timing policy required')
    if timestamp(value['registered_at'])>timestamp(as_of):raise ValueError('source timing policy after as-of')
    if any(value[key]!=expected for key,expected in EXPECTED.items()):
        raise ValueError('source timing policy differs from fixed plan')
    return dict(status='REGISTERED_SOURCE_TIMING_POLICY_BOUND',policy_id=value['policy_id'],
        required_evidence_pins=value['required_evidence_pins'],sha256=sha256,
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)


def register_blocked_source_timing_checkpoint(*,source_root,policy_path,policy_sha256,
        preflight_path,preflight_sha256,as_of,output_path):
    root=Path(source_root).resolve()
    def inside(value):
        path=Path(value);path=(root/path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(root):raise ValueError('source timing path outside workspace')
        return path
    out=inside(output_path)
    if out.exists():raise FileExistsError(out)
    raw=verified_bytes(inside(policy_path),policy_sha256)
    binding=bind_source_timing_policy(raw=raw,sha256=policy_sha256,as_of=as_of)
    preflight=json.loads(verified_bytes(inside(preflight_path),preflight_sha256),object_pairs_hook=_object)
    pins=preflight.get('parent_plan',{}).get('pins')
    by_id={row.get('pin_id'):row for row in pins or []}
    required=binding['required_evidence_pins']
    if (preflight.get('schema')!='stock-ai-market-research-preflight-1'
            or preflight.get('status')!='ALL_EXCLUDED'
            or timestamp(preflight.get('as_of'))>timestamp(as_of)
            or preflight.get('qualified_for_real_data') is not False
            or preflight.get('authorized_runs')!=0 or preflight.get('pnl_runs')!=0
            or any(pin not in by_id for pin in required)
            or any(by_id[pin].get('role')!='evidence' for pin in required)
            or any(not isinstance(by_id[pin].get('sha256'),str) or len(by_id[pin]['sha256'])!=64 for pin in required)):
        raise ValueError('blocked preflight with required timing evidence pins required')
    result=dict(schema='stock-ai-blocked-source-timing-checkpoint-1',status='SOURCE_TIMING_BLOCKED',
        as_of=as_of,policy_id=binding['policy_id'],required_evidence_pins=required,
        evidence_sha256={pin:by_id[pin]['sha256'] for pin in required},
        historical_publication_time_certified=False,version_at_each_decision_certified=False,
        retrieval_time_used_as_publication_time=False,pdf_metadata_used_as_publication_time=False,
        reason_codes=['historical_publication_time_not_independently_verified',
            'version_available_at_each_decision_not_independently_verified'],
        next_route='stop_before_observation_state_execution_or_metrics',
        observation_loads=0,state_initializations=0,adapter_calls=0,orders_sent=0,
        authorized_runs=0,pnl_runs=0,metrics=None,qualified_for_real_data=False,
        pins={'policy':policy_sha256,'market_preflight':preflight_sha256})
    out.parent.mkdir(parents=True,exist_ok=True);_write_new(out,result)
    return dict(status=result['status'],path=str(out.relative_to(root)),sha256=_sha(out.read_bytes()),
        authorized_runs=0,pnl_runs=0,qualified_for_real_data=False)


def bind_source_timing_checkpoint(*,source_root,path,sha256,as_of):
    root=Path(source_root).resolve();target=Path(path)
    target=(root/target).resolve() if not target.is_absolute() else target.resolve()
    if not target.is_relative_to(root):raise ValueError('source timing checkpoint outside workspace')
    value=json.loads(verified_bytes(target,sha256),object_pairs_hook=_object)
    if (value.get('schema')!='stock-ai-blocked-source-timing-checkpoint-1'
            or value.get('status')!='SOURCE_TIMING_BLOCKED'
            or timestamp(value.get('as_of'))>timestamp(as_of)
            or value.get('historical_publication_time_certified') is not False
            or value.get('version_at_each_decision_certified') is not False
            or value.get('retrieval_time_used_as_publication_time') is not False
            or value.get('pdf_metadata_used_as_publication_time') is not False
            or value.get('metrics') is not None or value.get('qualified_for_real_data') is not False
            or any(value.get(key)!=0 for key in ('observation_loads','state_initializations','adapter_calls',
                'orders_sent','authorized_runs','pnl_runs'))):
        raise ValueError('verified blocked source timing checkpoint required')
    return value

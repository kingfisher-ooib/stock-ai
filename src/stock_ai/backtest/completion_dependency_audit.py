"""Prove which fixed completion items remain blocked without authorizing research runs."""
import hashlib,json
from pathlib import Path

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import verified_bytes


ZERO_KEYS=('observation_loads','state_initializations','adapter_calls','orders_sent',
    'authorized_runs','pnl_runs')


def _sha(raw):return hashlib.sha256(raw).hexdigest()


def audit_remaining_completion_dependencies(*,source_root,source_timing_path,source_timing_sha256,
        preflight_path,preflight_sha256,observation_paths,forward_registration_path,
        forward_registration_sha256,as_of,output_path):
    root=Path(source_root).resolve()
    def inside(value):
        path=Path(value);path=(root/path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(root):raise ValueError('completion dependency path outside workspace')
        return path
    out=inside(output_path)
    if out.exists():raise FileExistsError(out)
    timing=json.loads(verified_bytes(inside(source_timing_path),source_timing_sha256),object_pairs_hook=_object)
    if (timing.get('schema')!='stock-ai-blocked-source-timing-checkpoint-1'
            or timing.get('status')!='SOURCE_TIMING_BLOCKED'
            or timestamp(timing.get('as_of'))>timestamp(as_of)
            or timing.get('historical_publication_time_certified') is not False
            or timing.get('version_at_each_decision_certified') is not False
            or timing.get('qualified_for_real_data') is not False
            or timing.get('metrics') is not None
            or any(timing.get(k)!=0 for k in ZERO_KEYS)):
        raise ValueError('unchanged blocked source timing checkpoint required')
    preflight=json.loads(verified_bytes(inside(preflight_path),preflight_sha256),object_pairs_hook=_object)
    decisions=preflight.get('parent_plan',{}).get('decisions')
    if (preflight.get('schema')!='stock-ai-market-research-preflight-1'
            or preflight.get('status')!='ALL_EXCLUDED'
            or timestamp(preflight.get('as_of'))>timestamp(as_of)
            or preflight.get('qualified_for_real_data') is not False
            or preflight.get('metrics') is not None or preflight.get('authorized_runs')!=0
            or preflight.get('pnl_runs')!=0 or not isinstance(decisions,list)
            or len(decisions)!=450 or any(row.get('status')!='EXCLUDED' for row in decisions)):
        raise ValueError('unchanged all-excluded preflight required')
    observed={}
    for spec in observation_paths:
        value=json.loads(verified_bytes(inside(spec['path']),spec['sha256']),object_pairs_hook=_object)
        path_id=value.get('path_id')
        if (value.get('schema')!='stock-ai-market-observation-timing-path-audit-1'
                or value.get('status')!='PATH_NOT_TIMELY_FOR_FIXED_DECISION'
                or timestamp(value.get('as_of'))>timestamp(as_of)
                or value.get('same_session_cutoff_met') is not False
                or value.get('qualified_for_real_data') is not False or value.get('metrics') is not None
                or any(value.get(k)!=0 for k in ZERO_KEYS)):
            raise ValueError('verified not-timely observation audits required')
        if path_id in observed:raise ValueError('duplicate observation path id')
        observed[path_id]=spec['sha256']
    if set(observed)!={'jpx_daily_stock_report','jquants_daily_ohlcv'}:
        raise ValueError('both audited official daily paths required')
    forward=json.loads(verified_bytes(inside(forward_registration_path),forward_registration_sha256),
        object_pairs_hook=_object)
    if (forward.get('schema')!='stock-ai-blocked-market-forward-start-registration-1'
            or forward.get('status')!='FORWARD_START_BLOCKED'
            or timestamp(forward.get('as_of'))>timestamp(as_of)
            or forward.get('qualified_for_real_data') is not False or forward.get('metrics') is not None
            or any(forward.get(k)!=0 for k in ZERO_KEYS)):
        raise ValueError('unchanged blocked forward registration required')
    items=[
        {'item':'D1.2','status':'BLOCKED','reason':'historical_publication_and_version_not_certified',
            'unblock_class':'external_primary_evidence'},
        {'item':'D1.3','status':'BLOCKED','reason':'full_calendar_halt_price_volume_certification_missing',
            'unblock_class':'external_primary_evidence'},
        {'item':'D1.5','status':'BLOCKED','reason':'positive_market_quality_certification_missing',
            'unblock_class':'depends_on_D1.2_and_D1.3'},
        {'item':'D4.2','status':'BLOCKED','reason':'no_audited_same_session_ohlcv_path_before_16_00_jst',
            'unblock_class':'new_external_path_or_elapsed_forward_observation'},
        {'item':'D4.3','status':'BLOCKED','reason':'real_observation_provenance_and_execution_unverified',
            'unblock_class':'depends_on_D4.2'},
        {'item':'D4.4','status':'BLOCKED','reason':'actual_market_run_not_started_or_observed_for_fixed_period',
            'unblock_class':'depends_on_D1.5_D4.2_and_elapsed_time'},
        {'item':'D4.5','status':'BLOCKED','reason':'real_market_comparison_and_out_of_period_replication_absent',
            'unblock_class':'depends_on_D4.4'}]
    result={'schema':'stock-ai-remaining-completion-dependency-audit-1','status':'NO_IN_SCOPE_COMPLETION_RELEASE',
        'as_of':as_of,'completed_main_items':7,'remaining_main_items':7,'main_progress_percent':50.0,
        'completed_subitems':34,'total_subitems':42,'items':items,
        'audited_official_observation_paths':sorted(observed),
        'pins':{'source_timing':source_timing_sha256,'market_preflight':preflight_sha256,
            'observation_paths':observed,'forward_registration':forward_registration_sha256},
        'user_action_required':False,'completion_claims_authorized':0,
        'observation_loads':0,'state_initializations':0,'adapter_calls':0,'orders_sent':0,
        'authorized_runs':0,'pnl_runs':0,'metrics':None,'qualified_for_real_data':False}
    out.parent.mkdir(parents=True,exist_ok=True);_write_new(out,result)
    return {'status':result['status'],'path':str(out.relative_to(root)),'sha256':_sha(out.read_bytes()),
        'completion_claims_authorized':0,'authorized_runs':0,'pnl_runs':0}

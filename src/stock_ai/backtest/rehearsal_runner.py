"""Mandatory shared-ledger wrapper for a fixed synthetic child experiment."""
import hashlib
import json
from pathlib import Path

from stock_ai.backtest import experiment_v3, experiment_v4
from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption, enforce_cost_scope
from stock_ai.backtest.trial_ledger import _parent, start_rehearsal, finish_rehearsal
from stock_ai.data.jquants_audit import _object


def run_parent_rehearsal(source_root,*,parent_id,case_id,experiment_directory,engine_version=3):
    if type(engine_version) is not int or engine_version not in (3,4):
        raise ValueError('unsupported synthetic engine version')
    """Persist STARTED first, then revalidate pinned inputs/code and run synthetic.

    Ordinary failures get an exclusive FAILED record without exception payloads.
    Process interruptions remain STARTED_UNRESOLVED and are never retried.
    """
    start=start_rehearsal(source_root,parent_id=parent_id,case_id=case_id)
    root=Path(source_root).resolve();stage='binding_preflight';outcome=None;artifact=None;cost_scope=None
    timed_snapshot=None;cost_reconciliation=None
    try:
        parent=_parent(root,parent_id)
        if parent['integrity_sha256']!=start['parent_sha256']:raise ValueError('parent changed')
        slot=next(s for s in parent['body']['matrix']['slots'] if s['case_id']==case_id)
        decision=next(s for s in parent['body']['decisions'] if s['case_id']==case_id)
        pins={p['pin_id']:p for p in parent['body']['pins']}
        selected=[pins[i] for i in decision['pin_ids']]
        for pin in selected:
            path=(root/pin['path']).resolve()
            if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest()!=pin['sha256']:
                raise ValueError('registered pin changed')
        directory=(root/experiment_directory).resolve()
        if not directory.is_relative_to(root):raise ValueError('child outside workspace')
        def pinned(path,role):
            name=str(path.relative_to(root))
            return any(p['path']==name and p['role']==role for p in selected)
        if not pinned(directory/'registration.json','input') or not pinned(directory/'input.json','input'):
            raise ValueError('child registration and input must be parent-pinned')
        if engine_version==3 and (directory/'v4-binding.json').exists():
            raise ValueError('v4 child cannot use ungated v3 execution')
        if pinned(directory/'fill-scenario.json','input') or (directory/'fill-scenario.json').exists():
            if engine_version!=4:raise ValueError('scenario-bound child requires v4')
            stage='scenario_preflight'
            from stock_ai.backtest.scenario_parent_runner import validate_scenario_parent
            validate_scenario_parent(root,parent_id=parent_id,case_id=case_id,
                                     experiment_directory=experiment_directory,
                                     expected_parent_sha256=start['parent_sha256'])
            stage='binding_preflight'
        if pinned(directory/'timed-gate.json','input') or (directory/'timed-gate.json').exists():
            if engine_version!=4:raise ValueError('timed gate requires v4')
            stage='timed_gate_preflight'
            from stock_ai.backtest.timed_parent_guard import validate_timed_parent
            timed_validation=validate_timed_parent(root,parent_id=parent_id,case_id=case_id,
                                  experiment_directory=experiment_directory,
                                  expected_parent_sha256=start['parent_sha256'])
            timed_snapshot=timed_validation['snapshot']
            stage='binding_preflight'
        registration=json.loads((directory/'registration.json').read_bytes(),object_pairs_hook=_object)
        if (registration['schema']!='stock-ai-v3-experiment-synthetic-1'
                or registration['synthetic'] is not True or registration['real_data_enabled'] is not False):
            raise ValueError('only synthetic child allowed')
        child=[c for c in registration['cases'] if c['case_id']==case_id]
        if (len(child)!=1 or child[0]['strategy']!=slot['method']
                or child[0]['priority']!=slot['priority'] or child[0]['config']!=slot['config']
                or registration['period']!=[slot['start'],slot['end']]
                or registration['symbols']!=slot['priority']):
            raise ValueError('child differs from fixed comparison slot')
        code={p['path']:p['sha256'] for p in selected if p['role']=='code'}
        if any(code.get(name)!=digest for name,digest in registration['code_sha256'].items()):
            raise ValueError('child code not fully pinned by parent')
        for source in registration['sources'].values():
            path=(directory/source['path']).resolve()
            if not path.is_relative_to(directory) or not pinned(path,'evidence'):
                raise ValueError('child evidence not parent-pinned')
        if engine_version==4:
            for filename,role in (('v4-binding.json','input'),('gate.json','input')):
                if not pinned(directory/filename,role):raise ValueError('v4 binding and gate must be parent-pinned')
            binding=json.loads((directory/'v4-binding.json').read_bytes(),object_pairs_hook=_object)
            if (binding.get('schema')!='stock-ai-v4-binding-synthetic-1' or binding.get('synthetic') is not True
                    or binding.get('real_data_enabled') is not False
                    or binding.get('child_registration_sha256')!=hashlib.sha256((directory/'registration.json').read_bytes()).hexdigest()
                    or binding.get('gate_sha256')!=hashlib.sha256((directory/'gate.json').read_bytes()).hexdigest()
                    or any(code.get(name)!=digest for name,digest in binding['code_sha256'].items())):
                raise ValueError('v4 binding differs from parent pins')
            policy_path=directory/'distribution-policy.json'
            if 'distribution_policy_sha256' in binding:
                if (not pinned(policy_path,'input')
                        or hashlib.sha256(policy_path.read_bytes()).hexdigest()!=binding['distribution_policy_sha256']):
                    raise ValueError('distribution policy must be parent-pinned')
            elif policy_path.exists():
                raise ValueError('unregistered distribution policy')
        costs={k:slot['config'][k] for k in ('spread_bps','slippage_bps','fee_per_side')}
        cost_audit=audit_execution_cost_assumption(assumption_id='synthetic_'+slot['profile'],
            spread_bps=costs['spread_bps'],slippage_bps=costs['slippage_bps'],fee_yen=costs['fee_per_side'],
            evidence_ids=[p['pin_id'] for p in selected if p['role']=='evidence'],
            fee_status='unconfirmed',execution_evidence_status='unconfirmed')
        cost_scope=enforce_cost_scope(synthetic=registration['synthetic'],cost_config=costs,cost_audit=cost_audit)
        stage='synthetic_execution'
        outcome=(experiment_v4.execute_v4_registered(directory,case_id=case_id) if engine_version==4
                 else experiment_v3.execute_registered(directory,case_id=case_id))
        if outcome.get('qualified_for_real_data') is not False or outcome.get('synthetic') is not True:
            raise ValueError('unsupported outcome')
        status=outcome['status']
        if status not in ('COMPLETED','STOPPED','FAILED'):raise ValueError('unsupported terminal status')
        if timed_snapshot is not None:
            stage='synthetic_cost_audit'
            from stock_ai.backtest.synthetic_cost_reconciliation import audit_synthetic_costs
            cost_reconciliation=audit_synthetic_costs(timed_snapshot,outcome)
            stage='synthetic_execution'
        reason=(outcome['reason'] if engine_version==4 and outcome.get('reason') in
                ('synthetic_gate_blocked','synthetic_distribution_unresolved') else 'synthetic_'+status.lower())
        result_path=directory/'outcomes'/(case_id+'.json')
        if result_path.is_file():
            raw_result=result_path.read_bytes()
            if json.loads(raw_result,object_pairs_hook=_object)!=outcome:
                raise ValueError('child outcome mismatch')
            artifact=dict(path=str(result_path.relative_to(root)),sha256=hashlib.sha256(raw_result).hexdigest())
    except Exception:
        status='FAILED';reason=stage+'_failed';outcome=None;artifact=None;cost_reconciliation=None
    finish_rehearsal(root,parent_id=parent_id,case_id=case_id,status=status,reason_code=reason,artifact=artifact)
    return dict(status=status,reason_code=reason,synthetic_outcome=outcome,cost_scope=cost_scope,cost_reconciliation=cost_reconciliation,
                qualified_for_real_data=False,real_pnl_runs=0)

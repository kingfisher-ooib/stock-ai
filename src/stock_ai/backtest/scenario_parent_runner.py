"""Scenario-bound synthetic parent rehearsal; no market execution authority."""
import hashlib
import json
from pathlib import Path

from stock_ai.backtest.corporate_rehearsal import audit_snapshot_intervals
from stock_ai.backtest.fill_scenario import audit_fill_scenario
from stock_ai.backtest.rehearsal_runner import run_parent_rehearsal
from stock_ai.backtest.trial_ledger import _parent
from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import load_snapshot


def validate_scenario_parent(source_root, *, parent_id, case_id, experiment_directory,
                             expected_parent_sha256=None):
    """Verify pinned synthetic scenario and corporate structure, without running it."""
    root=Path(source_root).resolve()
    child=(root/experiment_directory).resolve()
    if not child.is_relative_to(root):
        raise ValueError('child outside workspace')
    parent=_parent(root,parent_id)
    if expected_parent_sha256 is not None and parent['integrity_sha256']!=expected_parent_sha256:
        raise ValueError('parent changed after trial start')
    decisions=[d for d in parent['body']['decisions'] if d['case_id']==case_id]
    if len(decisions)!=1 or decisions[0]['status']!='PLANNED':
        raise ValueError('planned case required')
    pins={p['pin_id']:p for p in parent['body']['pins']}
    selected=[pins[i] for i in decisions[0]['pin_ids']]
    def require(path, role):
        path=path.resolve()
        if not path.is_relative_to(root):raise ValueError('pin outside workspace')
        relative=path.relative_to(root).as_posix()
        found=[p for p in selected if p['path']==relative and p['role']==role]
        if len(found)!=1 or hashlib.sha256(path.read_bytes()).hexdigest()!=found[0]['sha256']:
            raise ValueError('scenario runner parent pin missing or changed')
        return path.read_bytes()
    raw=require(child/'fill-scenario.json','input')
    snapshot_raw=require(child/'input.json','input')
    code_paths=('src/stock_ai/backtest/fill_scenario.py',
                'src/stock_ai/backtest/scenario_parent_runner.py',
                'src/stock_ai/backtest/rehearsal_runner.py',
                'src/stock_ai/backtest/execution_cost_check.py',
                'src/stock_ai/backtest/corporate_rehearsal.py',
                'src/stock_ai/data/corporate_intervals.py')
    runtime_root=Path(__file__).resolve().parents[3]
    for name in code_paths:
        workspace_bytes=require(root/name,'code')
        if workspace_bytes!=(runtime_root/name).read_bytes():
            raise ValueError('running scenario code differs from parent pin')
    snapshot=json.loads(snapshot_raw,object_pairs_hook=_object)
    sessions=snapshot['sessions'];start=snapshot['evaluation_start_session']
    if not isinstance(sessions,list) or sessions.count(start)!=1 or sessions.index(start)<1:
        raise ValueError('prior decision session required')
    cutoff=sessions[sessions.index(start)-1]+'T07:00:00Z'
    scenario=json.loads(raw,object_pairs_hook=_object)
    audit=audit_fill_scenario(scenario,first_decision_at=cutoff)
    registration=json.loads(require(child/'registration.json','input'),object_pairs_hook=_object)
    if not set(scenario['evidence_ids']).issubset(registration['sources']):
        raise ValueError('scenario evidence not registered in synthetic snapshot')
    blobs={sid:require(child/source['path'],'evidence') for sid,source in registration['sources'].items()}
    synthetic=load_snapshot(snapshot_raw,sha256=registration['snapshot_sha256'],
                            as_of=registration['as_of'],source_blobs=blobs)
    corporate=audit_snapshot_intervals(synthetic,as_of=registration['as_of'],source_blobs=blobs)
    if corporate['findings']:
        raise ValueError('synthetic corporate interval gate blocked')
    return dict(fill_scenario_audit=audit, corporate_interval_audit=corporate,
                parent_sha256=parent['integrity_sha256'])


def run_scenario_parent_rehearsal(source_root, *, parent_id, case_id, experiment_directory):
    """Preflight, then use the shared ledger which rechecks the same guard after STARTED."""
    checked=validate_scenario_parent(source_root,parent_id=parent_id,case_id=case_id,
                                     experiment_directory=experiment_directory)
    root=Path(source_root).resolve()
    result=run_parent_rehearsal(root,parent_id=parent_id,case_id=case_id,
                                experiment_directory=experiment_directory,engine_version=4)
    return dict(fill_scenario_audit=checked['fill_scenario_audit'],
                corporate_interval_audit=checked['corporate_interval_audit'],parent_rehearsal=result,
                qualified_for_real_data=False, real_pnl_runs=0)

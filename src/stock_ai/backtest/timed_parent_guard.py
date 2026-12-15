"""Pin time-bound synthetic gate declarations into an existing parent research."""
import hashlib
import json
from pathlib import Path

from stock_ai.backtest.experiment_v4 import _gate
from stock_ai.backtest.scenario_parent_runner import validate_scenario_parent
from stock_ai.backtest.timed_gate_rehearsal import audit_timed_synthetic_gate
from stock_ai.backtest.trial_ledger import _parent
from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import load_snapshot


def validate_timed_parent(source_root, *, parent_id, case_id, experiment_directory, expected_parent_sha256=None):
    """Reject divergence between pinned v4 gate and time-bound synthetic inputs."""
    root=Path(source_root).resolve();child=(root/experiment_directory).resolve()
    if not child.is_relative_to(root):raise ValueError('child outside workspace')
    scenario=validate_scenario_parent(root,parent_id=parent_id,case_id=case_id,
        experiment_directory=experiment_directory,expected_parent_sha256=expected_parent_sha256)
    parent=_parent(root,parent_id)
    if parent['integrity_sha256']!=scenario['parent_sha256']:raise ValueError('parent changed during preflight')
    decision=next(d for d in parent['body']['decisions'] if d['case_id']==case_id)
    pins={p['pin_id']:p for p in parent['body']['pins']};selected=[pins[i] for i in decision['pin_ids']]
    def require(path,role):
        path=path.resolve()
        if not path.is_relative_to(root):raise ValueError('pin outside workspace')
        found=[p for p in selected if p['path']==path.relative_to(root).as_posix() and p['role']==role]
        if len(found)!=1:raise ValueError('timed gate pin missing')
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=found[0]['sha256']:raise ValueError('timed gate pin changed')
        return raw
    runtime=Path(__file__).resolve().parents[3]
    for name in ('src/stock_ai/backtest/timed_parent_guard.py','src/stock_ai/backtest/timed_gate_rehearsal.py',
                 'src/stock_ai/backtest/synthetic_cost_reconciliation.py'):
        if require(root/name,'code')!=(runtime/name).read_bytes():raise ValueError('timed gate runtime mismatch')
    timed=json.loads(require(child/'timed-gate.json','input'),object_pairs_hook=_object)
    if not isinstance(timed,dict) or set(timed)!={'schema_version','synthetic','actions','bands'} or timed['schema_version']!='stock-ai-timed-gate-synthetic-1' or timed['synthetic'] is not True:
        raise ValueError('timed synthetic gate required')
    registration=json.loads(require(child/'registration.json','input'),object_pairs_hook=_object)
    raw=require(child/'input.json','input')
    blobs={sid:require(child/s['path'],'evidence') for sid,s in registration['sources'].items()}
    snap=load_snapshot(raw,sha256=registration['snapshot_sha256'],as_of=registration['as_of'],source_blobs=blobs)
    checked=audit_timed_synthetic_gate(snap,as_of=registration['as_of'],source_blobs=blobs,
                                      actions=timed['actions'],bands=timed['bands'])
    _,bands,actions=_gate(require(child/'gate.json','input'),snap.symbols,snap.sessions)
    if checked['daily_bands']!=bands or checked['action_states']!=actions:
        raise ValueError('timed declarations differ from pinned v4 gate')
    return dict(status='SYNTHETIC_TIMED_GATE_VERIFIED',scenario=scenario,snapshot=snap,
                qualified_for_real_data=False,authorized_real_runs=0)

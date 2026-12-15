"""Workspace-wide synthetic rehearsal accounting. Never runs or releases a market trial."""
from contextlib import contextmanager
from datetime import datetime,timezone
import fcntl
import json
from pathlib import Path
import re

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.backtest.parent_registration import _digest
from stock_ai.data.jquants_audit import _object


def _id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',value):
        raise ValueError('invalid identifier')
    return value


def _read(path):
    if path.is_symlink():raise ValueError('symlink ledger records unsupported')
    value=json.loads(path.read_bytes(),object_pairs_hook=_object)
    anchor=value.pop('integrity_sha256')
    if _digest(value)!=anchor:raise ValueError('ledger integrity mismatch')
    value['integrity_sha256']=anchor
    return value


def _save(path,value):
    value=dict(value);value['integrity_sha256']=_digest(value)
    _write_new(path,value)
    return value


@contextmanager
def _store(source_root):
    root=Path(source_root).resolve()
    store=(root/'data/parent-research-rehearsals').resolve()
    if not store.is_relative_to(root):raise ValueError('ledger outside source root')
    store.mkdir(parents=True,exist_ok=True)
    for name in ('starts','outcomes'):
        path=(store/name).resolve()
        if not path.is_relative_to(store):raise ValueError('ledger child outside store')
        path.mkdir(exist_ok=True)
    if (store/'.lock').is_symlink():raise ValueError('symlink ledger lock unsupported')
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        yield root,store


def _parent(root,parent_id):
    path=(root/'data/parent-research-registry'/(_id(parent_id)+'.json')).resolve()
    if not path.is_relative_to(root):raise ValueError('parent outside source root')
    parent=_read(path)
    if (parent['schema_version']!='stock-ai-parent-research-registration-1'
            or parent['parent_id']!=parent_id or parent['authorized_runs']!=0
            or parent['qualified_for_real_data'] is not False):
        raise ValueError('only blocked parent registrations supported')
    return parent


def start_rehearsal(source_root,*,parent_id,case_id):
    """Consume one of 450 fixed slots before any synthetic rehearsal work.

    Starts survive crashes. No callback, simulator, model or execution permission
    is invoked. Distinct parents share the same case IDs and cannot retry a slot.
    """
    _id(case_id)
    with _store(source_root) as (root,store):
        parent=_parent(root,parent_id)
        slots={s['case_id']:s for s in parent['body']['matrix']['slots']}
        decisions={d['case_id']:d for d in parent['body']['decisions']}
        if case_id not in slots or decisions[case_id]['status']!='PLANNED':
            raise ValueError('case unknown or excluded')
        starts=[]
        for path in (store/'starts').glob('*.json'):
            record=_read(path)
            if (record.get('case_id')!=path.stem or record.get('status')!='STARTED'
                    or record.get('synthetic_rehearsal_only') is not True
                    or type(record.get('sequence')) is not int):
                raise ValueError('invalid existing start record')
            starts.append(record)
        if sorted(s['sequence'] for s in starts)!=list(range(1,len(starts)+1)):
            raise ValueError('noncontiguous ledger before start')
        if len(starts)>=450:raise ValueError('global 450-slot rehearsal budget exhausted')
        if any(s['case_id']==case_id for s in starts):raise ValueError('slot already consumed across parents')
        record=dict(schema_version='stock-ai-rehearsal-start-1',case_id=case_id,parent_id=parent_id,
                    parent_sha256=parent['integrity_sha256'],sequence=len(starts)+1,status='STARTED',
                    started_at=datetime.now(timezone.utc).isoformat(),synthetic_rehearsal_only=True,
                    authorized_real_runs=0)
        return _save(store/'starts'/(case_id+'.json'),record)


def finish_rehearsal(source_root,*,parent_id,case_id,status,reason_code,artifact=None):
    """Append one terminal diagnostic, never remove or refund a start."""
    _id(parent_id);_id(case_id);_id(reason_code)
    if status not in ('COMPLETED','STOPPED','FAILED'):
        raise ValueError('terminal status required')
    with _store(source_root) as (root,store):
        start=_read(store/'starts'/(case_id+'.json'))
        if start['parent_id']!=parent_id:raise ValueError('start belongs to another parent')
        parent=_parent(root,parent_id)
        if parent['integrity_sha256']!=start['parent_sha256']:
            raise ValueError('registered parent changed after start')
        if artifact is not None:
            if (not isinstance(artifact,dict) or set(artifact)!={'path','sha256'}
                    or not re.fullmatch(r'[0-9a-f]{64}',artifact['sha256'])):
                raise ValueError('invalid artifact binding')
            artifact_path=(root/artifact['path']).resolve()
            if not artifact_path.is_relative_to(root) or artifact_path.is_symlink():
                raise ValueError('artifact outside workspace')
            import hashlib
            if hashlib.sha256(artifact_path.read_bytes()).hexdigest()!=artifact['sha256']:
                raise ValueError('artifact changed')
        return _save(store/'outcomes'/(case_id+'.json'),
                     dict(artifact=artifact,schema_version='stock-ai-rehearsal-outcome-1',case_id=case_id,parent_id=parent_id,
                          start_sha256=start['integrity_sha256'],status=status,reason_code=reason_code,
                          finished_at=datetime.now(timezone.utc).isoformat(),synthetic_rehearsal_only=True,
                          qualified_for_real_data=False,pnl_runs=0))


def rehearsal_inventory(source_root):
    with _store(source_root) as (_,store):
        starts={p.stem:_read(p) for p in (store/'starts').glob('*.json')}
        outcomes={p.stem:_read(p) for p in (store/'outcomes').glob('*.json')}
        if not set(outcomes)<=set(starts):raise ValueError('outcome without start')
        rows=[]
        for name,start in sorted(starts.items(),key=lambda x:x[1]['sequence']):
            outcome=outcomes.get(name)
            if (start['case_id']!=name or (outcome is not None and
                (outcome['case_id']!=name or outcome['start_sha256']!=start['integrity_sha256']
                 or outcome['parent_id']!=start['parent_id']))):
                raise ValueError('start/outcome identity mismatch')
            rows.append(dict(case_id=name,parent_id=start['parent_id'],sequence=start['sequence'],
                             status=outcome['status'] if outcome else 'STARTED_UNRESOLVED'))
        if [r['sequence'] for r in rows]!=list(range(1,len(rows)+1)) or len(rows)>450:
            raise ValueError('noncontiguous or oversized ledger')
        return dict(scope='synthetic_rehearsal_only',consumed=len(rows),remaining=450-len(rows),
                    rows=rows,authorized_real_runs=0,pnl_runs=0)

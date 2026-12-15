"""Replay-verified, isolated synthetic rights checkpoints; never live trading."""
import hashlib
import json
import re
import fcntl
from pathlib import Path

from stock_ai.backtest.entitlement_v3 import _snapshot_hash
from stock_ai.backtest.experiment_v3 import _jsonable, _write_new
from stock_ai.backtest.forward_portfolio_synthetic import (replay_synthetic_forward_rights,
                                                           replay_first_rights_and_orders_preview)
from stock_ai.backtest.forward_journal_synthetic import _load_plan, _verified_records
from stock_ai.data.jquants_audit import _object


def _destination(root, run_id):
    if not isinstance(run_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',run_id):
        raise ValueError('invalid synthetic rights run id')
    root=Path(root).resolve()
    destination=(root/'data/synthetic-rights-checkpoints'/run_id).resolve()
    if not destination.is_relative_to(root):raise ValueError('checkpoint outside workspace')
    return destination


def _runtime_hashes():
    package=Path(__file__).resolve().parents[1]
    names=('backtest/forward_rights_checkpoint_synthetic.py','backtest/forward_portfolio_synthetic.py',
           'backtest/forward_open_synthetic.py',
           'backtest/forward_snapshot_synthetic.py','backtest/entitlement_v3.py','backtest/cash_v3.py',
           'backtest/positions_v3.py','backtest/experiment_v3.py','backtest/experiment_v4.py','backtest/forward_journal_synthetic.py',
           'backtest/paper_forward.py','data/jquants_audit.py','data/swing_v3_schema.py')
    return {name:hashlib.sha256((package/name).read_bytes()).hexdigest() for name in names}


def _recompute(snapshots,initial_state,expected_before_sha256,source_blobs,*,distribution_policy_raw=None,
               distribution_policy_sha256=None,gate_raw=None,gate_source_id=None):
    if (gate_raw is None)!=(gate_source_id is None):raise ValueError('gate bytes and source required')
    replay=replay_first_rights_and_orders_preview if gate_raw is not None else replay_synthetic_forward_rights
    gate_args={'gate_raw':gate_raw,'gate_source_id':gate_source_id} if gate_raw is not None else {}
    result=replay(snapshots,initial_state,
        expected_before_sha256=expected_before_sha256,source_blobs=source_blobs,
        distribution_policy_raw=distribution_policy_raw,distribution_policy_sha256=distribution_policy_sha256,**gate_args)
    return dict(schema='stock-ai-synthetic-rights-checkpoint-1',
        snapshot_sha256=[_snapshot_hash(s) for s in snapshots],
        initial_state_sha256=hashlib.sha256(json.dumps(_jsonable(initial_state),sort_keys=True,
            separators=(',',':'),allow_nan=False).encode()).hexdigest(),
        runtime_sha256=_runtime_hashes(),result=_jsonable(result),
        qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def save_synthetic_rights_checkpoint(root,*,run_id,snapshots,initial_state,expected_before_sha256,source_blobs):
    """Persist one recomputed state per final session without replacing files."""
    destination=_destination(root,run_id)
    body=_recompute(snapshots,initial_state,expected_before_sha256,source_blobs)
    destination.mkdir(parents=True,exist_ok=True)
    path=destination/(snapshots[-1].sessions[-1]+'.json')
    _write_new(path,body)
    return dict(path=str(path.relative_to(Path(root).resolve())),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def load_synthetic_rights_checkpoint(root,*,run_id,session,checkpoint_sha256,snapshots,initial_state,
                                     expected_before_sha256,source_blobs):
    """Verify external digest and recompute history rather than trusting state."""
    destination=_destination(root,run_id)
    if not isinstance(session,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',session):
        raise ValueError('canonical checkpoint session required')
    path=destination/(session+'.json')
    if path.is_symlink():raise ValueError('checkpoint symlink rejected')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=checkpoint_sha256:raise ValueError('checkpoint SHA mismatch')
    saved=json.loads(raw,object_pairs_hook=_object)
    if not snapshots or snapshots[-1].sessions[-1]!=session:raise ValueError('checkpoint session mismatch')
    actual=_recompute(snapshots,initial_state,expected_before_sha256,source_blobs)
    if saved!=actual:raise ValueError('checkpoint does not match replayed inputs or runtime')
    return dict(status='SYNTHETIC_RIGHTS_CHECKPOINT_REPLAYED',result=actual['result'],
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def _journal_binding(root,run_id,plan_sha256,expected_tail,snapshots):
    plan=_load_plan(root,run_id,plan_sha256)
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    if not store.is_relative_to(root) or not store.is_dir():raise ValueError('synthetic journal missing')
    rows=_verified_records(store,run_id=run_id,plan_sha256=plan_sha256,
                           sessions=plan['sessions'],expected_tail=expected_tail)
    if (len(rows)!=len(snapshots)-1 or not rows
            or any(row['status']!='OBSERVED_SYNTHETIC' or row.get('snapshot_sha256')!=_snapshot_hash(snap)
                   or row['session']!=snap.sessions[-1] for row,snap in zip(rows,snapshots[1:]))
            or any(list(snap.symbols)!=plan['symbols'] for snap in snapshots)):
        raise ValueError('journal does not match consecutive synthetic snapshots')
    return dict(run_id=run_id,plan_sha256=plan_sha256,journal_tail=expected_tail,
                initial_state_independently_verified=False,journal_proves_state_transition=False)


def _gate_args(plan,gate_raw):
    digest=plan.get('first_rights_gate_sha256')
    if (digest is None)!=(gate_raw is None):raise ValueError('registered first-rights gate required')
    if digest is None:return {}
    if not isinstance(gate_raw,bytes) or hashlib.sha256(gate_raw).hexdigest()!=digest:
        raise ValueError('registered first-rights gate mismatch')
    return dict(gate_raw=gate_raw,gate_source_id=plan['first_rights_gate_source_id'])


def save_journal_bound_rights_checkpoint(root,*,run_id,plan_sha256,expected_tail,snapshots,
                                         initial_state,expected_before_sha256,source_blobs,distribution_policy_raw=None,
                                         gate_raw=None):
    """Bind a separate no-order replay to verified synthetic observation records."""
    root=Path(root).resolve();destination=_destination(root,run_id)
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    if not store.is_relative_to(root) or not store.is_dir():raise ValueError('synthetic journal missing')
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        binding=_journal_binding(root,run_id,plan_sha256,expected_tail,snapshots)
        plan=_load_plan(root,run_id,plan_sha256);policy_sha=plan.get('distribution_policy_sha256')
        if (policy_sha is None)!=(distribution_policy_raw is None):
            raise ValueError('registered distribution policy required')
        body=_recompute(snapshots,initial_state,expected_before_sha256,source_blobs,
                        distribution_policy_raw=distribution_policy_raw,distribution_policy_sha256=policy_sha,
                        **_gate_args(plan,gate_raw))
        body['schema']='stock-ai-synthetic-journal-bound-rights-checkpoint-1';body['journal_binding']=binding
        destination.mkdir(parents=True,exist_ok=True)
        path=destination/(snapshots[-1].sessions[-1]+'-journal.json')
        _write_new(path,body)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
    return dict(path=str(path.relative_to(root)),sha256=digest,qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def load_journal_bound_rights_checkpoint(root,*,run_id,plan_sha256,expected_tail,checkpoint_sha256,
                                         snapshots,initial_state,expected_before_sha256,source_blobs,
                                         distribution_policy_raw=None,gate_raw=None):
    """Recheck the journal, immutable receipt and entire isolated replay."""
    root=Path(root).resolve();destination=_destination(root,run_id)
    if not snapshots:raise ValueError('synthetic snapshots required')
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    if not store.is_relative_to(root) or not store.is_dir():raise ValueError('synthetic journal missing')
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        binding=_journal_binding(root,run_id,plan_sha256,expected_tail,snapshots)
        path=destination/(snapshots[-1].sessions[-1]+'-journal.json')
        if path.is_symlink():raise ValueError('checkpoint symlink rejected')
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=checkpoint_sha256:raise ValueError('checkpoint SHA mismatch')
        saved=json.loads(raw,object_pairs_hook=_object)
        plan=_load_plan(root,run_id,plan_sha256);policy_sha=plan.get('distribution_policy_sha256')
        if (policy_sha is None)!=(distribution_policy_raw is None):
            raise ValueError('registered distribution policy required')
        actual=_recompute(snapshots,initial_state,expected_before_sha256,source_blobs,
                          distribution_policy_raw=distribution_policy_raw,distribution_policy_sha256=policy_sha,
                          **_gate_args(plan,gate_raw))
        actual['schema']='stock-ai-synthetic-journal-bound-rights-checkpoint-1';actual['journal_binding']=binding
        if saved!=actual:raise ValueError('checkpoint does not match journal or replay')
    return dict(status='JOURNAL_BOUND_SYNTHETIC_RIGHTS_REPLAYED',result=actual['result'],
                journal_binding=binding,qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def recover_synthetic_rights_journal(root,*,run_id,plan_sha256,expected_tail,snapshots,
                                     initial_state,expected_before_sha256,source_blobs,distribution_policy_raw=None,
                                     gate_raw=None):
    """Recompute an embedded no-order rights state after an interrupted save."""
    from stock_ai.backtest.forward_journal_synthetic import _synthetic_runtime_hashes
    root=Path(root).resolve();store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    if not store.is_relative_to(root) or not store.is_dir():raise ValueError('synthetic journal missing')
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        binding=_journal_binding(root,run_id,plan_sha256,expected_tail,snapshots)
        plan=_load_plan(root,run_id,plan_sha256)
        rows=_verified_records(store,run_id=run_id,plan_sha256=plan_sha256,
                               sessions=plan['sessions'],expected_tail=expected_tail)
        policy_sha=plan.get('distribution_policy_sha256')
        if (policy_sha is None)!=(distribution_policy_raw is None):
            raise ValueError('registered distribution policy required')
        actual=_recompute(snapshots,initial_state,expected_before_sha256,source_blobs,
                          distribution_policy_raw=distribution_policy_raw,distribution_policy_sha256=policy_sha,
                          **_gate_args(plan,gate_raw))
        if (any(row.get('rights_mode') is not True for row in rows)
                or rows[0].get('rights_initial_sha256')!=actual['initial_state_sha256']
                or rows[0].get('rights_before_sha256')!=expected_before_sha256
                or rows[0].get('rights_runtime_sha256')!=_synthetic_runtime_hashes()
                or rows[-1].get('rights_state')!=actual['result']):
            raise ValueError('rights journal does not match recomputed state or runtime')
    return dict(status='SYNTHETIC_RIGHTS_JOURNAL_RECOVERED',result=actual['result'],journal_binding=binding,
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def _open_preview_body(root,**kwargs):
    """Recompute a journal-bound synthetic opening; never trust saved state."""
    from stock_ai.backtest.forward_journal_synthetic import _synthetic_runtime_hashes
    from stock_ai.backtest.forward_open_synthetic import preview_recovered_rights_open
    before=_synthetic_runtime_hashes()
    result=preview_recovered_rights_open(root,**kwargs)
    if _synthetic_runtime_hashes()!=before:raise ValueError('synthetic runtime changed during preview')
    def digest(value):
        return hashlib.sha256(value).hexdigest() if value is not None else None
    return dict(schema='stock-ai-synthetic-recovered-open-preview-1',run_id=kwargs['run_id'],
        plan_sha256=kwargs['plan_sha256'],journal_tail=kwargs['expected_tail'],
        snapshot_sha256=[_snapshot_hash(s) for s in kwargs['snapshots']],
        next_snapshot_sha256=_snapshot_hash(kwargs['current']),
        calendar_sha256=digest(kwargs['calendar_raw']),gate_sha256=digest(kwargs['gate_raw']),
        initial_gate_sha256=digest(kwargs.get('initial_gate_raw')),
        distribution_policy_sha256=digest(kwargs.get('distribution_policy_raw')),
        gate_source_id=kwargs['gate_source_id'],runtime_sha256=before,result=_jsonable(result),
        qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def save_recovered_open_preview(root,**kwargs):
    """Save one immutable preview anchored to an independently held journal tail."""
    root=Path(root).resolve();destination=_destination(root,kwargs['run_id'])
    body=_open_preview_body(root,**kwargs)
    store=(root/'data/synthetic-forward-journal'/kwargs['run_id']).resolve()
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        _journal_binding(root,kwargs['run_id'],kwargs['plan_sha256'],kwargs['expected_tail'],kwargs['snapshots'])
        destination.mkdir(parents=True,exist_ok=True)
        path=destination/(kwargs['current'].sessions[-1]+'-open-preview.json')
        _write_new(path,body)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
    return dict(path=str(path.relative_to(root)),sha256=digest,qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def load_recovered_open_preview(root,*,checkpoint_sha256,**kwargs):
    """Verify the saved digest and recompute from the pinned journal and sources."""
    root=Path(root).resolve();destination=_destination(root,kwargs['run_id'])
    path=destination/(kwargs['current'].sessions[-1]+'-open-preview.json')
    if path.is_symlink():raise ValueError('checkpoint symlink rejected')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=checkpoint_sha256:raise ValueError('checkpoint SHA mismatch')
    saved=json.loads(raw,object_pairs_hook=_object)
    actual=_open_preview_body(root,**kwargs)
    if saved!=actual:raise ValueError('opening preview differs from recomputed state')
    store=(root/'data/synthetic-forward-journal'/kwargs['run_id']).resolve()
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        _journal_binding(root,kwargs['run_id'],kwargs['plan_sha256'],kwargs['expected_tail'],kwargs['snapshots'])
    return dict(status='SYNTHETIC_OPEN_PREVIEW_RECOVERED',result=actual['result'],
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)

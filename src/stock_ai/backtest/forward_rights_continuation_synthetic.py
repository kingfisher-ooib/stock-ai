"""Append-only synthetic continuation of a recovered rights journal.

This is a separate branch journal, not a market-data path or order router.
Every recovery recomputes from the independently pinned parent journal.
"""
import fcntl
import hashlib
import json
from dataclasses import replace
from pathlib import Path

from stock_ai.backtest.cash_v3 import (outstanding_receivable,receive_distributions,
                                        receive_scheduled_synthetic_distributions)
from stock_ai.backtest.entitlement_v3 import EntitlementBook,_snapshot_hash,record_decision
from stock_ai.backtest.experiment_v3 import _jsonable,_write_new
from stock_ai.backtest.forward_checkpoint_synthetic import _decode
from stock_ai.backtest.forward_decision_synthetic import _prepare_from_verified_state
from stock_ai.backtest.forward_journal_synthetic import _load_plan,_synthetic_runtime_hashes,_verified_records
from stock_ai.backtest.forward_open_synthetic import replay_synthetic_open
from stock_ai.backtest.forward_rights_checkpoint_synthetic import (_destination,_journal_binding,
                                                                    recover_synthetic_rights_journal)
from stock_ai.backtest.paper_forward import hash_record
from stock_ai.backtest.positions_v3 import Portfolio,mark_close
from stock_ai.data.jquants_audit import _object


def _digest(raw):
    if not isinstance(raw,bytes):raise ValueError('synthetic input bytes required')
    return hashlib.sha256(raw).hexdigest()


def _verify_cash_only_origin(root,*,plan,snapshot,source_blobs,initial_state,calendar_raw,gate_raw):
    """Verify an origin from a separately registered cash-only strategy run."""
    from stock_ai.backtest.forward_decision_synthetic import prepare_checkpointed_synthetic_decision
    anchor=plan['initial_anchor'];source_plan=_load_plan(root,anchor['run_id'],anchor['plan_sha256'])
    for field in ('strategy','symbols','config_sha256','plan_sha256','cost_assumption'):
        if source_plan[field]!=plan[field]:raise ValueError('initial anchor strategy mismatch')
    if (source_plan['sessions'][0]!=snapshot.sessions[-1] or len(source_plan['sessions'])<2
            or source_plan['sessions'][1]!=plan['sessions'][0]):
        raise ValueError('initial anchor session mismatch')
    if (_digest(calendar_raw)!=anchor['calendar_sha256'] or _digest(gate_raw)!=plan['first_rights_gate_sha256']):
        raise ValueError('initial anchor input mismatch')
    store=(root/'data/synthetic-forward-journal'/anchor['run_id']).resolve()
    if not store.is_relative_to(root) or not store.is_dir():raise ValueError('initial anchor journal missing')
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        rows=_verified_records(store,run_id=anchor['run_id'],plan_sha256=anchor['plan_sha256'],
                               sessions=source_plan['sessions'],expected_tail=anchor['journal_tail'])
        if (len(rows)!=1 or rows[0].get('status')!='OBSERVED_SYNTHETIC'
                or rows[0].get('replay_mode') is not True or rows[0].get('checkpoint_mode') is not True
                or rows[0].get('replay_runtime_sha256')!=_synthetic_runtime_hashes()
                or rows[0].get('snapshot_sha256')!=_snapshot_hash(snapshot)):
            raise ValueError('cash-only strategy origin required')
    decision=prepare_checkpointed_synthetic_decision(root,run_id=anchor['run_id'],
        plan_sha256=anchor['plan_sha256'],expected_tail=anchor['journal_tail'],
        checkpoint_sha256=anchor['checkpoint_sha256'],snapshot=snapshot,source_blobs=source_blobs,
        calendar_raw=calendar_raw,calendar_sha256=anchor['calendar_sha256'],gate_raw=gate_raw,
        gate_source_id=plan['first_rights_gate_source_id'])
    if decision['target_session']!=plan['sessions'][0] or _jsonable(decision['portfolio'])!=_jsonable(initial_state):
        raise ValueError('initial holdings or orders differ from fixed strategy')
    return True


def _replay(root,*,run_id,plan_sha256,parent_tail,snapshots,initial_state,expected_before_sha256,
            source_blobs,steps,initial_gate_raw=None,distribution_policy_raw=None,initial_calendar_raw=None,
            _allow_empty=False):
    if not isinstance(steps,list) or (not steps and not _allow_empty):raise ValueError('continuation steps required')
    plan=_load_plan(root,run_id,plan_sha256)
    registry_path=(root/'data/synthetic-forward-registry'/(run_id+'.json')).resolve()
    registry_raw=registry_path.read_bytes()
    if _digest(registry_raw)!=plan_sha256:raise ValueError('plan hash mismatch')
    registered_at=json.loads(registry_raw,object_pairs_hook=_object)['registered_at']
    from stock_ai.backtest.comparison_matrix import CONFIG_SHA256,build_comparison_matrix
    from stock_ai.backtest.forward_plan_synthetic import PLAN_V2_SHA256
    for field,relative,expected in (('config_sha256','config/swing.yaml',CONFIG_SHA256),
                                    ('plan_sha256','docs/multi-etf/plan-v2.md',PLAN_V2_SHA256)):
        path=(root/relative).resolve()
        if not path.is_relative_to(root) or plan[field]!=expected or _digest(path.read_bytes())!=expected:
            raise ValueError('fixed synthetic strategy source changed')
    build_comparison_matrix((root/'config/swing.yaml').read_bytes())
    independently_verified=False
    if 'initial_anchor' in plan:
        independently_verified=_verify_cash_only_origin(root,plan=plan,snapshot=snapshots[0],
            source_blobs=source_blobs[0],initial_state=initial_state,calendar_raw=initial_calendar_raw,
            gate_raw=initial_gate_raw)
    elif initial_calendar_raw is not None:
        raise ValueError('unregistered initial anchor')
    parent=recover_synthetic_rights_journal(root,run_id=run_id,plan_sha256=plan_sha256,expected_tail=parent_tail,
        snapshots=snapshots,initial_state=initial_state,expected_before_sha256=expected_before_sha256,
        source_blobs=source_blobs,gate_raw=initial_gate_raw,distribution_policy_raw=distribution_policy_raw)
    state=_decode(parent['result']['portfolio'],Portfolio)
    rights=_decode(parent['result']['rights'],EntitlementBook)
    previous=snapshots[-1];previous_blobs=source_blobs[-1]
    policy_sha=plan.get('distribution_policy_sha256');assumption=None
    if policy_sha is not None:
        from stock_ai.backtest.experiment_v4 import _distribution_policy
        assumption=_distribution_policy(distribution_policy_raw,policy_sha)['assumption_id']
    frames=[]
    fields={'current','source_blobs','calendar_raw','calendar_sha256','gate_raw','gate_source_id'}
    for step in steps:
        if not isinstance(step,dict) or set(step)!=fields:raise ValueError('exact continuation step required')
        current=step['current'];day=current.sessions[-1]
        prepared=_prepare_from_verified_state(plan,previous,previous_blobs,state,calendar_raw=step['calendar_raw'],
            calendar_sha256=step['calendar_sha256'],gate_raw=step['gate_raw'],gate_source_id=step['gate_source_id'],
            rights=rights)
        opened=replay_synthetic_open(previous,current,prepared['portfolio'],
            expected_previous_sha256=_snapshot_hash(previous),previous_source_blobs=previous_blobs,
            current_source_blobs=step['source_blobs'],gate_raw=step['gate_raw'],gate_source_id=step['gate_source_id'],
            carried_rights=rights,synthetic_distribution_assumption=assumption)
        state=opened['portfolio'];rights=opened['rights'];close=day+'T07:00:00Z'
        cash=receive_distributions(current,rights,state.cash,as_of=close)
        if assumption is not None:
            cash=receive_scheduled_synthetic_distributions(current,rights,cash,as_of=close,assumption_id=assumption)
        state=mark_close(current,replace(state,cash=cash),session=day)
        if day==plan['sessions'][-1]:
            from stock_ai.backtest.forward_terminal_synthetic import liquidate_synthetic_forward_terminal
            terminal=liquidate_synthetic_forward_terminal(previous,current,state,registered_at=registered_at,
                planned_start=plan['sessions'][0],planned_end=plan['sessions'][-1],gate_raw=step['gate_raw'],
                gate_source_id=step['gate_source_id'],previous_source_blobs=previous_blobs)
            state=terminal['portfolio']
        rights=record_decision(current,rights,decision_at=close)
        if rights.decisions[-1].status!='COMPLETE' or outstanding_receivable(current,rights,state.cash,as_of=close) is None:
            raise ValueError('synthetic rights unresolved at close')
        frames.append(dict(session=day,previous_snapshot_sha256=_snapshot_hash(previous),
            snapshot_sha256=_snapshot_hash(current),calendar_sha256=_digest(step['calendar_raw']),
            gate_sha256=_digest(step['gate_raw']),gate_source_id=step['gate_source_id'],
            portfolio=_jsonable(state),rights=_jsonable(rights),terminal=day==plan['sessions'][-1],
            initial_state_independently_verified=independently_verified))
        previous=current;previous_blobs=step['source_blobs']
    return frames


def _records(store,*,expected_tail,parent_tail,frames,run_id,plan_sha256,runtime,terminal_stop=False):
    files=sorted(store.glob('*.json'));previous=None
    if len(files)!=len(frames)+(1 if terminal_stop else 0):raise ValueError('continuation length mismatch')
    for index,(path,frame) in enumerate(zip(files,frames)):
        if path.is_symlink() or path.name!=f'{index:06}.json':raise ValueError('invalid continuation sequence')
        item=json.loads(path.read_bytes(),object_pairs_hook=_object)
        if (item.get('sequence')!=index or item.get('previous_hash')!=previous or item.get('parent_tail')!=parent_tail
                or item.get('record_hash')!=hash_record(item) or item.get('frame')!=frame
                or item.get('run_id')!=run_id or item.get('plan_sha256')!=plan_sha256
                or item.get('runtime_sha256')!=runtime or item.get('qualified_for_real_data') is not False
                or item.get('orders_sent')!=0 or item.get('pnl_runs')!=0):
            raise ValueError('continuation integrity mismatch')
        previous=item['record_hash']
    if previous!=expected_tail:raise ValueError('continuation tail mismatch')
    return previous


def _stop_reason(exc):
    message=str(exc)
    if 'terminal' in message:return 'synthetic_terminal_blocked'
    if any(word in message for word in ('corporate','split','distribution','entitlement','rights')):
        return 'synthetic_corporate_or_distribution_blocked'
    if any(word in message for word in ('gate','order','lot','price','risk','allocation')):
        return 'synthetic_execution_gate_blocked'
    return 'synthetic_integrity_or_observation_blocked'


def append_synthetic_rights_continuation_or_stop(root,*,expected_continuation_tail,**kwargs):
    """Append a step, or save a terminal blocked record after rechecking its prefix."""
    try:
        return append_synthetic_rights_continuation(root,expected_continuation_tail=expected_continuation_tail,**kwargs)
    except (ValueError,KeyError,TypeError,StopIteration) as exc:
        reason=_stop_reason(exc)
    root=Path(root).resolve();steps=kwargs['steps'];run_id=kwargs['run_id']
    if not isinstance(steps,list) or not steps:raise ValueError('continuation steps required')
    before=_synthetic_runtime_hashes()
    prefix=_replay(root,**dict(kwargs,steps=steps[:-1]),_allow_empty=True)
    if _synthetic_runtime_hashes()!=before:raise ValueError('synthetic runtime changed')
    plan=_load_plan(root,run_id,kwargs['plan_sha256']);index=len(kwargs['snapshots'])-1+len(prefix)
    if index>=len(plan['sessions']):raise ValueError('continuation exceeds registered plan')
    current=steps[-1]['current']
    if current.sessions[-1]!=plan['sessions'][index]:raise ValueError('blocked session differs from plan')
    snapshot_sha=_snapshot_hash(current)
    destination=_destination(root,run_id)/'continuation';destination.mkdir(parents=True,exist_ok=True)
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    with (destination/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        _records(destination,expected_tail=expected_continuation_tail,parent_tail=kwargs['parent_tail'],frames=prefix,
                 run_id=run_id,plan_sha256=kwargs['plan_sha256'],runtime=before)
        with (store/'.lock').open('a') as parent_lock:
            fcntl.flock(parent_lock,fcntl.LOCK_SH)
            _journal_binding(root,run_id,kwargs['plan_sha256'],kwargs['parent_tail'],kwargs['snapshots'])
            record=dict(sequence=len(prefix),previous_hash=expected_continuation_tail,parent_tail=kwargs['parent_tail'],
                plan_sha256=kwargs['plan_sha256'],run_id=run_id,runtime_sha256=before,status='STOPPED',
                session=current.sessions[-1],snapshot_sha256=snapshot_sha,reason_code=reason,frame=None,
                gate_sha256=_digest(steps[-1]['gate_raw']),calendar_sha256=_digest(steps[-1]['calendar_raw']),
                metrics=None,qualified_for_real_data=False,orders_sent=0,pnl_runs=0)
            record['record_hash']=hash_record(record)
            _write_new(destination/f'{len(prefix):06}.json',record)
    return dict(status='SYNTHETIC_RIGHTS_CONTINUATION_STOPPED',record_hash=record['record_hash'],
                session=record['session'],reason_code=reason,metrics=None,qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def recover_synthetic_rights_continuation_stop(root,*,expected_continuation_tail,expected_previous_tail,**kwargs):
    """Verify a terminal stop and recompute all successful preceding sessions."""
    root=Path(root).resolve();steps=kwargs['steps'];run_id=kwargs['run_id']
    if not isinstance(steps,list) or not steps:raise ValueError('continuation steps required')
    before=_synthetic_runtime_hashes();prefix=_replay(root,**dict(kwargs,steps=steps[:-1]),_allow_empty=True)
    try:_replay(root,**kwargs)
    except (ValueError,KeyError,TypeError,StopIteration) as exc:reproduced_reason=_stop_reason(exc)
    else:raise ValueError('saved stop does not reproduce')
    if _synthetic_runtime_hashes()!=before:raise ValueError('synthetic runtime changed')
    destination=_destination(root,run_id)/'continuation';store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    with (destination/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        _records(destination,expected_tail=expected_previous_tail,parent_tail=kwargs['parent_tail'],frames=prefix,
                 run_id=run_id,plan_sha256=kwargs['plan_sha256'],runtime=before,terminal_stop=True)
        path=destination/f'{len(prefix):06}.json'
        if path.is_symlink():raise ValueError('invalid continuation sequence')
        record=json.loads(path.read_bytes(),object_pairs_hook=_object)
        if (record.get('status')!='STOPPED' or record.get('sequence')!=len(prefix) or record.get('frame') is not None
                or record.get('record_hash')!=expected_continuation_tail
                or record.get('record_hash')!=hash_record(record) or record.get('previous_hash')!=expected_previous_tail
                or record.get('parent_tail')!=kwargs['parent_tail'] or record.get('plan_sha256')!=kwargs['plan_sha256']
                or record.get('run_id')!=run_id or record.get('runtime_sha256')!=before
                or record.get('session')!=steps[-1]['current'].sessions[-1]
                or record.get('snapshot_sha256')!=_snapshot_hash(steps[-1]['current'])
                or record.get('gate_sha256')!=_digest(steps[-1]['gate_raw'])
                or record.get('calendar_sha256')!=_digest(steps[-1]['calendar_raw'])
                or record.get('reason_code')!=reproduced_reason
                or record.get('qualified_for_real_data') is not False or record.get('orders_sent')!=0
                or record.get('pnl_runs')!=0 or record.get('metrics') is not None):
            raise ValueError('continuation stop integrity mismatch')
        with (store/'.lock').open('a') as parent_lock:
            fcntl.flock(parent_lock,fcntl.LOCK_SH)
            _journal_binding(root,run_id,kwargs['plan_sha256'],kwargs['parent_tail'],kwargs['snapshots'])
    return dict(status='SYNTHETIC_RIGHTS_STOP_RECOVERED',reason_code=record['reason_code'],metrics=None,
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def append_synthetic_rights_continuation(root,*,expected_continuation_tail,**kwargs):
    """Recompute and append one close; reject changed history and stale tails."""
    root=Path(root).resolve();run_id=kwargs['run_id']
    before=_synthetic_runtime_hashes();frames=_replay(root,**kwargs)
    if _synthetic_runtime_hashes()!=before:raise ValueError('synthetic runtime changed')
    destination=_destination(root,run_id)/'continuation';destination.mkdir(parents=True,exist_ok=True)
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    with (destination/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        _records(destination,expected_tail=expected_continuation_tail,parent_tail=kwargs['parent_tail'],frames=frames[:-1],
                 run_id=run_id,plan_sha256=kwargs['plan_sha256'],runtime=before)
        with (store/'.lock').open('a') as parent_lock:
            fcntl.flock(parent_lock,fcntl.LOCK_SH)
            _journal_binding(root,run_id,kwargs['plan_sha256'],kwargs['parent_tail'],kwargs['snapshots'])
            record=dict(sequence=len(frames)-1,previous_hash=expected_continuation_tail,parent_tail=kwargs['parent_tail'],
                plan_sha256=kwargs['plan_sha256'],run_id=run_id,runtime_sha256=before,frame=frames[-1],
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)
            record['record_hash']=hash_record(record)
            _write_new(destination/f'{len(frames)-1:06}.json',record)
    return dict(status='SYNTHETIC_RIGHTS_CONTINUATION_APPENDED',record_hash=record['record_hash'],
                session=frames[-1]['session'],qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def recover_synthetic_rights_continuation(root,*,expected_continuation_tail,**kwargs):
    """Recompute the entire branch and verify every append against its parent."""
    root=Path(root).resolve();run_id=kwargs['run_id'];before=_synthetic_runtime_hashes()
    frames=_replay(root,**kwargs)
    if _synthetic_runtime_hashes()!=before:raise ValueError('synthetic runtime changed')
    destination=_destination(root,run_id)/'continuation'
    if not destination.is_dir():raise ValueError('continuation journal missing')
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    with (destination/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        _records(destination,expected_tail=expected_continuation_tail,parent_tail=kwargs['parent_tail'],frames=frames,
                 run_id=run_id,plan_sha256=kwargs['plan_sha256'],runtime=before)
        with (store/'.lock').open('a') as parent_lock:
            fcntl.flock(parent_lock,fcntl.LOCK_SH)
            _journal_binding(root,run_id,kwargs['plan_sha256'],kwargs['parent_tail'],kwargs['snapshots'])
    return dict(status='SYNTHETIC_RIGHTS_CONTINUATION_RECOVERED',frame=frames[-1],
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)

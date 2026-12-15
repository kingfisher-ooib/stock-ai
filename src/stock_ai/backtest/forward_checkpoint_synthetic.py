"""Explicit, append-only synthetic forward portfolio checkpoints; never orders."""
import fcntl
import hashlib
import json
import types
from dataclasses import fields,is_dataclass
from decimal import Decimal,InvalidOperation
from pathlib import Path
from typing import get_args,get_origin,get_type_hints

from stock_ai.backtest.entitlement_v3 import _snapshot_hash
from stock_ai.backtest.experiment_v3 import _jsonable,_write_new
from stock_ai.backtest.forward_journal_synthetic import _load_plan,_verified_records
from stock_ai.backtest.positions_v3 import Portfolio,_check,new_portfolio
from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import instant,validate_snapshot


def _decode(value,kind):
    origin=get_origin(kind);args=get_args(kind)
    if origin is types.UnionType:
        if value is None and type(None) in args:return None
        kinds=[k for k in args if k is not type(None)]
        if len(kinds)!=1:raise ValueError('unsupported checkpoint union')
        return _decode(value,kinds[0])
    if origin is tuple:
        if not isinstance(value,list):raise ValueError('checkpoint tuple required')
        if len(args)==2 and args[1] is Ellipsis:return tuple(_decode(v,args[0]) for v in value)
        if len(value)!=len(args):raise ValueError('checkpoint tuple length')
        return tuple(_decode(v,k) for v,k in zip(value,args))
    if is_dataclass(kind):
        if not isinstance(value,dict) or set(value)!={f.name for f in fields(kind)}:
            raise ValueError('checkpoint dataclass fields mismatch')
        hints=get_type_hints(kind)
        return kind(**{f.name:_decode(value[f.name],hints[f.name]) for f in fields(kind)})
    if kind is Decimal:
        if not isinstance(value,str):raise ValueError('checkpoint decimal string required')
        try: number=Decimal(value)
        except InvalidOperation:raise ValueError('invalid checkpoint decimal') from None
        if not number.is_finite():raise ValueError('nonfinite checkpoint decimal')
        return number
    if kind in (str,int,bool):
        if type(value) is not kind:raise ValueError('checkpoint scalar type mismatch')
        return value
    raise ValueError('unsupported checkpoint type')


def _context(root,run_id,plan_sha256,tail,snapshot,source_blobs):
    plan=_load_plan(root,run_id,plan_sha256)
    session=snapshot.sessions[-1];cutoff=session+'T07:00:00Z'
    validate_snapshot(snapshot,as_of=cutoff,source_blobs=source_blobs)
    if list(snapshot.symbols)!=plan['symbols'] or session not in plan['sessions']:
        raise ValueError('snapshot differs from synthetic plan')
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    if not store.is_relative_to(root) or not store.is_dir():raise ValueError('journal missing')
    return plan,store,session,cutoff


def _last(store,run_id,plan_sha256,plan,tail,snapshot,session):
    rows=_verified_records(store,run_id=run_id,plan_sha256=plan_sha256,sessions=plan['sessions'],expected_tail=tail)
    if (not rows or rows[-1]['status']!='OBSERVED_SYNTHETIC' or rows[-1]['session']!=session
            or rows[-1].get('snapshot_sha256')!=_snapshot_hash(snapshot)):
        raise ValueError('checkpoint must match last snapshot-bound observation')
    return rows[-1]


def _restore_locked(root,*,run_id,plan_sha256,expected_tail,snapshot,checkpoint_sha256,require_initial_empty=False):
    """Read a checkpoint while the caller holds the corresponding journal lock."""
    session=snapshot.sessions[-1];cutoff=session+'T07:00:00Z'
    path=(root/'data/synthetic-forward-checkpoints'/run_id/(session+'.json')).resolve()
    if not path.is_relative_to(root):raise ValueError('checkpoint outside workspace')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=checkpoint_sha256:raise ValueError('checkpoint SHA mismatch')
    record=json.loads(raw,object_pairs_hook=_object)
    if (not isinstance(record,dict) or set(record)!={'schema','run_id','plan_sha256','session','journal_tail',
            'snapshot_sha256','portfolio','qualified_for_real_data','orders_sent','pnl_runs'}
            or record['schema']!='stock-ai-synthetic-forward-checkpoint-1'
            or record['run_id']!=run_id or record['plan_sha256']!=plan_sha256
            or record['session']!=session or record['journal_tail']!=expected_tail
            or record['snapshot_sha256']!=_snapshot_hash(snapshot) or record['qualified_for_real_data'] is not False
            or type(record['orders_sent']) is not int or record['orders_sent']!=0
            or type(record['pnl_runs']) is not int or record['pnl_runs']!=0):
        raise ValueError('synthetic checkpoint binding mismatch')
    portfolio=_decode(record['portfolio'],Portfolio)
    if (instant(portfolio.cash.as_of)!=instant(cutoff) or portfolio.cash.initial_cash!=Decimal('100000')
            or snapshot.entitlements or snapshot.cash_evidence or portfolio.cash.payments):
        raise ValueError('unsupported checkpoint state')
    _check(snapshot,portfolio,cutoff)
    if require_initial_empty and portfolio!=new_portfolio(snapshot,as_of=cutoff,initial_cash=Decimal('100000')):
        raise ValueError('initial synthetic state must be cash only')
    return portfolio


def save_synthetic_checkpoint(root,*,run_id,plan_sha256,expected_tail,snapshot,source_blobs,portfolio):
    """Publish once after an anchored synthetic journal observation."""
    root=Path(root).resolve();plan,store,session,cutoff=_context(root,run_id,plan_sha256,expected_tail,snapshot,source_blobs)
    if (not isinstance(portfolio,Portfolio) or instant(portfolio.cash.as_of)!=instant(cutoff)
            or portfolio.cash.initial_cash!=Decimal('100000')):
        raise ValueError('prior-close synthetic portfolio required')
    if snapshot.entitlements or snapshot.cash_evidence or portfolio.cash.payments:
        raise ValueError('corporate rights checkpoint unsupported')
    _check(snapshot,portfolio,cutoff)
    destination=(root/'data/synthetic-forward-checkpoints'/run_id).resolve()
    if not destination.is_relative_to(root):raise ValueError('checkpoint outside workspace')
    destination.mkdir(parents=True,exist_ok=True)
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        _load_plan(root,run_id,plan_sha256)
        last=_last(store,run_id,plan_sha256,plan,expected_tail,snapshot,session)
        if (last.get('replay_mode') is True and last['sequence']==0
                and portfolio!=new_portfolio(snapshot,as_of=cutoff,initial_cash=Decimal('100000'))):
            raise ValueError('initial synthetic state must be cash only')
        if 'portfolio_state' in last and last['portfolio_state']!=_jsonable(portfolio):
            raise ValueError('portfolio differs from journal replay')
        body=dict(schema='stock-ai-synthetic-forward-checkpoint-1',run_id=run_id,plan_sha256=plan_sha256,
                  session=session,journal_tail=expected_tail,snapshot_sha256=_snapshot_hash(snapshot),
                  portfolio=_jsonable(portfolio),qualified_for_real_data=False,orders_sent=0,pnl_runs=0)
        path=destination/(session+'.json');_write_new(path,body)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
    return dict(status='SYNTHETIC_CHECKPOINT_SAVED',path=str(path.relative_to(root)),sha256=digest,
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def load_synthetic_checkpoint(root,*,run_id,plan_sha256,expected_tail,snapshot,source_blobs,checkpoint_sha256):
    """Restore only the checkpoint pinned to the current journal tail and snapshot."""
    root=Path(root).resolve();plan,store,session,cutoff=_context(root,run_id,plan_sha256,expected_tail,snapshot,source_blobs)
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        _load_plan(root,run_id,plan_sha256)
        last=_last(store,run_id,plan_sha256,plan,expected_tail,snapshot,session)
        portfolio=_restore_locked(root,run_id=run_id,plan_sha256=plan_sha256,expected_tail=expected_tail,
                                  snapshot=snapshot,checkpoint_sha256=checkpoint_sha256,
                                  require_initial_empty=last.get('replay_mode') is True and last['sequence']==0)
        if 'portfolio_state' in last and last['portfolio_state']!=_jsonable(portfolio):
            raise ValueError('checkpoint differs from journal replay')
    return dict(status='SYNTHETIC_CHECKPOINT_RESTORED',portfolio=portfolio,
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def recover_synthetic_journal_state(root,*,run_id,plan_sha256,expected_tail,snapshot,source_blobs):
    """Recover an embedded replay state after interruption before checkpoint save."""
    root=Path(root).resolve();plan,store,session,cutoff=_context(root,run_id,plan_sha256,expected_tail,snapshot,source_blobs)
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        _load_plan(root,run_id,plan_sha256)
        last=_last(store,run_id,plan_sha256,plan,expected_tail,snapshot,session)
        if last.get('replay_mode') is not True or 'portfolio_state' not in last:
            raise ValueError('journal has no recoverable replay state')
        portfolio=_decode(last['portfolio_state'],Portfolio)
        if instant(portfolio.cash.as_of)!=instant(cutoff):raise ValueError('replay state clock mismatch')
        _check(snapshot,portfolio,cutoff)
    return dict(status='SYNTHETIC_JOURNAL_STATE_RECOVERED',portfolio=portfolio,
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)

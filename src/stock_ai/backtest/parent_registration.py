"""Immutable parent research plans. No attempt, budget release or simulation API."""
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from stock_ai.backtest.comparison_matrix import build_comparison_matrix
from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.data.jquants_audit import _object
from stock_ai.data.market_preflight import Digest, Name, StrictRecord

Identifier=Annotated[str,Field(pattern=r'^[A-Za-z0-9_-]{1,100}$')]


class Pin(StrictRecord):
    pin_id: Identifier
    role: Literal['input','code','evidence']
    path: Name
    sha256: Digest


class Decision(StrictRecord):
    case_id: Identifier
    status: Literal['PLANNED','EXCLUDED']
    excluded_symbols: list[str]
    reasons: list[Name]
    pin_ids: Annotated[list[Identifier],Field(min_length=1)]


class ParentPlan(StrictRecord):
    schema_version: Literal['stock-ai-parent-research-plan-1']
    parent_id: Identifier
    pins: Annotated[list[Pin],Field(min_length=1)]
    decisions: Annotated[list[Decision],Field(min_length=450,max_length=450)]


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),
                                    ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def register_parent(raw, *, sha256, source_root):
    """Freeze all 450 dispositions and referenced bytes in one workspace store.

    Pin roles and exclusion reasons are declarations, not audits of market facts.
    A PLANNED slot cannot run: this registration always grants zero attempts.
    """
    if hashlib.sha256(raw).hexdigest()!=sha256:raise ValueError('plan SHA-256 mismatch')
    plan=ParentPlan.model_validate(json.loads(raw,object_pairs_hook=_object))
    root=Path(source_root).resolve()
    config=(root/'config/swing.yaml').resolve()
    if not config.is_relative_to(root):raise ValueError('config outside source root')
    matrix=build_comparison_matrix(config.read_bytes())
    cases={s['case_id']:s for s in matrix['slots']}
    pins={};paths=set()
    for pin in plan.pins:
        path=Path(pin.path)
        if path.is_absolute():raise ValueError('relative pin path required')
        path=(root/path).resolve()
        if not path.is_relative_to(root):raise ValueError('pin outside source root')
        if pin.pin_id in pins or path in paths:raise ValueError('duplicate pin or path alias')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=pin.sha256:raise ValueError('pinned file changed')
        paths.add(path)
        pins[pin.pin_id]=dict(pin_id=pin.pin_id,role=pin.role,
                             path=str(path.relative_to(root)),sha256=pin.sha256)
    if {p['role'] for p in pins.values()}!={'input','code','evidence'}:
        raise ValueError('input, code and evidence pins required')
    seen=set();decisions=[];used=set()
    for d in plan.decisions:
        if d.case_id in seen or d.case_id not in cases:raise ValueError('duplicate or unknown case')
        seen.add(d.case_id)
        if len(set(d.pin_ids))!=len(d.pin_ids) or not set(d.pin_ids)<=set(pins):
            raise ValueError('invalid decision pin references')
        if {pins[p]['role'] for p in d.pin_ids}!={'input','code','evidence'}:
            raise ValueError('each case needs input, code and evidence references')
        used.update(d.pin_ids)
        symbols=d.excluded_symbols
        if (len(set(symbols))!=len(symbols) or not set(symbols)<=set(cases[d.case_id]['priority'])
                or symbols!=[s for s in cases[d.case_id]['priority'] if s in symbols]):
            raise ValueError('excluded symbols must preserve fixed universe priority')
        if d.status=='EXCLUDED':
            if not symbols or not d.reasons or any(not s.strip() for s in d.reasons):
                raise ValueError('excluded case requires symbols and reasons')
        elif symbols or d.reasons:raise ValueError('planned case cannot contain exclusions')
        decisions.append(d.model_dump())
    if seen!=set(cases) or used!=set(pins):raise ValueError('missing cases or unused pins')
    body=dict(matrix=matrix,pins=sorted(pins.values(),key=lambda p:p['pin_id']),
              decisions=sorted(decisions,key=lambda d:d['case_id']))
    # Pin IDs are labels, not a new trial; canonicalize references by file identity.
    identity=dict(matrix=matrix,pins=sorted((p['role'],p['path'],p['sha256']) for p in pins.values()),
        decisions=[dict(case_id=d['case_id'],status=d['status'],excluded_symbols=d['excluded_symbols'],
                        reasons=sorted(d['reasons']),
                        references=sorted((pins[p]['role'],pins[p]['path'],pins[p]['sha256']) for p in d['pin_ids']))
                   for d in body['decisions']])
    fingerprint=_digest(identity)
    store=(root/'data/parent-research-registry').resolve()
    if not store.is_relative_to(root):raise ValueError('registry outside source root')
    store.mkdir(parents=True,exist_ok=True)
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        for file in store.glob('*.json'):
            existing=json.loads(file.read_bytes(),object_pairs_hook=_object)
            integrity=existing.pop('integrity_sha256')
            if _digest(existing)!=integrity:
                raise ValueError('existing registration integrity mismatch')
            if existing['fingerprint']==fingerprint:
                raise ValueError('equivalent plan already registered; ID renaming is not a new plan')
        record=dict(schema_version='stock-ai-parent-research-registration-1',parent_id=plan.parent_id,
                    created_at=datetime.now(timezone.utc).isoformat(),plan_sha256=sha256,
                    fingerprint=fingerprint,body=body,authorized_runs=0,pnl_runs=0,
                    qualified_for_real_data=False,global_attempt_ledger_implemented=False)
        record['integrity_sha256']=_digest(record)
        _write_new(store/(plan.parent_id+'.json'),record)
    return record

"""Continuity checks for synthetic forward snapshots; not an execution gate."""
import json
from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import Snapshot,SplitEvent,UnitBasis,Entitlement,AmountRevision,instant,validate_snapshot


def audit_synthetic_snapshot_step(previous, current, *, previous_at, current_at,
                                  previous_source_blobs, current_source_blobs):
    """Validate one append-only synthetic session, rejecting retroactive changes.

    Snapshot/source timestamps are declarations, not independent evidence. This
    function does not persist state, run strategies or authorize market data.
    """
    if not isinstance(previous, Snapshot) or not isinstance(current, Snapshot):
        raise ValueError('synthetic snapshots required')
    validate_snapshot(previous,as_of=previous_at,source_blobs=previous_source_blobs)
    validate_snapshot(current,as_of=current_at,source_blobs=current_source_blobs)
    if (instant(previous_at)!=instant(previous.sessions[-1]+'T07:00:00Z')
            or instant(current_at)!=instant(current.sessions[-1]+'T07:00:00Z')
            or instant(previous_at)>=instant(current_at)):
        raise ValueError('snapshot decision cutoff mismatch')
    if (len(current.sessions)!=len(previous.sessions)+1 or current.sessions[:-1]!=previous.sessions
            or previous.evaluation_end_session!=previous.sessions[-1]
            or current.evaluation_end_session!=current.sessions[-1]
            or current.evaluation_start_session!=previous.evaluation_start_session
            or current.symbols!=previous.symbols or current.calendar_source_id!=previous.calendar_source_id):
        raise ValueError('snapshot session or universe continuity mismatch')
    preannounced={'unit_bases':set(),'splits':set(),'entitlements':set(),'amount_revisions':set()}
    for source in previous.sources:
        try:
            notice=json.loads(previous_source_blobs[source.source_id],object_pairs_hook=_object)
        except (ValueError,UnicodeDecodeError,TypeError):
            continue
        if isinstance(notice,dict) and notice.get('schema')=='stock-ai-forward-distribution-notice-synthetic-1':
            if (set(notice)!={'schema','synthetic','entitlement','amount_revisions'}
                    or notice['synthetic'] is not True or not isinstance(notice['amount_revisions'],list)):
                raise ValueError('invalid synthetic distribution notice')
            entitlement=Entitlement.model_validate(notice['entitlement'])
            revisions=[AmountRevision.model_validate(item) for item in notice['amount_revisions']]
            if (entitlement.source_id!=source.source_id or instant(entitlement.available_at)>instant(previous_at)
                    or any(r.source_id!=source.source_id or r.event_id!=entitlement.event_id
                           or instant(r.available_at)>instant(previous_at) for r in revisions)):
                raise ValueError('synthetic distribution notice timing or identity mismatch')
            if entitlement.ex_session<current.sessions[-1]:
                if entitlement not in previous.entitlements or not set(revisions).issubset(set(previous.amount_revisions)):
                    raise ValueError('past synthetic distribution notice missing from history')
                continue
            if entitlement.ex_session>current.sessions[-1]:continue
            if entitlement not in current.entitlements or not set(revisions).issubset(set(current.amount_revisions)):
                raise ValueError('synthetic distribution notice missing from current snapshot')
            preannounced['entitlements'].add(entitlement)
            preannounced['amount_revisions'].update(revisions)
            continue
        if not isinstance(notice,dict) or notice.get('schema')!='stock-ai-forward-split-notice-synthetic-1':continue
        if (set(notice)!={'schema','synthetic','split','unit_basis'} or notice['synthetic'] is not True):
            raise ValueError('invalid synthetic split notice')
        split=SplitEvent.model_validate(notice['split']);basis=UnitBasis.model_validate(notice['unit_basis'])
        if (split.source_id!=source.source_id or basis.source_id!=source.source_id
                or basis.effective_session!=split.market_switch_date
                or split.to_basis_id!=basis.basis_id or split.symbol!=basis.symbol
                or instant(split.available_at)>instant(previous_at) or instant(basis.available_at)>instant(previous_at)):
            raise ValueError('synthetic split notice timing or identity mismatch')
        if split.market_switch_date<current.sessions[-1]:
            if split not in previous.splits or basis not in previous.unit_bases:
                raise ValueError('past synthetic split notice missing from history')
            continue
        if split.market_switch_date>current.sessions[-1]:continue
        if split not in current.splits or basis not in current.unit_bases:
            raise ValueError('synthetic split notice missing from current snapshot')
        preannounced['splits'].add(split);preannounced['unit_bases'].add(basis)
    for name in ('sources','unit_bases','bars','lots','splits','entitlements','amount_revisions','cash_evidence'):
        old=getattr(previous,name);new=getattr(current,name)
        if not set(old).issubset(set(new)):
            raise ValueError('previous snapshot records changed or removed: '+name)
        added=set(new)-set(old)
        if name!='sources' and any(instant(r.available_at)<=instant(previous_at)
                                   and r not in preannounced.get(name,set()) for r in added):
            raise ValueError('retroactive record insertion: '+name)
        if name=='sources' and any(instant(r.retrieved_at)<=instant(previous_at) for r in added):
            raise ValueError('retroactive source insertion')
    # Date ranges necessarily extend with the session list; compare the rules'
    # effective values for each previously evaluated session, not their end date.
    def rule_at(snapshot,symbol,session):
        rule=next(r for r in snapshot.execution_rules if r.symbol==symbol and r.start_session<=session<=r.end_session)
        return rule.model_dump(exclude={'start_session','end_session'})
    start=previous.sessions.index(previous.evaluation_start_session)
    for symbol in previous.symbols:
        for session in previous.sessions[start:]:
            if rule_at(previous,symbol,session)!=rule_at(current,symbol,session):
                raise ValueError('previous execution rule changed')
    return dict(status='SYNTHETIC_CONTINUITY_PASSED',previous_session=previous.sessions[-1],
                current_session=current.sessions[-1],qualified_for_real_data=False,
                source_timing_verified=False,market_calendar_verified=False,orders_sent=0,pnl_runs=0)

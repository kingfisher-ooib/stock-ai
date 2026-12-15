"""Connect synthetic corporate interval audit to the existing rehearsal engine."""
from stock_ai.backtest.fill_scenario import run_scenario_rehearsal
from stock_ai.backtest.entitlement_v3 import _unit_factor
from stock_ai.data.corporate_intervals import audit_synthetic_corporate_intervals
from stock_ai.data.swing_v3_schema import Snapshot, instant, validate_snapshot


def audit_snapshot_intervals(snapshot, *, as_of, source_blobs):
    """Derive per-session interval declarations from one validated synthetic snapshot."""
    if not isinstance(snapshot,Snapshot) or snapshot.synthetic is not True:
        raise ValueError('synthetic snapshot required')
    snapshot=Snapshot.model_validate_json(snapshot.model_dump_json())
    validate_snapshot(snapshot,as_of=as_of,source_blobs=source_blobs)
    intervals=[]
    for symbol in snapshot.symbols:
        for day in snapshot.sessions:
            bases=[r for r in snapshot.unit_bases if r.symbol==symbol and r.effective_session<=day]
            lots=[r for r in snapshot.lots if r.symbol==symbol and r.effective_session<=day]
            if not bases or not lots:raise ValueError('unit basis or lot missing')
            basis=max(bases,key=lambda x:x.effective_session)
            lot=max(lots,key=lambda x:x.effective_session)
            intervals.append(dict(symbol=symbol,start=day,end=day,unit_basis=basis.basis_id,lot=lot.size))
    splits=[dict(symbol=r.symbol,market_switch_session=r.market_switch_date,from_basis=r.from_basis_id,
                 to_basis=r.to_basis_id,ratio_new_per_old=r.ratio_new_per_old) for r in snapshot.splits]
    return audit_synthetic_corporate_intervals(sessions=list(snapshot.sessions),symbols=list(snapshot.symbols),
                                                intervals=intervals,splits=splits,synthetic=True)


def audit_snapshot_corporate_events(snapshot, *, as_of, decision_at, source_blobs):
    """Report decision-time synthetic rights and cash, without authorizing a run.

    Source bytes and synthetic schema are checked; source meaning and actual
    public availability are not verified. Future records are not surfaced.
    """
    structural=audit_snapshot_intervals(snapshot,as_of=as_of,source_blobs=source_blobs)
    cutoff=instant(decision_at)
    if cutoff>instant(as_of):raise ValueError('decision after audit as-of')
    sources={s.source_id:s for s in snapshot.sources}
    def known(record):
        source=sources[record.source_id]
        return (instant(record.available_at)<=cutoff and instant(source.available_at)<=cutoff
                and instant(source.retrieved_at)<=cutoff)
    known_snapshot=snapshot.model_copy(update={
        'unit_bases':tuple(b for b in snapshot.unit_bases if known(b)),
        'splits':tuple(s for s in snapshot.splits if known(s))})
    events=[]
    for event in snapshot.entitlements:
        if not known(event):continue
        bases=[b for b in snapshot.unit_bases if b.symbol==event.symbol
               and b.effective_session<=event.last_cum_session]
        basis=max(bases,key=lambda b:b.effective_session)
        revisions=[r for r in snapshot.amount_revisions if r.event_id==event.event_id and known(r)]
        latest=max(revisions,key=lambda r:instant(r.available_at)) if revisions else None
        factor=(_unit_factor(known_snapshot,event.symbol,basis.basis_id,latest.quote_unit_basis_id,cutoff)
                if latest else None)
        cash=next((r for r in snapshot.cash_evidence if r.event_id==event.event_id
                   and known(r)),None)
        if cash is None:cash_state='unconfirmed'
        elif cash.status=='schedule_only':cash_state='schedule_only_not_cash'
        elif instant(cash.cash_available_at)>cutoff:cash_state='not_yet_available'
        else:cash_state='synthetic_account_receipt_declared'
        events.append(dict(symbol=event.symbol,event_id=event.event_id,ex_session=event.ex_session,
            entitlement_source=event.source_id,holding_basis=basis.basis_id if known(basis) else None,
            amount_status=('unconfirmed' if latest is None else 'unit_conversion_unknown' if factor is None else 'declared'),
            amount_revision_id=latest.revision_id if latest else None,
            quote_basis=latest.quote_unit_basis_id if latest else None,
            quoted_units=latest.quoted_units if latest else None,
            amount_source=latest.source_id if latest else None,
            cash_status=cash_state,cash_source=cash.source_id if cash else None))
    return dict(role='synthetic_corporate_event_diagnostic_not_market_authorization',
                decision_at=cutoff.isoformat(),structural_audit=structural,events=events,
                symbols=list(snapshot.symbols),status='BLOCKED',qualified_for_real_data=False,pnl_runs=0,
                limitations=['synthetic source declarations do not authenticate market facts',
                             'cash amount is an account total, not a per-unit quote',
                             'no rights or cash are created by this diagnostic'])


def run_corporate_rehearsal(snapshot, *, scenario, as_of, source_blobs, strategy, priority,
                            gate_rules, daily_bands, action_states, config=None):
    """Mandatory structural gate in this opt-in synthetic entry point only."""
    audit=audit_snapshot_intervals(snapshot,as_of=as_of,source_blobs=source_blobs)
    if audit['findings']:raise ValueError('synthetic corporate interval gate blocked')
    outcome=run_scenario_rehearsal(snapshot,scenario=scenario,as_of=as_of,source_blobs=source_blobs,
        strategy=strategy,priority=priority,gate_rules=gate_rules,daily_bands=daily_bands,
        action_states=action_states,config=config)
    return dict(corporate_interval_audit=audit,rehearsal=outcome,qualified_for_real_data=False)

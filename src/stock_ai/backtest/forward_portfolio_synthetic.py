"""Conservative synthetic portfolio rebinding, with no execution or orders."""
from dataclasses import replace
from stock_ai.backtest.entitlement_v3 import _exact_decimal, _snapshot_hash, new_book, record_decision, value_rights
from stock_ai.backtest.cash_v3 import (cash_balance, outstanding_receivable, receive_distributions,
                                      receive_scheduled_synthetic_distributions)
from stock_ai.backtest.forward_snapshot_synthetic import audit_synthetic_snapshot_step
from stock_ai.backtest.positions_v3 import Portfolio, _check, capture_portfolio_rights, apply_market_splits, mark_close
from stock_ai.data.swing_v3_schema import instant
from decimal import Decimal
from fractions import Fraction


def roll_synthetic_portfolio(previous,current,state,*,expected_previous_sha256,
                             previous_source_blobs,current_source_blobs):
    """Rebind a prior-close synthetic state after a validated snapshot extension.

    This does not process the new session and is not a live-forward engine.
    Distribution rights and orders crossing a split remain blocked.
    """
    if not isinstance(state,Portfolio):raise ValueError('synthetic portfolio required')
    old_hash=_snapshot_hash(previous)
    if old_hash!=expected_previous_sha256 or state.cash.snapshot_sha256!=old_hash:
        raise ValueError('previous portfolio snapshot mismatch')
    previous_at=previous.sessions[-1]+'T07:00:00Z';current_at=current.sessions[-1]+'T07:00:00Z'
    audit=audit_synthetic_snapshot_step(previous,current,previous_at=previous_at,current_at=current_at,
        previous_source_blobs=previous_source_blobs,current_source_blobs=current_source_blobs)
    if instant(state.cash.as_of)!=instant(previous_at):raise ValueError('prior-close portfolio required')
    split_symbols={s.symbol for s in current.splits if s.market_switch_date==current.sessions[-1]}
    if (previous.entitlements or current.entitlements or previous.cash_evidence or current.cash_evidence
            or any(e.target_session!=current.sessions[-1] for e in state.exits)
            or any(r.status=='pending' and r.target_session!=current.sessions[-1]
                                  for r in state.cash.reservations)
            or any(r.status=='pending' and r.request.symbol in split_symbols for r in state.cash.reservations)
            or any(p.position_id==e.position_id and p.symbol in split_symbols for p in state.positions for e in state.exits)):
        raise ValueError('unhandled corporate event or pending instruction')
    _check(previous,state,previous_at)
    rebound=replace(state,cash=replace(state.cash,snapshot_sha256=_snapshot_hash(current)))
    _check(current,rebound,previous_at)
    return dict(status='SYNTHETIC_PORTFOLIO_REBOUND',portfolio=rebound,continuity=audit,
                qualified_for_real_data=False,market_calendar_verified=False,orders_sent=0,pnl_runs=0)


def capture_first_synthetic_forward_rights(previous,current,state,*,expected_previous_sha256,
                                            previous_source_blobs,current_source_blobs):
    """Capture first synthetic ex-date holdings before splits, without orders.

    This isolated step is not connected to forward journaling or checkpoint
    recovery. Previous corporate rights and account receipts are unsupported.
    """
    if not isinstance(state,Portfolio):raise ValueError('synthetic portfolio required')
    old_hash=_snapshot_hash(previous)
    if old_hash!=expected_previous_sha256 or state.cash.snapshot_sha256!=old_hash:
        raise ValueError('previous portfolio snapshot mismatch')
    prior=previous.sessions[-1];target=current.sessions[-1]
    continuity=audit_synthetic_snapshot_step(previous,current,previous_at=prior+'T07:00:00Z',
        current_at=target+'T07:00:00Z',previous_source_blobs=previous_source_blobs,
        current_source_blobs=current_source_blobs)
    if (instant(state.cash.as_of)!=instant(prior+'T07:00:00Z') or previous.entitlements
            or previous.cash_evidence or current.cash_evidence or state.cash.payments
            or state.cash.distribution_credits or state.exits
            or any(r.status=='pending' for r in state.cash.reservations)):
        raise ValueError('prior rights, cash or pending instructions unsupported')
    if not current.entitlements or any(e.ex_session!=target for e in current.entitlements):
        raise ValueError('first ex-date events required')
    _check(previous,state,state.cash.as_of)
    rebound=replace(state,cash=replace(state.cash,snapshot_sha256=_snapshot_hash(current)))
    _check(current,rebound,rebound.cash.as_of)
    rights=capture_portfolio_rights(current,rebound,new_book(current),ex_session=target)
    result=apply_market_splits(current,rebound,session=target)
    return dict(status='SYNTHETIC_FIRST_RIGHTS_CAPTURED',portfolio=result,rights=rights,
                continuity=continuity,qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def close_first_synthetic_forward_rights(previous,current,state,*,expected_previous_sha256,
                                         previous_source_blobs,current_source_blobs):
    """Record the first synthetic ex-date close without executing any orders.

    A missing or unconvertible amount stops this isolated step; it is never
    treated as zero. Future revisions, payments and journal persistence are
    deliberately outside this function.
    """
    result=capture_first_synthetic_forward_rights(previous,current,state,
        expected_previous_sha256=expected_previous_sha256,previous_source_blobs=previous_source_blobs,
        current_source_blobs=current_source_blobs)
    session=current.sessions[-1];at=session+'T07:00:00Z'
    portfolio=mark_close(current,result['portfolio'],session=session)
    rights=record_decision(current,result['rights'],decision_at=at)
    if rights.decisions[-1].status!='COMPLETE':
        raise ValueError('synthetic rights amount unresolved at decision')
    receivable=outstanding_receivable(current,rights,portfolio.cash,as_of=at)
    if receivable is None:raise ValueError('synthetic rights amount unresolved at decision')
    return dict(status='SYNTHETIC_FIRST_RIGHTS_CLOSE',portfolio=portfolio,rights=rights,
                receivable=receivable,continuity=result['continuity'],qualified_for_real_data=False,
                orders_sent=0,pnl_runs=0)


def advance_first_synthetic_forward_rights(before,previous,current,initial_state,*,expected_before_sha256,
        before_source_blobs,previous_source_blobs,current_source_blobs):
    """Recompute the first ex-date and process one following synthetic session.

    The previous state is recomputed from the caller-pinned input; callers cannot
    supply or silently alter rights or cash. No orders or new actions are
    supported. This is isolated from the production forward journal.
    """
    result=replay_synthetic_forward_rights([before,previous,current],initial_state,
        expected_before_sha256=expected_before_sha256,
        source_blobs=[before_source_blobs,previous_source_blobs,current_source_blobs])
    return dict(status='SYNTHETIC_RIGHTS_ADVANCED',portfolio=result['portfolio'],rights=result['rights'],
                receivable=result['history'][-1]['receivable'],continuity=result['continuity'][-1],
                qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def _advance_rights(previous,current,first,*,previous_source_blobs,current_source_blobs,assumption_id=None):
    prior=previous.sessions[-1];session=current.sessions[-1]
    continuity=audit_synthetic_snapshot_step(previous,current,previous_at=prior+'T07:00:00Z',
        current_at=session+'T07:00:00Z',previous_source_blobs=previous_source_blobs,
        current_source_blobs=current_source_blobs)
    new_entitlements=set(current.entitlements)-set(previous.entitlements)
    new_splits=set(current.splits)-set(previous.splits)
    if (any(event.ex_session!=session for event in new_entitlements)
            or any(event.market_switch_date!=session for event in new_splits)):
        raise ValueError('new corporate event outside current session')
    portfolio=replace(first['portfolio'],cash=replace(first['portfolio'].cash,snapshot_sha256=_snapshot_hash(current)))
    rights=replace(first['rights'],snapshot_sha256=_snapshot_hash(current))
    _check(current,portfolio,prior+'T07:00:00Z')
    if new_entitlements:
        rights=capture_portfolio_rights(current,portfolio,rights,ex_session=session)
    portfolio=apply_market_splits(current,portfolio,session=session)
    for at in (session+'T00:00:00Z',session+'T07:00:00Z'):
        cash=receive_distributions(current,rights,portfolio.cash,as_of=at)
        if assumption_id is not None:
            cash=receive_scheduled_synthetic_distributions(current,rights,cash,as_of=at,
                                                            assumption_id=assumption_id)
        portfolio=replace(portfolio,cash=cash)
        if outstanding_receivable(current,rights,cash,as_of=at) is None:
            raise ValueError('synthetic rights amount unresolved at decision')
    portfolio=mark_close(current,portfolio,session=session)
    rights=record_decision(current,rights,decision_at=session+'T07:00:00Z')
    if rights.decisions[-1].status!='COMPLETE':raise ValueError('synthetic rights amount unresolved at decision')
    receivable=outstanding_receivable(current,rights,portfolio.cash,as_of=session+'T07:00:00Z')
    return dict(status='SYNTHETIC_RIGHTS_ADVANCED',portfolio=portfolio,rights=rights,receivable=receivable,
                continuity=continuity,qualified_for_real_data=False,orders_sent=0,pnl_runs=0)


def replay_first_rights_and_orders_preview(snapshots,initial_state,*,expected_before_sha256,source_blobs,
                                           gate_raw,gate_source_id,distribution_policy_raw=None,
                                           distribution_policy_sha256=None):
    """Recompute a first ex-date with frozen orders, then no-order sessions.

    This preview accepts no intermediate states, never journals an order, and
    cannot establish actual fills, source availability or real performance.
    """
    if (not isinstance(snapshots,list) or len(snapshots)<2 or not isinstance(source_blobs,list)
            or len(source_blobs)!=len(snapshots)):
        raise ValueError('matching consecutive snapshots and sources required')
    assumption_id=None
    if distribution_policy_raw is not None or distribution_policy_sha256 is not None:
        from stock_ai.backtest.experiment_v4 import _distribution_policy
        assumption_id=_distribution_policy(distribution_policy_raw,distribution_policy_sha256)['assumption_id']
    from stock_ai.backtest.forward_open_synthetic import replay_synthetic_open
    opened=replay_synthetic_open(snapshots[0],snapshots[1],initial_state,
        expected_previous_sha256=expected_before_sha256,previous_source_blobs=source_blobs[0],
        current_source_blobs=source_blobs[1],gate_raw=gate_raw,gate_source_id=gate_source_id,
        first_rights_preview=True)
    session=snapshots[1].sessions[-1];at=session+'T07:00:00Z'
    portfolio=mark_close(snapshots[1],opened['portfolio'],session=session)
    if portfolio.exits or any(order.status=='pending' for order in portfolio.cash.reservations):
        raise ValueError('pending instructions cannot cross preview sessions')
    rights=record_decision(snapshots[1],opened['rights'],decision_at=at)
    receivable=outstanding_receivable(snapshots[1],rights,portfolio.cash,as_of=at)
    if rights.decisions[-1].status!='COMPLETE' or receivable is None:
        raise ValueError('synthetic rights amount unresolved at decision')
    first=dict(portfolio=portfolio,rights=rights,receivable=receivable)
    def frame(snapshot,state):
        day=snapshot.sessions[-1];portfolio=state['portfolio']
        cash=cash_balance(snapshot,portfolio.cash,as_of=day+'T07:00:00Z')
        exposure=sum((Fraction(p.quantity)*Fraction(Decimal(next(b.close for b in snapshot.bars
            if b.symbol==p.symbol and b.session_date==day))) for p in portfolio.positions),Fraction(0))
        return dict(session=day,receivable=state['receivable'],distribution_credits=portfolio.cash.distribution_credits,
            cash_balance=cash,exposure=_exact_decimal(exposure),
            decision_equity=_exact_decimal(Fraction(cash)+exposure+Fraction(state['receivable'])))
    history=[frame(snapshots[1],first)];frames=[(portfolio,rights)]
    for index in range(2,len(snapshots)):
        first=_advance_rights(snapshots[index-1],snapshots[index],first,
            previous_source_blobs=source_blobs[index-1],current_source_blobs=source_blobs[index],
            assumption_id=assumption_id)
        history.append(frame(snapshots[index],first));frames.append((first['portfolio'],first['rights']))
    valuation=value_rights(snapshots[-1],first['rights'],as_of=snapshots[-1].sessions[-1]+'T07:00:00Z',
                           mode='restated')
    amounts={(line.event_id,line.position_id):line.amount for line in valuation.lines}
    for row,(portfolio,book) in zip(history,frames):
        keys=[(right.event_id,right.position_id) for right in book.rights]
        values=[amounts[key] for key in keys]
        if any(value is None for value in values):
            row.update(restated_equity=None,restatement_reason='final_amount_unknown')
            continue
        paid=sum((Fraction(payment.amount) for payment in portfolio.cash.payments),Fraction(0))
        for key in keys:
            total=sum((Fraction(payment.amount) for payment in portfolio.cash.payments
                       if (payment.event_id,payment.position_id)==key),Fraction(0))
            if total>Fraction(amounts[key]):raise ValueError('final amount below synthetic cash received')
        gross=sum((Fraction(value) for value in values),Fraction(0))
        row.update(restated_equity=_exact_decimal(Fraction(row['cash_balance'])+Fraction(row['exposure'])+gross-paid),
                   restatement_reason='final_amounts_known_at_last_close')
    return dict(status='SYNTHETIC_FIRST_RIGHTS_ORDERS_PREVIEW',portfolio=first['portfolio'],rights=first['rights'],
        history=history,distribution_policy_sha256=distribution_policy_sha256,
        registration_verified=False,continuing_orders_supported=False,qualified_for_real_data=False,
        orders_sent=0,pnl_runs=0)


def replay_synthetic_forward_rights(snapshots,initial_state,*,expected_before_sha256,source_blobs,
                                    distribution_policy_raw=None,distribution_policy_sha256=None):
    """Recompute a no-order synthetic rights history from pinned initial state.

    New corporate events must be preannounced and occur on their target session.
    Orders, live data and external anchoring are unsupported. No caller-provided
    intermediate books are used.
    """
    if (not isinstance(snapshots,list) or len(snapshots)<2 or not isinstance(source_blobs,list)
            or len(snapshots)!=len(source_blobs)):
        raise ValueError('matching consecutive snapshots and sources required')
    assumption_id=None
    if distribution_policy_raw is not None or distribution_policy_sha256 is not None:
        # This is an isolated preview, not a registration or real forward run.
        from stock_ai.backtest.experiment_v4 import _distribution_policy
        assumption_id=_distribution_policy(distribution_policy_raw,distribution_policy_sha256)['assumption_id']
    first=close_first_synthetic_forward_rights(snapshots[0],snapshots[1],initial_state,
        expected_previous_sha256=expected_before_sha256,previous_source_blobs=source_blobs[0],
        current_source_blobs=source_blobs[1])
    def frame(result,snapshot):
        session=snapshot.sessions[-1]
        row=dict(session=session,receivable=result['receivable'],
                    decision_amount=result['rights'].decisions[-1].total,
                    distribution_credits=result['portfolio'].cash.distribution_credits)
        if assumption_id is not None:
            row['cash_balance']=cash_balance(snapshot,result['portfolio'].cash,as_of=session+'T07:00:00Z')
            exposure=sum((Fraction(p.quantity)*Fraction(Decimal(next(b.close for b in snapshot.bars
                if b.symbol==p.symbol and b.session_date==session))) for p in result['portfolio'].positions),Fraction(0))
            row['exposure']=_exact_decimal(exposure)
            row['decision_equity']=_exact_decimal(Fraction(row['cash_balance'])+exposure+Fraction(row['receivable']))
        return row
    history=[frame(first,snapshots[1])];continuity=[first['continuity']]
    frames=[(first['portfolio'],first['rights'])]
    for index in range(2,len(snapshots)):
        first=_advance_rights(snapshots[index-1],snapshots[index],first,
            previous_source_blobs=source_blobs[index-1],current_source_blobs=source_blobs[index],
            assumption_id=assumption_id)
        history.append(frame(first,snapshots[index]));continuity.append(first['continuity'])
        frames.append((first['portfolio'],first['rights']))
    result=dict(status='SYNTHETIC_RIGHTS_REPLAYED',portfolio=first['portfolio'],rights=first['rights'],
                history=history,continuity=continuity,qualified_for_real_data=False,orders_sent=0,pnl_runs=0)
    if assumption_id is not None:
        # Final known amounts revise only rights already captured at each close;
        # they never alter the historical cash or decision-time equity.
        valuation=value_rights(snapshots[-1],first['rights'],as_of=snapshots[-1].sessions[-1]+'T07:00:00Z',
                               mode='restated')
        amounts={(line.event_id,line.position_id):line.amount for line in valuation.lines}
        for row,(portfolio,book) in zip(history,frames):
            keys=[(right.event_id,right.position_id) for right in book.rights]
            values=[amounts[key] for key in keys]
            if any(value is None for value in values):
                row['restated_equity']=None
                row['restatement_reason']='final_amount_unknown'
                continue
            paid=sum((Fraction(payment.amount) for payment in portfolio.cash.payments),Fraction(0))
            gross=sum((Fraction(value) for value in values),Fraction(0))
            for key in keys:
                total=sum((Fraction(payment.amount) for payment in portfolio.cash.payments
                           if (payment.event_id,payment.position_id)==key),Fraction(0))
                if total>Fraction(amounts[key]):raise ValueError('final amount below synthetic cash received')
            row['restated_equity']=_exact_decimal(Fraction(row['cash_balance'])+Fraction(row['exposure'])+gross-paid)
            row['restatement_reason']='final_amounts_known_at_last_close'
        result.update(distribution_policy_sha256=distribution_policy_sha256,
                      synthetic_distribution_assumption=assumption_id,registration_verified=False)
    return result

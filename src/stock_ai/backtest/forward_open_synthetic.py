"""One gated synthetic opening replay; never live execution or order routing."""
import hashlib
import json
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

from stock_ai.backtest.cash_v3 import (_sessions,cash_balance,outstanding_receivable,receive_distributions,
    receive_scheduled_synthetic_distributions,SYNTHETIC_SCHEDULED_DISTRIBUTION)
from stock_ai.backtest.entitlement_v3 import EntitlementBook,_snapshot_hash, new_book, value_rights
from stock_ai.backtest.forward_portfolio_synthetic import roll_synthetic_portfolio
from stock_ai.backtest.forward_snapshot_synthetic import audit_synthetic_snapshot_step
from stock_ai.backtest.positions_v3 import (_check,apply_market_splits,capture_portfolio_rights,
    execute_buy,execute_sell,record_unfilled_sell)
from stock_ai.backtest.swing import SwingConfig
from stock_ai.data.jquants_audit import _object
from stock_ai.data.market_rules import check_limit_order
from stock_ai.data.order_shape_preflight import frozen_buy_order,sell_execution_diagnostic
from stock_ai.data.swing_v3_schema import instant


def _equity_at(snapshot,state,session,*,rights=None):
    """Reconstruct a synthetic close using only amounts known at that close.

    If rights are supplied they must come from a verified replay; this helper
    does not independently establish ownership or source authenticity.
    """
    if rights is None and (state.cash.distribution_credits or state.cash.payments):
        raise ValueError('distribution valuation unsupported')
    cutoff=instant(session+'T07:00:00Z')
    value=Fraction(state.cash.initial_cash)
    value-=sum((Fraction(e.total_cost_basis) for e in state.entries if e.entry_session<=session),Fraction(0))
    value+=sum((Fraction(t.net_proceeds) for t in state.trades if t.exit_session<=session),Fraction(0))
    trades={t.position_id:t for t in state.trades}
    for entry in state.entries:
        trade=trades.get(entry.position_id)
        if entry.entry_session>session or (trade is not None and trade.exit_session<=session):continue
        units=Fraction(entry.quantity)
        for event in snapshot.splits:
            if event.symbol==entry.symbol and entry.entry_session<event.market_switch_date<=session:
                if instant(event.available_at)>cutoff:raise ValueError('split unknown at close')
                units*=Fraction(Decimal(event.ratio_new_per_old))
        bar=next(b for b in snapshot.bars if b.symbol==entry.symbol and b.session_date==session)
        if instant(bar.available_at)>cutoff:raise ValueError('close unavailable at decision')
        value+=units*Fraction(Decimal(bar.close))
    if rights is not None:
        if rights.snapshot_sha256!=_snapshot_hash(snapshot):raise ValueError('rights snapshot mismatch')
        # Later-acquired rights do not exist at this historical close. Their
        # later amount revisions cannot enter the decision-time valuation.
        contemporaneous=replace(rights,rights=tuple(r for r in rights.rights if instant(r.captured_at)<=cutoff))
        valuation=value_rights(snapshot,contemporaneous,as_of=session+'T07:00:00Z',mode='decision')
        if valuation.total is None:raise ValueError('synthetic rights amount unresolved at decision')
        amounts={(line.event_id,line.position_id):Fraction(line.amount) for line in valuation.lines}
        paid={}
        for payment in state.cash.payments:
            if instant(payment.recorded_at)>cutoff:continue
            key=(payment.event_id,payment.position_id)
            paid[key]=paid.get(key,Fraction(0))+Fraction(payment.amount)
        if any(key not in amounts or amount>amounts[key] for key,amount in paid.items()):
            raise ValueError('payment exceeds decision-time entitlement')
        # Paid and unpaid parts of the same gross entitlement must appear once.
        value+=Fraction(valuation.total)
    if value<=0:raise ValueError('nonpositive synthetic equity')
    return value


def replay_synthetic_open(previous,current,state,*,expected_previous_sha256,previous_source_blobs,
                          current_source_blobs,gate_raw,gate_source_id,first_rights_preview=False,carried_rights=None,
                          synthetic_distribution_assumption=None):
    """Replay frozen instructions against synthetic opening prices, failing closed.

    Declarations are explicit synthetic assumptions, not verified market fills.
    The result is returned only if all gates succeed; input states are immutable.
    A carried rights book must be independently recovered by the caller; this
    isolated preview does not establish initial ownership or journal continuity.
    """
    if type(first_rights_preview) is not bool:raise ValueError('explicit synthetic preview flag required')
    if synthetic_distribution_assumption not in (None,SYNTHETIC_SCHEDULED_DISTRIBUTION):
        raise ValueError('unknown synthetic distribution assumption')
    if synthetic_distribution_assumption is not None and carried_rights is None:
        raise ValueError('carried rights required for synthetic distribution assumption')
    prior=previous.sessions[-1];target=current.sessions[-1];cutoff=instant(prior+'T07:00:00Z')
    if carried_rights is not None:
        if first_rights_preview or not isinstance(carried_rights,EntitlementBook):
            raise ValueError('carried synthetic rights require a separate preview')
        if carried_rights.snapshot_sha256!=_snapshot_hash(previous):raise ValueError('rights snapshot mismatch')
        new_rights=set(current.entitlements)-set(previous.entitlements)
        new_splits=set(current.splits)-set(previous.splits)
        if (any(e.ex_session!=target for e in new_rights)
                or any(e.market_switch_date!=target for e in new_splits)):
            raise ValueError('new corporate action outside current session')
    if not isinstance(gate_raw,bytes):raise ValueError('synthetic gate bytes required')
    sources={s.source_id:s for s in previous.sources};source=sources.get(gate_source_id)
    if (source is None or source.sha256!=hashlib.sha256(gate_raw).hexdigest()
            or previous_source_blobs.get(gate_source_id)!=gate_raw
            or instant(source.retrieved_at)>cutoff or instant(source.available_at)>cutoff):
        raise ValueError('synthetic gate source unavailable at decision')
    gate=json.loads(gate_raw,object_pairs_hook=_object)
    gate_fields={'schema','synthetic','target_session','available_at','rules','bands','actions'}
    if (not isinstance(gate,dict)
            or not ((gate.get('schema')=='stock-ai-forward-open-gate-synthetic-1' and set(gate)==gate_fields)
                    or (gate.get('schema')=='stock-ai-forward-open-gate-synthetic-2'
                        and set(gate)==gate_fields|{'unfilled_sells'})) or gate['synthetic'] is not True
            or gate['target_session']!=target or not instant(source.available_at)<=instant(gate['available_at'])<=cutoff):
        raise ValueError('invalid synthetic opening gate')
    unfilled = {}
    if gate['schema']=='stock-ai-forward-open-gate-synthetic-2':
        if not isinstance(gate['unfilled_sells'],list):raise ValueError('synthetic no-fill declarations required')
        for item in gate['unfilled_sells']:
            if (not isinstance(item,dict) or set(item)!={'sell_id','outcome'}
                    or not isinstance(item['sell_id'],str) or not item['sell_id']
                    or item['sell_id'] in unfilled or item['outcome'] not in ('not_filled','unconfirmed')):
                raise ValueError('invalid synthetic no-fill declaration')
            unfilled[item['sell_id']]=item['outcome']
        if not set(unfilled).issubset({e.sell_id for e in state.exits}):
            raise ValueError('synthetic no-fill declaration has no pending sale')
    def indexed(rows,fields):
        if not isinstance(rows,list):raise ValueError('synthetic gate rows required')
        result={}
        for row in rows:
            if not isinstance(row,dict) or set(row)!=fields or row['symbol'] in result:
                raise ValueError('invalid or duplicate synthetic gate row')
            if row['symbol'] not in previous.symbols:raise ValueError('gate symbol outside universe')
            result[row['symbol']]=row
        return result
    rules=indexed(gate['rules'],{'symbol','start','end','lot','tick_table','source_id','available_at'})
    bands=indexed(gate['bands'],{'symbol','lower','upper'})
    actions=indexed(gate['actions'],{'symbol','known_action'})
    if (any(r['source_id']!=gate_source_id or r['available_at'] is None
            or not instant(source.available_at)<=instant(r['available_at'])<=cutoff for r in rules.values())
            or any(type(row['known_action']) is not bool for row in actions.values())):
        raise ValueError('synthetic rule or action declaration invalid')
    split_symbols={s.symbol for s in current.splits if s.market_switch_date==target}
    if any(symbol not in actions or actions[symbol]['known_action'] is not True for symbol in split_symbols):
        raise ValueError('synthetic split action not declared')
    if carried_rights is not None:
        event_symbols={event.symbol for event in new_rights}
        if any(symbol not in actions or actions[symbol]['known_action'] is not True for symbol in event_symbols):
            raise ValueError('synthetic distribution action not declared')
    if first_rights_preview:
        event_symbols={e.symbol for e in current.entitlements}
        if (previous.entitlements or previous.cash_evidence or current.cash_evidence or state.cash.payments
                or state.cash.distribution_credits or not event_symbols
                or any(e.ex_session!=target for e in current.entitlements)):
            raise ValueError('first synthetic entitlement required')
        if any(symbol not in actions or actions[symbol]['known_action'] is not True for symbol in event_symbols):
            raise ValueError('synthetic distribution action not declared')
    if state.cash.initial_cash!=Decimal('100000'):raise ValueError('fixed initial funds required')
    cfg=SwingConfig();impact=Decimal(str(cfg.spread_bps))/2+Decimal(str(cfg.slippage_bps))
    fee=Decimal(str(cfg.fee_per_side));sessions=list(_sessions(previous,state.cash))
    if target not in sessions or sessions[sessions.index(target)-1]!=prior:
        raise ValueError('synthetic calendar target mismatch')
    orders=[r for r in state.cash.reservations if r.status=='pending']
    if len(state.positions)+len(orders)>cfg.max_positions:raise ValueError('position limit exceeded')
    symbols={p.position_id:p.symbol for p in state.positions}
    involved={r.request.symbol for r in orders}|{symbols[e.position_id] for e in state.exits}
    if not involved.issubset(rules.keys() & bands.keys() & actions.keys()):raise ValueError('synthetic gate incomplete')
    if len(previous.sessions)<2:raise ValueError('prior close history missing')
    equity=_equity_at(previous,state,prior,rights=carried_rights)
    prior_equity=_equity_at(previous,state,previous.sessions[-2],rights=carried_rights)
    receivable=0 if carried_rights is None else outstanding_receivable(previous,carried_rights,state.cash,
                                                                        as_of=prior+'T07:00:00Z')
    if receivable is None:raise ValueError('synthetic rights amount unresolved at decision')
    if equity!=Fraction(cash_balance(previous,state.cash,as_of=prior+'T07:00:00Z'))+sum(
            (Fraction(p.quantity)*Fraction(Decimal(next(b.close for b in previous.bars
                if b.symbol==p.symbol and b.session_date==prior))) for p in state.positions),Fraction(0))+Fraction(receivable):
        raise ValueError('synthetic portfolio valuation mismatch')
    daily_stop=equity-prior_equity<=-prior_equity*Fraction(str(cfg.max_daily_loss_ratio))
    if daily_stop and (orders or {e.position_id for e in state.exits}!={p.position_id for p in state.positions}):
        raise ValueError('synthetic daily loss requires exits and no new buys')
    for symbol in involved:
        rules_now=[r for r in current.execution_rules if r.symbol==symbol and r.start_session<=target<=r.end_session]
        if (len(rules_now)!=1 or rules_now[0].source_id not in sources or instant(rules_now[0].available_at)>cutoff
                or Decimal(rules_now[0].spread_bps)!=Decimal(str(cfg.spread_bps))
                or Decimal(rules_now[0].slippage_bps)!=Decimal(str(cfg.slippage_bps))
                or Decimal(rules_now[0].fee_per_side)!=fee):
            raise ValueError('fixed synthetic costs not known at decision')
    for order in orders:
        req=order.request;band=bands[req.symbol];action=actions[req.symbol]['known_action']
        if (req.stop is None or req.impact_bps!=impact or req.fee!=fee or req.stop>=req.limit):
            raise ValueError('frozen stop and fixed synthetic costs required')
        close=next(b.close for b in previous.bars if b.symbol==req.symbol and b.session_date==prior)
        check=frozen_buy_order(symbol=req.symbol,sessions=sessions,decision_at=order.decision_at,target_session=target,
            prior_close=close,quantity=req.quantity,rules=[rules[req.symbol]],lower=band['lower'],upper=band['upper'],
            corporate_action_known=action)
        if (check['status']!='SHAPE_ONLY' or Decimal(check['limit'])!=req.limit or check['lot']!=req.lot_size):
            raise ValueError('synthetic buy gate blocked')
        opening=next(b.open for b in current.bars if b.symbol==req.symbol and b.session_date==target)
        opening_check=check_limit_order(price=opening,quantity=req.quantity,lot=check['lot'],
            table=check['table'],lower=band['lower'],upper=band['upper'])
        if not opening_check['shape_valid']:raise ValueError('synthetic opening price gate blocked')
        entry=Fraction(req.limit)*(1+Fraction(impact)/10000)
        stop=Fraction(req.stop)*(1-Fraction(impact)/10000)
        if (req.quantity*(entry-stop)+2*Fraction(fee)>Fraction(str(cfg.trade_risk_yen))
                or req.quantity*entry+Fraction(fee)>equity*Fraction(str(cfg.max_position_ratio))):
            raise ValueError('synthetic risk or allocation budget exceeded')
    for exit_order in state.exits:
        symbol=symbols[exit_order.position_id];position=next(p for p in state.positions if p.position_id==exit_order.position_id)
        if exit_order.impact_bps!=impact or exit_order.fee!=fee:raise ValueError('fixed synthetic exit costs required')
        bar=next(b for b in current.bars if b.symbol==symbol and b.session_date==target);band=bands[symbol]
        check=sell_execution_diagnostic(symbol=symbol,session=target,decision_at=exit_order.decision_at,
            check_at=target+'T00:00:00Z',quantity=position.quantity,owned_quantity=position.quantity,
            reference_price=bar.open,rules=[rules[symbol]],lower=band['lower'],upper=band['upper'],
            action_state=actions[symbol]['known_action'],execution_point='next_open')
        if check['status']!='SHAPE_ONLY':raise ValueError('synthetic sell gate blocked')
    rights=None
    if first_rights_preview:
        if (_snapshot_hash(previous)!=expected_previous_sha256 or state.cash.snapshot_sha256!=expected_previous_sha256
                or instant(state.cash.as_of)!=cutoff):
            raise ValueError('previous portfolio snapshot mismatch')
        audit_synthetic_snapshot_step(previous,current,previous_at=prior+'T07:00:00Z',current_at=target+'T07:00:00Z',
            previous_source_blobs=previous_source_blobs,current_source_blobs=current_source_blobs)
        _check(previous,state,state.cash.as_of)
        portfolio=replace(state,cash=replace(state.cash,snapshot_sha256=_snapshot_hash(current)))
        rights=capture_portfolio_rights(current,portfolio,new_book(current),ex_session=target)
    elif carried_rights is not None:
        if (_snapshot_hash(previous)!=expected_previous_sha256 or state.cash.snapshot_sha256!=expected_previous_sha256
                or instant(state.cash.as_of)!=cutoff):raise ValueError('previous portfolio snapshot mismatch')
        audit_synthetic_snapshot_step(previous,current,previous_at=prior+'T07:00:00Z',current_at=target+'T07:00:00Z',
            previous_source_blobs=previous_source_blobs,current_source_blobs=current_source_blobs)
        _check(previous,state,state.cash.as_of)
        portfolio=replace(state,cash=replace(state.cash,snapshot_sha256=_snapshot_hash(current)))
        rights=replace(carried_rights,snapshot_sha256=_snapshot_hash(current))
        _check(current,portfolio,state.cash.as_of)
        if new_rights:
            rights=capture_portfolio_rights(current,portfolio,rights,ex_session=target)
        if split_symbols:
            portfolio=apply_market_splits(current,portfolio,session=target)
        cash=receive_distributions(current,rights,portfolio.cash,as_of=target+'T00:00:00Z')
        if synthetic_distribution_assumption is not None:
            cash=receive_scheduled_synthetic_distributions(current,rights,cash,as_of=target+'T00:00:00Z',
                                                             assumption_id=synthetic_distribution_assumption)
        if outstanding_receivable(current,rights,cash,as_of=target+'T00:00:00Z') is None:
            raise ValueError('synthetic rights amount unresolved at opening')
        portfolio=replace(portfolio,cash=cash)
    else:
        portfolio=roll_synthetic_portfolio(previous,current,state,expected_previous_sha256=expected_previous_sha256,
            previous_source_blobs=previous_source_blobs,current_source_blobs=current_source_blobs)['portfolio']
    if split_symbols and carried_rights is None:portfolio=apply_market_splits(current,portfolio,session=target)
    for instruction in tuple(portfolio.exits):
        if instruction.sell_id in unfilled:
            portfolio=record_unfilled_sell(current,portfolio,sell_id=instruction.sell_id,
                at=target+'T00:00:00Z',outcome=unfilled[instruction.sell_id])
        else:
            portfolio=execute_sell(current,portfolio,sell_id=instruction.sell_id,at=target+'T00:00:00Z')
    for order in orders:
        portfolio=execute_buy(current,portfolio,order_id=order.request.order_id,at=target+'T00:00:00Z',stop=order.request.stop)
    result=dict(status='SYNTHETIC_OPEN_REPLAYED',portfolio=portfolio,qualified_for_real_data=False,
                actual_allocation='unconfirmed',market_calendar_verified=False,orders_sent=0,real_pnl_runs=0)
    if first_rights_preview:result.update(rights=rights,registration_verified=False,continuation_supported=False)
    if carried_rights is not None:result.update(rights=rights,registration_verified=False,continuation_supported=False)
    return result


def preview_recovered_rights_open(root,*,run_id,plan_sha256,expected_tail,snapshots,initial_state,
        expected_before_sha256,source_blobs,current,current_source_blobs,calendar_raw,calendar_sha256,
        gate_raw,gate_source_id,initial_gate_raw=None,distribution_policy_raw=None):
    """Recover the synthetic journal, freeze a decision and preview one opening.

    Initial ownership remains a caller-provided synthetic fixture. This neither
    appends the preview to the journal nor sends or authorizes market orders.
    """
    from pathlib import Path
    from stock_ai.backtest.forward_checkpoint_synthetic import _decode
    from stock_ai.backtest.forward_decision_synthetic import preview_recovered_rights_decision
    from stock_ai.backtest.forward_journal_synthetic import _load_plan
    from stock_ai.backtest.forward_rights_checkpoint_synthetic import recover_synthetic_rights_journal
    root=Path(root).resolve()
    common=dict(run_id=run_id,plan_sha256=plan_sha256,expected_tail=expected_tail,snapshots=snapshots,
        initial_state=initial_state,expected_before_sha256=expected_before_sha256,source_blobs=source_blobs,
        distribution_policy_raw=distribution_policy_raw)
    decision=preview_recovered_rights_decision(root,**common,calendar_raw=calendar_raw,
        calendar_sha256=calendar_sha256,gate_raw=gate_raw,gate_source_id=gate_source_id,
        initial_gate_raw=initial_gate_raw)
    recovered=recover_synthetic_rights_journal(root,**common,gate_raw=initial_gate_raw)
    rights=_decode(recovered['result']['rights'],EntitlementBook)
    plan=_load_plan(root,run_id,plan_sha256);policy_sha=plan.get('distribution_policy_sha256')
    assumption=None
    if policy_sha is not None:
        from stock_ai.backtest.experiment_v4 import _distribution_policy
        assumption=_distribution_policy(distribution_policy_raw,policy_sha)['assumption_id']
    result=replay_synthetic_open(snapshots[-1],current,decision['portfolio'],
        expected_previous_sha256=_snapshot_hash(snapshots[-1]),previous_source_blobs=source_blobs[-1],
        current_source_blobs=current_source_blobs,gate_raw=gate_raw,gate_source_id=gate_source_id,
        carried_rights=rights,synthetic_distribution_assumption=assumption)
    return dict(status='SYNTHETIC_RECOVERED_RIGHTS_OPEN_PREVIEW',portfolio=result['portfolio'],rights=result['rights'],
        journal_appended=False,initial_state_independently_verified=False,qualified_for_real_data=False,
        actual_allocation='unconfirmed',orders_sent=0,real_pnl_runs=0)

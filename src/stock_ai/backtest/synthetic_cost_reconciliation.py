"""Independent cost reconciliation for serialized, synthetic v4 outcomes."""
from fractions import Fraction
from stock_ai.backtest.execution_cost_check import check_buy_cost,check_sell_cost
from stock_ai.backtest.entitlement_v3 import _exact_decimal
from stock_ai.data.swing_v3_schema import Snapshot,instant


def _fraction(d):return Fraction(d['numerator'],d['denominator'])


def audit_synthetic_costs(snapshot,outcome):
    """Recheck each synthetic fill's cash and reported costs; never certify fills."""
    if (not isinstance(snapshot,Snapshot) or snapshot.synthetic is not True
            or not isinstance(outcome,dict) or outcome.get('synthetic') is not True
            or outcome.get('qualified_for_real_data') is not False):
        raise ValueError('synthetic snapshot and outcome required')
    if outcome.get('status')!='COMPLETED':
        return dict(status='NOT_EVALUATED',reason='incomplete_synthetic_run',metrics=None,
                    qualified_for_real_data=False,actual_allocation='unconfirmed')
    result=outcome['result'];evaluation=outcome['evaluation']
    if (result.get('synthetic') is not True or result.get('complete') is not True
            or result.get('qualified_for_real_data') is not False
            or evaluation.get('qualified_for_real_data') is not False):
        raise ValueError('complete synthetic evaluation required')
    cfg=result['config'];portfolio=result['portfolio']
    entries=portfolio['entries'];trades=portfolio['trades'];orders=portfolio['cash']['reservations']
    def unique(rows,key):
        result={r[key]:r for r in rows}
        if len(result)!=len(rows):raise ValueError('duplicate cost ledger identifier')
        return result
    entries=unique(entries,'position_id');trades=unique(trades,'position_id')
    orders={o['request']['order_id']:o for o in orders}
    if len(orders)!=len(portfolio['cash']['reservations']):raise ValueError('duplicate order')
    if set(entries)!=set(trades) or set(entries)!={k for k,v in orders.items() if v['status']=='filled'}:
        raise ValueError('filled position ownership mismatch')
    fee=Fraction(str(cfg['fee_per_side']));impact=Fraction(str(cfg['spread_bps']))/2+Fraction(str(cfg['slippage_bps']))
    total_fee=Fraction(0);total_impact=Fraction(0)
    for identifier,entry in entries.items():
        order=orders[identifier];req=order['request'];trade=trades[identifier]
        if (entry['symbol']!=trade['symbol'] or req['symbol']!=entry['symbol']
                or req['quantity']!=entry['quantity'] or order['target_session']!=entry['entry_session']
                or Fraction(req['fee'])!=fee or Fraction(trade['exit_fee'])!=fee
                or Fraction(req['impact_bps'])!=impact):
            raise ValueError('synthetic order or fee mismatch')
        entry_bar=next(b for b in snapshot.bars if b.symbol==entry['symbol'] and b.session_date==entry['entry_session'])
        exit_bar=next(b for b in snapshot.bars if b.symbol==trade['symbol'] and b.session_date==trade['exit_session'])
        entry_index=snapshot.sessions.index(entry['entry_session'])
        exit_index=snapshot.sessions.index(trade['exit_session'])
        if (entry_index<1 or exit_index<entry_index or entry['unit_basis_id']!=entry_bar.unit_basis_id
                or trade['entry_session']!=entry['entry_session']
                or trade['holding_sessions']!=exit_index-entry_index
                or instant(order['decision_at'])!=instant(snapshot.sessions[entry_index-1]+'T07:00:00Z')
                or Fraction(trade['total_cost_basis'])!=Fraction(entry['total_cost_basis'])
                or Fraction(trade['price_pnl'])!=Fraction(trade['net_proceeds'])-Fraction(entry['total_cost_basis'])):
            raise ValueError('synthetic trade chronology or accounting mismatch')
        if trade['reason']=='period_end':
            if (trade['exit_session']!=snapshot.evaluation_end_session
                    or trade['exit_session']!=result['terminal_policy']['end_session']
                    or instant(trade['decision_at'])!=instant(result['terminal_policy']['registered_at'])):
                raise ValueError('synthetic terminal policy mismatch')
        elif (trade['reason'] not in ('daily_loss_prior_close','prior_close_exit') or exit_index<1
              or instant(trade['decision_at'])!=instant(snapshot.sessions[exit_index-1]+'T07:00:00Z')):
            raise ValueError('synthetic exit must be preordered')
        units=Fraction(entry['quantity']);basis=entry['unit_basis_id']
        for split in sorted(snapshot.splits,key=lambda x:x.market_switch_date):
            if split.symbol==entry['symbol'] and entry['entry_session']<split.market_switch_date<=trade['exit_session']:
                if split.from_basis_id!=basis:raise ValueError('synthetic split chain mismatch')
                units*=Fraction(split.ratio_new_per_old);basis=split.to_basis_id
        if units!=trade['quantity'] or basis!=exit_bar.unit_basis_id:
            raise ValueError('synthetic sold quantity or basis mismatch')
        reserved=sum((Fraction(v) for _,v in order['allocations']),Fraction(0))
        buy=check_buy_cost(reference_price=entry_bar.open,spread_bps=cfg['spread_bps'],slippage_bps=cfg['slippage_bps'],
            fee_yen=str(cfg['fee_per_side']),quantity=entry['quantity'],limit_price=req['limit'],
            reserved_cash=str(_exact_decimal(reserved)),assumption_id='synthetic_audit')
        lot=max((r for r in snapshot.lots if r.symbol==trade['symbol'] and r.effective_session<=trade['exit_session']),key=lambda r:r.effective_session)
        terminal=trade['reason']=='period_end';reference=exit_bar.close if terminal else exit_bar.open
        sell=check_sell_cost(reference_price=reference,spread_bps=cfg['spread_bps'],slippage_bps=cfg['slippage_bps'],
            fee_yen=str(cfg['fee_per_side']),quantity=trade['quantity'],owned_quantity=trade['quantity'],lot=lot.size,
            assumption_id='synthetic_audit',execution_point='predeclared_terminal_close' if terminal else 'next_open')
        if (not buy['order_shape_feasible'] or not sell['order_shape_feasible']
                or _fraction(buy['total_cash'])!=Fraction(entry['total_cost_basis'])
                or _fraction(sell['net_proceeds'])!=Fraction(trade['net_proceeds'])
                or _fraction(sell['model_price'])!=Fraction(trade['exit_price'])):
            raise ValueError('synthetic cost or reservation mismatch')
        total_fee+=fee*2;total_impact+=_fraction(buy['impact_cost'])+_fraction(sell['impact_cost'])
    metrics=evaluation['metrics']
    if (Fraction(metrics['fee_cost_yen'])!=total_fee or Fraction(metrics['impact_cost_yen'])!=total_impact
            or Fraction(metrics['total_cost_yen'])!=total_fee+total_impact):
        raise ValueError('synthetic reported cost mismatch')
    return dict(status='SYNTHETIC_COST_RECONCILED',trades=len(entries),qualified_for_real_data=False,
                actual_allocation='unconfirmed',realized_cost_verified=False)

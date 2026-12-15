"""Fail-closed sizing for a user-selected, manually entered cash-buy pilot."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_CEILING
from pathlib import Path

from stock_ai.backtest.execution_cost_check import check_buy_cost
from stock_ai.backtest.quantity_action_binding import (
    bind_registered_quantity_action_policy,check_frozen_quantity_condition)
from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import instant


POLICY_EXPECTED={
    'schema':'stock-ai-small-start-manual-pilot-policy-1',
    'policy_id':'multi_etf_small_start_manual_cash_buy_v1',
    'allowed_symbols':['1475','1306','1321','1346','2558'],
    'account_type':'cash','allowed_side':'BUY',
    'account_capital_reference_yen':100000,'max_notional_yen':10000,
    'max_modeled_loss_yen':100,'max_open_positions':1,'max_orders_per_day':1,
    'max_holding_calendar_days':7,'observation_max_age_seconds':900,
    'manual_entry_required':True,'broker_adapter_allowed':False,
    'strategy_recommendation_allowed':False,'gap_loss_can_exceed_budget':True,
    'research_gate_unchanged':True,
}
INTENT_FIELDS={'intent_id','trade_date','symbol','account_type','side','signal_source',
    'limit_price','stop_price','exit_deadline','lot_size','tick_size','available_cash_yen',
    'entry_fee_yen','exit_fee_yen','spread_bps','slippage_bps',
    'round_trip_cost_reserve_yen','open_positions','orders_today','unresolved_orders',
    'realized_pnl_today_yen','quote_evidence','market_evidence','lot_evidence','tick_evidence',
    'corporate_evidence','user_confirmations'}
REPORT_FIELDS={'ticket_sha256','reported_at','source_id','outcome','filled_quantity',
    'average_price','broker_order_id_sha256','protective_exit_status'}


def _number(value,*,positive=False,signed=False):
    if isinstance(value,bool):raise ValueError('numeric value required')
    try:result=Decimal(str(value))
    except (InvalidOperation,ValueError):raise ValueError('numeric value required') from None
    if not result.is_finite() or (not signed and result<0) or (positive and result<=0):
        raise ValueError('invalid numeric value')
    return result


def _nonnegative_integer(value,name):
    if type(value) is not int or value<0:raise ValueError(f'{name} must be a nonnegative integer')
    return value


def _source_id(value,name):
    if not isinstance(value,str) or not value.strip():raise ValueError(f'{name} source_id required')
    return value


def _fraction_decimal(value):
    return Decimal(value['numerator'])/Decimal(value['denominator'])


def load_manual_pilot_policy(path):
    raw=Path(path).read_bytes();value=json.loads(raw,object_pairs_hook=_object)
    if not isinstance(value,dict) or set(value)!=set(POLICY_EXPECTED):
        raise ValueError('exact small-start policy required')
    if value!=POLICY_EXPECTED:raise ValueError('small-start policy differs from fixed contract')
    return value,hashlib.sha256(raw).hexdigest()


def _quantity_binding(path,as_of):
    raw=Path(path).read_bytes()
    return bind_registered_quantity_action_policy(raw=raw,
        sha256=hashlib.sha256(raw).hexdigest(),as_of=as_of.isoformat())


def build_manual_order_ticket(*,intent,as_of,policy,policy_sha256,
        quantity_policy_path):
    """Return a manual-entry candidate or explicit blockers; never send an order."""
    if policy!=POLICY_EXPECTED or not isinstance(policy_sha256,str) or len(policy_sha256)!=64:
        raise ValueError('fixed small-start policy and SHA-256 required')
    if not isinstance(intent,dict) or set(intent)!=INTENT_FIELDS:
        raise ValueError('exact manual intent fields required')
    now=instant(as_of)
    if now.tzinfo is None:raise ValueError('timezone-aware as_of required')
    if not isinstance(intent['intent_id'],str) or not intent['intent_id'].strip():
        raise ValueError('intent_id required')
    trade_day=date.fromisoformat(intent['trade_date'])
    exit_day=date.fromisoformat(intent['exit_deadline'])
    if trade_day.isoformat()!=intent['trade_date'] or exit_day.isoformat()!=intent['exit_deadline']:
        raise ValueError('canonical trade and exit dates required')
    if now.date()!=trade_day:raise ValueError('intent trade_date must equal as_of date')
    if not trade_day<=exit_day<=trade_day+timedelta(days=policy['max_holding_calendar_days']):
        raise ValueError('exit deadline outside pilot horizon')
    if intent['symbol'] not in policy['allowed_symbols']:raise ValueError('symbol outside pilot')
    if intent['account_type']!=policy['account_type'] or intent['side']!=policy['allowed_side']:
        raise ValueError('cash BUY intent required')
    if intent['signal_source']!='user_decision_not_system_recommendation':
        raise ValueError('user-selected intent required')

    limit=_number(intent['limit_price'],positive=True);stop=_number(intent['stop_price'],positive=True)
    reference=_number(intent['quote_evidence'].get('reference_price'),positive=True)
    available=_number(intent['available_cash_yen']);entry_fee=_number(intent['entry_fee_yen'])
    exit_fee=_number(intent['exit_fee_yen']);spread=_number(intent['spread_bps'])
    slippage=_number(intent['slippage_bps']);reserve=_number(intent['round_trip_cost_reserve_yen'])
    realized=_number(intent['realized_pnl_today_yen'],signed=True)
    lot=intent['lot_size'];tick=_number(intent['tick_size'],positive=True)
    if type(lot) is not int or lot<=0:raise ValueError('positive integer lot_size required')
    if stop>=limit:raise ValueError('stop_price must be below limit_price')
    open_positions=_nonnegative_integer(intent['open_positions'],'open_positions')
    orders_today=_nonnegative_integer(intent['orders_today'],'orders_today')
    unresolved=_nonnegative_integer(intent['unresolved_orders'],'unresolved_orders')

    quote=intent['quote_evidence'];market=intent['market_evidence']
    lot_evidence=intent['lot_evidence'];tick_evidence=intent['tick_evidence']
    corporate=intent['corporate_evidence']
    confirmations=intent['user_confirmations']
    if set(quote)!={'source_id','observed_at','reference_price'}:
        raise ValueError('exact quote evidence required')
    if set(market)!={'source_id','observed_at','trading_state','restriction_state',
            'acceptance_state','lower_price_limit','upper_price_limit'}:
        raise ValueError('exact market evidence required')
    if set(lot_evidence)!={'source_id','certified'}:
        raise ValueError('exact lot evidence required')
    if set(tick_evidence)!={'source_id','certified'}:
        raise ValueError('exact tick evidence required')
    if set(corporate)!={'source_id','certified','action_state','distribution_state','clear_through'}:
        raise ValueError('exact corporate evidence required')
    if set(confirmations)!={'symbol_selected_by_user','gap_risk_acknowledged',
            'strategy_not_validated_acknowledged','manual_order_entry_only'}:
        raise ValueError('exact user confirmations required')
    evidence_ids={_source_id(row.get('source_id'),'evidence')
        for row in (quote,market,lot_evidence,tick_evidence,corporate)}
    if len(evidence_ids)!=5:raise ValueError('unique evidence source IDs required')
    quote_at=instant(quote['observed_at']);market_at=instant(market['observed_at'])
    max_age=timedelta(seconds=policy['observation_max_age_seconds'])
    reasons=[]
    if quote_at>now or now-quote_at>max_age:reasons.append('quote_observation_stale_or_future')
    if market_at>now or now-market_at>max_age:reasons.append('market_observation_stale_or_future')
    if market['trading_state']!='open':reasons.append('market_not_confirmed_open')
    if market['restriction_state']!='none':reasons.append('market_restriction_not_clear')
    if market['acceptance_state']!='accepting':reasons.append('order_acceptance_not_confirmed')
    lower=_number(market['lower_price_limit'],positive=True)
    upper=_number(market['upper_price_limit'],positive=True)
    if lower>=upper:raise ValueError('invalid current price band')
    if not lower<=stop<limit<=upper:reasons.append('prices_outside_current_band')
    if type(lot_evidence['certified']) is not bool or not lot_evidence['certified']:
        reasons.append('current_lot_not_certified')
    if type(tick_evidence['certified']) is not bool or not tick_evidence['certified']:
        reasons.append('current_tick_not_certified')
    if limit%tick or stop%tick:reasons.append('price_not_tick_aligned')
    if type(corporate['certified']) is not bool or not corporate['certified']:
        reasons.append('corporate_state_not_certified')
    if corporate['action_state'] not in ('no_action','known_action','unknown'):
        raise ValueError('invalid corporate action state')
    if corporate['distribution_state'] not in ('no_event','known_event','unknown'):
        raise ValueError('invalid distribution state')
    if corporate['action_state']!='no_action':reasons.append('corporate_action_not_clear')
    if corporate['distribution_state']!='no_event':reasons.append('distribution_state_not_clear')
    clear_through=date.fromisoformat(corporate['clear_through'])
    if clear_through<exit_day:reasons.append('corporate_evidence_does_not_cover_holding_period')
    if any(value is not True for value in confirmations.values()):
        reasons.append('required_user_confirmation_missing')
    if open_positions>=policy['max_open_positions']:reasons.append('open_position_limit_reached')
    if orders_today>=policy['max_orders_per_day']:reasons.append('daily_order_limit_reached')
    if unresolved:reasons.append('unresolved_order_exists')
    if realized<=-Decimal(policy['max_modeled_loss_yen']):reasons.append('daily_loss_stop_reached')

    risk_per_share=limit-stop
    risk_cash=Decimal(policy['max_modeled_loss_yen'])-reserve
    risk_lots=(risk_cash/(risk_per_share*lot)).to_integral_value(rounding=ROUND_FLOOR) if risk_cash>0 else 0
    cash_lots=((available-entry_fee)/(limit*lot)).to_integral_value(rounding=ROUND_FLOOR) if available>entry_fee else 0
    notional_lots=(Decimal(policy['max_notional_yen'])/(limit*lot)).to_integral_value(rounding=ROUND_FLOOR)
    quantity=int(max(Decimal(0),min(risk_lots,cash_lots,notional_lots)))*lot
    if quantity<=0:
        reasons.append('one_lot_exceeds_cash_notional_or_risk_budget')
        return _result(intent=intent,policy_sha256=policy_sha256,reasons=reasons,
            calculation={'quantity':0,'risk_per_share':str(risk_per_share)},ticket=None)

    binding=_quantity_binding(quantity_policy_path,now)
    shape=check_frozen_quantity_condition(binding=binding,frozen_quantity=quantity,
        requested_quantity=quantity,lot_size=lot,lot_certified=lot_evidence['certified'],
        action_state=corporate['action_state'],action_certified=corporate['certified'])
    reasons.extend(shape['reason_codes'])
    cost=check_buy_cost(reference_price=reference,spread_bps=spread,
        slippage_bps=slippage,fee_yen=entry_fee,quantity=quantity,
        limit_price=limit,reserved_cash=available,
        assumption_id='user_declared_live_pilot_cost_reserve')
    reasons.extend(cost['reasons'])
    modeled_entry_impact=_fraction_decimal(cost['impact_cost'])
    minimum_reserve=(entry_fee+exit_fee+modeled_entry_impact*2).to_integral_value(
        rounding=ROUND_CEILING)
    if reserve<minimum_reserve:reasons.append('round_trip_cost_reserve_below_declared_model')
    modeled_loss=risk_per_share*quantity+reserve
    if modeled_loss>policy['max_modeled_loss_yen']:
        reasons.append('modeled_loss_exceeds_budget')
    notional=limit*quantity
    if notional>policy['max_notional_yen']:reasons.append('notional_limit_exceeded')
    reasons=list(dict.fromkeys(reasons))
    calculation={'quantity':quantity,'lot_size':lot,'risk_per_share':str(risk_per_share),
        'modeled_loss_yen':str(modeled_loss),'notional_yen':str(notional),
        'minimum_round_trip_cost_reserve_yen':str(minimum_reserve),
        'quantity_shape':shape,'entry_cost_check':cost}
    ticket=None if reasons else {
        'intent_id':intent['intent_id'],'symbol':intent['symbol'],'account_type':'cash',
        'side':'BUY','quantity':quantity,'order_type':'LIMIT','limit_price':str(limit),
        'protective_stop_reference':str(stop),'exit_deadline':intent['exit_deadline'],
        'manual_entry_required':True,'strategy_validated':False,
        'gap_loss_can_exceed_budget':True,
        'checklist':['reconfirm quote and market state immediately before manual entry',
            'enter no more than the stated quantity and limit',
            'enter and verify the protective exit manually',
            'record broker acceptance and fills without inference']}
    return _result(intent=intent,policy_sha256=policy_sha256,reasons=reasons,
        calculation=calculation,ticket=ticket)


def _result(*,intent,policy_sha256,reasons,calculation,ticket):
    return {'schema':'stock-ai-small-start-manual-ticket-1',
        'status':('BLOCKED_NO_MANUAL_TICKET' if reasons
            else 'READY_FOR_USER_MANUAL_ENTRY_NOT_STRATEGY_VALIDATION'),
        'intent_id':intent['intent_id'],'symbol':intent['symbol'],
        'policy_sha256':policy_sha256,'reason_codes':list(dict.fromkeys(reasons)),
        'calculation':calculation,'manual_ticket':ticket,
        'orders_sent':0,'broker_adapter_calls':0,'demo_orders_sent':0,
        'fund_transfers':0,'pnl_runs':0,'qualified_for_real_data':False,
        'research_gate_unchanged':True}


def record_manual_execution_report(*,ticket_raw,report,as_of):
    """Bind an explicit broker report without inferring fills, exits or PnL."""
    if not isinstance(ticket_raw,bytes):raise ValueError('ticket bytes required')
    ticket=json.loads(ticket_raw,object_pairs_hook=_object)
    if (ticket.get('schema')!='stock-ai-small-start-manual-ticket-1'
            or ticket.get('status')!='READY_FOR_USER_MANUAL_ENTRY_NOT_STRATEGY_VALIDATION'
            or not isinstance(ticket.get('manual_ticket'),dict)
            or ticket.get('orders_sent')!=0 or ticket.get('broker_adapter_calls')!=0):
        raise ValueError('ready manual ticket required')
    if not isinstance(report,dict) or set(report)!=REPORT_FIELDS:
        raise ValueError('exact manual execution report required')
    ticket_sha=hashlib.sha256(ticket_raw).hexdigest()
    if report['ticket_sha256']!=ticket_sha:raise ValueError('ticket SHA-256 mismatch')
    _source_id(report['source_id'],'execution report')
    observed=instant(report['reported_at']);boundary=instant(as_of)
    if observed>boundary:raise ValueError('future execution report forbidden')
    if (not isinstance(report['broker_order_id_sha256'],str)
            or len(report['broker_order_id_sha256'])!=64
            or any(c not in '0123456789abcdef' for c in report['broker_order_id_sha256'])):
        raise ValueError('hashed broker order id required')
    requested=ticket['manual_ticket']['quantity'];filled=report['filled_quantity']
    if type(filled) is not int or filled<0 or filled>requested:
        raise ValueError('valid reported fill quantity required')
    outcome=report['outcome'];average=report['average_price'];exit_state=report['protective_exit_status']
    if outcome not in ('accepted','rejected','filled','partially_filled','not_filled','cancelled'):
        raise ValueError('explicit supported outcome required')
    if outcome=='filled':
        average_value=_number(average,positive=True)
        if filled!=requested or average_value<=0:
            raise ValueError('full fill quantity and price required')
        if exit_state not in ('entered_and_verified','not_entered_halt'):
            raise ValueError('explicit protective exit state required')
        if average_value>_number(ticket['manual_ticket']['limit_price'],positive=True):
            status='HALT_EXECUTION_PRICE_ABOVE_LIMIT_MANUAL_RECONCILIATION_REQUIRED'
        else:
            status=('MANUAL_FILL_RECORDED_EXIT_VERIFIED' if exit_state=='entered_and_verified'
                else 'HALT_FILLED_WITHOUT_VERIFIED_EXIT')
    elif outcome=='partially_filled':
        if not 0<filled<requested or _number(average,positive=True)<=0:
            raise ValueError('strict partial fill and price required')
        if exit_state not in ('entered_and_verified','not_entered_halt'):
            raise ValueError('explicit protective exit state required')
        status='HALT_PARTIAL_FILL_MANUAL_RECONCILIATION_REQUIRED'
    else:
        if filled!=0 or average is not None or exit_state!='not_applicable':
            raise ValueError('zero fill and no exit required for unresolved or unfilled outcome')
        status=('PENDING_UNRESOLVED_HALT_NEW_ORDERS' if outcome=='accepted'
            else 'MANUAL_ORDER_CLOSED_WITHOUT_FILL')
    return {'schema':'stock-ai-small-start-manual-execution-receipt-1',
        'status':status,'ticket_sha256':ticket_sha,'intent_id':ticket['intent_id'],
        'symbol':ticket['symbol'],'reported_at':observed.isoformat(),
        'source_id':report['source_id'],'outcome':outcome,
        'requested_quantity':requested,'filled_quantity':filled,
        'average_price':None if average is None else str(_number(average,positive=True)),
        'broker_order_id_sha256':report['broker_order_id_sha256'],
        'protective_exit_status':exit_state,'user_manual_orders_reported':1,
        'orders_sent':0,'broker_adapter_calls':0,'demo_orders_sent':0,
        'fund_transfers':0,'pnl_runs':0,'metrics':None,
        'qualified_for_real_data':False,'research_gate_unchanged':True}

"""Dated order-shape diagnostics; no exchange order or fill inference."""
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR

from stock_ai.data.dated_rules import validate_rule_intervals
from stock_ai.data.market_rules import positive_decimal, tick_size, check_limit_order
from stock_ai.data.swing_v3_schema import instant

JST=timezone(timedelta(hours=9))


def frozen_buy_order(*, symbol, sessions, decision_at, target_session, prior_close,
                     quantity, rules, lower=None, upper=None, corporate_action_known=None):
    """Check an already-frozen synthetic order using explicit dated rule inputs.

    Missing rule information never becomes a no-fill. This function does not
    estimate cash, intraday price, queue allocation, or market data authenticity.
    """
    if corporate_action_known is not None and type(corporate_action_known) is not bool:
        raise ValueError('corporate-action state must be bool or unknown')
    if type(quantity) is not int or quantity<=0:raise ValueError('positive integer quantity required')
    if not isinstance(sessions,list) or len(sessions)<2 or sessions!=sorted(set(sessions)):
        raise ValueError('ordered unique session calendar required')
    for day in sessions:
        if date.fromisoformat(day).isoformat()!=day:raise ValueError('canonical date required')
    if target_session not in sessions or sessions.index(target_session)==0:
        raise ValueError('target and previous session required')
    previous=sessions[sessions.index(target_session)-1]
    required=datetime.combine(date.fromisoformat(previous),time(16),JST)
    if instant(decision_at)!=required:raise ValueError('decision must use previous session 16:00 JST')
    validate_rule_intervals(rules,sessions,[symbol])
    matched=[r for r in rules if r['start']<=target_session<=r['end']]
    if not matched:
        return dict(status='BLOCKED',reason_code='dated_rule_missing',limit=None,qualified_for_real_data=False)
    rule=matched[0]
    if rule['available_at'] is None or instant(rule['available_at'])>instant(decision_at):
        return dict(status='BLOCKED',reason_code='dated_rule_unavailable_at_decision',limit=None,qualified_for_real_data=False)
    if corporate_action_known is None:
        return dict(status='BLOCKED',reason_code='corporate_action_state_unknown',limit=None,qualified_for_real_data=False)
    if corporate_action_known:
        return dict(status='EXPIRED',reason_code='known_corporate_action',limit=None,qualified_for_real_data=False)
    cap=positive_decimal(prior_close)*Decimal('1.01')
    step=tick_size(cap,rule['tick_table'])
    limit=(cap/step).to_integral_value(rounding=ROUND_FLOOR)*step
    if limit<=0:raise ValueError('limit rounds to zero')
    # A price that lands on a boundary must also satisfy its own price-band tick.
    if limit % tick_size(limit,rule['tick_table']):
        return dict(status='BLOCKED',reason_code='boundary_grid_ambiguous',limit=None,qualified_for_real_data=False)
    check=check_limit_order(price=limit,quantity=quantity,lot=rule['lot'],table=rule['tick_table'],lower=lower,upper=upper)
    return dict(status='BLOCKED' if not check['shape_valid'] else 'SHAPE_ONLY',
                reason_code=';'.join(check['reasons']) if check['reasons'] else 'source_semantics_and_fill_unverified',
                limit=str(limit),lot=rule['lot'],table=rule['tick_table'],decision_at=required.isoformat(),
                target_session=target_session,quantity=quantity,actual_allocation='unconfirmed',
                qualified_for_real_data=False)


def sell_execution_diagnostic(*, symbol, session, decision_at, check_at, quantity, owned_quantity,
                              reference_price, rules, lower, upper, action_state,
                              execution_point):
    """Gate synthetic sell before cash mutation; does not certify market allocation."""
    if execution_point not in ('next_open','predeclared_terminal_close'):
        raise ValueError('unsupported execution timing')
    if type(quantity) is not int or quantity<=0 or type(owned_quantity) is not int or owned_quantity<0:
        raise ValueError('integer quantities required')
    if action_state is not None and type(action_state) is not bool:
        raise ValueError('action state must be bool or unknown')
    day=date.fromisoformat(session)
    if day.isoformat()!=session:raise ValueError('canonical session required')
    opening=datetime.combine(day,time(0),timezone.utc)
    # The synthetic engine values its terminal close at 16:00 JST. That
    # bookkeeping time is not proof that a rule learned after the open was
    # available for the predeclared closing auction.
    expected=opening if execution_point=='next_open' else datetime.combine(day,time(7),timezone.utc)
    if instant(check_at)!=expected:raise ValueError('execution check time does not match session')
    if instant(decision_at)>=opening:raise ValueError('decision must precede session opening')
    validate_rule_intervals(rules,[session],[symbol])
    matched=[r for r in rules if r['start']<=session<=r['end']]
    def blocked(reason):return dict(status='BLOCKED',reason_code=reason,qualified_for_real_data=False)
    if not matched:return blocked('dated_rule_missing')
    rule=matched[0]
    if rule['available_at'] is None or instant(rule['available_at'])>opening:
        return blocked('dated_rule_not_known_at_execution')
    if action_state is None:return blocked('corporate_action_state_unknown')
    if action_state:return blocked('corporate_action_requires_review')
    if quantity>owned_quantity:return blocked('quantity_exceeds_owned')
    check=check_limit_order(price=reference_price,quantity=quantity,lot=rule['lot'],
                            table=rule['tick_table'],lower=lower,upper=upper)
    if not check['shape_valid']:return blocked(';'.join(check['reasons']))
    return dict(status='SHAPE_ONLY',reason_code='allocation_and_source_semantics_unverified',
                qualified_for_real_data=False,actual_allocation='unconfirmed')

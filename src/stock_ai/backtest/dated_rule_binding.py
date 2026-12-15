"""Bind dated tick, band and operational-state requirements to market entry."""
import hashlib
import json

from stock_ai.data.jquants_audit import _object
from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.swing_v3_schema import instant


EXPECTED={
    'schema':'stock-ai-market-dated-rule-policy-1',
    'policy_id':'multi_etf_dated_rule_band_state_v1',
    'rule_basis':'certified_symbol_session_or_inclusive_interval',
    'tick_requirement':'certified_dated_tick_table_and_price_rounding',
    'price_band_requirement':'certified_symbol_session_lower_and_upper',
    'trading_state_requirement':'certified_open_or_explicit_halt',
    'restriction_requirement':'certified_unrestricted_or_explicit_restriction',
    'acceptance_requirement':'certified_order_acceptance_state',
    'ohlcv_cannot_prove_operational_state':True,
    'current_general_rule_cannot_prove_historical_session':True,
    'unknown_or_restrictive_action':'stop_without_metrics',
    'qualified_for_real_data':False,
}


def bind_registered_dated_rule_policy(*,raw,sha256,as_of):
    """Require the exact pre-registered fail-closed market-rule contract."""
    if hashlib.sha256(raw).hexdigest()!=sha256:raise ValueError('dated-rule policy SHA-256 mismatch')
    value=json.loads(raw,object_pairs_hook=_object)
    if not isinstance(value,dict) or set(value)!=(set(EXPECTED)|{'registered_at'}):
        raise ValueError('exact dated-rule policy fields required')
    registered=instant(value['registered_at'])
    if registered>instant(as_of):raise ValueError('dated-rule policy registered after audit boundary')
    for key,expected in EXPECTED.items():
        if value[key]!=expected:raise ValueError('dated-rule policy differs from fixed plan')
    return dict(status='REGISTERED_DATED_RULE_POLICY_BOUND_NOT_MARKET_CERTIFIED',
        policy_id=value['policy_id'],sha256=sha256,registered_at=registered.isoformat(),
        certified_tick_required=True,certified_daily_band_required=True,
        certified_operational_state_required=True,unknown_action='stop_without_metrics',
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)


def reconcile_dated_rule_audits(*,binding,tick_audit,rakuten_audit):
    """Inventory all required dimensions without treating OHLCV as rule proof."""
    if (binding.get('status')!='REGISTERED_DATED_RULE_POLICY_BOUND_NOT_MARKET_CERTIFIED'
            or binding.get('qualified_for_real_data') is not False):
        raise ValueError('registered blocked dated-rule binding required')
    ticks=tick_audit.get('rows');prices=rakuten_audit.get('inventory')
    if (tick_audit.get('role')!='partial_tick_provenance_not_execution_authorization'
            or rakuten_audit.get('role')!='rakuten_originals_connected_to_existing_audit_not_quality_certification'
            or tick_audit.get('qualified_for_real_data') is not False
            or rakuten_audit.get('qualified_for_real_data') is not False
            or [r.get('symbol') for r in ticks or []]!=list(CANDIDATES)
            or [r.get('symbol') for r in prices or []]!=list(CANDIDATES)):
        raise ValueError('ordered blocked tick and daily-source audits required')
    rows=[]
    for tick,price in zip(ticks,prices):
        if (tick.get('status')!='BLOCKED' or tick.get('qualified_for_real_data') is not False
                or not isinstance(price.get('fixed_missing_sessions'),list)
                or not isinstance(price.get('warmup_missing_sessions'),list)):
            raise ValueError('unqualified candidate rule inputs required')
        reasons=['dated_tick_table_not_certified','daily_price_band_not_certified',
                 'trading_halt_state_not_certified','restriction_state_not_certified',
                 'order_acceptance_state_not_certified']
        if price['fixed_missing_sessions'] or price['warmup_missing_sessions']:
            reasons.append('raw_session_record_missing')
        rows.append(dict(symbol=tick['symbol'],status='BLOCKED',reason_codes=reasons,
            raw_ohlcv_used_as_operational_evidence=False,qualified_for_real_data=False))
    return dict(status='ALL_BLOCKED',policy_id=binding['policy_id'],inventory=rows,
                dimensions=['dated_tick','daily_price_band','trading_halt','restriction','order_acceptance'],
                qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)


def check_dated_market_condition(*,binding,tick_certified,band_certified,
        trading_state,restriction_state,acceptance_state,operational_state_certified):
    """Rule-shape gate only; it never confirms allocation, cash or PnL."""
    if (binding.get('status')!='REGISTERED_DATED_RULE_POLICY_BOUND_NOT_MARKET_CERTIFIED'
            or binding.get('certified_daily_band_required') is not True):
        raise ValueError('registered dated-rule policy required')
    if any(type(value) is not bool for value in
           (tick_certified,band_certified,operational_state_certified)):
        raise ValueError('explicit certification states required')
    if trading_state not in ('open','halted','unknown'):
        raise ValueError('explicit trading state required')
    if restriction_state not in ('none','restricted','unknown'):
        raise ValueError('explicit restriction state required')
    if acceptance_state not in ('accepting','closed','unknown'):
        raise ValueError('explicit acceptance state required')
    reasons=[]
    if not tick_certified:reasons.append('dated_tick_table_not_certified')
    if not band_certified:reasons.append('daily_price_band_not_certified')
    if not operational_state_certified:reasons.append('operational_state_not_certified')
    if trading_state!='open':reasons.append('trading_state_'+trading_state)
    if restriction_state!='none':reasons.append('restriction_state_'+restriction_state)
    if acceptance_state!='accepting':reasons.append('acceptance_state_'+acceptance_state)
    return dict(status='BLOCKED' if reasons else 'READY_RULE_SHAPE_ONLY',reason_codes=reasons,
        allocation_confirmed=False,cash_mutation_allowed=False,metrics=None,
        qualified_for_real_data=False)

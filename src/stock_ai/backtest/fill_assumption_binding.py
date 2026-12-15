"""Bind the pre-registered fill scenario to the only market-research entry."""
import hashlib
import json

from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import instant


EXPECTED={
    'schema':'stock-ai-market-fill-assumption-1',
    'assumption_id':'multi_etf_daily_auction_full_fill_v1',
    'entry':{
        'decision':'previous_session_close',
        'order':'limit_at_previous_close_101_percent_rounded_down_to_tick',
        'execution_point':'next_session_open',
        'allocation':'full_quantity_if_open_at_or_below_limit'},
    'exit':{'decision':'previous_session_close','execution_point':'next_session_open','allocation':'full_quantity'},
    'terminal':{'decision':'predeclared_before_period','execution_point':'final_session_close','allocation':'full_quantity'},
    'unsupported':['partial_allocation','no_open_or_close_auction_price',
                   'trading_halt_or_special_quote_unverified','order_acceptance_unverified'],
    'unsupported_action':'stop_without_metrics',
    'actual_allocation_verified':False,
    'qualified_for_real_data':False,
}


def bind_registered_fill_assumption(*, raw, sha256, as_of):
    """Require exact fixed semantics; never reinterpret them as observed fills."""
    if hashlib.sha256(raw).hexdigest()!=sha256:raise ValueError('fill assumption SHA-256 mismatch')
    value=json.loads(raw,object_pairs_hook=_object)
    if not isinstance(value,dict) or set(value)!=(set(EXPECTED)|{'registered_at'}):
        raise ValueError('exact fill assumption fields required')
    registered=instant(value['registered_at']);boundary=instant(as_of)
    if registered>boundary:raise ValueError('fill assumption registered after audit boundary')
    for key,expected in EXPECTED.items():
        if value[key]!=expected:raise ValueError('fill assumption differs from fixed research plan')
    return dict(status='REGISTERED_FILL_ASSUMPTION_BOUND_NOT_MARKET_CERTIFIED',
        assumption_id=value['assumption_id'],sha256=sha256,registered_at=registered.isoformat(),
        actual_allocation_verified=False,unsupported_action='stop_without_metrics',
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)

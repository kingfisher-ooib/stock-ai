"""Registered handling for unresolved real-market exits, without order capability."""
import hashlib
import json

from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import instant


EXPECTED={
    'schema':'stock-ai-market-exit-policy-1',
    'policy_id':'multi_etf_unresolved_exit_stop_v1',
    'outcome_source':'explicit_execution_report_only',
    'infer_outcome_from_ohlcv':False,
    'not_filled':'retain_position_and_cash_halt_without_metrics',
    'trading_unavailable':'retain_position_and_cash_halt_without_metrics',
    'allocation_unknown':'retain_position_and_cash_halt_without_metrics',
    'partial_fill':'retain_pre_event_state_halt_without_metrics',
    'terminal_unresolved':'incomplete_not_cash_and_not_profit',
    'replan':'next_observed_close_with_new_instruction_id_only',
    'actual_execution_verified':False,
    'qualified_for_real_data':False,
}


def bind_registered_exit_policy(*,raw,sha256,as_of):
    if hashlib.sha256(raw).hexdigest()!=sha256:raise ValueError('exit policy SHA-256 mismatch')
    value=json.loads(raw,object_pairs_hook=_object)
    if not isinstance(value,dict) or set(value)!=(set(EXPECTED)|{'registered_at'}):
        raise ValueError('exact exit policy fields required')
    registered=instant(value['registered_at'])
    if registered>instant(as_of):raise ValueError('exit policy registered after audit boundary')
    for key,expected in EXPECTED.items():
        if value[key]!=expected:raise ValueError('exit policy differs from fixed research policy')
    return dict(status='REGISTERED_UNRESOLVED_EXIT_POLICY_BOUND_NOT_EXECUTION_EVIDENCE',
        policy_id=value['policy_id'],sha256=sha256,registered_at=registered.isoformat(),
        retain_pre_event_state=True,metrics_on_unresolved=None,actual_execution_verified=False,
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)


def classify_unresolved_exit(*,binding,outcome,requested_quantity,reported_quantity=None):
    """Classify an explicit report; never infer a fill or mutate cash/holdings."""
    if (not isinstance(binding,dict)
            or binding.get('status')!='REGISTERED_UNRESOLVED_EXIT_POLICY_BOUND_NOT_EXECUTION_EVIDENCE'
            or binding.get('retain_pre_event_state') is not True
            or binding.get('qualified_for_real_data') is not False):
        raise ValueError('registered blocked exit policy required')
    if type(requested_quantity) is not int or requested_quantity<=0:
        raise ValueError('positive requested quantity required')
    allowed={'not_filled','trading_unavailable','allocation_unknown','partial_fill'}
    if outcome not in allowed:raise ValueError('unresolved exit outcome required')
    if outcome=='partial_fill':
        if type(reported_quantity) is not int or not 0<reported_quantity<requested_quantity:
            raise ValueError('strict partial quantity required')
    elif reported_quantity is not None:
        raise ValueError('unresolved outcome must not invent allocation')
    return dict(status='HALT_UNRESOLVED_EXIT',outcome=outcome,
        requested_quantity=requested_quantity,reported_quantity=reported_quantity,
        retain_pre_event_position=True,retain_pre_event_cash=True,
        sale_proceeds=None,realized_pnl=None,metrics=None,
        replan='next_observed_close_with_new_instruction_id_only',qualified_for_real_data=False)

"""Bind frozen quantity, dated lot and corporate-action checks to market entry."""
import hashlib
import json

from stock_ai.data.jquants_audit import _object
from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.swing_v3_schema import instant


EXPECTED={
    'schema':'stock-ai-market-quantity-action-policy-1',
    'policy_id':'multi_etf_frozen_quantity_dated_lot_action_v1',
    'quantity_basis':'previous_session_frozen_quantity',
    'opening_price_can_increase_quantity':False,
    'lot_requirement':'certified_dated_lot_and_exact_multiple',
    'corporate_action_requirement':'certified_target_session_state',
    'known_target_session_action':'expire_order_before_cash_mutation',
    'unknown_lot_or_action':'stop_without_metrics',
    'gap_loss_above_budget':'record_not_cancel_or_resize',
    'qualified_for_real_data':False,
}


def bind_registered_quantity_action_policy(*,raw,sha256,as_of):
    if hashlib.sha256(raw).hexdigest()!=sha256:raise ValueError('quantity/action policy SHA-256 mismatch')
    value=json.loads(raw,object_pairs_hook=_object)
    if not isinstance(value,dict) or set(value)!=(set(EXPECTED)|{'registered_at'}):
        raise ValueError('exact quantity/action policy fields required')
    registered=instant(value['registered_at'])
    if registered>instant(as_of):raise ValueError('quantity/action policy registered after audit boundary')
    for key,expected in EXPECTED.items():
        if value[key]!=expected:raise ValueError('quantity/action policy differs from fixed plan')
    return dict(status='REGISTERED_QUANTITY_ACTION_POLICY_BOUND_NOT_MARKET_CERTIFIED',
        policy_id=value['policy_id'],sha256=sha256,registered_at=registered.isoformat(),
        frozen_quantity_required=True,certified_dated_lot_required=True,
        certified_target_action_state_required=True,unknown_action='stop_without_metrics',
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)


def reconcile_quantity_action_audits(*,binding,tick_audit,corporate_audit):
    """Reconcile current market inputs while preserving their blocked status."""
    if (binding.get('status')!='REGISTERED_QUANTITY_ACTION_POLICY_BOUND_NOT_MARKET_CERTIFIED'
            or binding.get('qualified_for_real_data') is not False):
        raise ValueError('registered blocked quantity/action binding required')
    ticks=tick_audit.get('rows');corporate=corporate_audit.get('inventory')
    if (tick_audit.get('role')!='partial_tick_provenance_not_execution_authorization'
            or corporate_audit.get('role')!='partial_corporate_evidence_gap_inventory_not_market_certification'
            or tick_audit.get('qualified_for_real_data') is not False
            or corporate_audit.get('qualified_for_real_data') is not False
            or [r.get('symbol') for r in ticks or []]!=list(CANDIDATES)
            or [r.get('symbol') for r in corporate or []]!=list(CANDIDATES)):
        raise ValueError('ordered blocked lot and action audits required')
    rows=[]
    for tick,action in zip(ticks,corporate):
        if (tick.get('status')!='BLOCKED' or tick.get('qualified_for_real_data') is not False
                or action.get('qualified_for_real_data') is not False):
            raise ValueError('unqualified candidate inputs required')
        missing=action.get('corporate_missing')
        if not isinstance(missing,list) or not missing:raise ValueError('explicit corporate gaps required')
        reasons=['dated_lot_not_certified','corporate_action_history_not_certified_complete']
        if any(code.startswith(('event_lot_','market_switch_')) for code in missing):
            reasons.append('event_lot_or_switch_date_not_independently_verified')
        rows.append(dict(symbol=tick['symbol'],status='BLOCKED',reason_codes=reasons,
                         frozen_quantity_enforced=True,qualified_for_real_data=False))
    return dict(status='ALL_BLOCKED',policy_id=binding['policy_id'],inventory=rows,
                qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)


def check_frozen_quantity_condition(*,binding,frozen_quantity,requested_quantity,lot_size,
                                    lot_certified,action_state,action_certified):
    """Order-shape gate only; no price, allocation, cash or PnL is produced."""
    if (binding.get('status')!='REGISTERED_QUANTITY_ACTION_POLICY_BOUND_NOT_MARKET_CERTIFIED'
            or binding.get('frozen_quantity_required') is not True):
        raise ValueError('registered quantity/action policy required')
    if (type(frozen_quantity) is not int or frozen_quantity<=0 or type(requested_quantity) is not int
            or requested_quantity<=0 or type(lot_size) is not int or lot_size<=0):
        raise ValueError('positive integer quantity and lot required')
    if requested_quantity!=frozen_quantity:raise ValueError('opening information cannot resize frozen quantity')
    if type(lot_certified) is not bool or type(action_certified) is not bool:
        raise ValueError('explicit certification states required')
    if action_state not in ('no_action','known_action','unknown'):
        raise ValueError('explicit target action state required')
    reasons=[]
    if not lot_certified:reasons.append('dated_lot_not_certified')
    if not action_certified or action_state=='unknown':reasons.append('target_action_state_not_certified')
    elif action_state=='known_action':reasons.append('known_target_session_action')
    if frozen_quantity%lot_size:reasons.append('quantity_not_lot_multiple')
    return dict(status='BLOCKED' if reasons else 'READY_SHAPE_ONLY',reason_codes=reasons,
        quantity=frozen_quantity,lot_size=lot_size,cash_mutation_allowed=False,
        execution_confirmed=False,metrics=None,qualified_for_real_data=False)

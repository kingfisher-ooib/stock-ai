"""Bind complete dated corporate/distribution history to market-forward entry."""
import hashlib
import json

from stock_ai.data.jquants_audit import _object
from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.swing_v3_schema import instant


EXPECTED={
    'schema':'stock-ai-market-corporate-distribution-policy-1',
    'policy_id':'multi_etf_dated_corporate_distribution_forward_v1',
    'research_period_start':'2024-01-04',
    'research_period_end':'2026-11-13',
    'history_requirement':'certified_complete_for_symbol_and_research_period',
    'lot_requirement':'certified_dated_before_and_after',
    'action_requirement':'certified_effective_and_market_switch_dates',
    'distribution_requirement':'certified_ex_record_payment_amount_and_unit_basis',
    'point_in_time_requirement':'certified_available_before_each_decision',
    'paper_cash_requirement':'registered_reinvestment_date_not_account_receipt_inference',
    'forward_checkpoint':'required_before_rights_cash_or_quantity_mutation',
    'unknown_or_incomplete_action':'stop_without_state_mutation_or_metrics',
    'absence_of_event_is_not_no_event':True,
    'qualified_for_real_data':False,
}


def bind_registered_corporate_distribution_policy(*,raw,sha256,as_of):
    if hashlib.sha256(raw).hexdigest()!=sha256:
        raise ValueError('corporate/distribution policy SHA-256 mismatch')
    value=json.loads(raw,object_pairs_hook=_object)
    if not isinstance(value,dict) or set(value)!=(set(EXPECTED)|{'registered_at'}):
        raise ValueError('exact corporate/distribution policy fields required')
    registered=instant(value['registered_at'])
    if registered>instant(as_of):raise ValueError('corporate/distribution policy registered after audit boundary')
    for key,expected in EXPECTED.items():
        if value[key]!=expected:raise ValueError('corporate/distribution policy differs from fixed plan')
    return dict(status='REGISTERED_CORPORATE_DISTRIBUTION_POLICY_BOUND_NOT_MARKET_CERTIFIED',
        policy_id=value['policy_id'],sha256=sha256,registered_at=registered.isoformat(),
        complete_history_required=True,forward_checkpoint_required=True,
        research_period_start=value['research_period_start'],research_period_end=value['research_period_end'],
        unknown_action='stop_without_state_mutation_or_metrics',qualified_for_real_data=False,
        authorized_runs=0,pnl_runs=0)


def reconcile_corporate_distribution_history(*,binding,corporate_audit):
    """Reconcile every candidate against the complete-history requirements."""
    if (binding.get('status')!='REGISTERED_CORPORATE_DISTRIBUTION_POLICY_BOUND_NOT_MARKET_CERTIFIED'
            or binding.get('qualified_for_real_data') is not False):
        raise ValueError('registered blocked corporate/distribution binding required')
    rows=corporate_audit.get('inventory')
    if (corporate_audit.get('role')!='partial_corporate_evidence_gap_inventory_not_market_certification'
            or corporate_audit.get('qualified_for_real_data') is not False
            or corporate_audit.get('pnl_runs')!=0
            or [row.get('symbol') for row in rows or []]!=list(CANDIDATES)):
        raise ValueError('ordered blocked corporate evidence audit required')
    result=[]
    for row in rows:
        missing=row.get('corporate_missing');event_gaps=row.get('event_gaps')
        if (not isinstance(missing,list) or not missing or not isinstance(event_gaps,dict)
                or type(row.get('known_distribution_rows')) is not int
                or row['known_distribution_rows']<0 or row.get('qualified_for_real_data') is not False):
            raise ValueError('explicit unqualified corporate history gaps required')
        reasons=['corporate_history_not_certified_complete','distribution_history_not_certified_complete',
                 'dated_lot_and_action_transition_not_certified','distribution_dates_amount_units_not_certified',
                 'point_in_time_and_paper_cash_date_not_certified']
        result.append(dict(symbol=row['symbol'],status='BLOCKED',known_distribution_rows=row['known_distribution_rows'],
            reason_codes=reasons,absence_treated_as_no_event=False,qualified_for_real_data=False))
    return dict(status='ALL_BLOCKED',policy_id=binding['policy_id'],inventory=result,
        research_period=dict(start=binding['research_period_start'],end=binding['research_period_end']),
        complete_period_history_certified=False,
        requirements=['complete_history','dated_lot_action','distribution_dates_amount_units',
                      'point_in_time','paper_cash_date'],
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)


def build_market_forward_corporate_checkpoint(*,binding,reconciliation):
    """Create the mandatory pre-mutation handoff for a future market forward."""
    if (binding.get('status')!='REGISTERED_CORPORATE_DISTRIBUTION_POLICY_BOUND_NOT_MARKET_CERTIFIED'
            or reconciliation.get('policy_id')!=binding.get('policy_id')
            or reconciliation.get('status')!='ALL_BLOCKED'
            or [row.get('symbol') for row in reconciliation.get('inventory',[])]!=list(CANDIDATES)
            or any(row.get('status')!='BLOCKED' for row in reconciliation.get('inventory',[]))):
        raise ValueError('blocked complete-history reconciliation required')
    return dict(status='FORWARD_START_BLOCKED',policy_id=binding['policy_id'],
        checkpoint='before_rights_cash_or_quantity_mutation',blocked_symbols=list(CANDIDATES),
        state_mutations=0,authorized_runs=0,pnl_runs=0,metrics=None,qualified_for_real_data=False)


def check_certified_corporate_event(*,binding,history_certified,event_state,
        lot_transition_certified,distribution_terms_certified,available_at_decision,
        paper_cash_date_certified):
    """Event-shape check only; success still cannot mutate a portfolio."""
    if (binding.get('status')!='REGISTERED_CORPORATE_DISTRIBUTION_POLICY_BOUND_NOT_MARKET_CERTIFIED'
            or binding.get('forward_checkpoint_required') is not True):
        raise ValueError('registered corporate/distribution policy required')
    flags=(history_certified,lot_transition_certified,distribution_terms_certified,
           available_at_decision,paper_cash_date_certified)
    if any(type(value) is not bool for value in flags):raise ValueError('explicit certification states required')
    if event_state not in ('no_event','action','distribution','action_and_distribution','unknown'):
        raise ValueError('explicit corporate event state required')
    reasons=[]
    names=('history_not_certified','lot_transition_not_certified','distribution_terms_not_certified',
           'event_not_available_at_decision','paper_cash_date_not_certified')
    reasons.extend(name for value,name in zip(flags,names) if not value)
    if event_state=='unknown':reasons.append('event_state_unknown')
    return dict(status='BLOCKED' if reasons else 'READY_EVENT_SHAPE_ONLY',event_state=event_state,
        reason_codes=reasons,state_mutation_allowed=False,metrics=None,qualified_for_real_data=False)

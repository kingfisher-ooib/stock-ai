"""Inventory declared gaps in pinned partial evidence; never certify completeness."""
from decimal import Decimal
from fractions import Fraction
from datetime import date
from collections import Counter
import json
import re
from pathlib import Path

from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes


def inventory_corporate_gaps(*,root,distribution_path,distribution_sha256,action_path,action_sha256,as_of,
                             cash_basis='observed_account'):
    if cash_basis not in ('observed_account','paper_reinvestment'):raise ValueError('invalid cash basis')
    root=Path(root).resolve();boundary=timestamp(as_of)
    def read(path,digest):
        path=(root/Path(path)).resolve()
        if not path.is_relative_to(root):raise ValueError('evidence path outside repository')
        return json.loads(verified_bytes(path,digest),object_pairs_hook=_object)
    distributions=read(distribution_path,distribution_sha256);actions=read(action_path,action_sha256)
    if (distributions.get('role')!='partial_multiyear_distribution_evidence_not_trade_input'
            or actions.get('role')!='partial_corporate_action_evidence_not_backtest_input'
            or distributions.get('qualified_for_backtest') is not False or actions.get('no_pnl') is not True):
        raise ValueError('partial evidence roles required')
    if timestamp(distributions['recorded_at'])>boundary or timestamp(actions['created_at'])>boundary:
        raise ValueError('evidence recorded after as-of')
    rows=distributions['rows'];events=set();groups={s:[] for s in CANDIDATES}
    if not isinstance(rows,list):raise ValueError('distribution rows required')
    for r in rows:
        symbol=r['symbol'];period=r['period_label'];key=(symbol,period)
        if (not isinstance(symbol,str) or symbol not in groups or not isinstance(period,str)
                or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])',period) or key in events):
            raise ValueError('duplicate, unknown or invalid distribution event')
        events.add(key)
        if r.get('qualified_for_backtest') is not False:raise ValueError('unqualified evidence only')
        values=[r.get(k) for k in ('quoted_amount_yen','quoted_units','yen_per_unit_at_event')]
        if any(not isinstance(v,str) or len(v)>64 or not re.fullmatch(r'(0|[1-9][0-9]*)(\.[0-9]+)?',v) for v in values):
            raise ValueError('explicit decimal strings required')
        amount,units,per_unit=(Fraction(Decimal(v)) for v in values)
        if units<=0 or units.denominator!=1 or amount!=per_unit*units:
            raise ValueError('distribution amount and units do not reconcile')
        for field in ('ex_date','record_date','payment_start_date'):
            value=r.get(field)
            if value is not None:
                if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:
                    raise ValueError('canonical event date required')
        missing=[]
        if not r.get('ex_date'):missing.append('ex_date_unconfirmed')
        else:
            missing.append('ex_date_actual_not_independently_confirmed')
        if not r.get('record_date') or not (r.get('record_date_directly_reported') is True or r.get('record_date_definition_supported') is True):
            missing.append('record_date_unconfirmed')
        else:missing.append('record_date_not_independently_verified')
        for field,absent,declared in (
                ('known_at','historical_amount_availability_unconfirmed','historical_amount_availability_not_independently_verified'),
                ('cash_available_at','account_cash_available_at_unconfirmed','account_cash_available_at_not_independently_verified')):
            value=r.get(field)
            if value is None:
                if field!='cash_available_at' or cash_basis=='observed_account':missing.append(absent)
            else:
                if not isinstance(value,str) or timestamp(value)>boundary:
                    raise ValueError('invalid or future declared evidence timestamp')
                if field!='cash_available_at' or cash_basis=='observed_account':missing.append(declared)
        if cash_basis=='paper_reinvestment':missing.append('paper_reinvestment_assumption_unverified')
        if not r.get('payment_start_date'):missing.append('payment_start_date_unconfirmed')
        else:missing.append('payment_start_date_not_independently_verified')
        groups[symbol].append(dict(period_label=period,missing=missing,qualified_for_real_data=False))
    action_map={}
    for r in actions['rows']:
        symbol=r['symbol']
        if symbol not in groups or symbol in action_map:raise ValueError('duplicate or unknown action symbol')
        action_map[symbol]=r
    if set(action_map)!=set(CANDIDATES):raise ValueError('five action candidate rows required')
    inventory=[]
    for symbol in CANDIDATES:
        action=action_map[symbol];missing=['distribution_history_not_certified_complete']
        missing.append('action_history_not_certified_complete')
        if action.get('lot_before') is None or action.get('lot_after') is None:missing.append('event_lot_before_after_unconfirmed')
        else:missing.append('event_lot_before_after_not_independently_verified')
        if action.get('market_price_switch_date') is None:missing.append('market_switch_date_unconfirmed_or_no_event_evidence')
        else:missing.append('market_switch_date_not_independently_verified')
        event_gaps=Counter(code for event in groups[symbol] for code in event['missing'])
        inventory.append(dict(symbol=symbol,known_distribution_rows=len(groups[symbol]),
             event_gaps=dict(sorted(event_gaps.items())),corporate_missing=missing,
             events=groups[symbol],qualified_for_real_data=False))
    result=dict(role='partial_corporate_evidence_gap_inventory_not_market_certification',as_of=boundary.isoformat(),
        distribution_sha256=distribution_sha256,action_sha256=action_sha256,inventory=inventory,
        qualified_for_real_data=False,pnl_runs=0,limitations=[
            'Event list is incomplete; absence of an event is not proof of no corporate action',
            'Ledger hashes and declared flags do not independently authenticate source contents or PIT',
            'Scheduled payment is not confirmed account cash availability'])
    if cash_basis=='paper_reinvestment':result['cash_basis']='paper_reinvestment'
    return result

"""Synthetic structural audit for lot and split unit-basis intervals.

No source is authenticated; this is not a real-market eligibility gate.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
import re


def _day(value):
    if not isinstance(value,str):raise ValueError('ISO date required')
    result=date.fromisoformat(value)
    if result.isoformat()!=value:raise ValueError('canonical date required')
    return value


def audit_synthetic_corporate_intervals(*, sessions, symbols, intervals, splits, synthetic):
    if synthetic is not True:raise ValueError('synthetic declarations only')
    if not isinstance(sessions,list) or not sessions:raise ValueError('sessions required')
    for value in sessions:_day(value)
    if sessions!=sorted(set(sessions)):raise ValueError('sessions must be unique and sorted')
    if (not isinstance(symbols,list) or not symbols or any(not isinstance(s,str) or not s for s in symbols)
            or len(set(symbols))!=len(symbols)):
        raise ValueError('unique symbols required')
    if not isinstance(intervals,list) or not isinstance(splits,list):raise ValueError('lists required')
    grouped={s:[] for s in symbols}
    for row in intervals:
        if (not isinstance(row,dict) or set(row)!={'symbol','start','end','unit_basis','lot'}
                or row['symbol'] not in grouped or not isinstance(row['unit_basis'],str)
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',row['unit_basis'])
                or type(row['lot']) is not int or row['lot']<=0):raise ValueError('invalid interval')
        _day(row['start']);_day(row['end'])
        if row['start']>row['end']:raise ValueError('reversed interval')
        grouped[row['symbol']].append(row)
    split_map={}
    for row in splits:
        if (not isinstance(row,dict) or set(row)!={'symbol','market_switch_session','from_basis','to_basis','ratio_new_per_old'}
                or row['symbol'] not in grouped):raise ValueError('invalid split')
        _day(row['market_switch_session']);key=(row['symbol'],row['market_switch_session'])
        if key in split_map or key[1] not in sessions:raise ValueError('duplicate or unlisted split session')
        if (not isinstance(row['from_basis'],str) or not isinstance(row['to_basis'],str)
                or row['from_basis']==row['to_basis']):raise ValueError('distinct split bases required')
        if not isinstance(row['ratio_new_per_old'],str):raise ValueError('explicit decimal ratio required')
        try:ratio=Decimal(row['ratio_new_per_old'])
        except InvalidOperation:raise ValueError('invalid split ratio') from None
        if not ratio.is_finite() or ratio<=0:raise ValueError('positive split ratio required')
        split_map[key]=row
    findings=[];consumed=set()
    for symbol in symbols:
        ordered=sorted(grouped[symbol],key=lambda r:r['start'])
        if any(b['start']<=a['end'] for a,b in zip(ordered,ordered[1:])):
            raise ValueError('overlapping inclusive intervals')
        active=[next((r for r in ordered if r['start']<=d<=r['end']),None) for d in sessions]
        missing=[d for d,r in zip(sessions,active) if r is None]
        for i in range(1,len(sessions)):
            before,after=active[i-1],active[i];key=(symbol,sessions[i]);event=split_map.get(key)
            if before is None or after is None:
                if event:findings.append(dict(symbol=symbol,session=key[1],reason='split_adjacent_basis_unknown'))
                if event:consumed.add(key)
                continue
            if before['unit_basis']!=after['unit_basis']:
                if event is None:findings.append(dict(symbol=symbol,session=key[1],reason='split_transition_missing'))
                elif (event['from_basis'],event['to_basis'])!=(before['unit_basis'],after['unit_basis']):
                    findings.append(dict(symbol=symbol,session=key[1],reason='split_basis_mismatch'));consumed.add(key)
                else:consumed.add(key)
            elif event:
                findings.append(dict(symbol=symbol,session=key[1],reason='split_without_basis_change'));consumed.add(key)
        findings.extend(dict(symbol=symbol,session=d,reason='lot_or_basis_interval_missing') for d in missing)
    for symbol,session in sorted(set(split_map)-consumed):
        findings.append(dict(symbol=symbol,session=session,reason='split_prior_basis_unknown'))
    return dict(status='BLOCKED_FOR_REAL_MARKET',findings=findings,synthetic=True,
                source_semantics_verified=False,distribution_cash_audited=False,qualified_for_real_data=False,pnl_runs=0)

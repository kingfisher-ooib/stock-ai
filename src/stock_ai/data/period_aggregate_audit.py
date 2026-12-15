"""Retrospective full-period aggregate checks without certifying daily bars."""
from collections import Counter
from decimal import Decimal
import hashlib
import json

from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf_monthly_audit import compare_segment
from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.swing_v3_schema import instant


def bind_period_aggregate_audit(*,raw,sha256,as_of,expected_hashes):
    """Validate a pinned blocked diagnostic for use by the fail-closed gate."""
    if hashlib.sha256(raw).hexdigest()!=sha256:raise ValueError('period aggregate audit SHA-256 mismatch')
    value=json.loads(raw,object_pairs_hook=_object)
    if (not isinstance(value,dict)
            or value.get('role')!='full_period_monthly_aggregate_diagnostic_not_daily_certification'
            or value.get('fixed_period')!=['2024-01-04','2026-11-13']
            or value.get('qualified_for_real_data') is not False
            or value.get('authorized_runs')!=0 or value.get('pnl_runs')!=0
            or instant(value.get('as_of'))>instant(as_of)):
        raise ValueError('blocked fixed-period aggregate audit required')
    for field,expected in expected_hashes.items():
        if value.get(field)!=expected:raise ValueError('period aggregate input hash mismatch')
    inventory=value.get('inventory');secondary=value.get('secondary_daily_audit')
    if ([row.get('symbol') for row in inventory or []]!=list(CANDIDATES)
            or any(row.get('qualified_for_real_data') is not False
                   or row.get('daily_bar_values_independently_verified') is not False
                   or row.get('exceptional_or_intraday_halts_verified') is not False for row in inventory)
            or not isinstance(secondary,dict)
            or secondary.get('role')!='full_period_secondary_daily_diagnostic_not_independent_certification'
            or secondary.get('qualified_for_real_data') is not False
            or secondary.get('authorized_runs')!=0 or secondary.get('pnl_runs')!=0):
        raise ValueError('unqualified candidate aggregate inventory required')
    expected_rows=[(symbol,period) for symbol in CANDIDATES
                   for period in ('development','validation','seen_reference')]
    rows=secondary.get('inventory')
    if ([(row.get('symbol'),row.get('period')) for row in rows or []]!=expected_rows
            or any(row.get('daily_values_independently_certified') is not False for row in rows)):
        raise ValueError('ordered unqualified secondary daily inventory required')
    differences={row['symbol']:row['aggregate_differences'] for row in inventory}
    return dict(status='PERIOD_AGGREGATE_AUDIT_BOUND_BLOCKED',sha256=sha256,
        fixed_period=value['fixed_period'],aggregate_differences=differences,
        daily_values_independently_certified=False,exceptional_or_intraday_halts_verified=False,
        final_partial_month_independent_aggregate=False,qualified_for_real_data=False,
        authorized_runs=0,pnl_runs=0)


def audit_secondary_daily_comparison(*,calendar_sessions,daily_rows,secondary_rows,periods,
                                     price_tolerance='0.02'):
    """Compare every fixed day to an untrusted secondary source diagnostically."""
    if (not isinstance(periods,dict) or not periods
            or any(not isinstance(value,list) or len(value)!=2 or value[0]>value[1]
                   for value in periods.values())):
        raise ValueError('fixed period mapping required')
    expected={(symbol,day) for symbol in CANDIDATES for day in calendar_sessions}
    def index(rows,label):
        result={}
        for row in rows:
            key=(row.get('symbol'),row.get('date'))
            if key not in expected or key in result:raise ValueError(f'unique fixed {label} rows required')
            result[key]=row
        if set(result)!=expected:raise ValueError(f'complete fixed {label} rows required')
        return result
    primary=index(daily_rows,'primary');secondary=index(secondary_rows,'secondary')
    tolerance=Decimal(price_tolerance);details=[];summary=[]
    for symbol in CANDIDATES:
        for period,(start,end) in periods.items():
            days=[day for day in calendar_sessions if start<=day<=end]
            counts=Counter();fields=Counter();missing=[];differences=[]
            for day in days:
                left=primary[(symbol,day)];right=secondary[(symbol,day)]
                absent=[name for name in ('open','high','low','close','volume')
                        if right.get(name) is None]
                if absent:
                    counts['MISSING_VALUES']+=1;missing.append(dict(date=day,fields=absent));continue
                changed=[]
                for name in ('open','high','low','close'):
                    if abs(Decimal(str(left['ohlc'][name]))-Decimal(str(right[name])))>tolerance:
                        changed.append(name);fields[name]+=1
                if Decimal(str(left['volume']))!=Decimal(str(right['volume'])):
                    changed.append('volume');fields['volume']+=1
                if changed:
                    counts['DIFFERENCES']+=1;differences.append(dict(date=day,fields=changed))
                else:counts['MATCH']+=1
            summary.append(dict(symbol=symbol,period=period,start=start,end=end,expected_sessions=len(days),
                matches=counts['MATCH'],differences=counts['DIFFERENCES'],missing_values=counts['MISSING_VALUES'],
                differing_field_counts={name:fields[name] for name in ('open','high','low','close','volume')},
                missing=missing,difference_dates=differences,daily_values_independently_certified=False))
    return dict(role='full_period_secondary_daily_diagnostic_not_independent_certification',
        price_tolerance=price_tolerance,inventory=summary,
        limitations=['Secondary source is explicitly untrusted and may share upstream exchange data',
                     'Agreement does not establish publication time, adjustment basis, venue or volume scope',
                     'Missing or differing values are not filled or corrected'],
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)


def audit_period_aggregates(*,calendar_sessions,daily_rows,monthly_segments,
                            independent_month_end='2026-10'):
    if (not isinstance(calendar_sessions,list) or not calendar_sessions
            or calendar_sessions!=sorted(set(calendar_sessions))):
        raise ValueError('ordered fixed calendar required')
    if not isinstance(daily_rows,list) or not isinstance(monthly_segments,list):
        raise ValueError('daily rows and monthly segments required')
    expected={(symbol,day) for symbol in CANDIDATES for day in calendar_sessions}
    indexed={}
    for row in daily_rows:
        key=(row.get('symbol'),row.get('date'))
        if (key not in expected or key in indexed or row.get('status')!='raw_ohlcv_available'
                or not isinstance(row.get('ohlc'),dict) or row.get('volume') is None):
            raise ValueError('unique fixed-period raw daily rows required')
        indexed[key]=row
    if set(indexed)!=expected:raise ValueError('complete fixed-period raw daily rows required')
    first_month=calendar_sessions[0][:7];last_independent=independent_month_end
    expected_months=sorted({day[:7] for day in calendar_sessions
                            if first_month<=day[:7]<=last_independent})
    segments={symbol:[] for symbol in CANDIDATES};seen=set()
    for segment in monthly_segments:
        key=(segment.get('symbol'),segment.get('year_month'),segment.get('first_date'),segment.get('last_date'))
        if (segment.get('symbol') not in segments or key in seen
                or segment.get('year_month')!=segment.get('first_date','')[:7].replace('-','')
                or segment.get('year_month')!=segment.get('last_date','')[:7].replace('-','')):
            raise ValueError('unique candidate monthly segments required')
        seen.add(key);segments[segment['symbol']].append(segment)
    rows=[];counts=Counter()
    daily=list(indexed.values())
    for symbol in CANDIDATES:
        months={segment['year_month'][:4]+'-'+segment['year_month'][4:]
                for segment in segments[symbol]}
        if months!=set(expected_months):raise ValueError('complete independent monthly source range required')
        for segment in sorted(segments[symbol],key=lambda x:(x['first_date'],x['last_date'])):
            result=compare_segment(segment,calendar_sessions,daily)
            counts[(symbol,result['status'])]+=1
            rows.append(dict(symbol=symbol,year_month=segment['year_month'],
                first_date=segment['first_date'],last_date=segment['last_date'],**result))
    inventory=[]
    final_days=[day for day in calendar_sessions if day[:7]>last_independent]
    for symbol in CANDIDATES:
        symbol_rows=[row for row in rows if row['symbol']==symbol]
        inventory.append(dict(symbol=symbol,
            independent_monthly_segments=len(symbol_rows),
            aggregate_matches=sum(row['status']=='AGGREGATES_MATCH' for row in symbol_rows),
            aggregate_differences=sum(row['status']=='DIFFERENCES' for row in symbol_rows),
            incomplete_segments=sum(row['status'].startswith('INCOMPLETE') for row in symbol_rows),
            independent_aggregate_period=[calendar_sessions[0],
                max(row['last_date'] for row in symbol_rows)],
            final_partial_period_unverified=([final_days[0],final_days[-1]] if final_days else None),
            full_session_bar_presence_matches_general_calendar=True,
            exceptional_or_intraday_halts_verified=False,
            daily_bar_values_independently_verified=False,
            qualified_for_real_data=False))
    return dict(role='full_period_monthly_aggregate_diagnostic_not_daily_certification',
        fixed_period=[calendar_sessions[0],calendar_sessions[-1]],
        independent_month_end=independent_month_end,inventory=inventory,segments=rows,
        status_counts={symbol:{status:counts[(symbol,status)] for status in
            ('AGGREGATES_MATCH','DIFFERENCES','INCOMPLETE_CALENDAR','INCOMPLETE_DAILY_DATA')}
            for symbol in CANDIDATES},
        limitations=['Monthly OHLC extrema, total volume and days traded do not verify every daily value',
                     'Final partial month has no comparable monthly aggregate',
                     'General-calendar bar presence does not verify exceptional or intraday halts',
                     'Volume aggregation scope differences remain unresolved'],
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)

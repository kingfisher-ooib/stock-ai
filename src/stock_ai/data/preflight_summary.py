"""Conservative aggregation of blocked market evidence, never a release gate."""
from stock_ai.data.official_inventory import CANDIDATES

REQUIRED=('ohlcv_warmup','calendar','lot_history','corporate_actions','distribution',
          'point_in_time','cash_availability','execution_cost','execution_fill','execution_exit','capital_quantity',
          'registration','execution_rules')


def summarize_blocked_checks(checks):
    """Require every candidate/category; unverified caller claims cannot pass.

    Input is a set of BLOCKED diagnostics, not a trusted certification API.
    Missing diagnostics remain explicitly blocked and excluded before evaluation.
    """
    if not isinstance(checks,list):raise ValueError('diagnostic list required')
    indexed={}
    for c in checks:
        if (not isinstance(c,dict) or set(c)!={'symbol','category','status','reason_code'}
                or c['symbol'] not in CANDIDATES or c['category'] not in REQUIRED
                or c['status']!='BLOCKED' or not isinstance(c['reason_code'],str)
                or not c['reason_code'].strip()):
            raise ValueError('only explicit blocked diagnostics accepted')
        key=(c['symbol'],c['category'])
        if key in indexed:raise ValueError('duplicate candidate/category diagnostic')
        indexed[key]=c['reason_code']
    rows=[]
    for symbol in CANDIDATES:
        findings=[dict(category=category,status='BLOCKED',
                       reason_code=indexed.get((symbol,category),'diagnostic_missing'))
                  for category in REQUIRED]
        rows.append(dict(symbol=symbol,status='EXCLUDED',findings=findings,
                         metrics=None,qualified_for_real_data=False))
    return dict(role='blocked_preflight_summary_not_market_authorization',inventory=rows,
                status='ALL_EXCLUDED',authorized_runs=0,pnl_runs=0,metrics=None,
                qualified_for_real_data=False)


def execution_cost_diagnostics(symbol, audit):
    """Translate a blocked cost audit without promoting it to eligibility."""
    if symbol not in CANDIDATES or not isinstance(audit,dict):
        raise ValueError('candidate and cost audit required')
    if (audit.get('status')!='BLOCKED' or audit.get('qualified_for_real_data') is not False
            or audit.get('realized_cost_verified') is not False
            or audit.get('actual_allocation')!='unconfirmed'):
        raise ValueError('unqualified blocked cost audit required')
    reasons=audit.get('reasons')
    if (not isinstance(reasons,list) or not reasons
            or any(not isinstance(r,str) or not r.strip() for r in reasons)):
        raise ValueError('explicit cost audit reasons required')
    return dict(symbol=symbol,category='execution_cost',status='BLOCKED',
                reason_code=';'.join(reasons))


def execution_rule_diagnostics(audit):
    """Carry rule gaps and restrictions into the fixed exclusion summary."""
    if (not isinstance(audit,dict) or audit.get('role')!='execution_schedule_diagnostic_not_market_authorization'
            or audit.get('status')!='BLOCKED' or audit.get('qualified_for_real_data') is not False
            or audit.get('pnl_runs')!=0 or not isinstance(audit.get('inventory'),list)):
        raise ValueError('blocked execution schedule audit required')
    grouped={}
    for row in audit['inventory']:
        if (not isinstance(row,dict) or row.get('symbol') not in CANDIDATES
                or row.get('status')!='BLOCKED' or row.get('qualified_for_real_data') is not False
                or not isinstance(row.get('reason_codes'),list) or not row['reason_codes']
                or any(not isinstance(r,str) or not r.strip() for r in row['reason_codes'])):
            raise ValueError('blocked execution rule findings required')
        grouped.setdefault(row['symbol'],set()).update(row['reason_codes'])
    def compact(reasons):
        labels={'evidence_unverified'}
        if any('missing' in r or 'unknown' in r for r in reasons):labels.add('missing_or_unknown')
        if any('unavailable_at_decision' in r for r in reasons):labels.add('not_available_at_decision')
        if any(r.endswith(('_halted','_restricted','_closed')) for r in reasons):labels.add('restricted_or_closed')
        return ';'.join(sorted(labels))
    return [dict(symbol=s,category='execution_rules',status='BLOCKED',reason_code=compact(grouped[s]))
            for s in CANDIDATES if s in grouped]


def synthetic_coverage_diagnostics(audit):
    """Use synthetic coverage only to explain exclusion, never eligibility."""
    if (not isinstance(audit,dict) or audit.get('role')!='synthetic_session_coverage_not_market_authorization'
            or audit.get('qualified_for_real_data') is not False or audit.get('pnl_runs')!=0
            or not isinstance(audit.get('inventory'),list)):
        raise ValueError('blocked synthetic coverage required')
    grouped={}
    for row in audit['inventory']:
        if (not isinstance(row,dict) or row.get('symbol') not in CANDIDATES or row['symbol'] in grouped
                or row.get('status')!='BLOCKED' or row.get('qualified_for_real_data') is not False
                or not isinstance(row.get('periods'),dict) or not row['periods']):
            raise ValueError('blocked candidate periods required')
        reasons={'synthetic_sources_unverified'}
        for period in row['periods'].values():
            if not isinstance(period,dict) or set(period)!={'warmup','fixed'}:
                raise ValueError('warmup and fixed sessions required')
            for label in ('warmup','fixed'):
                if not isinstance(period[label],list) or not period[label]:raise ValueError('sessions required')
                for day in period[label]:
                    if not isinstance(day,dict) or day.get('price_status') not in ('raw_ohlcv','provider_no_trade','missing_record'):
                        raise ValueError('known price status required')
                    if day['price_status']!='raw_ohlcv':reasons.add(label+'_unpriced')
                    if day.get('halt_status')=='declared_full_session_halt':reasons.add('halt_requires_review')
                    elif day.get('halt_status')!='unconfirmed':raise ValueError('known halt status required')
        grouped[row['symbol']]=reasons
    return [dict(symbol=s,category='ohlcv_warmup',status='BLOCKED',reason_code=';'.join(sorted(grouped[s])))
            for s in CANDIDATES if s in grouped]


def synthetic_corporate_diagnostics(audit):
    """Map synthetic corporate facts into blocked preflight categories."""
    if (not isinstance(audit,dict)
            or audit.get('role')!='synthetic_corporate_event_diagnostic_not_market_authorization'
            or audit.get('status')!='BLOCKED' or audit.get('qualified_for_real_data') is not False
            or audit.get('pnl_runs')!=0 or not isinstance(audit.get('events'),list)
            or not isinstance(audit.get('symbols'),list) or not audit['symbols']
            or any(s not in CANDIDATES for s in audit['symbols'])
            or len(set(audit['symbols']))!=len(audit['symbols'])):
        raise ValueError('blocked candidate corporate audit required')
    grouped={s:[] for s in audit['symbols']}
    for event in audit['events']:
        if (not isinstance(event,dict) or event.get('symbol') not in grouped
                or event.get('amount_status') not in ('unconfirmed','unit_conversion_unknown','declared')
                or event.get('cash_status') not in ('unconfirmed','schedule_only_not_cash',
                                                      'not_yet_available','synthetic_account_receipt_declared')):
            raise ValueError('invalid corporate event diagnostic')
        grouped[event['symbol']].append(event)
    result=[]
    for symbol in CANDIDATES:
        if symbol not in grouped:continue
        events=grouped[symbol]
        for category in ('corporate_actions','distribution','cash_availability'):
            reasons={'synthetic_source_unverified'}
            if category=='distribution' and any(e['amount_status']!='declared' for e in events):
                reasons.add('amount_or_unit_conversion_unconfirmed')
            if category=='cash_availability' and any(e['cash_status']!='synthetic_account_receipt_declared' for e in events):
                reasons.add('account_cash_unconfirmed_or_unavailable')
            result.append(dict(symbol=symbol,category=category,status='BLOCKED',reason_code=';'.join(sorted(reasons))))
    return result

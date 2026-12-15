"""Check explicit dated market rule intervals without certifying their sources."""
from datetime import date, datetime, time, timezone

from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.market_rules import positive_decimal
from stock_ai.data.swing_v3_schema import instant


def _date(value):
    if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:
        raise ValueError('canonical date required')
    return value


def validate_rule_intervals(rules, sessions, symbols):
    """Detect gaps, overlaps and missing evidence for caller-supplied sessions.

    No PASS or market eligibility is returned; source content and PIT remain to
    be audited independently. All intervals have inclusive endpoints.
    """
    if not isinstance(rules,list) or not isinstance(sessions,list) or not isinstance(symbols,list):
        raise ValueError('lists required')
    if not symbols or len(set(symbols))!=len(symbols) or any(s not in CANDIDATES for s in symbols):
        raise ValueError('unique candidate symbols required')
    if not sessions or sessions!=sorted(set(sessions)):
        raise ValueError('unique ordered sessions required')
    for day in sessions:_date(day)
    grouped={s:[] for s in symbols}
    for r in rules:
        fields={'symbol','start','end','lot','tick_table','source_id','available_at'}
        if not isinstance(r,dict) or set(r)!=fields or r['symbol'] not in grouped:
            raise ValueError('invalid rule fields or symbol')
        start,end=_date(r['start']),_date(r['end'])
        if start>end or type(r['lot']) is not int or r['lot']<=0:
            raise ValueError('invalid interval or lot')
        if r['tick_table'] not in ('topix500','etf_one_unit','other'):
            raise ValueError('recognized tick table required')
        if not isinstance(r['source_id'],str) or not r['source_id'].strip():
            raise ValueError('source required')
        if r['available_at'] is not None:
            from stock_ai.data.swing_v3_schema import instant
            instant(r['available_at'])
        grouped[r['symbol']].append(r)
    out=[]
    for symbol in symbols:
        records=sorted(grouped[symbol],key=lambda r:r['start'])
        for prior,current in zip(records,records[1:]):
            if current['start']<=prior['end']:raise ValueError('overlapping rule intervals')
        missing=[d for d in sessions if not any(r['start']<=d<=r['end'] for r in records)]
        unknown_time=sum(r['available_at'] is None for r in records)
        out.append(dict(symbol=symbol,missing_sessions=missing,unconfirmed_availability_intervals=unknown_time,
                        status='BLOCKED',reason_code='rule_evidence_semantics_unverified'))
    return dict(inventory=out,status='BLOCKED',qualified_for_real_data=False,pnl_runs=0)


def audit_execution_schedule(*, rules, sessions, symbols, daily_evidence, decision_at):
    """Inventory dated execution evidence without certifying its semantics.

    Each daily record is a declaration, not proof of an exchange rule or fill.
    Missing, late and explicitly restrictive states remain separately visible.
    """
    interval_audit=validate_rule_intervals(rules,sessions,symbols)
    cutoff=instant(decision_at)
    if any(cutoff>=datetime.combine(date.fromisoformat(day),time(0),timezone.utc) for day in sessions):
        raise ValueError('decision must precede each session opening')
    if not isinstance(daily_evidence,list):raise ValueError('daily evidence list required')
    fields={'symbol','session','market','lower','upper','band_source_id','band_available_at',
            'trading_state','restriction_state','acceptance_state','operational_source_id',
            'operational_available_at'}
    daily={}
    for record in daily_evidence:
        if not isinstance(record,dict) or set(record)!=fields:
            raise ValueError('exact execution evidence fields required')
        key=(record['symbol'],record['session'])
        if key[0] not in symbols or key[1] not in sessions or key in daily:
            raise ValueError('duplicate or outside execution evidence')
        if record['market'] not in (None,'TSE'):raise ValueError('unknown market')
        if record['trading_state'] not in (None,'open','halted'):
            raise ValueError('unknown trading state')
        if record['restriction_state'] not in (None,'none','restricted'):
            raise ValueError('unknown restriction state')
        if record['acceptance_state'] not in (None,'accepting','closed'):
            raise ValueError('unknown acceptance state')
        if (record['lower'] is None)!=(record['upper'] is None):
            raise ValueError('price-band endpoints must be supplied together')
        if record['lower'] is not None and positive_decimal(record['lower'])>positive_decimal(record['upper']):
            raise ValueError('inverted price band')
        for source,time_field in (('band_source_id','band_available_at'),
                            ('operational_source_id','operational_available_at')):
            if record[source] is not None and (not isinstance(record[source],str) or not record[source].strip()):
                raise ValueError('nonempty evidence source required')
            if record[time_field] is not None:instant(record[time_field])
        daily[key]=record
    output=[]
    for symbol in symbols:
        for day in sessions:
            matched=[r for r in rules if r['symbol']==symbol and r['start']<=day<=r['end']]
            reasons=['source_semantics_and_market_execution_unverified']
            if not matched:reasons.append('dated_rule_missing')
            elif matched[0]['available_at'] is None or instant(matched[0]['available_at'])>cutoff:
                reasons.append('dated_rule_unavailable_at_decision')
            rec=daily.get((symbol,day))
            if rec is None:reasons.append('daily_evidence_missing')
            else:
                if rec['market'] is None:reasons.append('market_unknown')
                if rec['lower'] is None:reasons.append('band_unknown')
                for prefix in ('band','operational'):
                    source=rec[prefix+'_source_id'];available=rec[prefix+'_available_at']
                    if source is None or available is None:reasons.append(prefix+'_source_or_time_unknown')
                    elif instant(available)>cutoff:reasons.append(prefix+'_unavailable_at_decision')
                for field,positive in (('trading_state','open'),('restriction_state','none'),
                                       ('acceptance_state','accepting')):
                    state=rec[field]
                    if state is None:reasons.append(field+'_unknown')
                    elif state!=positive:reasons.append(field+'_'+state)
            output.append(dict(symbol=symbol,session=day,status='BLOCKED',reason_codes=reasons,
                               rule_declaration=dict(matched[0]) if matched else None,
                               daily_declaration=dict(rec) if rec is not None else None,
                               qualified_for_real_data=False))
    return dict(role='execution_schedule_diagnostic_not_market_authorization',status='BLOCKED',
                decision_at=cutoff.isoformat(),interval_audit=interval_audit,inventory=output,
                qualified_for_real_data=False,pnl_runs=0)

"""Synthetic fixed-period and warmup coverage, never market authorization."""
from datetime import date, datetime, time, timezone

from stock_ai.data.jquants_audit import _prices
from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.swing_v3_schema import instant


def audit_synthetic_coverage(*, sessions, periods, symbols, bars, halts, as_of, synthetic):
    """Reconcile declared daily records with an explicit synthetic calendar.

    Provider no-trade and a separate halt declaration are distinct evidence;
    neither is converted into a price or independently certified.
    """
    if synthetic is not True:raise ValueError('synthetic input required')
    if (not isinstance(sessions,list) or not sessions or sessions!=sorted(set(sessions))):
        raise ValueError('ordered unique calendar required')
    for day in sessions:
        if not isinstance(day,str) or date.fromisoformat(day).isoformat()!=day:
            raise ValueError('canonical session required')
    if (not isinstance(symbols,list) or not symbols or
            symbols!=[symbol for symbol in CANDIDATES if symbol in symbols]):
        raise ValueError('fixed candidate order required')
    if not isinstance(periods,dict) or not periods:raise ValueError('fixed periods required')
    windows={};fixed=set()
    for name,period in periods.items():
        if (not isinstance(name,str) or not name or not isinstance(period,list) or len(period)!=2
                or any(day not in sessions for day in period)):
            raise ValueError('named period with calendar endpoints required')
        start,end=(sessions.index(day) for day in period)
        if start<60 or end<start:raise ValueError('period requires 60 prior sessions')
        days=sessions[start:end+1]
        if fixed.intersection(days):raise ValueError('overlapping fixed periods')
        fixed.update(days)
        windows[name]=dict(warmup=sessions[start-60:start],fixed=days)
    expected=set().union(*(set(v['warmup']+v['fixed']) for v in windows.values()))
    boundary=instant(as_of)
    if boundary<datetime.combine(date.fromisoformat(max(expected)),time(7),timezone.utc):
        raise ValueError('audit before final session close')
    if not isinstance(bars,list) or not isinstance(halts,list):raise ValueError('record lists required')
    def metadata(row,fields):
        if not isinstance(row,dict) or set(row)!=fields:raise ValueError('exact record fields required')
        key=(row['symbol'],row['session'])
        if key[0] not in symbols or key[1] not in expected:raise ValueError('record outside scope')
        if not isinstance(row['source_id'],str) or not row['source_id'].strip():
            raise ValueError('explicit source required')
        if instant(row['observed_at'])>boundary:raise ValueError('record observed after audit')
        return key
    rows={}
    fields={'symbol','session','status','ohlc','volume','source_id','observed_at'}
    for row in bars:
        key=metadata(row,fields)
        if key in rows:raise ValueError('duplicate daily record')
        if instant(row['observed_at'])<datetime.combine(date.fromisoformat(key[1]),time(7),timezone.utc):
            raise ValueError('daily record observed before close cutoff')
        if row['status']=='raw_ohlcv':
            if not isinstance(row['ohlc'],dict) or set(row['ohlc'])!={'open','high','low','close'}:
                raise ValueError('unadjusted OHLC required')
            _prices([row['ohlc'][k] for k in ('open','high','low','close')])
            if type(row['volume']) is not int or row['volume']<=0:raise ValueError('positive volume required')
        elif row['status']=='provider_no_trade':
            if row['ohlc'] is not None or row['volume'] is not None:
                raise ValueError('no-trade record cannot contain a candle')
        else:raise ValueError('unsupported daily record status')
        rows[key]=row
    halted={}
    for row in halts:
        key=metadata(row,{'symbol','session','source_id','observed_at'})
        if key in halted:raise ValueError('duplicate halt declaration')
        if instant(row['observed_at'])<datetime.combine(date.fromisoformat(key[1]),time(7),timezone.utc):
            raise ValueError('full-session halt observed before close cutoff')
        if key in rows and rows[key]['status']=='raw_ohlcv':
            raise ValueError('full-session halt conflicts with raw candle')
        halted[key]=row
    inventory=[]
    for symbol in symbols:
        per_period={}
        for name,window in windows.items():
            groups={}
            for label,days in window.items():
                groups[label]=[dict(session=day,
                    price_status=rows.get((symbol,day),{}).get('status','missing_record'),
                    halt_status='declared_full_session_halt' if (symbol,day) in halted else 'unconfirmed',
                    price_source_id=rows[(symbol,day)]['source_id'] if (symbol,day) in rows else None,
                    price_observed_at=rows[(symbol,day)]['observed_at'] if (symbol,day) in rows else None,
                    halt_source_id=halted[(symbol,day)]['source_id'] if (symbol,day) in halted else None,
                    halt_observed_at=halted[(symbol,day)]['observed_at'] if (symbol,day) in halted else None)
                    for day in days]
            per_period[name]=groups
        inventory.append(dict(symbol=symbol,periods=per_period,status='BLOCKED',qualified_for_real_data=False))
    return dict(role='synthetic_session_coverage_not_market_authorization',as_of=boundary.isoformat(),
                inventory=inventory,qualified_for_real_data=False,pnl_runs=0,
                limitations=['calendar and source declarations are synthetic',
                             'halt declaration is not market halt verification',
                             'raw presence does not verify historical availability'])

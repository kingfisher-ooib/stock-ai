"""Audit the fixed daily union against pinned JPX monthly aggregates; no PnL."""
import argparse
from datetime import datetime,timezone,timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path

import yaml

from stock_ai.data.jquants_audit import _object
from stock_ai.data.jquants_range import audit_jquants_range
from stock_ai.data.market_calendar import spot_sessions
from stock_ai.data.period_aggregate_audit import audit_period_aggregates,audit_secondary_daily_comparison
from stock_ai.data.rakuten_readiness import audit_rakuten_export
from stock_ai.data.official_inventory import CANDIDATES,read_monthly_evidence,verified_bytes

ROOT=Path(__file__).resolve().parents[1]
CONFIG_SHA='e56eee7a7d6978f2757717bed79e908c9ef0ed1b9b4b5f05d3488e8bce7f57b4'
CALENDAR_SHA='709da30dc5203d587975a55ffd10561b03ff60b63da48467dd8ed9641e006396'
SNAPSHOT_SHA='72d15a6707675154adf598a0c36361d22f68d32bae6923af84336f76046d97f6'
RAKUTEN_SHA='d2621374685b7408b732446489d577779231a0f2053666b315d7aa70037992bd'
MONTHLY_INDEX_SHA='f4a4313573e647a3342079afd75f7e1e7f7e6129365d1a298ee9caf86587a5fe'


def _daily_union(as_of):
    config=yaml.safe_load(verified_bytes(ROOT/'config/swing.yaml',CONFIG_SHA))
    calendar=json.loads(verified_bytes(ROOT/'data/results/multi-etf-full-calendar-audit-2026-11-21.json',
                                       CALENDAR_SHA),object_pairs_hook=_object)
    fixed=calendar['sessions'];holiday=next(x for x in calendar['sources'] if x['name']=='cabinet-holidays')
    extended=spot_sessions(verified_bytes(ROOT/holiday['path'],holiday['sha256']),
        start=f"{int(fixed[0][:4])-1}-01-01",end=fixed[-1])
    warmup=set()
    for start,_ in config['periods'].values():warmup.update([day for day in extended if day<start][-60:])
    allowed=set(fixed)|warmup
    indexed={};origins={}
    snapshots=json.loads(verified_bytes(ROOT/'data/results/swing-source-snapshot-index-v9.json',SNAPSHOT_SHA),
                         object_pairs_hook=_object)
    for spec in snapshots:
        if spec.get('format','jquants_day_v1')!='jquants_range_v1':continue
        audit=audit_jquants_range(ROOT/spec['directory'],manifest_sha256=spec['manifest_sha256'],
                                  sessions=fixed,as_of=as_of)
        for row in audit['rows']:
            if row['status']!='raw_ohlcv_available':continue
            key=(row['symbol'],row['date'])
            if key in indexed:raise ValueError('duplicate J-Quants daily row')
            indexed[key]=dict(symbol=key[0],date=key[1],status='raw_ohlcv_available',
                ohlc={name:Decimal(str(row['ohlc'][name])) for name in ('open','high','low','close')},
                volume=Decimal(str(row['volume'])))
            origins[key]={'jquants'}
    rakuten_index=json.loads(verified_bytes(ROOT/'data/results/rakuten-source-index-2026-12-03-v1.json',
                                            RAKUTEN_SHA),object_pairs_hook=_object)
    for spec in rakuten_index:
        audit=audit_rakuten_export(ROOT/spec['directory'],manifest_sha256=spec['manifest_sha256'],
                                   symbol=spec['symbol'],allowed_sessions=allowed,as_of=as_of)
        for row in audit['rows']:
            if row['date'] not in fixed:continue
            key=(row['symbol'],row['date']);values=tuple(Decimal(value) for value in row['ohlcv'])
            candidate=dict(symbol=key[0],date=key[1],status='raw_ohlcv_available',
                ohlc=dict(zip(('open','high','low','close'),values[:4])),volume=values[4])
            if key in indexed:
                prior=tuple(indexed[key]['ohlc'][name] for name in ('open','high','low','close'))+(indexed[key]['volume'],)
                if prior!=values:raise ValueError('Rakuten and J-Quants overlap differs')
                origins[key].add('rakuten')
            else:indexed[key]=candidate;origins[key]={'rakuten'}
    expected={(symbol,day) for symbol in CANDIDATES for day in fixed}
    if set(indexed)!=expected:raise ValueError('fixed daily union incomplete')
    counts={symbol:{origin:sum(key[0]==symbol and origin in source for key,source in origins.items())
                    for origin in ('jquants','rakuten')} for symbol in CANDIDATES}
    return fixed,list(indexed.values()),counts,config['periods']


def _secondary_rows(calendar_sessions):
    jst=timezone(timedelta(hours=9));rows=[];sources=[]
    for symbol in CANDIDATES:
        stem=f'{symbol}-yahoo-chart-2024-2026' if symbol=='1475' else f'{symbol}-T-yahoo-chart-2024-2026'
        path=ROOT/f'data/raw/{stem}.json'
        meta_path=(ROOT/f'data/raw/{stem}.meta.json' if symbol=='1475'
                   else ROOT/f'data/raw/{stem}.json.meta.json')
        meta=json.loads(meta_path.read_text(),object_pairs_hook=_object)
        if (meta.get('role')!='untrusted_data_for_quality_audit_only'
                or f'/{symbol}.T?' not in meta.get('source_url','')):
            raise ValueError('explicit untrusted Yahoo audit source required')
        raw=verified_bytes(path,meta['sha256']);value=json.loads(raw,object_pairs_hook=_object)
        results=value.get('chart',{}).get('result')
        if not isinstance(results,list) or len(results)!=1:raise ValueError('single Yahoo chart result required')
        chart=results[0];timestamps=chart.get('timestamp');quotes=chart.get('indicators',{}).get('quote')
        if not isinstance(timestamps,list) or not isinstance(quotes,list) or len(quotes)!=1:
            raise ValueError('Yahoo timestamp and quote arrays required')
        quote=quotes[0];names=('open','high','low','close','volume')
        if any(not isinstance(quote.get(name),list) or len(quote[name])!=len(timestamps) for name in names):
            raise ValueError('aligned Yahoo quote arrays required')
        seen=set()
        for i,token in enumerate(timestamps):
            day=datetime.fromtimestamp(token,timezone.utc).astimezone(jst).date().isoformat()
            if day not in calendar_sessions or day in seen:raise ValueError('Yahoo date outside fixed calendar or duplicate')
            seen.add(day);rows.append(dict(symbol=symbol,date=day,**{name:quote[name][i] for name in names}))
        if seen!=set(calendar_sessions):raise ValueError('complete Yahoo calendar rows required')
        sources.append(dict(symbol=symbol,path=str(path.relative_to(ROOT)),sha256=meta['sha256'],
            retrieved_at_utc=meta['retrieved_at_utc'],role=meta['role']))
    return rows,sources


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=(ROOT/args.output).resolve() if not args.output.is_absolute() else args.output.resolve()
    if not out.is_relative_to(ROOT):raise ValueError('output outside workspace')
    if out.exists():raise FileExistsError(out)
    as_of=datetime.now(timezone.utc).isoformat();sessions,rows,origin_counts,periods=_daily_union(as_of)
    monthly_index=json.loads(verified_bytes(ROOT/'data/results/jpx-monthly-audit-2026-11-15.json',
                                            MONTHLY_INDEX_SHA),object_pairs_hook=_object)
    specs=[spec for spec in monthly_index['source_files'] if '202401'<=spec['year_month']<='202610']
    if [spec['year_month'] for spec in specs]!=[f'{year}{month:02d}' for year in range(2024,2027)
            for month in range(1,13) if f'{year}{month:02d}'<='202610']:
        raise ValueError('complete ordered monthly source index required')
    segments=[];source_files=[]
    for spec in specs:
        path=ROOT/f"data/raw/jpx-monthly/ivt_{spec['year_month']}.xlsx"
        raw=verified_bytes(path,spec['sha256']);source_files.append(dict(year_month=spec['year_month'],
            path=str(path.relative_to(ROOT)),sha256=hashlib.sha256(raw).hexdigest()))
        segments.extend(read_monthly_evidence(path))
    result=audit_period_aggregates(calendar_sessions=sessions,daily_rows=rows,
        monthly_segments=segments,independent_month_end='2026-10')
    secondary_rows,secondary_sources=_secondary_rows(sessions)
    secondary=audit_secondary_daily_comparison(calendar_sessions=sessions,daily_rows=rows,
        secondary_rows=secondary_rows,periods=periods)
    result.update(as_of=as_of,config_sha256=CONFIG_SHA,calendar_sha256=CALENDAR_SHA,
        snapshot_index_sha256=SNAPSHOT_SHA,rakuten_index_sha256=RAKUTEN_SHA,
        monthly_index_sha256=MONTHLY_INDEX_SHA,daily_origin_counts=origin_counts,source_files=source_files,
        secondary_daily_audit=secondary,secondary_sources=secondary_sources)
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x') as handle:json.dump(result,handle,ensure_ascii=False,indent=2);handle.write('\n')
    print(json.dumps(dict(path=str(out.relative_to(ROOT)),sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
        status_counts=result['status_counts'],authorized_runs=0,pnl_runs=0),ensure_ascii=False))


if __name__=='__main__':main()

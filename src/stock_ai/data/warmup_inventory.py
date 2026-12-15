"""Additional pre-period raw-source inventory; never authorizes market evaluation."""
import json
from pathlib import Path

import yaml

from stock_ai.data.coverage_inventory import _inside, inventory_coverage
from stock_ai.data.jquants_audit import _object
from stock_ai.data.jquants_range import audit_jquants_range
from stock_ai.data.market_calendar import spot_sessions
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes


def inventory_extra_warmup(*, source_root, config_path, config_sha256, calendar_path,
                           calendar_sha256, fixed_snapshots, warmup_snapshots, as_of):
    """Re-audit fixed sources and separately registered extra warmup originals.

    Additional snapshots must lie wholly within the leading warmup interval.
    Provider no-trade is never treated as an observed price. The output remains
    blocked even when all raw observations exist; external facts need audit.
    """
    root=Path(source_root).resolve()
    if not isinstance(warmup_snapshots,list):raise ValueError('warmup snapshot list required')
    config_file=_inside(root,config_path);calendar_file=_inside(root,calendar_path)
    fixed=inventory_coverage(source_root=root,config_path=config_file,config_sha256=config_sha256,
        calendar_path=calendar_file,calendar_sha256=calendar_sha256,snapshots=fixed_snapshots,as_of=as_of)
    config=yaml.safe_load(verified_bytes(config_file,config_sha256))
    calendar=json.loads(verified_bytes(calendar_file,calendar_sha256),object_pairs_hook=_object)
    holiday=next(s for s in calendar['sources'] if s['name']=='cabinet-holidays')
    year=int(calendar['period'][0][:4])-1
    sessions=spot_sessions(verified_bytes(_inside(root,holiday['path']),holiday['sha256']),
                           start=f'{year}-01-01',end=calendar['period'][1])
    fixed_days=set(calendar['sessions']);warmups={}
    for name,(start,_) in config['periods'].items():
        prior=[d for d in sessions if d<start][-60:]
        if len(prior)!=60:raise ValueError('insufficient prior calendar sessions')
        warmups[name]=prior
    extra=set().union(*(set(v) for v in warmups.values()))-fixed_days
    if not extra:raise ValueError('no extra warmup window')
    registered={s:set() for s in CANDIDATES};raw={s:set() for s in CANDIDATES};no_trade={s:set() for s in CANDIDATES}
    for spec in warmup_snapshots:
        if not isinstance(spec,dict) or set(spec)!={'format','directory','manifest_sha256'} or spec['format']!='jquants_range_v1':
            raise ValueError('explicit warmup range source required')
        audit=audit_jquants_range(_inside(root,spec['directory']),manifest_sha256=spec['manifest_sha256'],
                                  sessions=sessions,as_of=as_of)
        start,end=audit['period']
        if start<min(extra) or end>max(extra):raise ValueError('warmup range outside extra window')
        for row in audit['rows']:
            symbol,day=row['symbol'],row['date']
            if symbol not in registered or day not in extra:raise ValueError('warmup observation outside extra window')
            if day in registered[symbol]:raise ValueError('duplicate warmup observation')
            registered[symbol].add(day)
            if row['status']=='raw_ohlcv_available':raw[symbol].add(day)
            elif row['status']=='provider_reported_no_trade':no_trade[symbol].add(day)
            else:raise ValueError('unknown warmup observation status')
    output=[]
    for symbol in CANDIDATES:
        item=fixed['inventory'][symbol]
        missing=sorted(extra-raw[symbol]-no_trade[symbol])
        output.append(dict(symbol=symbol,extra_required=len(extra),extra_raw_available=len(raw[symbol]),
            extra_missing_sessions=missing,extra_provider_no_trade_sessions=sorted(no_trade[symbol]),
            fixed_raw_available=item['raw_available'],fixed_missing=len(item['raw_missing_sessions']),
            fixed_provider_no_trade_sessions=item['provider_no_trade_sessions'],
            combined_missing=len(item['raw_missing_sessions'])+len(missing),
            combined_unpriced=(len(item['raw_missing_sessions'])+len(item['provider_no_trade_sessions'])
                               +len(missing)+len(no_trade[symbol])),
            qualified_for_real_data=False))
    return dict(role='additional_warmup_original_inventory_not_market_authorization',as_of=as_of,
                inventory=output,qualified_for_real_data=False,pnl_runs=0,
                limitations=['Raw coverage does not certify prices, market halts, corporate actions or historical availability',
                             'Provider no-trade is not a price and requires separate assessment'])

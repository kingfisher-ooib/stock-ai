"""Connect registered market originals to the shared, provisional signal history."""
from datetime import date
import json
from pathlib import Path

import yaml

from stock_ai.data.coverage_inventory import inventory_coverage
from stock_ai.data.jquants_audit import _object
from stock_ai.data.jquants_history import observed_jquants_history, merge_observed_jquants_histories
from stock_ai.data.market_calendar import spot_sessions
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.observed_signal_bridge import prepare_observed_signal_history
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes
from stock_ai.data.partial_split_bridge import load_partial_split_declarations
from stock_ai.data.warmup_inventory import inventory_extra_warmup


def registered_history_sessions(*, periods, period, sessions, decision_day):
    """Select the entire fixed period to date plus its 60 prior sessions."""
    if (not isinstance(periods,dict) or period not in periods or not isinstance(sessions,list)
            or not sessions or sessions!=sorted(set(sessions))):
        raise ValueError('registered period and sorted calendar required')
    if any(date.fromisoformat(d).isoformat()!=d for d in sessions):raise ValueError('invalid calendar day')
    start,end=periods[period]
    if start not in sessions or end not in sessions or decision_day not in sessions or not start<=decision_day<=end:
        raise ValueError('decision outside registered period')
    first=sessions.index(start)
    if first<60:raise ValueError('registered warmup calendar incomplete')
    return sessions[first-60:sessions.index(decision_day)+1]


def prepare_registered_observed_history(*, source_root, coverage_path, coverage_sha256,
        config_path, calendar_path, snapshot_index_path, warmup_index_path, warmup_index_sha256,
        audit_as_of, period, decision_day,
        symbol, split_declarations):
    """Re-audit registered originals and build a provisional fixed-period history.

    No return from this function authorizes a market backtest. Calendar-source
    meaning, action completeness, independent prices and execution costs are
    separate unresolved market-evidence requirements.
    """
    root=Path(source_root).resolve()
    def inside(value):
        path=Path(value);path=(root/path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(root):raise ValueError('input outside workspace')
        return path
    def read(path,digest):return json.loads(verified_bytes(inside(path),digest),object_pairs_hook=_object)
    coverage=read(coverage_path,coverage_sha256)
    if (coverage.get('role')!='fixed_period_source_coverage_inventory_not_backtest_input'
            or coverage.get('qualified_for_backtest') is not False or coverage.get('pnl_runs')!=0):
        raise ValueError('blocked source coverage required')
    if timestamp(coverage['as_of'])>timestamp(audit_as_of):raise ValueError('coverage after audit boundary')
    index=read(snapshot_index_path,coverage['snapshot_index_sha256'])
    warmup=read(warmup_index_path,warmup_index_sha256)
    if (not isinstance(index,list) or not index or not isinstance(warmup,list)
            or any(not isinstance(x,dict) or x.get('format')!='jquants_range_v1' for x in index+warmup)):
        raise ValueError('explicit J-Quants range versions required')
    computed=inventory_coverage(source_root=root,config_path=inside(config_path),config_sha256=coverage['config_sha256'],
        calendar_path=inside(calendar_path),calendar_sha256=coverage['calendar_sha256'],snapshots=index,as_of=coverage['as_of'])
    computed['snapshot_index_sha256']=coverage['snapshot_index_sha256']
    if computed!=coverage:raise ValueError('coverage differs from audited originals')
    inventory_extra_warmup(source_root=root,config_path=inside(config_path),config_sha256=coverage['config_sha256'],
        calendar_path=inside(calendar_path),calendar_sha256=coverage['calendar_sha256'],
        fixed_snapshots=index,warmup_snapshots=warmup,as_of=audit_as_of)
    config=yaml.safe_load(verified_bytes(inside(config_path),coverage['config_sha256']))
    calendar=read(calendar_path,coverage['calendar_sha256'])
    if symbol not in CANDIDATES:raise ValueError('fixed candidate required')
    holidays=next(s for s in calendar['sources'] if s['name']=='cabinet-holidays')
    first_year=date.fromisoformat(calendar['period'][0]).year-1
    sessions=spot_sessions(verified_bytes(inside(holidays['path']),holidays['sha256']),
                           start=f'{first_year}-01-01',end=calendar['period'][1])
    window=registered_history_sessions(periods=config['periods'],period=period,sessions=sessions,decision_day=decision_day)
    decision_at=decision_day+'T07:00:00Z'
    if timestamp(decision_at)>timestamp(audit_as_of):raise ValueError('decision after audit boundary')
    chunks=[]
    for spec in index+warmup:
        chunks.append(observed_jquants_history(inside(spec['directory']),manifest_sha256=spec['manifest_sha256'],
            sessions=sessions,audit_as_of=audit_as_of,decision_at=decision_at))
    history=merge_observed_jquants_histories(chunks,sessions=sessions)
    prepared=prepare_observed_signal_history(history,symbol=symbol,sessions=window,decision_day=decision_day,
                                              split_declarations=split_declarations)
    return dict(role='provisional_registered_observed_history_not_execution',period=period,symbol=symbol,
        decision_at=decision_at,coverage_sha256=coverage_sha256,config_sha256=coverage['config_sha256'],
        calendar_sha256=coverage['calendar_sha256'],snapshot_index_sha256=coverage['snapshot_index_sha256'],
        warmup_index_sha256=warmup_index_sha256,
        history=prepared,calendar_authenticated=False,corporate_history_authenticated=False,
        qualified_for_real_data=False,pnl_runs=0)


def prepare_registered_from_partial_actions(*, action_path, action_sha256, **kwargs):
    """Connect observed action records to fixed-period history without certification.

    An unknown or not-yet-observed split record remains blocked. A resulting
    history is only provisional: this partial source cannot establish that the
    candidate has no additional splits or other corporate events.
    """
    symbol=kwargs['symbol']
    if symbol not in CANDIDATES:raise ValueError('fixed candidate required')
    action=load_partial_split_declarations(source_root=kwargs['source_root'],action_path=action_path,
        action_sha256=action_sha256,as_of=kwargs['audit_as_of'],decision_at=kwargs['decision_day']+'T07:00:00Z')
    row=next(r for r in action['inventory'] if r['symbol']==symbol)
    result=dict(role='partial_actions_fixed_history_not_execution',symbol=symbol,
        status='BLOCKED',reason=row['reason'],action_sha256=action_sha256,
        source_hashes=row['source_hashes'],history=None,corporate_history_complete=False,
        qualified_for_real_data=False,pnl_runs=0)
    if row['declaration'] is None:return result
    try:
        prepared=prepare_registered_observed_history(**kwargs,split_declarations=[row['declaration']])
    except ValueError as exc:
        if str(exc)!='incomplete observed price history':raise
        result['reason']='incomplete_observed_price_history';return result
    result.update(status='PROVISIONAL_NOT_EXECUTABLE',reason='corporate_history_not_certified_complete',
                  history=prepared)
    return result

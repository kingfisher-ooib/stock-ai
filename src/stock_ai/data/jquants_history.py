"""Observed-time J-Quants history for research ingestion, never an execution permit."""
from dataclasses import dataclass
from datetime import timezone, timedelta
from decimal import Decimal
import json
from pathlib import Path
from datetime import date

from stock_ai.data.jquants_audit import _object
from stock_ai.data.jquants_range import audit_jquants_range
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes


@dataclass(frozen=True)
class ObservedBar:
    """Original-unit OHLCV with actual observation time and source identity."""
    symbol: str
    session: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    turnover_yen: Decimal
    source_sha256: str
    observed_at: str


@dataclass(frozen=True)
class ObservedHistory:
    """Read-only input, distinct from the synthetic engine's Snapshot."""
    decision_at: str
    bars: tuple[ObservedBar, ...]
    unavailable_sessions: tuple[tuple[str, str], ...]
    no_trade_unverified: tuple[tuple[str, str], ...]
    source_manifests: tuple[str, ...]
    qualified_for_real_data: bool = False


def observed_jquants_history(directory, *, manifest_sha256, sessions, audit_as_of, decision_at):
    """Read only bars actually observed by decision_at; never infer publication time.

    The complete source range is audited at audit_as_of first. A prior decision
    may access only records observed by that time; unavailable, missing and
    provider-no-trade sessions are not manufactured as candles. This contract
    does not certify independent prices, lot history, costs or order execution.
    """
    boundary=timestamp(audit_as_of);decision=timestamp(decision_at)
    if decision>boundary:raise ValueError('decision after audit boundary')
    root=Path(directory).resolve()
    audit=audit_jquants_range(root,manifest_sha256=manifest_sha256,sessions=sessions,as_of=audit_as_of)
    # Re-read pinned raw bytes, retaining decimal precision rather than using
    # the reporting auditor's float presentation fields.
    manifest=json.loads(verified_bytes(root/'manifest.json',manifest_sha256),object_pairs_hook=_object)
    expected={(row['symbol'],row['date']):row for row in audit['rows']}
    originals={}
    for request in manifest['requests']:
        raw=verified_bytes(root/request['file'],request['sha256'])
        payload=json.loads(raw,object_pairs_hook=_object,parse_float=Decimal)
        for bar in payload['data']:
            key=(request['symbol'],bar['Date'])
            if key in originals or key not in expected:raise ValueError('source record changed after audit')
            originals[key]=(bar,request)
    if set(originals)!=set(expected):raise ValueError('audited source record missing')
    # 16:00 JST is the fixed daily decision boundary used by the existing engine.
    jst=timezone(timedelta(hours=9));day=decision.astimezone(jst).date().isoformat()
    selected=[d for d in sessions if audit['period'][0]<=d<=audit['period'][1] and d<=day]
    bars=[];unavailable=[];no_trade=[]
    for symbol in CANDIDATES:
        for session in selected:
            key=(symbol,session);row=expected.get(key)
            if row is None or timestamp(row['observed_at'])>decision:
                unavailable.append(key);continue
            if row['status']=='provider_reported_no_trade':
                no_trade.append(key);continue
            raw,req=originals[key]
            bars.append(ObservedBar(symbol,session,*(Decimal(str(raw[k])) for k in ('O','H','L','C')),
                                    int(raw['Vo']),Decimal(str(raw['Va'])),req['sha256'],row['observed_at']))
    return ObservedHistory(decision_at=decision.isoformat(),bars=tuple(bars),
                           unavailable_sessions=tuple(unavailable),no_trade_unverified=tuple(no_trade),
                           source_manifests=(manifest_sha256,))


def merge_observed_jquants_histories(histories, *, sessions):
    """Assemble non-overlapping source versions, preserving every missing day.

    This is a raw-data bridge, not a signal or a market-execution input. The
    calendar itself must still be independently authenticated by its caller.
    """
    if not histories or any(not isinstance(h,ObservedHistory) or h.qualified_for_real_data is not False for h in histories):
        raise ValueError('unqualified observed histories required')
    if (not sessions or sessions!=sorted(set(sessions))
            or any(date.fromisoformat(s).isoformat()!=s for s in sessions)):
        raise ValueError('canonical ordered sessions required')
    decision=timestamp(histories[0].decision_at)
    if any(timestamp(h.decision_at)!=decision for h in histories):raise ValueError('decision boundary mismatch')
    keys={};manifests=[]
    for history in histories:
        for digest in history.source_manifests:
            if digest in manifests:raise ValueError('duplicate source manifest')
            manifests.append(digest)
        for status,records in (('bar',history.bars),('unavailable',history.unavailable_sessions),
                               ('no_trade',history.no_trade_unverified)):
            for record in records:
                key=(record.symbol,record.session) if status=='bar' else tuple(record)
                if key in keys:raise ValueError('overlapping source sessions require explicit version selection')
                keys[key]=(status,record)
    day=decision.astimezone(timezone(timedelta(hours=9))).date().isoformat()
    expected={(symbol,session) for symbol in CANDIDATES for session in sessions if session<=day}
    if not set(keys)<=expected:raise ValueError('source session outside requested calendar or decision')
    bars=[];unavailable=[];no_trade=[]
    for symbol in CANDIDATES:
        for session in sessions:
            if session>day:continue
            key=(symbol,session);status,record=keys.get(key,('unavailable',key))
            if status=='bar':bars.append(record)
            elif status=='no_trade':no_trade.append(key)
            else:unavailable.append(key)
    return ObservedHistory(decision_at=decision.isoformat(),bars=tuple(bars),
        unavailable_sessions=tuple(unavailable),no_trade_unverified=tuple(no_trade),source_manifests=tuple(manifests))

"""Recheck a partial tick-assignment inventory without certifying market rules."""
import json
from pathlib import Path

from stock_ai.data.coverage_inventory import _inside
from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import CANDIDATES,verified_bytes


def audit_partial_tick_assignment(*,root,path,sha256,as_of):
    """Check pinned report/source bytes and timing; do not infer applicability."""
    root=Path(root).resolve();boundary=timestamp(as_of)
    report=json.loads(verified_bytes(_inside(root,path),sha256),object_pairs_hook=_object)
    created=timestamp(report['created_at'])
    if (report.get('role')!='partial_symbol_tick_assignment_not_complete_history'
            or created>boundary):
        raise ValueError('partial tick assignment report required')
    sources=report.get('sources')
    if not isinstance(sources,list) or not sources:raise ValueError('original sources required')
    names=set()
    for source in sources:
        if not isinstance(source,dict) or not isinstance(source.get('name'),str) or source['name'] in names:
            raise ValueError('unique source names required')
        names.add(source['name'])
        observed=source.get('retrieved_at',source.get('retrieved_at_utc'))
        if source.get('status')!=200 or observed is None or timestamp(observed)>created:
            raise ValueError('source unavailable at audit boundary')
        raw=verified_bytes(_inside(root,source['path']),source['sha256'])
        if type(source.get('bytes')) is not int or len(raw)!=source['bytes']:
            raise ValueError('source size mismatch')
    items=report.get('inventory')
    if not isinstance(items,list) or [r.get('symbol') for r in items]!=list(CANDIDATES):
        raise ValueError('ordered candidate inventory required')
    rows=[]
    for item in items:
        if type(item.get('listed')) is not bool:raise ValueError('explicit listed declaration required')
        rows.append(dict(symbol=item['symbol'],listed_in_notice=item['listed'],
            status='BLOCKED',reason_code='dated_lot_tick_band_and_market_rules_unverified',
            qualified_for_real_data=False))
    return dict(role='partial_tick_provenance_not_execution_authorization',
                source_report_sha256=sha256,as_of=boundary.isoformat(),rows=rows,
                qualified_for_real_data=False,pnl_runs=0,
                limitations=['Source bytes do not verify extracted cells or historical applicability',
                             'Absence from a planned list does not establish a different tick table'])

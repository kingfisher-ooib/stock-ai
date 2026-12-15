"""Integrate a blocked readiness audit with separately pinned warmup originals."""
import json
from pathlib import Path

from stock_ai.data.jquants_audit import _object
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes
from stock_ai.data.readiness_audit import audit_readiness
from stock_ai.data.warmup_inventory import inventory_extra_warmup


def audit_readiness_with_warmup(*, source_root, readiness_path, readiness_sha256,
        coverage_path, config_path, calendar_path, snapshot_index_path,
        warmup_index_path, warmup_index_sha256, as_of):
    """Re-audit both source sets; never grants actual-market qualification.

    Existing readiness is a baseline tied to a fixed raw inventory. An additional
    warmup index has an independent caller-supplied hash and never silently edits
    that baseline. No-trade observations are kept separate from missing prices.
    """
    root=Path(source_root).resolve()
    def inside(value):
        path=(root/Path(value)).resolve()
        if not path.is_relative_to(root):raise ValueError('path outside repository')
        return path
    base=audit_readiness(source_root=root,readiness_path=readiness_path,readiness_sha256=readiness_sha256,
                         coverage_path=coverage_path,config_path=config_path,calendar_path=calendar_path,
                         snapshot_index_path=snapshot_index_path,as_of=as_of)
    coverage=json.loads(verified_bytes(inside(coverage_path),base['coverage_sha256']),object_pairs_hook=_object)
    # Verify the exact bytes parsed, not a later second read.
    fixed_index=json.loads(verified_bytes(inside(snapshot_index_path),coverage['snapshot_index_sha256']),object_pairs_hook=_object)
    warm=json.loads(verified_bytes(inside(warmup_index_path),warmup_index_sha256),object_pairs_hook=_object)
    result=inventory_extra_warmup(source_root=root,config_path=inside(config_path),
        config_sha256=coverage['config_sha256'],calendar_path=inside(calendar_path),
        calendar_sha256=coverage['calendar_sha256'],fixed_snapshots=fixed_index,
        warmup_snapshots=warm,as_of=as_of)
    if [r['symbol'] for r in result['inventory']]!=list(CANDIDATES):
        raise ValueError('candidate order mismatch')
    calendar=json.loads(verified_bytes(inside(calendar_path),coverage['calendar_sha256']),object_pairs_hook=_object)
    fixed_days=set(calendar['sessions'])
    output=[]
    for baseline,extra in zip(base['inventory'],result['inventory']):
        if (baseline['symbol']!=extra['symbol'] or baseline['raw_available']!=extra['fixed_raw_available']
                or baseline['raw_missing']!=extra['fixed_missing']):
            raise ValueError('fixed source inventory mismatch')
        row=dict(baseline)
        missing=set(extra['extra_missing_sessions'])
        no_trade=(set(extra['extra_provider_no_trade_sessions'])
                  | set(extra['fixed_provider_no_trade_sessions']))
        # Only the original extra-warmup days may be updated; fixed-period
        # missing observations remain as they were in the baseline audit.
        extra_baseline=set().union(*(set(v['missing_sessions']) for v in baseline['warmup_periods'].values()))
        extra_baseline -= fixed_days
        recovered=extra_baseline-missing-no_trade
        row['warmup_periods']={}
        for name,period in baseline['warmup_periods'].items():
            original_missing=set(period['missing_sessions'])
            remaining=original_missing-recovered-no_trade
            reported_no_trade=original_missing & no_trade
            row['warmup_periods'][name]={**period,
                'raw_available':period['raw_available']+len(original_missing & recovered),
                'missing_sessions':sorted(remaining),
                'provider_no_trade_sessions':sorted(reported_no_trade),
                'unpriced_sessions':sorted(remaining | reported_no_trade)}
        row.update(warmup_extra_required=extra['extra_required'],
                   warmup_extra_raw_available=extra['extra_raw_available'],
                   warmup_extra_missing=len(extra['extra_missing_sessions']),
                   warmup_extra_missing_sessions=extra['extra_missing_sessions'],
                   warmup_extra_provider_no_trade_sessions=extra['extra_provider_no_trade_sessions'],
                   fixed_provider_no_trade_sessions=extra['fixed_provider_no_trade_sessions'],
                   combined_missing_sessions=extra['combined_missing'],
                   combined_unpriced_count=extra['combined_unpriced'])
        output.append(row)
    return dict(role='blocked_readiness_with_audited_extra_warmup',as_of=base['as_of'],
        baseline_readiness_sha256=readiness_sha256,coverage_sha256=base['coverage_sha256'],
        warmup_index_sha256=warmup_index_sha256,checked_evidence_count=base['checked_evidence_count'],
        inventory=output,qualified_for_real_data=False,adopted_strategies=[],pnl_runs_this_audit=0,
        limitations=base['limitations']+result['limitations']+[
            'Warmup additions are separately audited, not retroactive amendments to the baseline report'])

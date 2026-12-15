"""Describe missing observations after source re-audit; never fetch or qualify them."""
from collections import defaultdict
from datetime import date


def build_missing_requests(audit, coverage):
    """Consume an in-process readiness audit and its matching coverage inventory.

    This is a collection checklist, not an independent evidence verifier. Callers
    must first run audit_readiness against pinned originals and the same coverage.
    Provider no-trade sessions stay separate: absence of a print is not a missing bar.
    """
    if (audit.get('original_source_coverage_recomputed') is not True
            or audit.get('qualified_for_real_data') is not False):
        raise ValueError('blocked original-source audit required')
    rows = []
    for row in audit['inventory']:
        symbol = row['symbol']
        inv = coverage['inventory'][symbol]
        fixed = set(inv['raw_missing_sessions'])
        warmup = set().union(*(set(p['missing_sessions'])
                              for p in row['warmup_periods'].values()))
        if len(fixed) != row['raw_missing'] or len(fixed | warmup) != row['combined_missing_sessions']:
            raise ValueError('missing session counts differ from audit')
        groups = defaultdict(list)
        for day in sorted(fixed | warmup):
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError('canonical ISO session required')
            groups[day[:7]].append(day)
        rows.append(dict(symbol=symbol, missing_count=len(fixed | warmup),
            months=[dict(month=month, missing_sessions=days, count=len(days),
                         fixed_period_sessions=[d for d in days if d in fixed],
                         warmup_sessions=[d for d in days if d in warmup])
                    for month, days in sorted(groups.items())],
            provider_no_trade_sessions=inv['provider_no_trade_sessions']))
    return dict(role='missing_observation_collection_checklist_not_market_input',
                as_of=audit['as_of'], readiness_sha256=audit['readiness_sha256'],
                coverage_sha256=audit['coverage_sha256'], inventory=rows,
                total_symbol_sessions=sum(r['missing_count'] for r in rows),
                qualified_for_real_data=False, pnl_runs=0,
                collection_requirements=[
                    'Manual acquisition only where source terms prohibit automation',
                    'Preserve original bytes, source URL, acquisition timestamp, SHA-256 and units',
                    'Exchange OHLCV is required; NAV and adjusted series are not substitutes',
                    'Register and audit new originals before counting observations as available',
                    'Price completion alone does not resolve corporate, cash or execution gates'])

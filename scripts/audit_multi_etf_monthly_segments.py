"""Compare pinned JPX monthly segments with pinned raw daily sources, without PnL."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from stock_ai.data.jquants_range import audit_jquants_range
from stock_ai.data.coverage_inventory import inventory_coverage
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.multi_etf_monthly_audit import compare_segment
from stock_ai.data.official_inventory import CANDIDATES, read_monthly_evidence, verified_bytes

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('monthly-index', 'snapshot-index', 'calendar', 'coverage', 'config', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('monthly-index-sha256', 'snapshot-index-sha256', 'calendar-sha256', 'coverage-sha256', 'as-of'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    if timestamp(args.as_of) > datetime.now(timezone.utc):
        raise ValueError('audit as-of cannot be in the future')
    monthly = json.loads(verified_bytes(args.monthly_index, args.monthly_index_sha256))
    snapshots = json.loads(verified_bytes(args.snapshot_index, args.snapshot_index_sha256))
    calendar = json.loads(verified_bytes(args.calendar, args.calendar_sha256))
    coverage = json.loads(verified_bytes(args.coverage, args.coverage_sha256))
    if monthly['role'] != 'independent_monthly_aggregate_audit_not_order_validation':
        raise ValueError('pinned monthly source index required')
    if calendar['role'] != 'full_period_calendar_audit_no_price_verification_no_pnl':
        raise ValueError('pinned calendar required')
    if any(timestamp(source['retrieved_at_utc']) > timestamp(args.as_of) for source in calendar['sources']):
        raise ValueError('calendar not available as of audit')
    if (coverage['snapshot_index_sha256'] != args.snapshot_index_sha256
            or coverage['calendar_sha256'] != args.calendar_sha256
            or timestamp(coverage['as_of']) > timestamp(args.as_of)):
        raise ValueError('coverage source pin mismatch')
    recomputed = inventory_coverage(source_root=ROOT, config_path=args.config,
                                    config_sha256=coverage['config_sha256'], calendar_path=args.calendar,
                                    calendar_sha256=args.calendar_sha256, snapshots=snapshots,
                                    as_of=coverage['as_of'])
    recomputed['snapshot_index_sha256'] = args.snapshot_index_sha256
    if recomputed != coverage:
        raise ValueError('coverage differs from original-source audit')
    rows = []
    for spec in snapshots:
        if spec['format'] != 'jquants_range_v1':
            raise ValueError('unsupported daily source')
        directory = (ROOT / spec['directory']).resolve()
        if not directory.is_relative_to(ROOT):
            raise ValueError('daily source outside workspace')
        audit = audit_jquants_range(directory, manifest_sha256=spec['manifest_sha256'],
                                    sessions=calendar['sessions'], as_of=args.as_of)
        rows.extend(audit['rows'])
    keys = [(r['symbol'], r['date']) for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError('duplicate daily symbol/date')
    results = []
    for source in monthly['source_files']:
        ym = source['year_month']
        url = urlsplit(source['url'])
        if url.scheme != 'https' or url.netloc != 'www.jpx.co.jp' or url.path.split('/')[-1] != f'ivt_{ym}.xlsx':
            raise ValueError('unexpected monthly source')
        path = ROOT / 'data/raw/jpx-monthly' / f'ivt_{ym}.xlsx'
        raw = verified_bytes(path, source['sha256'])
        if len(raw) != source['bytes']:
            raise ValueError('monthly source size mismatch')
        for segment in read_monthly_evidence(path):
            if segment['year_month'] != ym:
                raise ValueError('monthly source date mismatch')
            comparison = compare_segment(segment, calendar['sessions'], rows)
            results.append(dict(symbol=segment['symbol'], year_month=ym,
                                first_date=segment['first_date'], last_date=segment['last_date'],
                                monthly_sha256=source['sha256'], **comparison))
    if set(r['symbol'] for r in results) != set(CANDIDATES):
        raise ValueError('all fixed candidates required')
    output = dict(role='retrospective_multi_etf_monthly_diagnostic_not_backtest_input',
                  as_of=timestamp(args.as_of).isoformat(), monthly_index_sha256=args.monthly_index_sha256,
                  snapshot_index_sha256=args.snapshot_index_sha256, calendar_sha256=args.calendar_sha256,
                  coverage_sha256=args.coverage_sha256,
                  qualified_for_real_data=False, pnl_runs=0, results=results,
                  limitations=['Aggregate agreement does not certify individual daily prices or availability',
                               'Volume sources can differ in ToSTNeT and other transaction coverage',
                               'Historical publication and source retrieval times for monthly workbooks are unverified'])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        json.dump(output, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    print(json.dumps(dict(segments=len(results),
                          matches=sum(r['status'] == 'AGGREGATES_MATCH' for r in results),
                          differences=sum(r['status'] == 'DIFFERENCES' for r in results),
                          incomplete=sum(r['status'].startswith('INCOMPLETE') for r in results),
                          sha256=hashlib.sha256(args.output.read_bytes()).hexdigest())))


if __name__ == '__main__':
    main()

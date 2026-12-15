"""Audit pinned MARKETSPEED screenshots against pinned Rakuten CSV originals."""
import argparse
import json
from pathlib import Path

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.data.coverage_inventory import _inside
from stock_ai.data.jquants_audit import _object
from stock_ai.data.official_inventory import verified_bytes
from stock_ai.data.rakuten_screen_audit import audit_rakuten_screen_binding


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index', type=Path, required=True)
    parser.add_argument('--index-sha256', required=True)
    parser.add_argument('--as-of', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    index = json.loads(verified_bytes(_inside(ROOT, args.index), args.index_sha256),
                       object_pairs_hook=_object)
    results = []
    for spec in index:
        if not isinstance(spec, dict) or set(spec) != {
                'symbol','screen_directory','screen_manifest_sha256',
                'csv_directory','csv_manifest_sha256'}:
            raise ValueError('invalid screenshot index row')
        result = audit_rakuten_screen_binding(
            _inside(ROOT, spec['screen_directory']),
            manifest_sha256=spec['screen_manifest_sha256'],
            csv_directory=_inside(ROOT, spec['csv_directory']),
            csv_manifest_sha256=spec['csv_manifest_sha256'],
            symbol=spec['symbol'], as_of=args.as_of)
        result['screen_directory'] = spec['screen_directory']
        result['csv_directory'] = spec['csv_directory']
        results.append(result)
    output = {
        'as_of': args.as_of,
        'role': 'visual_identity_and_visible_price_basis_corroboration_not_quality_certification',
        'index_sha256': args.index_sha256,
        'results': results,
        'qualified_for_real_data': False,
        'pnl_runs': 0,
        'limitations': [
            'Manual transcription is limited to rows clearly visible in the supplied screenshots',
            'The screenshots do not prove that the pinned CSV was exported by the visible export control',
            'The volume unit and included venue or session scope remain unconfirmed',
            'Capture time remains unknown and the screenshots contain sensitive account context',
        ],
    }
    out = (ROOT / args.output).resolve()
    if not out.is_relative_to(ROOT):
        raise ValueError('output outside repository')
    out.parent.mkdir(parents=True, exist_ok=True); _write_new(out, output)
    print(json.dumps({'path':str(out.relative_to(ROOT)), 'screens':len(results),
                      'visible_rows':sum(x['visible_rows'] for x in results),
                      'qualified_for_real_data':False, 'pnl_runs':0}, ensure_ascii=False))


if __name__ == '__main__':
    main()

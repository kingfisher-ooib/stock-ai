"""Inventory gaps in pinned partial corporate-action evidence, without running PnL."""
import argparse
import json
from pathlib import Path

from stock_ai.data.corporate_gaps import inventory_corporate_gaps

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('distribution', 'action', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('distribution-sha256', 'action-sha256', 'as-of'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    output = (ROOT / args.output).resolve()
    if not output.is_relative_to(ROOT):
        raise ValueError('output outside repository')
    result = inventory_corporate_gaps(
        root=ROOT, distribution_path=args.distribution,
        distribution_sha256=args.distribution_sha256, action_path=args.action,
        action_sha256=args.action_sha256, as_of=args.as_of,
    )
    result['input_paths'] = {
        'distribution': (ROOT / args.distribution).resolve().relative_to(ROOT).as_posix(),
        'actions': (ROOT / args.action).resolve().relative_to(ROOT).as_posix(),
    }
    with output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    print(json.dumps({'symbols': len(result['inventory']), 'qualified_for_real_data': False, 'pnl_runs': 0}))


if __name__ == '__main__':
    main()

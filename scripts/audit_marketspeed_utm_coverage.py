#!/usr/bin/env python3
"""Plan missing captures from validated experimental bundles, without GUI calls."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
from pathlib import Path

from import_ready_marketspeed_utm_bundles import load_importer

ROOT = Path(__file__).resolve().parents[1]


def audit(bridge: Path, requested: list[str]) -> dict:
    importer = load_importer()
    requested = sorted({date.fromisoformat(day).isoformat() for day in requested})
    if not (bridge / 'out').is_dir():
        raise FileNotFoundError('UTM_BRIDGE_OUT_MISSING')
    captured = {day: [] for day in requested}
    rejected = []
    for ready in sorted((bridge / 'out').glob('*/READY.json')):
        try:
            record = importer.validate_bundle(ready.parent)
            if record['trade_date'] in captured:
                captured[record['trade_date']].append(record['run_id'])
        except (ValueError, OSError, KeyError, TypeError) as exc:
            rejected.append({'run_id': ready.parent.name, 'reason': str(exc)})
    return {
        'schema': 'stock-ai-utm-coverage-1',
        'requested_dates': requested,
        'captured': captured,
        'missing_dates': [day for day, runs in captured.items() if not runs],
        'rejected': rejected,
        'symbols': list(importer.SYMBOLS),
        'calendar_certified': False,
        'qualified_for_real_data': False,
        'finality': 'UNVERIFIED',
        'orders': 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bridge-root', type=Path, default=ROOT / 'data/utm-visitor-bridge')
    parser.add_argument('--start', type=date.fromisoformat, required=True)
    parser.add_argument('--end', type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if args.start > args.end:
        parser.error('start must not be after end')
    # Weekdays are collection candidates, not a certified JPX calendar.
    days = [args.start + timedelta(days=n) for n in range((args.end - args.start).days + 1)]
    report = audit(args.bridge_root, [day.isoformat() for day in days if day.weekday() < 5])
    report['date_selection'] = 'weekday_candidates_not_certified_jpx_sessions'
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report['missing_dates'] or report['rejected'] else 0


if __name__ == '__main__':
    raise SystemExit(main())

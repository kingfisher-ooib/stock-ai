#!/usr/bin/env python3
"""Run the isolated visitor capture inside the UTM guest and publish READY last."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from datetime import date
from pathlib import Path

SYMBOLS = ('1475','1306','1321','1346','2558')


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '--bridge-root',
        type=Path,
        default=Path('/Volumes/My Shared Files/utm-visitor-bridge'),
    )
    parser.add_argument('--date', required=True)
    args = parser.parse_args()
    date.fromisoformat(args.date)
    bridge = args.bridge_root.resolve()
    if not bridge.is_dir() or not (bridge/'tools-manifest.json').is_file():
        raise RuntimeError('BRIDGE_ROOT_NOT_MOUNTED')
    tools = bridge/'tools'
    output = bridge/'out'
    output.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env['STOCK_PJ_VISITOR_ROOT'] = str(tools)
    command = ['/usr/bin/python3', str(tools/'scripts/verify_marketspeed_visitor.py'),
        '--output-root', str(output), 'capture', '--date', args.date]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=600)
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError('CAPTURE_OUTPUT_PATH_MISSING')
    run = Path(lines[-1]).resolve()
    if not run.is_relative_to(output) or not run.is_dir():
        raise RuntimeError('CAPTURE_OUTPUT_PATH_UNSAFE')
    observation = json.loads((run/'observation.json').read_text())
    if result.returncode != 0 or not observation.get('all_captured'):
        (run/'GUEST_FAILURE.txt').write_text((result.stderr or 'capture incomplete')+'\n')
        return 2
    items = observation.get('symbols', [])
    if [item.get('symbol') for item in items] != list(SYMBOLS):
        raise RuntimeError('CAPTURE_SYMBOL_SET_INVALID')
    files = {}
    for path in sorted(run.iterdir()):
        if path.is_symlink() or not path.is_file():
            raise RuntimeError('CAPTURE_ENTRY_UNSAFE')
        files[path.name] = {'bytes':path.stat().st_size, 'sha256':digest(path)}
    ready = {
        'schema':'stock-ai-marketspeed-utm-ready-1',
        'trade_date':args.date,
        'run_id':run.name,
        'files':files,
        'all_captured':True,
        'qualified_for_real_data':False,
        'finality':'UNVERIFIED',
        'orders':0,
    }
    with (run/'READY.json').open('x') as handle:
        json.dump(ready, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write('\n')
    print(run)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

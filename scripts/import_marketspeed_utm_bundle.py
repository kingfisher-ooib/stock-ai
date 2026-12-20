#!/usr/bin/env python3
"""Verify and immutably import a completed UTM visitor-capture bundle."""
from __future__ import annotations

import argparse
import csv
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SYMBOLS = ('1475','1306','1321','1346','2558')


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_bundle(run: Path) -> dict:
    run = run.resolve()
    ready_path = run/'READY.json'
    if not ready_path.is_file() or ready_path.is_symlink():
        raise ValueError('READY_MISSING')
    ready = json.loads(ready_path.read_text())
    if (ready.get('schema') != 'stock-ai-marketspeed-utm-ready-1'
            or ready.get('run_id') != run.name or ready.get('all_captured') is not True
            or ready.get('qualified_for_real_data') is not False
            or ready.get('finality') != 'UNVERIFIED' or ready.get('orders') != 0):
        raise ValueError('READY_CONTRACT_INVALID')
    declared = ready.get('files')
    if not isinstance(declared, dict) or not declared:
        raise ValueError('READY_FILES_INVALID')
    actual = {path.name for path in run.iterdir() if path.name != 'READY.json'}
    if actual != set(declared):
        raise ValueError('READY_FILE_SET_MISMATCH')
    for name, record in declared.items():
        if Path(name).name != name:
            raise ValueError('UNSAFE_FILE_NAME')
        path = run/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != record.get('bytes'):
            raise ValueError('FILE_METADATA_MISMATCH')
        if digest(path) != record.get('sha256'):
            raise ValueError('FILE_SHA256_MISMATCH')
    observation = json.loads((run/'observation.json').read_text())
    items = observation.get('symbols', [])
    if (observation.get('trade_date') != ready.get('trade_date')
            or observation.get('all_captured') is not True
            or observation.get('qualified_for_real_data') is not False
            or observation.get('finality') != 'UNVERIFIED'
            or observation.get('orders') != 0
            or [item.get('symbol') for item in items] != list(SYMBOLS)):
        raise ValueError('OBSERVATION_CONTRACT_INVALID')
    if any(item.get('status') != 'CAPTURED' or item.get('output_method')
           != 'accessibility_table_normalized_csv' for item in items):
        raise ValueError('SYMBOL_CAPTURE_INVALID')
    for item in items:
        filename = item.get('file')
        if not isinstance(filename, str) or Path(filename).name != filename or filename not in declared:
            raise ValueError('UNSAFE_CSV_NAME')
        csv_path = run/filename
        ui_path = run/f"{item['symbol']}-ui-capture.json"
        if not csv_path.is_file() or digest(csv_path) != item.get('sha256') or not ui_path.is_file():
            raise ValueError('SYMBOL_EVIDENCE_INVALID')
        ui = json.loads(ui_path.read_text())
        if (ui.get('symbol') != item['symbol'] or ui.get('price_basis') != '原株価'
                or ui.get('frequency') != '日々' or ui.get('orders') != 0):
            raise ValueError('UI_CAPTURE_CONTRACT_INVALID')
        try:
            trade_date = date.fromisoformat(ready['trade_date']).strftime('%Y/%m/%d')
            with csv_path.open(encoding='utf-8', newline='') as handle:
                rows = list(csv.reader(handle))
            if (len(rows) != 2 or rows[0] != ['日付','始値','高値','安値','終値','前日比','出来高']
                    or len(rows[1]) != 7 or rows[1][0] != trade_date
                    or len(ui.get('rows', [])) != 1 or ui['rows'][0][:7] != rows[1]):
                raise ValueError('CSV_UI_MISMATCH')
            o, h, l, c = [Decimal(x.replace(',', '')) for x in rows[1][1:5]]
            volume = Decimal(rows[1][6].replace(',', ''))
            if (not all(x.is_finite() for x in (o, h, l, c, volume))
                    or min(o, h, l, c) <= 0 or not l <= min(o, c) <= max(o, c) <= h
                    or volume < 0 or volume != volume.to_integral_value()):
                raise ValueError('CSV_OHLCV_INVALID')
        except (KeyError, TypeError, InvalidOperation, UnicodeError, csv.Error) as exc:
            raise ValueError('CSV_INVALID') from exc
    return ready


def import_bundle(run: Path, archive_root: Path) -> Path:
    ready = validate_bundle(run)
    destination = archive_root.resolve()/ready['run_id']
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError('IMPORT_DESTINATION_EXISTS')
    shutil.copytree(run, destination, symlinks=False)
    validate_bundle(destination)
    receipt = {
        'schema':'stock-ai-marketspeed-utm-import-receipt-1',
        'source':str(run.resolve()),
        'destination':str(destination),
        'ready_sha256':digest(destination/'READY.json'),
        'qualified_for_real_data':False,
    }
    with (destination/'IMPORT_RECEIPT.json').open('x') as handle:
        json.dump(receipt, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write('\n')
    return destination


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('run', type=Path)
    parser.add_argument('--archive-root', type=Path,
        default=ROOT/'data/visitor-experiment/utm-imported')
    args = parser.parse_args()
    print(import_bundle(args.run, args.archive_root))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

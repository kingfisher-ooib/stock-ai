#!/usr/bin/env python3
"""Compare an experimental UTM bundle with preserved Rakuten originals."""
import argparse
import csv
import hashlib
import json
from decimal import Decimal
from pathlib import Path

from import_marketspeed_utm_bundle import SYMBOLS, validate_bundle

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ('始値', '高値', '安値', '終値', '出来高')


def compare(run: Path):
    ready = validate_bundle(run)
    day = ready['trade_date'].replace('-', '/')
    observation = json.loads((run/'observation.json').read_text())
    results = []
    for item in observation['symbols']:
        symbol = item['symbol']
        original = ROOT/f'data/raw/manual-rakuten-{symbol}-20261203-v1/original.csv'
        manifest = json.loads((original.parent/'manifest.json').read_text())
        raw = original.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != manifest['sha256']:
            raise ValueError(f'ORIGINAL_HASH_MISMATCH_{symbol}')
        reference = [r for r in csv.DictReader(raw.decode('utf-8-sig').splitlines()) if r['日付'] == day]
        with (run/item['file']).open(encoding='utf-8', newline='') as handle:
            captured = list(csv.DictReader(handle))
        if len(reference) != 1 or len(captured) != 1:
            raise ValueError(f'ROW_COUNT_INVALID_{symbol}')
        differences = {field: {'original': reference[0][field], 'visitor': captured[0][field]}
                       for field in FIELDS if Decimal(reference[0][field].replace(',', '')) !=
                       Decimal(captured[0][field].replace(',', ''))}
        results.append({'symbol': symbol, 'original_sha256': digest, 'differences': differences})
    if [r['symbol'] for r in results] != list(SYMBOLS):
        raise ValueError('SYMBOLS_INVALID')
    return {'date': ready['trade_date'], 'run_id': ready['run_id'], 'results': results,
            'independent_market_source': False, 'qualified_for_real_data': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('run', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.run)
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))

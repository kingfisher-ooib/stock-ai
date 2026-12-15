"""Bind user-supplied MARKETSPEED screenshots to pinned CSV originals.

The screenshots are manually transcribed evidence.  This auditor checks the
transcription against immutable image and CSV hashes and limits every finding
to the rows visible in the image.  It never treats the screenshot as proof of
an export click, capture time, or market-volume semantics.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_DOWN
import hashlib
import io
import json
from pathlib import Path

from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes


_PRICE_FIELDS = ('open', 'high', 'low', 'close')
_CSV_FIELDS = dict(open='始値', high='高値', low='安値', close='終値', volume='出来高')


def _csv_rows(directory: Path, manifest_sha256: str):
    manifest_raw = verified_bytes(directory / 'manifest.json', manifest_sha256)
    manifest = json.loads(manifest_raw, object_pairs_hook=_object)
    raw = verified_bytes(directory / 'original.csv', manifest.get('sha256'))
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''))
    required = set(_CSV_FIELDS.values()) | {'日付'}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise ValueError('invalid CSV header')
    rows = {}
    for item in reader:
        try:
            day = date.fromisoformat(item['日付'].replace('/', '-')).isoformat()
            values = {name: Decimal(item[column].replace(',', ''))
                      for name, column in _CSV_FIELDS.items()}
        except (AttributeError, InvalidOperation, TypeError, ValueError, KeyError) as exc:
            raise ValueError('invalid CSV row') from exc
        if day in rows:
            raise ValueError('duplicate CSV date')
        rows[day] = values
    return manifest, rows, hashlib.sha256(raw).hexdigest()


def audit_rakuten_screen_binding(screen_directory, *, manifest_sha256,
                                 csv_directory, csv_manifest_sha256,
                                 symbol, as_of):
    """Verify visible screenshot rows against one pinned Rakuten CSV."""
    if symbol not in CANDIDATES:
        raise ValueError('unexpected candidate')
    screen_root = Path(screen_directory).resolve()
    manifest_raw = verified_bytes(screen_root / 'manifest.json', manifest_sha256)
    manifest = json.loads(manifest_raw, object_pairs_hook=_object)
    if manifest.get('source') != 'user-provided visual evidence; MARKETSPEED for Mac':
        raise ValueError('invalid screenshot source')
    if manifest.get('symbol') != symbol or manifest.get('venue_label') != '東証P':
        raise ValueError('visible symbol or venue mismatch')
    if manifest.get('interval_label') != '日々' or manifest.get('price_display_label') != '修正株価':
        raise ValueError('unexpected screen selection')
    if manifest.get('actual_capture_time') != 'unknown':
        raise ValueError('unverified capture time claim')
    if timestamp(manifest.get('received_at_utc')) > timestamp(as_of):
        raise ValueError('screenshot received after as-of')
    if manifest.get('qualified_for_real_data') is not False:
        raise ValueError('screenshot must not claim market qualification')
    if manifest.get('contains_sensitive_account_context') is not True:
        raise ValueError('sensitive screenshot declaration required')
    image = verified_bytes(screen_root / 'original.png', manifest.get('sha256'))
    if len(image) != manifest.get('bytes'):
        raise ValueError('screenshot byte count mismatch')
    csv_manifest, csv_rows, csv_sha256 = _csv_rows(Path(csv_directory).resolve(), csv_manifest_sha256)
    if csv_manifest.get('user_filename') != f'{symbol}.csv':
        raise ValueError('CSV filename claim does not match symbol')
    transform = manifest.get('visible_price_transform')
    if not isinstance(transform, dict) or set(transform) != {'csv_divisor', 'display_quantum', 'rounding'}:
        raise ValueError('invalid visible price transform')
    try:
        divisor = Decimal(transform['csv_divisor'])
        quantum = Decimal(transform['display_quantum'])
    except (InvalidOperation, TypeError) as exc:
        raise ValueError('invalid visible price transform') from exc
    if divisor <= 0 or quantum <= 0 or transform['rounding'] != 'ROUND_DOWN':
        raise ValueError('unsupported visible price transform')
    observations = manifest.get('visible_rows')
    if not isinstance(observations, list) or not observations:
        raise ValueError('visible rows required')
    seen = set(); comparisons = []
    for observed in observations:
        if not isinstance(observed, dict) or set(observed) != {'date', *_PRICE_FIELDS, 'volume'}:
            raise ValueError('invalid visible row')
        day = date.fromisoformat(observed['date']).isoformat()
        if day in seen or day not in csv_rows:
            raise ValueError('duplicate or absent visible date')
        seen.add(day); raw = csv_rows[day]; differences = []
        for field in _PRICE_FIELDS:
            try:
                screen_value = Decimal(observed[field])
            except (InvalidOperation, TypeError) as exc:
                raise ValueError('invalid visible price') from exc
            expected = (raw[field] / divisor).quantize(quantum, rounding=ROUND_DOWN)
            if screen_value != expected:
                differences.append(field)
        try:
            screen_volume = Decimal(observed['volume'])
        except (InvalidOperation, TypeError) as exc:
            raise ValueError('invalid visible volume') from exc
        if screen_volume != raw['volume']:
            differences.append('volume')
        comparisons.append({'date': day, 'status': 'MATCH' if not differences else 'DIFFERENCES',
                            'differing_fields': differences})
    if any(row['status'] != 'MATCH' for row in comparisons):
        raise ValueError('visible screenshot rows differ from pinned CSV')
    count = len(comparisons)
    return {
        'symbol': symbol,
        'screen_sha256': hashlib.sha256(image).hexdigest(),
        'screen_manifest_sha256': manifest_sha256,
        'csv_sha256': csv_sha256,
        'csv_manifest_sha256': csv_manifest_sha256,
        'received_at_utc': manifest['received_at_utc'],
        'capture_time': 'unknown',
        'venue_label': '東証P',
        'interval_label': '日々',
        'screen_price_display': '修正株価',
        'visible_price_transform': transform,
        'visible_rows': count,
        'comparisons': comparisons,
        'instrument_identity': f'corroborated_by_symbol_label_and_{count}_visible_OHLCV_rows',
        'price_basis': 'CSV is the unadjusted-scale counterpart of the visible adjusted display for visible rows',
        'volume_unit_market_scope': 'unconfirmed',
        'export_action_binding': 'unconfirmed',
        'qualified_for_real_data': False,
        'pnl_runs': 0,
    }

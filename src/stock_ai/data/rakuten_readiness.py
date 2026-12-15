"""Audit user-supplied Rakuten CSVs alongside the pinned J-Quants inventory.

This module records source presence and byte-for-byte overlap diagnostics.  It
does not turn a broker export into certified market data: the CSV format does
not identify the instrument, adjustment method, volume unit or venue.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
from pathlib import Path

import yaml

from stock_ai.data.coverage_inventory import _inside, inventory_coverage
from stock_ai.data.jquants_audit import _object
from stock_ai.data.jquants_range import audit_jquants_range
from stock_ai.data.market_calendar import spot_sessions
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes
from stock_ai.data.rakuten_screen_audit import audit_rakuten_screen_binding


_REQUIRED = {'日付', '始値', '高値', '安値', '終値', '出来高'}


def _one(manifest, *names):
    values = [manifest[name] for name in names if name in manifest]
    if len(values) != 1:
        raise ValueError(f'exactly one of {names!r} required')
    return values[0]


def audit_rakuten_export(directory, *, manifest_sha256, symbol, allowed_sessions, as_of):
    """Re-read one original and preserve unknown source semantics as blockers."""
    if symbol not in CANDIDATES:
        raise ValueError('unexpected candidate')
    root = Path(directory).resolve()
    manifest_raw = verified_bytes(root / 'manifest.json', manifest_sha256)
    manifest = json.loads(manifest_raw, object_pairs_hook=_object)
    source = manifest.get('source')
    if not isinstance(source, str) or 'user-provided' not in source or 'MARKETSPEED for Mac' not in source:
        raise ValueError('user-provided MARKETSPEED source declaration required')
    received = _one(manifest, 'received_at_utc')
    if timestamp(received) > timestamp(as_of):
        raise ValueError('Rakuten export received after as-of')
    export_at = _one(manifest, 'actual_export_time', 'export_at')
    price_basis = _one(manifest, 'price_basis', 'requested_price_basis')
    volume_scope = _one(manifest, 'volume_unit_market_scope', 'volume_scope_unit')
    if export_at != 'unknown':
        raise ValueError('unexpected unverified export time claim')
    if not isinstance(price_basis, str) or not any(x in price_basis for x in ('not independently confirmed', 'verification pending')):
        raise ValueError('price adjustment basis must remain unconfirmed')
    if volume_scope != 'unconfirmed':
        raise ValueError('volume unit and market scope must remain unconfirmed')
    if manifest.get('qualified_for_real_data') is not False and manifest.get('eligible_for_strategy_evaluation') is not False:
        raise ValueError('manual source must not claim market qualification')
    raw = verified_bytes(root / 'original.csv', manifest.get('sha256'))
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''))
    if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)) or not _REQUIRED.issubset(reader.fieldnames):
        raise ValueError('invalid Rakuten CSV header')
    allowed = set(allowed_sessions); rows = [] ; seen = set()
    for item in reader:
        try:
            token = item['日付'].replace('/', '-')
            day = date.fromisoformat(token).isoformat()
            prices = tuple(Decimal(item[k].replace(',', '')) for k in ('始値', '高値', '安値', '終値'))
            volume = Decimal(item['出来高'].replace(',', ''))
        except (AttributeError, InvalidOperation, TypeError, ValueError, KeyError) as exc:
            raise ValueError('invalid Rakuten CSV row') from exc
        if (token != day or day not in allowed or day in seen or
                any(not value.is_finite() or value <= 0 for value in prices) or
                not prices[2] <= min(prices[0], prices[3]) <= max(prices[0], prices[3]) <= prices[1] or
                not volume.is_finite() or volume < 0 or volume != volume.to_integral_value()):
            raise ValueError('invalid, duplicate or out-of-calendar Rakuten row')
        seen.add(day)
        rows.append(dict(symbol=symbol, date=day,
                         ohlcv=tuple(str(x) for x in prices) + (str(volume.to_integral_value()),)))
    if len(rows) != manifest.get('rows'):
        raise ValueError('Rakuten manifest row count mismatch')
    if not rows:
        raise ValueError('empty Rakuten export')
    # Early intake manifests did not all carry explicit range fields.  When
    # present they are assertions and must match; absence is retained as an
    # audit limitation instead of being backfilled into the original.
    observed_days=[row['date'] for row in rows]
    if ('date_min' in manifest and min(observed_days) != manifest['date_min']) or (
            'date_max' in manifest and max(observed_days) != manifest['date_max']):
        raise ValueError('Rakuten manifest date range mismatch')
    return dict(directory=str(root), manifest_sha256=manifest_sha256,
                raw_sha256=hashlib.sha256(raw).hexdigest(), received_at_utc=received,
                export_at=export_at, instrument_identity='unconfirmed_csv_has_no_symbol',
                price_adjustment_basis=price_basis, volume_unit_market_scope=volume_scope,
                rows=rows, qualified_for_real_data=False)


def audit_rakuten_readiness(*, source_root, config_path, config_sha256, calendar_path,
        calendar_sha256, snapshot_index_path, snapshot_index_sha256,
        rakuten_index_path, rakuten_index_sha256, as_of,
        screen_index_path=None, screen_index_sha256=None):
    """Connect Rakuten originals to the existing coverage and overlap checks."""
    root = Path(source_root).resolve()
    config_file = _inside(root, config_path); calendar_file = _inside(root, calendar_path)
    snapshots = json.loads(verified_bytes(_inside(root, snapshot_index_path), snapshot_index_sha256),
                           object_pairs_hook=_object)
    baseline = inventory_coverage(source_root=root, config_path=config_file, config_sha256=config_sha256,
        calendar_path=calendar_file, calendar_sha256=calendar_sha256, snapshots=snapshots, as_of=as_of)
    calendar = json.loads(verified_bytes(calendar_file, calendar_sha256), object_pairs_hook=_object)
    fixed_sessions = calendar['sessions']; fixed = set(fixed_sessions)
    holiday = next(source for source in calendar['sources'] if source['name'] == 'cabinet-holidays')
    config = yaml.safe_load(verified_bytes(config_file, config_sha256))
    extended = spot_sessions(verified_bytes(_inside(root, holiday['path']), holiday['sha256']),
                             start=f"{int(fixed_sessions[0][:4])-1}-01-01", end=fixed_sessions[-1])
    warmup = set()
    for start, _ in config['periods'].values():
        prior = [day for day in extended if day < start][-60:]
        if len(prior) != 60:
            raise ValueError('insufficient warmup calendar')
        warmup.update(prior)
    warmup -= fixed
    allowed = fixed | warmup
    index = json.loads(verified_bytes(_inside(root, rakuten_index_path), rakuten_index_sha256),
                       object_pairs_hook=_object)
    if not isinstance(index, list) or not index:
        raise ValueError('Rakuten source index required')
    manual = {symbol: {} for symbol in CANDIDATES}; source_records = []
    for spec in index:
        if not isinstance(spec, dict) or set(spec) != {'symbol', 'directory', 'manifest_sha256'}:
            raise ValueError('invalid Rakuten source index row')
        audit = audit_rakuten_export(_inside(root, spec['directory']), manifest_sha256=spec['manifest_sha256'],
                                     symbol=spec['symbol'], allowed_sessions=allowed, as_of=as_of)
        for row in audit.pop('rows'):
            if row['date'] in manual[row['symbol']]:
                raise ValueError('duplicate Rakuten day across selected originals')
            manual[row['symbol']][row['date']] = row['ohlcv']
        audit['directory'] = str(Path(audit['directory']).relative_to(root))
        source_records.append(dict(symbol=spec['symbol'], **audit))
    if (screen_index_path is None) != (screen_index_sha256 is None):
        raise ValueError('screen index path and hash must be supplied together')
    screen_bindings = []
    if screen_index_path is not None:
        screen_index = json.loads(verified_bytes(_inside(root, screen_index_path), screen_index_sha256),
                                  object_pairs_hook=_object)
        if not isinstance(screen_index, list) or not screen_index:
            raise ValueError('screenshot source index required')
        for spec in screen_index:
            if not isinstance(spec, dict) or set(spec) != {
                    'symbol','screen_directory','screen_manifest_sha256',
                    'csv_directory','csv_manifest_sha256'}:
                raise ValueError('invalid screenshot source index row')
            binding = audit_rakuten_screen_binding(
                _inside(root, spec['screen_directory']),
                manifest_sha256=spec['screen_manifest_sha256'],
                csv_directory=_inside(root, spec['csv_directory']),
                csv_manifest_sha256=spec['csv_manifest_sha256'],
                symbol=spec['symbol'], as_of=as_of)
            binding['screen_directory'] = spec['screen_directory']
            binding['csv_directory'] = spec['csv_directory']
            screen_bindings.append(binding)
        by_csv = {binding['csv_directory']: binding for binding in screen_bindings}
        if len(by_csv) != len(screen_bindings):
            raise ValueError('duplicate screenshot binding for CSV source')
        found = set()
        for source in source_records:
            binding = by_csv.get(source['directory'])
            if binding is None:
                continue
            if source['symbol'] != binding['symbol'] or source['raw_sha256'] != binding['csv_sha256']:
                raise ValueError('screenshot binding does not match audited source')
            found.add(source['directory'])
            source['screen_corroboration'] = {
                'visible_rows': binding['visible_rows'],
                'instrument_identity': binding['instrument_identity'],
                'price_basis': binding['price_basis'],
                'screen_sha256': binding['screen_sha256'],
                'scope': 'visible_rows_only_not_export_action',
            }
        if found != set(by_csv):
            raise ValueError('screenshot binding targets an unselected CSV source')
    # Re-audit the selected J-Quants bytes, then compare every source overlap.
    jq = {symbol: {} for symbol in CANDIDATES}
    for spec in snapshots:
        if spec.get('format', 'jquants_day_v1') != 'jquants_range_v1':
            continue
        result = audit_jquants_range(_inside(root, spec['directory']),
            manifest_sha256=spec['manifest_sha256'], sessions=fixed_sessions, as_of=as_of)
        for row in result['rows']:
            if row['status'] != 'raw_ohlcv_available':
                continue
            key = row['date']; symbol = row['symbol']
            # The range auditor intentionally exposes floats for legacy callers;
            # convert through their shortest decimal spelling, not the binary
            # float's exact Decimal expansion.
            values = tuple(str(Decimal(str(row['ohlc'][name]))) for name in ('open','high','low','close')) + (str(Decimal(str(row['volume']))),)
            if key in jq[symbol]:
                raise ValueError('duplicate J-Quants row during overlap audit')
            jq[symbol][key] = values
    inventory=[]
    for symbol in CANDIDATES:
        overlaps = sorted(set(manual[symbol]) & set(jq[symbol]))
        comparisons=[]
        for day in overlaps:
            differences=[name for name,a,b in zip(('open','high','low','close','volume'), manual[symbol][day], jq[symbol][day])
                         if Decimal(a) != Decimal(b)]
            comparisons.append(dict(date=day, status='MATCH' if not differences else 'DIFFERENCES',
                                    differing_fields=differences))
        fixed_manual=set(manual[symbol]) & fixed; warm_manual=set(manual[symbol]) & warmup
        fixed_union=set(jq[symbol]) | fixed_manual
        corroborated = [binding for binding in screen_bindings if binding['symbol'] == symbol]
        identity_blocker = ('instrument_identity_unconfirmed_for_exports_without_visible_binding'
                            if corroborated else 'instrument_identity_unconfirmed')
        price_blocker = ('price_adjustment_basis_unconfirmed_outside_visible_binding'
                         if corroborated else 'price_adjustment_basis_unconfirmed')
        metadata_blockers=[identity_blocker, price_blocker,
                           'volume_unit_and_market_scope_unconfirmed','historical_export_time_unconfirmed']
        if any(row['status']=='DIFFERENCES' for row in comparisons):
            metadata_blockers.append('jquants_overlap_difference')
        inventory.append(dict(symbol=symbol, fixed_expected=len(fixed),
            baseline_jquants_raw=len(jq[symbol]), rakuten_fixed_rows=len(fixed_manual),
            jquants_rakuten_overlap=len(overlaps), overlap_comparisons=comparisons,
            fixed_union_raw=len(fixed_union), fixed_missing_sessions=sorted(fixed-set(fixed_union)),
            warmup_expected=len(warmup), rakuten_warmup_rows=len(warm_manual),
            warmup_missing_sessions=sorted(warmup-warm_manual), metadata_blockers=metadata_blockers,
            screen_corroborated_exports=len(corroborated),
            screen_corroborated_visible_rows=sum(row['visible_rows'] for row in corroborated),
            calendar_and_halt_status='reconstructed_general_calendar_exceptional_halts_unverified',
            qualified_for_real_data=False))
    return dict(role='rakuten_originals_connected_to_existing_audit_not_quality_certification',
        as_of=timestamp(as_of).isoformat(), config_sha256=config_sha256, calendar_sha256=calendar_sha256,
        snapshot_index_sha256=snapshot_index_sha256, rakuten_index_sha256=rakuten_index_sha256,
        screen_index_sha256=screen_index_sha256, screen_bindings=screen_bindings,
        baseline_status=baseline['status'], sources=source_records, inventory=inventory,
        qualified_for_real_data=False, authorized_runs=0, pnl_runs=0,
        limitations=['Raw source presence is not price, volume, calendar or halt certification',
                     'CSV instrument identity depends on the user-supplied filename',
                     'Screenshot corroboration is limited to visible rows and does not prove the export action',
                     'Overlap agreement may share an upstream market-data source and is not independent verification'])

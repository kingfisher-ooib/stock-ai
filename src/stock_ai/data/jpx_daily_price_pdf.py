"""Extract and compare official JPX daily session prices from monthly PDFs."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re

from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import verified_bytes


_LINE = re.compile(r'^(?P<day>\d{8})\s+(?P<code>\d{5})\s+(?P<body>.+)$')


def _value(token):
    if token in {'-', '－'}:
        return None
    try:
        value = Decimal(token.replace(',', ''))
    except (AttributeError, InvalidOperation) as exc:
        raise ValueError('invalid JPX price token') from exc
    if not value.is_finite() or value <= 0:
        raise ValueError('invalid JPX price token')
    return value


def parse_jpx_daily_price_pages(page_texts, *, symbols, year_month):
    """Parse target ETF lines and derive daily OHLC from morning/afternoon prices."""
    if not re.fullmatch(r'\d{4}-\d{2}', year_month):
        raise ValueError('invalid year-month')
    wanted = set(symbols)
    if not wanted or any(not re.fullmatch(r'\d{4}', symbol) for symbol in wanted):
        raise ValueError('invalid symbols')
    rows = []
    for page_number, text in enumerate(page_texts, 1):
        if not isinstance(text, str):
            raise ValueError('page text required')
        for line in text.splitlines():
            match = _LINE.match(line.strip())
            if match is None:
                continue
            code = match.group('code')
            symbol = code[:4]
            if symbol not in wanted or code[4] != '0':
                continue
            raw_day = match.group('day')
            day = date.fromisoformat(f'{raw_day[:4]}-{raw_day[4:6]}-{raw_day[6:]}').isoformat()
            if not day.startswith(year_month + '-'):
                raise ValueError('target symbol outside expected month')
            parts = match.group('body').split()
            if len(parts) < 9:
                raise ValueError('target JPX line lacks session fields')
            name = ' '.join(parts[:-8])
            values = [_value(token) for token in parts[-8:]]
            morning = values[:4]; afternoon = values[4:]
            sessions = [session for session in (morning, afternoon) if any(value is not None for value in session)]
            if not sessions or any(any(value is None for value in session) for session in sessions):
                raise ValueError('partial JPX session price row')
            opens = [session[0] for session in sessions]
            highs = [session[1] for session in sessions]
            lows = [session[2] for session in sessions]
            closes = [session[3] for session in sessions]
            if any(low > min(open_, close) or max(open_, close) > high
                   for open_, high, low, close in sessions):
                raise ValueError('invalid JPX session OHLC')
            rows.append({
                'symbol': symbol, 'date': day, 'page_one_based': page_number,
                'instrument_name': name,
                'daily_ohlc': {
                    'open': str(opens[0]), 'high': str(max(highs)),
                    'low': str(min(lows)), 'close': str(closes[-1]),
                },
                'morning_ohlc': [None if value is None else str(value) for value in morning],
                'afternoon_ohlc': [None if value is None else str(value) for value in afternoon],
            })
    keys = [(row['symbol'], row['date']) for row in rows]
    if len(keys) != len(set(keys)):
        raise ValueError('duplicate JPX symbol-date row')
    return rows


def compare_jpx_daily_prices(*, official_rows, csv_rows, symbols, expected_sessions):
    """Require complete official daily prices and compare them with pinned CSV rows."""
    expected = {(symbol, day) for symbol in symbols for day in expected_sessions}
    official = {(row['symbol'], row['date']): row for row in official_rows}
    if set(official) != expected:
        missing = sorted(expected - set(official))
        extra = sorted(set(official) - expected)
        raise ValueError(f'official daily price coverage mismatch missing={missing} extra={extra}')
    comparisons = []
    for key in sorted(expected):
        if key not in csv_rows:
            raise ValueError('CSV row missing for official comparison')
        differences = []
        for field in ('open', 'high', 'low', 'close'):
            if Decimal(official[key]['daily_ohlc'][field]) != Decimal(csv_rows[key][field]):
                differences.append(field)
        comparisons.append({
            'symbol': key[0], 'date': key[1],
            'official_page_one_based': official[key]['page_one_based'],
            'status': 'MATCH' if not differences else 'DIFFERENCES',
            'differing_fields': differences,
        })
    return {
        'expected_symbol_days': len(expected),
        'official_symbol_days': len(official),
        'matched_symbol_days': sum(row['status'] == 'MATCH' for row in comparisons),
        'differing_symbol_days': sum(row['status'] == 'DIFFERENCES' for row in comparisons),
        'comparisons': comparisons,
        'official_price_certification_scope': 'daily_OHLC_derived_from_official_morning_and_afternoon_prices',
        'full_day_price_presence': True,
        'volume_certified': False,
        'intraday_halts_certified': False,
        'qualified_for_real_data': False,
        'pnl_runs': 0,
    }


def bind_jpx_daily_price_audit(*, source_root, audit_path, audit_sha256, as_of):
    """Bind an audit result to its unchanged official PDF without widening scope."""
    root = Path(source_root).resolve()
    path = Path(audit_path); path = (root / path).resolve() if not path.is_absolute() else path.resolve()
    if not path.is_relative_to(root):
        raise ValueError('daily price audit outside repository')
    audit = json.loads(verified_bytes(path, audit_sha256), object_pairs_hook=_object)
    if audit.get('role') != 'official_jpx_daily_price_certification_without_volume_or_intraday_halt_certification':
        raise ValueError('unexpected official daily price audit role')
    if timestamp(audit.get('as_of')) > timestamp(as_of):
        raise ValueError('official daily price audit after as-of')
    comparison = audit.get('comparison', {})
    if (comparison.get('expected_symbol_days') != comparison.get('official_symbol_days')
            or comparison.get('expected_symbol_days') != comparison.get('matched_symbol_days')
            or comparison.get('differing_symbol_days') != 0
            or comparison.get('volume_certified') is not False
            or comparison.get('intraday_halts_certified') is not False
            or audit.get('qualified_for_real_data') is not False
            or audit.get('authorized_runs') != 0 or audit.get('pnl_runs') != 0):
        raise ValueError('official daily price audit must remain complete-price-only and blocked')
    source = audit.get('source', {})
    directory = (root / source.get('directory', '')).resolve()
    if not directory.is_relative_to(root):
        raise ValueError('official PDF source outside repository')
    manifest_raw = verified_bytes(directory / 'manifest.json', source.get('manifest_sha256'))
    manifest = json.loads(manifest_raw, object_pairs_hook=_object)
    raw = verified_bytes(directory / 'original.pdf', source.get('raw_sha256'))
    if manifest.get('sha256') != source.get('raw_sha256') or len(raw) != manifest.get('bytes'):
        raise ValueError('official PDF provenance mismatch')
    return {
        'status': 'OFFICIAL_DAILY_PRICE_BOUND_VOLUME_AND_INTRADAY_HALTS_BLOCKED',
        'year_month': audit.get('year_month'),
        'matched_symbol_days': comparison['matched_symbol_days'],
        'source_raw_sha256': source['raw_sha256'],
        'volume_certified': False,
        'intraday_halts_certified': False,
        'qualified_for_real_data': False,
        'authorized_runs': 0,
        'pnl_runs': 0,
    }


def bind_jpx_daily_price_period_audit(*,source_root,audit_path,audit_sha256,as_of):
    """Bind an ordered index of monthly audits without widening price-only scope."""
    root=Path(source_root).resolve();path=Path(audit_path)
    path=(root/path).resolve() if not path.is_absolute() else path.resolve()
    if not path.is_relative_to(root):raise ValueError('daily price period audit outside repository')
    value=json.loads(verified_bytes(path,audit_sha256),object_pairs_hook=_object)
    if (value.get('role')!='official_jpx_daily_price_period_index_without_volume_or_intraday_halt_certification'
            or timestamp(value.get('as_of'))>timestamp(as_of)
            or value.get('qualified_for_real_data') is not False
            or value.get('authorized_runs')!=0 or value.get('pnl_runs')!=0):
        raise ValueError('blocked official daily price period index required')
    specs=value.get('audits')
    if not isinstance(specs,list) or not specs:
        raise ValueError('monthly official daily price audits required')
    months=[];bindings=[]
    for spec in specs:
        binding=bind_jpx_daily_price_audit(source_root=root,audit_path=spec.get('path'),
            audit_sha256=spec.get('sha256'),as_of=as_of)
        if binding['year_month']!=spec.get('year_month'):
            raise ValueError('official daily price index month mismatch')
        months.append(binding['year_month']);bindings.append(binding)
    if months!=sorted(set(months)):
        raise ValueError('ordered unique official daily price months required')
    ordinals=[int(month[:4])*12+int(month[5:])-1 for month in months]
    if ordinals!=list(range(ordinals[0],ordinals[-1]+1)):
        raise ValueError('contiguous official daily price months required')
    matched=sum(row['matched_symbol_days'] for row in bindings)
    if value.get('matched_symbol_days')!=matched:
        raise ValueError('official daily price period count mismatch')
    return {'status':'OFFICIAL_DAILY_PRICE_PERIOD_BOUND_VOLUME_AND_INTRADAY_HALTS_BLOCKED',
        'months':months,'month_count':len(months),
        'matched_symbol_days':matched,
        'monthly_bindings':bindings,'volume_certified':False,'intraday_halts_certified':False,
        'qualified_for_real_data':False,'authorized_runs':0,'pnl_runs':0,'sha256':audit_sha256}

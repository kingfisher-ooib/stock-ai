"""Parse and bind JPX daily stock reports without widening their evidence scope."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re

from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import verified_bytes


_HTML_LINK = re.compile(r'href="(?P<url>[^"]*/stq_(?P<day>\d{8})\.pdf)"')
_SYMBOL_LINE = re.compile(
    r'^\s*(?P<symbol>\d{4})(?:\s+(?P<marker>[A-Z]+))?\s+(?P<unit>\d+)\s+'
    r'(?P<name>.*?)\s{2,}(?P<values>.+?)\s*$')


def parse_stock_report_links(raw, *, suffix):
    """Return ordered (trade date, stock-report URL) pairs from a JPX link list."""
    if suffix not in {'.html', '.json'}:
        raise ValueError('unsupported JPX daily report link-list format')
    try:
        text = raw.decode('utf-8')
    except (AttributeError, UnicodeDecodeError) as exc:
        raise ValueError('invalid JPX daily report link list') from exc
    if suffix == '.html':
        pairs = [(m.group('day'), m.group('url')) for m in _HTML_LINK.finditer(text)]
    else:
        value = json.loads(text, object_pairs_hook=_object)
        rows = value.get('TableDatas')
        if not isinstance(rows, list):
            raise ValueError('JPX daily report rows missing')
        pairs = []
        for row in rows:
            day = row.get('TradeDate'); url = row.get('Stocks')
            if (not isinstance(day, str) or not re.fullmatch(r'\d{8}', day)
                    or not isinstance(url, str)
                    or not url.endswith(f'/stq_{day}.pdf')):
                raise ValueError('invalid JPX stock report link')
            pairs.append((day, url))
    if not pairs:
        raise ValueError('JPX stock report links missing')
    normalized = sorted(pairs)
    if len(normalized) != len(set(normalized)) or len({day for day, _ in normalized}) != len(normalized):
        raise ValueError('duplicate JPX stock report link')
    return normalized


def _number(token, *, allow_dash=False):
    if token == '－' and allow_dash:
        return None
    try:
        value = Decimal(token.replace(',', ''))
    except (AttributeError, InvalidOperation) as exc:
        raise ValueError('invalid JPX stock report number') from exc
    if not value.is_finite() or value < 0:
        raise ValueError('invalid JPX stock report number')
    return value


def parse_stock_report_pages(page_texts, *, trade_date, symbols):
    """Parse the regular-auction rows from layout-preserving PDF page text."""
    day = date.fromisoformat(trade_date).isoformat()
    wanted = set(symbols)
    if not wanted or any(not re.fullmatch(r'\d{4}', symbol) for symbol in wanted):
        raise ValueError('invalid symbols')
    rows = []
    for page_number, text in page_texts:
        if not isinstance(page_number, int) or page_number < 1 or not isinstance(text, str):
            raise ValueError('invalid JPX stock report page')
        # The 8-1 section is ToSTNeT single-issue trading, not the auction row.
        if re.search(r'\b8-1-\s*\d+', text[:800]):
            continue
        for line in text.splitlines():
            match = _SYMBOL_LINE.match(line)
            if match is None or match.group('symbol') not in wanted:
                continue
            parts = re.split(r'\s{2,}', match.group('values').strip())
            if len(parts) != 13:
                raise ValueError('JPX auction row column count mismatch')
            session_values = [_number(token, allow_dash=True) for token in parts[:8]]
            morning, afternoon = session_values[:4], session_values[4:]
            sessions = [values for values in (morning, afternoon) if any(v is not None for v in values)]
            if not sessions or any(any(v is None for v in values) for values in sessions):
                raise ValueError('partial JPX auction session row')
            if any(low > min(open_, close) or max(open_, close) > high
                   for open_, high, low, close in sessions):
                raise ValueError('invalid JPX auction OHLC')
            volume_thousands = _number(parts[-2])
            volume = volume_thousands * 1000
            if volume != volume.to_integral_value():
                raise ValueError('non-integral JPX auction volume')
            rows.append({
                'symbol': match.group('symbol'), 'date': day,
                'page_one_based': page_number, 'instrument_name': match.group('name'),
                'market_marker': match.group('marker'),
                'trading_unit': int(match.group('unit')),
                'daily_ohlc': {'open': str(sessions[0][0]),
                    'high': str(max(values[1] for values in sessions)),
                    'low': str(min(values[2] for values in sessions)),
                    'close': str(sessions[-1][3])},
                'auction_volume': str(volume.to_integral_value()),
                'reported_volume_thousand_units': str(volume_thousands),
            })
    keys = [(row['symbol'], row['date']) for row in rows]
    if len(keys) != len(set(keys)):
        raise ValueError('duplicate JPX auction row')
    if {row['symbol'] for row in rows} != wanted:
        raise ValueError('target JPX auction rows missing')
    return sorted(rows, key=lambda row: row['symbol'])


def compare_stock_reports(*, official_rows, daily_rows, symbols, expected_sessions):
    """Compare official auction OHLCV with the pinned fixed-period daily union."""
    expected = {(symbol, day) for symbol in symbols for day in expected_sessions}
    official = {(row['symbol'], row['date']): row for row in official_rows}
    daily = {(row['symbol'], row['date']): row for row in daily_rows}
    if set(official) != expected or not expected.issubset(daily):
        raise ValueError('JPX daily stock report coverage mismatch')
    comparisons = []
    for key in sorted(expected):
        different = []
        for field in ('open', 'high', 'low', 'close'):
            if Decimal(official[key]['daily_ohlc'][field]) != Decimal(daily[key]['ohlc'][field]):
                different.append(field)
        if Decimal(official[key]['auction_volume']) != Decimal(daily[key]['volume']):
            different.append('volume')
        comparisons.append({'symbol': key[0], 'date': key[1],
            'official_page_one_based': official[key]['page_one_based'],
            'status': 'MATCH' if not different else 'DIFFERENCES',
            'differing_fields': different})
    return {
        'expected_symbol_days': len(expected), 'official_symbol_days': len(official),
        'matched_symbol_days': sum(row['status'] == 'MATCH' for row in comparisons),
        'differing_symbol_days': sum(row['status'] == 'DIFFERENCES' for row in comparisons),
        'differing_field_counts': {field: sum(field in row['differing_fields'] for row in comparisons)
            for field in ('open', 'high', 'low', 'close', 'volume')},
        'comparisons': comparisons,
        'scope': 'JPX_regular_auction_daily_OHLC_and_trading_volume',
        'intraday_or_exceptional_halts_certified': False,
        'qualified_for_full_fixed_period': False,
        'qualified_for_real_data': False, 'authorized_runs': 0, 'pnl_runs': 0,
    }


def bind_stock_report_audit(*, source_root, audit_path, audit_sha256, as_of):
    """Recheck every pinned source hash and keep the incomplete-period gate closed."""
    root = Path(source_root).resolve(); path = Path(audit_path)
    path = (root / path).resolve() if not path.is_absolute() else path.resolve()
    if not path.is_relative_to(root):
        raise ValueError('JPX stock report audit outside repository')
    value = json.loads(verified_bytes(path, audit_sha256), object_pairs_hook=_object)
    comparison = value.get('comparison', {})
    if (value.get('role') != 'official_jpx_daily_stock_report_partial_period_audit'
            or timestamp(value.get('as_of')) > timestamp(as_of)
            or comparison.get('expected_symbol_days') != comparison.get('official_symbol_days')
            or comparison.get('expected_symbol_days') != comparison.get('matched_symbol_days')
            or comparison.get('differing_symbol_days') != 0
            or comparison.get('intraday_or_exceptional_halts_certified') is not False
            or comparison.get('qualified_for_full_fixed_period') is not False
            or value.get('qualified_for_real_data') is not False
            or value.get('authorized_runs') != 0 or value.get('pnl_runs') != 0):
        raise ValueError('complete but partial-period blocked JPX stock report audit required')
    sources = value.get('sources')
    if not isinstance(sources, list) or len(sources) != value.get('report_count'):
        raise ValueError('JPX stock report source inventory mismatch')
    link_sources = value.get('link_list_sources')
    if not isinstance(link_sources, list) or not link_sources:
        raise ValueError('JPX stock report link-list sources required')
    for source in link_sources:
        raw = verified_bytes(root / source.get('path', ''), source.get('sha256'))
        if len(raw) != source.get('bytes'):
            raise ValueError('JPX stock report link-list provenance mismatch')
    dates = []
    for source in sources:
        raw = verified_bytes(root / source.get('path', ''), source.get('sha256'))
        if len(raw) != source.get('bytes') or not raw.startswith(b'%PDF-'):
            raise ValueError('JPX stock report provenance mismatch')
        dates.append(source.get('trade_date'))
    if dates != sorted(set(dates)):
        raise ValueError('ordered unique JPX stock report sources required')
    return {'status': 'OFFICIAL_DAILY_OHLCV_PARTIAL_PERIOD_BOUND_FULL_PERIOD_AND_HALTS_BLOCKED',
        'start': dates[0], 'end': dates[-1], 'report_count': len(dates),
        'matched_symbol_days': comparison['matched_symbol_days'],
        'full_fixed_period_certified': False, 'intraday_or_exceptional_halts_certified': False,
        'qualified_for_real_data': False, 'authorized_runs': 0, 'pnl_runs': 0,
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}

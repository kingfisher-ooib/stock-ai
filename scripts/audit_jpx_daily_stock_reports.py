"""Audit preserved JPX daily stock reports against the pinned fixed daily union; no PnL."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from pypdf import PdfReader

from audit_full_period_monthly_aggregate import _daily_union
from stock_ai.data.jpx_daily_stock_report import (
    compare_stock_reports, parse_stock_report_links, parse_stock_report_pages)
from stock_ai.data.official_inventory import CANDIDATES


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'data/raw/manual-jpx-daily-stock-reports-2026-20261205-v1'
START = '2026-01-05'
END = '2026-11-13'


def _utc_mtime(path):
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--as-of', required=True)
    args = parser.parse_args()
    as_of = datetime.fromisoformat(args.as_of.replace('Z', '+00:00'))
    if as_of.tzinfo is None or as_of > datetime.now(timezone.utc):
        raise ValueError('valid non-future as-of required')
    output = (ROOT / args.output).resolve() if not args.output.is_absolute() else args.output.resolve()
    if not output.is_relative_to(ROOT):
        raise ValueError('output outside repository')
    if output.exists():
        raise FileExistsError(output)

    links = []
    link_sources = []
    for path in sorted((SOURCE / 'link-lists').iterdir()):
        pairs = parse_stock_report_links(path.read_bytes(), suffix=path.suffix)
        links.extend(pairs)
        link_sources.append({'path': str(path.relative_to(ROOT)), 'sha256': _sha(path),
            'bytes': path.stat().st_size, 'retrieved_at_utc': _utc_mtime(path),
            'source_url': ('https://www.jpx.co.jp/automation/markets/statistics-equities/'
                f'daily/json/{path.name}')})
    selected = sorted((day, url) for day, url in links
                      if START.replace('-', '') <= day <= END.replace('-', ''))
    if len(selected) != len(set(selected)) or len({day for day, _ in selected}) != len(selected):
        raise ValueError('duplicate selected JPX report')

    fixed_sessions, daily_rows, origin_counts, _ = _daily_union(args.as_of)
    expected_sessions = [day for day in fixed_sessions if START <= day <= END]
    selected_dates = [f'{day[:4]}-{day[4:6]}-{day[6:]}' for day, _ in selected]
    if selected_dates != expected_sessions:
        raise ValueError('public JPX report dates differ from pinned fixed calendar')

    official_rows = []
    sources = []
    for index, ((compact, relative_url), day) in enumerate(zip(selected, selected_dates), 1):
        path = SOURCE / 'pdfs' / f'stq_{compact}.pdf'
        raw = path.read_bytes()
        if not raw.startswith(b'%PDF-'):
            raise ValueError(f'invalid PDF signature: {path}')
        reader = PdfReader(path)
        pages = []
        # In all preserved reports, the domestic ETF auction table is within this range.
        for page_index in range(149, min(200, len(reader.pages))):
            text = reader.pages[page_index].extract_text(extraction_mode='layout') or ''
            if any(line.lstrip().startswith(symbol + ' ') for line in text.splitlines()
                   for symbol in CANDIDATES):
                pages.append((page_index + 1, text))
        try:
            rows = parse_stock_report_pages(pages, trade_date=day, symbols=CANDIDATES)
        except ValueError as exc:
            raise ValueError(f'{day}: {exc}') from exc
        official_rows.extend(rows)
        sources.append({'trade_date': day, 'path': str(path.relative_to(ROOT)),
            'source_url': 'https://www.jpx.co.jp' + relative_url,
            'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw),
            'retrieved_at_utc': _utc_mtime(path), 'pdf_pages': len(reader.pages),
            'parsed_pages_one_based': sorted({row['page_one_based'] for row in rows})})
        if index % 25 == 0:
            print(f'parsed {index}/{len(selected)}')

    comparison = compare_stock_reports(official_rows=official_rows, daily_rows=daily_rows,
        symbols=CANDIDATES, expected_sessions=expected_sessions)
    result = {
        'role': 'official_jpx_daily_stock_report_partial_period_audit',
        'as_of': args.as_of, 'source_owner': 'Japan Exchange Group / Tokyo Stock Exchange',
        'source_product': 'Daily Report - Stock Quotations',
        'start': START, 'end': END, 'report_count': len(sources),
        'symbol_count': len(CANDIDATES), 'symbols': list(CANDIDATES),
        'price_adjustment_basis': 'unadjusted_session_prices_as_published',
        'volume_unit': 'reported_thousand_units_converted_exactly_to_units',
        'volume_market_scope': 'regular_auction_table; ToSTNeT single-issue section excluded',
        'daily_union_origin_counts': origin_counts,
        'link_list_sources': link_sources, 'sources': sources,
        'comparison': comparison,
        'limitations': [
            'The public Daily Report back-number window does not cover 2024-01-04 through 2025-12-30',
            'Agreement does not independently establish publication-time history or adjustment policy beyond the report labels',
            'Daily OHLCV presence does not certify absence of intraday or exceptional trading halts',
            'The JPX guide states that qualifying large ToSTNeT single-issue trades can be reflected in the following report day',
            'No disagreement is corrected or imputed'],
        'qualified_for_real_data': False, 'authorized_runs': 0, 'pnl_runs': 0,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
    print(json.dumps({'path': str(output.relative_to(ROOT)), 'sha256': _sha(output),
        'reports': len(sources), 'matched_symbol_days': comparison['matched_symbol_days'],
        'differences': comparison['differing_symbol_days'], 'authorized_runs': 0,
        'pnl_runs': 0}, ensure_ascii=False))


if __name__ == '__main__':
    main()

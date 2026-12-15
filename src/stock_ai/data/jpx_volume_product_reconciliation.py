"""Reconcile two JPX monthly volume products without altering daily bars."""
from decimal import Decimal
import hashlib
import json
from pathlib import Path

from openpyxl import load_workbook

from stock_ai.data.jquants_audit import _object
from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.swing_v3_schema import instant


ROLE = 'jpx_official_volume_product_reconciliation_not_daily_certification'
PERIOD_ROLE = 'jpx_official_volume_product_period_reconciliation_not_daily_certification'


def _decimal(value):
    if isinstance(value, bool) or value is None:
        raise ValueError('numeric JPX value required')
    return Decimal(str(value))


def read_etf_quote_volume_product(path, *, year_month, symbols=CANDIDATES):
    """Read the explicitly labelled on-auction average-volume column."""
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        if book.sheetnames != ['月間平均']:
            raise ValueError('unexpected ETF quote workbook sheets')
        sheet = book.active
        month = sheet.cell(4, 3).value
        if getattr(month, 'strftime', lambda *_: None)('%Y%m') != year_month:
            raise ValueError('ETF quote workbook month mismatch')
        if str(sheet.cell(6, 6).value).strip() != '立会内':
            raise ValueError('on-auction volume group missing')
        heading = ''.join(str(sheet.cell(7, 6).value).split())
        if heading != '1日平均売買高（口）（※1）':
            raise ValueError('on-auction average-volume heading mismatch')
        note = str(sheet.cell(3, 7).value)
        required = ('立会内取引', '日次データを合算', '日数で除', '日次データが存在しない場合', '計算対象から除外')
        if any(token not in note for token in required):
            raise ValueError('ETF quote average-volume note incomplete')
        rows = {}
        for row in sheet.iter_rows(min_row=8, values_only=True):
            symbol = str(row[1]).strip()
            if symbol not in symbols:
                continue
            if symbol in rows:
                raise ValueError('duplicate ETF quote symbol')
            rows[symbol] = dict(symbol=symbol, on_auction_daily_average_volume=_decimal(row[5]))
        if set(rows) != set(symbols):
            raise ValueError('missing ETF quote symbols')
        return [rows[symbol] for symbol in symbols]
    finally:
        book.close()


def reconcile_volume_products(*, daily_rows, monthly_segments, quote_rows, year_month='202405'):
    """Compare daily union with both official monthly products; never repair it."""
    prefix = f'{year_month[:4]}-{year_month[4:]}'
    daily = {}
    for row in daily_rows:
        if row.get('symbol') not in CANDIDATES or not str(row.get('date', '')).startswith(prefix):
            continue
        key = (row['symbol'], row['date'])
        if key in daily or row.get('status') != 'raw_ohlcv_available':
            raise ValueError('unique raw daily rows required')
        daily[key] = _decimal(row['volume'])
    sessions = sorted({day for _, day in daily})
    if not sessions or any({day for symbol, day in daily if symbol == candidate} != set(sessions)
                           for candidate in CANDIDATES):
        raise ValueError('complete common monthly sessions required')
    monthly = {}
    for row in monthly_segments:
        if row.get('year_month') != year_month or row.get('symbol') not in CANDIDATES:
            continue
        monthly.setdefault(row['symbol'], Decimal())
        monthly[row['symbol']] += _decimal(row['non_tostnet_volume'])
    quotes = {row['symbol']: row for row in quote_rows}
    if set(monthly) != set(CANDIDATES) or set(quotes) != set(CANDIDATES):
        raise ValueError('complete official monthly products required')
    inventory = []
    for symbol in CANDIDATES:
        observed = sum((value for (candidate, _), value in daily.items() if candidate == symbol), Decimal())
        average = _decimal(quotes[symbol]['on_auction_daily_average_volume'])
        derived = average * len(sessions)
        rounded = derived.to_integral_value()
        if abs(derived - rounded) > Decimal('0.000001'):
            raise ValueError('official average does not resolve to integral volume')
        market = monthly[symbol]
        quote_difference = observed - rounded
        market_difference = observed - market
        inventory.append(dict(symbol=symbol, sessions=len(sessions), daily_union_volume=str(observed),
            etf_quote_daily_average_volume=str(average), etf_quote_derived_volume=str(rounded),
            etf_quote_difference_vs_daily_union=str(quote_difference),
            monthly_market_table_volume=str(market),
            monthly_market_table_difference_vs_daily_union=str(market_difference),
            official_product_difference=str(market-rounded),
            status=('QUOTE_MATCH_MARKET_TABLE_DIFFERS' if quote_difference == 0 and market_difference != 0
                    else 'BOTH_OFFICIAL_PRODUCTS_MATCH' if quote_difference == market_difference == 0
                    else 'UNRESOLVED_DIFFERENCE'),
            daily_volume_independently_certified=False))
    return dict(role=ROLE, year_month=year_month, session_count=len(sessions), inventory=inventory,
        etf_quote_matches=sum(row['etf_quote_difference_vs_daily_union']=='0' for row in inventory),
        monthly_market_table_matches=sum(row['monthly_market_table_difference_vs_daily_union']=='0'
                                         for row in inventory),
        unresolved_official_product_differences=[dict(symbol=row['symbol'],
            difference=row['official_product_difference']) for row in inventory
            if row['official_product_difference']!='0'],
        limitations=['Official products disagree for 1306 and 1321; cause is not inferred',
            'A monthly average multiplied by session count does not independently certify each daily volume',
            'This reconciliation does not verify exceptional or intraday halts'],
        qualified_for_real_data=False, authorized_runs=0, pnl_runs=0)


def bind_volume_product_reconciliation(*, source_root, audit_path, audit_sha256, as_of):
    root=Path(source_root).resolve();path=Path(audit_path)
    path=(root/path).resolve() if not path.is_absolute() else path.resolve()
    if not path.is_relative_to(root):raise ValueError('volume reconciliation outside workspace')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=audit_sha256:raise ValueError('volume reconciliation SHA-256 mismatch')
    value=json.loads(raw,object_pairs_hook=_object)
    if (value.get('role')!=ROLE or value.get('year_month')!='202405'
            or value.get('etf_quote_matches')!=5 or value.get('monthly_market_table_matches')!=3
            or value.get('qualified_for_real_data') is not False
            or value.get('authorized_runs')!=0 or value.get('pnl_runs')!=0
            or instant(value.get('as_of'))>instant(as_of)):
        raise ValueError('blocked official volume reconciliation required')
    expected=[('1306','1000'),('1321','3')]
    differences=[(row.get('symbol'),row.get('difference'))
                 for row in value.get('unresolved_official_product_differences',[])]
    if differences!=expected:raise ValueError('known official product differences not preserved')
    sources=value.get('source_files')
    if not isinstance(sources,list) or len(sources)!=2:
        raise ValueError('two pinned official volume products required')
    for source in sources:
        source_path=(root/source.get('path','')).resolve()
        if not source_path.is_relative_to(root) or hashlib.sha256(source_path.read_bytes()).hexdigest()!=source.get('sha256'):
            raise ValueError('official volume source hash mismatch')
    rows=value.get('inventory')
    if ([row.get('symbol') for row in rows or []]!=list(CANDIDATES)
            or any(row.get('daily_volume_independently_certified') is not False for row in rows)):
        raise ValueError('ordered unqualified volume inventory required')
    return dict(status='OFFICIAL_VOLUME_PRODUCTS_BOUND_DAILY_VOLUME_BLOCKED',sha256=audit_sha256,
        year_month='202405',etf_quote_matches=5,monthly_market_table_matches=3,
        official_product_differences=value['unresolved_official_product_differences'],
        daily_volume_independently_certified=False,exceptional_or_intraday_halts_verified=False,
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)


def bind_volume_product_period_reconciliation(*,source_root,audit_path,audit_sha256,as_of):
    """Bind the complete locally pinned 2024-01 through 2026-09 reconciliation."""
    root=Path(source_root).resolve();path=Path(audit_path)
    path=(root/path).resolve() if not path.is_absolute() else path.resolve()
    if not path.is_relative_to(root):raise ValueError('volume period reconciliation outside workspace')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=audit_sha256:raise ValueError('volume period reconciliation SHA-256 mismatch')
    value=json.loads(raw,object_pairs_hook=_object)
    if (value.get('role')!=PERIOD_ROLE or value.get('period')!=['202401','202609']
            or value.get('month_count')!=33 or value.get('symbol_month_count')!=165
            or value.get('etf_quote_matches')!=165 or value.get('monthly_market_table_matches')!=163
            or value.get('qualified_for_real_data') is not False
            or value.get('authorized_runs')!=0 or value.get('pnl_runs')!=0
            or instant(value.get('as_of'))>instant(as_of)):
        raise ValueError('blocked official volume period reconciliation required')
    expected=[dict(year_month='202405',symbol='1306',difference='1000'),
              dict(year_month='202405',symbol='1321',difference='3')]
    if value.get('unresolved_official_product_differences')!=expected:
        raise ValueError('known official period product differences not preserved')
    sources=value.get('source_files')
    if not isinstance(sources,list) or len(sources)!=66:
        raise ValueError('complete pinned official volume period sources required')
    for source in sources:
        source_path=(root/source.get('path','')).resolve()
        if not source_path.is_relative_to(root) or hashlib.sha256(source_path.read_bytes()).hexdigest()!=source.get('sha256'):
            raise ValueError('official volume period source hash mismatch')
    months=value.get('months')
    if (not isinstance(months,list) or len(months)!=33
            or [row.get('year_month') for row in months]!=sorted(row.get('year_month') for row in months)
            or any([item.get('symbol') for item in row.get('inventory',[])]!=list(CANDIDATES)
                   or any(item.get('daily_volume_independently_certified') is not False
                          for item in row.get('inventory',[])) for row in months)):
        raise ValueError('ordered unqualified volume period inventory required')
    return dict(status='OFFICIAL_VOLUME_PERIOD_PRODUCTS_BOUND_DAILY_VOLUME_BLOCKED',sha256=audit_sha256,
        period=value['period'],month_count=33,symbol_month_count=165,etf_quote_matches=165,
        monthly_market_table_matches=163,
        official_product_differences=value['unresolved_official_product_differences'],
        daily_volume_independently_certified=False,exceptional_or_intraday_halts_verified=False,
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)

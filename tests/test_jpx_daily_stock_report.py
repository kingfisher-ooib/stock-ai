import hashlib
import json

import pytest

from stock_ai.data.jpx_daily_stock_report import (
    bind_stock_report_audit, compare_stock_reports, parse_stock_report_links,
    parse_stock_report_pages)


LINE = ('1306                    10  ＮＦＴＯＰＩＸ          '
        '3,622.00  3,661.00  3,622.00  3,655.00  3,650.00  3,660.00  '
        '3,642.00  3,650.00  －  71.00  3,643.2741  2,601.63  9,478,451.180')


def test_link_lists_accept_old_html_and_new_json():
    html = b'<a href="/a/stq_20260106.pdf">x</a><a href="/b/stq_20260105.pdf">x</a>'
    assert parse_stock_report_links(html, suffix='.html')[0][0] == '20260105'
    raw = json.dumps({'TableDatas': [{'TradeDate': '20260901',
        'Stocks': '/automation/x/stq_20260901.pdf'}]}).encode()
    assert parse_stock_report_links(raw, suffix='.json') == [
        ('20260901', '/automation/x/stq_20260901.pdf')]


@pytest.mark.parametrize('raw,suffix', [
    (b'', '.html'),
    (b'{"TableDatas": [{"TradeDate": "20260901", "Stocks": "/wrong.pdf"}]}', '.json'),
    (b'<a href="/a/stq_20260105.pdf"></a><a href="/a/stq_20260105.pdf"></a>', '.html')])
def test_link_lists_fail_closed(raw, suffix):
    with pytest.raises(ValueError):
        parse_stock_report_links(raw, suffix=suffix)


def test_parse_auction_row_preserves_reported_unit_and_excludes_tostnet_section():
    rows = parse_stock_report_pages([(168, LINE), (409, '8-1- 1\n' + LINE)],
                                    trade_date='2026-01-05', symbols=['1306'])
    assert rows[0]['daily_ohlc'] == {
        'open': '3622.00', 'high': '3661.00', 'low': '3622.00', 'close': '3650.00'}
    assert rows[0]['auction_volume'] == '2601630'
    assert rows[0]['reported_volume_thousand_units'] == '2601.63'
    assert rows[0]['trading_unit'] == 10


def test_parse_auction_row_preserves_ex_distribution_marker():
    marked = LINE.replace('1306                    10', '1306      D             10')
    row = parse_stock_report_pages([(168, marked)], trade_date='2026-01-15',
                                   symbols=['1306'])[0]
    assert row['market_marker'] == 'D'


def test_comparison_records_volume_difference_without_correction():
    official = parse_stock_report_pages([(168, LINE)], trade_date='2026-01-05', symbols=['1306'])
    daily = [{'symbol': '1306', 'date': '2026-01-05',
        'ohlc': {'open': '3622', 'high': '3661', 'low': '3622', 'close': '3650'},
        'volume': '2601631'}]
    out = compare_stock_reports(official_rows=official, daily_rows=daily,
        symbols=['1306'], expected_sessions=['2026-01-05'])
    assert out['differing_symbol_days'] == 1
    assert out['comparisons'][0]['differing_fields'] == ['volume']
    assert not out['qualified_for_real_data'] and out['pnl_runs'] == 0


def test_binding_rechecks_each_pdf_and_keeps_full_period_blocked(tmp_path):
    pdf = tmp_path / 'stq_20260105.pdf'; pdf.write_bytes(b'%PDF-test')
    links = tmp_path / 'links.html'; links.write_text('<a href="/x/stq_20260105.pdf">x</a>')
    source = {'trade_date': '2026-01-05', 'path': pdf.name,
        'sha256': hashlib.sha256(pdf.read_bytes()).hexdigest(), 'bytes': len(pdf.read_bytes())}
    value = {'role': 'official_jpx_daily_stock_report_partial_period_audit',
        'as_of': '2026-12-05T00:00:00+00:00', 'report_count': 1, 'sources': [source],
        'link_list_sources': [{'path': links.name,
            'sha256': hashlib.sha256(links.read_bytes()).hexdigest(),
            'bytes': len(links.read_bytes())}],
        'comparison': {'expected_symbol_days': 5, 'official_symbol_days': 5,
            'matched_symbol_days': 5, 'differing_symbol_days': 0,
            'intraday_or_exceptional_halts_certified': False,
            'qualified_for_full_fixed_period': False},
        'qualified_for_real_data': False, 'authorized_runs': 0, 'pnl_runs': 0}
    audit = tmp_path / 'audit.json'; audit.write_text(json.dumps(value))
    sha = hashlib.sha256(audit.read_bytes()).hexdigest()
    out = bind_stock_report_audit(source_root=tmp_path, audit_path=audit,
        audit_sha256=sha, as_of='2026-12-05T01:00:00+00:00')
    assert out['matched_symbol_days'] == 5 and not out['full_fixed_period_certified']
    pdf.write_bytes(b'%PDF-mutated')
    with pytest.raises(ValueError, match='SHA'):
        bind_stock_report_audit(source_root=tmp_path, audit_path=audit,
            audit_sha256=sha, as_of='2026-12-05T01:00:00+00:00')

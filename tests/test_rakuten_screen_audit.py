import hashlib
import json

import pytest

from stock_ai.data.rakuten_screen_audit import audit_rakuten_screen_binding


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def fixture(tmp_path, *, screen_updates=None, row_updates=None):
    screen = tmp_path / 'screen'; csv_dir = tmp_path / 'csv'
    screen.mkdir(parents=True); csv_dir.mkdir(parents=True)
    image = b'not-a-real-png-but-hash-pinned-test-bytes'
    (screen / 'original.png').write_bytes(image)
    row = {'date':'2024-05-31','open':'289.1','high':'295.0','low':'289.1',
           'close':'295.0','volume':'2118740'}
    row.update(row_updates or {})
    screen_manifest = {
        'source':'user-provided visual evidence; MARKETSPEED for Mac',
        'received_at_utc':'2026-12-04T00:00:00+00:00','actual_capture_time':'unknown',
        'sha256':digest(image),'bytes':len(image),'symbol':'1306','venue_label':'東証P',
        'interval_label':'日々','price_display_label':'修正株価',
        'visible_price_transform':{'csv_divisor':'10','display_quantum':'0.1','rounding':'ROUND_DOWN'},
        'visible_rows':[row],'contains_sensitive_account_context':True,
        'qualified_for_real_data':False,
    }
    screen_manifest.update(screen_updates or {})
    screen_blob = json.dumps(screen_manifest, ensure_ascii=False).encode()
    (screen / 'manifest.json').write_bytes(screen_blob)
    csv_raw = ('日付,始値,高値,安値,終値,出来高\n'
               '2024/05/31,"2,891.5","2,950.0","2,891.5","2,950.0","2,118,740"\n').encode()
    (csv_dir / 'original.csv').write_bytes(csv_raw)
    csv_manifest = {'user_filename':'1306.csv','sha256':digest(csv_raw)}
    csv_blob = json.dumps(csv_manifest).encode(); (csv_dir / 'manifest.json').write_bytes(csv_blob)
    return screen, digest(screen_blob), csv_dir, digest(csv_blob)


def run(paths):
    screen, screen_sha, csv_dir, csv_sha = paths
    return audit_rakuten_screen_binding(screen, manifest_sha256=screen_sha,
        csv_directory=csv_dir, csv_manifest_sha256=csv_sha, symbol='1306',
        as_of='2026-12-04T01:00:00+00:00')


def test_visible_adjusted_prices_and_volume_bind_to_pinned_csv(tmp_path):
    result = run(fixture(tmp_path))
    assert result['visible_rows'] == 1
    assert result['comparisons'] == [{'date':'2024-05-31','status':'MATCH','differing_fields':[]}]
    assert result['instrument_identity'].startswith('corroborated_by_symbol_label')
    assert result['volume_unit_market_scope'] == 'unconfirmed'
    assert result['export_action_binding'] == 'unconfirmed'
    assert result['qualified_for_real_data'] is False and result['pnl_runs'] == 0


@pytest.mark.parametrize('screen_updates', [
    {'actual_capture_time':'2026-12-04T00:00:00Z'},
    {'venue_label':'東証'},
    {'price_display_label':'原株価'},
    {'contains_sensitive_account_context':False},
    {'qualified_for_real_data':True},
    {'received_at_utc':'2026-12-05T00:00:00+00:00'},
])
def test_unverified_or_mismatched_screen_claims_fail_closed(tmp_path, screen_updates):
    with pytest.raises(ValueError):
        run(fixture(tmp_path, screen_updates=screen_updates))


def test_visible_row_difference_and_image_tampering_are_rejected(tmp_path):
    with pytest.raises(ValueError, match='differ'):
        run(fixture(tmp_path, row_updates={'volume':'1'}))
    paths = fixture(tmp_path / 'second')
    (paths[0] / 'original.png').write_bytes(b'changed')
    with pytest.raises(ValueError, match='SHA'):
        run(paths)

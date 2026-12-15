import hashlib
import json
from pathlib import Path

import pytest

from stock_ai.data.rakuten_readiness import audit_rakuten_export


def digest(raw):return hashlib.sha256(raw).hexdigest()


def fixture(tmp_path, *, rows='2024/01/04,10,12,9,11,100\n', **updates):
    raw=('日付,始値,高値,安値,終値,出来高\n'+rows).encode()
    manifest=dict(source='user-provided; MARKETSPEED for Mac as requested',filename='x.csv',
        received_at_utc='2026-12-03T00:00:00+00:00',export_at='unknown',sha256=digest(raw),
        requested_price_basis='raw; independent verification pending',volume_scope_unit='unconfirmed',
        rows=1,date_min='2024-01-04',date_max='2024-01-04',qualified_for_real_data=False)
    manifest.update(updates);(tmp_path/'original.csv').write_bytes(raw)
    blob=json.dumps(manifest).encode();(tmp_path/'manifest.json').write_bytes(blob)
    return digest(blob)


def run(tmp_path, sha):
    return audit_rakuten_export(tmp_path,manifest_sha256=sha,symbol='1475',
        allowed_sessions=['2024-01-04'],as_of='2026-12-03T01:00:00+00:00')


def test_manual_source_records_unknown_semantics_and_never_qualifies(tmp_path):
    result=run(tmp_path,fixture(tmp_path))
    assert result['qualified_for_real_data'] is False
    assert result['instrument_identity']=='unconfirmed_csv_has_no_symbol'
    assert result['export_at']=='unknown' and result['volume_unit_market_scope']=='unconfirmed'
    assert result['rows'][0]['ohlcv']==('10','12','9','11','100')


@pytest.mark.parametrize('updates',[
    {'export_at':'2026-12-01T00:00:00+00:00'},
    {'volume_scope_unit':'shares'},
    {'requested_price_basis':'adjusted'},
    {'qualified_for_real_data':True},
    {'received_at_utc':'2026-12-04T00:00:00+00:00'},
])
def test_unverified_claims_or_future_receipt_are_rejected(tmp_path,updates):
    with pytest.raises(ValueError):run(tmp_path,fixture(tmp_path,**updates))


def test_hash_count_range_and_calendar_are_enforced(tmp_path):
    sha=fixture(tmp_path)
    (tmp_path/'original.csv').write_bytes(b'changed')
    with pytest.raises(ValueError,match='SHA'):run(tmp_path,sha)
    sha=fixture(tmp_path,rows='2024/01/05,10,12,9,11,100\n',date_min='2024-01-05',date_max='2024-01-05')
    with pytest.raises(ValueError,match='calendar'):run(tmp_path,sha)


def test_duplicate_json_keys_are_rejected(tmp_path):
    sha=fixture(tmp_path);p=tmp_path/'manifest.json';raw=p.read_bytes()[:-1]+b',"rows":1}'
    p.write_bytes(raw)
    with pytest.raises(ValueError):run(tmp_path,digest(raw))

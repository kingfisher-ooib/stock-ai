import hashlib
import pytest
from stock_ai.data.rakuten_manual_audit import inspect_exports

HEADER = '日付,始値,高値,安値,終値,出来高\n'

def source(rows):
    data = (HEADER + rows).encode()
    return data, hashlib.sha256(data).hexdigest()

def test_disjoint_files_and_missing_dates_are_reported():
    x = inspect_exports([source('2023/10/04,10,12,9,11,100\n'),
                         source('2023/10/06,11,13,10,12,200\n')],
                        ['2023-10-04', '2023-10-05', '2023-10-06'])
    assert x['rows'] == 2 and x['missing_sessions'] == ['2023-10-05']
    assert x['qualified_for_real_data'] is False and x['pnl_runs'] == 0

@pytest.mark.parametrize('rows', ['2023/10/04,10,9,8,11,100\n',
                                  '2023/10/04,10,12,9,11,-1\n',
                                  '2023/10/04,10,12,9,11,NaN\n',
                                  '2023/10/05,10,12,9,11,1\n'])
def test_invalid_or_outside_session_rejected(rows):
    with pytest.raises(ValueError):
        inspect_exports([source(rows)], ['2023-10-04'])

def test_duplicate_cross_file_or_hash_mismatch_rejected():
    a = source('2023/10/04,10,12,9,11,100\n')
    with pytest.raises(ValueError):
        inspect_exports([a, a], ['2023-10-04'])
    with pytest.raises(ValueError):
        inspect_exports([(a[0], '0' * 64)], ['2023-10-04'])

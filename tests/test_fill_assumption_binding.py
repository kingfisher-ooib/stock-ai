import hashlib
import json
from copy import deepcopy

import pytest

from stock_ai.backtest.fill_assumption_binding import EXPECTED,bind_registered_fill_assumption


def raw(**updates):
    value=deepcopy(EXPECTED);value['registered_at']='2026-11-22T00:00:00+09:00';value.update(updates)
    blob=json.dumps(value).encode();return blob,hashlib.sha256(blob).hexdigest()


def test_exact_registered_assumption_is_bound_but_never_certified():
    blob,sha=raw();result=bind_registered_fill_assumption(raw=blob,sha256=sha,as_of='2026-12-04T00:00:00+09:00')
    assert result['status']=='REGISTERED_FILL_ASSUMPTION_BOUND_NOT_MARKET_CERTIFIED'
    assert result['unsupported_action']=='stop_without_metrics'
    assert not result['qualified_for_real_data'] and result['authorized_runs']==result['pnl_runs']==0


@pytest.mark.parametrize('update',[{'actual_allocation_verified':True},{'qualified_for_real_data':True},
    {'unsupported_action':'assume_full_fill'},{'registered_at':'2027-01-01T00:00:00Z'},
    {'entry':{}},{'extra':True}])
def test_changed_or_late_assumption_is_rejected(update):
    blob,sha=raw(**update)
    with pytest.raises(ValueError):bind_registered_fill_assumption(raw=blob,sha256=sha,as_of='2026-12-04T00:00:00+09:00')


def test_hash_and_duplicate_keys_are_rejected():
    blob,sha=raw()
    with pytest.raises(ValueError,match='SHA'):bind_registered_fill_assumption(raw=blob,sha256='0'*64,as_of='2026-12-04T00:00:00Z')
    duplicate=blob[:-1]+b',"qualified_for_real_data":false}'
    with pytest.raises(ValueError):bind_registered_fill_assumption(raw=duplicate,sha256=hashlib.sha256(duplicate).hexdigest(),as_of='2026-12-04T00:00:00Z')

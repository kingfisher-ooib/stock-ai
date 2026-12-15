import hashlib
import json
from copy import deepcopy

import pytest

from stock_ai.backtest.exit_policy_binding import EXPECTED,bind_registered_exit_policy,classify_unresolved_exit


def raw(**updates):
    value=deepcopy(EXPECTED);value['registered_at']='2026-12-02T00:00:00+09:00';value.update(updates)
    blob=json.dumps(value).encode();return blob,hashlib.sha256(blob).hexdigest()


def bound():
    blob,sha=raw();return bind_registered_exit_policy(raw=blob,sha256=sha,as_of='2026-12-04T00:00:00+09:00')


@pytest.mark.parametrize('outcome,reported',[('not_filled',None),('trading_unavailable',None),
    ('allocation_unknown',None),('partial_fill',40)])
def test_unresolved_exit_retains_pre_event_state_and_never_creates_metrics(outcome,reported):
    result=classify_unresolved_exit(binding=bound(),outcome=outcome,requested_quantity=100,reported_quantity=reported)
    assert result['status']=='HALT_UNRESOLVED_EXIT'
    assert result['retain_pre_event_position'] and result['retain_pre_event_cash']
    assert result['sale_proceeds'] is result['realized_pnl'] is result['metrics'] is None
    assert not result['qualified_for_real_data']


@pytest.mark.parametrize('update',[{'infer_outcome_from_ohlcv':True},{'not_filled':'assume_full_fill'},
    {'partial_fill':'credit_reported_quantity'},{'actual_execution_verified':True},
    {'qualified_for_real_data':True},{'registered_at':'2027-01-01T00:00:00Z'},{'extra':True}])
def test_policy_changes_self_qualification_and_late_registration_are_rejected(update):
    blob,sha=raw(**update)
    with pytest.raises(ValueError):bind_registered_exit_policy(raw=blob,sha256=sha,as_of='2026-12-04T00:00:00+09:00')


@pytest.mark.parametrize('kwargs',[dict(outcome='filled',requested_quantity=100),
    dict(outcome='partial_fill',requested_quantity=100,reported_quantity=0),
    dict(outcome='partial_fill',requested_quantity=100,reported_quantity=100),
    dict(outcome='not_filled',requested_quantity=100,reported_quantity=1),
    dict(outcome='not_filled',requested_quantity=True)])
def test_invalid_or_fabricated_outcomes_are_rejected(kwargs):
    with pytest.raises(ValueError):classify_unresolved_exit(binding=bound(),**kwargs)


def test_hash_duplicate_keys_and_forged_binding_are_rejected():
    blob,sha=raw()
    with pytest.raises(ValueError,match='SHA'):bind_registered_exit_policy(raw=blob,sha256='0'*64,as_of='2026-12-04T00:00:00Z')
    duplicate=blob[:-1]+b',"qualified_for_real_data":false}'
    with pytest.raises(ValueError):bind_registered_exit_policy(raw=duplicate,sha256=hashlib.sha256(duplicate).hexdigest(),as_of='2026-12-04T00:00:00Z')
    forged=dict(bound(),qualified_for_real_data=True)
    with pytest.raises(ValueError):classify_unresolved_exit(binding=forged,outcome='not_filled',requested_quantity=100)

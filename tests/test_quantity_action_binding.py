import hashlib
import json
from copy import deepcopy

import pytest

from stock_ai.backtest.quantity_action_binding import (EXPECTED,bind_registered_quantity_action_policy,
    check_frozen_quantity_condition,reconcile_quantity_action_audits)
from stock_ai.data.official_inventory import CANDIDATES


def raw(**updates):
    value=deepcopy(EXPECTED);value['registered_at']='2026-11-23T00:00:00+09:00';value.update(updates)
    blob=json.dumps(value).encode();return blob,hashlib.sha256(blob).hexdigest()


def bound():
    blob,sha=raw();return bind_registered_quantity_action_policy(raw=blob,sha256=sha,as_of='2026-12-04T00:00:00+09:00')


def test_certified_shape_uses_frozen_quantity_without_authorizing_cash_or_execution():
    result=check_frozen_quantity_condition(binding=bound(),frozen_quantity=100,requested_quantity=100,
        lot_size=10,lot_certified=True,action_state='no_action',action_certified=True)
    assert result['status']=='READY_SHAPE_ONLY' and result['quantity']==100
    assert not result['cash_mutation_allowed'] and not result['execution_confirmed']
    assert result['metrics'] is None and not result['qualified_for_real_data']


@pytest.mark.parametrize('change,reason',[
    (dict(lot_certified=False,action_state='no_action',action_certified=True),'dated_lot_not_certified'),
    (dict(lot_certified=True,action_state='unknown',action_certified=False),'target_action_state_not_certified'),
    (dict(lot_certified=True,action_state='known_action',action_certified=True),'known_target_session_action'),
])
def test_unknown_or_known_action_and_uncertified_lot_block(change,reason):
    args=dict(binding=bound(),frozen_quantity=100,requested_quantity=100,lot_size=10);args.update(change)
    result=check_frozen_quantity_condition(**args)
    assert result['status']=='BLOCKED' and reason in result['reason_codes'] and result['metrics'] is None


def test_opening_information_cannot_resize_and_nonmultiple_blocks():
    with pytest.raises(ValueError,match='resize'):check_frozen_quantity_condition(binding=bound(),
        frozen_quantity=100,requested_quantity=110,lot_size=10,lot_certified=True,
        action_state='no_action',action_certified=True)
    result=check_frozen_quantity_condition(binding=bound(),frozen_quantity=105,requested_quantity=105,
        lot_size=10,lot_certified=True,action_state='no_action',action_certified=True)
    assert result['status']=='BLOCKED' and result['reason_codes']==['quantity_not_lot_multiple']


def test_partial_real_inputs_reconcile_as_blocked_not_certified():
    ticks=dict(role='partial_tick_provenance_not_execution_authorization',qualified_for_real_data=False,
        rows=[dict(symbol=s,status='BLOCKED',qualified_for_real_data=False) for s in CANDIDATES])
    corp=dict(role='partial_corporate_evidence_gap_inventory_not_market_certification',qualified_for_real_data=False,
        inventory=[dict(symbol=s,corporate_missing=['action_history_not_certified_complete'],
                        qualified_for_real_data=False) for s in CANDIDATES])
    result=reconcile_quantity_action_audits(binding=bound(),tick_audit=ticks,corporate_audit=corp)
    assert result['status']=='ALL_BLOCKED' and len(result['inventory'])==5
    assert all(r['frozen_quantity_enforced'] and not r['qualified_for_real_data'] for r in result['inventory'])


@pytest.mark.parametrize('update',[{'opening_price_can_increase_quantity':True},
    {'unknown_lot_or_action':'assume_no_action'},{'gap_loss_above_budget':'cancel_trade'},
    {'qualified_for_real_data':True},{'registered_at':'2027-01-01T00:00:00Z'},{'extra':True}])
def test_policy_drift_late_registration_and_self_qualification_are_rejected(update):
    blob,sha=raw(**update)
    with pytest.raises(ValueError):bind_registered_quantity_action_policy(raw=blob,sha256=sha,as_of='2026-12-04T00:00:00Z')


def test_hash_and_duplicate_keys_are_rejected():
    blob,sha=raw()
    with pytest.raises(ValueError,match='SHA'):bind_registered_quantity_action_policy(raw=blob,sha256='0'*64,as_of='2026-12-04T00:00:00Z')
    duplicate=blob[:-1]+b',"qualified_for_real_data":false}'
    with pytest.raises(ValueError):bind_registered_quantity_action_policy(raw=duplicate,
        sha256=hashlib.sha256(duplicate).hexdigest(),as_of='2026-12-04T00:00:00Z')

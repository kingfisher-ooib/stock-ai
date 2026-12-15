import hashlib
import json

import pytest

from stock_ai.backtest.corporate_distribution_binding import (EXPECTED,
    bind_registered_corporate_distribution_policy,build_market_forward_corporate_checkpoint,
    check_certified_corporate_event,reconcile_corporate_distribution_history)
from stock_ai.data.official_inventory import CANDIDATES


def raw_policy(**changes):
    value=dict(EXPECTED,registered_at='2026-12-03T00:00:00Z');value.update(changes)
    raw=json.dumps(value).encode();return raw,hashlib.sha256(raw).hexdigest()


def binding():
    raw,digest=raw_policy()
    return bind_registered_corporate_distribution_policy(raw=raw,sha256=digest,
        as_of='2026-12-04T00:00:00Z')


def audit():
    return dict(role='partial_corporate_evidence_gap_inventory_not_market_certification',
        qualified_for_real_data=False,pnl_runs=0,inventory=[dict(symbol=s,known_distribution_rows=1,
        event_gaps={'ex_date_unconfirmed':1},corporate_missing=['action_history_not_certified_complete'],
        qualified_for_real_data=False) for s in CANDIDATES])


def test_exact_policy_binds_without_authorizing_market_data():
    out=binding()
    assert out['status']=='REGISTERED_CORPORATE_DISTRIBUTION_POLICY_BOUND_NOT_MARKET_CERTIFIED'
    assert out['authorized_runs']==out['pnl_runs']==0 and not out['qualified_for_real_data']


@pytest.mark.parametrize('change',[{'qualified_for_real_data':True},
    {'absence_of_event_is_not_no_event':False},{'unknown_or_incomplete_action':'continue'},
    {'registered_at':'2026-12-05T00:00:00Z'}])
def test_changed_late_or_self_qualifying_policy_is_rejected(change):
    raw,digest=raw_policy(**change)
    with pytest.raises(ValueError):
        bind_registered_corporate_distribution_policy(raw=raw,sha256=digest,
            as_of='2026-12-04T00:00:00Z')


def test_hash_and_exact_fields_are_required():
    raw,digest=raw_policy()
    with pytest.raises(ValueError,match='SHA-256'):
        bind_registered_corporate_distribution_policy(raw=raw,sha256='0'*64,
            as_of='2026-12-04T00:00:00Z')
    value=json.loads(raw);value['extra']=1;changed=json.dumps(value).encode()
    with pytest.raises(ValueError,match='exact'):
        bind_registered_corporate_distribution_policy(raw=changed,
            sha256=hashlib.sha256(changed).hexdigest(),as_of='2026-12-04T00:00:00Z')


def test_all_candidates_are_reconciled_without_treating_absence_as_no_event():
    out=reconcile_corporate_distribution_history(binding=binding(),corporate_audit=audit())
    assert out['status']=='ALL_BLOCKED' and out['authorized_runs']==out['pnl_runs']==0
    assert out['research_period']=={'start':'2024-01-04','end':'2026-11-13'}
    assert not out['complete_period_history_certified']
    assert [row['symbol'] for row in out['inventory']]==list(CANDIDATES)
    assert all(len(row['reason_codes'])==5 and not row['absence_treated_as_no_event']
               for row in out['inventory'])
    checkpoint=build_market_forward_corporate_checkpoint(binding=binding(),reconciliation=out)
    assert checkpoint['status']=='FORWARD_START_BLOCKED' and checkpoint['state_mutations']==0
    assert checkpoint['metrics'] is None and checkpoint['blocked_symbols']==list(CANDIDATES)


def test_forged_ready_or_reordered_history_is_rejected():
    value=audit();value['inventory'].reverse()
    with pytest.raises(ValueError,match='ordered'):
        reconcile_corporate_distribution_history(binding=binding(),corporate_audit=value)
    value=audit();value['inventory'][0]['corporate_missing']=[]
    with pytest.raises(ValueError,match='explicit'):
        reconcile_corporate_distribution_history(binding=binding(),corporate_audit=value)


@pytest.mark.parametrize('change,reason',[
    ({'history_certified':False},'history_not_certified'),
    ({'lot_transition_certified':False},'lot_transition_not_certified'),
    ({'distribution_terms_certified':False},'distribution_terms_not_certified'),
    ({'available_at_decision':False},'event_not_available_at_decision'),
    ({'paper_cash_date_certified':False},'paper_cash_date_not_certified'),
    ({'event_state':'unknown'},'event_state_unknown')])
def test_any_unknown_or_uncertified_event_stops_before_mutation(change,reason):
    values=dict(history_certified=True,event_state='no_event',lot_transition_certified=True,
        distribution_terms_certified=True,available_at_decision=True,paper_cash_date_certified=True)
    values.update(change);out=check_certified_corporate_event(binding=binding(),**values)
    assert out['status']=='BLOCKED' and reason in out['reason_codes']
    assert not out['state_mutation_allowed'] and out['metrics'] is None


def test_certified_event_shape_still_does_not_mutate_or_calculate_metrics():
    out=check_certified_corporate_event(binding=binding(),history_certified=True,
        event_state='action_and_distribution',lot_transition_certified=True,
        distribution_terms_certified=True,available_at_decision=True,paper_cash_date_certified=True)
    assert out['status']=='READY_EVENT_SHAPE_ONLY' and out['reason_codes']==[]
    assert not out['state_mutation_allowed'] and out['metrics'] is None and not out['qualified_for_real_data']

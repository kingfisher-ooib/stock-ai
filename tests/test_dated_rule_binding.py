import hashlib
import json

import pytest

from stock_ai.backtest.dated_rule_binding import (EXPECTED,bind_registered_dated_rule_policy,
    check_dated_market_condition,reconcile_dated_rule_audits)
from stock_ai.data.official_inventory import CANDIDATES


def raw_policy(**changes):
    value=dict(EXPECTED,registered_at='2026-12-03T00:00:00Z');value.update(changes)
    raw=json.dumps(value).encode();return raw,hashlib.sha256(raw).hexdigest()


def binding():
    raw,digest=raw_policy()
    return bind_registered_dated_rule_policy(raw=raw,sha256=digest,as_of='2026-12-04T00:00:00Z')


def test_exact_registered_policy_binds_without_self_qualification():
    out=binding()
    assert out['status']=='REGISTERED_DATED_RULE_POLICY_BOUND_NOT_MARKET_CERTIFIED'
    assert out['authorized_runs']==out['pnl_runs']==0 and not out['qualified_for_real_data']


@pytest.mark.parametrize('change',[
    {'qualified_for_real_data':True},{'unknown_or_restrictive_action':'continue'},
    {'ohlcv_cannot_prove_operational_state':False},{'registered_at':'2026-12-05T00:00:00Z'}])
def test_changed_or_late_policy_is_rejected(change):
    raw,digest=raw_policy(**change)
    with pytest.raises(ValueError):
        bind_registered_dated_rule_policy(raw=raw,sha256=digest,as_of='2026-12-04T00:00:00Z')


def test_wrong_hash_and_extra_fields_are_rejected():
    raw,digest=raw_policy()
    with pytest.raises(ValueError,match='SHA-256'):
        bind_registered_dated_rule_policy(raw=raw,sha256='0'*64,as_of='2026-12-04T00:00:00Z')
    value=json.loads(raw);value['extra']=1;changed=json.dumps(value).encode()
    with pytest.raises(ValueError,match='exact'):
        bind_registered_dated_rule_policy(raw=changed,sha256=hashlib.sha256(changed).hexdigest(),
                                           as_of='2026-12-04T00:00:00Z')


def audits():
    tick=dict(role='partial_tick_provenance_not_execution_authorization',qualified_for_real_data=False,
        rows=[dict(symbol=s,status='BLOCKED',qualified_for_real_data=False) for s in CANDIDATES])
    rakuten=dict(role='rakuten_originals_connected_to_existing_audit_not_quality_certification',
        qualified_for_real_data=False,inventory=[dict(symbol=s,fixed_missing_sessions=[],
        warmup_missing_sessions=[]) for s in CANDIDATES])
    return tick,rakuten


def test_current_partial_evidence_is_reconciled_as_five_blocked_dimensions():
    tick,rakuten=audits();out=reconcile_dated_rule_audits(
        binding=binding(),tick_audit=tick,rakuten_audit=rakuten)
    assert out['status']=='ALL_BLOCKED' and out['authorized_runs']==out['pnl_runs']==0
    assert [r['symbol'] for r in out['inventory']]==list(CANDIDATES)
    assert all(len(r['reason_codes'])==5 and not r['raw_ohlcv_used_as_operational_evidence']
               for r in out['inventory'])
    rakuten['inventory'][0]['fixed_missing_sessions']=['2025-01-06']
    assert 'raw_session_record_missing' in reconcile_dated_rule_audits(
        binding=binding(),tick_audit=tick,rakuten_audit=rakuten)['inventory'][0]['reason_codes']


def test_forged_or_reordered_audits_are_rejected():
    tick,rakuten=audits();tick['rows'].reverse()
    with pytest.raises(ValueError,match='ordered'):
        reconcile_dated_rule_audits(binding=binding(),tick_audit=tick,rakuten_audit=rakuten)
    tick,rakuten=audits();rakuten['qualified_for_real_data']=True
    with pytest.raises(ValueError,match='ordered'):
        reconcile_dated_rule_audits(binding=binding(),tick_audit=tick,rakuten_audit=rakuten)


@pytest.mark.parametrize('changes,reason',[
    ({'tick_certified':False},'dated_tick_table_not_certified'),
    ({'band_certified':False},'daily_price_band_not_certified'),
    ({'operational_state_certified':False},'operational_state_not_certified'),
    ({'trading_state':'halted'},'trading_state_halted'),
    ({'restriction_state':'restricted'},'restriction_state_restricted'),
    ({'acceptance_state':'closed'},'acceptance_state_closed')])
def test_unknown_uncertified_or_restrictive_state_stops_without_metrics(changes,reason):
    values=dict(tick_certified=True,band_certified=True,trading_state='open',
        restriction_state='none',acceptance_state='accepting',operational_state_certified=True)
    values.update(changes);out=check_dated_market_condition(binding=binding(),**values)
    assert out['status']=='BLOCKED' and reason in out['reason_codes'] and out['metrics'] is None
    assert not out['cash_mutation_allowed'] and not out['qualified_for_real_data']


def test_fully_certified_shape_still_does_not_authorize_execution():
    out=check_dated_market_condition(binding=binding(),tick_certified=True,band_certified=True,
        trading_state='open',restriction_state='none',acceptance_state='accepting',
        operational_state_certified=True)
    assert out['status']=='READY_RULE_SHAPE_ONLY' and out['reason_codes']==[]
    assert not out['allocation_confirmed'] and out['metrics'] is None and not out['qualified_for_real_data']

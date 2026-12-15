from copy import deepcopy
import pytest
from stock_ai.backtest.fill_scenario import audit_fill_scenario, run_scenario_rehearsal
from test_swing_v4_gated import setup
from test_swing_v3_schema import BLOB, AS_OF


@pytest.fixture
def scenario():
    return dict(scenario_id='synthetic_daily_v1', purpose='test assumption', rationale='synthetic rehearsal',
                limitations=['allocation not observed', 'intraday order unknown'],
                evidence_ids=['synthetic_fixture'], registered_at='2025-01-01T00:00:00Z')


def test_synthetic_wrapper_runs_existing_engine_and_keeps_real_blocked(scenario):
    snap, rules, bands, actions = setup()
    output = run_scenario_rehearsal(snap, scenario=scenario, as_of=AS_OF, source_blobs={'s':BLOB},
        strategy='hold', priority=snap.symbols, gate_rules=rules, daily_bands=bands, action_states=actions)
    assert output['result']['complete'] and output['result']['portfolio'].entries
    assert output['fill_scenario_audit']['actual_allocation'] == 'unconfirmed'
    assert output['fill_scenario_audit']['status'] == 'BLOCKED_FOR_REAL_MARKET'
    assert output['qualified_for_real_data'] is False


@pytest.mark.parametrize('field,value', [('scenario_id',''), ('purpose',' '), ('rationale',None),
    ('limitations',[]), ('evidence_ids',[]), ('limitations',['same','same']),
    ('registered_at','2030-01-01T00:00:00Z'), ('extra',True)])
def test_invalid_or_late_scenario_stops_before_engine(monkeypatch, scenario, field, value):
    snap,rules,bands,actions=setup(); scenario[field]=value; calls=[]
    monkeypatch.setattr('stock_ai.backtest.fill_scenario.run_swing_v4_gated', lambda *a,**k:calls.append(True))
    with pytest.raises(ValueError):
        run_scenario_rehearsal(snap,scenario=scenario,as_of=AS_OF,source_blobs={'s':BLOB},
            strategy='hold',priority=snap.symbols,gate_rules=rules,daily_bands=bands,action_states=actions)
    assert not calls


def test_scenario_hash_changes_with_assumptions(scenario):
    a=audit_fill_scenario(scenario,first_decision_at='2025-03-01T00:00:00Z')
    modified=deepcopy(scenario);modified['rationale']='another assumption'
    b=audit_fill_scenario(modified,first_decision_at='2025-03-01T00:00:00Z')
    assert a['scenario_sha256']!=b['scenario_sha256']
    assert not a['qualified_for_real_data'] and not b['qualified_for_real_data']


def test_non_synthetic_snapshot_rejected_before_engine(monkeypatch, scenario):
    snap,rules,bands,actions=setup(); calls=[]
    monkeypatch.setattr('stock_ai.backtest.fill_scenario.run_swing_v4_gated', lambda *a,**k:calls.append(True))
    data=snap.model_dump(); data['synthetic']=False
    with pytest.raises(ValueError, match='synthetic snapshot required'):
        run_scenario_rehearsal(data,scenario=scenario,as_of=AS_OF,source_blobs={'s':BLOB},
            strategy='hold',priority=snap.symbols,gate_rules=rules,daily_bands=bands,action_states=actions)
    assert not calls


def test_underlying_order_gate_still_blocks(scenario):
    snap,rules,bands,actions=setup(); bands.clear()
    with pytest.raises(ValueError,match='order gate blocked'):
        run_scenario_rehearsal(snap,scenario=scenario,as_of=AS_OF,source_blobs={'s':BLOB},
            strategy='hold',priority=snap.symbols,gate_rules=rules,daily_bands=bands,action_states=actions)

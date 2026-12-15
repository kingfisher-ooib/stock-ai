from copy import deepcopy
import pytest
from stock_ai.backtest.timed_gate_rehearsal import audit_timed_synthetic_gate,run_timed_gate_rehearsal
from test_fill_scenario import scenario
from test_swing_v4_gated import setup
from test_swing_v3_schema import AS_OF,BLOB


@pytest.fixture
def inputs():
    snap,rules,_,_=setup();start=snap.sessions.index(snap.evaluation_start_session)
    actions=[];bands=[]
    for symbol in snap.symbols:
        for day in snap.sessions[start:]:
            common=dict(symbol=symbol,session=day,source_id='s',available_at='2025-01-01T00:00:00Z')
            actions.append(dict(common,known_action=False));bands.append(dict(common,lower='1',upper='1000'))
    return snap,rules,actions,bands


def run(inputs,scenario):
    snap,rules,actions,bands=inputs
    return run_timed_gate_rehearsal(snap,scenario=scenario,as_of=AS_OF,source_blobs={'s':BLOB},
        strategy='hold',priority=snap.symbols,gate_rules=rules,actions=actions,bands=bands)


def test_timed_declarations_reach_real_synthetic_engine(inputs,scenario):
    result=run(inputs,scenario)
    assert result['rehearsal']['rehearsal']['result']['complete']
    assert result['rehearsal']['rehearsal']['result']['portfolio'].entries
    assert not result['qualified_for_real_data']


@pytest.mark.parametrize('problem',['late_action','late_band','missing_action','missing_band','unknown_source',
                                    'unknown_action','duplicate','inverted_band','extra_field'])
def test_unusable_declaration_blocks_before_engine(inputs,scenario,monkeypatch,problem):
    snap,rules,actions,bands=inputs;calls=[];start=snap.sessions.index(snap.evaluation_start_session)
    if problem=='late_action':actions[0]['available_at']=snap.sessions[start]+'T00:00:00Z'
    if problem=='late_band':bands[0]['available_at']=snap.sessions[start]+'T00:00:00Z'
    if problem=='missing_action':actions.pop()
    if problem=='missing_band':bands.pop()
    if problem=='unknown_source':actions[0]['source_id']='unknown'
    if problem=='unknown_action':actions[0]['known_action']=None
    if problem=='duplicate':actions.append(deepcopy(actions[0]))
    if problem=='inverted_band':bands[0].update(lower='100',upper='1')
    if problem=='extra_field':actions[0]['verified']=True
    monkeypatch.setattr('stock_ai.backtest.timed_gate_rehearsal.run_corporate_rehearsal',lambda *a,**k:calls.append(True))
    with pytest.raises(ValueError):run(inputs,scenario)
    assert not calls


def test_non_synthetic_source_cannot_self_certify(inputs):
    snap,_,actions,bands=inputs
    data=snap.model_dump();data['synthetic']=False
    with pytest.raises(ValueError):audit_timed_synthetic_gate(data,as_of=AS_OF,source_blobs={'s':BLOB},actions=actions,bands=bands)


def test_previous_close_cutoff_is_inclusive(inputs):
    snap,_,actions,bands=inputs;first=snap.sessions.index(snap.evaluation_start_session)
    cutoff=snap.sessions[first-1]+'T07:00:00Z';actions[0]['available_at']=cutoff;bands[0]['available_at']=cutoff
    checked=audit_timed_synthetic_gate(snap,as_of=AS_OF,source_blobs={'s':BLOB},actions=actions,bands=bands)
    assert checked['status']=='SYNTHETIC_DECLARATIONS_ONLY' and not checked['qualified_for_real_data']
    actions[0]['available_at']=snap.sessions[first-1]+'T07:00:01Z'
    with pytest.raises(ValueError,match='before order cutoff'):
        audit_timed_synthetic_gate(snap,as_of=AS_OF,source_blobs={'s':BLOB},actions=actions,bands=bands)

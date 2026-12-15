from copy import deepcopy
import pytest
from stock_ai.backtest.corporate_rehearsal import (audit_snapshot_intervals,run_corporate_rehearsal,
                                                  audit_snapshot_corporate_events)
from test_fill_scenario import scenario
from test_parent_registration import plan
from test_swing_v4_gated import setup
from test_swing_v3_schema import fixture,load,BLOB,AS_OF


def test_derived_intervals_reach_existing_engine(scenario):
    snap,rules,bands,actions=setup()
    out=run_corporate_rehearsal(snap,scenario=scenario,as_of=AS_OF,source_blobs={'s':BLOB},
        strategy='hold',priority=snap.symbols,gate_rules=rules,daily_bands=bands,action_states=actions)
    assert out['corporate_interval_audit']['findings']==[]
    assert out['rehearsal']['result']['complete'] and not out['qualified_for_real_data']


def test_bad_snapshot_stops_before_order_engine(scenario,monkeypatch):
    snap,rules,bands,actions=setup();changed=snap.model_copy(update={'lots':()});calls=[]
    monkeypatch.setattr('stock_ai.backtest.corporate_rehearsal.run_scenario_rehearsal',lambda *a,**k:calls.append(True))
    with pytest.raises(ValueError):
        run_corporate_rehearsal(changed,scenario=scenario,as_of=AS_OF,source_blobs={'s':BLOB},
            strategy='hold',priority=snap.symbols,gate_rules=rules,daily_bands=bands,action_states=actions)
    assert not calls


def test_interval_diagnostic_stops_before_order_engine(scenario,monkeypatch):
    snap,rules,bands,actions=setup();calls=[]
    monkeypatch.setattr('stock_ai.backtest.corporate_rehearsal.audit_synthetic_corporate_intervals',
                        lambda **k:dict(findings=[dict(reason='split_basis_mismatch')]))
    monkeypatch.setattr('stock_ai.backtest.corporate_rehearsal.run_scenario_rehearsal',lambda *a,**k:calls.append(True))
    with pytest.raises(ValueError,match='interval gate blocked'):
        run_corporate_rehearsal(snap,scenario=scenario,as_of=AS_OF,source_blobs={'s':BLOB},
            strategy='hold',priority=snap.symbols,gate_rules=rules,daily_bands=bands,action_states=actions)
    assert not calls


def test_snapshot_raw_source_hash_checked():
    snap,_,_,_=setup()
    with pytest.raises(ValueError,match='SHA-256'):
        audit_snapshot_intervals(snap,as_of=AS_OF,source_blobs={'s':b'changed'})


def test_snapshot_with_split_and_distribution_preserves_unit_transition():
    from test_swing_v3_schema import with_events
    snap=load(with_events())
    result=audit_snapshot_intervals(snap,as_of=AS_OF,source_blobs={'s':BLOB})
    assert result['findings']==[]
    assert result['distribution_cash_audited'] is False
    assert result['qualified_for_real_data'] is False


def test_corporate_diagnostic_keeps_later_revisions_and_cash_out_of_earlier_decision():
    from test_swing_v3_schema import with_events
    data=with_events();data['sources'][0]['retrieved_at']='2025-01-01T00:00:00Z';snap=load(data);days=data['sessions']
    args=dict(as_of=AS_OF,source_blobs={'s':BLOB})
    early=audit_snapshot_corporate_events(snap,decision_at=days[61]+'T07:00:00Z',**args)
    event=early['events'][0]
    assert event['amount_revision_id']=='estimate' and event['amount_status']=='declared'
    assert event['cash_status']=='unconfirmed'
    late=audit_snapshot_corporate_events(snap,decision_at=days[69]+'T07:00:00Z',**args)
    assert late['events'][0]['amount_revision_id']=='final'
    assert late['events'][0]['cash_status']=='schedule_only_not_cash'
    assert not late['qualified_for_real_data'] and late['pnl_runs']==0


def test_corporate_diagnostic_reports_unknown_conversion_and_rejects_changed_original():
    from test_swing_v3_schema import with_events
    data=with_events();data['sources'][0]['retrieved_at']='2025-01-01T00:00:00Z';days=data['sessions']
    data['amount_revisions'][0]['quote_unit_basis_id']='ETF-X-new'
    data['splits'][0]['available_at']=days[63]+'T07:00:00Z'
    snap=load(data);args=dict(as_of=AS_OF,decision_at=days[61]+'T07:00:00Z',source_blobs={'s':BLOB})
    assert audit_snapshot_corporate_events(snap,**args)['events'][0]['amount_status']=='unit_conversion_unknown'
    args['source_blobs']={'s':b'changed'}
    with pytest.raises(ValueError,match='SHA-256'):audit_snapshot_corporate_events(snap,**args)


def test_corporate_diagnostic_does_not_expose_later_observed_source():
    from test_swing_v3_schema import with_events
    data=with_events();snap=load(data)
    result=audit_snapshot_corporate_events(snap,as_of=AS_OF,
        decision_at=data['sessions'][61]+'T07:00:00Z',source_blobs={'s':BLOB})
    assert result['events']==[] and not result['qualified_for_real_data']


def test_corporate_diagnostic_feeds_blocked_parent_plan(plan):
    import json
    from test_swing_v3_schema import with_events
    from stock_ai.backtest.blocked_parent_plan import build_blocked_parent_plan
    from stock_ai.data.preflight_summary import synthetic_corporate_diagnostics
    data=json.loads(json.dumps(with_events()).replace('ETF-X','1475').replace('ETF-Y','1306'))
    data['sources'][0]['retrieved_at']='2025-01-01T00:00:00Z'
    snap=load(data);result=audit_snapshot_corporate_events(snap,as_of=AS_OF,
        decision_at=data['sessions'][61]+'T07:00:00Z',source_blobs={'s':BLOB})
    checks=synthetic_corporate_diagnostics(result)
    assert len(checks)==6 and all(c['status']=='BLOCKED' for c in checks)
    assert any('account_cash_unconfirmed' in c['reason_code'] for c in checks if c['symbol']=='1475')
    config=(plan[1]/'config/swing.yaml').read_bytes()
    parent=build_blocked_parent_plan(config_raw=config,parent_id='synthetic_corporate',pins=plan[0]['pins'],checks=checks)
    assert len(parent['decisions'])==450 and all(r['status']=='EXCLUDED' for r in parent['decisions'])

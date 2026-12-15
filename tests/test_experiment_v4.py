import hashlib,json
import pytest
from stock_ai.backtest.experiment_v3 import Case
from stock_ai.backtest.experiment_v4 import create_v4_registration,execute_v4_registered
from test_swing_v3_schema import BLOB,AS_OF,load
from test_swing_v4_gated import setup,distribution_fixture


def make(tmp_path,*,with_distribution_policy=False,with_distribution=False,late_distribution_final=False):
    snap,rules,bands,actions=setup()
    if with_distribution:snap=distribution_fixture()
    if late_distribution_final:
        data=snap.model_dump();data['amount_revisions'][1]['available_at']=data['sessions'][-1]+'T07:00:00Z'
        snap=load(data)
    raw=snap.model_dump_json().encode()
    gate=dict(schema_version='stock-ai-v4-synthetic-gate-1',synthetic=True,rules=rules,
        bands=[dict(symbol=s,session=d,lower=v[0],upper=v[1]) for (s,d),v in bands.items()],
        actions=[dict(symbol=s,session=d,known_action=v) for (s,d),v in actions.items()])
    gr=json.dumps(gate).encode();root=tmp_path/'child'
    extra={}
    if with_distribution_policy:
        from stock_ai.backtest.cash_v3 import SYNTHETIC_SCHEDULED_DISTRIBUTION
        policy=json.dumps(dict(schema='stock-ai-synthetic-distribution-assumption-1',synthetic=True,
            assumption_id=SYNTHETIC_SCHEDULED_DISTRIBUTION,
            cash_timing='on_or_after_next_session_and_not_before_observation',
            amount_basis='gross_final_amount_known_when_processed',tax='excluded')).encode()
        extra=dict(distribution_policy_raw=policy,distribution_policy_sha256=hashlib.sha256(policy).hexdigest())
    create_v4_registration(root,gate_raw=gr,gate_sha256=hashlib.sha256(gr).hexdigest(),
        experiment_id='v4_test',raw=raw,snapshot_sha256=hashlib.sha256(raw).hexdigest(),
        as_of=AS_OF,source_blobs={'s':BLOB},cases=[Case('hold','hold',snap.symbols)],max_runs=1,**extra)
    return root


def test_registered_v4_executes_once_and_keeps_v3_registration(tmp_path):
    root=make(tmp_path);r=execute_v4_registered(root,case_id='hold')
    assert r['status']=='COMPLETED' and not r['qualified_for_real_data']
    assert (root/'registration.json').exists() and (root/'gate.json').exists()
    with pytest.raises(ValueError,match='already attempted'):execute_v4_registered(root,case_id='hold')


@pytest.mark.parametrize('target',['gate.json','input.json','source-0000.bin'])
def test_changed_gate_or_source_consumes_failed_attempt(tmp_path,target):
    root=make(tmp_path);(root/target).write_bytes(b'changed')
    r=execute_v4_registered(root,case_id='hold')
    assert r['status']=='FAILED' and r['evaluation'] is None
    assert (root/'attempts/hold.json').exists()
    with pytest.raises(ValueError,match='already attempted'):execute_v4_registered(root,case_id='hold')


def test_bad_gate_digest_rejected_before_directory_creation(tmp_path):
    snap,_,_,_=setup();raw=snap.model_dump_json().encode();root=tmp_path/'child'
    with pytest.raises(ValueError,match='SHA'):
        create_v4_registration(root,gate_raw=b'{}',gate_sha256='0'*64,experiment_id='x',raw=raw,
          snapshot_sha256=hashlib.sha256(raw).hexdigest(),as_of=AS_OF,source_blobs={'s':BLOB},
          cases=[Case('hold','hold',snap.symbols)],max_runs=1)
    assert not root.exists()


def test_gate_failure_is_saved_without_metrics(tmp_path):
    snap,rules,bands,actions=setup();bands.pop(('1475',snap.evaluation_start_session))
    raw=snap.model_dump_json().encode()
    gate=dict(schema_version='stock-ai-v4-synthetic-gate-1',synthetic=True,rules=rules,
        bands=[dict(symbol=s,session=d,lower=v[0],upper=v[1]) for (s,d),v in bands.items()],
        actions=[dict(symbol=s,session=d,known_action=v) for (s,d),v in actions.items()])
    gr=json.dumps(gate).encode();root=tmp_path/'child'
    create_v4_registration(root,gate_raw=gr,gate_sha256=hashlib.sha256(gr).hexdigest(),
        experiment_id='bad_gate',raw=raw,snapshot_sha256=hashlib.sha256(raw).hexdigest(),
        as_of=AS_OF,source_blobs={'s':BLOB},cases=[Case('hold','hold',snap.symbols)],max_runs=1)
    r=execute_v4_registered(root,case_id='hold')
    assert r['status']=='STOPPED' and r['evaluation'] is None and r['result'] is None
    assert r['gate_diagnostic']['reason_codes']==['actual_daily_price_band_unconfirmed']
    assert json.loads((root/'outcomes/hold.json').read_text())['status']=='STOPPED'


def test_interruption_keeps_started_attempt_without_fake_result(tmp_path,monkeypatch):
    root=make(tmp_path)
    def interrupt(*args,**kwargs):raise KeyboardInterrupt
    monkeypatch.setattr('stock_ai.backtest.experiment_v4.run_swing_v4_gated',interrupt)
    with pytest.raises(KeyboardInterrupt):execute_v4_registered(root,case_id='hold')
    assert (root/'attempts/hold.json').exists() and not (root/'outcomes/hold.json').exists()
    with pytest.raises(ValueError,match='already attempted'):execute_v4_registered(root,case_id='hold')


def test_changed_binding_rejected_before_attempt(tmp_path):
    root=make(tmp_path);p=root/'v4-binding.json';p.write_bytes(p.read_bytes()+b' ')
    with pytest.raises(ValueError,match='binding SHA'):execute_v4_registered(root,case_id='hold')
    assert not list((root/'attempts').glob('*.json'))


def test_registered_distribution_assumption_is_bound_and_reported(tmp_path):
    from stock_ai.backtest.cash_v3 import SYNTHETIC_SCHEDULED_DISTRIBUTION
    root=make(tmp_path,with_distribution_policy=True)
    result=execute_v4_registered(root,case_id='hold')
    assert result['status']=='COMPLETED'
    assert result['evaluation']['assumptions']['distribution_cash_assumption']==SYNTHETIC_SCHEDULED_DISTRIBUTION
    assert not result['qualified_for_real_data']


def test_modified_distribution_assumption_is_not_used(tmp_path):
    root=make(tmp_path,with_distribution_policy=True)
    (root/'distribution-policy.json').write_text('{}')
    result=execute_v4_registered(root,case_id='hold')
    assert result['status']=='FAILED' and result['evaluation'] is None


def test_registered_distribution_assumption_reconciles_actual_synthetic_holdings(tmp_path):
    root=make(tmp_path,with_distribution_policy=True,with_distribution=True)
    result=execute_v4_registered(root,case_id='hold')
    assert result['status']=='COMPLETED' and result['evaluation']['reconciliation']=='passed'
    assert result['result']['portfolio']['cash']['distribution_credits']!='0'
    assert not result['qualified_for_real_data']


def test_unknown_assumed_distribution_stops_registered_run_without_metrics(tmp_path):
    root=make(tmp_path,with_distribution_policy=True,with_distribution=True,late_distribution_final=True)
    result=execute_v4_registered(root,case_id='hold')
    assert result['status']=='STOPPED' and result['reason']=='synthetic_distribution_unresolved'
    assert result['result'] is None and result['evaluation'] is None


def test_gate_diagnostic_rejects_untrusted_payload():
    from stock_ai.backtest.swing_v4_gated import SyntheticGateBlocked
    with pytest.raises(ValueError,match='diagnostic reason'):
        SyntheticGateBlocked(stage='buy',symbol='1475',session='2025-01-06',reason_codes=['private payload'])
    with pytest.raises(ValueError,match='diagnostic'):
        SyntheticGateBlocked(stage='buy',symbol='../secret',session='2025-01-06',reason_codes=['dated_rule_missing'])


def test_unexpected_exception_is_not_mislabelled_gate_stop(tmp_path,monkeypatch):
    root=make(tmp_path)
    def fail(*a,**k):raise RuntimeError('secret payload')
    monkeypatch.setattr('stock_ai.backtest.experiment_v4.run_swing_v4_gated',fail)
    r=execute_v4_registered(root,case_id='hold')
    assert r['status']=='FAILED' and 'gate_diagnostic' not in r and 'secret payload' not in json.dumps(r)

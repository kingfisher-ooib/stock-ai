"""Real synthetic engine integration; no market observations or real registration."""
from datetime import date,timedelta
import hashlib
import json
from pathlib import Path

import pytest

from stock_ai.backtest.experiment_v3 import Case,create_registration,_code_hashes
from stock_ai.backtest.parent_registration import register_parent
from stock_ai.backtest.rehearsal_runner import run_parent_rehearsal
from stock_ai.backtest.trial_ledger import rehearsal_inventory
from test_parent_registration import plan
from test_swing_v3_schema import fixture,BLOB


@pytest.fixture
def bound(plan,request):
    body,root=plan;data=fixture();symbol='1475'
    days=[];day=date(2024,10,1)
    while day<=date(2025,12,30):
        if day.weekday()<5:days.append(day.isoformat())
        day+=timedelta(days=1)
    common=dict(source_id='s',available_at='2024-01-01T00:00:00Z')
    data.update(symbols=[symbol],sessions=days,evaluation_start_session='2025-01-06',evaluation_end_session='2025-12-30',
        unit_bases=[dict(basis_id='old',symbol=symbol,effective_session=days[0],**common)],
        lots=[dict(symbol=symbol,effective_session=days[0],size=1,**common)],
        execution_rules=[dict(symbol=symbol,start_session='2025-01-06',end_session='2025-12-30',tick_yen='1',
                             fee_per_side='0',spread_bps='6',slippage_bps='2',assumption_id='synthetic-only',**common)],
        bars=[dict(symbol=symbol,session_date=d,unit_basis_id='old',open='100',high='102',low='99',close='101',
                   volume=100,source_id='s',available_at=d+'T07:00:00Z') for d in days])
    data['sources'][0].update(retrieved_at='2026-01-01T00:00:00Z',available_at=common['available_at'],document_date='2024-01-01')
    mutation=getattr(request,'param',None)
    v4_mode=mutation in ('v4','v4trade','v4trade_missing','v4scenario','v4policy','v4policy_unpinned')
    timed_mode=mutation in ('v4timed','v4timed_late','v4timed_mismatch','v4timed_trade','v4timed_exit_block','v4timed_unknown_scenario_evidence')
    trading=mutation in ('v4trade','v4trade_missing','v4timed_trade','v4timed_exit_block')
    if trading:
        for bar in data['bars']:
            if bar['session_date']>='2025-01-08':
                factor=0.5 if bar['session_date']=='2025-01-08' else 0.25
                for key in ('open','high','low','close'):
                    from decimal import Decimal
                    bar[key]=str(Decimal(bar[key])*Decimal(str(factor)))
    method='A' if trading else 'cash'
    case='validation_1475_primary_'+method;raw=json.dumps(data).encode();child=root/'child'
    creator=create_registration
    extra={}
    if v4_mode or timed_mode:
        from stock_ai.backtest.experiment_v4 import create_v4_registration
        targets=[d for d in days if d>='2025-01-06']
        rules={symbol:[dict(symbol=symbol,start=targets[0],end=targets[-1],lot=1,tick_table='etf_one_unit',source_id='synthetic',available_at='2024-01-01T00:00:00Z')]} if trading or timed_mode else {symbol:[]}
        bands=[dict(symbol=symbol,session=d,lower='1',upper='1000') for d in targets] if trading or timed_mode else []
        if mutation=='v4timed_exit_block':
            next(r for r in bands if r['session']=='2025-01-09')['lower']='30'
        if mutation=='v4trade_missing':bands=[r for r in bands if r['session']!='2025-01-09']
        actions=[dict(symbol=symbol,session=d,known_action=False) for d in targets] if trading or timed_mode else []
        gate=json.dumps(dict(schema_version='stock-ai-v4-synthetic-gate-1',synthetic=True,rules=rules,bands=bands,actions=actions)).encode()
        creator=create_v4_registration;extra=dict(gate_raw=gate,gate_sha256=hashlib.sha256(gate).hexdigest())
        if mutation in ('v4policy','v4policy_unpinned'):
            from stock_ai.backtest.cash_v3 import SYNTHETIC_SCHEDULED_DISTRIBUTION
            policy=json.dumps(dict(schema='stock-ai-synthetic-distribution-assumption-1',synthetic=True,
                assumption_id=SYNTHETIC_SCHEDULED_DISTRIBUTION,
                cash_timing='on_or_after_next_session_and_not_before_observation',
                amount_basis='gross_final_amount_known_when_processed',tax='excluded')).encode()
            extra.update(distribution_policy_raw=policy,distribution_policy_sha256=hashlib.sha256(policy).hexdigest())
    creator(child,experiment_id='synthetic_binding_test',raw=raw,snapshot_sha256=hashlib.sha256(raw).hexdigest(),
                        as_of='2026-01-02T00:00:00Z',source_blobs={'s':BLOB},cases=[Case(case,method,(symbol,))],max_runs=1,**extra)
    if mutation and not v4_mode and not timed_mode:
        registration=json.loads((child/'registration.json').read_text())
        if mutation=='period':registration['period'][0]='2025-01-07'
        elif mutation=='method':registration['cases'][0]['strategy']='A'
        elif mutation=='priority':registration['cases'][0]['priority']=['1306']
        elif mutation=='config':registration['cases'][0]['config']['trade_risk_yen']=200
        elif mutation=='real':registration['real_data_enabled']=True
        altered=json.dumps(registration).encode();(child/'registration.json').write_bytes(altered)
        (child/'registration-sha256.json').write_text(json.dumps({'sha256':hashlib.sha256(altered).hexdigest()}))
    repo=Path(__file__).resolve().parents[1];pins=[]
    if v4_mode or timed_mode:
        from stock_ai.backtest.experiment_v4 import _v4_hashes
        code_hashes=_v4_hashes()
    else:code_hashes=_code_hashes()
    for name,digest in code_hashes.items():
        path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes((repo/name).read_bytes())
        pins.append(dict(pin_id='code_'+str(len(pins)),role='code',path=name,sha256=digest))
    for name,role in [('child/registration.json','input'),('child/input.json','input'),('child/source-0000.bin','evidence')]:
        pins.append(dict(pin_id='pin_'+str(len(pins)),role=role,path=name,sha256=hashlib.sha256((root/name).read_bytes()).hexdigest()))
    if v4_mode or timed_mode:
        names=['child/v4-binding.json','child/gate.json']
        if mutation=='v4policy':names.append('child/distribution-policy.json')
        for name in names:
            pins.append(dict(pin_id='pin_'+str(len(pins)),role='input',path=name,sha256=hashlib.sha256((root/name).read_bytes()).hexdigest()))
    if mutation=='v4scenario' or timed_mode:
        scenario=dict(scenario_id='synthetic_v1',purpose='synthetic rehearsal',rationale='synthetic assumption',
                      limitations=['allocation unobserved'],evidence_ids=['unknown' if mutation=='v4timed_unknown_scenario_evidence' else 's'],registered_at='2024-01-01T00:00:00Z')
        (child/'fill-scenario.json').write_text(json.dumps(scenario))
        for name,role in [('child/fill-scenario.json','input'),
                          ('src/stock_ai/backtest/fill_scenario.py','code'),
                          ('src/stock_ai/backtest/scenario_parent_runner.py','code'),
                          ('src/stock_ai/backtest/rehearsal_runner.py','code'),
                          ('src/stock_ai/backtest/execution_cost_check.py','code'),
                          ('src/stock_ai/backtest/corporate_rehearsal.py','code'),
                          ('src/stock_ai/data/corporate_intervals.py','code')]:
            path=root/name
            if role=='code':
                path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes((repo/name).read_bytes())
            pins.append(dict(pin_id='pin_'+str(len(pins)),role=role,path=name,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    if timed_mode:
        timed=dict(schema_version='stock-ai-timed-gate-synthetic-1',synthetic=True,
            actions=[dict(r,source_id='s',available_at='2024-01-01T00:00:00Z') for r in actions],
            bands=[dict(r,source_id='s',available_at='2024-01-01T00:00:00Z') for r in bands])
        if mutation=='v4timed_late':timed['actions'][0]['available_at']='2025-01-06T00:00:00Z'
        if mutation=='v4timed_mismatch':timed['bands'][0]['upper']='999'
        (child/'timed-gate.json').write_text(json.dumps(timed))
        for name,role in [('child/timed-gate.json','input'),('src/stock_ai/backtest/timed_parent_guard.py','code'),
                          ('src/stock_ai/backtest/timed_gate_rehearsal.py','code'),
                          ('src/stock_ai/backtest/synthetic_cost_reconciliation.py','code')]:
            path=root/name
            if role=='code':
                path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes((repo/name).read_bytes())
            pins.append(dict(pin_id='pin_'+str(len(pins)),role=role,path=name,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    body['pins']=pins
    for d in body['decisions']:d['pin_ids']=[p['pin_id'] for p in pins]
    selected=next(d for d in body['decisions'] if d['case_id']==case)
    selected.update(status='PLANNED',excluded_symbols=[],reasons=[])
    raw=json.dumps(body).encode();register_parent(raw,sha256=hashlib.sha256(raw).hexdigest(),source_root=root)
    return root,body['parent_id'],case


def run(bound):
    root,parent,case=bound
    return run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child')


def test_actual_synthetic_execution_uses_both_ledgers(bound):
    r=run(bound);root,_,case=bound
    assert r['status']=='COMPLETED' and r['synthetic_outcome']['evaluation']['metrics']['net_pnl_yen']=='0'
    assert (root/'child/attempts'/(case+'.json')).is_file()
    assert rehearsal_inventory(root)['rows'][0]['status']=='COMPLETED'
    assert not r['qualified_for_real_data'] and r['real_pnl_runs']==0
    with pytest.raises(ValueError):run(bound)


@pytest.mark.parametrize('name',['child/input.json','child/registration.json','child/source-0000.bin','src/stock_ai/backtest/swing_v3.py'])
def test_changed_pins_fail_after_consuming_start(bound,name):
    (bound[0]/name).write_bytes(b'changed')
    r=run(bound)
    assert r['status']=='FAILED' and r['synthetic_outcome'] is None
    assert rehearsal_inventory(bound[0])['consumed']==1
    assert not list((bound[0]/'child/attempts').glob('*.json'))


def test_execution_exception_is_saved_without_payload(bound,monkeypatch):
    def fail(*args,**kwargs):raise RuntimeError('private payload')
    monkeypatch.setattr('stock_ai.backtest.experiment_v3.execute_registered',fail)
    r=run(bound)
    assert r['status']=='FAILED' and 'private payload' not in json.dumps(r)
    assert rehearsal_inventory(bound[0])['rows'][0]['status']=='FAILED'


def test_interrupt_leaves_consumed_unresolved_start(bound,monkeypatch):
    def stop(*args,**kwargs):raise KeyboardInterrupt
    monkeypatch.setattr('stock_ai.backtest.experiment_v3.execute_registered',stop)
    with pytest.raises(KeyboardInterrupt):run(bound)
    assert rehearsal_inventory(bound[0])['rows'][0]['status']=='STARTED_UNRESOLVED'
    with pytest.raises(ValueError):run(bound)


@pytest.mark.parametrize('bound',['period','method','priority','config','real'],indirect=True)
def test_even_parent_pinned_child_cannot_change_fixed_slot(bound):
    r=run(bound)
    assert r['status']=='FAILED' and r['reason_code']=='binding_preflight_failed'
    assert not list((bound[0]/'child/attempts').glob('*.json'))
    assert rehearsal_inventory(bound[0])['consumed']==1


def test_stopped_outcome_stays_stopped(bound,monkeypatch):
    monkeypatch.setattr('stock_ai.backtest.experiment_v3.execute_registered',
        lambda *a,**k:dict(status='STOPPED',synthetic=True,qualified_for_real_data=False))
    assert run(bound)['status']=='STOPPED'
    assert rehearsal_inventory(bound[0])['rows'][0]['status']=='STOPPED'


def test_bound_result_is_reported_and_tampering_is_detected(bound):
    from stock_ai.backtest.comparison_report import comparison_inventory
    root,parent,case=bound
    result=run(bound)
    assert result['status']=='COMPLETED'
    row=next(r for r in comparison_inventory(root,parent_id=parent)['rows'] if r['case_id']==case)
    assert row['metrics']['net_pnl_yen']=='0' and not row['adopted']
    path=root/'child/outcomes'/(case+'.json')
    path.write_text(path.read_text()+' ')
    row=next(r for r in comparison_inventory(root,parent_id=parent)['rows'] if r['case_id']==case)
    assert row['metrics'] is None and row['metric_reason']=='artifact_sha_mismatch'


def test_zero_trade_reasons_are_preserved_in_comparison(bound):
    from stock_ai.backtest.comparison_report import comparison_inventory
    root,parent,case=bound;run(bound)
    row=next(r for r in comparison_inventory(root,parent_id=parent)['rows'] if r['case_id']==case)
    assert row['metrics']['trade_count']==0
    assert row['unavailable_reasons']['expectancy_yen']=='no_trades'
    assert row['unavailable_reasons']['expectancy_95pct']=='fewer_than_30_trades'
    assert row['reconciliation']=='passed' and row['bootstrap']['interval'] is None


def test_zero_net_is_not_adopted(bound):
    from stock_ai.backtest.comparison_report import comparison_inventory
    root,parent,case=bound;run(bound)
    row=next(r for r in comparison_inventory(root,parent_id=parent)['rows'] if r['case_id']==case)
    assert row['assessment']=='REJECTED_NONPOSITIVE' and not row['adopted']


def test_cost_scope_gate_runs_before_child_execution(bound,monkeypatch):
    calls=[]
    def reject(**kwargs):
        calls.append(kwargs)
        raise ValueError('unverified cost')
    monkeypatch.setattr('stock_ai.backtest.rehearsal_runner.enforce_cost_scope',reject)
    r=run(bound)
    assert r['status']=='FAILED' and r['reason_code']=='binding_preflight_failed'
    assert len(calls)==1 and calls[0]['cost_config']==dict(spread_bps=6,slippage_bps=2,fee_per_side=0)
    assert not list((bound[0]/'child/attempts').glob('*.json'))
    assert rehearsal_inventory(bound[0])['rows'][0]['status']=='FAILED'


def test_cost_scope_in_success_is_explicitly_synthetic(bound):
    result=run(bound)
    assert result['cost_scope']['scope']=='synthetic_rehearsal'
    assert result['cost_scope']['cost_evidence_status']=='unverified_research_assumption'
    assert not result['cost_scope']['qualified_for_real_data']


@pytest.mark.parametrize('bound',['v4'],indirect=True)
def test_v4_parent_binding_and_shared_budget(bound):
    root,parent,case=bound
    r=run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)
    assert r['status']=='COMPLETED' and not r['qualified_for_real_data']
    assert rehearsal_inventory(root)['rows'][0]['status']=='COMPLETED'
    with pytest.raises(ValueError,match='consumed'):
        run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)


@pytest.mark.parametrize('bound',['v4policy','v4policy_unpinned'],indirect=True)
def test_parent_requires_registered_distribution_assumption(bound,request):
    root,parent,case=bound
    result=run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)
    if request.node.callspec.params['bound']=='v4policy':
        assert result['status']=='COMPLETED'
        assert result['synthetic_outcome']['evaluation']['assumptions']['distribution_cash_assumption']
    else:
        assert result['status']=='FAILED' and result['reason_code']=='binding_preflight_failed'
        assert not list((root/'child/attempts').glob('*.json'))
    assert rehearsal_inventory(root)['consumed']==1 and not result['qualified_for_real_data']


@pytest.mark.parametrize('bound',['v4'],indirect=True)
@pytest.mark.parametrize('path',['child/gate.json','child/v4-binding.json','src/stock_ai/backtest/swing_v4_gated.py'])
def test_v4_changed_pin_fails_after_shared_start(bound,path):
    root,parent,case=bound;(root/path).write_bytes(b'changed')
    r=run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)
    assert r['status']=='FAILED' and rehearsal_inventory(root)['consumed']==1
    assert not list((root/'child/attempts').glob('*.json'))


@pytest.mark.parametrize('bound',['v4'],indirect=True)
def test_v4_child_cannot_bypass_gate_using_v3_engine(bound):
    root,parent,case=bound
    r=run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=3)
    assert r['status']=='FAILED' and r['reason_code']=='binding_preflight_failed'
    assert not list((root/'child/attempts').glob('*.json'))
    assert rehearsal_inventory(root)['consumed']==1


@pytest.mark.parametrize('bound',['v4trade','v4trade_missing'],indirect=True)
def test_v4_trading_gap_or_gate_failure_consumes_shared_slot(bound,monkeypatch,request):
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.signal',lambda h,s:(h[-1]['bar_date']<'2025-01-08',h[-1]['close']-1,h[-1]['close']-2))
    root,parent,case=bound
    result=run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)
    assert rehearsal_inventory(root)['consumed']==1
    if request.node.callspec.params['bound']=='v4trade_missing':
        assert result['status']=='STOPPED' and result['synthetic_outcome']['evaluation'] is None
        assert result['reason_code']=='synthetic_gate_blocked'
        assert result['synthetic_outcome']['gate_diagnostic']['reason_codes']==['actual_daily_price_band_unconfirmed']
    else:
        assert result['status']=='COMPLETED'
        from decimal import Decimal
        assert Decimal(result['synthetic_outcome']['evaluation']['metrics']['worst_trade_yen']) < -100
    with pytest.raises(ValueError,match='consumed'):
        run_parent_rehearsal(root,parent_id=parent,case_id=case,experiment_directory='child',engine_version=4)

import hashlib
import json
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path

import pytest

import test_forward_checkpoint_replay_synthetic as checkpoint_tests
from test_forward_plan_synthetic import setup
from test_forward_snapshot_journal import observation,transition
from test_swing_v3_schema import fixture,load
from stock_ai.backtest.entitlement_v3 import _snapshot_hash
from stock_ai.backtest.forward_decision_synthetic import prepare_checkpointed_synthetic_decision
from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
from stock_ai.backtest.forward_plan_synthetic import register_synthetic_forward_plan
from stock_ai.backtest.forward_rights_continuation_synthetic import (append_synthetic_rights_continuation,
    recover_synthetic_rights_continuation,append_synthetic_rights_continuation_or_stop,
    recover_synthetic_rights_continuation_stop)
from stock_ai.backtest.forward_rights_report_synthetic import (report_synthetic_rights_continuation,
                                                                save_synthetic_rights_continuation_report)


@pytest.mark.parametrize('strategy',['A','B','C'])
def test_cash_origin_through_strategy_rights_and_terminal_recovery(setup,monkeypatch,strategy):
    original=checkpoint_tests.prepared
    def sha(raw):return hashlib.sha256(raw).hexdigest()
    def source(source_id,raw,at,day):
        return dict(source_id=source_id,origin='synthetic',locator='test fixture',sha256=sha(raw),
                    retrieved_at=at,document_date=day,available_at=at,availability_basis='synthetic')
    def event_notice(source_id,event_id,symbol,prior,target,at):
        event=dict(source_id=source_id,available_at=at,event_id=event_id,symbol=symbol,last_cum_session=prior,
            ex_session=target,distribution_record_date=target,quote_unit_basis_id=('ETF-X-old' if symbol=='1475' else 'ETF-Y-old'),
            date_evidence='direct')
        revision=dict(source_id=source_id,available_at=at,revision_id=event_id+'-estimate',event_id=event_id,
            supersedes_revision_id=None,quoted_amount='1',quoted_units=1,quote_unit_basis_id=event['quote_unit_basis_id'],status='estimate')
        raw=json.dumps(dict(schema='stock-ai-forward-distribution-notice-synthetic-1',synthetic=True,
                            entitlement=event,amount_revisions=[revision])).encode()
        return event,revision,raw
    def gate(source_id,at,target,action_symbol=None):
        return json.dumps(dict(schema='stock-ai-forward-open-gate-synthetic-1',synthetic=True,target_session=target,
            available_at=at,rules=[dict(symbol=s,start=target,end=target,lot=1,tick_table='etf_one_unit',
                source_id=source_id,available_at=at) for s in ('1475','1306')],
            bands=[dict(symbol=s,lower='1',upper='1000') for s in ('1475','1306')],
            actions=[dict(symbol=s,known_action=s==action_symbol) for s in ('1475','1306')])).encode()
    def prepared_notice(**kwargs):
        previous,current,state,params=original(**kwargs)
        prior=previous.sessions[-1];first=current.sessions[-1];second=fixture()['sessions'][63]
        at=previous.sessions[-2]+'T06:00:00Z';first_gate=json.loads(params['gate_raw'])
        for row in first_gate['actions']:row['known_action']=row['symbol']=='1475'
        gate_raw=json.dumps(first_gate).encode()
        event,revision,notice=event_notice('d','first','1475',prior,first,at)
        at2=first+'T06:00:00Z';event2,revision2,notice2=event_notice('d2','second','1306',first,second,at2)
        gate2=gate('g2',at2,second,'1306')
        old=previous.model_dump();new=current.model_dump()
        for data in (old,new):
            import math
            for bar in data['bars']:
                index=min(data['sessions'].index(bar['session_date']),61)
                if strategy=='B':
                    price=round(100+index*.2+math.sin(index*.7)*1.2-(2 if index==61 else 0))
                else:
                    price=round(100+index*.3)+(2 if strategy=='C' and index==61 else 0)
                bar.update(open=str(price),high=str(price+1),low=str(price-1),close=str(price),
                           volume=1000 if strategy=='C' and index==61 else 100)
            next(s for s in data['sources'] if s['source_id']=='g')['sha256']=sha(gate_raw)
            data['sources']=tuple(data['sources'])+(source('d',notice,at,previous.sessions[-2]),)
        new['sources']=tuple(new['sources'])+(source('d2',notice2,at2,first),source('g2',gate2,at2,first))
        new['entitlements']=(event,);new['amount_revisions']=(revision,)
        old_blobs=dict(params['previous_source_blobs'],g=gate_raw,d=notice)
        new_blobs=dict(old_blobs,d2=notice2,g2=gate2)
        previous=load(old,source_blobs=old_blobs);current=load(new,source_blobs=new_blobs)
        params.update(previous_source_blobs=old_blobs,current_source_blobs=new_blobs,gate_raw=gate_raw,
                      expected_previous_sha256=_snapshot_hash(previous))
        return previous,current,state,params
    monkeypatch.setattr(checkpoint_tests,'prepared',prepared_notice)
    root,source_sha,first_record,checkpoint,previous,current,empty_state,params=checkpoint_tests.initialized(
        setup,monkeypatch,empty=True,replay_mode=True,third_session=True,strategy=strategy)
    first=current.sessions[-1];second=fixture()['sessions'][63];terminal=fixture()['sessions'][64]
    def calendar(prior,target,following):
        return json.dumps(dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
            next_session=target,following_session=following,available_at=prior+'T06:00:00Z')).encode()
    first_calendar=calendar(previous.sessions[-1],first,second)
    decision=prepare_checkpointed_synthetic_decision(root,run_id='sample',plan_sha256=source_sha,
        expected_tail=first_record['record_hash'],checkpoint_sha256=checkpoint['sha256'],snapshot=previous,
        source_blobs=params['previous_source_blobs'],calendar_raw=first_calendar,calendar_sha256=sha(first_calendar),
        gate_raw=params['gate_raw'],gate_source_id='g')
    initial=decision['portfolio'];assert any(r.request.symbol=='1306' for r in initial.cash.reservations)
    policy=Path('config/synthetic-distribution-policy-v1.json').read_bytes()
    (root/'config/synthetic-distribution-policy-v1.json').write_bytes(policy)
    rights_plan=dict(setup[1],run_id='verified_rights',sessions=[first,second,terminal],reconciliation_deadline='2025-04-08',
        distribution_policy_sha256=sha(policy),
        first_rights_gate_sha256=sha(params['gate_raw']),first_rights_gate_source_id='g',
        initial_anchor=dict(run_id='sample',plan_sha256=source_sha,journal_tail=first_record['record_hash'],
            checkpoint_sha256=checkpoint['sha256'],calendar_sha256=sha(first_calendar)))
    raw=json.dumps(rights_plan).encode();monkeypatch.setattr('stock_ai.backtest.forward_plan_synthetic._now',
                                                             lambda:datetime(2025,1,1,tzinfo=timezone.utc))
    register_synthetic_forward_plan(root,raw,sha256=sha(raw))
    rights_sha=sha((root/'data/synthetic-forward-registry/verified_rights.json').read_bytes())
    trans=transition(previous,current);trans['previous_source_blobs']=params['previous_source_blobs']
    trans['current_source_blobs']=params['current_source_blobs']
    snapshots=[previous,current];sources=[params['previous_source_blobs'],params['current_source_blobs']]
    rights_inputs=dict(snapshots=snapshots,source_blobs=sources,initial_state=initial,
                       expected_before_sha256=_snapshot_hash(previous),gate_raw=params['gate_raw'],distribution_policy_raw=policy)
    parent=append_synthetic_observation(root,run_id='verified_rights',plan_sha256=rights_sha,expected_tail=None,
        observation=observation(current),snapshot_transition=trans,rights_replay=rights_inputs)
    assert parent['status']=='OBSERVED_SYNTHETIC'
    at2=first+'T06:00:00Z';event2,revision2,_=event_notice('d2','second','1306',first,second,at2)
    third_at=second+'T06:00:00Z';gate3=gate('g3',third_at,terminal)
    data=current.model_dump();data['sessions']=tuple(data['sessions'])+(second,);data['evaluation_end_session']=second
    for rule in data['execution_rules']:rule['end_session']=second
    for bar in fixture()['bars']:
        if bar['session_date']==second:
            data['bars']=tuple(data['bars'])+(dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']]),)
    data['entitlements']=tuple(data['entitlements'])+(event2,);data['amount_revisions']=tuple(data['amount_revisions'])+(revision2,)
    data['sources']=tuple(data['sources'])+(source('g3',gate3,third_at,second),)
    blobs2=dict(params['current_source_blobs'],g3=gate3);next_snapshot=load(data,source_blobs=blobs2)
    data2=next_snapshot.model_dump();data2['sessions']=tuple(data2['sessions'])+(terminal,);data2['evaluation_end_session']=terminal
    pay_at=terminal+'T00:00:00Z';pay_raw=b'synthetic final distribution and payment date'
    data2['sources']=tuple(data2['sources'])+(source('pay',pay_raw,pay_at,terminal),)
    data2['amount_revisions']=tuple(data2['amount_revisions'])+(dict(source_id='pay',available_at=pay_at,
        revision_id='second-final',event_id='second',supersedes_revision_id='second-estimate',quoted_amount='1',
        quoted_units=1,quote_unit_basis_id='ETF-Y-old',status='final'),)
    data2['cash_evidence']=(dict(source_id='pay',available_at=pay_at,event_id='second',
        scheduled_payment_date=second,cash_available_at=None,status='schedule_only',amount='0'),)
    for rule in data2['execution_rules']:rule['end_session']=terminal
    for bar in fixture()['bars']:
        if bar['session_date']==terminal:
            data2['bars']=tuple(data2['bars'])+(dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']]),)
    terminal_blobs=dict(blobs2,pay=pay_raw);terminal_snapshot=load(data2,source_blobs=terminal_blobs)
    second_calendar=calendar(first,second,terminal)
    terminal_calendar=calendar(second,terminal,'2025-04-07')
    steps=[dict(current=next_snapshot,source_blobs=blobs2,calendar_raw=second_calendar,
                calendar_sha256=sha(second_calendar),gate_raw=params['current_source_blobs']['g2'],gate_source_id='g2'),
           dict(current=terminal_snapshot,source_blobs=terminal_blobs,calendar_raw=terminal_calendar,
                calendar_sha256=sha(terminal_calendar),gate_raw=gate3,gate_source_id='g3')]
    branch=dict(run_id='verified_rights',plan_sha256=rights_sha,parent_tail=parent['record_hash'],snapshots=snapshots,
        initial_state=initial,expected_before_sha256=_snapshot_hash(previous),source_blobs=sources,
        initial_gate_raw=params['gate_raw'],initial_calendar_raw=first_calendar,distribution_policy_raw=policy)
    with pytest.raises(ValueError,match='initial holdings or orders differ'):
        append_synthetic_rights_continuation(root,**dict(branch,initial_state=empty_state),
                                            steps=steps[:1],expected_continuation_tail=None)
    if strategy=='B':
        # The fixed pullback rule schedules an exit on the known action day;
        # the action gate must stop rather than invent a same-day fill.
        with pytest.raises(ValueError,match='exit gate incomplete or blocked'):
            append_synthetic_rights_continuation(root,**branch,steps=steps[:1],expected_continuation_tail=None)
        assert not (root/'data/synthetic-rights-checkpoints/verified_rights/continuation/000000.json').exists()
        stopped=append_synthetic_rights_continuation_or_stop(root,**branch,steps=steps[:1],expected_continuation_tail=None)
        assert stopped['status']=='SYNTHETIC_RIGHTS_CONTINUATION_STOPPED' and stopped['metrics'] is None
        recovery=recover_synthetic_rights_continuation_stop(root,**branch,steps=steps[:1],
            expected_continuation_tail=stopped['record_hash'],expected_previous_tail=None)
        assert recovery['reason_code']=='synthetic_execution_gate_blocked' and recovery['metrics'] is None
        report=report_synthetic_rights_continuation(root,**branch,steps=steps[:1],stopped=True,
            expected_continuation_tail=stopped['record_hash'],expected_previous_tail=None)
        assert report['status']=='SYNTHETIC_RIGHTS_REPORT_STOPPED' and report['metrics'] is None
        saved_report=save_synthetic_rights_continuation_report(root,**branch,steps=steps[:1],stopped=True,
            expected_continuation_tail=stopped['record_hash'],expected_previous_tail=None)
        assert json.loads((root/saved_report['path']).read_text())['report']['metrics'] is None
        with pytest.raises(ValueError,match='continuation length mismatch'):
            append_synthetic_rights_continuation_or_stop(root,**branch,steps=steps[:1],expected_continuation_tail=None)
        return
    a=append_synthetic_rights_continuation(root,**branch,steps=steps[:1],expected_continuation_tail=None)
    b=append_synthetic_rights_continuation(root,**branch,steps=steps,expected_continuation_tail=a['record_hash'])
    result=recover_synthetic_rights_continuation(root,**branch,steps=steps,expected_continuation_tail=b['record_hash'])
    assert result['frame']['initial_state_independently_verified'] and result['frame']['terminal']
    assert any(r['event_id']=='second' and r['quantity']>0 for r in result['frame']['rights']['rights'])
    assert Decimal(result['frame']['portfolio']['cash']['distribution_credits'])>0
    assert len(result['frame']['portfolio']['cash']['payments'])==1
    assert result['frame']['portfolio']['positions']==[] and not result['qualified_for_real_data']
    report=report_synthetic_rights_continuation(root,**branch,steps=steps,expected_continuation_tail=b['record_hash'])
    assert report['status']=='SYNTHETIC_RIGHTS_REPORT' and report['evaluation']['reconciliation']=='passed'
    assert report['evaluation']['metrics']['trade_count']>0
    assert report['evaluation']['metrics']['net_pnl_yen']==sum(report['evaluation']['trade_net_pnl'].values())
    assert report['evaluation']['metrics']['total_cost_yen']>0
    assert report['excess_vs_cash_yen']==report['evaluation']['metrics']['net_pnl_yen']
    assert report['sample_adequacy']=='INSUFFICIENT_TRADES'
    assert report['decision_curve'][-1]['equity']-Decimal('100000')==report['evaluation']['metrics']['decision_net_pnl_yen']
    assert report['evaluation']['metrics']['expectancy_95pct'] is None
    assert report['evaluation']['unavailable_reasons']['expectancy_95pct']=='fewer_than_30_trades'
    assert not report['qualified_for_real_data'] and not report['statistical_edge_confirmed'] and not report['adopted']
    saved_report=save_synthetic_rights_continuation_report(root,**branch,steps=steps,
        expected_continuation_tail=b['record_hash'])
    assert json.loads((root/saved_report['path']).read_text())['report']['evaluation']['reconciliation']=='passed'
    with pytest.raises(FileExistsError):
        save_synthetic_rights_continuation_report(root,**branch,steps=steps,expected_continuation_tail=b['record_hash'])
    if strategy=='A':
        # A completed simulation with only an estimate cannot manufacture a
        # final distribution or a completed performance report.
        unknown_plan=dict(rights_plan,run_id='unknown_rights');unknown_raw=json.dumps(unknown_plan).encode()
        register_synthetic_forward_plan(root,unknown_raw,sha256=sha(unknown_raw))
        unknown_sha=sha((root/'data/synthetic-forward-registry/unknown_rights.json').read_bytes())
        unknown_parent=append_synthetic_observation(root,run_id='unknown_rights',plan_sha256=unknown_sha,
            expected_tail=None,observation=observation(current),snapshot_transition=trans,rights_replay=rights_inputs)
        unknown_data=terminal_snapshot.model_dump();unknown_data['amount_revisions']=unknown_data['amount_revisions'][:-1]
        unknown_data['cash_evidence']=()
        unknown_terminal=load(unknown_data,source_blobs=terminal_blobs)
        unknown_steps=[steps[0],dict(steps[1],current=unknown_terminal)]
        unknown_branch=dict(branch,run_id='unknown_rights',plan_sha256=unknown_sha,parent_tail=unknown_parent['record_hash'])
        first_unknown=append_synthetic_rights_continuation(root,**unknown_branch,steps=unknown_steps[:1],
                                                            expected_continuation_tail=None)
        final_unknown=append_synthetic_rights_continuation(root,**unknown_branch,steps=unknown_steps,
            expected_continuation_tail=first_unknown['record_hash'])
        unresolved=report_synthetic_rights_continuation(root,**unknown_branch,steps=unknown_steps,
            expected_continuation_tail=final_unknown['record_hash'])
        assert unresolved['status']=='SYNTHETIC_RIGHTS_REPORT_NOT_EVALUATED' and unresolved['metrics'] is None
        unknown_saved=save_synthetic_rights_continuation_report(root,**unknown_branch,steps=unknown_steps,
            expected_continuation_tail=final_unknown['record_hash'])
        assert json.loads((root/unknown_saved['path']).read_text())['report']['metrics'] is None

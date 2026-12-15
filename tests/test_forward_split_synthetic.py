import hashlib
import json
from dataclasses import replace
from decimal import Decimal
import pytest
from stock_ai.backtest.cash_v3 import BuyRequest,attach_synthetic_next_session
from stock_ai.backtest.entitlement_v3 import _snapshot_hash
from stock_ai.backtest.forward_open_synthetic import replay_synthetic_open
from stock_ai.backtest.positions_v3 import execute_buy,freeze_portfolio_buys,mark_close,new_portfolio,plan_exit
from test_forward_open_synthetic import prepared
from test_forward_plan_synthetic import setup
from test_swing_v3_schema import BLOB,load


def split_case(*,notice_ratio='10',declare_action=True):
    original,current,original_state,kwargs=prepared(action=declare_action)
    prior=original.sessions[-1];target=current.sessions[-1];available=original.sessions[-2]+'T06:00:00Z'
    basis=dict(source_id='n',available_at=available,basis_id='ETF-X-new',symbol='1475',effective_session=target)
    split=dict(source_id='n',available_at=available,event_id='split-X',symbol='1475',ratio_new_per_old='10',
        market_switch_date=target,legal_effective_date=target,split_record_date=target,
        from_basis_id='ETF-X-old',to_basis_id='ETF-X-new')
    notice=dict(schema='stock-ai-forward-split-notice-synthetic-1',synthetic=True,
                unit_basis=basis,split=dict(split,ratio_new_per_old=notice_ratio))
    raw=json.dumps(notice).encode()
    source=dict(source_id='n',origin='synthetic',locator='synthetic split notice',sha256=hashlib.sha256(raw).hexdigest(),
        retrieved_at=available,document_date=original.sessions[-2],available_at=available,availability_basis='synthetic')
    old=original.model_dump();new=current.model_dump()
    old['sources']=tuple(old['sources'])+(source,);new['sources']=tuple(new['sources'])+(source,)
    new['unit_bases']=tuple(new['unit_bases'])+(basis,);new['splits']=(split,)
    for bar in new['bars']:
        if bar['symbol']=='1475' and bar['session_date']==target:
            bar.update(unit_basis_id='ETF-X-new',open='10',high='11',low='9',close='10')
    blobs=dict(kwargs['previous_source_blobs'],n=raw)
    previous=load(old,source_blobs=blobs);current=load(new,source_blobs=blobs)
    state=new_portfolio(previous,as_of=original.sessions[-2]+'T07:00:00Z')
    state=freeze_portfolio_buys(previous,state,decision_at=original.sessions[-2]+'T07:00:00Z',target_session=prior,
        requests=(BuyRequest('owned','1475',2,1,Decimal('101'),Decimal('5'),Decimal('0')),))
    state=execute_buy(previous,state,order_id='owned',at=prior+'T00:00:00Z',stop=Decimal('90'))
    state=mark_close(previous,state,session=prior)
    calendar=original_state.cash.synthetic_calendar_json.encode()
    state=replace(state,cash=attach_synthetic_next_session(previous,state.cash,calendar_raw=calendar,
        calendar_sha256=hashlib.sha256(calendar).hexdigest()))
    params=dict(expected_previous_sha256=_snapshot_hash(previous),previous_source_blobs=blobs,
                current_source_blobs=blobs,gate_raw=kwargs['gate_raw'],gate_source_id='g')
    return previous,current,state,params


def test_preannounced_split_adjusts_owned_units_without_fabricating_trade():
    previous,current,state,kwargs=split_case()
    result=replay_synthetic_open(previous,current,state,**kwargs)['portfolio']
    assert result.positions[0].quantity==20 and result.positions[0].stop==Decimal('9')
    assert result.positions[0].total_cost_basis==state.positions[0].total_cost_basis
    assert not result.trades and result.cash.sale_credits==0 and state.positions[0].quantity==2
    assert not result.qualified_for_real_data


def test_changed_notice_or_undisclosed_action_blocks_split():
    for kwargs in ({'notice_ratio':'9'},{'declare_action':False}):
        previous,current,state,params=split_case(**kwargs)
        with pytest.raises(ValueError):replay_synthetic_open(previous,current,state,**params)
        assert state.positions[0].quantity==2 and state.cash.sale_credits==0


def test_split_day_exit_is_not_assumed_executable():
    previous,current,state,params=split_case()
    state=plan_exit(previous,state,sell_id='exit',position_id='owned',decision_at=previous.sessions[-1]+'T07:00:00Z',
        target_session=current.sessions[-1],impact_bps=Decimal('5'),fee=Decimal('0'),reason='prior_close_exit')
    with pytest.raises(ValueError,match='sell gate blocked'):
        replay_synthetic_open(previous,current,state,**params)
    assert state.cash.sale_credits==0 and not state.trades and state.positions[0].quantity==2


def test_announced_distribution_is_verified_but_replay_stops_before_cash_mutation(tmp_path,setup,monkeypatch):
    from stock_ai.backtest.forward_snapshot_synthetic import audit_synthetic_snapshot_step
    previous,current,state,params=split_case()
    prior=previous.sessions[-1];target=current.sessions[-1];at=previous.sessions[-2]+'T06:00:00Z'
    event=dict(source_id='d',available_at=at,event_id='div-X',symbol='1475',last_cum_session=prior,
        ex_session=target,distribution_record_date=target,quote_unit_basis_id='ETF-X-old',date_evidence='direct')
    revision=dict(source_id='d',available_at=at,revision_id='div-est',event_id='div-X',
        supersedes_revision_id=None,quoted_amount='1',quoted_units=1,quote_unit_basis_id='ETF-X-old',status='estimate')
    notice=dict(schema='stock-ai-forward-distribution-notice-synthetic-1',synthetic=True,
                entitlement=event,amount_revisions=[revision])
    raw=json.dumps(notice).encode()
    source=dict(source_id='d',origin='synthetic',locator='synthetic distribution notice',
        sha256=hashlib.sha256(raw).hexdigest(),retrieved_at=at,document_date=previous.sessions[-2],
        available_at=at,availability_basis='synthetic')
    old=previous.model_dump();new=current.model_dump()
    old['sources']=tuple(old['sources'])+(source,);new['sources']=tuple(new['sources'])+(source,)
    new['entitlements']=(event,);new['amount_revisions']=(revision,)
    blobs=dict(params['previous_source_blobs'],d=raw)
    previous=load(old,source_blobs=blobs);current=load(new,source_blobs=blobs)
    checked=audit_synthetic_snapshot_step(previous,current,previous_at=prior+'T07:00:00Z',
        current_at=target+'T07:00:00Z',previous_source_blobs=blobs,current_source_blobs=blobs)
    assert checked['status']=='SYNTHETIC_CONTINUITY_PASSED' and not checked['qualified_for_real_data']
    rebound=replace(state,cash=replace(state.cash,snapshot_sha256=_snapshot_hash(previous)))
    params.update(expected_previous_sha256=_snapshot_hash(previous),previous_source_blobs=blobs,current_source_blobs=blobs)
    from stock_ai.backtest.forward_portfolio_synthetic import (capture_first_synthetic_forward_rights,
        close_first_synthetic_forward_rights,advance_first_synthetic_forward_rights,replay_synthetic_forward_rights)
    step=capture_first_synthetic_forward_rights(previous,current,rebound,expected_previous_sha256=_snapshot_hash(previous),
        previous_source_blobs=blobs,current_source_blobs=blobs)
    assert step['rights'].rights[0].quantity==2 and step['rights'].rights[0].unit_basis_id=='ETF-X-old'
    assert step['portfolio'].positions[0].quantity==20 and step['portfolio'].cash.distribution_credits==0
    assert rebound.positions[0].quantity==2 and not step['qualified_for_real_data']
    close=close_first_synthetic_forward_rights(previous,current,rebound,expected_previous_sha256=_snapshot_hash(previous),
        previous_source_blobs=blobs,current_source_blobs=blobs)
    assert close['receivable']==Decimal('2') and close['rights'].decisions[-1].total==Decimal('2')
    assert close['portfolio'].cash.distribution_credits==0 and close['portfolio'].positions[0].quantity==20
    from test_swing_v3_schema import fixture
    next_session=next(day for day in fixture()['sessions'] if day>target)
    later=current.model_dump();later['sessions']=tuple(later['sessions'])+(next_session,)
    later['evaluation_end_session']=next_session
    for rule in later['execution_rules']:rule['end_session']=next_session
    for bar in fixture()['bars']:
        if bar['session_date']!=next_session:continue
        bar=dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']])
        if bar['symbol']=='1475':bar.update(unit_basis_id='ETF-X-new',open='10',high='11',low='9',close='10')
        later['bars']=tuple(later['bars'])+(bar,)
    later=load(later,source_blobs=blobs)
    second_at=target+'T06:00:00Z'
    second_event=dict(source_id='d2',available_at=second_at,event_id='div-Y',symbol='1475',last_cum_session=target,
        ex_session=next_session,distribution_record_date=next_session,quote_unit_basis_id='ETF-X-new',date_evidence='direct')
    second_revision=dict(source_id='d2',available_at=second_at,revision_id='div-Y-est',event_id='div-Y',
        supersedes_revision_id=None,quoted_amount='0.5',quoted_units=1,quote_unit_basis_id='ETF-X-new',status='estimate')
    notice2=dict(schema='stock-ai-forward-distribution-notice-synthetic-1',synthetic=True,
                 entitlement=second_event,amount_revisions=[second_revision])
    raw2=json.dumps(notice2).encode();source2=dict(source_id='d2',origin='synthetic',locator='synthetic second notice',
        sha256=hashlib.sha256(raw2).hexdigest(),retrieved_at=second_at,document_date=target,
        available_at=second_at,availability_basis='synthetic')
    changed_first=current.model_dump();changed_first['sources']=tuple(changed_first['sources'])+(source2,)
    changed_next=later.model_dump();changed_next['sources']=tuple(changed_next['sources'])+(source2,)
    changed_next['entitlements']=tuple(changed_next['entitlements'])+(second_event,)
    changed_next['amount_revisions']=tuple(changed_next['amount_revisions'])+(second_revision,)
    blobs2=dict(blobs,d2=raw2);changed_first=load(changed_first,source_blobs=blobs2)
    changed_next=load(changed_next,source_blobs=blobs2)
    repeated=replay_synthetic_forward_rights([previous,changed_first,changed_next],rebound,
        expected_before_sha256=_snapshot_hash(previous),source_blobs=[blobs,blobs2,blobs2])
    assert [frame['receivable'] for frame in repeated['history']]==[Decimal('2'),Decimal('12')]
    assert [(right.event_id,right.quantity) for right in repeated['rights'].rights]==[('div-X',2),('div-Y',20)]
    basis3=dict(source_id='n2',available_at=second_at,basis_id='ETF-X-newer',symbol='1475',effective_session=next_session)
    split3=dict(source_id='n2',available_at=second_at,event_id='split-Y',symbol='1475',ratio_new_per_old='2',
        market_switch_date=next_session,legal_effective_date=next_session,split_record_date=next_session,
        from_basis_id='ETF-X-new',to_basis_id='ETF-X-newer')
    notice3=dict(schema='stock-ai-forward-split-notice-synthetic-1',synthetic=True,unit_basis=basis3,split=split3)
    raw3=json.dumps(notice3).encode();source3=dict(source_id='n2',origin='synthetic',locator='synthetic second split',
        sha256=hashlib.sha256(raw3).hexdigest(),retrieved_at=second_at,document_date=target,
        available_at=second_at,availability_basis='synthetic')
    split_prior=changed_first.model_dump();split_prior['sources']=tuple(split_prior['sources'])+(source3,)
    split_next=changed_next.model_dump();split_next['sources']=tuple(split_next['sources'])+(source3,)
    split_next['unit_bases']=tuple(split_next['unit_bases'])+(basis3,);split_next['splits']=tuple(split_next['splits'])+(split3,)
    for bar in split_next['bars']:
        if bar['symbol']=='1475' and bar['session_date']==next_session:
            bar.update(unit_basis_id='ETF-X-newer',open='5',high='5.5',low='4.5',close='5')
    blobs3=dict(blobs2,n2=raw3);split_prior=load(split_prior,source_blobs=blobs3);split_next=load(split_next,source_blobs=blobs3)
    split_replay=replay_synthetic_forward_rights([previous,split_prior,split_next],rebound,
        expected_before_sha256=_snapshot_hash(previous),source_blobs=[blobs,blobs3,blobs3])
    assert split_replay['rights'].rights[-1].quantity==20 and split_replay['portfolio'].positions[0].quantity==40
    assert split_replay['history'][-1]['receivable']==Decimal('12')
    missing_next=changed_next.model_dump();missing_next['entitlements']=missing_next['entitlements'][:1]
    missing_next['amount_revisions']=missing_next['amount_revisions'][:1]
    missing_next=load(missing_next,source_blobs=blobs2)
    with pytest.raises(ValueError,match='distribution notice missing'):
        replay_synthetic_forward_rights([previous,changed_first,missing_next],rebound,
            expected_before_sha256=_snapshot_hash(previous),source_blobs=[blobs,blobs2,blobs2])
    advanced=advance_first_synthetic_forward_rights(previous,current,later,rebound,
        expected_before_sha256=_snapshot_hash(previous),before_source_blobs=blobs,
        previous_source_blobs=blobs,current_source_blobs=blobs)
    assert advanced['receivable']==Decimal('2') and len(advanced['rights'].decisions)==2
    assert advanced['portfolio'].cash.distribution_credits==0
    paid=later.model_dump();payment_at=next_session+'T00:00:00Z';payment_raw=b'synthetic account receipt fixture'
    paid['sources']=tuple(paid['sources'])+(dict(source_id='p',origin='synthetic',locator='synthetic receipt',
        sha256=hashlib.sha256(payment_raw).hexdigest(),retrieved_at=payment_at,document_date=next_session,
        available_at=payment_at,availability_basis='synthetic'),)
    paid['amount_revisions']=tuple(paid['amount_revisions'])+(dict(source_id='p',available_at=payment_at,
        revision_id='div-final',event_id='div-X',supersedes_revision_id='div-est',quoted_amount='1',
        quoted_units=1,quote_unit_basis_id='ETF-X-old',status='final'),)
    paid['cash_evidence']=(dict(source_id='p',available_at=payment_at,event_id='div-X',
        scheduled_payment_date=next_session,cash_available_at=payment_at,status='observed',amount='2'),)
    paid_blobs=dict(blobs,p=payment_raw);paid=load(paid,source_blobs=paid_blobs)
    settled=advance_first_synthetic_forward_rights(previous,current,paid,rebound,
        expected_before_sha256=_snapshot_hash(previous),before_source_blobs=blobs,
        previous_source_blobs=blobs,current_source_blobs=paid_blobs)
    assert settled['receivable']==0 and settled['portfolio'].cash.distribution_credits==Decimal('2')
    assert len(settled['portfolio'].cash.payments)==1
    assert settled['rights'].decisions[0].total==Decimal('2') and settled['rights'].decisions[1].total==Decimal('2')
    after_session=next(day for day in fixture()['sessions'] if day>next_session)
    after=paid.model_dump();after['sessions']=tuple(after['sessions'])+(after_session,)
    after['evaluation_end_session']=after_session
    for rule in after['execution_rules']:rule['end_session']=after_session
    for bar in fixture()['bars']:
        if bar['session_date']!=after_session:continue
        bar=dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']])
        if bar['symbol']=='1475':bar.update(unit_basis_id='ETF-X-new',open='10',high='11',low='9',close='10')
        after['bars']=tuple(after['bars'])+(bar,)
    after=load(after,source_blobs=paid_blobs)
    snapshots=[previous,current,paid,after];sources=[blobs,blobs,paid_blobs,paid_blobs]
    replay=replay_synthetic_forward_rights(snapshots,rebound,expected_before_sha256=_snapshot_hash(previous),source_blobs=sources)
    assert replay==replay_synthetic_forward_rights(snapshots,rebound,expected_before_sha256=_snapshot_hash(previous),source_blobs=sources)
    assert [r['receivable'] for r in replay['history']]==[Decimal('2'),Decimal('0'),Decimal('0')]
    assert [r['distribution_credits'] for r in replay['history']]==[Decimal('0'),Decimal('2'),Decimal('2')]
    assert len(replay['portfolio'].cash.payments)==1 and len(replay['rights'].decisions)==3
    # A published payment schedule is not a receipt: under the pinned synthetic
    # policy it becomes cash only in the following session, once final is known.
    from pathlib import Path
    policy=Path('config/synthetic-distribution-policy-v1.json').read_bytes()
    policy_sha=hashlib.sha256(policy).hexdigest()
    scheduled_data=paid.model_dump()
    scheduled_data['cash_evidence'][0].update(status='schedule_only',cash_available_at=None,amount='0')
    scheduled=load(scheduled_data,source_blobs=paid_blobs)
    scheduled_after_data=after.model_dump()
    scheduled_after_data['cash_evidence']=scheduled_data['cash_evidence']
    scheduled_after=load(scheduled_after_data,source_blobs=paid_blobs)
    preview_args=dict(expected_before_sha256=_snapshot_hash(previous),source_blobs=sources,
                      distribution_policy_raw=policy,distribution_policy_sha256=policy_sha)
    preview=replay_synthetic_forward_rights([previous,current,scheduled,scheduled_after],rebound,**preview_args)
    pending_preview=replay_synthetic_forward_rights([previous,current],rebound,
        **dict(preview_args,source_blobs=sources[:2]))
    assert pending_preview['history'][0]['restated_equity'] is None
    assert pending_preview['history'][0]['restatement_reason']=='final_amount_unknown'
    assert [row['distribution_credits'] for row in preview['history']]==[Decimal('0'),Decimal('0'),Decimal('2')]
    assert preview['history'][-1]['cash_balance']-preview['history'][-2]['cash_balance']==Decimal('2')
    assert preview['history'][-1]['receivable']==0 and len(preview['portfolio'].cash.payments)==1
    assert all(row['decision_equity']==row['restated_equity'] for row in preview['history'])
    assert preview['history'][-1]['decision_equity']==preview['history'][-2]['decision_equity']
    # A final revision is visible in the last snapshot only; restatement may
    # revise the prior entitlement but not its decision-time valuation.
    revised_scheduled=scheduled.model_dump()
    revised_scheduled['amount_revisions'][-1]['quoted_amount']='2'
    revised_scheduled=load(revised_scheduled,source_blobs=paid_blobs)
    revised_after=scheduled_after.model_dump()
    revised_after['amount_revisions'][-1]['quoted_amount']='2'
    revised_after=load(revised_after,source_blobs=paid_blobs)
    revised_preview=replay_synthetic_forward_rights([previous,current,revised_scheduled,revised_after],rebound,**preview_args)
    assert revised_preview['history'][0]['decision_equity']==preview['history'][0]['decision_equity']
    assert revised_preview['history'][0]['restated_equity']==preview['history'][0]['decision_equity']+Decimal('2')
    assert revised_preview['history'][-1]['decision_equity']==revised_preview['history'][-1]['restated_equity']
    assert not preview['registration_verified'] and not preview['qualified_for_real_data']
    with pytest.raises(ValueError,match='SHA mismatch'):
        replay_synthetic_forward_rights([previous,current,scheduled,scheduled_after],rebound,
            **dict(preview_args,distribution_policy_sha256='0'*64))
    unresolved_data=scheduled.model_dump();unresolved_data['amount_revisions']=unresolved_data['amount_revisions'][:-1]
    unresolved=load(unresolved_data,source_blobs=paid_blobs)
    unresolved_after_data=scheduled_after.model_dump()
    unresolved_after_data['amount_revisions']=unresolved_data['amount_revisions']
    unresolved_after=load(unresolved_after_data,source_blobs=paid_blobs)
    with pytest.raises(ValueError,match='final entitlement unknown'):
        replay_synthetic_forward_rights([previous,current,unresolved,unresolved_after],rebound,**preview_args)
    from datetime import datetime,timezone,timedelta,date
    from test_forward_plan_synthetic import run
    from test_forward_snapshot_journal import transition,observation
    from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
    from stock_ai.backtest.forward_rights_checkpoint_synthetic import (save_journal_bound_rights_checkpoint,
                                                                         load_journal_bound_rights_checkpoint)
    plan=setup[1];plan['sessions']=[target,next_session,after_session]
    plan['reconciliation_deadline']=(date.fromisoformat(after_session)+timedelta(days=1)).isoformat()
    monkeypatch.setattr('stock_ai.backtest.forward_plan_synthetic._now',lambda:datetime(2025,1,1,tzinfo=timezone.utc))
    run(setup);plan_sha=hashlib.sha256((tmp_path/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    tail=None
    for i in range(1,len(snapshots)):
        trans=transition(snapshots[i-1],snapshots[i]);trans['previous_source_blobs']=sources[i-1];trans['current_source_blobs']=sources[i]
        record=append_synthetic_observation(tmp_path,run_id='sample',plan_sha256=plan_sha,expected_tail=tail,
            observation=observation(snapshots[i]),snapshot_transition=trans)
        assert record['status']=='OBSERVED_SYNTHETIC'
        tail=record['record_hash']
    bound_args=dict(run_id='sample',plan_sha256=plan_sha,expected_tail=tail,snapshots=snapshots,
                    initial_state=rebound,expected_before_sha256=_snapshot_hash(previous),source_blobs=sources)
    bound=save_journal_bound_rights_checkpoint(tmp_path,**bound_args)
    checked=load_journal_bound_rights_checkpoint(tmp_path,checkpoint_sha256=bound['sha256'],**bound_args)
    assert checked['result']['history'][-1]['distribution_credits']=='2'
    assert not checked['journal_binding']['journal_proves_state_transition']
    assert not checked['journal_binding']['initial_state_independently_verified']
    with pytest.raises(ValueError,match='tail'):
        load_journal_bound_rights_checkpoint(tmp_path,checkpoint_sha256=bound['sha256'],**dict(bound_args,expected_tail='0'*64))
    with pytest.raises(ValueError,match='journal does not match'):
        load_journal_bound_rights_checkpoint(tmp_path,checkpoint_sha256=bound['sha256'],
            **dict(bound_args,snapshots=snapshots[:-1],source_blobs=sources[:-1]))
    with pytest.raises(FileExistsError):save_journal_bound_rights_checkpoint(tmp_path,**bound_args)
    plan['run_id']='rights';run(setup)
    rights_sha=hashlib.sha256((tmp_path/'data/synthetic-forward-registry/rights.json').read_bytes()).hexdigest()
    rights_tail=None
    for i in range(1,len(snapshots)):
        trans=transition(snapshots[i-1],snapshots[i]);trans['previous_source_blobs']=sources[i-1];trans['current_source_blobs']=sources[i]
        rights_input=dict(snapshots=snapshots[:i+1],source_blobs=sources[:i+1],initial_state=rebound,
                          expected_before_sha256=_snapshot_hash(previous))
        record=append_synthetic_observation(tmp_path,run_id='rights',plan_sha256=rights_sha,expected_tail=rights_tail,
            observation=observation(snapshots[i]),snapshot_transition=trans,rights_replay=rights_input)
        assert record['status']=='OBSERVED_SYNTHETIC' and record['rights_mode'] is True
        assert record['rights_state']['history'][-1]['distribution_credits']==('0' if i==1 else '2')
        rights_tail=record['record_hash']
    assert len(record['rights_state']['portfolio']['cash']['payments'])==1
    assert not record['qualified_for_real_data'] and record['pnl_runs']==0
    from stock_ai.backtest.forward_rights_checkpoint_synthetic import recover_synthetic_rights_journal
    recovery_args=dict(run_id='rights',plan_sha256=rights_sha,expected_tail=rights_tail,snapshots=snapshots,
                       initial_state=rebound,expected_before_sha256=_snapshot_hash(previous),source_blobs=sources)
    recovered=recover_synthetic_rights_journal(tmp_path,**recovery_args)
    assert recovered['result']==record['rights_state'] and not recovered['qualified_for_real_data']
    with pytest.raises(ValueError,match='tail'):
        recover_synthetic_rights_journal(tmp_path,**dict(recovery_args,expected_tail='0'*64))
    # Register the assumption before observations, replay each step and recover
    # from the journal without trusting a supplied intermediate cash state.
    (tmp_path/'config/synthetic-distribution-policy-v1.json').write_bytes(policy)
    plan['run_id']='scheduled_rights';plan['distribution_policy_sha256']=policy_sha;run(setup)
    scheduled_sha=hashlib.sha256((tmp_path/'data/synthetic-forward-registry/scheduled_rights.json').read_bytes()).hexdigest()
    scheduled_snapshots=[previous,current,scheduled,scheduled_after];scheduled_tail=None
    for i in range(1,len(scheduled_snapshots)):
        trans=transition(scheduled_snapshots[i-1],scheduled_snapshots[i])
        trans['previous_source_blobs']=sources[i-1];trans['current_source_blobs']=sources[i]
        inputs=dict(snapshots=scheduled_snapshots[:i+1],source_blobs=sources[:i+1],initial_state=rebound,
                    expected_before_sha256=_snapshot_hash(previous),distribution_policy_raw=policy)
        row=append_synthetic_observation(tmp_path,run_id='scheduled_rights',plan_sha256=scheduled_sha,
            expected_tail=scheduled_tail,observation=observation(scheduled_snapshots[i]),
            snapshot_transition=trans,rights_replay=inputs)
        assert row['status']=='OBSERVED_SYNTHETIC'
        scheduled_tail=row['record_hash']
    scheduled_recovery=dict(run_id='scheduled_rights',plan_sha256=scheduled_sha,expected_tail=scheduled_tail,
        snapshots=scheduled_snapshots,initial_state=rebound,expected_before_sha256=_snapshot_hash(previous),
        source_blobs=sources,distribution_policy_raw=policy)
    recovered=recover_synthetic_rights_journal(tmp_path,**scheduled_recovery)
    assert recovered['result']==row['rights_state']
    assert recovered['result']['history'][-1]['distribution_credits']=='2'
    assert recovered['result']['history'][0]['restated_equity'] is not None
    saved=save_journal_bound_rights_checkpoint(tmp_path,**scheduled_recovery)
    loaded=load_journal_bound_rights_checkpoint(tmp_path,checkpoint_sha256=saved['sha256'],**scheduled_recovery)
    assert loaded['result']==row['rights_state']
    assert not loaded['journal_binding']['journal_proves_state_transition']
    with pytest.raises(ValueError,match='SHA mismatch'):
        recover_synthetic_rights_journal(tmp_path,**dict(scheduled_recovery,distribution_policy_raw=policy+b' '))
    with pytest.raises(ValueError,match='registered distribution policy'):
        recover_synthetic_rights_journal(tmp_path,**dict(scheduled_recovery,distribution_policy_raw=None))
    with pytest.raises(ValueError,match='registered distribution policy'):
        load_journal_bound_rights_checkpoint(tmp_path,checkpoint_sha256=saved['sha256'],
                                             **dict(scheduled_recovery,distribution_policy_raw=None))
    plan.pop('distribution_policy_sha256')
    plan['run_id']='rights_bad';run(setup)
    bad_sha=hashlib.sha256((tmp_path/'data/synthetic-forward-registry/rights_bad.json').read_bytes()).hexdigest()
    trans=transition(previous,current);trans['previous_source_blobs']=blobs;trans['current_source_blobs']=blobs
    rights_input=dict(snapshots=snapshots[:2],source_blobs=sources[:2],initial_state=rebound,
                      expected_before_sha256=_snapshot_hash(previous))
    start=append_synthetic_observation(tmp_path,run_id='rights_bad',plan_sha256=bad_sha,expected_tail=None,
        observation=observation(current),snapshot_transition=trans,rights_replay=rights_input)
    changed_state=replace(rebound,cash=replace(rebound.cash,initial_cash=Decimal('100001')))
    trans=transition(current,paid);trans['previous_source_blobs']=blobs;trans['current_source_blobs']=paid_blobs
    rights_input=dict(snapshots=snapshots[:3],source_blobs=sources[:3],initial_state=changed_state,
                      expected_before_sha256=_snapshot_hash(previous))
    stopped=append_synthetic_observation(tmp_path,run_id='rights_bad',plan_sha256=bad_sha,expected_tail=start['record_hash'],
        observation=observation(paid),snapshot_transition=trans,rights_replay=rights_input)
    assert stopped['status']=='STOPPED' and stopped['reason_code']=='synthetic_corporate_event_blocked'
    assert 'rights_state' not in stopped and stopped['pnl_runs']==0
    plan['run_id']='rights_events';plan['sessions']=[target,next_session];run(setup)
    events_sha=hashlib.sha256((tmp_path/'data/synthetic-forward-registry/rights_events.json').read_bytes()).hexdigest()
    event_snapshots=[previous,split_prior,split_next];event_blobs=[blobs,blobs3,blobs3];events_tail=None
    for i in (1,2):
        trans=transition(event_snapshots[i-1],event_snapshots[i])
        trans['previous_source_blobs']=event_blobs[i-1];trans['current_source_blobs']=event_blobs[i]
        rights_input=dict(snapshots=event_snapshots[:i+1],source_blobs=event_blobs[:i+1],initial_state=rebound,
                          expected_before_sha256=_snapshot_hash(previous))
        row=append_synthetic_observation(tmp_path,run_id='rights_events',plan_sha256=events_sha,expected_tail=events_tail,
            observation=observation(event_snapshots[i]),snapshot_transition=trans,rights_replay=rights_input)
        assert row['status']=='OBSERVED_SYNTHETIC'
        events_tail=row['record_hash']
    assert row['rights_state']['history'][-1]['receivable']=='12'
    assert row['rights_state']['portfolio']['positions'][0]['quantity']==40
    from stock_ai.backtest.forward_rights_checkpoint_synthetic import (save_synthetic_rights_checkpoint,
                                                                        load_synthetic_rights_checkpoint)
    args=dict(run_id='fixture',snapshots=snapshots,initial_state=rebound,
              expected_before_sha256=_snapshot_hash(previous),source_blobs=sources)
    saved=save_synthetic_rights_checkpoint(tmp_path,**args)
    restored=load_synthetic_rights_checkpoint(tmp_path,session=after_session,checkpoint_sha256=saved['sha256'],**args)
    assert restored['result']['history'][-1]['distribution_credits']=='2'
    assert not restored['qualified_for_real_data'] and restored['pnl_runs']==0
    with pytest.raises(FileExistsError):save_synthetic_rights_checkpoint(tmp_path,**args)
    path=tmp_path/saved['path'];record=json.loads(path.read_text());record['result']['history'][-1]['receivable']='999'
    path.write_text(json.dumps(record));altered_sha=hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError,match='replayed inputs'):
        load_synthetic_rights_checkpoint(tmp_path,session=after_session,checkpoint_sha256=altered_sha,**args)
    with pytest.raises(ValueError,match='SHA'):
        load_synthetic_rights_checkpoint(tmp_path,session=after_session,checkpoint_sha256=saved['sha256'],**args)
    revised=paid.model_dump();revised['amount_revisions'][-1]['quoted_amount']='2';revised['cash_evidence'][0]['amount']='4'
    revised=load(revised,source_blobs=paid_blobs)
    changed=advance_first_synthetic_forward_rights(previous,current,revised,rebound,
        expected_before_sha256=_snapshot_hash(previous),before_source_blobs=blobs,
        previous_source_blobs=blobs,current_source_blobs=paid_blobs)
    assert [f.total for f in changed['rights'].decisions]==[Decimal('2'),Decimal('4')]
    assert changed['portfolio'].cash.distribution_credits==Decimal('4')
    with pytest.raises(ValueError,match='SHA'):
        replay_synthetic_forward_rights(snapshots,rebound,expected_before_sha256=_snapshot_hash(previous),
                                       source_blobs=[blobs,blobs,paid_blobs,dict(paid_blobs,p=b'changed')])
    bad_payment=paid.model_dump();bad_payment['cash_evidence'][0]['amount']='1'
    bad_payment=load(bad_payment,source_blobs=paid_blobs)
    with pytest.raises(ValueError,match='account receipt differs'):
        advance_first_synthetic_forward_rights(previous,current,bad_payment,rebound,
            expected_before_sha256=_snapshot_hash(previous),before_source_blobs=blobs,
            previous_source_blobs=blobs,current_source_blobs=paid_blobs)
    assert rebound.cash.distribution_credits==0
    without_amount=current.model_dump();without_amount['amount_revisions']=()
    # Recreate a notice without a quoted amount so the missing value is not invented.
    unsigned_notice=dict(notice,amount_revisions=[]);unsigned_raw=json.dumps(unsigned_notice).encode()
    original_source=next(s for s in without_amount['sources'] if s['source_id']=='d')
    original_source['sha256']=hashlib.sha256(unsigned_raw).hexdigest()
    no_amount_prior=previous.model_dump()
    next(s for s in no_amount_prior['sources'] if s['source_id']=='d')['sha256']=original_source['sha256']
    no_amount_blobs=dict(blobs,d=unsigned_raw)
    no_amount_previous=load(no_amount_prior,source_blobs=no_amount_blobs)
    no_amount_current=load(without_amount,source_blobs=no_amount_blobs)
    no_amount_state=replace(rebound,cash=replace(rebound.cash,snapshot_sha256=_snapshot_hash(no_amount_previous)))
    with pytest.raises(ValueError,match='amount unresolved'):
        close_first_synthetic_forward_rights(no_amount_previous,no_amount_current,no_amount_state,
            expected_previous_sha256=_snapshot_hash(no_amount_previous),
            previous_source_blobs=no_amount_blobs,current_source_blobs=no_amount_blobs)
    altered=replace(rebound,cash=replace(rebound.cash,distribution_credits=Decimal('1')))
    with pytest.raises(ValueError,match='prior rights'):
        capture_first_synthetic_forward_rights(previous,current,altered,expected_previous_sha256=_snapshot_hash(previous),
            previous_source_blobs=blobs,current_source_blobs=blobs)
    with pytest.raises(ValueError,match='unhandled corporate event'):
        replay_synthetic_open(previous,current,rebound,**params)
    assert not rebound.trades and rebound.cash.distribution_credits==0
    new['entitlements']=();new['amount_revisions']=()
    missing=load(new,source_blobs=blobs)
    with pytest.raises(ValueError,match='distribution notice missing'):
        audit_synthetic_snapshot_step(previous,missing,previous_at=prior+'T07:00:00Z',
            current_at=target+'T07:00:00Z',previous_source_blobs=blobs,current_source_blobs=blobs)

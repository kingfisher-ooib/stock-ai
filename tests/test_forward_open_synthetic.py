import hashlib
import json
from dataclasses import replace
from decimal import Decimal
import pytest
from stock_ai.backtest.cash_v3 import BuyRequest,attach_synthetic_next_session
from stock_ai.backtest.entitlement_v3 import _snapshot_hash
from stock_ai.backtest.forward_open_synthetic import replay_synthetic_open
from stock_ai.backtest.positions_v3 import execute_buy,freeze_portfolio_buys,mark_close,new_portfolio,plan_exit
from test_forward_snapshot_synthetic import snapshots
from test_swing_v3_schema import BLOB,fixture,load
from test_forward_plan_synthetic import setup


def prepared(*,action=False,missing_band=False,stop=Decimal('99'),lower='1',upper='1000',large_loss=False,shifted=False,unfilled=None):
    old,new=snapshots();rename={'ETF-X':'1475','ETF-Y':'1306'}
    if shifted:
        data=fixture();data['sources'][0]['retrieved_at']='2025-01-01T00:00:00Z'
        def truncate(end):
            from copy import deepcopy
            result=deepcopy(data);result['sessions']=result['sessions'][:end+1]
            result['bars']=[b for b in result['bars'] if b['session_date'] in result['sessions']]
            result['evaluation_end_session']=result['sessions'][-1]
            for rule in result['execution_rules']:rule['end_session']=result['sessions'][-1]
            return result
        old,new=truncate(61),truncate(62)
    for data in (old,new):
        data['symbols']=[rename[s] for s in data['symbols']]
        for name in ('bars','unit_bases','lots','execution_rules'):
            for row in data[name]:row['symbol']=rename[row['symbol']]
        if large_loss:
            bar=next(b for b in data['bars'] if b['symbol']=='1475' and b['session_date']==old['sessions'][-1])
            bar.update(low='79',close='80')
    prior=old['sessions'][-1];target=new['sessions'][-1];available=old['sessions'][-2]+'T06:00:00Z'
    rules=[dict(symbol=s,start=target,end=target,lot=1,tick_table='etf_one_unit',source_id='g',available_at=available)
           for s in old['symbols']]
    gate=dict(schema='stock-ai-forward-open-gate-synthetic-1',synthetic=True,target_session=target,
        available_at=available,rules=rules,
        bands=[dict(symbol=s,lower=lower,upper=upper) for s in old['symbols'] if not (missing_band and s=='1306')],
        actions=[dict(symbol=s,known_action=action) for s in old['symbols']])
    if unfilled is not None:
        gate.update(schema='stock-ai-forward-open-gate-synthetic-2',unfilled_sells=unfilled)
    raw=json.dumps(gate).encode();blob_sha=hashlib.sha256(raw).hexdigest()
    source=dict(source_id='g',origin='synthetic',locator='gate fixture',sha256=blob_sha,
        retrieved_at=available,document_date=prior,available_at=available,availability_basis='synthetic')
    for data in (old,new):data['sources'].append(source)
    previous=load(old,source_blobs={'s':BLOB,'g':raw});current=load(new,source_blobs={'s':BLOB,'g':raw})
    state=new_portfolio(previous,as_of=old['sessions'][-2]+'T07:00:00Z')
    state=freeze_portfolio_buys(previous,state,decision_at=old['sessions'][-2]+'T07:00:00Z',target_session=prior,
        requests=(BuyRequest('owned','1475',100 if large_loss else 2,1,Decimal('101'),Decimal('5'),Decimal('0')),))
    state=execute_buy(previous,state,order_id='owned',at=prior+'T00:00:00Z',stop=Decimal('90'))
    state=mark_close(previous,state,session=prior)
    calendar=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
        next_session=target,following_session=fixture()['sessions'][63 if shifted else 62],available_at=available)
    cal_raw=json.dumps(calendar).encode()
    state=replace(state,cash=attach_synthetic_next_session(previous,state.cash,calendar_raw=cal_raw,
        calendar_sha256=hashlib.sha256(cal_raw).hexdigest()))
    state=plan_exit(previous,state,sell_id='sell',position_id='owned',decision_at=prior+'T07:00:00Z',
        target_session=target,impact_bps=Decimal('5'),fee=Decimal('0'),reason='prior_close_exit')
    request=BuyRequest('buy','1306',2,1,Decimal('102'),Decimal('5'),Decimal('0'),stop=stop)
    state=freeze_portfolio_buys(previous,state,decision_at=prior+'T07:00:00Z',target_session=target,requests=(request,))
    kwargs=dict(expected_previous_sha256=_snapshot_hash(previous),previous_source_blobs={'s':BLOB,'g':raw},
        current_source_blobs={'s':BLOB,'g':raw},gate_raw=raw,gate_source_id='g')
    return previous,current,state,kwargs


def test_synthetic_open_enforces_gates_and_preserves_frozen_cash():
    previous,current,state,kwargs=prepared();out=replay_synthetic_open(previous,current,state,**kwargs)
    result=out['portfolio']
    assert out['status']=='SYNTHETIC_OPEN_REPLAYED' and not out['qualified_for_real_data']
    assert out['actual_allocation']=='unconfirmed' and out['orders_sent']==out['real_pnl_runs']==0
    assert [p.symbol for p in result.positions]==['1306'] and result.trades[0].symbol=='1475'
    assert result.cash.sale_credits==Decimal('199.9') and result.cash.purchase_debits==Decimal('400.2')
    assert state.cash.sale_credits==0 and state.cash.reservations[-1].status=='pending'


def test_declared_synthetic_unfilled_sell_keeps_position_and_does_not_credit_sale():
    previous,current,state,kwargs=prepared(unfilled=[dict(sell_id='sell',outcome='not_filled')])
    result=replay_synthetic_open(previous,current,state,**kwargs)['portfolio']
    assert {p.symbol for p in result.positions}=={'1475','1306'}
    assert result.cash.sale_credits==0 and not result.trades
    assert result.unfilled_exits[0].instruction.sell_id=='sell'
    assert not result.exits and state.exits[0].sell_id=='sell'
    assert result.cash.purchase_debits==Decimal('400.2')
    target=current.sessions[-1]
    result=mark_close(current,result,session=target)
    from stock_ai.backtest.cash_v3 import _sessions
    following=_sessions(current,result.cash)[-1]
    result=plan_exit(current,result,sell_id='sell-next',position_id='owned',
        decision_at=target+'T07:00:00Z',target_session=following,
        impact_bps=Decimal('5'),fee=Decimal('0'),reason='retry_after_no_fill')
    assert result.exits[0].target_session==following and result.cash.sale_credits==0


def test_synthetic_unfilled_sell_must_name_a_frozen_exit():
    previous,current,state,kwargs=prepared(unfilled=[dict(sell_id='unknown',outcome='not_filled')])
    with pytest.raises(ValueError,match='no pending sale'):
        replay_synthetic_open(previous,current,state,**kwargs)
    assert state.cash.sale_credits==0 and not state.trades


@pytest.mark.parametrize('declarations', [
    [dict(sell_id='sell',outcome='filled')],
    [dict(sell_id='sell',outcome='not_filled'),dict(sell_id='sell',outcome='not_filled')],
])
def test_synthetic_unfilled_declarations_reject_invalid_or_duplicate_outcomes(declarations):
    previous,current,state,kwargs=prepared(unfilled=declarations)
    with pytest.raises(ValueError,match='invalid synthetic no-fill'):
        replay_synthetic_open(previous,current,state,**kwargs)
    assert state.cash.sale_credits==0 and not state.trades


def first_distribution_with_other_buy(*,declare=True):
    previous,current,state,params=prepared()
    prior=previous.sessions[-1];target=current.sessions[-1];at=previous.sessions[-2]+'T06:00:00Z'
    gate=json.loads(params['gate_raw'])
    next(row for row in gate['actions'] if row['symbol']=='1475')['known_action']=declare
    gate_raw=json.dumps(gate).encode()
    event=dict(source_id='d',available_at=at,event_id='div-X',symbol='1475',last_cum_session=prior,
        ex_session=target,distribution_record_date=target,quote_unit_basis_id='ETF-X-old',date_evidence='direct')
    revision=dict(source_id='d',available_at=at,revision_id='div-est',event_id='div-X',
        supersedes_revision_id=None,quoted_amount='1',quoted_units=1,quote_unit_basis_id='ETF-X-old',status='estimate')
    raw=json.dumps(dict(schema='stock-ai-forward-distribution-notice-synthetic-1',synthetic=True,
                        entitlement=event,amount_revisions=[revision])).encode()
    source=dict(source_id='d',origin='synthetic',locator='synthetic notice',sha256=hashlib.sha256(raw).hexdigest(),
        retrieved_at=at,document_date=previous.sessions[-2],available_at=at,availability_basis='synthetic')
    old=previous.model_dump();new=current.model_dump()
    for data in (old,new):
        next(s for s in data['sources'] if s['source_id']=='g')['sha256']=hashlib.sha256(gate_raw).hexdigest()
        data['sources']=tuple(data['sources'])+(source,)
    new['entitlements']=(event,);new['amount_revisions']=(revision,)
    blobs={'s':BLOB,'g':gate_raw,'d':raw}
    previous=load(old,source_blobs=blobs);current=load(new,source_blobs=blobs)
    state=replace(state,exits=(),cash=replace(state.cash,snapshot_sha256=_snapshot_hash(previous)))
    params=dict(expected_previous_sha256=_snapshot_hash(previous),previous_source_blobs=blobs,
                current_source_blobs=blobs,gate_raw=gate_raw,gate_source_id='g',first_rights_preview=True)
    return previous,current,state,params


def test_first_distribution_captured_before_unrelated_frozen_buy():
    previous,current,state,params=first_distribution_with_other_buy()
    result=replay_synthetic_open(previous,current,state,**params)
    assert [(r.symbol,r.quantity) for r in result['rights'].rights]==[('1475',2)]
    assert {p.symbol for p in result['portfolio'].positions}=={'1475','1306'}
    assert len(result['rights'].captured_events)==1 and result['portfolio'].cash.distribution_credits==0
    assert not result['registration_verified'] and not result['continuation_supported']
    assert not result['qualified_for_real_data'] and result['orders_sent']==0


def test_first_distribution_requires_declaration_and_preserves_input():
    previous,current,state,params=first_distribution_with_other_buy(declare=False)
    with pytest.raises(ValueError,match='distribution action not declared'):
        replay_synthetic_open(previous,current,state,**params)
    assert state.cash.reservations[-1].status=='pending' and len(state.positions)==1


def test_first_distribution_does_not_assume_same_symbol_sale():
    previous,current,state,params=first_distribution_with_other_buy()
    state=plan_exit(previous,state,sell_id='sale',position_id='owned',decision_at=previous.sessions[-1]+'T07:00:00Z',
        target_session=current.sessions[-1],impact_bps=Decimal('5'),fee=Decimal('0'),reason='prior_close_exit')
    with pytest.raises(ValueError,match='sell gate blocked'):
        replay_synthetic_open(previous,current,state,**params)
    assert state.cash.sale_credits==0 and not state.trades and state.positions[0].quantity==2


def test_first_rights_and_buy_continue_until_scheduled_synthetic_payment():
    from pathlib import Path
    from stock_ai.backtest.forward_portfolio_synthetic import replay_first_rights_and_orders_preview
    previous,current,state,params=first_distribution_with_other_buy()
    blobs=params['current_source_blobs'];first=current.sessions[-1]
    next_day=next(d for d in fixture()['sessions'] if d>first)
    after_day=next(d for d in fixture()['sessions'] if d>next_day)
    at=next_day+'T00:00:00Z';payment_raw=b'synthetic payment schedule and final amount'
    source=dict(source_id='p',origin='synthetic',locator='synthetic payment notice',
        sha256=hashlib.sha256(payment_raw).hexdigest(),retrieved_at=at,document_date=next_day,
        available_at=at,availability_basis='synthetic')
    def extend(snapshot,day,blobs):
        data=snapshot.model_dump();data['sessions']=tuple(data['sessions'])+(day,)
        data['evaluation_end_session']=day
        for rule in data['execution_rules']:rule['end_session']=day
        for bar in fixture()['bars']:
            if bar['session_date']==day:
                data['bars']=tuple(data['bars'])+(dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']]),)
        return data
    following=extend(current,next_day,blobs)
    following['sources']=tuple(following['sources'])+(source,)
    following['amount_revisions']=tuple(following['amount_revisions'])+(dict(source_id='p',available_at=at,
        revision_id='div-final',event_id='div-X',supersedes_revision_id='div-est',quoted_amount='1',
        quoted_units=1,quote_unit_basis_id='ETF-X-old',status='final'),)
    following['cash_evidence']=(dict(source_id='p',available_at=at,event_id='div-X',
        scheduled_payment_date=next_day,cash_available_at=None,status='schedule_only',amount='0'),)
    extended_blobs=dict(blobs,p=payment_raw);following=load(following,source_blobs=extended_blobs)
    after=load(extend(following,after_day,extended_blobs),source_blobs=extended_blobs)
    policy=Path('config/synthetic-distribution-policy-v1.json').read_bytes()
    options=dict(expected_before_sha256=_snapshot_hash(previous),source_blobs=[blobs,blobs,extended_blobs,extended_blobs],
        gate_raw=params['gate_raw'],gate_source_id='g',distribution_policy_raw=policy,
        distribution_policy_sha256=hashlib.sha256(policy).hexdigest())
    result=replay_first_rights_and_orders_preview([previous,current,following,after],state,**options)
    pending=replay_first_rights_and_orders_preview([previous,current],state,
        **dict(options,source_blobs=options['source_blobs'][:2]))
    assert pending['history'][0]['restated_equity'] is None
    assert pending['history'][0]['restatement_reason']=='final_amount_unknown'
    assert [row['distribution_credits'] for row in result['history']]==[Decimal('0'),Decimal('0'),Decimal('2')]
    assert [row['receivable'] for row in result['history']]==[Decimal('2'),Decimal('2'),Decimal('0')]
    assert {p.symbol for p in result['portfolio'].positions}=={'1475','1306'}
    assert len(result['portfolio'].cash.payments)==1 and not result['qualified_for_real_data']
    assert not result['registration_verified'] and not result['continuing_orders_supported']
    assert result==replay_first_rights_and_orders_preview([previous,current,following,after],state,**options)
    from stock_ai.backtest.forward_open_synthetic import _equity_at
    from stock_ai.backtest.cash_v3 import cash_balance
    from fractions import Fraction
    portfolio=result['portfolio'];rights=result['rights']
    prior=previous.sessions[-1]
    assert _equity_at(after,portfolio,prior,rights=rights)==_equity_at(previous,state,prior)
    last=after.sessions[-1]
    position_value=sum((Fraction(p.quantity)*Fraction(Decimal(next(b.close for b in after.bars
        if b.symbol==p.symbol and b.session_date==last))) for p in portfolio.positions),Fraction(0))
    assert _equity_at(after,portfolio,last,rights=rights)==Fraction(cash_balance(after,portfolio.cash,
        as_of=last+'T07:00:00Z'))+position_value
    revised=following.model_dump();revised['amount_revisions'][-1]['quoted_amount']='2'
    revised_after=after.model_dump();revised_after['amount_revisions'][-1]['quoted_amount']='2'
    revised=load(revised,source_blobs=extended_blobs);revised_after=load(revised_after,source_blobs=extended_blobs)
    revised_result=replay_first_rights_and_orders_preview([previous,current,revised,revised_after],state,**options)
    assert revised_result['history'][0]['decision_equity']==result['history'][0]['decision_equity']
    assert revised_result['history'][0]['restated_equity']==result['history'][0]['decision_equity']+Decimal('2')
    assert revised_result['history'][-1]['decision_equity']==revised_result['history'][-1]['restated_equity']
    assert revised_result['history'][0]['decision_equity']==(
        revised_result['history'][0]['cash_balance']+revised_result['history'][0]['exposure']+
        revised_result['history'][0]['receivable'])
    assert _equity_at(revised_after,revised_result['portfolio'],first,rights=revised_result['rights'])==\
        _equity_at(after,portfolio,first,rights=rights)
    assert _equity_at(revised_after,revised_result['portfolio'],last,rights=revised_result['rights'])==\
        _equity_at(after,portfolio,last,rights=rights)+2
    no_policy=dict(options);no_policy.pop('distribution_policy_raw');no_policy.pop('distribution_policy_sha256')
    unpaid=replay_first_rights_and_orders_preview([previous,current,following,after],state,**no_policy)
    assert unpaid['history'][-1]['receivable']==Decimal('2')
    assert unpaid['history'][-1]['distribution_credits']==0
    unknown=following.model_dump();unknown['amount_revisions']=unknown['amount_revisions'][:-1]
    unknown_after=after.model_dump();unknown_after['amount_revisions']=unknown['amount_revisions']
    with pytest.raises(ValueError,match='final entitlement unknown'):
        replay_first_rights_and_orders_preview([previous,current,load(unknown,source_blobs=extended_blobs),
            load(unknown_after,source_blobs=extended_blobs)],state,**options)
    with pytest.raises(ValueError,match='SHA mismatch'):
        replay_first_rights_and_orders_preview([previous,current,following,after],state,
            **dict(options,distribution_policy_sha256='0'*64))


def test_registered_first_rights_and_buy_journal_recovery(setup,monkeypatch):
    from datetime import datetime,timezone,timedelta,date
    from test_forward_plan_synthetic import run
    from test_forward_snapshot_journal import transition,observation
    from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
    from stock_ai.backtest.forward_rights_checkpoint_synthetic import (recover_synthetic_rights_journal,
        save_journal_bound_rights_checkpoint,load_journal_bound_rights_checkpoint)
    root,plan=setup;previous,current,state,params=first_distribution_with_other_buy()
    next_day=next(d for d in fixture()['sessions'] if d>current.sessions[-1])
    target_day=next(d for d in fixture()['sessions'] if d>next_day)
    second_day=next(d for d in fixture()['sessions'] if d>target_day)
    terminal_day=next(d for d in fixture()['sessions'] if d>second_day)
    data=current.model_dump();data['sessions']=tuple(data['sessions'])+(next_day,)
    data['evaluation_end_session']=next_day
    for rule in data['execution_rules']:rule['end_session']=next_day
    for bar in fixture()['bars']:
        if bar['session_date']==next_day:
            data['bars']=tuple(data['bars'])+(dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']]),)
    available=next_day+'T06:00:00Z'
    next_gate=dict(schema='stock-ai-forward-open-gate-synthetic-1',synthetic=True,target_session=target_day,
        available_at=available,rules=[dict(symbol=s,start=target_day,end=target_day,lot=1,tick_table='etf_one_unit',
        source_id='g2',available_at=available) for s in ('1475','1306')],
        bands=[dict(symbol=s,lower='1',upper='1000') for s in ('1475','1306')],
        actions=[dict(symbol=s,known_action=False) for s in ('1475','1306')])
    next_gate_raw=json.dumps(next_gate).encode()
    source=dict(source_id='g2',origin='synthetic',locator='next synthetic gate',
        sha256=hashlib.sha256(next_gate_raw).hexdigest(),retrieved_at=available,document_date=next_day,
        available_at=available,availability_basis='synthetic')
    data['sources']=tuple(data['sources'])+(source,)
    blobs=params['current_source_blobs'];next_blobs=dict(blobs,g2=next_gate_raw)
    following=load(data,source_blobs=next_blobs)
    snapshots=[previous,current,following];sources=[blobs,blobs,next_blobs];gate=params['gate_raw']
    plan.update(sessions=[current.sessions[-1],next_day,target_day,second_day,terminal_day],
        reconciliation_deadline=(date.fromisoformat(terminal_day)+timedelta(days=1)).isoformat(),
        first_rights_gate_sha256=hashlib.sha256(gate).hexdigest(),first_rights_gate_source_id='g')
    monkeypatch.setattr('stock_ai.backtest.forward_plan_synthetic._now',lambda:datetime(2025,1,1,tzinfo=timezone.utc))
    run(setup);plan_sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    tail=None
    for i in (1,2):
        trans=transition(snapshots[i-1],snapshots[i])
        trans['previous_source_blobs']=sources[i-1];trans['current_source_blobs']=sources[i]
        inputs=dict(snapshots=snapshots[:i+1],source_blobs=sources[:i+1],initial_state=state,
                    expected_before_sha256=_snapshot_hash(previous),gate_raw=gate)
        row=append_synthetic_observation(root,run_id='sample',plan_sha256=plan_sha,expected_tail=tail,
            observation=observation(snapshots[i]),snapshot_transition=trans,rights_replay=inputs)
        assert row['status']=='OBSERVED_SYNTHETIC'
        tail=row['record_hash']
    args=dict(run_id='sample',plan_sha256=plan_sha,expected_tail=tail,snapshots=snapshots,initial_state=state,
        expected_before_sha256=_snapshot_hash(previous),source_blobs=sources,gate_raw=gate)
    recovered=recover_synthetic_rights_journal(root,**args)
    assert recovered['result']==row['rights_state'] and not recovered['qualified_for_real_data']
    assert len(recovered['result']['portfolio']['positions'])==2
    saved=save_journal_bound_rights_checkpoint(root,**args)
    loaded=load_journal_bound_rights_checkpoint(root,checkpoint_sha256=saved['sha256'],**args)
    assert loaded['result']==recovered['result']
    assert not loaded['journal_binding']['initial_state_independently_verified']
    from stock_ai.backtest.forward_decision_synthetic import preview_recovered_rights_decision
    calendar=json.dumps(dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=next_day,
        next_session=target_day,following_session=(date.fromisoformat(target_day)+timedelta(days=1)).isoformat(),
        available_at=available)).encode()
    preview_args=dict(args);preview_args.pop('gate_raw')
    preview=preview_recovered_rights_decision(root,**preview_args,calendar_raw=calendar,
        calendar_sha256=hashlib.sha256(calendar).hexdigest(),gate_raw=next_gate_raw,gate_source_id='g2',
        initial_gate_raw=gate)
    assert preview['target_session']==target_day and not preview['journal_appended']
    assert not preview['qualified_for_real_data'] and not preview['initial_state_independently_verified']
    from stock_ai.backtest.entitlement_v3 import EntitlementBook
    from stock_ai.backtest.forward_checkpoint_synthetic import _decode
    rights=_decode(recovered['result']['rights'],EntitlementBook)
    later=following.model_dump();later['sessions']=tuple(later['sessions'])+(target_day,)
    later['evaluation_end_session']=target_day
    for rule in later['execution_rules']:rule['end_session']=target_day
    for bar in fixture()['bars']:
        if bar['session_date']==target_day:
            later['bars']=tuple(later['bars'])+(dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']]),)
    later=load(later,source_blobs=next_blobs)
    carried=replay_synthetic_open(following,later,preview['portfolio'],
        expected_previous_sha256=_snapshot_hash(following),previous_source_blobs=next_blobs,
        current_source_blobs=next_blobs,gate_raw=next_gate_raw,gate_source_id='g2',carried_rights=rights)
    assert carried['rights'].snapshot_sha256==_snapshot_hash(later)
    assert carried['rights'].rights==rights.rights and not carried['qualified_for_real_data']
    assert len(carried['portfolio'].trades)>len(preview['portfolio'].trades)
    from stock_ai.backtest.forward_open_synthetic import preview_recovered_rights_open
    integrated=preview_recovered_rights_open(root,**preview_args,current=later,current_source_blobs=next_blobs,
        calendar_raw=calendar,calendar_sha256=hashlib.sha256(calendar).hexdigest(),
        gate_raw=next_gate_raw,gate_source_id='g2',initial_gate_raw=gate)
    assert integrated['portfolio']==carried['portfolio'] and integrated['rights']==carried['rights']
    assert not integrated['journal_appended'] and not integrated['initial_state_independently_verified']
    from stock_ai.backtest.forward_rights_continuation_synthetic import (append_synthetic_rights_continuation,
                                                                         recover_synthetic_rights_continuation)
    second_at=target_day+'T06:00:00Z'
    third_gate=dict(schema='stock-ai-forward-open-gate-synthetic-1',synthetic=True,target_session=second_day,
        available_at=second_at,rules=[dict(symbol=s,start=second_day,end=second_day,lot=1,tick_table='etf_one_unit',
        source_id='g3',available_at=second_at) for s in ('1475','1306')],
        bands=[dict(symbol=s,lower='1',upper='1000') for s in ('1475','1306')],
        actions=[dict(symbol=s,known_action=(s=='1475')) for s in ('1475','1306')])
    third_gate_raw=json.dumps(third_gate).encode();later_data=later.model_dump()
    later_data['sources']=tuple(later_data['sources'])+(dict(source_id='g3',origin='synthetic',locator='third gate',
        sha256=hashlib.sha256(third_gate_raw).hexdigest(),retrieved_at=second_at,document_date=target_day,
        available_at=second_at,availability_basis='synthetic'),)
    next_event=dict(source_id='d2',available_at=second_at,event_id='div-Y',symbol='1475',last_cum_session=target_day,
        ex_session=second_day,distribution_record_date=second_day,quote_unit_basis_id='ETF-X-old',date_evidence='direct')
    next_revision=dict(source_id='d2',available_at=second_at,revision_id='div-Y-est',event_id='div-Y',
        supersedes_revision_id=None,quoted_amount='0.5',quoted_units=1,quote_unit_basis_id='ETF-X-old',status='estimate')
    next_notice=json.dumps(dict(schema='stock-ai-forward-distribution-notice-synthetic-1',synthetic=True,
        entitlement=next_event,amount_revisions=[next_revision])).encode()
    later_data['sources']=tuple(later_data['sources'])+(dict(source_id='d2',origin='synthetic',locator='next entitlement',
        sha256=hashlib.sha256(next_notice).hexdigest(),retrieved_at=second_at,document_date=target_day,
        available_at=second_at,availability_basis='synthetic'),)
    next_basis=dict(source_id='n2',available_at=second_at,basis_id='ETF-X-new',symbol='1475',effective_session=second_day)
    next_split=dict(source_id='n2',available_at=second_at,event_id='split-Y',symbol='1475',ratio_new_per_old='2',
        market_switch_date=second_day,legal_effective_date=second_day,split_record_date=second_day,
        from_basis_id='ETF-X-old',to_basis_id='ETF-X-new')
    split_notice=json.dumps(dict(schema='stock-ai-forward-split-notice-synthetic-1',synthetic=True,
                                 split=next_split,unit_basis=next_basis)).encode()
    later_data['sources']=tuple(later_data['sources'])+(dict(source_id='n2',origin='synthetic',locator='next split',
        sha256=hashlib.sha256(split_notice).hexdigest(),retrieved_at=second_at,document_date=target_day,
        available_at=second_at,availability_basis='synthetic'),)
    third_blobs=dict(next_blobs,g3=third_gate_raw,d2=next_notice,n2=split_notice)
    later_cont=load(later_data,source_blobs=third_blobs)
    last_data=later_cont.model_dump();last_data['sessions']=tuple(last_data['sessions'])+(second_day,)
    last_data['evaluation_end_session']=second_day
    for rule in last_data['execution_rules']:rule['end_session']=second_day
    for bar in fixture()['bars']:
        if bar['session_date']==second_day:
            row=dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']])
            if row['symbol']=='1475':
                row.update(unit_basis_id='ETF-X-new',open='50',high='55',low='45',close='50')
            last_data['bars']=tuple(last_data['bars'])+(row,)
    last_data['entitlements']=tuple(last_data['entitlements'])+(next_event,)
    last_data['amount_revisions']=tuple(last_data['amount_revisions'])+(next_revision,)
    last_data['unit_bases']=tuple(last_data['unit_bases'])+(next_basis,)
    last_data['splits']=tuple(last_data['splits'])+(next_split,)
    fourth_at=second_day+'T06:00:00Z'
    fourth_gate=dict(schema='stock-ai-forward-open-gate-synthetic-1',synthetic=True,target_session=terminal_day,
        available_at=fourth_at,rules=[dict(symbol=s,start=terminal_day,end=terminal_day,lot=1,tick_table='etf_one_unit',
        source_id='g4',available_at=fourth_at) for s in ('1475','1306')],
        bands=[dict(symbol=s,lower='1',upper='1000') for s in ('1475','1306')],
        actions=[dict(symbol=s,known_action=False) for s in ('1475','1306')])
    fourth_raw=json.dumps(fourth_gate).encode()
    last_data['sources']=tuple(last_data['sources'])+(dict(source_id='g4',origin='synthetic',locator='terminal gate',
        sha256=hashlib.sha256(fourth_raw).hexdigest(),retrieved_at=fourth_at,document_date=second_day,
        available_at=fourth_at,availability_basis='synthetic'),)
    fourth_blobs=dict(third_blobs,g4=fourth_raw);last=load(last_data,source_blobs=fourth_blobs)
    calendar3=json.dumps(dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=target_day,
        next_session=second_day,following_session=terminal_day,available_at=second_at)).encode()
    steps=[dict(current=later_cont,source_blobs=third_blobs,calendar_raw=calendar,
                calendar_sha256=hashlib.sha256(calendar).hexdigest(),gate_raw=next_gate_raw,gate_source_id='g2'),
           dict(current=last,source_blobs=fourth_blobs,calendar_raw=calendar3,
                calendar_sha256=hashlib.sha256(calendar3).hexdigest(),gate_raw=third_gate_raw,gate_source_id='g3')]
    branch=dict(preview_args,parent_tail=tail,initial_gate_raw=gate)
    branch.pop('expected_tail')
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',
        lambda history,strategy:(True,history[-1]['close']-1,history[-1]['close']-5))
    first_append=append_synthetic_rights_continuation(root,**branch,steps=steps[:1],expected_continuation_tail=None)
    second_append=append_synthetic_rights_continuation(root,**branch,steps=steps,
        expected_continuation_tail=first_append['record_hash'])
    branch_recovered=recover_synthetic_rights_continuation(root,**branch,steps=steps,
        expected_continuation_tail=second_append['record_hash'])
    assert branch_recovered['frame']['session']==second_day and not branch_recovered['qualified_for_real_data']
    assert 'div-Y' in branch_recovered['frame']['rights']['captured_events']
    assert any(right['event_id']=='div-Y' and right['quantity']>0 for right in branch_recovered['frame']['rights']['rights'])
    first_right=next(right for right in branch_recovered['frame']['rights']['rights'] if right['event_id']=='div-Y')
    split_position=next(position for position in branch_recovered['frame']['portfolio']['positions'] if position['symbol']=='1475')
    assert split_position['quantity']==2*first_right['quantity']
    # A later disclosure cannot be retroactively presented as a prior notice.
    false_notice=b'not a distribution notice';bad_prior=later_cont.model_dump();bad_current=last.model_dump()
    for data in (bad_prior,bad_current):
        next(source for source in data['sources'] if source['source_id']=='d2')['sha256']=hashlib.sha256(false_notice).hexdigest()
    bad_prior_blobs=dict(third_blobs,d2=false_notice);bad_current_blobs=dict(fourth_blobs,d2=false_notice)
    bad_steps=[dict(steps[0],current=load(bad_prior,source_blobs=bad_prior_blobs),source_blobs=bad_prior_blobs),
               dict(steps[1],current=load(bad_current,source_blobs=bad_current_blobs),source_blobs=bad_current_blobs)]
    with pytest.raises(ValueError,match='retroactive record insertion'):
        recover_synthetic_rights_continuation(root,**branch,steps=bad_steps,
            expected_continuation_tail=second_append['record_hash'])
    with pytest.raises(ValueError,match='tail mismatch'):
        recover_synthetic_rights_continuation(root,**branch,steps=steps,expected_continuation_tail='0'*64)
    altered_steps=[steps[0],dict(steps[1],gate_raw=third_gate_raw+b' ')]
    with pytest.raises(ValueError):
        recover_synthetic_rights_continuation(root,**branch,steps=altered_steps,
            expected_continuation_tail=second_append['record_hash'])
    end_data=last.model_dump();end_data['sessions']=tuple(end_data['sessions'])+(terminal_day,)
    end_data['evaluation_end_session']=terminal_day
    for rule in end_data['execution_rules']:rule['end_session']=terminal_day
    for bar in fixture()['bars']:
        if bar['session_date']==terminal_day:
            row=dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']])
            if row['symbol']=='1475':
                row.update(unit_basis_id='ETF-X-new',open='50',high='55',low='45',close='50')
            end_data['bars']=tuple(end_data['bars'])+(row,)
    terminal=load(end_data,source_blobs=fourth_blobs)
    calendar4=json.dumps(dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=second_day,
        next_session=terminal_day,following_session=(date.fromisoformat(terminal_day)+timedelta(days=1)).isoformat(),
        available_at=fourth_at)).encode()
    final_step=dict(current=terminal,source_blobs=fourth_blobs,calendar_raw=calendar4,
        calendar_sha256=hashlib.sha256(calendar4).hexdigest(),gate_raw=fourth_raw,gate_source_id='g4')
    with pytest.raises(ValueError,match='gate source unavailable'):
        append_synthetic_rights_continuation(root,**branch,
            steps=steps+[dict(final_step,gate_raw=fourth_raw+b' ')],
            expected_continuation_tail=second_append['record_hash'])
    assert not (root/'data/synthetic-rights-checkpoints/sample/continuation/000002.json').exists()
    final_append=append_synthetic_rights_continuation(root,**branch,steps=steps+[final_step],
        expected_continuation_tail=second_append['record_hash'])
    final_recovery=recover_synthetic_rights_continuation(root,**branch,steps=steps+[final_step],
        expected_continuation_tail=final_append['record_hash'])
    assert final_recovery['frame']['terminal'] and final_recovery['frame']['portfolio']['positions']==[]
    assert any(trade['reason']=='period_end' for trade in final_recovery['frame']['portfolio']['trades'])
    from stock_ai.backtest.forward_rights_report_synthetic import report_synthetic_rights_continuation
    with pytest.raises(ValueError,match='verified synthetic cash origin'):
        report_synthetic_rights_continuation(root,**branch,steps=steps+[final_step],
            expected_continuation_tail=final_append['record_hash'])
    branch_path=root/'data/synthetic-rights-checkpoints/sample/continuation/000001.json'
    original_record=branch_path.read_bytes();branch_path.write_bytes(original_record+b' ')
    # Whitespace alone is semantically identical JSON; a changed portfolio is not.
    data=json.loads(original_record);data['frame']['portfolio']['cash']['initial_cash']='1'
    branch_path.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='integrity mismatch'):
        recover_synthetic_rights_continuation(root,**branch,steps=steps+[final_step],
            expected_continuation_tail=final_append['record_hash'])
    from stock_ai.backtest.forward_rights_checkpoint_synthetic import (save_recovered_open_preview,
                                                                         load_recovered_open_preview)
    checkpoint_args=dict(preview_args,current=later,current_source_blobs=next_blobs,
        calendar_raw=calendar,calendar_sha256=hashlib.sha256(calendar).hexdigest(),
        gate_raw=next_gate_raw,gate_source_id='g2',initial_gate_raw=gate)
    receipt=save_recovered_open_preview(root,**checkpoint_args)
    restored=load_recovered_open_preview(root,checkpoint_sha256=receipt['sha256'],**checkpoint_args)
    assert restored['status']=='SYNTHETIC_OPEN_PREVIEW_RECOVERED'
    assert not restored['qualified_for_real_data'] and restored['orders_sent']==0
    with pytest.raises(FileExistsError):save_recovered_open_preview(root,**checkpoint_args)
    with pytest.raises(ValueError,match='SHA mismatch'):
        load_recovered_open_preview(root,checkpoint_sha256='0'*64,**checkpoint_args)
    with pytest.raises(ValueError,match='gate mismatch'):
        load_recovered_open_preview(root,checkpoint_sha256=receipt['sha256'],
            **dict(checkpoint_args,initial_gate_raw=gate+b' '))
    with pytest.raises(ValueError,match='tail'):
        load_recovered_open_preview(root,checkpoint_sha256=receipt['sha256'],
            **dict(checkpoint_args,expected_tail='0'*64))
    preview_file=root/receipt['path'];preview_file.write_bytes(preview_file.read_bytes()+b' ')
    with pytest.raises(ValueError,match='SHA mismatch'):
        load_recovered_open_preview(root,checkpoint_sha256=receipt['sha256'],**checkpoint_args)
    with pytest.raises(ValueError,match='gate mismatch'):
        preview_recovered_rights_open(root,**preview_args,current=later,current_source_blobs=next_blobs,
            calendar_raw=calendar,calendar_sha256=hashlib.sha256(calendar).hexdigest(),
            gate_raw=next_gate_raw,gate_source_id='g2',initial_gate_raw=gate+b' ')
    # Information arriving at the next opening cannot resize an already frozen
    # order. A scheduled distribution becomes cash only under the fixed
    # synthetic policy and remains part of the same entitlement exactly once.
    from stock_ai.backtest.cash_v3 import SYNTHETIC_SCHEDULED_DISTRIBUTION
    payment_at=target_day+'T00:00:00Z';payment_raw=b'synthetic final and scheduled distribution'
    updated=later.model_dump()
    updated['sources']=tuple(updated['sources'])+(dict(source_id='pay',origin='synthetic',locator='payment fixture',
        sha256=hashlib.sha256(payment_raw).hexdigest(),retrieved_at=payment_at,document_date=target_day,
        available_at=payment_at,availability_basis='synthetic'),)
    updated['amount_revisions']=tuple(updated['amount_revisions'])+(dict(source_id='pay',available_at=payment_at,
        revision_id='div-final',event_id='div-X',supersedes_revision_id='div-est',quoted_amount='1',quoted_units=1,
        quote_unit_basis_id='ETF-X-old',status='final'),)
    updated['cash_evidence']=(dict(source_id='pay',available_at=payment_at,event_id='div-X',
        scheduled_payment_date=next_day,cash_available_at=None,status='schedule_only',amount='0'),)
    with_payment=dict(next_blobs,pay=payment_raw);later_paid=load(updated,source_blobs=with_payment)
    base_args=dict(expected_previous_sha256=_snapshot_hash(following),previous_source_blobs=next_blobs,
        current_source_blobs=with_payment,gate_raw=next_gate_raw,gate_source_id='g2',carried_rights=rights)
    unpaid=replay_synthetic_open(following,later_paid,preview['portfolio'],**base_args)
    paid=replay_synthetic_open(following,later_paid,preview['portfolio'],**base_args,
        synthetic_distribution_assumption=SYNTHETIC_SCHEDULED_DISTRIBUTION)
    assert unpaid['portfolio'].cash.distribution_credits==0
    assert paid['portfolio'].cash.distribution_credits==Decimal('2')
    assert paid['portfolio'].trades==unpaid['portfolio'].trades
    assert not paid['registration_verified'] and paid['orders_sent']==0
    assert paid==replay_synthetic_open(following,later_paid,preview['portfolio'],**base_args,
        synthetic_distribution_assumption=SYNTHETIC_SCHEDULED_DISTRIBUTION)
    # Exercise the durable two-day branch with an independently registered
    # synthetic distribution policy; the second day must not credit twice.
    from pathlib import Path
    policy=(Path('config/synthetic-distribution-policy-v1.json')).read_bytes()
    (root/'config/synthetic-distribution-policy-v1.json').write_bytes(policy)
    original_plan=dict(plan);plan.update(run_id='paid_branch',distribution_policy_sha256=hashlib.sha256(policy).hexdigest())
    run(setup);paid_plan_sha=hashlib.sha256((root/'data/synthetic-forward-registry/paid_branch.json').read_bytes()).hexdigest()
    paid_tail=None
    for i in (1,2):
        trans=transition(snapshots[i-1],snapshots[i])
        trans['previous_source_blobs']=sources[i-1];trans['current_source_blobs']=sources[i]
        inputs=dict(snapshots=snapshots[:i+1],source_blobs=sources[:i+1],initial_state=state,
            expected_before_sha256=_snapshot_hash(previous),gate_raw=gate,distribution_policy_raw=policy)
        row=append_synthetic_observation(root,run_id='paid_branch',plan_sha256=paid_plan_sha,expected_tail=paid_tail,
            observation=observation(snapshots[i]),snapshot_transition=trans,rights_replay=inputs)
        assert row['status']=='OBSERVED_SYNTHETIC';paid_tail=row['record_hash']
    paid_data=later_paid.model_dump();paid_data['sources']=tuple(paid_data['sources'])+(
        next(s for s in later_data['sources'] if s['source_id']=='g3'),)
    paid_blobs=dict(with_payment,g3=third_gate_raw);paid_first=load(paid_data,source_blobs=paid_blobs)
    paid_last=paid_first.model_dump();paid_last['sessions']=tuple(paid_last['sessions'])+(second_day,)
    paid_last['evaluation_end_session']=second_day
    paid_last['sources']=tuple(paid_last['sources'])+(next(s for s in last_data['sources'] if s['source_id']=='g4'),)
    for rule in paid_last['execution_rules']:rule['end_session']=second_day
    for bar in fixture()['bars']:
        if bar['session_date']==second_day:
            paid_last['bars']=tuple(paid_last['bars'])+(dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']]),)
    paid_last_blobs=dict(paid_blobs,g4=fourth_raw);paid_last=load(paid_last,source_blobs=paid_last_blobs)
    paid_steps=[dict(steps[0],current=paid_first,source_blobs=paid_blobs),
                dict(steps[1],current=paid_last,source_blobs=paid_last_blobs)]
    paid_branch=dict(branch,run_id='paid_branch',plan_sha256=paid_plan_sha,parent_tail=paid_tail,
                     distribution_policy_raw=policy)
    paid_first_record=append_synthetic_rights_continuation(root,**paid_branch,steps=paid_steps[:1],
                                                           expected_continuation_tail=None)
    paid_second_record=append_synthetic_rights_continuation(root,**paid_branch,steps=paid_steps,
        expected_continuation_tail=paid_first_record['record_hash'])
    paid_recovery=recover_synthetic_rights_continuation(root,**paid_branch,steps=paid_steps,
        expected_continuation_tail=paid_second_record['record_hash'])
    assert Decimal(paid_recovery['frame']['portfolio']['cash']['distribution_credits'])==Decimal('2')
    assert len(paid_recovery['frame']['portfolio']['cash']['payments'])==1
    paid_terminal=paid_last.model_dump();paid_terminal['sessions']=tuple(paid_terminal['sessions'])+(terminal_day,)
    paid_terminal['evaluation_end_session']=terminal_day
    for rule in paid_terminal['execution_rules']:rule['end_session']=terminal_day
    for bar in fixture()['bars']:
        if bar['session_date']==terminal_day:
            paid_terminal['bars']=tuple(paid_terminal['bars'])+(dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']]),)
    paid_terminal=load(paid_terminal,source_blobs=paid_last_blobs)
    paid_final_step=dict(final_step,current=paid_terminal,source_blobs=paid_last_blobs)
    paid_final=append_synthetic_rights_continuation(root,**paid_branch,steps=paid_steps+[paid_final_step],
        expected_continuation_tail=paid_second_record['record_hash'])
    paid_complete=recover_synthetic_rights_continuation(root,**paid_branch,steps=paid_steps+[paid_final_step],
        expected_continuation_tail=paid_final['record_hash'])
    assert paid_complete['frame']['terminal'] and paid_complete['frame']['portfolio']['positions']==[]
    assert Decimal(paid_complete['frame']['portfolio']['cash']['distribution_credits'])==Decimal('2')
    assert len(paid_complete['frame']['portfolio']['cash']['payments'])==1
    plan.clear();plan.update(original_plan)
    unresolved=later_paid.model_dump();unresolved['amount_revisions']=unresolved['amount_revisions'][:-1]
    with pytest.raises(ValueError,match='final entitlement unknown'):
        replay_synthetic_open(following,load(unresolved,source_blobs=with_payment),preview['portfolio'],**base_args,
            synthetic_distribution_assumption=SYNTHETIC_SCHEDULED_DISTRIBUTION)
    assert preview['portfolio'].cash.distribution_credits==0
    with pytest.raises(ValueError,match='revision without entitlement'):
        replay_synthetic_open(following,later.model_copy(update={'entitlements':()}),preview['portfolio'],
            expected_previous_sha256=_snapshot_hash(following),previous_source_blobs=next_blobs,
            current_source_blobs=next_blobs,gate_raw=next_gate_raw,gate_source_id='g2',carried_rights=rights)
    with pytest.raises(ValueError,match='snapshot mismatch'):
        replay_synthetic_open(following,later,preview['portfolio'],
            expected_previous_sha256=_snapshot_hash(following),previous_source_blobs=next_blobs,
            current_source_blobs=next_blobs,gate_raw=next_gate_raw,gate_source_id='g2',
            carried_rights=replace(rights,snapshot_sha256='0'*64))
    with pytest.raises(ValueError,match='gate mismatch'):
        preview_recovered_rights_decision(root,**preview_args,calendar_raw=calendar,
            calendar_sha256=hashlib.sha256(calendar).hexdigest(),gate_raw=next_gate_raw,gate_source_id='g2',
            initial_gate_raw=gate+b' ')
    with pytest.raises(ValueError,match='gate mismatch'):
        recover_synthetic_rights_journal(root,**dict(args,gate_raw=gate+b' '))
    with pytest.raises(ValueError,match='gate required'):
        recover_synthetic_rights_journal(root,**dict(args,gate_raw=None))
    plan['run_id']='bad_gate';run(setup)
    bad_sha=hashlib.sha256((root/'data/synthetic-forward-registry/bad_gate.json').read_bytes()).hexdigest()
    trans=transition(previous,current);trans['previous_source_blobs']=blobs;trans['current_source_blobs']=blobs
    inputs=dict(snapshots=snapshots[:2],source_blobs=sources[:2],initial_state=state,
                expected_before_sha256=_snapshot_hash(previous),gate_raw=gate+b' ')
    stopped=append_synthetic_observation(root,run_id='bad_gate',plan_sha256=bad_sha,expected_tail=None,
        observation=observation(current),snapshot_transition=trans,rights_replay=inputs)
    assert stopped['status']=='STOPPED' and 'rights_state' not in stopped and stopped['orders_sent']==0


@pytest.mark.parametrize('changes',[{'action':True},{'missing_band':True},{'stop':Decimal('1')}])
def test_unsafe_or_incomplete_gate_does_not_mutate_portfolio(changes):
    previous,current,state,kwargs=prepared(**changes)
    with pytest.raises(ValueError):replay_synthetic_open(previous,current,state,**kwargs)
    assert len(state.positions)==1 and state.cash.sale_credits==0
    assert state.cash.reservations[-1].status=='pending'


def test_gate_bytes_must_be_pinned_before_decision():
    previous,current,state,kwargs=prepared();kwargs['gate_raw']=b'other'
    with pytest.raises(ValueError,match='gate source'):
        replay_synthetic_open(previous,current,state,**kwargs)


def test_opening_outside_declared_band_cannot_fill_even_if_limit_is_valid():
    previous,current,state,kwargs=prepared(lower='101')
    state=replace(state,exits=())
    with pytest.raises(ValueError,match='opening price gate'):
        replay_synthetic_open(previous,current,state,**kwargs)
    assert state.cash.reservations[-1].status=='pending' and state.cash.sale_credits==0


def test_open_above_limit_expires_order_without_buying():
    previous,current,state,kwargs=prepared()
    data=current.model_dump()
    bar=next(b for b in data['bars'] if b['symbol']=='1306' and b['session_date']==current.sessions[-1])
    bar.update(open='103',high='104',low='99',close='101')
    current=load(data,source_blobs=kwargs['current_source_blobs'])
    result=replay_synthetic_open(previous,current,state,**kwargs)['portfolio']
    assert not result.positions and result.cash.reservations[-1].status=='expired'
    assert result.cash.purchase_debits==Decimal('200.1')


def test_daily_loss_blocks_new_buys_and_requires_all_positions_to_exit():
    previous,current,state,kwargs=prepared(large_loss=True)
    with pytest.raises(ValueError,match='daily loss'):
        replay_synthetic_open(previous,current,state,**kwargs)
    no_buy=replace(state,cash=replace(state.cash,reservations=state.cash.reservations[:-1]),exits=())
    with pytest.raises(ValueError,match='daily loss'):
        replay_synthetic_open(previous,current,no_buy,**kwargs)
    assert state.cash.sale_credits==0 and state.positions[0].quantity==100
    forced=replace(state,cash=replace(state.cash,reservations=state.cash.reservations[:-1]))
    result=replay_synthetic_open(previous,current,forced,**kwargs)['portfolio']
    assert not result.positions and result.trades[0].quantity==100

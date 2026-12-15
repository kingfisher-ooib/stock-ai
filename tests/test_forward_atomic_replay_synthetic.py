import hashlib
import json
import pytest
from stock_ai.backtest.forward_checkpoint_synthetic import save_synthetic_checkpoint,recover_synthetic_journal_state
from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
from stock_ai.backtest.positions_v3 import new_portfolio
from test_forward_checkpoint_replay_synthetic import setup,initialized
from test_forward_snapshot_journal import transition,observation
from test_swing_v3_schema import fixture


def test_replay_record_atomically_anchors_state_and_supports_checkpoint_recovery(setup,monkeypatch):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True,third_session=True)
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    prior=previous.sessions[-1]
    cal=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
        next_session=current.sessions[-1],following_session=fixture()['sessions'][63],available_at=prior+'T06:00:00Z')
    raw=json.dumps(cal).encode()
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g',
            calendar_raw=raw,calendar_sha256=hashlib.sha256(raw).hexdigest()))
    assert result['status']=='OBSERVED_SYNTHETIC' and result['replay_mode'] is True
    assert {p['symbol'] for p in result['portfolio_state']['positions']}=={'1475','1306'}
    args=dict(run_id='sample',plan_sha256=sha,expected_tail=result['record_hash'],snapshot=current,source_blobs=kwargs['current_source_blobs'])
    recovered=recover_synthetic_journal_state(root,**args)['portfolio']
    assert {p.symbol for p in recovered.positions}=={'1475','1306'} and recovered.cash.purchase_debits>0
    fake=new_portfolio(current,as_of=current.sessions[-1]+'T07:00:00Z')
    with pytest.raises(ValueError,match='differs from journal replay'):
        save_synthetic_checkpoint(root,portfolio=fake,**args)
    saved_next=save_synthetic_checkpoint(root,portfolio=recovered,**args)
    assert saved_next['status']=='SYNTHETIC_CHECKPOINT_SAVED'
    with pytest.raises(FileExistsError):save_synthetic_checkpoint(root,portfolio=recovered,**args)


def test_replay_mode_does_not_allow_unverified_gate_or_fallback(setup,monkeypatch):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True)
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=dict(gate_raw=b'changed',gate_source_id='g'))
    assert result['status']=='STOPPED' and 'portfolio_state' not in result
    assert result['reason_code']=='snapshot_continuity_failed' and state.cash.sale_credits==0


def test_replay_mode_cannot_start_with_preexisting_positions(setup,monkeypatch):
    with pytest.raises(ValueError,match='initial synthetic state'):
        initialized(setup,monkeypatch,replay_mode=True)


def test_replay_mode_cannot_skip_registered_strategy(setup,monkeypatch):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True)
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g'))
    assert result['status']=='STOPPED' and 'portfolio_state' not in result


def test_replay_mode_stops_when_runtime_source_changes(setup,monkeypatch):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True)
    monkeypatch.setattr('stock_ai.backtest.forward_journal_synthetic._synthetic_runtime_hashes',lambda:{'changed':'0'*64})
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g'))
    assert result['status']=='STOPPED' and result['reason_code']=='runtime_code_changed'
    assert 'portfolio_state' not in result


def test_unsupported_distribution_stops_without_backfill_or_profit(setup,monkeypatch):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True)
    def unsupported(*args,**kwargs):raise ValueError('corporate rights unsupported')
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.prepare_checkpointed_synthetic_decision',unsupported)
    trans=transition(previous,current)
    trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g',calendar_raw=b'synthetic',calendar_sha256='0'*64)
    call=dict(run_id='sample',plan_sha256=sha,observation=observation(current),snapshot_transition=trans,
        checkpoint_mode=True,replay_mode=True,previous_checkpoint_sha256=saved['sha256'],replay_gate=gate)
    stopped=append_synthetic_observation(root,expected_tail=record['record_hash'],**call)
    assert stopped['status']=='STOPPED' and stopped['reason_code']=='synthetic_corporate_event_blocked'
    assert stopped['observation'] is None and 'portfolio_state' not in stopped and stopped['pnl_runs']==0
    with pytest.raises(ValueError,match='cannot resume'):
        append_synthetic_observation(root,expected_tail=stopped['record_hash'],**call)


def test_announced_distribution_is_permanent_stop_in_atomic_journal(setup,monkeypatch):
    from test_forward_open_synthetic import prepared as original_prepared
    from test_swing_v3_schema import load
    def with_distribution(**kwargs):
        previous,current,state,params=original_prepared(**kwargs)
        prior=previous.sessions[-1];target=current.sessions[-1];available=previous.sessions[-2]+'T06:00:00Z'
        event=dict(source_id='d',available_at=available,event_id='div-X',symbol='1475',last_cum_session=prior,
            ex_session=target,distribution_record_date=target,quote_unit_basis_id='ETF-X-old',date_evidence='direct')
        revision=dict(source_id='d',available_at=available,revision_id='estimate',event_id='div-X',
            supersedes_revision_id=None,quoted_amount='1',quoted_units=1,quote_unit_basis_id='ETF-X-old',status='estimate')
        notice=dict(schema='stock-ai-forward-distribution-notice-synthetic-1',synthetic=True,
                    entitlement=event,amount_revisions=[revision])
        raw=json.dumps(notice).encode()
        source=dict(source_id='d',origin='synthetic',locator='synthetic distribution notice',
            sha256=hashlib.sha256(raw).hexdigest(),retrieved_at=available,document_date=previous.sessions[-2],
            available_at=available,availability_basis='synthetic')
        old=previous.model_dump();new=current.model_dump()
        old['sources']=tuple(old['sources'])+(source,);new['sources']=tuple(new['sources'])+(source,)
        new['entitlements']=(event,);new['amount_revisions']=(revision,)
        blobs=dict(params['previous_source_blobs'],d=raw)
        params['previous_source_blobs']=blobs;params['current_source_blobs']=blobs
        return load(old,source_blobs=blobs),load(new,source_blobs=blobs),state,params
    monkeypatch.setattr('test_forward_checkpoint_replay_synthetic.prepared',with_distribution)
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True)
    prior=previous.sessions[-1]
    calendar=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
        next_session=current.sessions[-1],following_session=fixture()['sessions'][63],available_at=prior+'T06:00:00Z')
    raw=json.dumps(calendar).encode();trans=transition(previous,current)
    trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g',calendar_raw=raw,calendar_sha256=hashlib.sha256(raw).hexdigest())
    call=dict(run_id='sample',plan_sha256=sha,observation=observation(current),snapshot_transition=trans,
        checkpoint_mode=True,replay_mode=True,previous_checkpoint_sha256=saved['sha256'],replay_gate=gate)
    stopped=append_synthetic_observation(root,expected_tail=record['record_hash'],**call)
    assert stopped['status']=='STOPPED' and stopped['reason_code']=='synthetic_corporate_event_blocked'
    assert 'portfolio_state' not in stopped and stopped['pnl_runs']==0 and state.cash.distribution_credits==0
    with pytest.raises(ValueError,match='cannot resume'):
        append_synthetic_observation(root,expected_tail=stopped['record_hash'],**call)


def test_strategy_replay_is_embedded_and_recoverable_in_one_record(setup,monkeypatch):
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True,third_session=True)
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    prior=previous.sessions[-1]
    cal=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
        next_session=current.sessions[-1],following_session=fixture()['sessions'][63],available_at=prior+'T06:00:00Z')
    raw=json.dumps(cal).encode()
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    replay_gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g',calendar_raw=raw,calendar_sha256=hashlib.sha256(raw).hexdigest())
    result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=replay_gate)
    assert result['status']=='OBSERVED_SYNTHETIC'
    args=dict(run_id='sample',plan_sha256=sha,expected_tail=result['record_hash'],snapshot=current,source_blobs=kwargs['current_source_blobs'])
    recovered=recover_synthetic_journal_state(root,**args)['portfolio']
    assert {p.symbol for p in recovered.positions}=={'1475','1306'} and len(recovered.entries)==2
    assert save_synthetic_checkpoint(root,portfolio=recovered,**args)['status']=='SYNTHETIC_CHECKPOINT_SAVED'
    assert not result['qualified_for_real_data'] and result['orders_sent']==result['pnl_runs']==0


def test_multisession_strategy_replay_keeps_owned_positions_and_delays_sale_cash(setup,monkeypatch):
    from copy import deepcopy
    from stock_ai.backtest.cash_v3 import available_cash
    from test_swing_v3_schema import BLOB,load
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True,third_session=True)
    day1=previous.sessions[-1];day2=current.sessions[-1];day3=fixture()['sessions'][63];day4=fixture()['sessions'][64]
    available=day2+'T06:00:00Z'
    rules=[dict(symbol=s,start=day3,end=day3,lot=1,tick_table='etf_one_unit',source_id='g2',available_at=available) for s in previous.symbols]
    gate2=dict(schema='stock-ai-forward-open-gate-synthetic-1',synthetic=True,target_session=day3,available_at=available,
        rules=rules,bands=[dict(symbol=s,lower='1',upper='1000') for s in previous.symbols],
        actions=[dict(symbol=s,known_action=False) for s in previous.symbols])
    raw2=json.dumps(gate2).encode()
    source=dict(source_id='g2',origin='synthetic',locator='future gate fixture',sha256=hashlib.sha256(raw2).hexdigest(),
        retrieved_at=available,document_date=day2,available_at=available,availability_basis='synthetic')
    data=current.model_dump();data['sources']=tuple(data['sources'])+(source,)
    blobs=dict(kwargs['current_source_blobs'],g2=raw2);current=load(data,source_blobs=blobs)
    third_data=deepcopy(data);third_data['sessions']=tuple(third_data['sessions'])+(day3,)
    for rule in third_data['execution_rules']:rule['end_session']=day3
    for bar in fixture()['bars']:
        if bar['session_date']==day3:
            bar=dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']])
            third_data['bars']=tuple(third_data['bars'])+(bar,)
    third_data['evaluation_end_session']=day3;third=load(third_data,source_blobs=blobs)
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',
        lambda h,s:(h[-1]['bar_date']==day1,h[-1]['close']-1,h[-1]['close']+1))
    def cal(prior,target,following):
        value=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,next_session=target,
                   following_session=following,available_at=prior+'T06:00:00Z')
        raw=json.dumps(value).encode();return raw,hashlib.sha256(raw).hexdigest()
    cal1,cal1_sha=cal(day1,day2,day3)
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=blobs
    gate1=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g',calendar_raw=cal1,calendar_sha256=cal1_sha)
    first=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=gate1)
    assert first['status']=='OBSERVED_SYNTHETIC'
    args=dict(run_id='sample',plan_sha256=sha,expected_tail=first['record_hash'],snapshot=current,source_blobs=blobs)
    held=recover_synthetic_journal_state(root,**args)['portfolio']
    assert len(held.positions)==2
    checkpoint=save_synthetic_checkpoint(root,portfolio=held,**args)
    cal2,cal2_sha=cal(day2,day3,day4);trans=transition(current,third)
    trans['previous_source_blobs']=blobs;trans['current_source_blobs']=blobs
    second=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=first['record_hash'],
        observation=observation(third),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=checkpoint['sha256'],replay_gate=dict(gate_raw=raw2,gate_source_id='g2',
            calendar_raw=cal2,calendar_sha256=cal2_sha))
    assert second['status']=='OBSERVED_SYNTHETIC'
    args.update(expected_tail=second['record_hash'],snapshot=third)
    sold=recover_synthetic_journal_state(root,**args)['portfolio']
    assert not sold.positions and len(sold.trades)==2
    assert available_cash(third,sold.cash,as_of=day3+'T07:00:00Z') < available_cash(third,sold.cash,as_of=day4+'T07:00:00Z')
    assert state.cash.initial_cash==100000 and not second['qualified_for_real_data']


def test_last_session_liquidates_remaining_synthetic_positions(setup,monkeypatch):
    from stock_ai.backtest.forward_journal_synthetic import summarize_synthetic_journal
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True)
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    prior=previous.sessions[-1]
    cal=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
        next_session=current.sessions[-1],following_session=fixture()['sessions'][63],available_at=prior+'T06:00:00Z')
    raw=json.dumps(cal).encode()
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=kwargs['current_source_blobs']
    result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g',
            calendar_raw=raw,calendar_sha256=hashlib.sha256(raw).hexdigest()))
    assert result['status']=='OBSERVED_SYNTHETIC'
    portfolio=recover_synthetic_journal_state(root,run_id='sample',plan_sha256=sha,expected_tail=result['record_hash'],
        snapshot=current,source_blobs=kwargs['current_source_blobs'])['portfolio']
    assert not portfolio.positions and len(portfolio.trades)==2
    assert all(t.reason=='period_end' and t.exit_session==current.sessions[-1] for t in portfolio.trades)
    assert not result['qualified_for_real_data']
    args=dict(run_id='sample',plan_sha256=sha,expected_tail=result['record_hash'])
    assert summarize_synthetic_journal(root,**args)['status']=='AWAITING_SYNTHETIC_CHECKPOINT'
    saved=save_synthetic_checkpoint(root,portfolio=portfolio,snapshot=current,source_blobs=kwargs['current_source_blobs'],**args)
    summary=summarize_synthetic_journal(root,checkpoint_sha256=saved['sha256'],snapshot=current,
                                        source_blobs=kwargs['current_source_blobs'],**args)
    assert summary['status']=='COMPLETED_SYNTHETIC' and summary['metrics'] is None


def test_multisession_preannounced_split_preserves_owned_value(setup,monkeypatch):
    from copy import deepcopy
    from test_swing_v3_schema import load
    root,sha,record,saved,previous,current,state,kwargs=initialized(setup,monkeypatch,empty=True,replay_mode=True,fourth_session=True)
    day1=previous.sessions[-1];day2=current.sessions[-1];day3=fixture()['sessions'][63];day4=fixture()['sessions'][64];day5=fixture()['sessions'][65]
    available=day2+'T06:00:00Z'
    basis=dict(source_id='notice',available_at=available,basis_id='ETF-X-new',symbol='1475',effective_session=day3)
    split=dict(source_id='notice',available_at=available,event_id='split-X',symbol='1475',ratio_new_per_old='10',
        market_switch_date=day3,legal_effective_date=day3,split_record_date=day3,from_basis_id='ETF-X-old',to_basis_id='ETF-X-new')
    notice_raw=json.dumps(dict(schema='stock-ai-forward-split-notice-synthetic-1',synthetic=True,split=split,unit_basis=basis)).encode()
    gate2=dict(schema='stock-ai-forward-open-gate-synthetic-1',synthetic=True,target_session=day3,available_at=available,
        rules=[dict(symbol=s,start=day3,end=day3,lot=1,tick_table='etf_one_unit',source_id='g2',available_at=available) for s in previous.symbols],
        bands=[dict(symbol=s,lower='1',upper='1000') for s in previous.symbols],
        actions=[dict(symbol=s,known_action=(s=='1475')) for s in previous.symbols])
    gate2_raw=json.dumps(gate2).encode()
    available3=day3+'T06:00:00Z'
    gate3=dict(schema='stock-ai-forward-open-gate-synthetic-1',synthetic=True,target_session=day4,available_at=available3,
        rules=[dict(symbol=s,start=day4,end=day4,lot=1,tick_table='etf_one_unit',source_id='g3',available_at=available3) for s in previous.symbols],
        bands=[dict(symbol=s,lower='1',upper='1000') for s in previous.symbols],
        actions=[dict(symbol=s,known_action=False) for s in previous.symbols])
    gate3_raw=json.dumps(gate3).encode()
    def source(sid,raw):
        return dict(source_id=sid,origin='synthetic',locator='synthetic future fixture',sha256=hashlib.sha256(raw).hexdigest(),
                    retrieved_at=available,document_date=day2,available_at=available,availability_basis='synthetic')
    data=current.model_dump();data['sources']=tuple(data['sources'])+(source('notice',notice_raw),source('g2',gate2_raw))
    blobs=dict(kwargs['current_source_blobs'],notice=notice_raw,g2=gate2_raw);current=load(data,source_blobs=blobs)
    third_data=deepcopy(data);third_data['sessions']=tuple(third_data['sessions'])+(day3,)
    source3=dict(source_id='g3',origin='synthetic',locator='synthetic final gate',sha256=hashlib.sha256(gate3_raw).hexdigest(),
                 retrieved_at=available3,document_date=day3,available_at=available3,availability_basis='synthetic')
    third_data['sources']=tuple(third_data['sources'])+(source3,)
    third_data['unit_bases']=tuple(third_data['unit_bases'])+(basis,);third_data['splits']=(split,)
    for rule in third_data['execution_rules']:rule['end_session']=day3
    for bar in fixture()['bars']:
        if bar['session_date']==day3:
            bar=dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']])
            if bar['symbol']=='1475':bar.update(unit_basis_id='ETF-X-new',open='10',high='11',low='9',close='10')
            third_data['bars']=tuple(third_data['bars'])+(bar,)
    blobs3=dict(blobs,g3=gate3_raw)
    third_data['evaluation_end_session']=day3;third=load(third_data,source_blobs=blobs3)
    monkeypatch.setattr('stock_ai.backtest.forward_decision_synthetic.signal',
        lambda h,s:(h[-1]['bar_date']==day1,h[-1]['close']-1,0))
    def cal(prior,target,following):
        value=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,next_session=target,
                   following_session=following,available_at=prior+'T06:00:00Z')
        raw=json.dumps(value).encode();return raw,hashlib.sha256(raw).hexdigest()
    raw,cal_sha=cal(day1,day2,day3)
    trans=transition(previous,current);trans['previous_source_blobs']=kwargs['previous_source_blobs'];trans['current_source_blobs']=blobs
    first=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=record['record_hash'],
        observation=observation(current),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=saved['sha256'],replay_gate=dict(gate_raw=kwargs['gate_raw'],gate_source_id='g',
            calendar_raw=raw,calendar_sha256=cal_sha))
    assert first['status']=='OBSERVED_SYNTHETIC'
    args=dict(run_id='sample',plan_sha256=sha,expected_tail=first['record_hash'],snapshot=current,source_blobs=blobs)
    held=recover_synthetic_journal_state(root,**args)['portfolio']
    before=next(p for p in held.positions if p.symbol=='1475');checkpoint=save_synthetic_checkpoint(root,portfolio=held,**args)
    raw,cal_sha=cal(day2,day3,day4);trans=transition(current,third)
    trans['previous_source_blobs']=blobs;trans['current_source_blobs']=blobs3
    second=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=first['record_hash'],
        observation=observation(third),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=checkpoint['sha256'],replay_gate=dict(gate_raw=gate2_raw,gate_source_id='g2',
            calendar_raw=raw,calendar_sha256=cal_sha))
    assert second['status']=='OBSERVED_SYNTHETIC'
    args.update(expected_tail=second['record_hash'],snapshot=third,source_blobs=blobs3)
    adjusted=recover_synthetic_journal_state(root,**args)['portfolio']
    after=next(p for p in adjusted.positions if p.symbol=='1475')
    assert after.quantity==before.quantity*10 and after.total_cost_basis==before.total_cost_basis
    assert not adjusted.trades and adjusted.cash.sale_credits==0 and not second['qualified_for_real_data']
    checkpoint=save_synthetic_checkpoint(root,portfolio=adjusted,**args)
    fourth_data=deepcopy(third_data);fourth_data['sessions']=tuple(fourth_data['sessions'])+(day4,)
    for rule in fourth_data['execution_rules']:rule['end_session']=day4
    for bar in fixture()['bars']:
        if bar['session_date']==day4:
            bar=dict(bar,symbol={'ETF-X':'1475','ETF-Y':'1306'}[bar['symbol']])
            if bar['symbol']=='1475':bar.update(unit_basis_id='ETF-X-new',open='10',high='11',low='9',close='10')
            fourth_data['bars']=tuple(fourth_data['bars'])+(bar,)
    fourth_data['evaluation_end_session']=day4;fourth=load(fourth_data,source_blobs=blobs3)
    raw,cal_sha=cal(day3,day4,day5);trans=transition(third,fourth)
    trans['previous_source_blobs']=blobs3;trans['current_source_blobs']=blobs3
    final=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=second['record_hash'],
        observation=observation(fourth),snapshot_transition=trans,checkpoint_mode=True,replay_mode=True,
        previous_checkpoint_sha256=checkpoint['sha256'],replay_gate=dict(gate_raw=gate3_raw,gate_source_id='g3',
            calendar_raw=raw,calendar_sha256=cal_sha))
    assert final['status']=='OBSERVED_SYNTHETIC'
    args.update(expected_tail=final['record_hash'],snapshot=fourth)
    closed=recover_synthetic_journal_state(root,**args)['portfolio']
    assert not closed.positions and next(t for t in closed.trades if t.symbol=='1475').quantity==before.quantity*10
    final_checkpoint=save_synthetic_checkpoint(root,portfolio=closed,**args)
    from stock_ai.backtest.forward_report_synthetic import report_synthetic_forward
    report=report_synthetic_forward(root,checkpoint_sha256=final_checkpoint['sha256'],**args)
    assert report['metrics']['trade_count']==2 and not report['qualified_for_real_data']

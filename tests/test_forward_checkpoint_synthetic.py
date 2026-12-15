from dataclasses import replace
from decimal import Decimal
import hashlib
import json
import pytest
from stock_ai.backtest.cash_v3 import BuyRequest,attach_synthetic_next_session
from stock_ai.backtest.forward_checkpoint_synthetic import save_synthetic_checkpoint,load_synthetic_checkpoint
from stock_ai.backtest.positions_v3 import execute_buy,execute_sell,freeze_portfolio_buys,mark_close,new_portfolio,plan_exit
from test_forward_snapshot_journal import setup,prepare,transition,observation,append
from test_swing_v3_schema import BLOB,fixture


def checkpoint_fixture(setup,monkeypatch):
    root,plan_sha,(first,second,third)=prepare(setup,monkeypatch)
    observed=append(root,plan_sha,None,transition(first,second),observation(second))
    prior=first.sessions[-1];session=second.sessions[-1]
    state=new_portfolio(second,as_of=prior+'T07:00:00Z')
    state=freeze_portfolio_buys(second,state,decision_at=prior+'T07:00:00Z',target_session=session,
        requests=(BuyRequest('owned','1475',3,1,Decimal('101'),Decimal('0'),Decimal('1')),))
    state=execute_buy(second,state,order_id='owned',at=session+'T00:00:00Z',stop=Decimal('90'))
    state=mark_close(second,state,session=session)
    args=dict(run_id='sample',plan_sha256=plan_sha,expected_tail=observed['record_hash'],
              snapshot=second,source_blobs={'s':BLOB})
    return root,args,state,third


def test_checkpoint_restores_owned_positions_and_rejects_overwrite(setup,monkeypatch):
    root,args,state,_=checkpoint_fixture(setup,monkeypatch)
    saved=save_synthetic_checkpoint(root,portfolio=state,**args)
    restored=load_synthetic_checkpoint(root,checkpoint_sha256=saved['sha256'],**args)
    assert restored['portfolio']==state and not restored['qualified_for_real_data']
    assert restored['orders_sent']==restored['pnl_runs']==0
    with pytest.raises(FileExistsError):save_synthetic_checkpoint(root,portfolio=state,**args)


def test_checkpoint_rejects_unanchored_or_corrupted_state(setup,monkeypatch):
    root,args,state,_=checkpoint_fixture(setup,monkeypatch)
    fake=replace(state,positions=(replace(state.positions[0],quantity=300),))
    with pytest.raises(ValueError,match='position.*mismatch'):
        save_synthetic_checkpoint(root,portfolio=fake,**args)
    saved=save_synthetic_checkpoint(root,portfolio=state,**args)
    with pytest.raises(ValueError,match='SHA'):
        load_synthetic_checkpoint(root,checkpoint_sha256='0'*64,**args)
    path=root/saved['path'];path.write_text(path.read_text()+' ')
    with pytest.raises(ValueError,match='SHA'):
        load_synthetic_checkpoint(root,checkpoint_sha256=saved['sha256'],**args)


def test_checkpoint_does_not_restore_after_journal_advances(setup,monkeypatch):
    root,args,state,next_snapshot=checkpoint_fixture(setup,monkeypatch)
    saved=save_synthetic_checkpoint(root,portfolio=state,**args)
    next_record=append(root,args['plan_sha256'],args['expected_tail'],transition(args['snapshot'],next_snapshot),observation(next_snapshot))
    assert next_record['status']=='OBSERVED_SYNTHETIC'
    with pytest.raises(ValueError,match='tail'):
        load_synthetic_checkpoint(root,checkpoint_sha256=saved['sha256'],**args)


def test_checkpoint_rejects_wrong_initial_funds_and_missing_source(setup,monkeypatch):
    root,args,state,_=checkpoint_fixture(setup,monkeypatch)
    fake=replace(state,cash=replace(state.cash,initial_cash=Decimal('100001')))
    with pytest.raises(ValueError,match='portfolio required'):
        save_synthetic_checkpoint(root,portfolio=fake,**args)
    bad=dict(args,source_blobs={})
    with pytest.raises(ValueError,match='SHA'):
        save_synthetic_checkpoint(root,portfolio=state,**bad)


def test_restored_position_can_replay_next_session_without_invented_price(setup,monkeypatch):
    from stock_ai.backtest.forward_portfolio_synthetic import roll_synthetic_portfolio
    from stock_ai.backtest.entitlement_v3 import _snapshot_hash
    root,args,state,next_snapshot=checkpoint_fixture(setup,monkeypatch)
    saved=save_synthetic_checkpoint(root,portfolio=state,**args)
    restored=load_synthetic_checkpoint(root,checkpoint_sha256=saved['sha256'],**args)['portfolio']
    previous=args['snapshot'];prior=previous.sessions[-1];target=next_snapshot.sessions[-1]
    calendar=dict(schema='stock-ai-synthetic-next-session-2',synthetic=True,prior_session=prior,
        next_session=target,following_session=fixture()['sessions'][63],available_at=prior+'T06:30:00Z')
    raw=json.dumps(calendar).encode()
    cash=attach_synthetic_next_session(previous,restored.cash,calendar_raw=raw,calendar_sha256=hashlib.sha256(raw).hexdigest())
    prepared=plan_exit(previous,replace(restored,cash=cash),sell_id='exit',position_id='owned',
        decision_at=prior+'T07:00:00Z',target_session=target,impact_bps=Decimal('0'),fee=Decimal('1'),reason='synthetic')
    rebound=roll_synthetic_portfolio(previous,next_snapshot,prepared,expected_previous_sha256=_snapshot_hash(previous),
        previous_source_blobs={'s':BLOB},current_source_blobs={'s':BLOB})['portfolio']
    sold=execute_sell(next_snapshot,rebound,sell_id='exit',at=target+'T00:00:00Z')
    assert sold.trades[0].net_proceeds==Decimal('299') and sold.cash.sale_credits==Decimal('299')
    assert restored.positions==state.positions and not restored.trades

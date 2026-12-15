"""Synthetic-only gated engine; no real-market source or orders."""
from copy import deepcopy
from decimal import Decimal
import pytest
from stock_ai.backtest.swing_v4_gated import run_swing_v4_gated
from test_swing_v3_schema import fixture,load,BLOB,AS_OF,with_events


def setup():
    data=fixture()
    # Use the actual fixed candidate identifiers on synthetic prices.
    for old,new in [('ETF-X','1475'),('ETF-Y','1306')]:
        data['symbols']=[new if s==old else s for s in data['symbols']]
        for key in ('bars','lots','unit_bases','execution_rules'):
            for row in data[key]:
                if row['symbol']==old:row['symbol']=new
    snapshot=load(data);days=list(snapshot.sessions);targets=days[60:]
    rules={symbol:[dict(symbol=symbol,start=targets[0],end=targets[-1],lot=1,
                         tick_table='etf_one_unit',source_id='synthetic',available_at='2025-01-01T00:00:00Z')]
           for symbol in snapshot.symbols}
    bands={(s,d):('1','1000') for s in snapshot.symbols for d in targets}
    actions={(s,d):False for s in snapshot.symbols for d in targets}
    return snapshot,rules,bands,actions


def run(snapshot,rules,bands,actions):
    return run_swing_v4_gated(snapshot,as_of=AS_OF,source_blobs={'s':BLOB},strategy='hold',
                              priority=snapshot.symbols,gate_rules=rules,daily_bands=bands,action_states=actions)


def test_valid_synthetic_orders_reach_engine():
    snap,rules,bands,actions=setup();r=run(snap,rules,bands,actions)
    assert r['complete'] and r['portfolio'].entries and not r['qualified_for_real_data']


def distribution_fixture():
    def rename(value):
        if isinstance(value,dict):return {k:rename(v) for k,v in value.items()}
        if isinstance(value,list):return [rename(v) for v in value]
        if isinstance(value,str):return value.replace('ETF-X','1475').replace('ETF-Y','1306')
        return value
    data=rename(with_events());split_day=data['sessions'][61]
    for bar in data['bars']:
        if bar['symbol']=='1475' and bar['session_date']>=split_day:
            bar.update(open='10',high='10',low='10',close='10')
    return load(data)


def test_synthetic_scheduled_distribution_follows_owned_rights_without_account_receipt():
    from stock_ai.backtest.cash_v3 import SYNTHETIC_SCHEDULED_DISTRIBUTION
    from stock_ai.backtest.evaluation_v3 import evaluate_v3
    snapshot=distribution_fixture();_,rules,bands,actions=setup()
    args=dict(as_of=AS_OF,source_blobs={'s':BLOB},strategy='hold',priority=snapshot.symbols,
              gate_rules=rules,daily_bands=bands,action_states=actions)
    baseline=run_swing_v4_gated(snapshot,**args)
    paid=run_swing_v4_gated(snapshot,synthetic_distribution_assumption=SYNTHETIC_SCHEDULED_DISTRIBUTION,**args)
    assert paid['complete'] and paid['synthetic_distribution_assumption']==SYNTHETIC_SCHEDULED_DISTRIBUTION
    assert paid['portfolio'].cash.distribution_credits>0 and paid['curve'][-1]['receivable']==0
    assert [p['equity'] for p in paid['curve']]==[p['equity'] for p in baseline['curve']]
    assert evaluate_v3(snapshot,paid,as_of=AS_OF)['reconciliation']=='passed'
    assert not paid['qualified_for_real_data']


@pytest.mark.parametrize('strategy',['A','B','C'])
def test_active_strategy_freezes_first_session_order_before_open(monkeypatch,strategy):
    snap,rules,bands,actions=setup();first=snap.evaluation_start_session
    previous=snap.sessions[snap.sessions.index(first)-1]
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.signal',lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    result=run_swing_v4_gated(snap,as_of=AS_OF,source_blobs={'s':BLOB},strategy=strategy,priority=snap.symbols,
                             gate_rules=rules,daily_bands=bands,action_states=actions)
    orders=[r for r in result['portfolio'].cash.reservations if r.target_session==first]
    assert orders and all(r.decision_at==previous+'T07:00:00Z' for r in orders)
    assert any(entry.entry_session==first for entry in result['portfolio'].entries)


@pytest.mark.parametrize('broken',['missing_rule','missing_band','unknown_action','lot_change','unavailable_rule','different_tick'])
def test_unverified_or_conflicting_order_never_returns_profit(broken):
    snap,rules,bands,actions=setup();day=snap.evaluation_start_session;symbol='1475'
    if broken=='missing_rule':rules[symbol]=[]
    elif broken=='missing_band':bands.pop((symbol,day))
    elif broken=='unknown_action':actions.pop((symbol,day))
    elif broken=='lot_change':rules[symbol][0]['lot']=100
    elif broken=='unavailable_rule':rules[symbol][0]['available_at']='2025-12-31T00:00:00Z'
    elif broken=='different_tick':rules[symbol][0]['tick_table']='topix500'
    with pytest.raises(ValueError,match='order gate blocked'):run(snap,rules,bands,actions)


def test_no_live_snapshot_can_be_used():
    snap,rules,bands,actions=setup()
    data=snap.model_dump();data['synthetic']=False
    with pytest.raises(ValueError):run_swing_v4_gated(data,as_of=AS_OF,source_blobs={'s':BLOB},strategy='hold',priority=['1475','1306'],gate_rules=rules,daily_bands=bands,action_states=actions)


def test_blocked_order_never_calls_fill_or_returns_metrics(monkeypatch):
    snap,rules,bands,actions=setup();bands.clear();calls=[]
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.execute_buy',lambda *a,**k:calls.append('fill'))
    with pytest.raises(ValueError,match='order gate blocked'):run(snap,rules,bands,actions)
    assert calls==[]


def test_known_action_prevents_order_without_assuming_a_fill(monkeypatch):
    snap,rules,bands,actions=setup();target=snap.evaluation_start_session
    actions[('1475',target)]=True
    with pytest.raises(ValueError,match='order gate blocked'):
        run(snap,rules,bands,actions)


def test_late_rule_does_not_use_next_open_data():
    snap,rules,bands,actions=setup();rules['1475'][0]['available_at']=snap.evaluation_start_session+'T00:00:00Z'
    with pytest.raises(ValueError,match='order gate blocked'):
        run(snap,rules,bands,actions)


def test_terminal_missing_band_stops_before_cash_credit(monkeypatch):
    snap,rules,bands,actions=setup();bands.pop(('1475',snap.evaluation_end_session));called=[]
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.liquidate_terminal',lambda *a,**k:called.append(True))
    with pytest.raises(ValueError,match='terminal gate blocked'):run(snap,rules,bands,actions)
    assert called==[]


def test_terminal_untradeable_lot_stops_before_cash_credit(monkeypatch):
    snap,rules,bands,actions=setup();end=snap.evaluation_end_session
    rules['1475'][0]['end']=snap.sessions[-2]
    rules['1475'].append(dict(symbol='1475',start=end,end=end,lot=1000,tick_table='etf_one_unit',source_id='synthetic',available_at='2025-01-01T00:00:00Z'))
    called=[];monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.liquidate_terminal',lambda *a,**k:called.append(True))
    with pytest.raises(ValueError,match='terminal gate blocked'):run(snap,rules,bands,actions)
    assert called==[]


def test_prior_close_exit_missing_band_stops_before_sell(monkeypatch):
    snap,rules,bands,actions=setup();called=[]
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.signal',lambda h,s:(True,h[-1]['close']-1,h[-1]['close']+1))
    target=snap.sessions[snap.sessions.index(snap.evaluation_start_session)+1]
    bands.pop(('1475',target));bands.pop(('1306',target))
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.execute_sell',lambda *a,**k:called.append(True))
    with pytest.raises(ValueError,match='sell gate blocked'):
        run_swing_v4_gated(snap,as_of=AS_OF,source_blobs={'s':BLOB},strategy='A',priority=snap.symbols,
                           gate_rules=rules,daily_bands=bands,action_states=actions)
    assert called==[]


def test_terminal_reference_price_outside_band_stops():
    snap,rules,bands,actions=setup();bands[('1475',snap.evaluation_end_session)]=('1','99')
    with pytest.raises(ValueError,match='terminal gate blocked'):run(snap,rules,bands,actions)


def _with_fixed_session_prices(snapshot, symbol, prices_by_day):
    data=snapshot.model_dump()
    for bar in data['bars']:
        if bar['symbol']==symbol and bar['session_date'] in prices_by_day:
            value=prices_by_day[bar['session_date']]
            for key in ('open','high','low','close'):bar[key]=value
    return load(data)


@pytest.mark.parametrize('opening,filled',[('50',True),('200',False)])
def test_first_session_gap_cannot_change_prefrozen_strategy_order(monkeypatch,opening,filled):
    snap,rules,bands,actions=setup();first=snap.evaluation_start_session
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.signal',lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    def active_run(snapshot):
        return run_swing_v4_gated(snapshot,as_of=AS_OF,source_blobs={'s':BLOB},strategy='A',
            priority=snapshot.symbols,gate_rules=rules,daily_bands=bands,action_states=actions)
    baseline=active_run(snap)
    changed=active_run(_with_fixed_session_prices(snap,'1475',{first:opening}))
    def first_order(result):
        return next(r for r in result['portfolio'].cash.reservations if r.request.symbol=='1475' and r.target_session==first)
    before,after=first_order(baseline),first_order(changed)
    assert (before.request.quantity,before.request.limit,before.decision_at)==(after.request.quantity,after.request.limit,after.decision_at)
    assert (after.status=='filled') is filled


def test_two_symbol_orders_are_frozen_before_downward_gap():
    snap,rules,bands,actions=setup();target=snap.evaluation_start_session
    baseline=run(snap,rules,bands,actions)
    gapped=_with_fixed_session_prices(snap,'1475',{target:'50'})
    changed=run(gapped,rules,bands,actions)
    def frozen(result):
        return [(r.request.symbol,r.request.quantity,r.request.limit,r.allocations)
                for r in result['portfolio'].cash.reservations if r.target_session==target]
    assert frozen(baseline)==frozen(changed)
    assert {x[0] for x in frozen(changed)}=={'1475','1306'}
    assert any(p.symbol=='1475' and p.entry_session==target for p in changed['portfolio'].entries)
    assert all(x['cash']>=0 and x['positions']<=3 for x in changed['curve'])


def test_upward_gap_above_frozen_limit_never_creates_position():
    snap,rules,bands,actions=setup();target=snap.evaluation_start_session
    gapped=_with_fixed_session_prices(snap,'1475',{target:'200'})
    result=run(gapped,rules,bands,actions)
    reservation=next(r for r in result['portfolio'].cash.reservations if r.request.symbol=='1475')
    assert reservation.status!='filled'
    assert all(p.symbol!='1475' for p in result['portfolio'].entries)
    assert all(t.symbol!='1475' for t in result['portfolio'].trades)
    assert not result['qualified_for_real_data']


@pytest.mark.parametrize('opening,band,reason',[
    ('100.5',('1','1000'),'price_not_on_tick'),
    ('110',('1','105'),'price_outside_daily_band'),
])
def test_invalid_opening_price_is_rejected_before_buy(monkeypatch,opening,band,reason):
    snap,rules,bands,actions=setup();target=snap.evaluation_start_session
    bands[('1475',target)]=band
    snap=_with_fixed_session_prices(snap,'1475',{target:opening})
    from stock_ai.backtest import swing_v4_gated as module
    original=module.execute_buy;calls=[]
    def tracked(*args,**kwargs):
        calls.append(kwargs['order_id'])
        return original(*args,**kwargs)
    monkeypatch.setattr(module,'execute_buy',tracked)
    with pytest.raises(module.SyntheticGateBlocked,match=reason):run(snap,rules,bands,actions)
    assert f'{target}:1475' not in calls


def test_invalid_second_opening_blocks_all_same_session_buys(monkeypatch):
    snap,rules,bands,actions=setup();target=snap.evaluation_start_session
    snap=_with_fixed_session_prices(snap,'1306',{target:'100.5'})
    from stock_ai.backtest import swing_v4_gated as module
    calls=[]
    monkeypatch.setattr(module,'execute_buy',lambda *a,**k:calls.append(k['order_id']))
    with pytest.raises(module.SyntheticGateBlocked,match='price_not_on_tick'):
        run(snap,rules,bands,actions)
    assert calls==[]


def test_simultaneous_reservations_never_reuse_cash():
    from stock_ai.backtest.swing import SwingConfig
    snap,rules,bands,actions=setup()
    result=run_swing_v4_gated(snap,as_of=AS_OF,source_blobs={'s':BLOB},strategy='hold',
        priority=snap.symbols,gate_rules=rules,daily_bands=bands,action_states=actions,
        config=SwingConfig(max_position_ratio=1))
    first=[r for r in result['portfolio'].cash.reservations if r.target_session==snap.evaluation_start_session]
    assert len(first)==2 and sum(amount for r in first for _,amount in r.allocations)<=Decimal('100000')
    assert all(x['cash']>=0 and x['positions']<=3 for x in result['curve'])


def test_close_stop_exits_next_open_and_gap_can_exceed_budget(monkeypatch):
    snap,rules,bands,actions=setup();start=snap.sessions.index(snap.evaluation_start_session)
    prices={day:('50' if i==start+1 else '25') for i,day in enumerate(snap.sessions) if i>=start+1}
    gapped=_with_fixed_session_prices(snap,'1475',prices)
    monkeypatch.setattr('stock_ai.backtest.swing_v4_gated.signal',lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    result=run_swing_v4_gated(gapped,as_of=AS_OF,source_blobs={'s':BLOB},strategy='A',priority=snap.symbols,
        gate_rules=rules,daily_bands=bands,action_states=actions)
    trade=next(t for t in result['portfolio'].trades if t.symbol=='1475')
    assert trade.decision_at[:10]==snap.sessions[start+1] and trade.exit_session==snap.sessions[start+2]
    assert trade.price_pnl < -100 and not result['qualified_for_real_data']


def test_known_next_session_lot_change_blocks_purchase_without_profit():
    snap,rules,bands,actions=setup();target=snap.evaluation_start_session;data=snap.model_dump()
    data['lots']=list(data['lots'])+[dict(symbol='1475',effective_session=target,size=10,
                                         source_id='s',available_at='2025-01-01T00:00:00Z')]
    changed=load(data);result=run(changed,rules,bands,actions)
    assert any(r['symbol']=='1475' and r['reason']=='known_next_session_action' for r in result['rejections'])
    assert all(p.symbol!='1475' for p in result['portfolio'].entries)
    assert all(t.symbol!='1475' for t in result['portfolio'].trades)

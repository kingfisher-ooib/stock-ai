from fractions import Fraction
import pytest
from stock_ai.backtest.execution_cost_check import check_buy_cost


def value(d):return Fraction(d['numerator'],d['denominator'])


def test_fee_and_impact_counted_once():
    r=check_buy_cost(reference_price='1000',spread_bps='6',slippage_bps='2',fee_yen='3',quantity=10,limit_price='1001',reserved_cash='10008',assumption_id='fixture')
    assert value(r['model_price'])==Fraction('1000.5')
    assert value(r['impact_cost'])==5 and value(r['total_cash'])==10008
    assert r['order_shape_feasible'] and r['actual_allocation']=='unconfirmed'
    assert not r['qualified_for_real_data']


def test_cash_and_limit_rejections():
    r=check_buy_cost(reference_price='1000',spread_bps=6,slippage_bps=2,fee_yen=3,quantity=10,limit_price='1000',reserved_cash='10007',assumption_id='fixture')
    assert r['reasons']==['model_price_exceeds_limit','required_cash_exceeds_reservation']


@pytest.mark.parametrize('key,val',[('quantity',True),('quantity',0),('spread_bps','NaN'),('slippage_bps',-1),('fee_yen',True),('assumption_id','')])
def test_invalid_inputs(key,val):
    values=dict(reference_price=100,spread_bps=6,slippage_bps=2,fee_yen=0,quantity=1,limit_price=101,reserved_cash=101,assumption_id='synthetic')
    values[key]=val
    with pytest.raises(ValueError):check_buy_cost(**values)


def test_round_trip_cost_and_terminal_proceeds_once():
    from stock_ai.backtest.execution_cost_check import check_sell_cost
    buy=check_buy_cost(reference_price='1000',spread_bps=6,slippage_bps=2,fee_yen=3,quantity=10,limit_price=1001,reserved_cash=10008,assumption_id='fixture')
    sell=check_sell_cost(reference_price='1000',spread_bps=6,slippage_bps=2,fee_yen=3,quantity=10,owned_quantity=10,lot=10,assumption_id='fixture',execution_point='predeclared_terminal_close')
    assert value(sell['model_price'])==Fraction('999.5')
    assert value(sell['net_proceeds'])==9992
    assert value(sell['net_proceeds'])-value(buy['total_cash'])==-16
    assert sell['actual_allocation']=='unconfirmed' and not sell['qualified_for_real_data']


def test_sell_does_not_create_proceeds_for_unowned_or_invalid_order():
    from stock_ai.backtest.execution_cost_check import check_sell_cost
    r=check_sell_cost(reference_price=100,spread_bps=0,slippage_bps=0,fee_yen=1000,quantity=3,owned_quantity=2,lot=2,limit_price=101,assumption_id='fixture')
    assert r['reasons']==['quantity_exceeds_owned','quantity_not_lot_multiple','model_price_below_limit','fee_exceeds_proceeds']
    assert not r['order_shape_feasible']


@pytest.mark.parametrize('point',['same_close','intraday_stop',''])
def test_unapproved_sell_timing_rejected(point):
    from stock_ai.backtest.execution_cost_check import check_sell_cost
    with pytest.raises(ValueError):check_sell_cost(reference_price=100,spread_bps=0,slippage_bps=0,fee_yen=0,quantity=1,owned_quantity=1,lot=1,assumption_id='fixture',execution_point=point)


def test_extreme_impact_rejected_on_both_sides():
    from stock_ai.backtest.execution_cost_check import check_sell_cost
    with pytest.raises(ValueError,match='impact'):check_buy_cost(reference_price=100,spread_bps=20000,slippage_bps=0,fee_yen=0,quantity=1,limit_price=200,reserved_cash=200,assumption_id='fixture')
    with pytest.raises(ValueError,match='impact'):check_sell_cost(reference_price=100,spread_bps=0,slippage_bps=10000,fee_yen=0,quantity=1,owned_quantity=1,lot=1,assumption_id='fixture')


def test_cost_check_agrees_with_existing_synthetic_terminal_ledger():
    from test_swing_v3 import run
    from stock_ai.backtest.execution_cost_check import check_sell_cost
    result=run(strategy='hold')
    entry=result['portfolio'].entries[0]
    trade=next(t for t in result['portfolio'].trades if t.position_id==entry.position_id)
    assert trade.reason=='period_end'
    bar=next(b for b in result['snapshot'].bars if b.symbol==trade.symbol and b.session_date==trade.exit_session) if 'snapshot' in result else None
    from test_swing_v3_schema import load,fixture
    if bar is None:
        snapshot=load(fixture())
        bar=next(b for b in snapshot.bars if b.symbol==trade.symbol and b.session_date==trade.exit_session)
    check=check_sell_cost(reference_price=bar.close,spread_bps=6,slippage_bps=2,fee_yen=trade.exit_fee,
        quantity=trade.quantity,owned_quantity=trade.quantity,lot=1,assumption_id='synthetic',execution_point='predeclared_terminal_close')
    assert value(check['model_price'])==Fraction(trade.exit_price)
    assert value(check['net_proceeds'])==Fraction(trade.net_proceeds)


def test_entry_and_gap_exit_match_synthetic_engine(monkeypatch):
    monkeypatch.setattr('stock_ai.backtest.swing_v3.signal', lambda h,s:(True,h[-1]['close']-1,h[-1]['close']-2))
    from decimal import Decimal
    from test_swing_v3 import run
    from test_swing_v3_schema import fixture,load
    from stock_ai.backtest.execution_cost_check import check_sell_cost
    data=fixture();days=data['sessions']
    for bar in data['bars']:
        if bar['symbol']=='ETF-X' and bar['session_date']>=days[61]:
            factor=Decimal('0.5') if bar['session_date']==days[61] else Decimal('0.25')
            for key in ('open','high','low','close'):
                bar[key]=str(Decimal(bar[key])*factor)
    result=run(data);snap=load(data)
    entry=next(e for e in result['portfolio'].entries if e.symbol=='ETF-X')
    trade=next(t for t in result['portfolio'].trades if t.position_id==entry.position_id)
    reservation=next(r for r in result['portfolio'].cash.reservations if r.request.order_id==entry.position_id)
    inbar=next(b for b in snap.bars if b.symbol==entry.symbol and b.session_date==entry.entry_session)
    outbar=next(b for b in snap.bars if b.symbol==trade.symbol and b.session_date==trade.exit_session)
    buy=check_buy_cost(reference_price=inbar.open,spread_bps=6,slippage_bps=2,fee_yen=reservation.request.fee,
                       quantity=entry.quantity,limit_price=reservation.request.limit,
                       reserved_cash=sum(amount for _,amount in reservation.allocations),assumption_id='synthetic')
    sell=check_sell_cost(reference_price=outbar.open,spread_bps=6,slippage_bps=2,fee_yen=trade.exit_fee,
                         quantity=trade.quantity,owned_quantity=trade.quantity,lot=1,assumption_id='synthetic')
    assert buy['order_shape_feasible'] and sell['order_shape_feasible']
    assert value(buy['total_cash'])==Fraction(entry.total_cost_basis)
    assert value(sell['net_proceeds'])==Fraction(trade.net_proceeds)
    assert value(sell['net_proceeds'])-value(buy['total_cash'])==Fraction(trade.price_pnl)<-100
    assert buy['actual_allocation']==sell['actual_allocation']=='unconfirmed'


def test_declared_scenario_does_not_prove_cost_or_fill():
    from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption
    r=audit_execution_cost_assumption(assumption_id='primary',spread_bps=6,slippage_bps=2,fee_yen=0,
                                     evidence_ids=['broker_document'],fee_status='documented_assumption',
                                     execution_evidence_status='conditional_assumption')
    assert r['status']=='BLOCKED' and not r['realized_cost_verified'] and not r['qualified_for_real_data']
    assert r['actual_allocation']=='unconfirmed'
    assert r['reasons']==['source_meaning_and_historical_application_not_audited']


def test_missing_sources_and_fee_are_explained():
    from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption
    r=audit_execution_cost_assumption(assumption_id='primary',spread_bps=6,slippage_bps=2,fee_yen=0,
                                     evidence_ids=[],fee_status='unconfirmed',execution_evidence_status='unconfirmed')
    assert r['reasons'][:3]==['no_source_references','broker_fee_conditions_unconfirmed','execution_feasibility_unconfirmed']


@pytest.mark.parametrize('field,value',[('fee_status','verified'),('execution_evidence_status','filled'),
    ('evidence_ids',['a','a']),('evidence_ids',['']),('spread_bps',True),('assumption_id','')])
def test_scenario_cannot_promote_itself(field,value):
    from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption
    kwargs=dict(assumption_id='a',spread_bps=6,slippage_bps=2,fee_yen=0,evidence_ids=['s'],
                fee_status='documented_assumption',execution_evidence_status='conditional_assumption')
    kwargs[field]=value
    with pytest.raises(ValueError):audit_execution_cost_assumption(**kwargs)


def test_scope_gate_rejects_real_or_forged_cost_certification():
    from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption,enforce_cost_scope
    audit=audit_execution_cost_assumption(assumption_id='fixture',spread_bps=6,slippage_bps=2,fee_yen=0,
        evidence_ids=['fixture'],fee_status='unconfirmed',execution_evidence_status='unconfirmed')
    config=dict(spread_bps=6,slippage_bps=2,fee_per_side=0)
    assert enforce_cost_scope(synthetic=True,cost_config=config,cost_audit=audit)['scope']=='synthetic_rehearsal'
    with pytest.raises(ValueError,match='real market'):enforce_cost_scope(synthetic=False,cost_config=config,cost_audit=audit)
    audit['realized_cost_verified']=True
    with pytest.raises(ValueError):enforce_cost_scope(synthetic=True,cost_config=config,cost_audit=audit)


@pytest.mark.parametrize('field,changed',[('spread_bps',7),('slippage_bps',3),('fee_per_side',1)])
def test_scope_gate_rejects_costs_different_from_audit(field,changed):
    from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption,enforce_cost_scope
    audit=audit_execution_cost_assumption(assumption_id='fixture',spread_bps=6,slippage_bps=2,fee_yen=0,
        evidence_ids=['fixture'],fee_status='unconfirmed',execution_evidence_status='unconfirmed')
    config=dict(spread_bps='6.0',slippage_bps='2.00',fee_per_side='0')
    assert enforce_cost_scope(synthetic=True,cost_config=config,cost_audit=audit)['scope']=='synthetic_rehearsal'
    config[field]=changed
    with pytest.raises(ValueError,match='does not match'):
        enforce_cost_scope(synthetic=True,cost_config=config,cost_audit=audit)


def test_scope_gate_rejects_audit_without_cost_values():
    from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption,enforce_cost_scope
    audit=audit_execution_cost_assumption(assumption_id='fixture',spread_bps=6,slippage_bps=2,fee_yen=0,
        evidence_ids=['fixture'],fee_status='unconfirmed',execution_evidence_status='unconfirmed')
    del audit['cost_config']
    with pytest.raises(ValueError,match='does not match'):
        enforce_cost_scope(synthetic=True,cost_config=dict(spread_bps=6,slippage_bps=2,fee_per_side=0),cost_audit=audit)


def test_registered_cost_profiles_are_bound_to_all_fixed_comparison_slots():
    from pathlib import Path
    from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption,bind_registered_cost_profiles
    raw=Path('config/swing.yaml').read_bytes()
    audit=audit_execution_cost_assumption(assumption_id='registered_primary_cost_assumption',
        spread_bps=6,slippage_bps=2,fee_yen=0,evidence_ids=[],fee_status='unconfirmed',
        execution_evidence_status='unconfirmed')
    binding=bind_registered_cost_profiles(config_raw=raw,cost_audit=audit)
    assert binding['status']=='REGISTERED_SCENARIOS_BOUND_NOT_MARKET_CERTIFIED'
    assert binding['slot_count']==450 and binding['authorized_runs']==0
    assert {p['profile']:p['impact_bps_per_side'] for p in binding['profiles']}=={
        'primary':'5','cost_zero':'0','cost_high':'10','risk_50':'5','risk_200':'5'}
    assert not binding['qualified_for_real_data'] and not binding['realized_cost_verified']
    audit['cost_config']['spread_bps']='7'
    with pytest.raises(ValueError,match='cost audit does not match'):
        bind_registered_cost_profiles(config_raw=raw,cost_audit=audit)
    with pytest.raises(ValueError,match='configuration SHA'):
        bind_registered_cost_profiles(config_raw=raw+b'\n',cost_audit=audit)


def test_cost_binding_rejects_one_altered_sensitivity_slot(monkeypatch):
    from pathlib import Path
    from stock_ai.backtest import comparison_matrix
    from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption,bind_registered_cost_profiles
    original=comparison_matrix.build_comparison_matrix
    def altered(raw):
        matrix=original(raw)
        slot=next(x for x in matrix['slots'] if x['profile']=='cost_high')
        slot['config']['slippage_bps']=3
        return matrix
    monkeypatch.setattr(comparison_matrix,'build_comparison_matrix',altered)
    audit=audit_execution_cost_assumption(assumption_id='fixture',spread_bps=6,slippage_bps=2,fee_yen=0,
        evidence_ids=[],fee_status='unconfirmed',execution_evidence_status='unconfirmed')
    with pytest.raises(ValueError,match='slot costs differ'):
        bind_registered_cost_profiles(config_raw=Path('config/swing.yaml').read_bytes(),cost_audit=audit)

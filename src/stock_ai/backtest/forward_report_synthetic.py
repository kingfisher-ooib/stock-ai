"""Cost-aware synthetic forward report; no real-data eligibility or selection."""
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from statistics import mean
import fcntl
import hashlib

from stock_ai.backtest.entitlement_v3 import _exact_decimal,_snapshot_hash
from stock_ai.backtest.evaluation_v3 import _risk,expectancy_interval
from stock_ai.backtest.fill_scenario import audit_fill_scenario
from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.backtest.forward_checkpoint_synthetic import load_synthetic_checkpoint
from stock_ai.backtest.forward_journal_synthetic import (_load_plan,_synthetic_runtime_hashes,_verified_records,
                                                         summarize_synthetic_journal)
from stock_ai.backtest.forward_open_synthetic import _equity_at
from stock_ai.backtest.swing import SwingConfig


def _stop_category(reason):
    if reason=='synthetic_risk_condition':return 'risk_condition'
    if reason in {'synthetic_corporate_event_blocked','synthetic_execution_gate_blocked'}:
        return 'execution_or_corporate_evidence'
    if reason in {'missing_or_out_of_order_session','missing_or_out_of_order_symbols',
                  'source_outside_window','decision_outside_window','source_blobs_missing_or_invalid'}:
        return 'observation_or_timing'
    return 'integrity_or_other_unresolved'


def report_synthetic_forward(root,*,run_id,plan_sha256,expected_tail,checkpoint_sha256,snapshot,source_blobs):
    """Report one fully closed synthetic replay, refusing real-data conclusions."""
    root=Path(root).resolve()
    summary=summarize_synthetic_journal(root,run_id=run_id,plan_sha256=plan_sha256,expected_tail=expected_tail,
        checkpoint_sha256=checkpoint_sha256,snapshot=snapshot,source_blobs=source_blobs)
    if summary['status']=='STOPPED':
        stopped_plan=_load_plan(root,run_id,plan_sha256)
        return dict(status='SYNTHETIC_FORWARD_STOPPED',strategy=stopped_plan['strategy'],metrics=None,
            metrics_reason='incomplete_synthetic_run',stop_reason=summary['stop_reason'],
            termination_category=_stop_category(summary['stop_reason']),decision_and_restated_equity=None,
            stop_session=stopped_plan['sessions'][summary['observed_sessions']],
            planned_sessions=summary['planned_sessions'],observed_sessions=summary['observed_sessions'],
            unobserved_sessions=summary['unobserved_sessions'],
            unobserved_session_rate=summary['unobserved_sessions']/summary['planned_sessions'],
            expired_buy_orders=None,expired_buy_orders_reason='incomplete_synthetic_run',
            unexecutable_order_count=None,unexecutable_order_count_reason='incomplete_synthetic_run',
            sample_adequacy='NOT_EVALUATED',qualified_for_real_data=False,
            statistical_edge_confirmed=False,adopted=False,actual_allocation='unconfirmed',orders_sent=0,real_pnl_runs=0)
    if summary['status']!='COMPLETED_SYNTHETIC':raise ValueError('complete synthetic replay required')
    plan=_load_plan(root,run_id,plan_sha256)
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        rows=_verified_records(store,run_id=run_id,plan_sha256=plan_sha256,sessions=plan['sessions'],expected_tail=expected_tail)
        if (not rows or rows[0].get('replay_mode') is not True
                or rows[0].get('replay_runtime_sha256')!=_synthetic_runtime_hashes()
                or any(r['status']!='OBSERVED_SYNTHETIC' or r.get('replay_mode') is not True for r in rows)
                or any('portfolio_state' not in r for r in rows[1:])):
            raise ValueError('complete pinned synthetic replay required')
        scenario=rows[0].get('scenario_definition')
        scenario_audit=audit_fill_scenario(scenario,first_decision_at=plan['sessions'][0]+'T07:00:00Z')
        if (scenario['scenario_id']!=plan['scenario_id']
                or rows[0].get('scenario_fill_model')!='synthetic_full_if_shape_and_limit'
                or scenario_audit['scenario_sha256']!=rows[0].get('scenario_sha256')):
            raise ValueError('synthetic scenario binding mismatch')
    state=load_synthetic_checkpoint(root,run_id=run_id,plan_sha256=plan_sha256,expected_tail=expected_tail,
        snapshot=snapshot,source_blobs=source_blobs,checkpoint_sha256=checkpoint_sha256)['portfolio']
    if snapshot.entitlements or snapshot.cash_evidence or state.cash.payments:
        raise ValueError('synthetic distribution reporting unsupported')
    if state.positions or state.exits or any(r.status=='pending' for r in state.cash.reservations):
        raise ValueError('synthetic portfolio not closed')
    sessions=tuple(plan['sessions']);initial=Decimal('100000')
    equities=[_equity_at(snapshot,state,d) for d in sessions]
    if equities[0]!=Fraction(initial):raise ValueError('synthetic initial session is not cash only')
    net=equities[-1]-Fraction(initial);trades=state.trades;entries={p.position_id:p for p in state.entries}
    if net!=sum((Fraction(t.price_pnl) for t in trades),Fraction(0)):
        raise ValueError('synthetic final PnL reconciliation failed')
    config=SwingConfig();impact=Fraction(str(config.spread_bps))/2+Fraction(str(config.slippage_bps));impact/=10000
    fee_total=Fraction(0);impact_total=Fraction(0)
    orders={r.request.order_id:r for r in state.cash.reservations}
    for trade in trades:
        entry=entries[trade.position_id];order=orders[trade.position_id].request
        if Fraction(order.impact_bps)/10000!=impact or order.fee!=Decimal(str(config.fee_per_side)) or trade.exit_fee!=order.fee:
            raise ValueError('synthetic cost configuration mismatch')
        b_in=next(b for b in snapshot.bars if b.symbol==entry.symbol and b.session_date==entry.entry_session)
        b_out=next(b for b in snapshot.bars if b.symbol==trade.symbol and b.session_date==trade.exit_session)
        raw_in=Fraction(Decimal(b_in.open));raw_out=Fraction(Decimal(b_out.close if trade.reason=='period_end' else b_out.open))
        if Fraction(trade.exit_price)!=raw_out*(1-impact):raise ValueError('synthetic exit cost mismatch')
        fee_total+=Fraction(order.fee)+Fraction(trade.exit_fee)
        impact_total+=raw_in*entry.quantity*impact+raw_out*trade.quantity*impact
    risk=_risk(equities,initial);values=[t.price_pnl for t in trades]
    wins=[v for v in values if v>0];losses=[v for v in values if v<0]
    ci=expectancy_interval([(t.exit_session,t.price_pnl) for t in trades],sessions)
    avg=lambda xs:float(sum(map(Fraction,xs),Fraction(0))/len(xs)) if xs else None
    utilization=[]
    for day,equity in zip(sessions,equities):
        cash=Fraction(initial)-sum((Fraction(e.total_cost_basis) for e in state.entries if e.entry_session<=day),Fraction(0))
        cash+=sum((Fraction(t.net_proceeds) for t in trades if t.exit_session<=day),Fraction(0))
        utilization.append(float((equity-cash)/equity))
    metrics=dict(net_pnl_yen=str(_exact_decimal(net)),total_return=float(net/Fraction(initial)),
        annual_return=risk['annual_return'],max_drawdown=risk['max_drawdown'],sharpe_annualized=risk['sharpe_annualized'],
        profit_factor=float(sum(map(Fraction,wins),Fraction(0))/-sum(map(Fraction,losses),Fraction(0))) if losses else None,
        win_rate=len(wins)/len(values) if values else None,average_win=avg(wins),average_loss=avg(losses),
        expectancy_yen=avg(values),expectancy_95pct=ci['interval'],trade_count=len(values),
        average_holding_days=mean(t.holding_sessions for t in trades) if trades else None,
        capital_utilization=mean(utilization),fee_cost_yen=str(_exact_decimal(fee_total)),
        impact_cost_yen=str(_exact_decimal(impact_total)),total_cost_yen=str(_exact_decimal(fee_total+impact_total)),
        worst_trade_yen=str(min(values)) if values else None,
        risk_budget_exceedances=sum(v < -Decimal(str(config.trade_risk_yen)) for v in values),
        expired_buy_orders=sum(r.status=='expired' for r in state.cash.reservations),
        unobserved_sessions=summary['unobserved_sessions'],
        unobserved_session_rate=summary['unobserved_sessions']/summary['planned_sessions'])
    reasons={}
    if not values:reasons.update(win_rate='no_trades',expectancy_yen='no_trades',average_holding_days='no_trades',worst_trade_yen='no_trades')
    if not wins:reasons['average_win']='no_winning_trades'
    if not losses:reasons.update(average_loss='no_losing_trades',profit_factor='no_losing_trades')
    if ci['reason']:reasons['expectancy_95pct']=ci['reason']
    if risk['annual_return'] is None:reasons['annual_return']='fewer_than_252_sessions'
    if risk['sharpe_annualized'] is None:reasons['sharpe_annualized']='zero_return_variance'
    return dict(status='SYNTHETIC_FORWARD_REPORT',strategy=plan['strategy'],sessions=list(sessions),metrics=metrics,
        termination_category='planned_period_complete',
        decision_and_restated_equity=[dict(session=day,decision_yen=str(_exact_decimal(value)),
            restated_yen=str(_exact_decimal(value))) for day,value in zip(sessions,equities)],
        decision_and_restatement_reason='identical_only_because_distributions_are_unsupported_and_absent',
        cash_benchmark=dict(initial_yen='100000',final_yen='100000',net_pnl_yen='0',
                            assumption='synthetic_no_interest_no_tax'),
        excess_vs_cash_yen=str(_exact_decimal(net)),
        unexecutable_order_count=None,unexecutable_order_count_reason='expired_orders_do_not_prove_infeasibility',
        unavailable_reasons=reasons,bootstrap=ci,qualified_for_real_data=False,statistical_edge_confirmed=False,
        registered_session_count=len(sessions),reconciliation_deadline=plan['reconciliation_deadline'],
        sample_adequacy=('INSUFFICIENT_TRADES' if len(trades)<30 else
                         'INSUFFICIENT_SESSIONS' if len(sessions)<10 else 'REQUIRES_UNCERTAINTY_REVIEW'),
        assumptions=dict(tax='pre_tax',risk_free_rate=0,annualization_sessions=252,
                         spread_bps=config.spread_bps,slippage_bps=config.slippage_bps,
                         fee_per_side=config.fee_per_side,fill='synthetic_assumption_not_market_evidence',
                         scenario_id=scenario['scenario_id'],scenario_sha256=scenario_audit['scenario_sha256'],
                         fill_model=rows[0]['scenario_fill_model'],
                         limitations=list(scenario['limitations'])),
        adopted=False,actual_allocation='unconfirmed',orders_sent=0,real_pnl_runs=0)


def save_synthetic_forward_report(root,*,run_id,plan_sha256,expected_tail,checkpoint_sha256,snapshot,source_blobs):
    """Persist exactly one synthetic report without replacing previous results."""
    root=Path(root).resolve()
    report=report_synthetic_forward(root,run_id=run_id,plan_sha256=plan_sha256,expected_tail=expected_tail,
        checkpoint_sha256=checkpoint_sha256,snapshot=snapshot,source_blobs=source_blobs)
    destination=(root/'data/synthetic-forward-reports'/run_id).resolve()
    if not destination.is_relative_to(root):raise ValueError('report outside workspace')
    destination.mkdir(parents=True,exist_ok=True)
    code_root=Path(__file__).resolve().parent
    sources={name:hashlib.sha256((code_root/name).read_bytes()).hexdigest()
             for name in ('forward_report_synthetic.py','evaluation_v3.py')}
    record=dict(schema='stock-ai-synthetic-forward-report-1',run_id=run_id,plan_sha256=plan_sha256,
        journal_tail=expected_tail,checkpoint_sha256=checkpoint_sha256,
        snapshot_sha256=_snapshot_hash(snapshot) if snapshot is not None else None,
        reporting_code_sha256=sources,report=report,qualified_for_real_data=False,real_pnl_runs=0)
    report_session=report['stop_session'] if report['status']=='SYNTHETIC_FORWARD_STOPPED' else snapshot.sessions[-1]
    path=destination/(report_session+'.json');_write_new(path,record)
    return dict(status='SYNTHETIC_FORWARD_REPORT_SAVED',path=str(path.relative_to(root)),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),qualified_for_real_data=False,real_pnl_runs=0)

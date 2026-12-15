"""Reconciled reporting for verified synthetic rights-continuation journals."""
import json
import hashlib
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from stock_ai.backtest.cash_v3 import cash_balance,outstanding_receivable
from stock_ai.backtest.entitlement_v3 import EntitlementBook,_exact_decimal,_snapshot_hash,value_rights
from stock_ai.backtest.experiment_v3 import _jsonable,_write_new
from stock_ai.backtest.evaluation_v3 import evaluate_v3
from stock_ai.backtest.forward_checkpoint_synthetic import _decode
from stock_ai.backtest.forward_journal_synthetic import _load_plan,_synthetic_runtime_hashes
from stock_ai.backtest.forward_rights_checkpoint_synthetic import recover_synthetic_rights_journal
from stock_ai.backtest.forward_rights_continuation_synthetic import (_replay,recover_synthetic_rights_continuation,
    recover_synthetic_rights_continuation_stop)
from stock_ai.backtest.positions_v3 import Portfolio
from stock_ai.backtest.swing import SwingConfig
from stock_ai.data.jquants_audit import _object
from dataclasses import asdict


def report_synthetic_rights_continuation(root,*,expected_continuation_tail,stopped=False,
                                        expected_previous_tail=None,**kwargs):
    """Recompute an anchored branch and reconcile its completed synthetic report.

    Any stopped, unanchored, incomplete or unresolved case is never represented
    as market performance or an adopted strategy.
    """
    if type(stopped) is not bool:raise ValueError('explicit stop flag required')
    root=Path(root).resolve();plan=_load_plan(root,kwargs['run_id'],kwargs['plan_sha256'])
    if 'initial_anchor' not in plan:raise ValueError('verified synthetic cash origin required')
    if stopped:
        stop=recover_synthetic_rights_continuation_stop(root,expected_continuation_tail=expected_continuation_tail,
            expected_previous_tail=expected_previous_tail,**kwargs)
        return dict(status='SYNTHETIC_RIGHTS_REPORT_STOPPED',reason_code=stop['reason_code'],metrics=None,
                    qualified_for_real_data=False,statistical_edge_confirmed=False,adopted=False,
                    actual_allocation='unconfirmed',orders_sent=0,real_pnl_runs=0)
    if expected_previous_tail is not None:raise ValueError('previous tail is only valid for a stop')
    recovered=recover_synthetic_rights_continuation(root,expected_continuation_tail=expected_continuation_tail,**kwargs)
    frames=_replay(root,**kwargs)
    if (not frames or not recovered['frame']['terminal'] or not recovered['frame']['initial_state_independently_verified']
            or recovered['frame']!=frames[-1]):
        raise ValueError('completed anchored synthetic continuation required')
    parent=recover_synthetic_rights_journal(root,run_id=kwargs['run_id'],plan_sha256=kwargs['plan_sha256'],
        expected_tail=kwargs['parent_tail'],snapshots=kwargs['snapshots'],initial_state=kwargs['initial_state'],
        expected_before_sha256=kwargs['expected_before_sha256'],source_blobs=kwargs['source_blobs'],
        gate_raw=kwargs.get('initial_gate_raw'),distribution_policy_raw=kwargs.get('distribution_policy_raw'))
    snapshot=kwargs['steps'][-1]['current'];state=_decode(frames[-1]['portfolio'],Portfolio)
    rights=_decode(frames[-1]['rights'],EntitlementBook);as_of=snapshot.sessions[-1]+'T07:00:00Z'
    if tuple(plan['sessions'])!=tuple(row['session'] for row in parent['result']['history'])+tuple(row['session'] for row in frames):
        raise ValueError('incomplete registered synthetic sessions')
    final=value_rights(snapshot,rights,as_of=as_of,mode='restated')
    if final.total is None:
        return dict(status='SYNTHETIC_RIGHTS_REPORT_NOT_EVALUATED',reason_code='final_entitlement_unknown',metrics=None,
                    qualified_for_real_data=False,statistical_edge_confirmed=False,adopted=False,
                    actual_allocation='unconfirmed',orders_sent=0,real_pnl_runs=0)
    amounts={(line.event_id,line.position_id):line.amount for line in final.lines}
    entries={entry.position_id:entry for entry in state.entries};trades={trade.position_id:trade for trade in state.trades}
    if entries.keys()!=trades.keys():raise ValueError('synthetic positions not closed')
    curve=[]
    for row in parent['result']['history']:
        day=row['session'];cash=Decimal(row['cash_balance']);exposure=Decimal(row['exposure'])
        receivable=Decimal(row['receivable']);equity=Decimal(row['decision_equity'])
        positions=sum(entry.entry_session<=day<trades[ident].exit_session for ident,entry in entries.items())
        curve.append(dict(session=day,cash=cash,exposure=exposure,receivable=receivable,equity=equity,positions=positions))
    for frame,step in zip(frames,kwargs['steps']):
        current=step['current'];day=frame['session'];close=day+'T07:00:00Z'
        portfolio=_decode(frame['portfolio'],Portfolio);book=_decode(frame['rights'],EntitlementBook)
        cash=cash_balance(current,portfolio.cash,as_of=close)
        receivable=outstanding_receivable(current,book,portfolio.cash,as_of=close)
        if receivable is None:raise ValueError('decision entitlement unresolved')
        exposure=sum((Fraction(p.quantity)*Fraction(Decimal(next(b.close for b in current.bars
            if b.symbol==p.symbol and b.session_date==day))) for p in portfolio.positions),Fraction(0))
        curve.append(dict(session=day,cash=cash,exposure=_exact_decimal(exposure),receivable=receivable,
            equity=_exact_decimal(Fraction(cash)+exposure+Fraction(receivable)),positions=len(portfolio.positions)))
    restated=[]
    from stock_ai.data.swing_v3_schema import instant
    for point in curve:
        close=instant(point['session']+'T07:00:00Z')
        keys={(right.event_id,right.position_id) for right in rights.rights if instant(right.captured_at)<=close}
        gross=sum((Fraction(amounts[key]) for key in keys),Fraction(0))
        paid=sum((Fraction(payment.amount) for payment in state.cash.payments if instant(payment.recorded_at)<=close),Fraction(0))
        restated.append(dict(session=point['session'],restated=True,
            equity=_exact_decimal(Fraction(point['cash'])+Fraction(point['exposure'])+gross-paid)))
    registration=json.loads((root/'data/synthetic-forward-registry'/(kwargs['run_id']+'.json')).read_bytes(),object_pairs_hook=_object)
    result=dict(synthetic=True,qualified_for_real_data=False,complete=True,status='COMPLETED_SYNTHETIC',
        portfolio=state,rights=rights,curve=tuple(curve),restated_curve=tuple(restated),
        config=asdict(SwingConfig()),terminal_policy=dict(registered_at=registration['registered_at']))
    report=evaluate_v3(snapshot,result,as_of=as_of,evaluation_sessions=plan['sessions'])
    return dict(status='SYNTHETIC_RIGHTS_REPORT',strategy=plan['strategy'],sessions=list(plan['sessions']),
        decision_curve=curve,restated_curve=restated,evaluation=report,qualified_for_real_data=False,
        cash_benchmark=dict(initial_yen='100000',final_yen='100000',net_pnl_yen='0',
                            assumption='synthetic_no_interest_no_tax'),
        excess_vs_cash_yen=report['metrics']['net_pnl_yen'],
        sample_adequacy=('INSUFFICIENT_TRADES' if report['metrics']['trade_count']<30 else
                         'INSUFFICIENT_SESSIONS' if len(plan['sessions'])<10 else 'REQUIRES_UNCERTAINTY_REVIEW'),
        statistical_edge_confirmed=False,adopted=False,actual_allocation='unconfirmed',orders_sent=0,real_pnl_runs=0)


def save_synthetic_rights_continuation_report(root,*,expected_continuation_tail,stopped=False,
                                             expected_previous_tail=None,**kwargs):
    """Save one reproducible report without replacing any existing result."""
    root=Path(root).resolve();before=_synthetic_runtime_hashes()
    report=report_synthetic_rights_continuation(root,expected_continuation_tail=expected_continuation_tail,
        stopped=stopped,expected_previous_tail=expected_previous_tail,**kwargs)
    if _synthetic_runtime_hashes()!=before:raise ValueError('synthetic runtime changed during reporting')
    destination=(root/'data/synthetic-rights-reports'/kwargs['run_id']).resolve()
    if not destination.is_relative_to(root):raise ValueError('report outside workspace')
    destination.mkdir(parents=True,exist_ok=True)
    day=kwargs['steps'][-1]['current'].sessions[-1]
    body=dict(schema='stock-ai-synthetic-rights-report-1',run_id=kwargs['run_id'],plan_sha256=kwargs['plan_sha256'],
        parent_tail=kwargs['parent_tail'],continuation_tail=expected_continuation_tail,
        final_snapshot_sha256=_snapshot_hash(kwargs['steps'][-1]['current']),runtime_sha256=before,
        report=_jsonable(report),qualified_for_real_data=False,orders_sent=0,pnl_runs=0)
    path=destination/(day+'.json');_write_new(path,body)
    return dict(status='SYNTHETIC_RIGHTS_REPORT_SAVED',path=str(path.relative_to(root)),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),qualified_for_real_data=False,orders_sent=0,pnl_runs=0)

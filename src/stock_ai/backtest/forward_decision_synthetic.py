"""Fixed A/B/C strategy decisions from prior-close synthetic snapshots only."""
import hashlib
import json
from decimal import Decimal
from fractions import Fraction
from math import isfinite
from pathlib import Path
from dataclasses import asdict
import yaml

from stock_ai.backtest.cash_v3 import BuyRequest,_sessions,attach_synthetic_next_session,available_cash
from stock_ai.backtest.forward_checkpoint_synthetic import load_synthetic_checkpoint
from stock_ai.backtest.forward_journal_synthetic import _load_plan
from stock_ai.backtest.forward_plan_synthetic import PLAN_V2_SHA256
from stock_ai.backtest.comparison_matrix import CONFIG_SHA256
from stock_ai.backtest.forward_open_synthetic import _equity_at
from stock_ai.backtest.positions_v3 import freeze_portfolio_buys,plan_exit
from stock_ai.backtest.swing import SwingConfig,signal
from stock_ai.data.jquants_audit import _object
from stock_ai.data.market_rules import tick_size
from stock_ai.data.order_shape_preflight import frozen_buy_order
from stock_ai.data.swing_v3_schema import instant
from stock_ai.data.signal_history import build_signal_history


def prepare_checkpointed_synthetic_decision(root,*,run_id,plan_sha256,expected_tail,checkpoint_sha256,
        snapshot,source_blobs,calendar_raw,calendar_sha256,gate_raw,gate_source_id):
    """Create frozen synthetic next-session instructions from a registered fixed strategy.

    This is deterministic replay, not an independently timestamped real order.
    """
    root=Path(root).resolve();plan=_load_plan(root,run_id,plan_sha256)
    if plan['strategy'] not in ('A','B','C'):raise ValueError('fixed non-AI strategy required')
    for field,path,expected in (('config_sha256','config/swing.yaml',CONFIG_SHA256),
                                ('plan_sha256','docs/multi-etf/plan-v2.md',PLAN_V2_SHA256)):
        source=(root/path).resolve()
        if (not source.is_relative_to(root) or plan[field]!=expected
                or hashlib.sha256(source.read_bytes()).hexdigest()!=expected):
            raise ValueError('fixed synthetic strategy source changed')
    settings=yaml.safe_load((root/'config/swing.yaml').read_bytes())
    if any(settings.get(k)!=v for k,v in asdict(SwingConfig()).items()):
        raise ValueError('runtime synthetic risk settings differ from fixed config')
    restored=load_synthetic_checkpoint(root,run_id=run_id,plan_sha256=plan_sha256,expected_tail=expected_tail,
        snapshot=snapshot,source_blobs=source_blobs,checkpoint_sha256=checkpoint_sha256)
    return _prepare_from_verified_state(plan,snapshot,source_blobs,restored['portfolio'],
        calendar_raw=calendar_raw,calendar_sha256=calendar_sha256,gate_raw=gate_raw,gate_source_id=gate_source_id)


def _prepare_from_verified_state(plan,snapshot,source_blobs,state,*,calendar_raw,calendar_sha256,gate_raw,
                                 gate_source_id,rights=None):
    """Prepare a decision; the caller must independently verify the state."""
    day=snapshot.sessions[-1];cutoff=instant(day+'T07:00:00Z')
    if state.exits or any(r.status=='pending' for r in state.cash.reservations):
        raise ValueError('prior pending instructions must be resolved')
    if rights is None and (snapshot.entitlements or snapshot.cash_evidence):raise ValueError('corporate rights unsupported')
    source=next((s for s in snapshot.sources if s.source_id==gate_source_id),None)
    if (not isinstance(gate_raw,bytes) or source is None or source.sha256!=hashlib.sha256(gate_raw).hexdigest()
            or source_blobs.get(gate_source_id)!=gate_raw or instant(source.retrieved_at)>cutoff
            or instant(source.available_at)>cutoff):raise ValueError('synthetic gate source unavailable')
    gate=json.loads(gate_raw,object_pairs_hook=_object)
    if (not isinstance(gate,dict) or set(gate)!={'schema','synthetic','target_session','available_at','rules','bands','actions'}
            or gate['schema']!='stock-ai-forward-open-gate-synthetic-1' or gate['synthetic'] is not True
            or not instant(source.available_at)<=instant(gate['available_at'])<=cutoff):
        raise ValueError('invalid synthetic decision gate')
    from dataclasses import replace
    state=replace(state,cash=attach_synthetic_next_session(snapshot,state.cash,calendar_raw=calendar_raw,calendar_sha256=calendar_sha256))
    sessions=list(_sessions(snapshot,state.cash));target=sessions[sessions.index(day)+1]
    if (gate['target_session']!=target or day not in plan['sessions'] or target not in plan['sessions']
            or plan['sessions'].index(day)+1!=plan['sessions'].index(target)):
        raise ValueError('target differs from registered plan')
    def index(rows,keys):
        if not isinstance(rows,list):raise ValueError('synthetic gate rows required')
        result={}
        for row in rows:
            if not isinstance(row,dict) or set(row)!=keys or row['symbol'] not in snapshot.symbols or row['symbol'] in result:
                raise ValueError('invalid synthetic gate row')
            result[row['symbol']]=row
        return result
    rules=index(gate['rules'],{'symbol','start','end','lot','tick_table','source_id','available_at'})
    bands=index(gate['bands'],{'symbol','lower','upper'});actions=index(gate['actions'],{'symbol','known_action'})
    if any(r['source_id']!=gate_source_id or r['available_at'] is None
           or not instant(source.available_at)<=instant(r['available_at'])<=cutoff for r in rules.values()):
        raise ValueError('synthetic rule unavailable')
    if any(type(v['known_action']) is not bool for v in actions.values()):raise ValueError('action state unknown')
    cfg=SwingConfig();impact=Decimal(str(cfg.spread_bps))/2+Decimal(str(cfg.slippage_bps));fee=Decimal(str(cfg.fee_per_side))
    equity=_equity_at(snapshot,state,day,rights=rights);prior_equity=_equity_at(snapshot,state,snapshot.sessions[-2],rights=rights)
    daily_stop=equity-prior_equity<=-prior_equity*Fraction(str(cfg.max_daily_loss_ratio))
    def history(symbol):
        return build_signal_history(bars=snapshot.bars,splits=snapshot.splits,symbol=symbol,decision_day=day)
    for position in tuple(state.positions):
        h=history(position.symbol);_,_,sma=signal(h,plan['strategy'])
        if (daily_stop or Decimal(str(h[-1]['close']))<=position.stop or h[-1]['close']<=sma
                or sessions.index(day)-sessions.index(position.entry_session)+1>=cfg.max_holding_days):
            if (position.symbol not in rules or position.symbol not in bands or position.symbol not in actions
                    or actions[position.symbol]['known_action']):
                raise ValueError('synthetic exit gate incomplete or blocked')
            state=plan_exit(snapshot,state,sell_id=f'exit:{day}:{position.position_id}',position_id=position.position_id,
                decision_at=day+'T07:00:00Z',target_session=target,impact_bps=impact,fee=fee,
                reason='daily_loss_prior_close' if daily_stop else 'prior_close_exit')
    requests=[];remaining=Fraction(available_cash(snapshot,state.cash,as_of=day+'T07:00:00Z'))
    if not daily_stop:
        for symbol in plan['symbols']:
            if len(state.positions)+len(requests)>=cfg.max_positions:break
            if any(p.symbol==symbol for p in state.positions):continue
            h=history(symbol);active,stop,_=signal(h,plan['strategy'])
            if not isfinite(stop):raise ValueError('nonfinite signal stop')
            stop=Decimal(str(stop));close=Decimal(str(h[-1]['close']))
            if not active or stop<=0:continue
            if symbol not in rules or symbol not in bands or symbol not in actions:raise ValueError('synthetic gate incomplete')
            if actions[symbol]['known_action']:continue
            rule=rules[symbol];lot=max((r for r in snapshot.lots if r.symbol==symbol and r.effective_session<=day),key=lambda r:r.effective_session)
            if instant(lot.available_at)>cutoff or rule['lot']!=lot.size:raise ValueError('lot unknown or changed')
            cap=close*Decimal('1.01');tick=tick_size(cap,rule['tick_table']);limit=(cap//tick)*tick
            entry=Fraction(limit)*(1+Fraction(impact)/10000);unit_risk=entry-Fraction(stop)*(1-Fraction(impact)/10000)
            if unit_risk<=0:continue
            amount=min((equity*Fraction(str(cfg.max_position_ratio))-Fraction(fee))/entry,
                       (remaining-Fraction(fee))/entry,(Fraction(str(cfg.trade_risk_yen))-2*Fraction(fee))/unit_risk)
            quantity=int(amount//lot.size)*lot.size
            if quantity<=0:continue
            band=bands[symbol]
            checked=frozen_buy_order(symbol=symbol,sessions=sessions,decision_at=day+'T07:00:00Z',target_session=target,
                prior_close=str(close),quantity=quantity,rules=[rule],lower=band['lower'],upper=band['upper'],
                corporate_action_known=actions[symbol]['known_action'])
            if checked['status']!='SHAPE_ONLY' or Decimal(checked['limit'])!=limit:
                raise ValueError('synthetic buy gate blocked')
            requests.append(BuyRequest(f'{target}:{symbol}',symbol,quantity,lot.size,limit,impact,fee,stop))
            remaining-=quantity*entry+Fraction(fee)
    state=freeze_portfolio_buys(snapshot,state,decision_at=day+'T07:00:00Z',target_session=target,requests=tuple(requests))
    return dict(status='SYNTHETIC_DECISION_PREPARED',portfolio=state,strategy=plan['strategy'],
                target_session=target,qualified_for_real_data=False,orders_sent=0,real_pnl_runs=0)


def preview_recovered_rights_decision(root,*,run_id,plan_sha256,expected_tail,snapshots,initial_state,
        expected_before_sha256,source_blobs,calendar_raw,calendar_sha256,gate_raw,gate_source_id,
        initial_gate_raw=None,distribution_policy_raw=None):
    """Recompute a rights journal and preview its next fixed synthetic decision.

    This does not append or execute the instruction; caller-provided initial
    ownership is not independently established and no live path is enabled.
    """
    from stock_ai.backtest.entitlement_v3 import EntitlementBook
    from stock_ai.backtest.forward_checkpoint_synthetic import _decode
    from stock_ai.backtest.forward_rights_checkpoint_synthetic import recover_synthetic_rights_journal
    from stock_ai.backtest.positions_v3 import Portfolio
    root=Path(root).resolve();plan=_load_plan(root,run_id,plan_sha256)
    if plan['strategy'] not in ('A','B','C'):raise ValueError('fixed non-AI strategy required')
    for field,path,expected in (('config_sha256','config/swing.yaml',CONFIG_SHA256),
                                ('plan_sha256','docs/multi-etf/plan-v2.md',PLAN_V2_SHA256)):
        source=(root/path).resolve()
        if (not source.is_relative_to(root) or plan[field]!=expected
                or hashlib.sha256(source.read_bytes()).hexdigest()!=expected):
            raise ValueError('fixed synthetic strategy source changed')
    settings=yaml.safe_load((root/'config/swing.yaml').read_bytes())
    if any(settings.get(k)!=v for k,v in asdict(SwingConfig()).items()):
        raise ValueError('runtime synthetic risk settings differ from fixed config')
    recovered=recover_synthetic_rights_journal(root,run_id=run_id,plan_sha256=plan_sha256,
        expected_tail=expected_tail,snapshots=snapshots,initial_state=initial_state,
        expected_before_sha256=expected_before_sha256,source_blobs=source_blobs,
        distribution_policy_raw=distribution_policy_raw,gate_raw=initial_gate_raw)
    state=_decode(recovered['result']['portfolio'],Portfolio)
    rights=_decode(recovered['result']['rights'],EntitlementBook)
    output=_prepare_from_verified_state(plan,snapshots[-1],source_blobs[-1],state,calendar_raw=calendar_raw,
        calendar_sha256=calendar_sha256,gate_raw=gate_raw,gate_source_id=gate_source_id,rights=rights)
    output.update(status='SYNTHETIC_RIGHTS_DECISION_PREVIEW',journal_appended=False,
                  initial_state_independently_verified=False)
    return output

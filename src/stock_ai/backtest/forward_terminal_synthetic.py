"""Predeclared final-close liquidation for a synthetic forward journal."""
import hashlib
import json
from decimal import Decimal
from stock_ai.backtest.swing import SwingConfig
from stock_ai.backtest.terminal_v3 import TerminalPolicy,_liquidate_terminal
from stock_ai.data.jquants_audit import _object
from stock_ai.data.order_shape_preflight import sell_execution_diagnostic
from stock_ai.data.swing_v3_schema import instant


def liquidate_synthetic_forward_terminal(previous,current,state,*,registered_at,planned_start,planned_end,
                                         gate_raw,gate_source_id,previous_source_blobs):
    """Use a predeclared synthetic close assumption, never certify market fills."""
    day=current.sessions[-1];prior=previous.sessions[-1];cutoff=instant(prior+'T07:00:00Z')
    if (planned_start not in previous.sessions or previous.sessions.index(planned_start)<1 or planned_start>day
            or day!=planned_end or instant(registered_at)>instant(previous.sessions[
                previous.sessions.index(planned_start)-1]+'T07:00:00Z')):
        raise ValueError('synthetic terminal policy not predeclared')
    source=next((s for s in previous.sources if s.source_id==gate_source_id),None)
    if (not isinstance(gate_raw,bytes) or source is None or source.sha256!=hashlib.sha256(gate_raw).hexdigest()
            or previous_source_blobs.get(gate_source_id)!=gate_raw or instant(source.retrieved_at)>cutoff
            or instant(source.available_at)>cutoff):raise ValueError('terminal gate source unavailable')
    gate=json.loads(gate_raw,object_pairs_hook=_object)
    if (not isinstance(gate,dict) or set(gate)!={'schema','synthetic','target_session','available_at','rules','bands','actions'}
            or gate['schema']!='stock-ai-forward-open-gate-synthetic-1' or gate['synthetic'] is not True
            or gate['target_session']!=day or not instant(source.available_at)<=instant(gate['available_at'])<=cutoff):
        raise ValueError('invalid terminal gate')
    def rows(name,fields):
        values=gate[name]
        if not isinstance(values,list):raise ValueError('terminal declarations required')
        result={}
        for row in values:
            if not isinstance(row,dict) or set(row)!=fields or row['symbol'] in result:
                raise ValueError('invalid terminal declaration')
            result[row['symbol']]=row
        return result
    rules=rows('rules',{'symbol','start','end','lot','tick_table','source_id','available_at'})
    bands=rows('bands',{'symbol','lower','upper'});actions=rows('actions',{'symbol','known_action'})
    for position in state.positions:
        symbol=position.symbol
        if symbol not in rules or symbol not in bands or symbol not in actions:raise ValueError('terminal gate incomplete')
        rule=rules[symbol];action=actions[symbol]['known_action'];band=bands[symbol]
        if (rule['source_id']!=gate_source_id or rule['available_at'] is None
                or not instant(source.available_at)<=instant(rule['available_at'])<=cutoff or type(action) is not bool):
            raise ValueError('terminal rule unavailable')
        bar=next(b for b in current.bars if b.symbol==symbol and b.session_date==day)
        check=sell_execution_diagnostic(symbol=symbol,session=day,decision_at=registered_at,
            check_at=day+'T07:00:00Z',quantity=position.quantity,owned_quantity=position.quantity,
            reference_price=bar.close,rules=[rule],lower=band['lower'],upper=band['upper'],
            action_state=action,execution_point='predeclared_terminal_close')
        if check['status']!='SHAPE_ONLY':raise ValueError('synthetic terminal gate blocked')
    cfg=SwingConfig();policy=TerminalPolicy(day,registered_at,Decimal(str(cfg.spread_bps))/2+Decimal(str(cfg.slippage_bps)),
                                          Decimal(str(cfg.fee_per_side)))
    result=_liquidate_terminal(current,state,policy,start_session=planned_start).portfolio
    return dict(status='SYNTHETIC_TERMINAL_LIQUIDATED',portfolio=result,qualified_for_real_data=False,
                actual_allocation='unconfirmed',orders_sent=0,real_pnl_runs=0)

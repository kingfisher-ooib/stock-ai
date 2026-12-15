"""Explicit synthetic cost decomposition; no inference of a market fill."""
from decimal import Decimal, InvalidOperation
from fractions import Fraction


def _number(value, *, positive=False):
    if isinstance(value,bool):raise ValueError('numeric value required')
    try:v=Decimal(str(value))
    except (InvalidOperation,ValueError):raise ValueError('numeric value required') from None
    if not v.is_finite() or v<0 or (positive and not v):raise ValueError('invalid nonnegative amount')
    return Fraction(v)


def check_buy_cost(*, reference_price, spread_bps, slippage_bps, fee_yen,
                   quantity, limit_price, reserved_cash, assumption_id):
    """Check a pre-specified simulated buy; actual allocation remains unknown."""
    if type(quantity) is not int or quantity<=0:raise ValueError('positive integer quantity required')
    if not isinstance(assumption_id,str) or not assumption_id.strip():raise ValueError('assumption required')
    ref=_number(reference_price,positive=True);spread=_number(spread_bps);slip=_number(slippage_bps)
    fee=_number(fee_yen);limit=_number(limit_price,positive=True);reserved=_number(reserved_cash)
    if spread/2+slip>=10000:raise ValueError('impact must be below 100 percent')
    impact=ref*(spread/2+slip)/10000
    model=ref+impact;total=model*quantity+fee
    reasons=[]
    if model>limit:reasons.append('model_price_exceeds_limit')
    if total>reserved:reasons.append('required_cash_exceeds_reservation')
    def fraction(v):return dict(numerator=v.numerator,denominator=v.denominator)
    return dict(reference_price=fraction(ref),model_price=fraction(model),
                impact_cost=fraction(impact*quantity),fee=fraction(fee),total_cash=fraction(total),
                cost_deducted_once=True,assumption_id=assumption_id,
                assumption_status='research_assumption_not_measured',order_shape_feasible=not reasons,
                reasons=reasons,actual_allocation='unconfirmed',qualified_for_real_data=False)


def check_sell_cost(*, reference_price, spread_bps, slippage_bps, fee_yen,
                    quantity, owned_quantity, lot, assumption_id, limit_price=None,
                    execution_point='next_open'):
    """Validate sell shape and compute proceeds without assuming any allocation."""
    if (type(quantity) is not int or quantity<=0 or type(owned_quantity) is not int
            or owned_quantity<0 or type(lot) is not int or lot<=0):
        raise ValueError('integer quantity, ownership and lot required')
    if execution_point not in ('next_open','predeclared_terminal_close'):
        raise ValueError('unsupported execution point')
    if not isinstance(assumption_id,str) or not assumption_id.strip():
        raise ValueError('assumption required')
    ref=_number(reference_price,positive=True);spread=_number(spread_bps);slip=_number(slippage_bps)
    fee=_number(fee_yen)
    if spread/2+slip>=10000:raise ValueError('impact must be below 100 percent')
    impact=ref*(spread/2+slip)/10000;model=ref-impact;proceeds=model*quantity-fee
    reasons=[]
    if quantity>owned_quantity:reasons.append('quantity_exceeds_owned')
    if quantity%lot:reasons.append('quantity_not_lot_multiple')
    if limit_price is not None and model<_number(limit_price,positive=True):reasons.append('model_price_below_limit')
    if proceeds<0:reasons.append('fee_exceeds_proceeds')
    def fraction(v):return dict(numerator=v.numerator,denominator=v.denominator)
    return dict(reference_price=fraction(ref),model_price=fraction(model),
                impact_cost=fraction(impact*quantity),fee=fraction(fee),net_proceeds=fraction(proceeds),
                cost_deducted_once=True,assumption_id=assumption_id,execution_point=execution_point,
                assumption_status='research_assumption_not_measured',order_shape_feasible=not reasons,
                reasons=reasons,actual_allocation='unconfirmed',qualified_for_real_data=False)


def audit_execution_cost_assumption(*, assumption_id, spread_bps, slippage_bps, fee_yen,
                                    evidence_ids, fee_status, execution_evidence_status):
    """Describe a preregistered scenario without claiming a real fill or fee certification."""
    if not isinstance(assumption_id,str) or not assumption_id.strip():
        raise ValueError('assumption id required')
    spread=_number(spread_bps);slip=_number(slippage_bps);_number(fee_yen)
    if spread/2+slip>=10000:raise ValueError('impact must be below 100 percent')
    if (not isinstance(evidence_ids,list) or any(not isinstance(x,str) or not x.strip() for x in evidence_ids)
            or len(set(evidence_ids))!=len(evidence_ids)):
        raise ValueError('unique evidence IDs required')
    if fee_status not in ('unconfirmed','documented_assumption'):
        raise ValueError('unsupported fee evidence declaration')
    if execution_evidence_status not in ('unconfirmed','conditional_assumption'):
        raise ValueError('unsupported execution evidence declaration')
    reasons=[]
    if not evidence_ids:reasons.append('no_source_references')
    if fee_status=='unconfirmed':reasons.append('broker_fee_conditions_unconfirmed')
    if execution_evidence_status=='unconfirmed':reasons.append('execution_feasibility_unconfirmed')
    reasons.append('source_meaning_and_historical_application_not_audited')
    return dict(assumption_id=assumption_id,evidence_ids=list(evidence_ids),fee_status=fee_status,
                cost_config=dict(spread_bps=str(spread_bps),slippage_bps=str(slippage_bps),fee_per_side=str(fee_yen)),
                execution_evidence_status=execution_evidence_status,status='BLOCKED',reasons=reasons,
                realized_cost_verified=False,actual_allocation='unconfirmed',qualified_for_real_data=False)


def enforce_cost_scope(*, synthetic, cost_config, cost_audit):
    """Allow a labelled synthetic rehearsal, never authorize real-market execution."""
    if type(synthetic) is not bool or not isinstance(cost_config,dict) or not isinstance(cost_audit,dict):
        raise ValueError('explicit scope, fixed cost config and audit required')
    required={'spread_bps','slippage_bps','fee_per_side'}
    if set(cost_config)!=required:raise ValueError('exact cost config fields required')
    spread=_number(cost_config['spread_bps']);slip=_number(cost_config['slippage_bps']);_number(cost_config['fee_per_side'])
    if spread/2+slip>=10000:raise ValueError('impact must be below 100 percent')
    if (cost_audit.get('status')!='BLOCKED' or cost_audit.get('qualified_for_real_data') is not False
            or cost_audit.get('realized_cost_verified') is not False
            or cost_audit.get('actual_allocation')!='unconfirmed'):
        raise ValueError('unqualified cost audit required')
    audited=cost_audit.get('cost_config')
    if (not isinstance(audited,dict) or set(audited)!=required
            or any(_number(audited[k])!=_number(cost_config[k]) for k in required)):
        raise ValueError('cost audit does not match fixed cost config')
    if not synthetic:raise ValueError('real market cost and execution gate remains blocked')
    return dict(scope='synthetic_rehearsal',cost_config=dict(cost_config),
                cost_evidence_status='unverified_research_assumption',qualified_for_real_data=False)


def bind_registered_cost_profiles(*,config_raw,cost_audit):
    """Bind blocked preflight diagnostics to every fixed comparison cost profile.

    This checks research settings only; it does not authenticate broker fees,
    execution quality, market data or grant an execution permit.
    """
    import yaml
    from stock_ai.backtest.comparison_matrix import build_comparison_matrix
    if not isinstance(config_raw,bytes):raise ValueError('fixed configuration bytes required')
    matrix=build_comparison_matrix(config_raw)
    config=yaml.safe_load(config_raw)
    fields=('spread_bps','slippage_bps','fee_per_side')
    primary={k:config[k] for k in fields}
    enforce_cost_scope(synthetic=True,cost_config=primary,cost_audit=cost_audit)
    expected={'primary':(_number(primary['spread_bps']),_number(primary['slippage_bps']),_number(primary['fee_per_side'])),
              'cost_zero':(Fraction(0),Fraction(0),_number(primary['fee_per_side'])),
              'cost_high':(Fraction(16),Fraction(2),_number(primary['fee_per_side']))}
    expected.update(risk_50=expected['primary'],risk_200=expected['primary'])
    profiles={k:0 for k in expected}
    for slot in matrix['slots']:
        name=slot['profile']
        if name not in expected or tuple(_number(slot['config'][k]) for k in fields)!=expected[name]:
            raise ValueError('comparison slot costs differ from registered profile')
        profiles[name]+=1
    if matrix['slot_count']!=450 or any(v!=90 for v in profiles.values()):
        raise ValueError('incomplete fixed comparison matrix')
    if [_number(x) for x in config['cost_sensitivity_bps_per_side']]!=[Fraction(0),Fraction(5),Fraction(10)]:
        raise ValueError('registered sensitivity settings mismatch')
    def display(value):
        if value.denominator!=1:raise ValueError('nonintegral registered impact')
        return str(value.numerator)
    return dict(status='REGISTERED_SCENARIOS_BOUND_NOT_MARKET_CERTIFIED',
        config_sha256=matrix['config_sha256'],slot_count=matrix['slot_count'],
        profiles=[dict(profile=name,slot_count=count,impact_bps_per_side=display(expected[name][0]/2+expected[name][1]),
                       fee_per_side=str(primary['fee_per_side'])) for name,count in profiles.items()],
        realized_cost_verified=False,qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)

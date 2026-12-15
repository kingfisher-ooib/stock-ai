"""Construct a fixed all-excluded research plan from blocked diagnostics."""
from stock_ai.backtest.comparison_matrix import build_comparison_matrix
from stock_ai.backtest.parent_registration import ParentPlan
from stock_ai.data.preflight_summary import summarize_blocked_checks


def build_blocked_parent_plan(*,config_raw,parent_id,pins,checks):
    """No caller-provided PASS is accepted; absent diagnostics remain blocked.

    All 450 slots are excluded before performance evaluation. The resulting
    plan grants no run and is not proof that exclusion is permanent.
    """
    matrix=build_comparison_matrix(config_raw)
    summary=summarize_blocked_checks(checks)
    by_symbol={r['symbol']:r for r in summary['inventory']}
    pin_ids=[p['pin_id'] for p in pins]
    if len(set(pin_ids))!=len(pin_ids):raise ValueError('unique pin IDs required')
    decisions=[]
    for slot in matrix['slots']:
        reasons=[]
        for symbol in slot['priority']:
            for finding in by_symbol[symbol]['findings']:
                text=f"{symbol}:{finding['category']}:{finding['reason_code']}"
                if len(text)>200:raise ValueError('reason exceeds registration field limit')
                reasons.append(text)
        decisions.append(dict(case_id=slot['case_id'],status='EXCLUDED',
                              excluded_symbols=list(slot['priority']),reasons=reasons,pin_ids=pin_ids))
    plan=dict(schema_version='stock-ai-parent-research-plan-1',parent_id=parent_id,
              pins=pins,decisions=decisions)
    return ParentPlan.model_validate(plan).model_dump()

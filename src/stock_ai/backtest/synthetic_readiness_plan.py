"""Bind synthetic readiness diagnostics to fixed parent slots; no market release."""
from stock_ai.backtest.comparison_matrix import build_comparison_matrix
from stock_ai.backtest.parent_registration import ParentPlan
from stock_ai.data.preflight_summary import REQUIRED
from stock_ai.data.readiness_synthetic import summarize_synthetic_readiness


def build_synthetic_readiness_parent(*,config_raw,parent_id,pins,checks,synthetic):
    """Convert only synthetic claims into the existing zero-budget parent format.

    If any fixed member is blocked, the complete comparison slot is excluded;
    a portfolio never silently replaces a candidate or changes the fixed universe.
    Parent registration and the rehearsal runner independently enforce pins and
    synthetic input. This builder does not register or execute any trial.
    """
    report=summarize_synthetic_readiness(checks=checks,synthetic=synthetic)
    matrix=build_comparison_matrix(config_raw)
    status={r['symbol']:r for r in report['inventory']}
    ids=[p['pin_id'] for p in pins]
    if len(set(ids))!=len(ids):raise ValueError('unique pin IDs required')
    decisions=[]
    for slot in matrix['slots']:
        excluded=[s for s in slot['priority'] if status[s]['status']=='EXCLUDED']
        reasons=[]
        for symbol in excluded:
            for finding in status[symbol]['findings']:
                if finding['category'] in REQUIRED and finding['status']!='PASS':
                    reason=f"{symbol}:{finding['category']}:{finding['reason_code']}"
                    if len(reason)>200:raise ValueError('reason exceeds registration field limit')
                    reasons.append(reason)
        decisions.append(dict(case_id=slot['case_id'],status='EXCLUDED' if excluded else 'PLANNED',
                              excluded_symbols=excluded,reasons=reasons,pin_ids=list(ids)))
    plan=dict(schema_version='stock-ai-parent-research-plan-1',parent_id=parent_id,
              pins=pins,decisions=decisions)
    return ParentPlan.model_validate(plan).model_dump()

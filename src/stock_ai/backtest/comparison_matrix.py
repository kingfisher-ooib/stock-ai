"""Enumerate the fixed 450 comparison slots; no registration or simulation."""
from dataclasses import asdict, replace
import hashlib
from itertools import product

from stock_ai.backtest.swing import SwingConfig
from stock_ai.data.official_inventory import CANDIDATES

CONFIG_SHA256='e56eee7a7d6978f2757717bed79e908c9ef0ed1b9b4b5f05d3488e8bce7f57b4'
PERIODS=(('development','2024-01-04','2024-12-30'),
         ('validation','2025-01-06','2025-12-30'),
         ('seen_reference','2026-01-05','2026-11-13'))
METHODS=('cash','hold','A','B','C')


def build_comparison_matrix(config_raw):
    """Require the exact preregistered config bytes, not an outcome-tuned config.

    Slot labels are not independent samples. In particular repeated cash cases
    and identical market exposures must not be pooled as independent evidence.
    This artifact has no source snapshots and grants zero execution budget.
    """
    if hashlib.sha256(config_raw).hexdigest()!=CONFIG_SHA256:
        raise ValueError('fixed configuration SHA-256 mismatch; new design version required')
    base=SwingConfig()
    profiles=(('primary',base),('cost_zero',replace(base,spread_bps=0,slippage_bps=0)),
              ('cost_high',replace(base,spread_bps=16,slippage_bps=2)),
              ('risk_50',replace(base,trade_risk_yen=50)),
              ('risk_200',replace(base,trade_risk_yen=200)))
    # Check defaults against the pinned bytes rather than silently following a
    # future change to SwingConfig. Parsing is safe only after the exact hash pin.
    import yaml
    fixed=yaml.safe_load(config_raw)
    if any(fixed[k]!=v or type(fixed[k]) is bool for k,v in asdict(base).items()):
        raise ValueError('SwingConfig defaults differ from fixed research configuration')
    if (fixed['priority']!=list(CANDIDATES)
            or fixed['periods']!={name:[start,end] for name,start,end in PERIODS}
            or fixed['untouched_period'] is not None):
        raise ValueError('fixed candidate or period definition differs')
    universes=(('portfolio',CANDIDATES),)+tuple((s,(s,)) for s in CANDIDATES)
    slots=[]
    for (period,start,end),(universe,symbols),(profile,cfg),method in product(PERIODS,universes,profiles,METHODS):
        slots.append(dict(case_id='_'.join((period,universe,profile,method)),period=period,
                          start=start,end=end,universe=universe,priority=list(symbols),
                          profile=profile,method=method,config=asdict(cfg),status='PLANNED',
                          eligibility='NOT_AUDITED',excluded_symbols=None))
    assert len(slots)==450 and len({s['case_id'] for s in slots})==450
    return dict(schema_version='stock-ai-fixed-comparison-matrix-1',
                role='comparison_slots_only_not_experiment_registration',config_sha256=CONFIG_SHA256,
                slots=slots,slot_count=len(slots),authorized_runs=0,pnl_runs=0,
                qualified_for_real_data=False,untouched_period=None,
                limitations=['Eligibility and exclusions must be frozen before market evaluation',
                             'No input/code registration or parent budget ledger exists in this artifact',
                             'Cash repetitions and similar ETF exposures are not independent samples'])

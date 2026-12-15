"""Register a future, synthetic-only multi-ETF forward plan without starting it."""
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.backtest.comparison_matrix import CONFIG_SHA256, build_comparison_matrix
from stock_ai.data.jquants_audit import _object
from stock_ai.data.official_inventory import CANDIDATES

JST = timezone(timedelta(hours=9))
PLAN_V2_SHA256 = 'c73274b3a80f2a42e27385db6c7ef559d3f229eee9988d5951830b168bb073c3'
PRIMARY_COST_ASSUMPTION = 'synthetic_primary_spread6_slippage2_fee0'
_FIELDS = {'run_id', 'synthetic', 'strategy', 'symbols', 'sessions', 'reconciliation_deadline',
           'scenario_id', 'cost_assumption', 'config_sha256', 'plan_sha256'}


def _now():
    return datetime.now(timezone.utc)


def register_synthetic_forward_plan(root, raw, *, sha256):
    """Exclusive synthetic planning record only; no data ingestion or orders."""
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError('plan SHA mismatch')
    plan = json.loads(raw, object_pairs_hook=_object)
    optional={'distribution_policy_sha256','first_rights_gate_sha256','first_rights_gate_source_id','initial_anchor'}
    if (not isinstance(plan, dict) or not _FIELDS.issubset(plan) or set(plan)-_FIELDS-optional
            or plan['synthetic'] is not True
            or (('first_rights_gate_sha256' in plan)!=('first_rights_gate_source_id' in plan))):
        raise ValueError('exact synthetic plan required')
    ident = lambda x: isinstance(x, str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{1,80}', x))
    if not ident(plan['run_id']) or not ident(plan['scenario_id']) or plan['strategy'] not in ('A','B','C'):
        raise ValueError('invalid run, scenario or strategy')
    if 'first_rights_gate_sha256' in plan and (not isinstance(plan['first_rights_gate_sha256'],str)
            or not re.fullmatch(r'[0-9a-f]{64}',plan['first_rights_gate_sha256'])
            or not ident(plan['first_rights_gate_source_id'])):
        raise ValueError('fixed first-rights gate digest and source required')
    if 'initial_anchor' in plan:
        anchor=plan['initial_anchor']
        fields={'run_id','plan_sha256','journal_tail','checkpoint_sha256','calendar_sha256'}
        if (not isinstance(anchor,dict) or set(anchor)!=fields or not ident(anchor['run_id'])
                or anchor['run_id']==plan['run_id'] or 'first_rights_gate_sha256' not in plan
                or any(not isinstance(anchor[k],str) or not re.fullmatch(r'[0-9a-f]{64}',anchor[k])
                       for k in fields-{'run_id'})):
            raise ValueError('fixed independent initial anchor required')
    symbols = plan['symbols']
    if (not isinstance(symbols, list) or not symbols or len(symbols)>len(CANDIDATES)
            or symbols != [s for s in CANDIDATES if s in symbols]):
        raise ValueError('candidate priority must be preserved')
    sessions = plan['sessions']
    if not isinstance(sessions, list) or not sessions:
        raise ValueError('fixed synthetic session list required')
    def day(value):
        if not isinstance(value, str):raise ValueError('ISO session required')
        result=date.fromisoformat(value)
        if result.isoformat()!=value:raise ValueError('canonical ISO session required')
        return result
    days=[day(d) for d in sessions]
    if days!=sorted(set(days)):
        raise ValueError('session dates must be unique and ordered')
    now=_now()
    if now.tzinfo is None or days[0] <= now.astimezone(JST).date():
        raise ValueError('first session must follow registration date in JST')
    deadline=day(plan['reconciliation_deadline'])
    if deadline <= days[-1]:raise ValueError('reconciliation deadline must follow planned sessions')
    if plan['cost_assumption'] != PRIMARY_COST_ASSUMPTION:
        raise ValueError('fixed primary cost assumption required')
    if plan['config_sha256'] != CONFIG_SHA256 or plan['plan_sha256'] != PLAN_V2_SHA256:
        raise ValueError('original fixed config and strategy plan required')
    root=Path(root).resolve()
    sources={}
    if 'distribution_policy_sha256' in plan:
        from stock_ai.backtest.experiment_v4 import _distribution_policy
        relative='config/synthetic-distribution-policy-v1.json'
        path=(root/relative).resolve()
        if not path.is_relative_to(root):raise ValueError('distribution policy outside root')
        _distribution_policy(path.read_bytes(),plan['distribution_policy_sha256'])
        sources[relative]=plan['distribution_policy_sha256']
    for key,relative in [('config_sha256','config/swing.yaml'),('plan_sha256','docs/multi-etf/plan-v2.md')]:
        path=(root/relative).resolve()
        if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest()!=plan[key]:
            raise ValueError('fixed source missing or changed')
        sources[relative]=plan[key]
        if key=='config_sha256':build_comparison_matrix(path.read_bytes())
    store=(root/'data/synthetic-forward-registry').resolve()
    if not store.is_relative_to(root):raise ValueError('registry outside root')
    store.mkdir(parents=True,exist_ok=True)
    record=dict(schema_version='stock-ai-synthetic-forward-plan-1',registered_at=now.astimezone(timezone.utc).isoformat(),
                plan=plan,plan_input_sha256=sha256,source_sha256=sources,status='PLANNED_SYNTHETIC_ONLY',
                market_calendar_verified=False,live_data_path_verified=False,qualified_for_real_data=False,
                orders_sent=0,pnl_runs=0)
    _write_new(store/(plan['run_id']+'.json'),record)
    return record

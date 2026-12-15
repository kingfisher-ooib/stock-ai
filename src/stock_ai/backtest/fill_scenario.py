"""Explicit fill assumptions for synthetic rehearsals, never market certification."""
import hashlib
import json
import re

from stock_ai.backtest.swing_v4_gated import run_swing_v4_gated
from stock_ai.data.swing_v3_schema import Snapshot, instant


_FIELDS = {'scenario_id', 'purpose', 'rationale', 'limitations', 'evidence_ids', 'registered_at'}


def audit_fill_scenario(scenario, *, first_decision_at):
    """Validate a predeclared scenario without authenticating its evidence."""
    if not isinstance(scenario, dict) or set(scenario) != _FIELDS:
        raise ValueError('exact scenario fields required')
    if not isinstance(scenario['scenario_id'], str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', scenario['scenario_id']):
        raise ValueError('invalid scenario id')
    for field in ('purpose', 'rationale'):
        if not isinstance(scenario[field], str) or not scenario[field].strip():
            raise ValueError('purpose and rationale required')
    for field in ('limitations', 'evidence_ids'):
        values = scenario[field]
        if (not isinstance(values, list) or not values
                or any(not isinstance(v, str) or not v.strip() for v in values)
                or len(set(values)) != len(values)):
            raise ValueError('nonempty unique scenario references and limitations required')
    if instant(scenario['registered_at']) > instant(first_decision_at):
        raise ValueError('scenario registered after first decision')
    raw = json.dumps(scenario, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    return dict(scenario_id=scenario['scenario_id'], scenario_sha256=hashlib.sha256(raw).hexdigest(),
                status='BLOCKED_FOR_REAL_MARKET', reason_code='fill_evidence_not_independently_audited',
                actual_allocation='unconfirmed', qualified_for_real_data=False,
                synthetic_rehearsal_only=True)


def run_scenario_rehearsal(snapshot, *, scenario, as_of, source_blobs, strategy, priority,
                           gate_rules, daily_bands, action_states, config=None):
    """Opt-in synthetic wrapper; existing registered v4 runs remain untouched."""
    if not isinstance(snapshot, Snapshot) or snapshot.synthetic is not True:
        raise ValueError('synthetic snapshot required')
    first = snapshot.sessions.index(snapshot.evaluation_start_session)
    if first < 1:
        raise ValueError('prior decision session required')
    cutoff = snapshot.sessions[first - 1] + 'T07:00:00Z'
    audit = audit_fill_scenario(scenario, first_decision_at=cutoff)
    result = run_swing_v4_gated(snapshot, as_of=as_of, source_blobs=source_blobs,
                                strategy=strategy, priority=priority, gate_rules=gate_rules,
                                daily_bands=daily_bands, action_states=action_states, config=config)
    if result.get('synthetic') is not True or result.get('qualified_for_real_data') is not False:
        raise ValueError('synthetic result required')
    return dict(fill_scenario_audit=audit, result=result, qualified_for_real_data=False)

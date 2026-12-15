"""Audited, fail-closed market-forward start registration; no orders or PnL."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes
from stock_ai.backtest.source_timing_binding import bind_source_timing_checkpoint
from stock_ai.backtest.observation_timing_path import bind_observation_timing_path


EXPECTED = {
    'schema': 'stock-ai-market-forward-entry-policy-1',
    'policy_id': 'multi_etf_audited_market_forward_entry_v1',
    'protocol_id': 'multi_etf_forward_20261201_v1',
    'candidate_priority': list(CANDIDATES),
    'methods': ['cash', 'hold', 'A', 'B', 'C'],
    'initial_cash_yen_per_method': 100000,
    'required_market_gate': 'all_required_evidence_qualified_before_state_initialization',
    'timely_data_requirement': 'observed_after_session_close_and_available_before_fixed_decision_cutoff',
    'execution_route': 'registered_conditional_local_paper_adapter_only',
    'blocked_route': 'stop_before_observation_load_state_initialization_execution_or_metrics',
    'orders_allowed': False,
    'qualified_for_real_data': False,
}


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def bind_market_forward_entry_policy(*, raw, sha256, as_of):
    if not isinstance(raw, bytes) or _sha(raw) != sha256:
        raise ValueError('market forward entry policy SHA-256 mismatch')
    value = json.loads(raw, object_pairs_hook=_object)
    if not isinstance(value, dict) or set(value) != set(EXPECTED) | {'registered_at'}:
        raise ValueError('exact market forward entry policy required')
    if timestamp(value['registered_at']) > timestamp(as_of):
        raise ValueError('market forward entry policy registered after audit boundary')
    for key, expected in EXPECTED.items():
        if value[key] != expected:
            raise ValueError('market forward entry policy differs from fixed plan')
    return {'status': 'REGISTERED_MARKET_FORWARD_ENTRY_POLICY_BOUND',
        'policy_id': value['policy_id'], 'protocol_id': value['protocol_id'],
        'methods': value['methods'], 'initial_cash_yen_per_method': value['initial_cash_yen_per_method'],
        'timely_data_required': True, 'conditional_local_paper_adapter_required': True,
        'orders_allowed': False, 'qualified_for_real_data': False,
        'authorized_runs': 0, 'pnl_runs': 0, 'sha256': sha256}


def _bind_protocol_record(*, root, path, sha256, policy):
    value = json.loads(verified_bytes(path, sha256), object_pairs_hook=_object)
    protocol = value.get('protocol', {})
    if (value.get('schema') != 'stock-ai-conditional-forward-protocol-record-1'
            or value.get('status') != 'CONDITIONAL_NOT_STARTED'
            or value.get('start_date') is not None
            or value.get('market_evidence_approved') is not False
            or value.get('qualified_for_real_data') is not False
            or value.get('authorized_pnl_runs') != 0 or value.get('orders_sent') != 0
            or protocol.get('protocol_id') != policy['protocol_id']
            or protocol.get('candidate_priority') != list(CANDIDATES)
            or protocol.get('methods') != policy['methods']
            or protocol.get('initial_cash_yen_per_method') != policy['initial_cash_yen_per_method']):
        raise ValueError('unchanged conditional forward protocol record required')
    return value


def _bind_blocked_preflight(*, path, sha256, as_of):
    value = json.loads(verified_bytes(path, sha256), object_pairs_hook=_object)
    plan = value.get('parent_plan', {})
    decisions = plan.get('decisions')
    if (value.get('schema') != 'stock-ai-market-research-preflight-1'
            or value.get('status') != 'ALL_EXCLUDED'
            or timestamp(value.get('as_of')) > timestamp(as_of)
            or value.get('metrics') is not None
            or value.get('qualified_for_real_data') is not False
            or value.get('authorized_runs') != 0 or value.get('pnl_runs') != 0
            or not isinstance(decisions, list) or len(decisions) != 450
            or any(row.get('status') != 'EXCLUDED' for row in decisions)):
        raise ValueError('unchanged all-excluded market preflight required')
    inventory = value.get('summary', {}).get('inventory')
    if ([row.get('symbol') for row in inventory or []] != list(CANDIDATES)
            or any(row.get('status') != 'EXCLUDED' for row in inventory)):
        raise ValueError('ordered excluded candidate inventory required')
    return value


def register_blocked_market_forward_start(*, source_root, policy_path, policy_sha256,
        protocol_record_path, protocol_record_sha256, preflight_path, preflight_sha256,
        source_timing_path, source_timing_sha256,
        observation_timing_path, observation_timing_sha256, as_of, output_path):
    """Register the audited start attempt while preventing any state creation."""
    root = Path(source_root).resolve()
    def inside(value):
        path = Path(value); path = (root / path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(root):
            raise ValueError('market forward entry path outside workspace')
        return path
    out = inside(output_path)
    if out.exists():
        raise FileExistsError(out)
    policy_raw = verified_bytes(inside(policy_path), policy_sha256)
    policy = bind_market_forward_entry_policy(raw=policy_raw, sha256=policy_sha256, as_of=as_of)
    _bind_protocol_record(root=root, path=inside(protocol_record_path),
        sha256=protocol_record_sha256, policy=policy)
    preflight = _bind_blocked_preflight(path=inside(preflight_path), sha256=preflight_sha256, as_of=as_of)
    timing = bind_source_timing_checkpoint(source_root=root,path=inside(source_timing_path),
        sha256=source_timing_sha256,as_of=as_of)
    observation_timing = bind_observation_timing_path(source_root=root,path=inside(observation_timing_path),
        sha256=observation_timing_sha256,as_of=as_of)
    initialization = [{'method': method, 'initial_cash_yen': policy['initial_cash_yen_per_method'],
        'positions': [], 'state_created': False} for method in policy['methods']]
    record = {'schema': 'stock-ai-blocked-market-forward-start-registration-1',
        'status': 'FORWARD_START_BLOCKED', 'as_of': as_of,
        'policy_id': policy['policy_id'], 'protocol_id': policy['protocol_id'],
        'candidate_priority': list(CANDIDATES), 'method_initialization': initialization,
        'preflight_status': preflight['status'],
        'reason_codes': ['market_preflight_all_excluded', 'timely_observed_data_not_authorized',
            'conditional_execution_adapter_not_authorized',
            'historical_publication_and_version_not_certified',
            'documented_official_daily_path_not_timely'],
        'next_route': 'stop_before_observation_load_state_initialization_execution_or_metrics',
        'pins': {'policy': policy_sha256, 'protocol_record': protocol_record_sha256,
            'market_preflight': preflight_sha256,'source_timing_checkpoint':source_timing_sha256,
            'observation_timing_path':observation_timing_sha256},
        'observation_timing_status':observation_timing['status'],
        'observation_timing_path_id':observation_timing['path_id'],
        'observation_loads': 0, 'state_initializations': 0, 'adapter_calls': 0,
        'orders_sent': 0, 'authorized_runs': 0, 'pnl_runs': 0, 'metrics': None,
        'qualified_for_real_data': False}
    out.parent.mkdir(parents=True, exist_ok=True)
    _write_new(out, record)
    return {'status': record['status'], 'path': str(out.relative_to(root)),
        'sha256': _sha(out.read_bytes()), 'observation_loads': 0,
        'state_initializations': 0, 'adapter_calls': 0, 'orders_sent': 0,
        'authorized_runs': 0, 'pnl_runs': 0, 'qualified_for_real_data': False}


def route_registered_market_forward(*, registration, observation_loader, execution_adapter):
    """Enforce the registered blocked route before either external callable runs."""
    if not callable(observation_loader) or not callable(execution_adapter):
        raise ValueError('observation and execution adapters must be callable')
    if not isinstance(registration, dict):
        raise ValueError('verified blocked market forward registration required')
    expected_methods = ['cash', 'hold', 'A', 'B', 'C']
    expected_reasons = ['market_preflight_all_excluded', 'timely_observed_data_not_authorized',
        'conditional_execution_adapter_not_authorized',
        'historical_publication_and_version_not_certified',
        'documented_official_daily_path_not_timely']
    rows = registration.get('method_initialization')
    if (registration.get('schema') != 'stock-ai-blocked-market-forward-start-registration-1'
            or registration.get('status') != 'FORWARD_START_BLOCKED'
            or registration.get('next_route') != EXPECTED['blocked_route']
            or registration.get('qualified_for_real_data') is not False
            or registration.get('observation_timing_path_id') not in {
                'jpx_daily_stock_report','jquants_daily_ohlcv'}
            or registration.get('reason_codes') != expected_reasons
            or registration.get('metrics') is not None
            or any(registration.get(key) != 0 for key in ('observation_loads','state_initializations',
                'adapter_calls','orders_sent','authorized_runs','pnl_runs'))
            or [row.get('method') for row in rows or []] != expected_methods
            or any(row.get('state_created') is not False for row in rows)):
        raise ValueError('verified blocked market forward registration required')
    return {'status': 'STOPPED_BEFORE_OBSERVATION_AND_EXECUTION',
        'reason_codes': list(registration['reason_codes']),
        'observation_loads': 0, 'state_initializations': 0, 'adapter_calls': 0,
        'orders_sent': 0, 'authorized_runs': 0, 'pnl_runs': 0,
        'metrics': None, 'qualified_for_real_data': False}

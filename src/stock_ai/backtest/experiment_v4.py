"""Exclusive synthetic v4 registration with pinned pre-order gate inputs."""
import hashlib
import json
from pathlib import Path

from stock_ai.backtest.experiment_v3 import (_code_hashes, _file, _hash, _jsonable,
    _locked, _runtime, _write_new, create_registration)
from stock_ai.backtest.evaluation_v3 import evaluate_v3
from stock_ai.backtest.swing import SwingConfig
from stock_ai.backtest.swing_v4_gated import run_swing_v4_gated, SyntheticGateBlocked
from stock_ai.backtest.cash_v3 import SYNTHETIC_SCHEDULED_DISTRIBUTION, SyntheticDistributionBlocked
from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import load_snapshot


def _v4_hashes():
    root=Path(__file__).resolve().parents[3]
    names=('src/stock_ai/backtest/experiment_v4.py','src/stock_ai/backtest/swing_v4_gated.py',
           'src/stock_ai/data/order_shape_preflight.py','src/stock_ai/data/dated_rules.py',
           'src/stock_ai/data/market_rules.py')
    return {**_code_hashes(),**{name:_hash((root/name).read_bytes()) for name in names}}


def _gate(raw, symbols, sessions):
    plan=json.loads(raw,object_pairs_hook=_object)
    if (not isinstance(plan,dict) or set(plan)!={'schema_version','synthetic','rules','bands','actions'}
            or plan['schema_version']!='stock-ai-v4-synthetic-gate-1' or plan['synthetic'] is not True
            or not isinstance(plan['rules'],dict) or set(plan['rules'])!=set(symbols)
            or not isinstance(plan['bands'],list) or not isinstance(plan['actions'],list)):
        raise ValueError('invalid synthetic gate plan')
    def records(rows, fields):
        result={}
        for row in rows:
            if not isinstance(row,dict) or set(row)!=fields:raise ValueError('invalid gate row')
            key=(row['symbol'],row['session'])
            if key in result or key[0] not in symbols or key[1] not in sessions:
                raise ValueError('duplicate or unknown gate row')
            result[key]=row
        return result
    bands=records(plan['bands'],{'symbol','session','lower','upper'})
    actions=records(plan['actions'],{'symbol','session','known_action'})
    if any(type(r['known_action']) is not bool for r in actions.values()):
        raise ValueError('action state must be explicit boolean')
    return (plan['rules'],{k:(r['lower'],r['upper']) for k,r in bands.items()},
            {k:r['known_action'] for k,r in actions.items()})


def _distribution_policy(raw,sha256):
    if not isinstance(raw,bytes) or hashlib.sha256(raw).hexdigest()!=sha256:
        raise ValueError('distribution policy SHA mismatch')
    policy=json.loads(raw,object_pairs_hook=_object)
    expected=dict(schema='stock-ai-synthetic-distribution-assumption-1',synthetic=True,
        assumption_id=SYNTHETIC_SCHEDULED_DISTRIBUTION,
        cash_timing='on_or_after_next_session_and_not_before_observation',
        amount_basis='gross_final_amount_known_when_processed',tax='excluded')
    if policy!=expected or policy.get('synthetic') is not True:
        raise ValueError('fixed synthetic distribution policy required')
    return policy


def create_v4_registration(directory,*,gate_raw,gate_sha256,distribution_policy_raw=None,
                           distribution_policy_sha256=None,**kwargs):
    if hashlib.sha256(gate_raw).hexdigest()!=gate_sha256:raise ValueError('gate SHA mismatch')
    snapshot=load_snapshot(kwargs['raw'],sha256=kwargs['snapshot_sha256'],as_of=kwargs['as_of'],source_blobs=kwargs['source_blobs'])
    _gate(gate_raw,snapshot.symbols,snapshot.sessions)
    if distribution_policy_raw is not None or distribution_policy_sha256 is not None:
        _distribution_policy(distribution_policy_raw,distribution_policy_sha256)
    # Reuse strict synthetic v3 input and fixed case registration, in a new directory.
    registration=create_registration(directory,**kwargs)
    root=Path(directory)
    with (root/'gate.json').open('xb') as f:f.write(gate_raw)
    binding=dict(schema='stock-ai-v4-binding-synthetic-1',
        child_registration_sha256=_hash((root/'registration.json').read_bytes()),
        gate_sha256=gate_sha256,code_sha256=_v4_hashes(),runtime=_runtime(),synthetic=True,real_data_enabled=False)
    if distribution_policy_raw is not None:
        with (root/'distribution-policy.json').open('xb') as f:f.write(distribution_policy_raw)
        binding['distribution_policy_sha256']=distribution_policy_sha256
    _write_new(root/'v4-binding.json',binding)
    _write_new(root/'v4-binding-sha256.json',dict(sha256=_hash((root/'v4-binding.json').read_bytes())))
    return registration


def execute_v4_registered(directory,*,case_id):
    root=Path(directory)
    with _locked(root):
        binding_raw=(root/'v4-binding.json').read_bytes()
        anchor=json.loads((root/'v4-binding-sha256.json').read_bytes(),object_pairs_hook=_object)
        if _hash(binding_raw)!=anchor['sha256']:raise ValueError('v4 binding SHA mismatch')
        binding=json.loads(binding_raw,object_pairs_hook=_object)
        if binding.get('schema')!='stock-ai-v4-binding-synthetic-1' or binding.get('synthetic') is not True or binding.get('real_data_enabled') is not False:
            raise ValueError('synthetic v4 binding required')
        registration_raw=(root/'registration.json').read_bytes()
        if _hash(registration_raw)!=binding['child_registration_sha256']:raise ValueError('child registration changed')
        registration=json.loads(registration_raw,object_pairs_hook=_object)
        cases=[c for c in registration['cases'] if c['case_id']==case_id]
        if len(cases)!=1:raise ValueError('case not registered')
        attempt=root/'attempts'/(case_id+'.json')
        if attempt.exists():raise ValueError('case already attempted')
        if len(list((root/'attempts').glob('*.json')))>=registration['max_runs']:raise ValueError('budget exhausted')
        _write_new(attempt,dict(case_id=case_id,status='STARTED',v4_binding_sha256=anchor['sha256']))
        try:
            if _v4_hashes()!=binding['code_sha256'] or _runtime()!=binding['runtime']:raise ValueError('code/runtime changed')
            gate_raw=_file(root,'gate.json').read_bytes()
            if _hash(gate_raw)!=binding['gate_sha256']:raise ValueError('gate changed')
            policy=None
            if 'distribution_policy_sha256' in binding:
                policy=_distribution_policy(_file(root,'distribution-policy.json').read_bytes(),binding['distribution_policy_sha256'])
            elif (root/'distribution-policy.json').exists():
                raise ValueError('unregistered distribution policy')
            blobs={sid:_file(root,v['path']).read_bytes() for sid,v in registration['sources'].items()}
            if any(_hash(blobs[sid])!=v['sha256'] for sid,v in registration['sources'].items()):raise ValueError('source changed')
            snapshot=load_snapshot(_file(root,'input.json').read_bytes(),sha256=registration['snapshot_sha256'],
                                   as_of=registration['as_of'],source_blobs=blobs)
            rules,bands,actions=_gate(gate_raw,snapshot.symbols,snapshot.sessions)
            c=cases[0]
            result=run_swing_v4_gated(snapshot,as_of=registration['as_of'],source_blobs=blobs,
                strategy=c['strategy'],priority=c['priority'],config=SwingConfig(**c['config']),
                gate_rules=rules,daily_bands=bands,action_states=actions,
                synthetic_distribution_assumption=policy['assumption_id'] if policy else None)
            evaluation=evaluate_v3(snapshot,result,as_of=registration['as_of'])
            if policy and evaluation.get('assumptions') is not None:
                evaluation['assumptions']['distribution_cash_assumption']=policy['assumption_id']
            outcome=dict(status='COMPLETED' if result['complete'] else 'STOPPED',result=result,evaluation=evaluation)
        except SyntheticGateBlocked as exc:
            outcome=dict(status='STOPPED',reason='synthetic_gate_blocked',
                         gate_diagnostic=dict(stage=exc.stage,symbol=exc.symbol,session=exc.session,
                                              reason_codes=list(exc.reason_codes)),result=None,evaluation=None)
        except SyntheticDistributionBlocked:
            outcome=dict(status='STOPPED',reason='synthetic_distribution_unresolved',result=None,evaluation=None)
        except Exception as exc:
            outcome=dict(status='FAILED',reason='synthetic_v4_preflight_or_execution_failed',
                         error_type=type(exc).__name__,result=None,evaluation=None)
        outcome.update(case_id=case_id,v4_binding_sha256=anchor['sha256'],synthetic=True,qualified_for_real_data=False)
        _write_new(root/'outcomes'/(case_id+'.json'),outcome)
        return _jsonable(outcome)

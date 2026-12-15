"""Parent registrations in temporary workspaces; no market trials."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from stock_ai.backtest.comparison_matrix import build_comparison_matrix
from stock_ai.backtest.parent_registration import register_parent


def sha(raw):return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def plan(tmp_path):
    raw=(Path(__file__).resolve().parents[1]/'config/swing.yaml').read_bytes()
    (tmp_path/'config').mkdir();(tmp_path/'config/swing.yaml').write_bytes(raw)
    pins=[]
    for role in ('input','code','evidence'):
        blob=('synthetic '+role).encode();(tmp_path/role).write_bytes(blob)
        pins.append(dict(pin_id=role,role=role,path=role,sha256=sha(blob)))
    decisions=[dict(case_id=s['case_id'],status='EXCLUDED',excluded_symbols=s['priority'],
                    reasons=['synthetic test: insufficient evidence'],pin_ids=['input','code','evidence'])
               for s in build_comparison_matrix(raw)['slots']]
    return dict(schema_version='stock-ai-parent-research-plan-1',parent_id='test_parent',pins=pins,decisions=decisions),tmp_path


def run(plan):
    body,root=plan;raw=json.dumps(body).encode()
    return register_parent(raw,sha256=sha(raw),source_root=root)


def test_all_excluded_registration_preserves_fixed_slots_and_zero_budget(plan):
    original=deepcopy(plan[0]);r=run(plan)
    assert len(r['body']['decisions'])==450 and r['authorized_runs']==r['pnl_runs']==0
    assert not r['qualified_for_real_data'] and not r['global_attempt_ledger_implemented']
    assert plan[0]==original
    with pytest.raises(ValueError,match='equivalent'):run(plan)


def test_parent_id_and_pin_label_renaming_cannot_reregister(plan):
    run(plan);plan[0]['parent_id']='renamed'
    for p in plan[0]['pins']:p['pin_id']='label_'+p['pin_id']
    for d in plan[0]['decisions']:d['pin_ids']=['label_'+x for x in d['pin_ids']]
    plan[0]['pins'].reverse();plan[0]['decisions'].reverse()
    with pytest.raises(ValueError,match='equivalent'):run(plan)


@pytest.mark.parametrize('mutation', ['missing_case','duplicate_case','unknown_case','missing_reason',
    'wrong_symbol','reordered_symbols','unknown_pin','missing_role','duplicate_path','altered_original',
    'path_escape','extra_permission','planned_with_exclusion'])
def test_invalid_registration_refused(plan,mutation):
    p,root=plan
    if mutation=='missing_case':p['decisions'].pop()
    elif mutation=='duplicate_case':p['decisions'][1]=deepcopy(p['decisions'][0])
    elif mutation=='unknown_case':p['decisions'][0]['case_id']='unknown'
    elif mutation=='missing_reason':p['decisions'][0]['reasons']=[]
    elif mutation=='wrong_symbol':p['decisions'][0]['excluded_symbols']=['FX']
    elif mutation=='reordered_symbols':p['decisions'][0]['excluded_symbols'].reverse()
    elif mutation=='unknown_pin':p['decisions'][0]['pin_ids']=['unknown']
    elif mutation=='missing_role':p['pins'][0]['role']='code'
    elif mutation=='duplicate_path':p['pins'][0]['path']='code'
    elif mutation=='altered_original':(root/'input').write_bytes(b'changed')
    elif mutation=='path_escape':p['pins'][0]['path']='../outside'
    elif mutation=='extra_permission':p['authorized_runs']=450
    elif mutation=='planned_with_exclusion':p['decisions'][0]['status']='PLANNED'
    with pytest.raises((ValueError,FileNotFoundError)):run(plan)


def test_planned_slots_still_grant_no_execution(plan):
    for d in plan[0]['decisions']:d.update(status='PLANNED',excluded_symbols=[],reasons=[])
    assert run(plan)['authorized_runs']==0


def test_new_content_cannot_overwrite_same_parent_id(plan):
    run(plan);file=plan[1]/'data/parent-research-registry/test_parent.json';old=file.read_bytes()
    plan[0]['decisions'][0]['reasons']=['different exclusion reason']
    with pytest.raises(FileExistsError):run(plan)
    assert file.read_bytes()==old


def test_existing_registration_tampering_stops_new_registration(plan):
    run(plan);file=plan[1]/'data/parent-research-registry/test_parent.json'
    record=json.loads(file.read_text());record['fingerprint']='0'*64
    file.write_text(json.dumps(record));plan[0]['parent_id']='different_id'
    with pytest.raises(ValueError,match='integrity'):run(plan)


def test_manifest_sha_and_duplicate_json_keys_refused(plan):
    body,root=plan;raw=json.dumps(body).encode()
    with pytest.raises(ValueError,match='SHA'):
        register_parent(raw,sha256='0'*64,source_root=root)
    raw=raw[:-1]+b',"parent_id":"test_parent"}'
    with pytest.raises(ValueError):register_parent(raw,sha256=sha(raw),source_root=root)

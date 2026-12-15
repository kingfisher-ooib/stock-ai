from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json

import pytest

from stock_ai.backtest.parent_registration import register_parent
from stock_ai.backtest.trial_ledger import start_rehearsal,finish_rehearsal,rehearsal_inventory
from test_parent_registration import plan


@pytest.fixture
def registered(plan):
    body,root=plan
    for d in body['decisions']:d.update(status='PLANNED',excluded_symbols=[],reasons=[])
    raw=json.dumps(body).encode();register_parent(raw,sha256=hashlib.sha256(raw).hexdigest(),source_root=root)
    return body,root


def start(registered,index=0):
    body,root=registered
    return start_rehearsal(root,parent_id=body['parent_id'],case_id=body['decisions'][index]['case_id'])


@pytest.mark.parametrize('status',['COMPLETED','FAILED','STOPPED'])
def test_terminal_cases_consume_budget_and_cannot_retry(registered,status):
    body,root=registered;s=start(registered)
    finish_rehearsal(root,parent_id=body['parent_id'],case_id=s['case_id'],status=status,reason_code='synthetic_check')
    report=rehearsal_inventory(root)
    assert report['consumed']==1 and report['remaining']==449 and report['rows'][0]['status']==status
    assert report['authorized_real_runs']==report['pnl_runs']==0
    with pytest.raises(ValueError,match='consumed'):start(registered)
    with pytest.raises(FileExistsError):
        finish_rehearsal(root,parent_id=body['parent_id'],case_id=s['case_id'],status=status,reason_code='retry')


def test_interrupted_start_is_not_refunded(registered):
    start(registered)
    assert rehearsal_inventory(registered[1])['rows'][0]['status']=='STARTED_UNRESOLVED'
    with pytest.raises(ValueError):start(registered)


def test_different_parents_share_same_slot_budget(registered):
    body,root=registered;start(registered)
    second=deepcopy(body);second['parent_id']='second_parent'
    blob=b'another synthetic input';(root/'input2').write_bytes(blob)
    second['pins'][0].update(path='input2',sha256=hashlib.sha256(blob).hexdigest())
    raw=json.dumps(second).encode();register_parent(raw,sha256=hashlib.sha256(raw).hexdigest(),source_root=root)
    with pytest.raises(ValueError,match='consumed'):start((second,root))
    start((second,root),1)
    assert rehearsal_inventory(root)['consumed']==2


def test_competing_starts_only_one_consumes(registered):
    def worker():
        try:start(registered);return 'started'
        except ValueError:return 'refused'
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:worker(),range(2)))
    assert sorted(results)==['refused','started'] and rehearsal_inventory(registered[1])['consumed']==1


def test_unknown_or_excluded_case_is_not_consumed(plan):
    body,root=plan;raw=json.dumps(body).encode()
    register_parent(raw,sha256=hashlib.sha256(raw).hexdigest(),source_root=root)
    with pytest.raises(ValueError):start((body,root))
    with pytest.raises(ValueError):start_rehearsal(root,parent_id=body['parent_id'],case_id='unknown')
    assert rehearsal_inventory(root)['consumed']==0


def test_unknown_or_wrong_parent_cannot_finish(registered):
    body,root=registered;s=start(registered)
    with pytest.raises(ValueError):
        finish_rehearsal(root,parent_id='other',case_id=s['case_id'],status='FAILED',reason_code='test')
    with pytest.raises(ValueError):
        finish_rehearsal(root,parent_id=body['parent_id'],case_id=s['case_id'],status='STARTED',reason_code='test')


def test_integrity_failure_refused(registered):
    s=start(registered);root=registered[1]
    p=root/'data/parent-research-rehearsals/starts'/(s['case_id']+'.json')
    r=json.loads(p.read_text());r['sequence']=10;p.write_text(json.dumps(r))
    with pytest.raises(ValueError,match='integrity'):rehearsal_inventory(root)


def test_450th_slot_allowed_451st_start_refused(registered):
    from stock_ai.backtest.trial_ledger import _save
    body,root=registered
    first=start(registered)
    store=root/'data/parent-research-rehearsals/starts'
    # Seed 448 prior starts to exercise the real allocator's upper boundary.
    for i,d in enumerate(body['decisions'][1:449],2):
        record={k:v for k,v in first.items() if k!='integrity_sha256'}
        record.update(case_id=d['case_id'],sequence=i)
        _save(store/(d['case_id']+'.json'),record)
    final=start(registered,449)
    assert final['sequence']==450
    with pytest.raises(ValueError,match='budget exhausted'):start(registered)
    assert rehearsal_inventory(root)['remaining']==0


def test_outcome_without_start_is_not_reported_as_success(registered):
    from stock_ai.backtest.trial_ledger import _save
    root=registered[1];start(registered)
    _save(root/'data/parent-research-rehearsals/outcomes/unknown.json',{'case_id':'unknown'})
    with pytest.raises(ValueError,match='without start'):rehearsal_inventory(root)


def test_symlink_lock_refused(registered,tmp_path):
    root=registered[1];store=root/'data/parent-research-rehearsals';store.mkdir()
    outside=tmp_path.parent/(tmp_path.name+'-lock');outside.write_text('untouched')
    (store/'.lock').symlink_to(outside)
    with pytest.raises(ValueError,match='symlink'):start(registered)
    assert outside.read_text()=='untouched'


def test_gap_in_existing_sequence_blocks_further_start(registered):
    from stock_ai.backtest.trial_ledger import _save
    root=registered[1];first=start(registered)
    p=root/'data/parent-research-rehearsals/starts'/(first['case_id']+'.json')
    record={k:v for k,v in first.items() if k!='integrity_sha256'}
    p.unlink();record['sequence']=2;_save(p,record)
    with pytest.raises(ValueError,match='noncontiguous'):start(registered,1)


def test_mismatched_filename_blocks_further_start(registered):
    root=registered[1];first=start(registered)
    p=root/'data/parent-research-rehearsals/starts'/(first['case_id']+'.json')
    p.rename(p.with_name('wrong.json'))
    with pytest.raises(ValueError,match='invalid existing'):start(registered,1)

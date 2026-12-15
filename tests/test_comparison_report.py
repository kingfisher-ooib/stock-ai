import hashlib
import json
import pytest
from stock_ai.backtest.comparison_report import comparison_inventory
from stock_ai.backtest.parent_registration import register_parent
from stock_ai.backtest.trial_ledger import start_rehearsal,finish_rehearsal
from test_parent_registration import plan


def register(body,root):
    raw=json.dumps(body).encode()
    register_parent(raw,sha256=hashlib.sha256(raw).hexdigest(),source_root=root)


def test_all_excluded_does_not_fabricate_metrics(plan):
    body,root=plan;register(body,root);r=comparison_inventory(root,parent_id=body['parent_id'])
    assert r['counts']=={'EXCLUDED':450} and r['consumed_shared_slots']==0
    assert all(row['metrics'] is None and not row['adopted'] for row in r['rows'])
    assert not r['qualified_for_real_data'] and r==comparison_inventory(root,parent_id=body['parent_id'])


@pytest.mark.parametrize('terminal',['FAILED','STOPPED','COMPLETED',None])
def test_status_without_unverified_metrics(plan,terminal):
    body,root=plan;d=body['decisions'][0];d.update(status='PLANNED',excluded_symbols=[],reasons=[])
    register(body,root);start_rehearsal(root,parent_id=body['parent_id'],case_id=d['case_id'])
    if terminal:finish_rehearsal(root,parent_id=body['parent_id'],case_id=d['case_id'],status=terminal,reason_code='synthetic')
    row=comparison_inventory(root,parent_id=body['parent_id'])['rows'][0]
    assert row['status']==(terminal or 'STARTED_UNRESOLVED') and row['metrics'] is None


def test_unstarted_planned_distinguished_from_exclusion(plan):
    body,root=plan;body['decisions'][0].update(status='PLANNED',excluded_symbols=[],reasons=[])
    register(body,root);r=comparison_inventory(root,parent_id=body['parent_id'])
    assert r['counts']=={'NOT_RUN':1,'EXCLUDED':449}


@pytest.mark.parametrize('amount,assessment',[('-25','REJECTED_NONPOSITIVE'),('0','REJECTED_NONPOSITIVE'),('12','NOT_ADOPTED_SYNTHETIC_ONLY')])
def test_signed_synthetic_result_across_methods_and_profiles(plan,amount,assessment):
    """Exercise report rendering with synthetic records, not financial evidence."""
    body,root=plan
    selected=[d for d in body['decisions'] if d['case_id'].startswith('development_1475_')]
    assert len(selected)==25
    for d in selected:d.update(status='PLANNED',excluded_symbols=[],reasons=[])
    register(body,root)
    for d in selected:
        cid=d['case_id'];start_rehearsal(root,parent_id=body['parent_id'],case_id=cid)
        child=dict(case_id=cid,status='COMPLETED',synthetic=True,qualified_for_real_data=False,
                   evaluation=dict(status='EVALUATED_SYNTHETIC',reconciliation='passed',
                       metrics=dict(net_pnl_yen=amount,trade_count=1,expectancy_95pct=None),
                       unavailable_reasons={'expectancy_95pct':'fewer_than_30_trades'},
                       bootstrap={'interval':None,'reason':'fewer_than_30_trades'}))
        raw=json.dumps(child).encode();path=root/(cid+'.json');path.write_bytes(raw)
        finish_rehearsal(root,parent_id=body['parent_id'],case_id=cid,status='COMPLETED',
                         reason_code='synthetic_test',artifact=dict(path=path.name,sha256=hashlib.sha256(raw).hexdigest()))
    report=comparison_inventory(root,parent_id=body['parent_id'])
    rows=[r for r in report['rows'] if r['status']=='COMPLETED']
    assert len(rows)==25 and len({r['method'] for r in rows})==5 and len({r['profile'] for r in rows})==5
    assert all(r['assessment']==assessment and not r['adopted'] for r in rows)
    assert all(r['metrics']['net_pnl_yen']==amount and r['bootstrap']['interval'] is None for r in rows)
    assert all(r['unavailable_reasons']['expectancy_95pct']=='fewer_than_30_trades' for r in rows)
    assert not report['qualified_for_real_data']


def test_result_from_other_parent_is_not_attributed(plan):
    from copy import deepcopy
    body,root=plan;d=body['decisions'][0];d.update(status='PLANNED',excluded_symbols=[],reasons=[])
    register(body,root);start_rehearsal(root,parent_id=body['parent_id'],case_id=d['case_id'])
    other=deepcopy(body);other['parent_id']='other'
    blob=b'distinct';(root/'input2').write_bytes(blob)
    other['pins'][0].update(path='input2',sha256=hashlib.sha256(blob).hexdigest())
    register(other,root)
    row=comparison_inventory(root,parent_id='other')['rows'][0]
    assert row['status']=='CONSUMED_BY_OTHER_PARENT' and row['metrics'] is None

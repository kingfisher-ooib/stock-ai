from copy import deepcopy
import pytest
from stock_ai.backtest.forward_snapshot_synthetic import audit_synthetic_snapshot_step
from test_swing_v3_schema import BLOB,fixture,load


def snapshots():
    data=fixture();data['sources'][0]['retrieved_at']='2025-01-01T00:00:00Z'
    data['sessions']=data['sessions'][:62]
    data['bars']=[b for b in data['bars'] if b['session_date'] in data['sessions']]
    data['evaluation_end_session']=data['sessions'][-1]
    for rule in data['execution_rules']:rule['end_session']=data['sessions'][-1]
    previous=deepcopy(data);previous['sessions']=previous['sessions'][:-1]
    previous['bars']=[b for b in previous['bars'] if b['session_date'] in previous['sessions']]
    previous['evaluation_end_session']=previous['sessions'][-1]
    for rule in previous['execution_rules']:rule['end_session']=previous['sessions'][-1]
    return previous,data


def audit(old,new):
    return audit_synthetic_snapshot_step(load(old),load(new),previous_at=old['sessions'][-1]+'T07:00:00Z',
        current_at=new['sessions'][-1]+'T07:00:00Z',previous_source_blobs={'s':BLOB},current_source_blobs={'s':BLOB})


def test_one_new_session_is_synthetic_and_read_only():
    previous,current=snapshots();before=deepcopy((previous,current));result=audit(previous,current)
    assert result['status']=='SYNTHETIC_CONTINUITY_PASSED'
    assert not result['qualified_for_real_data'] and not result['source_timing_verified']
    assert result['orders_sent']==result['pnl_runs']==0 and (previous,current)==before


@pytest.mark.parametrize('mutation',['historical_bar','history_removed','universe','rule','future_bar','retroactive_lot'])
def test_changed_or_lookahead_history_is_rejected(mutation):
    previous,current=snapshots()
    if mutation=='historical_bar':current['bars'][0]['close']='100'
    if mutation=='history_removed':current['bars'].pop(0)
    if mutation=='universe':current['symbols'].reverse()
    if mutation=='rule':current['execution_rules'][0]['fee_per_side']='1'
    if mutation=='future_bar':current['bars'][-1]['available_at']='2099-01-01T00:00:00Z'
    if mutation=='retroactive_lot':
        current['lots'].append(dict(current['lots'][0],effective_session=current['sessions'][-1],size=10))
    with pytest.raises(ValueError):audit(previous,current)


def test_wrong_cutoff_and_wrong_source_are_rejected():
    previous,current=snapshots();p=load(previous);c=load(current)
    with pytest.raises(ValueError):
        audit_synthetic_snapshot_step(p,c,previous_at=previous['sessions'][-1]+'T08:00:00Z',
          current_at=current['sessions'][-1]+'T07:00:00Z',previous_source_blobs={'s':BLOB},current_source_blobs={'s':BLOB})
    with pytest.raises(ValueError,match='SHA'):
        audit_synthetic_snapshot_step(p,c,previous_at=previous['sessions'][-1]+'T07:00:00Z',
          current_at=current['sessions'][-1]+'T07:00:00Z',previous_source_blobs={'s':BLOB},current_source_blobs={'s':b'other'})


def test_new_information_is_allowed_only_after_previous_cutoff():
    previous,current=snapshots()
    current['lots'].append(dict(current['lots'][0],effective_session=current['sessions'][-1],
                                size=10,available_at=current['sessions'][-1]+'T06:59:00Z'))
    assert audit(previous,current)['status']=='SYNTHETIC_CONTINUITY_PASSED'

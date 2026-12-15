from copy import deepcopy
import pytest
from stock_ai.data.dated_rules import validate_rule_intervals, audit_execution_schedule


def test_gaps_and_unknown_publication_are_not_pass():
    r=dict(symbol='1475',start='2025-01-06',end='2025-01-06',lot=10,tick_table='topix500',source_id='s',available_at=None)
    out=validate_rule_intervals([r],['2025-01-06','2025-01-07'],['1475'])
    assert out['inventory'][0]['missing_sessions']==['2025-01-07']
    assert out['inventory'][0]['unconfirmed_availability_intervals']==1
    assert not out['qualified_for_real_data']


def test_inclusive_overlap_rejected():
    r=dict(symbol='1475',start='2025-01-06',end='2025-01-07',lot=10,tick_table='topix500',source_id='s',available_at=None)
    with pytest.raises(ValueError,match='overlapping'):validate_rule_intervals([r,deepcopy(r)],['2025-01-06'],['1475'])


@pytest.mark.parametrize('key,value',[('lot',True),('lot',0),('tick_table','unknown'),('source_id',''),('available_at','2025-01-01'),('start','20250106')])
def test_invalid_evidence_does_not_pass(key,value):
    r=dict(symbol='1475',start='2025-01-06',end='2025-01-07',lot=10,tick_table='topix500',source_id='s',available_at=None);r[key]=value
    with pytest.raises(ValueError):validate_rule_intervals([r],['2025-01-06'],['1475'])


@pytest.fixture
def execution_schedule():
    return dict(rules=[dict(symbol='1475',start='2025-01-07',end='2025-01-08',lot=10,
        tick_table='topix500',source_id='fixture-rule',available_at='2025-01-06T06:00:00Z')],
        sessions=['2025-01-07','2025-01-08'],symbols=['1475'],decision_at='2025-01-06T07:00:00Z',
        daily_evidence=[dict(symbol='1475',session='2025-01-07',market='TSE',lower='800',upper='1200',
            band_source_id='fixture-band',band_available_at='2025-01-06T06:00:00Z',
            trading_state='open',restriction_state='none',acceptance_state='accepting',
            operational_source_id='fixture-ops',operational_available_at='2025-01-06T06:00:00Z')])


def test_execution_schedule_preserves_gaps_and_never_authorizes(execution_schedule):
    result=audit_execution_schedule(**execution_schedule)
    assert result==audit_execution_schedule(**execution_schedule)
    assert result['status']=='BLOCKED' and result['pnl_runs']==0
    assert result['inventory'][0]['reason_codes']==['source_semantics_and_market_execution_unverified']
    assert 'daily_evidence_missing' in result['inventory'][1]['reason_codes']
    assert all(not row['qualified_for_real_data'] for row in result['inventory'])
    from stock_ai.data.preflight_summary import execution_rule_diagnostics,summarize_blocked_checks
    summary=summarize_blocked_checks(execution_rule_diagnostics(result))
    finding=next(x for x in summary['inventory'][0]['findings'] if x['category']=='execution_rules')
    assert 'missing_or_unknown' in finding['reason_code']
    assert summary['status']=='ALL_EXCLUDED' and summary['pnl_runs']==0


@pytest.mark.parametrize('field,value,reason',[
    ('lower',None,'band_unknown'),('market',None,'market_unknown'),
    ('trading_state',None,'trading_state_unknown'),('trading_state','halted','trading_state_halted'),
    ('restriction_state','restricted','restriction_state_restricted'),
    ('acceptance_state','closed','acceptance_state_closed'),
    ('band_available_at','2025-01-06T08:00:00Z','band_unavailable_at_decision'),
    ('operational_source_id',None,'operational_source_or_time_unknown')])
def test_execution_schedule_blocks_unknown_or_restrictive_evidence(execution_schedule,field,value,reason):
    row=execution_schedule['daily_evidence'][0];row[field]=value
    if field=='lower':row['upper']=None
    assert reason in audit_execution_schedule(**execution_schedule)['inventory'][0]['reason_codes']


def test_execution_schedule_rejects_overlap_duplicates_and_future_decision(execution_schedule):
    execution_schedule['daily_evidence'].append(deepcopy(execution_schedule['daily_evidence'][0]))
    with pytest.raises(ValueError,match='duplicate'):audit_execution_schedule(**execution_schedule)
    execution_schedule['daily_evidence'].pop()
    execution_schedule['rules'].append(deepcopy(execution_schedule['rules'][0]))
    with pytest.raises(ValueError,match='overlapping'):audit_execution_schedule(**execution_schedule)
    execution_schedule['rules'].pop();execution_schedule['decision_at']='2025-01-07T00:00:00Z'
    with pytest.raises(ValueError,match='precede'):audit_execution_schedule(**execution_schedule)

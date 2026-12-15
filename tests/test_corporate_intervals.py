from copy import deepcopy
import pytest
from stock_ai.data.corporate_intervals import audit_synthetic_corporate_intervals


@pytest.fixture
def data():
    return dict(synthetic=True,sessions=['2025-01-06','2025-01-07','2025-01-08'],symbols=['1475'],
        intervals=[dict(symbol='1475',start='2025-01-06',end='2025-01-06',unit_basis='old',lot=1),
                   dict(symbol='1475',start='2025-01-07',end='2025-01-08',unit_basis='new',lot=10)],
        splits=[dict(symbol='1475',market_switch_session='2025-01-07',from_basis='old',to_basis='new',ratio_new_per_old='10')])


def test_valid_split_is_structural_only(data):
    r=audit_synthetic_corporate_intervals(**data)
    assert r['findings']==[] and not r['qualified_for_real_data']
    assert not r['source_semantics_verified'] and not r['distribution_cash_audited']


@pytest.mark.parametrize('mutation,reason',[
    ('missing_interval','lot_or_basis_interval_missing'),('missing_split','split_transition_missing'),
    ('wrong_basis','split_basis_mismatch'),('unchanged_basis','split_without_basis_change'),
    ('first_day_split','split_prior_basis_unknown')])
def test_unverified_transitions_are_blocked(data,mutation,reason):
    if mutation=='missing_interval':data['intervals'][1]['start']='2025-01-08'
    if mutation=='missing_split':data['splits']=[]
    if mutation=='wrong_basis':data['splits'][0]['from_basis']='other'
    if mutation=='unchanged_basis':data['intervals'][1]['unit_basis']='old'
    if mutation=='first_day_split':data['splits'][0]['market_switch_session']='2025-01-06'
    result=audit_synthetic_corporate_intervals(**data)
    assert reason in [f['reason'] for f in result['findings']] and not result['qualified_for_real_data']


@pytest.mark.parametrize('mutation',['overlap','duplicate_split','invalid_ratio','negative_lot','real','duplicate_sessions'])
def test_invalid_declaration_rejected(data,mutation):
    if mutation=='overlap':data['intervals'][1]['start']='2025-01-06'
    if mutation=='duplicate_split':data['splits'].append(deepcopy(data['splits'][0]))
    if mutation=='invalid_ratio':data['splits'][0]['ratio_new_per_old']='NaN'
    if mutation=='negative_lot':data['intervals'][0]['lot']=0
    if mutation=='real':data['synthetic']=False
    if mutation=='duplicate_sessions':data['sessions'].append(data['sessions'][-1])
    with pytest.raises(ValueError):audit_synthetic_corporate_intervals(**data)

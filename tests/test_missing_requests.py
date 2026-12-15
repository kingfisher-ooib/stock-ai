from copy import deepcopy

import pytest

from stock_ai.data.missing_requests import build_missing_requests


def fixture():
    audit = dict(original_source_coverage_recomputed=True, qualified_for_real_data=False,
                 as_of='2026-11-23T00:00:00+00:00', readiness_sha256='a', coverage_sha256='b',
                 inventory=[dict(symbol='1475', raw_missing=2, combined_missing_sessions=3,
                                 warmup_periods=dict(development=dict(missing_sessions=['2023-12-29']),
                                                     validation=dict(missing_sessions=['2024-01-04'])))])
    coverage = dict(inventory={'1475': dict(raw_missing_sessions=['2024-01-04', '2024-02-01'],
                                          provider_no_trade_sessions=['2024-02-02'])})
    return audit, coverage


def test_months_union_and_no_trade():
    audit, coverage = fixture()
    original = deepcopy((audit, coverage))
    result = build_missing_requests(audit, coverage)
    row = result['inventory'][0]
    assert result['total_symbol_sessions'] == 3
    assert [m['month'] for m in row['months']] == ['2023-12', '2024-01', '2024-02']
    assert row['months'][1]['fixed_period_sessions'] == ['2024-01-04']
    assert row['months'][1]['warmup_sessions'] == ['2024-01-04']
    assert row['provider_no_trade_sessions'] == ['2024-02-02']
    assert (audit, coverage) == original
    assert result['qualified_for_real_data'] is False
    assert result['pnl_runs'] == 0
    assert result == build_missing_requests(audit, coverage)


@pytest.mark.parametrize('field,value', [('original_source_coverage_recomputed', False),
                                         ('qualified_for_real_data', True)])
def test_requires_blocked_audit(field, value):
    audit, coverage = fixture()
    audit[field] = value
    with pytest.raises(ValueError):
        build_missing_requests(audit, coverage)


@pytest.mark.parametrize('field', ['raw_missing', 'combined_missing_sessions'])
def test_rejects_changed_counts(field):
    audit, coverage = fixture()
    audit['inventory'][0][field] += 1
    with pytest.raises(ValueError):
        build_missing_requests(audit, coverage)

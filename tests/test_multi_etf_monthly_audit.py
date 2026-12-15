import pytest

from stock_ai.data.multi_etf_monthly_audit import compare_segment


def test_monthly_comparison_requires_every_day_and_detects_difference():
    days = ['2025-01-06', '2025-01-07']
    segment = dict(symbol='1475', first_date=days[0], last_date=days[-1],
                   open=10, high=12, low=9, close=11, non_tostnet_volume=300, days_traded=2)
    rows = [dict(symbol='1475', date=day, status='raw_ohlcv_available', volume=volume,
                 ohlc=dict(open=10, high=12, low=9, close=11))
            for day, volume in zip(days, (100, 200))]
    assert compare_segment(segment, days, rows)['status'] == 'AGGREGATES_MATCH'
    assert compare_segment(segment, days, rows[:1])['missing_sessions'] == [days[1]]
    changed = [rows[0], {**rows[1], 'volume': 201}]
    assert compare_segment(segment, days, changed)['differences']['volume']['difference'] == '1'
    with pytest.raises(ValueError, match='duplicate'):
        compare_segment(segment, days, rows + rows[:1])
    assert compare_segment(segment, days[:1], rows)['status'] == 'INCOMPLETE_CALENDAR'

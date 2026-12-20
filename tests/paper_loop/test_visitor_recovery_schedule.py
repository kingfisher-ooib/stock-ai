from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from stock_ai.paper_loop.visitor_recovery_schedule import classify, window_for

JST = ZoneInfo('Asia/Tokyo')
FRI, MON = date(2026, 12, 25), date(2026, 12, 28)


@pytest.mark.parametrize(('stamp', 'expected'), [
    ('2026-12-25T16:29:59', 'NOT_YET_AVAILABLE'),
    ('2026-12-25T16:30:00', 'TIMELY_CANDIDATE_UNVERIFIED'),
    ('2026-12-28T08:14:59', 'TIMELY_CANDIDATE_UNVERIFIED'),
    ('2026-12-28T08:15:00', 'NO_NEW_TIMELY_CAPTURE'),
    ('2026-12-28T08:30:00', 'HISTORY_ONLY'),
])
def test_weekend_and_boundary(stamp, expected):
    window = window_for(FRI, [FRI, MON], MON)
    assert classify(window, datetime.fromisoformat(stamp).replace(tzinfo=JST)) == expected


def test_incomplete_calendar_and_naive_clock_are_rejected():
    with pytest.raises(ValueError, match='CALENDAR_UNKNOWN'):
        window_for(FRI, [FRI], MON)
    with pytest.raises(ValueError, match='CALENDAR_UNKNOWN'):
        window_for(FRI, [FRI, MON], FRI)
    with pytest.raises(ValueError, match='TIMEZONE_REQUIRED'):
        classify(window_for(FRI, [FRI, MON], MON), datetime(2026, 12, 25))

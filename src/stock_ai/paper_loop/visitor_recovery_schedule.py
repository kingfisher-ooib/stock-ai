"""Time classification for an unqualified visitor-data recovery experiment."""
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

JST = ZoneInfo('Asia/Tokyo')


@dataclass(frozen=True)
class RecoveryWindow:
    trade_date: date
    next_session: date
    available_at: datetime
    cutoff: datetime
    deadline: datetime


def window_for(trade_date: date, sessions: list[date], coverage_end: date) -> RecoveryWindow:
    """Require a caller-verified calendar covering the next session."""
    if sessions != sorted(set(sessions)) or trade_date not in sessions:
        raise ValueError('CALENDAR_UNKNOWN')
    later = [day for day in sessions if day > trade_date]
    if not later or later[0] > coverage_end:
        raise ValueError('CALENDAR_UNKNOWN')
    nxt = later[0]
    return RecoveryWindow(trade_date, nxt,
        datetime.combine(trade_date, time(16, 30), JST),
        datetime.combine(nxt, time(8, 15), JST),
        datetime.combine(nxt, time(8, 30), JST))


def classify(window: RecoveryWindow, now: datetime) -> str:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('TIMEZONE_REQUIRED')
    now = now.astimezone(JST)
    if now < window.available_at:
        return 'NOT_YET_AVAILABLE'
    if now < window.cutoff:
        return 'TIMELY_CANDIDATE_UNVERIFIED'
    if now < window.deadline:
        return 'NO_NEW_TIMELY_CAPTURE'
    return 'HISTORY_ONLY'

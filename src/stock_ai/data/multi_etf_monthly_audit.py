"""Retrospective segment comparison; never certify individual daily bars."""
from decimal import Decimal


def compare_segment(segment, sessions, rows):
    """Compare a published price segment only when every calendar day has a bar.

    Values use each source's unadjusted units. Volume comparison is diagnostic:
    exchange and vendor coverage can differ. No result authorizes a backtest.
    """
    symbol = segment['symbol']
    days = [d for d in sessions if segment['first_date'] <= d <= segment['last_date']]
    if not days or days[0] != segment['first_date'] or days[-1] != segment['last_date']:
        return dict(status='INCOMPLETE_CALENDAR', missing_sessions=[], differences={})
    by_day = {}
    for row in rows:
        if row['symbol'] != symbol or row['date'] not in days:
            continue
        if row['date'] in by_day:
            raise ValueError('duplicate daily source for segment')
        by_day[row['date']] = row
    missing = [d for d in days if d not in by_day or by_day[d]['status'] != 'raw_ohlcv_available']
    if missing:
        return dict(status='INCOMPLETE_DAILY_DATA', missing_sessions=missing, differences={})
    bars = [by_day[d] for d in days]
    observed = dict(open=Decimal(str(bars[0]['ohlc']['open'])),
                    high=max(Decimal(str(b['ohlc']['high'])) for b in bars),
                    low=min(Decimal(str(b['ohlc']['low'])) for b in bars),
                    close=Decimal(str(bars[-1]['ohlc']['close'])),
                    volume=sum(b['volume'] for b in bars), days_traded=len(bars))
    differences = {}
    for field in ('open', 'high', 'low', 'close', 'volume', 'days_traded'):
        official = segment['non_tostnet_volume'] if field == 'volume' else segment[field]
        delta = Decimal(str(observed[field])) - Decimal(str(official))
        if abs(delta) > (Decimal('0.02') if field in ('open', 'high', 'low', 'close') else 0):
            differences[field] = dict(official=str(official), observed=str(observed[field]), difference=str(delta))
    return dict(status='DIFFERENCES' if differences else 'AGGREGATES_MATCH',
                missing_sessions=[], differences=differences)

"""Shared split-adjusted signal history; callers must authenticate inputs."""
from datetime import date
from math import isfinite

from stock_ai.data.swing_v3_schema import instant


def build_signal_history(*, bars, splits, symbol, decision_day):
    """Build the fixed 16:00 JST history without using later observations.

    Supports the existing synthetic bar model and the separate observed-bar
    model. This arithmetic alone does not certify market data, calendar
    coverage, corporate-action completeness, or grant execution permission.
    """
    if date.fromisoformat(decision_day).isoformat()!=decision_day:raise ValueError('canonical decision day required')
    cutoff=instant(decision_day+'T07:00:00Z')
    def bar_day(bar):
        return getattr(bar,'session_date',getattr(bar,'session',None))
    def availability(bar):
        return getattr(bar,'available_at',getattr(bar,'observed_at',None))
    selected=sorted((b for b in bars if b.symbol==symbol and bar_day(b)<=decision_day),key=bar_day)
    dates=[bar_day(b) for b in selected]
    if any(hasattr(b,'observed_at') and instant(b.observed_at)<instant(bar_day(b)+'T07:00:00Z')
           for b in selected):
        raise ValueError('daily bar observed before session close')
    if (len(selected)<60 or len(dates)!=len(set(dates)) or dates[-1]!=decision_day
            or any(instant(availability(b))>cutoff for b in selected)):
        raise ValueError('decision history unavailable at cutoff')
    rows=[dict(bar_date=bar_day(b),**{k:float(getattr(b,k)) for k in ('open','high','low','close','volume')})
          for b in selected]
    for split in splits:
        if split.symbol!=symbol or split.market_switch_date>decision_day:continue
        if instant(split.available_at)>cutoff:raise ValueError('split history not known at cutoff')
        ratio=float(split.ratio_new_per_old)
        if not isfinite(ratio) or ratio<=0:raise ValueError('invalid split ratio')
        for row in rows:
            if row['bar_date']<split.market_switch_date:
                for key in ('open','high','low','close'):row[key]/=ratio
                row['volume']*=ratio
    return rows

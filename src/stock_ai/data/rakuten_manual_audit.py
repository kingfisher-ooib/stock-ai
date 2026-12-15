"""Audit user-supplied Mac exports without authorizing market research."""
import csv
import hashlib
import io
from datetime import date
from decimal import Decimal, InvalidOperation


def inspect_exports(exports, expected_sessions):
    """Check raw bytes against pinned hashes and count missing or overlapping dates.

    Dates and OHLCV are only checked for internal consistency; neither the
    instrument, provenance, adjustment basis nor historical accuracy is proven.
    """
    if not isinstance(expected_sessions, (list, tuple)) or not expected_sessions:
        raise ValueError('expected calendar required')
    for d in expected_sessions:
        if not isinstance(d, str) or date.fromisoformat(d).isoformat() != d:
            raise ValueError('invalid calendar date')
    if sorted(set(expected_sessions)) != list(expected_sessions):
        raise ValueError('calendar must be sorted and unique')
    if not isinstance(exports, (list, tuple)) or not exports:
        raise ValueError('exports required')
    expected = set(expected_sessions)
    seen = set()
    for raw, digest in exports:
        if not isinstance(raw, bytes) or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError('raw export SHA mismatch')
        reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''))
        names = reader.fieldnames
        required = {'日付', '始値', '高値', '安値', '終値', '出来高'}
        if not names or len(names) != len(set(names)) or not required.issubset(names):
            raise ValueError('invalid CSV header')
        for row in reader:
            try:
                if None in row or any(row[k] is None for k in required):
                    raise ValueError('malformed row')
                token = row['日付'].replace('/', '-')
                day = date.fromisoformat(token).isoformat()
                if token != day or day not in expected or day in seen:
                    raise ValueError('unexpected or duplicate session')
                prices = [Decimal(row[k].replace(',', '')) for k in ('始値', '高値', '安値', '終値')]
                volume = Decimal(row['出来高'].replace(',', ''))
                if (any(not x.is_finite() for x in prices) or not volume.is_finite()
                    or min(prices) <= 0 or not prices[2] <= min(prices[0], prices[3])
                    <= max(prices[0], prices[3]) <= prices[1]
                    or volume < 0 or volume != volume.to_integral_value()):
                    raise ValueError('invalid OHLCV')
            except (InvalidOperation, TypeError, KeyError) as exc:
                raise ValueError('invalid row') from exc
            seen.add(day)
    return {'expected': len(expected), 'rows': len(seen),
            'missing_sessions': sorted(expected - seen), 'qualified_for_real_data': False,
            'pnl_runs': 0}

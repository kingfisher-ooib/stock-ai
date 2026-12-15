"""Historical price display diagnostic; no execution, signal or return."""
from decimal import Decimal, InvalidOperation


def count_prices_above_initial_allocation(prices, *, initial_cash='100000', max_ratio='0.05'):
    """Compare closes with initial allocation for one minimum unit, not live fills."""
    try:
        cash, ratio = Decimal(initial_cash), Decimal(max_ratio)
        values = [Decimal(str(v)) for v in prices]
        if (not cash.is_finite() or not ratio.is_finite() or cash <= 0 or ratio <= 0 or ratio > 1
                or not values or any(not v.is_finite() or v <= 0 for v in values)):
            raise ValueError('positive finite prices and allocation required')
    except (InvalidOperation, TypeError) as exc:
        raise ValueError('invalid price or allocation') from exc
    threshold = cash * ratio
    return {'initial_allocation_yen': str(threshold), 'observations': len(values),
            'close_above_allocation': sum(v > threshold for v in values),
            'close_at_or_below_allocation': sum(v <= threshold for v in values),
            'qualified_for_real_data': False, 'pnl_runs': 0}

import pytest
from stock_ai.data.price_cap_diagnostic import count_prices_above_initial_allocation


def test_static_threshold_and_equal_price_are_distinct():
    x = count_prices_above_initial_allocation(['4999.9', '5000', '5000.1'])
    assert x['initial_allocation_yen'] == '5000.00'
    assert (x['close_above_allocation'], x['close_at_or_below_allocation']) == (1, 2)
    assert x['qualified_for_real_data'] is False and x['pnl_runs'] == 0


@pytest.mark.parametrize('prices', [[], ['NaN'], ['Infinity'], ['0'], ['-1'], ['bad']])
def test_invalid_prices_are_rejected(prices):
    with pytest.raises(ValueError):
        count_prices_above_initial_allocation(prices)

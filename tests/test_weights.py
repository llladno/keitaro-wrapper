import pytest

from app.services.weights import WeightItem, distribute, rebalance


@pytest.mark.parametrize(
    "total,n,expected",
    [
        (100, 1, [100]),
        (100, 3, [34, 33, 33]),
        (100, 4, [25, 25, 25, 25]),
        (75, 2, [38, 37]),
        (0, 3, [0, 0, 0]),
        (100, 0, []),
    ],
)
def test_distribute(total, n, expected):
    assert distribute(total, n) == expected


@pytest.mark.parametrize("n", range(1, 13))
def test_rebalance_unpinned_sums_to_100_and_is_even(n):
    result = rebalance([WeightItem(i, 0, False) for i in range(n)])
    values = list(result.shares.values())
    assert sum(values) == 100
    assert max(values) - min(values) <= 1
    assert not result.pins_released


def test_rebalance_empty():
    result = rebalance([])
    assert result.shares == {} and result.pins == {} and not result.pins_released


def test_pinned_share_is_kept_and_rest_share_the_remainder():
    items = [WeightItem(1, 25, True), WeightItem(2, 0, False), WeightItem(3, 0, False)]
    result = rebalance(items)
    assert result.shares == {1: 25, 2: 38, 3: 37}
    assert result.pins == {1: True, 2: False, 3: False}


def test_all_pinned_releases_pins_and_equalizes():
    items = [WeightItem(1, 60, True), WeightItem(2, 15, True)]
    result = rebalance(items)
    assert result.shares == {1: 50, 2: 50}
    assert result.pins == {1: False, 2: False}
    assert result.pins_released


def test_pinned_over_100_leaves_zero_for_free_offers():
    items = [WeightItem(1, 70, True), WeightItem(2, 50, True), WeightItem(3, 0, False)]
    result = rebalance(items)
    assert result.shares[3] == 0

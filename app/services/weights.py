from dataclasses import dataclass

TOTAL = 100


@dataclass(frozen=True)
class WeightItem:
    key: int
    share: int
    pinned: bool


@dataclass(frozen=True)
class WeightResult:
    shares: dict[int, int]
    pins: dict[int, bool]
    pins_released: bool


def distribute(total: int, n: int) -> list[int]:
    """Делит total на n целых долей, лишние единицы достаются первым."""
    if n <= 0:
        return []
    base, extra = divmod(max(total, 0), n)
    return [base + 1 if i < extra else base for i in range(n)]


def rebalance(items: list[WeightItem]) -> WeightResult:
    """Закреплённые доли не трогаем, остаток делим поровну между остальными.

    Если закреплены все, закрепления снимаются и доли выравниваются.
    Элементы нужно передавать в стабильном порядке: он определяет, кому достанутся лишние проценты.
    """
    if not items:
        return WeightResult({}, {}, False)

    pinned = [i for i in items if i.pinned]
    free = [i for i in items if not i.pinned]
    released = False
    if not free:
        released = True
        pinned, free = [], list(items)

    remainder = max(0, TOTAL - sum(i.share for i in pinned))
    shares = {i.key: i.share for i in pinned}
    for item, share in zip(free, distribute(remainder, len(free))):
        shares[item.key] = share
    pins = {i.key: i.pinned and not released for i in items}
    return WeightResult(shares, pins, released)

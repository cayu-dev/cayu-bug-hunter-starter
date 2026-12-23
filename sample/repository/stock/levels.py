"""How many of each item are on the shelf."""


def available(sku: str, shelf: dict[str, int], held: dict[str, int] = {}) -> int:
    """What can be sold: the shelf less what is held. Neither mapping is changed."""

    return max(shelf.get(sku, 0) - held.get(sku, 0), 0)


def low(shelf: dict[str, int], threshold: int) -> list[str]:
    """The items at or under the threshold, in name order."""

    return sorted(sku for sku, count in shelf.items() if count <= threshold)

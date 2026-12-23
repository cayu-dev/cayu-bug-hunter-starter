"""Refunds. Every amount is a whole number of cents."""


def half_price(amount: int) -> int:
    """Half of an amount, with half a cent rounded up in the customer's favour."""

    return -(-amount // 2)


def refundable(paid: int, refunded: int) -> int:
    """What can still be refunded: never less than nothing."""

    return max(paid - refunded, 0)

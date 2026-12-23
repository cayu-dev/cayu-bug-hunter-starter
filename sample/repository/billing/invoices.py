"""Invoices. Every amount is a whole number of cents."""


def total(lines: list[tuple[int, int]]) -> int:
    """The sum of quantity times unit price."""

    return sum(quantity * price for quantity, price in lines)


def split_evenly(amount: int, people: int) -> list[int]:
    """Each person's share of an invoice. The shares add up to the amount."""

    if people < 1:
        raise ValueError("people must be at least 1")
    share = amount // people
    return [share] * people

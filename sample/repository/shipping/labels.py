"""Labels for parcels."""


def next_label(order: str, taken: set[str]) -> str:
    """The first label for this order that isn't taken: A-100, A-100-2, A-100-3."""

    if order not in taken:
        return order
    number = 2
    while True:
        label = f"{order}-{number}"
        if label not in taken:
            return label
        number += 1

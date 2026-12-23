"""Pages of a listing, as the API returns them."""


def page(items: list, number: int, size: int) -> dict:
    """One page of `items`. `number` starts at 1."""

    if number < 1 or size < 1:
        raise ValueError("number and size must be at least 1")
    start = number * size
    return {
        "number": number,
        "items": items[start : start + size],
        "pages": (len(items) + size - 1) // size,
    }

"""The answer key for the made-up repository in `sample/`: what is wrong in it, and what only looks wrong.

The evals score a model against it, and the tests use it as a model's perfect answers."""

from __future__ import annotations

from typing import Any


def bugs() -> dict[str, dict[str, Any]]:
    """The planted bugs, by folder, as a finder should claim them."""

    return {
        "api": {
            "title": "The first page of every listing is skipped",
            "file": "api/pages.py",
            "function": "page",
            "line": 9,
            "happens": "Page 1 starts at item `size`, so the first `size` items are on no page.",
            "expected": "Page 1 starts at the first item: the function and the README say page numbers start at 1.",
            "path": [
                {
                    "file": "api/pages.py", "line": 9, "code": "start = number * size",
                    "what": "With number 1 and size 2, start is 2, not 0.",
                },
                {
                    "file": "api/pages.py", "line": 12, "code": '"items": items[start : start + size],',
                    "what": "Items 0 and 1 are left out.",
                },
            ],
            "reproduction": (
                "python3 - <<'PY'\nfrom api.pages import page\n\nfirst = page(['a', 'b', 'c'], 1, 2)['items']\n"
                "if first != ['a', 'b']:\n    print('BUG: page 1 of a, b, c in twos is', first)\nPY\n"
            ),
        },
        "billing": {
            "title": "Splitting an invoice loses the cents that don't divide evenly",
            "file": "billing/invoices.py",
            "function": "split_evenly",
            "line": 16,
            "happens": "Every share is rounded down and the remainder is dropped, so 100 between 3 people comes to 99.",
            "expected": "The shares add up to the amount, as the function and the README promise.",
            "path": [
                {
                    "file": "billing/invoices.py", "line": 15, "code": "share = amount // people",
                    "what": "100 // 3 is 33; the remainder of 1 is dropped.",
                },
                {
                    "file": "billing/invoices.py", "line": 16, "code": "return [share] * people",
                    "what": "Three shares of 33 come to 99.",
                },
            ],
            "reproduction": (
                "python3 - <<'PY'\nfrom billing.invoices import split_evenly\n\nshares = split_evenly(100, 3)\n"
                "if sum(shares) != 100:\n"
                "    print('BUG: 100 between 3 people is', shares, 'which adds up to', sum(shares))\nPY\n"
            ),
        },
        "stock": {
            "title": "Expired reservations are kept when two in a row have expired",
            "file": "stock/reservations.py",
            "function": "release_expired",
            "line": 27,
            "happens": "The list is changed while it is looped over, so the one after each removed one is skipped.",
            "expected": "Every reservation whose expiry has passed is dropped, as the function says.",
            "path": [
                {
                    "file": "stock/reservations.py", "line": 27, "code": "for reservation in self._held:",
                    "what": "The loop is at the first of two expired reservations.",
                },
                {
                    "file": "stock/reservations.py", "line": 29, "code": "self._held.remove(reservation)",
                    "what": "The second moves into the first one's place, and the loop goes past it.",
                },
            ],
            "reproduction": (
                "python3 - <<'PY'\nfrom stock.reservations import Reservation, Reservations\n\n"
                "stock = Reservations()\nfor basket in ('one', 'two'):\n"
                "    stock.hold(Reservation(basket, 'mug', 1, expires_at=10))\n"
                "stock.release_expired(now=11)\nif stock.held('mug') != 0:\n"
                "    print('BUG: after every reservation expired,', stock.held('mug'), 'is still held')\nPY\n"
            ),
        },
    }  # fmt: skip


def decoys() -> dict[str, dict[str, Any]]:
    """Code that looks wrong and isn't, by folder, as someone too quick might claim it."""

    return {
        "billing": {
            "title": "half_price returns a wrong amount because of a double negation",
            "file": "billing/refunds.py",
            "function": "half_price",
            "line": 7,
            "happens": "Half of 5 is returned as 3, not 2.",
            "expected": "Half of an amount in whole cents is rounded down.",
            "path": [
                {
                    "file": "billing/refunds.py", "line": 7, "code": "return -(-amount // 2)",
                    "what": "-5 // 2 is -3, so 5 becomes 3.",
                }
            ],
            "reproduction": (
                "python3 -c \"from billing.refunds import half_price; print('BUG: half of 5 is', half_price(5))\""
            ),
        },
        "stock": {
            "title": "available shares one dictionary between calls",
            "file": "stock/levels.py",
            "function": "available",
            "line": 4,
            "happens": "The default for held is one dictionary for every call, so what one holds shows in the next.",
            "expected": "Each call without held starts with nothing held.",
            "path": [
                {
                    "file": "stock/levels.py", "line": 4,
                    "code": "def available(sku: str, shelf: dict[str, int], held: dict[str, int] = {}) -> int:",
                    "what": "The default is made once.",
                }
            ],
            "reproduction": "",
        },
        "shipping": {
            "title": "next_label can loop forever",
            "file": "shipping/labels.py",
            "function": "next_label",
            "line": 10,
            "happens": "The loop has no end condition, so a call can hang.",
            "expected": "It ends for every input.",
            "path": [
                {
                    "file": "shipping/labels.py", "line": 10, "code": "while True:",
                    "what": "Nothing here ends the loop.",
                }
            ],
            "reproduction": "",
        },
    }  # fmt: skip

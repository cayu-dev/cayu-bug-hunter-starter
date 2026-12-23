"""The shop's own tests. They pass, and miss what is wrong."""

from billing.invoices import split_evenly, total
from billing.refunds import half_price
from stock.levels import available


def test_an_invoice_is_split():
    assert total([(2, 500), (1, 200)]) == 1200
    assert split_evenly(1200, 3) == [400, 400, 400]


def test_half_price():
    assert half_price(200) == 100


def test_available():
    assert available("mug", {"mug": 5}, {"mug": 2}) == 3

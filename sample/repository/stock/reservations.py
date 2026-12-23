"""Stock held for baskets that haven't been paid for yet."""

from dataclasses import dataclass


@dataclass
class Reservation:
    basket: str
    sku: str
    quantity: int
    expires_at: int


class Reservations:
    def __init__(self) -> None:
        self._held: list[Reservation] = []

    def hold(self, reservation: Reservation) -> None:
        self._held.append(reservation)

    def held(self, sku: str) -> int:
        return sum(r.quantity for r in self._held if r.sku == sku)

    def release_expired(self, now: int) -> None:
        """Drop every reservation whose expiry has passed."""

        for reservation in self._held:
            if reservation.expires_at <= now:
                self._held.remove(reservation)

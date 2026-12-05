import time

from .guest import Guest
from .domain import Reservation
from .contracts import IReservationStore
from .date_range import DateRange
from hotel_booking.rooms import Room
from .booking_result import BookingResult
from hotel_booking.notifications import Confirmation, INotificationSender           


class BookingService:
    def __init__(
        self,
        rooms: list[Room],
        store: IReservationStore,
        email: INotificationSender,
        slow_step_seconds: float = 0,
    ) -> None:
        self.rooms = rooms
        self.store = store
        self.email = email
        self.slow_step_seconds = slow_step_seconds

    def find_free_rooms(self, stay: DateRange) -> list[Room]:
        return [
            room
            for room in self.rooms
            if not self.store.has_overlap(room, stay)
        ]

    def reserve(
        self,
        guest: Guest,
        room: Room,
        stay: DateRange,
    ) -> BookingResult:
        if not stay.is_valid():
            return BookingResult("InvalidDates")

        lock = getattr(self.store, "lock_room", None)
        if lock is not None:
            lock(room)

        if self.store.has_overlap(room, stay):
            return BookingResult("Unavailable")

        time.sleep(self.slow_step_seconds)

        generate = getattr(self.store, "next_id", None)
        reservation_id = (
            generate() if generate is not None
            else f"R{101 + self.store.count()}"
        )

        reservation = Reservation(
            reservation_id,
            guest,
            room,
            stay,
        )

        self.store.save(reservation)

        try:
            self.email.send_confirmation(
                Confirmation(
                    reservation_id=reservation.id,
                    guest_email=reservation.guest.email,
                    room_number=reservation.room.number,
                )
            )
        except Exception:
            return BookingResult(
                "Accepted",
                reservation.id,
                notification_failed=True,
            )

        return BookingResult("Accepted", reservation.id)

    def cancel(self, reservation_id: str) -> bool:
        reservation = self.store.find(reservation_id)
        return reservation is not None and reservation.cancel()

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from hotel_booking.reservations import BookingService, DateRange, Guest
from hotel_booking.reservations.internal import PostgresReservationStore
from hotel_booking.notifications.internal import EmailNotificationSender
from hotel_booking.rooms import Room


class P09ConcurrencyTests(unittest.TestCase):

    def test_last_room_conflict_and_retry(self):
        port = os.getenv("HOTEL_DB_PORT", "5432")
        engine = create_engine(
            f"postgresql+psycopg://hotel:hotel@localhost:{port}/hotel",
            isolation_level="READ COMMITTED",
        )

        room = Room(f"P09-{uuid4().hex[:12]}", "Standard")
        stay = DateRange(date(2027, 1, 10), date(2027, 1, 12))
        barrier = Barrier(2)

        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO rooms (number, type) VALUES (:n, :t)"),
                {"n": room.number, "t": room.type},
            )

        def reserve(name, concurrent=False):
            with Session(engine) as session:
                store = PostgresReservationStore(session, [room])
                service = BookingService(
                    [room], store, EmailNotificationSender(),
                    slow_step_seconds=0.2,
                )

                if concurrent:
                    barrier.wait(timeout=10)

                result = service.reserve(
                    Guest(name, f"{name.lower()}@example.com"),
                    room,
                    stay,
                )
                store.save_changes()
                return result

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(reserve, "Alex", True)
                b = pool.submit(reserve, "Emma", True)
                results = [a.result(), b.result()]

            outcomes = sorted(r.outcome for r in results)
            self.assertEqual(["Accepted", "Unavailable"], outcomes)

            retry = reserve("Retry")
            self.assertEqual("Unavailable", retry.outcome)

            with Session(engine) as session:
                store = PostgresReservationStore(session, [room])
                self.assertEqual(1, store.count_confirmed(room, stay))

            print("\nP09 evidence:")
            print("Concurrent outcomes:", outcomes)
            print("Retry:", retry.outcome)
            print("Confirmed reservations: 1")
            print("Invariant: PASSED")

        finally:
            with engine.begin() as conn:
                conn.execute(
                    text("DELETE FROM reservations WHERE room = :n"),
                    {"n": room.number},
                )
                conn.execute(
                    text("DELETE FROM rooms WHERE number = :n"),
                    {"n": room.number},
                )
            engine.dispose()


if __name__ == "__main__":
    unittest.main()

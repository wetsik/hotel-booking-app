import os
import time
import unittest

from contextlib import contextmanager
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from hotel_booking.api import (
    create_app, Stats, CountingReservationStore
)
from hotel_booking.api_cache import AvailabilityCache
from hotel_booking.notifications.internal import EmailNotificationSender
from hotel_booking.reservations import BookingService
from hotel_booking.reservations.internal import PostgresReservationStore
from hotel_booking.rooms import Room
from test_api import InMemoryKeyValueStore


class P12ReplicaTests(unittest.TestCase):

    def setUp(self):
        self.primary = create_engine(
            "postgresql+psycopg://hotel:hotel@localhost:"
            + os.getenv("HOTEL_DB_PORT", "5432") + "/hotel"
        )

        self.replica = create_engine(
            "postgresql+psycopg://hotel:hotel@localhost:"
            + os.getenv("HOTEL_REPLICA_PORT", "15433") + "/hotel"
        )

        self.room = Room(
            "P12-" + uuid4().hex, "Standard"
        )

        self.rooms = [self.room]
        self.stats = Stats()

        with self.primary.begin() as conn:
            conn.execute(
                text("INSERT INTO rooms VALUES (:n, :t)"),
                {"n": self.room.number, "t": self.room.type},
            )

        self.wait_replay()

        @contextmanager
        def primary_uow():
            with Session(self.primary) as session:
                store = PostgresReservationStore(
                    session, self.rooms
                )

                yield BookingService(
                    self.rooms,
                    CountingReservationStore(store, self.stats),
                    EmailNotificationSender(),
                )

                store.save_changes()

        @contextmanager
        def replica_uow():
            with Session(self.replica) as session:
                store = PostgresReservationStore(
                    session, self.rooms
                )

                yield BookingService(
                    self.rooms,
                    CountingReservationStore(store, self.stats),
                    EmailNotificationSender(),
                )

        self.client = TestClient(
            create_app(
                self.rooms,
                primary_uow,
                self.stats,
                AvailabilityCache(InMemoryKeyValueStore()),
                replica_unit_of_work=replica_uow,
            )
        )

    def scalar(self, engine, sql):
        with engine.connect() as conn:
            return conn.execute(text(sql)).scalar()

    def wait_replay(self):
        target = self.scalar(
            self.primary,
            "SELECT pg_current_wal_lsn()::text"
        )

        deadline = time.monotonic() + 15

        while time.monotonic() < deadline:
            with self.replica.connect() as conn:
                ready = conn.execute(
                    text("""
                        SELECT pg_last_wal_replay_lsn()
                            >= CAST(:lsn AS pg_lsn)
                    """),
                    {"lsn": target},
                ).scalar()

            if ready:
                return

            time.sleep(0.05)

        self.fail("Replica did not catch up")

    def pause(self):
        self.scalar(
            self.replica,
            "SELECT pg_wal_replay_pause()"
        )

        deadline = time.monotonic() + 10

        while time.monotonic() < deadline:
            state = self.scalar(
                self.replica,
                "SELECT pg_get_wal_replay_pause_state()"
            )

            if state == "paused":
                return

            time.sleep(0.05)

        self.fail("Replica replay did not pause")

    def resume(self):
        self.scalar(
            self.replica,
            "SELECT pg_wal_replay_resume()"
        )

    def book(self):
        response = self.client.post(
            "/reservations",
            json={
                "guestName": "Maya",
                "guestEmail": "maya@example.com",
                "room": self.room.number,
                "checkIn": "2027-03-10",
                "checkOut": "2027-03-12",
            },
        )

        self.assertEqual(201, response.status_code)
        self.assertIn("hotel-wrote-at", response.cookies)

        return response.json()["id"]

    def test_streaming_replication(self):
        self.assertFalse(
            self.scalar(
                self.primary,
                "SELECT pg_is_in_recovery()"
            )
        )

        self.assertTrue(
            self.scalar(
                self.replica,
                "SELECT pg_is_in_recovery()"
            )
        )

        self.assertGreaterEqual(
            self.scalar(
                self.primary,
                "SELECT count(*) FROM pg_stat_replication "
                "WHERE state = 'streaming'"
            ),
            1,
        )

        print("\nStreaming replication: PASSED")

    def test_read_your_writes(self):
        self.pause()

        reservation_id = self.book()
        url = f"/reservations/{reservation_id}"

        fresh = self.client.get(url)

        self.assertEqual(200, fresh.status_code)
        self.assertEqual(
            "primary", fresh.headers["Hotel-Read-From"]
        )

        self.client.cookies.clear()

        stale = self.client.get(url)

        self.assertEqual(404, stale.status_code)
        self.assertEqual(
            "replica", stale.headers["Hotel-Read-From"]
        )

        print("\nPaused replica: 404")
        print("Recent-write cookie: 200 from primary")

    def test_expired_cookie_uses_replica(self):
        self.pause()

        reservation_id = self.book()

        self.client.cookies.clear()
        self.client.cookies.set(
            "hotel-wrote-at", str(time.time() - 6)
        )

        response = self.client.get(
            f"/reservations/{reservation_id}"
        )

        self.assertEqual(404, response.status_code)
        self.assertEqual(
            "replica", response.headers["Hotel-Read-From"]
        )

        print("\nExpired cookie: replica selected")

    def test_replica_catches_up(self):
        self.pause()
        reservation_id = self.book()

        self.resume()
        self.wait_replay()

        self.client.cookies.clear()

        response = self.client.get(
            f"/reservations/{reservation_id}"
        )

        self.assertEqual(200, response.status_code)
        self.assertEqual(
            "replica", response.headers["Hotel-Read-From"]
        )
        self.assertEqual(
            reservation_id, response.json()["id"]
        )

        print("\nReplica caught up: 200")

    def tearDown(self):
        try:
            self.resume()
            self.client.close()

            with self.primary.begin() as conn:
                conn.execute(
                    text(
                        "DELETE FROM reservations "
                        "WHERE room = :r"
                    ),
                    {"r": self.room.number},
                )

                conn.execute(
                    text(
                        "DELETE FROM rooms WHERE number = :r"
                    ),
                    {"r": self.room.number},
                )
        finally:
            self.primary.dispose()
            self.replica.dispose()


if __name__ == "__main__":
    unittest.main()

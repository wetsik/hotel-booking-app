import asyncio
import os
import unittest

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import httpx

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
from hotel_booking.retry import post_with_retry
from test_api import InMemoryKeyValueStore


class P11IdempotencyTests(unittest.TestCase):

    def setUp(self):
        port = os.getenv("HOTEL_DB_PORT", "5432")

        self.engine = create_engine(
            f"postgresql+psycopg://hotel:hotel@localhost:{port}/hotel",
            isolation_level="READ COMMITTED",
        )

        self.prefix = f"P11-{uuid4().hex}"
        self.key = self.prefix + "-key"

        self.rooms = [
            Room(self.prefix + "-A", "Standard"),
            Room(self.prefix + "-B", "Deluxe"),
        ]

        with self.engine.begin() as conn:
            for room in self.rooms:
                conn.execute(
                    text(
                        "INSERT INTO rooms (number, type) "
                        "VALUES (:n, :t)"
                    ),
                    {"n": room.number, "t": room.type},
                )

        stats = Stats()
        notifications = EmailNotificationSender()

        @contextmanager
        def unit_of_work():
            with Session(self.engine) as session:
                store = PostgresReservationStore(
                    session, self.rooms
                )

                yield BookingService(
                    self.rooms,
                    CountingReservationStore(store, stats),
                    notifications,
                    slow_step_seconds=0.1,
                )

                store.save_changes()

        self.app = create_app(
            self.rooms,
            unit_of_work,
            stats,
            AvailabilityCache(InMemoryKeyValueStore()),
        )

        self.client = TestClient(self.app)

        self.payload = {
            "guestName": "Maya",
            "guestEmail": "maya@example.com",
            "room": self.rooms[0].number,
            "checkIn": "2027-01-10",
            "checkOut": "2027-01-12",
        }

    def tearDown(self):
        self.client.close()

        with self.engine.begin() as conn:
            conn.execute(
                text("DELETE FROM idempotency_keys WHERE key = :k"),
                {"k": self.key},
            )

            for room in self.rooms:
                conn.execute(
                    text("DELETE FROM reservations WHERE room = :r"),
                    {"r": room.number},
                )

                conn.execute(
                    text("DELETE FROM rooms WHERE number = :r"),
                    {"r": room.number},
                )

        self.engine.dispose()

    def post(self, payload=None, client=None):
        return (client or self.client).post(
            "/reservations",
            json=payload if payload is not None else self.payload,
            headers={"Idempotency-Key": self.key},
        )

    def assert_single_booking_and_key(self):
        with self.engine.connect() as conn:
            bookings = conn.execute(
                text("""
                    SELECT count(*) FROM reservations
                    WHERE room IN (:a, :b)
                """),
                {
                    "a": self.rooms[0].number,
                    "b": self.rooms[1].number,
                },
            ).scalar_one()

            keys = conn.execute(
                text("""
                    SELECT count(*) FROM idempotency_keys
                    WHERE key = :k
                """),
                {"k": self.key},
            ).scalar_one()

        self.assertEqual(1, bookings)
        self.assertEqual(1, keys)

        print("\nReservations:", bookings, "Keys:", keys)

    def test_lost_response_safe_retry(self):
        first = self.post()
        retry = self.post()

        self.assertEqual(201, first.status_code)
        self.assertEqual(201, retry.status_code)
        self.assertEqual(first.content, retry.content)

        self.assert_single_booking_and_key()

        print("Lost response retry: 201 -> 201")
        print("Byte-for-byte response: PASSED")

    def test_reused_key_different_payload(self):
        first = self.post()

        changed = {
            **self.payload,
            "room": self.rooms[1].number,
        }

        retry = self.post(changed)

        self.assertEqual(201, first.status_code)
        self.assertEqual(422, retry.status_code)
        self.assert_single_booking_and_key()

        print("Different payload: 422")

    def test_concurrent_identical_key(self):
        barrier = Barrier(2)

        def send():
            with TestClient(self.app) as client:
                barrier.wait(timeout=10)
                return self.post(client=client)

        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(send)
            b = pool.submit(send)

            first = a.result()
            second = b.result()

        self.assertEqual(201, first.status_code)
        self.assertEqual(201, second.status_code)
        self.assertEqual(first.content, second.content)

        self.assert_single_booking_and_key()

        print("Concurrent identical requests: 201, 201")


class P11RetryTests(unittest.IsolatedAsyncioTestCase):

    async def test_backoff_jitter_deadline(self):
        attempts = []

        async def handler(request):
            attempts.append(
                request.headers["Idempotency-Key"]
            )

            if len(attempts) == 1:
                raise httpx.ReadError(
                    "Lost response", request=request
                )

            if len(attempts) == 2:
                return httpx.Response(503)

            return httpx.Response(201, json={"id": "R101"})

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:

            with patch(
                "hotel_booking.retry.random.uniform",
                return_value=0,
            ) as jitter:

                response = await post_with_retry(
                    client,
                    "http://hotel/reservations",
                    {"room": "R7"},
                    "k-7f3a",
                    deadline_seconds=1,
                    base_delay=0.01,
                )

                self.assertEqual(201, response.status_code)
                self.assertEqual(["k-7f3a"] * 3, attempts)

                self.assertEqual(
                    [(0, 0.01), (0, 0.02)],
                    [c.args for c in jitter.call_args_list],
                )

        async def slow_handler(request):
            await asyncio.sleep(1)
            return httpx.Response(503)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(slow_handler)
        ) as client:
            with self.assertRaises(TimeoutError):
                await post_with_retry(
                    client,
                    "http://hotel/reservations",
                    {},
                    "deadline-test",
                    deadline_seconds=0.05,
                )

        print("\nRetry attempts:", len(attempts))
        print("Exponential backoff: PASSED")
        print("Full jitter bounds: PASSED")
        print("Deadline: PASSED")


if __name__ == "__main__":
    unittest.main()

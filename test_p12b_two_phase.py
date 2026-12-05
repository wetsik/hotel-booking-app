import subprocess
import sys
import time
import unittest

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg

from hotel_booking.two_phase import (
    HOTEL_DSN, PAYMENT_DSN,
    book, recover,
)


class P12bTests(unittest.TestCase):

    def setUp(self):
        self.gid = "P12B-" + uuid4().hex
        self.room = self.gid

        with psycopg.connect(HOTEL_DSN) as conn:
            conn.execute(
                "INSERT INTO rooms VALUES (%s, 'Standard')",
                (self.room,),
            )

    def counts(self):
        with psycopg.connect(HOTEL_DSN) as hotel:
            bookings = hotel.execute(
                "SELECT count(*) FROM reservations WHERE id = %s",
                (self.gid,),
            ).fetchone()[0]

        with psycopg.connect(PAYMENT_DSN) as payments:
            deposits = payments.execute(
                "SELECT count(*) FROM deposits WHERE booking_id = %s",
                (self.gid,),
            ).fetchone()[0]

        return bookings, deposits

    def test_both_commit(self):
        book(self.gid, self.room)
        self.assertEqual((1, 1), self.counts())

        with psycopg.connect(PAYMENT_DSN) as conn:
            amount = conn.execute(
                "SELECT amount_cents FROM deposits WHERE booking_id = %s",
                (self.gid,),
            ).fetchone()[0]

        self.assertEqual(24000, amount)

        print("\n2PC commit: booking=1, deposit=240 EUR")

    def test_neither_commits(self):
        with self.assertRaises(RuntimeError):
            book(self.gid, self.room, fail_before_decision=True)

        self.assertEqual((0, 0), self.counts())

        print("\n2PC rollback: booking=0, deposit=0")

    def crash_coordinator(self):
        result = subprocess.run(
            [
                sys.executable,
                "-m", "hotel_booking.two_phase",
                "crash", self.gid, self.room,
            ],
            timeout=30,
        )

        self.assertEqual(73, result.returncode)

    def test_prepared_transactions_survive_crash(self):
        self.crash_coordinator()
        self.assertEqual((0, 0), self.counts())

        for dsn in (HOTEL_DSN, PAYMENT_DSN):
            with psycopg.connect(dsn) as conn:
                prepared = conn.execute(
                    "SELECT count(*) FROM pg_prepared_xacts "
                    "WHERE gid = %s",
                    (self.gid,),
                ).fetchone()[0]

            self.assertEqual(1, prepared)

        recover(self.gid)
        self.assertEqual((1, 1), self.counts())

        print("\nCoordinator crash recovery: PASSED")

    def test_blocking_window_and_recovery(self):
        self.crash_coordinator()

        def competing_booking():
            with psycopg.connect(
                HOTEL_DSN,
                application_name=self.gid + "-omar",
            ) as conn:
                conn.execute(
                    "SET statement_timeout = '15s'"
                )

                conn.execute(
                    "SELECT number FROM rooms "
                    "WHERE number = %s FOR UPDATE",
                    (self.room,),
                )

                occupied = conn.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM reservations
                        WHERE room = %s
                        AND status = 'Confirmed'
                        AND check_in < DATE '2027-04-14'
                        AND check_out > DATE '2027-04-12'
                    )
                    """,
                    (self.room,),
                ).fetchone()[0]

                return 409 if occupied else 201

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(competing_booking)

            try:
                deadline = time.monotonic() + 5
                blocked = False

                with psycopg.connect(
                    HOTEL_DSN, autocommit=True
                ) as admin:
                    while time.monotonic() < deadline:
                        blocked = admin.execute(
                            """
                            SELECT EXISTS (
                                SELECT 1 FROM pg_stat_activity
                                WHERE application_name = %s
                                AND wait_event_type = 'Lock'
                            )
                            """,
                            (self.gid + "-omar",),
                        ).fetchone()[0]

                        if blocked:
                            break

                        time.sleep(0.05)

                    orphan_locks = admin.execute(
                        """
                        SELECT count(*) FROM pg_locks
                        WHERE pid IS NULL AND granted
                        """
                    ).fetchone()[0]

                self.assertTrue(blocked)
                self.assertGreater(orphan_locks, 0)

                time.sleep(0.5)
                self.assertFalse(future.done())

                print("\nCompeting booking blocked: PASSED")
                print("Granted locks without PID:", orphan_locks)

            finally:
                recover(self.gid)

            self.assertEqual(409, future.result(timeout=10))

        self.assertEqual((1, 1), self.counts())

        print("After recovery: 409")

    def tearDown(self):
        recover(self.gid)

        with psycopg.connect(HOTEL_DSN) as conn:
            conn.execute(
                "DELETE FROM reservations WHERE id = %s",
                (self.gid,),
            )
            conn.execute(
                "DELETE FROM decisions WHERE gid = %s",
                (self.gid,),
            )
            conn.execute(
                "DELETE FROM rooms WHERE number = %s",
                (self.room,),
            )

        with psycopg.connect(PAYMENT_DSN) as conn:
            conn.execute(
                "DELETE FROM deposits WHERE booking_id = %s",
                (self.gid,),
            )


if __name__ == "__main__":
    unittest.main()

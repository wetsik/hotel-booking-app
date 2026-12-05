import subprocess
import sys
import ast
import unittest

from uuid import uuid4

import psycopg

from hotel_booking.two_phase import HOTEL_DSN, PAYMENT_DSN
from hotel_booking.outbox import (
    broker, book_with_outbox, relay, consume
)
from hotel_booking.saga import (
    hold, run, charge, recover_all
)
from hotel_booking.version_vectors import (
    compare, increment, merge, apply_edit, get_versions
)


class LabCase(unittest.TestCase):

    def setUp(self):
        self.gid = "P12C-" + uuid4().hex
        self.room = self.gid
        self.card = self.gid
        self.note = self.gid + "-confirmation"
        self.stream = self.gid + "-stream"

        self.addCleanup(self.cleanup)

        with psycopg.connect(HOTEL_DSN) as conn:
            conn.execute(
                "INSERT INTO rooms VALUES (%s, 'Standard')",
                (self.room,),
            )

        with psycopg.connect(PAYMENT_DSN) as conn:
            conn.execute(
                "INSERT INTO cards VALUES (%s, 'open')",
                (self.card,),
            )

    def scalar(self, sql, args=(), dsn=HOTEL_DSN):
        with psycopg.connect(dsn) as conn:
            return conn.execute(sql, args).fetchone()[0]

    def execute(self, sql, args=(), dsn=HOTEL_DSN):
        with psycopg.connect(dsn) as conn:
            conn.execute(sql, args)

    def cleanup(self):
        broker().delete(self.stream)

        for table, field, value in [
            ("emails", "booking_id", self.gid),
            ("outbox", "booking_id", self.gid),
            ("special_requests", "booking_id", self.gid),
            ("saga_runs", "id", self.gid),
            ("unavailable_rooms", "room", self.room),
            ("reservations", "id", self.gid),
            ("rooms", "number", self.room),
        ]:
            self.execute(
                f"DELETE FROM {table} WHERE {field} = %s",
                (value,),
            )

        self.execute(
            "DELETE FROM card_charges WHERE request_id = %s",
            (self.gid,),
            PAYMENT_DSN,
        )

        self.execute(
            "DELETE FROM cards WHERE id = %s",
            (self.card,),
            PAYMENT_DSN,
        )

    def count(self, table, field, value, dsn=HOTEL_DSN):
        return self.scalar(
            f"SELECT count(*) FROM {table} WHERE {field} = %s",
            (value,),
            dsn,
        )


class OutboxTests(LabCase):

    def test_booking_and_outbox_commit(self):
        book_with_outbox(self.gid, self.room)

        self.assertEqual(
            1, self.count("reservations", "id", self.gid)
        )

        self.assertEqual(
            1, self.count("outbox", "note_id", self.note)
        )

        print("\nBooking and outbox atomic commit: PASSED")

    def test_booking_and_outbox_rollback(self):
        with self.assertRaises(RuntimeError):
            book_with_outbox(self.gid, self.room, fail=True)

        self.assertEqual(
            0, self.count("reservations", "id", self.gid)
        )

        self.assertEqual(
            0, self.count("outbox", "note_id", self.note)
        )

        print("\nBooking and outbox rollback: PASSED")

    def test_publish_crash_and_duplicate_delivery(self):
        book_with_outbox(self.gid, self.room)

        result = subprocess.run(
            [
                sys.executable, "-c",
                "from hotel_booking.outbox import relay; "
                "import sys; relay(sys.argv[1], crash='process', "
                "note_id=sys.argv[2])",
                self.stream, self.note,
            ],
            timeout=30,
        )
        self.assertEqual(74, result.returncode)
        print("Actual relay process crash: PASSED")

        self.assertFalse(
            self.scalar(
                "SELECT sent FROM outbox WHERE note_id = %s",
                (self.note,),
            )
        )

        relay(self.stream, note_id=self.note)

        self.assertEqual(2, broker().xlen(self.stream))
        self.assertEqual(1, consume(self.stream))

        self.assertEqual(
            1, self.count("emails", "note_id", self.note)
        )

        self.assertTrue(
            self.scalar(
                "SELECT sent FROM outbox WHERE note_id = %s",
                (self.note,),
            )
        )

        print("Broker deliveries: 2")
        print("Email records: 1")

    def test_consumer_replay_is_idempotent(self):
        book_with_outbox(self.gid, self.room)
        relay(self.stream, note_id=self.note)

        self.assertEqual(1, consume(self.stream))
        self.assertEqual(0, consume(self.stream))

        print("\nConsumer restart deduplication: PASSED")


class SagaTests(LabCase):

    def test_successful_saga(self):
        hold(self.gid, self.room, self.card)

        self.assertEqual("Confirmed", run(self.gid))

        self.assertEqual(
            1, self.count("reservations", "id", self.gid)
        )

        self.assertEqual(
            1, self.count("outbox", "note_id", self.note)
        )

        print("\nSaga confirmed: PASSED")

    def test_declined_card_releases_room(self):
        self.execute(
            "UPDATE cards SET state = 'closed' WHERE id = %s",
            (self.card,),
            PAYMENT_DSN,
        )

        hold(self.gid, self.room, self.card)

        self.assertEqual("Cancelled", run(self.gid))

        self.assertEqual(
            0, self.count("reservations", "id", self.gid)
        )

        self.assertEqual(
            "Released",
            self.scalar(
                "SELECT step FROM saga_runs WHERE id = %s",
                (self.gid,),
            ),
        )

        print("\nDeclined card, room released: PASSED")

    def test_restart_does_not_charge_twice(self):
        hold(self.gid, self.room, self.card)

        result = subprocess.run(
            [
                sys.executable, "-c",
                "from hotel_booking.saga import run; "
                "import sys; run(sys.argv[1], "
                "crash_after_charge='process')",
                self.gid,
            ],
            timeout=30,
        )
        self.assertEqual(75, result.returncode)
        print("Actual saga process crash: PASSED")

        output = subprocess.check_output(
            [sys.executable, "-m", "hotel_booking.saga"],
            text=True,
            timeout=30,
        )
        recovered = ast.literal_eval(
            output.split("Startup recovery:", 1)[1].strip()
        )
        print(output.strip())

        self.assertEqual("Confirmed", recovered[self.gid])

        self.assertEqual(
            1,
            self.count(
                "card_charges", "request_id",
                self.gid, PAYMENT_DSN
            ),
        )

        print("\nRecovered saga, charge count: 1")

    def test_stuck_compensation_in_tray(self):
        hold(self.gid, self.room, self.card)

        result = subprocess.run(
            [
                sys.executable, "-c",
                "from hotel_booking.saga import run; "
                "import sys; run(sys.argv[1], "
                "crash_after_charge='process')",
                self.gid,
            ],
            timeout=30,
        )
        self.assertEqual(75, result.returncode)
        print("Actual saga process crash: PASSED")

        self.execute(
            "INSERT INTO unavailable_rooms VALUES (%s)",
            (self.room,),
        )

        self.execute(
            "UPDATE cards SET state = 'closed' WHERE id = %s",
            (self.card,),
            PAYMENT_DSN,
        )

        output = subprocess.check_output(
            [sys.executable, "-m", "hotel_booking.saga"],
            text=True,
            timeout=30,
        )
        recovered = ast.literal_eval(
            output.split("Startup recovery:", 1)[1].strip()
        )
        print(output.strip())

        self.assertEqual("Stuck", recovered[self.gid])

        self.assertTrue(
            self.scalar(
                "SELECT in_tray FROM saga_runs WHERE id = %s",
                (self.gid,),
            )
        )

        self.assertEqual(
            1,
            self.count(
                "card_charges", "request_id",
                self.gid, PAYMENT_DSN
            ),
        )

        self.assertEqual(
            0, self.count("reservations", "id", self.gid)
        )

        print("\nStuck saga routed to in-tray: PASSED")
        print("Charge count remains 1")


class VectorTests(LabCase):

    def test_equal_vectors(self):
        self.assertEqual(
            "equal", compare({"A": 1}, {"A": 1})
        )

    def test_older_vector(self):
        self.assertEqual(
            "older", compare({"A": 1}, {"A": 2})
        )

    def test_newer_vector(self):
        self.assertEqual(
            "newer", compare({"A": 2}, {"A": 1})
        )

    def test_concurrent_vectors(self):
        self.assertEqual(
            "concurrent", compare({"A": 1}, {"B": 1})
        )

    def test_stale_edit_rejected(self):
        apply_edit(self.gid, "Late arrival", {"A": 2})

        self.assertEqual(
            "Rejected",
            apply_edit(self.gid, "Early arrival", {"A": 1}),
        )

        self.assertEqual(
            "Late arrival", get_versions(self.gid)[0]["value"]
        )

        print("\nStale edit rejected: PASSED")

    def test_concurrent_edits_and_resolution(self):
        a = increment({}, "A")
        b = increment({}, "B")

        self.assertEqual(
            "Accepted",
            apply_edit(self.gid, "Extra pillows", a),
        )

        self.assertEqual(
            "Clash",
            apply_edit(self.gid, "Late checkout", b),
        )

        versions = get_versions(self.gid)

        self.assertEqual(2, len(versions))

        print("\nConcurrent versions:", versions)

        resolved = increment(merge(a, b), "A")

        self.assertEqual(
            "Accepted",
            apply_edit(
                self.gid,
                "Extra pillows and late checkout",
                resolved,
            ),
        )

        self.assertEqual(1, len(get_versions(self.gid)))

        print("Clash resolution:", resolved)


if __name__ == "__main__":
    unittest.main()

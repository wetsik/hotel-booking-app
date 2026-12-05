import time
from pathlib import Path
from statistics import mean
from uuid import uuid4

import psycopg

from hotel_booking.two_phase import (
    HOTEL_DSN, PAYMENT_DSN,
    book, recover,
)


prefix = "P12B-MEASURE-" + uuid4().hex
room = prefix


def plain(gid, fail=False):
    with psycopg.connect(HOTEL_DSN) as conn:
        conn.execute(
            """
            INSERT INTO reservations
            (id, guest_name, guest_email, room,
             check_in, check_out, status)
            VALUES (
                %s, 'Maya', 'maya@example.com',
                %s, DATE '2027-04-11',
                DATE '2027-04-13', 'Confirmed'
            )
            """,
            (gid, room),
        )

    if fail:
        return

    with psycopg.connect(PAYMENT_DSN) as conn:
        conn.execute(
            "INSERT INTO deposits VALUES (%s, 24000, 'EUR')",
            (gid,),
        )


def clean(gid):
    recover(gid)

    with psycopg.connect(HOTEL_DSN) as conn:
        conn.execute(
            "DELETE FROM reservations WHERE id = %s",
            (gid,),
        )
        conn.execute(
            "DELETE FROM decisions WHERE gid = %s",
            (gid,),
        )

    with psycopg.connect(PAYMENT_DSN) as conn:
        conn.execute(
            "DELETE FROM deposits WHERE booking_id = %s",
            (gid,),
        )


with psycopg.connect(HOTEL_DSN) as conn:
    conn.execute(
        "INSERT INTO rooms VALUES (%s, 'Standard')",
        (room,),
    )

try:
    gid = prefix + "-half"

    try:
        plain(gid, fail=True)

        with psycopg.connect(HOTEL_DSN) as conn:
            bookings = conn.execute(
                "SELECT count(*) FROM reservations WHERE id = %s",
                (gid,),
            ).fetchone()[0]

        with psycopg.connect(PAYMENT_DSN) as conn:
            deposits = conn.execute(
                "SELECT count(*) FROM deposits WHERE booking_id = %s",
                (gid,),
            ).fetchone()[0]

        assert (bookings, deposits) == (1, 0)

        print("Plain commit failure: booking=1, deposit=0")

        Path("docs/two-databases.md").write_text(
            f"""# P12b - Two databases

## Actual half-finished booking experiment

1. Booking committed on hotel database.
2. Payment operation deliberately skipped to emulate interruption.
3. Confirmed bookings: {bookings}.
4. Deposits: {deposits}.

Result: inconsistent state reproduced.

This experiment emulates the interruption; it is not
an actual process crash.

## Prepared transaction blocking trace

1. Coordinator prepares hotel transaction.
2. Coordinator prepares payments transaction.
3. Durable commit decision is recorded.
4. Coordinator process terminates.
5. Competing request waits for the prepared room lock.
6. Recovery reads the decision and commits both participants.
7. Competing booking observes the occupied room.

See test_p12b_two_phase.py for the real process crash test.
""",
            encoding="utf-8",
        )
    finally:
        clean(gid)

    plain_times = []
    two_phase_times = []

    for i in range(20):
        gid = f"{prefix}-plain-{i}"

        try:
            start = time.perf_counter()
            plain(gid)
            plain_times.append(
                (time.perf_counter() - start) * 1000
            )
        finally:
            clean(gid)

        gid = f"{prefix}-2pc-{i}"

        try:
            start = time.perf_counter()
            book(gid, room)
            two_phase_times.append(
                (time.perf_counter() - start) * 1000
            )
        finally:
            clean(gid)

    a = mean(plain_times)
    b = mean(two_phase_times)

    report = f"""# P12b - Two-phase commit cost

Environment: PostgreSQL 18, Docker Desktop
Samples per approach: 20

| Approach | Mean | Maximum |
|---|---:|---:|
| Two ordinary commits | {a:.2f} ms | {max(plain_times):.2f} ms |
| Two-phase commit | {b:.2f} ms | {max(two_phase_times):.2f} ms |

Observed overhead: {b-a:.2f} ms
Observed ratio: {b/a:.2f}x

Measurements include connection setup, SQL statements,
decision persistence and transaction coordination.

This measures end-to-end implementation cost, not
the isolated cost of PREPARE TRANSACTION.
The 2PC path also performs the overlap check and
acquires the room lock.
"""

    Path("docs/two-phase-cost.md").write_text(
        report, encoding="utf-8"
    )

    print(report)

finally:
    with psycopg.connect(HOTEL_DSN) as conn:
        conn.execute(
            "DELETE FROM rooms WHERE number = %s",
            (room,),
        )

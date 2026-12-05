import os
import json

import psycopg
import redis

from psycopg.types.json import Jsonb
from hotel_booking.two_phase import HOTEL_DSN


def broker():
    return redis.Redis(
        host="localhost",
        port=int(os.getenv("HOTEL_BROKER_PORT", "16380")),
        decode_responses=True,
    )


def enqueue(conn, booking_id):
    note_id = booking_id + "-confirmation"

    conn.execute(
        """
        INSERT INTO outbox (note_id, booking_id, payload)
        VALUES (%s, %s, %s)
        ON CONFLICT (note_id) DO NOTHING
        """,
        (
            note_id,
            booking_id,
            Jsonb({"type": "BookingConfirmed"}),
        ),
    )

    return note_id


def book_with_outbox(gid, room, fail=False):
    with psycopg.connect(HOTEL_DSN) as conn:
        conn.execute(
            "SELECT number FROM rooms WHERE number = %s FOR UPDATE",
            (room,),
        )

        occupied = conn.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM reservations
                WHERE room = %s AND status = 'Confirmed'
                AND check_in < DATE '2027-05-22'
                AND check_out > DATE '2027-05-20'
            )
            """,
            (room,),
        ).fetchone()[0]

        if occupied:
            raise RuntimeError("Room unavailable")

        conn.execute(
            """
            INSERT INTO reservations
            (id, guest_name, guest_email, room,
             check_in, check_out, status)
            VALUES (
                %s, 'Nora', 'nora@example.com', %s,
                DATE '2027-05-20', DATE '2027-05-22',
                'Confirmed'
            )
            """,
            (gid, room),
        )

        note_id = enqueue(conn, gid)

        if fail:
            raise RuntimeError("Transaction failed")

    return note_id


def relay(stream="hotel:confirmations", crash=False, note_id=None):
    published = 0

    with psycopg.connect(HOTEL_DSN) as conn:
        rows = conn.execute(
            """
            SELECT note_id, booking_id, payload
            FROM outbox
            WHERE NOT sent
            AND (%s::text IS NULL OR note_id = %s)
            FOR UPDATE SKIP LOCKED
            """,
            (note_id, note_id),
        ).fetchall()

        for note, booking, payload in rows:
            broker().xadd(
                stream,
                {
                    "note_id": note,
                    "booking_id": booking,
                    "payload": json.dumps(payload),
                },
            )

            published += 1

            if crash == "process":
                os._exit(74)

            if crash:
                raise RuntimeError("Crash after publish")

            conn.execute(
                "UPDATE outbox SET sent = true WHERE note_id = %s",
                (note,),
            )

    return published


def consume(stream="hotel:confirmations"):
    sent = 0

    for message_id, message in broker().xrange(stream):
        with psycopg.connect(HOTEL_DSN) as conn:
            inserted = conn.execute(
                """
                INSERT INTO emails (note_id, booking_id)
                VALUES (%s, %s)
                ON CONFLICT (note_id) DO NOTHING
                RETURNING note_id
                """,
                (message["note_id"], message["booking_id"]),
            ).fetchone()

        if inserted:
            sent += 1
            print("Email sent:", message["note_id"])
        else:
            print("already handled, no second email")

    return sent

import os
from datetime import date

import psycopg

from hotel_booking.two_phase import HOTEL_DSN, PAYMENT_DSN
from hotel_booking.outbox import enqueue


def hold(gid, room, card_id):
    with psycopg.connect(HOTEL_DSN) as conn:
        locked = conn.execute(
            "SELECT number FROM rooms WHERE number = %s FOR UPDATE",
            (room,),
        ).fetchone()

        if not locked:
            raise RuntimeError("Unknown room")

        existing = conn.execute(
            "SELECT id FROM saga_runs WHERE id = %s",
            (gid,),
        ).fetchone()

        if existing:
            return

        occupied = conn.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM reservations
                WHERE room = %s AND status = 'Confirmed'
                AND check_in < DATE '2027-06-22'
                AND check_out > DATE '2027-06-20'
                UNION ALL
                SELECT 1 FROM saga_runs
                WHERE room = %s AND state = 'Pending'
                AND check_in < DATE '2027-06-22'
                AND check_out > DATE '2027-06-20'
                UNION ALL
                SELECT 1 FROM unavailable_rooms WHERE room = %s
            )
            """,
            (room, room, room),
        ).fetchone()[0]

        if occupied:
            raise RuntimeError("Room unavailable")

        conn.execute(
            """
            INSERT INTO saga_runs
            (id, room, check_in, check_out, state,
             step, card_id, amount_cents)
            VALUES (
                %s, %s, DATE '2027-06-20',
                DATE '2027-06-22', 'Pending',
                'Held', %s, 24000
            )
            """,
            (gid, room, card_id),
        )


def charge(gid, card_id, amount):
    with psycopg.connect(PAYMENT_DSN) as conn:
        card = conn.execute(
            "SELECT state FROM cards WHERE id = %s FOR UPDATE",
            (card_id,),
        ).fetchone()

        existing = conn.execute(
            """
            SELECT state, card_id, amount_cents
            FROM card_charges WHERE request_id = %s
            """,
            (gid,),
        ).fetchone()

        if existing:
            if existing[1:] != (card_id, amount):
                raise RuntimeError("Charge request mismatch")

            return existing[0]

        state = "Charged" if card and card[0] == "open" else "Declined"

        conn.execute(
            "INSERT INTO card_charges VALUES (%s, %s, %s, %s)",
            (gid, card_id, amount, state),
        )

        return state


def refund(gid, card_id):
    with psycopg.connect(PAYMENT_DSN) as conn:
        card = conn.execute(
            "SELECT state FROM cards WHERE id = %s FOR UPDATE",
            (card_id,),
        ).fetchone()

        payment = conn.execute(
            "SELECT state FROM card_charges WHERE request_id = %s",
            (gid,),
        ).fetchone()

        if payment and payment[0] == "Refunded":
            return True

        if not card or card[0] != "open":
            return False

        conn.execute(
            """
            UPDATE card_charges SET state = 'Refunded'
            WHERE request_id = %s AND state = 'Charged'
            """,
            (gid,),
        )

        return True


def run(gid, crash_after_charge=False):
    with psycopg.connect(HOTEL_DSN) as conn:
        row = conn.execute(
            """
            SELECT room, card_id, amount_cents, state,
                   check_in, check_out
            FROM saga_runs WHERE id = %s
            """,
            (gid,),
        ).fetchone()

    if row is None:
        raise RuntimeError("Saga not found")

    room, card, amount, state, start, end = row

    if state != "Pending":
        return state

    result = charge(gid, card, amount)

    if crash_after_charge == "process":
        os._exit(75)

    if crash_after_charge:
        raise RuntimeError("Crash after charge")

    with psycopg.connect(HOTEL_DSN) as conn:
        conn.execute(
            "UPDATE saga_runs SET step = %s WHERE id = %s",
            (result, gid),
        )

    with psycopg.connect(HOTEL_DSN) as conn:
        conn.execute(
            "SELECT number FROM rooms WHERE number = %s FOR UPDATE",
            (room,),
        )

        if result == "Declined":
            conn.execute(
                """
                UPDATE saga_runs
                SET state = 'Cancelled', step = 'Released'
                WHERE id = %s
                """,
                (gid,),
            )
            return "Cancelled"

        unavailable = conn.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM unavailable_rooms WHERE room = %s
                UNION ALL
                SELECT 1 FROM reservations
                WHERE room = %s AND status = 'Confirmed'
                AND id <> %s
                AND check_in < %s AND check_out > %s
            )
            """,
            (room, room, gid, end, start),
        ).fetchone()[0]

        if not unavailable and result == "Charged":
            conn.execute(
                """
                INSERT INTO reservations
                (id, guest_name, guest_email, room,
                 check_in, check_out, status)
                VALUES (
                    %s, 'Maya', 'maya@example.com',
                    %s, %s, %s, 'Confirmed'
                )
                ON CONFLICT (id) DO NOTHING
                """,
                (gid, room, start, end),
            )

            enqueue(conn, gid)

            conn.execute(
                """
                UPDATE saga_runs
                SET state = 'Confirmed', step = 'Completed'
                WHERE id = %s
                """,
                (gid,),
            )

            return "Confirmed"

        conn.execute(
            """
            UPDATE saga_runs SET step = 'Compensating'
            WHERE id = %s
            """,
            (gid,),
        )

    refunded = refund(gid, card)

    with psycopg.connect(HOTEL_DSN) as conn:
        conn.execute(
            """
            UPDATE saga_runs
            SET state = %s, step = %s, in_tray = %s
            WHERE id = %s
            """,
            (
                "Cancelled" if refunded else "Stuck",
                "Released" if refunded else "RefundFailed",
                not refunded,
                gid,
            ),
        )

    return "Cancelled" if refunded else "Stuck"


def recover_all():
    with psycopg.connect(HOTEL_DSN) as conn:
        rows = conn.execute(
            "SELECT id FROM saga_runs WHERE state = 'Pending'"
        ).fetchall()

    return {gid: run(gid) for (gid,) in rows}


if __name__ == "__main__":
    print("Startup recovery:", recover_all())

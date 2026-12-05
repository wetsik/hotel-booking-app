import os
import sys
from datetime import date

import psycopg
from psycopg import sql


HOTEL_DSN = (
    "postgresql://hotel:hotel@localhost:"
    + os.getenv("HOTEL_DB_PORT", "5432")
    + "/hotel"
)

PAYMENT_DSN = (
    "postgresql://hotel:hotel@localhost:"
    + os.getenv("HOTEL_PAYMENT_PORT", "15434")
    + "/payments"
)

NIGHTLY_RATE_CENTS = 12000


def prepare(conn, gid):
    conn.execute(
        sql.SQL("PREPARE TRANSACTION {}").format(
            sql.Literal(gid)
        )
    )


def finish(dsn, gid, decision):
    with psycopg.connect(dsn, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_prepared_xacts "
            "WHERE gid = %s AND database = current_database())",
            (gid,),
        ).fetchone()[0]

        if not exists:
            return

        command = (
            "COMMIT PREPARED {}"
            if decision == "commit"
            else "ROLLBACK PREPARED {}"
        )

        conn.execute(
            sql.SQL(command).format(sql.Literal(gid))
        )


def recover(gid):
    with psycopg.connect(
        HOTEL_DSN, autocommit=True
    ) as coordinator:
        row = coordinator.execute(
            "SELECT decision FROM decisions WHERE gid = %s",
            (gid,),
        ).fetchone()

        if row is None:
            return

        decision = row[0]

        finish(HOTEL_DSN, gid, decision)
        finish(PAYMENT_DSN, gid, decision)

        coordinator.execute(
            "UPDATE decisions SET completed = true WHERE gid = %s",
            (gid,),
        )


def book(
    gid,
    room,
    check_in=date(2027, 4, 11),
    check_out=date(2027, 4, 13),
    fail_before_decision=False,
    crash_after_decision=False,
):
    nights = (check_out - check_in).days

    if nights <= 0:
        raise ValueError("Invalid dates")

    amount = nights * NIGHTLY_RATE_CENTS

    with psycopg.connect(
        HOTEL_DSN, autocommit=True
    ) as coordinator:
        coordinator.execute(
            """
            INSERT INTO decisions (gid, decision)
            VALUES (%s, 'rollback')
            """,
            (gid,),
        )

    try:
        with psycopg.connect(
            HOTEL_DSN, autocommit=True
        ) as hotel, psycopg.connect(
            PAYMENT_DSN, autocommit=True
        ) as payments:

            hotel.execute("BEGIN")
            payments.execute("BEGIN")

            hotel.execute(
                "SELECT number FROM rooms "
                "WHERE number = %s FOR UPDATE",
                (room,),
            )

            occupied = hotel.execute(
                """
                SELECT EXISTS (
                    SELECT 1 FROM reservations
                    WHERE room = %s
                    AND status = 'Confirmed'
                    AND check_in < %s
                    AND check_out > %s
                )
                """,
                (room, check_out, check_in),
            ).fetchone()[0]

            if occupied:
                raise RuntimeError("Room unavailable")

            hotel.execute(
                """
                INSERT INTO reservations
                (id, guest_name, guest_email, room,
                 check_in, check_out, status)
                VALUES (
                    %s, 'Maya', 'maya@example.com',
                    %s, %s, %s, 'Confirmed'
                )
                """,
                (gid, room, check_in, check_out),
            )

            payments.execute(
                """
                INSERT INTO deposits
                (booking_id, amount_cents, currency)
                VALUES (%s, %s, 'EUR')
                """,
                (gid, amount),
            )

            prepare(hotel, gid)
            prepare(payments, gid)

        if fail_before_decision:
            raise RuntimeError("Injected failure before commit decision")

        with psycopg.connect(
            HOTEL_DSN, autocommit=True
        ) as coordinator:
            coordinator.execute(
                """
                UPDATE decisions
                SET decision = 'commit'
                WHERE gid = %s
                """,
                (gid,),
            )

        if crash_after_decision:
            os._exit(73)

    except Exception:
        recover(gid)
        raise

    recover(gid)

    return {
        "id": gid,
        "deposit_cents": amount,
        "currency": "EUR",
    }


if __name__ == "__main__":
    action = sys.argv[1]
    gid = sys.argv[2]

    if action == "crash":
        book(gid, sys.argv[3], crash_after_decision=True)
    elif action == "recover":
        recover(gid)
    elif action == "book":
        print(book(gid, sys.argv[3]))
    else:
        raise SystemExit("Unknown action")

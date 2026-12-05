import psycopg

from psycopg.types.json import Jsonb
from hotel_booking.two_phase import HOTEL_DSN


def compare(a, b):
    keys = set(a) | set(b)

    less = any(
        a.get(k, 0) < b.get(k, 0)
        for k in keys
    )

    greater = any(
        a.get(k, 0) > b.get(k, 0)
        for k in keys
    )

    if less and greater:
        return "concurrent"

    if less:
        return "older"

    if greater:
        return "newer"

    return "equal"


def increment(vector, device):
    return {
        **vector,
        device: vector.get(device, 0) + 1,
    }


def merge(*vectors):
    result = {}

    for vector in vectors:
        for key, value in vector.items():
            result[key] = max(
                result.get(key, 0), value
            )

    return result


def apply_edit(booking_id, value, vector):
    if not vector or any(
        not isinstance(n, int) or n < 0
        for n in vector.values()
    ):
        raise ValueError("Invalid version vector")

    with psycopg.connect(HOTEL_DSN) as conn:
        conn.execute(
            """
            INSERT INTO special_requests (booking_id, versions)
            VALUES (%s, '[]'::jsonb)
            ON CONFLICT (booking_id) DO NOTHING
            """,
            (booking_id,),
        )

        versions = conn.execute(
            """
            SELECT versions FROM special_requests
            WHERE booking_id = %s FOR UPDATE
            """,
            (booking_id,),
        ).fetchone()[0]

        for current in versions:
            relation = compare(vector, current["vector"])

            if relation == "older":
                return "Rejected"

            if relation == "equal":
                if current["value"] == value:
                    return "Duplicate"

                return "Rejected"

        retained = [
            item for item in versions
            if compare(vector, item["vector"]) == "concurrent"
        ]

        retained.append({
            "value": value,
            "vector": vector,
        })

        conn.execute(
            """
            UPDATE special_requests SET versions = %s
            WHERE booking_id = %s
            """,
            (Jsonb(retained), booking_id),
        )

        return "Clash" if len(retained) > 1 else "Accepted"


def get_versions(booking_id):
    with psycopg.connect(HOTEL_DSN) as conn:
        row = conn.execute(
            "SELECT versions FROM special_requests WHERE booking_id = %s",
            (booking_id,),
        ).fetchone()

    return row[0] if row else []

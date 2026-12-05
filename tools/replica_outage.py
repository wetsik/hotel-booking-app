import os
import time
import subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg


port = os.getenv("HOTEL_DB_PORT", "5432")
dsn = f"postgresql://hotel:hotel@localhost:{port}/hotel"
prefix = "P12-OUTAGE-" + uuid4().hex


def compose(*args):
    subprocess.run(
        ["docker", "compose", *args],
        check=True,
        timeout=60,
    )


def write(mode, suffix):
    start = time.perf_counter()

    with psycopg.connect(
        dsn, application_name=prefix
    ) as conn:
        conn.execute(
            "SELECT set_config('synchronous_commit', %s, true)",
            (mode,),
        )

        conn.execute(
            "INSERT INTO rooms VALUES (%s, 'Standard')",
            (prefix + suffix,),
        )

        conn.commit()

    return (time.perf_counter() - start) * 1000


with psycopg.connect(dsn, autocommit=True) as admin:
    try:
        compose("stop", "replica")

        async_ms = write("local", "-async")
        print(f"Async commit without replica: {async_ms:.2f} ms")

        admin.execute(
            "ALTER SYSTEM SET synchronous_standby_names = 'hotel_replica'"
        )
        admin.execute("SELECT pg_reload_conf()")

        deadline = time.monotonic() + 10

        while admin.execute(
            "SHOW synchronous_standby_names"
        ).fetchone()[0] != "hotel_replica":
            if time.monotonic() > deadline:
                raise TimeoutError("Configuration reload failed")
            time.sleep(0.1)

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(write, "on", "-sync")

            try:
                deadline = time.monotonic() + 10
                blocked = False

                while time.monotonic() < deadline:
                    blocked = admin.execute(
                        """
                        SELECT EXISTS (
                            SELECT 1 FROM pg_stat_activity
                            WHERE application_name = %s
                            AND wait_event = 'SyncRep'
                        )
                        """,
                        (prefix,),
                    ).fetchone()[0]

                    if blocked:
                        break

                    time.sleep(0.1)

                assert blocked, "Expected synchronous commit wait"

                time.sleep(2)

                assert not future.done()
                print("Synchronous commit blocked: PASSED")

                compose("start", "replica")

                sync_ms = future.result(timeout=30)
                print(f"Commit after recovery: {sync_ms:.2f} ms")

            finally:
                admin.execute(
                    "ALTER SYSTEM RESET synchronous_standby_names"
                )
                admin.execute("SELECT pg_reload_conf()")

        report = f"""
## Replica outage experiment

- Replica stopped using Docker Compose.
- Asynchronous commit (local WAL acknowledgement): {async_ms:.2f} ms.
- Synchronous commit: SyncRep wait observed.
- Commit remained blocked for at least 2 seconds.
- Commit completed after replica restart: {sync_ms:.2f} ms.
- Result: PASSED.
"""

        with Path("docs/replica-lag.md").open(
            "a", encoding="utf-8"
        ) as f:
            f.write(report)

        print(report)

    finally:
        admin.execute(
            "ALTER SYSTEM RESET synchronous_standby_names"
        )
        admin.execute("SELECT pg_reload_conf()")

        compose("start", "replica")

        admin.execute(
            "DELETE FROM rooms WHERE number LIKE %s",
            (prefix + "%",),
        )

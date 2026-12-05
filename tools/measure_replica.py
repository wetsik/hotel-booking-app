import os
import time
from pathlib import Path
from statistics import mean
from uuid import uuid4

from sqlalchemy import create_engine, text


primary = create_engine(
    "postgresql+psycopg://hotel:hotel@localhost:"
    + os.getenv("HOTEL_DB_PORT", "5432") + "/hotel"
)

replica = create_engine(
    "postgresql+psycopg://hotel:hotel@localhost:"
    + os.getenv("HOTEL_REPLICA_PORT", "15433") + "/hotel"
)

prefix = "P12-MEASURE-" + uuid4().hex


def measure(count, label):
    samples = []

    for i in range(count):
        with primary.begin() as conn:
            conn.execute(
                text("INSERT INTO rooms VALUES (:n, 'Standard')"),
                {"n": f"{prefix}-{label}-{i}"},
            )

        started = time.perf_counter()

        with primary.connect() as conn:
            lsn = conn.execute(
                text("SELECT pg_current_wal_lsn()::text")
            ).scalar()

        samples.append((started, lsn))

        if label == "quiet":
            wait(lsn)
            time.sleep(0.1)

    delays = []

    for started, lsn in samples:
        wait(lsn)

        delay = (time.perf_counter() - started) * 1000
        delays.append(delay)

    return mean(delays), max(delays)


def wait(lsn):
    deadline = time.monotonic() + 15

    with replica.connect() as conn:
        while time.monotonic() < deadline:
            ready = conn.execute(
                text("""
                    SELECT pg_last_wal_replay_lsn()
                        >= CAST(:lsn AS pg_lsn)
                """),
                {"lsn": lsn},
            ).scalar()

            if ready:
                return

            time.sleep(0.005)

    raise TimeoutError("Replica lag exceeded 15 seconds")


def quiet_measurement():
    delays = []

    for i in range(10):
        with primary.begin() as conn:
            conn.execute(
                text("INSERT INTO rooms VALUES (:n, 'Standard')"),
                {"n": f"{prefix}-quiet-{i}"},
            )

        start = time.perf_counter()

        with primary.connect() as conn:
            lsn = conn.execute(
                text("SELECT pg_current_wal_lsn()::text")
            ).scalar()

        wait(lsn)
        delays.append((time.perf_counter() - start) * 1000)
        time.sleep(0.1)

    return mean(delays), max(delays)


def burst_measurement():
    start = time.perf_counter()

    with primary.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO rooms (number, type)
                SELECT :prefix || i::text, 'Standard'
                FROM generate_series(1, 100) AS i
            """),
            {"prefix": prefix + "-burst-"},
        )

    committed = time.perf_counter()

    with primary.connect() as conn:
        lsn = conn.execute(
            text("SELECT pg_current_wal_lsn()::text")
        ).scalar()

    wait(lsn)

    return (
        (committed - start) * 1000,
        (time.perf_counter() - committed) * 1000,
    )


try:
    quiet_avg, quiet_max = quiet_measurement()
    burst_write, burst_lag = burst_measurement()

    report = f"""# P12 - Replica lag measurements

Date: 2026-12-05
Environment: Local Docker Desktop, PostgreSQL 18
Replication: Physical asynchronous streaming replication

## Actual measurements

| Workload | Metric | Result |
|---|---|---:|
| Quiet, 10 transactions | Average catch-up | {quiet_avg:.2f} ms |
| Quiet, 10 transactions | Maximum catch-up | {quiet_max:.2f} ms |
| Burst, 100 rows | Primary transaction | {burst_write:.2f} ms |
| Burst, 100 rows | Replica catch-up after commit | {burst_lag:.2f} ms |

Measurements include SQL polling and local network overhead.
The burst uses one transaction containing 100 writes.
These are observed catch-up times, not exact internal WAL latency.

Polling interval: 5 ms.
"""

    Path("docs/replica-lag.md").write_text(
        report, encoding="utf-8"
    )

    print(report)

finally:
    with primary.begin() as conn:
        conn.execute(
            text("DELETE FROM rooms WHERE number LIKE :p"),
            {"p": prefix + "%"},
        )

    primary.dispose()
    replica.dispose()

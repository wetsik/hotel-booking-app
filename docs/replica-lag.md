# P12 - Replica lag measurements

Date: 2026-12-05
Environment: Local Docker Desktop, PostgreSQL 18
Replication: Physical asynchronous streaming replication

## Actual measurements

| Workload | Metric | Result |
|---|---|---:|
| Quiet, 10 transactions | Average catch-up | 5.16 ms |
| Quiet, 10 transactions | Maximum catch-up | 18.37 ms |
| Burst, 100 rows | Primary transaction | 5.19 ms |
| Burst, 100 rows | Replica catch-up after commit | 3.33 ms |

Measurements include SQL polling and local network overhead.
The burst uses one transaction containing 100 writes.
These are observed catch-up times, not exact internal WAL latency.

Polling interval: 5 ms.

## Replica outage experiment

- Replica stopped using Docker Compose.
- Asynchronous commit (local WAL acknowledgement): 36.03 ms.
- Synchronous commit: SyncRep wait observed.
- Commit remained blocked for at least 2 seconds.
- Commit completed after replica restart: 2822.98 ms.
- Result: PASSED.

# ADR-006 - Read replica

Status: Accepted
Date: 2026-12-05
Practice: P12

## Context

Reading from the primary for every request increases
database load. Asynchronous replicas can return stale
data immediately after a successful write.

## Decision

Use PostgreSQL physical streaming replication.

- Primary: port 5432.
- Replica: port 15433.
- Writes always go to the primary.
- Reservation reads normally go to the replica.
- A hotel-wrote-at cookie selects the primary for five seconds.
- Hotel-Read-From identifies the selected database.

## Consistency

The primary provides read-your-writes during the
five-second routing window.

Replica reads provide eventual consistency.
The five-second window is not a guarantee that the
replica has caught up when the cookie expires.

## Alternatives

| Approach | Trade-off |
|---|---|
| Primary-only reads | Stronger consistency, greater primary load |
| Asynchronous replica | Better read scaling, possible stale reads |
| Synchronous replica | Stronger durability, increased commit latency |
| Cookie-based routing | Simple temporary read-your-writes |
| WAL LSN routing | More precise but more complex |

## Failure behaviour

With asynchronous replication, the primary can continue
committing while the replica is unavailable.

With a required synchronous standby, commits that wait
for standby acknowledgement can block during an outage.

## Limitations

The cookie is unsigned and intended for a local demo.
The routing window is time-based rather than LSN-based.
Automatic replica failover is outside the scope.
The existing availability cache is unchanged.

## Evidence

See docs/replica-lag.md for measured results.

Integration tests:
python -m unittest test_p12_replica -v

## Actual execution evidence

- Date: 2026-12-05
- PostgreSQL streaming replication: PASSED
- Paused replica without cookie: 404
- Primary with recent-write cookie: 200
- Expired cookie routing: PASSED
- Replica catch-up: 200
- Total tests: 25/25 passed
- Execution time: 1.875 seconds
- Replica external port: 15433
- Average catch-up: 5.16 ms
- Maximum catch-up: 18.37 ms
- Burst catch-up: 3.33 ms

Separate pre-implementation failing-test execution
and standalone contract tests were not performed.

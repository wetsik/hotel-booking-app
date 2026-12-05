# P12b - Two-phase commit cost

Environment: PostgreSQL 18, Docker Desktop
Samples per approach: 20

| Approach | Mean | Maximum |
|---|---:|---:|
| Two ordinary commits | 45.17 ms | 69.60 ms |
| Two-phase commit | 163.59 ms | 204.45 ms |

Observed overhead: 118.42 ms
Observed ratio: 3.62x

Measurements include connection setup, SQL statements,
decision persistence and transaction coordination.

This measures end-to-end implementation cost, not
the isolated cost of PREPARE TRANSACTION.
The 2PC path also performs the overlap check and
acquires the room lock.

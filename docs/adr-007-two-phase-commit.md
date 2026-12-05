# ADR-007 - Two-phase commit

Status: Accepted
Date: 2026-12-05
Practice: P12b

## Context

A booking and its deposit belong to separate databases.
Independent commits can leave a confirmed booking
without its corresponding payment.

## Decision

Use PostgreSQL prepared transactions coordinated
by a durable decisions table.

The deposit is 120 EUR per night, represented as
12000 integer cents.

## Protocol

1. Persist rollback as the default decision.
2. Begin transactions on both databases.
3. Lock the hotel room and check availability.
4. Insert the booking and deposit.
5. Prepare both transactions.
6. Persist the commit decision.
7. Commit both prepared transactions.
8. Mark the decision completed.

Recovery follows the durable decision.

## Failure behaviour

Before the commit decision, recovery rolls back
prepared participants.

After the commit decision, recovery commits all
remaining prepared participants.

Prepared transactions survive coordinator termination
and retain their database locks without a live session.

## Alternatives

- Independent commits: risk of partial completion.
- Two-phase commit: coordinated atomic outcome,
  but participants may block during coordinator failure.
- Saga: compensating transactions and eventual consistency.

## Consequences

Positive:
- Durable coordinated commit decision.
- Recoverable prepared transactions.
- No conflicting booking can bypass the room lock.

Negative:
- Additional database round trips.
- Increased transaction latency.
- Prepared transactions retain locks.
- Recovery requires access to the decision database.

## Scope and limitations

This is a standalone booking coordinator for the lab.
The existing HTTP endpoint is not replaced.

Recovery must be performed after the coordinator stops.
Concurrent recovery workers are outside the lab scope.

Participants can temporarily expose different states
while the final commit decision is being applied.

The payment is a database deposit record, not a real
external financial transaction.

## Evidence

- docs/two-databases.md
- docs/two-phase-cost.md
- test_p12b_two_phase.py

## Actual automated execution evidence

Date: 2026-12-05
Total tests: 29/29 passed
Execution time: 4.583 seconds

- Successful commit: one booking and 240 EUR deposit.
- Rollback: zero bookings and zero deposits.
- Coordinator crash recovery: PASSED.
- Competing booking blocked: PASSED.
- Granted locks without PID: 6.
- Competing booking after recovery: 409.
- Plain commit interruption: one booking, zero deposits.

## Performance

- Plain commits mean: 45.17 ms.
- Two-phase commit mean: 163.59 ms.
- Additional latency: 118.42 ms.
- Observed ratio: 3.62x.

Separate pre-implementation failing-test execution
and standalone contract tests were not performed.
The 2PC coordinator is a standalone application module.

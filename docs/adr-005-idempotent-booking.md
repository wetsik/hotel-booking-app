# ADR-005 - Idempotent booking

Status: Accepted
Date: 2026-12-05
Practice: P11

## Context

A booking may commit successfully while its HTTP response
is lost. Retrying a normal POST may return 409 for the
guest's own reservation.

## Decision

Support the Idempotency-Key HTTP header on POST /reservations.

Store the following in PostgreSQL:

- Unique idempotency key.
- SHA-256 request fingerprint.
- Original HTTP status.
- Original response bytes.
- Original content type.

Claim the key using INSERT ON CONFLICT DO NOTHING.

The key, booking and response are persisted in the same
database transaction.

Concurrent requests using the same key wait for the
first transaction to complete.

## Response contract

| Scenario | Result |
|---|---|
| New valid booking | 201 |
| Same key and same payload | Original response |
| Same key and different payload | 422 |
| Different key and unavailable room | 409 |
| Missing key | Legacy booking behaviour |

## Failure trace

1. Maya sends POST with key k-7f3a.
2. Server claims the key.
3. Server creates the reservation.
4. Booking and stored response commit together.
5. The HTTP response is lost.
6. Maya retries using the same key.
7. Server returns the original response bytes.
8. Exactly one booking and one key remain.

## Retry policy

Use exponential backoff with full jitter:

delay = random(0, min(cap, base * 2^attempt))

Retry transient transport failures and selected HTTP
statuses. Never automatically retry 409 or 422.

Every retry uses the original idempotency key.

An absolute deadline limits the complete asynchronous
retry operation.

## Alternatives

- Blind retry: may create duplicate effects.
- Redis-only keys: cannot guarantee atomicity with PostgreSQL.
- Client-side deduplication: cannot resolve a lost reply
  after a server-side commit.

## Consequences

Positive:
- Safe retries after lost responses.
- Concurrent duplicate requests are serialized.
- Original HTTP response is preserved.
- Booking and key persistence are atomic.

Negative:
- Additional database storage.
- Requests with the same key may wait.
- Keys require a production retention policy.

## Scope and limitations

Keys are globally unique in this unauthenticated demo.
A production system should scope keys to authenticated clients.

Notification side effects are not transactionally durable.
The retry helper does not implement Retry-After handling.

The lost-response test discards the first response at the
client level; it does not inject a real network outage.

## Verification

python -m unittest test_p11_idempotency -v

Actual execution evidence will be recorded after testing.

## Actual execution evidence

Date: 2026-12-05
Database: PostgreSQL
Lost response retry: 201 -> 201
Byte-for-byte response: PASSED
Concurrent identical requests: 201, 201
Different payload: 422
Persisted reservations: 1
Persisted idempotency keys: 1
Retry attempts: 3
Exponential backoff: PASSED
Full jitter bounds: PASSED
Deadline: PASSED
Total tests: 21/21 passed
Execution time: 1.857 seconds

The four new P11 tests passed.
The original failing-test run was not performed separately.
Separate contract tests were not executed.

# P12c - Transactional outbox trace

## Problem

A booking can commit before its confirmation is sent.
A process failure in this window can lose the notification.

## Design

The booking and its outbox note commit in one PostgreSQL
transaction.

The relay publishes the note to a persistent Redis Stream
before marking the outbox row sent.

If the relay fails after publication, the note remains
unsent and can be published again.

The email consumer deduplicates messages using a unique
note_id in the emails table.

## Expected failure trace

1. Nora books a room.
2. Booking and outbox note commit.
3. Relay publishes the note.
4. Relay fails before marking it sent.
5. Restarted relay publishes the same note again.
6. Consumer records one email.
7. Consumer ignores the duplicate.

## Limitations

Email delivery is simulated by a durable database record.
Relay interruption is injected using an exception.
The consumer replays stream entries for this lab rather
than implementing a production consumer group and ACK policy.

## Verification

See test_p12c_distributed.OutboxTests.
Actual execution evidence is pending.

## Actual execution evidence

Date: 2026-12-05

- Atomic booking and outbox commit: PASSED.
- Atomic rollback: PASSED.
- Broker deliveries: 2.
- Email records: 1.
- Duplicate delivery ignored.
- Consumer replay deduplication: PASSED.

## Real process termination verification

- Relay process exit code: 74.
- Broker deliveries after restart: 2.
- Email records: 1.
- Result: PASSED.

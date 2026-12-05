# ADR-008 - Sagas and one database

Status: Accepted
Date: 2026-12-05
Practice: P12c

## Context

Two-phase commit provides a coordinated atomic outcome
but prepared transactions can retain locks after failure.

External payment and email providers may not support
distributed transactions.

## Decision

Prefer a local database transaction where possible.

Use transactional outbox for notification publication.
Use durable sagas for multi-step workflows.
Use version vectors for independently edited requests.

## Outbox

Persist business data and notification intent together.

Accept at-least-once publication and deduplicate
at the consumer using a stable note identifier.

## Saga

Persist the workflow state after each completed step.

Use an idempotent charge request ID.
Compensate failed operations through refunds and room release.

Route unrecoverable compensation failures to an in-tray.

## Version vectors

Reject obsolete versions.
Retain concurrent edits.
Resolve conflicts explicitly rather than by timestamps.

## Alternatives

- Independent commits: possible partial completion.
- Two-phase commit: durable decision but blocking risk.
- Saga: eventual consistency and compensation complexity.
- Last-write-wins: possible silent loss of concurrent edits.

## Consequences

Local transactions remain short.

Failures become recoverable workflow states.

Duplicate delivery is expected and handled.

A saga does not provide the same isolation or immediate
atomic visibility as a single transaction or 2PC.

## Scope

Standalone educational modules preserve the earlier
booking API and two-phase commit implementation.

External email and payment effects are simulated.

The existing API is not fully migrated to the saga workflow.

## Evidence

- docs/outbox-trace.md
- docs/saga-trace.md
- docs/clash-report.md
- test_p12c_distributed.py

## Actual execution evidence

- Date: 2026-12-05.
- Total tests: 43/43 passed.
- Execution time: 9.374 seconds.
- Outbox tests: 4/4.
- Saga tests: 4/4.
- Version vector tests: 6/6.
- Previous practices: 29/29.

Standalone contract tests were not performed.

## Final targeted verification

- Actual process termination tested.
- Startup recovery tested in a separate process.
- P12c tests: 14/14 passed.
- Execution time: 8.676 seconds.

# P12c - Version vector clash report

## Stale edit

Current version: {A: 2}
Incoming version: {A: 1}

Expected result: Rejected.

## Concurrent edits

Machine A: {A: 1}, Extra pillows
Machine B: {B: 1}, Late checkout

Neither vector dominates the other.

Both values must be preserved as a clash.

## Resolution

Merge both vectors and increment the resolving device.

Resolved vector: {A: 2, B: 1}

The resolved value dominates both conflicting versions.

## Storage

Version vectors and their corresponding values are stored
in PostgreSQL JSONB.

Updates lock the special request row to avoid concurrent
read-modify-write races.

No wall-clock timestamp determines which edit wins.

## Verification

See test_p12c_distributed.VectorTests.
Actual execution evidence is pending.

## Actual execution evidence

Date: 2026-12-05

- Stale edit: Rejected.
- Machine A: Extra pillows, {A: 1}.
- Machine B: Late checkout, {B: 1}.
- Concurrent versions preserved: 2.
- Resolved vector: {A: 2, B: 1}.
- Final versions: 1.
- Result: PASSED.

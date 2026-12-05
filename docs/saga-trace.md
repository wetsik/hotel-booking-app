# P12c - Saga trace

## Happy path

Pending / Held
-> Charged
-> Confirmed / Completed

## Card declined

Pending / Held
-> Declined
-> Cancelled / Released

## Crash after charge

1. The room is held.
2. Card company charges a unique request ID.
3. Coordinator fails before recording the next step.
4. Startup recovery loads the pending saga.
5. Card service returns the existing charge result.
6. Booking is confirmed without charging twice.

## Failed compensation

1. The card charge succeeds.
2. Coordinator fails.
3. Room becomes unavailable.
4. Card is closed.
5. Recovery reuses the existing charge result.
6. Refund fails.
7. Saga becomes Stuck and in_tray=true.

## Limitations

Card company is simulated using the payments database.
A closed card is configured to reject refunds in this lab.
Saga recovery assumes a single active coordinator.

Pending holds are managed by the saga module, not all
legacy HTTP booking paths.

## Verification

See test_p12c_distributed.SagaTests.
Actual execution evidence is pending.

## Actual execution evidence

Date: 2026-12-05

- Successful saga: Confirmed.
- Declined card: Cancelled / Released.
- Recovery after charge: PASSED.
- Charge count after recovery: 1.
- Failed compensation: Stuck.
- In-tray: true.
- Duplicate charge prevented.

## Real process termination verification

- Saga process exit code: 75.
- Startup recovery: Confirmed.
- Failed compensation recovery: Stuck.
- Charge count: 1.
- Result: PASSED.

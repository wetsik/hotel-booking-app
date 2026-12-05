# P12b - Two databases

## Actual half-finished booking experiment

1. Booking committed on hotel database.
2. Payment operation deliberately skipped to emulate interruption.
3. Confirmed bookings: 1.
4. Deposits: 0.

Result: inconsistent state reproduced.

This experiment emulates the interruption; it is not
an actual process crash.

## Prepared transaction blocking trace

1. Coordinator prepares hotel transaction.
2. Coordinator prepares payments transaction.
3. Durable commit decision is recorded.
4. Coordinator process terminates.
5. Competing request waits for the prepared room lock.
6. Recovery reads the decision and commits both participants.
7. Competing booking observes the occupied room.

See test_p12b_two_phase.py for the real process crash test.

## Actual manual recovery evidence

- Coordinator exit code: 73.
- Durable decision: commit, completed=false.
- Hotel prepared transaction: 1090.
- Payments prepared transaction: 853.
- Granted locks without PID: 6.
- COMMIT PREPARED on hotel: successful.
- COMMIT PREPARED on payments: successful.
- Decision marked completed.
- Final reservation status: Confirmed.
- Final deposit: 24000 cents (240 EUR).
- Result: PASSED.

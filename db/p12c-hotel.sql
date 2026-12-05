CREATE TABLE IF NOT EXISTS outbox (
    note_id text PRIMARY KEY,
    booking_id text NOT NULL,
    payload jsonb NOT NULL,
    sent boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS emails (
    note_id text PRIMARY KEY,
    booking_id text NOT NULL,
    delivered_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS saga_runs (
    id text PRIMARY KEY,
    room text NOT NULL,
    check_in date NOT NULL,
    check_out date NOT NULL,
    state text NOT NULL,
    step text NOT NULL,
    card_id text NOT NULL,
    amount_cents integer NOT NULL,
    in_tray boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS unavailable_rooms (
    room text PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS special_requests (
    booking_id text PRIMARY KEY,
    versions jsonb NOT NULL
);

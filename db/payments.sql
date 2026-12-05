CREATE TABLE IF NOT EXISTS deposits (
    booking_id text PRIMARY KEY,
    amount_cents integer NOT NULL CHECK (amount_cents > 0),
    currency text NOT NULL DEFAULT 'EUR'
);

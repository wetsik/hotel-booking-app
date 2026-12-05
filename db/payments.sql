CREATE TABLE IF NOT EXISTS deposits (
    booking_id text PRIMARY KEY,
    amount_cents integer NOT NULL CHECK (amount_cents > 0),
    currency text NOT NULL DEFAULT 'EUR'
);
CREATE TABLE IF NOT EXISTS cards (
    id text PRIMARY KEY,
    state text NOT NULL
);

CREATE TABLE IF NOT EXISTS card_charges (
    request_id text PRIMARY KEY,
    card_id text NOT NULL,
    amount_cents integer NOT NULL,
    state text NOT NULL
);

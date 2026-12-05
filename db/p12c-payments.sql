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

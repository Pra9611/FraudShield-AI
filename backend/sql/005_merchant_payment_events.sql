-- Test-mode ordinary payments: intentionally separate from ML-scored transactions.
-- Run against the existing fraudshield database after the users table exists.
BEGIN;

CREATE TABLE IF NOT EXISTS merchant_payment_events (
    user_id uuid NOT NULL REFERENCES users(user_id),
    event_id varchar(128) NOT NULL,
    payment_id varchar(128) NOT NULL,
    amount numeric(16,4) NOT NULL CHECK (amount > 0),
    currency varchar(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    occurred_at timestamptz NOT NULL,
    payment_method text NOT NULL CHECK (
        payment_method IN ('card', 'upi', 'net_banking', 'wallet', 'bank_transfer', 'cash', 'other')
    ),
    payment_status text NOT NULL CHECK (
        payment_status IN ('authorized', 'paid', 'failed', 'refunded', 'disputed')
    ),
    customer_ref uuid,
    request_hash varchar(64) NOT NULL CHECK (request_hash ~ '^[a-f0-9]{64}$'),
    received_at timestamptz NOT NULL DEFAULT NOW(),
    mode text NOT NULL DEFAULT 'test' CHECK (mode = 'test'),
    scoring_status text NOT NULL DEFAULT 'not_scored' CHECK (scoring_status = 'not_scored'),
    PRIMARY KEY (user_id, event_id),
    CHECK (event_id ~ '^[A-Za-z0-9._:-]+$'),
    CHECK (payment_id ~ '^[A-Za-z0-9._:-]+$')
);

CREATE INDEX IF NOT EXISTS idx_merchant_payment_events_owner_received
    ON merchant_payment_events (user_id, received_at DESC, event_id DESC);

COMMIT;

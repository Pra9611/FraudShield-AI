BEGIN;

CREATE TABLE IF NOT EXISTS transaction_outbox (
    transaction_id BIGINT PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(user_id),
    idempotency_key VARCHAR(128) NOT NULL,
    request_hash CHAR(64) NOT NULL,
    payload JSONB NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at TIMESTAMPTZ,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_outbox_pending
ON transaction_outbox(next_attempt_at, created_at)
WHERE published_at IS NULL;

COMMIT;
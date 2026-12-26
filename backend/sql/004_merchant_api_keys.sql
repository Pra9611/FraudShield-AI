BEGIN;

CREATE TABLE IF NOT EXISTS merchant_api_keys (
    key_id UUID PRIMARY KEY,

    user_id UUID NOT NULL
        REFERENCES users(user_id) ON DELETE CASCADE,

    name VARCHAR(80) NOT NULL,
    key_prefix VARCHAR(24) NOT NULL,
    key_hash CHAR(64) NOT NULL UNIQUE,

    scope TEXT NOT NULL DEFAULT 'transactions:write'
        CHECK (scope = 'transactions:write'),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW() + INTERVAL '90 days',

    revoked_at TIMESTAMPTZ,

    CHECK (expires_at > created_at)
);

CREATE INDEX IF NOT EXISTS idx_merchant_keys_user
ON merchant_api_keys(user_id);

COMMIT;
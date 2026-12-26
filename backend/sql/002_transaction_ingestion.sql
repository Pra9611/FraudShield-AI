BEGIN;

ALTER TABLE transactions
ADD COLUMN IF NOT EXISTS data_source TEXT
NOT NULL DEFAULT 'dataset_replay'
CHECK (
    data_source IN (
        'dataset_replay',
        'compatible_features'
    )
);

CREATE SEQUENCE IF NOT EXISTS ingested_transaction_id_seq
AS BIGINT
INCREMENT BY -1
MAXVALUE -1
START WITH -1
NO CYCLE;

COMMIT;
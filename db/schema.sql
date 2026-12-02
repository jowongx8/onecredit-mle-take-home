BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS companies (
    registration_number TEXT PRIMARY KEY,
    updated_at TIMESTAMPTZ NOT NULL,
    snapshot_updated_at TIMESTAMPTZ,
    is_active BOOLEAN NOT NULL,
    company_name TEXT,
    nature_of_business TEXT,
    state TEXT,
    industry TEXT,
    embedding VECTOR(384),

    CONSTRAINT companies_snapshot_timestamp_order
        CHECK (
            snapshot_updated_at <= updated_at
        ),

    CONSTRAINT companies_registration_number_format
        CHECK (
            registration_number COLLATE "C" ~ '^SYN-[0-9]{6}$'
        ),

    CONSTRAINT companies_name_nonblank_if_present
        CHECK (
            company_name IS NULL
            OR company_name ~ '[^[:space:]]'
        ),
        
    CONSTRAINT companies_description_embedding_paired
        CHECK (
            (nature_of_business IS NULL) = (embedding IS NULL)
        )
);

CREATE TABLE IF NOT EXISTS rejected_events (
    message_id TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    raw_payload BYTEA NOT NULL,
    rejected_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMIT;

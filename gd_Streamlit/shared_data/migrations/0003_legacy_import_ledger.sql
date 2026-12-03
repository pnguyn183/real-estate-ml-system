CREATE TABLE legacy_import_batches (
    batch_id UUID PRIMARY KEY,
    source_system TEXT NOT NULL,
    source_fingerprint CHAR(64) NOT NULL CHECK (source_fingerprint ~ '^[0-9a-f]{64}$'),
    source_count INTEGER NOT NULL CHECK (source_count >= 0),
    processed_count INTEGER NOT NULL DEFAULT 0 CHECK (processed_count >= 0),
    imported_count INTEGER NOT NULL DEFAULT 0 CHECK (imported_count >= 0),
    quarantined_count INTEGER NOT NULL DEFAULT 0 CHECK (quarantined_count >= 0),
    status TEXT NOT NULL CHECK (status IN ('running', 'completed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    UNIQUE (source_system, source_fingerprint)
);

CREATE TABLE legacy_record_crosswalk (
    source_system TEXT NOT NULL,
    source_key TEXT NOT NULL,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('user', 'property', 'listing')),
    canonical_id UUID NOT NULL,
    source_fingerprint CHAR(64) NOT NULL CHECK (source_fingerprint ~ '^[0-9a-f]{64}$'),
    batch_id UUID NOT NULL REFERENCES legacy_import_batches(batch_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (source_system, source_key, entity_type),
    UNIQUE (source_system, entity_type, canonical_id)
);
CREATE INDEX legacy_crosswalk_batch_idx ON legacy_record_crosswalk(batch_id);

CREATE TABLE legacy_record_quarantine (
    batch_id UUID NOT NULL REFERENCES legacy_import_batches(batch_id) ON DELETE RESTRICT,
    source_system TEXT NOT NULL,
    source_key TEXT NOT NULL,
    source_fingerprint CHAR(64) NOT NULL CHECK (source_fingerprint ~ '^[0-9a-f]{64}$'),
    reason TEXT NOT NULL,
    record_payload JSONB NOT NULL,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (batch_id, source_key, source_fingerprint)
);

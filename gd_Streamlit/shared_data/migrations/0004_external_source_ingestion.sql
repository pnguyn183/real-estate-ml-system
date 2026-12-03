CREATE TABLE external_data_sources (
    source_id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL,
    organization TEXT NOT NULL,
    download_url TEXT NOT NULL,
    source_revision TEXT NOT NULL,
    license TEXT NOT NULL,
    rights_review_status TEXT NOT NULL
        CHECK (rights_review_status IN ('pending', 'approved', 'rejected')),
    approval_reference TEXT NOT NULL DEFAULT '',
    source_metadata JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_metadata) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (rights_review_status <> 'approved' OR approval_reference <> '')
);
CREATE INDEX external_data_sources_dataset_idx
    ON external_data_sources(dataset_id, source_revision);

CREATE TABLE external_import_batches (
    batch_id UUID PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES external_data_sources(source_id) ON DELETE RESTRICT,
    source_revision TEXT NOT NULL,
    snapshot_checksum CHAR(64) NOT NULL CHECK (snapshot_checksum ~ '^[0-9a-f]{64}$'),
    status TEXT NOT NULL CHECK (status IN ('started', 'completed', 'partial', 'failed')),
    replay_of_batch_id UUID,
    rows_read INTEGER NOT NULL DEFAULT 0 CHECK (rows_read >= 0),
    events_published INTEGER NOT NULL DEFAULT 0 CHECK (events_published >= 0),
    filtered_count INTEGER NOT NULL DEFAULT 0 CHECK (filtered_count >= 0),
    persisted_count INTEGER NOT NULL DEFAULT 0 CHECK (persisted_count >= 0),
    quarantined_count INTEGER NOT NULL DEFAULT 0 CHECK (quarantined_count >= 0),
    duplicate_count INTEGER CHECK (duplicate_count IS NULL OR duplicate_count >= 0),
    error_count INTEGER NOT NULL DEFAULT 0 CHECK (error_count >= 0),
    batch_metadata JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(batch_metadata) = 'object'),
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((status = 'completed') = (completed_at IS NOT NULL))
);
CREATE INDEX external_import_batches_source_idx
    ON external_import_batches(source_id, started_at DESC);
CREATE INDEX external_import_batches_status_idx
    ON external_import_batches(status, updated_at);

CREATE TABLE external_source_records (
    record_id UUID PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES external_data_sources(source_id) ON DELETE RESTRICT,
    dataset_id TEXT NOT NULL,
    source_revision TEXT NOT NULL,
    record_fingerprint CHAR(64) NOT NULL CHECK (record_fingerprint ~ '^[0-9a-f]{64}$'),
    source_record_id TEXT,
    source_identity_kind TEXT NOT NULL
        CHECK (source_identity_kind IN ('internal_sha256_not_source_record_id', 'source_record_id')),
    transaction_type TEXT CHECK (transaction_type IN ('sale', 'rent')),
    property_type TEXT,
    area_m2 NUMERIC(12, 2) CHECK (area_m2 IS NULL OR area_m2 > 0),
    price_raw TEXT,
    price_currency TEXT,
    price_scale TEXT,
    published_at DATE,
    address_mapping_status TEXT NOT NULL DEFAULT 'UNRESOLVED',
    process_status TEXT NOT NULL
        CHECK (process_status IN ('SCHEMA_VALID', 'REVIEW_REQUIRED', 'QUARANTINED')),
    quality_reasons TEXT[] NOT NULL DEFAULT '{}',
    raw_payload_reference JSONB NOT NULL
        CHECK (jsonb_typeof(raw_payload_reference) = 'object'),
    normalized_record JSONB NOT NULL
        CHECK (jsonb_typeof(normalized_record) = 'object'),
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_id, dataset_id, source_revision, record_fingerprint),
    CHECK (source_identity_kind <> 'source_record_id' OR source_record_id IS NOT NULL)
);
CREATE INDEX external_source_records_status_idx
    ON external_source_records(process_status, address_mapping_status, last_seen_at DESC);
CREATE INDEX external_source_records_type_idx
    ON external_source_records(transaction_type, property_type, area_m2);
CREATE INDEX external_source_records_fingerprint_idx
    ON external_source_records(record_fingerprint);

CREATE TABLE external_record_processing_history (
    record_id UUID NOT NULL REFERENCES external_source_records(record_id) ON DELETE RESTRICT,
    batch_id UUID NOT NULL REFERENCES external_import_batches(batch_id) ON DELETE RESTRICT,
    processing_version TEXT NOT NULL,
    outcome TEXT NOT NULL
        CHECK (outcome IN ('stored', 'review_required', 'quarantined')),
    record_snapshot JSONB NOT NULL
        CHECK (jsonb_typeof(record_snapshot) = 'object'),
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (record_id, batch_id, processing_version)
);
CREATE INDEX external_record_history_batch_idx
    ON external_record_processing_history(batch_id, processed_at);

CREATE TABLE external_import_records (
    batch_id UUID NOT NULL REFERENCES external_import_batches(batch_id) ON DELETE RESTRICT,
    record_id UUID NOT NULL REFERENCES external_source_records(record_id) ON DELETE RESTRICT,
    outcome TEXT NOT NULL
        CHECK (outcome IN ('stored', 'review_required', 'quarantined', 'replayed')),
    reason_codes TEXT[] NOT NULL DEFAULT '{}',
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (batch_id, record_id)
);
CREATE INDEX external_import_records_outcome_idx
    ON external_import_records(batch_id, outcome);

CREATE TABLE external_quarantine_records (
    record_id UUID PRIMARY KEY REFERENCES external_source_records(record_id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'released', 'resolved', 'rejected')),
    reason_codes TEXT[] NOT NULL,
    first_quarantined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolution_reference TEXT NOT NULL DEFAULT ''
);
CREATE INDEX external_quarantine_status_idx
    ON external_quarantine_records(status, updated_at);

CREATE TABLE external_duplicate_candidates (
    candidate_id UUID PRIMARY KEY,
    left_record_id UUID NOT NULL REFERENCES external_source_records(record_id) ON DELETE RESTRICT,
    right_record_id UUID NOT NULL REFERENCES external_source_records(record_id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'review', 'confirmed', 'not_duplicate')),
    confidence_score NUMERIC(5, 4)
        CHECK (confidence_score IS NULL OR confidence_score BETWEEN 0 AND 1),
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(evidence) = 'object'),
    decision_reference TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (left_record_id < right_record_id),
    UNIQUE (left_record_id, right_record_id)
);
CREATE INDEX external_duplicate_candidates_status_idx
    ON external_duplicate_candidates(status, updated_at);

CREATE TABLE external_invalid_events (
    event_id CHAR(64) PRIMARY KEY CHECK (event_id ~ '^[0-9a-f]{64}$'),
    payload_sha256 CHAR(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    error_code TEXT NOT NULL,
    topic TEXT NOT NULL,
    kafka_partition INTEGER NOT NULL CHECK (kafka_partition >= 0),
    message_offset BIGINT NOT NULL CHECK (message_offset >= 0),
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE shared_data_environment (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    target TEXT NOT NULL CHECK (target IN ('development', 'test')),
    database_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE app_users (
    user_id UUID PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('User', 'Manager', 'Admin', 'Agent')),
    display_name TEXT NOT NULL DEFAULT '',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE auth_identities (
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    user_id UUID NOT NULL REFERENCES app_users(user_id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (issuer, subject),
    UNIQUE (user_id, issuer, subject)
);

CREATE TABLE locations (
    location_id UUID PRIMARY KEY,
    country_code CHAR(2) NOT NULL DEFAULT 'VN',
    admin_level TEXT NOT NULL CHECK (admin_level IN ('country', 'province', 'ward', 'other')),
    admin_code TEXT,
    canonical_name TEXT NOT NULL,
    parent_location_id UUID REFERENCES locations(location_id) ON DELETE RESTRICT,
    point GEOGRAPHY(POINT, 4326),
    source_name TEXT NOT NULL DEFAULT '',
    source_version TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    valid_from DATE,
    valid_to DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from),
    UNIQUE (country_code, admin_level, admin_code)
);
CREATE INDEX locations_parent_idx ON locations(parent_location_id);
CREATE INDEX locations_point_gix ON locations USING GIST(point);
CREATE INDEX locations_name_idx ON locations(country_code, admin_level, canonical_name);

CREATE TABLE administrative_location_aliases (
    alias_id UUID PRIMARY KEY,
    source_name TEXT NOT NULL,
    source_version TEXT NOT NULL DEFAULT '',
    country_code CHAR(2) NOT NULL DEFAULT 'VN',
    admin_level TEXT NOT NULL,
    legacy_code TEXT,
    legacy_name TEXT NOT NULL,
    location_id UUID REFERENCES locations(location_id) ON DELETE RESTRICT,
    mapping_status TEXT NOT NULL
        CHECK (mapping_status IN ('verified', 'candidate', 'unresolved', 'conflict')),
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(evidence) = 'object'),
    verified_by UUID REFERENCES app_users(user_id) ON DELETE RESTRICT,
    verified_at TIMESTAMPTZ,
    valid_from DATE,
    valid_to DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (mapping_status <> 'verified' OR
        (location_id IS NOT NULL AND verified_by IS NOT NULL AND verified_at IS NOT NULL
         AND evidence <> '{}'::jsonb)),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from),
    UNIQUE (source_name, source_version, country_code, admin_level, legacy_code, legacy_name)
);
CREATE INDEX location_alias_target_idx ON administrative_location_aliases(location_id);
CREATE INDEX location_alias_status_idx
    ON administrative_location_aliases(mapping_status, source_name, source_version);

CREATE TABLE properties (
    property_id UUID PRIMARY KEY,
    legacy_property_id TEXT UNIQUE,
    location_id UUID REFERENCES locations(location_id) ON DELETE RESTRICT,
    canonical_address JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(canonical_address) = 'object'),
    legacy_address JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(legacy_address) = 'object'),
    address_status TEXT NOT NULL DEFAULT 'unresolved'
        CHECK (address_status IN ('verified', 'unresolved', 'legacy')),
    property_status TEXT NOT NULL DEFAULT 'active'
        CHECK (property_status IN ('active', 'deleted')),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    deleted_at TIMESTAMPTZ,
    point GEOGRAPHY(POINT, 4326),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((property_status = 'deleted') = (deleted_at IS NOT NULL))
);
CREATE INDEX properties_location_idx ON properties(location_id);
CREATE INDEX properties_point_gix ON properties USING GIST(point);
CREATE INDEX properties_address_status_idx ON properties(address_status);

CREATE TABLE property_versions (
    property_id UUID NOT NULL REFERENCES properties(property_id) ON DELETE RESTRICT,
    version INTEGER NOT NULL CHECK (version > 0),
    changed_by UUID REFERENCES app_users(user_id) ON DELETE RESTRICT,
    snapshot JSONB NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (property_id, version)
);

CREATE TABLE listings (
    listing_id UUID PRIMARY KEY,
    legacy_listing_id TEXT UNIQUE,
    property_id UUID NOT NULL REFERENCES properties(property_id) ON DELETE RESTRICT,
    owner_id UUID NOT NULL REFERENCES app_users(user_id) ON DELETE RESTRICT,
    location_id UUID REFERENCES locations(location_id) ON DELETE RESTRICT,
    publication_status TEXT NOT NULL DEFAULT 'draft'
        CHECK (publication_status IN
            ('draft', 'pending_review', 'published', 'rejected', 'archived', 'deleted')),
    transaction_type TEXT NOT NULL CHECK (transaction_type IN ('sale', 'rent')),
    property_type TEXT NOT NULL,
    price_vnd BIGINT CHECK (price_vnd IS NULL OR price_vnd > 0),
    area_m2 NUMERIC(12, 2) NOT NULL CHECK (area_m2 > 0),
    currency CHAR(3) NOT NULL DEFAULT 'VND' CHECK (currency = 'VND'),
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    source_type TEXT NOT NULL DEFAULT 'user',
    source_record_id TEXT,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    payload JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(payload) = 'object'),
    published_at TIMESTAMPTZ,
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((publication_status = 'deleted') = (deleted_at IS NOT NULL))
);
CREATE INDEX listings_owner_status_idx ON listings(owner_id, publication_status);
CREATE INDEX listings_public_search_idx
    ON listings(location_id, property_type, transaction_type, updated_at DESC)
    WHERE publication_status = 'published' AND deleted_at IS NULL;
CREATE INDEX listings_property_idx ON listings(property_id);
CREATE INDEX listings_source_idx ON listings(source_type, source_record_id);

CREATE TABLE listing_versions (
    listing_id UUID NOT NULL REFERENCES listings(listing_id) ON DELETE RESTRICT,
    version INTEGER NOT NULL CHECK (version > 0),
    changed_by UUID REFERENCES app_users(user_id) ON DELETE RESTRICT,
    snapshot JSONB NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (listing_id, version)
);
CREATE INDEX listing_versions_created_idx ON listing_versions(created_at DESC);

CREATE TABLE price_observations (
    observation_id UUID PRIMARY KEY,
    listing_id UUID REFERENCES listings(listing_id) ON DELETE RESTRICT,
    source_name TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    transaction_type TEXT NOT NULL CHECK (transaction_type IN ('sale', 'rent')),
    price_vnd BIGINT NOT NULL CHECK (price_vnd > 0),
    area_m2 NUMERIC(12, 2) NOT NULL CHECK (area_m2 > 0),
    location_id UUID REFERENCES locations(location_id) ON DELETE RESTRICT,
    source_payload JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_payload) = 'object'),
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_name, source_record_id, observed_at)
);
CREATE INDEX price_observations_cohort_idx
    ON price_observations(location_id, transaction_type, observed_at DESC);
CREATE INDEX price_observations_listing_idx ON price_observations(listing_id);

CREATE TABLE government_documents (
    document_id UUID PRIMARY KEY,
    source_name TEXT NOT NULL,
    source_url TEXT NOT NULL DEFAULT '',
    document_number TEXT NOT NULL,
    document_type TEXT NOT NULL,
    scope_key TEXT NOT NULL DEFAULT 'national',
    issuer TEXT NOT NULL DEFAULT '',
    checksum CHAR(64) NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
    effective_from DATE,
    effective_to DATE,
    status TEXT NOT NULL CHECK (status IN
        ('staged', 'verified', 'active', 'superseded', 'rejected')),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    verified_by UUID REFERENCES app_users(user_id) ON DELETE RESTRICT,
    verified_at TIMESTAMPTZ,
    source_metadata JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_metadata) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from),
    CHECK (status NOT IN ('verified', 'active', 'superseded') OR
        (verified_by IS NOT NULL AND verified_at IS NOT NULL)),
    UNIQUE (source_name, document_number, checksum)
);
CREATE UNIQUE INDEX government_one_active_document_idx
    ON government_documents(source_name, document_type, scope_key)
    WHERE status = 'active';
CREATE INDEX government_documents_effective_idx
    ON government_documents(status, effective_from, effective_to);

CREATE TABLE government_price_rows (
    row_id UUID PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES government_documents(document_id) ON DELETE RESTRICT,
    location_id UUID NOT NULL REFERENCES locations(location_id) ON DELETE RESTRICT,
    source_row_key TEXT NOT NULL,
    land_use_code TEXT NOT NULL,
    unit_price_vnd BIGINT NOT NULL CHECK (unit_price_vnd > 0),
    effective_from DATE,
    effective_to DATE,
    validation_status TEXT NOT NULL DEFAULT 'staged'
        CHECK (validation_status IN ('staged', 'verified', 'rejected')),
    source_row JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_row) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from),
    UNIQUE (document_id, source_row_key)
);
CREATE INDEX government_price_lookup_idx
    ON government_price_rows(location_id, land_use_code, effective_from, effective_to);

CREATE TABLE valuations (
    valuation_id UUID PRIMARY KEY,
    requested_by UUID NOT NULL REFERENCES app_users(user_id) ON DELETE RESTRICT,
    property_id UUID REFERENCES properties(property_id) ON DELETE RESTRICT,
    method TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('success', 'insufficient_data', 'failed')),
    price_vnd BIGINT CHECK (price_vnd IS NULL OR price_vnd > 0),
    low_vnd BIGINT CHECK (low_vnd IS NULL OR low_vnd > 0),
    high_vnd BIGINT CHECK (high_vnd IS NULL OR high_vnd > 0),
    sample_count INTEGER NOT NULL DEFAULT 0 CHECK (sample_count >= 0),
    model_version TEXT,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    input_snapshot JSONB NOT NULL CHECK (jsonb_typeof(input_snapshot) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((status = 'success') = (price_vnd IS NOT NULL)),
    CHECK (low_vnd IS NULL OR high_vnd IS NULL OR low_vnd <= high_vnd)
);
CREATE INDEX valuations_owner_idx ON valuations(requested_by, created_at DESC);

CREATE TABLE valuation_samples (
    valuation_id UUID NOT NULL REFERENCES valuations(valuation_id) ON DELETE RESTRICT,
    listing_id UUID NOT NULL REFERENCES listings(listing_id) ON DELETE RESTRICT,
    unit_price_vnd NUMERIC(18, 4) NOT NULL CHECK (unit_price_vnd > 0),
    source_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_snapshot) = 'object'),
    PRIMARY KEY (valuation_id, listing_id)
);

CREATE TABLE agent_runs (
    run_id UUID PRIMARY KEY,
    agent_type TEXT NOT NULL,
    subject_type TEXT NOT NULL,
    subject_id UUID,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'needs_review')),
    input_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(input_snapshot) = 'object'),
    output_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(output_snapshot) = 'object'),
    error_code TEXT,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (completed_at IS NULL OR started_at IS NULL OR completed_at >= started_at)
);
CREATE INDEX agent_runs_subject_idx ON agent_runs(subject_type, subject_id, created_at DESC);
CREATE INDEX agent_runs_status_idx ON agent_runs(status, created_at);

CREATE TABLE admin_actions (
    action_id UUID PRIMARY KEY,
    actor_id UUID NOT NULL REFERENCES app_users(user_id) ON DELETE RESTRICT,
    target_type TEXT NOT NULL,
    target_id UUID NOT NULL,
    action TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT UNIQUE,
    before_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(before_snapshot) = 'object'),
    after_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(after_snapshot) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX admin_actions_target_idx ON admin_actions(target_type, target_id, created_at DESC);
CREATE INDEX admin_actions_actor_idx ON admin_actions(actor_id, created_at DESC);

CREATE TABLE favorites (
    user_id UUID NOT NULL REFERENCES app_users(user_id) ON DELETE CASCADE,
    listing_id UUID NOT NULL REFERENCES listings(listing_id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, listing_id)
);
CREATE INDEX favorites_listing_idx ON favorites(listing_id);

CREATE TABLE shared_data_outbox (
    event_id UUID PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id UUID NOT NULL,
    event_type TEXT NOT NULL,
    entity_version INTEGER NOT NULL CHECK (entity_version > 0),
    payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processed', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_owner TEXT,
    lease_until TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at TIMESTAMPTZ,
    UNIQUE (entity_type, entity_id, event_type, entity_version)
);
CREATE INDEX shared_data_outbox_ready_idx
    ON shared_data_outbox(next_attempt_at, created_at)
    WHERE status = 'pending';
CREATE INDEX shared_data_outbox_entity_idx
    ON shared_data_outbox(entity_type, entity_id, entity_version DESC);

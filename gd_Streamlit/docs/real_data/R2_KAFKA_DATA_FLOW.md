# HomeNest R2 Kafka Data Flow

**Review date:** 2026-11-20  
**State:** Code path prepared; no real-data broker run or end-to-end verification.

## Intended flow

```text
Approved local Parquet snapshot + written rights manifest
  -> scraper/real_data_importer.py
  -> existing Kafka topic: real_estate_raw
  -> processing/kafka_to_mongo.py
  -> isolated Mongo external collections + shared-data PostgreSQL external tables
  -> external offset checkpoint
```

The importer does not download data. It requires a local snapshot, an approval
manifest matching the pinned source/revision, schema validation, and an
explicit TEST target before publishing. It filters for an explicitly classified
sale, the target province, and a supported property type. A source row is
identified internally by a non-personal field fingerprint and its stable row
offset within the checksum-pinned snapshot; this is not a publisher-issued ID.
Titles and descriptions are not placed on Kafka.

Listing and batch events use the batch ID as the Kafka key. Batch events report
`started`, `partial`, and `completed` states. Publishing waits for Kafka
acknowledgment before advancing the local checkpoint. The importer supports a
bounded row scan, a per-run publish limit, resume, and explicit audited replay.

## Consumer boundary

The existing consumer subscribes to the raw topic with auto-commit and
auto-offset-store disabled. External event types are routed through the
separate external processing path; legacy listing and ML feature collections
are not used for those events. Persistence is idempotent and completes in both
external Mongo and PostgreSQL before the Kafka message is committed. A
separate Mongo external-offset checkpoint records the processed position.

The external path is disabled by default. Enabling it requires
`HOMENEST_EXTERNAL_INGESTION_ENABLED=true`, `HOMENEST_DATA_TARGET=test`, an
explicit loopback Kafka TEST endpoint, the dedicated loopback Mongo endpoint
and database, and a valid PostgreSQL TEST configuration. The existing Compose
processor replicas use the shared `real_estate_training_pipeline` consumer
group, but the Compose configuration does not enable this new path.

Malformed payloads containing the external event marker are audited using
SHA-256 and a non-sensitive error code; their raw bytes are not sent to the
legacy base64 DLQ. Other malformed legacy messages retain the existing DLQ
behavior.

## Evidence and limits

- Producer and importer: [`kafka_producer.py`](../../scraper/kafka_producer.py),
  [`real_data_importer.py`](../../scraper/real_data_importer.py).
- Consumer routing and explicit commits: [`kafka_to_mongo.py`](../../processing/kafka_to_mongo.py).
- Mongo external boundary: [`external_data_store.py`](../../processing/external_data_store.py).
- PostgreSQL external boundary: [`external_data.py`](../../shared_data/external_data.py).
- Existing deployment topology: [`docker-compose.yml`](../../docker-compose.yml).

This flow has only been exercised with in-memory fakes and synthetic Parquet
fixtures. No Kafka broker, Mongo instance, PostgreSQL database, container, or
real listing row was used. Therefore `REAL_DATA_E2E_VERIFIED` is **not**
claimed.

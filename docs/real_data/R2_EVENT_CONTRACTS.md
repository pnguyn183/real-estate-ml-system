# HomeNest R2 Event Contracts

**Review date:** 2026-11-20  
**Contract version:** 1

Contract builders and validators are in
[`processing/real_data_contract.py`](../../processing/real_data_contract.py).
The consumer validates the pinned R2 source before processing events.

## Listing event: `homenest.external_listing`

Required envelope sections:

- `event_type`, `schema_version`, deterministic `event_id`.
- `source`: pinned source/dataset/revision, declared license, rights status,
  approval reference, organization, and source URL.
- `import`: batch ID and snapshot checksum.
- `record`: explicit `sale`, supported property type, raw price text, area,
  original address components, publication date, internal fingerprint, and
  `raw_payload_reference`.

The raw price remains text. Currency and scale must remain null until an
approved parsing rule is established. Source-record ID remains null because
the current dataset has no verified per-row ID. `raw_payload_reference` points
to the pinned dataset/revision/fingerprint and, for imported rows, the
snapshot-global row offset. It does not expose a title, description, phone,
email, owner ID, listing URL, or source URL at record level.

The fingerprint hashes only the allowlisted non-personal listing fields and
optional snapshot row offset. It is an internal idempotency/lineage key, not an
official record identifier and not proof of cross-source identity.

## Batch event: `homenest.external_import_batch`

Carries the same source identity, batch ID, snapshot checksum, optional
`replay_of_batch_id`, timezone-aware observation time, and non-negative counts:
`rows_read`, `events_published`, `filtered`, and `errors`. Supported statuses
are `started`, `partial`, and `completed`. Batch status and counts are
monotonic across repeated/out-of-order persistence attempts.

## Validation and exclusion rules

- The importer requires an explicit string `transaction_type` and publishes
  only recognized sale values; rent, unknown transaction values, unsupported
  property types, and out-of-scope provinces are filtered.
- Events must match the pinned R2 source identity/revision and pass the
  approval-manifest gate.
- Event validation rejects non-finite area, invalid fingerprints/checksums,
  unsupported property types, non-sale transactions, and forbidden personal
  or unapproved fields.
- Invalid external payloads are persisted by digest and safe error code only.

The current pinned source schema does not contain `transaction_type`, so it
cannot produce a listing event. This contract does not authorize use of the
dataset or prove rights in the underlying advertisements. See
[`R1_SOURCE_PERMISSION_REVIEW.md`](R1_SOURCE_PERMISSION_REVIEW.md) and
[`R1_DATA_SCHEMA_PROFILE.md`](R1_DATA_SCHEMA_PROFILE.md).

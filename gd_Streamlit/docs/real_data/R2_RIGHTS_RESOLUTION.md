# R2 Dataset Rights Resolution

**Review date:** 2026-11-20  
**Dataset:** [`vduydong/vietnam-real-estates-2`](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2)  
**Pinned revision:** `0f1e5586850507e2a1d0ce6d069424d8e6ffd263`  
**Decision:** Rights are **not cleared** for importing or operational use. This review grants no permission.

## What the public sources say

- The dataset page identifies the repository as a duplicate of [`tinixai/vietnam-real-estates`](https://huggingface.co/datasets/tinixai/vietnam-real-estates). The pinned repository metadata identifies `vduydong` as uploader/author; the dataset card credits TiniX AI with collection/processing.
- The card states **CC BY-NC 4.0**. Its stated conditions include attribution, a link to the license, marking changes, and non-commercial use.
- The card describes the listings as collected/processed data. No independent chain-of-title, source-platform permission, or record-by-record permission was found. The dataset has no source URL or stable source record ID with which to verify the origin or terms of an individual advertisement.
- Creative Commons says its licenses grant only rights the licensor has authority to grant. The deed also warns that other rights, including privacy, publicity, or moral rights, may apply. A declared license is not proof that the uploader can license every scraped listing or the underlying database.
- The pinned revision/schema reviewed in R1 has 19 fields and no image column, transaction-type column, stable source ID/URL, coordinates, or verification status. The absence of an image column is not permission to display images from elsewhere.

Sources:

- [Dataset card and repository](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2/tree/0f1e5586850507e2a1d0ce6d069424d8e6ffd263)
- [CC BY-NC 4.0 deed](https://creativecommons.org/licenses/by-nc/4.0/)
- [CC BY-NC 4.0 legal code](https://creativecommons.org/licenses/by-nc/4.0/legalcode)
- [R1 source permission review](./R1_SOURCE_PERMISSION_REVIEW.md)
- [R1 source registry](./R1_SOURCE_REGISTRY.md)
- [R1 raw schema profile](./R1_DATA_SCHEMA_PROFILE.md)

The public landing page response also contained dataset-viewer preview material. It was not copied into the repository, used as classifier input, or used to make row-level claims. No separate dataset download, row scan, classification, or import was performed for this resolution.

## Scope decisions

| Scope | Rights status | Evidence | Source / date checked | Restrictions / next approval |
|---|---|---|---|---|
| `INTERNAL_SCHEMA_INSPECTION` | **LIMITED_AUDIT_ONLY** | Public card metadata and the previously recorded ten raw Parquet footer schemas were inspected. No rows were scanned for this resolution. | [Pinned dataset card](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2/tree/0f1e5586850507e2a1d0ce6d069424d8e6ffd263); [R1 schema profile](./R1_DATA_SCHEMA_PROFILE.md); 2026-11-20 | Metadata/schema inspection only; no permission to extract, retain, or reuse listing content. |
| `ACADEMIC_ANALYSIS` | **BLOCKED_PENDING_WRITTEN_RIGHTS** | Card states CC BY-NC 4.0, but no independent chain-of-title or source-platform permission was found. | [Dataset card](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2); [CC BY-NC deed](https://creativecommons.org/licenses/by-nc/4.0/); 2026-11-20 | Obtain written rights confirmation for ad text/database, a privacy/retention review, and explicit local sample access before reading rows. |
| `DERIVED_TRAINING_DATASET` | **BLOCKED_PENDING_WRITTEN_RIGHTS** | No evidence establishes rights to create, retain, or share a derived labeled/feature dataset from the underlying ads/database. | [Dataset card](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2); [CC BY-NC legal code](https://creativecommons.org/licenses/by-nc/4.0/legalcode); 2026-11-20 | Obtain explicit permission for derived labels/features, permitted recipients, access controls, retention, and any redistribution. |
| `MODEL_TRAINING` | **BLOCKED_PENDING_WRITTEN_RIGHTS** | No evidence establishes authority over underlying ads/database or derived model use. | [Dataset card](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2); [CC BY-NC legal code](https://creativecommons.org/licenses/by-nc/4.0/legalcode); 2026-11-20 | Obtain explicit training/evaluation and derived-model permission; separately approve retention, release/deployment, and privacy controls. |
| `AGGREGATE_PUBLICATION` | **BLOCKED_PENDING_REVIEW** | No row-derived metrics were computed and no rights to analyze the listings were established. | [Dataset card](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2); 2026-11-20 | First approve analysis rights; then review small-cell/re-identification risk, attribution, methodology, and change disclosures. |
| `PUBLIC_LISTING_DISPLAY` | **BLOCKED_PENDING_WRITTEN_RIGHTS** | No verified authority for public display/redistribution of listing text or address details, and no privacy/publicity review. | [Dataset card](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2); [CC BY-NC deed](https://creativecommons.org/licenses/by-nc/4.0/); 2026-11-20 | Obtain explicit display/redistribution rights and privacy review; verify non-commercial scope and attribution. |
| `PUBLIC_IMAGE_DISPLAY` | **BLOCKED_NO_IMAGE_RIGHTS_EVIDENCE** | The known 19-column schema has no image field; no evidence grants image rights. | [R1 schema profile](./R1_DATA_SCHEMA_PROFILE.md); 2026-11-20 | Do not source images from another site or infer permission. Require image-level provenance and explicit rights from the relevant rights holder. |
| Commercial use, redistribution, or production valuation | **BLOCKED** | The stated license is non-commercial and underlying rights have not been established. | [CC BY-NC deed](https://creativecommons.org/licenses/by-nc/4.0/); [Dataset card](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2); 2026-11-20 | Obtain explicit written permission from all relevant rights holders and a separate production-use review. |

This is a technical governance assessment, not legal advice. The scope labels above describe the current project decision, not a legal determination that any use is or is not lawful.

## Attribution if use is later approved

The card's current provenance can be described as: “Vietnam Real Estate Listings 2025–2026, uploaded by `vduydong`, duplicated from `tinixai/vietnam-real-estates`; card credits TiniX AI for collection/processing; revision `0f1e5586850507e2a1d0ce6d069424d8e6ffd263`; stated license CC BY-NC 4.0.” Link both the pinned card and license, identify modifications, and do not imply endorsement. This attribution proposal does **not** substitute for confirmation of rights.

Before any real-data authorization, obtain written evidence covering: the original listing sources; authority to redistribute the scraped text/database; any personal/contact data; permitted academic analysis and model training; aggregate publication; public display; retention/deletion; and an approved attribution statement. The current schema's lack of a per-record URL/ID may make record-level verification impossible.

## Permission request template

**Subject:** Request to confirm data provenance and permitted academic use of Vietnam real-estate listings

Hello,

We are evaluating the dataset `vduydong/vietnam-real-estates-2`, revision `0f1e5586850507e2a1d0ce6d069424d8e6ffd263`, for a non-commercial university graduation project. The dataset card states CC BY-NC 4.0 and says it was duplicated from `tinixai/vietnam-real-estates`, with TiniX AI credited for collection/processing.

Please confirm in writing:

1. The original websites/platforms and collection process, and what rights or permissions you hold for the underlying listing text and compiled database.
2. Whether the project may access a limited local sample for academic analysis and independent human labeling, including any redaction, retention, or deletion restrictions.
3. Whether the project may create, retain, reuse, or share a derived labeled/feature training dataset; whether a model may be trained/evaluated; and whether derived weights, feature statistics, or evaluation results may be retained or disclosed.
4. Whether non-identifying aggregate metrics may be published in a thesis or presentation.
5. Whether listing titles/descriptions may be displayed to public users, and separately whether any listing images may be displayed or redistributed.
6. Required attribution, change notices, source links/IDs, and any additional conditions or prohibited uses.

Please identify any rights you cannot grant, restrictions imposed by original listing platforms or individuals, and the appropriate rights holder for each unresolved scope. We will not download, analyze, train on, or display listing records for any scope that remains unconfirmed.

Thank you.

## Operational disposition

- No real listing rows were read into HomeNest, imported, written to a database, sent to Kafka, or used for ML.
- No rights approval manifest for this source was created or approved.
- R2 real-data import and Kafka TEST integration remain **blocked** until a rights decision is recorded in a matching approval manifest. A classifier-quality policy is a separate prerequisite and cannot override this rights block.
- Existing synthetic fixtures and isolated unit tests are not dataset use and do not confer permission.

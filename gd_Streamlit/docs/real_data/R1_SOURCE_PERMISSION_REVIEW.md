# R1 Source Permission Review

**Review date:** 2026-11-20  
**Purpose:** Record what the public source pages state. This is not legal advice or a determination of rights held by the original listing publishers.

## Listing datasets

### Hugging Face / TiniX

- The `vduydong/vietnam-real-estates-2` card declares CC BY-NC 4.0 and says it is duplicated from `tinixai/vietnam-real-estates`.
- The card attributes collection/curation to TiniX AI and describes research and education as permitted, with commercial use requiring written permission.
- The license declaration is evidence of the uploader's stated terms, not proof that the uploader holds every copyright, database right, privacy, publicity, or other permission for the underlying scraped advertisements.
- The schema has no per-record source URL or source ID, so a record cannot be traced back to its original listing or checked against the source's terms. The card says contact numbers were redacted; R1 did not inspect listing text to independently validate that claim.
- **Decision:** no public display, redistribution, production valuation use, or model training in R1. Research-only evaluation remains pending ownership/rights review and documented attribution. Do not represent any record as individually source-verified.

### Mendeley

- The page identifies Version 1, DOI `10.17632/5477zhnmn2.1`, and 10,000 posts, but its Licence field has no license value.
- **Decision:** blocked. Do not download or use until the repository owner supplies a usable license and the relevant record rights are reviewed.

## Administrative crosswalk

- The HuyChuong repository declares CC BY 4.0 and includes a `NOTICE` describing attribution and its use of the MIT-licensed pre-2025 catalog. Any redistributed derivative must follow the applicable attribution and change-notice conditions.
- This license governs the repository's stated contribution; it does not make the crosswalk an official legal decision or establish the correctness of every partial-territory row.
- The National Statistics Office update list is used as the current legal-source index. The checked page lists effective changes through 2026-09-20. The locally bundled catalog remains the MIT-licensed v5.2.0 mirror, not a direct NSO download.
- **Decision:** use the community file only to generate candidate matches. Require row-level review, evidence, and legal reference before exact automatic mapping; partial/split rows require verified geometry and a proven point-in-polygon result.

## Required approvals before real-data ingestion

1. Written confirmation of the listing dataset's permitted research and model-training use, including rights in the scraped ad text and database contents.
2. A decision on whether any listing fields may be displayed to users; R1 does not authorize public display.
3. A retention/redaction policy for titles and descriptions, even if contact numbers are claimed to be redacted.
4. An approved source attribution and dataset-version record.
5. Administrative mapping review against the applicable legal resolutions; a CC BY 4.0 license alone is not mapping evidence.
6. A separate license/permission decision for the Mendeley source.

No datasets, listing rows, or crosswalk files were committed or copied into HomeNest for R1.

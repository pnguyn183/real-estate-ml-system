# R2 Transaction Type Classifier Design

**Status:** Conservative heuristic implementation; not calibrated and not approved for real-data use.  
**Implementation:** [`processing/transaction_type_classifier.py`](../../processing/transaction_type_classifier.py)

## Source-schema finding

The pinned source's raw Parquet schema, recorded in [R1_DATA_SCHEMA_PROFILE.md](./R1_DATA_SCHEMA_PROFILE.md), contains `name` and `description` but no `transaction_type`. The raw `price` column is string in all ten inspected footers, despite the dataset card and viewer describing a floating-point type. The classifier does not consume price, area, property type, posting date, province, or address.

The importer now requires the existing classification text columns (`name`, `description`) but treats a source `transaction_type` column as optional. It validates that the optional column is text if present. It does not silently assign `SALE` when the column is absent.

## Output contract

`classify_transaction_type(...)` returns:

| Output | Meaning |
|---|---|
| `classification_result` | Combined decision: `SALE`, `RENT`, `AMBIGUOUS`, or `UNKNOWN`. A conflict between source label and text evidence resolves to `AMBIGUOUS`. |
| `transaction_type_source` | Normalized source-field value (`SALE`/`RENT`) when a recognizable source field exists; otherwise null. It is not verified ground truth. |
| `transaction_type_inferred` | Text-only inference from `name` and `description`; kept separate from the source value. |
| `classification_method` | `source_field`, `deterministic_phrase_rules`, `source_and_text_rules`, or `none`. |
| `evidence_fields`, `evidence_spans` | Text fields and short cue spans with offsets, polarity, quote, and context-only flags. Full title/description is not copied into the event. |
| `confidence` | Always null. No probability calibration has been measured. |
| `quality_status` | Distinguishes insufficient evidence, unresolved/conflicting evidence, unverified source label, uncalibrated heuristic, and policy-approved heuristic. |
| `classifier_version` | `vn-real-estate-transaction-rules-1.0`. |
| `review_required` | True for unknown/ambiguous results, source labels, and inferred labels without policy approval. |

The event contract stores `transaction_type_source`, `transaction_type_inferred`, `classification_result`, and the classifier provenance separately. The source value is not relabeled as an inference, and an inference is never described as verified ground truth.

## Rule behavior

1. Normalize Unicode, case, and Vietnamese diacritics while keeping offsets back to the original input.
2. Match a finite set of explicit transaction phrases. A bare “bán” is accepted only at a text/phrase boundary; generic “cơ bản” must not become SALE. RENT rules favor explicit “cho thuê” and narrower rental phrases rather than a generic `thue` match.
3. Do not infer from money values, asset type, dates, or address. Price validation is a separate processing concern.
4. Flag cue negation and quoted cues. Quoted-only evidence is not accepted as a transaction.
5. Return `AMBIGUOUS` when text contains active SALE and RENT evidence, contradictory polarity, quoted evidence, contextual-only “mua bán”, or a conflict with a recognized source field.
6. Return `UNKNOWN` when no reliable explicit cue exists. Never fall back to SALE.
7. Preserve cue spans only; the event contract continues to omit title and description.

The rule list is intentionally selective and will miss valid variants. This is an abstaining data-quality gate, not a general Vietnamese NLP model.

## Approval gate for inferred labels

Without a validated policy, text-inferred SALE/RENT keeps `review_required=true` and `transaction_type=null`; the importer refuses to prepare a listing event and counts the row as filtered for `inferred_transaction_policy_not_approved`. An explicit source field is kept separate and marked `SOURCE_FIELD_UNVERIFIED`; it still requires review downstream.

The current policy validator requires:

- matching classifier version;
- explicit policy and evaluation references, an aware review timestamp, a `held_out` set, and an affirmative independent-label review flag;
- at least 200 independent examples for each of SALE and RENT;
- SALE and RENT precision >= 0.99 and recall >= 0.95;
- 95% Wilson precision lower bound >= 0.97.

These are proposed acceptance thresholds encoded in the validator, not measured performance. The validator checks the policy fields; it does not independently verify the referenced benchmark or a human approval. A source rights approval and an independently reviewable benchmark remain external governance requirements. No such approvals exist for real data in this task.

## Integration and safety

- `processing/real_data_contract.py` classifies before enforcing the required transaction type and includes provenance in the event.
- `scraper/real_data_importer.py` supports absent source transaction columns, runs the rule before contract validation, records per-class counts, and gates inferred event preparation on the approved policy.
- `processing/real_data_pipeline.py` propagates `review_required` to quality reasons and review status; it does not make an unverified listing ML-eligible.
- The existing rights-manifest, TEST-only Kafka target, bounded batch, and external-store boundaries remain in place. No database or Kafka service was used during this work.
- Classifier fixtures are synthetic and are not source records or a license grant.

## Remaining risks

- Phrase coverage and negation/quotation parsing are heuristic. No independent human-labeled holdout exists.
- De-diacritization merges words that differ only by tone; conservative phrase choices reduce but do not eliminate false positives.
- Rule/policy approval metadata is an auditable declaration, not cryptographic proof of a reviewer or benchmark.
- Original source listings have no stable IDs/URLs in the known schema, limiting record-level provenance and deduplication.
- Do not enable real import, training, or display until both rights approval and independent classifier evaluation are completed.

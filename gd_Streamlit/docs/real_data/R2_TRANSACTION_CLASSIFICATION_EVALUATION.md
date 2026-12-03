# R2 Transaction Classification Evaluation

**Status:** Synthetic functional checks pass; independent classifier evaluation is **not available**. Do not use the reported fixture scores as a quality claim.

## Test material and method

[`tests/test_transaction_type_classifier.py`](../../tests/test_transaction_type_classifier.py) defines 18 hand-authored synthetic cases, not records from the Hugging Face dataset. They cover:

- explicit SALE and RENT;
- mixed sale/rent offers and source/text disagreement;
- no transaction cue and no title;
- negation, quoted cues, long descriptions, and “mua bán” contextual language;
- missing diacritics and common property abbreviations;
- an invalid/irrelevant price description to ensure price does not create a transaction label.

The tests verify contract behavior, evidence-span shape, uncalibrated confidence (`null`), and the approval gate. The fixture labels were authored for unit-test expectations; they were **not independently reviewed**, were not sampled from the source, and are not a held-out benchmark.

## Synthetic fixture results

The evaluator produced this confusion matrix for those 18 fixtures. Rows are expected combined `classification_result`; columns are predicted `classification_result`.

| Actual \ Predicted | SALE | RENT | AMBIGUOUS | UNKNOWN |
|---|---:|---:|---:|---:|
| SALE | 4 | 0 | 0 | 0 |
| RENT | 0 | 4 | 0 | 0 |
| AMBIGUOUS | 0 | 0 | 7 | 0 |
| UNKNOWN | 0 | 0 | 0 | 3 |

These values only demonstrate the current test cases and matching expectations. They do **not** estimate precision, recall, or production performance. The small synthetic fixture and lack of independent review make the apparent 100% agreement unsuitable for approval.

## Acceptance status

| Gate | Required | Observed | Status |
|---|---:|---:|---|
| Independently reviewed held-out SALE examples | >= 200 | 0 | **Not met** |
| Independently reviewed held-out RENT examples | >= 200 | 0 | **Not met** |
| SALE precision / recall | >= 0.99 / >= 0.95 | Not measured | **Not met** |
| RENT precision / recall | >= 0.99 / >= 0.95 | Not measured | **Not met** |
| 95% Wilson lower bound for SALE and RENT precision | >= 0.97 | Not measured | **Not met** |
| Calibrated confidence | None used | `null` | **Not available** |

Do not set `independent_labels_reviewed=true` or create an approval manifest from the synthetic fixture. The thresholds are policy proposals in code and are not evidence of meeting them.

## Required independent benchmark

Before classifier approval:

1. Obtain written permission to access and label a legally approved sample. This report does not authorize reading source rows.
2. Draw a representative, rights-cleared sample that includes mixed ads, negation, quotations, abbreviations, no-diacritic text, missing titles, and source/text conflicts.
3. Have two reviewers label transaction status independently using a written annotation guide; adjudicate disagreements with a third reviewer and record reviewer agreement.
4. Split by listing/source group before tuning. Freeze a held-out test set that is never used to develop cues.
5. Report class support, the full confusion matrix, precision/recall, 95% Wilson precision intervals, abstention rate, and error examples in a privacy-safe form. Include a separate review of false SALE/RENT labels.
6. Approve only if both SALE and RENT satisfy the encoded gates. Keep ambiguous/unknown records in review/quarantine and do not silently relabel them.

## Dataset-level result

No real dataset rows were classified. SALE/RENT/AMBIGUOUS/UNKNOWN counts, a source-data confusion matrix, quarantine totals, and real-data precision/recall are **not available**. No real-data import, Kafka TEST run, or production write occurred.

## Rights-gated annotation workflow

The local workflow is implemented in [`processing/transaction_annotation.py`](../../processing/transaction_annotation.py) with the CLI [`scripts/transaction_annotations.py`](../../scripts/transaction_annotations.py). It does not fetch a dataset or access any database. It accepts only a caller-prepared, external JSONL sample after validating a scope-specific approval manifest. The current project has no such manifest; therefore **do not run `prepare` on the Hugging Face records yet**.

The rights manifest must be stored outside the repository and include:

- `rights_review_status: "approved"` and `permitted_uses: ["ACADEMIC_ANALYSIS"]`;
- `listing_text_access_approved: true` and `privacy_review_status: "approved"`;
- pinned `dataset_id` and `revision`;
- non-empty `approval_reference`, `rights_evidence_reference`, `authorized_approver`, and `retention_policy_reference`;
- an aware, non-future `reviewed_at`.

These are scope and audit gates, not proof by themselves that a publisher owns the rights. An authorized rights reviewer must verify the referenced evidence before issuing this manifest.

Once approved, a data custodian must create an external UTF-8 JSONL sample containing only already-redacted fields:

```json
{"case_id":"case-0001","name_redacted":"Cần bán nhà","description_redacted":"Nội dung đã rà soát và loại bỏ thông tin liên hệ."}
```

`case_id` is a pseudonymous local identifier, not a source URL or source record ID. The tool rejects extra fields and likely phone/email patterns rather than silently redacting them. It caps a sample at 1,000 cases. Input, approval, packets, and frozen benchmark must remain outside the repository workspace.

After authorization, prepare separate, deterministically shuffled packets for pseudonymous reviewers:

```powershell
.\.venv\Scripts\python.exe scripts\transaction_annotations.py prepare `
  --approval C:\secure\approval.json `
  --sample C:\secure\sample.jsonl `
  --output-directory C:\secure\packets-v1 `
  --benchmark-version r2-v1 `
  --reviewer reviewer-01 `
  --reviewer reviewer-02
```

Each reviewer independently fills `label` with SALE, RENT, AMBIGUOUS, or UNKNOWN and `rationale_code` with one of: `SALE_CUE`, `RENT_CUE`, `MIXED_OR_CONFLICT`, `NEGATION_OR_QUOTE`, `NO_TRANSACTION_EVIDENCE`, `UNRESOLVABLE`, or `OTHER`. Do not share packets before submission. The classifier is not run to generate labels.

**Vietnamese labeling guide**

- **SALE:** the ad clearly offers the property for sale.
- **RENT:** the ad clearly offers the property for rent/lease.
- **AMBIGUOUS:** active sale and rent claims conflict, the same ad offers both, or context does not permit a reliable choice.
- **UNKNOWN:** no explicit transaction evidence is present or the text is insufficient to identify a transaction.
- Ignore property type, price, area, posting time, and location when choosing the transaction label. Record only the predefined rationale code; do not put names, phone numbers, or free-form personal details in the packet.

The workflow requires at least two distinct reviewers to label every case. Unanimous cases are retained as consensus; disagreements require a third pseudonymous adjudicator, who must not be one of the original reviewers. The freeze operation preserves all reviewer labels and adjudication, binds them to the sanitized input hash and source revision, writes once (no overwrite), and produces a versioned benchmark whose SHA-256 is checked before evaluation:

```powershell
.\.venv\Scripts\python.exe scripts\transaction_annotations.py freeze `
  --approval C:\secure\approval.json `
  --sample C:\secure\sample.jsonl `
  --packet C:\secure\packets-v1\annotation-r2-v1-reviewer-01.csv `
  --packet C:\secure\packets-v1\annotation-r2-v1-reviewer-02.csv `
  --adjudications C:\secure\adjudications-v1.csv `
  --output C:\secure\benchmark-r2-v1.json `
  --benchmark-version r2-v1

.\.venv\Scripts\python.exe scripts\transaction_annotations.py evaluate `
  --benchmark C:\secure\benchmark-r2-v1.json
```

Omit `--adjudications` only if all reviewers agree on every case. The benchmark hash detects accidental modification; it is not a digital signature or proof of reviewer identity. Store the frozen artifact under the approved access/retention policy and keep it out of Git.

The tool enforces distinct pseudonymous IDs and records agreement/adjudication, but cannot prove that IDs belong to different people or that reviewers worked independently. The coordinator must verify reviewer independence and retain that approval evidence separately.

The proposed **200–300 record pilot** is suitable for workflow and error analysis but cannot satisfy the current classifier gate of at least 200 SALE and 200 RENT examples: that gate requires at least 400 labeled cases in total, likely more to include AMBIGUOUS/UNKNOWN and difficult cases. Keep pilot metrics descriptive; use a larger, pre-frozen held-out set for any classifier approval.

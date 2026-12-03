"""Rights-gated, local workflow for independent transaction-label review."""

from __future__ import annotations

import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import random
import re
from typing import Any

from processing.transaction_type_classifier import (
    TRANSACTION_LABELS,
    evaluate_transaction_classifier,
)


ANNOTATION_SCHEMA_VERSION = 1
RATIONALE_CODES = (
    "SALE_CUE",
    "RENT_CUE",
    "MIXED_OR_CONFLICT",
    "NEGATION_OR_QUOTE",
    "NO_TRANSACTION_EVIDENCE",
    "UNRESOLVABLE",
    "OTHER",
)
_CASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{2,63}\Z")
_REVIEWER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,63}\Z")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}(?!\w)")
_PHONE = re.compile(r"(?<!\d)(?:\+?84|0)(?:[\s().-]*\d){8,10}(?!\d)")
_CASE_FIELDS = {"case_id", "name_redacted", "description_redacted"}
_PACKET_FIELDS = (
    "benchmark_version",
    "input_sha256",
    "case_id",
    "reviewer_id",
    "name_redacted",
    "description_redacted",
    "label",
    "rationale_code",
)
_ADJUDICATION_FIELDS = (
    "benchmark_version",
    "input_sha256",
    "case_id",
    "adjudicator_id",
    "label",
    "rationale_code",
)


class AnnotationWorkflowError(ValueError):
    """A rights, privacy, schema, or review-workflow precondition failed."""


def _external_path(path: Path, workspace_root: Path, label: str) -> Path:
    resolved = path.expanduser().resolve()
    try:
        resolved.relative_to(workspace_root.resolve())
    except ValueError:
        return resolved
    raise AnnotationWorkflowError(f"{label} must be outside the repository workspace.")


def _aware_past_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        timestamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    return (
        timestamp.tzinfo is not None
        and timestamp.timestamp() <= datetime.now().timestamp()
    )


def validate_annotation_approval(approval: Any) -> dict[str, str]:
    """Require explicit row-text, academic-use, privacy, and retention approval."""
    required_text = (
        "dataset_id",
        "revision",
        "approval_reference",
        "rights_evidence_reference",
        "authorized_approver",
        "retention_policy_reference",
    )
    if not isinstance(approval, dict) or any(
        not isinstance(approval.get(field), str) or not approval[field].strip()
        for field in required_text
    ):
        raise AnnotationWorkflowError("The rights approval manifest is incomplete.")
    if approval.get("rights_review_status") != "approved":
        raise AnnotationWorkflowError("Source rights are not approved.")
    permitted_uses = approval.get("permitted_uses")
    if not isinstance(permitted_uses, list) or "ACADEMIC_ANALYSIS" not in permitted_uses:
        raise AnnotationWorkflowError("Academic analysis is not an approved source use.")
    if approval.get("listing_text_access_approved") is not True:
        raise AnnotationWorkflowError("Access to listing text is not explicitly approved.")
    if approval.get("privacy_review_status") != "approved":
        raise AnnotationWorkflowError("The listing-text privacy review is not approved.")
    if not _aware_past_timestamp(approval.get("reviewed_at")):
        raise AnnotationWorkflowError("The rights review timestamp is invalid or in the future.")
    return {
        "dataset_id": approval["dataset_id"].strip(),
        "revision": approval["revision"].strip(),
        "approval_reference": approval["approval_reference"].strip(),
        "rights_evidence_reference": approval["rights_evidence_reference"].strip(),
        "authorized_approver": approval["authorized_approver"].strip(),
        "retention_policy_reference": approval["retention_policy_reference"].strip(),
    }


def _load_approval(path: Path, workspace_root: Path) -> tuple[dict[str, Any], dict[str, str]]:
    approval_path = _external_path(path, workspace_root, "Rights approval manifest")
    try:
        approval = json.loads(approval_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise AnnotationWorkflowError("The external rights approval manifest is unavailable or invalid.") from error
    return approval, validate_annotation_approval(approval)


def _clean_records(records: Any) -> list[dict[str, str]]:
    if not isinstance(records, list) or not records or len(records) > 1000:
        raise AnnotationWorkflowError("The approved sample must contain between 1 and 1000 cases.")
    cleaned = []
    seen = set()
    for row_number, record in enumerate(records, start=1):
        if not isinstance(record, dict) or set(record) != _CASE_FIELDS:
            raise AnnotationWorkflowError(
                f"Sample row {row_number} must contain only case_id and redacted title/description."
            )
        case_id = record["case_id"]
        if not isinstance(case_id, str) or not _CASE_ID.fullmatch(case_id):
            raise AnnotationWorkflowError(f"Sample row {row_number} has an invalid pseudonymous case_id.")
        if case_id in seen:
            raise AnnotationWorkflowError(f"Sample row {row_number} duplicates a case_id.")
        seen.add(case_id)
        name = record["name_redacted"]
        description = record["description_redacted"]
        if (not isinstance(name, str) or not isinstance(description, str)
                or len(name) > 5000 or len(description) > 30_000):
            raise AnnotationWorkflowError(f"Sample row {row_number} has invalid redacted text.")
        if _EMAIL.search(name) or _EMAIL.search(description) or _PHONE.search(name) or _PHONE.search(description):
            raise AnnotationWorkflowError(
                f"Sample row {row_number} still contains a likely email address or phone number."
            )
        cleaned.append({
            "case_id": case_id,
            "name_redacted": name,
            "description_redacted": description,
        })
    return sorted(cleaned, key=lambda record: record["case_id"])


def _load_sample(path: Path, workspace_root: Path) -> tuple[list[dict[str, str]], str]:
    sample_path = _external_path(path, workspace_root, "Annotation sample")
    if sample_path.suffix.casefold() not in {".jsonl", ".ndjson"} or not sample_path.is_file():
        raise AnnotationWorkflowError("The approved sample must be an external JSONL file.")
    records = []
    try:
        with sample_path.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as error:
                    raise AnnotationWorkflowError(
                        f"Annotation sample line {line_number} is not valid JSON."
                    ) from error
    except (OSError, UnicodeError) as error:
        raise AnnotationWorkflowError("The external annotation sample could not be read.") from error
    cleaned = _clean_records(records)
    encoded = json.dumps(
        cleaned, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return cleaned, hashlib.sha256(encoded).hexdigest()


def _reviewer_ids(values: list[str]) -> list[str]:
    if not isinstance(values, list) or len(values) < 2:
        raise AnnotationWorkflowError("At least two independent reviewer IDs are required.")
    if any(not isinstance(value, str) or not _REVIEWER_ID.fullmatch(value) for value in values):
        raise AnnotationWorkflowError("Reviewer IDs must be pseudonymous safe identifiers.")
    if len(set(values)) != len(values):
        raise AnnotationWorkflowError("Reviewer IDs must be distinct.")
    return sorted(values)


def _version(value: str) -> str:
    if not isinstance(value, str) or not _VERSION.fullmatch(value):
        raise AnnotationWorkflowError("Benchmark version must be a short safe identifier.")
    return value


def prepare_reviewer_packets(
    *,
    approval_manifest: Path,
    sample_path: Path,
    output_directory: Path,
    benchmark_version: str,
    reviewer_ids: list[str],
    workspace_root: Path,
) -> dict[str, Any]:
    """Export blinded, separate reviewer CSVs from an approved sanitized sample."""
    _, approval_metadata = _load_approval(approval_manifest, workspace_root)
    records, input_sha256 = _load_sample(sample_path, workspace_root)
    reviewers = _reviewer_ids(reviewer_ids)
    version = _version(benchmark_version)
    output = _external_path(output_directory, workspace_root, "Packet output directory")
    if output.exists():
        raise AnnotationWorkflowError("Packet output directory already exists; refusing to overwrite it.")
    output.mkdir(parents=True)

    packet_paths = []
    for reviewer in reviewers:
        packet_path = output / f"annotation-{version}-{reviewer}.csv"
        ordered_records = list(records)
        random.Random(f"{version}:{reviewer}:{input_sha256}").shuffle(ordered_records)
        try:
            with packet_path.open("x", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=_PACKET_FIELDS)
                writer.writeheader()
                for record in ordered_records:
                    writer.writerow({
                        "benchmark_version": version,
                        "input_sha256": input_sha256,
                        "case_id": record["case_id"],
                        "reviewer_id": reviewer,
                        "name_redacted": record["name_redacted"],
                        "description_redacted": record["description_redacted"],
                        "label": "",
                        "rationale_code": "",
                    })
        except OSError as error:
            raise AnnotationWorkflowError("Could not write an external reviewer packet.") from error
        packet_paths.append(str(packet_path))

    return {
        "benchmark_version": version,
        "dataset_id": approval_metadata["dataset_id"],
        "revision": approval_metadata["revision"],
        "approval_reference": approval_metadata["approval_reference"],
        "input_sha256": input_sha256,
        "case_count": len(records),
        "reviewer_count": len(reviewers),
        "packet_paths": packet_paths,
    }


def _read_assignments(
    packet_paths: list[Path],
    *,
    records: list[dict[str, str]],
    input_sha256: str,
    benchmark_version: str,
    workspace_root: Path,
) -> tuple[dict[str, list[dict[str, str]]], list[str]]:
    case_ids = {record["case_id"] for record in records}
    text_by_id = {record["case_id"]: record for record in records}
    by_case: dict[str, list[dict[str, str]]] = {case_id: [] for case_id in case_ids}
    reviewers = []
    for path in packet_paths:
        packet = _external_path(path, workspace_root, "Reviewer assignment")
        try:
            with packet.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                if reader.fieldnames != list(_PACKET_FIELDS):
                    raise AnnotationWorkflowError("Reviewer packet schema does not match.")
                rows = list(reader)
        except (OSError, UnicodeError, csv.Error) as error:
            raise AnnotationWorkflowError("A reviewer packet could not be read.") from error
        if not rows:
            raise AnnotationWorkflowError("Reviewer packet is empty.")
        reviewer = rows[0].get("reviewer_id", "")
        if not _REVIEWER_ID.fullmatch(reviewer) or reviewer in reviewers:
            raise AnnotationWorkflowError("Reviewer packet IDs must be valid and distinct.")
        reviewers.append(reviewer)
        seen = set()
        for row in rows:
            case_id = row.get("case_id", "")
            if (row.get("benchmark_version") != benchmark_version
                    or row.get("input_sha256") != input_sha256
                    or row.get("reviewer_id") != reviewer
                    or case_id not in case_ids
                    or case_id in seen):
                raise AnnotationWorkflowError("Reviewer packet identity or case coverage is invalid.")
            if (row.get("name_redacted") != text_by_id[case_id]["name_redacted"]
                    or row.get("description_redacted") != text_by_id[case_id]["description_redacted"]):
                raise AnnotationWorkflowError(f"Reviewer packet text changed for {case_id}.")
            label = row.get("label")
            rationale = row.get("rationale_code")
            if label not in TRANSACTION_LABELS or rationale not in RATIONALE_CODES:
                raise AnnotationWorkflowError(f"Reviewer label or rationale is invalid for {case_id}.")
            by_case[case_id].append({
                "reviewer_id": reviewer,
                "label": label,
                "rationale_code": rationale,
            })
            seen.add(case_id)
        if seen != case_ids:
            raise AnnotationWorkflowError("Every reviewer must label every benchmark case.")
    if len(reviewers) < 2:
        raise AnnotationWorkflowError("At least two independent reviewer packets are required.")
    if any(len({item["reviewer_id"] for item in rows}) != len(reviewers) for rows in by_case.values()):
        raise AnnotationWorkflowError("Every case requires one label from each independent reviewer.")
    return by_case, sorted(reviewers)


def _read_adjudications(
    path: Path | None,
    *,
    disputed_case_ids: set[str],
    reviewers_by_case: dict[str, list[dict[str, str]]],
    input_sha256: str,
    benchmark_version: str,
    workspace_root: Path,
) -> dict[str, dict[str, str]]:
    if not disputed_case_ids:
        if path is not None:
            raise AnnotationWorkflowError("No adjudication file is expected when reviewers agree.")
        return {}
    if path is None:
        raise AnnotationWorkflowError("Reviewer disagreements require an independent adjudication file.")
    adjudication_path = _external_path(path, workspace_root, "Adjudication file")
    try:
        with adjudication_path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != list(_ADJUDICATION_FIELDS):
                raise AnnotationWorkflowError("Adjudication file schema does not match.")
            rows = list(reader)
    except (OSError, UnicodeError, csv.Error) as error:
        raise AnnotationWorkflowError("The adjudication file could not be read.") from error
    adjudications = {}
    for row in rows:
        case_id = row.get("case_id", "")
        adjudicator = row.get("adjudicator_id", "")
        if (row.get("benchmark_version") != benchmark_version
                or row.get("input_sha256") != input_sha256
                or case_id not in disputed_case_ids
                or case_id in adjudications
                or not _REVIEWER_ID.fullmatch(adjudicator)
                or adjudicator in {item["reviewer_id"] for item in reviewers_by_case[case_id]}
                or row.get("label") not in TRANSACTION_LABELS
                or row.get("rationale_code") not in RATIONALE_CODES):
            raise AnnotationWorkflowError(f"Adjudication is invalid or not independent for {case_id}.")
        adjudications[case_id] = {
            "adjudicator_id": adjudicator,
            "label": row["label"],
            "rationale_code": row["rationale_code"],
        }
    if set(adjudications) != disputed_case_ids:
        raise AnnotationWorkflowError("Adjudication must resolve every disagreement exactly once.")
    return adjudications


def freeze_benchmark(
    *,
    approval_manifest: Path,
    sample_path: Path,
    reviewer_packets: list[Path],
    output_path: Path,
    benchmark_version: str,
    workspace_root: Path,
    adjudication_path: Path | None = None,
) -> dict[str, Any]:
    """Freeze unanimous/adjudicated human labels; never infer or overwrite labels."""
    _, approval_metadata = _load_approval(approval_manifest, workspace_root)
    records, input_sha256 = _load_sample(sample_path, workspace_root)
    version = _version(benchmark_version)
    assignments, reviewer_ids = _read_assignments(
        reviewer_packets,
        records=records,
        input_sha256=input_sha256,
        benchmark_version=version,
        workspace_root=workspace_root,
    )
    disputed = {
        case_id for case_id, labels in assignments.items()
        if len({item["label"] for item in labels}) > 1
    }
    adjudications = _read_adjudications(
        adjudication_path,
        disputed_case_ids=disputed,
        reviewers_by_case=assignments,
        input_sha256=input_sha256,
        benchmark_version=version,
        workspace_root=workspace_root,
    )
    frozen_cases = []
    for record in records:
        case_id = record["case_id"]
        labels = assignments[case_id]
        adjudication = adjudications.get(case_id)
        expected = adjudication["label"] if adjudication else labels[0]["label"]
        frozen_cases.append({
            **record,
            "expected": expected,
            "review_annotations": labels,
            "adjudication": adjudication,
        })

    body = {
        "schema_version": ANNOTATION_SCHEMA_VERSION,
        "benchmark_version": version,
        "dataset_id": approval_metadata["dataset_id"],
        "revision": approval_metadata["revision"],
        "rights_approval_reference": approval_metadata["approval_reference"],
        "rights_evidence_reference": approval_metadata["rights_evidence_reference"],
        "authorized_approver": approval_metadata["authorized_approver"],
        "retention_policy_reference": approval_metadata["retention_policy_reference"],
        "input_sha256": input_sha256,
        "reviewer_ids": reviewer_ids,
        "case_count": len(frozen_cases),
        "unanimous_case_count": len(frozen_cases) - len(disputed),
        "adjudicated_case_count": len(disputed),
        "unanimous_fraction": (len(frozen_cases) - len(disputed)) / len(frozen_cases),
        "frozen_at": datetime.now().astimezone().isoformat(),
        "cases": frozen_cases,
    }
    canonical = json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    body["benchmark_sha256"] = hashlib.sha256(canonical).hexdigest()
    destination = _external_path(output_path, workspace_root, "Frozen benchmark")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with destination.open("x", encoding="utf-8") as stream:
            json.dump(body, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
    except FileExistsError as error:
        raise AnnotationWorkflowError("Frozen benchmark already exists; refusing to overwrite it.") from error
    except OSError as error:
        raise AnnotationWorkflowError("Could not write the frozen benchmark.") from error
    return {
        "benchmark_version": version,
        "benchmark_sha256": body["benchmark_sha256"],
        "case_count": len(frozen_cases),
        "unanimous_case_count": len(frozen_cases) - len(disputed),
        "adjudicated_case_count": len(disputed),
        "unanimous_fraction": (len(frozen_cases) - len(disputed)) / len(frozen_cases),
        "output_path": str(destination),
    }


def evaluate_frozen_benchmark(
    path: Path,
    *,
    workspace_root: Path,
) -> dict[str, Any]:
    """Verify a frozen artifact and evaluate the current classifier reproducibly."""
    benchmark_path = _external_path(path, workspace_root, "Frozen benchmark")
    try:
        benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise AnnotationWorkflowError("Frozen benchmark is unavailable or invalid.") from error
    if not isinstance(benchmark, dict):
        raise AnnotationWorkflowError("Frozen benchmark must be an object.")
    expected_hash = benchmark.get("benchmark_sha256")
    body = {key: value for key, value in benchmark.items() if key != "benchmark_sha256"}
    canonical = json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    if (not isinstance(expected_hash, str)
            or hashlib.sha256(canonical).hexdigest() != expected_hash
            or benchmark.get("schema_version") != ANNOTATION_SCHEMA_VERSION
            or not isinstance(benchmark.get("cases"), list)):
        raise AnnotationWorkflowError("Frozen benchmark integrity or schema validation failed.")
    cases = []
    for row in benchmark["cases"]:
        if (not isinstance(row, dict)
                or row.get("expected") not in TRANSACTION_LABELS
                or not isinstance(row.get("name_redacted"), str)
                or not isinstance(row.get("description_redacted"), str)):
            raise AnnotationWorkflowError("Frozen benchmark contains an invalid labeled case.")
        cases.append({
            "name": row["name_redacted"],
            "description": row["description_redacted"],
            "expected": row["expected"],
        })
    return {
        "benchmark_version": benchmark.get("benchmark_version"),
        "benchmark_sha256": expected_hash,
        "dataset_id": benchmark.get("dataset_id"),
        "revision": benchmark.get("revision"),
        "reviewer_count": len(benchmark.get("reviewer_ids", [])),
        "unanimous_fraction": benchmark.get("unanimous_fraction"),
        "adjudicated_case_count": benchmark.get("adjudicated_case_count"),
        **evaluate_transaction_classifier(cases),
    }



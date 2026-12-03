from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from processing.transaction_annotation import (
    AnnotationWorkflowError,
    evaluate_frozen_benchmark,
    freeze_benchmark,
    prepare_reviewer_packets,
)


def _approval_path(tmp_path, *, status="approved"):
    path = tmp_path / "rights-approval.json"
    path.write_text(json.dumps({
        "dataset_id": "test/rights-cleared-fixture",
        "revision": "fixture-revision",
        "rights_review_status": status,
        "permitted_uses": ["ACADEMIC_ANALYSIS"],
        "listing_text_access_approved": True,
        "privacy_review_status": "approved",
        "approval_reference": "synthetic-test-approval",
        "rights_evidence_reference": "synthetic-test-evidence",
        "authorized_approver": "approver-test",
        "retention_policy_reference": "synthetic-test-retention",
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
    }), encoding="utf-8")
    return path


def _sample_path(tmp_path, *, include_phone=False):
    path = tmp_path / "approved-sample.jsonl"
    records = [
        {
            "case_id": "case-001",
            "name_redacted": "Can ban nha",
            "description_redacted": "",
        },
        {
            "case_id": "case-002",
            "name_redacted": "Cho thue can ho",
            "description_redacted": "",
        },
    ]
    if include_phone:
        records[0]["description_redacted"] = "Lien he 0901234567"
    path.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )
    return path


def _prepare(tmp_path, *, sample_path=None):
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    return prepare_reviewer_packets(
        approval_manifest=_approval_path(tmp_path),
        sample_path=sample_path or _sample_path(tmp_path),
        output_directory=tmp_path / "packets",
        benchmark_version="fixture-v1",
        reviewer_ids=["reviewer-01", "reviewer-02"],
        workspace_root=workspace,
    )


def _fill_packet(path, labels):
    with path.open("r", encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
        fields = list(rows[0].keys())
    for row in rows:
        row["label"] = labels[row["case_id"]]
        row["rationale_code"] = (
            "SALE_CUE" if row["label"] == "SALE"
            else "RENT_CUE" if row["label"] == "RENT"
            else "NO_TRANSACTION_EVIDENCE"
        )
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def test_annotation_export_requires_scope_specific_rights_before_reading_sample(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    approval = _approval_path(tmp_path, status="pending")
    with pytest.raises(AnnotationWorkflowError, match="rights are not approved"):
        prepare_reviewer_packets(
            approval_manifest=approval,
            sample_path=tmp_path / "does-not-exist.jsonl",
            output_directory=tmp_path / "packets",
            benchmark_version="fixture-v1",
            reviewer_ids=["reviewer-01", "reviewer-02"],
            workspace_root=workspace,
        )
    assert not (tmp_path / "packets").exists()


def test_annotation_export_rejects_unredacted_contact_data(tmp_path):
    sample = _sample_path(tmp_path, include_phone=True)
    with pytest.raises(AnnotationWorkflowError, match="likely email address or phone number"):
        _prepare(tmp_path, sample_path=sample)
    assert not (tmp_path / "packets").exists()


def test_frozen_benchmark_requires_independent_adjudication_and_is_integrity_checked(tmp_path):
    prepared = _prepare(tmp_path)
    packet_paths = [Path(path) for path in prepared["packet_paths"]]
    _fill_packet(packet_paths[0], {"case-001": "SALE", "case-002": "RENT"})
    _fill_packet(packet_paths[1], {"case-001": "SALE", "case-002": "UNKNOWN"})

    approval = _approval_path(tmp_path)
    sample = _sample_path(tmp_path)
    workspace = tmp_path / "workspace"
    output = tmp_path / "benchmark.json"
    freeze_args = {
        "approval_manifest": approval,
        "sample_path": sample,
        "reviewer_packets": packet_paths,
        "output_path": output,
        "benchmark_version": "fixture-v1",
        "workspace_root": workspace,
    }
    with pytest.raises(AnnotationWorkflowError, match="require an independent adjudication"):
        freeze_benchmark(**freeze_args)
    assert not output.exists()

    adjudication = tmp_path / "adjudications.csv"
    adjudication.write_text(
        "benchmark_version,input_sha256,case_id,adjudicator_id,label,rationale_code\n"
        f"fixture-v1,{prepared['input_sha256']},case-002,reviewer-03,RENT,RENT_CUE\n",
        encoding="utf-8",
    )
    frozen = freeze_benchmark(**{**freeze_args, "adjudication_path": adjudication})
    assert frozen["case_count"] == 2
    assert frozen["unanimous_case_count"] == 1
    assert frozen["adjudicated_case_count"] == 1
    assert frozen["unanimous_fraction"] == 0.5

    evaluation = evaluate_frozen_benchmark(output, workspace_root=workspace)
    assert evaluation["sample_count"] == 2
    assert evaluation["unanimous_fraction"] == 0.5
    assert evaluation["confusion_matrix_actual_by_predicted"]["SALE"]["SALE"] == 1
    assert evaluation["confusion_matrix_actual_by_predicted"]["RENT"]["RENT"] == 1

    benchmark = json.loads(output.read_text(encoding="utf-8"))
    benchmark["cases"][0]["expected"] = "UNKNOWN"
    output.write_text(json.dumps(benchmark), encoding="utf-8")
    with pytest.raises(AnnotationWorkflowError, match="integrity or schema"):
        evaluate_frozen_benchmark(output, workspace_root=workspace)


def test_freeze_refuses_overwrite_of_existing_benchmark(tmp_path):
    prepared = _prepare(tmp_path)
    packet_paths = [Path(path) for path in prepared["packet_paths"]]
    for path in packet_paths:
        _fill_packet(path, {"case-001": "SALE", "case-002": "RENT"})
    output = tmp_path / "benchmark.json"
    output.write_text("preserve", encoding="utf-8")
    with pytest.raises(AnnotationWorkflowError, match="refusing to overwrite"):
        freeze_benchmark(
            approval_manifest=_approval_path(tmp_path),
            sample_path=_sample_path(tmp_path),
            reviewer_packets=packet_paths,
            output_path=output,
            benchmark_version="fixture-v1",
            workspace_root=tmp_path / "workspace",
        )
    assert output.read_text(encoding="utf-8") == "preserve"

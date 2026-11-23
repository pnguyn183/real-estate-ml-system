from __future__ import annotations

from datetime import datetime, timezone
import uuid

import pytest

from processing.real_data_contract import R2_SOURCE_SPEC, build_listing_event
from processing.transaction_type_classifier import (
    TRANSACTION_CLASSIFIER_VERSION,
    classify_transaction_type,
    evaluate_transaction_classifier,
    validate_inference_policy,
)


_REFERENCE_CASES = (
    {"name": "Cần bán nhà mặt tiền", "expected": "SALE"},
    {"name": "Cho thuê căn hộ đầy đủ nội thất", "expected": "RENT"},
    {"name": "Bán nhà hoặc cho thuê nhà", "expected": "AMBIGUOUS"},
    {"name": "Căn hộ 2 phòng ngủ, gần trường học", "expected": "UNKNOWN"},
    {"name": "Không bán căn hộ này", "expected": "UNKNOWN"},
    {"name": '"Cần bán nhà"', "expected": "AMBIGUOUS"},
    {
        "name": "Nhà phố trung tâm, pháp lý đầy đủ",
        "description": (
            "Diện tích rộng, gần trường học và bệnh viện. "
            "Chính chủ cần bán, xem nhà theo lịch hẹn."
        ),
        "expected": "SALE",
    },
    {
        "name": "Cần bán căn hộ",
        "description": "Chỉ cho thuê, không bán.",
        "expected": "AMBIGUOUS",
    },
    {"description": "Cho thue can ho CC, noi that co ban", "expected": "RENT"},
    {"name": "CAN BAN NHA", "expected": "SALE"},
    {"description": "Cho thuê CHCC, vào ở ngay", "expected": "RENT"},
    {
        "name": "Căn hộ diện tích 80m2",
        "description": "Giá 0 đồng, giá không hợp lệ",
        "expected": "UNKNOWN",
    },
    {
        "name": "Cần bán nhà",
        "description": "Giá ghi là dữ liệu lỗi",
        "expected": "SALE",
    },
    {
        "name": "Không bán nhưng cho thuê căn hộ",
        "expected": "RENT",
    },
    {
        "name": "Vừa bán vừa cho thuê căn hộ",
        "expected": "AMBIGUOUS",
    },
    {"name": "Nhà phố phục vụ mua bán", "expected": "AMBIGUOUS"},
    {
        "name": "Cần bán nhà",
        "description": "Không bán nữa, hiện đang cho thuê",
        "expected": "AMBIGUOUS",
    },
    {
        "name": "Nhà đang cho thuê",
        "transaction_type_source": "Bán",
        "expected": "RENT",
        "classification_result": "AMBIGUOUS",
        "classification_expected": "AMBIGUOUS",
    },
)


def _approved_test_policy():
    return {
        "status": "approved",
        "classifier_version": TRANSACTION_CLASSIFIER_VERSION,
        "evaluation_reference": "synthetic-unit-fixture-only",
        "approval_reference": "synthetic-test-policy",
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "test_set_scope": "held_out",
        "independent_labels_reviewed": True,
        "independent_test_size": 400,
        "sale_support": 200,
        "sale_precision": 0.99,
        "sale_recall": 0.95,
        "sale_precision_wilson_lower_95": 0.97,
        "rent_support": 200,
        "rent_precision": 0.99,
        "rent_recall": 0.95,
        "rent_precision_wilson_lower_95": 0.97,
    }


@pytest.mark.parametrize("case", _REFERENCE_CASES)
def test_synthetic_reference_cases(case):
    result = classify_transaction_type(
        name=case.get("name"),
        description=case.get("description"),
        transaction_type_source=case.get("transaction_type_source"),
    )
    assert result["transaction_type_inferred"] == case["expected"]
    assert result["classification_result"] == case.get(
        "classification_result", case["expected"],
    )
    assert result["confidence"] is None
    assert result["classifier_version"] == TRANSACTION_CLASSIFIER_VERSION
    if (result["classification_method"] == "deterministic_phrase_rules"
            and result["classification_result"] in {"SALE", "RENT"}):
        assert result["review_required"] is True
        assert result["quality_status"] == "HEURISTIC_UNCALIBRATED"
    assert all(
        set(span) == {
            "field", "start", "end", "cue", "label",
            "negated", "quoted", "context_only",
        }
        for span in result["evidence_spans"]
    )


def test_text_rule_cannot_override_an_explicit_source_field():
    result = classify_transaction_type(
        name="Cho thuê nhà",
        transaction_type_source="Bán",
    )
    assert result["transaction_type_inferred"] == "RENT"
    assert result["classification_result"] == "AMBIGUOUS"
    assert result["transaction_type"] is None
    assert result["review_required"] is True

    event, reason = build_listing_event(
        {
            "name": "Cho thuê nhà",
            "property_type_name": "Nhà",
            "province_name": "Hồ Chí Minh",
            "transaction_type": "Bán",
        },
        source={
            **R2_SOURCE_SPEC,
            "rights_review_status": "approved",
            "approval_reference": "synthetic-test-only",
        },
        batch_id=str(uuid.uuid4()),
        snapshot_checksum="a" * 64,
    )
    assert event is None
    assert reason == "transaction_type_ambiguous_or_unknown"


def test_inference_requires_approved_independent_evaluation_policy():
    inferred = classify_transaction_type(name="Cần bán căn hộ")
    assert inferred["transaction_type_inferred"] == "SALE"
    assert inferred["transaction_type"] is None
    assert inferred["review_required"] is True

    approved = classify_transaction_type(
        name="Cần bán căn hộ",
        inference_policy=_approved_test_policy(),
    )
    assert approved["transaction_type"] == "sale"
    assert approved["transaction_type_inferred"] == "SALE"
    assert approved["review_required"] is False
    assert approved["quality_status"] == "POLICY_APPROVED_HEURISTIC"
    assert approved["confidence"] is None

    with pytest.raises(ValueError, match="holdout quality"):
        validate_inference_policy({
            **_approved_test_policy(),
            "sale_precision": 0.8,
        })


def test_evaluator_reports_confusion_matrix_for_supplied_labels_only():
    result = evaluate_transaction_classifier(_REFERENCE_CASES)
    matrix = result["confusion_matrix_actual_by_predicted"]
    assert result["sample_count"] == len(_REFERENCE_CASES)
    assert matrix["SALE"]["SALE"] > 0
    assert matrix["RENT"]["RENT"] > 0
    assert matrix["AMBIGUOUS"]["AMBIGUOUS"] > 0
    assert matrix["UNKNOWN"]["UNKNOWN"] > 0
    assert sum(sum(row.values()) for row in matrix.values()) == len(_REFERENCE_CASES)


def test_importer_contract_keeps_inferred_and_source_types_separate():
    source = {
        **R2_SOURCE_SPEC,
        "rights_review_status": "approved",
        "approval_reference": "synthetic-test-only",
        "transaction_classification_policy": _approved_test_policy(),
    }
    event, reason = build_listing_event(
        {
            "name": "Cần bán nhà",
            "description": "Diện tích tốt, pháp lý rõ.",
            "property_type_name": "Nhà",
            "province_name": "Hồ Chí Minh",
            "price": "not-a-price",
            "area": 80,
        },
        source=source,
        batch_id=str(uuid.uuid4()),
        snapshot_checksum="a" * 64,
        ingested_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        snapshot_row_offset=4,
    )
    assert reason is None
    assert event is not None
    record = event["record"]
    assert record["transaction_type"] == "sale"
    assert record["classification_result"] == "SALE"
    assert record["transaction_type_source"] is None
    assert record["transaction_type_inferred"] == "SALE"
    assert record["classification_method"] == "deterministic_phrase_rules"
    assert record["evidence_fields"] == ["name"]
    assert record["review_required"] is False
    assert record["price_raw"] == "not-a-price"


def test_importer_refuses_unapproved_inferred_labels_but_retains_explicit_source_fact():
    source = {
        **R2_SOURCE_SPEC,
        "rights_review_status": "approved",
        "approval_reference": "synthetic-test-only",
    }
    row = {
        "name": "Cần bán nhà",
        "property_type_name": "Nhà",
        "province_name": "Hồ Chí Minh",
    }
    event, reason = build_listing_event(
        row,
        source=source,
        batch_id=str(uuid.uuid4()),
        snapshot_checksum="a" * 64,
        snapshot_row_offset=0,
    )
    assert event is None
    assert reason == "inferred_transaction_policy_not_approved"

    row["transaction_type"] = "Bán"
    event, reason = build_listing_event(
        row,
        source=source,
        batch_id=str(uuid.uuid4()),
        snapshot_checksum="a" * 64,
        snapshot_row_offset=0,
    )
    assert reason is None
    assert event is not None
    assert event["record"]["transaction_type_source"] == "SALE"
    assert event["record"]["transaction_type_inferred"] == "SALE"
    assert event["record"]["classification_result"] == "SALE"
    assert event["record"]["review_required"] is True

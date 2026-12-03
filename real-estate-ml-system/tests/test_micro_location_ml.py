"""Synthetic software contract fixtures only; never market performance evidence."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys

import pytest

from modeling.micro_location_features import (
    MICRO_FEATURES, haversine_m, leakage_safe_split, normalize_subject,
    prepare_training_records,
)
from modeling.micro_location_model import (
    _metrics, _safe_records, evaluate_micro_location_records,
    micro_model_status, predict_validated_micro_location,
)


def contract_fixture(index=0):
    """An invented row for validation tests, not real data or evaluation input."""
    stamp = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    return {
        "area": 80 + index, "type": "Nhà phố", "transaction": "sale",
        "province": "Test province", "ward": "Test ward", "property_uid": f"fixture-{index}",
        "price_vnd": 3_000_000_000 + index * 100_000_000,
        "source_url": f"https://contract-fixture-data.com/listing/{index}",
        "source_name": "Invented software contract fixture", "source_verified": True,
        "observed_at": stamp, "latitude": 10 + index * 0.05, "longitude": 106 + index * 0.05,
        "micro_features": {"access_type": "alley" if index % 2 else "frontage", "alley_width_m": 3 + index % 3},
        "feature_provenance": {
            name: {"status": "verified", "source": {"title": "Software fixture"}, "verified_by": "fixture-admin", "verified_at": stamp}
            for name in ("access_type", "alley_width_m")
        },
    }


def test_coordinates_never_manufacture_alley_flood_or_network_features():
    row = normalize_subject({"latitude": 10.1, "longitude": 106.2})
    assert row["latitude"] == 10.1
    assert all(row[name] is None for name in MICRO_FEATURES)
    assert all(row["feature_provenance"][name] == "missing" for name in MICRO_FEATURES)


@pytest.mark.parametrize("missing", ["source", "verified_by", "verified_at"])
def test_verified_metadata_requires_source_verifier_and_timestamp(missing):
    record = contract_fixture()
    del record["feature_provenance"]["access_type"][missing]
    assert normalize_subject(record)["feature_provenance"]["access_type"] == "declared"


def test_future_verification_invalid_numeric_and_partial_coordinates_stay_unknown():
    record = contract_fixture()
    record["feature_provenance"]["access_type"]["verified_at"] = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    record["micro_features"].update(alley_width_m=float("nan"), floor=2.5, elevation_m=float("inf"), car_access="maybe")
    del record["longitude"]
    row = normalize_subject(record)
    assert row["latitude"] is None and row["longitude"] is None
    assert row["feature_provenance"]["access_type"] == "declared"
    assert all(row[name] is None for name in ("alley_width_m", "floor", "elevation_m", "car_access"))


@pytest.mark.parametrize("marker", [{"is_synthetic": True}, {"test_fixture": True}, {"is_demo": True}, {"source_type": "stress_agent"}, {"training_excluded": True}])
def test_tagged_generated_rows_cannot_enter_training(marker):
    rows, report = prepare_training_records([{**contract_fixture(), **marker}])
    assert rows == []
    assert report["rejection_reasons"]["synthetic_or_excluded"] == 1


def test_government_land_table_is_not_a_market_price_training_target():
    rows, report = prepare_training_records([{**contract_fixture(), "source_type": "government_land_table"}])
    assert rows == []
    assert report["rejection_reasons"]["government_land_table_is_not_market_target"] == 1


def test_reposts_with_changed_price_remain_one_property_and_keep_verified_metadata():
    first = contract_fixture()
    second = deepcopy(first)
    second.update(price_vnd=4_000_000_000, source_url="https://contract-fixture-data.com/repost/22", observed_at=datetime.now(timezone.utc).isoformat())
    rows, quality = prepare_training_records([first, second])
    assert len(rows) == 1 and rows[0]["price_vnd"] == second["price_vnd"]
    assert quality["duplicate_or_reposted_records_removed"] == 1
    assert rows[0]["verified_micro_features"] == ["alley_width_m", "access_type"]
    assert normalize_subject(rows[0])["feature_provenance"]["access_type"] == "verified"
    reverse_rows, _ = prepare_training_records([second, first])
    assert reverse_rows[0]["_property_group"] == rows[0]["_property_group"]


def test_rental_period_unknown_is_rejected_not_assumed_monthly():
    record = {**contract_fixture(), "transaction": "rent"}
    rows, report = prepare_training_records([record])
    assert rows == []
    assert "unknown_property_or_price_period" in report["rejection_reasons"]


def test_mixed_transaction_or_property_cohort_does_not_produce_metrics():
    sale = contract_fixture()
    rent = {**contract_fixture(1), "transaction": "rent", "rental_period": "month"}
    result = evaluate_micro_location_records([sale, rent])
    assert result["status"] == "insufficient_data" and result["variants"] is None
    assert "select_one_property_type_transaction_and_rental_period" in result["promotion_gate"]["reasons"]


def test_buffer_excludes_nearby_properties_across_cell_edges():
    rows = [
        {"_property_group": "left", "latitude": 10.01999, "longitude": 106.01},
        {"_property_group": "right", "latitude": 10.02001, "longitude": 106.01},
    ] + [{"_property_group": f"far-{index}", "latitude": 11 + index * 0.1, "longitude": 106.01} for index in range(8)]
    found_boundary_split = False
    for seed in range(10):
        train, test, info = leakage_safe_split(rows, seed=seed)
        assert all(haversine_m(rows[a], rows[b]) >= 300 for a in train for b in test)
        found_boundary_split |= info["buffer_removed_train_records"] > 0
    assert found_boundary_split


def test_missing_coordinates_prevent_claim_of_spatial_validation():
    rows = [{"_property_group": str(index), "latitude": None, "longitude": None} for index in range(10)]
    _, _, info = leakage_safe_split(rows)
    assert info["spatial_validation"] is False and info["buffer_m"] is None


def test_evaluation_text_excludes_seller_price_and_arbitrary_description():
    row = {**contract_fixture(), "title": "Price 99 billion", "description": "99,000,000,000 VND", "text_features": "Target 99000000000"}
    safe = _safe_records([row])[0]
    assert safe["title"] == safe["description"] == ""
    assert "99" not in safe["text_features"] and "Target" not in safe["text_features"]


def test_verified_features_survive_frame_and_partial_missing_categories_fit():
    # Small invented fixture trains only an ephemeral software check. Its score
    # is not reported or persisted as a real model evaluation.
    from modeling.price_model import build_feature_frame, build_regression_pipeline
    records = [contract_fixture(index) for index in range(30)]
    records[0]["micro_features"].pop("access_type")
    rows, _ = prepare_training_records(records)
    frame = build_feature_frame(_safe_records(rows))
    assert frame["access_type"].notna().sum() == 29
    assert frame["province_slug"].notna().all()
    model = build_regression_pipeline(include_micro_location_features=True)
    model.fit(frame, frame["price_vnd"])
    assert model.predict(frame.iloc[:1])[0] > 0


def test_unit_price_errors_are_computed_from_each_property_area():
    # Analytical numbers solely verify the error formula, not model quality.
    result = _metrics([100, 300], [120, 260], [10, 20])
    assert result["mae_vnd"] == 30
    assert result["mae_vnd_m2"] == 2
    assert result["rmse_vnd_m2"] == 2


def test_no_config_adapter_does_not_need_optional_dependencies(monkeypatch):
    monkeypatch.delenv("HOMENEST_MICRO_MODEL_PATH", raising=False)
    assert predict_validated_micro_location({})["reason"] == "model_not_configured"
    result = subprocess.run([sys.executable, "-S", "-c", "from modeling.micro_location_model import micro_model_status; assert micro_model_status()['available'] is False"], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_unpassed_manifest_rejected_without_joblib_deserialization(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"schema_version": 1, "artifact": "candidate.joblib", "promotion_gate": {"passed": False}}), encoding="utf-8")
    assert micro_model_status(tmp_path)["reason"] == "promotion_gate_not_passed"
    assert predict_validated_micro_location({}, tmp_path)["available"] is False


def test_passed_flag_without_actual_validation_manifest_cannot_enable_model(tmp_path):
    manifest = {"schema_version": 1, "artifact": "candidate.joblib", "required_micro_features": ["access_type"], "promotion_gate": {"passed": True}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert micro_model_status(tmp_path)["reason"] == "invalid_validation_manifest"


def test_malformed_manifest_is_unavailable_not_server_exception(tmp_path):
    (tmp_path / "manifest.json").write_text("[]", encoding="utf-8")
    assert micro_model_status(tmp_path)["reason"] == "unsupported_manifest"


def test_artifact_hash_mismatch_is_rejected_before_deserialization(tmp_path, monkeypatch):
    import modeling.micro_location_model as module
    manifest = {"schema_version": 1, "artifact": "candidate.joblib", "artifact_sha256": "wrong", "required_micro_features": ["access_type"], "promotion_gate": {"passed": True}, "created_at": datetime.now(timezone.utc).isoformat()}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "candidate.joblib").write_bytes(b"software fixture; never unpickled")
    monkeypatch.setattr(module, "_valid_manifest_evaluation", lambda manifest: True)
    assert micro_model_status(tmp_path)["reason"] == "artifact_integrity_failed"


def inference_manifest_fixture():
    """Mock metadata only, bypassing real model validation for boundary tests."""
    import sklearn
    return {
        "required_micro_features": ["access_type"], "cohort": ["house", "sale", None],
        "provinces": ["test province"], "numeric_support": {"area_m2": [70, 200], "latitude": [9, 12], "longitude": [105, 109]},
        "micro_support": {"access_type": ["alley", "frontage"]},
        "unsupported_features": [name for name in MICRO_FEATURES if name != "access_type"],
        "baseline_features": ["area_m2", "property_type", "province", "latitude", "longitude"],
        "model_version": "software-fixture-only", "sklearn_version": sklearn.__version__, "validation_metrics": None,
    }


@pytest.mark.parametrize("change, reason", [
    ({"micro_features": {}}, "missing_required_features"),
    ({"transaction": "rent", "rental_period": "month"}, "model_cohort_mismatch"),
    ({"area": 500}, "area_outside_validated_range"),
    ({"latitude": 20}, "location_outside_validated_coverage"),
    ({"micro_features": {"access_type": "internal_road"}}, "micro_feature_outside_validated_range"),
])
def test_inference_refuses_missing_or_out_of_support_subjects(tmp_path, monkeypatch, change, reason):
    import modeling.micro_location_model as module
    monkeypatch.setattr(module, "_read_manifest", lambda path: (tmp_path, inference_manifest_fixture(), None))
    result = predict_validated_micro_location({**contract_fixture(), **change})
    assert result["available"] is False and result["reason"] == reason


def test_optional_adapter_uses_provided_features_and_labels_declarations(tmp_path, monkeypatch):
    # Stub predictions test the API contract only; no real model or market score.
    import joblib
    import modeling.micro_location_model as module

    class StubModel:
        def __init__(self, amount):
            self.amount = amount

        def predict(self, frame):
            assert frame["access_type"].iloc[0] == "frontage"
            assert frame["area_m2"].iloc[0] == 80
            return [self.amount]

    monkeypatch.setattr(module, "_read_manifest", lambda path: (tmp_path, inference_manifest_fixture(), None))
    monkeypatch.setattr(joblib, "load", lambda path: {"current_model": StubModel(3_000_000_000), "current_model_plus_verified_micro_location": StubModel(3_200_000_000)})
    subject = contract_fixture()
    subject["feature_provenance"] = {}
    result = predict_validated_micro_location(subject)
    assert result["available"] is True
    assert result["price_per_m2_vnd"] == 40_000_000
    assert result["feature_provenance"]["access_type"] == "declared"
    assert "alley_width_m" not in result["features_used"]
    assert result["comparison"]["interpretation"] == "association_not_causation"


def test_evaluation_orchestration_uses_same_disjoint_splits_and_never_publishes(monkeypatch):
    # Mock estimators verify orchestration with invented rows. These numerical
    # test results are never real market metrics and are never written to disk.
    import numpy as np
    import modeling.price_model as price_model
    import modeling.micro_location_model as micro_model
    fits = []

    class Estimator:
        def fit(self, frame, target):
            self.indices = set(frame.index)
            self.price = float(target.median())
            assert frame["description"].eq("").all()
            assert frame["title"].eq("").all()
            fits.append(self.indices)
            return self

        def predict(self, frame):
            assert not self.indices & set(frame.index)
            return np.repeat(self.price, len(frame))

    monkeypatch.setattr(price_model, "build_regression_pipeline", lambda **kwargs: Estimator())
    monkeypatch.setattr(micro_model, "_save_candidate", lambda *args: pytest.fail("Candidate save was not explicitly requested"))
    result = evaluate_micro_location_records([contract_fixture(index) for index in range(200)])
    assert result["status"] == "evaluated"
    assert len(result["folds"]) == 3 and len(fits) == 6
    assert all(fits[index] == fits[index + 1] for index in (0, 2, 4))
    assert all(fold["validation"]["spatial_validation"] for fold in result["folds"])
    assert result["promotion_gate"]["passed"] is False
    assert result["promotion"] == "not_performed" and "candidate_path" not in result


def test_insufficient_candidate_request_creates_no_files(tmp_path):
    target = tmp_path / "candidate-only"
    result = evaluate_micro_location_records([{**contract_fixture(), "test_fixture": True}], candidate_directory=target)
    assert result["variants"] is None and not target.exists()


def test_cli_defaults_to_audit_and_refuses_to_overwrite_report(tmp_path, capsys):
    from scripts.evaluate_micro_location import main
    source = tmp_path / "fixture.json"
    report = tmp_path / "audit.json"
    source.write_text(json.dumps([{**contract_fixture(), "test_fixture": True}]), encoding="utf-8")
    assert main(["--input", str(source), "--report", str(report)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "audit_only" and output["variants"] is None
    previous = report.read_bytes()
    with pytest.raises(FileExistsError):
        main(["--input", str(source), "--report", str(report)])
    assert report.read_bytes() == previous


def test_legacy_evaluation_branch_never_starts_service_or_publishes_model(tmp_path, monkeypatch):
    pytest.importorskip("pymongo")
    from modeling import train_model
    source, output = tmp_path / "empty.json", tmp_path / "quality.json"
    source.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["train_model.py", "--evaluate-micro-location", "--input-json", str(source), "--micro-location-metrics-path", str(output)])
    monkeypatch.setattr(train_model, "start_prometheus_server", lambda *args: pytest.fail("Evaluation must not open a service port"))
    monkeypatch.setattr(train_model.RealEstatePriceModel, "train", lambda *args, **kwargs: pytest.fail("Evaluation must not publish production aliases"))
    with pytest.raises(SystemExit) as exit_result:
        train_model.main()
    assert exit_result.value.code == 2
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "insufficient_data"


def test_actual_catalog_audit_is_aggregate_and_evaluation_stays_unavailable():
    path = Path(__file__).resolve().parents[2] / "gd_Streamlit" / "properties.json"
    records = json.loads(path.read_text(encoding="utf-8"))
    result = evaluate_micro_location_records(records)
    assert result["status"] == "insufficient_data"
    assert result["variants"] is None and result["production_model_evaluation"]["metrics"] is None
    assert result["promotion"] == "not_performed"
    encoded = json.dumps(result)
    assert all(str(record.get("contact")) not in encoded for record in records if record.get("contact"))

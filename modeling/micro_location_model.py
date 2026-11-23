"""Optional micro-location model evaluation and guarded candidate inference.

Importing this adapter needs only Python's standard library. Training never
calls RealEstatePriceModel.train(), publish_model(), or changes a stable alias.
Only trusted server configuration may choose a local joblib candidate bundle.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import secrets

from modeling.micro_location_features import (
    BASE_CATEGORICAL, BASE_NUMERIC, MICRO_FEATURES, cohort_key,
    leakage_safe_split, normalize_subject, prepare_training_records,
)

SCHEMA_VERSION = 1
MIN_RECORDS = 200
MIN_TEST_RECORDS = 30
MIN_TRAIN_RECORDS = 100
VALIDATION_SEEDS = (42, 137, 733)
MIN_VERIFIED_COVERAGE = 0.8
MAX_OBSERVATION_AGE_DAYS = 730
MAX_MODEL_AGE_DAYS = 180


def _json_finite(value):
    if isinstance(value, dict):
        return {str(key): _json_finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_finite(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _safe_records(rows):
    """Keep structured signals; exclude target prices in listing free text."""
    result = []
    for original in rows:
        row = dict(original)
        row.update(title="", description="", address="", furniture="")
        row["text_features"] = " | ".join(str(row.get(key) or "") for key in ("property_type", "province", "ward", "legal")) or "property"
        row.update(province_slug=row.get("province"), district_slug=row.get("district"), ward_slug=row.get("ward"), listing_type=row.get("transaction"))
        result.append(row)
    return result


def _metrics(actual, prediction, areas):
    import numpy as np
    from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
    prediction = np.asarray(prediction, dtype=float)
    actual = np.asarray(actual, dtype=float)
    areas = np.asarray(areas, dtype=float)
    if not np.isfinite(prediction).all() or (prediction <= 0).any():
        raise ValueError("Model produced invalid non-positive/non-finite prices")
    residual = actual - prediction
    unit_residual = residual / areas
    return _json_finite({
        "mae_vnd": float(mean_absolute_error(actual, prediction)),
        "rmse_vnd": float(np.sqrt(mean_squared_error(actual, prediction))),
        "r2": float(r2_score(actual, prediction, force_finite=False)) if len(actual) > 1 else None,
        "median_absolute_error_vnd": float(np.median(np.abs(residual))),
        "mae_vnd_m2": float(np.mean(np.abs(unit_residual))),
        "rmse_vnd_m2": float(np.sqrt(np.mean(unit_residual ** 2))),
        "median_absolute_error_vnd_m2": float(np.median(np.abs(unit_residual))),
        "median_absolute_percentage_error": float(np.median(np.abs(residual / actual))),
    })


def _coverage(rows):
    return {
        name: {
            "provided": sum(row.get(name) is not None for row in rows),
            "verified": sum(name in row.get("verified_micro_features", []) for row in rows),
            "verified_fraction": sum(name in row.get("verified_micro_features", []) for row in rows) / max(1, len(rows)),
            "unique_verified_values": len({row[name] for row in rows if name in row.get("verified_micro_features", [])}),
        }
        for name in MICRO_FEATURES
    }


def _gate_folds(folds, supported):
    reasons = []
    if not supported:
        reasons.append("no_micro_feature_with_verified_coverage_and_variation")
    if len(folds) != len(VALIDATION_SEEDS):
        reasons.append("incomplete_repeated_validation")
    for fold in folds:
        split = fold["validation"]
        if not split["spatial_validation"] or split["total_groups"] < 10 or split["held_out_groups"] < 2:
            reasons.append("insufficient_spatial_validation")
        if split["train_records"] < MIN_TRAIN_RECORDS or split["test_records"] < MIN_TEST_RECORDS:
            reasons.append("insufficient_independent_holdout_size")
        for name in supported:
            if min(fold["feature_coverage"][part][name]["verified_fraction"] for part in ("train", "test")) < MIN_VERIFIED_COVERAGE:
                reasons.append("inadequate_verified_feature_coverage_in_holdout")
        baseline, micro = fold["variants"]["current_model"], fold["variants"]["current_model_plus_verified_micro_location"]
        if not (micro["mae_vnd"] < baseline["mae_vnd"] * 0.95 and micro["mae_vnd_m2"] < baseline["mae_vnd_m2"] * 0.95):
            reasons.append("micro_mae_improvement_below_five_percent")
        if micro["rmse_vnd"] > baseline["rmse_vnd"] or micro["rmse_vnd_m2"] > baseline["rmse_vnd_m2"]:
            reasons.append("micro_rmse_regression")
        if micro.get("r2") is None or micro["r2"] < 0:
            reasons.append("micro_r2_not_reliable")
    return {"passed": not reasons, "reasons": sorted(set(reasons)), "policy": "All three spatial holdouts need >=5% total and unit MAE improvement, no RMSE regression, nonnegative R2, and verified coverage >=80%. No automatic production promotion."}


def evaluate_micro_location_records(records, *, candidate_directory=None):
    """Evaluate real source-reviewed data. Insufficiency returns null metrics.

    A single property family, sale/rent category and rent period is required.
    The refit baseline uses the existing estimator architecture and the SAME
    leak-safe structured-only text as its augmented counterpart. It is not an
    evaluation of an absent production artifact.
    """
    rows, quality = prepare_training_records(records)
    result = {
        "schema_version": SCHEMA_VERSION, "status": "insufficient_data", "quality": quality,
        "variants": None, "folds": [], "promotion": "not_performed", "promotion_gate": {"passed": False, "reasons": []},
        "production_model_evaluation": {"status": "not_evaluated", "metrics": None, "reason": "Existing production artifact is not loaded or changed; comparison refits its architecture."},
        "baseline_definition": "Existing VotingRegressor + log target architecture refit on the same cohort and split; target-bearing free text excluded from BOTH variants.",
    }
    reasons = []
    if len(rows) < MIN_RECORDS:
        reasons.append(f"need_at_least_{MIN_RECORDS}_verified_unique_market_properties")
    cohorts = {cohort_key(row) for row in rows}
    if len(cohorts) != 1:
        reasons.append("select_one_property_type_transaction_and_rental_period")
    now = datetime.now(timezone.utc)
    stale = sum((now - datetime.fromisoformat(row["observed_at"])).days > MAX_OBSERVATION_AGE_DAYS for row in rows)
    quality["records_older_than_two_years"] = stale
    if stale:
        reasons.append("stale_market_records_require_curated_cohort")
    coverage = _coverage(rows)
    result["feature_coverage"] = coverage
    supported = [name for name in MICRO_FEATURES if coverage[name]["verified_fraction"] >= MIN_VERIFIED_COVERAGE and coverage[name]["unique_verified_values"] > 1]
    result["supported_micro_features"] = supported
    result["unsupported_micro_features"] = [name for name in MICRO_FEATURES if name not in supported]
    if not supported:
        reasons.append("no_micro_feature_with_verified_coverage_and_variation")
    if reasons:
        result["promotion_gate"]["reasons"] = reasons
        return result

    # Dependencies load only once data quality actually permits evaluation.
    import numpy as np
    from modeling.price_model import build_feature_frame, build_regression_pipeline
    safe_rows = _safe_records(rows)
    # Unsupported attributes remain unused in both evaluation and inference.
    for row in safe_rows:
        row["micro_features"] = {name: row[name] for name in supported}
        row["feature_provenance"] = {name: row["feature_provenance"][name] for name in supported}
        for name in result["unsupported_micro_features"]:
            row[name] = None
    frame = build_feature_frame(safe_rows)
    y = frame["price_vnd"].astype(float)
    first_models = None
    for seed in VALIDATION_SEEDS:
        try:
            train, test, split = leakage_safe_split(rows, seed=seed)
        except ValueError as exc:
            result["promotion_gate"]["reasons"] = ["split_unavailable", str(exc)]
            return result
        if len(train) < MIN_TRAIN_RECORDS or len(test) < MIN_TEST_RECORDS:
            result["promotion_gate"]["reasons"] = ["insufficient_independent_holdout_size"]
            result["validation"] = split
            return result
        fold = {"validation": split, "feature_coverage": {"train": _coverage([rows[index] for index in train]), "test": _coverage([rows[index] for index in test])}, "variants": {}}
        fitted = {}
        for name, use_micro in (("current_model", False), ("current_model_plus_verified_micro_location", True)):
            model = build_regression_pipeline(include_micro_location_features=use_micro)
            model.fit(frame.iloc[train], y.iloc[train])
            predicted = model.predict(frame.iloc[test])
            fold["variants"][name] = _metrics(y.iloc[test], predicted, frame.iloc[test]["area_m2"])
            fitted[name] = model
        if first_models is None:
            first_models = fitted
        result["folds"].append(fold)
    result["status"] = "evaluated"
    result["validation"] = result["folds"][0]["validation"]
    result["variants"] = {
        name: {metric: float(np.mean([fold["variants"][name][metric] for fold in result["folds"]])) if all(fold["variants"][name][metric] is not None for fold in result["folds"]) else None for metric in result["folds"][0]["variants"][name]}
        for name in ("current_model", "current_model_plus_verified_micro_location")
    }
    result["cohort"] = list(next(iter(cohorts)))
    result["promotion_gate"] = _gate_folds(result["folds"], supported)
    result["interpretation"] = "Model associations and ablation differences are not causal effects or government price limits. Asking prices are not confirmed transaction prices."
    if candidate_directory is not None:
        # Explicit candidate request only; retained first-fold train models avoid
        # incorporating their own holdout observations into the served artifact.
        result["candidate_path"] = str(_save_candidate(first_models, result, rows, candidate_directory))
    return _json_finite(result)


def _save_candidate(models, report, rows, directory):
    import joblib
    import sklearn
    root = Path(directory).expanduser().resolve()
    if root.suffix or root.name.lower() in {"models", "production", "prod"}:
        raise ValueError("Use an isolated candidate directory, never a production model path")
    version = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)
    folder = root / ("micro-candidate-" + version)
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / "candidate.joblib"
    joblib.dump(models, path)
    manifest = {
        "schema_version": SCHEMA_VERSION, "model_version": version,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "artifact": "candidate.joblib", "artifact_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "sklearn_version": sklearn.__version__, "cohort": report["cohort"],
        "required_micro_features": report["supported_micro_features"],
        "unsupported_features": report["unsupported_micro_features"],
        "baseline_features": [name for name in BASE_NUMERIC + BASE_CATEGORICAL if any(row.get(name) is not None for row in rows)],
        "provinces": sorted({row["province"] for row in rows}),
        "numeric_support": {name: [min(row[name] for row in rows if row.get(name) is not None), max(row[name] for row in rows if row.get(name) is not None)] for name in BASE_NUMERIC if any(row.get(name) is not None for row in rows)},
        "micro_support": {name: sorted({row[name] for row in rows if name in row.get("verified_micro_features", [])}, key=str) for name in report["supported_micro_features"]},
        "promotion_gate": report["promotion_gate"], "validation_metrics": report["variants"],
        "feature_coverage": report["feature_coverage"],
        "quality": report["quality"], "validation": [fold["validation"] for fold in report["folds"]],
        "observed_at_range": [min(row["observed_at"] for row in rows), max(row["observed_at"] for row in rows)],
        "training_scope": "First spatial fold training subset; no production alias or deployment modified.",
    }
    (folder / "manifest.json").write_text(json.dumps(_json_finite(manifest), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    (folder / "evaluation.json").write_text(json.dumps(_json_finite(report), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return folder


def _valid_manifest_evaluation(manifest):
    """A lone `passed: true` flag is not sufficient evidence to load a model."""
    try:
        if manifest["quality"]["eligible_unique_properties"] < MIN_RECORDS:
            return False
        folds = manifest["validation"]
        if len(folds) != len(VALIDATION_SEEDS):
            return False
        for split in folds:
            if (split["spatial_validation"] is not True or split["property_overlap"] != 0
                    or split["train_records"] < MIN_TRAIN_RECORDS or split["test_records"] < MIN_TEST_RECORDS
                    or split["total_groups"] < 10 or split["held_out_groups"] < 2
                    or split["buffer_m"] < 300):
                return False
        for name in manifest["required_micro_features"]:
            if manifest["feature_coverage"][name]["verified_fraction"] < MIN_VERIFIED_COVERAGE:
                return False
        baseline = manifest["validation_metrics"]["current_model"]
        micro = manifest["validation_metrics"]["current_model_plus_verified_micro_location"]
        if not all(isinstance(metrics[name], (int, float)) and math.isfinite(metrics[name]) and metrics[name] >= 0 for metrics in (baseline, micro) for name in ("mae_vnd", "rmse_vnd", "mae_vnd_m2", "rmse_vnd_m2")):
            return False
        if not (micro["mae_vnd"] < baseline["mae_vnd"] * 0.95 and micro["mae_vnd_m2"] < baseline["mae_vnd_m2"] * 0.95
                and micro["rmse_vnd"] <= baseline["rmse_vnd"] and micro["rmse_vnd_m2"] <= baseline["rmse_vnd_m2"]
                and micro["r2"] is not None and math.isfinite(micro["r2"]) and micro["r2"] >= 0):
            return False
        cohort = manifest["cohort"]
        if len(cohort) != 3 or cohort[0] not in {"apartment", "house", "land", "villa"} or cohort[1] not in {"sale", "rent"}:
            return False
        if (cohort[1] == "sale" and cohort[2] is not None) or (cohort[1] == "rent" and cohort[2] not in {"day", "week", "month", "year"}):
            return False
        return bool(manifest["provinces"]) and not manifest["promotion_gate"].get("reasons")
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def _read_manifest(model_path=None):
    configured = model_path or os.environ.get("HOMENEST_MICRO_MODEL_PATH")
    if not configured:
        return None, None, "model_not_configured"
    try:
        folder = Path(configured).expanduser().resolve()
        if not folder.is_dir():
            return None, None, "candidate_directory_not_found"
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            return None, None, "unsupported_manifest"
        if manifest.get("schema_version") != SCHEMA_VERSION or manifest.get("artifact") != "candidate.joblib":
            return None, None, "unsupported_manifest"
        if manifest.get("promotion_gate", {}).get("passed") is not True:
            return None, manifest, "promotion_gate_not_passed"
        if not manifest.get("required_micro_features") or not set(manifest["required_micro_features"]).issubset(MICRO_FEATURES):
            return None, manifest, "invalid_feature_manifest"
        if not _valid_manifest_evaluation(manifest):
            return None, manifest, "invalid_validation_manifest"
        stamp = datetime.fromisoformat(manifest["created_at"])
        age = datetime.now(timezone.utc) - stamp
        if age.days < 0 or age.days > MAX_MODEL_AGE_DAYS:
            return None, manifest, "model_validation_expired"
        artifact = folder / "candidate.joblib"
        if not artifact.is_file() or hashlib.sha256(artifact.read_bytes()).hexdigest() != manifest.get("artifact_sha256"):
            return None, manifest, "artifact_integrity_failed"
        return folder, manifest, None
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None, None, "model_manifest_unavailable"


def micro_model_status(model_path=None):
    """Inspect gate and integrity without deserializing models or ML imports."""
    folder, manifest, reason = _read_manifest(model_path)
    return {
        "available": folder is not None, "validated": folder is not None,
        "version": manifest.get("model_version") if manifest else None,
        "required_features": manifest.get("required_micro_features", []) if manifest else [],
        "reason": reason,
    }


def predict_validated_micro_location(subject, model_path=None):
    """Return no prediction when data, cohort, model gate or support is absent."""
    folder, manifest, reason = _read_manifest(model_path)
    if reason:
        return {"available": False, "reason": reason, "unsupported_features": list(MICRO_FEATURES)}
    row = normalize_subject(subject)
    required = manifest["required_micro_features"]
    missing = [name for name in required + ["area_m2", "property_type", "transaction", "province", "latitude", "longitude"] if row.get(name) is None]
    if missing:
        return {"available": False, "reason": "missing_required_features", "missing_features": missing, "unsupported_features": manifest.get("unsupported_features", [])}
    if list(cohort_key(row)) != manifest.get("cohort"):
        return {"available": False, "reason": "model_cohort_mismatch"}
    if row["province"] not in manifest.get("provinces", []):
        return {"available": False, "reason": "location_outside_validated_coverage"}
    area_range = manifest.get("numeric_support", {}).get("area_m2")
    if not area_range or not area_range[0] <= row["area_m2"] <= area_range[1]:
        return {"available": False, "reason": "area_outside_validated_range"}
    for name in ("latitude", "longitude"):
        bounds = manifest.get("numeric_support", {}).get(name)
        if not bounds or not bounds[0] <= row[name] <= bounds[1]:
            return {"available": False, "reason": "location_outside_validated_coverage"}
    from modeling.micro_location_features import MICRO_NUMERIC
    for name in required:
        values = manifest.get("micro_support", {}).get(name, [])
        if not values or (not min(values) <= row[name] <= max(values) if name in MICRO_NUMERIC else row[name] not in values):
            return {"available": False, "reason": "micro_feature_outside_validated_range", "unsupported_features": [name]}
    try:
        import joblib
        import sklearn
        from modeling.price_model import build_feature_frame
        if sklearn.__version__ != manifest.get("sklearn_version"):
            return {"available": False, "reason": "model_dependency_version_mismatch"}
        # Local server-controlled bundle only. Never accept an API path/upload.
        models = joblib.load(folder / "candidate.joblib")
        safe = _safe_records([{**subject, **row}])[0]
        frame = build_feature_frame([safe])
        # User-declared values are usable but retain DECLARED provenance. This
        # explicit assignment avoids pretending they were admin-verified merely
        # to satisfy the training-time verified-data feature boundary.
        for name in required:
            frame[name] = row[name]
        for name in manifest.get("unsupported_features", []):
            frame[name] = float("nan")
        baseline = float(models["current_model"].predict(frame)[0])
        prediction = float(models["current_model_plus_verified_micro_location"].predict(frame)[0])
        if not all(math.isfinite(number) and number > 0 for number in (baseline, prediction)):
            return {"available": False, "reason": "invalid_model_prediction"}
    except Exception:
        # Optional model failure must degrade to the existing baseline; it must
        # never return an invented value or crash the listing review service.
        return {"available": False, "reason": "model_inference_unavailable"}
    used = [name for name in manifest.get("baseline_features", []) + required if row.get(name) is not None]
    return {
        "available": True, "predicted_price_vnd": prediction, "price_per_m2_vnd": prediction / row["area_m2"],
        "model_version": manifest.get("model_version"), "method": "validated_micro_location_candidate",
        "features_used": used, "feature_provenance": {name: row["feature_provenance"].get(name, "declared") for name in used},
        "unsupported_features": manifest.get("unsupported_features", []), "validation_metrics": manifest.get("validation_metrics"),
        "comparison": {"baseline_price_vnd": baseline, "micro_location_difference_vnd": prediction - baseline, "difference_percent": 100 * (prediction / baseline - 1), "interpretation": "association_not_causation"},
    }

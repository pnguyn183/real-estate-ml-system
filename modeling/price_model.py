from __future__ import annotations

# Price model training pipeline and helpers (numeric, categorical, text, ensemble)
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable
import datetime
import os
import shutil
import tempfile
import logging

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.compose import TransformedTargetRegressor
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.impute import SimpleImputer
from sklearn.ensemble import VotingRegressor
from sklearn.linear_model import Ridge, SGDRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler
from processing.price_anomaly import get_anomaly_training_policy
from processing.feature_engineering import GEO_CATEGORICAL_FEATURES, GEO_NUMERIC_FEATURES, enrich_geographic_features
from processing.text_enrichment import TEXT_EMBEDDING_DIMENSIONS, enrich_text_record
from modeling.micro_location_features import (
    MICRO_CATEGORICAL, MICRO_NUMERIC, normalize_subject,
)


BASE_NUMERIC_FEATURES = [
    "area_m2",
    "bedroom_count",
    "bathroom_count",
    "floor_count",
    "front_width_m",
    "road_width_m",
]

BASE_CATEGORICAL_FEATURES = [
    "property_type",
    "direction",
    "legal",
    "listing_type",
    "province_slug",
    "district_slug",
    "ward_slug",
    "project_hint",
]

NUMERIC_FEATURES = BASE_NUMERIC_FEATURES + [
    *GEO_NUMERIC_FEATURES,
    "extracted_bedrooms",
    "extracted_bathrooms",
    "extracted_amenity_count",
    *[f"text_embedding_{index:03d}" for index in range(TEXT_EMBEDDING_DIMENSIONS)],
]

CATEGORICAL_FEATURES = BASE_CATEGORICAL_FEATURES + [
    *GEO_CATEGORICAL_FEATURES,
    "extracted_direction",
    "extracted_furnishing",
    "extracted_legal_status",
]

TEXT_FEATURE = "text_features"
TARGET = "price_vnd"
DEFAULT_MIN_TRAINING_RECORDS = 200
MIN_MICRO_FEATURE_RECORDS = 30


def publish_model(source: Path, destination: Path) -> None:
    """Readers see the complete old or new artifact, never a partial copy."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=f".{destination.name}.", suffix=".tmp", delete=False) as temporary:
            temporary_path = Path(temporary.name)
            with source.open("rb") as original:
                shutil.copyfileobj(original, temporary)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, destination)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def flatten_text_column(values):
    # Flatten transformer column output into a 1-D pandas Series
    if hasattr(values, "squeeze"):
        values = values.squeeze(axis=1)
    return pd.Series(values).fillna("")


def to_dense_matrix(values):
    # Convert sparse matrix outputs to dense ndarray when needed
    return values.toarray() if hasattr(values, "toarray") else values


def build_feature_frame(records: Iterable[Dict[str, Any]]) -> pd.DataFrame:
    # Build one schema-stable frame for training and inference. Geographic and text
    # enrichment is deterministic and has no target-derived input.
    rows = []
    for record in records:
        row = dict(record)
        normalized = normalize_subject(row)
        provenance = normalized["feature_provenance"]
        for feature in MICRO_NUMERIC + MICRO_CATEGORICAL:
            row[feature] = normalized[feature] if provenance[feature] == "verified" else None
        row[TEXT_FEATURE] = row.get(TEXT_FEATURE) or " | ".join(
            str(part)
            for part in [
                row.get("title") or "",
                row.get("property_type") or "",
                row.get("province_slug") or "",
                row.get("district_slug") or "",
                row.get("legal") or "",
                row.get("description") or "",
            ]
            if part
        )
        row.update(enrich_geographic_features(row))
        text_enrichment = enrich_text_record(row)
        row.update({key: value for key, value in text_enrichment.items() if key != "text_embedding"})
        for index, value in enumerate(text_enrichment["text_embedding"]):
            row[f"text_embedding_{index:03d}"] = value
        rows.append(row)
    frame = pd.DataFrame(rows)
    # Missing fields are explicit columns rather than an inference-time schema
    # accident. sklearn imputers then apply the same handling on both paths.
    for feature in NUMERIC_FEATURES + CATEGORICAL_FEATURES + list(MICRO_NUMERIC + MICRO_CATEGORICAL) + [TEXT_FEATURE]:
        if feature not in frame.columns:
            frame[feature] = None
    # sklearn imputers recognize np.nan by default, not Python None. In
    # particular, partially missing string micro-features otherwise fail when
    # SimpleImputer compares strings and None in its most-frequent statistic.
    for feature in NUMERIC_FEATURES + CATEGORICAL_FEATURES + list(MICRO_NUMERIC + MICRO_CATEGORICAL):
        frame[feature] = frame[feature].where(frame[feature].notna(), np.nan)
    return frame


def _integrity_training_records(records):
    from processing.listing_integrity_guard import filter_integrity_training_records

    return filter_integrity_training_records(records, source='mongo')


def build_regression_pipeline(
    *, include_geographic_features: bool = True, include_text_enrichment: bool = True,
    include_micro_location_features: bool = False,
) -> Pipeline:
    # Construct sklearn Pipeline: numeric, categorical, text preprocessing + ensemble regressor
    numeric_features = list(BASE_NUMERIC_FEATURES)
    categorical_features = list(BASE_CATEGORICAL_FEATURES)
    if include_geographic_features:
        numeric_features.extend(GEO_NUMERIC_FEATURES)
        categorical_features.extend(GEO_CATEGORICAL_FEATURES)
    if include_text_enrichment:
        numeric_features.extend(
            ["extracted_bedrooms", "extracted_bathrooms", "extracted_amenity_count"]
            + [f"text_embedding_{index:03d}" for index in range(TEXT_EMBEDDING_DIMENSIONS)]
        )
        categorical_features.extend(["extracted_direction", "extracted_furnishing", "extracted_legal_status"])
    if include_micro_location_features:
        numeric_features.extend(MICRO_NUMERIC)
        categorical_features.extend(MICRO_CATEGORICAL)
    numeric_pipeline = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
            ("scaler", StandardScaler()),
        ]
    )

    categorical_pipeline = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="most_frequent", keep_empty_features=True)),
            ("onehot", OneHotEncoder(handle_unknown="ignore")),
        ]
    )

    text_pipeline = Pipeline(
        [
            ("flatten", FunctionTransformer(flatten_text_column, validate=False)),
            ("tfidf", TfidfVectorizer(max_features=1800, ngram_range=(1, 2), min_df=1)),
        ]
    )

    preprocessor = ColumnTransformer(
        [
            ("num", numeric_pipeline, numeric_features),
            ("cat", categorical_pipeline, categorical_features),
            ("txt", text_pipeline, [TEXT_FEATURE]),
        ]
    )

    base_regressor = VotingRegressor(
        estimators=[
            ("ridge", Ridge(alpha=3.0)),
            (
                "hgb",
                HistGradientBoostingRegressor(
                    learning_rate=0.06,
                    max_leaf_nodes=31,
                    l2_regularization=0.05,
                    random_state=42,
                ),
            ),
            (
                "sgd",
                SGDRegressor(
                    loss="squared_error",
                    penalty="elasticnet",
                    alpha=0.0001,
                    max_iter=2000,
                    tol=1e-3,
                    random_state=42,
                ),
            ),
        ]
    )

    regressor = TransformedTargetRegressor(
        regressor=base_regressor,
        func=np.log1p,
        inverse_func=np.expm1,
    )

    return Pipeline(
        [
            ("preprocessor", preprocessor),
            ("to_dense", FunctionTransformer(to_dense_matrix, accept_sparse=True)),
            ("regressor", regressor),
        ]
    )


@dataclass
class TrainResult:
    model_path: str
    sample_count: int
    metrics: Dict[str, float]


class RealEstatePriceModel:
    def __init__(self, model=None, metadata: Dict[str, Any] | None = None) -> None:
        self.model = model or build_regression_pipeline()
        self.metadata = metadata or {}

    def train(self, records: Iterable[Dict[str, Any]], model_path: str, metrics_path: str | None = None) -> TrainResult:
        # Train only from the derived integrity-reviewed candidate layer.
        eligible_records, integrity_report = _integrity_training_records(records)
        if not integrity_report['scan_complete']:
            raise ValueError('Listing-integrity scan was incomplete; model artifacts were not changed.')
        frame = build_feature_frame(eligible_records)
        if frame.empty or TARGET not in frame.columns:
            raise ValueError("Training data must include records with price_vnd.")
        if "is_model_candidate" in frame.columns:
            frame = frame[frame["is_model_candidate"].fillna(True)]
        if get_anomaly_training_policy() == "EXCLUDE" and "is_price_anomaly" in frame.columns:
            frame = frame[~frame["is_price_anomaly"].fillna(False)]
        frame = frame[frame[TARGET].notna() & (frame[TARGET] > 0)]

        min_records = int(os.environ.get("MIN_RECORDS_FOR_TRAINING", DEFAULT_MIN_TRAINING_RECORDS))
        if len(frame) < min_records:
            raise ValueError(
                f"Need at least {min_records} integrity-eligible listings with valid target price to train the model; "
                f"{len(frame)} remain from {integrity_report['input_records']} input records."
            )

        for feature in NUMERIC_FEATURES + CATEGORICAL_FEATURES + [TEXT_FEATURE]:
            if feature not in frame.columns:
                frame[feature] = None

        selected_records = [eligible_records[index] for index in frame.index]
        frame = frame.reset_index(drop=True)
        X = frame[NUMERIC_FEATURES + CATEGORICAL_FEATURES + [TEXT_FEATURE]]
        y = frame[TARGET].astype(float)
        from processing.listing_integrity_guard import integrity_holdout_indices
        train_indices, test_indices, split_report = integrity_holdout_indices(selected_records)
        X_train, X_test = X.iloc[np.asarray(train_indices, dtype=int)], X.iloc[np.asarray(test_indices, dtype=int)]
        y_train, y_test = y.iloc[np.asarray(train_indices, dtype=int)], y.iloc[np.asarray(test_indices, dtype=int)]
        self.model.fit(X_train, y_train)
        predictions = self.model.predict(X_test)
        residuals = np.abs(y_test.to_numpy() - predictions)
        percentage_errors = residuals / np.maximum(y_test.to_numpy(), 1.0)

        metrics = {
            "sample_count": float(len(frame)),
            "mae_vnd": float(mean_absolute_error(y_test, predictions)),
            "rmse_vnd": float(np.sqrt(mean_squared_error(y_test, predictions))),
            "r2": float(r2_score(y_test, predictions)) if len(y_test) > 1 else 0.0,
            "train_size": float(len(X_train)),
            "test_size": float(len(X_test)),
            "median_absolute_percentage_error": float(np.median(percentage_errors)),
        }

        requested_path = Path(model_path) if model_path else Path("artifacts/models/price_model.joblib")

        # Versioned saving
        timestamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%d_%H%M%S")
        models_dir = requested_path.parent
        models_dir.mkdir(parents=True, exist_ok=True)
        versioned_name = f"price_model_v{timestamp}.joblib"
        versioned_path = models_dir / versioned_name

        # Save metadata
        metadata = {
            "version": timestamp,
            "model_path": str(versioned_path),
            "sample_count": int(len(frame)),
            "metrics": metrics,
            "updated_at": datetime.datetime.now(datetime.UTC).isoformat(),
            "residual_quantiles_vnd": {
                "p50": float(np.quantile(residuals, 0.50)) if len(residuals) else 0.0,
                "p80": float(np.quantile(residuals, 0.80)) if len(residuals) else 0.0,
                "p90": float(np.quantile(residuals, 0.90)) if len(residuals) else 0.0,
            },
            "target_quantiles_vnd": {
                "p10": float(np.quantile(y, 0.10)),
                "p50": float(np.quantile(y, 0.50)),
                "p90": float(np.quantile(y, 0.90)),
            },
            "feature_schema": {
                "numeric": NUMERIC_FEATURES,
                "categorical": CATEGORICAL_FEATURES,
                "text": TEXT_FEATURE,
                "text_embedding_dimensions": TEXT_EMBEDDING_DIMENSIONS,
                "geographic_features": list(GEO_NUMERIC_FEATURES + GEO_CATEGORICAL_FEATURES),
            },
            "listing_integrity_gate": integrity_report,
            "validation_split": split_report,
        }
        self.metadata = metadata
        model_bundle = {"model": self.model, "metadata": metadata}
        joblib.dump(model_bundle, versioned_path)
        publish_model(versioned_path, requested_path)
        if metrics_path:
            metrics_path_obj = Path(metrics_path)
            metrics_path_obj.parent.mkdir(parents=True, exist_ok=True)
            metrics_path_obj.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        # Write metadata next to models
        metadata_path = models_dir / f"metadata_v{timestamp}.json"
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

        # Update current model pointer (copy to stable path)
        current_path = models_dir.parent / "price_model_current.joblib"
        try:
            publish_model(versioned_path, current_path)
        except OSError:
            logging.getLogger(__name__).warning("Could not update optional current-model alias %s", current_path, exc_info=True)

        return TrainResult(model_path=str(requested_path), sample_count=len(frame), metrics=metrics)

    @classmethod
    def load(cls, model_path: str) -> "RealEstatePriceModel":
        payload = joblib.load(model_path)
        if isinstance(payload, dict) and "model" in payload:
            return cls(model=payload["model"], metadata=payload.get("metadata") or {})
        return cls(model=payload, metadata={})

    def predict(self, record: Dict[str, Any]) -> Dict[str, Any]:
        frame = build_feature_frame([record])
        for feature in NUMERIC_FEATURES + CATEGORICAL_FEATURES + [TEXT_FEATURE]:
            if feature not in frame.columns:
                frame[feature] = None
        X = frame[NUMERIC_FEATURES + CATEGORICAL_FEATURES + [TEXT_FEATURE]]
        price_vnd = float(self.model.predict(X)[0])
        interval_vnd = self._prediction_interval(price_vnd)
        confidence_score = self._confidence_score(record, price_vnd, interval_vnd)
        area_m2 = record.get("area_m2")
        price_per_m2_vnd = price_vnd / area_m2 if isinstance(area_m2, (int, float)) and area_m2 > 0 else None
        return {
            "predicted_price_vnd": price_vnd,
            "predicted_price_billion_vnd": round(price_vnd / 1_000_000_000, 4),
            "price_per_m2_vnd": price_per_m2_vnd,
            "confidence_low_vnd": max(price_vnd - interval_vnd, 0.0),
            "confidence_high_vnd": price_vnd + interval_vnd,
            "confidence_score": confidence_score,
            "feature_quality_score": self._feature_quality_score(record),
            "explanations": self._explain_prediction(record, interval_vnd),
        }

    def _prediction_interval(self, price_vnd: float) -> float:
        residuals = self.metadata.get("residual_quantiles_vnd") or {}
        learned_interval = float(residuals.get("p80") or 0.0)
        fallback_interval = price_vnd * 0.12
        return max(learned_interval, fallback_interval, 50_000_000.0)

    def _feature_quality_score(self, record: Dict[str, Any]) -> float:
        important_features = [
            "area_m2",
            "bedroom_count",
            "bathroom_count",
            "property_type",
            "province_slug",
            "district_slug",
            "description",
        ]
        present = sum(record.get(feature) not in (None, "") for feature in important_features)
        return round(present / len(important_features), 3)

    def _confidence_score(self, record: Dict[str, Any], price_vnd: float, interval_vnd: float) -> float:
        quality = self._feature_quality_score(record)
        interval_penalty = min(interval_vnd / max(price_vnd, 1.0), 0.35)
        score = 0.45 + quality * 0.45 - interval_penalty * 0.55
        return round(float(np.clip(score, 0.30, 0.93)), 3)

    def _explain_prediction(self, record: Dict[str, Any], interval_vnd: float) -> list[str]:
        explanations = []
        if record.get("area_m2"):
            explanations.append("Area is the strongest numeric signal for the valuation.")
        if record.get("district_slug"):
            explanations.append("District and province help the model capture local market level.")
        if record.get("description") or record.get("text_features"):
            explanations.append("Listing text contributes semantic signals such as legal status, furniture, and frontage.")
        explanations.append(f"Confidence range uses the model validation residual, currently about {interval_vnd / 1_000_000_000:.2f}B VND.")
        return explanations


def evaluate_feature_variants(records: Iterable[Dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Evaluate the same held-out split across baseline and optional new features.

    The function is intentionally explicit rather than automatically publishing a
    winner. It exists to produce real ablation results only when a caller supplies
    sufficient real training records.
    """
    eligible_records, integrity_report = _integrity_training_records(records)
    if not integrity_report['scan_complete']:
        raise ValueError("Listing-integrity scan was incomplete; feature evaluation was not run.")
    frame = build_feature_frame(eligible_records)
    if TARGET not in frame.columns:
        raise ValueError("Feature evaluation data must include price_vnd.")
    if "is_model_candidate" in frame.columns:
        frame = frame[frame["is_model_candidate"].fillna(True)]
    frame = frame[frame[TARGET].notna() & (frame[TARGET] > 0)]
    min_records = int(os.environ.get("MIN_RECORDS_FOR_TRAINING", DEFAULT_MIN_TRAINING_RECORDS))
    if len(frame) < min_records:
        raise ValueError(f"Need at least {min_records} valid candidate listings for feature evaluation.")
    for feature in NUMERIC_FEATURES + CATEGORICAL_FEATURES + [TEXT_FEATURE]:
        if feature not in frame.columns:
            frame[feature] = None
    selected_records = [eligible_records[index] for index in frame.index]
    from processing.listing_integrity_guard import integrity_holdout_indices
    train_indices, test_indices, _ = integrity_holdout_indices(selected_records)
    y = frame[TARGET].astype(float)
    variants = {
        "current_model_baseline": (False, False),
        "baseline_plus_geographic": (True, False),
        "baseline_plus_text_enrichment": (False, True),
        "geographic_plus_text_enrichment": (True, True),
    }
    results: dict[str, dict[str, float]] = {}
    for name, (with_geo, with_text) in variants.items():
        model = build_regression_pipeline(
            include_geographic_features=with_geo,
            include_text_enrichment=with_text,
        )
        model.fit(frame.iloc[np.asarray(train_indices, dtype=int)], y.iloc[np.asarray(train_indices, dtype=int)])
        predictions = model.predict(frame.iloc[np.asarray(test_indices, dtype=int)])
        actual = y.iloc[np.asarray(test_indices, dtype=int)]
        results[name] = {
            "mae_vnd": float(mean_absolute_error(actual, predictions)),
            "rmse_vnd": float(np.sqrt(mean_squared_error(actual, predictions))),
            "r2": float(r2_score(actual, predictions)),
            "median_absolute_error_vnd": float(np.median(np.abs(actual.to_numpy() - predictions))),
            "train_size": float(len(train_indices)),
            "test_size": float(len(test_indices)),
        }
    return results


def evaluate_micro_location_variants(records: Iterable[Dict[str, Any]]) -> dict[str, Any]:
    """Ablate verified micro-features without publishing or changing production."""
    from modeling.micro_location_model import evaluate_micro_location_records
    eligible_records, integrity_report = _integrity_training_records(records)
    result = evaluate_micro_location_records(eligible_records)
    if not isinstance(result, dict):
        raise TypeError('Micro-location evaluation returned an invalid report.')
    result['listing_integrity_gate'] = integrity_report
    return result

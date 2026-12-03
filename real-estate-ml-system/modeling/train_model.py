from __future__ import annotations

"""
Module: modeling/train_model.py
Purpose: CLI trainer that loads normalized feature records from MongoDB (or JSON),
trains the `RealEstatePriceModel`, saves model artifacts and metrics, and exposes Prometheus metrics for training runs.
Notes: uses `MIN_RECORDS_FOR_TRAINING` env var, writes metrics to `artifacts` by default.
"""

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

from pymongo import MongoClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from modeling.price_model import (RealEstatePriceModel, evaluate_feature_variants,
                                      evaluate_micro_location_variants)
except ImportError:
    from price_model import (RealEstatePriceModel, evaluate_feature_variants,
                             evaluate_micro_location_variants)
from utils.metrics import start_prometheus_server, update_metrics_from_result, model_train_duration
from processing.price_anomaly import add_anomaly_training_filter
from processing.listing_integrity_guard import bounded_training_records
from agents.safety import real_data_query
from agents.runtime_policy import RuntimePolicy, TrainingDeferred, mark_training_fitting, training_lease


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def load_records_from_mongo(mongo_uri: str, mongo_db: str, collection_name: str):
    client = MongoClient(mongo_uri)
    try:
        collection = client[mongo_db][collection_name]
        query = real_data_query(add_anomaly_training_filter({"price_vnd": {"$gt": 0}}))
        return bounded_training_records(collection.find(query, {"_id": 0}))
    finally:
        client.close()


def load_records_from_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Train the property price model from MongoDB feature records.")
    parser.add_argument("--mongo-uri", default=os.environ.get("MONGO_URI", "mongodb://localhost:27017/"))
    parser.add_argument("--mongo-db", default=os.environ.get("MONGO_DB", "real_estate_db"))
    parser.add_argument("--collection", default=os.environ.get("MONGO_FEATURE_COLLECTION", "training_features"))
    parser.add_argument("--input-json", type=Path, default=None)
    parser.add_argument("--model-path", default=os.environ.get("MODEL_PATH", "artifacts/models/price_model.joblib"))
    parser.add_argument("--metrics-path", default=os.environ.get("METRICS_PATH", "artifacts/price_model_metrics.json"))
    parser.add_argument(
        "--evaluate-variants",
        action="store_true",
        help="Run held-out baseline/geographic/text ablations and write real metrics before training.",
    )
    parser.add_argument("--variant-metrics-path", default="artifacts/feature_variant_metrics.json")
    parser.add_argument(
        "--evaluate-micro-location",
        action="store_true",
        help="Evaluate verified micro-features on a property/spatial holdout without training or publishing a model.",
    )
    parser.add_argument("--micro-location-metrics-path",
                        default="artifacts/micro_location_feature_metrics.json")
    args = parser.parse_args()

    policy = RuntimePolicy.from_env()
    try:
        with training_lease(policy) as allowed:
            if not allowed:
                logger.info("Training deferred by control lease or another active trainer")
                return 99
            _train(args, policy)
    except TrainingDeferred:
        logger.info("Training deferred: control lease was revoked before fit")
        return 99
    return 0


def _train(args, policy):


    if args.input_json:
        records = load_records_from_json(args.input_json)
        logger.info("Loaded %s records from %s", len(records), args.input_json)
    else:
        records = load_records_from_mongo(args.mongo_uri, args.mongo_db, args.collection)
        logger.info("Loaded %s records from MongoDB %s.%s", len(records), args.mongo_db, args.collection)

    if args.evaluate_micro_location:
        result = evaluate_micro_location_variants(records)
        metrics_path = Path(args.micro_location_metrics_path)
        metrics_path.parent.mkdir(parents=True, exist_ok=True)
        metrics_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("Micro-location evaluation written to %s: %s", metrics_path, result)
        if result.get("status") == "insufficient_data":
            raise SystemExit(2)
        return

    if args.evaluate_variants:
        mark_training_fitting(policy, sample_count=len(records))
        variant_metrics = evaluate_feature_variants(records)
        variant_path = Path(args.variant_metrics_path)
        variant_path.parent.mkdir(parents=True, exist_ok=True)
        variant_path.write_text(json.dumps(variant_metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("Feature-variant metrics written to %s: %s", variant_path, variant_metrics)

    # Evaluation-only micro-location runs never open a service port or publish
    # a model. The existing trainer's metrics server starts only for training.
    prometheus_port = int(os.environ.get("PROMETHEUS_METRICS_PORT", 8001))
    start_prometheus_server(prometheus_port)

    start_time = time.time()
    mark_training_fitting(policy, sample_count=len(records))
    trainer = RealEstatePriceModel()
    result = trainer.train(records, model_path=args.model_path, metrics_path=args.metrics_path)
    train_duration = time.time() - start_time
    
    # Update Prometheus metrics
    model_train_duration.observe(train_duration)
    update_metrics_from_result(result)
    
    logger.info("Training complete with %s samples in %.2fs", result.sample_count, train_duration)
    logger.info("Model saved to %s", result.model_path)
    logger.info("Metrics: %s", result.metrics)


if __name__ == "__main__":
    raise SystemExit(main())

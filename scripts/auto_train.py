#!/usr/bin/env python
import os
import time
import logging
import math
import sys
from datetime import datetime
from pathlib import Path

from pymongo import MongoClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modeling.price_model import RealEstatePriceModel, TrainResult
from processing.price_anomaly import add_anomaly_training_filter
from agents.safety import real_data_query
from agents.runtime_policy import RuntimePolicy, TrainingDeferred, mark_training_fitting, training_lease
from agents.container_drain import wait_for_container_drain
from utils.metrics import (
    model_train_duration,
    start_prometheus_server,
    trainer_last_run_timestamp,
    trainer_last_success_timestamp,
    trainer_runs,
    trainer_runs_failed,
    update_metrics_from_result,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

TRAIN_INTERVAL = int(os.environ.get("TRAIN_INTERVAL", 1800))
TRAIN_RETRY_INTERVAL = int(os.environ.get("TRAIN_RETRY_INTERVAL", 60))
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017/")
MONGO_DB = os.environ.get("MONGO_DB", "real_estate_db")
MONGO_FEATURE_COLLECTION = os.environ.get("MONGO_FEATURE_COLLECTION", "training_features")
MIN_RECORDS = int(os.environ.get("MIN_RECORDS_FOR_TRAINING", 500))
MODEL_PATH = os.environ.get("MODEL_PATH", "artifacts/models/price_model.joblib")
METRICS_PATH = os.environ.get("METRICS_PATH", "artifacts/price_model_metrics.json")


def restore_published_model_metrics():
    """Expose the current artifact's metrics and original training time after restart."""
    try:
        metadata = RealEstatePriceModel.load(MODEL_PATH).metadata
        metrics = metadata["metrics"]
        completed_at = datetime.fromisoformat(metadata["updated_at"])
        timestamp = completed_at.timestamp()
        sample_count = metrics["sample_count"]
        if (completed_at.tzinfo is None or not 0 < timestamp <= time.time()
                or not all(math.isfinite(metrics[key]) for key in ("sample_count", "mae_vnd", "rmse_vnd", "r2"))
                or sample_count <= 0):
            raise ValueError("Invalid published model metrics")
    except FileNotFoundError:
        return
    except Exception as exc:
        logger.warning("Could not restore metrics from the published model: %s", type(exc).__name__)
        return

    update_metrics_from_result(TrainResult(model_path=MODEL_PATH, sample_count=int(sample_count), metrics=metrics))
    trainer_last_success_timestamp.set(timestamp)
    logger.info("Restored published model metrics: samples=%s trained_at=%s", int(sample_count), completed_at.isoformat())


def training_query():
    return real_data_query(add_anomaly_training_filter({
        "price_vnd": {"$gt": 0}, "is_model_candidate": True, "has_target_price": True,
    }))


def check_training_data():
    try:
        client = MongoClient(MONGO_URI)
        db = client[MONGO_DB]
        count = db[MONGO_FEATURE_COLLECTION].count_documents(training_query())
        logger.info(f"Found {count} training candidates")
        return count >= MIN_RECORDS
    except Exception as exc:
        logger.error(f"Error checking training data: {exc}")
        return False
    finally:
        try:
            client.close()
        except:
            pass

def run_trainer():
    policy = RuntimePolicy.from_env()
    try:
        with training_lease(policy) as allowed:
            if not allowed:
                logger.info("Training deferred by control lease or another active trainer")
                return None
            trainer_runs.inc()
            trainer_last_run_timestamp.set(time.time())
            start_time = time.time()
            logger.info("Starting trainer...")
            client = MongoClient(MONGO_URI)
            try:
                records = list(
                    client[MONGO_DB][MONGO_FEATURE_COLLECTION].find(
                        training_query(),
                        {"_id": 0},
                    )
                )
            finally:
                client.close()
            mark_training_fitting(policy, sample_count=len(records))
            model = RealEstatePriceModel()
            result = model.train(records, model_path=MODEL_PATH, metrics_path=METRICS_PATH)
            train_duration = time.time() - start_time
            model_train_duration.observe(train_duration)
            update_metrics_from_result(result)
            trainer_last_success_timestamp.set(time.time())
            logger.info("Training completed successfully: samples=%s duration=%.2fs", result.sample_count, train_duration)
            return True
    except TrainingDeferred:
        logger.info("Training deferred: control lease was revoked before fit")
        return None
    except Exception as exc:
        trainer_runs_failed.inc()
        logger.error(f"Training error: {exc}")
        return False

def main():
    prometheus_port = int(os.environ.get("PROMETHEUS_METRICS_PORT", 8001))
    restore_published_model_metrics()
    start_prometheus_server(prometheus_port)
    logger.info(
        "Auto-trainer started, interval=%ss, retry_interval=%ss, min_records=%s",
        TRAIN_INTERVAL,
        TRAIN_RETRY_INTERVAL,
        MIN_RECORDS,
    )
    while True:
        try:
            policy = RuntimePolicy.from_env()
            # Only the synchronous main thread acknowledges an idle trainer.
            # A running fit must finish before Docker can receive this receipt.
            wait_for_container_drain(policy)
            if not policy.read().training_allowed:
                logger.info("Training deferred until the control agent permits a new fit")
                next_sleep = TRAIN_RETRY_INTERVAL
            elif check_training_data():
                wait_for_container_drain(policy)
                training_ok = run_trainer()
                next_sleep = TRAIN_INTERVAL if training_ok else TRAIN_RETRY_INTERVAL
            else:
                logger.info(f"Not enough training data (need {MIN_RECORDS}), skipping training")
                next_sleep = TRAIN_RETRY_INTERVAL
            logger.info(f"Next training check in {next_sleep}s (at {datetime.fromtimestamp(time.time() + next_sleep)})")
            wait_for_container_drain(policy, sleep_seconds=next_sleep)
        except KeyboardInterrupt:
            logger.info("Auto-trainer stopped")
            break
        except Exception as exc:
            logger.error(f"Unexpected error: {exc}")
            time.sleep(60)

if __name__ == "__main__":
    main()

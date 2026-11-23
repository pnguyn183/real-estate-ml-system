from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
from pymongo import MongoClient
from processing.price_anomaly import add_anomaly_training_filter
from processing.listing_integrity_guard import filter_integrity_training_records
from agents.safety import real_data_query

# Export training candidate documents from MongoDB into dataset files


def main() -> None:
    # CLI entrypoint: query MongoDB and write a training dataset file
    parser = argparse.ArgumentParser(description="Export model candidate records from MongoDB to a training dataset file.")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/")
    parser.add_argument("--mongo-db", default="real_estate_db")
    parser.add_argument("--collection", default="training_features")
    parser.add_argument("--output", type=Path, default=Path("artifacts") / "training_dataset.parquet")
    parser.add_argument("--format", choices=["parquet", "csv", "jsonl"], default="parquet")
    parser.add_argument("--integrity-report", type=Path,
                        default=Path("artifacts") / "training_dataset_integrity_report.json")
    parser.add_argument("--only-candidates", action="store_true", default=True)
    args = parser.parse_args()

    client = MongoClient(args.mongo_uri)
    try:
        query = {"is_model_candidate": True} if args.only_candidates else {}
        query = real_data_query(add_anomaly_training_filter(query))
        records, report = filter_integrity_training_records(
            client[args.mongo_db][args.collection].find(query, {"_id": 0}), source='mongo')
    finally:
        client.close()

    args.integrity_report.parent.mkdir(parents=True, exist_ok=True)
    args.integrity_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if not report["scan_complete"] or not records:
        raise SystemExit("Integrity screening did not produce a complete, eligible training export.")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(records)

    if args.format == "parquet":
        frame.to_parquet(args.output, index=False)
    elif args.format == "csv":
        frame.to_csv(args.output, index=False, encoding="utf-8-sig")
    else:
        with args.output.open("w", encoding="utf-8") as file:
            for record in records:
                file.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"Exported {len(records)} records to {args.output}")


if __name__ == "__main__":
    main()

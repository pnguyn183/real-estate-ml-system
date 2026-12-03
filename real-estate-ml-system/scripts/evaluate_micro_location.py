"""Read-only data audit by default; explicit evaluation/candidate actions only."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
    sys.path.insert(1, str(PROJECT_ROOT.parent / "gd_Streamlit"))  # shared HomeNest rules (address, integrity)

from modeling.micro_location_features import prepare_training_records
from modeling.micro_location_model import evaluate_micro_location_records
from processing.listing_integrity_guard import filter_integrity_training_records


def read_records(path):
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            records = list(csv.DictReader(stream))
        for row in records:
            for key in ("micro_features", "feature_provenance"):
                if row.get(key):
                    row[key] = json.loads(row[key])
            for key in ("source_verified", "is_synthetic", "is_demo", "test_fixture", "training_excluded", "is_model_candidate"):
                if key in row:
                    row[key] = {"true": True, "false": False}.get(row[key].strip().lower(), row[key])
            if row.get("schema_version"):
                row["schema_version"] = int(row["schema_version"])
        return records
    with path.open(encoding="utf-8-sig") as stream:
        if path.suffix.lower() in {".jsonl", ".ndjson"}:
            return [json.loads(line) for line in stream if line.strip()]
        records = json.load(stream)
    if not isinstance(records, list):
        raise ValueError("Expected a JSON array of property records")
    return records


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Reviewed local JSON/JSONL/CSV; never scraped by this command")
    parser.add_argument("--report", type=Path, help="Optional aggregate report path; existing files are not overwritten")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--evaluate", action="store_true", help="Explicitly fit baseline/micro candidates on repeated holdouts; never publish")
    actions.add_argument("--train-candidate", type=Path, metavar="ISOLATED_DIRECTORY", help="Explicitly evaluate and save a new versioned candidate bundle")
    args = parser.parse_args(argv)
    records = read_records(args.input)
    if args.evaluate or args.train_candidate is not None:
        eligible_records, integrity_report = filter_integrity_training_records(records, source='mongo')
        report = evaluate_micro_location_records(eligible_records, candidate_directory=args.train_candidate)
        report['listing_integrity_gate'] = integrity_report
    else:
        _, quality = prepare_training_records(records)
        report = {"status": "audit_only", "quality": quality, "variants": None, "promotion": "not_performed"}
    encoded = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("x", encoding="utf-8") as stream:
            stream.write(encoded + "\n")
    print(encoded)
    return 2 if report["status"] == "insufficient_data" else 0


if __name__ == "__main__":
    raise SystemExit(main())

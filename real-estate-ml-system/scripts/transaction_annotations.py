"""Prepare independent transaction-label reviews and evaluate frozen benchmarks."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
    sys.path.insert(1, str(PROJECT_ROOT.parent / "gd_Streamlit"))  # shared HomeNest rules (address, integrity)

from processing.transaction_annotation import (
    AnnotationWorkflowError,
    evaluate_frozen_benchmark,
    freeze_benchmark,
    prepare_reviewer_packets,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare", help="Export separate, blinded reviewer CSVs.")
    prepare.add_argument("--approval", type=Path, required=True, help="External rights/privacy approval JSON.")
    prepare.add_argument("--sample", type=Path, required=True, help="External sanitized JSONL sample.")
    prepare.add_argument("--output-directory", type=Path, required=True)
    prepare.add_argument("--benchmark-version", required=True)
    prepare.add_argument("--reviewer", action="append", required=True, dest="reviewer_ids")

    freeze = subparsers.add_parser("freeze", help="Freeze unanimous or adjudicated labels.")
    freeze.add_argument("--approval", type=Path, required=True)
    freeze.add_argument("--sample", type=Path, required=True)
    freeze.add_argument("--packet", type=Path, action="append", required=True, dest="reviewer_packets")
    freeze.add_argument("--adjudications", type=Path)
    freeze.add_argument("--output", type=Path, required=True)
    freeze.add_argument("--benchmark-version", required=True)

    evaluate = subparsers.add_parser("evaluate", help="Verify and score a frozen benchmark.")
    evaluate.add_argument("--benchmark", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            result = prepare_reviewer_packets(
                approval_manifest=args.approval,
                sample_path=args.sample,
                output_directory=args.output_directory,
                benchmark_version=args.benchmark_version,
                reviewer_ids=args.reviewer_ids,
                workspace_root=PROJECT_ROOT,
            )
        elif args.command == "freeze":
            result = freeze_benchmark(
                approval_manifest=args.approval,
                sample_path=args.sample,
                reviewer_packets=args.reviewer_packets,
                adjudication_path=args.adjudications,
                output_path=args.output,
                benchmark_version=args.benchmark_version,
                workspace_root=PROJECT_ROOT,
            )
        else:
            result = evaluate_frozen_benchmark(
                args.benchmark,
                workspace_root=PROJECT_ROOT,
            )
    except AnnotationWorkflowError as error:
        parser.exit(2, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

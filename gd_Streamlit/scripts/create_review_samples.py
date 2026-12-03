"""Create or verify the isolated, realistic HomeNest moderation acceptance data."""

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from homenest.review.review_sample_data import (evaluate_sample_dataset, load_sample_dataset,
                                sample_data_dir, write_review_sample_dataset)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Separate sample directory (default: runtime/review-test).')
    parser.add_argument('--at', help='Timezone-aware ISO date/time for a reproducible package.')
    parser.add_argument('--check', action='store_true', help='Verify an existing package without rewriting it.')
    args = parser.parse_args(argv)
    if args.check and args.at:
        parser.error('--at applies to generation; --check uses the time captured in the package.')
    directory = args.output.resolve() if args.output else sample_data_dir()
    previous = os.environ.get('HOMENEST_REVIEW_SAMPLE_DIR')
    try:
        if args.check:
            os.environ['HOMENEST_REVIEW_SAMPLE_DIR'] = str(directory)
            dataset = load_sample_dataset()
            evaluation = evaluate_sample_dataset(dataset)
            result = {'directory': str(directory), 'metadata': dataset['metadata'],
                      'matched_count': evaluation['matched_count'], 'scenario_count': evaluation['scenario_count']}
        else:
            result = write_review_sample_dataset(directory, now=args.at)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))
    finally:
        if previous is None:
            os.environ.pop('HOMENEST_REVIEW_SAMPLE_DIR', None)
        else:
            os.environ['HOMENEST_REVIEW_SAMPLE_DIR'] = previous
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['matched_count'] == result['scenario_count'] else 1


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())

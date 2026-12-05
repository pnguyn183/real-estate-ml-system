"""Read-only inventory; connection failures mean unknown, never empty databases."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def inventory():
    from homenest.valuation.ml.export_runtime import export_root, verify_export, MODEL_SHA256
    from run_local import env_entries
    config = ROOT / '.env'
    if config.is_file():
        for name, (_, value) in env_entries(config.read_text(encoding='utf-8-sig')).items():
            os.environ.setdefault(name, value)
    result = {'checked_at_utc': datetime.now(timezone.utc).isoformat(), 'read_only': True,
              'databases_modified': False}
    try:
        metadata = verify_export()
        result['model'] = {'status': 'checksum_verified', 'version': metadata['version'],
            'artifact': str(export_root() / 'model/price_model.joblib'), 'sha256': MODEL_SHA256,
            'sample_count_claimed_by_metadata': metadata['sample_count'], 'dataset_in_export': False,
            'metrics': metadata['metrics']}
        result['inference_source_comparison'] = {}
        for name in ('modeling/price_model.py', 'processing/feature_engineering.py',
                     'processing/text_enrichment.py', 'processing/price_anomaly.py', 'agents/safety.py'):
            local, exported = (ROOT / name).read_bytes(), (export_root() / 'src' / name).read_bytes()
            result['inference_source_comparison'][name] = {
                'byte_identical': local == exported,
                'identical_ignoring_line_endings': local.replace(b'\r\n', b'\n') == exported.replace(b'\r\n', b'\n')}
    except (OSError, ValueError, RuntimeError) as error:
        result['model'] = {'status': 'unverified', 'reason': str(error)}
    path = Path(os.environ.get('HOMENEST_DATA_DIR', ROOT)) / 'properties.json'
    if path.is_file():
        content = path.read_bytes()
        records = json.loads(content)
        result['business_listings'] = {'path': str(path.resolve()), 'count': len(records),
            'sha256': hashlib.sha256(content).hexdigest(),
            'source_types': dict(Counter(str(r.get('source_type', 'unknown')) for r in records)),
            'publication_states': dict(Counter(str(r.get('publication_status', 'legacy')) for r in records)),
            'permission_states': dict(Counter(str(r.get('source_permission_status', 'unknown')) for r in records)),
            'explicit_demo_or_synthetic_count': sum(bool(r.get('is_synthetic') or r.get('is_demo')
                                                        or r.get('demo_dataset_id')) for r in records),
            'identities_and_personal_fields': 'not included in audit',
            'valid_coordinate_pair_count': sum(type(r.get('latitude')) in (int, float)
                and type(r.get('longitude')) in (int, float) and -90 <= r['latitude'] <= 90
                and -180 <= r['longitude'] <= 180 for r in records)}
        from homenest.portal.services.catalog import public_catalog, _legacy_seed_signatures
        seeds = _legacy_seed_signatures()
        result['business_listings']['recognized_legacy_seed_count'] = sum(
            tuple(r.get(k) for k in ('id', 'title', 'description', 'created_at')) in seeds for r in records)
        result['business_listings']['public_catalog_count_after_policy'] = len(public_catalog(records))
        identifiers = Counter(str(r.get('id')) for r in records)
        result['business_listings']['duplicate_id_count'] = sum(count - 1 for count in identifiers.values() if count > 1)
        for field in ('area', 'price'):
            result['business_listings']['invalid_' + field + '_count'] = sum(
                type(r.get(field)) not in (int, float) or not math.isfinite(r[field]) or r[field] <= 0 for r in records)
    else:
        result['business_listings'] = {'status': 'missing', 'path': str(path.resolve())}
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError
    configured = bool(os.environ.get('MONGO_URI', '').strip())
    uri = os.environ.get('MONGO_URI', '').strip() or 'mongodb://127.0.0.1:27017/'
    database = os.environ.get('MONGO_DB', 'real_estate_db')
    collection = os.environ.get('MONGO_FEATURE_COLLECTION', 'training_features')
    try:
        with MongoClient(uri, serverSelectionTimeoutMS=2000, connectTimeoutMS=2000,
                         socketTimeoutMS=3000) as client:
            client.admin.command('ping')
            names = sorted(client[database].list_collection_names())
            result['mongo'] = {'status': 'connected', 'configured_uri': configured, 'database': database,
                'collections': {name: client[database][name].count_documents({}) for name in names},
                'feature_collection': collection, 'training_feature_exists': collection in names}
    except (PyMongoError, ValueError):
        result['mongo'] = {'status': 'unreachable_or_unauthorized', 'configured_uri': configured,
            'database': database, 'collections': None, 'training_feature_exists': None,
            'reason': 'Live database could not be verified; URI and credentials are intentionally omitted.'}
    return result


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    serialized = json.dumps(inventory(), ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + '\n', encoding='utf-8')
    print(serialized)


if __name__ == '__main__':
    main()

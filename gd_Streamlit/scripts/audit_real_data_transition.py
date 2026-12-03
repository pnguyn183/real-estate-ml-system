"""Read-only inventory and consistent local backup. Never seeds or deletes data.

Reports contain record identifiers/provenance, never passwords or contact bodies.
Run before and after cutover, using distinct --output directories.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EXCLUDED = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', '.pytest_cache',
            '.browser-review', '.ui-review', '.tools'}


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def configuration():
    # Parse dotenv without executing it. Environment has precedence.
    env = {}
    for filename in ('.env.graph-demo', '.env'):
        path = ROOT / filename
        if not path.exists():
            continue
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            env[key.removeprefix('export ').strip()] = value.strip().split(' #', 1)[0].strip('"\'')
    env.update(os.environ)
    return env


def classify(row):
    from homenest.portal.services.catalog import real_listing
    if not isinstance(row, dict):
        return 'UNKNOWN / UNVERIFIED'
    values = [str(row.get(k, '')).lower().replace('_', ' ') for k in
              ('source_type', 'source', 'dataset_type', 'data_mode', 'generated_by')]
    if row.get('is_stress_test') is True or row.get('test_fixture') is True or any(
        v in {'stress', 'stress agent', 'stress test', 'test', 'fixture', 'review fixture'} for v in values
    ):
        return 'STRESS / TEST'
    if not real_listing(row):
        return 'DEMO / SYNTHETIC'
    if (row.get('source_verification_status') == 'verified'
            and row.get('source_permission_status') in {'approved', 'research_approved'}
            and any(row.get(k) for k in ('source_record_id', 'source_url', 'url'))):
        return 'REAL VERIFIED'
    return 'UNKNOWN / UNVERIFIED'


def row_info(row, identifier):
    return {'id': str(identifier), 'classification': classify(row),
            'source': row.get('source') or row.get('source_type') or 'unknown',
            'source_record_id': row.get('source_record_id'),
            'permission': row.get('source_permission_status', 'unknown'),
            'verification': row.get('source_verification_status', 'unknown'),
            'demo_dataset_id': row.get('demo_dataset_id'),
            'explicit_synthetic_marker': any(row.get(k) is True for k in ('is_synthetic', 'is_demo')),
            'owner_id': row.get('user_id'), 'publication_status': row.get('publication_status', 'unknown')}


def files_under(root):
    for current, dirs, filenames in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED)
        for name in sorted(filenames):
            yield Path(current) / name


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def inspect_sqlite(path, destination=None):
    report = {'path': str(path), 'tables': {}}
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3) as connection:
        connection.execute('PRAGMA query_only=ON')
        if destination:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(destination) as target:
                connection.backup(target)
            report['backup_sha256'] = digest(destination)
        report['integrity_check'] = connection.execute('PRAGMA quick_check').fetchone()[0]
        report['foreign_key_errors'] = connection.execute('PRAGMA foreign_key_check').fetchall()
        for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
            if table.startswith('sqlite_'):
                continue
            cols = connection.execute(f'PRAGMA table_info({quote(table)})').fetchall()
            names = [c[1] for c in cols]
            identity = [c[1] for c in cols if c[5]]
            safe = [k for k in names if k in {'id', 'listing_id', 'property_id', 'snapshot_id', 'search_id',
                    'group_id', 'demo_dataset_id', 'is_synthetic', 'source_type', 'source_record_id'}]
            safe = list(dict.fromkeys(identity + safe))
            # Never include credential/session token PKs in an inventory.
            safe = [k for k in safe if not any(s in k.lower() for s in ('token', 'secret', 'password', 'email'))]
            rows = connection.execute(f'SELECT {",".join(map(quote, safe))} FROM {quote(table)}').fetchall() if safe else []
            report['tables'][table] = {'count': connection.execute(f'SELECT COUNT(*) FROM {quote(table)}').fetchone()[0],
                'columns': names, 'foreign_keys': connection.execute(f'PRAGMA foreign_key_list({quote(table)})').fetchall(),
                'identifiers_and_references': [dict(zip(safe, values)) for values in rows],
                'classification': 'UNKNOWN / UNVERIFIED; preserve accounts and history',
                'planned_action': 'retain; references are evidence, not permission to delete'}
    return report


def mongo_inventory(env):
    result = {}
    try:
        from pymongo import MongoClient
        uri = env.get('MONGO_URI') or 'mongodb://127.0.0.1:27017/'
        with MongoClient(uri, serverSelectionTimeoutMS=2000, connectTimeoutMS=2000, socketTimeoutMS=3000) as client:
            client.admin.command('ping')
            for name in sorted({'real_estate_db', 'real_estate_stress_db', env.get('MONGO_DB', 'real_estate_db')}):
                database = client[name]
                entry = {'status': 'connected', 'collections': {}}
                for collection in sorted(database.list_collection_names()):
                    count = database[collection].count_documents({})
                    profile = {'count': count, 'classification': 'STRESS / TEST' if 'stress' in name else 'UNKNOWN / UNVERIFIED'}
                    if collection in {'listings_raw', 'training_features'}:
                        projection = {k: 1 for k in ('_id', 'id', 'source', 'source_type', 'source_record_id',
                            'source_permission_status', 'source_verification_status', 'public_display_allowed',
                            'is_synthetic', 'demo_dataset_id', 'is_stress_test', 'listing_type', 'transaction_type',
                            'status', 'area_m2', 'price_vnd', 'latitude', 'longitude', 'address', 'duplicate_status',
                            'url', 'source_url')}
                        profiles = []
                        for row in database[collection].find({}, projection).limit(100001):
                            profiles.append({**row_info(row, row.get('_id')), 'transaction': row.get('listing_type', row.get('transaction_type', row.get('status'))),
                                'fields_present': sorted(row), 'duplicate_status': row.get('duplicate_status', 'unknown'),
                                'public_display_allowed': row.get('public_display_allowed') is True})
                        profile.update(records=profiles, truncated=count > len(profiles),
                                       categories=dict(Counter(r['classification'] for r in profiles)),
                                       public_feed=False if collection == 'training_features' else 'requires approved publication schema')
                    entry['collections'][collection] = profile
                for expected in ('listings_raw', 'training_features'):
                    entry['collections'].setdefault(expected, {'count': 0, 'exists': False})
                result[name] = entry
    except Exception as error:
        result['connection'] = {'status': 'unreachable_or_unauthorized', 'counts': None, 'error_type': type(error).__name__,
                                'message': 'Not evidence of empty databases; no mutation or remote backup attempted.'}
    return result


def other_databases(env):
    result = {}
    dsn = env.get('HOMENEST_DATABASE_URL') or env.get('DATABASE_URL') or env.get('POSTGRES_DSN')
    result['postgresql'] = {'status': 'not_configured', 'counts': None}
    if dsn:
        try:
            import psycopg
            with psycopg.connect(dsn, connect_timeout=3, options='-c default_transaction_read_only=on -c statement_timeout=3000') as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT table_schema,table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")
                    tables = cursor.fetchall()
                    from psycopg import sql
                    counts = {}
                    for schema, table in tables:
                        cursor.execute(sql.SQL('SELECT COUNT(*) FROM {}.{}').format(sql.Identifier(schema), sql.Identifier(table)))
                        counts[table] = cursor.fetchone()[0]
                    result['postgresql'] = {'status': 'connected_read_only', 'tables': counts, 'deletion_plan': 'none'}
        except Exception as error:
            result['postgresql'] = {'status': 'unreachable_or_unauthorized', 'counts': None, 'error_type': type(error).__name__}
    result['neo4j'] = {'status': 'not_configured', 'counts': None}
    url = env.get('HOMENEST_GRAPH_URL')
    if url:
        try:
            import requests
            response = requests.post(url.rstrip('/') + '/db/neo4j/tx/commit',
                auth=(env.get('HOMENEST_GRAPH_USER', ''), env.get('HOMENEST_GRAPH_PASSWORD', '')),
                json={'statements': [{'statement': 'MATCH (n) RETURN labels(n) AS labels, count(n) AS count'},
                                     {'statement': 'MATCH ()-[r]->() RETURN type(r) AS type, count(r) AS count'}]}, timeout=4)
            response.raise_for_status()
            payload = response.json()
            if payload.get('errors'):
                raise RuntimeError('Graph query rejected')
            result['neo4j'] = {'status': 'connected_read_only', 'counts_by_label_and_relation': payload['results'],
                               'classification': 'UNKNOWN / UNVERIFIED; demo config is not row provenance', 'deletion_plan': 'none'}
        except Exception as error:
            result['neo4j'] = {'status': 'unreachable_or_unauthorized', 'counts': None, 'error_type': type(error).__name__}
    return result


def audit(output, backup=False):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    env = configuration()
    result = {'created_at_utc': datetime.now(timezone.utc).isoformat(), 'read_only_sources': True,
              'deleted_records': 0, 'relabelled_records': 0, 'files': [], 'json_stores': {}, 'sqlite': []}
    roots = [ROOT, ROOT.parent / 'real-estate-ml-system' / 'model-export' / 'real-estate-price-model-20261120_092027']
    for root in roots:
        for path in files_under(root):
            relative = path.relative_to(ROOT.parent)
            info = {'path': str(relative), 'bytes': path.stat().st_size, 'sha256': digest(path)}
            result['files'].append(info)
            destination = output / 'backup' / relative if backup else None
            try:
                if path.suffix in {'.sqlite', '.sqlite3', '.db'}:
                    result['sqlite'].append(inspect_sqlite(path, destination))
                    continue
                if path.name in {'properties.json', 'users.json', 'forum.json', 'messages.json'}:
                    data = json.loads(path.read_text(encoding='utf-8-sig'))
                    rows = data.items() if isinstance(data, dict) else enumerate(data)
                    profiles = [row_info(row, row.get('id', key)) for key, row in rows if isinstance(row, dict)]
                    result['json_stores'][str(relative)] = {'count': len(data), 'records': profiles,
                        'categories': dict(Counter(r['classification'] for r in profiles))}
                # Back up all application source, config and local business/model data.
                # Large media is copied too; caches and installed dependencies are excluded.
                if destination and not path.name.endswith(('-wal', '-shm', '.lock')):
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, destination)
            except (ValueError, OSError, sqlite3.Error) as error:
                info['inspection_error'] = type(error).__name__
    result['active_config'] = {k: env.get(k) for k in ('HOMENEST_DATA_DIR', 'HOMENEST_DEMO_MODE',
        'HOMENEST_CUSTOMER_LISTINGS_BACKEND', 'MONGO_DB', 'MONGO_FEATURE_COLLECTION')}
    result['configured_connections'] = {k: bool(env.get(k)) for k in
        ('MONGO_URI', 'HOMENEST_DATABASE_URL', 'HOMENEST_GRAPH_URL', 'HOMENEST_ML_SERVICE_TOKEN')}
    result['mongo'] = mongo_inventory(env)
    result.update(other_databases(env))
    from homenest.valuation.ml.export_runtime import verify_export, MODEL_SHA256
    try:
        metadata = verify_export()
        result['export'] = {'status': 'checksum_verified', 'sha256': MODEL_SHA256, 'metadata': metadata,
                            'training_rows_in_export': False}
    except Exception as error:
        result['export'] = {'status': 'unverified', 'error_type': type(error).__name__}
    result['planned_actions'] = [
        'Require verified provenance, rights and publication state for production public reads.',
        'Keep training features private; query approved listings_raw only via common repository.',
        'Keep every account, history and unknown record; no automatic relabelling.',
        'Remove only explicitly marked root synthetic listings after verified backup and dependency review.',
        'Do not reset isolated demo: existing reset deletes accounts and does not reconcile dependent stores.',
        'Preserve agent audit/history; filter stale demo references at read boundaries.',
        'Never train, drop stores, remove volumes, commit or push.']
    (output / 'inventory.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')
    print(json.dumps({'report': str(output / 'inventory.json'), 'file_count': len(result['files']),
                      'sqlite_count': len(result['sqlite']), 'json_counts': {k: v['count'] for k, v in result['json_stores'].items()},
                      'mongo': result['mongo'], 'postgresql': result['postgresql'], 'neo4j_status': result['neo4j']['status']}, default=str))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--backup', action='store_true')
    args = parser.parse_args()
    audit(args.output, args.backup)

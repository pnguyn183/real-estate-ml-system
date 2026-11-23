"""Read-only snapshots over existing JSON/SQLite or the optional Mongo adapter."""
from collections.abc import Mapping
from itertools import islice
import json
import sqlite3

from homenest.data import storage
from homenest.data.gateway import gateway
from homenest.graph.relationship_graph import build_relationship_graph, GraphUnavailable, MAX_RECORDS, MAX_REFERENCES


def read_reference_snapshot():
    from homenest.listings.publication_reference_store import database_path
    path = database_path()
    if not path.is_file():
        return [], 'missing'
    try:
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2) as connection:
            connection.row_factory = sqlite3.Row
            if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='publication_references'").fetchone():
                return [], 'missing'
            rows = connection.execute('SELECT reference_id,payload,source_verified,verified_by,verified_at,active '
                                      'FROM publication_references ORDER BY reference_id LIMIT ?', (MAX_REFERENCES+1,)).fetchall()
            result = []
            for row in rows:
                payload = json.loads(row['payload'])
                if isinstance(payload, dict):
                    result.append({**payload, 'reference_id': row['reference_id'],
                        'source_verified': bool(row['source_verified']), 'active': bool(row['active']),
                        'verified_by': row['verified_by'], 'verified_at': row['verified_at']})
            return result, 'partial' if len(rows) > MAX_REFERENCES else 'read_only'
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return [], 'unavailable'


def analysis_snapshot(*, source='demo', focus=None, hops=2):
    if source == 'demo':
        from homenest.graph.relationship_graph_demo import build_relationship_demo
        dataset = build_relationship_demo()
        rows, references = dataset['records'], dataset['references']
        reference_status, source_partial = 'synthetic_unverified', False
    elif source == 'catalog':
        # Do not initialize stores, migrations, workers, or a graph database.
        try:
            rows = gateway.listings.snapshot(max_records=MAX_RECORDS+1)
        except (OSError, ValueError, UnicodeError) as error:
            raise GraphUnavailable('Chưa đọc được danh mục để phân tích Graph.') from error
        rows = list(islice(iter(rows), MAX_RECORDS+1))
        references, reference_status = read_reference_snapshot()
        source_partial = len(rows) > MAX_RECORDS
    elif source == 'pipeline':
        from homenest.review.review_sources import load_pipeline_listings, ReviewSourceError
        try:
            result = load_pipeline_listings(limit=MAX_RECORDS+1)
        except ReviewSourceError as error:
            raise GraphUnavailable('Nguồn MongoDB chưa sẵn sàng; có thể dùng Graph demo trong bộ nhớ.') from error
        rows, source_partial = result['records'], result.get('truncated', False)
        references, reference_status = read_reference_snapshot()
    else:
        raise ValueError('Nguồn Graph cần là demo, catalog hoặc pipeline.')
    index = build_relationship_graph(rows, references=references, demo=source == 'demo')
    index.partial |= source_partial
    result = index.serialize(focus=focus, hops=hops)
    result.update(source=source, reference_status=reference_status)
    if source == 'demo':
        result['demo_notice'] = dataset['notice']
        result['scenarios'] = [{key: row[key] for key in ('id','name','title','listing_ids') if key in row}
                               for row in dataset['scenarios']]
    return result

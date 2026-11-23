"""Scoped graph transport and seeding tests with no real Neo4j connection."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

from homenest.graph.graph_demo_data import build_demo_graph
from homenest.graph.graph_vietnamese import (BASE_LABEL, LABELS, PROPERTIES, RELATIONSHIPS,
                              to_vietnamese_metadata, to_vietnamese_properties)
from homenest.graph import graph_store as store


NOW = datetime(2026, 10, 30, 8, tzinfo=timezone.utc)


def result(columns=(), rows=()):
    return {'columns': list(columns), 'data': [{'row': list(row)} for row in rows]}


def response(payload, status=200):
    value = Mock(status_code=status)
    value.iter_content.return_value = [json.dumps(payload, ensure_ascii=False).encode('utf-8')]
    return value


class GraphEnvironmentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='homenest-graph-env-')
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / '.env.graph-demo'

    def test_initialization_generates_strong_secret_and_preserves_it(self):
        self.assertTrue(store.initialize_graph_environment(self.file))
        before = self.file.read_bytes()
        self.assertFalse(store.initialize_graph_environment(self.file))
        self.assertEqual(self.file.read_bytes(), before)
        with patch.dict(os.environ, {}, clear=True):
            store.load_graph_environment(self.file)
            self.assertGreaterEqual(len(os.environ['HOMENEST_GRAPH_PASSWORD']), 36)
            self.assertEqual(os.environ['HOMENEST_GRAPH_USER'], 'neo4j')
            self.assertTrue(store.graph_settings_configured())

    def test_loader_is_allowlisted_and_terminal_value_wins(self):
        self.file.write_text('HOMENEST_GRAPH_USER=neo4j\nHOMENEST_GRAPH_PASSWORD="file-secret-123"\n'
                             'AUTH_JWT_SECRET=should-not-load\nUNRELATED=$(do-not-execute)\n', encoding='utf-8')
        with patch.dict(os.environ, {'HOMENEST_GRAPH_PASSWORD': 'terminal-secret'}, clear=True):
            store.load_graph_environment(self.file)
            self.assertEqual(os.environ['HOMENEST_GRAPH_PASSWORD'], 'terminal-secret')
            self.assertNotIn('AUTH_JWT_SECRET', os.environ)
            self.assertNotIn('UNRELATED', os.environ)

    def test_weak_or_duplicated_existing_file_is_not_modified(self):
        for content in ('HOMENEST_GRAPH_PASSWORD=neo4j\n',
                        'HOMENEST_GRAPH_PASSWORD=one\nHOMENEST_GRAPH_PASSWORD=two\n'):
            with self.subTest(content=content):
                self.file.write_text(content, encoding='utf-8')
                with self.assertRaises(store.GraphStoreError):
                    store.initialize_graph_environment(self.file)
                self.assertEqual(self.file.read_text(encoding='utf-8'), content)


class GraphStorageTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {'HOMENEST_GRAPH_URL': 'http://127.0.0.1:7474',
            'HOMENEST_GRAPH_USER': 'neo4j', 'HOMENEST_GRAPH_PASSWORD': 'secret-that-must-never-leak'})
        environment.start()
        self.addCleanup(environment.stop)
        self.graph = build_demo_graph(now=NOW)
        self.responses = []

    def mock_post(self, _url, **kwargs):
        value = response({'errors': [], 'results': [result() for _ in kwargs['json']['statements']]})
        self.responses.append(value)
        return value

    def test_seed_is_parameterized_atomic_for_data_and_namespace_scoped(self):
        graph = deepcopy(self.graph)
        graph['nodes'][0]['properties']['title'] = "x') DETACH DELETE n //"
        graph['listings'][0]['title'] = "x') DETACH DELETE n //"
        with patch.object(store.requests, 'post', side_effect=self.mock_post) as post:
            report = store.seed_demo_graph(graph)
        self.assertEqual(report['node_count'], len(graph['nodes']))
        self.assertEqual(report['relationship_count'], len(graph['relationships']))
        self.assertEqual(post.call_count, 2)
        data_request = post.call_args.kwargs
        self.assertEqual(data_request['auth'][0], 'neo4j')
        self.assertEqual(data_request['timeout'], (3, 20))
        self.assertFalse(data_request['allow_redirects'])
        self.assertTrue(data_request['stream'])
        statements = data_request['json']['statements']
        for statement in statements:
            self.assertEqual(statement['parameters']['dataset_id'], store.DATASET_ID)
            self.assertNotIn('DETACH DELETE', statement['statement'])
            self.assertIn(BASE_LABEL, statement['statement'])
            self.assertIn('$dataset_id', statement['statement'])
            for english in ('ReviewDemo', ':Listing', ':Property', '.is_synthetic'):
                self.assertNotIn(english, statement['statement'])
        self.assertTrue(any("DETACH DELETE" in json.dumps(statement['parameters']) for statement in statements))
        rows = [row for statement in statements for row in statement['parameters'].get('rows', [])]
        self.assertTrue(any(PROPERTIES['title'] in row['properties'] for row in rows))
        self.assertTrue(all('is_synthetic' not in row['properties'] for row in rows))
        for value in self.responses:
            value.close.assert_called_once()

    def test_repeated_seed_uses_same_merge_identity_without_delete(self):
        with patch.object(store.requests, 'post', side_effect=self.mock_post) as post:
            store.seed_demo_graph(self.graph)
            store.seed_demo_graph(self.graph)
        self.assertEqual(post.call_args_list[1].kwargs['json'], post.call_args_list[3].kwargs['json'])
        self.assertTrue(all('DELETE ' not in statement['statement'] for statement in post.call_args.kwargs['json']['statements']))

    def test_invalid_graph_or_real_records_are_rejected_before_network(self):
        variants = []
        bad = deepcopy(self.graph); bad['synthetic'] = False; variants.append(bad)
        bad = deepcopy(self.graph); bad['dataset_id'] = 'production'; variants.append(bad)
        bad = deepcopy(self.graph); bad['listings'][0]['is_synthetic'] = False; variants.append(bad)
        bad = deepcopy(self.graph); bad['nodes'][0]['labels'] = ['Injected` MATCH (n)']; variants.append(bad)
        bad = deepcopy(self.graph); bad['nodes'][0]['labels'] = [{}]; variants.append(bad)
        bad = deepcopy(self.graph); bad['relationships'][0]['type'] = []; variants.append(bad)
        bad = deepcopy(self.graph); bad['relationships'][0]['end'] = 'missing'; variants.append(bad)
        bad = deepcopy(self.graph); bad['nodes'][0]['properties']['graph_id'] = 'production'; variants.append(bad)
        bad = deepcopy(self.graph); bad['nodes'][0]['properties']['price'] = float('nan'); variants.append(bad)
        bad = deepcopy(self.graph); bad['nodes'][-1]['properties']['is_synthetic'] = False; variants.append(bad)
        bad = deepcopy(self.graph); bad['relationships'][0]['properties']['demo_dataset_id'] = 'other'; variants.append(bad)
        bad = deepcopy(self.graph); bad['relationships'][0]['end'] = {}; variants.append(bad)
        bad = deepcopy(self.graph); bad['listings'][0]['price'] += 1; variants.append(bad)
        bad = deepcopy(self.graph); bad['listings'][1]['id'] = bad['listings'][0]['id']; variants.append(bad)
        with patch.object(store.requests, 'post') as post:
            for graph in variants:
                with self.subTest(variant=len(graph.get('nodes', []))), self.assertRaises(store.GraphStoreError):
                    store.seed_demo_graph(graph)
            post.assert_not_called()

    def test_bad_connection_config_and_missing_password_are_safe(self):
        for url in ('file:///tmp/graph', 'http://user:password@localhost:7474',
                    'http://localhost:7474/unsafe', 'http://localhost:7474?secret=x',
                    'http://localhost:999999'):
            with self.subTest(url=url), patch.dict(os.environ, {'HOMENEST_GRAPH_URL': url}):
                self.assertFalse(store.graph_settings_configured())
        with patch.dict(os.environ, {'HOMENEST_GRAPH_PASSWORD': ''}):
            self.assertFalse(store.graph_settings_configured())
            with patch.object(store.requests, 'post') as post, self.assertRaises(store.GraphStoreError):
                store.load_demo_graph()
            post.assert_not_called()

    def test_network_http_and_cypher_failures_never_echo_remote_details(self):
        cases = [requests.ConnectionError('secret-that-must-never-leak'),
                 response({'errors': [], 'results': []}, status=401),
                 response({'errors': [{'message': 'secret-that-must-never-leak'}], 'results': []}),
                 response({'unexpected': 'secret-that-must-never-leak'})]
        for value in cases:
            with self.subTest(value=type(value).__name__):
                behavior = {'side_effect': value} if isinstance(value, Exception) else {'return_value': value}
                with patch.object(store.requests, 'post', **behavior), self.assertRaises(store.GraphStoreError) as raised:
                    store.load_demo_graph()
                self.assertNotIn('secret-that-must-never-leak', str(raised.exception))
                if not isinstance(value, Exception):
                    value.close.assert_called_once()

    def test_oversized_response_is_closed_and_rejected(self):
        value = response({})
        value.iter_content.return_value = [b'x' * (store.MAX_RESPONSE_BYTES + 1)]
        with patch.object(store.requests, 'post', return_value=value), self.assertRaises(store.GraphStoreError):
            store.load_demo_graph()
        value.close.assert_called_once()

    def graph_response(self, *, price_change=False, legacy=False):
        metadata = {key: value for key, value in self.graph.items() if key not in {'nodes', 'relationships', 'listings'}}
        nodes = deepcopy(self.graph['nodes'])
        if price_change:
            next(node for node in nodes if 'Listing' in node['labels'])['properties']['price'] = 123456789
        convert = dict if legacy else to_vietnamese_properties
        base_label = 'ReviewDemo' if legacy else BASE_LABEL
        node_rows = [(node['id'], [base_label] + [label if legacy else LABELS[label] for label in node['labels']],
                      convert({**node['properties'], 'dataset_id': store.DATASET_ID, 'graph_id': node['id']})) for node in nodes]
        edge_rows = [(edge['id'], edge['type'] if legacy else RELATIONSHIPS[edge['type']], edge['start'], edge['end'],
                      convert({**edge['properties'], 'dataset_id': store.DATASET_ID, 'graph_id': edge['id']})) for edge in self.graph['relationships']]
        return response({'errors': [], 'results': [result(['metadata_json'], [(json.dumps(metadata if legacy else to_vietnamese_metadata(metadata)),)]),
            result(['id', 'labels', 'properties'], node_rows),
            result(['id', 'type', 'start', 'end', 'properties'], edge_rows)]})

    def test_load_uses_actual_listing_nodes_instead_of_stale_metadata(self):
        with patch.object(store.requests, 'post', return_value=self.graph_response(price_change=True)) as post:
            graph = store.load_demo_graph()
        self.assertEqual(len(graph['nodes']), len(self.graph['nodes']))
        self.assertEqual(len(graph['relationships']), len(self.graph['relationships']))
        self.assertTrue(any(record['price'] == 123456789 for record in graph['listings']))
        for statement in post.call_args.kwargs['json']['statements']:
            self.assertIn(BASE_LABEL, statement['statement'])
            self.assertEqual(statement['parameters']['dataset_id'], store.DATASET_ID)
        self.assertTrue(all(BASE_LABEL not in node['labels'] for node in graph['nodes']))

    def test_inspection_counts_labels_and_relationships(self):
        with patch.object(store.requests, 'post', return_value=self.graph_response()):
            summary = store.inspect_graph()
        self.assertEqual(summary['listing_count'], len(self.graph['listings']))
        self.assertEqual(summary['labels'][LABELS['Listing']], len(self.graph['listings']))
        self.assertGreater(summary['relationship_types'][RELATIONSHIPS['ADVERTISES']], 0)

    def test_empty_database_reports_missing_seed(self):
        value = response({'errors': [], 'results': [result(['metadata_json']),
                         result(['id', 'labels', 'properties']),
                         result(['id', 'type', 'start', 'end', 'properties'])]})
        with patch.object(store.requests, 'post', return_value=value), self.assertRaisesRegex(store.GraphStoreError, 'chưa có dữ liệu'):
            store.load_demo_graph()

    def test_migration_verifies_new_copy_before_scoped_cleanup(self):
        translated = store._vietnamese_legacy_display(self.graph)
        with patch.object(store, 'load_legacy_demo_graph', side_effect=[self.graph, self.graph]), \
                patch.object(store, 'seed_demo_graph') as seed, \
                patch.object(store, 'load_demo_graph', return_value=translated), \
                patch.object(store, '_transaction', side_effect=[
                    [result(['removed'], [(len(self.graph['nodes']) + 1,)])], [result()]]) as transaction:
            summary = store.migrate_legacy_demo_graph()
        self.assertTrue(summary['migrated'])
        self.assertEqual(seed.call_count, 1)
        cleanup = transaction.call_args_list[0].args[0][0]
        self.assertIn('MATCH (n:ReviewDemo {dataset_id: $dataset_id})', cleanup['statement'])
        self.assertIn('r.dataset_id = $dataset_id', cleanup['statement'])
        self.assertEqual(cleanup['parameters']['dataset_id'], store.DATASET_ID)

    def test_migration_preserves_original_if_verified_copy_or_snapshot_differs(self):
        for changed_snapshot in (False, True):
            with self.subTest(changed_snapshot=changed_snapshot):
                translated = store._vietnamese_legacy_display(self.graph)
                changed = deepcopy(self.graph)
                changed['nodes'][0]['properties']['price'] = 123
                loaded = translated if changed_snapshot else changed
                second_original = changed if changed_snapshot else self.graph
                with patch.object(store, 'load_legacy_demo_graph', side_effect=[self.graph, second_original]), \
                        patch.object(store, 'seed_demo_graph'), \
                        patch.object(store, 'load_demo_graph', return_value=loaded), \
                        patch.object(store, '_transaction') as transaction, self.assertRaises(store.GraphStoreError):
                    store.migrate_legacy_demo_graph()
                transaction.assert_not_called()


if __name__ == '__main__':
    unittest.main()

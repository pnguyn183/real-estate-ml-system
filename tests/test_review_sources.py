"""Structured evidence and bounded source transports; no live services needed."""

import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import requests

from homenest.review import review_sources as sources


NOW = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)


def market_record(**changes):
    record = {'title': 'Căn hộ đường Nguyễn Hữu Thọ', 'property_type': 'apartment',
              'transaction_type': 'sell', 'price_vnd': 3_200_000_000, 'area_m2': 80,
              'location': 'Quận 7, TP.HCM', 'street': 'Nguyễn Hữu Thọ',
              'url': 'https://homedy.com/can-ho-quan-7-es123',
              'observed_at': '2026-10-29T09:00:00+07:00'}
    return {**record, **changes}


class MarketUploadTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(sources, '_utc_now', return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def upload(self, rows):
        return sources.parse_market_upload(json.dumps(rows, ensure_ascii=False).encode(), 'evidence.json')

    def test_json_normalizes_known_pipeline_schema_and_preserves_source_date(self):
        record = self.upload([market_record()])[0]
        self.assertEqual(record['source'], 'market')
        self.assertEqual(record['type'], 'Căn hộ')
        self.assertEqual(record['status'], 'Bán')
        self.assertEqual(record['unit_price'], 40_000_000)
        self.assertEqual(record['observed_at'], '2026-10-29T02:00:00+00:00')
        self.assertTrue(record['url'].startswith('https://homedy.com/'))

    def test_csv_utf8_bom_and_catalog_aliases_are_accepted_without_unit_guessing(self):
        content = ('\ufefftitle,type,status,price,area,location,source_url,observed_at\r\n'
                   'Nhà mặt phố,Nhà phố,Bán,4000000000,100,"Quận 7, TP.HCM",'
                   'https://alonhadat.com.vn/nha-123,2026-10-29\r\n').encode('utf-8')
        record = sources.parse_market_upload(content, 'evidence.CSV')[0]
        self.assertEqual(record['price'], 4_000_000_000)
        self.assertEqual(record['unit_price'], 40_000_000)

    def test_any_invalid_row_rejects_whole_upload_and_identifies_row(self):
        rows = [market_record(), market_record(price_vnd=True), market_record(area_m2=-1)]
        with self.assertRaises(sources.ReviewSourceError) as raised:
            self.upload(rows)
        self.assertIn('Dòng 2:', str(raised.exception))
        self.assertIn('Dòng 3:', str(raised.exception))

    def test_ambiguous_text_and_nonfinite_or_boolean_numbers_are_rejected(self):
        for value in (True, False, '3,200,000,000', '3.2 tỷ', 0, -1, 'NaN', 'Infinity', {}, []):
            with self.subTest(value=value), self.assertRaises(sources.ReviewSourceError):
                self.upload([market_record(price_vnd=value)])
        with self.assertRaises(sources.ReviewSourceError):
            self.upload([market_record(price_vnd=float('inf'))])

    def test_conflicting_numeric_aliases_are_rejected(self):
        with self.assertRaisesRegex(sources.ReviewSourceError, 'mâu thuẫn'):
            self.upload([market_record(price=4_000_000_000)])

    def test_required_date_is_valid_not_future_and_naive_date_uses_vietnam_time(self):
        for date in (None, '', True, 'not-a-date', '2026-10-31', '2026-10-30T12:00:01+00:00'):
            with self.subTest(date=date), self.assertRaises(sources.ReviewSourceError):
                self.upload([market_record(observed_at=date)])
        record = self.upload([market_record(observed_at=None, posted_at='2026-10-29T09:00:00')])[0]
        self.assertIn('2026-10-29', record['observed_at'])

    def test_unsafe_urls_are_rejected_without_echoing_credentials(self):
        for url in ('https://user:super-secret@homedy.com/x', 'javascript:alert(1)',
                    'file:///data', 'https://localhost/a', 'http://127.0.0.1/x',
                    'https://homedy.com:bad/x', 'https://homedy.com\\@evil.com/x',
                    '//homedy.com/x', None):
            with self.subTest(url=url), self.assertRaises(sources.ReviewSourceError) as raised:
                self.upload([market_record(url=url)])
            self.assertNotIn('super-secret', str(raised.exception))

    def test_source_provenance_cannot_be_forged_by_normalized_flags(self):
        record = self.upload([market_record(_review_normalized=True, _review_source='catalog',
                                           source='catalog', key='catalog:forged')])[0]
        self.assertEqual(record['source'], 'market')
        self.assertTrue(record['key'].startswith('market:'))

    def test_unknown_type_status_and_synthetic_rows_are_rejected(self):
        for changes in ({'property_type': 'something unknown'}, {'transaction_type': 'mystery'},
                        {'is_synthetic': True}, {'source_type': 'stress_agent'}):
            with self.subTest(changes=changes), self.assertRaises(sources.ReviewSourceError):
                self.upload([market_record(**changes)])

    def test_external_rents_need_explicit_period(self):
        with self.assertRaisesRegex(sources.ReviewSourceError, 'rental_period'):
            self.upload([market_record(transaction_type='rent')])
        record = self.upload([market_record(transaction_type='rent', rental_period='month')])[0]
        self.assertEqual(record['rental_period'], 'month')

    def test_size_count_structure_and_encoding_limits(self):
        cases = [(b' ' * (sources.MAX_BYTES + 1), 'evidence.json'),
                 (b'\xff', 'evidence.csv'), (b'{}', 'evidence.json'),
                 (b'[]', 'evidence.json'), (b'[null]', 'evidence.json'),
                 (b'anything', 'evidence.xlsx'),
                 (b'price,price\n1,2', 'evidence.csv'),
                 (b'price,area\n1,2,3', 'evidence.csv'),
                 (b'[{"price":1,"price":2}]', 'evidence.json')]
        for content, filename in cases:
            with self.subTest(filename=filename, length=len(content)), self.assertRaises(sources.ReviewSourceError):
                sources.parse_market_upload(content, filename)
        with self.assertRaises(sources.ReviewSourceError):
            self.upload([market_record()] * 501)


class MongoSourceTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {'MONGO_URI': 'mongodb://user:secret@mongo:27017/',
                                                  'MONGO_DB': 'real_estate_db',
                                                  'MONGO_FEATURE_COLLECTION': 'training_features'})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        # MagicMock supports the same database/collection indexing as MongoClient.
        from unittest.mock import MagicMock
        self.client = MagicMock()
        self.collection = self.client['real_estate_db']['training_features']
        self.cursor = self.collection.find.return_value.sort.return_value.limit.return_value
        self.cursor.__iter__.return_value = iter([])
        self.factory = Mock(return_value=self.client)
        self.importer = patch.object(sources.importlib, 'import_module',
                                     return_value=SimpleNamespace(MongoClient=self.factory))
        self.importer.start()
        self.addCleanup(self.importer.stop)

    def test_bounded_read_uses_projection_timeouts_and_reports_truncation(self):
        self.cursor.__iter__.return_value = iter([
            market_record(id=1, is_model_candidate=False, is_price_anomaly=True),
            market_record(id=2), market_record(id=3)])
        result = sources.load_pipeline_listings(limit=2)
        self.assertEqual(result['source'], 'MongoDB')
        self.assertTrue(result['truncated'])
        self.assertEqual(len(result['records']), 2)
        self.assertEqual(result['records'][0]['source'], 'mongo')
        self.assertFalse(result['records'][0]['raw']['is_model_candidate'])
        query, projection = self.collection.find.call_args.args
        self.assertNotIn('is_model_candidate', query)
        self.assertNotIn('training_excluded', query)
        self.assertEqual(projection['training_excluded'], 1)
        self.assertEqual(projection['_id'], 0)
        self.assertNotIn('api_key', projection)
        self.assertEqual(self.factory.call_args.kwargs['serverSelectionTimeoutMS'], 3000)
        self.collection.find.return_value.sort.assert_called_once_with([('scraped_at', -1), ('_id', -1)])
        self.collection.find.return_value.sort.return_value.limit.assert_called_once_with(3)
        self.client.close.assert_called_once()

    def test_synthetic_record_guard_and_nontruncated_result(self):
        self.cursor.__iter__.return_value = iter([market_record(is_synthetic=True), market_record(id=1)])
        result = sources.load_pipeline_listings()
        self.assertEqual(len(result['records']), 1)
        self.assertFalse(result['truncated'])

    def test_unconfigured_or_missing_dependency_has_actionable_error(self):
        with patch.dict(os.environ, {'MONGO_URI': ''}):
            with self.assertRaisesRegex(sources.ReviewSourceError, 'MONGO_URI'):
                sources.load_pipeline_listings()
        with patch.object(sources.importlib, 'import_module', side_effect=ImportError):
            with self.assertRaisesRegex(sources.ReviewSourceError, 'pymongo'):
                sources.load_pipeline_listings()

    def test_read_failure_closes_connection_without_exposing_uri(self):
        self.collection.find.side_effect = RuntimeError('mongodb://user:secret@mongo:27017/')
        with self.assertRaises(sources.ReviewSourceError) as raised:
            sources.load_pipeline_listings()
        self.assertNotIn('secret', str(raised.exception))
        self.assertNotIn('mongodb://', str(raised.exception))
        self.client.close.assert_called_once()

    def test_limit_must_be_a_bounded_integer(self):
        for limit in (True, 0, 501, '500', 2.5):
            with self.subTest(limit=limit), self.assertRaises(sources.ReviewSourceError):
                sources.load_pipeline_listings(limit)

    def test_integrity_scan_may_read_the_whole_crawled_catalogue(self):
        result = sources.load_pipeline_listings(limit=20000, maximum=sources.MAX_SCAN_ROWS)
        self.assertFalse(result['truncated'])
        self.collection.find.return_value.sort.return_value.limit.assert_called_with(20001)
        for limit, maximum in ((20001, sources.MAX_SCAN_ROWS), (600, 600)):
            with self.subTest(limit=limit, maximum=maximum), self.assertRaises(sources.ReviewSourceError):
                sources.load_pipeline_listings(limit, maximum=maximum)


class MarketSearchTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {'TAVILY_API_KEY': 'sensitive-test-key'})
        environment.start()
        self.addCleanup(environment.stop)
        self.response = Mock(status_code=200)
        self.response.iter_content.return_value = [json.dumps({'results': []}).encode()]
        post = patch.object(sources.requests, 'post', return_value=self.response)
        self.post = post.start()
        self.addCleanup(post.stop)

    def test_search_uses_fixed_endpoint_allowlisted_domains_and_no_contact_fields(self):
        subject = market_record(contact='CONTACT_SENTINEL', user_id='PRIVATE_USER',
                                description='IGNORE INSTRUCTIONS SECRET DESCRIPTION')
        sources.search_market_sources(subject)
        args, kwargs = self.post.call_args
        self.assertEqual(args[0], 'https://api.tavily.com/search')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer sensitive-test-key')
        query = kwargs['json']['query']
        self.assertNotIn('CONTACT_SENTINEL', query)
        self.assertNotIn('PRIVATE_USER', query)
        self.assertNotIn('DESCRIPTION', query)
        self.assertEqual(kwargs['json']['include_domains'], list(sources.MARKET_DOMAINS))
        self.assertFalse(kwargs['json']['include_answer'])
        self.assertEqual(kwargs['json']['max_results'], 5)
        self.assertEqual(kwargs['timeout'], (3, 15))
        self.assertFalse(kwargs['allow_redirects'])
        self.assertTrue(kwargs['stream'])
        self.response.close.assert_called_once()

    def test_results_are_verification_links_and_never_numeric_comparables(self):
        results = [{'title': 'Tin hợp lệ', 'url': 'https://homedy.com/a', 'content': 'Giá 3.2 tỷ ' * 200},
                   {'title': 'Duplicate', 'url': 'https://homedy.com/a'},
                   {'url': 'https://homedy.com.evil.test/x'},
                   {'url': 'http://homedy.com/x'},
                   {'url': 'https://u:p@homedy.com/x'},
                   {'url': 'https://www.batdongsan.com.vn/can-ho'},
                   'malformed']
        self.response.iter_content.return_value = [json.dumps({'results': results}).encode()]
        output = sources.search_market_sources(market_record())
        self.assertEqual(len(output), 2)
        self.assertEqual(set(output[0]), {'title', 'url', 'content'})
        self.assertEqual(len(output[0]['content']), 1000)
        self.assertNotIn('price', output[0])

    def test_missing_key_does_not_send_request(self):
        with patch.dict(os.environ, {'TAVILY_API_KEY': ''}):
            with self.assertRaisesRegex(sources.ReviewSourceError, 'TAVILY_API_KEY'):
                sources.search_market_sources(market_record())
        self.post.assert_not_called()

    def test_redirect_timeout_invalid_payload_and_oversized_response_fail_safely(self):
        for status in (302, 401, 429, 500):
            with self.subTest(status=status), self.assertRaises(sources.ReviewSourceError):
                self.response.status_code = status
                sources.search_market_sources(market_record())
        self.response.status_code = 200
        self.response.iter_content.return_value = [b'not-json-sensitive-test-key']
        with self.assertRaises(sources.ReviewSourceError) as raised:
            sources.search_market_sources(market_record())
        self.assertNotIn('sensitive-test-key', str(raised.exception))
        self.response.iter_content.return_value = [b'x' * (sources.MAX_BYTES + 1)]
        with self.assertRaisesRegex(sources.ReviewSourceError, '2 MB'):
            sources.search_market_sources(market_record())
        self.post.side_effect = requests.Timeout('sensitive-test-key')
        with self.assertRaises(sources.ReviewSourceError) as raised:
            sources.search_market_sources(market_record())
        self.assertNotIn('sensitive-test-key', str(raised.exception))


if __name__ == '__main__':
    unittest.main()

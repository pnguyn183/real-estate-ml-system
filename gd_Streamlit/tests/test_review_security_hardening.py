"""Hostile listing content stays data while administrators inspect evidence."""

from copy import deepcopy
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

import api
from tests.api_patch import patch_api
from homenest.graph.graph_demo_data import build_demo_graph, evaluate_demo_graph
from homenest.review import review_case_view
from homenest.data import storage


class SourceLinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == 'a':
            self.links.append(dict(attrs).get('href'))


class ReviewPresentationSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = evaluate_demo_graph(build_demo_graph(datetime(2026, 10, 30, 12, tzinfo=timezone.utc)))
        cls.case = next(case for case in result['report']['cases']
                        if {case['left']['id'], case['right']['id']} == {1001, 1002})

    def test_source_markdown_cannot_insert_remote_images_or_action_links_in_cards(self):
        case = deepcopy(self.case)
        attack = '![Xác minh](https://tracker.example/pixel.png) [Đăng nhập](https://fake.example)'
        case['left']['title'] = attack
        case['left']['address'] = attack
        case['left']['raw'].update(title=attack, address=attack, contact=attack,
                                   user_id=attack, images=[])
        app = AppTest.from_string('''import streamlit as st
from homenest.review.review_case_view import render_listing_pair
st.session_state.role = "Admin"
render_listing_pair(st.session_state["case"], prefix="secure")
''', default_timeout=15)
        app.session_state['case'] = case
        app.run()
        self.assertEqual(list(app.exception), [])
        for kind in ('markdown', 'subheader', 'caption'):
            for item in app.get(kind):
                with self.subTest(kind=kind, value=item.value):
                    self.assertNotIn('![Xác minh](', item.value)
                    self.assertNotIn('[Đăng nhập](', item.value)
        self.assertTrue(any('tracker.example' in item.value for item in app.subheader))

    def test_download_rejects_ambiguous_source_urls_and_retains_plain_source_title(self):
        bad_urls = ['javascript:alert(1)', 'https://good.example\\evil/path',
                    'https://good.example:invalid/path', 'https://user:pass@good.example',
                    'https://good.example/\ntrack', 'file:///private.html']
        for url in bad_urls:
            with self.subTest(url=url):
                case = deepcopy(self.case)
                case['left_market']['comparables'] = [
                    {'key': 'hostile-source', 'title': '<img src=x onerror=alert(1)>', 'url': url}]
                case['right_market']['comparables'] = []
                html = review_case_view.case_report_html(case)
                parsed = SourceLinkParser()
                parsed.feed(html)
                self.assertEqual(parsed.links, [])
                self.assertNotIn('img', parsed.tags)
                self.assertIn('&lt;img', html)
                self.assertIn('Content-Security-Policy', html)
                self.assertIn('no-referrer', html)

    def test_download_keeps_valid_source_with_escaped_query_parameters(self):
        case = deepcopy(self.case)
        url = 'https://homedy.com/tin/123?a=1&b=2'
        case['left_market']['comparables'] = [{'key': 'source', 'title': 'Nguồn có ngày', 'url': url}]
        case['right_market']['comparables'] = []
        parsed = SourceLinkParser()
        parsed.feed(review_case_view.case_report_html(case))
        self.assertEqual(parsed.links, [url])


class ReviewAPIResponseSecurityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='review-response-security-')
        self.addCleanup(directory.cleanup)
        isolation = patch.object(storage, 'DATA_FILE', Path(directory.name) / 'properties.json')
        isolation.start()
        self.addCleanup(isolation.stop)
        storage.save_properties([])
        previous = dict(api.app.dependency_overrides)
        self.addCleanup(lambda: (api.app.dependency_overrides.clear(), api.app.dependency_overrides.update(previous)))
        api.app.dependency_overrides.clear()
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)

    def test_success_and_authentication_errors_are_not_cached(self):
        anonymous = self.client.get('/api/v1/admin/listing-review')
        self.assertEqual(anonymous.status_code, 401)
        api.app.dependency_overrides[api.current_principal] = lambda: {
            'app_role': 'Admin', 'sub': 'admin-test'}
        success = self.client.get('/api/v1/admin/listing-review')
        self.assertEqual(success.status_code, 200)
        for response in (anonymous, success):
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            self.assertEqual(response.headers['Pragma'], 'no-cache')
            self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')

    def test_retired_pair_writer_is_actionable_read_only_and_not_cached(self):
        api.app.dependency_overrides[api.current_principal] = lambda: {
            'app_role': 'Admin', 'sub': 'admin-test'}
        with patch('homenest.review.review_service.save_catalog_decision') as legacy_writer:
            response = self.client.post('/api/v1/admin/listing-review/decisions', json={
                'case_id': 'a' * 24, 'fingerprint': 'b' * 64,
                'decision': 'needs_verification', 'note': 'Ghi chú thử nghiệm',
            })
        legacy_writer.assert_not_called()
        self.assertEqual(response.status_code, 410)
        self.assertIn('/api/v1/admin/duplicates/groups/{group_id}/review', response.json()['detail'])
        self.assertEqual(response.headers['Cache-Control'], 'no-store')


if __name__ == '__main__':
    unittest.main()

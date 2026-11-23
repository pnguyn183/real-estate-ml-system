"""Timed queue checks preserve drafts until a worker changes a pending dossier."""

import unittest
from streamlit.testing.v1 import AppTest


HARNESS = '''
import streamlit as st
from homenest.data import storage
from homenest.listings import publication_price_view as view
from unittest.mock import patch
view.current_identity = lambda: {'role': st.session_state.get('role', 'Admin'), 'username': 'admin@example.test'}
def load():
    st.session_state.reads = st.session_state.get('reads', 0) + 1
    return st.session_state.get('current_records', [])
def rerun():
    st.session_state.reruns = st.session_state.get('reruns', 0) + 1
with patch.object(storage, 'load_properties', load), patch.object(st, 'rerun', rerun):
    view._watch_publication_queue(view._queue_revision(st.session_state.get('expected_records', [])), 'test-render')
'''


class PublicationQueueLiveTests(unittest.TestCase):
    def test_unchanged_status_does_not_rerun_and_worker_completion_does(self):
        app = AppTest.from_string(HARNESS)
        record = {'id': 1, 'publication_status': 'pending_price_review',
                  'publication_review_job': {'status': 'reviewing'}}
        app.session_state.expected_records = [record]
        app.session_state.current_records = [{**record, 'title': 'An edited title'}]
        app.run()
        self.assertNotIn('reads', app.session_state)
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.session_state.reads, 1)
        self.assertNotIn('reruns', app.session_state)
        app.session_state.current_records = [{**record, 'publication_review_job': {'status': 'completed'},
                                              'pricing_review': {'fingerprint': 'new-assessment'}}]
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.session_state.reruns, 1)

    def test_expired_admin_role_stops_polling_before_loading_private_records(self):
        app = AppTest.from_string(HARNESS)
        app.run()
        app.session_state.role = 'User'
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.session_state.reruns, 1)
        self.assertNotIn('reads', app.session_state)


if __name__ == '__main__':
    unittest.main()

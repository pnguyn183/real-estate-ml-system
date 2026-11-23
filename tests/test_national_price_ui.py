"""Administrator evidence form behavior without accounts, stores or API calls."""

import unittest

from streamlit.testing.v1 import AppTest


HARNESS = '''
import json
import streamlit as st
from homenest.national_price import national_price_view as view
from homenest.listings.publication_review_agent import analyze_publication
from tests.test_publication_price_review import NOW, subject
st.set_page_config(layout='wide')
st.session_state.setdefault('fixture_role', 'Admin')
view.current_identity=lambda: {'role': st.session_state.fixture_role, 'username': 'fixture-admin@example.test'}
view.api_bearer_token=lambda: 'disposable-session-token'
def save(identifier, payload, access_token):
    st.session_state['fixture_saved']={'id':identifier, 'payload':payload, 'token':access_token}
def post(path, payload, access_token):
    st.session_state['fixture_posted']={'path':path, 'payload':payload, 'token':access_token}
    return {'row_count':1, 'province_codes':['79']}
view.save_verified_micro_location_features=save
view.post=post
record=subject(micro_features={'car_access':False})
report=analyze_publication(record, {'references':[], 'policy':{}, 'revision':0}, now=NOW)
view.render_national_dossier(report['national_assessment'])
view.render_national_coverage([], {})
view.render_verified_fact_editor(record, 'fixture-fingerprint')
if 'fixture_saved' in st.session_state:
    st.text('TEST_SAVE '+json.dumps(st.session_state.fixture_saved, ensure_ascii=False, sort_keys=True))
if 'fixture_posted' in st.session_state:
    st.text('TEST_POST '+json.dumps(st.session_state.fixture_posted, ensure_ascii=False, sort_keys=True))
'''


class NationalPriceUITests(unittest.TestCase):
    def setUp(self):
        self.app = AppTest.from_string(HARNESS, default_timeout=15)

    def run_app(self):
        self.app.run()
        self.assertEqual(list(self.app.exception), [])

    def rendered(self):
        return '\n'.join(str(item.value) for kind in ('text', 'caption', 'markdown', 'error', 'success', 'warning')
                         for item in self.app.get(kind))

    def prepare(self):
        self.run_app()
        self.app.multiselect(key='national_fact_10_fields').set_value(['car_access', 'alley_width_m']).run()
        self.app.number_input(key='national_fact_10_alley_width_m').set_value(0.0)
        self.app.text_input(key='national_fact_10_source_title').set_value('TEST FIXTURE ONLY — không phải giá thực')
        self.app.text_input(key='national_fact_10_reference').set_value('Biên bản mô phỏng kiểm thử giao diện')
        self.app.checkbox(key='national_fact_10_confirmed').check()

    def test_empty_coverage_and_unknown_fields_never_claim_complete_or_safe(self):
        self.run_app()
        self.assertTrue(any(str(item.value).startswith('0/') for item in self.app.metric))
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.assertIn('Chưa có dữ liệu toàn quốc đầy đủ', self.rendered())
        facts = self.app.dataframe[0].value
        car = facts[facts['Thuộc tính'] == 'Ô tô tiếp cận'].iloc[0]
        self.assertEqual(car['Giá trị'], 'Không')
        self.assertEqual(car['Trạng thái'], 'Người đăng khai báo')
        self.assertIn('Chưa biết', set(facts['Giá trị']))

    def test_unknown_selected_fact_blocks_save_but_false_and_zero_are_preserved(self):
        self.prepare()
        self.app.button(key='national_fact_10_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.assertIn('Cần nhập đầy đủ', self.rendered())
        self.app.selectbox(key='national_fact_10_car_access').set_value(False)
        self.app.button(key='national_fact_10_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        saved = self.app.session_state.fixture_saved
        self.assertEqual(saved['payload']['features'], {'car_access': False, 'alley_width_m': 0.0})
        self.assertEqual(saved['token'], 'disposable-session-token')
        self.assertEqual(saved['payload']['sources']['car_access']['title'], 'TEST FIXTURE ONLY — không phải giá thực')
        self.assertNotIn('verified_by', str(saved['payload']))

    def test_form_requires_confirmation_and_explicit_authenticated_admin(self):
        self.prepare()
        self.app.selectbox(key='national_fact_10_car_access').set_value(False)
        self.app.checkbox(key='national_fact_10_confirmed').uncheck()
        self.app.button(key='national_fact_10_save').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.app.session_state.fixture_role = 'User'
        self.app.checkbox(key='national_fact_10_confirmed').check()
        self.app.button(key='national_fact_10_save').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.assertIn('Chỉ admin đã xác thực', self.rendered())
        self.app.button(key='national_fact_10_recheck').click().run()
        self.assertNotIn('fixture_posted', self.app.session_state)

    def test_dynamic_fields_remove_stale_facts_from_submission(self):
        self.prepare()
        self.app.selectbox(key='national_fact_10_car_access').set_value(False)
        self.app.button(key='national_fact_10_save').click().run()
        self.app.multiselect(key='national_fact_10_fields').set_value(['alley_width_m']).run()
        self.app.button(key='national_fact_10_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.fixture_saved['payload']['features'], {'alley_width_m': 0.0})

    def test_recheck_is_explicit_and_passes_expected_revision(self):
        self.run_app()
        self.assertNotIn('fixture_posted', self.app.session_state)
        self.app.button(key='national_fact_10_recheck').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.fixture_posted, {
            'path': '/api/v1/admin/listings/10/price-review/recheck',
            'payload': {'expected_fingerprint': 'fixture-fingerprint'}, 'token': 'disposable-session-token'})

    def test_combined_save_and_recheck_preserves_confirmed_evidence_and_revision(self):
        self.prepare()
        self.app.selectbox(key='national_fact_10_car_access').set_value(False)
        self.app.button(key='national_fact_10_save_recheck').click().run()
        self.assertEqual(list(self.app.exception), [])
        saved = self.app.session_state.fixture_saved
        self.assertEqual(saved['payload']['features'], {'car_access': False, 'alley_width_m': 0.0})
        self.assertTrue(saved['payload']['sources']['car_access']['observed_at'].endswith('+07:00'))
        self.assertEqual(self.app.session_state.fixture_posted['payload'],
                         {'expected_fingerprint': 'fixture-fingerprint'})

    def test_combined_save_and_recheck_requires_evidence_confirmation(self):
        self.prepare()
        self.app.selectbox(key='national_fact_10_car_access').set_value(False)
        self.app.checkbox(key='national_fact_10_confirmed').uncheck()
        self.app.button(key='national_fact_10_save_recheck').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.assertNotIn('fixture_posted', self.app.session_state)


if __name__ == '__main__':
    unittest.main()

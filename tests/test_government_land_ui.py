"""Real Streamlit -> HomeNest API -> temporary SQLite/publication queue flows."""
from copy import deepcopy
from datetime import datetime, timezone
import io
import os
import unittest
from unittest.mock import patch

from homenest.data import storage
from homenest.government_land.government_land_store import GovernmentLandStore
from homenest.publication.service import process_pending_publications
from homenest.publication.visibility import is_public_listing
from tests import test_app as app_suite
from tests.test_government_land_price import metadata, raw_row, csv_bytes, subject, activate, WARD


class GovernmentLandUITests(unittest.TestCase):
    def setUp(self):
        self.fixture=app_suite.AppInteractionTests(methodName='runTest')
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        isolation=patch.dict(os.environ,{'HOMENEST_DATA_DIR':str(self.fixture.root)})
        isolation.start()
        self.addCleanup(isolation.stop)
        self.app=self.fixture.app
        self.store=GovernmentLandStore()

    def clean(self):
        self.fixture.assert_no_exception()
        self.assertEqual(list(self.app.error),[],[row.value for row in self.app.error])

    def test_editor_preview_submission_and_admin_see_separate_prices(self):
        document=self.store.stage(csv_bytes([raw_row()]),'fixture.csv',metadata(),actor='admin')
        activate(self.store,document,now=datetime.now(timezone.utc))
        self.fixture.login('alice')
        self.fixture.navigate('editor')
        prefix=self.fixture.prefix()
        self.app.text_input(key=prefix+'_title').set_value('Government price integration TEST ONLY')
        self.app.text_input(key=prefix+'_contact').set_value('0912345678')
        self.app.text_area(key=prefix+'_description').set_value('Fixture for source-bound government price review.')
        self.app.selectbox(key=prefix+'_type').select('Đất nền')
        self.app.selectbox(key=prefix+'_price_unit').set_value('đồng')
        self.app.number_input(key=prefix+'_price').set_value(10_000_000_000)
        self.app.number_input(key=prefix+'_area').set_value(100.0)
        self.fixture.fill_editor_address(province='79',ward=WARD.code,street=subject()['street'])
        for field,value in [('area_basis','land'),('price_scope','land_only'),('access_type','frontage'),('land_use','residential')]:
            self.app.selectbox(key=prefix+'_context_'+field).select(value)
        self.app.number_input(key=prefix+'_context_land_area_m2').set_value(100.0)
        for field in ['segment_from','segment_to']:
            self.app.text_input(key=prefix+'_gov_'+field).set_value('Trọn đường')
        self.app.selectbox(key=prefix+'_gov_admin_system').select('current_2025')
        self.app.selectbox(key=prefix+'_gov_standard').select(True)
        self.app.number_input(key=prefix+'_gov_depth').set_value(0.0)
        before=deepcopy(storage.load_properties())
        self.app.button(key=prefix+'_government_check').click().run()
        self.clean()
        self.assertEqual(storage.load_properties(),before)
        preview=self.app.session_state[prefix+'_government_checked']['report']
        self.assertEqual(preview['government_price']['price_per_m2'],30_000_000)
        self.assertEqual(preview['market_price']['status'],'insufficient_data')
        self.assertTrue(any('không đồng nghĩa' in row.value for row in self.app.caption))
        self.assertIn('conclusion',preview)
        self.assertTrue(any(row.value=='**Kết luận đánh giá giá**' for row in self.app.markdown))
        self.assertTrue(any(row.label=='Đơn giá của bạn' for row in self.app.metric))
        # Editing the price re-runs the check by itself for the new inputs.
        self.app.selectbox(key=prefix+'_price_unit').set_value('đồng')
        self.app.number_input(key=prefix+'_price').set_value(20_000_000_000).run()
        self.clean()
        rechecked=self.app.session_state[prefix+'_government_checked']['report']
        self.assertEqual(rechecked['listing_price'],20_000_000_000)
        self.app.button(key='submit_editor').click().run()
        self.clean()
        pending=storage.load_properties()[-1]
        self.assertFalse(is_public_listing(pending))
        self.assertEqual(pending['government_context']['administrative_system'],'current_2025')
        self.assertEqual(process_pending_publications(limit=1),1)
        reviewed=storage.load_properties()[-1]
        self.assertEqual(reviewed['pricing_review']['government_price']['status'],'matched')
        self.assertEqual(reviewed['pricing_review']['publication_gate']['status'],'review')
        self.assertFalse(is_public_listing(reviewed))
        self.app.button(key='logout').click().run()
        self.fixture.login('admin')
        self.fixture.navigate('price_review')
        next(button for button in self.app.button
             if button.key and button.key.startswith('publication_open_')).click().run()
        self.clean()
        self.assertTrue(any(row.label=='Giá đất Nhà nước /m²' for row in self.app.metric))
        self.assertFalse(is_public_listing(storage.load_properties()[-1]))

    def test_admin_upload_verification_activation_and_amendment(self):
        self.fixture.login('admin')
        self.fixture.navigate('price_review')
        self.app.toggle(key='publication_show_advanced').set_value(True).run()
        self.clean()
        self.assertEqual(self.store.list_documents(),[])
        upload=io.BytesIO(csv_bytes([raw_row()]))
        upload.name='government-test-only.csv'
        import streamlit as st
        original=st.file_uploader
        def uploaded(label,*args,**kwargs):
            return upload if kwargs.get('key')=='gov_document_upload' else original(label,*args,**kwargs)
        with patch.object(st,'file_uploader',side_effect=uploaded):
            self.app.run()
            self.app.button(key='gov_document_stage').click().run()
        self.clean()
        document=self.store.list_documents()[0]
        self.assertEqual(document['status'],'staged')
        self.assertTrue(self.app.button(key='gov_activate').disabled)
        for field in ['document_verified','rows_verified','rules_verified','administrative_mapping_verified','validity_verified']:
            self.app.checkbox(key='gov_confirm_'+field+'_'+document['id']).check()
        self.app.text_area(key='gov_validity_note_'+document['id']).set_value('TEST ONLY: checked fixture document, rows and legal validity.')
        self.app.run()
        self.assertFalse(self.app.button(key='gov_activate').disabled)
        self.app.button(key='gov_activate').click().run()
        self.clean()
        self.assertEqual(self.store.get(document['id'])['status'],'active')
        self.app.selectbox(key='gov_active_validity').select('amended')
        self.app.text_area(key='gov_active_validity_note').set_value('TEST ONLY: amendment requires review before any further lookup.')
        self.app.button(key='gov_review_validity').click().run()
        self.clean()
        snapshot=self.store.references.snapshot()
        self.assertFalse(snapshot['government_land']['documents'][0]['usable'])
        self.assertEqual(snapshot['government_land']['rows'],[])

    def test_preview_api_unavailable_has_no_fake_success(self):
        self.fixture.login('alice')
        self.fixture.navigate('editor')
        prefix=self.fixture.prefix()
        before=deepcopy(storage.load_properties())
        with patch('homenest.integrations.api_client.post',side_effect=RuntimeError('Backend không sẵn sàng')):
            self.app.button(key=prefix+'_government_check').click().run()
        self.fixture.assert_no_exception()
        self.assertTrue(any('không sẵn sàng' in row.value for row in self.app.warning))
        self.assertNotIn('report',self.app.session_state[prefix+'_government_checked'])
        self.assertEqual(storage.load_properties(),before)

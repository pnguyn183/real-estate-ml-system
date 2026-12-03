"""Admin Graph integration using the project's disposable Streamlit/API harness."""
import unittest
from tests import test_app as app_suite


class RelationshipGraphUITests(unittest.TestCase):
    def setUp(self):
        self.fixture=app_suite.AppInteractionTests(methodName='runTest')
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app=self.fixture.app

    def test_admin_opens_graph_demo_with_relations_and_no_source_mutations(self):
        from homenest.data import storage
        before=storage.load_properties()
        self.fixture.login_as_role('Admin')
        self.app.button(key='nav_graph_analysis').click().run()
        self.fixture.assert_no_exception()
        self.assertFalse(list(self.app.error),[row.value for row in self.app.error])
        self.assertTrue(any('SYNTHETIC' in row.value for row in self.app.warning))
        self.assertEqual(self.app.metric[0].value,'63')
        # Streamlit 1.62 exposes Altair elements under this public test-tree type.
        self.assertTrue(self.app.get('vega_lite_chart'))
        self.assertEqual(storage.load_properties(),before)
        self.app.slider(key='relationship_graph_hops').set_value(1).run()
        self.fixture.assert_no_exception()
        self.app.button(key='relationship_graph_refresh').click().run()
        self.fixture.assert_no_exception()

    def test_user_cannot_navigate_or_render_admin_graph(self):
        self.fixture.login('alice')
        self.assertNotIn('nav_graph_analysis',{row.key for row in self.app.button})
        self.app.session_state.view='graph_analysis'
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertTrue(any('không có quyền' in row.value for row in self.app.error))
        self.assertNotIn('relationship_graph_focus',{row.key for row in self.app.selectbox})

    def test_catalog_and_pipeline_failures_are_readable(self):
        self.fixture.login_as_role('Admin')
        self.app.button(key='nav_graph_analysis').click().run()
        self.app.selectbox(key='relationship_graph_source').select('catalog').run()
        self.fixture.assert_no_exception()
        self.assertFalse(list(self.app.error))
        self.app.selectbox(key='relationship_graph_source').select('pipeline').run()
        self.fixture.assert_no_exception()
        self.assertTrue(any('MongoDB' in row.value for row in self.app.error))

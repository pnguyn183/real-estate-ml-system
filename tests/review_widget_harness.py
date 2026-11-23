"""Keep legacy evidence-widget regression coverage outside live app routes."""

from streamlit.testing.v1 import AppTest


def evidence_widget_app(fixture):
    app = AppTest.from_string('''import streamlit as st
from homenest.data import storage
from homenest.review.review_view import render_review_workspace
st.session_state.setdefault('role', 'Admin')
st.session_state.setdefault('username', 'admin@example.test')
st.session_state.setdefault('view', 'evidence-widget-test')
def open_detail(identifier):
    st.session_state.selected_id = identifier
render_review_workspace(storage.load_properties(), open_detail=open_detail)
''', default_timeout=20).run()
    fixture.app = app
    fixture.assert_no_exception()
    return app

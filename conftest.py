"""Keep the repository-root pytest run (Dev CI: `python -m pytest`) on the backend suite.

HomeNest (Streamlit) tests run from gd_Streamlit/ with their own pytest.ini and
dependencies; the shared-backend contract runs explicitly:
    python -m pytest tests/test_system_integration.py
"""

collect_ignore = ['gd_Streamlit', 'tests/test_system_integration.py']

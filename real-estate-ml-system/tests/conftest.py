"""Make the sibling HomeNest web project importable in child processes too.

The pipeline reuses HomeNest's business rules (address normalisation, integrity
engine). pytest.ini adds the path for this process; subprocess-based tests need it
in PYTHONPATH, just as the Docker images copy `homenest/` next to the pipeline.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT.parent / 'gd_Streamlit'
os.environ.setdefault('AUTH_SECRET_KEY', 'isolated-test-signing-secret-not-for-deployments')
os.environ['PYTHONPATH'] = os.pathsep.join(
    [str(ROOT), str(WEB)] + [p for p in os.environ.get('PYTHONPATH', '').split(os.pathsep) if p])

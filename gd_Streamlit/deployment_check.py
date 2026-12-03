"""Check packaged HomeNest imports and first-page startup using temporary data."""

import importlib
import os
from pathlib import Path
import tempfile
from unittest.mock import patch


def check_startup():
    # Set this before importing storage/API; never touch an operator's real data.
    with tempfile.TemporaryDirectory(prefix="homenest-deployment-check-") as data_dir:
        with patch.dict(os.environ, {"HOMENEST_DATA_DIR": data_dir}):
            importlib.import_module("api")
            importlib.import_module("web")
            from streamlit.testing.v1 import AppTest

            app = AppTest.from_file(str(Path(__file__).with_name("app.py")),
                                    default_timeout=30).run()
            errors = [item.message for item in app.exception]
            if errors:
                raise RuntimeError("HomeNest startup failed: " + "; ".join(errors))
    print("HomeNest API imports and Streamlit first-page startup passed.")


if __name__ == "__main__":
    check_startup()

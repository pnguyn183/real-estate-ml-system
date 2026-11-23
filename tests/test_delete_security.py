"""Exercise the deletion fragment without rerunning the app's outer auth gate."""

import ast
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from homenest.integrations.api_client import ValuationAPIError
from homenest.auth import session_auth
from homenest.data.storage import DataStoreError


class SessionState(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


class FullRerunRequested(Exception):
    pass


class DeleteDialogSecurityTests(unittest.TestCase):
    def setUp(self):
        self.state = SessionState(
            auth_mode="internal", auth_token="previously-issued-token",
            auth_expires_at=time.time() + 300, logged_in=True,
            username="owner@example.test", role="Admin", display_name="Cached name",
            pending_delete=1,
        )
        self.records = [{"id": 1, "title": "Home", "user_id": "owner@example.test"}]
        self.load = Mock(side_effect=lambda: deepcopy(self.records))
        self.save = Mock(side_effect=self._save)
        self.navigate = Mock()
        self.ui = SimpleNamespace(
            session_state=self.state, error=Mock(), write=Mock(),
            columns=Mock(return_value=[
                SimpleNamespace(button=Mock(return_value=True)),
                SimpleNamespace(button=Mock(return_value=False)),
            ]),
            rerun=Mock(side_effect=FullRerunRequested),
        )
        state_patch = patch.object(session_auth.st, "session_state", self.state)
        state_patch.start()
        self.addCleanup(state_patch.stop)
        self.account = {"email": "owner@example.test", "full_name": "Verified name",
                        "role": "User", "is_active": True}
        identity_patch = patch.object(session_auth, "get_account_identity",
                                      return_value={"user": self.account})
        self.verify = identity_patch.start()
        self.addCleanup(identity_patch.stop)

        # AppTest runs the entire script for dialog clicks. Compile the actual
        # dialog body so this test follows the browser's fragment-only rerun.
        app_file = Path(__file__).resolve().parents[1] / "homenest" / "listings" / "listing_detail_view.py"
        tree = ast.parse(app_file.read_text(encoding="utf-8"))
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name in {"clear_delete", "can_manage", "confirm_delete"}]
        for node in functions:
            node.decorator_list = []
        namespace = {
            "st": self.ui, "current_identity": session_auth.current_identity,
            "load_properties": self.load, "save_properties": self.save,
            "remember_submission": lambda record: None,
            "DataStoreError": DataStoreError,
            "navigate": self.navigate, "icon": lambda name: name,
            # Storage locking is covered separately; these tests perform no I/O.
            "transaction": lambda *args: nullcontext(),
        }
        exec(compile(ast.Module(body=functions, type_ignores=[]), str(app_file), "exec"), namespace)
        self.confirm_delete = namespace["confirm_delete"]

    def _save(self, records):
        self.records = deepcopy(records)

    def assert_delete_rejected(self):
        with self.assertRaises(FullRerunRequested):
            self.confirm_delete(1)
        self.load.assert_not_called()
        self.save.assert_not_called()
        self.navigate.assert_not_called()
        self.assertEqual(len(self.records), 1)
        self.assertNotIn("pending_delete", self.state)
        self.assertNotIn("auth_token", self.state)

    def test_expired_session_cannot_confirm_previously_opened_dialog(self):
        self.state.auth_expires_at = time.time() - 1
        self.assert_delete_rejected()
        self.verify.assert_not_called()

    def test_disabled_account_cannot_confirm_previously_opened_dialog(self):
        self.account["is_active"] = False
        self.assert_delete_rejected()
        self.verify.assert_called_once_with("previously-issued-token")

    def test_revoked_session_cannot_confirm_previously_opened_dialog(self):
        self.verify.side_effect = ValuationAPIError("Session revoked after password reset")
        self.assert_delete_rejected()

    def test_verified_role_replaces_stale_admin_privileges(self):
        self.records[0]["user_id"] = "another@example.test"
        self.confirm_delete(1)
        self.assertEqual(self.state.role, "User")
        self.save.assert_not_called()
        self.ui.error.assert_called_once()
        self.assertEqual(len(self.records), 1)

    def test_verified_username_replaces_cached_owner_identity(self):
        self.account["email"] = "another@example.test"
        self.confirm_delete(1)
        self.assertEqual(self.state.username, "another@example.test")
        self.save.assert_not_called()
        self.ui.error.assert_called_once()

    def test_valid_owner_can_still_delete_and_leave_fragment(self):
        with self.assertRaises(FullRerunRequested):
            self.confirm_delete(1)
        self.verify.assert_called_once_with("previously-issued-token")
        self.assertEqual(self.records, [])
        self.save.assert_called_once_with([])
        self.navigate.assert_called_once_with("mine")
        self.assertEqual(self.state.display_name, "Verified name")


if __name__ == "__main__":
    unittest.main()

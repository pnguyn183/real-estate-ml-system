"""Account-page interactions against the real API with disposable account/data files."""

from copy import deepcopy
from io import BytesIO
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from homenest.integrations import api_client
from homenest.data import storage
from tests import test_app as app_suite


def picture_upload(name="portrait.png", *, color="teal", private_metadata=False):
    output = BytesIO()
    image = Image.new("RGB", (400, 240), color)
    if private_metadata:
        exif = Image.Exif()
        exif[270] = "Private camera note"
        image.save(output, "PNG", exif=exif.tobytes())
    else:
        image.save(output, "PNG")
    return SimpleNamespace(name=name, size=len(output.getvalue()), getvalue=output.getvalue)


class AccountSettingsUITests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName="runTest")
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app = self.fixture.app
        self.email, _, self.password, _ = self.fixture.accounts["alice"]

    def open_account(self, username="alice"):
        self.fixture.login(username)
        self.app.button(key="header_account_settings").click().run()
        self.assert_clean()
        self.assertEqual(self.app.session_state.view, "account")

    def assert_clean(self):
        self.fixture.assert_no_exception()
        self.assertEqual(list(self.app.error), [])

    def upload(self, avatar=None, cover=None):
        uploads = {"account_avatar_upload": avatar, "account_cover_upload": cover}
        with patch("streamlit.file_uploader", side_effect=lambda *args, **kwargs: uploads[kwargs["key"]]):
            self.app.button(key="account_save_images").click().run()

    def test_header_account_settings_opens_for_every_role_and_profile_remains_an_alias(self):
        for username in ("alice", "manager", "admin"):
            with self.subTest(username=username):
                self.open_account(username)
                self.assertEqual(self.app.query_params["view"], ["account"])
                self.assertEqual(self.app.text_input(key="account_full_name").value,
                                 self.fixture.accounts[username][1])
                self.assertEqual({tab.label for tab in self.app.tabs},
                                 {"Hồ sơ", "Ảnh cá nhân", "Bảo mật", "Tùy chọn"})
                if username != "admin":
                    self.app.button(key="header_profile").click().run()
                    self.assert_clean()
                    self.assertEqual(self.app.session_state.view, "profile")
                    self.assertIn("account_save_profile", {button.key for button in self.app.button})
                self.app.button(key="logout").click().run()

    def test_profile_save_updates_canonical_name_and_preserves_identity_and_preferences(self):
        users = storage.load_users()
        users[self.email].update(favorites=[1, 4], page_size=18,
                                 default_listing_status="Cho thuê", header_background="solid")
        storage.save_users(users)
        self.fixture.auth_store.update_user(self.email, "Alice", "Internal review note", actor="fixture")
        self.open_account()
        values = {"account_full_name": " Alice Updated ", "account_phone": " 0912345678 ",
                  "account_contact_email": " contact@example.test "}
        for key, value in values.items():
            self.app.text_input(key=key).set_value(value)
        self.app.text_area(key="account_bio").set_value(" Updated public biography ")
        self.app.button(key="account_save_profile").click().run()
        self.assert_clean()
        saved = storage.load_users()[self.email]
        self.assertEqual({key: saved[key] for key in ("full_name", "phone", "email", "bio")},
                         {"full_name": "Alice Updated", "phone": "0912345678",
                          "email": "contact@example.test", "bio": "Updated public biography"})
        self.assertEqual(saved["favorites"], [1, 4])
        self.assertEqual((saved["page_size"], saved["default_listing_status"]), (18, "Cho thuê"))
        self.assertEqual(saved["header_background"], "solid")
        account = self.fixture.auth_store.get_user(self.email)
        self.assertEqual(account["full_name"], "Alice Updated")
        self.assertEqual(account["admin_note"], "Internal review note")
        self.assertIsNone(self.fixture.auth_store.get_user("contact@example.test"))
        self.assertEqual(self.app.session_state.username, self.email)
        self.assertEqual(self.app.session_state.display_name, "Alice Updated")
        self.assertEqual(self.fixture.stored_records(), self.fixture.records)

    def test_invalid_profile_email_keeps_saved_profile_and_shows_feedback(self):
        before = deepcopy(storage.load_users())
        self.open_account()
        self.app.text_input(key="account_full_name").set_value("Unsaved Name")
        self.app.text_input(key="account_contact_email").set_value("not-an-email")
        self.app.button(key="account_save_profile").click().run()
        self.fixture.assert_no_exception()
        self.assertTrue(list(self.app.error))
        self.assertEqual(storage.load_users(), before)
        self.assertEqual(self.fixture.auth_store.get_user(self.email)["full_name"], "Alice")

    def test_valid_avatar_and_cover_normalize_persist_and_can_be_removed_independently(self):
        self.open_account()
        self.upload(picture_upload(private_metadata=True), picture_upload("cover.png", color="orange"))
        self.assert_clean()
        profile = storage.load_users()[self.email]
        avatar, cover = (profile[key] for key in ("avatar_image", "cover_image"))
        self.assertNotEqual(avatar, cover)
        for filename in (avatar, cover):
            self.assertTrue(filename.endswith(".jpg"))
            with Image.open(storage.IMAGES_DIR / filename) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(dict(image.getexif()), {})
        self.app.button(key="logout").click().run()
        self.open_account()
        self.assertEqual(storage.load_users()[self.email]["avatar_image"], avatar)
        self.assertFalse(self.app.checkbox(key="account_remove_avatar").disabled)
        self.app.checkbox(key="account_remove_avatar").check()
        self.app.button(key="account_save_images").click().run()
        self.assert_clean()
        profile = storage.load_users()[self.email]
        self.assertNotIn("avatar_image", profile)
        self.assertEqual(profile["cover_image"], cover)
        self.assertFalse((storage.IMAGES_DIR / avatar).exists())
        self.assertTrue((storage.IMAGES_DIR / cover).is_file())

    def test_corrupt_or_oversized_cover_rejects_the_entire_upload_without_partial_files(self):
        self.open_account()
        before = deepcopy(storage.load_users())
        invalid_uploads = [
            SimpleNamespace(name="broken.jpg", getvalue=lambda: b"not-a-real-image"),
            SimpleNamespace(name="oversized.jpg", getvalue=lambda: b"x" * (5 * 1024 * 1024 + 1)),
        ]
        for invalid in invalid_uploads:
            with self.subTest(name=invalid.name):
                self.upload(picture_upload(), invalid)
                self.fixture.assert_no_exception()
                self.assertTrue(list(self.app.error))
                self.assertEqual(storage.load_users(), before)
                self.assertEqual(list(storage.IMAGES_DIR.iterdir()), [])

    def test_preferences_drive_new_listing_status_and_actual_explorer_pagination(self):
        records = []
        for index in range(25):
            record = deepcopy(self.fixture.records[1])
            record.update(id=index + 1, title=f"Fixture home {index + 1}")
            records.append(record)
        storage.save_properties(records)
        self.open_account()
        self.app.selectbox(key="account_default_listing_status").select("Cho thuê")
        self.app.selectbox(key="account_page_size").select(18)
        self.app.selectbox(key="account_header_background").select("Màu xanh tối giản")
        self.app.button(key="account_save_preferences").click().run()
        self.assert_clean()
        profile = storage.load_users()[self.email]
        self.assertEqual((profile["default_listing_status"], profile["page_size"]), ("Cho thuê", 18))
        self.assertEqual(profile["header_background"], "solid")
        self.fixture.navigate("editor")
        self.assertEqual(self.app.selectbox(key=f"{self.fixture.prefix()}_status").value, "Cho thuê")
        self.fixture.navigate("explore")
        first_page = {button.key for button in self.app.button
                      if button.key and button.key.startswith("search_detail_")}
        self.assertEqual(len(first_page), 18)
        self.app.selectbox(key="search_page").select(2).run()
        second_page = {button.key for button in self.app.button
                       if button.key and button.key.startswith("search_detail_")}
        self.assertEqual(len(second_page), 7)
        self.assertFalse(first_page & second_page)
        self.app.button(key="logout").click().run()
        self.open_account()
        self.assertEqual(self.app.selectbox(key="account_page_size").value, 18)
        self.assertEqual(self.app.selectbox(key="account_default_listing_status").value, "Cho thuê")
        self.assertEqual(self.app.selectbox(key="account_header_background").value, "Màu xanh tối giản")

    def test_password_mismatch_and_wrong_current_password_do_not_change_credentials(self):
        self.open_account()
        version = self.fixture.auth_store.get_session_version(self.email)
        for current, confirm in ((self.password, "Different-Password-789"),
                                 ("Incorrect-Password-123", "Changed-Password-456")):
            self.app.text_input(key="account_current_password").set_value(current)
            self.app.text_input(key="account_new_password").set_value("Changed-Password-456")
            self.app.text_input(key="account_confirm_password").set_value(confirm)
            self.app.button(key="account_change_password").click().run()
            self.fixture.assert_no_exception()
            self.assertTrue(list(self.app.error))
            self.assertTrue(self.app.session_state.logged_in)
            self.assertIsNotNone(self.fixture.auth_store.authenticate(self.email, self.password))
            self.assertIsNone(self.fixture.auth_store.authenticate(self.email, "Changed-Password-456"))
            self.assertEqual(self.fixture.auth_store.get_session_version(self.email), version)

    def test_admin_page_size_preference_applies_to_real_listing_and_report_tables(self):
        records = []
        for index in range(25):
            record = deepcopy(self.fixture.records[1])
            record.update(id=index + 1, title=f"Admin fixture home {index + 1}")
            records.append(record)
        storage.save_properties(records)
        self.open_account("admin")
        self.app.selectbox(key="account_page_size").select(18)
        self.app.button(key="account_save_preferences").click().run()
        self.assert_clean()
        for view, prefix in (("listings", "admin_listing"), ("reports", "admin_report")):
            with self.subTest(view=view):
                self.fixture.navigate(view)
                self.assertEqual(self.app.selectbox(key=prefix + "_size").value, 18)
                table = next(frame.value for frame in self.app.dataframe if "ID" in frame.value.columns)
                self.assertEqual(len(table), 18)
                self.app.selectbox(key=prefix + "_page").select(2).run()
                self.assert_clean()
                table = next(frame.value for frame in self.app.dataframe if "ID" in frame.value.columns)
                self.assertEqual(len(table), 7)

    def test_password_change_clears_login_and_revokes_old_token_handle_and_password(self):
        self.open_account()
        token = self.app.session_state.auth_token
        version = self.fixture.auth_store.get_session_version(self.email)
        handle = self.fixture.auth_store.create_browser_session(self.email, version, int(time.time()) + 3600)["browser_session"]
        changed_password = "Changed-Password-456"
        for key, value in (("account_current_password", self.password),
                           ("account_new_password", changed_password),
                           ("account_confirm_password", changed_password)):
            self.app.text_input(key=key).set_value(value)
        self.app.button(key="account_change_password").click().run()
        self.fixture.assert_no_exception()
        self.assertFalse(self.app.session_state.logged_in)
        self.assertNotIn("auth_token", self.app.session_state)
        self.assertIn("login_email", {item.key for item in self.app.text_input})
        with self.assertRaises(api_client.ValuationAPIError):
            api_client.get_account_identity(token)
        with self.assertRaises(ValueError):
            self.fixture.auth_store.restore_browser_session(handle)
        self.assertIsNone(self.fixture.auth_store.authenticate(self.email, self.password))
        self.app.text_input(key="login_email").set_value(self.email)
        self.app.text_input(key="login_password").set_value(self.password)
        self.app.button(key="account_login_submit").click().run()
        self.assertFalse(self.app.session_state.logged_in)
        self.app.text_input(key="login_password").set_value(changed_password)
        self.app.button(key="account_login_submit").click().run()
        self.assert_clean()
        self.assertTrue(self.app.session_state.logged_in)

    def test_revoke_all_sessions_clears_login_without_changing_password(self):
        self.open_account()
        token = self.app.session_state.auth_token
        self.app.text_input(key="account_revoke_password").set_value(self.password)
        self.app.button(key="account_revoke_sessions").click().run()
        self.fixture.assert_no_exception()
        self.assertFalse(self.app.session_state.logged_in)
        with self.assertRaises(api_client.ValuationAPIError):
            api_client.get_account_identity(token)
        self.fixture.login()
        self.assert_clean()

    def test_profile_storage_failure_keeps_database_name_and_form_draft(self):
        self.open_account()
        before = deepcopy(storage.load_users())
        self.app.text_input(key="account_full_name").set_value("Unsaved Name")
        with patch.object(storage, "_save_json", side_effect=OSError("Fixture storage unavailable")):
            self.app.button(key="account_save_profile").click().run()
        self.fixture.assert_no_exception()
        self.assertTrue(list(self.app.error))
        self.assertEqual(self.app.text_input(key="account_full_name").value, "Unsaved Name")
        self.assertEqual(self.fixture.auth_store.get_user(self.email)["full_name"], "Alice")
        self.assertEqual(storage.load_users(), before)

    def test_image_storage_failure_removes_new_files_and_keeps_saved_profile(self):
        self.open_account()
        before = deepcopy(storage.load_users())
        with patch.object(storage, "_save_json", side_effect=OSError("Fixture storage unavailable")):
            self.upload(picture_upload(), picture_upload("cover.png", color="orange"))
        self.fixture.assert_no_exception()
        self.assertTrue(list(self.app.error))
        self.assertEqual(storage.load_users(), before)
        self.assertEqual(list(storage.IMAGES_DIR.iterdir()), [])


if __name__ == "__main__":
    unittest.main()

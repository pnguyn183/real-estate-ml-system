"""Account-photo validation and rollback using isolated storage."""

from io import BytesIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from homenest.media.account_media import save_account_images
from homenest.data import storage


def photo_upload():
    output = BytesIO()
    metadata = Image.Exif()
    metadata[270] = "Private camera information"
    Image.new("RGB", (64, 40), "teal").save(output, format="PNG", exif=metadata)
    return SimpleNamespace(getvalue=lambda: output.getvalue())


class AccountMediaTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="homenest-account-media-")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        images = root / "images"
        images.mkdir()
        patcher = patch.multiple(storage, USERS_FILE=root / "users.json", IMAGES_DIR=images)
        patcher.start()
        self.addCleanup(patcher.stop)
        storage.save_users({"alice": {"favorites": [1, 3], "page_size": 18},
                            "bob": {"full_name": "Other account"}})

    def test_avatar_and_cover_normalize_without_changing_other_profile_fields(self):
        profile = save_account_images("alice", avatar=photo_upload(), cover=photo_upload())
        self.assertEqual(profile["favorites"], [1, 3])
        self.assertEqual(profile["page_size"], 18)
        self.assertEqual(storage.load_users()["bob"], {"full_name": "Other account"})
        for field in ("avatar_image", "cover_image"):
            with Image.open(storage.IMAGES_DIR / profile[field]) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(dict(image.getexif()), {})

    def test_invalid_cover_rejects_entire_upload_before_any_files_are_written(self):
        before = storage.load_users()
        with self.assertRaises(ValueError):
            save_account_images("alice", avatar=photo_upload(),
                                cover=SimpleNamespace(getvalue=lambda: b"broken-image"))
        self.assertEqual(storage.load_users(), before)
        self.assertEqual(list(storage.IMAGES_DIR.iterdir()), [])

    def test_failed_profile_save_keeps_old_image_and_cleans_new_uploads(self):
        previous = save_account_images("alice", avatar=photo_upload())
        old_image = storage.IMAGES_DIR / previous["avatar_image"]
        before = storage.load_users()
        with patch.object(storage, "save_users", side_effect=OSError("Disk full")):
            with self.assertRaises(OSError):
                save_account_images("alice", avatar=photo_upload(), cover=photo_upload())
        self.assertEqual(storage.load_users(), before)
        self.assertTrue(old_image.is_file())
        self.assertEqual(list(storage.IMAGES_DIR.iterdir()), [old_image])

    def test_removing_own_images_does_not_remove_another_accounts_photo(self):
        alice = save_account_images("alice", avatar=photo_upload(), cover=photo_upload())
        bob = save_account_images("bob", avatar=photo_upload())
        profile = save_account_images("alice", remove_avatar=True, remove_cover=True)
        self.assertNotIn("avatar_image", profile)
        self.assertNotIn("cover_image", profile)
        self.assertEqual(profile["favorites"], [1, 3])
        self.assertTrue((storage.IMAGES_DIR / bob["avatar_image"]).is_file())
        self.assertFalse((storage.IMAGES_DIR / alice["avatar_image"]).exists())

    def test_upload_and_remove_same_photo_is_rejected(self):
        with self.assertRaises(ValueError):
            save_account_images("alice", avatar=photo_upload(), remove_avatar=True)
        self.assertEqual(list(storage.IMAGES_DIR.iterdir()), [])

    def test_malformed_legacy_image_reference_does_not_delete_a_committed_upload(self):
        users = storage.load_users()
        users["bob"]["avatar_image"] = ["legacy-invalid-reference"]
        storage.save_users(users)
        profile = save_account_images("alice", avatar=photo_upload())
        self.assertEqual(storage.load_users()["alice"]["avatar_image"], profile["avatar_image"])
        self.assertTrue((storage.IMAGES_DIR / profile["avatar_image"]).is_file())


if __name__ == "__main__":
    unittest.main()

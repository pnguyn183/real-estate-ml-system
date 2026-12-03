"""Validated, per-account avatar and cover storage in the shared data directory."""

from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from homenest.data import storage
from homenest.media.image_media import normalize_image


def save_account_images(username, *, avatar=None, cover=None,
                        remove_avatar=False, remove_cover=False):
    """Validate the whole upload first, then publish filenames atomically.

    Callers must supply the authenticated identity, never a username from a form.
    Only obsolete images created for this account are eligible for cleanup.
    """
    prepared = {}
    for kind, upload, remove in (("avatar", avatar, remove_avatar),
                                 ("cover", cover, remove_cover)):
        if upload is not None and remove:
            raise ValueError("Chọn tải ảnh mới hoặc xóa ảnh hiện tại, không chọn cả hai.")
        if upload is not None:
            prepared[kind] = normalize_image(upload.getvalue())
    if not prepared and not remove_avatar and not remove_cover:
        raise ValueError("Hãy chọn ảnh mới hoặc chọn ảnh muốn xóa.")

    prefix = "account_" + sha256(username.encode("utf-8")).hexdigest()[:20] + "_"
    written, obsolete = [], []
    try:
        with storage.transaction("users"):
            users = storage.load_users()
            profile = users.setdefault(username, {})
            for kind, remove in (("avatar", remove_avatar), ("cover", remove_cover)):
                key = kind + "_image"
                old_name = profile.get(key)
                if kind in prepared:
                    filename = prefix + kind + "_" + uuid4().hex + ".jpg"
                    target = storage.IMAGES_DIR / filename
                    written.append(target)
                    target.write_bytes(prepared[kind])
                    profile[key] = filename
                elif remove:
                    profile.pop(key, None)
                if old_name and profile.get(key) != old_name:
                    obsolete.append(old_name)
            retained = {filename for saved_profile in users.values()
                        for key in ("avatar_image", "cover_image")
                        if isinstance(filename := saved_profile.get(key), str)}
            storage.save_users(users)
    except BaseException:
        for path in written:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise

    for filename in obsolete:
        if not isinstance(filename, str) or not filename.startswith(prefix) or filename in retained:
            continue
        candidate = storage.IMAGES_DIR / filename
        if candidate.resolve().parent == storage.IMAGES_DIR.resolve():
            try:
                candidate.unlink(missing_ok=True)
            except OSError:
                # A referenced new image is already committed; cleanup can wait.
                pass
    return dict(profile)

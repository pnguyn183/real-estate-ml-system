"""Validate listing uploads and safely skip unreadable legacy photos."""

from functools import lru_cache

from PIL import Image, UnidentifiedImageError

from homenest.media.image_media import IMAGE_FORMATS, MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, normalize_image


MAX_LISTING_IMAGES = 5


def prepare_listing_images(uploads, *, existing_count=0):
    """Validate all uploads before the caller creates files or a listing."""
    if existing_count + len(uploads) > MAX_LISTING_IMAGES:
        raise ValueError(f"Tổng số ảnh không được vượt quá {MAX_LISTING_IMAGES}.")
    return [normalize_image(upload.getvalue()) for upload in uploads]


def readable_listing_image(path):
    """Cache only validity, invalidating it when an image is replaced."""
    try:
        metadata = path.stat()
        if metadata.st_size > MAX_IMAGE_BYTES:
            return False
        return _readable_image(str(path), metadata.st_mtime_ns, metadata.st_size)
    except OSError:
        return False


@lru_cache(maxsize=256)
def _readable_image(path, modified_ns, size):
    try:
        with Image.open(path) as image:
            if image.format not in IMAGE_FORMATS or image.width * image.height > MAX_IMAGE_PIXELS:
                return False
            image.load()
        return True
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return False

"""Image validation and privacy-safe processing for forum attachments."""

from homenest.media.image_media import normalize_image


MAX_FORUM_IMAGES = 3
MAX_FORUM_IMAGE_BYTES = 5 * 1024 * 1024
MAX_FORUM_IMAGE_PIXELS = 25_000_000
_MAX_IMAGE_EDGE = 2000


def prepare_forum_images(uploads):
    """Validate uploaded photos and return normalized JPEG bytes without metadata."""
    if len(uploads) > MAX_FORUM_IMAGES:
        raise ValueError(f"Mỗi chủ đề được đính kèm tối đa {MAX_FORUM_IMAGES} ảnh.")

    prepared = []
    for upload in uploads:
        prepared.append(normalize_image(upload.getvalue(), max_bytes=MAX_FORUM_IMAGE_BYTES,
                                        max_pixels=MAX_FORUM_IMAGE_PIXELS,
                                        max_edge=_MAX_IMAGE_EDGE))
    return prepared

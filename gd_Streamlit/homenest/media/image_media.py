"""Bounded image decoding and metadata-free JPEG normalization."""

from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError


MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
MAX_IMAGE_EDGE = 2000
IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}


def normalize_image(image_data, *, max_bytes=MAX_IMAGE_BYTES,
                    max_pixels=MAX_IMAGE_PIXELS, max_edge=MAX_IMAGE_EDGE):
    """Decode a supported image before returning a small JPEG without metadata."""
    if len(image_data) > max_bytes:
        raise ValueError("Mỗi ảnh không được vượt quá 5 MB.")
    try:
        with Image.open(BytesIO(image_data)) as source:
            if source.format not in IMAGE_FORMATS:
                raise ValueError("Chỉ chấp nhận ảnh JPG, PNG hoặc WEBP.")
            if source.width * source.height > max_pixels:
                raise ValueError("Ảnh có kích thước điểm ảnh quá lớn.")
            source.load()
            image = ImageOps.exif_transpose(source)
            if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
            else:
                image = image.convert("RGB")
            image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            # A new image discards EXIF, ICC, comments and other source metadata.
            clean = Image.new("RGB", image.size)
            clean.paste(image)
            output = BytesIO()
            clean.save(output, format="JPEG", quality=84, optimize=True)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError("Một ảnh không hợp lệ hoặc không thể đọc được.") from error

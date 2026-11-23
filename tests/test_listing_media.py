from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from homenest.media.listing_media import prepare_listing_images, readable_listing_image


def uploaded_image(image, image_format="PNG", **options):
    output = BytesIO()
    image.save(output, format=image_format, **options)
    return SimpleNamespace(getvalue=output.getvalue)


class ListingMediaTests(unittest.TestCase):
    def test_normalizes_rotation_transparency_and_discards_private_metadata(self):
        exif = Image.Exif()
        exif[270] = "Private camera metadata"
        exif[274] = 6
        source = uploaded_image(Image.new("RGB", (2400, 1200), "teal"),
                                "JPEG", exif=exif.tobytes())
        translucent = uploaded_image(Image.new("RGBA", (8, 8), (255, 0, 0, 0)))
        outputs = prepare_listing_images([source, translucent])
        with Image.open(BytesIO(outputs[0])) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (1000, 2000))
            self.assertEqual(dict(image.getexif()), {})
        with Image.open(BytesIO(outputs[1])) as image:
            self.assertEqual(image.mode, "RGB")
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))

    def test_rejects_corrupt_truncated_and_unsupported_images(self):
        jpeg = uploaded_image(Image.new("RGB", (50, 50)), "JPEG").getvalue()
        for image_data in (b"not an image", jpeg[:-30],
                           uploaded_image(Image.new("RGB", (5, 5)), "GIF").getvalue()):
            with self.subTest(size=len(image_data)), self.assertRaises(ValueError):
                prepare_listing_images([SimpleNamespace(getvalue=lambda: image_data)])

    def test_enforces_count_byte_and_pixel_limits(self):
        upload = uploaded_image(Image.new("RGB", (20, 20)))
        with self.assertRaisesRegex(ValueError, "5"):
            prepare_listing_images([upload], existing_count=5)
        with self.assertRaisesRegex(ValueError, "5 MB"):
            prepare_listing_images([SimpleNamespace(getvalue=lambda: b"x" * (5 * 1024 * 1024 + 1))])
        with patch("homenest.media.image_media.Image.open") as decoder:
            decoder.return_value.__enter__.return_value = SimpleNamespace(
                format="PNG", width=6000, height=5000)
            with self.assertRaisesRegex(ValueError, "điểm ảnh"):
                prepare_listing_images([upload])

    def test_legacy_validity_cache_detects_replaced_image(self):
        with TemporaryDirectory() as directory:
            photo = Path(directory) / "legacy.jpg"
            photo.write_bytes(prepare_listing_images([uploaded_image(Image.new("RGB", (10, 10)))])[0])
            self.assertTrue(readable_listing_image(photo))
            photo.write_bytes(b"corrupt replacement")
            self.assertFalse(readable_listing_image(photo))
            photo.unlink()
            self.assertFalse(readable_listing_image(photo))


if __name__ == "__main__":
    unittest.main()

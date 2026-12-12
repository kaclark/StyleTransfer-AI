"""Run with: python3 -m unittest discover -s tests -v"""
from io import BytesIO
import unittest

import numpy as np
from PIL import Image

from image_pipeline import prepare_image, export_image


def encoded(image, format="PNG", **kwargs):
    stream = BytesIO()
    image.save(stream, format, **kwargs)
    return stream.getvalue()


class PipelineTests(unittest.TestCase):
    def test_large_output_sizes_and_upscaling(self):
        source = encoded(Image.new("RGB", (40, 20), "blue"))
        for size in (1024, 2048):
            pixels, width, height = prepare_image(source, size, upscale=True)
            self.assertEqual((width, height), (size, size // 2))
            png = export_image(pixels.ravel(), pixels, width, height, 1)
            with Image.open(BytesIO(png)) as output:
                self.assertEqual(output.size, (size, size // 2))
                self.assertEqual(output.getpixel((width - 1, height - 1)), (0, 0, 255))

    def test_portrait_resize_padding_and_export(self):
        pixels, width, height = prepare_image(encoded(Image.new("RGB", (301, 901), "red")), 384)
        self.assertEqual((width, height), (128, 384))
        self.assertEqual(pixels.shape, (1, 384, 128, 3))
        self.assertEqual(pixels.dtype, np.float32)
        odd, width, height = prepare_image(encoded(Image.new("RGB", (19, 23), "red")))
        self.assertEqual(odd.shape, (1, 32, 32, 3))
        output = Image.open(BytesIO(export_image(odd.ravel(), odd, width, height, 1)))
        self.assertEqual(output.size, (19, 23))
        self.assertEqual(output.getpixel((18, 22)), (255, 0, 0))

    def test_transparency_is_white(self):
        pixels, _, _ = prepare_image(encoded(Image.new("RGBA", (8, 8), (0, 0, 0, 0))))
        np.testing.assert_array_equal(pixels, np.ones_like(pixels))

    def test_exif_orientation(self):
        image = Image.new("RGB", (12, 20), "blue")
        exif = Image.Exif()
        exif[274] = 6
        _, width, height = prepare_image(encoded(image, "JPEG", exif=exif))
        self.assertEqual((width, height), (20, 12))

    def test_strength_endpoints_and_blend(self):
        base, width, height = prepare_image(encoded(Image.new("RGB", (8, 8), "red")))
        style = np.zeros_like(base)
        style[..., 2] = 1
        for strength, expected in [(0, (255, 0, 0)), (0.5, (128, 0, 128)), (1, (0, 0, 255))]:
            output = Image.open(BytesIO(export_image(style, base, width, height, strength)))
            self.assertEqual(output.format, "PNG")
            self.assertEqual(output.getpixel((0, 0)), expected)

    def test_bad_inputs_and_nonfinite_output(self):
        for data in [b"", b"not an image"]:
            with self.assertRaises((ValueError, OSError)):
                prepare_image(data)
        # The browser normalizes uploads to PNG, but Pillow can also decode
        # another format when an older client sends one directly.
        for format in ("GIF", "BMP"):
            _, width, height = prepare_image(encoded(Image.new("RGB", (2, 2)), format))
            self.assertEqual((width, height), (2, 2))
        base, w, h = prepare_image(encoded(Image.new("RGB", (8, 8))))
        with self.assertRaises(ValueError):
            export_image(np.full_like(base, np.nan), base, w, h, 1)
        with self.assertRaises(ValueError):
            export_image(base, base, w, h, 2)


if __name__ == "__main__":
    unittest.main()

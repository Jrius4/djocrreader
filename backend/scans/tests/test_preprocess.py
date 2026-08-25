import numpy as np
from django.test import SimpleTestCase
from PIL import Image, ImageDraw

from scans.ocr.preprocess import preprocess_for_ocr


def _build_test_image():
    image = Image.new("RGB", (400, 200), color="white")
    draw = ImageDraw.Draw(image)
    for y in range(40, 160, 30):
        draw.rectangle([50, y, 350, y + 15], fill="black")
    return image


class PreprocessForOcrTests(SimpleTestCase):
    def test_returns_binary_grayscale_array_same_size_as_input(self):
        image = _build_test_image()

        result = preprocess_for_ocr(image)

        self.assertEqual(result.ndim, 2)
        self.assertEqual(result.shape, (200, 400))
        self.assertEqual(result.dtype, np.uint8)
        self.assertTrue(set(np.unique(result).tolist()).issubset({0, 255}))

    def test_handles_non_rgb_input_without_error(self):
        image = _build_test_image().convert("L")

        result = preprocess_for_ocr(image)

        self.assertEqual(result.ndim, 2)

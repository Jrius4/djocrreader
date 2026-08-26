from io import BytesIO
from unittest.mock import patch

import numpy as np
from django.test import SimpleTestCase
from PIL import Image, ImageDraw

from scans.ocr.preprocess import _deskew, load_and_normalize, preprocess_for_ocr


def _build_test_image():
    image = Image.new("RGB", (400, 200), color="white")
    draw = ImageDraw.Draw(image)
    for y in range(40, 160, 30):
        draw.rectangle([50, y, 350, y + 15], fill="black")
    return image


class PreprocessForOcrTests(SimpleTestCase):
    def test_loads_non_rgb_image_as_rgb(self):
        image_bytes = BytesIO()
        Image.new("L", (20, 10), color=128).save(image_bytes, format="PNG")
        image_bytes.seek(0)

        result = load_and_normalize(image_bytes)

        self.assertEqual(result.mode, "RGB")
        self.assertEqual(result.size, (20, 10))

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


class DeskewTests(SimpleTestCase):
    """Guards the minAreaRect angle convention.

    OpenCV >= 4.5 reports the angle in (0, 90] where older builds used
    [-90, 0). Reading a 90.0 as if it were the old convention rotates an
    already-straight page by a full quarter turn, which is what silently
    wrecked OCR accuracy before this was normalized.
    """

    def _gray(self, image):
        return np.array(image.convert("L"))

    def test_straight_image_is_not_rotated(self):
        gray = self._gray(_build_test_image())

        result = _deskew(gray)

        # Unchanged, not turned on its side.
        self.assertEqual(result.shape, gray.shape)
        np.testing.assert_array_equal(result, gray)

    def test_blank_image_is_unchanged(self):
        gray = np.full((20, 40), 255, dtype=np.uint8)

        result = _deskew(gray)

        self.assertIs(result, gray)

    def test_normalizes_legacy_negative_angle(self):
        gray = self._gray(_build_test_image())

        with patch(
            "scans.ocr.preprocess.cv2.minAreaRect",
            return_value=((200, 100), (300, 120), -80),
        ):
            result = _deskew(gray)

        self.assertEqual(result.shape, gray.shape)

    def test_skewed_image_is_straightened_in_both_directions(self):
        for degrees in (-6, 6):
            with self.subTest(degrees=degrees):
                skewed = _build_test_image().rotate(
                    degrees, expand=False, fillcolor=(255, 255, 255)
                )
                gray = self._gray(skewed)

                result = _deskew(gray)

                # A corrected page has its dark ink concentrated into a few
                # tight horizontal bands; a skewed one smears across many rows.
                def row_spread(array):
                    ink_per_row = (array < 128).sum(axis=1)
                    return (ink_per_row > 0).sum()

                self.assertLess(row_spread(result), row_spread(gray))

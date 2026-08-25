from django.test import SimpleTestCase

from scans.ocr.engine import run_ocr
from scans.ocr.preprocess import preprocess_for_ocr

from .fixtures.text_image import render_text_image


class RunOcrTests(SimpleTestCase):
    def test_extracts_lines_top_to_bottom_with_expected_shape(self):
        image = render_text_image(["HELLO WORLD", "SECOND LINE"])
        preprocessed = preprocess_for_ocr(image)

        lines = run_ocr(preprocessed)

        self.assertGreaterEqual(len(lines), 2)
        for line in lines:
            self.assertIn("text", line)
            self.assertIn("confidence", line)
            self.assertIn("bbox", line)
            self.assertEqual(len(line["bbox"]), 4)
            self.assertTrue(0.0 <= line["confidence"] <= 1.0)

        combined_text = " ".join(line["text"] for line in lines).upper()
        self.assertIn("HELLO", combined_text)
        self.assertIn("SECOND", combined_text)

        first_y = sum(point[1] for point in lines[0]["bbox"]) / 4
        last_y = sum(point[1] for point in lines[-1]["bbox"]) / 4
        self.assertLessEqual(first_y, last_y)

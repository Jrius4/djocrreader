"""Engine registry, and a contract every engine must satisfy.

The contract test runs against whichever engines are installed. PaddleOCR has
no macOS x86_64 wheel, so on this host only Tesseract is exercised while the
container runs both — which is exactly why the registry has to degrade
gracefully rather than raise ImportError at module load.
"""
from django.test import SimpleTestCase

from scans.ocr.engines import (
    ENGINE_NAMES,
    PADDLE,
    PRIMARY_ENGINE,
    TESSERACT,
    EngineUnavailable,
    available_engines,
    engine_available,
    get_engine,
    run_ocr,
)

from .fixtures.text_image import render_text_image


class RegistryTests(SimpleTestCase):
    def test_tesseract_is_always_available(self):
        self.assertTrue(engine_available(TESSERACT))
        self.assertIn(TESSERACT, available_engines())

    def test_primary_engine_is_a_known_engine(self):
        self.assertIn(PRIMARY_ENGINE, ENGINE_NAMES)

    def test_unknown_engine_names_are_rejected(self):
        with self.assertRaises(EngineUnavailable):
            get_engine("nope")

    def test_a_missing_engine_raises_rather_than_failing_to_import(self):
        """A missing optional dependency must be a runtime condition."""
        if engine_available(PADDLE):
            self.skipTest("paddle is installed here")
        with self.assertRaises(EngineUnavailable) as caught:
            get_engine(PADDLE)
        self.assertIn("not installed", str(caught.exception))


class EngineContractTests(SimpleTestCase):
    """Every installed engine must return the shape the parsers expect."""

    def test_each_available_engine_honours_the_line_contract(self):
        image = render_text_image(["HELLO WORLD", "SECOND LINE"])

        for name in available_engines():
            with self.subTest(engine=name):
                lines = run_ocr(image, engine=name)

                self.assertGreaterEqual(len(lines), 2)
                for line in lines:
                    self.assertIsInstance(line["text"], str)
                    self.assertTrue(0.0 <= line["confidence"] <= 1.0)
                    self.assertEqual(len(line["bbox"]), 4)
                    for point in line["bbox"]:
                        self.assertEqual(len(point), 2)

                combined = " ".join(line["text"] for line in lines).upper()
                self.assertIn("HELLO", combined)
                self.assertIn("SECOND", combined)

    def test_each_available_engine_sorts_top_to_bottom(self):
        """find_lines_below() in the parser layer depends on this ordering."""
        image = render_text_image(["FIRST LINE", "MIDDLE LINE", "LAST LINE"])

        for name in available_engines():
            with self.subTest(engine=name):
                lines = run_ocr(image, engine=name)
                ys = [sum(p[1] for p in line["bbox"]) / 4 for line in lines]

                self.assertEqual(ys, sorted(ys))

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

from scans.ocr.engines import paddle_mapping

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


class PaddleResultMappingTests(SimpleTestCase):
    """The PaddleOCR result -> line-list mapping, tested without PaddleOCR.

    paddle_mapping imports no paddleocr, so these run everywhere. This is
    where an adapter bug would otherwise hide: a shape mismatch silently
    yields no lines, which is indistinguishable from "the engine read
    nothing" once it reaches the evaluation tables.
    """

    def test_maps_flat_result_to_lines(self):
        result = {
            "dt_polys": [[[10, 5], [90, 5], [90, 25], [10, 25]]],
            "rec_texts": ["ID No: CM123"],
            "rec_scores": [0.93],
        }

        lines = paddle_mapping.to_lines(result)

        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["text"], "ID No: CM123")
        self.assertAlmostEqual(lines[0]["confidence"], 0.93)
        self.assertEqual(len(lines[0]["bbox"]), 4)

    def test_unwraps_a_nested_res_payload(self):
        result = {"res": {"rec_texts": ["HELLO"], "rec_scores": [0.8], "dt_polys": []}}

        lines = paddle_mapping.to_lines(result)

        self.assertEqual(lines[0]["text"], "HELLO")

    def test_reads_an_object_that_is_not_a_dict(self):
        class Result:
            rec_texts = ["OKELLO"]
            rec_scores = [0.77]
            dt_polys = [[[0, 0], [5, 0], [5, 5], [0, 5]]]
            rec_polys = None

        lines = paddle_mapping.to_lines(Result())

        self.assertEqual(lines[0]["text"], "OKELLO")

    def test_an_unrecognised_shape_raises_instead_of_returning_nothing(self):
        with self.assertRaises(RuntimeError) as caught:
            paddle_mapping.to_lines(object())

        self.assertIn("adapter needs updating", str(caught.exception))

    def test_blank_recognitions_are_dropped(self):
        result = {"rec_texts": ["", "  ", "REAL"], "rec_scores": [0.9, 0.9, 0.9],
                  "dt_polys": []}

        self.assertEqual([l["text"] for l in paddle_mapping.to_lines(result)], ["REAL"])

    def test_confidence_is_clamped_to_the_contract_range(self):
        result = {"rec_texts": ["A", "B"], "rec_scores": [1.4, -0.2], "dt_polys": []}

        scores = [l["confidence"] for l in paddle_mapping.to_lines(result)]

        self.assertEqual(scores, [1.0, 0.0])

    def test_a_polygon_with_more_than_four_points_reduces_to_a_rectangle(self):
        poly = [[0, 0], [5, 0], [10, 2], [10, 8], [5, 10], [0, 8]]

        bbox = paddle_mapping._normalize_bbox(poly)

        self.assertEqual(bbox, [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]])

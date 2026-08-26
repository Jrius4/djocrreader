"""PaddleOCR adapter (PP-OCR text detection + recognition).

Only the text layer is used here. PP-StructureV3 layout analysis is a separate
question and deliberately not wired in — the hypothesis under test is that
Tesseract's failure on real ID cards is unreadable *label* text, which a better
recogniser alone would fix.

No preprocessing is applied. PaddleOCR's detector is trained on natural colour
images; feeding it the deskewed, binarized bitmap Tesseract needs measurably
hurts it.

Import fails on macOS x86_64, where paddlepaddle has no wheel. That is expected
and handled by the registry — see EngineUnavailable.
"""
import numpy as np
from paddleocr import PaddleOCR

NAME = "paddle"

_INSTANCE = None


def version():
    try:
        import paddleocr

        return getattr(paddleocr, "__version__", "")
    except Exception:  # pragma: no cover
        return ""


def _instance():
    """Build the pipeline once. Model load takes seconds; never do it per request."""
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = PaddleOCR(
            lang="en",
            device="cpu",
            # load_and_normalize already applied EXIF rotation.
            use_doc_orientation_classify=False,
            # ID cards are flat; unwarping only adds latency.
            use_doc_unwarping=False,
            # Rotated label text is common on licences, so keep this on.
            use_textline_orientation=True,
        )
    return _INSTANCE


def run(image):
    """OCR a normalized RGB PIL image into the shared line-list shape."""
    array = np.array(image.convert("RGB"))
    results = _instance().predict(array)
    lines = []
    for result in results or []:
        lines.extend(_to_lines(result))
    lines.sort(key=lambda line: sum(p[1] for p in line["bbox"]) / len(line["bbox"]))
    return lines


def _to_lines(result):
    """Map one PaddleOCR result to our line list.

    3.x returns parallel arrays: dt_polys (4-point detection polygons),
    rec_texts, and rec_scores (already 0-1). Older builds nest the same data
    under a "res" key, so unwrap that when present.
    """
    data = result
    if isinstance(result, dict) and "res" in result:
        data = result["res"]
    if not isinstance(data, dict):
        return []

    polys = data.get("dt_polys") or data.get("rec_polys") or []
    texts = data.get("rec_texts") or []
    scores = data.get("rec_scores") or []

    lines = []
    for index, text in enumerate(texts):
        text = (text or "").strip()
        if not text:
            continue
        poly = polys[index] if index < len(polys) else None
        score = float(scores[index]) if index < len(scores) else 0.0
        lines.append({
            "text": text,
            "confidence": max(0.0, min(1.0, score)),
            "bbox": _normalize_bbox(poly),
        })
    return lines


def _normalize_bbox(poly):
    """Coerce a detection polygon into exactly four [x, y] pairs.

    The parser layer's find_lines_below() averages the y coordinates, so a
    polygon with more than four points still has to reduce to a rectangle.
    """
    if poly is None:
        return [[0, 0], [0, 0], [0, 0], [0, 0]]

    points = [[float(p[0]), float(p[1])] for p in np.asarray(poly).reshape(-1, 2)]
    if len(points) == 4:
        return points

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    return [[x_min, y_min], [x_max, y_min], [x_max, y_max], [x_min, y_max]]

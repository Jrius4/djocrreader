"""Map PaddleOCR results onto the shared line-list shape.

Kept free of any `paddleocr` import so it stays testable on hosts where the
package cannot be installed at all — which is where an adapter bug would
otherwise go unnoticed until it looked like poor OCR accuracy.
"""
import numpy as np


def _unwrap(result):
    """Get the plain field dict out of whatever predict() handed back.

    3.x returns PaddleX Result objects. They usually behave like dicts, but
    expose the same payload via `.json` — sometimes wrapped in a "res" key.
    Handle every shape rather than guessing, because a silent mismatch would
    look exactly like "PaddleOCR read nothing" and quietly corrupt a
    comparison run.
    """
    for candidate in (result, getattr(result, "json", None)):
        if candidate is None:
            continue
        if isinstance(candidate, dict):
            if "res" in candidate and isinstance(candidate["res"], dict):
                return candidate["res"]
            if "rec_texts" in candidate:
                return candidate
        else:
            try:
                if "rec_texts" in candidate:
                    return candidate
            except TypeError:
                pass

    # Attribute access, for a result object that is not mapping-like at all.
    if hasattr(result, "rec_texts"):
        return {
            "dt_polys": getattr(result, "dt_polys", None),
            "rec_polys": getattr(result, "rec_polys", None),
            "rec_texts": getattr(result, "rec_texts", None),
            "rec_scores": getattr(result, "rec_scores", None),
        }

    raise RuntimeError(
        "Could not read rec_texts from a PaddleOCR result of type "
        f"{type(result).__name__}. The adapter needs updating for this "
        "PaddleOCR version."
    )


def to_lines(result):
    """Map one PaddleOCR result to our line list.

    3.x returns parallel arrays: dt_polys (4-point detection polygons),
    rec_texts, and rec_scores (already 0-1).
    """
    data = _unwrap(result)

    polys = data.get("rec_polys")
    if polys is None or len(polys) == 0:
        polys = data.get("dt_polys") or []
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

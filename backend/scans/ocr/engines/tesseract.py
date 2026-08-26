"""Tesseract adapter.

Wraps pytesseract and owns the deskew/binarize preprocessing it needs.
pytesseract is a wrapper only — the `tesseract` binary must be on PATH.
"""
import pytesseract
from pytesseract import Output

from ..preprocess import preprocess_for_ocr

NAME = "tesseract"


def version():
    try:
        return str(pytesseract.get_tesseract_version())
    except Exception:  # pragma: no cover - depends on the host install
        return ""


def run(image):
    """Deskew, binarize, then OCR a normalized PIL image."""
    return _to_lines(pytesseract.image_to_data(
        preprocess_for_ocr(image), output_type=Output.DICT
    ))


def _to_lines(data):
    """Group pytesseract's per-word rows into the shared line-list shape."""
    grouped = {}
    order = []
    for index, text in enumerate(data["text"]):
        text = text.strip()
        if not text:
            continue
        key = (data["block_num"][index], data["par_num"][index], data["line_num"][index])
        if key not in grouped:
            grouped[key] = {"words": [], "confidences": [], "boxes": []}
            order.append(key)
        entry = grouped[key]
        entry["words"].append(text)
        confidence = float(data["conf"][index])
        if confidence >= 0:
            entry["confidences"].append(confidence)
        left, top = data["left"][index], data["top"][index]
        width, height = data["width"][index], data["height"][index]
        entry["boxes"].append((left, top, left + width, top + height))

    lines = []
    for key in order:
        entry = grouped[key]
        xs = [box[0] for box in entry["boxes"]] + [box[2] for box in entry["boxes"]]
        ys = [box[1] for box in entry["boxes"]] + [box[3] for box in entry["boxes"]]
        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)
        confidence = (
            sum(entry["confidences"]) / len(entry["confidences"]) / 100.0
            if entry["confidences"]
            else 0.0
        )
        lines.append({
            "text": " ".join(entry["words"]),
            "confidence": confidence,
            "bbox": [[x_min, y_min], [x_max, y_min], [x_max, y_max], [x_min, y_max]],
        })

    lines.sort(key=lambda line: sum(point[1] for point in line["bbox"]) / len(line["bbox"]))
    return lines

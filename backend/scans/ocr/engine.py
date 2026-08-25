"""Thin adapter around pytesseract producing the line-list shape the
engine-agnostic parser layer (scans/ocr/parsers/*) expects.
"""
import pytesseract
from pytesseract import Output


def run_ocr(preprocessed_image):
    """Run pytesseract on a preprocessed (grayscale/binarized) array.

    Returns: [{"text": str, "confidence": float, "bbox": [[x, y], ...]}, ...]
    sorted top-to-bottom, confidence on a 0.0-1.0 scale.
    """
    data = pytesseract.image_to_data(preprocessed_image, output_type=Output.DICT)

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
        lines.append(
            {
                "text": " ".join(entry["words"]),
                "confidence": confidence,
                "bbox": [[x_min, y_min], [x_max, y_min], [x_max, y_max], [x_min, y_max]],
            }
        )

    lines.sort(key=lambda line: sum(point[1] for point in line["bbox"]) / len(line["bbox"]))
    return lines

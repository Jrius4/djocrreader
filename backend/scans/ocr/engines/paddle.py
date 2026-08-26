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

from .paddle_mapping import to_lines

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
            # paddlepaddle 3.3 CPU crashes inside the text-detection model
            # with "ConvertPirAttribute2RuntimeAttribute not support" when the
            # oneDNN backend is active. Slower without it, but it runs — and a
            # slower engine that works still answers the accuracy question.
            enable_mkldnn=False,
        )
    return _INSTANCE


def run(image):
    """OCR a normalized RGB PIL image into the shared line-list shape."""
    array = np.array(image.convert("RGB"))
    results = _instance().predict(array)
    lines = []
    for result in results or []:
        lines.extend(to_lines(result))
    lines.sort(key=lambda line: sum(p[1] for p in line["bbox"]) / len(line["bbox"]))
    return lines

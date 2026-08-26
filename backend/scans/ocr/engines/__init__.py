"""Pluggable OCR engines.

Every engine takes a normalized RGB PIL image and returns the same line list
the parser layer consumes (see scans/ocr/parsers/base.py):

    [{"text": str, "confidence": float, "bbox": [[x, y] * 4]}, ...]

sorted top-to-bottom, confidence on a 0.0-1.0 scale.

Each engine does its **own** preprocessing. That is deliberate: Tesseract wants
a deskewed, binarized bitmap, while PaddleOCR's detector is trained on natural
colour images and binarizing actively hurts it. Sharing one preprocessing step
would quietly sabotage any comparison between them.
"""
import importlib

TESSERACT = "tesseract"
PADDLE = "paddle"

ENGINE_NAMES = [TESSERACT, PADDLE]

# The engine whose result the API reports. Others run alongside it purely
# for comparison and do not change what clients see.
PRIMARY_ENGINE = TESSERACT

_MODULES = {
    TESSERACT: "scans.ocr.engines.tesseract",
    PADDLE: "scans.ocr.engines.paddle",
}


class EngineUnavailable(RuntimeError):
    """Raised when an engine's optional dependency is not installed."""


def get_engine(name):
    """Return the module implementing `name`, or raise EngineUnavailable.

    PaddleOCR cannot be installed on macOS x86_64 at all, so an engine being
    missing is an ordinary runtime condition, not a bug.
    """
    if name not in _MODULES:
        raise EngineUnavailable(
            f"Unknown OCR engine {name!r}. Known engines: {', '.join(ENGINE_NAMES)}."
        )
    try:
        return importlib.import_module(_MODULES[name])
    except ImportError as exc:
        raise EngineUnavailable(
            f"OCR engine {name!r} is not installed in this environment ({exc})."
        ) from exc


def engine_available(name):
    try:
        get_engine(name)
    except EngineUnavailable:
        return False
    return True


def available_engines():
    return [name for name in ENGINE_NAMES if engine_available(name)]


def run_ocr(image, engine=TESSERACT):
    """Read one normalized PIL image with the named engine."""
    return get_engine(engine).run(image)

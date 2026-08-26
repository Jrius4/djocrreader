"""The engine catalog: one list of every way this deployment can read a document.

Cross-app by nature — classical OCR engines live in `scans`, vision-language
readers live in `vision`, and the upload form needs both in one selector. That
is why this sits at project level rather than inside either app.

The `route` field is what keeps the frontend simple: the selector posts the
upload to whichever endpoint the chosen engine names, so adding a third
pipeline later is a catalog entry rather than a branch in the UI.

No entry ever carries a credential. `unavailable_reason` is written for a human
to read and act on, and is composed from configuration *names*, never values.
"""
from rest_framework.decorators import api_view
from rest_framework.response import Response

from django.conf import settings

from scans.ocr.engines import ENGINE_NAMES, PADDLE, TESSERACT, engine_available
from vision.readers import READER_NAMES, get_reader, reader_status

SCANS_ROUTE = "/api/scans/"
VISION_ROUTE = "/api/vision/reads/"

# Client-side ceilings. The classical engines run locally and either answer in
# seconds or are broken; a vision reader may spend most of a minute waking a
# GPU before it even starts, so one shared timeout cannot serve both.
LOCAL_TIMEOUT_MS = 60_000
VISION_TIMEOUT_MS = 180_000

ENGINE_COPY = {
    TESSERACT: {
        "label": "Tesseract",
        "description": (
            "Runs locally, free and instant. Struggles when a label is printed "
            "over a security pattern, and falls back to a document-wide regex."
        ),
    },
    PADDLE: {
        "label": "PaddleOCR",
        "description": (
            "A stronger recogniser than Tesseract on natural photographs. Still "
            "needs a readable label next to every value."
        ),
    },
}

UNAVAILABLE_LOCAL = (
    "{name} is not installed in this environment. PaddleOCR has no macOS "
    "x86_64 wheel; it runs in the container."
)


@api_view(["GET"])
def engine_catalog(request):
    """Every engine this deployment knows about, available or not.

    Unavailable engines are listed rather than hidden: "PaddleOCR is not
    installed here" is a more useful thing for the UI to say than silently
    offering two options where the operator expected three.
    """
    default = getattr(settings, "OCR_DEFAULT_ENGINE", TESSERACT)
    entries = []

    for name in ENGINE_NAMES:
        copy = ENGINE_COPY.get(name, {})
        available = engine_available(name)
        entries.append({
            "name": name,
            "label": copy.get("label", name.title()),
            "description": copy.get("description", ""),
            "route": SCANS_ROUTE,
            "available": available,
            "unavailable_reason": (
                "" if available else UNAVAILABLE_LOCAL.format(name=name)
            ),
            "is_default": name == default,
            "needs_warmup": False,
            "cost_note": "",
            "timeout_ms": LOCAL_TIMEOUT_MS,
        })

    for name in READER_NAMES:
        reader = get_reader(name)
        available, reason = reader_status(name)
        entries.append({
            "name": name,
            "label": reader.LABEL,
            "description": reader.DESCRIPTION,
            "route": VISION_ROUTE,
            "available": available,
            "unavailable_reason": "" if available else reason,
            "is_default": name == default,
            "needs_warmup": True,
            "cost_note": reader.COST_NOTE,
            "timeout_ms": VISION_TIMEOUT_MS,
        })

    return Response(entries)

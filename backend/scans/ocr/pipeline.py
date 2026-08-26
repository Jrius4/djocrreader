"""Turn uploaded files into merged, structured fields.

Lifted out of the view so the HTTP path and the `reextract` experiment command
run exactly the same code. If they drifted, every engine comparison would be
measuring the drift as well as the engines.
"""
import os

from .engines import TESSERACT, run_ocr
from .merge import merge_field_candidates
from .parsers import parse_fields
from .pdf import render_pdf_pages
from .preprocess import load_and_normalize

PDF_RENDER_DPI = 200


def is_pdf(uploaded):
    return os.path.splitext(uploaded.name)[1].lower() == ".pdf"


def render_pages(uploaded):
    """Return the list of PIL images to OCR — one per PDF page, else one image."""
    uploaded.seek(0)
    if is_pdf(uploaded):
        return render_pdf_pages(uploaded.read(), dpi=PDF_RENDER_DPI)
    return [load_and_normalize(uploaded)]


def ocr_page(page, document_type, engine=TESSERACT):
    """OCR and parse a single page. Returns (fields, raw_text)."""
    lines = run_ocr(page, engine=engine)
    fields = parse_fields(document_type, lines)
    raw_text = "\n".join(line["text"] for line in lines)
    return fields, raw_text


def read_document(sides, document_type, engine=TESSERACT):
    """Read every page of every supplied side and merge them into one result.

    `sides` is an ordered list of (side_name, file); the front comes first so
    it wins ties. Each side may itself be a multi-page PDF, and every page
    becomes an independent candidate — a two-page PDF of an ID is usually just
    the front and back in one file.

    Returns (merged_fields, readings), where `readings` is an ordered list of
    (side, page_number, text) — one entry per image actually read.
    """
    candidates = []
    readings = []

    for side, uploaded in sides:
        for page_number, page in enumerate(render_pages(uploaded), start=1):
            fields, raw_text = ocr_page(page, document_type, engine=engine)
            candidates.append((side, fields))
            readings.append((side, page_number, raw_text))

    return merge_field_candidates(candidates), readings

"""Read one document end to end with a vision-language reader.

The image-handling half is deliberately *not* reimplemented: PDF rendering and
EXIF/colour normalization already exist in scans.ocr and are the pieces with the
measured behaviour behind them. What is new here is everything after the image:
the model call, and mining structure out of markdown.
"""
from scans.ocr.merge import merge_field_candidates
from scans.ocr.pdf import render_pdf_pages
from scans.ocr.pipeline import PDF_RENDER_DPI, is_pdf
from scans.ocr.preprocess import load_and_normalize

from .extract import fields as field_extract
from .extract import markdown as markdown_extract
from .readers import ReaderError, get_reader


class TooManyPages(ReaderError):
    """The document exceeds the configured page budget.

    A cost guard, not a correctness one: every page is a paid GPU request, so
    an unbounded PDF is a bill rather than a slow request.
    """


class PageResult(object):
    def __init__(self, side, page_number, raw_markdown, text, latency_ms):
        self.side = side
        self.page_number = page_number
        self.raw_markdown = raw_markdown
        self.text = text
        self.latency_ms = latency_ms


class DocumentResult(object):
    def __init__(self):
        self.fields = {}
        self.pages = []
        self.mrz = None
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.confidence_samples = []


def render_pages(uploaded):
    """PIL images for one side — one per PDF page, else one image."""
    uploaded.seek(0)
    if is_pdf(uploaded):
        return render_pdf_pages(uploaded.read(), dpi=PDF_RENDER_DPI)
    return [load_and_normalize(uploaded)]


def read_document(sides, document_type, reader_name, on_wake=None):
    """Read every page of every supplied side and merge them into one result.

    `sides` is an ordered list of (side_name, file) with the front first, so it
    wins ties — the same convention the classical pipeline uses, and for the
    same reason: the front is the authoritative face of the document.
    """
    reader = get_reader(reader_name)
    budget = reader.max_pages()

    pages = []
    for side, uploaded in sides:
        for page_number, image in enumerate(render_pages(uploaded), start=1):
            pages.append((side, page_number, image))

    if len(pages) > budget:
        raise TooManyPages(
            "This document is {} pages; the limit is {}. Every page is a "
            "separate GPU request, so the limit is a cost guard — raise "
            "GLM_OCR_MAX_PAGES if you mean it.".format(len(pages), budget)
        )

    result = DocumentResult()
    candidates = []

    for side, page_number, image in pages:
        page_read = reader.read_page(image, on_wake=on_wake)
        confidence = page_read.confidence
        if confidence is None:
            confidence = reader.ASSUMED_CONFIDENCE
        else:
            result.confidence_samples.append(confidence)

        lines = markdown_extract.to_lines(page_read.markdown)
        fields, mrz_result, line_records = field_extract.extract_page(
            lines, document_type, confidence
        )

        candidates.append((side, fields))
        result.pages.append(PageResult(
            side=side,
            page_number=page_number,
            raw_markdown=page_read.markdown,
            text="\n".join(record["text"] for record in line_records),
            latency_ms=page_read.latency_ms,
        ))
        result.prompt_tokens += page_read.prompt_tokens
        result.completion_tokens += page_read.completion_tokens

        # A document has one zone. The first page carrying a *valid* one wins;
        # otherwise keep the first zone seen at all, so a failed read is still
        # visible rather than silently dropped.
        if mrz_result is not None:
            if result.mrz is None or (mrz_result.is_valid and not result.mrz.is_valid):
                result.mrz = mrz_result

    result.fields = merge_field_candidates(candidates)
    field_extract.flag_disagreements(result.fields, result.mrz)
    return result

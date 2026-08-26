import math

import pymupdf
from PIL import Image

DEFAULT_DPI = 200
MAX_PDF_PAGES = 4
MAX_RENDERED_PIXELS = 25_000_000


class PdfRenderError(ValueError):
    """Raised when a PDF cannot be opened or rendered."""


def _open_pdf(file_bytes):
    try:
        return pymupdf.open(stream=file_bytes, filetype="pdf")
    except Exception as exc:
        raise PdfRenderError("Uploaded file is not a readable PDF.") from exc


def _validate_pdf(document, dpi):
    if document.is_encrypted:
        raise PdfRenderError("Uploaded PDF is password-protected.")

    if document.page_count == 0:
        raise PdfRenderError("Uploaded PDF has no pages.")

    if document.page_count > MAX_PDF_PAGES:
        raise PdfRenderError(
            f"Uploaded PDF must contain at most {MAX_PDF_PAGES} pages."
        )

    scale = dpi / 72
    for page in document:
        width = math.ceil(page.rect.width * scale)
        height = math.ceil(page.rect.height * scale)
        if width * height > MAX_RENDERED_PIXELS:
            raise PdfRenderError(
                "Uploaded PDF contains a page whose rendered dimensions are too large."
            )


def validate_pdf_bytes(file_bytes, dpi=DEFAULT_DPI):
    document = _open_pdf(file_bytes)
    try:
        _validate_pdf(document, dpi)
    finally:
        document.close()


def render_pdf_pages(file_bytes, dpi=DEFAULT_DPI):
    """Render every page of a PDF to a list of RGB PIL Images.

    Raises PdfRenderError if the PDF is corrupt, encrypted, or has no pages.
    """
    document = _open_pdf(file_bytes)
    pages = []
    try:
        _validate_pdf(document, dpi)
        for page in document:
            pixmap = page.get_pixmap(dpi=dpi)
            mode = "RGB" if pixmap.alpha == 0 else "RGBA"
            image = Image.frombytes(mode, (pixmap.width, pixmap.height), pixmap.samples)
            if image.mode != "RGB":
                image = image.convert("RGB")
            pages.append(image)
    finally:
        document.close()

    return pages

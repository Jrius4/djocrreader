import pymupdf
from PIL import Image


class PdfRenderError(ValueError):
    """Raised when a PDF cannot be opened or rendered."""


def render_pdf_pages(file_bytes, dpi=200):
    """Render every page of a PDF to a list of RGB PIL Images.

    Raises PdfRenderError if the PDF is corrupt, encrypted, or has no pages.
    """
    try:
        document = pymupdf.open(stream=file_bytes, filetype="pdf")
    except RuntimeError as exc:
        raise PdfRenderError("Uploaded file is not a readable PDF.") from exc

    try:
        if document.is_encrypted:
            raise PdfRenderError("Uploaded PDF is password-protected.")

        if document.page_count == 0:
            raise PdfRenderError("Uploaded PDF has no pages.")

        pages = []
        try:
            for page in document:
                pixmap = page.get_pixmap(dpi=dpi)
                mode = "RGB" if pixmap.alpha == 0 else "RGBA"
                image = Image.frombytes(
                    mode, (pixmap.width, pixmap.height), pixmap.samples
                )
                if image.mode != "RGB":
                    image = image.convert("RGB")
                pages.append(image)
        except RuntimeError as exc:
            raise PdfRenderError("Uploaded PDF could not be rendered.") from exc
    finally:
        document.close()

    return pages

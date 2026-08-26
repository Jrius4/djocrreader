import pymupdf

from .rendering import add_text_page


def build_pdf_bytes(pages_of_lines, page_size=(400, 200)):
    """Build in-memory PDF bytes; each element of `pages_of_lines` is a list
    of text lines rendered onto its own page."""
    document = pymupdf.open()
    for lines in pages_of_lines:
        add_text_page(document, lines, size=page_size)
    pdf_bytes = document.tobytes()
    document.close()
    return pdf_bytes


def build_encrypted_pdf_bytes():
    document = pymupdf.open()
    add_text_page(document, ["secret"], size=(200, 100))
    pdf_bytes = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user"
    )
    document.close()
    return pdf_bytes
